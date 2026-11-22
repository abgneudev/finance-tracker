"""Poll Gmail for ICICI statements, then download, parse and save them.

    python main.py           # check now, then every POLL_INTERVAL (Ctrl+C to stop)
    python main.py --once    # a single check, then exit (asks you to log in if needed)
"""
import argparse
import logging
import os
import re
import sys
import time

from dotenv import load_dotenv

import db
import gmail_client
from statement_parser import parse_statement

log = logging.getLogger("finance")


def parse_interval(text):
    """'30s', '5m', '2h', '1d' -> seconds."""
    m = re.fullmatch(r"\s*(\d+)\s*([smhd])\s*", text or "")
    if not m:
        raise ValueError(f"POLL_INTERVAL must look like 30s, 5m, 2h or 1d, got {text!r}")
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def is_done(conn, message_id):
    """True if this email was already handled (ok, failed or skipped)."""
    row = conn.execute(
        "SELECT status FROM processed_emails WHERE message_id = ?", (message_id,)
    ).fetchone()
    return row is not None and row[0] != "processing"


def record(conn, summary, status, error=None):
    with conn:
        conn.execute(
            """INSERT INTO processed_emails (message_id, received_at, subject, status, error)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(message_id) DO UPDATE SET
                   status = excluded.status, error = excluded.error,
                   processed_at = datetime('now')""",
            (summary["id"], summary["date"], summary["subject"], status, error),
        )


def process_message(service, conn, message_id):
    summary = gmail_client.get_summary(service, message_id)
    log.info("processing: %s", summary["subject"])
    record(conn, summary, "processing")  # must exist before statements can point to it
    try:
        paths = gmail_client.download_pdfs(service, message_id, os.environ["RAW_PDF_DIR"])
        if not paths:
            record(conn, summary, "skipped", "no PDF attachment")
            return
        for path in paths:
            data = parse_statement(path, os.environ["STATEMENT_PASSWORD"])
            result = db.save_statement(conn, data, path, message_id)
            if result is None:
                log.info("  %s: statement already saved", path.name)
            else:
                _, new_txns, improved = result
                log.info("  %s: %d new transactions, %d names improved", path.name, new_txns, improved)
        record(conn, summary, "ok")
    except Exception as exc:  # one bad email must not stop the others
        record(conn, summary, "failed", f"{type(exc).__name__}: {exc}")
        log.exception("  failed, marked as failed (delete its processed_emails row to retry)")


def check_once(conn):
    # run by hand in a terminal: ask for login if needed; run unattended: just report it
    service = gmail_client.get_service(interactive=sys.stdin.isatty())
    ids = gmail_client.search(service, gmail_client.DEFAULT_QUERY, max_results=50)
    new = [i for i in ids if not is_done(conn, i)]
    log.info("found %d statement emails, %d new", len(ids), len(new))
    for message_id in reversed(new):  # oldest first
        process_message(service, conn, message_id)


def main():
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="check once and exit")
    args = ap.parse_args()

    interval_text = os.environ.get("POLL_INTERVAL", "1d")
    interval = parse_interval(interval_text)
    conn = db.connect(os.environ["DB_PATH"])

    while True:
        try:
            check_once(conn)
        except Exception:  # Gmail down, no internet, login expired...
            log.exception("check failed, will try again next time")
        if args.once:
            break
        log.info("next check in %s", interval_text)
        time.sleep(interval)


if __name__ == "__main__":
    main()