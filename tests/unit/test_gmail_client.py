"""Characterization tests for gmail_client, against a fake Gmail service."""

import json
import os
import stat
from datetime import UTC, datetime, timedelta

import pytest
from fakes import FakeGmail, b64
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials

from finance_tracker.gmail import client as gmail_client


def test_read_only_scope_and_queries():
    assert gmail_client.SCOPES == ["https://www.googleapis.com/auth/gmail.readonly"]
    assert gmail_client.DEFAULT_QUERY.endswith("has:attachment filename:pdf")
    assert gmail_client.TOKEN_FILE.as_posix() == "credentials/token.json"  # relative to cwd


def test_search():
    gmail = FakeGmail(list_ids=["m3", "m2", "m1"])
    assert gmail_client.search(gmail, "from:bank@example.com", max_results=2) == ["m3", "m2"]
    assert gmail.list_calls == [{"userId": "me", "q": "from:bank@example.com", "maxResults": 2}]
    assert gmail_client.search(FakeGmail(), "anything") == []
    assert FakeGmail().list_calls == []


def test_search_default_max_results():
    gmail = FakeGmail(list_ids=[f"m{i}" for i in range(20)])
    assert len(gmail_client.search(gmail, "q")) == 10


def test_get_summary():
    payload = {
        "headers": [
            {"name": "Date", "value": "Fri, 01 Mar 2024 10:00:00 +0530"},
            {"name": "FROM", "value": "Example Bank <alerts@bank.example.com>"},
            {"name": "Subject", "value": "Your statement"},
        ],
        "filename": "",
        "parts": [
            {"filename": "", "parts": [{"filename": "Statement_MAR2024.pdf"}]},
            {"filename": "note.txt"},
            {"filename": ""},
        ],
    }
    gmail = FakeGmail(messages={"m1": payload})
    assert gmail_client.get_summary(gmail, "m1") == {
        "id": "m1",
        "date": "Fri, 01 Mar 2024 10:00:00 +0530",
        "from": "Example Bank <alerts@bank.example.com>",
        "subject": "Your statement",
        "attachments": ["Statement_MAR2024.pdf", "note.txt"],
    }


def test_get_summary_missing_headers():
    gmail = FakeGmail(messages={"m1": {"headers": []}})
    assert gmail_client.get_summary(gmail, "m1") == {
        "id": "m1",
        "date": "",
        "from": "",
        "subject": "",
        "attachments": [],
    }


def test_download_pdfs(isolated):
    payload = {
        "headers": [],
        "parts": [
            {"filename": "Inline.PDF", "body": {"data": b64(b"%PDF-inline")}},
            {"filename": "", "parts": [{"filename": "big.pdf", "body": {"attachmentId": "att-1"}}]},
            {"filename": "notes.txt", "body": {"data": b64(b"not a pdf")}},
        ],
    }
    gmail = FakeGmail(messages={"m1": payload}, attachments={"att-1": {"data": b64(b"%PDF-big")}})
    dest = isolated.tmp / "raw" / "new"
    paths = gmail_client.download_pdfs(gmail, "m1", str(dest))
    assert paths == [dest / "m1_Inline.PDF", dest / "m1_big.pdf"]
    assert [p.read_bytes() for p in paths] == [b"%PDF-inline", b"%PDF-big"]
    assert sorted(p.name for p in dest.iterdir()) == ["m1_Inline.PDF", "m1_big.pdf"]


def test_download_pdfs_none(isolated):
    gmail = FakeGmail(messages={"m1": {"headers": [], "filename": "", "body": {}}})
    assert gmail_client.download_pdfs(gmail, "m1", isolated.tmp / "raw") == []


# ---------------------------------------------------------- get_service
# TOKEN_FILE is relative to the current folder, so these tests run inside
# the temp folder and never see the real credentials/.


def _token(expiry):
    return {
        "token": "fake-access",
        "refresh_token": "fake-refresh",
        "client_id": "fake-id",
        "client_secret": "fake-secret",
        "scopes": gmail_client.SCOPES,
        "token_uri": "https://oauth2.googleapis.com/token",
        "expiry": expiry.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def test_get_service_without_token_unattended(isolated, monkeypatch):
    monkeypatch.chdir(isolated.tmp)
    with pytest.raises(RuntimeError, match=r"Gmail login needed: run `ft-poll --once` once"):
        gmail_client.get_service(interactive=False)


def test_get_service_with_valid_token(isolated, monkeypatch):
    monkeypatch.chdir(isolated.tmp)
    token = isolated.tmp / "credentials" / "token.json"
    token.parent.mkdir()
    token.write_text(json.dumps(_token(datetime.now(UTC) + timedelta(hours=1))))
    built = []
    monkeypatch.setattr(gmail_client, "build", lambda *a, **k: built.append((a, k)) or "service")
    assert gmail_client.get_service(interactive=False) == "service"
    ((args, kwargs),) = built
    assert args == ("gmail", "v1")
    assert kwargs["cache_discovery"] is False
    assert json.loads(token.read_text())["token"] == "fake-access"  # written back
    assert stat.S_IMODE(os.stat(token).st_mode) == 0o600


def test_get_service_refresh_revoked_unattended(isolated, monkeypatch):
    monkeypatch.chdir(isolated.tmp)
    token = isolated.tmp / "credentials" / "token.json"
    token.parent.mkdir()
    token.write_text(json.dumps(_token(datetime.now(UTC) - timedelta(hours=1))))

    def revoked(self, request):
        raise RefreshError("token revoked")

    monkeypatch.setattr(Credentials, "refresh", revoked)
    with pytest.raises(RuntimeError, match="Gmail login needed"):
        gmail_client.get_service(interactive=False)
