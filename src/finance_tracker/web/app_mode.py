"""App mode (web.py --app, used by Treasury.vbs): stop by itself once the window is closed."""
import threading
import time

from finance_tracker import config

SYNC_LOCK = threading.Lock()   # one sync at a time; app mode never stops mid-sync
IDLE_LIMIT = config.APP_IDLE_LIMIT  # minimised windows poll slowly
BYE_GRACE = config.APP_BYE_GRACE
ACTIVITY = {"last": time.time(), "bye": None, "hold_until": 0}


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
