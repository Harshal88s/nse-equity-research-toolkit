# NSE Equity Research Toolkit

A Python and SQL pipeline for fundamental research on Indian listed companies. It downloads five years of annual statements, stores them in SQLite, computes profitability, cash-flow-quality, balance-sheet and valuation ratios in SQL, runs a rule-based forensic screen, and writes a peer-comparison report.

The included report covers ten Indian IT services companies, from TCS (₹9.5 lakh crore market cap) to Intense Technologies (₹127 crore).

![ROCE vs P/E](reports/roce_vs_pe.png)

## Problem and motivation

Comparing companies on Screener or in spreadsheets is manual and hard to repeat: every new quarter means copying numbers again, and ratio definitions drift between sheets. This project makes the process a single command with the definitions written once, in SQL, where they can be read and tested.

## Objectives

1. Normalise raw statements into one schema regardless of how the data source names line items.
2. Compute every ratio in SQL views, using window functions for growth, averages and multi-year sums.
3. Flag accounting patterns that deserve a closer look in the annual report (cash conversion, receivables build-up, leverage, unusual tax rates).
4. Produce a readable peer report and keep the database open for ad-hoc SQL.

## Tools

Python 3.10+, pandas, SQLite (window functions, CTEs, views), Matplotlib, yfinance, pytest.

## Workflow

```mermaid
flowchart LR
    W[data/watchlist.csv] --> F[fetch.py<br/>Yahoo Finance statements + prices]
    F -->|map line items, ₹ crore, FX to INR| C[data/financials.csv<br/>data/prices.csv]
    C --> DB[(SQLite<br/>companies, financials, prices)]
    DB --> V1[v_wide: pivot]
    V1 --> V2[v_ratios: growth, margins,<br/>ROE, ROCE, CFO/PAT, debtor days]
    V1 --> V3[v_valuation: P/E, P/B,<br/>EV/EBITDA, FCF yield]
    V2 --> V4[v_flags: forensic tests]
    V2 & V3 & V4 --> R[reports/peer_report.md + chart]
```

## Methodology

**Data.** Annual income statement, balance sheet and cash flow (typically FY22 to FY26) from Yahoo Finance, which reflects company filings. Line items are mapped with fallbacks (`src/equity_research/fetch.py`) and stored in ₹ crore. Companies whose statements Yahoo reports in another currency are converted to INR: flows at the fiscal-year average rate, balance-sheet items at the year-end rate. Infosys is the only such case in the default list. CSV snapshots in `data/` make the report reproducible without a network connection.

**Ratio definitions** (`sql/views.sql`)

| Ratio | Definition |
|---|---|
| ROE | PAT / average shareholders' equity (opening and closing) |
| ROCE | EBIT / average (equity + total debt) |
| EBITDA, PAT margin | EBITDA or PAT / revenue |
| CFO / PAT | Operating cash flow / PAT; 3-year version uses 3-year sums |
| Free cash flow | CFO minus capital expenditure |
| Debtor days | Closing trade receivables / revenue x 365 |
| Net debt | Total debt minus cash and short-term investments |
| Treasury income / PBT | Non-operating interest income / profit before tax |
| P/E, P/B, EV/EBITDA | Latest close x shares, against the latest fiscal year's PAT, equity or EBITDA |

Ratios that are meaningless on losses (P/E, PAT growth, CFO/PAT) are left blank when the denominator is zero or negative.

**Forensic screen** (`v_flags`), applied to each company's latest fiscal year:

| Test | Threshold | Why it matters |
|---|---|---|
| 3-year CFO / PAT | below 0.8 | Profits not turning into cash |
| 3-year free cash flow | negative while 3-year PAT is positive | Growth consuming more cash than it earns |
| Receivables growth minus revenue growth | above 10 points | Possible aggressive revenue recognition or weaker collections |
| Change in debtor days over two years | above 15 days | Same, measured as a trend |
| Treasury income / PBT | above 20% | Earnings reliant on cash pile, not operations |
| Debt / equity | above 1.0 | Leverage |
| Interest coverage (EBIT / interest) | below 3x, or an operating loss | Ability to service debt |
| Effective tax rate | below 15% | Unusual tax credits or one-offs worth reading about |

A flag is a reason to read the notes to accounts, not a conclusion.

## Project structure

```
.
├── run.py                       # fetch | report | sql
├── sql/
│   ├── schema.sql               # tables
│   └── views.sql                # all ratios, valuation and forensic tests
├── src/equity_research/
│   ├── fetch.py                 # download, map line items, FX conversion
│   ├── db.py                    # build SQLite database from CSV
│   └── report.py                # markdown report and chart
├── data/                        # watchlist and CSV snapshots used for the report
├── reports/peer_report.md       # generated report
└── tests/test_research.py       # SQL and mapping tests on synthetic data
```

