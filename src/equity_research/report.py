"""Markdown peer-comparison report and chart built from the SQL views."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from .db import query  # noqa: E402

LATEST = """
SELECT c.name AS company, r.*
FROM v_ratios r JOIN companies c USING (ticker)
WHERE (r.ticker, r.fiscal_year) IN (SELECT ticker, MAX(fiscal_year) FROM v_ratios GROUP BY ticker)
ORDER BY r.revenue DESC
"""
VALUATION = """
SELECT c.name AS company, v.* FROM v_valuation v JOIN companies c USING (ticker)
ORDER BY v.market_cap DESC
"""
FLAGS = "SELECT c.name AS company, f.* FROM v_flags f JOIN companies c USING (ticker)"
HISTORY = """
SELECT c.name AS company, r.* FROM v_ratios r JOIN companies c USING (ticker)
ORDER BY c.name, r.fiscal_year
"""


def _fmt(v, kind: str) -> str:
    if v is None or pd.isna(v):
        return "–"
    if kind == "pct":
        return f"{v * 100:.1f}%"
    if kind == "cr":
        return f"{v:,.0f}"
    if kind == "x":
        return f"{v:.1f}x"
    if kind == "days":
        return f"{v:.0f}"
    return f"{v:.2f}"


def _table(df: pd.DataFrame, columns: dict[str, tuple[str, str]], index: str = "company") -> str:
    out = pd.DataFrame({label: df[col].map(lambda v, k=kind: _fmt(v, k))
                        for label, (col, kind) in columns.items()})
    out.index = df[index]
    out.index.name = None
    return out.to_markdown()


def _median_row(df: pd.DataFrame, columns: dict[str, tuple[str, str]]) -> pd.DataFrame:
    med = {col: df[col].median() for _, (col, _) in columns.items()}
    med["company"] = "**Peer median**"
    return pd.concat([df, pd.DataFrame([med])], ignore_index=True)


def roce_vs_pe_chart(latest: pd.DataFrame, valuation: pd.DataFrame, path: Path) -> None:
    df = latest.merge(valuation[["ticker", "pe", "market_cap"]], on="ticker").dropna(subset=["roce", "pe"])
    fig, ax = plt.subplots(figsize=(9, 6))
    size = 2000 * df["market_cap"] / df["market_cap"].max() + 40
    ax.scatter(df["roce"] * 100, df["pe"], s=size, alpha=0.55, color="#1E3A8A", edgecolor="white")
    for _, row in df.iterrows():
        ax.annotate(row["company"], (row["roce"] * 100, row["pe"]), xytext=(6, 4),
                    textcoords="offset points", fontsize=8)
    ax.set_xlabel("ROCE, latest fiscal year (%)")
    ax.set_ylabel("P/E on latest fiscal-year earnings (x)")
    ax.set_title("Return on capital vs valuation (bubble size = market cap)")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def build(con: sqlite3.Connection, out_dir: Path, title: str) -> str:
    out_dir.mkdir(parents=True, exist_ok=True)
    latest = query(con, LATEST)
    valuation = query(con, VALUATION)
    flags = query(con, FLAGS)
    history = query(con, HISTORY)

    fy = sorted(latest["fiscal_year"].unique())
    fy_label = ", ".join(f"FY{y % 100:02d}" for y in fy)
    price_date = valuation["price_date"].max() if not valuation.empty else "n/a"

    profit_cols = {
        "Revenue (₹ cr)": ("revenue", "cr"), "Rev. growth": ("revenue_growth", "pct"),
        "PAT growth": ("pat_growth", "pct"), "EBITDA margin": ("ebitda_margin", "pct"),
        "PAT margin": ("pat_margin", "pct"), "ROE": ("roe", "pct"), "ROCE": ("roce", "pct"),
    }
    quality_cols = {
        "CFO / PAT": ("cfo_to_pat", "x"), "CFO / PAT (3 yr)": ("cfo_to_pat_3y", "x"),
        "FCF (₹ cr)": ("fcf", "cr"), "Capex / revenue": ("capex_to_revenue", "pct"),
        "Debtor days": ("receivable_days", "days"), "Debt / equity": ("debt_to_equity", "num"),
        "Net debt (₹ cr)": ("net_debt", "cr"), "Treasury inc. / PBT": ("interest_income_share_of_pbt", "pct"),
        "Tax rate": ("effective_tax_rate", "pct"),
    }
    val_cols = {
        "Price (₹)": ("price", "num"), "Mcap (₹ cr)": ("market_cap", "cr"), "P/E": ("pe", "x"),
        "P/B": ("pb", "x"), "EV/EBITDA": ("ev_ebitda", "x"), "FCF yield": ("fcf_yield", "pct"),
    }

    flag_matrix = flags.pivot_table(index="company", columns="test", values="flagged", aggfunc="max")
    flag_matrix = flag_matrix.map(lambda v: "–" if pd.isna(v) else ("**FLAG**" if v else "ok"))
    flag_matrix.columns.name = None
    flag_matrix.index.name = None
    flagged = flags[flags["flagged"] == 1]

    roce_vs_pe_chart(latest, valuation, out_dir / "roce_vs_pe.png")

    lines = [
        f"# {title}",
        "",
        f"Latest fiscal year per company: {fy_label}. Prices as of {price_date}. "
        "All amounts in ₹ crore unless stated. Source: company filings as reported by Yahoo Finance; "
        "see the README for definitions.",
        "",
        "![ROCE vs P/E](roce_vs_pe.png)",
        "",
        "## 1. Growth and profitability (latest fiscal year)",
        "",
        _table(_median_row(latest, profit_cols), profit_cols),
        "",
        "## 2. Earnings quality and balance sheet (latest fiscal year)",
        "",
        _table(_median_row(latest, quality_cols), quality_cols),
        "",
        "## 3. Valuation",
        "",
        _table(_median_row(valuation, val_cols), val_cols),
        "",
        "## 4. Forensic screen",
        "",
        "Each test is a prompt for further reading of the annual report, not a verdict.",
        "",
        flag_matrix.to_markdown(),
        "",
    ]
    if flagged.empty:
        lines += ["No company breached a threshold.", ""]
    else:
        lines += ["**Flags raised:**", ""]
        for _, f in flagged.iterrows():
            value = "n/a" if pd.isna(f["value"]) else f"{f['value']:.2f}"
            lines.append(f"- {f['company']}: {f['test']} (value {value}, threshold {f['threshold']:g})")
        lines.append("")

    lines += ["## 5. Five-year history", ""]
    hist_cols = {
        "Revenue (₹ cr)": ("revenue", "cr"), "Rev. growth": ("revenue_growth", "pct"),
        "PAT (₹ cr)": ("pat", "cr"), "EBITDA margin": ("ebitda_margin", "pct"),
        "ROCE": ("roce", "pct"), "CFO / PAT": ("cfo_to_pat", "x"), "Debtor days": ("receivable_days", "days"),
    }
    for company, grp in history.groupby("company", sort=False):
        grp = grp.assign(fy=grp["fiscal_year"].map(lambda y: f"FY{y % 100:02d}"))
        lines += [f"### {company}", "", _table(grp, hist_cols, index="fy"), ""]

    text = "\n".join(lines)
    (out_dir / "peer_report.md").write_text(text, encoding="utf-8")
    return text
