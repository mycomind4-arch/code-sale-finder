"""
Tax auction results scraper for Humboldt County.

The Tax Collector posts auction results as PDF files on the county website.
Each PDF contains a table: Parcel Number | Minimum Bid | Sale Price (or "NO BIDS")

Usage:
    from scrapers.tax_auction import download_and_parse_auction, AUCTION_URLS

    # Parse a specific year's results
    records = download_and_parse_auction("2025")

    # Import into the database
    from database import get_connection, init_db
    from importers import import_tax_or_foreclosure

    db = init_db()
    with get_connection(db) as conn:
        for record in records:
            if record["sale_amount"] is not None:
                import_tax_or_foreclosure(conn, record)
        conn.commit()
"""
import re
import pdfplumber
from pathlib import Path
from database import get_connection, DEFAULT_DB_PATH
from importers import import_tax_or_foreclosure

# Known auction result PDF URLs (humboldtgov.org DocumentCenter)
# Format: year → (url, sale_date, sale_type)
AUCTION_URLS = {
    "2026": ("https://humboldtgov.org/DocumentCenter/View/138179/Auction-List-", "2026-05-29", "tax_sale"),
    "2025": ("https://humboldtgov.org/DocumentCenter/View/141023/Auction-Results-2025", "2025-05-15", "tax_sale"),
    "2024": ("https://humboldtgov.org/DocumentCenter/View/131276/2024-Auction-Results", "2024-06-10", "tax_sale"),
    "2023": ("https://humboldtgov.org/DocumentCenter/View/125398/2023-Auction-Results", "2023-06-15", "tax_sale"),
    "2023_reoffer": ("https://humboldtgov.org/DocumentCenter/View/118609/2023-Auction-Results", "2023-08-15", "tax_sale"),
    "2022": ("https://humboldtgov.org/DocumentCenter/View/107603/Auction-Results-", "2022-05-20", "tax_sale"),
    "2021": ("https://humboldtgov.org/DocumentCenter/View/97698/Public-Auction-of-Defaulted-Properties", "2021-03-01", "tax_sale"),
}

# Regex to extract APN (xxx-xxx-xxx or xxx xxx xxx, with optional trailing -000)
_APN_RE = re.compile(r"(\d{3}[-\s]?\d{3}[-\s]?\d{3})")
_MONEY_RE = re.compile(r"\$([\d,]+\.?\d*)")
_NO_BIDS_RE = re.compile(r"\bNO\s+BIDS?\b", re.IGNORECASE)


def parse_auction_pdf(pdf_path: str | Path, sale_date: str, sale_type: str = "tax_sale") -> list[dict]:
    """
    Parse a tax auction results PDF.

    Returns a list of dicts:
        {apn, sale_date, sale_type, sale_amount, source_url, minimum_bid, sold}
    Records with "NO BIDS" have sale_amount=None and sold=False.
    """
    records = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if not text:
                continue
            for line in text.split("\n"):
                record = _parse_line(line, sale_date, sale_type)
                if record:
                    records.append(record)
    return records


def _parse_line(line: str, sale_date: str, sale_type: str) -> dict | None:
    """Parse a line of text into a tax sale record."""
    apn_match = _APN_RE.search(line)
    if not apn_match:
        return None

    # Normalize APN to 000-000-000 format
    parts = re.findall(r"\d{3}", apn_match.group(1))
    if len(parts) >= 3:
        apn = f"{parts[0]}-{parts[1]}-{parts[2]}"
    else:
        return None

    # Skip header lines that happen to have numbers
    if not _MONEY_RE.search(line) and not _NO_BIDS_RE.search(line):
        return None

    # Extract dollar amounts
    amounts = _MONEY_RE.findall(line)
    amounts_float = [float(a.replace(",", "")) for a in amounts]

    # Check for "NO BIDS"
    sold = not bool(_NO_BIDS_RE.search(line))
    minimum_bid = amounts_float[0] if amounts_float else None

    if sold and len(amounts_float) >= 2:
        sale_amount = amounts_float[-1]  # Last $ amount is winning bid
    elif sold and len(amounts_float) == 1:
        # Only one dollar amount and no "NO BIDS" — could be min bid = winning bid
        sale_amount = amounts_float[0]
    else:
        # "NO BIDS" — property was listed but didn't sell
        sale_amount = None

    return {
        "apn": apn,
        "sale_date": sale_date,
        "sale_type": sale_type,
        "sale_amount": sale_amount,
        "minimum_bid": minimum_bid,
        "sold": sold,
        "source_url": "",  # Set by caller
    }


def download_auction_pdf(year: str, output_dir: str | Path = "data") -> tuple[Path, str]:
    """Download an auction results PDF for a given year. Returns (pdf_path, source_url)."""
    import requests

    if year not in AUCTION_URLS:
        raise ValueError(f"No known auction URL for year {year}. Known: {list(AUCTION_URLS.keys())}")

    url, sale_date, _ = AUCTION_URLS[year]
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = output_dir / f"auction_results_{year}.pdf"

    response = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    pdf_path.write_bytes(response.content)
    return pdf_path, url


def download_and_parse_auction(year: str, output_dir: str | Path = "data") -> list[dict]:
    """Download and parse auction results for a given year. Returns parsed records with source_url set."""
    pdf_path, source_url = download_auction_pdf(year, output_dir)
    _, sale_date, sale_type = AUCTION_URLS[year]
    records = parse_auction_pdf(pdf_path, sale_date, sale_type)
    for r in records:
        r["source_url"] = source_url
    return records


def import_auction_results(year: str, db_path: Path = DEFAULT_DB_PATH) -> int:
    """
    Download, parse, and import auction results for a given year.
    Only imports SOLD properties (skips "NO BIDS").
    Returns the number of records imported.
    """
    records = download_and_parse_auction(year)
    count = 0
    with get_connection(db_path) as conn:
        for record in records:
            if record.get("sold", True) and record["sale_amount"] is not None:
                import_tax_or_foreclosure(conn, record)
                count += 1
        conn.commit()
    return count


def import_all_auctions(db_path: Path = DEFAULT_DB_PATH) -> dict[str, int]:
    """
    Download, parse, and import ALL available auction results.
    Returns a dict of {year: records_imported}.
    Skips "NO BIDS" records and deduplicates across reoffer auctions.
    """
    results = {}
    with get_connection(db_path) as conn:
        for year in AUCTION_URLS:
            try:
                records = download_and_parse_auction(year)
                count = 0
                for record in records:
                    if not record.get("sold", True) or record["sale_amount"] is None:
                        continue
                    # Check if this APN already has a tax_deed transfer (avoid dup from reoffers)
                    existing = conn.execute(
                        "SELECT id FROM transfers WHERE apn = ? AND transfer_type = 'tax_deed'",
                        (record["apn"],)
                    ).fetchone()
                    if existing:
                        continue
                    import_tax_or_foreclosure(conn, record)
                    count += 1
                conn.commit()
                results[year] = count
            except Exception as e:
                results[year] = f"ERROR: {e}"
    return results
