"""Local web view of your finance database. Live: the page updates when main.py saves new data.

    python web.py            then open http://localhost:8000 in your browser, Ctrl+C to stop
    python web.py --app      app mode, used by Treasury.vbs: stops by itself
                             shortly after you close the app window

The page reads the database in SQLite read-only mode. The only thing that
writes is the SYNC button, which runs `python main.py --once` for you.
"""
import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import categories as cats
from finance_tracker import config
from finance_tracker.services.cashflow import cash_split, categorized_ledger, summary  # noqa: F401
from finance_tracker.services.portfolio import category, gold_action, portfolio  # noqa: F401
from finance_tracker.services.stamp import db_path, db_stamp
from finance_tracker.services.sync import refresh_prices_in_background, run_sync

HERE = config.PROJECT_ROOT
PAGE = config.PAGE_FILE
PORT = config.web_port()  # read at import, before .env is loaded (see config.web_port)
MONTH_RE = re.compile(r"\d{4}-\d{2}|all")
ALLOWED_HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
SYNC_LOCK = threading.Lock()   # one sync at a time
LOGIN = {}                     # the Google login in progress, between the two requests
IDLE_LIMIT = config.APP_IDLE_LIMIT  # minimised windows poll slowly
BYE_GRACE = config.APP_BYE_GRACE
ACTIVITY = {"last": time.time(), "bye": None, "hold_until": 0}


# ---------- Gmail login in the browser ----------

def start_login():
    """Build the Google login link. Google sends you back to this page afterwards."""
    from finance_tracker.gmail import auth as google_auth

    flow = google_auth.make_flow(f"http://localhost:{PORT}/")
    url = google_auth.login_link(flow)
    LOGIN["flow"] = flow
    return url


def finish_login(path):
    """Google redirected back with a one-time code: swap it for a token and save it."""
    from finance_tracker.gmail import auth as google_auth
    from finance_tracker.gmail import client as gmail_client

    flow = LOGIN.pop("flow", None)
    if flow is None:
        raise RuntimeError("no login in progress, press SYNC again")
    # the redirect is plain http://localhost; oauthlib insists on https in the string
    flow.fetch_token(authorization_response=f"https://localhost:{PORT}{path}")
    google_auth.save_token(flow.credentials, HERE / gmail_client.TOKEN_FILE)  # inside the project folder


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
                ACTIVITY["hold_until"] = time.time() + config.LOGIN_HOLD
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
    config.load_env()
    app_mode = "--app" in sys.argv
    try:
        # 127.0.0.1 only: the page is reachable from this computer, not your network
        server = ThreadingHTTPServer((config.WEB_HOST, PORT), Handler)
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