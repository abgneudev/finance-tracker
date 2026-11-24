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
16. DONE. ruff format, own commit
Steps 14-16 can run in one session.

## Fix later (after phase 1)
1. GET errors drop the connection with no response
2. main.py crashes with bare KeyError when DB_PATH is missing
3. Empty DB summary has no categories key
4. Make DB_PATH, RAW_PDF_DIR, token paths absolute (data change: decide what to do with existing relative raw_pdf_path rows)
5. WEB_PORT in .env is ignored
6. From/to period range in /api/summary (redesign picker presets "last 3 mo", "FY", year and shift-range are hidden until then)

## Later phases
Phase 2, security: app password (hashed), encrypted DB (SQLCipher), encrypted PDFs and manual JSON, data files chmod 600, laptop-only. Tailscale for phone access later.
Phase 3, redesign: keep terminal theme, make it feel like a personal tool, not a dashboard.

## Progress
Phase 1 done. Step 16: ruff format on all Python (AST-identical; A, B, C, E unchanged). 32 ruff check findings left (mostly E501).
Fix-later 1, 2, 3, 5 DONE (one commit each; tests that pinned the old behaviour updated; A, B, C, E unchanged vs step16).
Next: fix-later 4 (absolute paths, data change), then phase 2.
Phase 3 (redesign) planned 2026-11-25, before phase 2; proposals and API gaps decided. Step 1 in progress.

## Phase 3: redesign
Started 2026-11-25, before phase 2 (frontend only). Design: docs/design/1-home.html … 5-ledger.html (made-up data; read for markup, colors, spacing), plus the user's screenshots.
Screenshots match the HTML except: the ledger table scrolls vertically inside its section (header to total row).
Files: src/finance_tracker/web/static/ (index.html, style.css, app.js). Keep one css + one js file: every extra file needs a config.STATIC_FILES entry.

### Rules
- Frontend only. No backend behavior change; pytest passes. A number the API doesn't give = ask first.
- Keep every feature that works today. No place in the design = list it and ask.
- No Google Fonts: JetBrains Mono self-hosted in static/ (woff2 + OFL license).
- All colors/spacing as CSS variables in one :root block in style.css.
- Each step: own commit, browser checklist, wait for confirmation. Checks A + D (+ C: only page.json may differ).
- Between steps the app must stay fully usable: screens not yet redone show their old view inside the new frame.

### Design tokens (from the design files)
Color
- --page #0c0c0c · --window #0f0f0f · --window-line #1c1c1c · --popover #151515
- --line #2c2c2c (section border, tab underline, header rule) · --row-line #1f1f1f · --track-dot #3a3a3a
- --text #ece9e2 · --text-2 #bdb7ab (secondary list text, double-underline rule) · --dim #9a948a
- --btn-line #555 · --kbd-line #444 · --off #4a4a4a (disabled text) · --off-line #333 (dashed, disabled)
- --amber #ffb000 · --amber-soft #2a2108 (selected list item) · --review-bg #261c08 (row needing review)
- --green #5fd38a (in, gain, net worth) · --red #ff7070 (out, loss, stamps)
- series: --bank #5ee6d0 · --liquid #c4b5fd (also "invested") · --gold #ffb000 · --equity #5fd38a · --moved #8f8a80
  (DEBT / STOCKS / BONDS / OTHER have no design color yet: proposed in step 1, shown in the checklist)
- --shadow 0 12px 32px rgba(0,0,0,.6)
Type (JetBrains Mono 400 / 700 / 800)
- base 14 · kbd + caps label 12 (label letter-spacing .16em) · picker/stat 15 · bank figure 20 · section total 24
- screen figure 30/800 · home hero 56/800, line-height 1, letter-spacing -.03em, ₹ at .55em raised
Spacing / shape
- page padding 24 · window max 1040, radius 10, padding 14 20 16, gap 14
- section padding 24 16 16, gap 12; title at top -10 / left 12, padding 0 6, line-height 20
- section columns gap 16 · list row padding 7 0 · table row padding 6 0 · grid gap 12-14
- buttons min-height 32 (34 for month arrows / picker) · bars 16 tall (12 in reserves, 10 in tables)
- bar segment 9 on / 2 off · dotted track 2px conic checker · stamp 2px border, rotate -4deg

### Shared components (step 1 builds them all)
- frame: near-black page, one centered window
- tabbar: 5 tabs with a live number, active = amber bg / black text; right: "s sync" (amber outline) and "?"
- section: bordered box, amber "[key] title" on the top border; its key focuses it (scroll into view, brighter border, j/k act on it)
- bar: segmented fill on the dotted track; also a stacked version (budget "out")
- swatch (12px square), stamp (rotated red label), total (top rule + double underline)
- money: ₹ with Indian grouping; short form for tabs (63.8k, 3.64L)
- period picker: ‹ MON-YYYY ▾ › with popover (presets, years, month grid, keys ← → ↑ ↓ shift enter)
- footer: this screen's key hints on the left, sync status on the right (● ok · failed · last sync time)
- keyboard: one handler. Globals 1-5, s, ?, Ctrl+K (and ":" as today), Esc. Then the active screen's keys.
  Ignored while typing in an input/select/textarea (Esc still works there).
