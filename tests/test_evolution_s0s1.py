"""S0 and S1: the definitions on hand-built cases, the timeout, the archive, and resumption.

Everything is offline. HermiT and SHACL are replaced by stubs, ``build_ontology`` is the real one.
"""

from __future__ import annotations

import json
from collections import namedtuple
from pathlib import Path

import pytest
import yaml
from rdflib import Graph

from ollab.core.ontology import load_ontology
from ollab.evolution import construct as construct_module
from ollab.evolution.config import sha256_file
from ollab.evolution.definitions import induced_set, make_sets, signature_of_graph
from ollab.evolution.s0s1 import S0S1Error, change_signature, run_s0s1, score_s1
from ollab.kgen.validate_owl import ConsistencyReport
from tests.support import MINI
from tests.test_evolution_candidates import G1
from tests.test_evolution_draw import _config, _state

NS = "http://example.org/mini#"
Row = namedtuple("Row", "message")


def _n(name: str) -> str:
    return NS + name


# ---------------------------------------------------------------- definitions


def _sets(consistent=True, unsat=(), messages=(), base=True, base_unsat=(), error=None):
    return make_sets(
        consistent=consistent,
        error=error,
        unsatisfiable_classes=unsat,
        messages=messages,
        baseline_consistent=base,
        baseline_unsatisfiable=base_unsat,
    )


def test_sets_m_i_u() -> None:
    ok = _sets(unsat=("a", "b"), messages=("m2", "m1", "m1"), base_unsat=("a",))
    assert ok.messages == ("m1", "m2")  # distinct, sorted
    assert ok.inconsistent is False
    assert ok.new_unsatisfiable == ("b",)  # the baseline class is not counted
    inconsistent = _sets(consistent=False, unsat=("zzz",))
    assert inconsistent.inconsistent is True
    assert inconsistent.new_unsatisfiable == ()  # the convention: empty, not null
    timeout = _sets(consistent=None, error="validation_timeout")
    assert timeout.inconsistent is None and timeout.new_unsatisfiable is None
    no_baseline = _sets(base=None)
    assert no_baseline.inconsistent is False and no_baseline.new_unsatisfiable is None
    assert not no_baseline.hermit_finished


def test_induced_set_is_the_union_of_three_parts() -> None:
    old = _sets(messages=("m1",), unsat=("u0",), base_unsat=())
    new = _sets(messages=("m1", "m2", "m3"), unsat=("u0", "u1"))
    induced = induced_set(old, new)
    assert induced.shacl_part == ("m2", "m3")
    assert induced.unsatisfiability_part == ("u1",)
    assert induced.inconsistency_part == 0
    assert induced.size == 3 and induced.invalidated is True


def test_a_new_inconsistency_counts_as_one_element() -> None:
    induced = induced_set(_sets(), _sets(consistent=False))
    assert induced.inconsistency_part == 1 and induced.size == 1 and induced.invalidated is True
    assert induced.unsatisfiability_part == ()


def test_inconsistent_against_both_has_no_induced_inconsistency_or_class() -> None:
    both = induced_set(_sets(consistent=False), _sets(consistent=False))
    assert both.size == 0 and both.invalidated is False
    assert both.inconsistent_O is True


def test_a_unit_inconsistent_against_o_reads_every_class_as_induced() -> None:
    induced = induced_set(_sets(consistent=False), _sets(unsat=("c1", "c2")))
    assert induced.unsatisfiability_part == ("c1", "c2")
    assert induced.inconsistent_O is True and induced.invalidated is True


def test_a_deletion_that_removes_a_message_induces_nothing() -> None:
    induced = induced_set(_sets(messages=("m1",)), _sets())
    assert induced.size == 0 and induced.invalidated is False


def test_status_is_null_only_when_hermit_does_not_finish() -> None:
    timeout = _sets(consistent=None, error="validation_timeout")
    unit = induced_set(_sets(), timeout)
    assert unit.invalidated is None and "validation_timeout" in unit.status_reason
    assert induced_set(timeout, _sets()).invalidated is None
    # A non-empty SHACL part invalidates the unit even though HermiT did not finish.
    unit = induced_set(_sets(), _sets(consistent=None, error="validation_timeout", messages=("m",)))
    assert unit.invalidated is True and unit.shacl_part == ("m",)
    assert unit.inconsistency_part == 0 and unit.unsatisfiability_part == ()


