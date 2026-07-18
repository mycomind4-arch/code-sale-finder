-- CodeSale Finder — SQLite schema
-- Six tables: properties, code_cases, notices, liens, transfers, evidence

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS properties (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    apn           TEXT UNIQUE NOT NULL,
    address       TEXT,
    city          TEXT,
    state         TEXT DEFAULT 'CA',
    zip           TEXT,
    current_owner TEXT,
    latitude      REAL,
    longitude     REAL,
    created_date  TEXT DEFAULT (datetime('now')),
    updated_date  TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS code_cases (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    property_id   INTEGER REFERENCES properties(id) ON DELETE CASCADE,
    apn           TEXT,
    case_number   TEXT,
    case_status   TEXT,
    opened_date   TEXT,
    description   TEXT,
    created_date  TEXT DEFAULT (datetime('now')),
    updated_date  TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS notices (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    property_id          INTEGER REFERENCES properties(id) ON DELETE CASCADE,
    code_case_id         INTEGER REFERENCES code_cases(id) ON DELETE SET NULL,
    notice_date          TEXT,
    notice_type          TEXT,
    penalty_amount       REAL,
    lien_amount          REAL,
    lien_recording_number TEXT,
    lien_date            TEXT,
    status               TEXT DEFAULT 'active',
    created_date         TEXT DEFAULT (datetime('now')),
    updated_date         TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS liens (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    property_id      INTEGER REFERENCES properties(id) ON DELETE CASCADE,
    lien_date        TEXT,
    lien_type        TEXT,
    amount           REAL,
    recording_number TEXT,
    released         INTEGER DEFAULT 0,
    release_date     TEXT,
    created_date     TEXT DEFAULT (datetime('now')),
    updated_date     TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS transfers (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    property_id         INTEGER REFERENCES properties(id) ON DELETE CASCADE,
    apn                 TEXT,
    recording_date      TEXT,
    grantor             TEXT,
    grantee             TEXT,
    document_type       TEXT,
    instrument_number   TEXT,
    transfer_type      TEXT,   -- grant_deed, tax_deed, foreclosure_deed, quitclaim_deed, etc.
    sale_amount         REAL,
    related_case_number TEXT,
    created_date        TEXT DEFAULT (datetime('now')),
    updated_date        TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS evidence (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    property_id   INTEGER REFERENCES properties(id) ON DELETE CASCADE,
    code_case_id  INTEGER REFERENCES code_cases(id) ON DELETE SET NULL,
    transfer_id   INTEGER REFERENCES transfers(id) ON DELETE SET NULL,
    notice_id     INTEGER REFERENCES notices(id) ON DELETE SET NULL,
    lien_id       INTEGER REFERENCES liens(id) ON DELETE SET NULL,
    source_type   TEXT,       -- code_case, notice, lien, transfer, tax_sale, foreclosure
    source_url    TEXT,
    document_url  TEXT,
    document_path TEXT,
    description   TEXT,
    event_date    TEXT,
    ocr_text      TEXT,
    created_date  TEXT DEFAULT (datetime('now')),
    updated_date  TEXT DEFAULT (datetime('now'))
);

-- Indexes for the main query: transfers after first notice
CREATE INDEX IF NOT EXISTS idx_notices_property_date ON notices(property_id, notice_date);
CREATE INDEX IF NOT EXISTS idx_transfers_property_date ON transfers(property_id, recording_date);
CREATE INDEX IF NOT EXISTS idx_liens_property_date ON liens(property_id, lien_date);
CREATE INDEX IF NOT EXISTS idx_evidence_property ON evidence(property_id);
CREATE INDEX IF NOT EXISTS idx_code_cases_property ON code_cases(property_id);
CREATE INDEX IF NOT EXISTS idx_code_cases_apn ON code_cases(apn);
CREATE INDEX IF NOT EXISTS idx_transfers_apn ON transfers(apn);
