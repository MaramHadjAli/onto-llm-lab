"""Command line for ontology loading and Track A generation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from ollab import __version__
from ollab.core.ontology import AxiomKind, load_ontology
from ollab.core.verbalize import verbalize

app = typer.Typer(help="Ontology-controlled LLM experiments.", no_args_is_help=True)
kgen_app = typer.Typer(help="Track A: ontology-guided generation.")
app.add_typer(kgen_app, name="kgen")
evolution_app = typer.Typer(help="Phase 3: maintenance after an ontology change.")
app.add_typer(evolution_app, name="evolution")


def main() -> None:
    """Console entry point."""
    app()


@app.command()
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)


@app.command()
def axioms(
    path: Annotated[Path, typer.Argument(help="Local OWL or RDF file.")],
    limit: Annotated[int, typer.Option(help="Maximum number of axioms to print.")] = 20,
    kind: Annotated[str | None, typer.Option(help="Keep only this axiom kind.")] = None,
) -> None:
    """Print verbalised axioms from a local ontology file."""
    ontology = load_ontology(path)
    labels = ontology.labels()
    rows = ontology.axioms()
    if kind is not None:
        allowed = {item.value for item in AxiomKind}
        if kind not in allowed:
            names = ", ".join(sorted(allowed))
            raise typer.BadParameter(f"kind must be one of: {names}")
        rows = tuple(row for row in rows if row.kind.value == kind)
    shown = rows if limit < 0 else rows[:limit]
    for row in shown:
        typer.echo(f"{row.kind.value}\t{row.axiom_id}\t{verbalize(row, labels)}")


@app.command()
def summary(
    path: Annotated[Path, typer.Argument(help="Local OWL or RDF file.")],
) -> None:
    """Print axiom and signature counts as JSON."""
    ontology = load_ontology(path)
    typer.echo(json.dumps(ontology.summary().model_dump(mode="json"), indent=2, sort_keys=True))


@kgen_app.command("run")
def kgen_run(
    config: Annotated[Path, typer.Option("--config", help="YAML experiment config.")],
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Print JSON and do not write a file.")
    ] = False,
    model: Annotated[
        str | None, typer.Option("--model", help="Override the model name in the config.")
    ] = None,
) -> None:
    """Generate individuals. Mock output cannot be written under results/."""
    from ollab.kgen.run import (
        SafetyError,
        dump_document,
        execute,
        execute_suite,
        load_config,
        write_output,
        write_suite,
    )

    loaded = load_config(config)
    if model is not None:
        loaded = loaded.model_copy(update={"model": model})
    try:
        if loaded.ontologies:
            documents, summary = execute_suite(loaded, dry_run=dry_run)
        else:
            documents, summary = None, None
            document = execute(loaded, dry_run=dry_run)
    except SafetyError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    if loaded.ontologies:
        assert documents is not None and summary is not None
        if dry_run:
            typer.echo(_suite_text(documents, summary))
            return
        destination = write_suite(loaded.output, documents, summary)
        typer.echo(f"wrote {destination}")
        return
    text = dump_document(document)
    if dry_run:
        typer.echo(text)
        return
    destination = write_output(loaded.output, document)
    typer.echo(f"wrote {destination}")


@kgen_app.command("recompute")
def kgen_recompute(
    source: Annotated[Path, typer.Option("--from", help="Archived raw_completions.jsonl.")],
    validation_timeout_s: Annotated[
        float | None,
        typer.Option("--validation-timeout-s", help="Stop a validation after this many seconds."),
    ] = None,
) -> None:
    """Rebuild parse, validation, and summary tables from an archive. No LLM call."""
    from ollab.kgen.recompute import recompute_archive
    from ollab.kgen.run import write_suite

    documents, summary = recompute_archive(source, validation_timeout_s=validation_timeout_s)
    destination = write_suite(source.parent, documents, summary)
    typer.echo(f"wrote {destination}")


@evolution_app.command("candidates")
def evolution_candidates(
    config: Annotated[Path, typer.Option("--config", help="YAML Phase 3 config.")],
    output: Annotated[
        Path | None, typer.Option("--output", help="Default: <output>/candidates.json.")
    ] = None,
) -> None:
    """Count the change candidates per ontology, stratum, and type. No HermiT, no SHACL."""
    from ollab.evolution.commands import run_candidates

    typer.echo(f"wrote {run_candidates(config, output)}")


@evolution_app.command("changes")
def evolution_changes(
    config: Annotated[Path, typer.Option("--config", help="YAML Phase 3 config.")],
    output: Annotated[
        Path | None, typer.Option("--output", help="Default: <output>/changes.json.")
    ] = None,
) -> None:
    """Draw the changes (docs/evolution.md) and write changes.json. HermiT on O' only."""
    from ollab.evolution.commands import run_changes

    typer.echo(f"wrote {run_changes(config, output, log=typer.echo)}")


