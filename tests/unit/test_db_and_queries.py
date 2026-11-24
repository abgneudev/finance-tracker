"""Characterization tests for db (writes) and queries (read-only): today's behaviour."""

import sqlite3

import pytest
from fakes import sample_cas, sample_statement, statement, txn

from finance_tracker.storage import db, holdings
from finance_tracker.storage import queries as q


@pytest.fixture
def conn(isolated):
    c = db.connect(isolated.db_path)
    yield c
    c.close()


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ----------------------------------------------------------------- db


def test_connect_creates_folder_and_tables(isolated):
    path = isolated.tmp / "nested" / "dir" / "x.db"
    c = db.connect(path)
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert tables == {"processed_emails", "statements", "transactions"}
    assert c.execute("PRAGMA foreign_keys").fetchone() == (1,)
    c.close()
    db.connect(path).close()  # opening again is fine


def test_save_statement(conn):
    data = sample_statement()
    statement_id, new, improved = db.save_statement(conn, data, "data/raw/a.pdf")
    assert (new, improved) == (4, 0)
    row = conn.execute(
        "SELECT message_id, bank, account_last4, period_start, period_end, "
        "opening_balance, closing_balance, raw_pdf_path FROM statements"
    ).fetchone()
    assert row == (None, "ICICI", "4321", "2024-02-01", "2024-03-31", 0, 95000, "data/raw/a.pdf")
    assert (
        conn.execute("SELECT parsed_json FROM statements")
        .fetchone()[0]
        .startswith('{"bank": "ICICI"')
    )
    assert conn.execute(
        "SELECT statement_id, row_no, txn_date, counterparty, ref_no, debit, credit, "
        "balance FROM transactions ORDER BY id"
    ).fetchall() == [
        (statement_id, 1, "2024-02-28", "ACME TECH PVT LTD", None, 0, 100000, 100000),
        (statement_id, 2, "2024-03-03", "SUNRISE RESTAURANT", "400000000001", 10000, 0, 90000),
        (statement_id, 3, "2024-03-03", "GREENLEAF SUPERMARKET", "400000000002", 5000, 0, 85000),
        (statement_id, 4, "2024-03-05", "SUNRISE RESTAURANT", "400000000001", 0, 10000, 95000),
    ]


def test_save_statement_twice_is_a_no_op(conn):
    db.save_statement(conn, sample_statement(), "a.pdf")
    assert db.save_statement(conn, sample_statement(), "b.pdf") is None
    assert (count(conn, "statements"), count(conn, "transactions")) == (1, 4)


def test_overlapping_statement_skips_known_txns_and_keeps_fuller_name(conn):
    db.save_statement(conn, sample_statement(), "a.pdf")
    later = statement(
        [
            txn(
                1,
                "2024-03-03",
                85000,
                debit=5000,
                counterparty="GREENLEAF SUPERMARKET PVT LTD",
                ref_no="400000000002",
            ),  # known, fuller name
            txn(
                2, "2024-03-05", 95000, credit=10000, counterparty="SUNRISE", ref_no="400000000001"
            ),  # known, shorter name
            txn(3, "2024-04-02", 94000, debit=1000, counterparty="CITY CLINIC"),  # new
        ],
        start="2024-03-01",
        end="2024-04-30",
    )
    second_id, new, improved = db.save_statement(conn, later, "b.pdf")
    assert (new, improved) == (1, 1)
    names = dict(
        conn.execute(
            "SELECT ref_no, counterparty FROM transactions WHERE ref_no IS NOT NULL AND credit = 0"
        )
    )
    assert names["400000000002"] == "GREENLEAF SUPERMARKET PVT LTD"
    assert conn.execute(
        "SELECT counterparty FROM transactions WHERE credit = 10000"
    ).fetchone() == ("SUNRISE RESTAURANT",)
    assert conn.execute(
        "SELECT statement_id FROM transactions WHERE txn_date = '2024-04-02'"
    ).fetchone() == (second_id,)


def test_save_statement_is_all_or_nothing(conn):
    data = sample_statement()
    del data["transactions"][2]["balance"]
    with pytest.raises(KeyError):
        db.save_statement(conn, data, "a.pdf")
    assert (count(conn, "statements"), count(conn, "transactions")) == (0, 0)


def test_save_statement_needs_the_email_row_first(conn):
    with pytest.raises(sqlite3.IntegrityError):
        db.save_statement(conn, sample_statement(), "a.pdf", message_id="msg-unknown")


# ------------------------------------------------------------- queries


@pytest.fixture
def filled(conn):
    db.save_statement(conn, sample_statement(), "a.pdf")
    other = statement(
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
    )
    db.save_statement(conn, other, "b.pdf")
    return conn


