"""The constructor writes O, or O plus or minus one axiom, where the validators can read it."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from rdflib.compare import isomorphic

from ollab.core.ontology import AxiomKind, load_ontology
from ollab.evolution.construct import Change, ConstructionError, build_ontology
from ollab.kgen.validate_owl import check_consistency
from tests.support import MINI, ONTOLOGIES

NS = "http://example.org/mini#"


def _ids(path: Path) -> set[str]:
    return {axiom.axiom_id for axiom in load_ontology(path).axioms()}


def _axiom(kind: AxiomKind, **match: str):
    for axiom in load_ontology(MINI).axioms():
        if axiom.kind is not kind:
            continue
        if all(
            getattr(axiom, key) == value or getattr(axiom.left, "iri", None) == value
            for key, value in match.items()
        ):
            return axiom
    raise AssertionError(f"no {kind} axiom for {match}")


def test_round_trip_is_the_same_graph_and_the_same_axioms(tmp_path: Path) -> None:
    built = build_ontology(MINI, tmp_path)
    assert built.path == (tmp_path / "mini.owl").resolve()
    assert built.change is None
    assert built.n_axioms_before == built.n_axioms_after
    original = load_ontology(MINI)
    rewritten = load_ontology(built.path)
    assert isomorphic(original.graph, rewritten.graph)
    assert _ids(built.path) == {axiom.axiom_id for axiom in original.axioms()}
    assert rewritten.iri == original.iri


def test_round_trip_gives_the_same_hermit_report(tmp_path: Path) -> None:
    built = build_ontology(MINI, tmp_path)
    assert check_consistency(built.path, timeout_s=600) == check_consistency(MINI, timeout_s=600)


def test_wine_imports_resolve_to_food_beside_the_written_file(tmp_path: Path) -> None:
    built = build_ontology(ONTOLOGIES / "wine.owl", tmp_path)
    assert [path.name for path in built.imports] == ["food.owl"]
    assert (tmp_path / "food.owl").read_bytes() == (ONTOLOGIES / "food.owl").read_bytes()
    # food.owl imports wine.owl back. The rewritten wine.owl must not be overwritten by the source.
    assert (tmp_path / "wine.owl").read_bytes() != (ONTOLOGIES / "wine.owl").read_bytes()
    assert isomorphic(load_ontology(ONTOLOGIES / "wine.owl").graph, load_ontology(built.path).graph)
    assert load_ontology(built.path).imports == load_ontology(ONTOLOGIES / "wine.owl").imports


def test_output_directory_cannot_be_the_source_directory() -> None:
    with pytest.raises(ValueError, match="directory"):
        build_ontology(MINI, MINI.parent)


def test_disjoint_addition(tmp_path: Path) -> None:
    change = Change(type="disjoint", classes=(NS + "PizzaBase", NS + "CheeseTopping"))
    built = build_ontology(MINI, tmp_path, change)
    assert built.n_axioms_after == built.n_axioms_before + 1
    new = _ids(built.path) - _ids(MINI)
    (axiom,) = [a for a in load_ontology(built.path).axioms() if a.axiom_id in new]
    assert axiom.kind is AxiomKind.DISJOINT_WITH
    assert (axiom.left.iri, axiom.right.iri) == (NS + "CheeseTopping", NS + "PizzaBase")
    assert check_consistency(built.path, timeout_s=600).consistent is True


def test_functional_addition(tmp_path: Path) -> None:
    built = build_ontology(MINI, tmp_path, Change(type="functional", prop=NS + "hasCountry"))
    (axiom,) = [
        a for a in load_ontology(built.path).axioms() if a.axiom_id in _ids(built.path) - _ids(MINI)
    ]
    assert (axiom.kind, axiom.source, axiom.prop) == (
        AxiomKind.FUNCTIONAL,
        "functional",
        NS + "hasCountry",
    )


def test_range_addition(tmp_path: Path) -> None:
    change = Change(type="range", prop=NS + "hasCountry", range_class=NS + "Pizza")
    built = build_ontology(MINI, tmp_path, change)
    (axiom,) = [
        a for a in load_ontology(built.path).axioms() if a.axiom_id in _ids(built.path) - _ids(MINI)
    ]
    assert (axiom.kind, axiom.prop, axiom.right.iri) == (
        AxiomKind.RANGE,
        NS + "hasCountry",
        NS + "Pizza",
    )


@pytest.mark.parametrize(
    "kind, match",
    [
        (AxiomKind.DISJOINT_WITH, {"source": "disjointWith"}),
        (AxiomKind.DISJOINT_WITH, {"source": "AllDisjointClasses"}),
        (AxiomKind.DOMAIN, {"prop": NS + "hasTopping"}),
        (AxiomKind.RANGE, {"prop": NS + "hasBase"}),
        (AxiomKind.FUNCTIONAL, {"prop": NS + "hasBase"}),
        (AxiomKind.FUNCTIONAL, {"source": "inverseFunctional"}),
        (AxiomKind.CARDINALITY, {"source": "subClassOf"}),
        (AxiomKind.CARDINALITY, {"source": "equivalentClass"}),
    ],
)
def test_deletion_removes_exactly_that_axiom(tmp_path: Path, kind, match) -> None:
    axiom = _axiom(kind, **match)
    built = build_ontology(MINI, tmp_path, Change(type="delete", axiom_id=axiom.axiom_id))
    assert built.n_axioms_after == built.n_axioms_before - 1
    assert _ids(MINI) - _ids(built.path) == {axiom.axiom_id}
    assert _ids(built.path) <= _ids(MINI)
    assert check_consistency(built.path, timeout_s=600).error is None


def test_deleting_a_restriction_leaves_no_orphan_blank_nodes(tmp_path: Path) -> None:
    axiom = _axiom(AxiomKind.CARDINALITY, source="subClassOf")
    built = build_ontology(MINI, tmp_path, Change(type="delete", axiom_id=axiom.axiom_id))
    before = len(load_ontology(MINI).graph)
    after = len(load_ontology(built.path).graph)
    # the subClassOf triple plus its restriction node (rdf:type, onProperty, cardinality, ...)
    assert before - after >= 4


def test_adding_an_existing_axiom_is_refused(tmp_path: Path) -> None:
    change = Change(type="functional", prop=NS + "hasBase")
    with pytest.raises(ConstructionError, match="already present"):
        build_ontology(MINI, tmp_path, change)


def test_deleting_an_unknown_axiom_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ConstructionError, match="not in the ontology"):
        build_ontology(MINI, tmp_path, Change(type="delete", axiom_id="0" * 16))


def test_change_fields_must_match_the_type() -> None:
    with pytest.raises(ValidationError):
        Change(type="range", prop=NS + "hasBase")
    with pytest.raises(ValidationError):
        Change(type="disjoint", classes=(NS + "A", NS + "B"), prop=NS + "p")
