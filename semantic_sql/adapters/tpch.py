"""TPC-H demo warehouse + a tiny SCD-2 fixture, materialized into DuckDB.

TPC-H is generated deterministically by DuckDB's built-in `tpch` extension, so
there is no large binary data committed to the repo and anyone can reproduce the
exact numbers. On top of it we synthesize `customer_segment_history`, a slowly
changing dimension (SCD-2) where every customer is STANDARD before 1995-01-01
and PREMIUM afterwards. Because TPC-H orders span 1992-1998, the as-of join
genuinely matters: a naive join on customer key alone matches BOTH segment rows
and double-counts revenue.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

SCD2_SWITCH = "1995-01-01"


def load_demo(con: duckdb.DuckDBPyConnection, sf: float = 0.01) -> duckdb.DuckDBPyConnection:
    con.execute("INSTALL tpch")
    con.execute("LOAD tpch")
    con.execute(f"CALL dbgen(sf={sf})")
    con.execute(
        f"""
        CREATE OR REPLACE TABLE customer_segment_history AS
            SELECT c_custkey,
                   'STANDARD' AS segment,
                   DATE '1990-01-01' AS valid_from,
                   DATE '{SCD2_SWITCH}' AS valid_to
            FROM customer
            UNION ALL
            SELECT c_custkey,
                   'PREMIUM' AS segment,
                   DATE '{SCD2_SWITCH}' AS valid_from,
                   DATE '2000-01-01' AS valid_to
            FROM customer
        """
    )
    return con


def connect_demo(
    path: str | Path | None = None, sf: float = 0.01
) -> duckdb.DuckDBPyConnection:
    """Return a DuckDB connection with the demo warehouse loaded.

    With no path, an in-memory database is built. With a path, the warehouse is
    materialized to a file (useful for then opening a read-only connection).
    """
    con = duckdb.connect(str(path) if path is not None else ":memory:")
    load_demo(con, sf=sf)
    return con
