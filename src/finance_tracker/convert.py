"""Money and date helpers. Money is always stored as integer paise.

Two money helpers on purpose; they are NOT interchangeable:
  - to_paise(text): text from a bank statement cell, cut off past 2 decimals
  - paise(amount):  a rupee number (Decimal, float, str), rounded to the nearest paisa
"""

from datetime import date, datetime
from decimal import Decimal


def to_paise(text):
    s = (text or "").strip()
    if s.startswith("(-)"):
        return -_to_paise_raw(s[3:].strip())
    return _to_paise_raw(text)


def _to_paise_raw(text):
    """'1,234.50' -> 123450. Empty cell -> 0."""
    text = (text or "").replace(",", "").strip()
    return int(Decimal(text) * 100) if text else 0


def paise(amount):
    """Decimal rupees -> integer paise."""
    return int((Decimal(str(amount)) * 100).quantize(Decimal(1)))


def to_iso(text, fmt):
    """A date in one known format -> 'YYYY-MM-DD'."""
    return datetime.strptime(text.strip(), fmt).date().isoformat()


def any_date_to_iso(d):
    """A date object, or text in any of a few formats -> 'YYYY-MM-DD'."""
    if isinstance(d, (date, datetime)):
        return d.strftime("%Y-%m-%d")
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y"):
        try:
            return datetime.strptime(str(d).strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    raise ValueError(f"unrecognised date: {d!r}")