- overlays restyled: Ctrl+K palette, ? help (lists globals + the current screen's keys), toast

### Screens
1 home (tab shows no number, as drawn) = today's Overview
  net worth hero + "assets only" stamp; [a] available now (bank, liquid); [t] long term (gold, equity, other parts)
2 reserves (tab: available now = BANK + LIQUID) = bank cards + liquid fund + daily balance chart
  [b] bank: balance, bank ••last4, as of, share of available (one row per account)
  [l] liquid fund: value, fund name, units, price date
  balance chart for the picked month: low / high / end, hover shows the day and balance (as today)
3 budget (tab: spent this period) = where it went + by category + period picker
  [w] in / out bars, spent (per day), invested, moved, total out; "no income yet" stamp when income is 0
  [c] by category: j/k move, enter = open ledger filtered to that category
4 wealth (tab: funds + gold value) = Investments
  header: total, invested, gain; [f] funds table; [g] gold: rate line, 24K/22K, lots table, total row
5 ledger (tab: to-review count) = ledger + [c] categorize panel on the right; table scrolls vertically inside its section

### Features with no place in the design: all approved 2026-11-25
1. Categorize: "just this one / all from this payee". Panel gets a two-way switch at the top:
   "[a] all from MEGHANA R" / "[o] only this one". Default = all, as today. The toast says which one was saved.
2. Categorize: there are 17 categories, the design shows 6. Panel lists all, grouped "spending" / "not spending",
   with a type-to-find box (as today's picker). Letter keys only while the panel is focused (c), so they don't clash
   with screen keys. Letters: first free letter of each label, shown as kbd. "clear my choice" stays (only for rows you set).
   Panel follows the selected row (j/k); with no selection it shows the first row to review. Clicking a row selects it.
3. Category filter coming from budget (or palette): a removable "food ×" chip next to all / latest / to review.
4. Ledger sorting by column header: kept, headers clickable, small ▲▼ on the active one.
5. Ledger extras kept quietly: "new since last load" highlight, rule between days, auto-sorted category in dim,
   filtered total + "clear filters" when nothing matches, year in the date when the period spans years.
6. "N unsorted" line in where-it-went (jumps to ledger to review): kept as an amber row under "moved".
7. Gmail login expired banner + LOG IN WITH GOOGLE: amber-bordered strip under the tab bar, only when needed.
8. Sync log (main.py output after a sync): click the footer sync status to open it in an overlay (like help).
9. LIVE / stale badge: the footer dot goes red with "offline" when /api/stamp fails.
10. All time / latest: today keys A and L. Design uses a, l, t as section keys, so they move into the picker presets
    and the palette (LT, ALL); "all" and "latest" buttons stay on budget and ledger as drawn.
11. Gold "+ add gold": inline form at the bottom of the gold section (date, grams, paid, note), Esc closes.
    "×" delete keeps the two-step "delete?" confirm. Manual rate form: shown under the rate line only when IBJA failed
    or there is no IBJA rate (same rule as today). "r" = refresh rate.
12. Gold break-even line ("rate needs to rise x% to break even"): not in the design. Proposal: dim text under the rate line.
13. Funds allocation bar and funds TOTAL row: not in the design (weight bars per row replace the bar). Proposal: drop the
    bar, keep a total row styled like the gold total. "(CAS)" after a price date that isn't live: kept, dim.
14. Brand (₹ TREASURY · NATION OF ONE): not in the design. Proposal: keep page title + favicon, no brand in the window. Browser tab title stays "TREASURY · Nation of One".
15. URL hashes: #home #reserves #budget #wealth #ledger; old #overview #bank #invest still open the matching screen.

### API gaps: decided 2026-11-25
1. Period presets "last 3 mo", "FY 26-27", "2026" and shift-range: /api/summary takes one month or "all" only.
   Decided: the picker ships with this month / any month / all time; the other presets and shift-range are hidden. Range API = fix-later 6.
2. Tab "ledger ·N" and budget numbers are for the picked period (as today's badge). An all-time to-review count needs
   a second month=all fetch or a new field. Decided: keep per period.
3. Home "NET WORTH (AS OF date)": no single date in the API. Proposal: the oldest input date (bank as-of, fund price
   date, gold rate date) computed on the page, so the label never overstates freshness. Approved.
4. Fonts: config.STATIC_FILES (backend config) only lists style.css and app.js, so font files can't be served without
   adding entries (font/woff2) + extending test_http_static_file. Font files go flat in static/ so pyproject's
   "static/*" still packages them. This is the one backend file step 1 must touch. Approved.

### Steps
1. Tokens + shell: fonts (self-hosted, OFL), :root tokens, frame, tabbar with live numbers, section, bar, stamp, total,
   footer, keyboard core, restyled palette / help / toast, login strip, sync log overlay. Old views sit inside the frame:
   home=old overview, reserves/budget/ledger=old bank view, wealth=old investments. A, C, D
2. Home. D
3. Reserves (bank, liquid, balance chart + month picker). D
4. Budget (where it went, by category, period picker popover, enter -> ledger filter). D
5. Wealth (funds, gold, add/delete lot, rate, purity, manual rate). D, plus add and delete a test gold lot
6. Ledger + categorize panel (both scopes, clear my choice, sort, filters, j/k/c, /). D, plus set and undo a category
7. Clean-up: delete the old sidebar CSS, icon sprite and dead JS; full click-through of every screen. A, C, D, E (SYNC)
