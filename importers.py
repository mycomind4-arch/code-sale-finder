"""
Importers for CodeSale Finder.

Three source lists feed the database:
  A. Code-enforcement cases  → properties, code_cases, notices
  B. Ownership transfers     → transfers
  C. Tax sales / foreclosures → transfers (with transfer_type set)

Each importer accepts raw records (list of dicts) and inserts them into SQLite.
The actual scraping of Humboldt County webpages is handled by the crawl_* helpers,
which use Playwright/Crawl4AI to fetch pages and return parsed dicts.

These importers are deliberately decoupled from the scraping layer so that data
can also be loaded from CSV, JSON, or manual entry without a browser.
"""
import csv
import json
from pathlib import Path
from database import get_connection, upsert_property, insert_record, DEFAULT_DB_PATH


# ── Helpers ──────────────────────────────────────────────────────────────────

def _clean(value):
    """Normalize a raw field value: strip whitespace, return None for blanks."""
    if value is None:
        return None
    s = str(value).strip()
    return s if s else None


def _parse_date(value):
    """Best-effort date normalization to YYYY-MM-DD."""
    if not value:
        return None
    s = str(value).strip()
    # Already ISO
    if len(s) >= 10 and s[4] == '-' and s[7] == '-':
        return s[:10]
    # MM/DD/YYYY
    for fmt in ("%m/%d/%Y", "%m-%d-%Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            from datetime import datetime
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s  # leave as-is if unparseable


# ── A. Code-enforcement cases ────────────────────────────────────────────────

def import_code_case(conn, record: dict):
    """
    Insert one code-enforcement case + its first notice.

    Expected keys (all optional except apn or address):
        apn, address, city, zip, owner, case_number, case_status,
        opened_date, description,
        notice_date, notice_type, penalty_amount, lien_amount,
        lien_recording_number, lien_date,
        source_url, document_path
    """
    apn = _clean(record.get("apn"))
    address = _clean(record.get("address"))
    if not apn and not address:
        raise ValueError("Code case needs at least an APN or address")

    prop_fields = {}
    for k in ("address", "city", "zip", "owner"):
        v = _clean(record.get(k))
        if v:
            prop_fields[{"owner": "current_owner"}.get(k, k)] = v
    if not apn:
        apn = f"ADDR-{address.upper().replace(' ', '_')}"
    property_id = upsert_property(conn, apn, **prop_fields)

    case_id = insert_record(conn, "code_cases",
        property_id=property_id,
        apn=apn,
        case_number=_clean(record.get("case_number")),
        case_status=_clean(record.get("case_status")) or "open",
        opened_date=_parse_date(record.get("opened_date")),
        description=_clean(record.get("description")),
    )

    notice_date = _parse_date(record.get("notice_date"))
    notice_id = None
    if notice_date or record.get("notice_type"):
        notice_id = insert_record(conn, "notices",
            property_id=property_id,
            code_case_id=case_id,
            notice_date=notice_date,
            notice_type=_clean(record.get("notice_type")) or "Notice to abate",
            penalty_amount=float(record["penalty_amount"]) if record.get("penalty_amount") else None,
            lien_amount=float(record["lien_amount"]) if record.get("lien_amount") else None,
            lien_recording_number=_clean(record.get("lien_recording_number")),
            lien_date=_parse_date(record.get("lien_date")),
        )

    # Store evidence link
    source_url = _clean(record.get("source_url"))
    if source_url:
        insert_record(conn, "evidence",
            property_id=property_id,
            code_case_id=case_id,
            notice_id=notice_id,
            source_type="code_case",
            source_url=source_url,
            document_path=_clean(record.get("document_path")),
            description=_clean(record.get("description")) or "Code enforcement case",
            event_date=notice_date,
        )

    return property_id, case_id


# ── B. Ownership transfers (deeds) ──────────────────────────────────────────

def import_transfer(conn, record: dict):
    """
    Insert one ownership transfer (deed).

    Expected keys:
        apn, address, recording_date, grantor, grantee, document_type,
        instrument_number, transfer_type, sale_amount, source_url
    """
    apn = _clean(record.get("apn"))
    address = _clean(record.get("address"))
    if not apn:
        if address:
            apn = f"ADDR-{address.upper().replace(' ', '_')}"
        else:
            raise ValueError("Transfer needs an APN or address")

    # Upsert property if address provided and not yet known
    prop = conn.execute("SELECT id FROM properties WHERE apn = ?", (apn,)).fetchone()
    if prop:
        property_id = prop[0]
    else:
        property_id = upsert_property(conn, apn,
            address=address,
            city=_clean(record.get("city")),
        )

    transfer_id = insert_record(conn, "transfers",
        property_id=property_id,
        apn=apn,
        recording_date=_parse_date(record.get("recording_date")),
        grantor=_clean(record.get("grantor")),
        grantee=_clean(record.get("grantee")),
        document_type=_clean(record.get("document_type")) or "Grant Deed",
        instrument_number=_clean(record.get("instrument_number")),
        transfer_type=_clean(record.get("transfer_type")) or "grant_deed",
        sale_amount=float(record["sale_amount"]) if record.get("sale_amount") else None,
        related_case_number=_clean(record.get("related_case_number")),
    )

    source_url = _clean(record.get("source_url"))
    if source_url:
        insert_record(conn, "evidence",
            property_id=property_id,
            transfer_id=transfer_id,
            source_type="transfer",
            source_url=source_url,
            document_path=_clean(record.get("document_path")),
            description=f"Deed: {record.get('grantor', '')} → {record.get('grantee', '')}",
            event_date=_parse_date(record.get("recording_date")),
        )

    return transfer_id


# ── C. Tax sales / foreclosure events ────────────────────────────────────────

def import_tax_or_foreclosure(conn, record: dict):
    """
    Insert a tax-sale or foreclosure event as a transfer with the appropriate type.

    Expected keys:
        apn, address, sale_date, sale_type, buyer,
        instrument_number, related_case_number, source_url
    """
    sale_type = _clean(record.get("sale_type")) or "tax_sale"
    transfer_type_map = {
        "tax_sale": "tax_deed",
        "tax_deed": "tax_deed",
        "foreclosure": "foreclosure_deed",
        "sheriff_sale": "sheriff_deed",
        "trustee_sale": "trustee_deed",
    }
    transfer_type = transfer_type_map.get(sale_type, "tax_deed")

    enriched = {
        **record,
        "recording_date": record.get("sale_date"),
        "grantee": record.get("buyer"),
        "transfer_type": transfer_type,
    }
    return import_transfer(conn, enriched)


# ── Bulk loaders (CSV / JSON) ────────────────────────────────────────────────

def load_csv(path: str | Path, record_type: str, db_path: Path = DEFAULT_DB_PATH):
    """Load records from a CSV file into the database."""
    importer = {
        "code_case": import_code_case,
        "transfer": import_transfer,
        "tax_or_foreclosure": import_tax_or_foreclosure,
    }[record_type]

    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        count = 0
        with get_connection(db_path) as conn:
            for row in reader:
                importer(conn, row)
                count += 1
            conn.commit()
    return count


def load_json(path: str | Path, record_type: str, db_path: Path = DEFAULT_DB_PATH):
    """Load records from a JSON file (array of dicts) into the database."""
    importer = {
        "code_case": import_code_case,
        "transfer": import_transfer,
        "tax_or_foreclosure": import_tax_or_foreclosure,
    }[record_type]

    data = json.loads(Path(path).read_text())
    count = 0
    with get_connection(db_path) as conn:
        for record in data:
            importer(conn, record)
            count += 1
        conn.commit()
    return count
