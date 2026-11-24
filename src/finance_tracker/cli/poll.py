"""Poll Gmail for statements: check now, then every POLL_INTERVAL.

ft-poll           # check now, then every POLL_INTERVAL (Ctrl+C to stop)
ft-poll --once    # a single check, then exit (asks you to log in if needed)
"""

import argparse
import logging
import re
import time

from finance_tracker import config
from finance_tracker.services.ingest import check_once
from finance_tracker.storage.db import connect
from finance_tracker.storage.holdings import ensure_schema

log = logging.getLogger("finance")


def parse_interval(text):
    """'30s', '5m', '2h', '1d' -> seconds."""
    m = re.fullmatch(r"\s*(\d+)\s*([smhd])\s*", text or "")
    if not m:
        raise ValueError(f"POLL_INTERVAL must look like 30s, 5m, 2h or 1d, got {text!r}")
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def main():
    config.load_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="check once and exit")
    args = ap.parse_args()

    interval_text = config.poll_interval()
    interval = parse_interval(interval_text)
    conn = connect(config.db_path(default=config.DEFAULT_DB_PATH))  # same default as ft-web
    ensure_schema(conn)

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
