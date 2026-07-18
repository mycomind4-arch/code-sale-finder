"""
Scrapers for Humboldt County public records.

Source systems:
  - Assessor:        MPTSWeb at common1.mptsweb.com (APN → address, owner, value)
  - Recorder:        Tyler Technologies at humboldtcountyca-web.tylerhost.net (deeds, grants)
  - Tax Collector:   humboldtgov.org DocumentCenter PDFs (auction results)
  - Code Enforcement: No public online DB — CSV import from records-request data

All scrapers return dicts matching the importer signatures in importers.py.
"""
