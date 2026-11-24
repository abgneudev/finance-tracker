"""Start the local web server (normal or app mode)."""

import sys
import threading
from http.server import ThreadingHTTPServer

from finance_tracker import config
from finance_tracker.services.stamp import db_path
from finance_tracker.services.sync import refresh_prices_in_background
from finance_tracker.web import guards
from finance_tracker.web.app_mode import watchdog
from finance_tracker.web.routes import Handler


def main(argv=None):
    argv = sys.argv if argv is None else argv
    config.load_env()
    guards.use_port(config.web_port())  # now WEB_PORT in .env counts (default 8000)
    port = guards.PORT
    app_mode = "--app" in argv
    try:
        # 127.0.0.1 only: the page is reachable from this computer, not your network
        server = ThreadingHTTPServer((config.WEB_HOST, port), Handler)
    except OSError:
        # already running (you opened the app twice): the window uses that one
        print(f"already running on http://localhost:{port}")
        sys.exit(0)
    if app_mode:
        threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    refresh_prices_in_background()
    print(f"open http://localhost:{port}  (reading {db_path()}, Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
