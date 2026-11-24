"""Characterization tests for statement_parser: lock in today's behaviour."""

from contextlib import contextmanager

import pytest
from fakes import FAKE_TXN_ID

from finance_tracker.parsers import bank as sp

# ------------------------------------------------------------ small helpers


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1,234.50", 123450),
        ("0.01", 1),
        ("  12 ", 1200),
        ("", 0),
        (None, 0),
        ("(-) 50.00", -5000),
        ("(-)1,000.00", -100000),
        ("1.239", 123),  # extra decimals are cut off, not rounded
    ],
)
def test_to_paise(text, expected):
    assert sp.to_paise(text) == expected


def test_to_iso():
    assert sp.to_iso("05.03.2024", "%d.%m.%Y") == "2024-03-05"
    assert sp.to_iso(" 05-03-2024 ", "%d-%m-%Y") == "2024-03-05"
    assert sp.to_iso("March 5, 2024", "%B %d, %Y") == "2024-03-05"


def test_to_iso_rejects_bad_dates():
    with pytest.raises(ValueError):
        sp.to_iso("31.02.2024", "%d.%m.%Y")


@pytest.mark.parametrize(
    "lines, expected",
    [
        ([], ""),
        (["ONE"], "ONE"),
        (["ONE", "TWO"], "ONE TWO"),
        (["UPI/ABC/", "DEF", "GHI"], "UPI/ABC/DEF GHI"),  # broke at a slash: no space
    ],
)
def test_join_lines(lines, expected):
    assert sp.join_lines(lines) == expected


# ------------------------------------------------------------------- UPI


def test_split_upi_with_full_name_glued_on():
    text = (
        "UPI/ASHA V/asha.v@okfakebank/Lunch/FAKE BANK/4123 45678901/"
        f"{FAKE_TXN_ID[:17]} {FAKE_TXN_ID[17:]}ASHA VERMA"
    )
    assert sp.split_upi(text) == {
        "head": "UPI/ASHA V/asha.v@okfakebank/Lunch/FAKE BANK",
        "short_name": "ASHA V",
        "ref": "412345678901",
        "txn_id": FAKE_TXN_ID,
        "full_name": "ASHA VERMA",
    }


def test_split_upi_without_full_name():
    text = f"UPI/ZOYA K/zoya.k@okfakebank/Tea/FAKE BANK/412345678902/{FAKE_TXN_ID}"
    out = sp.split_upi(text)
    assert out["full_name"] == ""
    assert out["short_name"] == "ZOYA K"
    assert out["txn_id"] == FAKE_TXN_ID


@pytest.mark.parametrize(
    "text",
    [
        "NEFT/ACME TECH PVT LTD/SALARY",  # not UPI
        "UPI/ZOYA K/zoya.k@okfakebank/Tea/FAKE BANK",  # too few parts
        "UPI/ZOYA K/zoya.k@okfakebank/Tea/FAKE BANK/12345/abc",  # ref isn't 12 digits
        "",
    ],
)
def test_split_upi_rejects_non_upi(text):
    assert sp.split_upi(text) is None


# ------------------------------------------------------------- build_txn


def test_build_txn_netbanking_upi_row():
    remarks = "\n".join(
        [
            "ASHA VERMA",
            "UPI/ASHA V/asha.v@okfakebank/",
            f"Lunch/FAKE BANK/4123 45678901/{FAKE_TXN_ID[:17]}",
            f"{FAKE_TXN_ID[17:]}ASHA VERMA",
        ]
    )
    cells = ["1", "05.03.2024", "", remarks, "250.00", "", "9,750.00"]
    assert sp.build_txn(cells, "netbanking", 1) == {
        "row_no": 1,
        "txn_date": "2024-03-05",
        "ref_no": "412345678901",
        "counterparty": "ASHA VERMA",
        "description": f"UPI/ASHA V/asha.v@okfakebank/Lunch/FAKE BANK/412345678901/{FAKE_TXN_ID}",
        "mode": None,
        "debit": 25000,
        "credit": 0,
        "balance": 975000,
    }


def test_build_txn_netbanking_label_and_cheque():
    cells = [
        "2",
        "06.03.2024",
        "000123",
        "CITY CLINIC\nCHQ PAID/CITY CLINIC",
        "1,000.00",
        "",
        "8,750.00",
    ]
    out = sp.build_txn(cells, "netbanking", 2)
    assert out["counterparty"] == "CITY CLINIC"  # first line is the label
    assert out["description"] == "CHQ PAID/CITY CLINIC"
    assert out["ref_no"] == "000123"  # cheque number wins


