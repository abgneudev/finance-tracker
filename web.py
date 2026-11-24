"""Local web view of your finance database. Live: the page updates when main.py saves new data.

    python web.py            then open http://localhost:8000 in your browser, Ctrl+C to stop
    python web.py --app      app mode, used by Treasury.vbs: stops by itself
                             shortly after you close the app window

The page reads the database in SQLite read-only mode. The only thing that
writes is the SYNC button, which runs `python main.py --once` for you.

The code lives in finance_tracker.web (server, routes, guards, app_mode);
this file stays as the entry point until step 15.
"""
import time  # noqa: F401

from finance_tracker.services.cashflow import cash_split, categorized_ledger, summary  # noqa: F401
from finance_tracker.services.portfolio import category, gold_action, portfolio  # noqa: F401
from finance_tracker.services.stamp import db_path, db_stamp  # noqa: F401
from finance_tracker.services.sync import refresh_prices_in_background, run_sync  # noqa: F401
from finance_tracker.web.app_mode import ACTIVITY, BYE_GRACE, IDLE_LIMIT, SYNC_LOCK, watchdog  # noqa: F401
from finance_tracker.web.guards import ALLOWED_HOSTS, PORT  # noqa: F401
from finance_tracker.web.routes import (  # noqa: F401
    HERE,
    LOGIN,
    MONTH_RE,
    PAGE,
    Handler,
    finish_login,
    start_login,
)
from finance_tracker.web.server import main

if __name__ == "__main__":
    main()
