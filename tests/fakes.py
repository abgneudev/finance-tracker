"""Made-up test data and stand-ins for Gmail / HTTP.

Everything here is invented. Never copy real statement data, names,
account numbers, UPI IDs or amounts into this folder: it is committed to git.
"""

import base64
import io
import json

# A 35-character fake UPI transaction id (the parser counts exactly 35).
FAKE_TXN_ID = "FAK" + "a1b2c3d4e5f60718293a4b5c6d7e8f90"
assert len(FAKE_TXN_ID) == 35


def txn(
    row_no,
    date,
    balance,
    debit=0,
    credit=0,
    counterparty=None,
    description="NEFT/EXAMPLE",
    ref_no=None,
):
    """One parsed transaction, as statement_parser returns it."""
    return {
        "row_no": row_no,
        "txn_date": date,
        "ref_no": ref_no,
        "counterparty": counterparty,
        "description": description,
        "mode": None,
        "debit": debit,
        "credit": credit,
        "balance": balance,
    }


def statement(
    txns, account_last4="4321", start="2024-02-01", end="2024-03-31", opening=None, bank="ICICI"
):
    """One parsed statement, as statement_parser returns it."""
    if opening is None:
        first = txns[0]
        opening = first["balance"] + first["debit"] - first["credit"]
    return {
        "bank": bank,
        "layout": "estatement",
        "account_last4": account_last4,
        "period_start": start,
        "period_end": end,
        "opening_balance": opening,
        "closing_balance": txns[-1]["balance"] if txns else opening,
        "transactions": txns,
    }


def sample_statement():
    """A small two-month statement for account 4321 (balances add up)."""
    return statement(
        [
            txn(
                1,
                "2024-02-28",
                100000,
                credit=100000,
                counterparty="ACME TECH PVT LTD",
                description="NEFT/ACME TECH PVT LTD/SALARY",
            ),
            txn(
                2,
                "2024-03-03",
                90000,
                debit=10000,
                counterparty="SUNRISE RESTAURANT",
                description="UPI/SUNRISE/sunrise@okfakebank/Dinner/FAKE BANK/400000000001/x",
                ref_no="400000000001",
            ),
            txn(
                3,
                "2024-03-03",
                85000,
                debit=5000,
                counterparty="GREENLEAF SUPERMARKET",
                description="UPI/GREENLEAF/greenleaf@okfakebank/Food/FAKE BANK/400000000002/x",
                ref_no="400000000002",
            ),
            txn(
                4,
                "2024-03-05",
                95000,
                credit=10000,
                counterparty="SUNRISE RESTAURANT",
                description="UPI/SUNRISE/sunrise@okfakebank/Refund/FAKE BANK/400000000001/x",
                ref_no="400000000001",
            ),
        ],
        opening=0,
    )


def sample_cas(period_to="2024-03-31"):
    """A made-up CAS snapshot with one equity fund and one liquid fund."""
    return {
        "source": "CAMS",
        "period_from": "2024-01-01",
        "period_to": period_to,
        "holdings": [
            {
                "kind": "mf",
                "name": "Example Bluechip Fund - Direct Growth",
                "isin": "INF000A01AA1",
                "amfi": "100001",
                "folio": "1111111/11",
                "fund_type": "EQUITY",
                "quantity": "10.000",
                "cost": 100000,
                "price": "120.00",
                "price_date": period_to,
                "value": 120000,
            },
            {
                "kind": "mf",
                "name": "Example Liquid Fund - Direct Growth",
                "isin": "INF000A01BB2",
                "amfi": "100002",
                "folio": "2222222/22",
                "fund_type": "DEBT",
                "quantity": "2.500",
                "cost": 500000,
                "price": "2100.00",
                "price_date": period_to,
                "value": 525000,
            },
        ],
    }


class FakeResponse(io.BytesIO):
    """What urllib.request.urlopen returns, enough for our code."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# ---------------------------------------------------------------- Gmail ----


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode()


class _Call:
    def __init__(self, result):
        self._result = result

    def execute(self):
        return self._result


class FakeGmail:
    """Mimics service.users().messages()... for the calls gmail_client makes.

    messages: {message_id: payload dict}
    attachments: {attachment_id: {"data": base64}}
    """

    def __init__(self, messages=None, attachments=None, list_ids=None):
        self.messages_by_id = messages or {}
        self.attachment_bodies = attachments or {}
        self.list_ids = list_ids or []
        self.list_calls = []

    # service.users()
    def users(self):
        return self

    # .messages()
    def messages(self):
        return self

    # .attachments()
    def attachments(self):
        return _Attachments(self)

    def list(self, userId, q, maxResults):
        self.list_calls.append({"userId": userId, "q": q, "maxResults": maxResults})
        ids = self.list_ids[:maxResults]
        return _Call({"messages": [{"id": i} for i in ids]} if ids else {})

    def get(self, userId, id):
        return _Call({"id": id, "payload": self.messages_by_id[id]})


class _Attachments:
    def __init__(self, gmail):
        self.gmail = gmail

    def get(self, userId, messageId, id):
        return _Call(self.gmail.attachment_bodies[id])


def json_bytes(obj):
    return json.dumps(obj).encode()