def test_signature_of_a_graph_skips_rdf_type_and_literals() -> None:
    graph = Graph()
    graph.parse(data=G1, format="turtle")
    assert signature_of_graph(graph) == frozenset(
        _n(x) for x in ("NamedPizza", "CheeseTopping", "PizzaBase", "hasTopping")
    )


# ------------------------------------------------------------------------ S1


def _entry(k: int, kind: str, **fields) -> dict:
    axiom = {"type": kind, **fields}
    return {"id": f"mini-uniform-{kind}-{k}", "k": k, "ontology": "mini", "axiom": axiom}


def _mini_delete_entry() -> dict:
    ontology = load_ontology(MINI)
    axiom = next(
        a
        for a in ontology.axioms()
        if a.kind.value == "DisjointWith" and a.source == "disjointWith"
    )
    return _entry(1, "delete", axiom_id=axiom.axiom_id)


def test_change_signature_adds_asserted_subclasses(tmp_path: Path) -> None:
    from ollab.evolution.construct import Change, build_ontology

    original = load_ontology(MINI)
    entry = _entry(0, "disjoint", classes=[_n("Pizza"), _n("PizzaBase")])
    built = build_ontology(
        MINI, tmp_path, Change(type="disjoint", classes=entry["axiom"]["classes"])
    )
    signature = change_signature(entry, original, load_ontology(built.path))
    assert {_n("Pizza"), _n("PizzaBase"), _n("NamedPizza")} <= signature
    assert _n("CheeseTopping") not in signature  # under PizzaTopping, not named
    functional = _entry(2, "functional", prop=_n("hasTopping"))
    assert change_signature(functional, original, original) == {_n("hasTopping")}


def test_deletion_signature_is_read_in_o(tmp_path: Path) -> None:
    original = load_ontology(MINI)
    signature = change_signature(_mini_delete_entry(), original, original)
    # Pizza and PizzaTopping are the two classes of the asserted DisjointWith.
    assert {_n("Pizza"), _n("PizzaTopping"), _n("NamedPizza"), _n("CheeseTopping")} <= signature


def test_score_s1_formulas_and_nulls() -> None:
    def unit(name, flagged, invalidated, seconds):
        return {
            "target_class": name,
            "flagged": flagged,
            "invalidated": invalidated,
            "validate_elapsed_s": seconds,
        }

    units = [
        unit("a", True, True, 10.0),
        unit("b", True, False, 20.0),
        unit("c", False, True, 30.0),  # missed
        unit("d", False, False, 40.0),
        unit("e", True, None, 50.0),  # null status: out of F and V
        unit("f", False, None, 60.0),
    ]
    score = score_s1(units, s1_elapsed_s=3.0)
    assert score["n_flagged"] == 2 and score["n_invalidated"] == 2
    assert score["recall"] == 0.5 and score["precision"] == 0.5
    assert score["missed"] == ["c"] and score["false_flags"] == ["b"]
    assert score["n_null_status"] == 2
    assert score["s0_unflagged_validate_s"] == 130.0  # c + d + f
    assert score["validation_s_saved"] == 127.0
    none = score_s1([unit("a", False, False, 5.0)], 1.0)
    assert none["recall"] is None and none["precision"] is None


# ------------------------------------------------ run, archive, resume, timeout


class Stub:
    """A counting stand-in for ``check_consistency``. ``fail_on`` raises on that call number."""

    def __init__(self, fail_on: int | None = None, timeout_on: str | None = None):
        self.calls: list[str | None] = []
        self.fail_on = fail_on
        self.timeout_on = timeout_on

    def __call__(self, path, turtle=None, *, timeout_s=None):
        self.calls.append(turtle)
        if self.fail_on is not None and len(self.calls) == self.fail_on:
            raise RuntimeError("interrupted")
        assert timeout_s == 600
        if turtle is not None and self.timeout_on and self.timeout_on in turtle:
            return ConsistencyReport(
                consistent=None, unsatisfiable_classes=(), error="validation_timeout"
            )
        if turtle is not None and "x2" in turtle:  # the G1 unit is inconsistent under O'
            return ConsistencyReport(consistent=False, unsatisfiable_classes=(), error=None)
        return ConsistencyReport(consistent=True, unsatisfiable_classes=(), error=None)


def shacl_stub(path, turtle, shapes):
    rows = (Row("too many toppings"),) if "x1" in turtle else ()
    return (not rows), rows


