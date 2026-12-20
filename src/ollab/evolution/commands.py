"""Bodies of the ``ollab evolution`` commands."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ollab.core.ontology import load_ontology
from ollab.evolution.candidates import NEEDED, STRATA, _ancestor_map, compute_candidates
from ollab.evolution.config import EvolutionConfig, load_config, resolve, sha256_file
from ollab.evolution.draw import SEED, draw_ontology, make_acceptor
from ollab.evolution.lock import LockResult, run_lock
from ollab.evolution.start import StartingState, load_starting_state
from ollab.kgen.validate_owl import check_consistency


def candidates_document(
    config: EvolutionConfig,
    *,
    config_path: Path | None = None,
    cwd: Path | None = None,
    load: Callable[..., StartingState] | None = None,
) -> dict[str, Any]:
    """Count the candidates per ontology, stratum, and type. No validator is run."""
    load = load or load_starting_state
    protocol = resolve(Path("docs/evolution.md"), cwd)
    ontologies: dict[str, Any] = {}
    short: list[str] = []
    for relative in config.ontologies:
        source = resolve(relative, cwd)
        state = load(config, source, cwd=cwd)
        ontology = load_ontology(source)
        found = compute_candidates(ontology, [unit.graph() for unit in state.units])
        counts: dict[str, Any] = {}
        for stratum in STRATA:
            counts[stratum] = {}
            for kind, needed in NEEDED[stratum].items():
                entry: dict[str, Any] = {
                    "needed": needed,
                    "n_candidates": found.count(stratum, kind),
                }
                if kind == "disjoint":
                    entry["n_nested"] = found.nested_disjoint[stratum]
                if kind == "delete":
                    entry["by_kind"] = found.delete_by_kind
                if entry["n_candidates"] < needed:
                    short.append(f"{state.ontology}/{stratum}/{kind}")
                counts[stratum][kind] = entry
        ontologies[state.ontology] = {
            "candidates": counts,
            "excluded": [
                {"target_class": item.target_class, "reason": item.reason}
                for item in state.excluded
            ],
            "n_excluded": state.n_excluded,
            "n_present_classes": len(found.present_classes),
            "n_present_properties": len(found.present_properties),
            "n_units": state.n_units,
            "n_units_used": len(state.units),
            "ontology_sha256": sha256_file(source),
            "start_sha256": state.source_sha256,
        }
    return {
        "config_sha256": None if config_path is None else sha256_file(config_path),
        "notes": [
            "Counts are those of the candidate lists before any draw and before the "
            "acceptance filter. No validation result was read.",
            "A targeted count does not subtract the uniform changes of the same ontology, "
            "which are not drawn yet.",
            "n_nested counts disjoint pairs where one class is an asserted subclass of the "
            "other. The acceptance filter will reject them.",
        ],
        "ontologies": ontologies,
        "protocol_sha256": sha256_file(protocol) if protocol.is_file() else None,
        "short_lists": short,
    }


def run_candidates(config_path: Path, output: Path | None = None, cwd: Path | None = None) -> Path:
    """Write ``candidates.json`` (default: ``<config.output>/candidates.json``)."""
    config = load_config(config_path)
    document = candidates_document(config, config_path=config_path, cwd=cwd)
    destination = (
        resolve(output, cwd) if output else resolve(config.output, cwd) / "candidates.json"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return destination


def run_lock_command(
    config_path: Path,
    output: Path | None = None,
    cwd: Path | None = None,
    log: Callable[[str], None] | None = None,
) -> tuple[LockResult, Path]:
    """Run the lock and write ``lock.json`` (default: ``<config.output>/lock.json``)."""
    config = load_config(config_path)
    result = run_lock(config, cwd=cwd, config_path=config_path, log=log)
    destination = resolve(output, cwd) if output else resolve(config.output, cwd) / "lock.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(json.loads(result.model_dump_json()), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return result, destination


class ChangesError(RuntimeError):
    """The inputs of the draw are missing, stale, or do not match the protocol."""


def changes_document(
    config: EvolutionConfig,
    *,
    config_path: Path,
    cwd: Path | None = None,
    load: Callable[..., StartingState] | None = None,
    check: Callable[..., Any] | None = None,
    make_accept: Callable[..., Any] | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Draw the changes. Only the ontologies and the stored graphs' types are read.

    Refuses to run when ``lock.json`` is missing or failed, when ``candidates.json`` is missing,
    or when its counts differ from the lists recomputed now. No graph is validated and no
    validation result of a graph is read.
    """
    load = load or load_starting_state
    check = check or check_consistency
    make_accept = make_accept or make_acceptor
    say = log or (lambda _text: None)
    output = resolve(config.output, cwd)
    candidates_path = output / "candidates.json"
    lock_path = output / "lock.json"
    if not candidates_path.is_file():
        raise ChangesError(f"missing {candidates_path}: run `ollab evolution candidates` first")
    if not lock_path.is_file():
        raise ChangesError(f"missing {lock_path}: the lock must pass before any draw")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    if lock.get("passed") is not True:
        raise ChangesError("the lock did not pass: no draw is made")
    stored = json.loads(candidates_path.read_text(encoding="utf-8"))
    protocol = resolve(Path("docs/evolution.md"), cwd)

    scans: list[Any] = []
    baselines: dict[str, Any] = {}
    delete_by_ontology: dict[str, dict[str, str]] = {}
    for relative in config.ontologies:
        source = resolve(relative, cwd)
        state = load(config, source, cwd=cwd)
        ontology = load_ontology(source)
        found = compute_candidates(ontology, [unit.graph() for unit in state.units])
        _check_counts(state.ontology, found, stored)
        delete_kinds = {a.axiom_id: a.kind.value for a in ontology.axioms()}
        baseline = check(source, timeout_s=config.validation_timeout_s)
        if baseline.consistent is not True:
            raise ChangesError(f"{state.ontology}: HermiT on O gave {baseline.consistent}")
        base = frozenset(baseline.unsatisfiable_classes)
        baselines[state.ontology] = sorted(base)
        delete_by_ontology[state.ontology] = delete_kinds
        accept = make_accept(source, base, config.validation_timeout_s)
        say(f"{state.ontology}: drawing")
        scans.extend(
            draw_ontology(
                found,
                state.ontology,
                delete_kinds,
                accept,
                _ancestor_map(ontology.axioms()),
                say,
            )
        )

    changes: list[dict[str, Any]] = []
    for stratum in STRATA:
        for scan in scans:
            if scan.stratum != stratum:
                continue
            for item in scan.kept:
                digest = hashlib.sha256(
                    json.dumps([scan.ontology, scan.stratum, item.axiom], sort_keys=True).encode(
                        "utf-8"
                    )
                ).hexdigest()[:10]
                changes.append(
                    {
                        "id": f"{scan.ontology}-{stratum}-{scan.type}-{digest}",
                        "k": len(changes),
                        "ontology": scan.ontology,
                        "stratum": stratum,
                        "type": scan.type,
                        "sublist": scan.sublist,
                        "axiom": item.axiom,
                        "n_candidates": scan.n_candidates,
                        "n_candidates_before_exclusion": scan.n_candidates_before_exclusion,
                        "scan_index": item.scan_index,
                        "rejected_before": [
                            json.loads(r.model_dump_json()) for r in item.rejected_before
                        ],
                    }
                )
    return {
        "baseline_unsatisfiable_classes": baselines,
        "candidates_sha256": sha256_file(candidates_path),
        "changes": changes,
        "config_sha256": sha256_file(config_path),
        "lock_sha256": sha256_file(lock_path),
        "n_changes": len(changes),
        "notes": [
            "k counts the changes of the file from 0: uniform first (Pizza, then Wine), "
            "then targeted (Pizza, then Wine), in drawing order.",
            "rejected_before lists every candidate rejected earlier in the same scan.",
            "The acceptance filter ran HermiT on O' alone. No graph and no graph "
            "validation result was read.",
        ],
        "protocol_sha256": sha256_file(protocol) if protocol.is_file() else None,
        "scans": [json.loads(scan.model_dump_json()) | {"short": scan.short} for scan in scans],
        "seed": SEED,
        "validation_timeout_s": config.validation_timeout_s,
    }


