"""extract.py is tested with a fake client: no network, no API key.

We assert (1) the tool schema enums are built from the real registry, and (2) a
tool-use response is parsed into a valid Intent that compiles.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from semantic_sql.compile import compile_intent
from semantic_sql.extract import ExtractionError, build_tool_schema, extract


def test_tool_schema_enums_come_from_registry(registry):
    schema = build_tool_schema(registry)
    props = schema["input_schema"]["properties"]
    assert set(props["metric"]["enum"]) == set(registry.metrics)
    assert set(props["group_by"]["items"]["enum"]) == set(registry.dimensions)


class _FakeClient:
    def __init__(self, tool_input):
        self._tool_input = tool_input
        self.messages = self

    def create(self, **_kwargs):
        block = SimpleNamespace(type="tool_use", name="emit_intent", input=self._tool_input)
        return SimpleNamespace(content=[block])


def test_extract_parses_tool_use_into_intent(registry):
    client = _FakeClient({"metric": "revenue", "group_by": ["region"]})
    intent = extract("revenue by region", registry, client=client)
    assert intent.metric == "revenue"
    assert intent.group_by == ["region"]
    # and it compiles to runnable SQL
    assert "GROUP BY" in compile_intent(registry, intent).sql


def test_extract_raises_when_no_tool_call(registry):
    class _Empty:
        messages = property(lambda self: self)

        def create(self, **_kwargs):
            return SimpleNamespace(content=[SimpleNamespace(type="text", text="hi")])

    with pytest.raises(ExtractionError):
        extract("hello", registry, client=_Empty())
