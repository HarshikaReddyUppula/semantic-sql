from __future__ import annotations

from decimal import Decimal

from semantic_sql.compare import canonical_value, results_equal


def test_multiset_ignores_row_order():
    a = [("EUROPE", 10), ("ASIA", 20)]
    b = [("ASIA", 20), ("EUROPE", 10)]
    assert results_equal(a, b)


def test_float_rounding_tolerance():
    assert results_equal([(1.0000001,)], [(1.0,)], decimals=6)
    assert not results_equal([(1.01,)], [(1.0,)], decimals=6)


def test_decimal_and_float_compare_equal():
    assert results_equal([(Decimal("100.00"),)], [(100.0,)])


def test_null_normalization():
    assert results_equal([(None,)], [(None,)])
    assert not results_equal([(None,)], [(0,)])


def test_values_never_compare_across_kinds():
    # None vs string must not blow up and must not be equal
    assert canonical_value(None) != canonical_value("x")
    assert not results_equal([(None, 1)], [("x", 1)])


def test_duplicate_rows_are_significant():
    # multiset, not set: duplicates matter (this is what catches a fan-out that
    # duplicates rows but happens to keep the same distinct set)
    assert not results_equal([("A",), ("A",)], [("A",)])
