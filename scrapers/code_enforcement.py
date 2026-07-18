"""
Code enforcement data import for Humboldt County.

Humboldt County does not maintain a public online searchable database of
code enforcement cases. Case data must be obtained through:
  1. A public records request (PRA) to the Code Enforcement unit
  2. The Grand Jury report on code compliance (PDF)
  3. Web GIS parcel lookup (for APN → address resolution on flagged parcels)
  4. Manual entry from county documents

This module provides:
  - A CSV template generator for manual data entry
  - A PDF parser for Grand Jury report extraction
  - A import function that feeds into the standard importer pipeline

Usage:
    from scrapers.code_enforcement import generate_csv_template, import_from_csv

    # Generate a CSV template for manual data entry
    generate_csv_template("data/code_cases_template.csv")

    # After filling in the template, import it
    import_from_csv("data/code_cases_template.csv")
"""
import csv
from pathlib import Path
from database import get_connection, DEFAULT_DB_PATH
from importers import import_code_case, load_csv

# CSV template columns matching import_code_case expectations
CSV_COLUMNS = [
    "apn",
    "address",
    "city",
    "owner",
    "case_number",
    "case_status",
    "opened_date",
    "description",
    "notice_date",
    "notice_type",
    "penalty_amount",
    "lien_amount",
    "lien_recording_number",
    "lien_date",
    "source_url",
    "document_path",
]

# Humboldt County Code Enforcement contact
CODE_ENFORCEMENT_CONTACT = {
    "phone": "(707) 476-2429",
    "email": "codeenforcement@co.humboldt.ca.us",
    "address": "3015 H St, Eureka, CA 95501",
}

# Grand Jury report URL (code compliance investigation)
GRAND_JURY_REPORT_URL = "https://www.flyacv.com/DocumentCenter/View/6217"


def generate_csv_template(output_path: str | Path = "data/code_cases_template.csv"):
    """Generate a CSV template with headers and one example row for manual data entry."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    example_row = {
        "apn": "123-456-001",
        "address": "123 Main Street",
        "city": "Eureka",
        "owner": "Jane Smith",
        "case_number": "CE-2019-100",
        "case_status": "closed",
        "opened_date": "2019-03-15",
        "description": "Abatement required for substandard housing",
        "notice_date": "2019-04-12",
        "notice_type": "Notice to abate",
        "penalty_amount": "5000",
        "lien_amount": "8000",
        "lien_recording_number": "LIEN-2019-555",
        "lien_date": "2019-08-01",
        "source_url": "",
        "document_path": "",
    }

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerow(example_row)

    print(f"CSV template written to {output_path}")
    print(f"Fill in your code enforcement case data, then run:")
    print(f"    python -c \"from scrapers.code_enforcement import import_from_csv; "
          f"import_from_csv('{output_path}')\"")


def import_from_csv(csv_path: str | Path, db_path: Path = DEFAULT_DB_PATH) -> int:
    """Import code enforcement cases from a CSV file into the database."""
    count = load_csv(csv_path, "code_case", db_path)
    print(f"Imported {count} code enforcement cases from {csv_path}")
    return count


def parse_grand_jury_report(pdf_path: str | Path) -> list[dict]:
    """
    Parse the Humboldt County Grand Jury report on code compliance
    to extract referenced case numbers and APNs.

    The Grand Jury report is a narrative PDF that mentions specific
    code enforcement cases. This parser looks for APN patterns and
    case number patterns in the text.
    """
    import re
    import pdfplumber

    records = []
    apn_pattern = re.compile(r"(\d{3})[-\s](\d{3})[-\s](\d{3})")
    case_pattern = re.compile(r"(?:case|complaint|violation)\s*#?\s*([A-Z]{2,}-\d{4}-\d+)", re.IGNORECASE)

    with pdfplumber.open(str(pdf_path)) as pdf:
        full_text = "\n".join(page.extract_text() or "" for page in pdf.pages)

    # Find all APNs mentioned
    apns = set()
    for match in apn_pattern.finditer(full_text):
        apn = f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
        apns.add(apn)

    # Find all case numbers mentioned
    cases = set()
    for match in case_pattern.finditer(full_text):
        cases.add(match.group(1))

    # Create records for each APN found
    for apn in sorted(apns):
        records.append({
            "apn": apn,
            "address": None,
            "owner": None,
            "case_number": None,
            "description": "Referenced in Grand Jury code compliance report",
            "source_url": GRAND_JURY_REPORT_URL,
        })

    print(f"Found {len(apns)} APNs and {len(cases)} case numbers in Grand Jury report")
    return records


def import_from_grand_jury(pdf_path: str | Path, db_path: Path = DEFAULT_DB_PATH) -> int:
    """Parse and import code enforcement cases from the Grand Jury report PDF."""
    records = parse_grand_jury_report(pdf_path)
    count = 0
    with get_connection(db_path) as conn:
        for record in records:
            import_code_case(conn, record)
            count += 1
        conn.commit()
    print(f"Imported {count} records from Grand Jury report")
    return count


def generate_pra_request(output_path: str | Path = "data/pra_request.txt"):
    """
    Generate a Public Records Act request template for code enforcement data.
    """
    content = f"""Public Records Act Request
Humboldt County Code Enforcement
{CODE_ENFORCEMENT_CONTACT['email']}

To the Humboldt County Code Enforcement Unit:

Pursuant to the California Public Records Act (Government Code §§ 6253-6253.4),
I request copies of the following records:

1. All code enforcement case files for the period January 1, 2015 through
   December 31, 2024, including:
   - Case number
   - Assessor Parcel Number (APN)
   - Property address
   - Property owner of record
   - Date of first notice
   - Type of notice (abatement, civil penalty, etc.)
   - Penalty or lien amounts assessed
   - Lien recording numbers and dates
   - Case disposition (compliance, sale, foreclosure, etc.)

2. A list of all properties with recorded code enforcement liens,
   including lien amounts and recording dates.

3. A list of all code enforcement cases that resulted in or were followed
   by property ownership changes.

If any of these records are available in electronic format (CSV, Excel,
or PDF), I request that they be provided in that format.

If you have any questions about this request, please contact me.

Sincerely,
[Your Name]
[Your Contact Information]
"""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content)
    print(f"PRA request template written to {output_path}")
    print(f"Email it to: {CODE_ENFORCEMENT_CONTACT['email']}")
