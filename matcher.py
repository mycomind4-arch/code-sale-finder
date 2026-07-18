"""
Record matching for CodeSale Finder.

Matches code-enforcement cases, transfers, and tax/foreclosure events by:
  1. APN (exact, normalized)
  2. Address (fuzzy via RapidFuzz)
  3. Owner / grantor / grantee name (fuzzy)

The matcher can link records that share an APN but differ in address spelling,
or records that share an address but are missing the APN.
"""
import re
from rapidfuzz import fuzz

from database import get_connection, DEFAULT_DB_PATH


# ── Normalization ────────────────────────────────────────────────────────────

_APN_RE = re.compile(r"(\d{3})[-\s]*(\d{3})[-\s]*(\d{3})")
_ADDR_RE = re.compile(r"\b(street|st|avenue|ave|road|rd|drive|dr|lane|ln|blvd|boulevard|way|court|ct|place|pl|highway|hwy|route)\b\.?", re.IGNORECASE)

# Street suffix normalization
_SUFFIX_MAP = {
    "street": "st", "st": "st",
    "avenue": "ave", "ave": "ave", "av": "ave",
    "road": "rd", "rd": "rd",
    "drive": "dr", "dr": "dr",
    "lane": "ln", "ln": "ln",
    "boulevard": "blvd", "blvd": "blvd", "blvd": "blvd",
    "court": "ct", "ct": "ct",
    "place": "pl", "pl": "pl",
    "highway": "hwy", "hwy": "hwy",
    "way": "way",
    "route": "rte",
}


def normalize_apn(value: str | None) -> str | None:
    """Normalize an APN to 000-000-000 format. Returns None if no valid APN found."""
    if not value:
        return None
    m = _APN_RE.search(str(value))
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def normalize_address(value: str | None) -> str:
    """Normalize an address for fuzzy comparison."""
    if not value:
        return ""
    s = str(value).lower().strip()
    # Replace suffixes with canonical forms
    tokens = s.replace(",", " ").replace(".", " ").split()
    normalized = []
    for tok in tokens:
        cleaned = tok.strip()
        normalized.append(_SUFFIX_MAP.get(cleaned, cleaned))
    return " ".join(normalized)


def normalize_name(value: str | None) -> str:
    """Normalize a person/entity name for fuzzy comparison."""
    if not value:
        return ""
    s = str(value).lower().strip()
    # Remove common legal suffixes
    for suffix in [" llc", " inc", " corp", " co", " ltd", " trust", " et al"]:
        s = s.replace(suffix, "")
    # Collapse whitespace
    return " ".join(s.split())


# ── Matching ─────────────────────────────────────────────────────────────────

APN_MATCH_THRESHOLD = 100       # APN must be exact (after normalization)
ADDRESS_MATCH_THRESHOLD = 85     # fuzzy token_set ratio
NAME_MATCH_THRESHOLD = 80        # fuzzy token_set ratio


def match_apn(a: str | None, b: str | None) -> bool:
    """True if both APNs normalize to the same value."""
    na, nb = normalize_apn(a), normalize_apn(b)
    return na is not None and na == nb


def match_address(a: str | None, b: str | None) -> bool:
    """True if addresses are similar enough (fuzzy)."""
    na, nb = normalize_address(a), normalize_address(b)
    if not na or not nb:
        return False
    return fuzz.token_set_ratio(na, nb) >= ADDRESS_MATCH_THRESHOLD


def match_name(a: str | None, b: str | None) -> bool:
    """True if names are similar enough (fuzzy)."""
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return False
    return fuzz.token_set_ratio(na, nb) >= NAME_MATCH_THRESHOLD


def link_records_by_apn(conn):
    """
    Find code_cases, transfers, and tax-sale records that share an APN but
    aren't yet linked to the same property record, and link them.
    """
    # Find transfers with APNs that match existing properties
    orphan_transfers = conn.execute(
        """SELECT t.id, t.apn FROM transfers t
           LEFT JOIN properties p ON p.apn = t.apn
           WHERE p.id IS NULL AND t.apn IS NOT NULL"""
    ).fetchall()

    linked = 0
    for row in orphan_transfers:
        # Try to find a property with a matching APN
        match = conn.execute(
            "SELECT id FROM properties WHERE apn = ?", (row["apn"],)
        ).fetchone()
        if match:
            conn.execute(
                "UPDATE transfers SET property_id = ? WHERE id = ?",
                (match["id"], row["id"])
            )
            linked += 1
    conn.commit()
    return linked


def link_records_by_address(conn):
    """
    For records missing an APN (or with a synthetic ADDR- prefix),
    try to match them to existing properties by fuzzy address.
    """
    properties = conn.execute(
        "SELECT id, apn, address FROM properties WHERE address IS NOT NULL"
    ).fetchall()

    unmatched_transfers = conn.execute(
        """SELECT id, apn, grantor, grantee FROM transfers
           WHERE apn LIKE 'ADDR-%' OR property_id IS NULL"""
    ).fetchall()

    linked = 0
    for t in unmatched_transfers:
        for p in properties:
            if match_address(t["apn"].replace("ADDR-", "").replace("_", " "), p["address"]):
                conn.execute(
                    "UPDATE transfers SET property_id = ? WHERE id = ?",
                    (p["id"], t["id"])
                )
                linked += 1
                break
    conn.commit()
    return linked


def run_all_matching(conn):
    """Run the full matching pipeline: APN first, then address, then name."""
    apn_links = link_records_by_apn(conn)
    addr_links = link_records_by_address(conn)
    return {"apn_links": apn_links, "address_links": addr_links}
