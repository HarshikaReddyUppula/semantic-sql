"""The typed Intent the LLM is allowed to emit.

This is the entire surface the model controls. It cannot write SQL, joins, or
aggregates; it can only name a metric, dimensions to group by, and filters. The
allowed operators are whitelisted, so a filter can never become an injection
vector or an arbitrary SQL fragment.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FilterOp = Literal["=", "!=", ">", ">=", "<", "<=", "in", "not_in", "like"]

Scalar = str | int | float | bool


class Filter(BaseModel):
    dimension: str
    op: FilterOp
    value: Scalar | list[Scalar]


class OrderBy(BaseModel):
    by: str  # "metric" or a dimension name in group_by
    desc: bool = False


class Intent(BaseModel):
    """A request expressed entirely in registry vocabulary."""

    metric: str
    group_by: list[str] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)
    order_by: OrderBy | None = None
    limit: int | None = Field(default=None, ge=1, le=10_000)
