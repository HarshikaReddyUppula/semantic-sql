"""Canonical result-set comparison: the eval oracle.

Comparing two query result sets is deceptively fragile. This module makes the
comparison honest and order/float/NULL/type-stable:

- rows are compared as a MULTISET, not a list (no spurious ORDER BY mismatches)
- floats/Decimals are rounded to a fixed precision
- NULLs are normalized
- types are bucketed so a value never silently compares across kinds

This equality is *necessary but not sufficient*: a wrong query can coincidentally
produce an equal result on a particular dataset. That is exactly why the "by
construction" guarantees are proven by the structural compiler tests in
tests/test_compile.py, not by result-equality alone.
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from typing import Any

Row = tuple[Any, ...]

# kind ranks keep sorting/equality from ever comparing across python types
_NULL = (0, "")


def canonical_value(value: Any, decimals: int = 6) -> tuple[int, Any]:
    if value is None:
        return _NULL
    if isinstance(value, bool):
        return (1, value)
    if isinstance(value, (int, float, Decimal)):
        return (2, round(float(value), decimals))
    # dates, datetimes, strings and anything else compare by their string form
    if hasattr(value, "isoformat"):
        return (3, value.isoformat())
    return (3, str(value))


def canonical_row(row: Row, decimals: int = 6) -> tuple[tuple[int, Any], ...]:
    return tuple(canonical_value(v, decimals) for v in row)


def canonical_rows(rows: list[Row], decimals: int = 6) -> Counter:
    return Counter(canonical_row(r, decimals) for r in rows)


def results_equal(a: list[Row], b: list[Row], decimals: int = 6) -> bool:
    """True when a and b are the same multiset of rows under canonicalization."""
    return canonical_rows(a, decimals) == canonical_rows(b, decimals)
