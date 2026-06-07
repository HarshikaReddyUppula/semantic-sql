"""Natural language -> typed Intent, via Anthropic tool use.

The model's only job is to fill in a tool call whose schema is generated from the
registry: `metric` and `group_by` are constrained to enums of real registry names,
so the model cannot invent a metric or a dimension. It never writes SQL. Anything
it cannot express in the registry vocabulary surfaces as an OutOfVocabError when
the intent is compiled, i.e. a refusal, not a guess.

Requires ANTHROPIC_API_KEY. The deterministic core, the compiler, and the eval
numbers do not.
"""

from __future__ import annotations

import json
import os
from typing import Any

from semantic_sql.intent import Intent
from semantic_sql.registry import Registry

DEFAULT_MODEL = os.environ.get("SEMANTIC_SQL_MODEL", "claude-haiku-4-5")


class ExtractionError(Exception):
    """The model did not return a usable intent tool call."""


def build_tool_schema(reg: Registry) -> dict[str, Any]:
    """A tool whose enums are the registry's real metric/dimension names."""
    metric_names = sorted(reg.metrics)
    dimension_names = sorted(reg.dimensions)
    return {
        "name": "emit_intent",
        "description": (
            "Express the user's question as a metric query. Only the listed metrics "
            "and dimensions exist; if the question needs anything else, still emit your "
            "closest attempt and the system will refuse it safely."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "metric": {"type": "string", "enum": metric_names},
                "group_by": {
                    "type": "array",
                    "items": {"type": "string", "enum": dimension_names},
                    "default": [],
                },
                "filters": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "dimension": {"type": "string", "enum": dimension_names},
                            "op": {
                                "type": "string",
                                "enum": ["=", "!=", ">", ">=", "<", "<=", "in", "not_in", "like"],
                            },
                            "value": {},
                        },
                        "required": ["dimension", "op", "value"],
                    },
                    "default": [],
                },
                "limit": {"type": "integer"},
            },
            "required": ["metric"],
        },
    }


def _system_prompt(reg: Registry) -> str:
    metrics = "\n".join(f"  - {n}: {m.description}" for n, m in sorted(reg.metrics.items()))
    dims = "\n".join(f"  - {n}: {d.description}" for n, d in sorted(reg.dimensions.items()))
    return (
        "You translate analytics questions into a single metric query using the "
        "emit_intent tool. Available metrics:\n"
        f"{metrics}\n"
        "Available dimensions:\n"
        f"{dims}\n"
        "Always call emit_intent exactly once. Do not write SQL."
    )


def intent_from_tool_input(tool_input: dict[str, Any]) -> Intent:
    return Intent.model_validate(tool_input)


def extract(question: str, reg: Registry, *, client: Any = None, model: str = DEFAULT_MODEL) -> Intent:
    """Resolve a question into an Intent. `client` is injectable for testing."""
    if client is None:
        import anthropic  # imported lazily so the core has no hard dependency at import time

        client = anthropic.Anthropic()

    tool = build_tool_schema(reg)
    response = client.messages.create(
        model=model,
        max_tokens=1024,
        system=_system_prompt(reg),
        tools=[tool],
        tool_choice={"type": "tool", "name": "emit_intent"},
        messages=[{"role": "user", "content": question}],
    )
    for block in response.content:
        if getattr(block, "type", None) == "tool_use" and block.name == "emit_intent":
            tool_input = block.input
            if isinstance(tool_input, str):
                tool_input = json.loads(tool_input)
            return intent_from_tool_input(tool_input)
    raise ExtractionError("model did not emit an intent tool call")
