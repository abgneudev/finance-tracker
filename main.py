"""Poll Gmail for statements, then download, parse and save them.

Two kinds of email:
  - ICICI bank statements -> transactions (statement_parser + db)
  - CAS statements (CAMS/KFintech now, CDSL from December) -> investment holdings (investments)
After every check it also refreshes fund prices (AMFI) and the gold rate (IBJA).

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
import investments
from statement_parser import parse_statement

log = logging.getLogger("finance")

# CAMS mailback + depository CAS. Override with CAS_QUERY in .env if a sender changes.
DEFAULT_CAS_QUERY = (
    'has:attachment filename:pdf '
    '(from:donotreply@camsonline.com OR from:kfintech.com OR from:cdslindia.com '
    'OR from:cdslindia.co.in OR from:cdslstatement.com OR from:nsdl.co.in OR from:nsdl.com) '
    '"Consolidated Account Statement"'
)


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


def handle_bank_pdf(conn, path, message_id):
    data = parse_statement(path, os.environ["STATEMENT_PASSWORD"])
    result = db.save_statement(conn, data, path, message_id)
    if result is None:
        log.info("  %s: statement already saved", path.name)
    else:
        _, new_txns, improved = result
        log.info("  %s: %d new transactions, %d names improved", path.name, new_txns, improved)


def handle_cas_pdf(conn, path, message_id):
    passwords = [os.environ.get("CAS_PASSWORD"), os.environ.get("CDSL_CAS_PASSWORD")]
    data = investments.parse_cas(path, passwords)
    result = investments.save_cas(conn, data, path, message_id)
    if result is None:
        log.info("  %s: CAS already saved", path.name)
    else:
        log.info("  %s: %s CAS as of %s, %d holdings", path.name, data["source"],
                 data["period_to"], result[1])


def process_message(service, conn, message_id, handler):
    summary = gmail_client.get_summary(service, message_id)
    log.info("processing: %s", summary["subject"])
    record(conn, summary, "processing")  # must exist before statements can point to it
    try:
        paths = gmail_client.download_pdfs(service, message_id, os.environ["RAW_PDF_DIR"])
        if not paths:
            record(conn, summary, "skipped", "no PDF attachment")
            return
        for path in paths:
            handler(conn, path, message_id)
        record(conn, summary, "ok")
    except Exception as exc:  # one bad email must not stop the others
        record(conn, summary, "failed", f"{type(exc).__name__}: {exc}")
        log.exception("  failed, marked as failed (delete its processed_emails row to retry)")


def check_once(conn):
    # run by hand in a terminal: ask for login if needed; run unattended: just report it
    service = gmail_client.get_service(interactive=sys.stdin.isatty())
    searches = [
        ("statement", gmail_client.DEFAULT_QUERY, handle_bank_pdf),
        ("CAS", os.environ.get("CAS_QUERY") or DEFAULT_CAS_QUERY, handle_cas_pdf),
    ]
    for label, query, handler in searches:
        ids = gmail_client.search(service, query, max_results=50)
        new = [i for i in ids if not is_done(conn, i)]
        log.info("found %d %s emails, %d new", len(ids), label, len(new))
        for message_id in reversed(new):  # oldest first
            process_message(service, conn, message_id, handler)

    try:
        log.info("fund prices updated: %d fund(s)", investments.update_prices(conn))
    except Exception as exc:  # AMFI down or offline: the CAS values are used meanwhile
        log.warning("couldn't fetch fund prices: %s", exc)
    try:
        rate = investments.update_gold_rate()
        if rate:
            log.info("gold rate updated: IBJA %s, %s %s", rate["purity"], rate["as_of"], rate["session"])
    except Exception as exc:  # IBJA down: the last known rate is kept
        log.warning("couldn't fetch the gold rate: %s", exc)


def main():
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="check once and exit")
    args = ap.parse_args()

    interval_text = os.environ.get("POLL_INTERVAL", "1d")
    interval = parse_interval(interval_text)
    conn = db.connect(os.environ["DB_PATH"])
    investments.ensure_schema(conn)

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