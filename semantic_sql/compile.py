"""Intent -> join-safe SQL.

The guarantees, stated operationally (each is covered by a test in
tests/test_compile.py):

- Fan-out safe: every query is rooted at the metric's grain table and reaches
  dimensions/filters only by following declared child->parent (many-to-one)
  edges. A grain row therefore maps to at most one row of every joined table, so
  the metric's rows are never multiplied before aggregation.
- Correct SCD-2 row: a temporal edge always emits the validity-window predicate
  (`as_of >= valid_from AND as_of < valid_to`), so exactly the version valid at
  the event date is joined.
- No re-aggregation: the metric is aggregated exactly once, at its own grain,
  because the query is rooted there. An `avg` metric can never be averaged again
  over a finer, fanned-out rowset.

If a question needs a table that is not reachable in the parent direction, the
compiler refuses (raises) rather than emitting a query that would fan out.
"""

from __future__ import annotations

from dataclasses import dataclass

from semantic_sql.intent import Filter, Intent
from semantic_sql.registry import JoinEdge, Registry

_AGG_SQL = {
    "sum": "SUM({expr})",
    "avg": "AVG({expr})",
    "count": "COUNT({expr})",
    "count_distinct": "COUNT(DISTINCT {expr})",
}

_OP_SQL = {
    "=": "=",
    "!=": "!=",
    ">": ">",
    ">=": ">=",
    "<": "<",
    "<=": "<=",
    "in": "IN",
    "not_in": "NOT IN",
    "like": "LIKE",
}


class CompileError(Exception):
    """The intent cannot be compiled into a fan-out-safe query; refuse, don't guess."""


@dataclass
class CompiledQuery:
    sql: str
    from_clause: str
    where_clause: str
    grain_table: str
    grain_sql: str
    joined_tables: list[str]

    @property
    def rowcount_probe_sql(self) -> str:
        """Counts the pre-aggregation rowset. Used by tests to prove no fan-out."""
        where = f" {self.where_clause}" if self.where_clause else ""
        return f"SELECT count(*) AS n {self.from_clause}{where}"


def _literal(value: object) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    escaped = str(value).replace("'", "''")
    return f"'{escaped}'"


def _render_filter(reg: Registry, f: Filter) -> str:
    dim = reg.dimension(f.dimension)  # raises OutOfVocabError if unknown
    op = _OP_SQL[f.op]
    if f.op in ("in", "not_in"):
        if not isinstance(f.value, list):
            raise CompileError(f"operator '{f.op}' requires a list value")
        rendered = ", ".join(_literal(v) for v in f.value)
        return f"{dim.sql} {op} ({rendered})"
    if isinstance(f.value, list):
        raise CompileError(f"operator '{f.op}' does not take a list value")
    return f"{dim.sql} {op} {_literal(f.value)}"


def _collect_edges(reg: Registry, grain: str, needed_tables: set[str]) -> list[JoinEdge]:
    """Edges (child->parent) needed to reach every table from the grain, ordered
    so each edge's child side is already present before it is joined."""
    edges: list[JoinEdge] = []
    seen_edges: set[tuple[str, str]] = set()
    for table in needed_tables:
        if table == grain:
            continue
        path = reg.find_join_path(grain, table)
        if path is None:
            raise CompileError(
                f"cannot reach table '{table}' from grain '{grain}' via a many-to-one path; "
                f"answering would risk fan-out, so this question is refused"
            )
        for edge in path:
            key = (edge.left, edge.right)
            if key not in seen_edges:
                seen_edges.add(key)
                edges.append(edge)
    # Topologically order: an edge can be added once its `left` (child) is reachable.
    ordered: list[JoinEdge] = []
    present = {grain}
    remaining = list(edges)
    while remaining:
        progressed = False
        for edge in list(remaining):
            if edge.left in present:
                ordered.append(edge)
                present.add(edge.right)
                remaining.remove(edge)
                progressed = True
        if not progressed:  # pragma: no cover - guarded by find_join_path reachability
            raise CompileError("could not order joins; registry join graph is inconsistent")
    return ordered


def _join_sql(reg: Registry, edge: JoinEdge) -> str:
    on = edge.predicate
    if edge.temporal is not None:
        t = edge.temporal
        on = (
            f"{on} AND {t.as_of} >= {edge.right}.{t.valid_from} "
            f"AND {t.as_of} < {edge.right}.{t.valid_to}"
        )
    right = reg.tables[edge.right]
    return f"INNER JOIN {right.sql} AS {edge.right} ON {on}"


def compile_intent(reg: Registry, intent: Intent) -> CompiledQuery:
    metric = reg.metric(intent.metric)  # raises OutOfVocabError if unknown
    grain = metric.grain

    dims = [reg.dimension(name) for name in intent.group_by]  # validates each
    for f in intent.filters:
        reg.dimension(f.dimension)  # validates filter dims early

    needed: set[str] = {grain}
    needed.update(d.table for d in dims)
    needed.update(reg.dimension(f.dimension).table for f in intent.filters)

    edges = _collect_edges(reg, grain, needed)

    grain_def = reg.tables[grain]
    from_parts = [f"FROM {grain_def.sql} AS {grain}"]
    from_parts.extend(_join_sql(reg, e) for e in edges)
    from_clause = "\n".join(from_parts)

    where_clause = ""
    if intent.filters:
        conditions = [_render_filter(reg, f) for f in intent.filters]
        where_clause = "WHERE " + " AND ".join(conditions)

    select_parts = [f"{d.sql} AS {name}" for name, d in zip(intent.group_by, dims)]
    agg_sql = _AGG_SQL[metric.agg].format(expr=metric.expr)
    select_parts.append(f"{agg_sql} AS {intent.metric}")

    sql_lines = ["SELECT " + ",\n       ".join(select_parts), from_clause]
    if where_clause:
        sql_lines.append(where_clause)
    if intent.group_by:
        group_exprs = ", ".join(d.sql for d in dims)
        sql_lines.append(f"GROUP BY {group_exprs}")
    if intent.order_by is not None:
        target = intent.metric if intent.order_by.by == "metric" else intent.order_by.by
        if intent.order_by.by != "metric" and intent.order_by.by not in intent.group_by:
            raise CompileError(
                f"order_by '{intent.order_by.by}' must be 'metric' or a grouped dimension"
            )
        direction = "DESC" if intent.order_by.desc else "ASC"
        sql_lines.append(f"ORDER BY {target} {direction}")
    if intent.limit is not None:
        sql_lines.append(f"LIMIT {intent.limit}")

    sql = "\n".join(sql_lines)
    return CompiledQuery(
        sql=sql,
        from_clause=from_clause,
        where_clause=where_clause,
        grain_table=grain,
        grain_sql=grain_def.sql,
        joined_tables=[e.right for e in edges],
    )
