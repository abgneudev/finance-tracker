"""Characterization tests for investments: lock in today's behaviour."""

import json
import sys
import urllib.request
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fakes import FakeResponse, sample_cas

from finance_tracker import convert
from finance_tracker.market import amfi, ibja
from finance_tracker.parsers import cas
from finance_tracker.services import gold
from finance_tracker.storage import db, holdings

# ---------------------------------------------------------------- helpers


@pytest.mark.parametrize(
    "amount, expected",
    [
        (10, 1000),
        ("12.34", 1234),
        ("12.345", 1234),  # half-way rounds to even
        ("12.355", 1236),
        (Decimal("0.005"), 0),
        (7123.4, 712340),
    ],
)
def test_paise(amount, expected):
    assert convert.paise(amount) == expected


@pytest.mark.parametrize(
    "value, expected",
    [
        (date(2024, 3, 5), "2024-03-05"),
        (datetime(2024, 3, 5, 18, 30), "2024-03-05"),
        ("2024-03-05", "2024-03-05"),
        ("05-Mar-2024", "2024-03-05"),
        (" 05-March-2024 ", "2024-03-05"),
    ],
)
def test_iso(value, expected):
    assert convert.any_date_to_iso(value) == expected


def test_iso_rejects_other_formats():
    with pytest.raises(ValueError, match="unrecognised date"):
        convert.any_date_to_iso("05/03/2024")


# -------------------------------------------------- CAS parsing (fake casparser)


def cams_data(warnings=()):
    def scheme(name, amfi, close, cost):
        return SimpleNamespace(
            scheme=name,
            isin="INF000A01" + amfi[-3:],
            amfi=amfi,
            type="EQUITY",
            close=close,
            valuation=SimpleNamespace(
                cost=cost,
                nav=Decimal("120.00"),
                date=date(2024, 3, 31),
                value=Decimal(close) * Decimal("120.00"),
            ),
        )

    return SimpleNamespace(
        file_type=SimpleNamespace(value="CAMS"),
        parse_warnings=list(warnings),
        statement_period=SimpleNamespace(from_="01-Jan-2024", to="31-Mar-2024"),
        folios=[
            SimpleNamespace(
                folio="1111111/11",
                schemes=[
                    scheme(
                        "Example Bluechip Fund", "100001", Decimal("10.000"), Decimal("1000.00")
                    ),
                    scheme("Example Redeemed Fund", "100009", Decimal("0"), Decimal("500.00")),
                    scheme("Example Gift Fund", "100003", Decimal("1.500"), None),
                ],
            )
        ],
    )


def cdsl_data():
    acct = SimpleNamespace(
        mutual_funds=[
            SimpleNamespace(
                name=None,
                isin="INF000A01DD4",
                amfi="100004",
                folio="3333333/33",
                type="DEBT",
                balance=Decimal("5.000"),
                total_cost=Decimal("400.00"),
                nav=Decimal("100.00"),
                value=Decimal("500.00"),
            ),
            SimpleNamespace(
                name="Example Empty Fund",
                isin="INF000A01EE5",
                amfi="100005",
                folio="4",
                type="DEBT",
                balance=0,
                total_cost=None,
                nav=1,
                value=0,
            ),
        ],
        equities=[
            SimpleNamespace(
                name="EXAMPLE INDUSTRIES LTD",
                isin="INE000X01011",
                num_shares=3,
                price=Decimal("2500.50"),
                value=Decimal("7501.50"),
            ),
            SimpleNamespace(name="SOLD LTD", isin="INE000X01029", num_shares=0, price=1, value=0),
        ],
        bonds=[
            SimpleNamespace(name=None, isin="IN0000000001", num_bonds=2, value=Decimal("2050")),
            SimpleNamespace(name="No Value Bond", isin="IN0000000002", num_bonds=1, value=None),
        ],
    )
    no_bonds_attr = SimpleNamespace(mutual_funds=[], equities=[])
    return SimpleNamespace(
        file_type="CDSL",
        parse_warnings=None,
        statement_period=SimpleNamespace(from_=None, to=date(2024, 3, 31)),
        accounts=[acct, no_bonds_attr],
    )


