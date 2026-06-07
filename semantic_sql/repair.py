"""Bounded repair loop for execution errors.

The compiled SQL is deterministic and, for in-registry intents, correct, so
execution errors are rare. When one does occur, we retry a bounded number of
times, optionally asking a `repair_fn` for replacement SQL given the error
message. We never retry forever and we never swallow the failure: on exhaustion
we raise with full context.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import duckdb

from semantic_sql.execute import Executor, QueryResult


class RepairExhaustedError(Exception):
    """Could not produce a runnable query within the retry budget."""


def run_with_repair(
    executor: Executor,
    sql: str,
    *,
    max_retries: int = 2,
    repair_fn: Callable[[str, str], str] | None = None,
    question: str | None = None,
    intent: dict[str, Any] | None = None,
) -> QueryResult:
    last_error = ""
    for attempt in range(max_retries + 1):
        try:
            return executor.run(
                sql, question=question, intent=intent, repair_attempts=attempt
            )
        except duckdb.Error as exc:
            last_error = str(exc)
            if repair_fn is None or attempt == max_retries:
                break
            sql = repair_fn(sql, last_error)
    raise RepairExhaustedError(
        f"could not run query after {max_retries + 1} attempt(s); last error: {last_error}"
    )
