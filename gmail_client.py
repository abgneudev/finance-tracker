"""Read-only Gmail access.

Run on its own to log in and list matching emails:
    python gmail_client.py
    python gmail_client.py 'subject:"Bank Statement from"'
    python gmail_client.py --download        # also save the PDFs to data/raw/
"""
import argparse
import base64
import os
from pathlib import Path

from dotenv import load_dotenv
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]   # read-only, nothing else
TOKEN_FILE = Path("credentials/token.json")
DEFAULT_QUERY = "from:customernotification@icici.bank.in has:attachment filename:pdf"
LOGIN_PORT = 8765


def _login():
    """First-time login: you approve access in the browser once.

    No local web server: after you approve, the browser lands on a
    localhost page that fails to load. That's expected. You copy that
    page's full address and paste it here. It carries the one-time code.
    """
    client_config = {
        "installed": {
            "client_id": os.environ["GOOGLE_CLIENT_ID"],
            "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }
    flow = InstalledAppFlow.from_client_config(
        client_config, SCOPES, redirect_uri=f"http://localhost:{LOGIN_PORT}/"
    )
    # offline + consent = Google also gives a refresh token, so later runs need no browser
    auth_url, _ = flow.authorization_url(access_type="offline", prompt="consent")

    print("\n1. Open this link in your browser and approve read-only access:\n")
    print(auth_url)
    print("\n2. The browser then shows 'This site can't be reached'. That's expected.")
    reply = input("3. Copy the FULL address from the address bar and paste it here:\n> ").strip()

    # the redirect is plain http://localhost; oauthlib insists on https in the string
    flow.fetch_token(authorization_response=reply.replace("http://", "https://", 1))
    return flow.credentials


def get_service(interactive=True):
    """Return a Gmail API client, logging in only if needed.

    interactive=False is for the unattended poller: instead of waiting for
    someone to paste a login address, it fails with a clear message.
    """
    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if creds and creds.valid:
        pass
    elif creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())          # silent renewal, no browser
        except RefreshError:
            creds = None                      # refresh token expired or revoked
    if not (creds and creds.valid):
        if not interactive:
            raise RuntimeError("Gmail login needed: run `python gmail_client.py` once to log in")
        creds = _login()

    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(creds.to_json())
    os.chmod(TOKEN_FILE, 0o600)
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def search(service, query, max_results=10):
    """Message IDs matching a Gmail search query, newest first."""
    resp = service.users().messages().list(
        userId="me", q=query, maxResults=max_results
    ).execute()
    return [m["id"] for m in resp.get("messages", [])]


def _walk_parts(part):
    yield part
    for child in part.get("parts", []):
        yield from _walk_parts(child)


def get_summary(service, message_id):
    """Date, sender, subject and attachment names of one email."""
    msg = service.users().messages().get(userId="me", id=message_id).execute()
    headers = {h["name"].lower(): h["value"] for h in msg["payload"]["headers"]}
    return {
        "id": message_id,
        "date": headers.get("date", ""),
        "from": headers.get("from", ""),
        "subject": headers.get("subject", ""),
        "attachments": [p["filename"] for p in _walk_parts(msg["payload"]) if p.get("filename")],
    }


def download_pdfs(service, message_id, dest_dir):
    """Save every PDF attached to one email. Returns the saved paths.

    Files are named <message_id>_<original name>, because ICICI reuses the
    same file name across emails and we must never overwrite an original.
    """
    msg = service.users().messages().get(userId="me", id=message_id).execute()
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for part in _walk_parts(msg["payload"]):
        name = part.get("filename", "")
        if not name.lower().endswith(".pdf"):
            continue
        body = part.get("body", {})
        if "attachmentId" in body:
            body = service.users().messages().attachments().get(
                userId="me", messageId=message_id, id=body["attachmentId"]
            ).execute()
        path = dest_dir / f"{message_id}_{name}"
        path.write_bytes(base64.urlsafe_b64decode(body["data"]))
        saved.append(path)
    return saved


if __name__ == "__main__":
    load_dotenv()
    ap = argparse.ArgumentParser()
    ap.add_argument("query", nargs="?", default=DEFAULT_QUERY)
    ap.add_argument("--download", action="store_true", help="save the PDFs to RAW_PDF_DIR")
    args = ap.parse_args()

    service = get_service()
    ids = search(service, args.query)
    print(f"query: {args.query}\nfound: {len(ids)} (showing up to 10)\n")
    for message_id in ids:
        s = get_summary(service, message_id)
        print(f"{s['date']}\n  from:    {s['from']}\n  subject: {s['subject']}\n  files:   {s['attachments']}")
        if args.download:
            for path in download_pdfs(service, message_id, os.environ.get("RAW_PDF_DIR", "data/raw")):
                print(f"  saved:   {path}")
        print()