## Installation

```bash
git clone -b nse-equity-research-toolkit https://github.com/Harshal88s/Portfolio-Optimizer.git nse-equity-research-toolkit
cd nse-equity-research-toolkit
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Usage

```bash
python run.py report             # rebuild the report from the CSV snapshots in data/
python run.py fetch              # download fresh statements and prices for data/watchlist.csv
python run.py sql "SELECT ticker, fiscal_year, roce, cfo_to_pat FROM v_ratios ORDER BY roce DESC LIMIT 5"
pytest -q                        # 6 tests, no network needed
```

To study another sector, edit `data/watchlist.csv` (columns `ticker, name, peer_group, currency`; `currency` is the currency Yahoo reports the statements in, normally `INR`) and run `fetch` then `report`. The database is written to `reports/research.sqlite` for use in any SQLite client.

## Results: Indian IT services, FY26 (prices as of 1 Dec 2026)

From [`reports/peer_report.md`](reports/peer_report.md):

| Company | Rev. growth | EBITDA margin | ROCE | CFO / PAT | P/E | EV/EBITDA |
|---|---|---|---|---|---|---|
| Tata Consultancy Services | 4.6% | 27.1% | 59.9% | 1.1x | 19.3x | 12.7x |
| Infosys | 9.3% | 25.3% | 39.1% | 1.2x | 16.3x | 10.0x |
| Persistent Systems | 23.5% | 19.6% | 33.2% | 0.9x | 52.7x | 33.5x |
| Coforge | 35.8% | 16.9% | 23.6% | 1.2x | 44.9x | 25.1x |
| Wipro | 4.0% | 22.7% | 17.2% | 1.1x | 15.5x | 8.1x |
| **Peer median (10 companies)** | 9.9% | 20.1% | 24.2% | 1.2x | 22.6x | 12.7x |

**Observations**

- **The market pays for growth, not returns on capital.** Persistent and Coforge, the two fastest growers, trade at 53x and 45x earnings; TCS has the highest ROCE in the group (60%) at 19x.
- **Cash conversion is strong across the sector.** The peer median CFO/PAT is 1.2x, and the lowest three-year figure is Persistent's 0.97x, so no company tripped the 0.8x cash-conversion test.
- **Coforge raises the most flags (three):** receivables grew 18 points faster than revenue, debtor days rose from 73 to 88 over two years, and the FY26 effective tax rate was 13.4%. Its revenue grew 36% in FY26 alongside an acquisition, which can explain part of the receivables build-up; the annual report is the place to check.
- **Receivables outpaced revenue at TCS, Wipro and KPIT as well**, by 10-12 points in FY26: a sector-wide pattern worth watching rather than a company-specific alarm.
- **Intense Technologies** (microcap) reported an operating loss in FY26 on a 16% revenue decline.

## Data checks

Figures were cross-checked against a second source (StockScans, which uses reported financials) for six companies:

| Company, FY26 | This project | StockScans | Note |
|---|---|---|---|
| TCS revenue / CFO (₹ cr) | 267,021 / 52,094 | 267,021 / 52,094 | Match |
| HCL Technologies revenue (₹ cr) | 130,144 | 130,144 | Match |
| Persistent revenue / PAT (₹ cr) | 14,748 / 1,865 | 14,748 / 1,865 | Match |
| Infosys revenue (₹ cr) | 178,067 | 178,650 | 0.3% gap from converting USD statements at average FX |
| TCS PAT (₹ cr) | 49,210 | 49,454 | Here: attributable to shareholders; StockScans includes minority interest |
| Intense Technologies EBITDA (₹ cr) | negative (-12% margin) | +12 (9.7% margin) | **Source conflict.** Yahoo appears to include a one-off item; verify microcap figures against the annual report |

ROCE also differs by definition: this project uses average capital employed, so TCS shows 59.9% here and 56.3% on StockScans.

## Limitations

- Yahoo Finance data is free but not audited for this purpose; line-item mapping can fail for some companies (LTIMindtree returned no statements and was dropped). Microcap data is the least reliable.
- Only about four to five years of annual data are available, so 3-year tests have few observations.
- Debtor days use closing receivables; quarterly data and contingent liabilities, related-party transactions and auditor remarks (key forensic inputs) are not covered.
- Banks and NBFCs need different ratios (NIM, GNPA, capital adequacy) and are not supported.
- Prices are a single snapshot, so valuation multiples are point-in-time.

## Possible extensions

- Load Screener.in exports or XBRL filings from NSE as an alternative data source.
- Add Beneish M-score and Altman Z-score once the required line items are available.
- Quarterly results and trailing-twelve-month valuation.
- Sector modules for banks and NBFCs.

Not investment advice.
