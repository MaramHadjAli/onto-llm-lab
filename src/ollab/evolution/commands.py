"""Bodies of the ``ollab evolution`` commands."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ollab.core.ontology import load_ontology
from ollab.evolution.candidates import NEEDED, STRATA, compute_candidates
from ollab.evolution.config import EvolutionConfig, load_config, resolve, sha256_file
from ollab.evolution.lock import LockResult, run_lock
from ollab.evolution.start import StartingState, load_starting_state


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
