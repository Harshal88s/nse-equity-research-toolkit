"""Tests on a hand-built two-company dataset (no network): ``pytest -q``."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from equity_research import db, fetch  # noqa: E402


def _rows(ticker, year, **items):
    return [(ticker, year, k, v) for k, v in items.items()]


@pytest.fixture
def con():
    base = dict(ebitda=25, ebit=20, interest_expense=1, interest_income=2, tax=5, total_debt=10,
                cash_and_st_inv=30, total_assets=200, shares=10, capex=-5)
    rows = []
    # GOOD: steady growth, cash-backed profits
    for y, rev, pat, eq, rec, cfo in [(2022, 100, 12, 100, 20, 13), (2023, 110, 13, 110, 22, 14),
                                      (2024, 121, 14, 120, 24, 15)]:
        rows += _rows("GOOD.NS", y, revenue=rev, pat=pat, pbt=pat + 5, equity=eq, receivables=rec, cfo=cfo,
                      **base)
    # RISKY: receivables balloon, profits not converted to cash, heavy debt
    for y, rev, pat, eq, rec, cfo in [(2022, 100, 10, 50, 20, 4), (2023, 105, 11, 55, 30, 3),
                                      (2024, 110, 12, 60, 45, 2)]:
        rows += _rows("RISKY.NS", y, revenue=rev, pat=pat, pbt=pat + 5, equity=eq, receivables=rec, cfo=cfo,
                      **{**base, "total_debt": 90})
    financials = pd.DataFrame(rows, columns=["ticker", "fiscal_year", "item", "value"])
    companies = pd.DataFrame({"ticker": ["GOOD.NS", "RISKY.NS"], "name": ["Good", "Risky"],
                              "peer_group": "test"})
    prices = pd.DataFrame({"ticker": ["GOOD.NS", "RISKY.NS"], "price_date": "2024-06-28",
                           "close": [28.0, 12.0]})
    c = db.connect()
    db.load(c, companies, financials, prices)
    return c


def test_growth_and_average_capital_returns(con):
    r = db.query(con, "SELECT * FROM v_ratios WHERE ticker='GOOD.NS' AND fiscal_year=2024").iloc[0]
    assert r["revenue_growth"] == pytest.approx(0.10)
    assert r["roe"] == pytest.approx(14 / ((120 + 110) / 2))
    assert r["roce"] == pytest.approx(20 / ((120 + 10 + 110 + 10) / 2))
    assert r["receivable_days"] == pytest.approx(24 / 121 * 365)
    assert r["cfo_to_pat_3y"] == pytest.approx((13 + 14 + 15) / (12 + 13 + 14))


def test_first_year_has_no_growth_and_uses_closing_capital(con):
    r = db.query(con, "SELECT * FROM v_ratios WHERE ticker='GOOD.NS' AND fiscal_year=2022").iloc[0]
    assert pd.isna(r["revenue_growth"])
    assert r["roe"] == pytest.approx(12 / 100)
    assert pd.isna(r["cfo_to_pat_3y"])


def test_valuation(con):
    v = db.query(con, "SELECT * FROM v_valuation WHERE ticker='GOOD.NS'").iloc[0]
    assert v["market_cap"] == pytest.approx(280)
    assert v["pe"] == pytest.approx(20)
    assert v["ev_ebitda"] == pytest.approx((280 + 10 - 30) / 25)


def test_flags_separate_clean_and_risky_companies(con):
    f = db.query(con, "SELECT ticker, test, flagged FROM v_flags")
    raised = f[f["flagged"] == 1].groupby("ticker")["test"].apply(set).to_dict()
    assert "GOOD.NS" not in raised
    risky = raised["RISKY.NS"]
    assert "Cash conversion: 3-yr CFO / PAT below 0.8" in risky
    assert "Debt-to-equity above 1.0" in risky
    assert "Receivables grew 10+ pts faster than revenue (YoY)" in risky
    assert "Receivable days up 15+ days vs two years earlier" in risky


def test_normalise_picks_fallback_lines_and_converts_to_crore():
    cols = [pd.Timestamp("2024-03-31"), pd.Timestamp("2023-03-31")]
    income = pd.DataFrame({cols[0]: [1e9, None, 2e8], cols[1]: [9e8, 1.5e8, None]},
                          index=["Total Revenue", "Net Income Common Stockholders", "Net Income"])
    balance = pd.DataFrame({cols[0]: [5e9], cols[1]: [4e9]}, index=["Stockholders Equity"])
    cash = pd.DataFrame({cols[0]: [3e8], cols[1]: [2e8]}, index=["Operating Cash Flow"])
    out = fetch.normalise({"income": income, "balance": balance, "cash": cash}, "X.NS")
    get = lambda y, item: out.query("fiscal_year == @y and item == @item")["value"].item()  # noqa: E731
    assert get(2024, "revenue") == pytest.approx(100)
    assert get(2024, "pat") == pytest.approx(20)  # fell back to "Net Income"
    assert get(2023, "pat") == pytest.approx(15)
    assert get(2023, "equity") == pytest.approx(400)


def test_fx_conversion_uses_average_for_flows_and_year_end_for_balances():
    rows = pd.DataFrame([("X", 2024, "revenue", 10.0), ("X", 2024, "equity", 10.0), ("X", 2024, "shares", 5.0)],
                        columns=["ticker", "fiscal_year", "item", "value"])
    idx = pd.date_range("2023-04-01", "2024-03-31", freq="D")
    fx = pd.Series(80.0, index=idx)
    fx.loc["2024-03-31"] = 90.0
    out = fetch.to_inr(rows, fx).set_index("item")["value"]
    assert out["equity"] == pytest.approx(900)
    assert out["revenue"] == pytest.approx(10 * fx.mean())
    assert out["shares"] == pytest.approx(5)
