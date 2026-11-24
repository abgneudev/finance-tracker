"""Google login and the saved token, shared by the terminal (gmail/client.py)
and the web page's Gmail login (web/routes.py).

The caller always says which token file to use. The two callers resolve it
differently on purpose (unchanged behaviour, see fix-later item 4):
  - gmail/client.py and ft-poll: credentials/token.json relative to the folder you run from
  - ft-web: credentials/token.json inside the project folder
"""
import os
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from finance_tracker import config

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]   # read-only, nothing else


def make_flow(redirect_uri):
    """A Google login flow that sends you back to redirect_uri."""
    client_config = {
        "installed": {
            "client_id": config.google_client_id(),
            "client_secret": config.google_client_secret(),
            "auth_uri": config.GOOGLE_AUTH_URI,
            "token_uri": config.GOOGLE_TOKEN_URI,
            "redirect_uris": ["http://localhost"],
        }
    }
    return InstalledAppFlow.from_client_config(client_config, SCOPES, redirect_uri=redirect_uri)


def login_link(flow):
    # offline + consent = Google also gives a refresh token, so later runs need no browser
    url, _ = flow.authorization_url(access_type="offline", prompt="consent")
    return url


def load_token(path):
    """Saved credentials that are valid now (refreshed silently if needed), or None."""
    path = Path(path)
    creds = None
    if path.exists():
        creds = Credentials.from_authorized_user_file(str(path), SCOPES)

    if creds and creds.valid:
        pass
    elif creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())          # silent renewal, no browser
        except RefreshError:
            creds = None                      # refresh token expired or revoked
    return creds if (creds and creds.valid) else None


def save_token(creds, path):
    """Write the token, readable by you only."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(creds.to_json())
    os.chmod(path, 0o600)
