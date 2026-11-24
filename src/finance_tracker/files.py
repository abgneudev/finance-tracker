"""Writing files the app keeps. Every JSON file write goes through write_json,
so it can be encrypted in one place later."""

import json
from pathlib import Path


def write_json(path, data, sort_keys=False):
    """Save data as JSON (indent 2). Atomic: a crash never leaves a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=sort_keys))
    tmp.replace(path)
