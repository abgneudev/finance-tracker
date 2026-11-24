"""Characterization tests for categories: lock in today's behaviour.

Only generic keywords are used to trigger the built-in rules, with invented
business and person names.
"""

import json

import pytest

from finance_tracker.services import categorize as cats

REFUND_REF = "400000000001"


def t(
    payee=None,
    description="",
    debit=0,
    credit=0,
    ref=None,
    account="4321",
    date="2024-03-05",
    balance=100000,
):
    return {
        "payee": payee,
        "description": description,
        "debit": debit,
        "credit": credit,
        "ref": ref,
        "account": account,
        "date": date,
        "balance": balance,
    }


def empty_user():
    return {"payees": {}, "one": {}}


# ----------------------------------------------------------- identifiers


def test_txn_key():
    assert cats.txn_key(t(debit=25000, balance=975000)) == "4321|2024-03-05|25000|0|975000|"
    assert (
        cats.txn_key(t(credit=100, ref="412345678901"))
        == "4321|2024-03-05|0|100|100000|412345678901"
    )


@pytest.mark.parametrize(
    "payee, expected",
    [
        ("  ASHA   Verma ", "asha verma"),
        ("GLOW SALON", "glow salon"),
        (None, ""),
        ("", ""),
    ],
)
def test_payee_key(payee, expected):
    assert cats.payee_key(payee) == expected


def test_catalogue_lists_every_category_in_order():
    out = cats.catalogue()
    assert [c["id"] for c in out] == [
        "food",
        "groceries",
        "transport",
        "shopping",
        "health",
        "bills",
        "personal",
        "fun",
        "family",
        "other",
        "income",
        "loan",
        "repay",
        "invest",
        "transfer",
        "card",
        "ignore",
    ]
    assert out[0] == {"id": "food", "label": "Food & dining", "kind": "spend", "icon": "food"}
    assert {c["kind"] for c in out} == {"spend", "income", "loan", "invest", "transfer", "ignore"}


# ------------------------------------------------------- built-in rules


@pytest.mark.parametrize(
    "txn, expected",
    [
        # tiny amounts are verification pings
        (t("ANYONE", debit=100), "ignore"),
        (t("ANYONE", credit=1), "ignore"),
        # squashed rules: matched with spaces removed, before everything else
        (t("FD", "TRF TO FD 0001", debit=5000000), "transfer"),
        (t("FD", "REV SWEEP FROM FD", credit=5000000), "transfer"),
        # direction-aware built-ins
        (t("CARD", "AUTO DEBIT CC 0000", debit=500000), "card"),
        (t("SELF", "IMPS/SELF/OWN ACCOUNT", debit=500000), "transfer"),
        (t("SELF", "IMPS/SELF/OWN ACCOUNT", credit=500000), "transfer"),
        (t("EXAMPLE MUTUAL FUND", "ACH/EXAMPLE MUTUAL FUND", debit=500000), "invest"),
        (t("ACME TECH", "NEFT/ACME TECH/SALARY MAR", credit=5000000), "income"),
        (t("ACME TECH PVT LTD", "NEFT/ACME TECH PVT LTD", credit=5000000), "income"),
        (t("FAKE BANK", "INTEREST CREDITED", credit=1234), "income"),
        (t("SHOP", "REFUND FROM SHOP", credit=50000), "ignore"),
        (t("SHOP", "UPI REVERSAL", credit=50000), "ignore"),
        (t("SUNRISE RESTAURANT", "POS/SUNRISE RESTAURANT", debit=50000), "food"),
        (t("GREENLEAF SUPERMARKET", "POS/GREENLEAF SUPERMARKET", debit=50000), "groceries"),
        (t("CITY METRO RAIL", "POS/CITY METRO RAIL", debit=50000), "transport"),
        (t("CITY CLINIC", "POS/CITY CLINIC", debit=50000), "health"),
        (t("FASTNET BROADBAND", "ACH/FASTNET BROADBAND", debit=50000), "bills"),
        (t("GLOW SALON", "POS/GLOW SALON", debit=50000), "personal"),
        (t("FAMILY SUPPORT", "IMPS/FAMILY SUPPORT", debit=50000), "family"),
        # a debit-only rule doesn't fire for credits: any unclaimed credit is income
        (t("SUNRISE RESTAURANT", "POS/SUNRISE RESTAURANT", credit=50000), "income"),
        (t("SOMEONE", "NEFT/SOMETHING", credit=50000), "income"),
        # unclaimed big debit: nothing
        (t("SOMEONE", "NEFT/SOMETHING", debit=5000000), None),
    ],
)
def test_builtin(txn, expected):
    assert cats.builtin(txn) == expected


