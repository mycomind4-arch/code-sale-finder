#!/usr/bin/env python3
"""
CodeSale Finder CLI — run scrapers, import data, classify, and report.

Usage:
    python run.py scrape tax        # Download + import all tax auction PDFs
    python run.py scrape tax 2025   # Single year
    python run.py classify          # Run classification on all properties
    python run.py stats              # Show database statistics
    python run.py export             # Export results to CSV
    python run.py full               # Scrape all → classify → stats
"""
import sys
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def cmd_scrape(args):
    """Run scrapers and import data."""
    if not args:
        print("Usage: python run.py scrape [tax|code|recorder] [year]")
        return

    source = args[0]

    if source == "tax":
        from database import init_db, get_connection
        from scrapers.tax_auction import AUCTION_URLS, parse_auction_pdf, download_auction_pdf
        from importers import import_tax_or_foreclosure

        db = init_db()

        if len(args) > 1:
            years = [args[1]]
        else:
            years = [y for y in AUCTION_URLS if y != "2026"]

        total = 0
        for year in years:
            try:
                pdf_path, url = download_auction_pdf(year, "data/auction_pdfs")
                _, sale_date, sale_type = AUCTION_URLS[year]
                records = parse_auction_pdf(pdf_path, sale_date, sale_type)

                count = 0
                with get_connection(db) as conn:
                    for r in records:
                        if not r.get("sold", True) or r["sale_amount"] is None:
                            continue
                        existing = conn.execute(
                            "SELECT id FROM transfers WHERE apn = ? AND transfer_type = 'tax_deed'",
                            (r["apn"],)
                        ).fetchone()
                        if existing:
                            continue
                        r["source_url"] = url
                        import_tax_or_foreclosure(conn, r)
                        count += 1
                    conn.commit()

                sold = len([r for r in records if r.get("sold", True)])
                nobids = len([r for r in records if not r.get("sold", True)])
                print(f"  {year}: {count} imported ({sold} sold, {nobids} NO BIDS, {len(records)} total)")
                total += count
            except Exception as e:
                print(f"  {year}: ERROR — {e}")

        print(f"\nTotal: {total} tax sale records imported")

    elif source == "code":
        from scrapers.code_enforcement import generate_csv_template, generate_pra_request
        generate_csv_template()
        generate_pra_request()
        print("\nCSV template and PRA request generated in data/")
        print("Fill in the CSV with your case data, then run:")
        print("  python -c \"from scrapers.code_enforcement import import_from_csv; import_from_csv('data/code_cases_template.csv')\"")

    elif source == "recorder":
        print("Recorder scraper requires Playwright. Install with: pip install playwright && playwright install chromium")
        print("Then run:")
        print("  from scrapers.recorder import search_deeds_by_name")
        print("  results = search_deeds_by_name('Smith', date_from='2020-01-01')")

    else:
        print(f"Unknown source: {source}. Use: tax, code, recorder")


def cmd_classify(args):
    """Run classification on all properties."""
    from database import init_db, get_connection
    from classifier import classify_all, CLASSIFICATION_LABELS
    from csv_safety import safe_csv_cell
    from collections import Counter

    db = init_db()
    with get_connection(db) as conn:
        results = classify_all(conn)

    counts = Counter(r["classification"] for r in results)
    print("Classification results:")
    for classification, count in sorted(counts.items()):
        label = CLASSIFICATION_LABELS.get(classification, classification)
        print(f"  {label}: {count}")

    print(f"\nTotal properties: {len(results)}")


