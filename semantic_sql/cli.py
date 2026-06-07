"""semantic-sql command line interface.

    semantic-sql ask "revenue by region"        # needs ANTHROPIC_API_KEY
    semantic-sql metrics                          # list the registry vocabulary
    semantic-sql sql --metric revenue --by region # compile without any LLM

`ask` resolves the question to an intent with the LLM, then compiles and runs it.
`sql` skips the LLM entirely: you hand it an intent, it compiles and runs. Both
print the compiled SQL and an audit line, so the path from question to numbers is
always visible.
"""

from __future__ import annotations

from pathlib import Path

import typer
from dotenv import load_dotenv

from semantic_sql.compile import compile_intent
from semantic_sql.execute import Executor
from semantic_sql.intent import Intent
from semantic_sql.registry import OutOfVocabError, Registry

app = typer.Typer(add_completion=False, help="Governed text-to-SQL over a metric registry.")

DEFAULT_REGISTRY = Path(__file__).resolve().parent.parent / "demo" / "registry.yaml"


def _load(registry_path: Path):
    from semantic_sql.adapters import connect_demo

    reg = Registry.load(registry_path)
    con = connect_demo()
    return reg, Executor(con)


def _render(reg: Registry, executor: Executor, intent: Intent, question: str | None) -> None:
    try:
        compiled = compile_intent(reg, intent)
    except OutOfVocabError as exc:
        typer.secho(f"Refused: {exc}", fg=typer.colors.YELLOW)
        raise typer.Exit(code=2) from None
    typer.secho("\nCompiled SQL", fg=typer.colors.CYAN, bold=True)
    typer.echo(compiled.sql)
    result = executor.run(compiled.sql, question=question, intent=intent.model_dump())
    typer.secho("\nResult", fg=typer.colors.GREEN, bold=True)
    typer.echo("  " + " | ".join(result.columns))
    for row in result.rows[:50]:
        typer.echo("  " + " | ".join(str(v) for v in row))
    a = result.audit
    typer.secho(
        f"\naudit: rows={a.row_count} latency_ms={a.latency_ms} repair_attempts={a.repair_attempts}",
        fg=typer.colors.BRIGHT_BLACK,
    )


@app.command()
def metrics(registry: Path = DEFAULT_REGISTRY) -> None:
    """List the metrics and dimensions the registry can answer."""
    reg = Registry.load(registry)
    typer.secho("Metrics:", bold=True)
    for name, m in sorted(reg.metrics.items()):
        typer.echo(f"  {name:18s} {m.agg:14s} {m.description}")
    typer.secho("Dimensions:", bold=True)
    for name, d in sorted(reg.dimensions.items()):
        typer.echo(f"  {name:18s} {d.description}")


@app.command()
def ask(question: str, registry: Path = DEFAULT_REGISTRY) -> None:
    """Answer a natural-language question (requires ANTHROPIC_API_KEY)."""
    load_dotenv()
    from semantic_sql.extract import extract

    reg, executor = _load(registry)
    intent = extract(question, reg)
    typer.secho(f"Intent: {intent.model_dump_json()}", fg=typer.colors.MAGENTA)
    _render(reg, executor, intent, question)


@app.command()
def sql(
    metric: str,
    by: list[str] = typer.Option(None, "--by", help="dimension(s) to group by"),
    registry: Path = DEFAULT_REGISTRY,
) -> None:
    """Compile and run an intent directly, no LLM involved."""
    reg, executor = _load(registry)
    intent = Intent(metric=metric, group_by=list(by or []))
    _render(reg, executor, intent, None)


if __name__ == "__main__":
    app()
