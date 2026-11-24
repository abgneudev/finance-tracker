"""Bank screen: one month (or everything) of transactions, categorised and totalled."""

from finance_tracker.services import categorize as cats
from finance_tracker.services.stamp import db_path, db_stamp
from finance_tracker.storage import queries as q


def summary(month=None):
    with q.connect(db_path()) as conn:
        months = q.months(conn)
        accounts = q.accounts(conn)
        ok, failed, skipped, last = q.sync_status(conn)
        out = {
            "stamp": db_stamp(),
            "months": months,
            "accounts": [
                {"bank": b, "last4": l4, "balance": bal, "as_of": as_of}
                for b, l4, bal, as_of in accounts
            ],
            "sync": {"ok": ok, "failed": failed, "skipped": skipped, "last": last},
            "month": None,
        }
        if not months:
            return out
        if month != "all":
            month = month if month in months else months[-1]
        scope = None if month == "all" else month  # None = every transaction
        primary = max(accounts, key=lambda a: a[2] or 0)[1] if accounts else None
        money_in, money_out, count = q.flow(conn, scope)
        ledger = categorized_ledger(q.ledger(conn, scope), q.refunded_refs(conn))
        out["month"] = {
            "id": month,
            "in": money_in,
            "out": money_out,
            "count": count,
            "balances": q.daily_balances(conn, scope, primary) if primary else [],
            "ledger": ledger,
            **cash_split(ledger),
        }
        out["categories"] = cats.catalogue()
        return out


def categorized_ledger(rows, refunded):
    user = cats.load_user()
    out = []
    for d, payee, dr, cr, bal, acct, ref, desc in rows:
        t = {
            "date": d,
            "payee": payee,
            "debit": dr,
            "credit": cr,
            "balance": bal,
            "account": acct,
            "ref": ref,
            "description": desc,
        }
        cat, source = cats.classify(t, user, refunded)
        out.append(
            {
                "date": d,
                "payee": payee,
                "debit": dr,
                "credit": cr,
                "balance": bal,
                "key": cats.txn_key(t),
                "category": cat,
                "source": source,
            }
        )
    return out


def cash_split(ledger):
    """Real money flows, by kind: what you earned, spent, saved and just moved."""
    kinds = {"income": 0, "spend": 0, "invest": 0, "transfer": 0, "ignore": 0, "loan": 0}
    unsorted_out = unsorted_in = review = 0
    by_cat = {}
    for t in ledger:
        if t["category"] is None:
            review += 1
            unsorted_out += t["debit"]
            unsorted_in += t["credit"]
            continue
        kind = cats.CATEGORIES[t["category"]][1]
        if kind == "income":
            kinds["income"] += t["credit"] - t["debit"]
        else:
            kinds[kind] += t["debit"] - t["credit"]
        if kind == "spend":
            by_cat[t["category"]] = by_cat.get(t["category"], 0) + t["debit"] - t["credit"]
    return {
        "split": dict(kinds, unsorted_out=unsorted_out, unsorted_in=unsorted_in),
        "by_cat": [{"id": k, "total": v} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])],
        "review": review,
    }
