"""Categories for bank transactions (moved to finance_tracker.services.categorize)."""
import sys

from finance_tracker.services import categorize

# `import categories` hands back the real module, so patching it affects the real code
sys.modules[__name__] = categorize
