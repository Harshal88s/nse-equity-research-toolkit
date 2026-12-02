"""Command-line entry point.

    python run.py fetch                 # download statements and prices for data/watchlist.csv
    python run.py report                # build the SQLite database and reports/peer_report.md
    python run.py sql "SELECT ..."      # run any SQL query against the database
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from equity_research import db, fetch, report  # noqa: E402

DATA = ROOT / "data"
log = logging.getLogger("equity_research")


def cmd_fetch(args) -> None:
    watchlist = pd.read_csv(args.watchlist)
    frames, ok = [], []
    if "currency" not in watchlist:
        watchlist["currency"] = "INR"
    for ticker, currency in zip(watchlist["ticker"], watchlist["currency"].fillna("INR")):
        try:
            frames.append(fetch.fetch_company(ticker, currency))
            ok.append(ticker)
            log.info("fetched %s", ticker)
        except Exception as exc:  # keep going if one symbol fails
            log.warning("skipped %s: %s", ticker, exc)
    financials = pd.concat(frames, ignore_index=True)
    prices = fetch.fetch_prices(ok)
    financials.to_csv(DATA / "financials.csv", index=False, float_format="%.4f")
    prices.to_csv(DATA / "prices.csv", index=False, float_format="%.2f")
    log.info("saved %d rows for %d companies", len(financials), len(ok))


def _open_db(args):
    con = db.connect(args.db)
    db.load(con, pd.read_csv(args.watchlist), pd.read_csv(DATA / "financials.csv"),
            pd.read_csv(DATA / "prices.csv"))
    return con


def cmd_report(args) -> None:
    con = _open_db(args)
    text = report.build(con, ROOT / "reports", args.title)
    print(text)
    print(f"\nWritten to {ROOT / 'reports' / 'peer_report.md'}; database at {args.db}")


def cmd_sql(args) -> None:
    con = _open_db(args)
    with pd.option_context("display.max_rows", 200, "display.width", 200):
        print(db.query(con, args.query).to_string(index=False))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--watchlist", type=Path, default=DATA / "watchlist.csv")
    p.add_argument("--db", type=Path, default=ROOT / "reports" / "research.sqlite")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch", help="download data from Yahoo Finance").set_defaults(func=cmd_fetch)
    rp = sub.add_parser("report", help="build database and markdown report")
    rp.add_argument("--title", default="Indian IT services: peer comparison and forensic screen")
    rp.set_defaults(func=cmd_report)
    sp = sub.add_parser("sql", help="run a SQL query")
    sp.add_argument("query")
    sp.set_defaults(func=cmd_sql)
    args = p.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    args.func(args)


if __name__ == "__main__":
    main()
