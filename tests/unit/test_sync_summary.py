"""The SYNC summary is read from main.py's log text. Lock both sides.

1. Exact sample log lines (as main.py prints them) -> read_sync_output.
2. Contract: run main.py's real code, capture what it logs in main.py's own
   format, and read that back. If a message in main.py or the Gmail client
   changes wording, these fail.

All data here is made up.
"""

import io
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fakes import sample_cas, sample_statement

from finance_tracker import config
from finance_tracker.cli import poll
from finance_tracker.gmail import client as gmail_client
from finance_tracker.services import ingest
from finance_tracker.services.sync import read_sync_output
from finance_tracker.storage import db, holdings

# ------------------------------------------------- 1. exact sample lines

SUCCESS = """\
2024-03-22 10:00:00,001 INFO found 2 statement emails, 2 new
2024-03-22 10:00:01,000 INFO processing: Your statement for March
2024-03-22 10:00:02,000 INFO   m1_Statement.pdf: 4 new transactions, 1 names improved
2024-03-22 10:00:03,000 INFO processing: Your statement for April
2024-03-22 10:00:04,000 INFO   m2_Statement.pdf: 7 new transactions, 0 names improved
2024-03-22 10:00:05,000 INFO found 1 CAS emails, 1 new
2024-03-22 10:00:06,000 INFO processing: Consolidated Account Statement
2024-03-22 10:00:07,000 INFO   m3_CAS.pdf: CAMS CAS as of 2024-03-31, 2 holdings
2024-03-22 10:00:08,000 INFO fund prices updated: 2 fund(s)
2024-03-22 10:00:09,000 INFO gold rate updated: IBJA 999, 2024-03-22 PM
"""


def test_success():
    assert read_sync_output(SUCCESS, 0) == {
        "status": "ok",
        "emails_new": 3,
        "cas_new": 1,
        "txns_new": 11,
        "emails_failed": 0,
        "log": [
            "found 2 statement emails, 2 new",
            "processing: Your statement for March",
            "m1_Statement.pdf: 4 new transactions, 1 names improved",
            "processing: Your statement for April",
            "m2_Statement.pdf: 7 new transactions, 0 names improved",
            "found 1 CAS emails, 1 new",
            "processing: Consolidated Account Statement",
            "m3_CAS.pdf: CAMS CAS as of 2024-03-31, 2 holdings",
            "fund prices updated: 2 fund(s)",
            "gold rate updated: IBJA 999, 2024-03-22 PM",
        ],
    }


def test_nothing_new():
    out = read_sync_output(
        "2024-03-22 10:00:00,001 INFO found 5 statement emails, 0 new\n"
        "2024-03-22 10:00:01,000 INFO found 2 CAS emails, 0 new\n"
        "2024-03-22 10:00:02,000 WARNING couldn't fetch fund prices: <urlopen error offline>\n"
        "2024-03-22 10:00:03,000 WARNING couldn't fetch the gold rate: <urlopen error offline>\n",
        0,
    )
    assert out == {
        "status": "ok",
        "emails_new": 0,
        "cas_new": 0,
        "txns_new": 0,
        "emails_failed": 0,
        "log": [
            "found 5 statement emails, 0 new",
            "found 2 CAS emails, 0 new",
            "couldn't fetch fund prices: <urlopen error offline>",
            "couldn't fetch the gold rate: <urlopen error offline>",
        ],
    }


FAILED_EMAILS = """\
2024-03-22 10:00:00,001 INFO found 3 statement emails, 2 new
2024-03-22 10:00:01,000 INFO processing: Your statement for March
2024-03-22 10:00:02,000 ERROR   failed, marked as failed (delete its processed_emails row to retry)
Traceback (most recent call last):
  File "main.py", line 67, in process_message
    handler(conn, path, message_id)
ValueError: balance mismatch at row 7
2024-03-22 10:00:03,000 INFO processing: Your statement for April
2024-03-22 10:00:04,000 ERROR   failed, marked as failed (delete its processed_emails row to retry)
Traceback (most recent call last):
ValueError: wrong password
2024-03-22 10:00:05,000 INFO found 0 CAS emails, 0 new
"""


def test_failed_emails():
    # a failed email doesn't fail the sync: the others still went through
    assert read_sync_output(FAILED_EMAILS, 0) == {
        "status": "ok",
        "emails_new": 2,
        "cas_new": 0,
        "txns_new": 0,
        "emails_failed": 2,
        "log": [
            "found 3 statement emails, 2 new",
            "processing: Your statement for March",
            "failed, marked as failed (delete its processed_emails row to retry)",
            "processing: Your statement for April",
            "failed, marked as failed (delete its processed_emails row to retry)",
            "found 0 CAS emails, 0 new",
        ],
    }