def test_build_txn_estatement_non_upi_row():
    cells = [
        "05-03-2024",
        "NEFT",
        "NEFT/ACME TECH PVT LTD/\nMARCH PAY",
        "50,000.00",
        "",
        "60,000.00",
    ]
    assert sp.build_txn(cells, "estatement", 3) == {
        "row_no": 3,
        "txn_date": "2024-03-05",
        "ref_no": None,
        "counterparty": "MARCH PAY",  # last "/" segment
        "description": "NEFT/ACME TECH PVT LTD/MARCH PAY",
        "mode": "NEFT",
        "debit": 0,
        "credit": 5000000,
        "balance": 6000000,
    }


def test_build_txn_estatement_upi_without_full_name_uses_short_name():
    remarks = f"UPI/ZOYA K/zoya.k@okfakebank/Tea/FAKE BANK/412345678902/{FAKE_TXN_ID}"
    cells = ["07-03-2024", "", remarks, "", "20.00", "100.00"]
    out = sp.build_txn(cells, "estatement", 1)
    assert out["counterparty"] == "ZOYA K"
    assert out["mode"] is None
    assert out["ref_no"] == "412345678902"


def test_build_txn_empty_remarks():
    out = sp.build_txn(["07-03-2024", "", "", "", "20.00", "100.00"], "estatement", 1)
    assert out["counterparty"] is None
    assert out["description"] == ""


# ------------------------------------------------------------ check_balances


def test_check_balances_passes_when_running_total_matches():
    txns = [
        {"row_no": 1, "credit": 500, "debit": 0, "balance": 1500},
        {"row_no": 2, "credit": 0, "debit": 200, "balance": 1300},
    ]
    sp.check_balances(txns, 1000)  # no error


def test_check_balances_names_the_bad_row():
    txns = [
        {"row_no": 1, "credit": 500, "debit": 0, "balance": 1500},
        {"row_no": 2, "credit": 0, "debit": 200, "balance": 1999},
    ]
    with pytest.raises(ValueError, match="balance mismatch at row 2"):
        sp.check_balances(txns, 1000)


# ----------------------------------------------------- empty e-statement


EMPTY_TEXT = """STATEMENT OF ACCOUNT
Summary of Accounts held under Cust ID: 000000000
Savings A/c 001234564321 12,345.67
Statement for the Period January 1, 2024 - January 31, 2024
"""


def test_parse_empty_estatement():
    assert sp.parse_empty_estatement(EMPTY_TEXT) == {
        "bank": "ICICI",
        "layout": "estatement-empty",
        "account_last4": "4321",
        "period_start": "2024-01-01",
        "period_end": "2024-01-31",
        "opening_balance": 1234567,
        "closing_balance": 1234567,
        "transactions": [],
    }


def test_parse_empty_estatement_without_summary_raises():
    with pytest.raises(ValueError, match="account number / period"):
        sp.parse_empty_estatement("nothing useful here")


# ------------------------------------------- parse_statement on a fake PDF


class FakePage:
    def __init__(self, text="", table=None):
        self._text, self._table = text, table
        self.settings_seen = None

    def extract_text(self):
        return self._text

    def extract_table(self, settings):
        self.settings_seen = settings
        return self._table


class FakePdf:
    def __init__(self, pages):
        self.pages = pages


@pytest.fixture
def fake_pdf(monkeypatch):
    """Replace pdfplumber.open with one that returns the pages we set."""
    state = {"pages": None, "opened": []}

    @contextmanager
    def fake_open(path, password=None):
        state["opened"].append((path, password))
        yield FakePdf(state["pages"])

    monkeypatch.setattr(sp.pdfplumber, "open", fake_open)
    return state


ESTATEMENT_HEADER = (
    "Account Number: 001234564321\n"
    "Statement of transactions for the period March 1, 2024 - March 31, 2024"
)
NETBANKING_HEADER = (
    "Account no. 001234564321 Savings\n"
    "Transactions List for the period March 1, 2024 - March 31, 2024"
)


def estatement_rows(total_deposit="500.00", total_withdrawal="250.00"):
    return [
        ["DATE", "MODE", "PARTICULARS", "DEPOSITS", "WITHDRAWALS", "BALANCE"],  # header: skipped
        ["01-03-2024", "", "B/F", "", "", "10,000.00"],
        ["02-03-2024", "NEFT", "NEFT/ACME TECH PVT LTD/BONUS", "500.00", "", "10,500.00"],
        ["03-03-2024", "", "ATM/CASH WDL/SOMEWHERE", "", "250.00", "10,250.00"],
        ["", "", "TOTAL", total_deposit, total_withdrawal, ""],
        ["09-03-2024", "", "AFTER TOTAL: never read", "", "1.00", "10,249.00"],
    ]


