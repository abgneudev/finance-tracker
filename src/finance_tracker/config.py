"""Every setting the app uses, in one place.

Two kinds of things live here:
  - fixed values: file locations inside the project, URLs, ports, timeouts
  - settings from .env, read through small functions. They are read when
    called, not at import, because .env is loaded by each program's
    entry point (load_env) after the imports have run.

A setting read without a default is required: if it's missing you get a
KeyError naming it, exactly as before this file existed.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# ------------------------------------------------------------------ files
# Anchored to the project folder, so they don't depend on where you run from.

PROJECT_ROOT = (
    Path(__file__).resolve().parents[2]
)  # src/finance_tracker/config.py -> project folder
ENV_FILE = PROJECT_ROOT / ".env"
STORAGE_DIR = PROJECT_ROOT / "src" / "finance_tracker" / "storage"
SCHEMA_FILE = STORAGE_DIR / "schema.sql"
HOLDINGS_SCHEMA_FILE = STORAGE_DIR / "holdings_schema.sql"
STATIC_DIR = PROJECT_ROOT / "src" / "finance_tracker" / "web" / "static"
PAGE_FILE = STATIC_DIR / "index.html"
# the only files served under /static/, with their content types
STATIC_FILES = {
    "style.css": "text/css; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    # JetBrains Mono, self-hosted (SIL OFL 1.1, see OFL-JetBrainsMono.txt)
    "jetbrains-mono-400.woff2": "font/woff2",
    "jetbrains-mono-700.woff2": "font/woff2",
    "jetbrains-mono-800.woff2": "font/woff2",
}

# Data you typed in yourself. It can't be rebuilt from PDFs, so it's kept
# out of the database. Never delete data/manual/.
MANUAL_DIR = PROJECT_ROOT / "data" / "manual"
ASSETS_FILE = MANUAL_DIR / "assets.json"
CATEGORIES_FILE = MANUAL_DIR / "categories.json"

# Relative to the folder you run from (unchanged behaviour; the entry points
# and the web UI's SYNC button all run from the project folder).
TOKEN_FILE = Path("credentials/token.json")
DEFAULT_DB_PATH = "data/finance.db"
DEFAULT_RAW_PDF_DIR = "data/raw"

# --------------------------------------------------------------- web server

WEB_HOST = "127.0.0.1"  # this computer only, not your network
DEFAULT_WEB_PORT = 8000
SYNC_TIMEOUT = 600  # seconds a SYNC (ft-poll --once) may take
APP_IDLE_LIMIT = 300  # app mode: stop if the page hasn't called for 5 min
APP_BYE_GRACE = 10  # app mode: after the window closes, wait this long (a reload?)
LOGIN_HOLD = 300  # app mode: don't stop while you're signing in at Google

# -------------------------------------------------------------------- Gmail

GMAIL_LOGIN_PORT = 8765  # redirect port for the terminal login
GMAIL_MAX_RESULTS = 50  # emails looked at per search, per check
GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"

BANK_STATEMENT_QUERY = "from:customernotification@icici.bank.in has:attachment filename:pdf"
# CAMS mailback + depository CAS. Override with CAS_QUERY in .env if a sender changes.
DEFAULT_CAS_QUERY = (
    "has:attachment filename:pdf "
    "(from:donotreply@camsonline.com OR from:kfintech.com OR from:cdslindia.com "
    "OR from:cdslindia.co.in OR from:cdslstatement.com OR from:nsdl.co.in OR from:nsdl.com) "
    '"Consolidated Account Statement"'
)

# ------------------------------------------------------------- price sources

AMFI_NAV_URL = "https://www.amfiindia.com/spages/NAVAll.txt"
AMFI_USER_AGENT = "finance-tracker"
AMFI_TIMEOUT = 30
IBJA_URL = "https://ibjarates.com/"
IBJA_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130 Safari/537.36"
)
IBJA_TIMEOUT = 20

# ------------------------------------------------------------ .env settings

DEFAULT_POLL_INTERVAL = "1d"
_REQUIRED = object()


def load_env():
    """Load .env from the project folder. Values already set in the
    environment win over the file."""
    load_dotenv(ENV_FILE)


def _env(name, default=_REQUIRED):
    if default is _REQUIRED:
        return os.environ[name]  # missing: KeyError(name)
    return os.environ.get(name, default)


def statement_password():
    return _env("STATEMENT_PASSWORD")


def cas_passwords():
    """CAS PDF passwords to try, in order (either may be unset)."""
    return [_env("CAS_PASSWORD", None), _env("CDSL_CAS_PASSWORD", None)]


def google_client_id():
    return _env("GOOGLE_CLIENT_ID")


def google_client_secret():
    return _env("GOOGLE_CLIENT_SECRET")


def db_path(default=_REQUIRED):
    return _env("DB_PATH", default)


def raw_pdf_dir(default=_REQUIRED):
    return _env("RAW_PDF_DIR", default)


def poll_interval():
    return _env("POLL_INTERVAL", DEFAULT_POLL_INTERVAL)


def cas_query():
    return _env("CAS_QUERY", None) or DEFAULT_CAS_QUERY


def web_port():
    # ft-web reads this again after load_env(), so WEB_PORT in .env counts.
    return int(_env("WEB_PORT", str(DEFAULT_WEB_PORT)))
