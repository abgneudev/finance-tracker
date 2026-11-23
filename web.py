"""Local web view of your finance database. Live: the page updates when main.py saves new data.

    python web.py            then open http://localhost:8000 in your browser, Ctrl+C to stop
    python web.py --app      app mode, used by Treasury.vbs: stops by itself
                             shortly after you close the app window

The page reads the database in SQLite read-only mode. The only thing that
writes is the SYNC button, which runs `python main.py --once` for you.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv

import categories as cats
import investments as inv
import queries as q

HERE = Path(__file__).parent
PAGE = HERE / "web" / "index.html"
PORT = int(os.environ.get("WEB_PORT", "8000"))
MONTH_RE = re.compile(r"\d{4}-\d{2}|all")
ALLOWED_HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
SYNC_LOCK = threading.Lock()   # one sync at a time
LOGIN = {}                     # the Google login in progress, between the two requests
IDLE_LIMIT = 300    # app mode: stop if the page hasn't called for 5 min (minimised windows poll slowly)
BYE_GRACE = 10      # app mode: after the window closes, wait this long in case it was just a reload
ACTIVITY = {"last": time.time(), "bye": None, "hold_until": 0}
LOG_LINE = re.compile(r"^\S+ \S+ (INFO|WARNING|ERROR) (.*)$")


def db_path():
    return Path(os.environ.get("DB_PATH", "data/finance.db"))


def db_stamp():
    """Changes whenever the database file changes. The page polls this."""
    p = db_path()
    files = [p, p.with_name(p.name + "-wal"), inv.ASSETS_FILE, cats.CATEGORIES_FILE]
    return "-".join(str(f.stat().st_mtime_ns) if f.exists() else "0" for f in files)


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
        t = {"date": d, "payee": payee, "debit": dr, "credit": cr, "balance": bal,
             "account": acct, "ref": ref, "description": desc}
        cat, source = cats.classify(t, user, refunded)
        out.append({"date": d, "payee": payee, "debit": dr, "credit": cr, "balance": bal,
                    "key": cats.txn_key(t), "category": cat, "source": source})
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


# ---------- portfolio: overview + investments ----------

def category(kind, fund_type, name):
    if kind == "equity":
        return "STOCKS"
    if kind == "bond":
        return "BONDS"
    if "liquid" in (name or "").lower():
        return "LIQUID"
    return (fund_type or "OTHER").upper()


def portfolio():
    """Everything the Overview and Investments screens need, in paise."""
    holdings, cas = [], None
    accounts = []
    try:
        with q.connect(db_path()) as conn:
            accounts = q.accounts(conn)
            cas, rows = q.latest_holdings(conn)
    except FileNotFoundError:
        rows = []
    for kind, name, ftype, qty, cost, price, price_date, value, amfi, nav, nav_date in rows:
        if nav:  # a newer daily price than the statement: revalue with it
            value = int((Decimal(qty) * Decimal(nav) * 100).quantize(Decimal(1)))
            price, price_date = nav, nav_date
        holdings.append({
            "kind": kind, "name": name, "category": category(kind, ftype, name),
            "quantity": qty, "cost": cost, "value": value,
            "price": price, "price_date": price_date, "live": bool(nav),
        })

    assets = inv.load_assets()
    lots = assets.get("gold_lots", [])
    rate = assets.get("gold_rate")
    grams = sum((Decimal(l["grams"]) for l in lots), Decimal(0))
    gold_paid = sum(g["paid"] for g in lots)
    gold_value = int((Decimal(grams) * rate["per_gram"]).quantize(Decimal(1))) if rate else gold_paid
    per_lot = []
    for g in lots:
        v = int((Decimal(g["grams"]) * rate["per_gram"]).quantize(Decimal(1))) if rate else g["paid"]
        per_lot.append(dict(g, value=v))
    gold = {"lots": per_lot, "grams": str(grams), "paid": gold_paid, "value": gold_value, "rate": rate,
            "purity": assets.get("gold_purity", "999"), "purities": inv.GOLD_PURITIES}

    cash = [{"label": f"{b} ••{l4}", "value": bal or 0, "as_of": as_of} for b, l4, bal, as_of in accounts]
    by_cat = {}
    for h in holdings:
        by_cat[h["category"]] = by_cat.get(h["category"], 0) + h["value"]
    if lots:
        by_cat["GOLD"] = gold_value
    parts = [{"label": "BANK", "value": sum(c["value"] for c in cash)}] + \
            [{"label": k, "value": v} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])]
    return {
        "stamp": db_stamp(),
        "net_worth": sum(p["value"] for p in parts),
        "parts": parts,
        "cash": cash,
        "cas": cas,
        "holdings": holdings,
        "gold": gold,
    }


def gold_action(action, body):
    """Returns an optional warning for the page (e.g. IBJA unreachable)."""
    if action == "add":
        inv.add_gold(body["date"], body["grams"], body["paid"], body.get("note", ""))
        if inv.load_assets().get("gold_rate"):
            return None
        action = "refresh"  # first gold: fetch a rate straight away
    if action == "delete":
        inv.delete_gold(body["id"])
        return None
    if action == "rate":
        inv.set_gold_rate(body["rate"])
        return None
    if action == "purity":
        inv.set_gold_purity(str(body["purity"]))
        action = "refresh"
    if action == "refresh":
        try:
            inv.update_gold_rate(force=True)
        except Exception as exc:
            return f"couldn't reach IBJA ({type(exc).__name__}). Set a rate yourself below."
        return None
    raise ValueError("unknown gold action")


def refresh_prices_in_background():
    """On startup, fetch today's fund prices (quietly, in its own process)."""
    subprocess.Popen(
        [sys.executable, str(HERE / "investments.py"), "--prices"], cwd=HERE,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


# ---------- sync: run main.py --once ----------

def run_sync():
    """Run the pipeline in its own process and summarise what it printed.

    stdin is closed, so main.py runs non-interactively: if the Gmail login
    has expired it reports that instead of waiting for input.
    """
    proc = subprocess.run(
        [sys.executable, str(HERE / "main.py"), "--once"],
        cwd=HERE, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600,
    )
    out = proc.stdout + proc.stderr
    if "Gmail login needed" in out:
        return {"status": "login_needed"}
    lines = [m.group(2).strip() for m in map(LOG_LINE.match, out.splitlines()) if m]
    found = re.findall(r"found \d+ \w+ emails, (\d+) new", out)
    failed = proc.returncode != 0 or "check failed" in out
    return {
        "status": "error" if failed else "ok",
        "emails_new": sum(int(n) for n in found),
        "cas_new": len(re.findall(r"CAS as of", out)),
        "txns_new": sum(int(n) for n in re.findall(r"(\d+) new transactions", out)),
        "emails_failed": out.count("marked as failed"),
        "log": lines or out.strip().splitlines()[-5:],
    }


# ---------- Gmail login in the browser ----------

def start_login():
    """Build the Google login link. Google sends you back to this page afterwards."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    import gmail_client

    config = {"installed": {
        "client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": ["http://localhost"],
    }}
    flow = InstalledAppFlow.from_client_config(
        config, gmail_client.SCOPES, redirect_uri=f"http://localhost:{PORT}/")
    url, _ = flow.authorization_url(access_type="offline", prompt="consent")
    LOGIN["flow"] = flow
    return url


def finish_login(path):
    """Google redirected back with a one-time code: swap it for a token and save it."""
    import gmail_client

    flow = LOGIN.pop("flow", None)
    if flow is None:
        raise RuntimeError("no login in progress, press SYNC again")
    # the redirect is plain http://localhost; oauthlib insists on https in the string
    flow.fetch_token(authorization_response=f"https://localhost:{PORT}{path}")
    token = HERE / gmail_client.TOKEN_FILE
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text(flow.credentials.to_json())
    os.chmod(token, 0o600)


class Handler(BaseHTTPRequestHandler):
    def allowed(self, post=False):
        """Only this computer's browser, and only this page, may call us.

        The Host check blocks DNS-rebinding tricks. For POSTs, the custom
        header can't be sent by other websites without a CORS preflight,
        which we never approve.
        """
        ok = self.headers.get("Host", "") in ALLOWED_HOSTS
        if post:
            ok = ok and self.headers.get("X-Treasury") == "1"
        if not ok:
            self.send(403, b"forbidden", "text/plain")
        return ok

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/bye":  # sent by the page as its window closes (no custom header possible)
            if self.allowed():
                ACTIVITY["bye"] = time.time()
                self.send(204, b"", "text/plain")
            return
        if not self.allowed(post=True):
            return
        ACTIVITY["last"], ACTIVITY["bye"] = time.time(), None
        try:
            if path == "/api/sync":
                if not SYNC_LOCK.acquire(blocking=False):
                    return self.send_json({"status": "busy"})
                try:
                    self.send_json(run_sync())
                finally:
                    SYNC_LOCK.release()
            elif path.startswith("/api/gold/"):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(length, 10_000)) or b"{}")
                warning = gold_action(path.rsplit("/", 1)[1], body)
                self.send_json({"status": "ok", "warning": warning})
            elif path == "/api/category":
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(length, 10_000)) or b"{}")
                cats.set_category(body.get("category", ""), key=body.get("key"),
                                  payee=body.get("payee") if body.get("all") else None)
                self.send_json({"status": "ok"})
            elif path == "/api/login":
                # the page leaves for Google next: don't treat that as the window closing
                ACTIVITY["hold_until"] = time.time() + 300
                self.send_json({"url": start_login()})
            else:
                self.send(404, b"not found", "text/plain")
        except (ValueError, KeyError) as exc:  # bad form input
            self.send_json({"status": "error", "log": [str(exc)]}, 400)
        except Exception as exc:  # report it on the page instead of a dead button
            self.send_json({"status": "error", "log": [f"{type(exc).__name__}: {exc}"]}, 500)

    def do_GET(self):
        if not self.allowed():
            return
        ACTIVITY["last"], ACTIVITY["bye"] = time.time(), None
        url = urlparse(self.path)
        try:
            if url.path == "/" and "code" in parse_qs(url.query):
                try:
                    finish_login(self.path)
                    where = "/?login=ok"
                except Exception as exc:
                    where = "/?login=failed&why=" + re.sub(r"[^\w ]", "", str(exc))[:120]
                self.send_response(302)
                self.send_header("Location", where)
                self.end_headers()
            elif url.path == "/":
                self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif url.path == "/api/portfolio":
                self.send_json(portfolio())
            elif url.path == "/api/stamp":
                self.send_json({"stamp": db_stamp()})
            elif url.path == "/api/summary":
                month = parse_qs(url.query).get("month", [None])[0]
                if month and not MONTH_RE.fullmatch(month):
                    month = None
                self.send_json(summary(month))
            else:
                self.send(404, b"not found", "text/plain")
        except FileNotFoundError as exc:
            self.send_json({"error": str(exc), "stamp": db_stamp()}, 503)

    def send_json(self, data, code=200):
        self.send(code, json.dumps(data).encode(), "application/json")

    def send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep the terminal quiet
        pass


def watchdog(server):
    """App mode: shut the server down once nobody is using the page."""
    while True:
        time.sleep(2)
        if SYNC_LOCK.locked() or time.time() < ACTIVITY["hold_until"]:
            continue  # never stop mid-sync, or while you're signing in at Google
        now, bye = time.time(), ACTIVITY["bye"]
        if (bye and now - bye > BYE_GRACE) or now - ACTIVITY["last"] > IDLE_LIMIT:
            server.shutdown()
            return


if __name__ == "__main__":
    load_dotenv()
    app_mode = "--app" in sys.argv
    try:
        # 127.0.0.1 only: the page is reachable from this computer, not your network
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        # already running (you opened the app twice): the window uses that one
        print(f"already running on http://localhost:{PORT}")
        sys.exit(0)
    if app_mode:
        threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    refresh_prices_in_background()
    print(f"open http://localhost:{PORT}  (reading {db_path()}, Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass