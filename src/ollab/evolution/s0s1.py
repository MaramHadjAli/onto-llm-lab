"""S0 and S1 of docs/evolution.md (sections Treatments, Execution, Validation timeout).

S0 validates every stored graph of the ontology against ``O'`` (HermiT with the validation
timeout, then SHACL with ``build_shapes(O')``). It is the ground truth. S1 flags a unit when its
signature meets the signature of the change, with no validator. S1 is then scored against S0 from
the S0 per-unit seconds, which is how the protocol defines it. No model is called here, and S2,
S2c, and S3 are not run.

Files, for the change ``<id>`` of ontology ``<o>`` under the output directory:

- ``<o>/<id>/validations.jsonl``: append-only. One line for the baseline run on ``O'`` and one for
  each unit validated. A line is flushed when written. This is the archive.
- ``<o>/<id>.json``: the complete change, written under a temporary name and renamed. A file that
  exists is a complete change.

A second execution skips a change whose file exists with the same ``changes.json`` and config
hashes. An interrupted change reads its archive and validates only the units that are not in it.
An archive line written under other hashes is refused: it is never mixed with the current run.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ollab.core.ontology import Ontology, load_ontology
from ollab.evolution import construct as construct_module
from ollab.evolution.candidates import _ancestor_map
from ollab.evolution.config import EvolutionConfig, resolve, sha256_file
from ollab.evolution.construct import Change, build_ontology
from ollab.evolution.definitions import (
    Induced,
    Sets,
    induced_set,
    make_sets,
    signature_of_graph,
)
from ollab.evolution.draw import to_change_from_record
from ollab.evolution.start import StartingState, StartUnit, load_starting_state
from ollab.kgen.generate import _axiom_iris
from ollab.kgen.shapes import build_shapes
from ollab.kgen.validate_owl import VALIDATION_TIMEOUT_ERROR, check_consistency
from ollab.kgen.validate_shacl import validate_shacl


class S0S1Error(RuntimeError):
    """An input is missing, stale, or mixed with another run."""


def change_signature(
    entry: Mapping[str, Any], original: Ontology, modified: Ontology
) -> frozenset[str]:
    """Named classes and properties of the changed axiom plus every asserted subclass.

    Subclasses are the transitive closure of the named ``SubClassOf`` axioms, read in ``O'`` for an
    added axiom and in ``O`` for a deleted one. Sub-properties are not added.
    """
    change = to_change_from_record(entry["axiom"])
    if change.type == "disjoint":
        assert change.classes is not None
        base = set(change.classes)
        reading = modified
    elif change.type == "functional":
        assert change.prop is not None
        base = {change.prop}
        reading = modified
    elif change.type == "range":
        assert change.prop is not None and change.range_class is not None
        base = {change.prop, change.range_class}
        reading = modified
    else:
        axiom = next(a for a in original.axioms() if a.axiom_id == change.axiom_id)
        base = _axiom_iris(axiom)
        reading = original
    ancestors = _ancestor_map(reading.axioms())
    below = {cls for cls, above in ancestors.items() if above & base}
    return frozenset(base | below)


def score_s1(units: list[dict[str, Any]], s1_elapsed_s: float) -> dict[str, Any]:
    """Score S1 against S0 for one change, with the formulas of Metrics, item 2.

    ``F`` is the flagged units and ``V`` the invalidated ones. A unit with a null status is out of
    both sets. Recall is ``|F n V| / |V|`` (null when ``V`` is empty), precision ``|F n V| / |F|``
    (null when ``F`` is empty). Seconds saved is the sum of the S0 ``validate_elapsed_s`` of every
    unflagged unit minus the seconds that S1 took to compute the signatures.
    """
    known = [u for u in units if u["invalidated"] is not None]
    flagged = {u["target_class"] for u in known if u["flagged"]}
    invalid = {u["target_class"] for u in known if u["invalidated"]}
    both = flagged & invalid
    unflagged = sum(u["validate_elapsed_s"] for u in units if not u["flagged"])
    return {
        "n_flagged": len(flagged),
        "n_invalidated": len(invalid),
        "n_flagged_and_invalidated": len(both),
        "n_null_status": len(units) - len(known),
        "recall": len(both) / len(invalid) if invalid else None,
        "precision": len(both) / len(flagged) if flagged else None,
        "missed": sorted(invalid - flagged),
        "false_flags": sorted(flagged - invalid),
        "s0_unflagged_validate_s": unflagged,
        "s1_elapsed_s": s1_elapsed_s,
        "validation_s_saved": unflagged - s1_elapsed_s,
    }


class ChangeArchive:
    """Append-only ``validations.jsonl`` of one change. It is never emptied."""

    def __init__(self, path: Path, change_id: str, changes_sha: str, config_sha: str) -> None:
        self.path = path
        self.header = {
            "change_id": change_id,
            "changes_sha256": changes_sha,
            "config_sha256": config_sha,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        self.baseline: dict[str, Any] | None = None
        self.units: dict[str, dict[str, Any]] = {}
        self._read()

    def _read(self) -> None:
        if not self.path.is_file():
            return
        text = self.path.read_text(encoding="utf-8")
        lines = text.split("\n")
        # The last element is "" after a final newline, or a line cut by a crash.
        for line in lines[:-1]:
            if not line.strip():
                continue
            row = json.loads(line)
            for key, value in self.header.items():
                if row.get(key) != value:
                    raise S0S1Error(
                        f"{self.path}: a line was written with {key}={row.get(key)!r}, "
                        f"this run has {value!r}; move the folder away to start the change again"
                    )
            if row["kind"] == "baseline":
                self.baseline = row["report"]
            else:
                self.units[row["target_class"]] = row["report"]
        if text and not text.endswith("\n"):
            # A cut final line is dropped from the read and ended so the next append is clean.
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write("\n")

    def append(self, kind: str, report: dict[str, Any], target_class: str | None = None) -> None:
        row = {**self.header, "kind": kind, "report": report}
        if target_class is not None:
            row["target_class"] = target_class
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())


def _stored_sets(unit: StartUnit, state: StartingState) -> Sets:
    return make_sets(
        consistent=unit.stored.consistent,
        error=unit.stored.error,
        unsatisfiable_classes=unit.stored.unsatisfiable_classes,
        messages=unit.stored.messages,
        baseline_consistent=state.baseline_consistent,
        baseline_unsatisfiable=state.baseline_unsatisfiable_classes,
    )


def _sets_dump(item: Sets) -> dict[str, Any]:
    return json.loads(item.model_dump_json())


def run_change(
    entry: Mapping[str, Any],
    state: StartingState,
    source: Path,
    config: EvolutionConfig,
    *,
    archive_dir: Path,
    final_path: Path,
    hashes: Mapping[str, Any],
    check: Callable[..., Any],
    shacl: Callable[..., Any],
    build: Callable[..., Any] = build_ontology,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run S0 and S1 for one change and write its file. Resumes from the archive."""
    say = log or (lambda _text: None)
    started = time.perf_counter()
    change: Change = to_change_from_record(entry["axiom"])
    archive = ChangeArchive(
        archive_dir / "validations.jsonl",
        entry["id"],
        hashes["changes_sha256"],
        hashes["config_sha256"],
    )
    with tempfile.TemporaryDirectory(prefix="ollab-s0-", ignore_cleanup_errors=True) as tmp:
        built = build(source, Path(tmp), change)
        prime = load_ontology(built.path)
        shapes = build_shapes(prime).graph

        if archive.baseline is None:
            say(f"{entry['id']}: baseline on O'")
            begin = time.perf_counter()
            report = check(built.path, timeout_s=config.validation_timeout_s)
            archive.baseline = {
                "consistent": report.consistent,
                "error": report.error,
                "unsatisfiable_classes": sorted(report.unsatisfiable_classes),
                "elapsed_s": time.perf_counter() - begin,
            }
            archive.append("baseline", archive.baseline)
        baseline = archive.baseline
        assert baseline is not None

        resumed: set[str] = set()
        for index, unit in enumerate(state.units, start=1):
            if unit.target_class in archive.units:
                resumed.add(unit.target_class)
                continue
            say(f"{entry['id']}: unit {index}/{len(state.units)} {unit.target_class}")
            begin = time.perf_counter()
            report = check(built.path, unit.turtle, timeout_s=config.validation_timeout_s)
            middle = time.perf_counter()
            _conforms, found = shacl(built.path, unit.turtle, shapes)
            end = time.perf_counter()
            archive.units[unit.target_class] = _unit_report(report, found, begin, middle, end)
            archive.append("unit", archive.units[unit.target_class], unit.target_class)

        # S1: signatures only. The ontology read for the subclass closure counts as S1 time.
        begin = time.perf_counter()
        original = load_ontology(source)
        signature = change_signature(entry, original, prime)
        change_s = time.perf_counter() - begin

    units_out: list[dict[str, Any]] = []
    s1_units: list[dict[str, Any]] = []
    s1_total = change_s
    for unit in state.units:
        report = archive.units[unit.target_class]
        old = _stored_sets(unit, state)
        new = make_sets(
            consistent=report["consistent"],
            error=report["error"],
            unsatisfiable_classes=report["unsatisfiable_classes"],
            messages=report["messages"],
            baseline_consistent=baseline["consistent"],
            baseline_unsatisfiable=baseline["unsatisfiable_classes"],
        )
        induced = induced_set(old, new)
        begin = time.perf_counter()
        names = signature_of_graph(unit.graph())
        shared = sorted(names & signature)
        sig_s = time.perf_counter() - begin
        s1_total += sig_s
        flagged = bool(shared)
        units_out.append(
            _unit_entry(unit, old, new, induced, report, flagged, unit.target_class in resumed)
        )
        s1_units.append(
            {
                "target_class": unit.target_class,
                "flagged": flagged,
                "shared_names": shared,
                "signature_elapsed_s": sig_s,
            }
        )
    scored = score_s1(
        [
            {
                "target_class": u["target_class"],
                "invalidated": u["invalidated"],
                "flagged": u["flagged"],
                "validate_elapsed_s": u["validate_elapsed_s"],
            }
            for u in units_out
        ],
        s1_total,
    )
    document = {
        "change": dict(entry),
        "hashes": dict(hashes),
        "validation_timeout_s": config.validation_timeout_s,
        "concurrent_activity": config.concurrent_activity,
        "ontology_sha256": sha256_file(source),
        "n_units": state.n_units,
        "n_units_validated": len(state.units),
        "n_excluded": state.n_excluded,
        "excluded": [item.model_dump() for item in state.excluded],
        "s0": {
            "baseline_Oprime": baseline,
            "baseline_O": {
                "consistent": state.baseline_consistent,
                "unsatisfiable_classes": list(state.baseline_unsatisfiable_classes),
            },
            "units": units_out,
            "summary": _s0_summary(units_out, baseline),
        },
        "s1": {
            "change_signature": sorted(signature),
            "change_signature_elapsed_s": change_s,
            "units": s1_units,
            "total_elapsed_s": s1_total,
            "scored_against_s0": scored,
        },
        "n_resumed_units": len(resumed),
        "elapsed_s_this_execution": time.perf_counter() - started,
    }
    final_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = final_path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, final_path)
    return document


def _unit_report(
    report: Any, found: Any, begin: float, middle: float, end: float
) -> dict[str, Any]:
    return {
        "consistent": report.consistent,
        "error": report.error,
        "unsatisfiable_classes": sorted(report.unsatisfiable_classes),
        "messages": sorted({row.message for row in found}),
        "n_violations": len(found),
        "hermit_elapsed_s": middle - begin,
        "shacl_elapsed_s": end - middle,
        "validate_elapsed_s": end - begin,
    }


def _unit_entry(
    unit: StartUnit,
    old: Sets,
    new: Sets,
    induced: Induced,
    report: Mapping[str, Any],
    flagged: bool,
    resumed: bool,
) -> dict[str, Any]:
    return {
        "target_class": unit.target_class,
        "against_O": _sets_dump(old),
        "against_Oprime": _sets_dump(new),
        "n_violations_Oprime": report["n_violations"],
        "induced": json.loads(induced.model_dump_json()),
        "invalidated": induced.invalidated,
        "status_reason": induced.status_reason,
        "inconsistent_O": induced.inconsistent_O,
        "flagged": flagged,
        "hermit_elapsed_s": report["hermit_elapsed_s"],
        "shacl_elapsed_s": report["shacl_elapsed_s"],
        "validate_elapsed_s": report["validate_elapsed_s"],
        "resumed": resumed,
    }


def _s0_summary(units: list[dict[str, Any]], baseline: Mapping[str, Any]) -> dict[str, Any]:
    timeouts = [
        u["target_class"] for u in units if u["against_Oprime"]["error"] == VALIDATION_TIMEOUT_ERROR
    ]
    null = [u for u in units if u["invalidated"] is None]
    return {
        "n_invalidated": sum(1 for u in units if u["invalidated"] is True),
        "n_not_invalidated": sum(1 for u in units if u["invalidated"] is False),
        "n_status_null": len(null),
        "status_null": [
            {"target_class": u["target_class"], "reason": u["status_reason"]} for u in null
        ],
        "n_timeout_Oprime": len(timeouts),
        "timeout_Oprime": timeouts,
        "n_inconsistent_O": sum(1 for u in units if u["inconsistent_O"]),
        "inconsistent_O": [u["target_class"] for u in units if u["inconsistent_O"]],
        "n_induced_violations": sum(u["induced"]["size"] for u in units),
        "validate_elapsed_s_total": sum(u["validate_elapsed_s"] for u in units),
        "baseline_Oprime_elapsed_s": baseline["elapsed_s"],
    }


def check_inputs(config: EvolutionConfig, changes_path: Path, cwd: Path | None) -> dict[str, Any]:
    """Read ``changes.json`` and the lock. Refuse when the lock did not pass or is stale."""
    if not changes_path.is_file():
        raise S0S1Error(f"missing {changes_path}: run `ollab evolution changes` first")
    lock_path = resolve(config.output, cwd) / "lock.json"
    if not lock_path.is_file():
        raise S0S1Error(f"missing {lock_path}")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if lock.get("passed") is not True:
        raise S0S1Error("the lock did not pass: no S0 is run")
    script = sha256_file(Path(construct_module.__file__))
    if lock.get("construction_script_sha256") != script:
        raise S0S1Error(
            "the construction script changed since the lock: run `ollab evolution lock` again"
        )
    if lock.get("validation_timeout_s") != config.validation_timeout_s:
        raise S0S1Error("the lock was run with another validation_timeout_s")
    return {"lock_sha256": sha256_file(lock_path), "lock_passed": True}


