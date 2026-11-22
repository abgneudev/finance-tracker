"""Categories for bank transactions.

Every transaction gets a category, worked out in this order:
  1. your choice for that one transaction        (you, "just this one")
  2. your rule for that payee                    (you, "all from this payee")
  3. a built-in rule for the obvious cases       (auto)
  4. nothing: it shows up as "to review" in the ledger

Your choices live in data/manual/categories.json, NOT in the database, so
rebuilding the database from the PDFs never loses them.

Each category has a kind. Only "spend" counts as spending; the rest is money
coming in, being saved, or moving between your own pockets.
"""
import json
import re
from pathlib import Path

CATEGORIES_FILE = Path(__file__).with_name("data") / "manual" / "categories.json"

# id: (label, kind, icon)
CATEGORIES = {
    "food":      ("Food & dining", "spend", "food"),
    "groceries": ("Groceries", "spend", "cart"),
    "transport": ("Transport", "spend", "car"),
    "shopping":  ("Shopping", "spend", "bag"),
    "health":    ("Health", "spend", "health"),
    "bills":     ("Bills & subscriptions", "spend", "bolt"),
    "personal":  ("Personal care", "spend", "scissors"),
    "fun":       ("Entertainment", "spend", "play"),
    "family":    ("Family & gifts", "spend", "users"),
    "other":     ("Other spending", "spend", "dots"),
    "income":    ("Income", "income", "income"),
    "invest":    ("Investment", "invest", "trend"),
    "transfer":  ("Own transfer", "transfer", "transfer"),
    "card":      ("Card bill", "transfer", "card"),
    "ignore":    ("Test / refund", "ignore", "minus"),
}

# Built-in rules: (regex on "COUNTERPARTY | DESCRIPTION", direction, category).
# direction: "out" = debits only, "in" = credits only, None = both. First match wins.
BUILTIN = [
    (r"AUTO ?DEBIT|^ATD/|ATD/AUTO DEBIT CC", "out", "card"),
    (r"(^|\W)SELF(\W|$)", None, "transfer"),
    (r"MUTUAL FUND|\bICCL\b|INDIAN CLEARING CORP|BSE STAR|NSE CLEARING", "out", "invest"),
    (r"\bSGB\b|SOVEREIGN GOLD|DIGITAL GOLD|SAFEGOLD|MMTC", "out", "invest"),
    (r"SALARY|\bSAL\b|PAYROLL", "in", "income"),
    (r"\bFAMILY\b", "out", "family"),
    (r"PRIVATE LIMITED|PVT\.? ?LTD", "in", "income"),
    (r"INT\.? ?PD|INTEREST|\bINT\.COLL", "in", "income"),
    (r"REFUND|REVERSAL|\bRFND|CASHBACK", "in", "ignore"),
    (r"ZOMATO|SWIGGY(?!.*INSTAMART)|DOMINO|MCDONALD|STARBUCKS|KFC|BURGER|CAFE|RESTAURANT|BAKE|BAKERY|DOSA|BIRYANI|\bHOTEL", "out", "food"),
    (r"INSTAMART|ZEPTO|BLINKIT|BIGBASKET|BB ?NOW|DMART|RATNADEEP|RELIANCE (FRESH|SMART|RETAIL)|MORE RETAIL|SPENCER|GROCER|SUPERMARKET|KIRANA", "out", "groceries"),
    (r"UBER|\bOLA\b|RAPIDO|IRCTC|METRO|REDBUS|INDIGO|AIR ?INDIA|FASTAG|PETROL|FUEL|HPCL|BPCL|INDIAN OIL|NAMMA YATRI", "out", "transport"),
    (r"APOLLO|PHARM|HOSPITAL|CLINIC|DIAGNOSTIC|\b1MG\b|NETMEDS|PRACTO|MEDPLUS|\bLABS?\b", "out", "health"),
    (r"AMAZON|FLIPKART|MYNTRA|AJIO|NYKAA|MEESHO|DECATHLON|IKEA|CROMA", "out", "shopping"),
    (r"AIRTEL|\bJIO\b|VODAFONE|\bVI\b|ACT ?FIBER|BROADBAND|ELECTRIC|TSSPDCL|BESCOM|TSNPDCL|\bWATER\b|\bGAS\b|NETFLIX|SPOTIFY|YOUTUBE|GOOGLE ?PLAY|APPLE\.COM|PRIME|HOTSTAR|ANTHROPIC|OPENAI|INSURANCE|LIC\b|POLICY", "out", "bills"),
    (r"NATURALS|SALON|SPA\b|BARBER|GROOM", "out", "personal"),
    (r"BOOKMYSHOW|PVR|INOX|CINEPOLIS|DISTRICT|STEAM|PLAYSTATION", "out", "fun"),
]
_BUILTIN = [(re.compile(p, re.I), d, c) for p, d, c in BUILTIN]


