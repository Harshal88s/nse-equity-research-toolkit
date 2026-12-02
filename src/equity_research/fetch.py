"""Download annual statements and latest prices from Yahoo Finance and
normalise them into the long ``financials`` format (₹ crore)."""

from __future__ import annotations

import logging

import pandas as pd

CRORE = 1e7
log = logging.getLogger(__name__)

# Our item name -> (statement, candidate Yahoo line items in order of preference).
# The first candidate present with a value is used.
ITEM_MAP: dict[str, tuple[str, list[str]]] = {
    "revenue":          ("income",  ["Total Revenue", "Operating Revenue"]),
    "ebitda":           ("income",  ["EBITDA", "Normalized EBITDA"]),
    "ebit":             ("income",  ["EBIT", "Operating Income"]),
    "interest_expense": ("income",  ["Interest Expense", "Interest Expense Non Operating"]),
    "pbt":              ("income",  ["Pretax Income"]),
    "tax":              ("income",  ["Tax Provision"]),
    "pat":              ("income",  ["Net Income Common Stockholders", "Net Income"]),
    "equity":           ("balance", ["Stockholders Equity", "Common Stock Equity"]),
    "total_debt":       ("balance", ["Total Debt"]),
    "cash_and_st_inv":  ("balance", ["Cash Cash Equivalents And Short Term Investments",
                                     "Cash And Cash Equivalents"]),
    "receivables":      ("balance", ["Accounts Receivable", "Receivables"]),
    "total_assets":     ("balance", ["Total Assets"]),
    "shares":           ("balance", ["Ordinary Shares Number", "Share Issued"]),
    "cfo":              ("cash",    ["Operating Cash Flow"]),
    "capex":            ("cash",    ["Capital Expenditure"]),
}
# Treasury (non-operating interest) income. Yahoo has no reliable single
# "other income" line for Indian filers, so only this component is used.
ITEM_MAP["interest_income"] = ("income", ["Interest Income Non Operating", "Interest Income"])

# Balance-sheet items are converted at the fiscal-year-end FX rate; flows at
# the fiscal-year average. Share counts are not converted.
STOCK_ITEMS = {"equity", "total_debt", "cash_and_st_inv", "receivables", "total_assets"}
NO_FX_ITEMS = {"shares"}


def _pick(frame: pd.DataFrame, candidates: list[str], col) -> float | None:
    for name in candidates:
        if name in frame.index and pd.notna(frame.at[name, col]):
            return float(frame.at[name, col])
    return None


def normalise(statements: dict[str, pd.DataFrame], ticker: str) -> pd.DataFrame:
    """Turn Yahoo's wide statements (items x period-end dates) into long rows."""
    years = sorted({c.year for df in statements.values() for c in df.columns})
    rows = []
    for year in years:
        cols = {k: next((c for c in df.columns if c.year == year), None) for k, df in statements.items()}
        for item, (stmt, candidates) in ITEM_MAP.items():
            col = cols[stmt]
            value = None if col is None else _pick(statements[stmt], candidates, col)
            if value is not None:
                rows.append((ticker, year, item, value / CRORE))
    out = pd.DataFrame(rows, columns=["ticker", "fiscal_year", "item", "value"])
    # A year needs revenue to be useful; drop stray partial years.
    has_revenue = out.loc[out["item"] == "revenue", "fiscal_year"].unique()
    return out[out["fiscal_year"].isin(has_revenue)].reset_index(drop=True)


def to_inr(rows: pd.DataFrame, fx: pd.Series, fy_end_month: int = 3) -> pd.DataFrame:
    """Convert a company's long rows from a foreign currency to INR.

    ``fx`` is a daily INR-per-unit series. Flows use the average rate over the
    fiscal year (Apr-Mar by default); balance-sheet items use the last rate
    on or before the fiscal year end.
    """
    out = rows.copy()
    for year in out["fiscal_year"].unique():
        end = pd.Timestamp(year=int(year), month=fy_end_month, day=1) + pd.offsets.MonthEnd(0)
        start = end - pd.DateOffset(years=1) + pd.Timedelta(days=1)
        window = fx.loc[start:end]
        if window.empty:
            raise ValueError(f"No FX data for fiscal year {year}")
        avg_rate, end_rate = float(window.mean()), float(window.iloc[-1])
        mask = out["fiscal_year"] == year
        stock = mask & out["item"].isin(STOCK_ITEMS)
        flow = mask & ~out["item"].isin(STOCK_ITEMS | NO_FX_ITEMS)
        out.loc[stock, "value"] *= end_rate
        out.loc[flow, "value"] *= avg_rate
    return out


def fx_series(currency: str, start: str = "2018-01-01") -> pd.Series:
    """Daily INR per unit of ``currency`` from Yahoo Finance (e.g. USDINR=X)."""
    import yfinance as yf

    close = yf.download(f"{currency}INR=X", start=start, progress=False, auto_adjust=False)["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    close.index = pd.to_datetime(close.index).tz_localize(None)
    return close.dropna()


def fetch_company(ticker: str, currency: str = "INR") -> pd.DataFrame:
    """Download and normalise one company. ``currency`` is the currency Yahoo
    reports the statements in; non-INR figures are converted to INR."""
    import yfinance as yf

    tk = yf.Ticker(ticker)
    statements = {"income": tk.income_stmt, "balance": tk.balance_sheet, "cash": tk.cashflow}
    if any(df is None or df.empty for df in statements.values()):
        raise ValueError(f"{ticker}: statements not available")
    rows = normalise(statements, ticker)
    if currency != "INR":
        rows = to_inr(rows, fx_series(currency))
    return rows


def fetch_prices(tickers: list[str]) -> pd.DataFrame:
    import yfinance as yf

    close = yf.download(tickers, period="10d", auto_adjust=False, progress=False)["Close"]
    if isinstance(close, pd.Series):
        close = close.to_frame(tickers[0])
    last = close.ffill().iloc[-1]
    date = close.index[-1].date().isoformat()
    return pd.DataFrame({"ticker": last.index, "price_date": date, "close": last.values}).dropna()