def _check_counts(ontology: str, found: Any, stored: dict[str, Any]) -> None:
    entry = stored["ontologies"].get(ontology)
    if entry is None:
        raise ChangesError(f"{ontology} is not in candidates.json")
    for stratum in STRATA:
        for kind in NEEDED[stratum]:
            expected = entry["candidates"][stratum][kind]["n_candidates"]
            if found.count(stratum, kind) != expected:
                raise ChangesError(
                    f"{ontology}/{stratum}/{kind}: {found.count(stratum, kind)} candidates now, "
                    f"{expected} in candidates.json"
                )


def run_changes(
    config_path: Path,
    output: Path | None = None,
    cwd: Path | None = None,
    log: Callable[[str], None] | None = None,
) -> Path:
    """Write ``changes.json`` (default: ``<config.output>/changes.json``)."""
    config = load_config(config_path)
    document = changes_document(config, config_path=config_path, cwd=cwd, log=log)
    destination = resolve(output, cwd) if output else resolve(config.output, cwd) / "changes.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return destination


def run_s0s1_command(
    config_path: Path,
    output: Path | None = None,
    changes: Path | None = None,
    only: tuple[str, ...] = (),
    cwd: Path | None = None,
    log: Callable[[str], None] | None = None,
) -> list[tuple[str, str, Path]]:
    """S0 and S1 for each change of ``changes.json`` (default: ``<config.output>/changes.json``)."""
    from ollab.evolution.s0s1 import run_s0s1

    config = load_config(config_path)
    return run_s0s1(
        config,
        config_path=config_path,
        cwd=cwd,
        changes_path=changes,
        output=output,
        only=only,
        log=log,
    )


