"""The lock before any run (docs/evolution.md, Lock before any run, step 1).

``O`` is rewritten by the constructor with no change. The stored graphs are
validated against that file with the Phase 2 code, shapes built from the
rewritten ontology, and the config's ``validation_timeout_s``. The result is
compared exactly with the validation stored in ``results/kgen_main``. One
difference fails the lock.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from ollab.core.ontology import load_ontology
from ollab.evolution import construct as construct_module
from ollab.evolution.config import EvolutionConfig, resolve, sha256_file
from ollab.evolution.construct import build_ontology
from ollab.evolution.start import StartingState, StoredValidation, load_starting_state
from ollab.kgen.shapes import build_shapes
from ollab.kgen.validate_owl import ConsistencyReport, check_consistency
from ollab.kgen.validate_shacl import validate_shacl


class Difference(BaseModel):
    """One value that the rewritten ontology did not reproduce."""

    model_config = ConfigDict(frozen=True)

    target_class: str | None
    field: str
    stored: Any
    observed: Any


class OntologyLock(BaseModel):
    """The lock result for one ontology."""

    model_config = ConfigDict(frozen=True)

    ontology: str
    rewritten: str
    n_units: int
    n_compared: int
    n_excluded: int
    excluded: tuple[dict[str, str], ...]
    differences: tuple[Difference, ...]
    elapsed_s: float


class LockResult(BaseModel):
    """The content of ``lock.json``."""

    model_config = ConfigDict(frozen=True)

    passed: bool
    validation_timeout_s: float
    config_sha256: str | None
    protocol_sha256: str | None
    construction_script_sha256: str
    ontologies: tuple[OntologyLock, ...]


def compare_baseline(state: StartingState, report: ConsistencyReport) -> list[Difference]:
    """Compare the ontology-only HermiT run with the stored baseline."""
    found: list[Difference] = []
    if report.consistent != state.baseline_consistent:
        found.append(
            Difference(
                target_class=None,
                field="baseline_consistent",
                stored=state.baseline_consistent,
                observed={"consistent": report.consistent, "error": report.error},
            )
        )
    stored = state.baseline_unsatisfiable_classes
    observed = tuple(sorted(report.unsatisfiable_classes))
    if observed != stored:
        found.append(
            Difference(
                target_class=None,
                field="baseline_unsatisfiable_classes",
                stored=list(stored),
                observed=list(observed),
            )
        )
    return found


def compare_unit(
    target_class: str,
    stored: StoredValidation,
    report: ConsistencyReport,
    messages: frozenset[str],
) -> list[Difference]:
    """Compare one unit. A stored ``consistent`` of null is compared on SHACL messages only."""
    found: list[Difference] = []
    if stored.consistent is not None:
        if report.consistent != stored.consistent:
            found.append(
                Difference(
                    target_class=target_class,
                    field="consistent",
                    stored=stored.consistent,
                    observed={"consistent": report.consistent, "error": report.error},
                )
            )
        else:
            observed = tuple(sorted(report.unsatisfiable_classes))
            if observed != stored.unsatisfiable_classes:
                found.append(
                    Difference(
                        target_class=target_class,
                        field="unsatisfiable_classes",
                        stored=list(stored.unsatisfiable_classes),
                        observed=list(observed),
                    )
                )
    if messages != frozenset(stored.messages):
        found.append(
            Difference(
                target_class=target_class,
                field="shacl_messages",
                stored=sorted(stored.messages),
                observed=sorted(messages),
            )
        )
    return found


def run_lock(
    config: EvolutionConfig,
    *,
    cwd: Path | None = None,
    config_path: Path | None = None,
    load: Callable[..., StartingState] | None = None,
    check: Callable[..., ConsistencyReport] | None = None,
    shacl: Callable[..., Any] | None = None,
    log: Callable[[str], None] | None = None,
) -> LockResult:
    """Run the round-trip lock over every ontology of the config.

    ``load``, ``check``, and ``shacl`` default to the Phase 2 code and exist
    so that the tests can replace them. They are looked up when called.
    """
    load = load or load_starting_state
    check = check or check_consistency
    shacl = shacl or validate_shacl
    say = log or (lambda _text: None)
    output = resolve(config.output, cwd)
    results: list[OntologyLock] = []
    for relative in config.ontologies:
        source = resolve(relative, cwd)
        state = load(config, source, cwd=cwd)
        say(f"{state.ontology}: rewriting the ontology with no change")
        built = build_ontology(source, output / "lock" / state.ontology)
        started = time.perf_counter()
        shapes = build_shapes(load_ontology(built.path)).graph
        differences = compare_baseline(
            state, check(built.path, timeout_s=config.validation_timeout_s)
        )
        for index, unit in enumerate(state.units, start=1):
            say(f"{state.ontology}: unit {index}/{len(state.units)} {unit.target_class}")
            report = check(built.path, unit.turtle, timeout_s=config.validation_timeout_s)
            _conforms, found = shacl(built.path, unit.turtle, shapes)
            messages = frozenset(row.message for row in found)
            differences.extend(compare_unit(unit.target_class, unit.stored, report, messages))
        results.append(
            OntologyLock(
                ontology=state.ontology,
                rewritten=str(built.path),
                n_units=state.n_units,
                n_compared=len(state.units),
                n_excluded=state.n_excluded,
                excluded=tuple(
                    {"target_class": item.target_class, "reason": item.reason}
                    for item in state.excluded
                ),
                differences=tuple(differences),
                elapsed_s=time.perf_counter() - started,
            )
        )
    protocol = _protocol_path(cwd)
    return LockResult(
        passed=not any(item.differences for item in results),
        validation_timeout_s=config.validation_timeout_s,
        config_sha256=None if config_path is None else sha256_file(config_path),
        protocol_sha256=None if protocol is None else sha256_file(protocol),
        construction_script_sha256=sha256_file(Path(construct_module.__file__)),
        ontologies=tuple(results),
    )


def _protocol_path(cwd: Path | None) -> Path | None:
    path = resolve(Path("docs/evolution.md"), cwd)
    return path if path.is_file() else None
