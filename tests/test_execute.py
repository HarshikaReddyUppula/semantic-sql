from __future__ import annotations

import duckdb
import pytest

from semantic_sql.execute import Executor, ReadOnlyError, assert_read_only


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "select 1 as a",
        "WITH x AS (SELECT 1 AS a) SELECT * FROM x",
    ],
)
def test_read_only_allows_selects(sql):
    assert_read_only(sql)  # should not raise


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE orders",
        "INSERT INTO orders VALUES (1)",
        "UPDATE orders SET o_totalprice = 0",
        "CREATE TABLE x (a int)",
        "ATTACH 'evil.db'",
        "SELECT 1; DROP TABLE orders",
        "",
    ],
)
def test_read_only_blocks_writes_and_stacked(sql):
    with pytest.raises(ReadOnlyError):
        assert_read_only(sql)


def test_run_returns_rows_columns_audit(executor: Executor):
    result = executor.run("SELECT 1 AS a, 2 AS b")
    assert result.rows == [(1, 2)]
    assert result.columns == ["a", "b"]
    assert result.audit.row_count == 1
    assert result.audit.latency_ms >= 0


def test_empty_result_is_not_an_error(executor: Executor):
    result = executor.run("SELECT 1 AS a WHERE 1 = 0")
    assert result.rows == []
    assert result.audit.row_count == 0


def test_dry_run_does_not_execute(executor: Executor):
    executor.dry_run("SELECT count(*) FROM orders")  # plans, no error
    with pytest.raises(duckdb.Error):
        executor.dry_run("SELECT * FROM no_such_table")