def test_parse_statement_estatement(fake_pdf):
    first = FakePage(ESTATEMENT_HEADER, estatement_rows())
    fake_pdf["pages"] = [first]
    out = sp.parse_statement("some.pdf", "secret")

    assert fake_pdf["opened"] == [("some.pdf", "secret")]
    assert first.settings_seen == {
        "vertical_strategy": "explicit",
        "explicit_vertical_lines": sp.LAYOUTS["estatement"]["edges"],
        "horizontal_strategy": "lines",
    }
    assert {k: v for k, v in out.items() if k != "transactions"} == {
        "bank": "ICICI",
        "layout": "estatement",
        "account_last4": "4321",
        "period_start": "2024-03-01",
        "period_end": "2024-03-31",
        "opening_balance": 1000000,
        "closing_balance": 1025000,
    }
    assert [
        (t["row_no"], t["txn_date"], t["credit"], t["debit"], t["balance"], t["mode"])
        for t in out["transactions"]
    ] == [
        (1, "2024-03-02", 50000, 0, 1050000, "NEFT"),
        (2, "2024-03-03", 0, 25000, 1025000, None),
    ]


def test_parse_statement_reads_every_page_in_order(fake_pdf):
    rows = estatement_rows()
    fake_pdf["pages"] = [
        FakePage(ESTATEMENT_HEADER, rows[:3]),
        FakePage("", None),
        FakePage("", rows[3:]),
    ]
    out = sp.parse_statement("some.pdf", "secret")
    assert len(out["transactions"]) == 2


def test_parse_statement_total_mismatch(fake_pdf):
    fake_pdf["pages"] = [FakePage(ESTATEMENT_HEADER, estatement_rows(total_deposit="999.00"))]
    with pytest.raises(ValueError, match="deposits don't add up"):
        sp.parse_statement("some.pdf", "secret")
    fake_pdf["pages"] = [FakePage(ESTATEMENT_HEADER, estatement_rows(total_withdrawal="1.00"))]
    with pytest.raises(ValueError, match="withdrawals don't add up"):
        sp.parse_statement("some.pdf", "secret")


def test_parse_statement_balance_mismatch(fake_pdf):
    rows = estatement_rows()
    rows[3] = ["03-03-2024", "", "ATM/CASH WDL/SOMEWHERE", "", "250.00", "99.00"]
    fake_pdf["pages"] = [FakePage(ESTATEMENT_HEADER, rows)]
    with pytest.raises(ValueError, match="balance mismatch at row 2"):
        sp.parse_statement("some.pdf", "secret")


def test_parse_statement_netbanking_without_bf_row(fake_pdf):
    rows = [
        ["S No.", "Value Date", "Cheque", "Remarks", "Withdrawal", "Deposit", "Balance"],
        ["1", "02.03.2024", "", "ACME TECH\nNEFT/ACME TECH PVT LTD", "", "500.00", "1,500.00"],
        ["2", "04.03.2024", "", "GLOW SALON\nPOS/GLOW SALON", "300.00", "", "1,200.00"],
    ]
    fake_pdf["pages"] = [FakePage(NETBANKING_HEADER, rows)]
    out = sp.parse_statement("nb.pdf", "secret")
    assert out["layout"] == "netbanking"
    assert out["opening_balance"] == 100000  # worked out from the first row
    assert out["closing_balance"] == 120000
    assert [t["counterparty"] for t in out["transactions"]] == ["ACME TECH", "GLOW SALON"]


def test_parse_statement_netbanking_row_numbers_must_not_jump(fake_pdf):
    rows = [
        ["1", "02.03.2024", "", "A\nX/Y", "", "500.00", "1,500.00"],
        ["3", "04.03.2024", "", "B\nX/Z", "300.00", "", "1,200.00"],
    ]
    fake_pdf["pages"] = [FakePage(NETBANKING_HEADER, rows)]
    with pytest.raises(ValueError, match="row numbers jump: expected 2, got 3"):
        sp.parse_statement("nb.pdf", "secret")


def test_parse_statement_without_any_rows(fake_pdf):
    fake_pdf["pages"] = [FakePage(ESTATEMENT_HEADER, [])]
    with pytest.raises(ValueError, match="no transactions found"):
        sp.parse_statement("some.pdf", "secret")


def test_parse_statement_quiet_period_with_only_bf(fake_pdf):
    rows = [["01-03-2024", "", "B/F", "", "", "10,000.00"], ["", "", "TOTAL", "0.00", "0.00", ""]]
    fake_pdf["pages"] = [FakePage(ESTATEMENT_HEADER, rows)]
    out = sp.parse_statement("some.pdf", "secret")
    assert out["transactions"] == []
    assert out["opening_balance"] == out["closing_balance"] == 1000000


def test_parse_statement_without_header_falls_back_to_empty_estatement(fake_pdf):
    fake_pdf["pages"] = [FakePage(EMPTY_TEXT, None)]
    out = sp.parse_statement("some.pdf", "secret")
    assert out["layout"] == "estatement-empty"
    assert out["closing_balance"] == 1234567
