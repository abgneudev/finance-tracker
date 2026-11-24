"""Characterization tests for the web app (ft-web): business logic, sync log reading, and the HTTP API."""

import http.client
import io
import json
import logging
import re
import subprocess
import sys
import threading
import time
from decimal import Decimal
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from fakes import sample_cas, sample_statement, statement, txn

from finance_tracker.gmail import client as gmail_client
from finance_tracker.market import ibja
from finance_tracker.services import cashflow, gold, ingest, portfolio, stamp, sync
from finance_tracker.services import categorize as cats
from finance_tracker.storage import db, holdings
from finance_tracker.web import app_mode, guards, routes

# ------------------------------------------------------------- test data


def fill_db(path):
    """Two accounts and a CAS, all made up."""
    conn = db.connect(path)
    holdings.ensure_schema(conn)
    db.save_statement(conn, sample_statement(), "a.pdf")
    db.save_statement(
        conn,
        statement(
            [
                txn(
                    1,
                    "2024-03-10",
                    500000,
                    credit=500000,
                    counterparty=None,
                    description="NEFT/UNNAMED",
                ),
                txn(2, "2024-03-11", 499000, debit=1000, counterparty=None, description="ATM/CASH"),
            ],
            account_last4="8765",
            start="2024-03-01",
            end="2024-03-31",
            opening=0,
        ),
        "b.pdf",
    )
    holdings.save_cas(conn, sample_cas(), "cas.pdf")
    with conn:
        conn.execute("INSERT INTO nav_prices VALUES ('100001', '2024-04-05', '131.00')")
        conn.execute("INSERT INTO processed_emails (message_id, status) VALUES ('m1', 'ok')")
    conn.close()


# ------------------------------------------------------------ constants


def test_server_settings():
    assert guards.ALLOWED_HOSTS == {f"localhost:{guards.PORT}", f"127.0.0.1:{guards.PORT}"}
    assert (app_mode.IDLE_LIMIT, app_mode.BYE_GRACE) == (300, 10)
    assert (
        routes.PAGE
        == Path(__file__).resolve().parents[2]
        / "src"
        / "finance_tracker"
        / "web"
        / "static"
        / "index.html"
    )


def run_server_main(monkeypatch, tmp_path, env_text):
    """ft-web's main() with a made-up .env and no real server: returns the port it bound."""
    from finance_tracker import config
    from finance_tracker.web import server

    env_file = tmp_path / ".env"
    env_file.write_text(env_text)
    monkeypatch.setattr(config, "ENV_FILE", env_file)
    monkeypatch.setattr(guards, "PORT", guards.PORT)  # restored after the test
    monkeypatch.setattr(guards, "ALLOWED_HOSTS", guards.ALLOWED_HOSTS)
    monkeypatch.setattr(server, "refresh_prices_in_background", lambda: None)
    bound = []

    class FakeServer:
        def __init__(self, address, handler):
            bound.append(address)

        def serve_forever(self):
            pass

    monkeypatch.setattr(server, "ThreadingHTTPServer", FakeServer)
    server.main(["ft-web"])
    return bound[0][1]


