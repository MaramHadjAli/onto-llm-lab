"""The sets M, I, U and the induced set of docs/evolution.md (section Definitions).

Pure functions. Nothing here runs a validator or reads a file.

For a graph ``G`` and an ontology ``X``:

- ``M(G, X)``: the distinct SHACL message strings;
- ``I(G, X)``: true when HermiT finishes and reports the ontology plus ``G`` inconsistent, false
  when it finishes consistent, null otherwise;
- ``U(G, X)``: the unsatisfiable classes of the run minus those of ``X`` alone. It is the empty set
  when ``I`` is true (a convention of the protocol). It is null when HermiT does not finish, and
  also when the baseline run of ``X`` alone did not finish, since the difference has no meaning.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict


class Sets(BaseModel):
    """``M``, ``I``, and ``U`` of one graph against one ontology."""

    model_config = ConfigDict(frozen=True)

    consistent: bool | None
    error: str | None
    messages: tuple[str, ...]
    inconsistent: bool | None
    new_unsatisfiable: tuple[str, ...] | None
    baseline_finished: bool

    @property
    def message_set(self) -> frozenset[str]:
        return frozenset(self.messages)

    @property
    def unsatisfiable_set(self) -> frozenset[str] | None:
        return None if self.new_unsatisfiable is None else frozenset(self.new_unsatisfiable)

    @property
    def hermit_finished(self) -> bool:
        """HermiT finished for the unit, and for ``U`` the baseline finished too."""
        if self.inconsistent is None:
            return False
        return self.inconsistent is True or self.new_unsatisfiable is not None


def make_sets(
    *,
    consistent: bool | None,
    error: str | None,
    unsatisfiable_classes: Iterable[str],
    messages: Iterable[str],
    baseline_consistent: bool | None,
    baseline_unsatisfiable: Iterable[str],
) -> Sets:
    """Build ``M``, ``I``, ``U`` from one validation and the baseline of the same ontology."""
    inconsistent = None if consistent is None else (not consistent)
    baseline_finished = baseline_consistent is True
    unsatisfiable: tuple[str, ...] | None
    if consistent is None:
        unsatisfiable = None
    elif consistent is False:
        unsatisfiable = ()
    elif not baseline_finished:
        unsatisfiable = None
    else:
        unsatisfiable = tuple(sorted(set(unsatisfiable_classes) - set(baseline_unsatisfiable)))
    return Sets(
        consistent=consistent,
        error=error,
        messages=tuple(sorted(set(messages))),
        inconsistent=inconsistent,
        new_unsatisfiable=unsatisfiable,
        baseline_finished=baseline_finished,
    )


class Induced(BaseModel):
    """The induced set of one unit and its status."""

    model_config = ConfigDict(frozen=True)

    shacl_part: tuple[str, ...]
    inconsistency_part: int
    unsatisfiability_part: tuple[str, ...]
    size: int
    invalidated: bool | None
    status_reason: str | None
    inconsistent_O: bool


def induced_set(old: Sets, new: Sets) -> Induced:
    """The induced violations of the stored graph ``G0``: ``old`` is against ``O``, ``new`` ``O'``.

    - SHACL part: ``M(G0, O') \\ M(G0, O)``;
    - inconsistency part: 1 when ``I(G0, O')`` is true and ``I(G0, O)`` is false;
    - unsatisfiability part: ``U(G0, O') \\ U(G0, O)``, empty when either side is null.

    Invalidated: the induced set is not empty. Not invalidated: it is empty and HermiT finished
    for the unit against ``O`` and against ``O'``. Otherwise the status is null, with the reason.
    A unit with a non-empty SHACL part is invalidated even if HermiT did not finish.
    """
    shacl = tuple(sorted(new.message_set - old.message_set))
    inconsistency = 1 if (new.inconsistent is True and old.inconsistent is False) else 0
    old_u, new_u = old.unsatisfiable_set, new.unsatisfiable_set
    unsat: tuple[str, ...] = ()
    if old_u is not None and new_u is not None:
        unsat = tuple(sorted(new_u - old_u))
    size = len(shacl) + inconsistency + len(unsat)
    reason: str | None = None
    invalidated: bool | None
    if size > 0:
        invalidated = True
    elif old.hermit_finished and new.hermit_finished:
        invalidated = False
    else:
        invalidated = None
        reason = _null_reason(old, new)
    return Induced(
        shacl_part=shacl,
        inconsistency_part=inconsistency,
        unsatisfiability_part=unsat,
        size=size,
        invalidated=invalidated,
        status_reason=reason,
        inconsistent_O=old.inconsistent is True,
    )


def _null_reason(old: Sets, new: Sets) -> str:
    for label, item in (("O'", new), ("O", old)):
        if item.inconsistent is None:
            return f"{item.error or 'hermit_not_finished'} (against {label})"
    for label, item in (("O'", new), ("O", old)):
        if not item.hermit_finished:
            return f"baseline_not_finished (against {label})"
    return "hermit_not_finished"


def signature_of_graph(graph: Any) -> frozenset[str]:
    """Named classes used as an ``rdf:type`` object and properties used as a predicate.

    ``rdf:type`` itself is excluded. Only IRIs are kept (blank nodes and literals are not names).
    """
    from rdflib import URIRef
    from rdflib.namespace import RDF

    names: set[str] = set()
    for _subject, obj in graph.subject_objects(RDF.type):
        if isinstance(obj, URIRef):
            names.add(str(obj))
    for predicate in set(graph.predicates()):
        if predicate != RDF.type and isinstance(predicate, URIRef):
            names.add(str(predicate))
    return frozenset(names)
