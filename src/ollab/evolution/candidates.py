"""Candidate lists for the changes of docs/evolution.md (section Changes).

Nothing here runs HermiT or SHACL, and nothing reads a validation result.
The lists are those that exist before any draw and before the acceptance
filter. Each list is sorted: pairs by ``(first IRI, second IRI)``, a property
by IRI, ``(property, class)`` pairs by that tuple, and an axiom by its id.

Definitions used by every list:

- an *individual* is a subject of an ``rdf:type`` triple in a stored graph;
- ``P_C`` is the named classes of the ontology that are the object of such a
  triple in at least one stored graph, without ``owl:Thing`` and
  ``owl:Nothing`` (the exclusions of ``select_classes``);
- ``P_P`` is the object properties of the ontology that are the predicate of at
  least one triple of a stored graph;
- the ancestors of a class are the transitive closure of the asserted
  ``SubClassOf`` axioms between two named classes, read in the ontology.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from rdflib import Graph, URIRef
from rdflib.namespace import RDF

from ollab.core.ontology import Axiom, AxiomKind, Ontology
from ollab.kgen.generate import _EXCLUDED, _axiom_iris
from ollab.kgen.shapes import build_shapes

STRATA = ("uniform", "targeted")
TYPES = ("disjoint", "functional", "range", "delete")
NEEDED: dict[str, dict[str, int]] = {
    "uniform": {"disjoint": 4, "functional": 4, "range": 4, "delete": 2},
    "targeted": {"disjoint": 2, "functional": 2, "range": 2},
}
DELETE_KINDS = (
    AxiomKind.DISJOINT_WITH,
    AxiomKind.DOMAIN,
    AxiomKind.RANGE,
    AxiomKind.FUNCTIONAL,
    AxiomKind.CARDINALITY,
)


@dataclass(frozen=True)
class GraphFacts:
    """What a stored graph says that the candidate rules read."""

    types_by_subject: tuple[frozenset[str], ...]
    classes: frozenset[str]
    properties: frozenset[str]


@dataclass(frozen=True)
class CandidateLists:
    """The candidate lists of one ontology, by stratum and type."""

    present_classes: tuple[str, ...]
    present_properties: tuple[str, ...]
    lists: dict[str, dict[str, tuple]]
    nested_disjoint: dict[str, int]
    delete_by_kind: dict[str, int]

    def count(self, stratum: str, kind: str) -> int:
        return len(self.lists[stratum][kind])


def graph_facts(graph: Graph, ontology: Ontology) -> GraphFacts:
    """Types per individual, the named classes typed, and the object properties used."""
    named = _class_pool(ontology)
    object_properties = set(ontology.object_properties())
    types: dict[object, set[str]] = {}
    for subject, obj in graph.subject_objects(RDF.type):
        if isinstance(obj, URIRef):
            types.setdefault(subject, set()).add(str(obj))
    classes = {item for group in types.values() for item in group if item in named}
    properties = {str(p) for p in graph.predicates() if str(p) in object_properties}
    return GraphFacts(
        types_by_subject=tuple(frozenset(group) for group in types.values()),
        classes=frozenset(classes),
        properties=frozenset(properties),
    )


def compute_candidates(ontology: Ontology, graphs: Sequence[Graph]) -> CandidateLists:
    """Build the uniform and targeted candidate lists from the stored graphs."""
    facts = [graph_facts(graph, ontology) for graph in graphs]
    present_classes = sorted({item for fact in facts for item in fact.classes})
    present_properties = sorted({item for fact in facts for item in fact.properties})
    classes = set(present_classes)
    properties = set(present_properties)
    axioms = ontology.axioms()
    ancestors = _ancestor_map(axioms)

    asserted_pairs = _asserted_disjoint_pairs(axioms)
    disjoint = [
        (first, second)
        for index, first in enumerate(present_classes)
        for second in present_classes[index + 1 :]
        if (first, second) not in asserted_pairs
    ]
    functional_asserted = {
        axiom.prop for axiom in axioms if axiom.kind is AxiomKind.FUNCTIONAL and _is_plain(axiom)
    }
    functional = [item for item in present_properties if item not in functional_asserted]
    range_asserted = {
        (axiom.prop, axiom.right.iri)
        for axiom in axioms
        if axiom.kind is AxiomKind.RANGE and axiom.prop and axiom.right and axiom.right.iri
    }
    ranges = [
        (prop, cls)
        for prop in present_properties
        for cls in present_classes
        if (prop, cls) not in range_asserted
    ]
    delete, by_kind = _delete_candidates(ontology, axioms, classes | properties)

    uniform = {
        "disjoint": tuple(disjoint),
        "functional": tuple(functional),
        "range": tuple(ranges),
        "delete": tuple(delete),
    }
    targeted = {
        "disjoint": tuple(_targeted_disjoint(facts, classes, ancestors, set(disjoint))),
        "functional": tuple(item for item in functional if item in properties),
        "range": tuple(_targeted_range(facts, set(ranges))),
    }
    nested = {
        stratum: sum(
            1
            for first, second in pairs
            if second in ancestors.get(first, ()) or first in ancestors.get(second, ())
        )
        for stratum, pairs in (("uniform", uniform["disjoint"]), ("targeted", targeted["disjoint"]))
    }
    return CandidateLists(
        present_classes=tuple(present_classes),
        present_properties=tuple(present_properties),
        lists={"uniform": uniform, "targeted": targeted},
        nested_disjoint=nested,
        delete_by_kind=by_kind,
    )


def _class_pool(ontology: Ontology) -> set[str]:
    return {
        iri
        for iri in ontology.named_classes()
        if iri not in _EXCLUDED and not iri.endswith("#Thing") and not iri.endswith("#Nothing")
    }


def _is_plain(axiom: Axiom) -> bool:
    """A functional axiom of ``owl:FunctionalProperty``, not an inverse-functional one."""
    return axiom.source == "functional"


def _asserted_disjoint_pairs(axioms: Sequence[Axiom]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for axiom in axioms:
        if axiom.kind is not AxiomKind.DISJOINT_WITH:
            continue
        if axiom.source == "disjointWith":
            if axiom.left and axiom.right and axiom.left.iri and axiom.right.iri:
                pairs.add(_ordered(axiom.left.iri, axiom.right.iri))
        else:
            named = sorted({item.iri for item in axiom.members if item.kind == "iri" and item.iri})
            for index, first in enumerate(named):
                pairs.update(_ordered(first, second) for second in named[index + 1 :])
    return pairs


def _ordered(first: str, second: str) -> tuple[str, str]:
    return (first, second) if first <= second else (second, first)


def _ancestor_map(axioms: Sequence[Axiom]) -> dict[str, frozenset[str]]:
    """Strict ancestors of each class, from named-to-named asserted ``SubClassOf``."""
    parents: dict[str, set[str]] = {}
    for axiom in axioms:
        if axiom.kind is not AxiomKind.SUBCLASS_OF or not axiom.left or not axiom.right:
            continue
        named = axiom.left.kind == "iri" and axiom.right.kind == "iri"
        if named and axiom.left.iri and axiom.right.iri:
            parents.setdefault(axiom.left.iri, set()).add(axiom.right.iri)
    closure: dict[str, frozenset[str]] = {}
    for start in parents:
        seen: set[str] = set()
        stack = list(parents[start])
        while stack:
            item = stack.pop()
            if item in seen:
                continue
            seen.add(item)
            stack.extend(parents.get(item, ()))
        seen.discard(start)
        closure[start] = frozenset(seen)
    return closure


def _targeted_disjoint(
    facts: Sequence[GraphFacts],
    present: set[str],
    ancestors: dict[str, frozenset[str]],
    uniform: set[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Pairs {a, b} such that one individual carries a type x under a and a type y under b.

    ``x`` is ``a`` or an asserted subclass of ``a``, and likewise ``y`` for
    ``b``. ``x`` and ``y`` may be the same class. SHACL runs with
    ``inference: none``, so a disjointness breaks an individual only when it
    carries both types explicitly.
    """
    found: set[tuple[str, str]] = set()
    for fact in facts:
        for types in fact.types_by_subject:
            reachable: set[str] = set()
            for item in types:
                reachable.add(item)
                reachable.update(ancestors.get(item, ()))
            relevant = sorted(reachable & present)
            for index, first in enumerate(relevant):
                found.update((first, second) for second in relevant[index + 1 :])
    return sorted(found & uniform)


def _targeted_range(
    facts: Sequence[GraphFacts], uniform: set[tuple[str, str]]
) -> list[tuple[str, str]]:
    found = {(prop, cls) for fact in facts for prop in fact.properties for cls in fact.classes}
    return sorted(found & uniform)


def _delete_candidates(
    ontology: Ontology, axioms: Sequence[Axiom], present: set[str]
) -> tuple[list[str], dict[str, int]]:
    untranslated = {item.axiom_id for item in build_shapes(ontology).untranslated}
    chosen: dict[str, Axiom] = {}
    for axiom in axioms:
        if axiom.kind not in DELETE_KINDS or axiom.axiom_id in untranslated:
            continue
        if _axiom_iris(axiom) & present:
            chosen.setdefault(axiom.axiom_id, axiom)
    by_kind = Counter(axiom.kind.value for axiom in chosen.values())
    return sorted(chosen), dict(sorted(by_kind.items()))
