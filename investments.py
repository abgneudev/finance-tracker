"""Investments: CAS statements (mutual funds, and later stocks/ETFs/bonds),
daily fund prices from AMFI, and manual assets like gold.

Run on its own:
    python investments.py data/manual/cams_cas.pdf    # load a CAS PDF
    python investments.py --prices                      # refresh fund prices now

Where things live:
  - CAS holdings and fund prices go in the database. Like bank data, they can
    always be rebuilt from the PDFs.
  - Gold (and anything else you type in) goes in data/manual/assets.json.
    It can't be rebuilt from anywhere, so it's kept OUT of the database.
    Never delete data/manual/.
"""
import json
import os
import re
import sys
import urllib.request
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS cas_statements (
    id            INTEGER PRIMARY KEY,
    message_id    TEXT,                 -- Gmail message, NULL for local files
    source        TEXT NOT NULL,        -- CAMS | KFINTECH | CDSL | NSDL
    period_from   TEXT,
    period_to     TEXT NOT NULL,        -- holdings are as of this date
    raw_pdf_path  TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (source, period_from, period_to)
);

-- one row per holding in a statement (a snapshot, not a running ledger)
CREATE TABLE IF NOT EXISTS holdings (
    id          INTEGER PRIMARY KEY,
    cas_id      INTEGER NOT NULL REFERENCES cas_statements(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,          -- mf | equity | bond
    name        TEXT NOT NULL,
    isin        TEXT,
    amfi        TEXT,                   -- AMFI scheme code, used to fetch daily NAV
    folio       TEXT,
    fund_type   TEXT,                   -- EQUITY | DEBT | ... (mutual funds)
    quantity    TEXT NOT NULL,          -- units or shares, exact decimal as text
    cost        INTEGER,                -- paise, what you paid (if the CAS says)
    price       TEXT NOT NULL,          -- NAV or share price on price_date
    price_date  TEXT NOT NULL,
    value       INTEGER NOT NULL        -- paise, quantity x price on price_date
);

-- daily mutual fund prices from AMFI
CREATE TABLE IF NOT EXISTS nav_prices (
    amfi      TEXT NOT NULL,
    nav_date  TEXT NOT NULL,
    nav       TEXT NOT NULL,
    PRIMARY KEY (amfi, nav_date)
);
"""

AMFI_NAV_URL = "https://www.amfiindia.com/spages/NAVAll.txt"
IBJA_URL = "https://ibjarates.com/"
GOLD_PURITIES = {"999": "24K", "916": "22K"}
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
ASSETS_FILE = Path(__file__).with_name("data") / "manual" / "assets.json"


def ensure_schema(conn):
    conn.executescript(SCHEMA)


def paise(amount):
    """Decimal rupees -> integer paise."""
    return int((Decimal(str(amount)) * 100).quantize(Decimal(1)))


def _iso(d):
    if isinstance(d, (date, datetime)):
        return d.strftime("%Y-%m-%d")
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y"):
        try:
            return datetime.strptime(str(d).strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    raise ValueError(f"unrecognised date: {d!r}")


# ---------------------------------------------------------------- CAS -------

def parse_cas(path, passwords):
    """Read a CAS PDF with casparser. Tries each password in turn.

    Returns {"source", "period_from", "period_to", "holdings": [...]}.
    Handles CAMS/KFintech (mutual funds) and CDSL/NSDL (mutual funds, stocks, bonds).
    """
    import casparser  # imported here so the rest of the app works without it

    last_error = None
    for pw in [p for p in passwords if p]:
        try:
            data = casparser.read_cas_pdf(str(path), pw)
            break
        except Exception as exc:  # wrong password or unreadable: try the next one
            last_error = exc
    else:
        raise ValueError(f"could not open CAS with any configured password: {last_error}")

    source = str(getattr(data.file_type, "value", data.file_type))
    warnings = getattr(data, "parse_warnings", []) or []
    if warnings:
        raise ValueError(f"casparser flagged {len(warnings)} problem(s): {warnings[0]}")
    period = data.statement_period
    out = {
        "source": source,
        "period_from": _iso(period.from_) if period.from_ else None,
        "period_to": _iso(period.to),
        "holdings": [],
    }

    if source in ("CAMS", "KFINTECH"):
        for folio in data.folios:
            for s in folio.schemes:
                if s.close == 0:
                    continue  # fully redeemed
                v = s.valuation
                out["holdings"].append({
                    "kind": "mf", "name": s.scheme, "isin": s.isin, "amfi": s.amfi,
                    "folio": folio.folio, "fund_type": s.type,
                    "quantity": str(s.close),
                    "cost": paise(v.cost) if v.cost is not None else None,
                    "price": str(v.nav), "price_date": _iso(v.date), "value": paise(v.value),
                })
    else:  # CDSL / NSDL: holdings are valued as of the statement's end date
        as_of = out["period_to"]
        for acct in data.accounts:
            for mf in acct.mutual_funds:
                if mf.balance == 0:
                    continue
                out["holdings"].append({
                    "kind": "mf", "name": mf.name or mf.isin, "isin": mf.isin, "amfi": mf.amfi,
                    "folio": mf.folio, "fund_type": mf.type, "quantity": str(mf.balance),
                    "cost": paise(mf.total_cost) if mf.total_cost is not None else None,
                    "price": str(mf.nav), "price_date": as_of, "value": paise(mf.value),
                })
            for eq in acct.equities:
                if eq.num_shares == 0:
                    continue
                out["holdings"].append({
                    "kind": "equity", "name": eq.name or eq.isin, "isin": eq.isin, "amfi": None,
                    "folio": None, "fund_type": None, "quantity": str(eq.num_shares),
                    "cost": None, "price": str(eq.price), "price_date": as_of, "value": paise(eq.value),
                })
            for bd in getattr(acct, "bonds", []) or []:
                qty = getattr(bd, "num_bonds", None)
                val = getattr(bd, "value", None)
                if not qty or val is None:
                    continue
                out["holdings"].append({
                    "kind": "bond", "name": getattr(bd, "name", None) or bd.isin, "isin": bd.isin,
                    "amfi": None, "folio": None, "fund_type": None, "quantity": str(qty),
                    "cost": None, "price": str(Decimal(str(val)) / Decimal(str(qty))),
                    "price_date": as_of, "value": paise(val),
                })
    return out


def save_cas(conn, data, raw_pdf_path, message_id=None):
    """Store one CAS snapshot. Returns (cas_id, holdings_saved) or None if already saved."""
    ensure_schema(conn)
    with conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO cas_statements
               (message_id, source, period_from, period_to, raw_pdf_path)
               VALUES (?, ?, ?, ?, ?)""",
            (message_id, data["source"], data["period_from"], data["period_to"], str(raw_pdf_path)),
        )
        if cur.rowcount == 0:
            return None
        cas_id = cur.lastrowid
        conn.executemany(
            """INSERT INTO holdings (cas_id, kind, name, isin, amfi, folio, fund_type,
                                     quantity, cost, price, price_date, value)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [(cas_id, h["kind"], h["name"], h["isin"], h["amfi"], h["folio"], h["fund_type"],
              h["quantity"], h["cost"], h["price"], h["price_date"], h["value"])
             for h in data["holdings"]],
        )
    return cas_id, len(data["holdings"])


# ---------------------------------------------------------- AMFI prices ------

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


def update_prices(conn, timeout=30):
    """Fetch today's NAVs for every fund we hold. Returns how many were updated."""
    ensure_schema(conn)
    wanted = {r[0] for r in conn.execute("SELECT DISTINCT amfi FROM holdings WHERE amfi IS NOT NULL")}
    if not wanted:
        return 0
    req = urllib.request.Request(AMFI_NAV_URL, headers={"User-Agent": "finance-tracker"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        text = resp.read().decode("utf-8", "replace")
    found = parse_amfi_nav(text, wanted)
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO nav_prices (amfi, nav_date, nav) VALUES (?, ?, ?)",
            [(code, d, nav) for code, (d, nav) in found.items()],
        )
    return len(found)


# ------------------------------------------------- manual assets (gold) -------

def load_assets(path=ASSETS_FILE):
    try:
        assets = json.loads(Path(path).read_text())
    except FileNotFoundError:
        assets = {}
    assets.setdefault("gold_lots", [])
    assets.setdefault("gold_rate", None)
    assets.setdefault("gold_purity", "999")
    return assets


def save_assets(assets, path=ASSETS_FILE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(assets, indent=2))
    tmp.replace(path)  # atomic: a crash never leaves a half-written file


def add_gold(bought_on, grams, paid_rupees, note="", path=ASSETS_FILE):
    grams, paid = Decimal(str(grams)), Decimal(str(paid_rupees))
    if grams <= 0 or paid < 0:
        raise ValueError("grams must be more than 0 and amount can't be negative")
    _iso(bought_on)
    assets = load_assets(path)
    next_id = max([g["id"] for g in assets["gold_lots"]] + [0]) + 1
    assets["gold_lots"].append({
        "id": next_id, "bought_on": _iso(bought_on), "grams": str(grams),
        "paid": paise(paid), "note": str(note)[:80],
    })
    save_assets(assets, path)


def delete_gold(lot_id, path=ASSETS_FILE):
    assets = load_assets(path)
    assets["gold_lots"] = [g for g in assets["gold_lots"] if g["id"] != int(lot_id)]
    save_assets(assets, path)


def set_gold_rate(per_gram_rupees, as_of=None, path=ASSETS_FILE):
    """Manual fallback, for when the IBJA site can't be reached."""
    rate = Decimal(str(per_gram_rupees))
    if rate <= 0:
        raise ValueError("gold rate must be more than 0")
    assets = load_assets(path)
    assets["gold_rate"] = {"per_gram": paise(rate), "as_of": _iso(as_of or date.today()),
                           "source": "manual", "purity": assets["gold_purity"]}
    save_assets(assets, path)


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
        html, re.S)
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
    return {"per_gram": paise(per_10g / 10), "as_of": day.isoformat(),
            "session": "PM" if is_pm else "AM", "source": "IBJA", "purity": purity}


def update_gold_rate(path=ASSETS_FILE, timeout=20, force=False):
    """Fetch today's IBJA rate for your chosen purity. Skipped if you have no gold."""
    assets = load_assets(path)
    if not assets["gold_lots"] and not force:
        return None
    req = urllib.request.Request(IBJA_URL, headers={"User-Agent": BROWSER_UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", "replace")
    rate = parse_ibja(html, assets["gold_purity"])
    assets = load_assets(path)  # re-read: don't overwrite a lot added while we were fetching
    assets["gold_rate"] = rate
    save_assets(assets, path)
    return rate


def set_gold_purity(purity, path=ASSETS_FILE):
    if purity not in GOLD_PURITIES:
        raise ValueError("purity must be 999 (24K) or 916 (22K)")
    assets = load_assets(path)
    assets["gold_purity"] = purity
    save_assets(assets, path)


if __name__ == "__main__":
    from dotenv import load_dotenv

    import db

    load_dotenv(Path(__file__).with_name(".env"))
    conn = db.connect(os.environ["DB_PATH"])
    ensure_schema(conn)
    if sys.argv[1:] == ["--prices"]:
        print(f"updated prices for {update_prices(conn)} fund(s)")
        try:
            rate = update_gold_rate()
            if rate:
                print(f"gold: IBJA {GOLD_PURITIES[rate['purity']]} Rs {rate['per_gram'] / 100:,.2f}/g, "
                      f"{rate['as_of']} {rate['session']}")
        except Exception as exc:
            print(f"couldn't fetch the gold rate right now: {exc}")
    elif len(sys.argv) == 2:
        pws = [os.environ.get("CAS_PASSWORD"), os.environ.get("CDSL_CAS_PASSWORD")]
        data = parse_cas(sys.argv[1], pws)
        result = save_cas(conn, data, sys.argv[1])
        if result is None:
            print("already saved, nothing new")
        else:
            print(f"saved {data['source']} CAS as of {data['period_to']}: {result[1]} holdings")
            try:
                print(f"updated prices for {update_prices(conn)} fund(s)")
            except Exception as exc:
                print(f"couldn't fetch prices right now ({exc}); the CAS values are used meanwhile")
    else:
        sys.exit("usage: python investments.py <cas.pdf>   or   python investments.py --prices")