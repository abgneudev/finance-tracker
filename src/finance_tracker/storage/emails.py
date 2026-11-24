"""The list of Gmail messages we've already looked at (processed_emails table)."""


def is_done(conn, message_id):
    """True if this email was already handled (ok, failed or skipped)."""
    row = conn.execute(
        "SELECT status FROM processed_emails WHERE message_id = ?", (message_id,)
    ).fetchone()
    return row is not None and row[0] != "processing"


def record(conn, summary, status, error=None):
    with conn:
        conn.execute(
            """INSERT INTO processed_emails (message_id, received_at, subject, status, error)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(message_id) DO UPDATE SET
                   status = excluded.status, error = excluded.error,
                   processed_at = datetime('now')""",
            (summary["id"], summary["date"], summary["subject"], status, error),
        )