def test_builtin_rule_order_first_match_wins():
    # SELF (transfer) comes before SALARY (income)
    assert cats.builtin(t("SELF", "SELF SALARY", credit=5000000)) == "transfer"


def test_builtin_refund_by_matching_upi_ref():
    credit = t("ASHA VERMA", "UPI/x", credit=50000, ref=REFUND_REF)
    assert cats.builtin(credit, frozenset({REFUND_REF})) == "ignore"
    assert cats.builtin(credit, frozenset()) == "income"
    # a debit with that ref is not a refund
    assert (
        cats.builtin(
            t("ASHA VERMA", "UPI/x", debit=500000, ref=REFUND_REF), frozenset({REFUND_REF})
        )
        is None
    )


RIDE_DESC = "UPI/MEERA N/meera.n@okfakebank/Ride/FAKE BANK/400000000003/x"


@pytest.mark.parametrize(
    "payee, amount, expected",
    [
        ("MEERA NAIR", 15000, "transport"),  # small debit to a person: a bike ride
        ("MEERA NAIR", cats.RIDE_MIN, "transport"),
        ("MEERA NAIR", cats.RIDE_MAX, "transport"),
        ("MEERA NAIR", cats.RIDE_MIN - 1, None),
        ("MEERA NAIR", cats.RIDE_MAX + 1, None),
        ("MEERA STORE", 15000, None),  # a business, not a person
        ("MEERA ENTERPRISES", 15000, None),
        ("9876500000", 15000, None),  # no name, just digits
        ("PTM0123456789abcdef0123456789", 15000, None),  # only a UPI hash
    ],
)
def test_builtin_small_ride_heuristic(payee, amount, expected):
    assert cats.builtin(t(payee, RIDE_DESC, debit=amount)) == expected


def test_ride_amount_limits():
    assert (cats.RIDE_MIN, cats.RIDE_MAX) == (2000, 20000)


# ------------------------------------------------------------- classify


def test_classify_per_transaction_choice_wins():
    txn = t("SUNRISE RESTAURANT", "POS/SUNRISE RESTAURANT", debit=50000)
    user = {"payees": {"sunrise restaurant": "shopping"}, "one": {cats.txn_key(txn): "fun"}}
    assert cats.classify(txn, user) == ("fun", "you")


def test_classify_ignores_unknown_saved_categories():
    txn = t("SUNRISE RESTAURANT", "POS/SUNRISE RESTAURANT", debit=50000)
    user = {"payees": {"sunrise restaurant": "nonsense"}, "one": {cats.txn_key(txn): "nonsense"}}
    assert cats.classify(txn, user) == ("food", "auto")


def test_classify_payee_rule_matches_normalised_name():
    user = {"payees": {"asha verma": "family"}, "one": {}}
    assert cats.classify(t("  ASHA   Verma", "UPI/x", debit=500000), user) == ("family", "you")


def test_classify_spend_payee_rule_skips_credits():
    user = {"payees": {"asha verma": "food"}, "one": {}}
    assert cats.classify(t("ASHA VERMA", "UPI/x", credit=500000), user) == ("income", "auto")


