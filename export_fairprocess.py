"""
Export CodeSale Finder results as JSON for FairProcess integration.

Produces a JSON array of property records with classification data that
FairProcess can import via the Discovery tab.

Usage:
    python -c "from export_fairprocess import export; export('discovery.json')"
    python -c "from export_fairprocess import export; export()"  # prints to stdout
"""
import json
import sys
from database import get_connection, init_db, DEFAULT_DB_PATH, get_property_timeline, get_evidence_for_property
from classifier import classify_all


def build_export() -> list[dict]:
    """Build the export data structure from the current database."""
    db_path = init_db()
    with get_connection(db_path) as conn:
        results = classify_all(conn)
        export = []

        for r in results:
            # Get full timeline for the property
            timeline = get_property_timeline(conn, r["property_id"])
            evidence = get_evidence_for_property(conn, r["property_id"])

            entry = {
                "property_id": r["property_id"],
                "apn": r["apn"],
                "address": r.get("address"),
                "city": r.get("city"),
                "classification": r["classification"],
                "first_notice_date": r.get("first_notice_date"),
                "transfer_date": r.get("transfer_date"),
                "transfer_type": r.get("transfer_type"),
                "has_lien": r.get("has_lien", False),
                "has_government_sale": r.get("has_government_sale", False),
                "reasoning": r.get("reasoning"),
                "timeline": [
                    {
                        "date": e["date"],
                        "type": e["type"],
                        "description": e["description"],
                        "source_type": e["source_type"],
                    }
                    for e in timeline
                ],
                "evidence_count": len(evidence),
                "evidence": [
                    {
                        "id": e["id"],
                        "event_date": e["event_date"],
                        "source_type": e["source_type"],
                        "source_url": e.get("source_url"),
                        "document_title": e.get("document_title"),
                    }
                    for e in evidence
                ] if evidence else [],
            }
            export.append(entry)

        return export


def export(filepath: str | None = None) -> None:
    """Export to file or stdout."""
    data = build_export()
    if filepath:
        with open(filepath, "w") as f:
            json.dump(data, f, indent=2)
        print(f"Exported {len(data)} properties to {filepath}")
    else:
        print(json.dumps(data, indent=2))


if __name__ == "__main__":
    outfile = sys.argv[1] if len(sys.argv) > 1 else None
    export(outfile)
