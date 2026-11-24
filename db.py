"""SQLite storage for parsed statements.

Run on its own to load a local PDF into the database:
    python db.py data/raw/transactions.pdf
"""
import json
import sqlite3
import sys
from pathlib import Path

from finance_tracker import config

SCHEMA_FILE = config.SCHEMA_FILE


def txn_identity(account_last4, txn_date, debit, credit, balance, ref_no):
    """What makes a transaction the same one in two overlapping statements.

    The database dedupes on this (see uniq_txn in schema.sql), and the
    category choices you save for one transaction are keyed on it
    (categories.txn_key). Changing it would create duplicate transactions
    and lose saved choices.
    """
    return (account_last4, txn_date, debit, credit, balance, ref_no or "")


def connect(db_path):
    """Open the database and create the tables if they don't exist yet."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_FILE.read_text())
    return conn


def save_statement(conn, data, raw_pdf_path, message_id=None):
    """Save one parsed statement and its transactions.

    Returns (statement_id, new_txns, names_improved), or None if this
    account + period is already saved. Transactions already stored from an
    overlapping statement are skipped, but if this statement has a longer
    (fuller) payee name, that name replaces the short one.
    """
    with conn:  # all rows are saved together, or none are
        cur = conn.execute(
            """INSERT OR IGNORE INTO statements
               (message_id, bank, account_last4, period_start, period_end,
                opening_balance, closing_balance, raw_pdf_path, parsed_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                message_id, data["bank"], data["account_last4"],
                data["period_start"], data["period_end"],
                data["opening_balance"], data["closing_balance"],
                str(raw_pdf_path), json.dumps(data),
            ),
        )
        if cur.rowcount == 0:
            return None
        statement_id = cur.lastrowid

        new_txns = names_improved = 0
        for t in data["transactions"]:
            key = txn_identity(data["account_last4"], t["txn_date"], t["debit"], t["credit"],
                               t["balance"], t["ref_no"])
            existing = conn.execute(
                """SELECT id, counterparty FROM transactions
                   WHERE account_last4 = ? AND txn_date = ? AND debit = ? AND credit = ?
                     AND balance = ? AND COALESCE(ref_no, '') = ?""",
                key,
            ).fetchone()
            if existing is None:
                conn.execute(
                    """INSERT INTO transactions
                       (statement_id, account_last4, row_no, txn_date, counterparty,
                        description, ref_no, debit, credit, balance)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (statement_id, data["account_last4"], t["row_no"], t["txn_date"],
                     t["counterparty"], t["description"], t["ref_no"],
                     t["debit"], t["credit"], t["balance"]),
                )
                new_txns += 1
            elif len(t["counterparty"] or "") > len(existing[1] or ""):
                conn.execute("UPDATE transactions SET counterparty = ? WHERE id = ?",
                             (t["counterparty"], existing[0]))
                names_improved += 1
    return statement_id, new_txns, names_improved


if __name__ == "__main__":
    from finance_tracker.parsers.bank import parse_statement

    if len(sys.argv) != 2:
        sys.exit("usage: python db.py <path-to-pdf>")
    config.load_env()
    pdf_path = sys.argv[1]
    data = parse_statement(pdf_path, config.statement_password())
    conn = connect(config.db_path())
    result = save_statement(conn, data, pdf_path)
    if result is None:
        print("already saved, nothing new")
    else:
        statement_id, new_txns, improved = result
        skipped = len(data["transactions"]) - new_txns
        print(f"saved statement {statement_id}: {new_txns} new transactions, "
              f"{skipped} already known ({improved} got a fuller payee name)")