def test_read_only_connect(isolated, filled):
    ro = q.connect(isolated.db_path)
    assert ro.execute("SELECT COUNT(*) FROM transactions").fetchone() == (6,)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        ro.execute("DELETE FROM transactions")
    ro.close()


def test_read_only_connect_missing_db(isolated):
    with pytest.raises(FileNotFoundError, match=r"no database at .*Run `ft-poll --once` first"):
        q.connect(isolated.tmp / "missing.db")


def test_accounts_latest_balance_each(filled):
    db.save_statement(
        filled,
        statement(
            [txn(1, "2023-12-05", 1, credit=1)], start="2023-12-01", end="2023-12-31", opening=0
        ),
        "old.pdf",
    )
    assert q.accounts(filled) == [
        ("ICICI", "4321", 95000, "2024-03-31"),
        ("ICICI", "8765", 499000, "2024-03-31"),
    ]


def test_months(filled):
    assert q.months(filled) == ["2024-02", "2024-03"]


def test_flow(filled):
    assert q.flow(filled, "2024-03") == (510000, 16000, 5)
    assert q.flow(filled, None) == (610000, 16000, 6)
    assert q.flow(filled, "2030-01") == (0, 0, 0)


def test_top_outflows(filled):
    assert q.top_outflows(filled, "2024-03") == [
        ("SUNRISE RESTAURANT", 10000, 1),
        ("GREENLEAF SUPERMARKET", 5000, 1),
        ("(unknown)", 1000, 1),
    ]
    assert q.top_outflows(filled, "2024-03", limit=1) == [("SUNRISE RESTAURANT", 10000, 1)]


def test_daily_balances_month_carries_previous_balance(filled):
    # Mar 1-2 use Feb 28's balance; two txns on Mar 3: the later one counts
    assert q.daily_balances(filled, "2024-03", "4321") == [100000, 100000, 85000, 85000, 95000]


def test_daily_balances_all_time(filled):
    assert q.daily_balances(filled, None, "4321") == [
        100000,
        100000,
        100000,
        100000,
        85000,
        85000,
        95000,
    ]  # Feb 28 .. Mar 5 (leap year)


def test_daily_balances_no_data(filled):
    assert q.daily_balances(filled, "2024-03", "0000") == []


def test_ledger_newest_first(filled):
    rows = q.ledger(filled, "2024-03")
    assert [r[0] for r in rows] == [
        "2024-03-11",
        "2024-03-10",
        "2024-03-05",
        "2024-03-03",
        "2024-03-03",
    ]
    assert rows[0] == ("2024-03-11", "ATM/CASH", 1000, 0, 499000, "8765", None, "ATM/CASH")
    assert rows[3][1] == "GREENLEAF SUPERMARKET"  # same day: higher id first
    assert len(q.ledger(filled, None)) == 6


def test_refunded_refs(filled):
    assert q.refunded_refs(filled) == frozenset({"400000000001"})


def test_sync_status(conn):
    assert q.sync_status(conn) == (0, 0, 0, None)
    for i, status in enumerate(["ok", "ok", "failed", "skipped", "processing"]):
        conn.execute(
            "INSERT INTO processed_emails (message_id, status) VALUES (?, ?)", (f"m{i}", status)
        )
    ok, failed, skipped, last = q.sync_status(conn)
    assert (ok, failed, skipped) == (2, 1, 1)
    assert len(last) == 19  # "YYYY-MM-DD HH:MM:SS", local time


def test_latest_holdings_without_investment_tables(conn):
    assert q.latest_holdings(conn) == (None, [])


def test_latest_holdings_without_any_cas(conn):
    holdings.ensure_schema(conn)
    assert q.latest_holdings(conn) == (None, [])


def test_latest_holdings_uses_newest_cas_and_newer_navs(conn):
    holdings.save_cas(conn, sample_cas("2024-02-29"), "old.pdf")
    holdings.save_cas(conn, sample_cas("2024-03-31"), "new.pdf")
    with conn:
        conn.executemany(
            "INSERT INTO nav_prices VALUES (?, ?, ?)",
            [
                ("100001", "2024-03-30", "119.00"),  # older than the statement: ignored
                ("100001", "2024-04-02", "130.00"),
                ("100001", "2024-04-05", "131.00"),  # newest wins
            ],
        )
    cas, rows = q.latest_holdings(conn)
    assert cas == {"source": "CAMS", "as_of": "2024-03-31"}
    assert rows == [
        (
            "mf",
            "Example Liquid Fund - Direct Growth",
            "DEBT",
            "2.500",
            500000,
            "2100.00",
            "2024-03-31",
            525000,
            "100002",
            None,
            None,
        ),
        (
            "mf",
            "Example Bluechip Fund - Direct Growth",
            "EQUITY",
            "10.000",
            100000,
            "120.00",
            "2024-03-31",
            120000,
            "100001",
            "131.00",
            "2024-04-05",
        ),
    ]