@pytest.fixture
def env(tmp_path: Path):
    output = tmp_path / "out"
    output.mkdir()
    config = _config(output)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(json.loads(config.model_dump_json())), encoding="utf-8")
    entries = [
        _entry(0, "disjoint", classes=[_n("CheeseTopping"), _n("PizzaBase")]),
        _mini_delete_entry(),
        _entry(2, "functional", prop=_n("hasTopping")),
    ]
    entries[1]["k"] = 1
    (output / "changes.json").write_text(json.dumps({"changes": entries}), encoding="utf-8")
    (output / "lock.json").write_text(
        json.dumps(
            {
                "passed": True,
                "validation_timeout_s": 600,
                "construction_script_sha256": sha256_file(Path(construct_module.__file__)),
            }
        ),
        encoding="utf-8",
    )
    return config, config_path, tmp_path / "results", entries


def _run(env, check, **kw):
    config, config_path, results, _entries = env
    return run_s0s1(
        config,
        config_path=config_path,
        output=results,
        load=lambda *a, **k: _state(),
        check=check,
        shacl=shacl_stub,
        **kw,
    )


def _file(env, entry_index: int) -> Path:
    entry = env[3][entry_index]
    return env[2] / "mini" / f"{entry['id']}.json"


def test_run_writes_a_file_per_change_in_file_order(env) -> None:
    done = _run(env, Stub())
    assert [status for _id, status, _p in done] == ["run"] * 3
    assert [i for i, _s, _p in done] == [e["id"] for e in env[3]]
    first = json.loads(_file(env, 0).read_text(encoding="utf-8"))
    assert first["hashes"]["changes_sha256"] == sha256_file(env[0].output / "changes.json")
    assert first["hashes"]["config_sha256"] == sha256_file(env[1])
    assert first["hashes"]["lock_passed"] is True
    units = {u["target_class"].rsplit("C", 1)[-1]: u for u in first["s0"]["units"]}
    # Unit 0 (G1): inconsistent under O', a new SHACL message. Unit 1 (G2): nothing.
    assert units["0"]["invalidated"] is True
    assert units["0"]["induced"]["shacl_part"] == ["too many toppings"]
    assert units["0"]["induced"]["inconsistency_part"] == 1
    assert units["1"]["invalidated"] is False
    assert first["s0"]["summary"]["n_induced_violations"] == 2
    assert first["s0"]["summary"]["n_invalidated"] == 1
    assert not list(env[2].rglob("*.tmp"))
    archive = env[2] / "mini" / env[3][0]["id"] / "validations.jsonl"
    kinds = [json.loads(x)["kind"] for x in archive.read_text(encoding="utf-8").splitlines()]
    assert kinds == ["baseline", "unit", "unit"]


def test_s1_is_scored_against_s0_in_the_same_file(env) -> None:
    _run(env, Stub())
    document = json.loads(_file(env, 0).read_text(encoding="utf-8"))
    scored = document["s1"]["scored_against_s0"]
    flagged = {u["target_class"] for u in document["s1"]["units"] if u["flagged"]}
    invalid = {u["target_class"] for u in document["s0"]["units"] if u["invalidated"]}
    assert scored["n_flagged"] == len(flagged)
    assert scored["n_invalidated"] == len(invalid)
    assert scored["recall"] == len(flagged & invalid) / len(invalid)
    unflagged = sum(
        u["validate_elapsed_s"] for u in document["s0"]["units"] if u["target_class"] not in flagged
    )
    assert scored["s0_unflagged_validate_s"] == pytest.approx(unflagged)
    assert scored["validation_s_saved"] == pytest.approx(
        unflagged - document["s1"]["total_elapsed_s"]
    )
    # The functional change on hasTopping flags the unit that uses it and not the other.
    functional = json.loads(_file(env, 2).read_text(encoding="utf-8"))
    by_unit = {
        u["target_class"].rsplit("C", 1)[-1]: u["flagged"] for u in functional["s1"]["units"]
    }
    assert by_unit == {"0": True, "1": False}


def test_a_finished_change_is_skipped(env) -> None:
    _run(env, Stub())
    again = Stub()
    done = _run(env, again)
    assert [status for _i, status, _p in done] == ["skipped"] * 3
    assert again.calls == []


