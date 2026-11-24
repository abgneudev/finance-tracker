"""Read-only queries for the terminal UI.

The UI never writes. The connection is opened in SQLite read-only mode,
so even a bug here can't change your data.
"""

import sqlite3
from datetime import date, timedelta
from pathlib import Path


def connect(db_path):
    path = Path(db_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"no database at {path}. Run `ft-poll --once` first.")
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def accounts(conn):
    """Latest known balance per account: [(bank, last4, balance_paise, as_of)]."""
    return conn.execute(
        """SELECT bank, account_last4, closing_balance, period_end
           FROM statements s
           WHERE period_end = (SELECT MAX(period_end) FROM statements
                               WHERE account_last4 = s.account_last4)
           GROUP BY account_last4
           ORDER BY account_last4"""
    ).fetchall()


def months(conn):
    """Months that have transactions, oldest first: ['2026-10', '2026-11']."""
    return [
        r[0]
        for r in conn.execute("SELECT DISTINCT substr(txn_date, 1, 7) FROM transactions ORDER BY 1")
    ]


def _scope(month):
    """SQL filter for one month ('2026-11'), or every transaction when month is None."""
    if month is None:
        return "1 = 1", ()
    return "substr(txn_date, 1, 7) = ?", (month,)


def flow(conn, month):
    """(money_in, money_out, count) in paise, for one month or all (None)."""
    where, args = _scope(month)
    return conn.execute(
        f"""SELECT COALESCE(SUM(credit), 0), COALESCE(SUM(debit), 0), COUNT(*)
            FROM transactions WHERE {where}""",
        args,
    ).fetchone()


def top_outflows(conn, month, limit=6):
    """Where money went, by payee: [(counterparty, total_paise, times)]."""
    where, args = _scope(month)
    return conn.execute(
        f"""SELECT COALESCE(counterparty, '(unknown)'), SUM(debit), COUNT(*)
            FROM transactions
            WHERE {where} AND debit > 0
            GROUP BY 1 ORDER BY 2 DESC LIMIT ?""",
        args + (limit,),
    ).fetchall()


def daily_balances(conn, month, account):
    """End-of-day balance for each day, from the start of the month (or the
    first transaction, for all) up to the last day with data."""
    where, args = _scope(month)
    rows = conn.execute(
        f"""SELECT txn_date, balance FROM transactions
            WHERE account_last4 = ? AND {where}
            ORDER BY txn_date, id""",
        (account,) + args,
    ).fetchall()
    if not rows:
        return []
    first = f"{month}-01" if month else rows[0][0]
    prev = conn.execute(
        """SELECT balance FROM transactions
           WHERE account_last4 = ? AND txn_date < ? ORDER BY txn_date DESC, id DESC LIMIT 1""",
        (account, first),
    ).fetchone()
    end_of_day = {d: b for d, b in rows}  # later rows overwrite earlier ones
    day, last_day = date.fromisoformat(first), date.fromisoformat(rows[-1][0])
    current = prev[0] if prev else rows[0][1]
    out = []
    while day <= last_day:
        current = end_of_day.get(day.isoformat(), current)
        out.append(current)
        day += timedelta(days=1)
    return out


def ledger(conn, month):
    """Every transaction in the month (or all), newest first."""
    where, args = _scope(month)
    return conn.execute(
        f"""SELECT txn_date, COALESCE(counterparty, description), debit, credit, balance,
                   account_last4, ref_no, description
            FROM transactions WHERE {where}
            ORDER BY txn_date DESC, id DESC""",
        args,
    ).fetchall()


def refunded_refs(conn):
    """UPI refs that have both a debit and a credit: the credit is money coming back."""
    return frozenset(
        r[0]
        for r in conn.execute(
            """SELECT ref_no FROM transactions WHERE ref_no IS NOT NULL
           GROUP BY ref_no HAVING SUM(debit > 0) > 0 AND SUM(credit > 0) > 0"""
        )
    )


def sync_status(conn):
    """(ok, failed, skipped, last_processed_local) from the Gmail tracker."""
    counts = dict(
        conn.execute("SELECT status, COUNT(*) FROM processed_emails GROUP BY status").fetchall()
    )
    last = conn.execute(
        "SELECT datetime(MAX(processed_at), 'localtime') FROM processed_emails"
    ).fetchone()[0]
    return counts.get("ok", 0), counts.get("failed", 0), counts.get("skipped", 0), last


# ---------------------------------------------------------------- investments


def _has_table(conn, name):
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).fetchone()
        is not None
    )


def latest_holdings(conn):
    """Holdings from the newest CAS, with the newest fund price we have.

    Only the latest statement counts: each CAS is a full snapshot, so adding
    two of them up would count the same fund twice.
    Returns (cas_info, rows). Each row's value uses today's NAV when we have
    one newer than the statement, else the statement's own value.
    """
    if not _has_table(conn, "cas_statements"):
        return None, []
    cas = conn.execute(
        """SELECT id, source, period_to FROM cas_statements
           ORDER BY period_to DESC, id DESC LIMIT 1"""
    ).fetchone()
    if not cas:
        return None, []
    rows = conn.execute(
        """SELECT h.kind, h.name, h.fund_type, h.quantity, h.cost, h.price, h.price_date,
                  h.value, h.amfi,
                  (SELECT nav FROM nav_prices n WHERE n.amfi = h.amfi AND n.nav_date >= h.price_date
                   ORDER BY n.nav_date DESC LIMIT 1),
                  (SELECT nav_date FROM nav_prices n WHERE n.amfi = h.amfi AND n.nav_date >= h.price_date
                   ORDER BY n.nav_date DESC LIMIT 1)
           FROM holdings h WHERE h.cas_id = ? ORDER BY h.value DESC""",
        (cas[0],),
    ).fetchall()
    return {"source": cas[1], "as_of": cas[2]}, rows
