"""Write ``O'``: the ontology plus or minus one axiom, or ``O_rt`` with no change.

The ontology is read with rdflib, edited as a graph, and written as RDF/XML
under ``<directory>/<stem>.owl``. Its ``owl:imports`` are copied unchanged
beside it, found by the same rule ``validate_owl`` uses, so that
``check_consistency`` and ``load_ontology`` read the result from that
directory. The Wine imports resolve to ``food.owl`` there.

rdflib resolves every IRI when it parses and writes absolute IRIs, with no
``xml:base`` attribute. The trailing-``#`` correction of ``validate_owl`` then
has nothing to correct. Whether the written file gives the same HermiT and
SHACL results as the original is what the lock checks. It is not assumed here.

After every edit the set of axioms is compared with the set before it. An
added axiom must be the only new axiom id. A deleted axiom must be the only id
that disappears. Anything else raises ``ConstructionError``.
"""

from __future__ import annotations

import shutil
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator
from rdflib import BNode, Graph, URIRef
from rdflib.namespace import OWL, RDF, RDFS

from ollab.core.ontology import Axiom, AxiomKind, iter_axioms, load_ontology, parse_expr
from ollab.kgen.validate_owl import _find_import

ChangeType = Literal["disjoint", "functional", "range", "delete"]


class ConstructionError(RuntimeError):
    """The edit did not do exactly what the change says."""


class Change(BaseModel):
    """One change. Only the fields of its type are set."""

    model_config = ConfigDict(frozen=True)

    type: ChangeType
    classes: tuple[str, str] | None = None
    prop: str | None = None
    range_class: str | None = None
    axiom_id: str | None = None

    @model_validator(mode="after")
    def _fields(self) -> Self:
        need = {
            "disjoint": {"classes"},
            "functional": {"prop"},
            "range": {"prop", "range_class"},
            "delete": {"axiom_id"},
        }[self.type]
        given = {
            name
            for name in ("classes", "prop", "range_class", "axiom_id")
            if getattr(self, name) is not None
        }
        if given != need:
            raise ValueError(f"{self.type} needs exactly {sorted(need)}, got {sorted(given)}")
        return self


class BuiltOntology(BaseModel):
    """What ``build_ontology`` wrote."""

    model_config = ConfigDict(frozen=True)

    path: Path
    source: Path
    change: Change | None
    imports: tuple[Path, ...]
    n_axioms_before: int
    n_axioms_after: int


def build_ontology(source: Path, directory: Path, change: Change | None = None) -> BuiltOntology:
    """Write ``source`` with ``change`` applied (or unchanged) into ``directory``."""
    source = Path(source).resolve()
    directory = Path(directory).resolve()
    if directory == source.parent:
        raise ValueError("the output directory must not be the directory of the source")
    ontology = load_ontology(source)
    graph = Graph()
    for prefix, namespace in ontology.graph.namespaces():
        graph.bind(prefix, namespace, override=True)
    for triple in ontology.graph:
        graph.add(triple)
    before = Counter(item.axiom_id for item in iter_axioms(graph))
    if change is not None:
        _apply(graph, change, before)
    after = Counter(item.axiom_id for item in iter_axioms(graph))
    _verify(graph, change, before, after)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{source.stem}.owl"
    payload = graph.serialize(format="xml")
    target.write_bytes(payload.encode("utf-8") if isinstance(payload, str) else payload)
    copied = _copy_imports(ontology.imports, source.parent, directory, {source})
    return BuiltOntology(
        path=target,
        source=source,
        change=change,
        imports=tuple(copied),
        n_axioms_before=sum(before.values()),
        n_axioms_after=sum(after.values()),
    )


def _apply(graph: Graph, change: Change, before: Counter[str]) -> None:
    if change.type == "disjoint":
        assert change.classes is not None
        first, second = sorted(change.classes)
        graph.add((URIRef(first), OWL.disjointWith, URIRef(second)))
    elif change.type == "functional":
        assert change.prop is not None
        graph.add((URIRef(change.prop), RDF.type, OWL.FunctionalProperty))
    elif change.type == "range":
        assert change.prop is not None and change.range_class is not None
        graph.add((URIRef(change.prop), RDFS.range, URIRef(change.range_class)))
    else:
        assert change.axiom_id is not None
        if change.axiom_id not in before:
            raise ConstructionError(f"axiom {change.axiom_id} is not in the ontology")
        axiom = next(a for a in iter_axioms(graph) if a.axiom_id == change.axiom_id)
        removed = _remove_axiom(graph, axiom)
        if removed == 0:
            raise ConstructionError(f"no triple found for axiom {change.axiom_id} ({axiom.kind})")


def _verify(graph: Graph, change: Change | None, before: Counter[str], after: Counter[str]) -> None:
    gained = after - before
    lost = before - after
    if change is None:
        if gained or lost:
            raise ConstructionError("an unchanged ontology lost or gained an axiom")
        return
    if change.type == "delete":
        if gained or set(lost) != {change.axiom_id}:
            raise ConstructionError(f"deleting {change.axiom_id} changed other axioms")
        return
    if lost or sum(gained.values()) != 1:
        raise ConstructionError(
            f"adding a {change.type} axiom gave {sum(gained.values())} new axioms "
            "(0 means it was already present)"
        )
    (new_id,) = gained
    new = next(a for a in iter_axioms(graph) if a.axiom_id == new_id)
    if not _is_expected(new, change):
        raise ConstructionError(f"the new axiom is not the {change.type} axiom of the change")


def _is_expected(axiom: Axiom, change: Change) -> bool:
    if change.type == "disjoint":
        assert change.classes is not None
        first, second = sorted(change.classes)
        return (
            axiom.kind is AxiomKind.DISJOINT_WITH
            and axiom.source == "disjointWith"
            and axiom.left is not None
            and axiom.right is not None
            and (axiom.left.iri, axiom.right.iri) == (first, second)
        )
    if change.type == "functional":
        return (
            axiom.kind is AxiomKind.FUNCTIONAL
            and axiom.source == "functional"
            and axiom.prop == change.prop
        )
    return (
        axiom.kind is AxiomKind.RANGE
        and axiom.prop == change.prop
        and axiom.right is not None
        and axiom.right.iri == change.range_class
    )


def _remove_axiom(graph: Graph, axiom: Axiom) -> int:
    """Remove every triple that states ``axiom``. Return how many statements were removed."""
    removed = 0
    if axiom.kind is AxiomKind.FUNCTIONAL and axiom.prop:
        kind = (
            OWL.FunctionalProperty
            if axiom.source == "functional"
            else OWL.InverseFunctionalProperty
        )
        triple = (URIRef(axiom.prop), RDF.type, kind)
        if triple in graph:
            graph.remove(triple)
            removed += 1
    elif axiom.kind in (AxiomKind.DOMAIN, AxiomKind.RANGE) and axiom.prop:
        predicate = RDFS.domain if axiom.kind is AxiomKind.DOMAIN else RDFS.range
        for subject, obj in list(graph.subject_objects(predicate)):
            if str(subject) == axiom.prop and parse_expr(graph, obj) == axiom.right:
                removed += _remove_statement(graph, subject, predicate, obj)
    elif axiom.kind is AxiomKind.DISJOINT_WITH and axiom.source == "disjointWith":
        for subject, obj in list(graph.subject_objects(OWL.disjointWith)):
            if parse_expr(graph, subject) == axiom.left and parse_expr(graph, obj) == axiom.right:
                removed += _remove_statement(graph, subject, OWL.disjointWith, obj)
    elif axiom.kind is AxiomKind.DISJOINT_WITH:
        for node in list(graph.subjects(RDF.type, OWL.AllDisjointClasses)):
            members = graph.value(node, OWL.members)
            if members is None:
                continue
            listed = tuple(parse_expr(graph, item) for item in _list_items(graph, members))
            if listed == axiom.members:
                removed += _remove_tree(graph, node)
    elif axiom.kind is AxiomKind.CARDINALITY:
        predicate = RDFS.subClassOf if axiom.source == "subClassOf" else OWL.equivalentClass
        for subject, obj in list(graph.subject_objects(predicate)):
            if parse_expr(graph, subject) == axiom.left and parse_expr(graph, obj) == axiom.right:
                removed += _remove_statement(graph, subject, predicate, obj)
    else:
        raise ConstructionError(f"deleting a {axiom.kind.value} axiom is not supported")
    return removed


def _remove_statement(graph: Graph, subject, predicate, obj) -> int:
    """Remove one triple and the blank-node expression it points to, if nothing else uses it."""
    graph.remove((subject, predicate, obj))
    if isinstance(obj, BNode) and not any(graph.subject_predicates(obj)):
        _remove_tree(graph, obj)
    return 1


def _remove_tree(graph: Graph, node) -> int:
    count = 0
    for predicate, obj in list(graph.predicate_objects(node)):
        graph.remove((node, predicate, obj))
        if isinstance(obj, BNode) and not any(graph.subject_predicates(obj)):
            count += _remove_tree(graph, obj)
    return count + 1


def _list_items(graph: Graph, head) -> list:
    items = []
    current = head
    while current is not None and current != RDF.nil:
        items.append(graph.value(current, RDF.first))
        current = graph.value(current, RDF.rest)
    return items


def _copy_imports(
    imports: Iterable[str], catalog: Path, directory: Path, seen: set[Path]
) -> list[Path]:
    """Copy each imported file once. ``seen`` holds the source, since food.owl imports wine.owl."""
    copied: list[Path] = []
    for iri in imports:
        found = _find_import(iri, [catalog])
        if found in seen:
            continue
        seen.add(found)
        target = directory / found.name
        shutil.copyfile(found, target)
        copied.append(target)
        copied.extend(_copy_imports(load_ontology(found).imports, found.parent, directory, seen))
    return copied
