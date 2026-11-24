"""SQLite storage for parsed statements (moved to finance_tracker.storage.db).

Run on its own to load a local PDF into the database:
    python db.py data/raw/transactions.pdf
"""
import sys

from finance_tracker import config
from finance_tracker.storage.db import connect, save_statement, txn_identity  # noqa: F401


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