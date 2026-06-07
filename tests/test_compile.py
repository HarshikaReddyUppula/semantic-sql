"""The guarantees, proven by construction (no LLM involved).

These tests are the actual "impossible by construction" proof. They assert the
structural property (the metric's rows are never multiplied) directly, not just
that two result sets happen to match, because result-equality alone can be
fooled by a coincidence on a particular dataset.
"""

from __future__ import annotations

import pytest

from semantic_sql.compare import results_equal
from semantic_sql.compile import CompileError, compile_intent
from semantic_sql.intent import Filter, Intent

# --- hand-written reference SQL (independent of the compiler) -----------------

REVENUE_BY_REGION_REF = """
SELECT r.r_name, SUM(l.l_extendedprice * (1 - l.l_discount))
FROM lineitem l
JOIN orders o ON l.l_orderkey = o.o_orderkey
JOIN customer c ON o.o_custkey = c.c_custkey
JOIN nation n ON c.c_nationkey = n.n_nationkey
JOIN region r ON n.n_regionkey = r.r_regionkey
GROUP BY r.r_name
"""

AVG_OOV_BY_REGION_REF = """
SELECT r.r_name, AVG(o.o_totalprice)
FROM orders o
JOIN customer c ON o.o_custkey = c.c_custkey
JOIN nation n ON c.c_nationkey = n.n_nationkey
JOIN region r ON n.n_regionkey = r.r_regionkey
GROUP BY r.r_name
"""

# The classic mistake: root at the lineitem fact table, averaging an order-grain
# value once per line item -> a weighted, wrong average.
AVG_OOV_BY_REGION_NAIVE = """
SELECT r.r_name, AVG(o.o_totalprice)
FROM lineitem l
JOIN orders o ON l.l_orderkey = o.o_orderkey
JOIN customer c ON o.o_custkey = c.c_custkey
JOIN nation n ON c.c_nationkey = n.n_nationkey
JOIN region r ON n.n_regionkey = r.r_regionkey
GROUP BY r.r_name
"""

REVENUE_BY_SEGMENT_REF = """
SELECT csh.segment, SUM(l.l_extendedprice * (1 - l.l_discount))
FROM lineitem l
JOIN orders o ON l.l_orderkey = o.o_orderkey
JOIN customer_segment_history csh ON o.o_custkey = csh.c_custkey
  AND o.o_orderdate >= csh.valid_from AND o.o_orderdate < csh.valid_to
GROUP BY csh.segment
"""

# The SCD-2 mistake: join on the key only, matching every historical version.
REVENUE_BY_SEGMENT_NAIVE = """
SELECT csh.segment, SUM(l.l_extendedprice * (1 - l.l_discount))
FROM lineitem l
JOIN orders o ON l.l_orderkey = o.o_orderkey
JOIN customer_segment_history csh ON o.o_custkey = csh.c_custkey
GROUP BY csh.segment
"""


def _rows(con, sql):
    return con.execute(sql).fetchall()


def _scalar(con, sql):
    return con.execute(sql).fetchone()[0]


def test_revenue_by_region_matches_reference(registry, con):
    q = compile_intent(registry, Intent(metric="revenue", group_by=["region"]))
    assert results_equal(_rows(con, q.sql), _rows(con, REVENUE_BY_REGION_REF))


def test_fan_out_and_re_aggregation_prevented(registry, con):
    q = compile_intent(registry, Intent(metric="avg_order_value", group_by=["region"]))
    orders_count = _scalar(con, "SELECT count(*) FROM orders")
    lineitem_count = _scalar(con, "SELECT count(*) FROM lineitem")

    # structural proof: the compiled pre-aggregation rowset equals the order grain,
    # i.e. orders are never multiplied. The naive query fans orders out to lineitem.
    compiled_rows = _scalar(con, q.rowcount_probe_sql)
    naive_rows = _scalar(
        con,
        """SELECT count(*) FROM lineitem l
           JOIN orders o ON l.l_orderkey = o.o_orderkey
           JOIN customer c ON o.o_custkey = c.c_custkey
           JOIN nation n ON c.c_nationkey = n.n_nationkey
           JOIN region r ON n.n_regionkey = r.r_regionkey""",
    )
    assert compiled_rows == orders_count
    assert naive_rows == lineitem_count > orders_count

    # and the answers: compiled is correct, the naive (re-averaged) query is wrong
    assert results_equal(_rows(con, q.sql), _rows(con, AVG_OOV_BY_REGION_REF))
    assert not results_equal(_rows(con, AVG_OOV_BY_REGION_NAIVE), _rows(con, AVG_OOV_BY_REGION_REF))


def test_scd2_picks_the_row_valid_as_of_order_date(registry, con):
    q = compile_intent(registry, Intent(metric="revenue", group_by=["customer_segment"]))
    lineitem_count = _scalar(con, "SELECT count(*) FROM lineitem")

    # temporal join keeps exactly one segment row per order -> no fan-out.
    compiled_rows = _scalar(con, q.rowcount_probe_sql)
    naive_rows = _scalar(
        con,
        """SELECT count(*) FROM lineitem l
           JOIN orders o ON l.l_orderkey = o.o_orderkey
           JOIN customer_segment_history csh ON o.o_custkey = csh.c_custkey""",
    )
    assert compiled_rows == lineitem_count
    assert naive_rows == 2 * lineitem_count

    # answers: compiled matches the as-of reference; the naive join doubles revenue.
    assert results_equal(_rows(con, q.sql), _rows(con, REVENUE_BY_SEGMENT_REF))
    total_compiled = _scalar(con, f"SELECT sum(revenue) FROM ({q.sql})")
    total_overall = _scalar(
        con, "SELECT sum(l_extendedprice * (1 - l_discount)) FROM lineitem"
    )
    assert round(float(total_compiled), 2) == round(float(total_overall), 2)


def test_dimension_below_grain_is_refused(registry):
    # avg_order_value lives at order grain; ship_mode lives at the finer line-item
    # grain. Answering would be ambiguous and fan-out-prone, so refuse.
    with pytest.raises(CompileError):
        compile_intent(registry, Intent(metric="avg_order_value", group_by=["ship_mode"]))


def test_filter_narrows_result(registry, con):
    q = compile_intent(
        registry,
        Intent(
            metric="revenue",
            group_by=["region"],
            filters=[Filter(dimension="region", op="=", value="EUROPE")],
        ),
    )
    out = _rows(con, q.sql)
    assert len(out) == 1
    assert out[0][0] == "EUROPE"
