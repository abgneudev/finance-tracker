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
        raise FileNotFoundError(f"no database at {path}. Run `python main.py --once` first.")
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
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT substr(txn_date, 1, 7) FROM transactions ORDER BY 1")]


def flow(conn, month):
    """(money_in, money_out, count) for one month, in paise."""
    return conn.execute(
        """SELECT COALESCE(SUM(credit), 0), COALESCE(SUM(debit), 0), COUNT(*)
           FROM transactions WHERE substr(txn_date, 1, 7) = ?""",
        (month,),
    ).fetchone()


def top_outflows(conn, month, limit=6):
    """Where money went, by payee: [(counterparty, total_paise, times)]."""
    return conn.execute(
        """SELECT COALESCE(counterparty, '(unknown)'), SUM(debit), COUNT(*)
           FROM transactions
           WHERE substr(txn_date, 1, 7) = ? AND debit > 0
           GROUP BY 1 ORDER BY 2 DESC LIMIT ?""",
        (month, limit),
    ).fetchall()


def daily_balances(conn, month, account):
    """End-of-day balance for each day of the month up to the last data day."""
    rows = conn.execute(
        """SELECT txn_date, balance FROM transactions
           WHERE account_last4 = ? AND substr(txn_date, 1, 7) = ?
           ORDER BY txn_date, id""",
        (account, month),
    ).fetchall()
    if not rows:
        return []
    prev = conn.execute(
        """SELECT balance FROM transactions
           WHERE account_last4 = ? AND txn_date < ? ORDER BY txn_date DESC, id DESC LIMIT 1""",
        (account, f"{month}-01"),
    ).fetchone()
    end_of_day = {d: b for d, b in rows}  # later rows overwrite earlier ones
    day, last_day = date.fromisoformat(f"{month}-01"), date.fromisoformat(rows[-1][0])
    current = prev[0] if prev else rows[0][1]
    out = []
    while day <= last_day:
        current = end_of_day.get(day.isoformat(), current)
        out.append(current)
        day += timedelta(days=1)
    return out


def ledger(conn, month):
    """Every transaction in the month, newest first."""
    return conn.execute(
        """SELECT txn_date, COALESCE(counterparty, description), debit, credit, balance
           FROM transactions WHERE substr(txn_date, 1, 7) = ?
           ORDER BY txn_date DESC, id DESC""",
        (month,),
    ).fetchall()


def sync_status(conn):
    """(ok, failed, skipped, last_processed_local) from the Gmail tracker."""
    counts = dict(conn.execute(
        "SELECT status, COUNT(*) FROM processed_emails GROUP BY status").fetchall())
    last = conn.execute(
        "SELECT datetime(MAX(processed_at), 'localtime') FROM processed_emails").fetchone()[0]
    return counts.get("ok", 0), counts.get("failed", 0), counts.get("skipped", 0), last