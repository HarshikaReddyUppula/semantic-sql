"""The metric registry: the single, author-controlled source of truth.

A metric is defined once, correctly, with an explicit grain. Dimensions and the
one-to-many join edges between tables are declared so the compiler knows exactly
where fan-out lives. Everything the LLM is allowed to ask for is constrained to
what this registry contains; anything else is refused, not guessed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, model_validator

Agg = Literal["sum", "avg", "count", "count_distinct"]


class RegistryConfigError(Exception):
    """The registry YAML is malformed or internally inconsistent."""


class OutOfVocabError(Exception):
    """An intent referenced a metric/dimension/filter the registry does not define."""


class Temporal(BaseModel):
    """SCD-2 validity-window join: pick the row valid as of an event date."""

    as_of: str  # SQL expression for the event date, e.g. "orders.o_orderdate"
    valid_from: str  # column on the history table, e.g. "valid_from"
    valid_to: str  # column on the history table, e.g. "valid_to"


class TableDef(BaseModel):
    sql: str  # physical table/relation name in the database


class JoinEdge(BaseModel):
    """A many-to-one edge from a child table to its parent.

    Traversing child -> parent never multiplies child rows, so any path built only
    from these edges (in the child->parent direction) is fan-out safe.
    """

    left: str  # child table key
    right: str  # parent table key
    type: Literal["many_to_one"] = "many_to_one"
    predicate: str  # SQL join predicate (named `predicate`, not `on`: YAML parses a bare `on` key as boolean True)
    temporal: Temporal | None = None


class Metric(BaseModel):
    expr: str  # SQL expression valid at `grain`
    agg: Agg
    grain: str  # table key this metric is computed per-row of
    description: str = ""


class Dimension(BaseModel):
    sql: str  # SQL expression for the dimension value
    table: str  # the single table this dimension lives on
    description: str = ""


class Registry(BaseModel):
    base_table: str
    tables: dict[str, TableDef]
    joins: list[JoinEdge] = Field(default_factory=list)
    metrics: dict[str, Metric]
    dimensions: dict[str, Dimension] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_references(self) -> Registry:
        if self.base_table not in self.tables:
            raise RegistryConfigError(f"base_table '{self.base_table}' is not a declared table")
        for name, m in self.metrics.items():
            if m.grain not in self.tables:
                raise RegistryConfigError(
                    f"metric '{name}' has grain '{m.grain}' which is not a declared table"
                )
        for name, d in self.dimensions.items():
            if d.table not in self.tables:
                raise RegistryConfigError(
                    f"dimension '{name}' lives on table '{d.table}' which is not declared"
                )
        for e in self.joins:
            if e.left not in self.tables or e.right not in self.tables:
                raise RegistryConfigError(f"join edge {e.left}->{e.right} references unknown table")
        return self

    # ---- accessors (raise OutOfVocabError, never KeyError) -------------------

    def metric(self, name: str) -> Metric:
        try:
            return self.metrics[name]
        except KeyError:
            raise OutOfVocabError(
                f"unknown metric '{name}'. available metrics: {sorted(self.metrics)}"
            ) from None

    def dimension(self, name: str) -> Dimension:
        try:
            return self.dimensions[name]
        except KeyError:
            raise OutOfVocabError(
                f"unknown dimension '{name}'. available dimensions: {sorted(self.dimensions)}"
            ) from None

    # ---- join graph ---------------------------------------------------------

    def find_join_path(self, from_table: str, to_table: str) -> list[JoinEdge] | None:
        """Edges to traverse from `from_table` up to `to_table` (child->parent only).

        Returns None when `to_table` is not reachable in the parent direction, which
        is exactly the situation the compiler must refuse rather than fan out.
        """
        if from_table == to_table:
            return []
        # BFS following edges where edge.left == current node.
        adjacency: dict[str, list[JoinEdge]] = {}
        for e in self.joins:
            adjacency.setdefault(e.left, []).append(e)
        queue: list[tuple[str, list[JoinEdge]]] = [(from_table, [])]
        seen = {from_table}
        while queue:
            node, path = queue.pop(0)
            for edge in adjacency.get(node, []):
                if edge.right in seen:
                    continue
                new_path = [*path, edge]
                if edge.right == to_table:
                    return new_path
                seen.add(edge.right)
                queue.append((edge.right, new_path))
        return None

    @classmethod
    def load(cls, path: str | Path) -> Registry:
        raw = Path(path).read_text()
        try:
            data = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            raise RegistryConfigError(f"could not parse registry YAML: {exc}") from exc
        if not isinstance(data, dict):
            raise RegistryConfigError("registry YAML must be a mapping")
        try:
            return cls.model_validate(data)
        except RegistryConfigError:
            raise
        except ValidationError as exc:
            raise RegistryConfigError(f"invalid registry: {exc}") from exc
