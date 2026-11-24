"""Ingest: find new statement emails in Gmail, download, parse and save them.

Two kinds of email:
  - ICICI bank statements -> transactions (parsers.bank + storage.db)
  - CAS statements (CAMS/KFintech now, CDSL from December) -> investment holdings
After every check it also refreshes fund prices (AMFI) and the gold rate (IBJA).

The log lines below are read back by SYNC (services/sync.py): keep them
word-for-word (tests/unit/test_sync_summary.py locks both sides).
"""

import logging
import sys

from finance_tracker import config
from finance_tracker.gmail import client as gmail_client
from finance_tracker.market.amfi import update_prices
from finance_tracker.parsers.bank import parse_statement
from finance_tracker.parsers.cas import parse_cas
from finance_tracker.services.gold import update_gold_rate
from finance_tracker.storage.db import save_statement
from finance_tracker.storage.emails import is_done, record
from finance_tracker.storage.holdings import save_cas

log = logging.getLogger("finance")


def handle_bank_pdf(conn, path, message_id):
    data = parse_statement(path, config.statement_password())
    result = save_statement(conn, data, path, message_id)
    if result is None:
        log.info("  %s: statement already saved", path.name)
    else:
        _, new_txns, improved = result
        log.info("  %s: %d new transactions, %d names improved", path.name, new_txns, improved)


def handle_cas_pdf(conn, path, message_id):
    data = parse_cas(path, config.cas_passwords())
    result = save_cas(conn, data, path, message_id)
    if result is None:
        log.info("  %s: CAS already saved", path.name)
    else:
        log.info(
            "  %s: %s CAS as of %s, %d holdings",
            path.name,
            data["source"],
            data["period_to"],
            result[1],
        )


def process_message(service, conn, message_id, handler):
    summary = gmail_client.get_summary(service, message_id)
    log.info("processing: %s", summary["subject"])
    record(conn, summary, "processing")  # must exist before statements can point to it
    try:
        paths = gmail_client.download_pdfs(service, message_id, config.raw_pdf_dir())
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
        ("CAS", config.cas_query(), handle_cas_pdf),
    ]
    for label, query, handler in searches:
        ids = gmail_client.search(service, query, max_results=config.GMAIL_MAX_RESULTS)
        new = [i for i in ids if not is_done(conn, i)]
        log.info("found %d %s emails, %d new", len(ids), label, len(new))
        for message_id in reversed(new):  # oldest first
            process_message(service, conn, message_id, handler)

    try:
        log.info("fund prices updated: %d fund(s)", update_prices(conn))
    except Exception as exc:  # AMFI down or offline: the CAS values are used meanwhile
        log.warning("couldn't fetch fund prices: %s", exc)
    try:
        rate = update_gold_rate()
        if rate:
            log.info(
                "gold rate updated: IBJA %s, %s %s", rate["purity"], rate["as_of"], rate["session"]
            )
    except Exception as exc:  # IBJA down: the last known rate is kept
        log.warning("couldn't fetch the gold rate: %s", exc)