LLM_TIMEOUT_S = 600.0
KEEP_ALIVE = -1


def default_cache_dir(cwd: Path | None = None) -> Path:
    """``LLM_CACHE_DIR`` or ``cache/llm``, as ``ollab kgen run`` reads it."""
    configured = Path(os.environ.get("LLM_CACHE_DIR", "cache/llm"))
    return configured if configured.is_absolute() else (cwd or Path.cwd()) / configured


def run_s2s3_command(
    config_path: Path,
    output: Path | None = None,
    changes: Path | None = None,
    only: tuple[str, ...] = (),
    cache_dir: Path | None = None,
    max_units: int | None = None,
    cwd: Path | None = None,
    log: Callable[[str], None] | None = None,
) -> list[tuple[str, str, Path]]:
    """S2, S2c and S3 for the invalidated units of each change, with the Ollama model of the config.

    ``cache_dir`` defaults to ``cache/llm`` (or ``LLM_CACHE_DIR``). It is the only place where a
    completion is cached. The provider is Ollama, with the same context size as the starting state.
    """
    from ollab.core.llm import LLMRequest, make_client
    from ollab.evolution.treat import run_treatments

    config = load_config(config_path)
    cache = resolve(cache_dir, cwd) if cache_dir else default_cache_dir(cwd)
    client = make_client(
        "ollama",
        cache_dir=cache,
        num_ctx=config.num_ctx,
        timeout_s=LLM_TIMEOUT_S,
        keep_alive=KEEP_ALIVE,
    )
    state = {"done": False}

    def warmup() -> None:
        """Load the model once, as ``ollab kgen run`` does. The text is not archived."""
        if state["done"]:
            return
        state["done"] = True
        started = time.perf_counter()
        client.provider.complete(
            LLMRequest(
                model=config.model,
                prompt="Reply with the single word ready.",
                prompt_version=config.prompt_version,
                temperature=config.temperature,
                seed=0,
                max_tokens=8,
            )
        )
        if log:
            log(f"warm-up of {config.model}: {time.perf_counter() - started:.1f} s")

    return run_treatments(
        config,
        config_path=config_path,
        client=client,
        cwd=cwd,
        changes_path=changes,
        output=output,
        only=only,
        max_units=max_units,
        warmup=warmup,
        log=log,
    )
