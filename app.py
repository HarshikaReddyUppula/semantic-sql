"""Minimal Streamlit demo for semantic-sql.

    streamlit run app.py

Type a question, watch it resolve to a typed intent, see the compiled join-safe
SQL, the result, and the audit record. Out-of-registry questions are refused
rather than answered. Requires ANTHROPIC_API_KEY for the natural-language box;
the dropdown path compiles without any LLM.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from semantic_sql.adapters import connect_demo
from semantic_sql.compile import compile_intent
from semantic_sql.execute import Executor
from semantic_sql.intent import Intent
from semantic_sql.registry import OutOfVocabError, Registry

REGISTRY_PATH = Path(__file__).resolve().parent / "demo" / "registry.yaml"


@st.cache_resource
def _load():
    load_dotenv()
    reg = Registry.load(REGISTRY_PATH)
    con = connect_demo()
    return reg, Executor(con)


def main() -> None:
    st.set_page_config(page_title="semantic-sql", layout="wide")
    st.title("semantic-sql")
    st.caption(
        "Governed text-to-SQL. The LLM picks a metric from the registry; the compiler "
        "guarantees join-safe SQL. Fan-out, wrong-SCD-row and re-averaged-metric errors "
        "are impossible by construction."
    )
    reg, executor = _load()

    mode = st.radio("Input", ["Pick a metric (no LLM)", "Ask in English (needs API key)"])

    intent: Intent | None = None
    if mode.startswith("Pick"):
        metric = st.selectbox("Metric", sorted(reg.metrics))
        dims = st.multiselect("Group by", sorted(reg.dimensions))
        if st.button("Run"):
            intent = Intent(metric=metric, group_by=dims)
    else:
        question = st.text_input("Question", "Revenue by customer segment?")
        if st.button("Run") and question:
            from semantic_sql.extract import extract

            intent = extract(question, reg)

    if intent is None:
        return

    st.subheader("Typed intent")
    st.json(intent.model_dump(exclude_none=True))

    try:
        compiled = compile_intent(reg, intent)
    except OutOfVocabError as exc:
        st.warning(f"Refused (out of registry vocabulary): {exc}")
        return

    st.subheader("Compiled SQL")
    st.code(compiled.sql, language="sql")

    result = executor.run(compiled.sql, intent=intent.model_dump())
    st.subheader("Result")
    st.dataframe({col: [r[i] for r in result.rows] for i, col in enumerate(result.columns)})

    a = result.audit
    st.subheader("Audit log")
    st.json(
        {
            "row_count": a.row_count,
            "latency_ms": a.latency_ms,
            "repair_attempts": a.repair_attempts,
            "sql": a.sql,
        }
    )


if __name__ == "__main__":
    main()
