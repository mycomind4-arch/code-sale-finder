"""
Recorder deeds scraper for Humboldt County.

Uses Playwright to search the Tyler Technologies recorder portal at:
    https://humboldtcountyca-web.tylerhost.net/web/

Searches by grantor/grantee name, date range, or document type to find:
    - Recording date
    - Document type (grant deed, quitclaim, etc.)
    - Grantor and grantee names
    - Instrument number

Usage:
    from scrapers.recorder import search_deeds_by_name, search_deeds_by_apn

    # Search for all deeds involving a specific person
    records = search_deeds_by_name("Jane Smith", date_from="2018-01-01")

    # Search for deeds on a specific APN (requires address-based search)
    records = search_deeds_by_apn("123 Main St", date_from="2018-01-01")

    # Import into the database
    from database import get_connection, init_db
    from importers import import_transfer

    db = init_db()
    with get_connection(db) as conn:
        for record in records:
            import_transfer(conn, record)
        conn.commit()
"""
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from datetime import datetime

RECORDER_URL = "https://humboldtcountyca-web.tylerhost.net/web/"

# Document type codes in Tyler systems
DOC_TYPES = {
    "grant_deed": "GD",
    "deed_of_trust": "DT",
    "trustees_deed": "TD",
    "quitclaim_deed": "QD",
    "warranty_deed": "WD",
    "tax_deed": "TX",
    "foreclosure_deed": "FC",
    "lien": "LN",
}


def _accept_disclaimer(page):
    """Click the 'I Accept' button on the Tyler Technologies disclaimer page."""
    try:
        page.wait_for_selector("text=I Accept", timeout=10000)
        # The accept button may be a link, button, or span
        accept = page.query_selector("text=I Accept")
        if accept:
            accept.click()
        page.wait_for_load_state("networkidle", timeout=10000)
    except PlaywrightTimeout:
        # Might already be past the disclaimer
        pass


def _navigate_to_search(page):
    """Navigate to the official records search page."""
    try:
        # Tyler portals typically have a "Search" or "Official Records" link
        page.click("text=Search", timeout=5000)
        page.wait_for_load_state("networkidle", timeout=10000)
    except PlaywrightTimeout:
        try:
            page.click("text=Official Records", timeout=5000)
            page.wait_for_load_state("networkidle", timeout=10000)
        except PlaywrightTimeout:
            pass  # May already be on the search page


def search_deeds_by_name(
    name: str,
    date_from: str = "2018-01-01",
    date_to: str = None,
    doc_type: str = None,
    headless: bool = True,
) -> list[dict]:
    """
    Search the recorder's database by grantor or grantee name.

    Args:
        name: Person or entity name to search
        date_from: Start date (YYYY-MM-DD)
        date_to: End date (YYYY-MM-DD), defaults to today
        doc_type: Optional document type filter (see DOC_TYPES)

    Returns list of dicts:
        {recording_date, grantor, grantee, document_type, instrument_number, source_url}
    """
    if date_to is None:
        date_to = datetime.now().strftime("%Y-%m-%d")

    records = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_page()
        try:
            page.goto(RECORDER_URL, timeout=30000)
            page.wait_for_load_state("networkidle", timeout=15000)

            _accept_disclaimer(page)
            _navigate_to_search(page)

            # Fill in search form
            # Tyler portals have a name search field and date range fields
            name_input = page.query_selector(
                'input[name*="name"], input[name*="grantor"], '
                'input[name*="party"], input[placeholder*="name"]'
            )
            if name_input:
                name_input.fill(name)

            # Set date range
            from_input = page.query_selector(
                'input[name*="from"], input[name*="startDate"], '
                'input[placeholder*="from"]'
            )
            if from_input:
                from_input.fill(date_from)

            to_input = page.query_selector(
                'input[name*="to"], input[name*="endDate"], '
                'input[placeholder*="to"]'
            )
            if to_input:
                to_input.fill(date_to)

            # Select document type if specified
            if doc_type and doc_type in DOC_TYPES:
                doc_select = page.query_selector(
                    'select[name*="document"], select[name*="type"]'
                )
                if doc_select:
                    doc_select.select_option(value=DOC_TYPES[doc_type])

            # Submit search
            search_btn = page.query_selector(
                'button:has-text("Search"), input[type="submit"], '
                'button:has-text("Search")'
            )
            if search_btn:
                search_btn.click()
            page.wait_for_load_state("networkidle", timeout=15000)

            # Parse results table
            records = _parse_results_table(page)

        except PlaywrightTimeout:
            print(f"⚠️  Timeout searching for '{name}'")
        except Exception as e:
            print(f"⚠️  Error searching for '{name}': {e}")
        finally:
            browser.close()

    return records


def search_deeds_by_apn(
    address: str,
    date_from: str = "2018-01-01",
    date_to: str = None,
    headless: bool = True,
) -> list[dict]:
    """
    Search the recorder's database by property address.
    The Tyler portal doesn't support APN search directly, so we use the address.

    Args:
        address: Property address to search
        date_from: Start date (YYYY-MM-DD)
        date_to: End date (YYYY-MM-DD), defaults to today

    Returns list of dicts (same format as search_deeds_by_name).
    """
    # Tyler recorder portals don't have an address search per se,
    # but we can search by grantor/grantee name (the owner) and then
    # filter results. This is a placeholder for the address-based approach.
    # In practice, you'd look up the owner from the assessor, then search by name.
    raise NotImplementedError(
        "Tyler portal doesn't support address search directly. "
        "Use search_deeds_by_name with the owner's name from the assessor lookup."
    )


def _parse_results_table(page) -> list[dict]:
    """Parse the Tyler Technologies results table into deed records."""
    records = []

    # Tyler results are typically in a table with columns like:
    # Document # | Date | Type | Grantor | Grantee
    rows = page.query_selector_all("table tr, .results-grid .row, .data-row")
    for row in rows:
        cells = row.query_selector_all("td, .cell")
        if len(cells) < 4:
            continue

        cell_texts = [c.text_content().strip() for c in cells]

        # Try to identify columns by content patterns
        record = {}
        for i, text in enumerate(cell_texts):
            # Instrument number (numeric or alphanumeric code)
            if re.match(r"^\d{6,}$|^[A-Z]{2}-\d+$", text):
                record["instrument_number"] = text
            # Date (MM/DD/YYYY or YYYY-MM-DD)
            elif re.match(r"\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2}", text):
                record["recording_date"] = text
            # Document type
            elif text.upper() in [dt.upper() for dt in [
                "GRANT DEED", "QUITCLAIM DEED", "WARRANTY DEED",
                "DEED OF TRUST", "TRUSTEE'S DEED", "TAX DEED",
                "FORECLOSURE DEED", "LIEN"
            ]]:
                record["document_type"] = text
                record["transfer_type"] = text.lower().replace(" ", "_").replace("'", "")
            # Names (heuristic: if we haven't assigned grantor yet, first name = grantor)
            elif not record.get("grantor"):
                record["grantor"] = text
            elif not record.get("grantee"):
                record["grantee"] = text

        if record.get("recording_date") and (record.get("grantor") or record.get("grantee")):
            record["source_url"] = RECORDER_URL
            records.append(record)

    return records


import re
