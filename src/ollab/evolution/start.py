"""The starting state: the 30 stored A1 graphs per ontology and their validation against ``O``.

Everything is read from ``results/kgen_main``. Nothing is generated and no
validator is run here (docs/evolution.md, Starting state).
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from rdflib import Graph

from ollab.evolution.config import EvolutionConfig, resolve, sha256_file
from ollab.kgen.records import RunOutput, RunRecord

EXPECTED_UNITS = 30
PARSE_FAILED = "parse_failed"


class StartingStateError(ValueError):
    """The stored run does not match the protocol or the config."""


class StoredValidation(BaseModel):
    """The validation of a stored graph against ``O``, as recorded in ``kgen_main``."""

    model_config = ConfigDict(frozen=True)

    consistent: bool | None
    unsatisfiable_classes: tuple[str, ...]
    error: str | None
    shacl_ran: bool
    messages: tuple[str, ...]
    n_violations: int


class StartUnit(BaseModel):
    """One unit: a target class and its stored, prefix-completed A1 graph."""

    model_config = ConfigDict(frozen=True)

    ontology: str
    target_class: str
    turtle: str
    stored: StoredValidation

    def graph(self) -> Graph:
        """Parse the prefix-completed Turtle."""
        graph = Graph()
        graph.parse(data=self.turtle, format="turtle")
        return graph


class ExcludedUnit(BaseModel):
    """A unit left out of every Phase 3 metric, with its reason."""

    model_config = ConfigDict(frozen=True)

    ontology: str
    target_class: str
    reason: str


class StartingState(BaseModel):
    """The units of one ontology, the baseline stored for ``O``, and the exclusions."""

    model_config = ConfigDict(frozen=True)

    ontology: str
    source_sha256: str
    baseline_consistent: bool | None
    baseline_unsatisfiable_classes: tuple[str, ...]
    baseline_error: str | None
    units: tuple[StartUnit, ...]
    excluded: tuple[ExcludedUnit, ...]

    @property
    def n_units(self) -> int:
        return len(self.units) + len(self.excluded)

    @property
    def n_excluded(self) -> int:
        return len(self.excluded)


def load_starting_state(
    config: EvolutionConfig,
    ontology_path: Path,
    *,
    cwd: Path | None = None,
    expected_units: int = EXPECTED_UNITS,
) -> StartingState:
    """Read the A1 units of one ontology from ``config.start``.

    A unit whose prefix-completed graph was not parsed is excluded with the
    reason ``parse_failed``. The raw completion text in the per-ontology
    document must equal the text in ``raw_completions.jsonl``.
    """
    stem = ontology_path.stem
    directory = resolve(config.start, cwd)
    document_path = directory / f"{stem}.json"
    archive_path = directory / "raw_completions.jsonl"
    if not document_path.is_file():
        raise StartingStateError(f"missing starting-state document: {document_path}")
    if not archive_path.is_file():
        raise StartingStateError(f"missing archive: {archive_path}")
    document = RunOutput.model_validate_json(document_path.read_text(encoding="utf-8"))
    _check_document(config, document, stem)
    records = [item for item in document.records if item.condition == "A1"]
    targets = [item.generation.target_class for item in records]
    if len(records) != expected_units or len(set(targets)) != len(targets):
        raise StartingStateError(
            f"{stem}: expected {expected_units} distinct A1 units, found {len(records)}"
        )
    if set(targets) != set(document.target_classes):
        raise StartingStateError(f"{stem}: A1 units do not match target_classes")
    archived = _archived_a1_text(archive_path, stem)
    units: list[StartUnit] = []
    excluded: list[ExcludedUnit] = []
    for record in sorted(records, key=lambda item: item.generation.target_class):
        generation = record.generation
        if archived.get(generation.target_class) != generation.raw_text:
            raise StartingStateError(
                f"{stem}: {generation.target_class} differs from raw_completions.jsonl"
            )
        if not generation.prefix_completed_parse_ok or not generation.turtle:
            excluded.append(
                ExcludedUnit(
                    ontology=stem, target_class=generation.target_class, reason=PARSE_FAILED
                )
            )
            continue
        unit = StartUnit(
            ontology=stem,
            target_class=generation.target_class,
            turtle=generation.turtle,
            stored=_stored_validation(record),
        )
        try:
            unit.graph()
        except Exception as exc:
            raise StartingStateError(
                f"{stem}: {generation.target_class} is marked parsed but does not parse: {exc}"
            ) from exc
        units.append(unit)
    return StartingState(
        ontology=stem,
        source_sha256=sha256_file(document_path),
        baseline_consistent=document.baseline_consistent,
        baseline_unsatisfiable_classes=tuple(sorted(document.baseline_unsatisfiable_classes)),
        baseline_error=document.baseline_error,
        units=tuple(units),
        excluded=tuple(excluded),
    )


def _stored_validation(record: RunRecord) -> StoredValidation:
    consistency = record.consistency
    return StoredValidation(
        consistent=None if consistency is None else consistency.consistent,
        unsatisfiable_classes=()
        if consistency is None
        else tuple(sorted(consistency.unsatisfiable_classes)),
        error=None if consistency is None else consistency.error,
        shacl_ran=record.shacl_conforms is not None,
        messages=tuple(sorted({row.message for row in record.shacl_violations})),
        n_violations=len(record.shacl_violations),
    )


def _check_document(config: EvolutionConfig, document: RunOutput, stem: str) -> None:
    expected = {
        "model": (config.model, document.model),
        "prompt_version": (config.prompt_version, document.prompt_version),
        "temperature": (config.temperature, document.temperature),
        "max_tokens": (config.max_tokens, document.max_tokens),
        "num_ctx": (config.num_ctx, document.num_ctx),
        "n_individuals": (config.n_individuals, document.n_individuals),
        "seeds": ((0,), tuple(document.seeds)),
        "replicates": ((0,), tuple(document.replicates)),
        "class_seed": (0, document.class_seed),
    }
    for name, (wanted, found) in expected.items():
        if wanted != found:
            raise StartingStateError(
                f"{stem}: {name} is {found!r} in the stored run, "
                f"the protocol or config has {wanted!r}"
            )
    if _stem(document.ontology) != stem:
        raise StartingStateError(f"{stem}: the stored run is for {document.ontology}")


def _archived_a1_text(path: Path, stem: str) -> dict[str, str]:
    found: dict[str, str] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if row["condition"] != "A1" or row["round"] != 0 or _stem(row["ontology"]) != stem:
                continue
            target = row["target_class"]
            if target in found:
                raise StartingStateError(f"{stem}: {target} appears twice as A1 in the archive")
            found[target] = row["raw_text"]
    return found


def _stem(text: str) -> str:
    name = text.replace("\\", "/").rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[0]
