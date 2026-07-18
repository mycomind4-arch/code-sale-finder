"""
Assessor parcel lookup scraper for Humboldt County.

Uses Playwright to search the MPTSWeb assessor system at:
    https://common1.mptsweb.com/mbap/humboldt/asr

Looks up a parcel by APN to get:
    - Property address
    - Current owner name
    - Assessed value (land + improvements)

Usage:
    from scrapers.assessor import lookup_parcel

    info = lookup_parcel("123-456-001")
    # → {"apn": "123-456-001", "address": "123 Main St, Eureka, CA 95501",
    #    "owner": "Jane Smith", "land_value": 50000, "improvement_value": 100000}
"""
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

ASSESSOR_URL = "https://common1.mptsweb.com/mbap/humboldt/asr"


def lookup_parcel(apn: str, headless: bool = True) -> dict | None:
    """
    Look up a single parcel by APN on the Humboldt County Assessor's website.

    Returns a dict with: apn, address, owner, land_value, improvement_value
    Returns None if the parcel is not found or the system is unavailable.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_page()
        try:
            page.goto(ASSESSOR_URL, timeout=30000)
            page.wait_for_load_state("networkidle", timeout=15000)

            # Check for maintenance/downtime message
            content = page.text_content("body")
            if content and "temporarily down" in content.lower():
                print("⚠️  Assessor system is temporarily down (likely fiscal year roll preparation).")
                return None

            # Navigate to search page (click SEARCH menu → Parcel Search)
            # The MPTSWeb interface has a search form; select "Search by APN"
            page.click("text=SEARCH")
            page.wait_for_timeout(1000)
            page.click("text=Parcel Search")
            page.wait_for_load_state("networkidle", timeout=10000)

            # Enter APN and search
            page.fill('input[name="apn"], input[name="parcel"], input[placeholder*="parcel"], input[type="text"]', apn)
            page.click('button:has-text("Search"), input[type="submit"]')
            page.wait_for_load_state("networkidle", timeout=10000)

            # Click on the first result
            result_link = page.query_selector("table tr td a, .results a, .data-row")
            if result_link:
                result_link.click()
                page.wait_for_load_state("networkidle", timeout=10000)

            # Extract property details from the detail page
            page_text = page.text_content("body")

            # Parse the detail page text for key fields
            # MPTSWeb detail pages typically show fields in a table format
            info = _parse_detail_page(page_text, apn)
            return info

        except PlaywrightTimeout:
            print(f"⚠️  Timeout looking up APN {apn}")
            return None
        except Exception as e:
            print(f"⚠️  Error looking up APN {apn}: {e}")
            return None
        finally:
            browser.close()


def lookup_parcels_batch(apns: list[str], headless: bool = True) -> list[dict]:
    """
    Look up multiple parcels. Reuses a single browser session for efficiency.
    Returns a list of dicts (same format as lookup_parcel), skipping failures.
    """
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        page = browser.new_page()
        try:
            page.goto(ASSESSOR_URL, timeout=30000)
            page.wait_for_load_state("networkidle", timeout=15000)

            # Check for downtime
            content = page.text_content("body")
            if content and "temporarily down" in content.lower():
                print("⚠️  Assessor system is temporarily down.")
                browser.close()
                return results

            for apn in apns:
                try:
                    # Navigate to search
                    page.goto(ASSESSOR_URL, timeout=30000)
                    page.wait_for_load_state("networkidle", timeout=15000)

                    # Enter APN and search
                    search_input = page.query_selector(
                        'input[name="apn"], input[name="parcel"], '
                        'input[placeholder*="parcel"], input[type="text"]'
                    )
                    if search_input:
                        search_input.fill(apn)

                    submit = page.query_selector(
                        'button:has-text("Search"), input[type="submit"]'
                    )
                    if submit:
                        submit.click()
                    page.wait_for_load_state("networkidle", timeout=10000)

                    # Click first result if available
                    result_link = page.query_selector(
                        "table tr td a, .results a, .data-row"
                    )
                    if result_link:
                        result_link.click()
                        page.wait_for_load_state("networkidle", timeout=10000)

                    page_text = page.text_content("body")
                    info = _parse_detail_page(page_text, apn)
                    if info:
                        results.append(info)
                        print(f"  ✓ {apn}: {info.get('address', 'address unknown')}")

                except Exception as e:
                    print(f"  ✗ {apn}: {e}")
                    continue

        finally:
            browser.close()
    return results


def _parse_detail_page(text: str | None, apn: str) -> dict | None:
    """
    Parse the MPTSWeb detail page text to extract property information.
    MPTSWeb pages display data in labeled table cells.
    """
    if not text:
        return None

    import re

    def extract_field(label: str, text: str) -> str | None:
        """Extract a field value following a label."""
        # Try patterns like "Label: value" or "Label ... value" in table cells
        patterns = [
            rf"{label}\s*[:\n]\s*(.+?)(?:\n|$)",
            rf"{label}\s+(.+?)(?:\n|$)",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return match.group(1).strip()
        return None

    address = extract_field("Situs Address", text) or extract_field("Property Address", text) or extract_field("Address", text)
    owner = extract_field("Owner", text) or extract_field("Assessee", text) or extract_field("Name", text)
    land_value = extract_field("Land Value", text)
    improvement_value = extract_field("Improvement Value", text)

    # Clean up values
    def parse_money(val):
        if not val:
            return None
        m = re.search(r"\$?([\d,]+)", val)
        return float(m.group(1).replace(",", "")) if m else None

    return {
        "apn": apn,
        "address": address,
        "owner": owner,
        "land_value": parse_money(land_value),
        "improvement_value": parse_money(improvement_value),
    }
