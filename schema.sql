-- one row per Gmail message we've looked at (the dedupe list)
CREATE TABLE IF NOT EXISTS processed_emails (
    message_id    TEXT PRIMARY KEY,
    received_at   TEXT,
    subject       TEXT,
    status        TEXT NOT NULL,      -- 'ok' | 'failed' | 'skipped'
    error         TEXT,
    processed_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- one row per statement PDF
CREATE TABLE IF NOT EXISTS statements (
    id               INTEGER PRIMARY KEY,
    message_id       TEXT REFERENCES processed_emails(message_id),  -- NULL for local runs
    bank             TEXT NOT NULL,
    account_last4    TEXT NOT NULL,
    period_start     TEXT NOT NULL,   -- YYYY-MM-DD
    period_end       TEXT NOT NULL,
    opening_balance  INTEGER,         -- paise
    closing_balance  INTEGER,         -- paise
    raw_pdf_path     TEXT NOT NULL,
    parsed_json      TEXT NOT NULL,   -- full parser output, so you can re-parse later
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (bank, account_last4, period_start, period_end)
);

-- one row per real transaction, even if it appears in several statements
CREATE TABLE IF NOT EXISTS transactions (
    id             INTEGER PRIMARY KEY,
    statement_id   INTEGER NOT NULL REFERENCES statements(id) ON DELETE CASCADE,  -- first statement it was seen in
    account_last4  TEXT NOT NULL,
    row_no         INTEGER NOT NULL,   -- order in that statement
    txn_date       TEXT NOT NULL,
    counterparty   TEXT,
    description    TEXT NOT NULL,
    ref_no         TEXT,
    debit          INTEGER NOT NULL DEFAULT 0,   -- paise
    credit         INTEGER NOT NULL DEFAULT 0,   -- paise
    balance        INTEGER NOT NULL,             -- paise, balance right after this transaction
    UNIQUE (statement_id, row_no)
);

-- the same transaction in two overlapping statements has the same
-- account, date, amounts, resulting balance and reference
CREATE UNIQUE INDEX IF NOT EXISTS uniq_txn ON transactions
    (account_last4, txn_date, debit, credit, balance, COALESCE(ref_no, ''));