# Changed (fix-later 5): WEB_PORT in .env used to be ignored (read before .env
# was loaded); now it counts. No WEB_PORT anywhere still means 8000.
def test_web_port_default_is_8000(isolated, monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_PORT", "1")
    monkeypatch.delenv("WEB_PORT")  # recorded, so the test leaves no trace
    assert run_server_main(monkeypatch, tmp_path, "") == 8000
    assert guards.PORT == 8000
    assert guards.ALLOWED_HOSTS == {"localhost:8000", "127.0.0.1:8000"}


def test_web_port_from_dotenv(isolated, monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_PORT", "1")
    monkeypatch.delenv("WEB_PORT")
    assert run_server_main(monkeypatch, tmp_path, "WEB_PORT=8123\n") == 8123
    assert guards.ALLOWED_HOSTS == {"localhost:8123", "127.0.0.1:8123"}


def test_web_port_environment_beats_dotenv(isolated, monkeypatch, tmp_path):
    monkeypatch.setenv("WEB_PORT", "8124")
    assert run_server_main(monkeypatch, tmp_path, "WEB_PORT=8123\n") == 8124


def test_db_path_default(monkeypatch):
    monkeypatch.delenv("DB_PATH")
    assert stamp.db_path() == Path("data/finance.db")


# ---------------------------------------------------------------- stamp


def test_db_stamp_changes_with_any_watched_file(isolated):
    assert stamp.db_stamp() == "0-0-0-0"
    fill_db(isolated.db_path)
    first = stamp.db_stamp()
    assert first.split("-")[0] != "0"
    time.sleep(0.01)
    cats.set_category("fun", key="k")
    assert stamp.db_stamp() != first
    assert stamp.db_stamp().split("-")[3] != "0"


# ------------------------------------------------------------- category


@pytest.mark.parametrize(
    "kind, fund_type, name, expected",
    [
        ("equity", None, "EXAMPLE LTD", "STOCKS"),
        ("bond", None, "Example Bond", "BONDS"),
        ("mf", "DEBT", "Example Liquid Fund", "LIQUID"),
        ("mf", "EQUITY", "Example Bluechip Fund", "EQUITY"),
        ("mf", "hybrid", "Example Balanced Fund", "HYBRID"),
        ("mf", None, None, "OTHER"),
    ],
)
def test_asset_category(kind, fund_type, name, expected):
    assert portfolio.category(kind, fund_type, name) == expected


# ------------------------------------------------------------ cash split


def entry(category, debit=0, credit=0):
    return {"category": category, "debit": debit, "credit": credit}


def test_cash_split():
    ledger = [
        entry("food", debit=10000),
        entry("food", credit=2000),
        entry("groceries", debit=5000),
        entry("income", credit=100000),
        entry("income", debit=1000),
        entry("invest", debit=50000),
        entry("transfer", credit=3000),
        entry("card", debit=4000),
        entry("ignore", credit=500),
        entry("loan", credit=200000),
        entry("repay", debit=7000),
        entry(None, debit=300),
        entry(None, credit=700),
    ]
    assert cashflow.cash_split(ledger) == {
        "split": {
            "income": 99000,
            "spend": 13000,
            "invest": 50000,
            "transfer": 1000,
            "ignore": -500,
            "loan": -193000,
            "unsorted_out": 300,
            "unsorted_in": 700,
        },
        "by_cat": [{"id": "food", "total": 8000}, {"id": "groceries", "total": 5000}],
        "review": 2,
    }


def test_cash_split_empty():
    assert cashflow.cash_split([]) == {
        "split": {
            "income": 0,
            "spend": 0,
            "invest": 0,
            "transfer": 0,
            "ignore": 0,
            "loan": 0,
            "unsorted_out": 0,
            "unsorted_in": 0,
        },
        "by_cat": [],
        "review": 0,
    }


def test_categorized_ledger(isolated):
    rows = [
        ("2024-03-03", "SUNRISE RESTAURANT", 10000, 0, 90000, "4321", "400000000001", "POS/X"),
        ("2024-03-05", "SUNRISE RESTAURANT", 0, 10000, 95000, "4321", "400000000001", "POS/X"),
        ("2024-03-06", "ASHA VERMA", 500000, 0, 1, "4321", None, "UPI/x"),
    ]
    cats.set_category("family", payee="asha verma")
    assert cashflow.categorized_ledger(rows, frozenset({"400000000001"})) == [
        {
            "date": "2024-03-03",
            "payee": "SUNRISE RESTAURANT",
            "debit": 10000,
            "credit": 0,
            "balance": 90000,
            "key": "4321|2024-03-03|10000|0|90000|400000000001",
            "category": "food",
            "source": "auto",
        },
        {
            "date": "2024-03-05",
            "payee": "SUNRISE RESTAURANT",
            "debit": 0,
            "credit": 10000,
            "balance": 95000,
            "key": "4321|2024-03-05|0|10000|95000|400000000001",
            "category": "ignore",
            "source": "auto",
        },
        {
            "date": "2024-03-06",
            "payee": "ASHA VERMA",
            "debit": 500000,
            "credit": 0,
            "balance": 1,
            "key": "4321|2024-03-06|500000|0|1|",
            "category": "family",
            "source": "you",
        },
    ]


# --------------------------------------------------------------- summary


def test_summary_missing_db(isolated):
    with pytest.raises(FileNotFoundError):
        cashflow.summary()


def test_summary_empty_db(isolated):
    db.connect(isolated.db_path).close()
    out = cashflow.summary()
    assert {k: v for k, v in out.items() if k != "stamp"} == {
        "months": [],
        "accounts": [],
        "sync": {"ok": 0, "failed": 0, "skipped": 0, "last": None},
        "month": None,
        # Changed (fix-later 3): an empty DB used to have no "categories" key;
        # now it is always there, so the page can rely on it.
        "categories": cats.catalogue(),
    }


def test_summary_latest_month(isolated):
    fill_db(isolated.db_path)
    out = cashflow.summary()
    assert out["months"] == ["2024-02", "2024-03"]
    assert out["accounts"] == [
        {"bank": "ICICI", "last4": "4321", "balance": 95000, "as_of": "2024-03-31"},
        {"bank": "ICICI", "last4": "8765", "balance": 499000, "as_of": "2024-03-31"},
    ]
    assert out["sync"]["ok"] == 1 and out["sync"]["failed"] == 0
    assert out["categories"] == cats.catalogue()
    m = out["month"]
    assert (m["id"], m["in"], m["out"], m["count"]) == ("2024-03", 510000, 16000, 5)
    # balances follow the account with the biggest balance (8765), from the 1st
    assert m["balances"] == [500000] * 10 + [499000]
    assert [(e["date"], e["payee"], e["category"], e["source"]) for e in m["ledger"]] == [
        ("2024-03-11", "ATM/CASH", None, None),
        ("2024-03-10", "NEFT/UNNAMED", "income", "auto"),
        ("2024-03-05", "SUNRISE RESTAURANT", "ignore", "auto"),
        ("2024-03-03", "GREENLEAF SUPERMARKET", "groceries", "auto"),
        ("2024-03-03", "SUNRISE RESTAURANT", "food", "auto"),
    ]
    assert m["split"] == {
        "income": 500000,
        "spend": 15000,
        "invest": 0,
        "transfer": 0,
        "ignore": -10000,
        "loan": 0,
        "unsorted_out": 1000,
        "unsorted_in": 0,
    }
    assert m["by_cat"] == [{"id": "food", "total": 10000}, {"id": "groceries", "total": 5000}]
    assert m["review"] == 1


def test_summary_month_choice(isolated):
    fill_db(isolated.db_path)
    assert cashflow.summary("2024-02")["month"]["count"] == 1
    assert cashflow.summary("2023-01")["month"]["id"] == "2024-03"  # unknown month: the latest
    everything = cashflow.summary("all")["month"]
    assert (everything["id"], everything["count"], len(everything["ledger"])) == ("all", 6, 6)


# ------------------------------------------------------------- portfolio


def test_portfolio_missing_db(isolated):
    out = portfolio.portfolio()
    assert {k: v for k, v in out.items() if k != "stamp"} == {
        "net_worth": 0,
        "parts": [{"label": "BANK", "value": 0}],
        "cash": [],
        "cas": None,
        "holdings": [],
        "gold": {
            "lots": [],
            "grams": "0",
            "paid": 0,
            "value": 0,
            "rate": None,
            "purity": "999",
            "purities": ibja.GOLD_PURITIES,
        },
    }


def test_portfolio(isolated):
    fill_db(isolated.db_path)
    gold.add_gold("2024-03-01", "10.5", "60000")
    gold.add_gold("2024-03-02", "2", "12000")
    gold.set_gold_rate("6000", as_of="2024-03-22")
    out = portfolio.portfolio()
    assert out["cas"] == {"source": "CAMS", "as_of": "2024-03-31"}
    assert out["holdings"] == [
        {
            "kind": "mf",
            "name": "Example Liquid Fund - Direct Growth",
            "category": "LIQUID",
            "quantity": "2.500",
            "cost": 500000,
            "value": 525000,
            "price": "2100.00",
            "price_date": "2024-03-31",
            "live": False,
        },
        {
            "kind": "mf",
            "name": "Example Bluechip Fund - Direct Growth",
            "category": "EQUITY",
            "quantity": "10.000",
            "cost": 100000,
            "value": 131000,
            "price": "131.00",
            "price_date": "2024-04-05",
            "live": True,
        },  # revalued with the newer NAV
    ]
    assert out["cash"] == [
        {"label": "ICICI ••4321", "value": 95000, "as_of": "2024-03-31"},
        {"label": "ICICI ••8765", "value": 499000, "as_of": "2024-03-31"},
    ]
    gold_out = out["gold"]
    assert (gold_out["grams"], gold_out["paid"], gold_out["value"]) == ("12.5", 7200000, 7500000)
    assert [lot["value"] for lot in gold_out["lots"]] == [6300000, 1200000]
    assert out["parts"] == [
        {"label": "BANK", "value": 594000},
        {"label": "GOLD", "value": 7500000},
        {"label": "LIQUID", "value": 525000},
        {"label": "EQUITY", "value": 131000},
    ]
    assert out["net_worth"] == 8750000


def test_portfolio_gold_without_rate_uses_price_paid(isolated):
    gold.add_gold("2024-03-01", "1", "5000")
    gold_out = portfolio.portfolio()["gold"]
    assert (gold_out["value"], gold_out["lots"][0]["value"], gold_out["rate"]) == (
        500000,
        500000,
        None,
    )


def test_portfolio_value_rounding():
    # same formula as portfolio(): units x NAV, in paise, rounded half-even
    assert int((Decimal("3.333") * Decimal("10.005") * 100).quantize(Decimal(1))) == 3335


# ------------------------------------------------------------ gold_action


def test_gold_action_add_with_rate(isolated):
    gold.set_gold_rate("6000")
    assert (
        portfolio.gold_action("add", {"date": "2024-03-01", "grams": "1", "paid": "6000"}) is None
    )
    assert len(gold.load_assets()["gold_lots"]) == 1


def test_gold_action_first_add_fetches_rate_and_warns_offline(isolated):
    warning = portfolio.gold_action(
        "add", {"date": "2024-03-01", "grams": "1", "paid": "6000", "note": "n"}
    )
    assert warning == "couldn't reach IBJA (OSError). Set a rate yourself below."
    assert gold.load_assets()["gold_lots"][0]["note"] == "n"


def test_gold_action_other_actions(isolated):
    gold.add_gold("2024-03-01", "1", "100")
    assert portfolio.gold_action("rate", {"rate": "6100"}) is None
    assert gold.load_assets()["gold_rate"]["per_gram"] == 610000
    assert portfolio.gold_action("purity", {"purity": 916}).startswith("couldn't reach IBJA")
    assert gold.load_assets()["gold_purity"] == "916"
    assert portfolio.gold_action("refresh", {}).startswith("couldn't reach IBJA")
    assert portfolio.gold_action("delete", {"id": 1}) is None
    assert gold.load_assets()["gold_lots"] == []
    with pytest.raises(ValueError, match="unknown gold action"):
        portfolio.gold_action("melt", {})
    with pytest.raises(KeyError):
        portfolio.gold_action("add", {"date": "2024-03-01"})


# ---------------------------------------------------------- run_sync


def fake_run(monkeypatch, stdout="", stderr="", returncode=0):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

    monkeypatch.setattr(subprocess, "run", run)
    return calls


SYNC_OUTPUT = """\
2024-03-22 10:00:00,001 INFO found 3 statement emails, 2 new
2024-03-22 10:00:01,000 INFO processing: Statement one
2024-03-22 10:00:02,000 INFO   a.pdf: 4 new transactions, 1 names improved
2024-03-22 10:00:03,000 INFO processing: Statement two
2024-03-22 10:00:03,500 ERROR   failed, marked as failed (delete its processed_emails row to retry)
Traceback (most recent call last):
ValueError: balance mismatch at row 7
2024-03-22 10:00:04,000 INFO found 1 CAS emails, 1 new
2024-03-22 10:00:05,000 INFO   c.pdf: CAMS CAS as of 2024-03-31, 2 holdings
2024-03-22 10:00:06,000 WARNING couldn't fetch fund prices: down
"""


def test_run_sync_summarises_main_output(monkeypatch):
    calls = fake_run(monkeypatch, stderr=SYNC_OUTPUT)
    assert sync.run_sync() == {
        "status": "ok",
        "emails_new": 3,
        "cas_new": 1,
        "txns_new": 4,
        "emails_failed": 1,
        "log": [
            "found 3 statement emails, 2 new",
            "processing: Statement one",
            "a.pdf: 4 new transactions, 1 names improved",
            "processing: Statement two",
            "failed, marked as failed (delete its processed_emails row to retry)",
            "found 1 CAS emails, 1 new",
            "c.pdf: CAMS CAS as of 2024-03-31, 2 holdings",
            "couldn't fetch fund prices: down",
        ],
    }
    ((cmd, kwargs),) = calls
    assert cmd == [sys.executable, "-m", "finance_tracker.cli.poll", "--once"]
    assert kwargs == {
        "cwd": sync.HERE,
        "stdin": subprocess.DEVNULL,
        "capture_output": True,
        "text": True,
        "timeout": 600,
    }


def test_run_sync_login_needed(monkeypatch):
    fake_run(
        monkeypatch, stderr="... ERROR check failed\nRuntimeError: Gmail login needed: run ..."
    )
    assert sync.run_sync() == {"status": "login_needed"}


@pytest.mark.parametrize(
    "output, returncode",
    [
        ("2024-03-22 10:00:00,001 ERROR check failed, will try again next time\n", 0),
        ("2024-03-22 10:00:00,001 INFO found 0 statement emails, 0 new\n", 1),
    ],
)
def test_run_sync_error(monkeypatch, output, returncode):
    fake_run(monkeypatch, stderr=output, returncode=returncode)
    assert sync.run_sync()["status"] == "error"


def test_run_sync_without_log_lines_shows_last_five(monkeypatch):
    fake_run(monkeypatch, stdout="\n".join(f"line {i}" for i in range(8)), returncode=1)
    out = sync.run_sync()
    assert out["log"] == ["line 3", "line 4", "line 5", "line 6", "line 7"]
    assert (out["emails_new"], out["txns_new"]) == (0, 0)


def test_run_sync_reads_what_main_really_logs(isolated, monkeypatch):
    """Contract: format main's real log output the way main() does, feed it to run_sync."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log = logging.getLogger("finance")
    log.addHandler(handler)
    old_level = log.level
    log.setLevel(logging.INFO)
    try:
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: False))
        monkeypatch.setattr(gmail_client, "get_service", lambda interactive: "svc")
        monkeypatch.setattr(
            gmail_client,
            "search",
            lambda s, query, max_results: ["m1"] if query == gmail_client.DEFAULT_QUERY else [],
        )
        monkeypatch.setattr(
            gmail_client,
            "get_summary",
            lambda s, mid: {"id": mid, "date": "d", "subject": "Statement"},
        )
        monkeypatch.setattr(gmail_client, "download_pdfs", lambda s, mid, dest: [Path("m1_a.pdf")])
        monkeypatch.setenv("STATEMENT_PASSWORD", "fake")
        monkeypatch.setattr(ingest, "parse_statement", lambda path, pw: sample_statement())
        monkeypatch.setattr(ingest, "update_prices", lambda conn: 0)
        monkeypatch.setattr(ingest, "update_gold_rate", lambda: None)
        conn = db.connect(isolated.db_path)
        holdings.ensure_schema(conn)
        ingest.check_once(conn)
        conn.close()
    finally:
        log.removeHandler(handler)
        log.setLevel(old_level)

    fake_run(monkeypatch, stderr=stream.getvalue())
    out = sync.run_sync()
    assert (
        out["status"],
        out["emails_new"],
        out["txns_new"],
        out["cas_new"],
        out["emails_failed"],
    ) == ("ok", 1, 4, 0, 0)


# ------------------------------------------------- background + login


def test_refresh_prices_in_background(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: calls.append((cmd, kw)))
    sync.refresh_prices_in_background()
    assert calls == [
        (
            [sys.executable, "-m", "finance_tracker.cli.investments", "--prices"],
            {
                "cwd": sync.HERE,
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            },
        )
    ]


def test_start_login_builds_google_link(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "fake-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "fake-secret")
    monkeypatch.setattr(routes, "LOGIN", {})
    url = routes.start_login()
    assert url.startswith("https://accounts.google.com/o/oauth2/auth?")
    for part in (
        "client_id=fake-client-id.apps.googleusercontent.com",
        "access_type=offline",
        "prompt=consent",
        "gmail.readonly",
        f"redirect_uri=http%3A%2F%2Flocalhost%3A{guards.PORT}%2F",
    ):
        assert part in url
    assert "flow" in routes.LOGIN


def test_finish_login_saves_token(isolated, monkeypatch):
    seen = []
    flow = SimpleNamespace(
        fetch_token=lambda authorization_response: seen.append(authorization_response),
        credentials=SimpleNamespace(to_json=lambda: '{"token": "fake"}'),
    )
    monkeypatch.setattr(routes, "HERE", isolated.tmp)
    monkeypatch.setattr(routes, "LOGIN", {"flow": flow})
    routes.finish_login("/?code=abc&scope=x")
    assert seen == [f"https://localhost:{guards.PORT}/?code=abc&scope=x"]
    token = isolated.tmp / "credentials" / "token.json"
    assert token.read_text() == '{"token": "fake"}'
    assert (token.stat().st_mode & 0o777) == 0o600
    assert routes.LOGIN == {}


def test_finish_login_without_flow(monkeypatch):
    monkeypatch.setattr(routes, "LOGIN", {})
    with pytest.raises(RuntimeError, match="no login in progress, press SYNC again"):
        routes.finish_login("/?code=abc")


# -------------------------------------------------------------- watchdog


@pytest.fixture
def clock(monkeypatch):
    state = {"now": 1_000_000.0, "sleeps": 0, "on_sleep": None}

    def sleep(seconds):
        assert seconds == 2
        state["sleeps"] += 1
        state["now"] += seconds
        if state["on_sleep"]:
            state["on_sleep"](state)
        if state["sleeps"] > 50:
            raise AssertionError("watchdog never stopped")

    monkeypatch.setattr(app_mode.time, "time", lambda: state["now"])
    monkeypatch.setattr(app_mode.time, "sleep", sleep)
    return state


class FakeServer:
    def __init__(self):
        self.stopped = 0

    def shutdown(self):
        self.stopped += 1


def test_watchdog_stops_after_window_closed(clock, monkeypatch):
    now = clock["now"]
    monkeypatch.setattr(app_mode, "ACTIVITY", {"last": now, "bye": now - 9, "hold_until": 0})
    server = FakeServer()
    app_mode.watchdog(server)
    assert server.stopped == 1
    assert clock["sleeps"] == 1  # 9s + 2s > 10s grace


def test_watchdog_stops_when_idle(clock, monkeypatch):
    monkeypatch.setattr(
        app_mode, "ACTIVITY", {"last": clock["now"] - 299, "bye": None, "hold_until": 0}
    )
    server = FakeServer()
    app_mode.watchdog(server)
    assert (server.stopped, clock["sleeps"]) == (1, 1)


def test_watchdog_waits_during_sync_and_login(clock, monkeypatch):
    now = clock["now"]
    monkeypatch.setattr(
        app_mode, "ACTIVITY", {"last": now - 1000, "bye": None, "hold_until": now + 5}
    )
    server = FakeServer()
    app_mode.watchdog(server)
    assert clock["sleeps"] == 3  # held until the login window passed

    clock["sleeps"] = 0
    app_mode.SYNC_LOCK.acquire()
    clock["on_sleep"] = lambda st: st["sleeps"] == 4 and app_mode.SYNC_LOCK.release()
    try:
        app_mode.watchdog(server)
    finally:
        if app_mode.SYNC_LOCK.locked():
            app_mode.SYNC_LOCK.release()
    assert clock["sleeps"] == 4 and server.stopped == 2  # lock freed during the 4th sleep


# ------------------------------------------------------------ HTTP API


@pytest.fixture
def server(isolated, monkeypatch):
    monkeypatch.setattr(app_mode, "ACTIVITY", {"last": 0, "bye": None, "hold_until": 0})
    monkeypatch.setattr(routes, "LOGIN", {})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), routes.Handler)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def call(port, method, path, body=None, headers=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    all_headers = {"Host": host or f"127.0.0.1:{guards.PORT}"}
    all_headers.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    try:
        conn.request(method, path, body=data, headers=all_headers)
        resp = conn.getresponse()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, resp.read()
    finally:
        conn.close()


def post(port, path, body=None):
    return call(port, "POST", path, body, headers={"X-Treasury": "1"})


def test_http_page(server):
    status, headers, body = call(server, "GET", "/")
    assert status == 200
    assert headers["content-type"] == "text/html; charset=utf-8"
    assert headers["cache-control"] == "no-store"
    assert body == routes.PAGE.read_bytes()
    assert call(server, "GET", "/", host=f"localhost:{guards.PORT}")[0] == 200


def test_page_links_its_css_and_js():
    page = routes.PAGE.read_text()
    assert '<link rel="stylesheet" href="/static/style.css">' in page
    assert '<script src="/static/app.js"></script>' in page
    assert "<style>" not in page and "<script>" not in page


def test_page_loads_no_outside_fonts_or_scripts():
    """Private tool: the page and its css never pull anything from another site."""
    for text in (routes.PAGE.read_text(), (routes.PAGE.parent / "style.css").read_text()):
        assert "googleapis" not in text and "@import" not in text
        assert not re.search(r"""(src=|href=|url\()["']?(https?:)?//""", text)


@pytest.mark.parametrize(
    "name, ctype",
    [
        ("style.css", "text/css; charset=utf-8"),
        ("app.js", "text/javascript; charset=utf-8"),
        ("jetbrains-mono-400.woff2", "font/woff2"),
        ("jetbrains-mono-700.woff2", "font/woff2"),
        ("jetbrains-mono-800.woff2", "font/woff2"),
    ],
)
def test_http_static_file(server, name, ctype):
    status, headers, body = call(server, "GET", "/static/" + name)
    assert (status, headers["content-type"], headers["cache-control"]) == (200, ctype, "no-store")
    assert body == (routes.PAGE.parent / name).read_bytes()


@pytest.mark.parametrize(
    "path",
    [
        "/static/index.html",
        "/static/",
        "/static/../config.py",
        "/static/%2e%2e/config.py",
        "/static/nope.js",
        "/static/OFL-JetBrainsMono.txt",
    ],
)
def test_http_static_other_paths_not_found(server, path):
    assert call(server, "GET", path)[:1] == (404,)


def test_http_static_wrong_host_is_forbidden(server):
    status, _, body = call(server, "GET", "/static/app.js", host="evil.example")
    assert (status, body) == (403, b"forbidden")


@pytest.mark.parametrize(
    "method, path",
    [("GET", "/"), ("GET", "/api/summary"), ("POST", "/api/bye"), ("POST", "/api/category")],
)
def test_http_wrong_host_is_forbidden(server, method, path):
    status, headers, body = call(
        server, method, path, host="evil.example", headers={"X-Treasury": "1"}
    )
    assert (status, headers["content-type"], body) == (403, "text/plain", b"forbidden")


def test_http_post_needs_custom_header(server):
    assert call(server, "POST", "/api/category", {"key": "k", "category": "fun"})[0] == 403


def test_http_not_found(server):
    assert call(server, "GET", "/nope")[:1] == (404,)
    assert post(server, "/api/nope")[0] == 404


def test_http_missing_db_is_503(server, isolated):
    status, headers, body = call(server, "GET", "/api/summary")
    data = json.loads(body)
    assert (status, headers["content-type"]) == (503, "application/json")
    assert data["error"].startswith("no database at ")
    assert "stamp" in data
    assert call(server, "GET", "/api/portfolio")[0] == 200  # portfolio copes without a DB


def test_http_summary_and_month_param(server, isolated):
    fill_db(isolated.db_path)

    def month(query=""):
        return json.loads(call(server, "GET", "/api/summary" + query)[2])["month"]["id"]

    assert month() == "2024-03"
    assert month("?month=2024-02") == "2024-02"
    assert month("?month=all") == "all"
    assert month("?month=02-2024") == "2024-03"  # bad format: ignored
    assert month("?month=2030-01") == "2024-03"  # unknown month: latest


def test_http_stamp_and_portfolio(server, isolated):
    fill_db(isolated.db_path)
    assert json.loads(call(server, "GET", "/api/stamp")[2]) == {"stamp": stamp.db_stamp()}
    assert (
        json.loads(call(server, "GET", "/api/portfolio")[2])["net_worth"]
        == 594000 + 525000 + 131000
    )


def test_http_activity_tracking(server):
    call(server, "GET", "/api/stamp")
    assert app_mode.ACTIVITY["last"] > 0 and app_mode.ACTIVITY["bye"] is None
    status, _, body = call(server, "POST", "/api/bye")  # no custom header needed
    assert (status, body) == (204, b"")
    assert app_mode.ACTIVITY["bye"] is not None
    call(server, "GET", "/api/stamp")
    assert app_mode.ACTIVITY["bye"] is None


def test_http_category(server, isolated):
    assert json.loads(post(server, "/api/category", {"key": "k1", "category": "fun"})[2]) == {
        "status": "ok"
    }
    post(
        server, "/api/category", {"key": "k2", "category": "food", "payee": "Glow Salon"}
    )  # all missing
    post(
        server,
        "/api/category",
        {"key": "k1", "category": "personal", "payee": "Glow Salon", "all": True},
    )
    assert cats.load_user() == {"payees": {"glow salon": "personal"}, "one": {"k2": "food"}}
    status, _, body = post(server, "/api/category", {"key": "k1", "category": "nonsense"})
    assert (status, json.loads(body)) == (400, {"status": "error", "log": ["unknown category"]})


def test_http_bad_json_is_400(server):
    conn = http.client.HTTPConnection("127.0.0.1", server, timeout=10)
    conn.request(
        "POST",
        "/api/category",
        body=b"{not json",
        headers={"Host": f"127.0.0.1:{guards.PORT}", "X-Treasury": "1"},
    )
    resp = conn.getresponse()
    assert resp.status == 400
    assert json.loads(resp.read())["status"] == "error"
    conn.close()


def test_http_gold(server, isolated):
    assert json.loads(post(server, "/api/gold/rate", {"rate": "6000"})[2]) == {
        "status": "ok",
        "warning": None,
    }
    body = json.loads(
        post(server, "/api/gold/add", {"date": "2024-03-01", "grams": "1", "paid": "6000"})[2]
    )
    assert body == {"status": "ok", "warning": None}
    status, _, body = post(server, "/api/gold/melt", {})
    assert (status, json.loads(body)) == (400, {"status": "error", "log": ["unknown gold action"]})
    status, _, body = post(server, "/api/gold/add", {"date": "2024-03-01"})
    assert (status, json.loads(body)) == (400, {"status": "error", "log": ["'grams'"]})


def test_http_unexpected_post_error_is_500(server, monkeypatch):
    def broken(action, body):
        raise RuntimeError("disk full")

    monkeypatch.setattr(routes, "gold_action", broken)
    status, _, body = post(server, "/api/gold/add", {})
    assert (status, json.loads(body)) == (
        500,
        {"status": "error", "log": ["RuntimeError: disk full"]},
    )


def test_http_unexpected_get_error_is_500(server, monkeypatch):
    # Changed (fix-later 1): an unexpected GET error used to drop the connection
    # with no response; now it answers 500 with the error, like POST does.
    def broken():
        raise RuntimeError("boom")

    monkeypatch.setattr(routes, "portfolio", broken)
    status, headers, body = call(server, "GET", "/api/portfolio")
    assert status == 500
    assert headers["content-type"] == "application/json"
    body = json.loads(body)
    assert body["error"] == "RuntimeError: boom"
    assert body["stamp"] == stamp.db_stamp()


def test_http_get_error_still_answers_when_stamp_fails(server, monkeypatch):
    def broken():
        raise RuntimeError("boom")

    def no_stamp():
        raise OSError("stat failed")

    monkeypatch.setattr(routes, "portfolio", broken)
    monkeypatch.setattr(routes, "db_stamp", no_stamp)
    status, _, body = call(server, "GET", "/api/portfolio")
    assert (status, json.loads(body)) == (500, {"error": "RuntimeError: boom", "stamp": None})


def test_http_sync(server, monkeypatch):
    monkeypatch.setattr(routes, "run_sync", lambda: {"status": "ok", "emails_new": 0})
    assert json.loads(post(server, "/api/sync")[2]) == {"status": "ok", "emails_new": 0}
    app_mode.SYNC_LOCK.acquire()
    try:
        assert json.loads(post(server, "/api/sync")[2]) == {"status": "busy"}
    finally:
        app_mode.SYNC_LOCK.release()


def test_http_login_start(server, monkeypatch):
    monkeypatch.setattr(routes, "start_login", lambda: "https://accounts.example/auth")
    before = time.time()
    assert json.loads(post(server, "/api/login")[2]) == {"url": "https://accounts.example/auth"}
    assert app_mode.ACTIVITY["hold_until"] >= before + 300


def test_http_login_return(server, monkeypatch):
    status, headers, _ = call(server, "GET", "/?code=abc")
    assert status == 302
    assert headers["location"] == "/?login=failed&why=no login in progress press SYNC again"
    monkeypatch.setattr(routes, "finish_login", lambda path: None)
    status, headers, _ = call(server, "GET", "/?code=abc")
    assert (status, headers["location"]) == (302, "/?login=ok")
