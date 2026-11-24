"""Category definitions and the built-in rules (no personal data in here).

Your own rules (names, lender, loan) are NOT in the code: they are read from
data/manual/category_rules.json, which is gitignored:

    {"rules": [{"pattern": "SOMENAME", "direction": "in", "category": "income"}]}

pattern is matched against the transaction text with all spaces removed;
direction is "in", "out" or null (both). They run before the built-in
SQUASHED rules, in file order.
"""

import json
import re
from pathlib import Path

from finance_tracker import config

PERSONAL_RULES_FILE = config.MANUAL_DIR / "category_rules.json"

# id: (label, kind, icon)
CATEGORIES = {
    "food": ("Food & dining", "spend", "food"),
    "groceries": ("Groceries", "spend", "cart"),
    "transport": ("Transport", "spend", "car"),
    "shopping": ("Shopping", "spend", "bag"),
    "health": ("Health", "spend", "health"),
    "bills": ("Bills & subscriptions", "spend", "bolt"),
    "personal": ("Personal care", "spend", "scissors"),
    "fun": ("Entertainment", "spend", "play"),
    "family": ("Family & gifts", "spend", "users"),
    "other": ("Other spending", "spend", "dots"),
    "income": ("Income", "income", "income"),
    "loan": ("Loan received", "loan", "income"),
    "repay": ("Loan outflow", "loan", "transfer"),
    "invest": ("Investment", "invest", "trend"),
    "transfer": ("Own transfer", "transfer", "transfer"),
    "card": ("Card bill", "transfer", "card"),
    "ignore": ("Test / refund", "ignore", "minus"),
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
    (
        r"ZOMATO|SWIGGY(?!.*INSTAMART)|DOMINO|MCDONALD|STARBUCKS|KFC|BURGER|CAFE|RESTAURANT|BAKE|BAKERY|DOSA|BIRYANI|\bHOTEL",
        "out",
        "food",
    ),
    (
        r"INSTAMART|ZEPTO|BLINKIT|BIGBASKET|BB ?NOW|DMART|RATNADEEP|RELIANCE (FRESH|SMART|RETAIL)|MORE RETAIL|SPENCER|GROCER|SUPERMARKET|KIRANA",
        "out",
        "groceries",
    ),
    (
        r"UBER|\bOLA\b|RAPIDO|IRCTC|METRO|REDBUS|INDIGO|AIR ?INDIA|FASTAG|PETROL|FUEL|HPCL|BPCL|INDIAN OIL|NAMMA YATRI",
        "out",
        "transport",
    ),
    (
        r"APOLLO|PHARM|HOSPITAL|CLINIC|DIAGNOSTIC|\b1MG\b|NETMEDS|PRACTO|MEDPLUS|\bLABS?\b",
        "out",
        "health",
    ),
    (r"AMAZON|FLIPKART|MYNTRA|AJIO|NYKAA|MEESHO|DECATHLON|IKEA|CROMA", "out", "shopping"),
    (
        r"AIRTEL|\bJIO\b|VODAFONE|\bVI\b|ACT ?FIBER|BROADBAND|ELECTRIC|TSSPDCL|BESCOM|TSNPDCL|\bWATER\b|\bGAS\b|NETFLIX|SPOTIFY|YOUTUBE|GOOGLE ?PLAY|APPLE\.COM|PRIME|HOTSTAR|ANTHROPIC|OPENAI|INSURANCE|LIC\b|POLICY",
        "out",
        "bills",
    ),
    (r"NATURALS|SALON|SPA\b|BARBER|GROOM", "out", "personal"),
    (r"BOOKMYSHOW|PVR|INOX|CINEPOLIS|DISTRICT|STEAM|PLAYSTATION", "out", "fun"),
]
_BUILTIN = [(re.compile(p, re.I), d, c) for p, d, c in BUILTIN]

# These run BEFORE the rules above, and match on the text with all spaces
# removed, because the PDF parser splits names and the bank misspells them.
# Your own rules of this kind (lender, relatives...) live in
# data/manual/category_rules.json and run before these; see personal_rules().
SQUASHED = [
    (r"ROPPEN|RAPIDO", "out", "transport"),  # Roppen Transportation = Rapido
    (
        r"REVSWEEP|SWEEPFROM|TRFTOFD",
        None,
        "transfer",
    ),  # money moving between savings and your own FD
]
_SQUASHED = [(re.compile(p, re.I), d, c) for p, d, c in SQUASHED]

# Small debits to a person's name are almost all Rapido / Uber bike rides
# (you pay the captain directly over UPI). Used only when nothing else matched,
# so a real merchant rule or your own choice always wins.
# Amounts are in paise, so ₹50 to ₹200.
RIDE_MIN, RIDE_MAX = 2000, 20000
_NOT_A_PERSON = re.compile(
    r"LIMITED|\bLTD\b|PVT|PRIVATE|ENTERPRISE|STORE|MART|XEROX|MOBILES?|SERVICE|"
    r"CENT(RE|ER)|TRADERS|ASSOCIATES|FOOD|TEA\b|BOOK|WALLET|GOOGLE|RAZORPAY|BHARATPE|"
    r"NATURAL|PATANJALI|DIVISE|BHOOJA",
    re.I,
)
# UPI ref hashes the bank glues onto the payee, and UPI handle suffixes.
_UPI_HASH = re.compile(r"^(PTM|ICI|HDF|AXI|SBI|IBL)[0-9a-f]{20,}", re.I)
_UPI_HANDLE = re.compile(r"paytm|okicici|okaxis|oksbi|okhdfcbank|ybl|postbank", re.I)


def _has_name(payee):
    """True if the payee has a real name in it, not just a phone number or a ref."""
    s = _UPI_HANDLE.sub("", _UPI_HASH.sub("", payee or ""))
    return sum(c.isalpha() for c in s) >= 3


# Categories that only make sense for money coming in.
_IN_ONLY = {"income", "loan"}


_personal_cache = {}


def personal_rules(path=None):
    """Your own squashed-text rules from category_rules.json, compiled. Empty if no file."""
    path = Path(path or PERSONAL_RULES_FILE)
    try:
        mtime = path.stat().st_mtime_ns
    except FileNotFoundError:
        return []
    cached = _personal_cache.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    data = json.loads(path.read_text())
    rules = [
        (re.compile(r["pattern"], re.I), r.get("direction"), r["category"])
        for r in data.get("rules", [])
    ]
    _personal_cache[path] = (mtime, rules)
    return rules
