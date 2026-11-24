"""Gold benchmark rate from IBJA (ibjarates.com)."""

import re
import urllib.request
from datetime import datetime
from decimal import Decimal

from finance_tracker import config
from finance_tracker.convert import paise

IBJA_URL = config.IBJA_URL
GOLD_PURITIES = {"999": "24K", "916": "22K"}
BROWSER_UA = config.IBJA_USER_AGENT


def parse_ibja(html, purity="999"):
    """Latest IBJA benchmark rate for one purity, from ibjarates.com.

    The page has AM and PM tables, one row per day, quoted per 10 grams:
      <td data-label="PM"><strong>20/11/2026</strong></td><td data-label="Gold 999">123893</td>...
    We take the newest day, and that day's PM rate if it's out, else AM.
    IBJA rates exclude 3% GST and making charges.
    """
    best = None
    rows = re.finditer(
        r'data-label="(AM|PM)"[^>]*>\s*<strong>\s*(\d{2}/\d{2}/\d{4})\s*</strong>\s*</td>(.*?)</tr>',
        html,
        re.S,
    )
    for m in rows:
        cells = dict(re.findall(r'data-label="([^"]+)"[^>]*>\s*([\d.]+)\s*<', m.group(3)))
        value = cells.get(f"Gold {purity}")
        if not value:
            continue
        day = datetime.strptime(m.group(2), "%d/%m/%Y").date()
        key = (day, m.group(1) == "PM")
        if best is None or key > best[0]:
            best = (key, Decimal(value))
    if best is None:
        raise ValueError("couldn't find IBJA gold rates on the page (layout may have changed)")
    (day, is_pm), per_10g = best
    return {
        "per_gram": paise(per_10g / 10),
        "as_of": day.isoformat(),
        "session": "PM" if is_pm else "AM",
        "source": "IBJA",
        "purity": purity,
    }


def fetch_rate(purity, timeout):
    """Download the IBJA page and return the latest rate for `purity`."""
    req = urllib.request.Request(IBJA_URL, headers={"User-Agent": BROWSER_UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", "replace")
    return parse_ibja(html, purity)
