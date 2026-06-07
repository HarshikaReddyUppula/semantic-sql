from __future__ import annotations

import pytest

from semantic_sql.registry import OutOfVocabError, Registry, RegistryConfigError

GOOD_MIN = {
    "base_table": "orders",
    "tables": {"orders": {"sql": "orders"}, "customer": {"sql": "customer"}},
    "joins": [
        {
            "left": "orders",
            "right": "customer",
            "predicate": "orders.o_custkey = customer.c_custkey",
        }
    ],
    "metrics": {"order_total": {"expr": "orders.o_totalprice", "agg": "sum", "grain": "orders"}},
    "dimensions": {"nation_key": {"sql": "customer.c_nationkey", "table": "customer"}},
}


def test_loads_demo_registry(registry: Registry):
    assert "revenue" in registry.metrics
    assert "customer_segment" in registry.dimensions
    assert registry.base_table == "lineitem"


def test_join_path_reaches_parent(registry: Registry):
    path = registry.find_join_path("lineitem", "region")
    assert path is not None
    assert [e.right for e in path] == ["orders", "customer", "nation", "region"]


def test_child_table_not_reachable_upward(registry: Registry):
    # orders cannot reach lineitem in the parent direction: refusing this is correct.
    assert registry.find_join_path("orders", "lineitem") is None


def test_unknown_metric_raises_out_of_vocab(registry: Registry):
    with pytest.raises(OutOfVocabError):
        registry.metric("does_not_exist")


def test_unknown_dimension_raises_out_of_vocab(registry: Registry):
    with pytest.raises(OutOfVocabError):
        registry.dimension("nope")


def test_wrong_grain_is_rejected_at_load():
    bad = dict(GOOD_MIN)
    bad["metrics"] = {"oops": {"expr": "x", "agg": "sum", "grain": "ghost_table"}}
    with pytest.raises(RegistryConfigError):
        Registry.model_validate(bad)


def test_dimension_on_unknown_table_is_rejected():
    bad = dict(GOOD_MIN)
    bad["dimensions"] = {"bad": {"sql": "x.y", "table": "ghost_table"}}
    with pytest.raises(RegistryConfigError):
        Registry.model_validate(bad)
