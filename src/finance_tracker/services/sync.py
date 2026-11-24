"""SYNC: run `ft-poll --once` in its own process and summarise what it logged.

The summary is read from the poller's log text, so the messages matched below
must stay word-for-word the same as the ones the poller (and the Gmail client)
write. tests/unit/test_sync_summary.py feeds exact sample lines through here.

Both background programs are started as `python -m <module>` from the project folder.
"""

import re
import subprocess
import sys

from finance_tracker import config

HERE = config.PROJECT_ROOT
# the poller's log format is "%(asctime)s %(levelname)s %(message)s"
LOG_LINE = re.compile(r"^\S+ \S+ (INFO|WARNING|ERROR) (.*)$")


def run_sync():
    """Run the pipeline in its own process and summarise what it printed.

    stdin is closed, so the poller runs non-interactively: if the Gmail login
    has expired it reports that instead of waiting for input.
    """
    proc = subprocess.run(
        [sys.executable, "-m", "finance_tracker.cli.poll", "--once"],
        cwd=HERE,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=config.SYNC_TIMEOUT,
    )
    return read_sync_output(proc.stdout + proc.stderr, proc.returncode)


def read_sync_output(out, returncode):
    """The poller's combined stdout + stderr and exit code -> the summary the page shows."""
    if "Gmail login needed" in out:
        return {"status": "login_needed"}
    lines = [m.group(2).strip() for m in map(LOG_LINE.match, out.splitlines()) if m]
    found = re.findall(r"found \d+ \w+ emails, (\d+) new", out)
    failed = returncode != 0 or "check failed" in out
    return {
        "status": "error" if failed else "ok",
        "emails_new": sum(int(n) for n in found),
        "cas_new": len(re.findall(r"CAS as of", out)),
        "txns_new": sum(int(n) for n in re.findall(r"(\d+) new transactions", out)),
        "emails_failed": out.count("marked as failed"),
        "log": lines or out.strip().splitlines()[-5:],
    }


def refresh_prices_in_background():
    """On startup, fetch today's fund prices (quietly, in its own process)."""
    subprocess.Popen(
        [sys.executable, "-m", "finance_tracker.cli.investments", "--prices"],
        cwd=HERE,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
