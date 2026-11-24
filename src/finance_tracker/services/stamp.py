"""Where the database is, and a stamp that changes whenever the data does.

The page polls the stamp and reloads when it changes.
"""

from pathlib import Path

from finance_tracker import config
from finance_tracker.services import categorize, gold


def db_path():
    return Path(config.db_path(default=config.DEFAULT_DB_PATH))


def db_stamp():
    """Changes whenever the database file changes. The page polls this."""
    p = db_path()
    files = [p, p.with_name(p.name + "-wal"), gold.ASSETS_FILE, categorize.CATEGORIES_FILE]
    return "-".join(str(f.stat().st_mtime_ns) if f.exists() else "0" for f in files)