def run_s0s1(
    config: EvolutionConfig,
    *,
    config_path: Path,
    cwd: Path | None = None,
    changes_path: Path | None = None,
    output: Path | None = None,
    only: tuple[str, ...] = (),
    load: Callable[..., StartingState] | None = None,
    check: Callable[..., Any] | None = None,
    shacl: Callable[..., Any] | None = None,
    build: Callable[..., Any] = build_ontology,
    log: Callable[[str], None] | None = None,
) -> list[tuple[str, str, Path]]:
    """Run S0 and S1 for each change of ``changes.json``, in the order of the file.

    Returns ``(change_id, "run" | "skipped", path)``. ``output`` replaces ``config.output`` for the
    files written. ``only`` restricts the run to those change ids (the file order is kept).
    """
    load = load or load_starting_state
    check = check or check_consistency
    shacl = shacl or validate_shacl
    say = log or (lambda _text: None)
    changes_path = changes_path or resolve(config.output, cwd) / "changes.json"
    lock = check_inputs(config, changes_path, cwd)
    document = json.loads(changes_path.read_text(encoding="utf-8"))
    entries = document["changes"]
    unknown = set(only) - {e["id"] for e in entries}
    if unknown:
        raise S0S1Error(f"unknown change ids: {sorted(unknown)}")
    if only:
        entries = [e for e in entries if e["id"] in set(only)]
    destination = resolve(output or config.output, cwd)
    hashes = {
        "changes_sha256": sha256_file(changes_path),
        "config_sha256": sha256_file(config_path),
        "lock_sha256": lock["lock_sha256"],
        "lock_passed": lock["lock_passed"],
        "protocol_sha256_at_draw": document.get("protocol_sha256"),
        "candidates_sha256_at_draw": document.get("candidates_sha256"),
    }
    sources = {Path(p).stem: resolve(Path(p), cwd) for p in config.ontologies}
    states: dict[str, StartingState] = {}
    done: list[tuple[str, str, Path]] = []
    for entry in entries:
        name = entry["ontology"]
        source = sources[name]
        if name not in states:
            states[name] = load(config, source, cwd=cwd)
        final_path = destination / name / f"{entry['id']}.json"
        if final_path.is_file():
            existing = json.loads(final_path.read_text(encoding="utf-8"))["hashes"]
            if all(existing.get(k) == hashes[k] for k in ("changes_sha256", "config_sha256")):
                say(f"{entry['id']}: already complete, skipped")
                done.append((entry["id"], "skipped", final_path))
                continue
        say(f"{entry['id']}: k={entry['k']}")
        run_change(
            entry,
            states[name],
            source,
            config,
            archive_dir=destination / name / entry["id"],
            final_path=final_path,
            hashes=hashes,
            check=check,
            shacl=shacl,
            build=build,
            log=say,
        )
        done.append((entry["id"], "run", final_path))
    return done
