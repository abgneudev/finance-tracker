"""Parse an ICICI savings account statement PDF into a dict.

Handles two layouts:
  - "netbanking": the "OpTransactionHistory" PDF you download from net banking
  - "estatement":  the "Statement_<MON><YEAR>_..." PDF ICICI emails you

Run on its own:
    python statement_parser.py data/raw/<file>.pdf
"""
import json
import os
import re
import sys
from datetime import datetime
from decimal import Decimal

import pdfplumber
from dotenv import load_dotenv

# Column edges (x positions on the page), read from each PDF's header boxes.
LAYOUTS = {
    "netbanking": {
        "edges": [19, 49, 119, 189, 390, 456, 522, 574],
        "columns": ["sno", "date", "cheque", "remarks", "withdrawal", "deposit", "balance"],
        "date_format": "%d.%m.%Y",
    },
    "estatement": {
        "edges": [25, 74, 156, 375, 429, 507, 585],
        "columns": ["date", "mode", "remarks", "deposit", "withdrawal", "balance"],
        "date_format": "%d-%m-%Y",
    },
}

HEADER_RE = re.compile(
    r"Account (no\.|Number:)\s*(\d+).*?period\s+(\w+ \d{1,2}, \d{4})\s*-\s*(\w+ \d{1,2}, \d{4})",
    re.S,
)
# Fallback for an e-statement with no transactions: ICICI then leaves out the
# whole transaction section, so we read the account summary box instead.
SUMMARY_RE = re.compile(r"A/c\s+(\d{6,})\s+([\d,]+\.\d{2})")
PERIOD_RE = re.compile(r"Period\s+(\w+ \d{1,2}, \d{4})\s*-\s*(\w+ \d{1,2}, \d{4})")
UPI_TXN_ID_LENGTH = 35   # every UPI transaction ID seen so far is 35 characters

def to_paise(text):
    s = (text or "").strip()
    if s.startswith("(-)"):
        return -_to_paise_raw(s[3:].strip())
    return _to_paise_raw(text)

def _to_paise_raw(text):
    """'1,234.50' -> 123450. Empty cell -> 0."""
    text = (text or "").replace(",", "").strip()
    return int(Decimal(text) * 100) if text else 0


def to_iso(text, fmt):
    return datetime.strptime(text.strip(), fmt).date().isoformat()


def join_lines(lines):
    """Join wrapped lines. A line ending in '/' broke at the slash: no space."""
    out = ""
    for ln in lines:
        out += ln if (not out or out.endswith("/")) else " " + ln
    return out


def split_upi(text):
    """Break a UPI description into its parts.

    UPI/<short name>/<vpa>/<note>/<bank>/<12-digit ref>/<35-char txn id>[full name]
    The e-statement glues the payee's full name straight onto the txn id,
    so we count 35 characters to find where the id ends. Spaces inside the
    ref or id come from line wrapping and are removed.
    Returns None for anything that isn't a well-formed UPI row.
    """
    parts = text.split("/")
    if parts[0] != "UPI" or len(parts) < 7:
        return None
    ref = parts[5].replace(" ", "")
    if not re.fullmatch(r"\d{12}", ref):
        return None
    tail = "/".join(parts[6:])
    taken, i = 0, 0
    while i < len(tail) and taken < UPI_TXN_ID_LENGTH:
        if not tail[i].isspace():
            taken += 1
        i += 1
    return {
        "head": "/".join(parts[:5]),
        "short_name": parts[1].strip(),
        "ref": ref,
        "txn_id": tail[:i].replace(" ", ""),
        "full_name": tail[i:].strip(),
    }


def build_txn(cells, layout, row_no):
    row = dict(zip(LAYOUTS[layout]["columns"], cells))
    lines = [ln.strip() for ln in (row.get("remarks") or "").splitlines() if ln.strip()]

    if layout == "netbanking":
        label, details = (lines[0] if lines else None), join_lines(lines[1:])
    else:
        label, details = None, join_lines(lines)

    upi = split_upi(details)
    if upi:
        description = f"{upi['head']}/{upi['ref']}/{upi['txn_id']}"
        counterparty = upi["full_name"] or label or upi["short_name"]
        ref_no = upi["ref"]
    else:
        description = details
        segments = [s.strip() for s in details.split("/") if s.strip()]
        counterparty = label or (segments[-1] if segments else None)
        ref_no = None

    cheque = (row.get("cheque") or "").strip()
    return {
        "row_no": row_no,
        "txn_date": to_iso(row["date"], LAYOUTS[layout]["date_format"]),
        "ref_no": cheque or ref_no,
        "counterparty": counterparty,
        "description": description,
        "mode": (row.get("mode") or "").strip() or None,
        "debit": to_paise(row["withdrawal"]),
        "credit": to_paise(row["deposit"]),
        "balance": to_paise(row["balance"]),
    }