def test_classify_income_payee_rule_only_for_credits():
    user = {"payees": {"asha verma": "income"}, "one": {}}
    assert cats.classify(t("ASHA VERMA", "UPI/x", credit=500000), user) == ("income", "you")
    assert cats.classify(t("ASHA VERMA", "UPI/x", debit=500000), user) == (None, None)


@pytest.mark.parametrize("rule", ["transfer", "card", "ignore"])
def test_classify_transfer_and_ignore_rules_apply_both_ways(rule):
    user = {"payees": {"asha verma": rule}, "one": {}}
    assert cats.classify(t("ASHA VERMA", "UPI/x", debit=500000), user) == (rule, "you")
    assert cats.classify(t("ASHA VERMA", "UPI/x", credit=500000), user) == (rule, "you")


def test_classify_passes_refunded_refs_to_builtin():
    txn = t("ASHA VERMA", "UPI/x", credit=50000, ref=REFUND_REF)
    assert cats.classify(txn, empty_user(), frozenset({REFUND_REF})) == ("ignore", "auto")


def test_classify_nothing_matched():
    assert cats.classify(t("SOMEONE", "NEFT/X", debit=5000000), empty_user()) == (None, None)


# ----------------------------------------- saved choices (categories.json)


def test_load_user_when_file_missing(isolated):
    assert not isolated.categories_file.exists()
    assert cats.load_user() == {"payees": {}, "one": {}}


def test_load_user_fills_missing_sections(isolated):
    isolated.categories_file.parent.mkdir(parents=True)
    isolated.categories_file.write_text('{"payees": {"glow salon": "personal"}}')
    assert cats.load_user() == {"payees": {"glow salon": "personal"}, "one": {}}


def test_set_category_for_one_transaction(isolated):
    cats.set_category("fun", key="k1")
    assert cats.load_user() == {"payees": {}, "one": {"k1": "fun"}}
    cats.set_category("", key="k1")  # empty = clear it
    assert cats.load_user() == {"payees": {}, "one": {}}


def test_set_category_for_payee_replaces_one_off_choice(isolated):
    cats.set_category("fun", key="k1")
    cats.set_category("personal", key="k1", payee="  GLOW   Salon ")
    assert cats.load_user() == {"payees": {"glow salon": "personal"}, "one": {}}
    cats.set_category("", payee="glow salon")
    assert cats.load_user() == {"payees": {}, "one": {}}


def test_set_category_file_format(isolated):
    cats.set_category("fun", key="k2")
    cats.set_category("food", payee="b")
    text = isolated.categories_file.read_text()
    assert text == json.dumps(
        {"one": {"k2": "fun"}, "payees": {"b": "food"}}, indent=2, sort_keys=True
    )
    assert not isolated.categories_file.with_suffix(".tmp").exists()


def test_set_category_rejects_bad_input(isolated):
    with pytest.raises(ValueError, match="unknown category"):
        cats.set_category("nonsense", key="k1")
    with pytest.raises(ValueError, match="need a transaction or a payee"):
        cats.set_category("fun")
    assert not isolated.categories_file.exists()


# ------------------------------------------ personal rules (category_rules.json)


def test_personal_rules_missing_file_means_no_extra_rules(isolated):
    assert not isolated.rules_file.exists()
    assert cats.builtin(t("ACME FINANCE", "EMI", debit=5000000)) is None


def test_personal_rules_run_first_on_squashed_text(isolated):
    isolated.rules_file.parent.mkdir(parents=True)
    isolated.rules_file.write_text(
        json.dumps(
            {
                "rules": [
                    {"pattern": "ACMEFIN", "direction": "out", "category": "repay"},
                    {"pattern": "ACMEFIN", "direction": "in", "category": "loan"},
                ]
            }
        )
    )
    assert cats.builtin(t("ACME FIN ANCE", "EMI", debit=5000000)) == "repay"
    assert cats.builtin(t("ACME FIN ANCE", "PAYOUT", credit=5000000)) == "loan"
    # and they beat the ordinary rules
    assert cats.builtin(t("ACME FIN ANCE", "SALARY", credit=5000000)) == "loan"
