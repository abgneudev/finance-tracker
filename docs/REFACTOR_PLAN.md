# Refactor plan

## Rules
- One step per session. Run its checks, commit locally, never push.
- Report in under 15 lines unless something failed. If a check fails or the baseline diff isn't identical, stop and tell me.
- No behavior changes during phase 1. No new features.
- Before committing any step that touches the app, give me an exact browser checklist and wait for my confirmation.
- Tests use made-up data only. No real names, amounts or account details.
- README.md and web/index.html are read-only (chmod a-w). Restore write access only in step 13 (index.html) and step 15 (README.md).
- Update the Progress section at the end of every step.

## Checks
A: pytest passes
B: parse every PDF, diff against ~/ft-baseline
C: API responses diff against baseline (~/ft-baseline/tools/snapshot.py)
D: browser click-through (I do this)
E: main.py --once on a DB copy, then SYNC in the UI

## Target
src/finance_tracker/ with config, cli/, gmail/, pdf/, parsers/, storage/, market/, services/, security/ (empty, reserved), web/ (+ static/). tests/, scripts/dev/.
Dependencies point one way: web/cli -> services -> parsers/storage/gmail/market/pdf -> config.
Every DB connection, PDF write and JSON write goes through one function each (for encryption later).

## Steps
1. Tooling. DONE 2d9da41
2. Characterization tests (240). DONE 3d9dd63
3. Central config.py. DONE b1f7b05
4. Remove duplication: one OAuth/token module, one JSON writer, one money/date helper, one txn-key function. DONE 5c8dd99
5. DONE (config.py, convert.py, parsers/bank.py moved into the package). Create package src/finance_tracker (pip install -e .), move parser and money helpers. Root main.py and web.py stay as thin wrappers. A-D
6. DONE. Storage layer: db.py, queries.py, schema files, processed_emails SQL from main.py -> storage/. A-E
7. DONE. Gmail package (gmail/auth.py, gmail/client.py; root gmail_client.py and google_auth.py are wrappers). A, E
8. DONE. Split investments.py -> parsers/cas.py, storage/holdings.py, market/amfi.py, market/ibja.py, services/gold.py. A-D, plus add and delete a test gold lot
9. DONE. Categorize service + category_rules.py. Move personal rules (names, lender, loan) to data/manual/ (gitignored). A-D, plus set and undo a category
10. DONE. RISKY. Move cashflow, portfolio, sync out of web.py into services/. SYNC reads main.py log text: keep it word-for-word. A-E
11. DONE. Split web server: server.py, routes.py, guards.py, app_mode.py. C, D, plus app mode shuts itself down
12. DONE. Ingest service + cli/poll.py. A, E
13. DONE. Split index.html -> html, css, js in web/static/. D
14. DONE. Dev scripts -> scripts/dev/
15. DONE. Entry points ft-poll, ft-web. Add Treasury.vbs to scripts/windows/ (ask me for it), point it at the new entry point, remove root wrappers. Update README.
16. ruff format, own commit
Steps 14-16 can run in one session.

## Fix later (after phase 1)
1. GET errors drop the connection with no response
2. main.py crashes with bare KeyError when DB_PATH is missing
3. Empty DB summary has no categories key
4. Make DB_PATH, RAW_PDF_DIR, token paths absolute (data change: decide what to do with existing relative raw_pdf_path rows)
5. WEB_PORT in .env is ignored

## Later phases
Phase 2, security: app password (hashed), encrypted DB (SQLCipher), encrypted PDFs and manual JSON, data files chmod 600, laptop-only. Tailscale for phone access later.
Phase 3, redesign: keep terminal theme, make it feel like a personal tool, not a dashboard.

## Progress
Step 15 done (ft-poll / ft-web console scripts; root wrappers removed; files.py -> finance_tracker/files.py; investments/db CLIs -> cli/investments.py, cli/statement.py; SYNC and price refresh run `python -m`; scripts/windows/Treasury.vbs runs ft-web --app; README rewritten and read-only again; tests import the package directly).
Next: step 16
