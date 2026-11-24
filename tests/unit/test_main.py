"""Characterization tests for the Gmail poller (ft-poll: cli/poll.py + services/ingest.py).

The exact log lines matter: the SYNC button reads them back with regexes
(services/sync.py; see test_sync_summary.py and test_web.py::test_run_sync_*).
Keep both sides in step.
"""

import logging
import sys
from pathlib import Path

import pytest
from fakes import sample_cas, sample_statement

from finance_tracker import config
from finance_tracker.cli import poll
from finance_tracker.gmail import client as gmail_client
from finance_tracker.services import ingest
from finance_tracker.storage import db, holdings

SUMMARY = {"id": "msg-1", "date": "Fri, 01 Mar 2024 10:00:00 +0530", "subject": "Your statement"}


@pytest.fixture
def conn(isolated):
    c = db.connect(isolated.db_path)
    holdings.ensure_schema(c)
    yield c
    c.close()


@pytest.fixture
def logs(caplog):
    caplog.set_level(logging.INFO, logger="finance")
    return caplog


def messages(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "finance"]


def email_row(conn, message_id="msg-1"):
    return conn.execute(
        "SELECT received_at, subject, status, error FROM processed_emails WHERE message_id = ?",
        (message_id,),
    ).fetchone()


# ------------------------------------------------------------ interval


@pytest.mark.parametrize(
    "text, seconds",
    [
        ("30s", 30),
        ("5m", 300),
        (" 2 h ", 7200),
        ("1d", 86400),
        ("10m", 600),
    ],
)
def test_parse_interval(text, seconds):
    assert poll.parse_interval(text) == seconds


@pytest.mark.parametrize("text", ["5", "5x", "m", "", None, "1.5h"])
def test_parse_interval_rejects(text):
    with pytest.raises(ValueError, match="POLL_INTERVAL must look like 30s, 5m, 2h or 1d"):
        poll.parse_interval(text)


# --------------------------------------------------- processed_emails


def test_record_and_is_done(conn):
    assert not ingest.is_done(conn, "msg-1")
    ingest.record(conn, SUMMARY, "processing")
    assert not ingest.is_done(conn, "msg-1")  # an interrupted run is retried
    ingest.record(conn, SUMMARY, "failed", "ValueError: boom")
    assert ingest.is_done(conn, "msg-1")
    assert email_row(conn) == (SUMMARY["date"], "Your statement", "failed", "ValueError: boom")
    ingest.record(conn, SUMMARY, "ok")
    assert email_row(conn) == (SUMMARY["date"], "Your statement", "ok", None)


# ------------------------------------------------------------ handlers


def test_handle_bank_pdf_logs(conn, logs, monkeypatch):
    seen = []
    monkeypatch.setenv("STATEMENT_PASSWORD", "fake-password")
    monkeypatch.setattr(
        ingest, "parse_statement", lambda path, pw: seen.append((path, pw)) or sample_statement()
    )
    ingest.record(conn, SUMMARY, "processing")
    path = Path("raw/msg-1_Statement.pdf")
    ingest.handle_bank_pdf(conn, path, "msg-1")
    ingest.handle_bank_pdf(conn, path, "msg-1")
    assert seen == [(path, "fake-password")] * 2
    assert messages(logs) == [
        "  msg-1_Statement.pdf: 4 new transactions, 0 names improved",
        "  msg-1_Statement.pdf: statement already saved",
    ]
    assert conn.execute("SELECT message_id, raw_pdf_path FROM statements").fetchall() == [
        ("msg-1", "raw/msg-1_Statement.pdf")
    ]


def test_handle_cas_pdf_logs(conn, logs, monkeypatch):
    seen = []
    monkeypatch.setenv("CAS_PASSWORD", "cas-pw")
    monkeypatch.setattr(
        ingest, "parse_cas", lambda path, pws: seen.append((path, pws)) or sample_cas()
    )
    ingest.record(conn, SUMMARY, "processing")
    ingest.handle_cas_pdf(conn, Path("raw/msg-1_CAS.pdf"), "msg-1")
    ingest.handle_cas_pdf(conn, Path("raw/msg-1_CAS.pdf"), "msg-1")
    assert seen[0][1] == ["cas-pw", None]  # CAS_PASSWORD, then CDSL_CAS_PASSWORD
    assert messages(logs) == [
        "  msg-1_CAS.pdf: CAMS CAS as of 2024-03-31, 2 holdings",
        "  msg-1_CAS.pdf: CAS already saved",
    ]


