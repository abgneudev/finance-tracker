"""Poll Gmail for statements, then download, parse and save them.

    python main.py           # check now, then every POLL_INTERVAL (Ctrl+C to stop)
    python main.py --once    # a single check, then exit (asks you to log in if needed)

The code lives in finance_tracker.services.ingest (check_once and the
handlers) and finance_tracker.cli.poll (the loop); this file stays as the
entry point until step 15.
"""
from finance_tracker.cli.poll import main, parse_interval  # noqa: F401
from finance_tracker.config import DEFAULT_CAS_QUERY  # noqa: F401
from finance_tracker.services.ingest import (  # noqa: F401
    check_once,
    handle_bank_pdf,
    handle_cas_pdf,
    is_done,
    parse_statement,
    process_message,
    record,
)

if __name__ == "__main__":
    main()
