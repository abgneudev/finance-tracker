"""Investments from the terminal.

    python -m finance_tracker.cli.investments data/manual/cams_cas.pdf   # load a CAS PDF
    python -m finance_tracker.cli.investments --prices                     # refresh fund prices now

Where things live:
  - CAS holdings and fund prices go in the database. Like bank data, they can
    always be rebuilt from the PDFs.
  - Gold (and anything else you type in) goes in data/manual/assets.json.
    It can't be rebuilt from anywhere, so it's kept OUT of the database.
    Never delete data/manual/.
"""

import sys

from finance_tracker import config
from finance_tracker.market.amfi import update_prices
from finance_tracker.market.ibja import GOLD_PURITIES
from finance_tracker.parsers.cas import parse_cas
from finance_tracker.services.gold import update_gold_rate
from finance_tracker.storage import db
from finance_tracker.storage.holdings import ensure_schema, save_cas


def main():
    config.load_env()
    conn = db.connect(config.db_path())
    ensure_schema(conn)
    if sys.argv[1:] == ["--prices"]:
        print(f"updated prices for {update_prices(conn)} fund(s)")
        try:
            rate = update_gold_rate()
            if rate:
                print(
                    f"gold: IBJA {GOLD_PURITIES[rate['purity']]} Rs {rate['per_gram'] / 100:,.2f}/g, "
                    f"{rate['as_of']} {rate['session']}"
                )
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
        sys.exit(
            "usage: python -m finance_tracker.cli.investments <cas.pdf>   "
            "or   python -m finance_tracker.cli.investments --prices"
        )


if __name__ == "__main__":
    main()