# ------------------------------------------------------- process_message


@pytest.fixture
def fake_gmail_calls(monkeypatch):
    state = {"paths": [], "download_error": None, "downloads": []}
    monkeypatch.setattr(gmail_client, "get_summary", lambda service, mid: dict(SUMMARY, id=mid))

    def download(service, mid, dest):
        state["downloads"].append((mid, dest))
        if state["download_error"]:
            raise state["download_error"]
        return state["paths"]

    monkeypatch.setattr(gmail_client, "download_pdfs", download)
    return state


def test_process_message_ok(conn, logs, fake_gmail_calls, isolated):
    fake_gmail_calls["paths"] = [Path("a.pdf"), Path("b.pdf")]
    handled = []
    ingest.process_message("svc", conn, "msg-1", lambda c, p, m: handled.append((p, m)))
    assert fake_gmail_calls["downloads"] == [("msg-1", str(isolated.tmp / "raw"))]
    assert handled == [(Path("a.pdf"), "msg-1"), (Path("b.pdf"), "msg-1")]
    assert email_row(conn)[2:] == ("ok", None)
    assert messages(logs) == ["processing: Your statement"]


def test_process_message_without_pdf(conn, fake_gmail_calls):
    ingest.process_message("svc", conn, "msg-1", lambda *a: pytest.fail("not called"))
    assert email_row(conn)[2:] == ("skipped", "no PDF attachment")


def test_process_message_failure_is_recorded_and_logged(conn, logs, fake_gmail_calls):
    fake_gmail_calls["paths"] = [Path("a.pdf")]

    def boom(*args):
        raise ValueError("balance mismatch at row 7")

    ingest.process_message("svc", conn, "msg-1", boom)
    assert email_row(conn)[2:] == ("failed", "ValueError: balance mismatch at row 7")
    assert (
        messages(logs)[-1]
        == "  failed, marked as failed (delete its processed_emails row to retry)"
    )


def test_process_message_download_failure(conn, fake_gmail_calls):
    fake_gmail_calls["download_error"] = OSError("network down")
    ingest.process_message("svc", conn, "msg-1", lambda *a: None)
    assert email_row(conn)[2:] == ("failed", "OSError: network down")


# ------------------------------------------------------------ check_once


@pytest.fixture
def fake_check(monkeypatch):
    state = {
        "interactive": [],
        "searches": [],
        "processed": [],
        "results": {},
        "prices": 3,
        "gold": None,
    }

    class NotATerminal:
        def isatty(self):
            return False

    monkeypatch.setattr(sys, "stdin", NotATerminal())
    monkeypatch.setattr(
        gmail_client,
        "get_service",
        lambda interactive: state["interactive"].append(interactive) or "svc",
    )

    def search(service, query, max_results):
        state["searches"].append((query, max_results))
        return state["results"].get(query, [])

    def update_prices(conn):
        if isinstance(state["prices"], Exception):
            raise state["prices"]
        return state["prices"]

    def update_gold_rate():
        if isinstance(state["gold"], Exception):
            raise state["gold"]
        return state["gold"]

    monkeypatch.setattr(gmail_client, "search", search)
    monkeypatch.setattr(
        ingest,
        "process_message",
        lambda svc, conn, mid, handler: state["processed"].append((mid, handler.__name__)),
    )
    monkeypatch.setattr(ingest, "update_prices", update_prices)
    monkeypatch.setattr(ingest, "update_gold_rate", update_gold_rate)
    return state


