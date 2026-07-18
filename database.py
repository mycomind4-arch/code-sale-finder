"""Database connection and query helpers for CodeSale Finder."""
import sqlite3
from pathlib import Path
from contextlib import contextmanager

DEFAULT_DB_PATH = Path(__file__).parent / "data" / "codesale.db"


def init_db(db_path: Path | str = DEFAULT_DB_PATH) -> Path:
    """Initialize the SQLite database with the schema. Returns the db path."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    schema_path = Path(__file__).parent / "schema.sql"
    schema_sql = schema_path.read_text()

    with sqlite3.connect(str(db_path)) as conn:
        conn.executescript(schema_sql)
    return db_path


@contextmanager
def get_connection(db_path: Path | str = DEFAULT_DB_PATH):
    """Context manager for a SQLite connection with row factory."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()


def upsert_property(conn, apn: str, **fields) -> int:
    """Insert or update a property by APN. Returns the property id."""
    cols = {"apn": apn, **fields}
    placeholders = ", ".join(cols.keys())
    values = list(cols.values())
    updates = ", ".join(f"{k}=excluded.{k}" for k in fields if k != "apn")

    sql = f"""
        INSERT INTO properties ({placeholders})
        VALUES ({", ".join("?" * len(values))})
        ON CONFLICT(apn) DO UPDATE SET {updates}, updated_date=datetime('now')
    """
    cur = conn.execute(sql, values)
    return cur.lastrowid if cur.lastrowid else conn.execute(
        "SELECT id FROM properties WHERE apn = ?", (apn,)
    ).fetchone()[0]


def insert_record(conn, table: str, **fields) -> int:
    """Insert a record into any table and return its id."""
    cols = list(fields.keys())
    placeholders = ", ".join("?" * len(cols))
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"
    cur = conn.execute(sql, [fields[c] for c in cols])
    return cur.lastrowid


# ── Main query: properties transferred after first code-enforcement notice ──

MATCHED_QUERY = """
    SELECT
        p.id,
        p.apn,
        p.address,
        p.city,
        p.current_owner,
        (SELECT MIN(n.notice_date) FROM notices n WHERE n.property_id = p.id) AS first_notice_date,
        t.recording_date AS transfer_date,
        t.transfer_type,
        t.grantor,
        t.grantee,
        t.instrument_number,
        t.sale_amount,
        t.related_case_number
    FROM properties p
    JOIN transfers t ON t.property_id = p.id
    WHERE EXISTS (
        SELECT 1 FROM notices n
        WHERE n.property_id = p.id
          AND n.notice_date IS NOT NULL
          AND t.recording_date > n.notice_date
    )
    ORDER BY t.recording_date
"""


def get_matched_properties(conn):
    """Return all properties where a transfer occurred after the first notice."""
    return conn.execute(MATCHED_QUERY).fetchall()


def get_property_timeline(conn, property_id: int):
    """Return all events for a property as a unified timeline, ordered by date."""
    events = []

    # Code cases
    for row in conn.execute(
        "SELECT * FROM code_cases WHERE property_id = ? ORDER BY opened_date", (property_id,)
    ):
        events.append({
            "date": row["opened_date"] or "",
            "type": "Code case opened",
            "description": f"Case #{row['case_number']}: {row['description'] or ''}",
            "source_type": "code_case",
            "id": row["id"],
        })

    # Notices
    for row in conn.execute(
        "SELECT * FROM notices WHERE property_id = ? ORDER BY notice_date", (property_id,)
    ):
        label = row["notice_type"] or "Notice"
        if row["penalty_amount"]:
            label += f" — penalty ${row['penalty_amount']:,.2f}"
        events.append({
            "date": row["notice_date"] or "",
            "type": f"Notice: {row['notice_type'] or ''}",
            "description": label,
            "source_type": "notice",
            "id": row["id"],
        })

    # Liens
    for row in conn.execute(
        "SELECT * FROM liens WHERE property_id = ? ORDER BY lien_date", (property_id,)
    ):
        events.append({
            "date": row["lien_date"] or "",
            "type": f"Lien: {row['lien_type'] or ''}",
            "description": f"${row['amount'] or 0:,.2f} — {row['recording_number'] or ''}",
            "source_type": "lien",
            "id": row["id"],
        })

    # Transfers
    for row in conn.execute(
        "SELECT * FROM transfers WHERE property_id = ? ORDER BY recording_date", (property_id,)
    ):
        events.append({
            "date": row["recording_date"] or "",
            "type": f"Transfer: {row['transfer_type'] or row['document_type'] or ''}",
            "description": f"{row['grantor'] or ''} → {row['grantee'] or ''}",
            "source_type": "transfer",
            "id": row["id"],
        })

    # Sort: events with dates first (chronological), then undated
    dated = sorted([e for e in events if e["date"]], key=lambda e: e["date"])
    undated = [e for e in events if not e["date"]]
    return dated + undated


def get_evidence_for_property(conn, property_id: int):
    """Return all evidence records for a property."""
    return conn.execute(
        "SELECT * FROM evidence WHERE property_id = ? ORDER BY event_date", (property_id,)
    ).fetchall()
