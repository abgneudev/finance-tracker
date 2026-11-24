CREATE TABLE IF NOT EXISTS cas_statements (
    id            INTEGER PRIMARY KEY,
    message_id    TEXT,                 -- Gmail message, NULL for local files
    source        TEXT NOT NULL,        -- CAMS | KFINTECH | CDSL | NSDL
    period_from   TEXT,
    period_to     TEXT NOT NULL,        -- holdings are as of this date
    raw_pdf_path  TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (source, period_from, period_to)
);

-- one row per holding in a statement (a snapshot, not a running ledger)
CREATE TABLE IF NOT EXISTS holdings (
    id          INTEGER PRIMARY KEY,
    cas_id      INTEGER NOT NULL REFERENCES cas_statements(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,          -- mf | equity | bond
    name        TEXT NOT NULL,
    isin        TEXT,
    amfi        TEXT,                   -- AMFI scheme code, used to fetch daily NAV
    folio       TEXT,
    fund_type   TEXT,                   -- EQUITY | DEBT | ... (mutual funds)
    quantity    TEXT NOT NULL,          -- units or shares, exact decimal as text
    cost        INTEGER,                -- paise, what you paid (if the CAS says)
    price       TEXT NOT NULL,          -- NAV or share price on price_date
    price_date  TEXT NOT NULL,
    value       INTEGER NOT NULL        -- paise, quantity x price on price_date
);

-- daily mutual fund prices from AMFI
CREATE TABLE IF NOT EXISTS nav_prices (
    amfi      TEXT NOT NULL,
    nav_date  TEXT NOT NULL,
    nav       TEXT NOT NULL,
    PRIMARY KEY (amfi, nav_date)
);
