"""The draw rule, the delete stratification, and the rejection of nested pairs. Offline."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import yaml
from rdflib import Graph
from typer.testing import CliRunner

from ollab.cli import app
from ollab.core.ontology import load_ontology
from ollab.evolution.candidates import _ancestor_map, compute_candidates
from ollab.evolution.commands import (
    ChangesError,
    candidates_document,
    changes_document,
)
from ollab.evolution.config import EvolutionConfig, sha256_file
from ollab.evolution.construct import Change, ConstructionError
from ollab.evolution.draw import (
    Rejection,
    delete_sublists,
    draw_ontology,
    draw_stratum,
    make_acceptor,
)
from ollab.evolution.start import StartingState, StartUnit, StoredValidation
from ollab.kgen.validate_owl import ConsistencyReport
from tests.support import MINI
from tests.test_evolution_candidates import G1, G2

NS = "http://example.org/mini#"


def _graph(text: str) -> Graph:
    graph = Graph()
    graph.parse(data=text, format="turtle")
    return graph


@pytest.fixture(scope="module")
def ontology():
    return load_ontology(MINI)


@pytest.fixture(scope="module")
def found(ontology):
    return compute_candidates(ontology, [_graph(G1), _graph(G2)])


@pytest.fixture(scope="module")
def delete_kinds(ontology) -> dict[str, str]:
    return {axiom.axiom_id: axiom.kind.value for axiom in ontology.axioms()}


@pytest.fixture(scope="module")
def ancestors(ontology):
    return _ancestor_map(ontology.axioms())


def _accept_all(_change: Change) -> Rejection | None:
    return None


def _values(scan) -> list:
    from ollab.evolution.draw import candidate_value, to_change_from_record

    return [candidate_value(to_change_from_record(item.axiom)) for item in scan.kept]


def _uniform(scans):
    return [s for s in scans if s.stratum == "uniform"]


def test_uniform_draw_follows_the_rule(found, delete_kinds, ancestors) -> None:
    scans = _uniform(draw_ontology(found, "mini", delete_kinds, _accept_all, ancestors))
    assert [(s.type, s.sublist) for s in scans] == [
        ("disjoint", None),
        ("functional", None),
        ("range", None),
        ("delete", "DisjointWith"),
        ("delete", "other"),
    ]
    lists = found.lists["uniform"]
    rng = np.random.default_rng(0)
    expected = {}
    for kind in ("disjoint", "functional", "range"):
        order = rng.permutation(len(lists[kind]))
        expected[kind] = [lists[kind][int(i)] for i in order]
    parts = delete_sublists(lists["delete"], delete_kinds)
    for name in ("DisjointWith", "other"):
        order = rng.permutation(len(parts[name]))
        expected[name] = [parts[name][int(i)] for i in order]
    by_key = {(s.type, s.sublist): s for s in scans}
    assert _values(by_key["disjoint", None]) == expected["disjoint"][:4]
    assert _values(by_key["functional", None]) == expected["functional"][:4]  # only 1 candidate
    assert _values(by_key["range", None]) == expected["range"][:4]
    assert _values(by_key["delete", "DisjointWith"]) == expected["DisjointWith"][:1]
    assert _values(by_key["delete", "other"]) == expected["other"][:1]
    assert by_key["functional", None].short  # needs 4, has 1
    assert not by_key["disjoint", None].short


def test_one_permutation_is_drawn_even_for_an_empty_list(found, delete_kinds, ancestors) -> None:
    """An empty list still consumes its slot, so later types do not depend on its size."""
    lists = dict(found.lists["uniform"])
    sizes = {k: len(v) for k, v in lists.items()}
    lists["functional"] = ()
    scans = draw_stratum("mini", "uniform", lists, sizes, delete_kinds, _accept_all, ancestors)
    rng = np.random.default_rng(0)
    rng.permutation(len(lists["disjoint"]))
    rng.permutation(0)
    order = rng.permutation(len(lists["range"]))
    range_scan = next(s for s in scans if s.type == "range")
    assert _values(range_scan) == [lists["range"][int(i)] for i in order][:4]


def test_each_stratum_has_its_own_generator(found, delete_kinds, ancestors) -> None:
    scans = draw_ontology(found, "mini", delete_kinds, _accept_all, ancestors)
    targeted = next(s for s in scans if s.stratum == "targeted" and s.type == "disjoint")
    uniform = next(s for s in scans if s.stratum == "uniform" and s.type == "disjoint")
    drawn = set(_values(uniform))
    full = found.lists["targeted"]["disjoint"]
    remaining = [pair for pair in full if pair not in drawn]
    assert targeted.n_candidates == len(remaining)
    assert targeted.n_candidates_before_exclusion == len(full)
    order = np.random.default_rng(0).permutation(len(remaining))
    assert _values(targeted) == [remaining[int(i)] for i in order][:2]
    assert not drawn & set(_values(targeted))
    assert all(s.type != "delete" for s in scans if s.stratum == "targeted")


def test_targeted_functional_is_empty_after_the_uniform_draw(
    found, delete_kinds, ancestors
) -> None:
    scans = draw_ontology(found, "mini", delete_kinds, _accept_all, ancestors)
    functional = next(s for s in scans if s.stratum == "targeted" and s.type == "functional")
    assert functional.n_candidates == 0 and functional.kept == () and functional.short


def test_delete_control_is_stratified_by_axiom_type(found, delete_kinds, ancestors) -> None:
    scans = _uniform(draw_ontology(found, "mini", delete_kinds, _accept_all, ancestors))
    first, second = (s for s in scans if s.type == "delete")
    (a,) = _values(first)
    (b,) = _values(second)
    assert delete_kinds[a] == "DisjointWith"
    assert delete_kinds[b] != "DisjointWith"
    assert a in first_sublist(found, delete_kinds)


def first_sublist(found, delete_kinds) -> tuple[str, ...]:
    return delete_sublists(found.lists["uniform"]["delete"], delete_kinds)["DisjointWith"]


def test_delete_control_keeps_one_change_when_a_sublist_has_no_accepted_candidate(
    found, delete_kinds, ancestors
) -> None:
    def reject_disjoint_deletes(change: Change) -> Rejection | None:
        if change.type == "delete" and delete_kinds[change.axiom_id or ""] == "DisjointWith":
            return Rejection(reason="inconsistent_ontology")
        return None

    scans = _uniform(draw_ontology(found, "mini", delete_kinds, reject_disjoint_deletes, ancestors))
    first, second = (s for s in scans if s.type == "delete")
    assert first.kept == () and first.short
    assert first.n_scanned == first.n_candidates == len(first.rejected)
    assert len(second.kept) == 1


def test_delete_control_keeps_one_change_when_a_sublist_is_empty(
    found, delete_kinds, ancestors
) -> None:
    lists = dict(found.lists["uniform"])
    lists["delete"] = tuple(i for i in lists["delete"] if delete_kinds[i] == "DisjointWith")
    sizes = {k: len(v) for k, v in lists.items()}
    scans = draw_stratum("mini", "uniform", lists, sizes, delete_kinds, _accept_all, ancestors)
    first, second = (s for s in scans if s.type == "delete")
    assert len(first.kept) == 1
    assert second.n_candidates == 0 and second.kept == ()


def test_nested_pairs_are_rejected_with_their_reason(found, delete_kinds, ancestors) -> None:
    def reject_nested(change: Change) -> Rejection | None:
        if change.type != "disjoint":
            return None
        first, second = change.classes
        if second in ancestors.get(first, ()) or first in ancestors.get(second, ()):
            return Rejection(
                reason="new_unsatisfiable_classes",
                detail={"n_classes": 1, "classes": [first]},
            )
        return None

    scans = draw_ontology(found, "mini", delete_kinds, reject_nested, ancestors)
    for stratum in ("uniform", "targeted"):
        scan = next(s for s in scans if s.stratum == stratum and s.type == "disjoint")
        for item in scan.kept:
            pair = tuple(item.axiom["classes"])
            assert pair[1] not in ancestors.get(pair[0], ()) | set()
            assert pair[0] not in ancestors.get(pair[1], ())
        assert all(r.reason == "new_unsatisfiable_classes" and r.nested for r in scan.rejected)
        assert all(r.nested is not None for r in scan.rejected)
        # Every kept change lists exactly the rejections that precede it in the scan.
        for item in scan.kept:
            assert item.rejected_before == tuple(
                r for r in scan.rejected if r.scan_index < item.scan_index
            )
    targeted = next(s for s in scans if s.stratum == "targeted" and s.type == "disjoint")
    assert targeted.rejected, "the mini targeted list holds nested pairs"
    assert targeted.n_scanned == len(targeted.kept) + len(targeted.rejected)


def test_a_scan_stops_when_the_quota_is_met(found, delete_kinds, ancestors) -> None:
    scans = _uniform(draw_ontology(found, "mini", delete_kinds, _accept_all, ancestors))
    disjoint = next(s for s in scans if s.type == "disjoint")
    assert disjoint.n_scanned == 4 and disjoint.rejected == ()


def _report(**kw) -> ConsistencyReport:
    values = {"consistent": True, "unsatisfiable_classes": (), "error": None}
    values.update(kw)
    return ConsistencyReport(**values)


class _Built:
    path = Path("unused.owl")


def _acceptor(report: ConsistencyReport, baseline=frozenset(), build=None):
    return make_acceptor(
        MINI,
        baseline,
        600,
        build=build or (lambda *a, **k: _Built()),
        check=lambda *a, **k: report,
    )


CHANGE = Change(type="functional", prop=NS + "hasTopping")


def test_acceptance_compares_unsatisfiable_classes_with_those_of_o() -> None:
    assert _acceptor(_report())(CHANGE) is None
    # A class already unsatisfiable in O does not reject the candidate.
    assert _acceptor(_report(unsatisfiable_classes=("a",)), frozenset({"a"}))(CHANGE) is None
    rejected = _acceptor(_report(unsatisfiable_classes=("a", "b")), frozenset({"a"}))(CHANGE)
    assert rejected is not None and rejected.reason == "new_unsatisfiable_classes"
    assert rejected.detail == {"n_classes": 1, "classes": ["b"]}


def test_acceptance_rejects_inconsistent_and_unfinished_runs() -> None:
    assert _acceptor(_report(consistent=False))(CHANGE).reason == "inconsistent_ontology"
    timeout = _report(consistent=None, error="validation_timeout")
    assert _acceptor(timeout)(CHANGE).reason == "validation_timeout"
    assert _acceptor(_report(consistent=None, error="boom"))(CHANGE).reason == "reasoner_error"


def test_acceptance_rejects_a_construction_error() -> None:
    def build(*_a, **_k):
        raise ConstructionError("already present")

    rejected = _acceptor(_report(), build=build)(CHANGE)
    assert rejected.reason == "construction_error"
    assert rejected.detail == {"message": "already present"}


def test_acceptance_reads_no_graph() -> None:
    import ollab.evolution.draw as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "validate_shacl" not in source
    assert "turtle" not in source.replace("tempfile", "")


def _state(ontology: str = "mini") -> StartingState:
    stored = StoredValidation(
        consistent=True,
        unsatisfiable_classes=(),
        error=None,
        shacl_ran=True,
        messages=(),
        n_violations=0,
    )
    units = tuple(
        StartUnit(ontology=ontology, target_class=f"{NS}C{i}", turtle=text, stored=stored)
        for i, text in enumerate((G1, G2))
    )
    return StartingState(
        ontology=ontology,
        source_sha256="0" * 64,
        baseline_consistent=True,
        baseline_unsatisfiable_classes=(),
        baseline_error=None,
        units=units,
        excluded=(),
    )


def _config(output: Path) -> EvolutionConfig:
    return EvolutionConfig(
        ontologies=(MINI,),
        start=output,
        output=output,
        model="m",
        prompt_version="v3",
        temperature=0,
        max_tokens=10,
        num_ctx=16384,
        n_individuals=2,
        validation_timeout_s=600,
    )


def _prepare(tmp_path: Path, *, lock: dict | None = None, candidates: bool = True):
    tmp_path.mkdir(parents=True, exist_ok=True)
    config = _config(tmp_path / "out")
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(json.loads(config.model_dump_json())), encoding="utf-8")
    config.output.mkdir()
    load = lambda *a, **k: _state()  # noqa: E731
    if candidates:
        document = candidates_document(config, config_path=config_path, load=load)
        (config.output / "candidates.json").write_text(json.dumps(document), encoding="utf-8")
    if lock is not None:
        (config.output / "lock.json").write_text(json.dumps(lock), encoding="utf-8")
    return config, config_path, load


def _run(tmp_path, accept=None, **kw):
    config, config_path, load = _prepare(tmp_path, **kw)
    document = changes_document(
        config,
        config_path=config_path,
        load=load,
        check=lambda *a, **k: _report(),
        make_accept=lambda *a, **k: accept or _accept_all,
    )
    return config, config_path, document


def test_changes_document_numbers_and_identifies_changes(tmp_path: Path) -> None:
    config, config_path, document = _run(tmp_path, lock={"passed": True})
    changes = document["changes"]
    assert document["n_changes"] == len(changes) > 0
    assert [c["k"] for c in changes] == list(range(len(changes)))
    strata = [c["stratum"] for c in changes]
    assert strata == sorted(strata, key=("uniform", "targeted").index)  # uniform first
    assert len({c["id"] for c in changes}) == len(changes)
    for change in changes:
        assert change["id"].startswith(f"mini-{change['stratum']}-{change['type']}-")
        assert {"axiom", "n_candidates", "rejected_before", "scan_index", "ontology"} <= set(change)
    assert document["candidates_sha256"] == sha256_file(config.output / "candidates.json")
    assert document["config_sha256"] == sha256_file(config_path)
    assert document["protocol_sha256"] == sha256_file(Path("docs/evolution.md"))
    assert document["seed"] == 0
    # The same inputs give the same ids and the same file.
    again = _run(tmp_path / "again", lock={"passed": True})[2]
    assert [c["id"] for c in again["changes"]] == [c["id"] for c in changes]


def test_changes_document_refuses_without_a_passed_lock(tmp_path: Path) -> None:
    with pytest.raises(ChangesError, match="lock"):
        _run(tmp_path / "a", lock=None)
    with pytest.raises(ChangesError, match="did not pass"):
        _run(tmp_path / "b", lock={"passed": False})


def test_changes_document_refuses_stale_candidate_counts(tmp_path: Path) -> None:
    config, config_path, load = _prepare(tmp_path, lock={"passed": True})
    path = config.output / "candidates.json"
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["ontologies"]["mini"]["candidates"]["uniform"]["range"]["n_candidates"] += 1
    path.write_text(json.dumps(stored), encoding="utf-8")
    with pytest.raises(ChangesError, match="candidates.json"):
        changes_document(
            config,
            config_path=config_path,
            load=load,
            check=lambda *a, **k: _report(),
            make_accept=lambda *a, **k: _accept_all,
        )


def test_changes_cli_is_registered() -> None:
    result = CliRunner().invoke(app, ["evolution", "changes", "--help"])
    assert result.exit_code == 0
    assert "--config" in result.output
