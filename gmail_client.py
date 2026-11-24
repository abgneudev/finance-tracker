"""Read-only Gmail access (moved to finance_tracker.gmail.client).

Run on its own to log in and list matching emails:
    python gmail_client.py
    python gmail_client.py 'subject:"Bank Statement from"'
    python gmail_client.py --download        # also save the PDFs to data/raw/
"""
import sys

from finance_tracker.gmail import client

# `import gmail_client` hands back the real module, so patching it affects the real code
sys.modules[__name__] = client

if __name__ == "__main__":
    client.main()