LOGIN_NEEDED = """\
2024-03-22 10:00:00,001 ERROR check failed, will try again next time
Traceback (most recent call last):
  File "main.py", line 114, in main
    check_once(conn)
RuntimeError: Gmail login needed: run `ft-poll --once` once to log in
"""


@pytest.mark.parametrize("returncode", [0, 1])
def test_login_needed(returncode):
    assert read_sync_output(LOGIN_NEEDED, returncode) == {"status": "login_needed"}


CHECK_FAILED = """\
2024-03-22 10:00:00,001 ERROR check failed, will try again next time
Traceback (most recent call last):
OSError: [Errno 101] Network is unreachable
"""


def test_check_failed_is_an_error():
    assert read_sync_output(CHECK_FAILED, 0) == {
        "status": "error",
        "emails_new": 0,
        "cas_new": 0,
        "txns_new": 0,
        "emails_failed": 0,
        "log": ["check failed, will try again next time"],
    }


def test_crash_shows_last_five_lines():
    crash = (
        "Traceback (most recent call last):\n"
        + "".join(f"  line {i}\n" for i in range(6))
        + "KeyError: 'DB_PATH'\n"
    )
    out = read_sync_output(crash, 1)
    assert out["status"] == "error"
    # only the whole text is stripped, not each line (today's behaviour)
    assert out["log"] == ["  line 2", "  line 3", "  line 4", "  line 5", "KeyError: 'DB_PATH'"]


# ------------------------------------- 2. contract with main.py's real logs


@pytest.fixture
def main_log(monkeypatch):
    """Capture the 'finance' logger in the exact format main() sets up."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log = logging.getLogger("finance")
    old_level = log.level
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: False))  # like SYNC
    yield stream
    log.removeHandler(handler)
    log.setLevel(old_level)


@pytest.fixture
def fake_gmail(monkeypatch):
    """One bank email (m1) and one CAS email (m2)."""
    monkeypatch.setattr(gmail_client, "get_service", lambda interactive: "svc")

    def search(service, query, max_results):
        return ["m1"] if query == gmail_client.DEFAULT_QUERY else ["m2"]

    monkeypatch.setattr(gmail_client, "search", search)
    monkeypatch.setattr(
        gmail_client,
        "get_summary",
        lambda s, mid: {"id": mid, "date": "d", "subject": f"Email {mid}"},
    )
    monkeypatch.setattr(gmail_client, "download_pdfs", lambda s, mid, dest: [Path(f"{mid}_a.pdf")])
    monkeypatch.setenv("STATEMENT_PASSWORD", "fake")
    monkeypatch.setattr(ingest, "update_prices", lambda conn: 2)
    monkeypatch.setattr(ingest, "update_gold_rate", lambda: None)


def counts(out):
    return out["status"], out["emails_new"], out["txns_new"], out["cas_new"], out["emails_failed"]


def run_check(db_path):
    conn = db.connect(db_path)
    holdings.ensure_schema(conn)
    try:
        ingest.check_once(conn)
    finally:
        conn.close()


def test_contract_success(isolated, main_log, fake_gmail, monkeypatch):
    monkeypatch.setattr(ingest, "parse_statement", lambda path, pw: sample_statement())
    monkeypatch.setattr(ingest, "parse_cas", lambda path, pws: sample_cas())
    run_check(isolated.db_path)
    out = read_sync_output(main_log.getvalue(), 0)
    assert counts(out) == ("ok", 2, 4, 1, 0)
    assert out["log"][-1] == "fund prices updated: 2 fund(s)"


def test_contract_failed_email(isolated, main_log, fake_gmail, monkeypatch):
    def broken(path, pw):
        raise ValueError("balance mismatch at row 7")

    monkeypatch.setattr(ingest, "parse_statement", broken)
    monkeypatch.setattr(ingest, "parse_cas", lambda path, pws: sample_cas())
    run_check(isolated.db_path)
    out = read_sync_output(main_log.getvalue(), 0)
    assert counts(out) == ("ok", 2, 0, 1, 1)


def test_contract_login_needed(isolated, main_log, monkeypatch):
    """No saved token, run unattended: the real Gmail client and real main()."""
    monkeypatch.chdir(isolated.tmp)  # the token path is relative: no credentials/ here
    monkeypatch.setattr(config, "load_env", lambda: None)
    monkeypatch.setattr(sys, "argv", ["main.py", "--once"])
    poll.main()
    text = main_log.getvalue()
    assert "check failed, will try again next time" in text
    assert read_sync_output(text, 0) == {"status": "login_needed"}