@evolution_app.command("s0s1")
def evolution_s0s1(
    config: Annotated[Path, typer.Option("--config", help="YAML Phase 3 config.")],
    output: Annotated[
        Path | None, typer.Option("--output", help="Default: the config's output folder.")
    ] = None,
    changes: Annotated[
        Path | None, typer.Option("--changes", help="Default: <output>/changes.json.")
    ] = None,
    only: Annotated[
        list[str] | None,
        typer.Option("--only", help="Run only this change id. Repeat for several."),
    ] = None,
) -> None:
    """S0 (full revalidation under O') and S1 (signature detection), one file per change.

    Resumable: a finished change is skipped and an interrupted one keeps its archived units.
    No model is called, and no S2, S2c, or S3 is run.
    """
    from ollab.evolution.commands import run_s0s1_command

    done = run_s0s1_command(config, output, changes, tuple(only or ()), log=typer.echo)
    for change_id, status, path in done:
        typer.echo(f"{status}: {change_id} -> {path}")


@evolution_app.command("s2s3")
def evolution_s2s3(
    config: Annotated[Path, typer.Option("--config", help="YAML Phase 3 config.")],
    output: Annotated[
        Path | None, typer.Option("--output", help="Default: the config's output folder.")
    ] = None,
    changes: Annotated[
        Path | None, typer.Option("--changes", help="Default: <output>/changes.json.")
    ] = None,
    only: Annotated[
        list[str] | None,
        typer.Option("--only", help="Run only this change id. Repeat for several."),
    ] = None,
    cache_dir: Annotated[
        Path | None,
        typer.Option("--cache-dir", help="LLM cache folder. Default: LLM_CACHE_DIR or cache/llm."),
    ] = None,
    max_units: Annotated[
        int | None,
        typer.Option(
            "--max-units", min=1, help="Treat only the first N invalidated units (trial)."
        ),
    ] = None,
) -> None:
    """S2, S2c and S3 on the units that S0 invalidated, one file per change. Calls Ollama.

    The S0 files are read from the config's output folder. A change without an invalidated unit
    is skipped and recorded. Resumable: a finished change is skipped and an interrupted one keeps
    its archived calls and validations.
    """
    from ollab.evolution.commands import run_s2s3_command

    done = run_s2s3_command(
        config, output, changes, tuple(only or ()), cache_dir, max_units, log=typer.echo
    )
    for change_id, status, path in done:
        typer.echo(f"{status}: {change_id} -> {path}")


@evolution_app.command("lock")
def evolution_lock(
    config: Annotated[Path, typer.Option("--config", help="YAML Phase 3 config.")],
    output: Annotated[
        Path | None, typer.Option("--output", help="Default: <output>/lock.json.")
    ] = None,
) -> None:
    """Rewrite O with no change and compare the 60 stored validations. Exit 1 on a difference."""
    from ollab.evolution.commands import run_lock_command

    result, destination = run_lock_command(config, output, log=typer.echo)
    typer.echo(f"wrote {destination}")
    if not result.passed:
        typer.echo(
            "lock failed: the rewritten ontology does not reproduce the stored validation",
            err=True,
        )
        raise typer.Exit(code=1)


def _suite_text(documents, summary) -> str:
    payload = {
        "documents": [json.loads(item.model_dump_json()) for item in documents],
        "summary": summary,
    }
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"
