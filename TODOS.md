# Roadmap / deferred work

Captured during planning (CEO + adversarial review). Ordered by signal-per-effort.

## v1.1
- [ ] **Live eval mode** (`evals/run.py --live`): with `ANTHROPIC_API_KEY`, have a
  real model both extract the intent and write the baseline SQL, recording them as
  committed fixtures — so the head-to-head number is real-model output, not a
  representative baseline. **P2.**
- [ ] **External benchmark slice (Spider/BIRD)**: map a slice of a public
  text-to-SQL benchmark into a registry and report execution accuracy on it, so the
  headline number is externally sourced, not author-authored. **P2.**
- [ ] **my-life-in-data lakehouse adapter**: run semantic-sql over an anonymized,
  committed extract of my own dbt lakehouse (never in CI, no credentials) as a
  real-data showcase. **P2.**

## v1.2+
- [ ] **PII / prompt-injection safety layer**: input-side injection screening +
  output-side PII redaction, benchmarked with p50/p99 latency and precision/recall.
  Showcases the GDPR / differential-privacy background. **P2.**
- [ ] **Extract the eval scorer into a standalone `evalforge` repo**: `compare.py`
  + the cases-as-data harness generalize beyond this project. **P2.**
- [ ] **Agentic clarifying-question mode**: when a question is ambiguous, ask a
  follow-up instead of refusing. v1 refuses-and-suggests. **P3.**
- [ ] **dbt MetricFlow / Cube adapter**: compile the same Intent against an existing
  semantic layer, proving the contract is portable. **P3.**
- [ ] **More warehouses**: Snowflake / BigQuery dialects behind the executor. **P3.**
- [ ] **Public Streamlit Community Cloud deploy** for a live README link. **P3.**
