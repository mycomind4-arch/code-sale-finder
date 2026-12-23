"""
Classification rules for CodeSale Finder.

Four classifications:
  1. confirmed_government_taking
  2. tax_sale_after_code_enforcement
  3. possible_pressured_sale
  4. ownership_change_after_notice_cause_unknown

Plus a sentinel for properties with notices but no subsequent transfer:
  owner_retained_property

Deterministic rules based on event sequences. No AI legal conclusions.
"""
from database import get_connection, DEFAULT_DB_PATH

# Transfer types that indicate a government sale
GOVERNMENT_SALE_TYPES = {"tax_deed", "foreclosure_deed", "sheriff_deed", "trustee_deed"}

# Private sale types
PRIVATE_SALE_TYPES = {"grant_deed", "quitclaim_deed", "warranty_deed", "deed_of_trust", "grant_deed"}

# Thresholds
SUBSTANTIAL_PENALTY = 500.0     # penalty or lien amount to count as "substantial"
LIEN_PAYOFF_WINDOW_DAYS = 90   # lien released within N days of a sale → suggests payoff at closing


def _days_between(date_a: str, date_b: str) -> int | None:
    """Days between two YYYY-MM-DD strings. None if either is missing/invalid."""
    if not date_a or not date_b:
        return None
    from datetime import datetime
    try:
        da = datetime.strptime(date_a[:10], "%Y-%m-%d")
        db = datetime.strptime(date_b[:10], "%Y-%m-%d")
        return abs((db - da).days)
    except (ValueError, TypeError):
        return None


