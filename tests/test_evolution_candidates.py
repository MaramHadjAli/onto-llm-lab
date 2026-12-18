"""Candidate rules of docs/evolution.md on the mini ontology. No validator runs."""

from __future__ import annotations

from pathlib import Path

import pytest
from rdflib import Graph

from ollab.core.ontology import AxiomKind, load_ontology
from ollab.evolution.candidates import compute_candidates
from tests.support import MINI

NS = "http://example.org/mini#"
HEAD = f"@prefix : <{NS}> .\n@prefix ex: <http://ollab.local/t/> .\n"

# One individual carries two subtypes. A different individual of the same graph carries
# PizzaBase, so the pair (CheeseTopping, PizzaBase) must not be targeted.
G1 = (
    HEAD
    + """
ex:x1 a :NamedPizza, :CheeseTopping ; :hasTopping ex:x2 .
ex:x2 a :PizzaBase .
"""
)
G2 = (
    HEAD
    + """
ex:y1 a :Pizza ; :hasBase ex:y3 .
ex:y2 a :PizzaTopping .
ex:y3 a :PizzaBase .
"""
)


def _graph(text: str) -> Graph:
    graph = Graph()
    graph.parse(data=text, format="turtle")
    return graph


@pytest.fixture(scope="module")
def found():
    return compute_candidates(load_ontology(MINI), [_graph(G1), _graph(G2)])


def _n(name: str) -> str:
    return NS + name


def test_present_names(found) -> None:
    assert found.present_classes == tuple(
        sorted(_n(n) for n in ("NamedPizza", "CheeseTopping", "PizzaBase", "Pizza", "PizzaTopping"))
    )
    assert found.present_properties == (_n("hasBase"), _n("hasTopping"))


def test_uniform_disjoint_skips_asserted_pairs(found) -> None:
    pairs = set(found.lists["uniform"]["disjoint"])
    assert len(pairs) == 7
    assert all(first < second for first, second in pairs)
    assert (_n("Pizza"), _n("PizzaTopping")) not in pairs  # DisjointWith
    assert (_n("Pizza"), _n("PizzaBase")) not in pairs  # AllDisjointClasses
    assert (_n("PizzaBase"), _n("PizzaTopping")) not in pairs  # AllDisjointClasses
    assert (_n("CheeseTopping"), _n("PizzaBase")) in pairs
    assert list(found.lists["uniform"]["disjoint"]) == sorted(pairs)


def test_targeted_disjoint_needs_one_individual_with_both_types(found) -> None:
    targeted = set(found.lists["targeted"]["disjoint"])
    # x1 carries NamedPizza (under Pizza) and CheeseTopping (under PizzaTopping).
    assert (_n("CheeseTopping"), _n("NamedPizza")) in targeted
    assert (_n("CheeseTopping"), _n("Pizza")) in targeted  # through the asserted subclass
    assert (_n("NamedPizza"), _n("PizzaTopping")) in targeted
    assert (_n("CheeseTopping"), _n("PizzaTopping")) in targeted
    assert (_n("NamedPizza"), _n("Pizza")) in targeted
    # Both classes type individuals of one graph, but never the same individual.
    assert (_n("CheeseTopping"), _n("PizzaBase")) not in targeted
    assert (_n("NamedPizza"), _n("PizzaBase")) not in targeted
    # Already asserted, although one individual's types reach both classes.
    assert (_n("Pizza"), _n("PizzaTopping")) not in targeted
    assert len(targeted) == 5
    assert targeted <= set(found.lists["uniform"]["disjoint"])


def test_nested_pairs_are_counted_separately(found) -> None:
    assert found.nested_disjoint == {"uniform": 2, "targeted": 2}


def test_functional_candidates_are_used_properties_without_the_axiom(found) -> None:
    assert found.lists["uniform"]["functional"] == (_n("hasTopping"),)  # hasBase is functional
    assert found.lists["targeted"]["functional"] == found.lists["uniform"]["functional"]


def test_range_candidates(found) -> None:
    uniform = set(found.lists["uniform"]["range"])
    assert len(uniform) == 8  # 2 properties x 5 classes, minus the 2 asserted ranges
    assert (_n("hasTopping"), _n("PizzaTopping")) not in uniform
    assert (_n("hasBase"), _n("PizzaBase")) not in uniform
    targeted = set(found.lists["targeted"]["range"])
    assert targeted <= uniform
    # The property and the class occur in the same graph.
    assert (_n("hasTopping"), _n("CheeseTopping")) in targeted
    assert (_n("hasBase"), _n("Pizza")) in targeted
    assert (_n("hasTopping"), _n("Pizza")) not in targeted  # Pizza and hasTopping: different graphs
    assert (_n("hasBase"), _n("NamedPizza")) not in targeted
    assert len(targeted) == 5


def test_delete_candidates_are_translated_axioms_that_meet_present_names(found) -> None:
    ontology = load_ontology(MINI)
    by_id = {axiom.axiom_id: axiom for axiom in ontology.axioms()}
    chosen = [by_id[item] for item in found.lists["uniform"]["delete"]]
    assert list(found.lists["uniform"]["delete"]) == sorted(found.lists["uniform"]["delete"])
    kinds = {axiom.kind for axiom in chosen}
    assert kinds <= {
        AxiomKind.DISJOINT_WITH,
        AxiomKind.DOMAIN,
        AxiomKind.RANGE,
        AxiomKind.FUNCTIONAL,
        AxiomKind.CARDINALITY,
    }
    props = {axiom.prop for axiom in chosen if axiom.kind is AxiomKind.FUNCTIONAL}
    assert _n("hasBase") in props  # used
    assert _n("hasCalories") not in props  # not used by any stored graph
    assert _n("isBaseOf") not in props
    assert sum(found.delete_by_kind.values()) == len(chosen)
    assert "delete" not in found.lists["targeted"]


def test_no_candidate_needs_a_validator() -> None:
    import ollab.evolution.candidates as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "check_consistency" not in source
    assert "validate_shacl" not in source