def cmd_stats(args):
    """Show database statistics."""
    from database import init_db, get_connection

    db = init_db()
    with get_connection(db) as conn:
        props = conn.execute("SELECT COUNT(*) FROM properties").fetchone()[0]
        cases = conn.execute("SELECT COUNT(*) FROM code_cases").fetchone()[0]
        transfers = conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]
        liens = conn.execute("SELECT COUNT(*) FROM liens").fetchone()[0]
        notices = conn.execute("SELECT COUNT(*) FROM notices").fetchone()[0]

        tax_deeds = conn.execute("SELECT COUNT(*) FROM transfers WHERE transfer_type = 'tax_deed'").fetchone()[0]
        grant_deeds = conn.execute("SELECT COUNT(*) FROM transfers WHERE transfer_type = 'grant_deed'").fetchone()[0]

        print("CodeSale Finder Database Statistics")
        print("=" * 40)
        print(f"  Properties:      {props}")
        print(f"  Code cases:      {cases}")
        print(f"  Notices:         {notices}")
        print(f"  Liens:           {liens}")
        print(f"  Transfers:       {transfers}")
        print(f"    Tax deeds:     {tax_deeds}")
        print(f"    Grant deeds:   {grant_deeds}")

        linked = conn.execute("""
            SELECT COUNT(DISTINCT p.apn)
            FROM properties p
            JOIN code_cases cc ON p.apn = cc.apn
            JOIN transfers t ON p.apn = t.apn
        """).fetchone()[0]
        print(f"\n  Properties with both code case + transfer: {linked}")


def cmd_export(args):
    """Export results to CSV with computed classifications."""
    import csv
    from database import init_db, get_connection
    from classifier import classify_all, CLASSIFICATION_LABELS

    db = init_db()
    output = Path("data/codesale_export.csv")
    output.parent.mkdir(parents=True, exist_ok=True)

    with get_connection(db) as conn:
        # Get classifications (computed on-the-fly)
        classifications = {r["apn"]: r for r in classify_all(conn)}

        rows = conn.execute("""
            SELECT
                p.apn, p.address, p.city, p.current_owner,
                (SELECT GROUP_CONCAT(cc.case_number, '; ')
                 FROM code_cases cc WHERE cc.apn = p.apn) as case_numbers,
                (SELECT MIN(cc.opened_date)
                 FROM code_cases cc WHERE cc.apn = p.apn) as first_case_date,
                (SELECT MIN(t.recording_date)
                 FROM transfers t WHERE t.apn = p.apn) as first_transfer_date,
                (SELECT GROUP_CONCAT(t.transfer_type, '; ')
                 FROM transfers t WHERE t.apn = p.apn) as transfer_types
            FROM properties p
        """).fetchall()

    with open(output, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "APN", "Address", "City", "Owner",
            "Classification", "Confidence", "Evidence Summary",
            "Case Numbers", "First Case Date", "First Transfer Date", "Transfer Types"
        ])
        for row in rows:
            cls = classifications.get(row["apn"], {})
            classification = CLASSIFICATION_LABELS.get(cls.get("classification", ""), "")
            confidence = cls.get("confidence_score", "")
            evidence = cls.get("evidence_summary", "")
            writer.writerow([
                safe_csv_cell(value)
                for value in [
                    row["apn"], row["address"] or "", row["city"] or "", row["current_owner"] or "",
                    classification, confidence, evidence,
                    row["case_numbers"] or "", row["first_case_date"] or "",
                    row["first_transfer_date"] or "", row["transfer_types"] or ""
                ]
            ])

    print(f"Exported {len(rows)} records to {output}")


def cmd_full(args):
    """Run the full pipeline: scrape → classify → stats → export."""
    print("=== Step 1: Scrape tax auction data ===")
    cmd_scrape(["tax"])

    print("\n=== Step 2: Classify ===")
    cmd_classify([])

    print("\n=== Step 3: Statistics ===")
    cmd_stats([])

    print("\n=== Step 4: Export ===")
    cmd_export([])

    print("\n✓ Full pipeline complete. Run with: streamlit run app.py")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return

    command = sys.argv[1]
    args = sys.argv[2:]

    commands = {
        "scrape": cmd_scrape,
        "classify": cmd_classify,
        "stats": cmd_stats,
        "export": cmd_export,
        "full": cmd_full,
    }

    if command in commands:
        commands[command](args)
    else:
        print(f"Unknown command: {command}")
        print(__doc__)


if __name__ == "__main__":
    main()