def classify_property(property_id: int, conn) -> dict:
    """
    Classify a single property based on its event history.

    Returns:
        {
            "classification": str,
            "first_notice_date": str | None,
            "transfer_date": str | None,
            "transfer_type": str | None,
            "has_lien": bool,
            "has_government_sale": bool,
            "reasoning": str,
        }
    """
    # Gather events
    notices = conn.execute(
        "SELECT * FROM notices WHERE property_id = ? ORDER BY notice_date", (property_id,)
    ).fetchall()
    liens = conn.execute(
        "SELECT * FROM liens WHERE property_id = ? ORDER BY lien_date", (property_id,)
    ).fetchall()
    transfers = conn.execute(
        "SELECT * FROM transfers WHERE property_id = ? ORDER BY recording_date", (property_id,)
    ).fetchall()

    first_notice_date = notices[0]["notice_date"] if notices and notices[0]["notice_date"] else None

    # No notices → not a code-enforcement property
    if not first_notice_date:
        return {
            "classification": "not_code_enforcement",
            "first_notice_date": None,
            "transfer_date": None,
            "transfer_type": None,
            "has_lien": bool(liens),
            "has_government_sale": False,
            "reasoning": "No code-enforcement notice found.",
        }

    # Find transfers that occurred AFTER the first notice
    later_transfers = [
        t for t in transfers
        if t["recording_date"] and _days_between(first_notice_date, t["recording_date"]) is not None
        and t["recording_date"] >= first_notice_date
    ]

    if not later_transfers:
        return {
            "classification": "owner_retained_property",
            "first_notice_date": first_notice_date,
            "transfer_date": None,
            "transfer_type": None,
            "has_lien": bool(liens),
            "has_government_sale": False,
            "reasoning": "No ownership change after the first code-enforcement notice.",
        }

    # Take the first transfer after the notice
    transfer = later_transfers[0]
    transfer_type = transfer["transfer_type"] or ""
    transfer_date = transfer["recording_date"]

    # Check for liens before the transfer
    liens_before = [
        l for l in liens
        if l["lien_date"] and transfer_date
        and l["lien_date"] <= transfer_date
    ]
    has_lien = len(liens_before) > 0

    # Check for lien release near the transfer date (suggests payoff at closing)
    lien_released_near_sale = any(
        l["released"] and l["release_date"]
        and _days_between(l["release_date"], transfer_date) is not None
        and _days_between(l["release_date"], transfer_date) <= LIEN_PAYOFF_WINDOW_DAYS
        for l in liens_before
    )

    # Check for substantial penalty or lien
    max_penalty = max((n["penalty_amount"] or 0) for n in notices) if notices else 0
    max_lien = max((l["amount"] or 0) for l in liens_before) if liens_before else 0
    has_substantial_penalty = max(max_penalty, max_lien) >= SUBSTANTIAL_PENALTY

    # ── Classification logic ──

    # 1. Tax sale after code enforcement:
    #    Keep tax deeds in their own category even when a prior lien exists.
    #    A lien's presence does not change the recorded transfer instrument.
    if transfer_type == "tax_deed":
        return {
            "classification": "tax_sale_after_code_enforcement",
            "first_notice_date": first_notice_date,
            "transfer_date": transfer_date,
            "transfer_type": "tax_deed",
            "has_lien": has_lien,
            "has_government_sale": True,
            "reasoning": (
                "Property sold by Tax Collector after code-enforcement notice. "
                "Sequence confirmed; causation not necessarily established."
            ),
        }

    # 2. Other government-sale deed types with a prior lien.
    if transfer_type in GOVERNMENT_SALE_TYPES and has_lien:
        return {
            "classification": "confirmed_government_taking",
            "first_notice_date": first_notice_date,
            "transfer_date": transfer_date,
            "transfer_type": transfer_type,
            "has_lien": True,
            "has_government_sale": True,
            "reasoning": (
                "Code-enforcement notice → lien recorded → government sale "
                f"({transfer_type}) → deed transferred. Full chain documented."
            ),
        }

    # 3. Possible forced/pressured sale:
    #    private sale after substantial penalty/lien, or lien payoff near closing
    if transfer_type in PRIVATE_SALE_TYPES and (
        has_substantial_penalty or lien_released_near_sale
    ):
        reason_parts = []
        if has_substantial_penalty:
            reason_parts.append(f"substantial penalty/lien (${max(max_penalty, max_lien):,.2f})")
        if lien_released_near_sale:
            reason_parts.append("lien released near sale date")
        return {
            "classification": "possible_pressured_sale",
            "first_notice_date": first_notice_date,
            "transfer_date": transfer_date,
            "transfer_type": transfer_type,
            "has_lien": has_lien,
            "has_government_sale": False,
            "reasoning": (
                f"Private sale after {' and '.join(reason_parts)}. "
                "Candidate for pressured sale; causation not yet established."
            ),
        }

    # 4. Ownership change after notice — cause unknown
    return {
        "classification": "ownership_change_after_notice_cause_unknown",
        "first_notice_date": first_notice_date,
        "transfer_date": transfer_date,
        "transfer_type": transfer_type,
        "has_lien": has_lien,
        "has_government_sale": False,
        "reasoning": (
            "Property changed ownership after code-enforcement notice, "
            "but available evidence does not establish why."
        ),
    }


# Human-readable labels for the UI
CLASSIFICATION_LABELS = {
    "confirmed_government_taking": "Confirmed government taking",
    "tax_sale_after_code_enforcement": "Tax sale after code enforcement",
    "possible_pressured_sale": "Possible pressured sale",
    "ownership_change_after_notice_cause_unknown": "Ownership change — cause unknown",
    "owner_retained_property": "Owner retained property",
    "not_code_enforcement": "Not a code-enforcement property",
}


def classify_all(conn):
    """
    Classify every property in the database.
    Returns a list of {property_id, apn, address, ...classification fields}.
    """
    properties = conn.execute("SELECT id, apn, address, city FROM properties").fetchall()
    results = []
    for p in properties:
        cls = classify_property(p["id"], conn)
        results.append({
            "property_id": p["id"],
            "apn": p["apn"],
            "address": p["address"],
            "city": p["city"],
            **cls,
        })
    return results


def store_classifications(conn, results: list[dict]):
    """Persist classification results back into a lightweight cache.
    Stored in the properties table's current_owner field is NOT appropriate;
    instead we return results for the UI to use directly.
    (SQLite has no JSON column here, so the UI holds results in session_state.)
    """
    pass  # Classifications are derived on demand; no persistence needed.
