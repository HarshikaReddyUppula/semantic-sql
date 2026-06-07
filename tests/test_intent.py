from __future__ import annotations

import pytest
from pydantic import ValidationError

from semantic_sql.compile import CompileError, compile_intent
from semantic_sql.intent import Filter, Intent
from semantic_sql.registry import OutOfVocabError


def test_minimal_intent_builds():
    intent = Intent(metric="revenue", group_by=["region"])
    assert intent.metric == "revenue"
    assert intent.filters == []


def test_invalid_filter_op_is_rejected():
    with pytest.raises(ValidationError):
        Filter(dimension="region", op="DROP", value="x")


def test_limit_bounds_enforced():
    with pytest.raises(ValidationError):
        Intent(metric="revenue", limit=0)


def test_unknown_metric_refused(registry):
    with pytest.raises(OutOfVocabError):
        compile_intent(registry, Intent(metric="not_a_metric"))


def test_unknown_group_by_refused(registry):
    with pytest.raises(OutOfVocabError):
        compile_intent(registry, Intent(metric="revenue", group_by=["not_a_dim"]))


def test_in_operator_requires_list(registry):
    intent = Intent(
        metric="revenue",
        group_by=["region"],
        filters=[Filter(dimension="region", op="in", value="EUROPE")],
    )
    with pytest.raises(CompileError):
        compile_intent(registry, intent)
