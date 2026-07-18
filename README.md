# CodeSale Finder

**Find every Humboldt County property that received a code-enforcement notice and later changed ownership — then rank the transfers by how strongly the records suggest government action caused or pressured the sale.**

## What it does

1. Collects code-enforcement cases containing an APN or address.
2. Collects later deeds, tax sales, and foreclosure records.
3. Matches records by APN, address, and owner (fuzzy matching).
4. Lists every ownership change occurring after the enforcement notice.
5. Shows the evidence and classifies the outcome.

## Classifications

| # | Classification | Criteria |
|---|---|---|
| 1 | **Confirmed government taking** | Code-enforcement notice → lien/judgment → foreclosure/government sale → resulting deed |
| 2 | **Tax sale after code enforcement** | Property sold by the Tax Collector after enforcement began |
| 3 | **Possible forced/pressured sale** | Private sale after substantial penalty/lien, threatened foreclosure, or lien payoff near closing |
| 4 | **Ownership change after notice — cause unknown** | Property changed ownership, but evidence doesn't establish why |

> The app says **"possible pressured sale"**, not "illegally taken," unless the supporting foreclosure, sale, lien, and court documents establish that conclusion. This keeps the product credible and defensible.

## Tech stack

- **Python** — collection and matching
- **SQLite** — storage (six tables)
- **Streamlit** — interface (four screens)
- **Playwright** — county assessor & recorder web scraping
- **pdfplumber** — tax auction results PDF parsing
- **OCRmyPDF** — OCR for scanned PDFs
- **RapidFuzz** — fuzzy name/address matching

No React, Supabase, n8n, agents, microservices, or PostgreSQL.

## Quickstart

```bash
# Install dependencies
pip install -r requirements.txt

# Install Playwright browsers
playwright install chromium

# Initialize the database
python -c "from database import init_db; init_db()"

# Generate a CSV template for manual code enforcement data entry
python -c "from scrapers.code_enforcement import generate_csv_template; generate_csv_template()"

# Import real tax auction data (2025 example)
python -c "from scrapers.tax_auction import import_auction_results; print(import_auction_results('2025'))"

# Run matching
python -c "from database import get_connection; from matcher import run_all_matching; c = run_all_matching(get_connection().__enter__()); print(c)"

# Launch the dashboard
streamlit run app.py
```

## Data sources

### A. Code-enforcement properties
No public online database — obtained via:
- Public Records Act (PRA) request to Code Enforcement (`codeenforcement@co.humboldt.ca.us`, 707-476-2429)
- Humboldt County Grand Jury code compliance report
- Manual entry from county documents
- **CSV template**: `python -c "from scrapers.code_enforcement import generate_csv_template; generate_csv_template()"`
- **PRA template**: `python -c "from scrapers.code_enforcement import generate_pra_request; generate_pra_request()"`

Fields: APN, address, owner, case number, first notice date, penalty/lien amount, lien recording number.

### B. Ownership transfers (deeds)
Tyler Technologies recorder portal at `https://humboldtcountyca-web.tylerhost.net/web/`
- Search by grantor/grantee name, date range, document type
- Requires Playwright (JavaScript-heavy app with disclaimer acceptance)
- **Scraper**: `scrapers/recorder.py`

Fields: APN, recording date, grantor, grantee, document type, instrument number.

### C. Tax sales and foreclosures
Tax Collector posts auction results as PDFs on `https://humboldtgov.org/295/Public-Auction-Information`
- Annual auctions via Govease.com
- Results PDFs contain: Parcel Number, Minimum Bid, Sale Price
- **Scraper**: `scrapers/tax_auction.py` — download and parse by year (2021-2026 available)

Fields: APN, sale date, sale type, buyer, related case/instrument number.

### D. Assessor parcel lookup
MPTSWeb system at `https://common1.mptsweb.com/mbap/humboldt/asr`
- Search by APN for address, owner, assessed values
- Requires Playwright
- **Note**: System goes down annually for fiscal year roll preparation (typically July)
- **Scraper**: `scrapers/assessor.py`

## Project structure

```
code-sale-finder/
├── app.py                  # Streamlit dashboard (4 screens)
├── database.py             # SQLite connection + query helpers
├── importers.py            # Import pipeline (CSV/JSON/dict → SQLite)
├── matcher.py              # Fuzzy matching by APN, address, name
├── classifier.py           # Four classification rules
├── schema.sql               # Six-table SQLite schema
├── requirements.txt
├── scrapers/
│   ├── __init__.py
│   ├── assessor.py         # MPTSWeb parcel lookup (Playwright)
│   ├── recorder.py         # Tyler Tech deed search (Playwright)
│   ├── tax_auction.py      # Tax auction PDF parser
│   └── code_enforcement.py # CSV template, PRA request, Grand Jury parser
└── data/                   # Downloaded records, SQLite DB, CSVs
```

## Database schema

```
properties      → one row per parcel (APN is the key)
code_cases      → code-enforcement case numbers and dates
notices         → enforcement notices, penalties, liens
liens           → recorded liens (amount, date, release)
transfers       → deeds, tax sales, foreclosures (grantor → grantee)
evidence        → source documents and URLs linked to events
```

## Interface

| Screen | Purpose |
|---|---|
| **Dashboard** | Summary stats: total cases, transfers, tax sales, confirmed takings, pressured sales |
| **Property List** | Searchable/filterable table by APN, address, owner, year, transfer type, classification |
| **Property Detail** | Event timeline, notice/lien amounts, previous/subsequent owner, source documents, missing evidence |
| **Export** | CSV property list, individual evidence report, full SQLite database backup |

## What the app does NOT do (first version)

- Public Guardian sales, planning permits, general parcel due diligence
- AI legal conclusions
- Public accusation website
- Countywide interactive map
- Automated records requests
- Multi-county support
- User accounts or payments

## License

MIT
