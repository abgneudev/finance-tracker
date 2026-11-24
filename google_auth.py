"""Google login and the saved token (moved to finance_tracker.gmail.auth)."""
import sys

from finance_tracker.gmail import auth

sys.modules[__name__] = auth
