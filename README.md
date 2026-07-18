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
- **Crawl4AI / Playwright** — county webpage scraping
- **OCRmyPDF** — OCR for scanned PDFs
- **RapidFuzz** — fuzzy name/address matching

No React, Supabase, n8n, agents, microservices, or PostgreSQL.

## Quickstart

```bash
# Install dependencies
pip install -r requirements.txt

# (Optional) install Playwright browsers
playwright install chromium

# Initialize the database
python -c "from database import init_db; init_db()"

# Import data from CSV
python -c "from importers import load_csv; print(load_csv('data/code_cases.csv', 'code_case'))"
python -c "from importers import load_csv; print(load_csv('data/transfers.csv', 'transfer'))"
python -c "from importers import load_csv; print(load_csv('data/tax_sales.csv', 'tax_or_foreclosure'))"

# Run matching
python -c "from database import get_connection; from matcher import run_all_matching; print(run_all_matching(get_connection().__enter__()))"

# Launch the dashboard
streamlit run app.py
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

## Data sources (first version)

### A. Code-enforcement properties
APN, address, owner, case number, first notice date, penalty/lien amount, lien recording number.

### B. Ownership transfers
APN, recording date, grantor, grantee, document type, instrument number.

### C. Tax sales and foreclosure events
APN, sale date, sale type, buyer, related case/instrument number.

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
