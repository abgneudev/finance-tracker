"""Read a CAS PDF (mutual funds, stocks, bonds) into plain holdings dicts."""

from decimal import Decimal

from finance_tracker.convert import any_date_to_iso as _iso
from finance_tracker.convert import paise


def parse_cas(path, passwords):
    """Read a CAS PDF with casparser. Tries each password in turn.

    Returns {"source", "period_from", "period_to", "holdings": [...]}.
    Handles CAMS/KFintech (mutual funds) and CDSL/NSDL (mutual funds, stocks, bonds).
    """
    import casparser  # imported here so the rest of the app works without it

    last_error = None
    for pw in [p for p in passwords if p]:
        try:
            data = casparser.read_cas_pdf(str(path), pw)
            break
        except Exception as exc:  # wrong password or unreadable: try the next one
            last_error = exc
    else:
        raise ValueError(f"could not open CAS with any configured password: {last_error}")

    source = str(getattr(data.file_type, "value", data.file_type))
    warnings = getattr(data, "parse_warnings", []) or []
    if warnings:
        raise ValueError(f"casparser flagged {len(warnings)} problem(s): {warnings[0]}")
    period = data.statement_period
    out = {
        "source": source,
        "period_from": _iso(period.from_) if period.from_ else None,
        "period_to": _iso(period.to),
        "holdings": [],
    }

    if source in ("CAMS", "KFINTECH"):
        for folio in data.folios:
            for s in folio.schemes:
                if s.close == 0:
                    continue  # fully redeemed
                v = s.valuation
                out["holdings"].append(
                    {
                        "kind": "mf",
                        "name": s.scheme,
                        "isin": s.isin,
                        "amfi": s.amfi,
                        "folio": folio.folio,
                        "fund_type": s.type,
                        "quantity": str(s.close),
                        "cost": paise(v.cost) if v.cost is not None else None,
                        "price": str(v.nav),
                        "price_date": _iso(v.date),
                        "value": paise(v.value),
                    }
                )
    else:  # CDSL / NSDL: holdings are valued as of the statement's end date
        as_of = out["period_to"]
        for acct in data.accounts:
            for mf in acct.mutual_funds:
                if mf.balance == 0:
                    continue
                out["holdings"].append(
                    {
                        "kind": "mf",
                        "name": mf.name or mf.isin,
                        "isin": mf.isin,
                        "amfi": mf.amfi,
                        "folio": mf.folio,
                        "fund_type": mf.type,
                        "quantity": str(mf.balance),
                        "cost": paise(mf.total_cost) if mf.total_cost is not None else None,
                        "price": str(mf.nav),
                        "price_date": as_of,
                        "value": paise(mf.value),
                    }
                )
            for eq in acct.equities:
                if eq.num_shares == 0:
                    continue
                out["holdings"].append(
                    {
                        "kind": "equity",
                        "name": eq.name or eq.isin,
                        "isin": eq.isin,
                        "amfi": None,
                        "folio": None,
                        "fund_type": None,
                        "quantity": str(eq.num_shares),
                        "cost": None,
                        "price": str(eq.price),
                        "price_date": as_of,
                        "value": paise(eq.value),
                    }
                )
            for bd in getattr(acct, "bonds", []) or []:
                qty = getattr(bd, "num_bonds", None)
                val = getattr(bd, "value", None)
                if not qty or val is None:
                    continue
                out["holdings"].append(
                    {
                        "kind": "bond",
                        "name": getattr(bd, "name", None) or bd.isin,
                        "isin": bd.isin,
                        "amfi": None,
                        "folio": None,
                        "fund_type": None,
                        "quantity": str(qty),
                        "cost": None,
                        "price": str(Decimal(str(val)) / Decimal(str(qty))),
                        "price_date": as_of,
                        "value": paise(val),
                    }
                )
    return out
