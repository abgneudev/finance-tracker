"""The HTTP API and the page: what each URL does, plus the Gmail login in the browser."""

import json
import re
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from finance_tracker import config
from finance_tracker.services import categorize as cats
from finance_tracker.services.cashflow import summary
from finance_tracker.services.portfolio import gold_action, portfolio
from finance_tracker.services.stamp import db_stamp
from finance_tracker.services.sync import run_sync
from finance_tracker.web import app_mode, guards
from finance_tracker.web.guards import PORT

HERE = config.PROJECT_ROOT
PAGE = config.PAGE_FILE
MONTH_RE = re.compile(r"\d{4}-\d{2}|all")
LOGIN = {}  # the Google login in progress, between the two requests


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
    google_auth.save_token(
        flow.credentials, HERE / gmail_client.TOKEN_FILE
    )  # inside the project folder


def safe_stamp():
    """db_stamp() for an error reply: None if it fails too, so the reply still goes out."""
    try:
        return db_stamp()
    except Exception:
        return None


class Handler(BaseHTTPRequestHandler):
    def allowed(self, post=False):
        return guards.allowed(self, post)

    def do_POST(self):
        path = urlparse(self.path).path
        activity = app_mode.ACTIVITY
        if path == "/api/bye":  # sent by the page as its window closes (no custom header possible)
            if self.allowed():
                activity["bye"] = time.time()
                self.send(204, b"", "text/plain")
            return
        if not self.allowed(post=True):
            return
        activity["last"], activity["bye"] = time.time(), None
        try:
            if path == "/api/sync":
                if not app_mode.SYNC_LOCK.acquire(blocking=False):
                    return self.send_json({"status": "busy"})
                try:
                    self.send_json(run_sync())
                finally:
                    app_mode.SYNC_LOCK.release()
            elif path.startswith("/api/gold/"):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(length, 10_000)) or b"{}")
                warning = gold_action(path.rsplit("/", 1)[1], body)
                self.send_json({"status": "ok", "warning": warning})
            elif path == "/api/category":
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(length, 10_000)) or b"{}")
                cats.set_category(
                    body.get("category", ""),
                    key=body.get("key"),
                    payee=body.get("payee") if body.get("all") else None,
                )
                self.send_json({"status": "ok"})
            elif path == "/api/login":
                # the page leaves for Google next: don't treat that as the window closing
                activity["hold_until"] = time.time() + config.LOGIN_HOLD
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
        activity = app_mode.ACTIVITY
        activity["last"], activity["bye"] = time.time(), None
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
            elif url.path.startswith("/static/") and url.path[8:] in config.STATIC_FILES:
                name = url.path[8:]  # a fixed list, so no path tricks can reach other files
                self.send(200, (config.STATIC_DIR / name).read_bytes(), config.STATIC_FILES[name])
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
        except Exception as exc:  # answer with the error instead of dropping the connection
            self.send_json({"error": f"{type(exc).__name__}: {exc}", "stamp": safe_stamp()}, 500)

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