def read_rows(pdf, layout):
    """Yield (kind, cells) for the transaction table, in page order."""
    settings = {
        "vertical_strategy": "explicit",
        "explicit_vertical_lines": LAYOUTS[layout]["edges"],
        "horizontal_strategy": "lines",
    }
    cols = LAYOUTS[layout]["columns"]
    date_col, text_col = cols.index("date"), cols.index("remarks")
    date_re = re.compile(r"\d{2}[.-]\d{2}[.-]\d{4}")
    for page in pdf.pages:
        for cells in page.extract_table(settings) or []:
            cells = [(c or "").strip() for c in cells]
            if cells[text_col] == "TOTAL":
                yield "total", cells
                return
            if date_re.fullmatch(cells[date_col]):
                yield ("opening" if cells[text_col] == "B/F" else "txn"), cells


def check_balances(txns, opening):
    running = opening
    for t in txns:
        running += t["credit"] - t["debit"]
        if running != t["balance"]:
            raise ValueError(f"balance mismatch at row {t['row_no']}")


def parse_empty_estatement(text):
    """An e-statement for a period with no transactions: just a balance snapshot."""
    account, period = SUMMARY_RE.search(text), PERIOD_RE.search(text)
    if not (account and period):
        raise ValueError("could not find the account number / period line")
    balance = to_paise(account.group(2))
    return {
        "bank": "ICICI",
        "layout": "estatement-empty",
        "account_last4": account.group(1)[-4:],
        "period_start": to_iso(period.group(1), "%B %d, %Y"),
        "period_end": to_iso(period.group(2), "%B %d, %Y"),
        "opening_balance": balance,
        "closing_balance": balance,
        "transactions": [],
    }


def parse_statement(path, password):
    with pdfplumber.open(path, password=password) as pdf:
        header_text = pdf.pages[0].extract_text() or ""
        m = HEADER_RE.search(header_text)
        if not m:
            return parse_empty_estatement(header_text)
        layout = "netbanking" if m.group(1) == "no." else "estatement"
        rows = list(read_rows(pdf, layout))

    cols = LAYOUTS[layout]["columns"]
    opening = None
    total = None
    txns = []
    for kind, cells in rows:
        if kind == "opening":
            opening = to_paise(cells[cols.index("balance")])
        elif kind == "total":
            total = dict(zip(cols, cells))
        else:
            txns.append(build_txn(cells, layout, len(txns) + 1))

    if not txns and opening is None:
        raise ValueError("no transactions found")
    if layout == "netbanking":
        for expected, cells in enumerate((c for k, c in rows if k == "txn"), start=1):
            if int(cells[0]) != expected:
                raise ValueError(f"row numbers jump: expected {expected}, got {cells[0]}")
    if opening is None:  # no B/F row: work it out from the first transaction
        opening = txns[0]["balance"] + txns[0]["debit"] - txns[0]["credit"]
    check_balances(txns, opening)
    if total:  # the e-statement prints its own totals: they must match ours
        if to_paise(total["deposit"]) != sum(t["credit"] for t in txns):
            raise ValueError("deposits don't add up to the TOTAL row")
        if to_paise(total["withdrawal"]) != sum(t["debit"] for t in txns):
            raise ValueError("withdrawals don't add up to the TOTAL row")

    return {
        "bank": "ICICI",
        "layout": layout,
        "account_last4": m.group(2)[-4:],
        "period_start": to_iso(m.group(3), "%B %d, %Y"),
        "period_end": to_iso(m.group(4), "%B %d, %Y"),
        "opening_balance": opening,
        "closing_balance": txns[-1]["balance"] if txns else opening,  # a quiet period can be empty
        "transactions": txns,
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python statement_parser.py <path-to-pdf>")
    load_dotenv()
    data = parse_statement(sys.argv[1], os.environ["STATEMENT_PASSWORD"])
    print(json.dumps(data, indent=2))
    print(
        f"\n[{data['layout']}] parsed {len(data['transactions'])} transactions, "
        f"{data['period_start']} to {data['period_end']}, balances check out",
        file=sys.stderr,
    )