@pytest.fixture
def fake_casparser(monkeypatch):
    state = {"data": None, "right_password": "right", "calls": []}

    def read_cas_pdf(path, password):
        state["calls"].append((path, password))
        if password != state["right_password"]:
            raise RuntimeError(f"bad password {password}")
        return state["data"]

    monkeypatch.setitem(sys.modules, "casparser", SimpleNamespace(read_cas_pdf=read_cas_pdf))
    return state


def test_parse_cas_cams(fake_casparser):
    fake_casparser["data"] = cams_data()
    out = cas.parse_cas("x.pdf", [None, "wrong", "right"])
    assert fake_casparser["calls"] == [("x.pdf", "wrong"), ("x.pdf", "right")]
    assert out == {
        "source": "CAMS",
        "period_from": "2024-01-01",
        "period_to": "2024-03-31",
        "holdings": [
            {
                "kind": "mf",
                "name": "Example Bluechip Fund",
                "isin": "INF000A01001",
                "amfi": "100001",
                "folio": "1111111/11",
                "fund_type": "EQUITY",
                "quantity": "10.000",
                "cost": 100000,
                "price": "120.00",
                "price_date": "2024-03-31",
                "value": 120000,
            },
            {
                "kind": "mf",
                "name": "Example Gift Fund",
                "isin": "INF000A01003",
                "amfi": "100003",
                "folio": "1111111/11",
                "fund_type": "EQUITY",
                "quantity": "1.500",
                "cost": None,
                "price": "120.00",
                "price_date": "2024-03-31",
                "value": 18000,
            },
        ],
    }


def test_parse_cas_cdsl(fake_casparser):
    fake_casparser["data"] = cdsl_data()
    out = cas.parse_cas("y.pdf", ["right"])
    assert out["source"] == "CDSL"
    assert out["period_from"] is None
    assert out["period_to"] == "2024-03-31"
    assert out["holdings"] == [
        {
            "kind": "mf",
            "name": "INF000A01DD4",
            "isin": "INF000A01DD4",
            "amfi": "100004",
            "folio": "3333333/33",
            "fund_type": "DEBT",
            "quantity": "5.000",
            "cost": 40000,
            "price": "100.00",
            "price_date": "2024-03-31",
            "value": 50000,
        },
        {
            "kind": "equity",
            "name": "EXAMPLE INDUSTRIES LTD",
            "isin": "INE000X01011",
            "amfi": None,
            "folio": None,
            "fund_type": None,
            "quantity": "3",
            "cost": None,
            "price": "2500.50",
            "price_date": "2024-03-31",
            "value": 750150,
        },
        {
            "kind": "bond",
            "name": "IN0000000001",
            "isin": "IN0000000001",
            "amfi": None,
            "folio": None,
            "fund_type": None,
            "quantity": "2",
            "cost": None,
            "price": "1025",
            "price_date": "2024-03-31",
            "value": 205000,
        },
    ]


def test_parse_cas_no_password_works(fake_casparser):
    with pytest.raises(
        ValueError, match="could not open CAS with any configured password: bad password wrong"
    ):
        cas.parse_cas("x.pdf", ["wrong"])
    with pytest.raises(ValueError, match="any configured password: None"):
        cas.parse_cas("x.pdf", [None, ""])


def test_parse_cas_refuses_when_casparser_warns(fake_casparser):
    fake_casparser["data"] = cams_data(warnings=["first problem", "second problem"])
    with pytest.raises(ValueError, match=r"casparser flagged 2 problem\(s\): first problem"):
        cas.parse_cas("x.pdf", ["right"])


# ----------------------------------------------------------- CAS storage


@pytest.fixture
def conn(isolated):
    c = db.connect(isolated.db_path)
    holdings.ensure_schema(c)
    yield c
    c.close()


