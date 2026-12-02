"""SQLite storage: build the database from CSV snapshots and run SQL views."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

SQL_DIR = Path(__file__).resolve().parents[2] / "sql"


def connect(path: Path | str = ":memory:") -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript((SQL_DIR / "schema.sql").read_text())
    return con


def load(con: sqlite3.Connection, companies: pd.DataFrame, financials: pd.DataFrame,
         prices: pd.DataFrame) -> None:
    """Replace table contents and (re)create the analytical views."""
    with con:
        for table in ("financials", "prices", "companies"):
            con.execute(f"DELETE FROM {table}")
        companies[["ticker", "name", "peer_group"]].to_sql("companies", con, if_exists="append", index=False)
        financials[["ticker", "fiscal_year", "item", "value"]].to_sql(
            "financials", con, if_exists="append", index=False)
        prices[["ticker", "price_date", "close"]].to_sql("prices", con, if_exists="append", index=False)
    con.executescript((SQL_DIR / "views.sql").read_text())


def query(con: sqlite3.Connection, sql: str, params: tuple = ()) -> pd.DataFrame:
    return pd.read_sql_query(sql, con, params=params)
