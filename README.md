# finance-tracker
A central hub to track personal finances.

It reads bank statement and CAS PDFs from Gmail (read-only), parses them into a
local SQLite database, and shows them in a local web page. Nothing leaves this
computer except the Gmail read and the public fund/gold price lookups.

## Setup

    python3 -m venv .venv
    .venv/bin/pip install -r requirements-dev.txt
    .venv/bin/pip install -e .
    cp .env.example .env        # then fill it in

## Run

Run these from the project folder (paths in `.env` are relative to it).

    .venv/bin/ft-poll --once    # check Gmail once (logs you in the first time)
    .venv/bin/ft-poll           # check now, then every POLL_INTERVAL (Ctrl+C to stop)
    .venv/bin/ft-web            # web page at http://localhost:8000 (Ctrl+C to stop)
    .venv/bin/ft-web --app      # app mode: stops by itself after you close the window

On Windows, `scripts/windows/Treasury.vbs` starts `ft-web --app` inside WSL and opens
it in its own window. Double-click it, or put a shortcut to it on the desktop.

Other tools:

    .venv/bin/python -m finance_tracker.cli.investments <cas.pdf>    # load a CAS PDF
    .venv/bin/python -m finance_tracker.cli.investments --prices     # refresh fund and gold prices
    .venv/bin/python -m finance_tracker.cli.statement <statement.pdf>  # load a bank PDF
    .venv/bin/python -m finance_tracker.gmail.client [--download]   # list matching emails

`scripts/dev/` has PDF debugging helpers that mask personal details.

## Data

- `data/finance.db`: everything parsed from PDFs. It can be rebuilt from the PDFs.
- `data/raw/`: the downloaded PDFs.
- `data/manual/`: things you typed in (gold, categories, personal rules). It can't be
  rebuilt. Never delete it.
- `credentials/`: the Gmail login token.

All of these are gitignored.

## Code

    src/finance_tracker/
      config.py     settings and paths
      cli/          ft-poll and the other terminal commands
      gmail/        Google login and read-only Gmail
      parsers/      bank statement and CAS PDF parsers
      storage/      SQLite: connect, save, queries, schema
      market/       fund NAVs (AMFI) and gold rates (IBJA)
      services/     ingest, categorize, cashflow, portfolio, gold, sync
      web/          ft-web server, routes, guards, app mode, static page
      security/     reserved

Dependencies point one way: web/cli -> services -> parsers/storage/gmail/market -> config.

## Tests

    .venv/bin/pytest -q
    .venv/bin/ruff check .

Tests use made-up data only.