def test_an_interrupted_change_keeps_its_archived_units(env) -> None:
    broken = Stub(fail_on=3)  # baseline, unit 1, then unit 2 fails
    with pytest.raises(RuntimeError, match="interrupted"):
        _run(env, broken)
    assert not _file(env, 0).exists()
    archive = env[2] / "mini" / env[3][0]["id"] / "validations.jsonl"
    before = archive.read_text(encoding="utf-8")
    assert [json.loads(x)["kind"] for x in before.splitlines()] == ["baseline", "unit"]
    archived = json.loads(before.splitlines()[1])["report"]
    resumed = Stub()
    _run(env, resumed)
    # Change 0 validated only its second unit. The two other changes ran from their start.
    assert resumed.calls[0] is not None and "y1" in resumed.calls[0]
    assert len(resumed.calls) == 1 + 3 + 3
    after = archive.read_text(encoding="utf-8")
    assert after.startswith(before)  # append-only: the old lines are untouched
    document = json.loads(_file(env, 0).read_text(encoding="utf-8"))
    first = next(u for u in document["s0"]["units"] if u["resumed"])
    assert first["validate_elapsed_s"] == archived["validate_elapsed_s"]
    assert document["n_resumed_units"] == 1


def test_a_cut_last_line_is_ignored_and_the_unit_is_validated_again(env) -> None:
    with pytest.raises(RuntimeError):
        _run(env, Stub(fail_on=3))
    archive = env[2] / "mini" / env[3][0]["id"] / "validations.jsonl"
    with archive.open("a", encoding="utf-8") as handle:
        handle.write('{"kind": "unit", "change_id"')  # the process died in the middle of a write
    resumed = Stub()
    _run(env, resumed)
    assert "y1" in resumed.calls[0]
    assert json.loads(_file(env, 0).read_text(encoding="utf-8"))["n_resumed_units"] == 1


def test_archive_lines_of_another_run_are_refused(env) -> None:
    with pytest.raises(RuntimeError):
        _run(env, Stub(fail_on=3))
    env[1].write_text(env[1].read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")
    with pytest.raises(S0S1Error, match="config_sha256"):
        _run(env, Stub())


def test_a_timeout_is_recorded_excluded_and_counted(env) -> None:
    _run(env, Stub(timeout_on="y1"))  # the second unit does not finish
    document = json.loads(_file(env, 0).read_text(encoding="utf-8"))
    unit = next(u for u in document["s0"]["units"] if u["target_class"].endswith("C1"))
    assert unit["against_Oprime"]["consistent"] is None
    assert unit["against_Oprime"]["error"] == "validation_timeout"
    assert unit["against_Oprime"]["new_unsatisfiable"] is None
    assert unit["invalidated"] is None and "validation_timeout" in unit["status_reason"]
    summary = document["s0"]["summary"]
    assert summary["n_timeout_Oprime"] == 1 and summary["n_status_null"] == 1
    assert summary["timeout_Oprime"] == [unit["target_class"]]
    scored = document["s1"]["scored_against_s0"]
    assert scored["n_null_status"] == 1  # out of both F and V
    # SHACL ran on the expired unit, as in Phase 2: the limit covers HermiT only.
    assert unit["n_violations_Oprime"] == 0 and unit["shacl_elapsed_s"] >= 0


def test_the_run_refuses_a_lock_that_did_not_pass_or_is_stale(env) -> None:
    lock = env[0].output / "lock.json"
    original = json.loads(lock.read_text(encoding="utf-8"))
    lock.write_text(json.dumps({**original, "passed": False}), encoding="utf-8")
    with pytest.raises(S0S1Error, match="did not pass"):
        _run(env, Stub())
    lock.write_text(
        json.dumps({**original, "construction_script_sha256": "0" * 64}), encoding="utf-8"
    )
    with pytest.raises(S0S1Error, match="construction script"):
        _run(env, Stub())


def test_only_filters_by_change_id_and_rejects_unknown_ids(env) -> None:
    done = _run(env, Stub(), only=(env[3][2]["id"],))
    assert [i for i, _s, _p in done] == [env[3][2]["id"]]
    assert not _file(env, 0).exists()
    with pytest.raises(S0S1Error, match="unknown"):
        _run(env, Stub(), only=("nope",))


def test_no_model_is_called() -> None:
    import ollab.evolution.s0s1 as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "ollab.core.llm" not in source and "generate_individuals" not in source
