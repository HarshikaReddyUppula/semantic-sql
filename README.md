# semantic-sql

**Governed text-to-SQL where wrong answers are impossible by construction, not just unlikely.**

An LLM that writes SQL is easy. An LLM that writes SQL you can *trust* on a real
warehouse is the hard part — because the dangerous failures are silent. The query
runs, returns a clean number, and that number is wrong by 2x because of a fan-out
join or the wrong slowly-changing-dimension row. Nobody sees an error.

semantic-sql removes that whole class of failure by never letting the model write
SQL. The model emits a **typed intent** against a hand-authored **metric registry**;
a deterministic **compiler** turns that intent into join-safe SQL. For any question
the registry can express, fan-out / wrong-SCD-row / re-averaged-metric errors are
eliminated by construction. Anything the registry can't express is **refused, not
guessed**.

---

### One silent failure, fully worked

**Question:** _Revenue by customer segment?_

A schema-prompted LLM joins the customer segment history (an SCD-2 table) on the
customer key alone:

```sql
SELECT csh.segment, SUM(l.l_extendedprice * (1 - l.l_discount))
FROM lineitem l
JOIN orders o ON l.l_orderkey = o.o_orderkey
JOIN customer_segment_history csh ON o.o_custkey = csh.c_custkey
GROUP BY csh.segment
```

It runs. It returns **$4,090,269,884.19**. It is wrong by **100%** — every order
matched *both* its historical STANDARD and PREMIUM segment rows, so revenue is
double-counted. A dashboard built on this looks fine and ships a number that is
twice reality.

semantic-sql resolves the same question to `{metric: revenue, group_by:
[customer_segment]}`, and the compiler adds the validity-window predicate
automatically:

```sql
SELECT customer_segment_history.segment AS customer_segment,
       SUM(lineitem.l_extendedprice * (1 - lineitem.l_discount)) AS revenue
FROM lineitem AS lineitem
INNER JOIN orders AS orders ON lineitem.l_orderkey = orders.o_orderkey
INNER JOIN customer_segment_history AS customer_segment_history
       ON orders.o_custkey = customer_segment_history.c_custkey
      AND orders.o_orderdate >= customer_segment_history.valid_from
      AND orders.o_orderdate <  customer_segment_history.valid_to
GROUP BY customer_segment_history.segment
```

Correct answer: **$2,045,134,942.09**.

---

### "Why not just use dbt / a normal semantic layer?"

A semantic layer gives you *named metrics*. It does **not** stop a language model
from re-averaging an average, fanning out a one-to-many join, or selecting the
wrong SCD-2 row — those are properties of the SQL the model writes, and the model
still writes the SQL. semantic-sql moves the SQL generation *out of the model
entirely*. The model only chooses from registry vocabulary; the compiler owns grain,
join direction, and validity windows. The guarantee is structural, and it is proven
by tests that run with no model in the loop (`tests/test_compile.py`).

It is deliberately small (one focused compiler, ~190 lines) rather than a dbt
clone. The point is the guarantee, not the feature surface. A dbt/Cube adapter is a
clean future extension (see `TODOS.md`).

---

### Head-to-head accuracy (TPC-H, real execution)

| | Naive LLM baseline | semantic-sql |
|---|---|---|
| Execution accuracy | **33%** (6/18) | **100%** (18/18) |
| Unanswerable questions | hallucinates an answer | **4/4 refused** |

### By failure class

| Failure class | Cases | Naive baseline correct | semantic-sql correct |
|---|---|---|---|
| Baseline already correct | 6 | 6/6 | 6/6 |
| Fan-out double-count | 5 | 0/5 | 5/5 |
| Re-averaged metric | 3 | 0/3 | 3/3 |
| Wrong SCD-2 row | 4 | 0/4 | 4/4 |

The baseline is **not** a strawman: it is given the schema and gets every simple
query right. It fails exactly where grain and history matter — which is exactly
where production analytics breaks.