def txn_key(t):
    """Stable id for one transaction, the same one the database uses to dedupe."""
    return "|".join(str(x) for x in (t["account"], t["date"], t["debit"], t["credit"], t["balance"], t["ref"] or ""))


def load_user(path=CATEGORIES_FILE):
    try:
        data = json.loads(Path(path).read_text())
    except FileNotFoundError:
        data = {}
    data.setdefault("payees", {})  # payee (lowercase) -> category
    data.setdefault("one", {})     # txn_key -> category
    return data


def _save_user(data, path=CATEGORIES_FILE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    tmp.replace(path)


def payee_key(payee):
    return " ".join(str(payee or "").lower().split())


def builtin(t, refunded_refs=frozenset()):
    """The obvious cases. Returns a category id or None."""
    amount = t["debit"] or t["credit"]
    if amount <= 100:  # ₹1 or less: account verification pings, not real money
        return "ignore"
    if t["credit"] and t["ref"] and t["ref"] in refunded_refs:
        return "ignore"  # money coming back for an earlier debit with the same UPI ref
    text = f"{t['payee'] or ''} | {t['description'] or ''}"
    direction = "out" if t["debit"] else "in"
    for rx, d, cat in _BUILTIN:
        if (d is None or d == direction) and rx.search(text):
            return cat
    return None


def classify(t, user, refunded_refs=frozenset()):
    """Returns (category_id or None, source) where source is 'you', 'auto' or None."""
    one = user["one"].get(txn_key(t))
    if one in CATEGORIES:
        return one, "you"
    rule = user["payees"].get(payee_key(t["payee"]))
    if rule in CATEGORIES:
        # a payee rule only applies in the direction it makes sense:
        # "Swiggy = food" shouldn't turn a Swiggy refund into spending
        kind = CATEGORIES[rule][1]
        if (kind == "income") == bool(t["credit"]) or kind in ("transfer", "ignore"):
            return rule, "you"
    cat = builtin(t, refunded_refs)
    return (cat, "auto") if cat else (None, None)


def set_category(category, key=None, payee=None, path=CATEGORIES_FILE):
    """Save your choice: for one transaction (key) or every transaction from a payee."""
    if category not in CATEGORIES and category != "":
        raise ValueError("unknown category")
    data = load_user(path)
    if payee:
        pk = payee_key(payee)
        if category:
            data["payees"][pk] = category
        else:
            data["payees"].pop(pk, None)
        if key:
            data["one"].pop(key, None)  # the payee rule now decides this one too
    elif key:
        if category:
            data["one"][key] = category
        else:
            data["one"].pop(key, None)
    else:
        raise ValueError("need a transaction or a payee")
    _save_user(data, path)


def catalogue():
    """For the page: [{id, label, kind, icon}]."""
    return [{"id": k, "label": v[0], "kind": v[1], "icon": v[2]} for k, v in CATEGORIES.items()]
