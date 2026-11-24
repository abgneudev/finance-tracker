"""Shared test setup.

Every test runs isolated: no network, no subprocesses, and the files the app
normally reads from data/ are redirected to a temporary folder, so a test can
never read or change your real data.
"""

import subprocess
import urllib.request
from types import SimpleNamespace

import pytest

from finance_tracker.services import categorize as categories
from finance_tracker.services import category_rules, gold


def _no_network(*args, **kwargs):
    raise OSError("network is disabled in tests")


def _no_process(*args, **kwargs):
    raise AssertionError("tests must not start processes")


def _redirect_defaults(monkeypatch, module, real, fake):
    """Point every function default argument equal to `real` at `fake`.

    Needed because e.g. load_user(path=CATEGORIES_FILE) bound the real path
    when the module was imported.
    """
    for obj in list(vars(module).values()):
        defaults = getattr(obj, "__defaults__", None)
        if callable(obj) and defaults and any(d == real for d in defaults):
            monkeypatch.setattr(
                obj, "__defaults__", tuple(fake if d == real else d for d in defaults)
            )


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    manual = tmp_path / "manual"
    categories_file = manual / "categories.json"
    assets_file = manual / "assets.json"

    _redirect_defaults(monkeypatch, categories, categories.CATEGORIES_FILE, categories_file)
    _redirect_defaults(monkeypatch, gold, gold.ASSETS_FILE, assets_file)
    monkeypatch.setattr(categories, "CATEGORIES_FILE", categories_file)
    monkeypatch.setattr(category_rules, "PERSONAL_RULES_FILE", manual / "category_rules.json")
    monkeypatch.setattr(gold, "ASSETS_FILE", assets_file)  # also read by services.stamp.db_stamp

    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("RAW_PDF_DIR", str(tmp_path / "raw"))
    for var in (
        "STATEMENT_PASSWORD",
        "CAS_PASSWORD",
        "CDSL_CAS_PASSWORD",
        "CAS_QUERY",
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "POLL_INTERVAL",
    ):
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setattr(urllib.request, "urlopen", _no_network)
    monkeypatch.setattr(subprocess, "run", _no_process)
    monkeypatch.setattr(subprocess, "Popen", _no_process)

    return SimpleNamespace(
        tmp=tmp_path,
        db_path=db_path,
        categories_file=categories_file,
        assets_file=assets_file,
        rules_file=manual / "category_rules.json",
    )
