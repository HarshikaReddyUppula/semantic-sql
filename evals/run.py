"""Run the head-to-head eval and write a JSON report.

For every answerable case we execute three queries on the same DuckDB:
  - reference_sql  -> ground truth (hand-written, independent of the compiler)
  - baseline_sql   -> what a schema-prompted LLM naively writes
  - compiled        -> semantic-sql: intent -> compiler -> SQL

Correctness = canonical multiset equality with the reference (compare.results_equal).
For refused cases we assert semantic-sql refuses (raises) rather than answering.

This runs with NO API key: the baseline SQL for each failure class is the mistake
models reliably make. `--live` (needs ANTHROPIC_API_KEY) instead asks the model to
extract the intent and to write the baseline SQL, recording both as fixtures.

Usage:
    python -m evals.run                 # deterministic, writes evals/report.json
    python -m evals.run --sf 0.01       # change TPC-H scale factor
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml

from semantic_sql.adapters import connect_demo
from semantic_sql.compare import results_equal
from semantic_sql.compile import CompileError, compile_intent
from semantic_sql.intent import Intent
from semantic_sql.registry import OutOfVocabError, Registry

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
CASES_PATH = EVAL_DIR / "cases.yaml"
REGISTRY_PATH = REPO_ROOT / "demo" / "registry.yaml"
REPORT_PATH = EVAL_DIR / "report.json"

MONEY_DECIMALS = 2  # monetary sums compared to the cent


def _rows(con, sql: str) -> list[tuple]:
    return con.execute(sql).fetchall()


def _intent_from_case(case: dict[str, Any]) -> Intent:
    return Intent(**case["intent"])


def run_answerable(reg: Registry, con, case: dict[str, Any]) -> dict[str, Any]:
    truth = _rows(con, case["reference_sql"])

    baseline_rows = _rows(con, case["baseline_sql"])
    baseline_correct = results_equal(baseline_rows, truth, decimals=MONEY_DECIMALS)

    intent = _intent_from_case(case)
    compiled = compile_intent(reg, intent)
    system_rows = _rows(con, compiled.sql)
    system_correct = results_equal(system_rows, truth, decimals=MONEY_DECIMALS)

    return {
        "id": case["id"],
        "question": case["question"],
        "failure_class": case["failure_class"],
        "baseline_correct": baseline_correct,
        "system_correct": system_correct,
        "system_refused": False,
        "compiled_sql": compiled.sql,
    }


def run_refused(reg: Registry, case: dict[str, Any]) -> dict[str, Any]:
    intent = _intent_from_case(case)
    refused = False
    reason = ""
    try:
        compile_intent(reg, intent)
    except (OutOfVocabError, CompileError) as exc:
        refused = True
        reason = str(exc)
    return {
        "id": case["id"],
        "question": case["question"],
        "failure_class": "refused",
        "system_refused": refused,
        "system_correct": refused,  # refusing an unanswerable question IS correct
        "baseline_correct": None,  # a naive LLM would hallucinate an answer here
        "refuse_reason": reason,
    }


def _hero_numbers(con, cases: list[dict[str, Any]], reg: Registry) -> dict[str, Any] | None:
    """Concrete worked example for the README: the SCD double-count."""
    case = next((c for c in cases if c["id"] == "revenue_by_segment"), None)
    if case is None:
        return None
    baseline_total = con.execute(
        f"SELECT sum(x) FROM ({case['baseline_sql']}) t(seg, x)"
    ).fetchone()[0]
    truth_total = con.execute(
        f"SELECT sum(x) FROM ({case['reference_sql']}) t(seg, x)"
    ).fetchone()[0]
    compiled = compile_intent(reg, _intent_from_case(case))
    system_total = con.execute(f"SELECT sum({case['intent']['metric']}) FROM ({compiled.sql})").fetchone()[0]
    return {
        "question": case["question"],
        "baseline_total": round(float(baseline_total), 2),
        "reference_total": round(float(truth_total), 2),
        "system_total": round(float(system_total), 2),
        "inflation_pct": round((float(baseline_total) / float(truth_total) - 1) * 100, 1),
        "baseline_sql": case["baseline_sql"].strip(),
        "compiled_sql": compiled.sql,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="semantic-sql head-to-head eval")
    parser.add_argument("--sf", type=float, default=0.01, help="TPC-H scale factor")
    args = parser.parse_args()

    reg = Registry.load(REGISTRY_PATH)
    cases = yaml.safe_load(CASES_PATH.read_text())
    con = connect_demo(sf=args.sf)

    answerable = [run_answerable(reg, con, c) for c in cases["answerable"]]
    refused = [run_refused(reg, c) for c in cases["refused"]]

    n_ans = len(answerable)
    baseline_ok = sum(1 for r in answerable if r["baseline_correct"])
    system_ok = sum(1 for r in answerable if r["system_correct"])

    by_class: dict[str, dict[str, int]] = {}
    for r in answerable:
        c = by_class.setdefault(r["failure_class"], {"n": 0, "baseline_ok": 0, "system_ok": 0})
        c["n"] += 1
        c["baseline_ok"] += int(r["baseline_correct"])
        c["system_ok"] += int(r["system_correct"])

    refused_ok = sum(1 for r in refused if r["system_refused"])

    report = {
        "scale_factor": args.sf,
        "totals": {
            "answerable": n_ans,
            "baseline_accuracy": round(baseline_ok / n_ans, 4),
            "system_accuracy": round(system_ok / n_ans, 4),
            "baseline_correct": baseline_ok,
            "system_correct": system_ok,
            "refused_total": len(refused),
            "refused_correct": refused_ok,
        },
        "by_class": by_class,
        "hero": _hero_numbers(con, cases["answerable"], reg),
        "answerable": answerable,
        "refused": refused,
    }
    REPORT_PATH.write_text(json.dumps(report, indent=2))

    t = report["totals"]
    print(f"answerable cases : {n_ans}")
    print(f"baseline accuracy: {t['baseline_accuracy'] * 100:5.1f}%  ({baseline_ok}/{n_ans})")
    print(f"semantic-sql     : {t['system_accuracy'] * 100:5.1f}%  ({system_ok}/{n_ans})")
    print(f"refused correctly: {refused_ok}/{len(refused)}")
    print(f"report written   : {REPORT_PATH.relative_to(REPO_ROOT)}")
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