**On the numbers, honestly:** ground truth is hand-written reference SQL,
independent of the compiler (`evals/cases.yaml`). Correctness is canonical multiset
equality (`semantic_sql/compare.py`) — order-, float-, and NULL-stable. Result
equality is *necessary but not sufficient*, so the "by construction" claim is proven
separately by the structural compiler tests, not by these numbers. The committed
baseline SQL is the mistake schema-prompted models reliably make for each failure
class; `python -m evals.run --live` (with `ANTHROPIC_API_KEY`) captures a real
model's output instead. Reproduce everything with `python -m evals.run`.

---

## How it works

```
  "revenue by customer segment"
            │
            ▼
   extract.py     LLM tool-use → typed Intent          (model's ONLY job)
            │                                            metric/dims constrained
            ▼                                            to registry enums
   registry.py    validate intent ── unknown? ──▶ REFUSE + suggest metrics
            │ in-vocab
            ▼
   compile.py     Intent → join-safe SQL               (the guarantees live here,
            │       • root at the metric's grain         no LLM involved)
            │       • child→parent joins only (no fan-out)
            │       • SCD-2 validity window injected
            │       • metric aggregated exactly once
            ▼
   execute.py     read-only DuckDB, dry-run, audit log
            │
            ▼
   result + audit record {question, intent, sql, rows, latency, repairs}
```

The model touches exactly one boundary: natural language → typed `Intent`. It never
sees or writes SQL. Every correctness guarantee is deterministic Python, which is
why it can be unit-tested without a model.

## The guarantees (each proven in `tests/test_compile.py`, no LLM)

- **Fan-out safe** — every query is rooted at the metric's grain and reaches
  dimensions only by following declared many-to-one (child→parent) edges, so a grain
  row never multiplies before aggregation.
- **Correct SCD-2 row** — a temporal edge always emits
  `as_of >= valid_from AND as_of < valid_to`, so exactly the version valid at the
  event date is joined.
- **No re-aggregation** — the metric is aggregated once, at its own grain; an `avg`
  metric can never be averaged again over a fanned-out rowset.
- **Refuse, don't guess** — a question needing a table unreachable in the parent
  direction, or a metric/dimension not in the registry, is refused.

## Quickstart

```bash
git clone https://github.com/HarshikaReddyUppula/semantic-sql.git
cd semantic-sql
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# 1. compile + run an intent — NO API key needed
python -m semantic_sql.cli sql revenue --by region
python -m semantic_sql.cli metrics

# 2. the head-to-head eval (real numbers, NO API key)
python -m evals.run
python -m evals.report

# 3. run the tests (deterministic, NO API key)
pytest

# 4. natural language — needs an API key
cp .env.example .env   # add ANTHROPIC_API_KEY
python -m semantic_sql.cli ask "revenue by customer segment"

# 5. the UI
pip install -e ".[ui]"
streamlit run app.py
```

## The metric registry

A metric is authored once, correctly, with an explicit grain. Join edges are
declared so the compiler knows where fan-out lives. See `demo/registry.yaml`:

```yaml
metrics:
  avg_order_value:
    expr: "orders.o_totalprice"
    agg: avg
    grain: orders        # lives at order grain; never re-averaged per line item

joins:
  - left: orders
    right: customer_segment_history
    predicate: "orders.o_custkey = customer_segment_history.c_custkey"
    temporal:            # SCD-2: pick the segment valid as of the order date
      as_of: "orders.o_orderdate"
      valid_from: "valid_from"
      valid_to: "valid_to"
```

The demo warehouse is TPC-H (generated by DuckDB's `tpch` extension, so the numbers
are fully reproducible) plus a small synthesized SCD-2 customer-segment dimension so
the wrong-SCD-row guarantee has a real, runnable home.

## Project layout

```
semantic_sql/
  registry.py   metric registry + join graph (load/validate)
  intent.py     the typed Intent the LLM may emit
  extract.py    NL → Intent via Anthropic tool use (enum-constrained)
  compile.py    Intent → join-safe SQL (the guarantees)
  compare.py    canonical result comparison (the eval oracle)
  execute.py    read-only DuckDB executor + audit log
  repair.py     bounded repair loop
  cli.py        `semantic-sql ask | sql | metrics`
demo/           TPC-H registry + SCD-2 fixture
evals/          head-to-head cases, runner, reporter
tests/          40 deterministic tests; test_compile.py is the by-construction proof
app.py          Streamlit demo
```

## License

MIT
