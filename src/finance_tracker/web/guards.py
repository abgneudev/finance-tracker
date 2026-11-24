"""Who may call the web server: only this computer's browser, and only our page."""

from finance_tracker import config

PORT = config.web_port()  # from the environment; ft-web calls use_port() once .env is loaded
ALLOWED_HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}


def use_port(port):
    """Set the port we serve on, and the Host headers that go with it."""
    global PORT, ALLOWED_HOSTS
    PORT = port
    ALLOWED_HOSTS = {f"localhost:{port}", f"127.0.0.1:{port}"}


def allowed(handler, post=False):
    """Only this computer's browser, and only this page, may call us.

    The Host check blocks DNS-rebinding tricks. For POSTs, the custom
    header can't be sent by other websites without a CORS preflight,
    which we never approve.
    """
    ok = handler.headers.get("Host", "") in ALLOWED_HOSTS
    if post:
        ok = ok and handler.headers.get("X-Treasury") == "1"
    if not ok:
        handler.send(403, b"forbidden", "text/plain")
    return ok