def test_check_once(conn, logs, fake_check):
    fake_check["results"] = {
        gmail_client.DEFAULT_QUERY: ["new2", "done", "new1"],
        config.DEFAULT_CAS_QUERY: ["cas1"],
    }
    fake_check["gold"] = {"purity": "999", "as_of": "2024-03-22", "session": "PM"}
    ingest.record(conn, dict(SUMMARY, id="done"), "ok")

    ingest.check_once(conn)

    assert fake_check["interactive"] == [False]
    assert fake_check["searches"] == [
        (gmail_client.DEFAULT_QUERY, 50),
        (config.DEFAULT_CAS_QUERY, 50),
    ]
    assert fake_check["processed"] == [
        ("new1", "handle_bank_pdf"),
        ("new2", "handle_bank_pdf"),
        ("cas1", "handle_cas_pdf"),
    ]  # oldest first
    assert messages(logs) == [
        "found 3 statement emails, 2 new",
        "found 1 CAS emails, 1 new",
        "fund prices updated: 3 fund(s)",
        "gold rate updated: IBJA 999, 2024-03-22 PM",
    ]


def test_check_once_custom_cas_query_and_no_gold(conn, logs, fake_check, monkeypatch):
    monkeypatch.setenv("CAS_QUERY", "from:cas@example.com")
    ingest.check_once(conn)
    assert fake_check["searches"][1] == ("from:cas@example.com", 50)
    assert "gold rate updated" not in " ".join(messages(logs))


def test_check_once_price_failures_are_only_warnings(conn, logs, fake_check):
    fake_check["prices"] = OSError("AMFI down")
    fake_check["gold"] = OSError("IBJA down")
    ingest.check_once(conn)
    warnings = [r.getMessage() for r in logs.records if r.levelno == logging.WARNING]
    assert warnings == [
        "couldn't fetch fund prices: AMFI down",
        "couldn't fetch the gold rate: IBJA down",
    ]


# ------------------------------------------------------------------ main


@pytest.fixture
def no_dotenv(monkeypatch):
    """main() loads .env: keep the real .env out of tests."""
    monkeypatch.setattr(config, "load_env", lambda: None)


def test_main_once_creates_db_and_survives_failure(isolated, logs, no_dotenv, monkeypatch):
    calls = []

    def failing_check(conn):
        calls.append(conn)
        raise RuntimeError("Gmail login needed: run `ft-poll --once` once to log in")

    monkeypatch.setattr(sys, "argv", ["main.py", "--once"])
    monkeypatch.setattr(poll, "check_once", failing_check)
    monkeypatch.setattr(poll.time, "sleep", lambda s: pytest.fail("--once must not sleep"))
    poll.main()
    assert len(calls) == 1
    assert "check failed, will try again next time" in messages(logs)
    tables = {r[0] for r in calls[0].execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {
        "processed_emails",
        "statements",
        "transactions",
        "cas_statements",
        "holdings",
        "nav_prices",
    } <= tables


class StopLoop(Exception):
    pass


def test_main_loop_sleeps_poll_interval(isolated, logs, no_dotenv, monkeypatch):
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        raise StopLoop

    monkeypatch.setattr(sys, "argv", ["main.py"])
    monkeypatch.setattr(poll, "check_once", lambda conn: None)
    monkeypatch.setattr(poll.time, "sleep", sleep)
    with pytest.raises(StopLoop):
        poll.main()
    assert slept == [86400]  # POLL_INTERVAL defaults to 1d
    assert "next check in 1d" in messages(logs)


def test_main_bad_interval_stops_before_anything(isolated, no_dotenv, monkeypatch):
    monkeypatch.setenv("POLL_INTERVAL", "often")
    monkeypatch.setattr(sys, "argv", ["main.py", "--once"])
    monkeypatch.setattr(poll, "check_once", lambda conn: pytest.fail("must not run"))
    with pytest.raises(ValueError):
        poll.main()


def test_main_without_db_path_uses_default(isolated, no_dotenv, monkeypatch, tmp_path):
    # Changed (fix-later 2): a missing DB_PATH used to crash with a bare
    # KeyError; now ft-poll uses data/finance.db, the same default as ft-web.
    monkeypatch.delenv("DB_PATH")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["main.py", "--once"])
    seen = []
    monkeypatch.setattr(poll, "check_once", seen.append)
    poll.main()
    assert len(seen) == 1
    assert (tmp_path / "data" / "finance.db").exists()
