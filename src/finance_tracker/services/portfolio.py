"""Overview and Investments screens: holdings, gold and cash, valued in paise."""

from decimal import Decimal

from finance_tracker.convert import paise
from finance_tracker.services import gold as inv
from finance_tracker.services.stamp import db_path, db_stamp
from finance_tracker.storage import queries as q


def category(kind, fund_type, name):
    if kind == "equity":
        return "STOCKS"
    if kind == "bond":
        return "BONDS"
    if "liquid" in (name or "").lower():
        return "LIQUID"
    return (fund_type or "OTHER").upper()


def portfolio():
    """Everything the Overview and Investments screens need, in paise."""
    holdings, cas = [], None
    accounts = []
    try:
        with q.connect(db_path()) as conn:
            accounts = q.accounts(conn)
            cas, rows = q.latest_holdings(conn)
    except FileNotFoundError:
        rows = []
    for kind, name, ftype, qty, cost, price, price_date, value, amfi, nav, nav_date in rows:
        if nav:  # a newer daily price than the statement: revalue with it
            value = paise(Decimal(qty) * Decimal(nav))
            price, price_date = nav, nav_date
        holdings.append(
            {
                "kind": kind,
                "name": name,
                "category": category(kind, ftype, name),
                "quantity": qty,
                "cost": cost,
                "value": value,
                "price": price,
                "price_date": price_date,
                "live": bool(nav),
            }
        )

    assets = inv.load_assets()
    lots = assets.get("gold_lots", [])
    rate = assets.get("gold_rate")
    grams = sum((Decimal(l["grams"]) for l in lots), Decimal(0))
    gold_paid = sum(g["paid"] for g in lots)
    gold_value = (
        int((Decimal(grams) * rate["per_gram"]).quantize(Decimal(1))) if rate else gold_paid
    )
    per_lot = []
    for g in lots:
        v = (
            int((Decimal(g["grams"]) * rate["per_gram"]).quantize(Decimal(1)))
            if rate
            else g["paid"]
        )
        per_lot.append(dict(g, value=v))
    gold = {
        "lots": per_lot,
        "grams": str(grams),
        "paid": gold_paid,
        "value": gold_value,
        "rate": rate,
        "purity": assets.get("gold_purity", "999"),
        "purities": inv.GOLD_PURITIES,
    }

    cash = [
        {"label": f"{b} ••{l4}", "value": bal or 0, "as_of": as_of}
        for b, l4, bal, as_of in accounts
    ]
    by_cat = {}
    for h in holdings:
        by_cat[h["category"]] = by_cat.get(h["category"], 0) + h["value"]
    if lots:
        by_cat["GOLD"] = gold_value
    parts = [{"label": "BANK", "value": sum(c["value"] for c in cash)}] + [
        {"label": k, "value": v} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])
    ]
    return {
        "stamp": db_stamp(),
        "net_worth": sum(p["value"] for p in parts),
        "parts": parts,
        "cash": cash,
        "cas": cas,
        "holdings": holdings,
        "gold": gold,
    }


def gold_action(action, body):
    """Returns an optional warning for the page (e.g. IBJA unreachable)."""
    if action == "add":
        inv.add_gold(body["date"], body["grams"], body["paid"], body.get("note", ""))
        if inv.load_assets().get("gold_rate"):
            return None
        action = "refresh"  # first gold: fetch a rate straight away
    if action == "delete":
        inv.delete_gold(body["id"])
        return None
    if action == "rate":
        inv.set_gold_rate(body["rate"])
        return None
    if action == "purity":
        inv.set_gold_purity(str(body["purity"]))
        action = "refresh"
    if action == "refresh":
        try:
            inv.update_gold_rate(force=True)
        except Exception as exc:
            return f"couldn't reach IBJA ({type(exc).__name__}). Set a rate yourself below."
        return None
    raise ValueError("unknown gold action")
