"""Manual assets (gold): lots and rate live in data/manual/assets.json.

They can't be rebuilt from anywhere, so they are kept OUT of the database.
Never delete data/manual/.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from finance_tracker.files import write_json
from finance_tracker import config
from finance_tracker.convert import any_date_to_iso as _iso
from finance_tracker.convert import paise
from finance_tracker.market import ibja
from finance_tracker.market.ibja import GOLD_PURITIES

ASSETS_FILE = config.ASSETS_FILE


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
    write_json(path, assets)  # atomic: a crash never leaves a half-written file


def add_gold(bought_on, grams, paid_rupees, note="", path=ASSETS_FILE):
    grams, paid = Decimal(str(grams)), Decimal(str(paid_rupees))
    if grams <= 0 or paid < 0:
        raise ValueError("grams must be more than 0 and amount can't be negative")
    _iso(bought_on)
    assets = load_assets(path)
    next_id = max([g["id"] for g in assets["gold_lots"]] + [0]) + 1
    assets["gold_lots"].append(
        {
            "id": next_id,
            "bought_on": _iso(bought_on),
            "grams": str(grams),
            "paid": paise(paid),
            "note": str(note)[:80],
        }
    )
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
    assets["gold_rate"] = {
        "per_gram": paise(rate),
        "as_of": _iso(as_of or date.today()),
        "source": "manual",
        "purity": assets["gold_purity"],
    }
    save_assets(assets, path)


def update_gold_rate(path=ASSETS_FILE, timeout=config.IBJA_TIMEOUT, force=False):
    """Fetch today's IBJA rate for your chosen purity. Skipped if you have no gold."""
    assets = load_assets(path)
    if not assets["gold_lots"] and not force:
        return None
    rate = ibja.fetch_rate(assets["gold_purity"], timeout)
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
