"""Local web view of your finance database. Live: the page updates when main.py saves new data.

    python web.py            then open http://localhost:8000 in your browser
    Ctrl+C to stop

Uses only Python's standard library, so nothing new to install.
Read-only: it opens the database in SQLite read-only mode.
"""
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv

import queries as q

HERE = Path(__file__).parent
PAGE = HERE / "web" / "index.html"
PORT = int(os.environ.get("WEB_PORT", "8000"))
MONTH_RE = re.compile(r"\d{4}-\d{2}")


def db_path():
    return Path(os.environ.get("DB_PATH", "data/finance.db"))


def db_stamp():
    """Changes whenever the database file changes. The page polls this."""
    p = db_path()
    files = [p, p.with_name(p.name + "-wal")]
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
        month = month if month in months else months[-1]
        primary = max(accounts, key=lambda a: a[2] or 0)[1] if accounts else None
        money_in, money_out, count = q.flow(conn, month)
        out["month"] = {
            "id": month,
            "in": money_in,
            "out": money_out,
            "count": count,
            "balances": q.daily_balances(conn, month, primary) if primary else [],
            "top": [{"name": n, "total": t, "times": c} for n, t, c in q.top_outflows(conn, month, 8)],
            "ledger": [
                {"date": d, "payee": p, "debit": dr, "credit": cr, "balance": b}
                for d, p, dr, cr, b in q.ledger(conn, month)
            ],
        }
        return out


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        try:
            if url.path == "/":
                self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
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


if __name__ == "__main__":
    load_dotenv()
    # 127.0.0.1 only: the page is reachable from this computer, not your network
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"open http://localhost:{PORT}  (reading {db_path()}, Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass