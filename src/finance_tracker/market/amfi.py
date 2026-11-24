"""Daily mutual fund NAVs from AMFI."""

import urllib.request
from decimal import Decimal

from finance_tracker import config
from finance_tracker.convert import any_date_to_iso as _iso
from finance_tracker.storage.holdings import ensure_schema

AMFI_NAV_URL = config.AMFI_NAV_URL


def parse_amfi_nav(text, wanted):
    """Pick our funds out of AMFI's NAVAll.txt.

    Lines start with the scheme code and end with NAV;date, e.g.
      119800;INF200K01UT4;-;SBI LIQUID FUND;Direct Plan;Growth;4493.2340;22-Nov-2026
    AMFI has added columns in the middle before (Plan, Option), so we read
    the NAV and date from the END of the line, not by position.
    Returns {amfi_code: (iso_date, nav_string)}.
    """
    out = {}
    for line in text.splitlines():
        parts = line.split(";")
        if len(parts) < 6 or parts[0].strip() not in wanted:
            continue
        try:
            nav = Decimal(parts[-2].strip())
            out[parts[0].strip()] = (_iso(parts[-1]), str(nav))
        except Exception:
            continue  # "N.A." or a malformed row
    return out


def update_prices(conn, timeout=config.AMFI_TIMEOUT):
    """Fetch today's NAVs for every fund we hold. Returns how many were updated."""
    ensure_schema(conn)
    wanted = {
        r[0] for r in conn.execute("SELECT DISTINCT amfi FROM holdings WHERE amfi IS NOT NULL")
    }
    if not wanted:
        return 0
    req = urllib.request.Request(AMFI_NAV_URL, headers={"User-Agent": config.AMFI_USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read().decode("utf-8", "replace")
    found = parse_amfi_nav(text, wanted)
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO nav_prices (amfi, nav_date, nav) VALUES (?, ?, ?)",
            [(code, d, nav) for code, (d, nav) in found.items()],
        )
    return len(found)
