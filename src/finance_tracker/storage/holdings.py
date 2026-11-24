"""Database side of investments: the holdings schema and saving a CAS snapshot."""

from finance_tracker import config

SCHEMA = config.HOLDINGS_SCHEMA_FILE.read_text()


def ensure_schema(conn):
    conn.executescript(SCHEMA)


def save_cas(conn, data, raw_pdf_path, message_id=None):
    """Store one CAS snapshot. Returns (cas_id, holdings_saved) or None if already saved."""
    ensure_schema(conn)
    with conn:
        cur = conn.execute(
            """INSERT OR IGNORE INTO cas_statements
               (message_id, source, period_from, period_to, raw_pdf_path)
               VALUES (?, ?, ?, ?, ?)""",
            (message_id, data["source"], data["period_from"], data["period_to"], str(raw_pdf_path)),
        )
        if cur.rowcount == 0:
            return None
        cas_id = cur.lastrowid
        conn.executemany(
            """INSERT INTO holdings (cas_id, kind, name, isin, amfi, folio, fund_type,
                                     quantity, cost, price, price_date, value)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    cas_id,
                    h["kind"],
                    h["name"],
                    h["isin"],
                    h["amfi"],
                    h["folio"],
                    h["fund_type"],
                    h["quantity"],
                    h["cost"],
                    h["price"],
                    h["price_date"],
                    h["value"],
                )
                for h in data["holdings"]
            ],
        )
    return cas_id, len(data["holdings"])
