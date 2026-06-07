"""semantic-sql: governed text-to-SQL.

The LLM never writes SQL. It emits a typed Intent against a hand-authored metric
registry; a deterministic compiler turns that Intent into join-safe SQL. For
questions expressible in the registry, fan-out / wrong-SCD-row / re-averaged-metric
errors are eliminated by construction. Out-of-registry questions are refused, not
guessed.
"""

from __future__ import annotations

__version__ = "0.1.0"

from semantic_sql.compile import CompileError, compile_intent
from semantic_sql.intent import Filter, Intent, OrderBy
from semantic_sql.registry import OutOfVocabError, Registry, RegistryConfigError

__all__ = [
    "Registry",
    "RegistryConfigError",
    "OutOfVocabError",
    "Intent",
    "Filter",
    "OrderBy",
    "compile_intent",
    "CompileError",
]
