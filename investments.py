"""Investments (split into the finance_tracker package; this file re-exports it).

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
import sys

from finance_tracker import config
from finance_tracker.convert import any_date_to_iso as _iso  # noqa: F401
from finance_tracker.convert import paise  # noqa: F401
from finance_tracker.market.amfi import AMFI_NAV_URL, parse_amfi_nav, update_prices  # noqa: F401
from finance_tracker.market.ibja import BROWSER_UA, GOLD_PURITIES, IBJA_URL, parse_ibja  # noqa: F401
from finance_tracker.parsers.cas import parse_cas  # noqa: F401
from finance_tracker.services.gold import (  # noqa: F401
    ASSETS_FILE, add_gold, delete_gold, load_assets, save_assets, set_gold_purity,
    set_gold_rate, update_gold_rate)
from finance_tracker.storage.holdings import SCHEMA, ensure_schema, save_cas  # noqa: F401


if __name__ == "__main__":
    import db

    config.load_env()
    conn = db.connect(config.db_path())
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
        data = parse_cas(sys.argv[1], config.cas_passwords())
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