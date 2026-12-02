-- Storage schema. Monetary values are in ₹ crore; shares in crore shares.

CREATE TABLE IF NOT EXISTS companies (
    ticker      TEXT PRIMARY KEY,          -- Yahoo Finance symbol, e.g. TCS.NS
    name        TEXT NOT NULL,
    peer_group  TEXT NOT NULL
);

-- Long format: one row per company, fiscal year and line item.
CREATE TABLE IF NOT EXISTS financials (
    ticker       TEXT    NOT NULL REFERENCES companies(ticker),
    fiscal_year  INTEGER NOT NULL,         -- year in which the fiscal year ends (FY26 = Apr 2025 - Mar 2026)
    item         TEXT    NOT NULL,
    value        REAL,
    PRIMARY KEY (ticker, fiscal_year, item)
);

CREATE TABLE IF NOT EXISTS prices (
    ticker      TEXT PRIMARY KEY REFERENCES companies(ticker),
    price_date  TEXT NOT NULL,
    close       REAL NOT NULL               -- ₹ per share
);