def test_save_cas_and_duplicate(conn):
    data = sample_cas()
    cas_id, count = holdings.save_cas(conn, data, "data/raw/x.pdf", "msg-1")
    assert count == 2
    assert conn.execute(
        "SELECT message_id, source, period_from, period_to, raw_pdf_path FROM cas_statements"
    ).fetchall() == [("msg-1", "CAMS", "2024-01-01", "2024-03-31", "data/raw/x.pdf")]
    rows = conn.execute(
        "SELECT cas_id, kind, name, amfi, quantity, cost, price, value FROM holdings ORDER BY id"
    ).fetchall()
    assert rows == [
        (
            cas_id,
            "mf",
            "Example Bluechip Fund - Direct Growth",
            "100001",
            "10.000",
            100000,
            "120.00",
            120000,
        ),
        (
            cas_id,
            "mf",
            "Example Liquid Fund - Direct Growth",
            "100002",
            "2.500",
            500000,
            "2100.00",
            525000,
        ),
    ]
    assert holdings.save_cas(conn, data, "data/raw/x.pdf", "msg-2") is None  # same source + period


# ----------------------------------------------------------- AMFI prices

AMFI_TEXT = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Large Cap Fund)

Example AMC Mutual Fund

100001;INF000A01AA1;-;Example Bluechip Fund - Direct Growth;125.5000;22-Mar-2024
100002;INF000A01BB2;-;Example Liquid Fund;Direct Plan;Growth;2105.1234;22-Mar-2024
100003;INF000A01CC3;-;Not Wanted Fund;99.0000;22-Mar-2024
100004;-;-;Example No NAV Fund;N.A.;22-Mar-2024
100005;-;-;Example Bad Date Fund;10.0000;someday
"""


def test_parse_amfi_nav():
    wanted = {"100001", "100002", "100004", "100005", "100006"}
    assert amfi.parse_amfi_nav(AMFI_TEXT, wanted) == {
        "100001": ("2024-03-22", "125.5000"),
        "100002": ("2024-03-22", "2105.1234"),  # extra middle columns are fine
    }


def test_update_prices_without_holdings_skips_network(conn):
    assert amfi.update_prices(conn) == 0


def test_update_prices(conn, monkeypatch):
    holdings.save_cas(conn, sample_cas(), "x.pdf")
    seen = []

    def fake_urlopen(req, timeout):
        seen.append((req.full_url, req.get_header("User-agent"), timeout))
        return FakeResponse(AMFI_TEXT.encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert amfi.update_prices(conn) == 2
    assert seen == [(amfi.AMFI_NAV_URL, "finance-tracker", 30)]
    assert conn.execute("SELECT * FROM nav_prices ORDER BY amfi").fetchall() == [
        ("100001", "2024-03-22", "125.5000"),
        ("100002", "2024-03-22", "2105.1234"),
    ]


# ---------------------------------------------------------------- IBJA

IBJA_HTML = """
<table><tr><th>Date</th><th>Gold 999</th><th>Gold 916</th></tr>
<tr><td data-label="AM"><strong>20/03/2024</strong></td><td data-label="Gold 999">64000</td><td data-label="Gold 916">58620</td></tr>
<tr><td data-label="AM"><strong>21/03/2024</strong></td><td data-label="Gold 999">65000</td><td data-label="Gold 916">59540</td></tr>
<tr><td data-label="AM"><strong>22/03/2024</strong></td><td data-label="Gold 999">65500</td><td data-label="Gold 916">60000</td></tr>
</table>
<table>
<tr><td data-label="PM"><strong>21/03/2024</strong></td><td data-label="Gold 999">65100</td><td data-label="Gold 916">59630</td></tr>
<tr><td data-label="PM"><strong>22/03/2024</strong></td><td data-label="Gold 999">-</td><td data-label="Gold 916">60100</td></tr>
</table>
"""


def test_parse_ibja_newest_day_prefers_pm():
    assert ibja.parse_ibja(IBJA_HTML, "916") == {
        "per_gram": 601000,
        "as_of": "2024-03-22",
        "session": "PM",
        "source": "IBJA",
        "purity": "916",
    }


def test_parse_ibja_falls_back_to_am_when_pm_missing():
    assert ibja.parse_ibja(IBJA_HTML) == {
        "per_gram": 655000,
        "as_of": "2024-03-22",
        "session": "AM",
        "source": "IBJA",
        "purity": "999",
    }


def test_parse_ibja_layout_changed():
    with pytest.raises(ValueError, match="couldn't find IBJA gold rates"):
        ibja.parse_ibja("<html>nothing</html>")


# ------------------------------------------------- manual assets (gold)


def test_load_assets_defaults(isolated):
    assert gold.load_assets() == {"gold_lots": [], "gold_rate": None, "gold_purity": "999"}


def test_add_and_delete_gold(isolated):
    gold.add_gold("2024-03-01", "10.5", "60000", "ring")
    gold.add_gold("01-Mar-2024", 2, 12000.5, "x" * 100)
    lots = gold.load_assets()["gold_lots"]
    assert lots == [
        {"id": 1, "bought_on": "2024-03-01", "grams": "10.5", "paid": 6000000, "note": "ring"},
        {"id": 2, "bought_on": "2024-03-01", "grams": "2", "paid": 1200050, "note": "x" * 80},
    ]
    gold.delete_gold("1")
    assert [g["id"] for g in gold.load_assets()["gold_lots"]] == [2]
    gold.add_gold("2024-03-02", "1", "100")
    assert [g["id"] for g in gold.load_assets()["gold_lots"]] == [2, 3]


def test_assets_file_format(isolated):
    gold.add_gold("2024-03-01", "1", "100")
    assert isolated.assets_file.read_text() == json.dumps(gold.load_assets(), indent=2)
    assert not isolated.assets_file.with_suffix(".tmp").exists()


@pytest.mark.parametrize(
    "args, message",
    [
        (("2024-03-01", "0", "100"), "grams must be more than 0"),
        (("2024-03-01", "1", "-1"), "amount can't be negative"),
        (("03/01/2024", "1", "100"), "unrecognised date"),
    ],
)
def test_add_gold_rejects_bad_input(isolated, args, message):
    with pytest.raises(ValueError, match=message):
        gold.add_gold(*args)
    assert not isolated.assets_file.exists()


def test_set_gold_rate(isolated):
    gold.set_gold_rate("6500.5", as_of="2024-03-22")
    assert gold.load_assets()["gold_rate"] == {
        "per_gram": 650050,
        "as_of": "2024-03-22",
        "source": "manual",
        "purity": "999",
    }
    gold.set_gold_rate(6000)
    assert gold.load_assets()["gold_rate"]["as_of"] == date.today().isoformat()
    with pytest.raises(ValueError, match="gold rate must be more than 0"):
        gold.set_gold_rate("0")


def test_set_gold_purity(isolated):
    gold.set_gold_purity("916")
    assert gold.load_assets()["gold_purity"] == "916"
    with pytest.raises(ValueError, match="purity must be 999"):
        gold.set_gold_purity("750")
    assert ibja.GOLD_PURITIES == {"999": "24K", "916": "22K"}


def test_update_gold_rate_skips_without_gold(isolated):
    assert gold.update_gold_rate() is None  # and no network call (it would raise)


def test_update_gold_rate(isolated, monkeypatch):
    gold.add_gold("2024-03-01", "1", "100")
    gold.set_gold_purity("916")
    seen = []

    def fake_urlopen(req, timeout):
        seen.append((req.full_url, req.get_header("User-agent"), timeout))
        return FakeResponse(IBJA_HTML.encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    rate = gold.update_gold_rate()
    assert seen == [(ibja.IBJA_URL, ibja.BROWSER_UA, 20)]
    assert rate["per_gram"] == 601000
    assert gold.load_assets()["gold_rate"] == rate
    assert len(gold.load_assets()["gold_lots"]) == 1


def test_update_gold_rate_forced_and_offline(isolated):
    with pytest.raises(OSError):
        gold.update_gold_rate(force=True)
