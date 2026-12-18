"""Starting state and lock, on a small stored run produced offline with the mock provider."""

from __future__ import annotations

import json
from functools import partial
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

import ollab.evolution.lock as lock_module
from ollab.cli import app
from ollab.core.llm import make_client
from ollab.evolution.commands import candidates_document
from ollab.evolution.config import EvolutionConfig
from ollab.evolution.lock import compare_baseline, compare_unit, run_lock
from ollab.evolution.start import StartingStateError, StoredValidation, load_starting_state
from ollab.kgen.run import KgenConfig, execute_suite, write_suite
from ollab.kgen.validate_owl import ConsistencyReport
from tests.support import MINI

N_UNITS = 3
load3 = partial(load_starting_state, expected_units=N_UNITS)


def _responder(request) -> str:
    """Turtle for every class except one, whose answer does not parse."""
    line = next(row for row in request.prompt.splitlines() if row.startswith("Target class:"))
    name = line.split(":")[-1].strip()
    if name == "MeatTopping":
        return "this is not turtle ((("
    return f"ind:a1 a :{name} .\nind:a2 a :{name}, :PizzaBase .\n"


@pytest.fixture(scope="module")
def stored(tmp_path_factory) -> Path:
    """A stored run in the shape of results/kgen_main: one document, one archive."""
    root = tmp_path_factory.mktemp("kgen_main")
    config = KgenConfig(
        ontologies=[MINI],
        n_classes=N_UNITS,
        n_individuals=2,
        seeds=[0],
        conditions=["A1"],
        provider="mock",
        model="mock-1",
        temperature=0,
        max_tokens=500,
        prompt_version="v3",
        output=root,
        validate=True,
        validation_timeout_s=600,
    )
    client = make_client("mock", responder=_responder)
    documents, summary = execute_suite(config, client=client)
    write_suite(root, documents, summary)
    return root


def _config(start: Path, output: Path) -> EvolutionConfig:
    return EvolutionConfig(
        ontologies=(MINI,),
        start=start,
        output=output,
        model="mock-1",
        prompt_version="v3",
        temperature=0,
        max_tokens=500,
        num_ctx=16384,
        n_individuals=2,
        validation_timeout_s=600,
    )


def test_starting_state_reads_units_and_excludes_unparsed_graphs(
    stored: Path, tmp_path: Path
) -> None:
    state = load3(_config(stored, tmp_path), MINI)
    assert state.ontology == "mini"
    assert state.n_units == N_UNITS
    document = json.loads((stored / "mini.json").read_text(encoding="utf-8"))
    unparsed = [
        r["generation"]["target_class"]
        for r in document["records"]
        if not r["generation"]["prefix_completed_parse_ok"]
    ]
    assert [(item.target_class, item.reason) for item in state.excluded] == [
        (target, "parse_failed") for target in unparsed
    ]
    assert state.n_excluded == len(unparsed)
    for unit in state.units:
        assert unit.turtle.startswith("@prefix")
        assert len(unit.graph()) > 0
        assert unit.stored.consistent is not None
        assert unit.stored.shacl_ran


def test_default_expects_thirty_units(stored: Path, tmp_path: Path) -> None:
    with pytest.raises(StartingStateError, match="expected 30"):
        load_starting_state(_config(stored, tmp_path), MINI)


def test_starting_state_refuses_a_config_that_disagrees(stored: Path, tmp_path: Path) -> None:
    config = _config(stored, tmp_path).model_copy(update={"prompt_version": "v2"})
    with pytest.raises(StartingStateError, match="prompt_version"):
        load3(config, MINI)


