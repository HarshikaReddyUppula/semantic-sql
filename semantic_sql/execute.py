"""Read-only execution against DuckDB, with a dry-run and a structured audit log.

Two defenses keep this read-only:
1. `assert_read_only` rejects anything that is not a single SELECT/WITH statement
   (no DDL/DML, no stacked statements).
2. callers are expected to hand in a connection opened `read_only=True` for real
   workloads (see `read_only_connection`).

Every run emits an AuditRecord with the full context (question, intent, sql,
rows, latency, repair attempts). The audit trail is a product feature, surfaced
in the CLI and the Streamlit demo.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import duckdb

logger = logging.getLogger("semantic_sql")

_WRITE_FIRST_TOKENS = {
    "INSERT", "UPDATE", "DELETE", "DROP", "CREATE", "ALTER", "ATTACH", "COPY",
    "INSTALL", "LOAD", "PRAGMA", "SET", "CALL", "TRUNCATE", "REPLACE", "MERGE",
    "EXPORT", "IMPORT", "VACUUM", "CHECKPOINT", "BEGIN", "COMMIT", "ROLLBACK",
}


class ReadOnlyError(Exception):
    """A non-read statement was submitted to the executor."""


@dataclass
class AuditRecord:
    question: str | None
    intent: dict[str, Any] | None
    sql: str
    row_count: int
    latency_ms: float
    repair_attempts: int = 0
    refused: bool = False
    error: str | None = None


@dataclass
class QueryResult:
    rows: list[tuple]
    columns: list[str]
    audit: AuditRecord = field(repr=False)


def assert_read_only(sql: str) -> None:
    stripped = sql.strip().rstrip(";").strip()
    if not stripped:
        raise ReadOnlyError("empty statement")
    if ";" in stripped:
        raise ReadOnlyError("stacked statements are not allowed")
    first = stripped.split(None, 1)[0].upper()
    if first in _WRITE_FIRST_TOKENS:
        raise ReadOnlyError(f"only read queries are allowed, refused a '{first}' statement")
    if first not in ("SELECT", "WITH"):
        raise ReadOnlyError(f"only SELECT/WITH queries are allowed, got '{first}'")


def read_only_connection(path: str | Path) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(path), read_only=True)


class Executor:
    def __init__(self, con: duckdb.DuckDBPyConnection):
        self.con = con

    def dry_run(self, sql: str) -> None:
        """Parse and plan the query without running it."""
        assert_read_only(sql)
        self.con.execute("EXPLAIN " + sql)

    def run(
        self,
        sql: str,
        *,
        question: str | None = None,
        intent: dict[str, Any] | None = None,
        repair_attempts: int = 0,
    ) -> QueryResult:
        assert_read_only(sql)
        t0 = time.perf_counter()
        cur = self.con.execute(sql)
        rows = cur.fetchall()
        columns = [d[0] for d in cur.description] if cur.description else []
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        audit = AuditRecord(
            question=question,
            intent=intent,
            sql=sql,
            row_count=len(rows),
            latency_ms=latency_ms,
            repair_attempts=repair_attempts,
        )
        logger.info("query.ok %s", asdict(audit))
        return QueryResult(rows=rows, columns=columns, audit=audit)
