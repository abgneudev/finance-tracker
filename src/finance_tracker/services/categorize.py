"""Categories for bank transactions (rules are in category_rules.py).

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

from finance_tracker.files import write_json
from finance_tracker import config
from finance_tracker.services.category_rules import (  # noqa: F401
    _BUILTIN,
    _IN_ONLY,
    _NOT_A_PERSON,
    _SQUASHED,
    BUILTIN,
    CATEGORIES,
    RIDE_MAX,
    RIDE_MIN,
    SQUASHED,
    _has_name,
    personal_rules,
)
from finance_tracker.storage.db import txn_identity

CATEGORIES_FILE = config.CATEGORIES_FILE


def txn_key(t):
    """Stable id for one transaction, the same one the database uses to dedupe."""
    return "|".join(
        str(x)
        for x in txn_identity(
            t["account"], t["date"], t["debit"], t["credit"], t["balance"], t["ref"]
        )
    )


def load_user(path=CATEGORIES_FILE):
    try:
        data = json.loads(Path(path).read_text())
    except FileNotFoundError:
        data = {}
    data.setdefault("payees", {})  # payee (lowercase) -> category
    data.setdefault("one", {})  # txn_key -> category
    return data


def _save_user(data, path=CATEGORIES_FILE):
    write_json(path, data, sort_keys=True)


def payee_key(payee):
    return " ".join(str(payee or "").lower().split())


def builtin(t, refunded_refs=frozenset()):
    """The obvious cases. Returns a category id or None."""
    amount = t["debit"] or t["credit"]
    if (
        amount <= 100
    ):  # ₹1 or less (amounts are in paise): account verification pings, not real money
        return "ignore"
    if t["credit"] and t["ref"] and t["ref"] in refunded_refs:
        return "ignore"  # money coming back for an earlier debit with the same UPI ref
    text = f"{t['payee'] or ''} | {t['description'] or ''}"
    squashed = re.sub(r"\s+", "", text)
    direction = "out" if t["debit"] else "in"
    for rx, d, cat in [*personal_rules(), *_SQUASHED]:
        if (d is None or d == direction) and rx.search(squashed):
            return cat
    for rx, d, cat in _BUILTIN:
        if (d is None or d == direction) and rx.search(text):
            return cat
    payee = t["payee"] or ""
    if (
        direction == "out"
        and RIDE_MIN <= amount <= RIDE_MAX
        and _has_name(payee)
        and not _NOT_A_PERSON.search(re.sub(r"\s+", "", payee))
    ):
        return "transport"
    if direction == "in":
        return "income"  # anything coming in that no rule above claimed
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
        if (rule in _IN_ONLY) == bool(t["credit"]) or kind in ("transfer", "ignore"):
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
