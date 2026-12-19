"""The draw of docs/evolution.md (section Changes, Draw, Delete control, Acceptance).

Rule, for one ontology and one stratum:

- one generator ``numpy.random.default_rng(0)``, created for that ontology and that stratum;
- the types are processed in the order ``disjoint``, ``functional``, ``range``, ``delete``
  (the targeted stratum has no ``delete``);
- for each type the generator draws one permutation of the candidate list
  (``rng.permutation(n)`` over the indices of the sorted list), even when the list is empty;
- the permuted list is scanned and the first accepted candidates are kept, up to 4 per type in
  the uniform stratum and 2 per type in the targeted one;
- the ``delete`` control has two sublists, ``DisjointWith`` and the other kinds, each sorted by
  axiom id. After the ``range`` step, one permutation of the first sublist and then one of the
  second are drawn. Each is scanned and the first accepted candidate is kept (one per sublist).

The targeted lists are the lists of ``candidates.py`` minus the changes already drawn in the
uniform stratum of the same ontology.

Acceptance builds ``O'`` and runs HermiT on ``O'`` alone. It reads no graph and no graph result.
A candidate is rejected when HermiT does not finish, when ``O'`` is inconsistent, or when ``O'``
has an unsatisfiable class that ``O`` does not have. A nested ``disjoint`` pair is rejected for
that last reason, because the subclass becomes unsatisfiable.
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict

from ollab.core.ontology import AxiomKind
from ollab.evolution.candidates import NEEDED, TYPES, CandidateLists
from ollab.evolution.construct import Change, ConstructionError, build_ontology
from ollab.kgen.validate_owl import VALIDATION_TIMEOUT_ERROR, ConsistencyReport, check_consistency

SEED = 0
DELETE_SUBLISTS = ("DisjointWith", "other")
Accept = Callable[[Change], "Rejection | None"]


class Rejection(BaseModel):
    """Why a candidate failed the acceptance filter."""

    model_config = ConfigDict(frozen=True)

    reason: str
    detail: dict[str, Any] = {}


class RejectedCandidate(BaseModel):
    """A candidate that was scanned and rejected."""

    model_config = ConfigDict(frozen=True)

    axiom: dict[str, Any]
    scan_index: int
    reason: str
    detail: dict[str, Any]
    nested: bool | None = None


class KeptChange(BaseModel):
    """An accepted candidate with every candidate rejected before it in the same scan."""

    model_config = ConfigDict(frozen=True)

    axiom: dict[str, Any]
    scan_index: int
    rejected_before: tuple[RejectedCandidate, ...]


class Scan(BaseModel):
    """One permuted list: the sweep of one type (or one delete sublist) of one stratum."""

    model_config = ConfigDict(frozen=True)

    ontology: str
    stratum: str
    type: str
    sublist: str | None
    needed: int
    n_candidates: int
    n_candidates_before_exclusion: int
    n_scanned: int
    kept: tuple[KeptChange, ...]
    rejected: tuple[RejectedCandidate, ...]

    @property
    def short(self) -> bool:
        return len(self.kept) < self.needed


def make_acceptor(
    source: Path,
    baseline_unsatisfiable: frozenset[str],
    timeout_s: float,
    *,
    build: Callable[..., Any] = build_ontology,
    check: Callable[..., ConsistencyReport] = check_consistency,
) -> Accept:
    """Return the acceptance filter for one ontology. ``None`` means accepted."""

    def accept(change: Change) -> Rejection | None:
        with tempfile.TemporaryDirectory(prefix="ollab-oprime-", ignore_cleanup_errors=True) as tmp:
            try:
                built = build(source, Path(tmp), change)
            except ConstructionError as exc:
                return Rejection(reason="construction_error", detail={"message": str(exc)})
            report = check(built.path, timeout_s=timeout_s)
        if report.consistent is None:
            reason = (
                "validation_timeout"
                if report.error == VALIDATION_TIMEOUT_ERROR
                else "reasoner_error"
            )
            return Rejection(reason=reason, detail={"error": report.error})
        if report.consistent is False:
            return Rejection(reason="inconsistent_ontology")
        new = sorted(set(report.unsatisfiable_classes) - baseline_unsatisfiable)
        if new:
            return Rejection(
                reason="new_unsatisfiable_classes",
                detail={"n_classes": len(new), "classes": new},
            )
        return None

    return accept


def to_change(kind: str, value: Any) -> Change:
    """The ``Change`` of one candidate value of ``candidates.py``."""
    if kind == "disjoint":
        return Change(type="disjoint", classes=(value[0], value[1]))
    if kind == "functional":
        return Change(type="functional", prop=value)
    if kind == "range":
        return Change(type="range", prop=value[0], range_class=value[1])
    return Change(type="delete", axiom_id=value)


def axiom_record(change: Change, delete_kinds: Mapping[str, str]) -> dict[str, Any]:
    """The change as written in ``changes.json``."""
    record: dict[str, Any] = {
        key: (list(value) if isinstance(value, tuple) else value)
        for key, value in change.model_dump().items()
        if value is not None
    }
    if change.type == "delete":
        record["axiom_kind"] = delete_kinds[change.axiom_id or ""]
    return record


def delete_sublists(
    delete: tuple[str, ...], delete_kinds: Mapping[str, str]
) -> dict[str, tuple[str, ...]]:
    """Split the sorted delete candidates into ``DisjointWith`` and the other kinds."""
    disjoint = tuple(i for i in delete if delete_kinds[i] == AxiomKind.DISJOINT_WITH.value)
    other = tuple(i for i in delete if delete_kinds[i] != AxiomKind.DISJOINT_WITH.value)
    return {"DisjointWith": disjoint, "other": other}


def scan_list(
    rng: np.random.Generator,
    *,
    ontology: str,
    stratum: str,
    kind: str,
    sublist: str | None,
    candidates: tuple[Any, ...],
    n_before_exclusion: int,
    needed: int,
    accept: Accept,
    delete_kinds: Mapping[str, str],
    nested: Callable[[Any], bool] | None = None,
    log: Callable[[str], None] | None = None,
) -> Scan:
    """Draw one permutation of ``candidates`` and keep the first ``needed`` accepted ones."""
    say = log or (lambda _text: None)
    order = rng.permutation(len(candidates))
    kept: list[KeptChange] = []
    rejected: list[RejectedCandidate] = []
    scanned = 0
    label = f"{ontology}/{stratum}/{kind}" + (f"/{sublist}" if sublist else "")
    for position, index in enumerate(order):
        if len(kept) >= needed:
            break
        value = candidates[int(index)]
        change = to_change(kind, value)
        verdict = accept(change)
        scanned += 1
        record = axiom_record(change, delete_kinds)
        if verdict is None:
            say(f"{label}: position {position} accepted")
            kept.append(
                KeptChange(axiom=record, scan_index=position, rejected_before=tuple(rejected))
            )
        else:
            say(f"{label}: position {position} rejected ({verdict.reason})")
            rejected.append(
                RejectedCandidate(
                    axiom=record,
                    scan_index=position,
                    reason=verdict.reason,
                    detail=verdict.detail,
                    nested=None if nested is None else nested(value),
                )
            )
    return Scan(
        ontology=ontology,
        stratum=stratum,
        type=kind,
        sublist=sublist,
        needed=needed,
        n_candidates=len(candidates),
        n_candidates_before_exclusion=n_before_exclusion,
        n_scanned=scanned,
        kept=tuple(kept),
        rejected=tuple(rejected),
    )


def draw_stratum(
    ontology: str,
    stratum: str,
    lists: Mapping[str, tuple[Any, ...]],
    before_exclusion: Mapping[str, int],
    delete_kinds: Mapping[str, str],
    accept: Accept,
    ancestors: Mapping[str, frozenset[str]],
    log: Callable[[str], None] | None = None,
) -> list[Scan]:
    """Draw one stratum of one ontology with its own generator."""
    rng = np.random.default_rng(SEED)
    scans: list[Scan] = []

    def is_nested(pair: tuple[str, str]) -> bool:
        first, second = pair
        return second in ancestors.get(first, ()) or first in ancestors.get(second, ())

    for kind in TYPES:
        if kind not in NEEDED[stratum]:
            continue
        if kind == "delete":
            parts = delete_sublists(lists["delete"], delete_kinds)
            for name in DELETE_SUBLISTS:
                scans.append(
                    scan_list(
                        rng,
                        ontology=ontology,
                        stratum=stratum,
                        kind=kind,
                        sublist=name,
                        candidates=parts[name],
                        n_before_exclusion=len(parts[name]),
                        needed=1,
                        accept=accept,
                        delete_kinds=delete_kinds,
                        log=log,
                    )
                )
            continue
        scans.append(
            scan_list(
                rng,
                ontology=ontology,
                stratum=stratum,
                kind=kind,
                sublist=None,
                candidates=lists[kind],
                n_before_exclusion=before_exclusion[kind],
                needed=NEEDED[stratum][kind],
                accept=accept,
                delete_kinds=delete_kinds,
                nested=is_nested if kind == "disjoint" else None,
                log=log,
            )
        )
    return scans


def exclude_drawn(
    lists: Mapping[str, tuple[Any, ...]], uniform_scans: list[Scan]
) -> dict[str, tuple[Any, ...]]:
    """The targeted lists without the changes already drawn in the uniform stratum."""
    drawn: dict[str, set[Any]] = {}
    for scan in uniform_scans:
        for item in scan.kept:
            change = to_change_from_record(item.axiom)
            drawn.setdefault(scan.type, set()).add(candidate_value(change))
    return {
        kind: tuple(value for value in values if value not in drawn.get(kind, set()))
        for kind, values in lists.items()
    }


def to_change_from_record(record: Mapping[str, Any]) -> Change:
    """Rebuild the ``Change`` of an axiom record."""
    fields = {k: v for k, v in record.items() if k != "axiom_kind"}
    if "classes" in fields:
        fields["classes"] = tuple(fields["classes"])
    return Change(**fields)


def candidate_value(change: Change) -> Any:
    """The value of a change in the candidate lists of ``candidates.py``."""
    if change.type == "disjoint":
        return change.classes
    if change.type == "functional":
        return change.prop
    if change.type == "range":
        return (change.prop, change.range_class)
    return change.axiom_id


def draw_ontology(
    found: CandidateLists,
    ontology: str,
    delete_kinds: Mapping[str, str],
    accept: Accept,
    ancestors: Mapping[str, frozenset[str]],
    log: Callable[[str], None] | None = None,
) -> list[Scan]:
    """Draw the uniform stratum, then the targeted one without the uniform changes."""
    uniform = found.lists["uniform"]
    scans = draw_stratum(
        ontology,
        "uniform",
        uniform,
        {kind: len(values) for kind, values in uniform.items()},
        delete_kinds,
        accept,
        ancestors,
        log,
    )
    targeted_full = found.lists["targeted"]
    targeted = exclude_drawn(targeted_full, scans)
    scans.extend(
        draw_stratum(
            ontology,
            "targeted",
            targeted,
            {kind: len(values) for kind, values in targeted_full.items()},
            delete_kinds,
            accept,
            ancestors,
            log,
        )
    )
    return scans