def test_starting_state_refuses_text_that_differs_from_the_archive(
    stored: Path, tmp_path: Path
) -> None:
    copy = tmp_path / "copy"
    copy.mkdir()
    (copy / "mini.json").write_bytes((stored / "mini.json").read_bytes())
    rows = (stored / "raw_completions.jsonl").read_text(encoding="utf-8").splitlines()
    first = json.loads(rows[0])
    first["raw_text"] += "\n# edited"
    rows[0] = json.dumps(first)
    (copy / "raw_completions.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    with pytest.raises(StartingStateError, match="raw_completions"):
        load3(_config(copy, tmp_path), MINI)


def test_candidates_document_reads_no_validation(stored: Path, tmp_path: Path, monkeypatch) -> None:
    import ollab.kgen.validate_owl as validate_owl
    import ollab.kgen.validate_shacl as validate_shacl

    def refuse(*args, **kwargs):
        raise AssertionError("a validator was called while counting candidates")

    monkeypatch.setattr(validate_owl, "check_consistency", refuse)
    monkeypatch.setattr(validate_shacl, "validate_shacl", refuse)
    document = candidates_document(_config(stored, tmp_path), load=load3)
    entry = document["ontologies"]["mini"]
    assert entry["n_units"] == N_UNITS
    assert set(entry["candidates"]) == {"uniform", "targeted"}
    assert set(entry["candidates"]["targeted"]) == {"disjoint", "functional", "range"}
    assert entry["candidates"]["uniform"]["delete"]["needed"] == 2


def test_lock_passes_when_the_rewritten_ontology_reproduces_the_stored_validation(
    stored: Path, tmp_path: Path
) -> None:
    result = run_lock(_config(stored, tmp_path), load=load3)
    assert result.passed
    (entry,) = result.ontologies
    assert entry.differences == ()
    assert entry.n_compared == N_UNITS - entry.n_excluded
    assert (tmp_path / "lock" / "mini" / "mini.owl").is_file()


def test_lock_reports_a_difference_in_each_compared_value(stored: Path, tmp_path: Path) -> None:
    base = load3(_config(stored, tmp_path), MINI)
    first = base.units[0]
    wrong = first.stored.model_copy(update={"messages": ("a message that never occurs",)})
    state = base.model_copy(
        update={"units": (first.model_copy(update={"stored": wrong}), *base.units[1:])}
    )
    result = run_lock(_config(stored, tmp_path), load=lambda *a, **k: state)
    assert not result.passed
    (difference,) = result.ontologies[0].differences
    assert (difference.target_class, difference.field) == (first.target_class, "shacl_messages")

    bad_baseline = base.model_copy(update={"baseline_unsatisfiable_classes": ("http://x#Y",)})
    result = run_lock(_config(stored, tmp_path), load=lambda *a, **k: bad_baseline)
    assert [d.field for d in result.ontologies[0].differences] == ["baseline_unsatisfiable_classes"]


def _report(consistent, unsat=(), error=None) -> ConsistencyReport:
    return ConsistencyReport(consistent=consistent, unsatisfiable_classes=unsat, error=error)


def _stored(consistent, unsat=(), messages=()) -> StoredValidation:
    return StoredValidation(
        consistent=consistent,
        unsatisfiable_classes=unsat,
        error=None,
        shacl_ran=True,
        messages=messages,
        n_violations=len(messages),
    )


def test_compare_unit_rules() -> None:
    same = compare_unit("c", _stored(True, ("u",), ("m",)), _report(True, ("u",)), frozenset({"m"}))
    assert same == []
    fields = {d.field for d in compare_unit("c", _stored(True), _report(False), frozenset())}
    assert fields == {"consistent"}
    fields = {d.field for d in compare_unit("c", _stored(True, ("u",)), _report(True), frozenset())}
    assert fields == {"unsatisfiable_classes"}
    # An expired run now, against a finished run stored, is a difference.
    expired = _report(None, error="validation_timeout")
    assert [d.field for d in compare_unit("c", _stored(True), expired, frozenset())] == [
        "consistent"
    ]
    # A stored null is compared on SHACL messages only.
    assert compare_unit("c", _stored(None), _report(True, ("x",)), frozenset()) == []
    assert [d.field for d in compare_unit("c", _stored(None), _report(True), frozenset({"m"}))] == [
        "shacl_messages"
    ]


def test_compare_baseline(stored: Path, tmp_path: Path) -> None:
    state = load3(_config(stored, tmp_path), MINI)
    same = _report(state.baseline_consistent, state.baseline_unsatisfiable_classes)
    assert compare_baseline(state, same) == []
    other = _report(
        state.baseline_consistent, (*state.baseline_unsatisfiable_classes, "http://x#Y")
    )
    assert [d.field for d in compare_baseline(state, other)] == ["baseline_unsatisfiable_classes"]
    assert [d.field for d in compare_baseline(state, _report(False))] == ["baseline_consistent"]


def test_lock_command_exits_non_zero_on_a_difference(
    stored: Path, tmp_path: Path, monkeypatch
) -> None:
    config = tmp_path / "evolution.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "ontologies": [str(MINI)],
                "start": str(stored),
                "output": str(tmp_path / "out"),
                "model": "mock-1",
                "prompt_version": "v3",
                "temperature": 0,
                "max_tokens": 500,
                "num_ctx": 16384,
                "n_individuals": 2,
                "validation_timeout_s": 600,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(lock_module, "load_starting_state", load3)
    # Every validation now claims the ontology is inconsistent, which the stored run does not.
    monkeypatch.setattr(lock_module, "check_consistency", lambda *a, **k: _report(False))
    result = CliRunner().invoke(app, ["evolution", "lock", "--config", str(config)])
    assert result.exit_code == 1
    written = json.loads((tmp_path / "out" / "lock.json").read_text(encoding="utf-8"))
    assert written["passed"] is False
    assert written["ontologies"][0]["differences"]
    assert written["validation_timeout_s"] == 600
    assert len(written["construction_script_sha256"]) == 64


def test_candidates_command_writes_candidates_json(
    stored: Path, tmp_path: Path, monkeypatch
) -> None:
    import ollab.evolution.commands as commands

    config = tmp_path / "evolution.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "ontologies": [str(MINI)],
                "start": str(stored),
                "output": str(tmp_path / "out"),
                "model": "mock-1",
                "prompt_version": "v3",
                "temperature": 0,
                "max_tokens": 500,
                "num_ctx": 16384,
                "n_individuals": 2,
                "validation_timeout_s": 600,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(commands, "load_starting_state", load3)
    result = CliRunner().invoke(app, ["evolution", "candidates", "--config", str(config)])
    assert result.exit_code == 0, result.output
    written = json.loads((tmp_path / "out" / "candidates.json").read_text(encoding="utf-8"))
    assert written["ontologies"]["mini"]["n_units"] == N_UNITS
    assert "short_lists" in written


def test_config_without_timeout_is_rejected_by_the_commands(tmp_path: Path) -> None:
    config = tmp_path / "bad.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "ontologies": [str(MINI)],
                "model": "m",
                "prompt_version": "v3",
                "temperature": 0,
                "max_tokens": 1,
                "num_ctx": 1,
                "n_individuals": 1,
            }
        ),
        encoding="utf-8",
    )
    result = CliRunner().invoke(app, ["evolution", "candidates", "--config", str(config)])
    assert result.exit_code != 0
    assert "validation_timeout_s" in str(result.exception)
