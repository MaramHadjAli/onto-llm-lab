"""S2, S2c and S3: replicate indexes, the prompts, the feedback, resumption, the timeout, skips.

Everything is offline. HermiT and SHACL are stubs, the LLM is a fake provider named ``ollama`` (so
that token counts are kept) behind the real client and the real disk cache. ``build_ontology``,
the prompts and the parsing are the real ones.
"""

from __future__ import annotations

import json
import re
from collections import namedtuple
from pathlib import Path

import pytest
import yaml

from ollab.core.llm import LLMClient, LLMRequest, RawCompletion
from ollab.core.ontology import load_ontology
from ollab.evolution import construct as construct_module
from ollab.evolution.config import sha256_file
from ollab.evolution.construct import Change, build_ontology
from ollab.evolution.definitions import make_sets
from ollab.evolution.s0s1 import S0S1Error, run_s0s1
from ollab.evolution.start import StartingState, StartUnit, StoredValidation
from ollab.evolution.treat import (
    TreatError,
    TreatmentArchive,
    evaluate_unit,
    paired,
    replicate_index,
    run_treatments,
    summarize,
)
from ollab.kgen.generate import build_prompt
from ollab.kgen.validate_owl import ConsistencyReport
from tests.support import MINI
from tests.test_evolution_draw import _config

NS = "http://example.org/mini#"
HEAD = f"@prefix : <{NS}> .\n@prefix ex: <http://ollab.local/t/> .\n"
Row = namedtuple("Row", "message")
K = 2  # the position of the first change: S2 = 7, S2c = 8, S3 = 9


def _n(name: str) -> str:
    return NS + name


G0_RAW = {
    "CheeseTopping": "ind:VIOLx1 a :CheeseTopping .",
    "PizzaBase": "ind:INCONSx2 a :PizzaBase .",
    "MeatTopping": "ind:VIOLx3 a :MeatTopping .",
    "Pizza": "ind:x4 a :Pizza .",
}


def _turtle(name: str) -> str:
    return HEAD + G0_RAW[name].replace("ind:", "ex:") + "\n"


def _state() -> StartingState:
    stored = StoredValidation(
        consistent=True,
        unsatisfiable_classes=(),
        error=None,
        shacl_ran=True,
        messages=(),
        n_violations=0,
    )
    units = tuple(
        StartUnit(ontology="mini", target_class=_n(name), turtle=_turtle(name), stored=stored)
        for name in sorted(G0_RAW)
    )
    return StartingState(
        ontology="mini",
        source_sha256="0" * 64,
        baseline_consistent=True,
        baseline_unsatisfiable_classes=(),
        baseline_error=None,
        units=units,
        excluded=(),
    )


def _raws() -> dict[str, str]:
    return {_n(name): text for name, text in G0_RAW.items()}


def check_stub(path, turtle=None, *, timeout_s=None):
    assert timeout_s == 600
    if turtle is not None and "TIMEOUT" in turtle:
        return ConsistencyReport(
            consistent=None, unsatisfiable_classes=(), error="validation_timeout"
        )
    if turtle is not None and "INCONS" in turtle:
        return ConsistencyReport(consistent=False, unsatisfiable_classes=(), error=None)
    return ConsistencyReport(consistent=True, unsatisfiable_classes=(), error=None)


def shacl_stub(path, turtle, shapes):
    rows = (Row("viol"),) if "VIOL" in turtle else ()
    return (not rows), rows


def shacl_clean(path, turtle, shapes):
    return True, ()


class FakeOllama:
    """A provider named ``ollama``: token counts are kept. It records every request."""

    name = "ollama"
    endpoint = "http://fake:11434"
    num_ctx = 16384

    def __init__(self, fail_on: int | None = None) -> None:
        self.requests: list[LLMRequest] = []
        self.repairs: dict[str, int] = {}
        self.fail_on = fail_on

    def complete(self, request: LLMRequest) -> RawCompletion:
        self.requests.append(request)
        if self.fail_on is not None and len(self.requests) == self.fail_on:
            raise RuntimeError("interrupted")
        text = self.respond(request)
        return RawCompletion(
            text=text,
            model=request.model,
            prompt_tokens=len(request.prompt.split()),
            completion_tokens=len(text.split()),
            usage_source="provider",
            done_reason="stop",
        )

    def respond(self, request: LLMRequest) -> str:
        target = re.search(r"Target class: :(\w+)", request.prompt).group(1)
        clean = f"ind:g1 a :{target} ."
        if "Corrected Turtle:" in request.prompt:  # an S3 repair call
            self.repairs[target] = self.repairs.get(target, 0) + 1
            round_ = self.repairs[target]
            if target == "CheeseTopping":
                return f"ind:VIOL1 a :{target} ." if round_ == 1 else clean
            if target == "PizzaBase":
                return f"ind:INCONS1 a :{target} ."
            return clean
        s2 = request.replicate_index == replicate_index("S2", K)
        if target == "CheeseTopping":
            return clean if s2 else f"ind:VIOL1 a :{target} ."
        if target == "PizzaBase":
            return "this is not turtle ((" if s2 else f"ind:TIMEOUT1 a :{target} ."
        return f"ind:VIOL1 a :{target} ." if s2 else clean


def _entry(k: int, kind: str, **fields) -> dict:
    return {
        "id": f"mini-uniform-{kind}-{k}",
        "k": k,
        "ontology": "mini",
        "axiom": {"type": kind, **fields},
    }


@pytest.fixture
def world(tmp_path: Path):
    output = tmp_path / "s0"
    output.mkdir()
    config = _config(output)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(json.loads(config.model_dump_json())), encoding="utf-8")
    entries = [
        _entry(K, "disjoint", classes=[_n("CheeseTopping"), _n("PizzaBase")]),
        _entry(K + 1, "functional", prop=_n("hasTopping")),
    ]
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

    # S0 of the first change invalidates three units. S0 of the second change invalidates none.
    def check_clean(path, turtle=None, *, timeout_s=None):
        return ConsistencyReport(consistent=True, unsatisfiable_classes=(), error=None)

    for entry, check, shacl in (
        (entries[0], check_stub, shacl_stub),
        (entries[1], check_clean, shacl_clean),
    ):
        run_s0s1(
            config,
            config_path=config_path,
            load=lambda *a, **k: _state(),
            check=check,
            shacl=shacl,
            only=(entry["id"],),
        )
    return config, config_path, entries, tmp_path


def _client(tmp_path: Path, provider: FakeOllama | None = None, cache: str = "cache"):
    provider = provider or FakeOllama()
    return provider, LLMClient(provider, cache_dir=tmp_path / cache)


def _run(world, client, **kw):
    config, config_path, _entries, tmp_path = world
    return run_treatments(
        config,
        config_path=config_path,
        client=client,
        output=tmp_path / "results",
        load=lambda *a, **k: _state(),
        raw_texts=lambda *a, **k: _raws(),
        check=check_stub,
        shacl=shacl_stub,
        **kw,
    )


def _file(world, index: int = 0) -> Path:
    entry = world[2][index]
    return world[3] / "results" / "mini" / entry["id"] / "treatments.json"


def _doc(world, index: int = 0) -> dict:
    return json.loads(_file(world, index).read_text(encoding="utf-8"))


def _unit(document: dict, name: str) -> dict:
    return next(u for u in document["units"] if u["target_class"].endswith(name))


# ------------------------------------------------------------- replicate indexes and prompts


def test_replicate_indexes_follow_the_protocol() -> None:
    assert [replicate_index(t, 0) for t in ("S2", "S2c", "S3")] == [1, 2, 3]
    assert [replicate_index(t, 13) for t in ("S2", "S2c", "S3")] == [40, 41, 42]


def test_calls_carry_the_replicate_indexes_and_the_right_prompts(world) -> None:
    provider, client = _client(world[3])
    _run(world, client)
    by_index: dict[int, int] = {}
    for request in provider.requests:
        by_index[request.replicate_index] = by_index.get(request.replicate_index, 0) + 1
    # Three S2, three S2c, and the repair calls that reached the model: 2 (Cheese), 2 (Base: its
    # third round gave the same text, so its prompt is the one of the second round and the cache
    # answers it) and 1 (Meat).
    assert by_index == {7: 3, 8: 3, 9: 5}
    assert all(r.seed == 0 and r.temperature == 0 and r.max_tokens == 10 for r in provider.requests)
    original = load_ontology(MINI)
    with_change = build_ontology(
        MINI,
        world[3] / "built",
        Change(type="disjoint", classes=(_n("CheeseTopping"), _n("PizzaBase"))),
    )
    prime = load_ontology(with_change.path)
    kw = {"condition": "A1", "n_individuals": 2, "seed": 0, "prompt_version": "v3"}
    for name in ("CheeseTopping", "PizzaBase", "MeatTopping"):
        target = _n(name)
        s2 = next(
            r
            for r in provider.requests
            if r.replicate_index == 7 and f"Target class: :{name}" in r.prompt
        )
        s2c = next(
            r
            for r in provider.requests
            if r.replicate_index == 8 and f"Target class: :{name}" in r.prompt
        )
        # S2 is drawn under O'. S2c is drawn under the old ontology, the prompt of the stored graph.
        assert s2.prompt == build_prompt(prime, target, **kw)
        assert s2c.prompt == build_prompt(original, target, **kw)
    document = _doc(world)
    changed = {u["target_class"].rsplit("#", 1)[1]: u["prompt_changed"] for u in document["units"]}
    assert changed == {"CheeseTopping": True, "PizzaBase": True, "MeatTopping": False}
    cheese = _unit(document, "CheeseTopping")
    assert cheese["prompt_hash_Oprime"] != cheese["prompt_hash_O"]
    meat = _unit(document, "MeatTopping")
    assert meat["prompt_hash_Oprime"] == meat["prompt_hash_O"]
    assert document["replicate_indexes"] == {"S2": 7, "S2c": 8, "S3": 9}


def test_s3_feedback_is_the_validation_of_g0_against_o_prime(world) -> None:
    provider, client = _client(world[3])
    _run(world, client)
    repairs = [r for r in provider.requests if "Corrected Turtle:" in r.prompt]
    first = next(r for r in repairs if "Target class: :CheeseTopping" in r.prompt)
    document = _doc(world)
    prime_prompt = build_prompt(
        load_ontology(
            build_ontology(
                MINI,
                world[3] / "built2",
                Change(type="disjoint", classes=(_n("CheeseTopping"), _n("PizzaBase"))),
            ).path
        ),
        _n("CheeseTopping"),
        condition="A1",
        n_individuals=2,
        seed=0,
        prompt_version="v3",
    )
    # The repair prompt is the A1 prompt of O' plus the feedback built from the S0 validation.
    assert first.prompt.startswith(prime_prompt)
    feedback = first.prompt[len(prime_prompt) :]
    assert "SHACL:\n- viol" in feedback  # the message that S0 found against O'
    assert "OWL:\nnone" in feedback
    assert "Previous output:\nind:VIOLx1 a :CheeseTopping ." in feedback
    rounds = _unit(document, "CheeseTopping")["S3"]["rounds"]
    assert rounds[0]["origin"] == "stored" and rounds[0]["call"] is None
    assert rounds[0]["feedback"] == feedback.lstrip("\n")
    # The inconsistent unit is told so on the OWL line.
    base = next(r for r in repairs if "Target class: :PizzaBase" in r.prompt)
    assert "OWL:\ninconsistent" in base.prompt


def test_s3_loop_stops_when_clean_or_after_three_repairs(world) -> None:
    _provider, client = _client(world[3])
    _run(world, client)
    document = _doc(world)
    cheese = _unit(document, "CheeseTopping")["S3"]
    assert cheese["stopped"] == "clean" and cheese["n_repair_calls"] == 2
    assert [r["clean"] for r in cheese["rounds"]] == [False, False, True]
    assert cheese["evaluation"]["cleanly_repaired"] is True
    base = _unit(document, "PizzaBase")["S3"]
    assert base["stopped"] == "max_rounds" and base["n_repair_calls"] == 3
    assert base["evaluation"]["n_eliminated"] == 0
    meat = _unit(document, "MeatTopping")["S3"]
    assert meat["stopped"] == "clean" and meat["n_repair_calls"] == 1
    assert {r["call"]["replicate_index"] for r in base["rounds"] if r["call"]} == {9}
    # The third round is a replay of the second: its tokens are read from the cache entry and its
    # seconds are those of the first archived line of that call.
    second, third = base["rounds"][2]["call"], base["rounds"][3]["call"]
    assert third["resumed"] is True and third["cached"] is True
    assert third["llm_elapsed_s"] == second["llm_elapsed_s"] is not None
    assert third["prompt_eval_count"] == second["prompt_eval_count"] > 0
    assert base["cost"]["n_calls"] == 3 and base["cost"]["n_calls_resumed"] == 1


# ---------------------------------------------------------------- evaluation of each treatment


def test_evaluation_unparsed_timeout_and_the_summary(world) -> None:
    _provider, client = _client(world[3])
    _run(world, client)
    document = _doc(world)
    base = _unit(document, "PizzaBase")
    assert base["S2"]["evaluation"]["status"] == "unparsed"  # stays in the denominator
    assert base["S2"]["evaluation"]["n_eliminated"] == 0
    assert base["S2"]["evaluation"]["introduced"] is None
    excluded = base["S2c"]["evaluation"]
    assert excluded["status"] == "excluded" and excluded["exclusion_reason"] == "validation_timeout"
    assert excluded["n_eliminated"] is None and excluded["cleanly_repaired"] is None
    summary = document["summary"]
    assert summary["S2"]["n_unparsed"] == 1 and summary["S2"]["n_excluded"] == 0
    assert summary["S2c"]["n_excluded"] == 1
    assert summary["S2c"]["excluded"] == [
        {"target_class": _n("PizzaBase"), "reason": "validation_timeout"}
    ]
    # S2: Cheese eliminated (1/1), Base unparsed (0/1), Meat not eliminated (0/1).
    assert summary["S2"]["n_induced"] == 3 and summary["S2"]["n_eliminated"] == 1
    assert summary["S2"]["clean_repair_share"] == pytest.approx(1 / 3)
    # S2c leaves out the expired unit: Cheese 0/1, Meat 1/1.
    assert summary["S2c"]["n_evaluated"] == 2 and summary["S2c"]["n_eliminated"] == 1
    assert summary["S2c"]["clean_repair_share"] == pytest.approx(1 / 2)
    assert summary["paired"]["S2_minus_S2c"]["clean_repair_share"] == pytest.approx(1 / 3 - 1 / 2)
    split = summary["by_prompt_changed"]
    assert split["prompt_changed_false"]["S2"]["n_units"] == 1
    assert split["prompt_changed_true"]["S2"]["n_units"] == 2


def test_the_timeout_counts_the_limit_in_the_seconds_rule(world) -> None:
    _provider, client = _client(world[3])
    _run(world, client)
    cost = _doc(world)["summary"]["S2c"]["cost"]
    assert cost["validation_timeout_s"] == 600
    assert cost["validate_s_rule"] >= 600  # the expired validation counts 600 s
    assert cost["validate_elapsed_s_raw"] < 600  # the stub returned at once


def test_cost_counts_calls_tokens_and_seconds(world) -> None:
    _provider, client = _client(world[3])
    _run(world, client)
    cost = _doc(world)["summary"]["S3"]["cost"]
    # Six calls, one of them a replay: the third round of PizzaBase repeats its second.
    assert cost["n_calls"] == 6 and cost["n_calls_resumed"] == 1
    assert cost["n_calls_tokens_missing"] == 0 and cost["prompt_eval_count"] > 0
    assert cost["n_calls_seconds_missing"] == 0 and cost["llm_elapsed_s"] > 0
    # Round 0 of S3 is the stored graph: it costs no call and no validation.
    pizza_base = _unit(_doc(world), "PizzaBase")["S3"]["cost"]
    assert pizza_base["n_calls"] == 3 and pizza_base["n_validations"] == 3


def test_coverage_variation_is_g1_minus_g0(world) -> None:
    _provider, client = _client(world[3])
    _run(world, client)
    cheese = _unit(_doc(world), "CheeseTopping")["S2"]["coverage"]
    assert cheese["variation"] == cheese["count_G1"] - cheese["count_G0"]
    base = _unit(_doc(world), "PizzaBase")["S2"]["coverage"]  # G1 did not parse
    assert base["variation"] is None and base["count_G1"] is None


def test_evaluate_unit_on_hand_built_cases() -> None:
    def sets(**kw):
        return make_sets(
            consistent=kw.get("consistent", True),
            error=kw.get("error"),
            unsatisfiable_classes=kw.get("unsat", ()),
            messages=kw.get("messages", ()),
            baseline_consistent=True,
            baseline_unsatisfiable=(),
        )

    induced = {"shacl_part": ["m1", "m2"], "inconsistency_part": 1, "unsatisfiability_part": ["c1"]}
    old = sets(consistent=False, messages=("m1", "m2", "old"))
    clean = evaluate_unit(induced=induced, old=old, new=sets(), parsed=True, n_individuals=3)
    assert clean["n_induced"] == 4 and clean["n_eliminated"] == 4
    assert clean["introduced"]["size"] == 0 and clean["cleanly_repaired"] is True
    # A message that is still there is not eliminated. A new message is introduced. A message
    # that G0 already had is not introduced.
    partial = evaluate_unit(
        induced=induced,
        old=old,
        new=sets(messages=("m1", "old", "fresh")),
        parsed=True,
        n_individuals=3,
    )
    assert partial["eliminated"]["shacl"] == ["m2"] and partial["n_eliminated"] == 3
    assert partial["introduced"]["shacl"] == ["fresh"] and partial["cleanly_repaired"] is False
    # An inconsistency that G0 did not have against O' is introduced. Not one that it had.
    new_inconsistent = evaluate_unit(
        induced={"shacl_part": [], "inconsistency_part": 0, "unsatisfiability_part": ["c1"]},
        old=sets(),
        new=sets(consistent=False),
        parsed=True,
        n_individuals=1,
    )
    assert new_inconsistent["introduced"]["inconsistency"] == 1
    kept = evaluate_unit(
        induced=induced, old=old, new=sets(consistent=False), parsed=True, n_individuals=1
    )
    assert kept["introduced"]["inconsistency"] == 0 and kept["eliminated"]["inconsistency"] == 0
    # Dropping everything is not a repair: nothing is eliminated and the unit stays.
    empty = evaluate_unit(induced=induced, old=old, new=sets(), parsed=True, n_individuals=0)
    assert empty["status"] == "empty" and empty["n_eliminated"] == 0
    assert empty["cleanly_repaired"] is False
    unparsed = evaluate_unit(induced=induced, old=old, new=None, parsed=False, n_individuals=0)
    assert unparsed["status"] == "unparsed" and unparsed["n_eliminated"] == 0
    expired = evaluate_unit(
        induced=induced,
        old=old,
        new=sets(consistent=None, error="validation_timeout"),
        parsed=True,
        n_individuals=2,
    )
    assert expired["status"] == "excluded" and expired["exclusion_reason"] == "validation_timeout"


def test_summary_nulls_and_paired_differences() -> None:
    none = summarize([], 600)
    assert none["clean_repair_share"] is None and none["elimination_share"] is None
    assert none["introduced_per_unit"] is None
    assert (
        paired({m: 1.0 for m in none} | {"clean_repair_share": None}, none)["clean_repair_share"]
        is None
    )


# ---------------------------------------------------------------------- skips, files, hashes


def test_a_change_without_invalidated_unit_is_skipped_and_recorded(world) -> None:
    provider, client = _client(world[3])
    done = _run(world, client)
    assert [s for _i, s, _p in done] == ["run", "no_invalidated_unit"]
    skipped = _doc(world, 1)
    assert skipped["skipped"] is True and skipped["skip_reason"] == "no_invalidated_unit"
    assert skipped["n_invalidated_S0"] == 0 and skipped["units"] == []
    assert skipped["replicate_indexes"] == {"S2": 10, "S2c": 11, "S3": 12}
    assert not (
        world[3] / "results" / "mini" / world[2][1]["id"] / "raw_completions.jsonl"
    ).exists()
    assert all(r.replicate_index in (7, 8, 9) for r in provider.requests)  # no call for it
    again = _run(world, client)
    assert [s for _i, s, _p in again] == ["already_complete", "already_complete"]


def test_files_are_written_under_the_change_folder_with_hashes(world) -> None:
    _provider, client = _client(world[3])
    _run(world, client)
    folder = world[3] / "results" / "mini" / world[2][0]["id"]
    assert sorted(p.name for p in folder.iterdir()) == ["raw_completions.jsonl", "treatments.json"]
    document = _doc(world)
    assert document["hashes"]["changes_sha256"] == sha256_file(world[0].output / "changes.json")
    assert document["hashes"]["config_sha256"] == sha256_file(world[1])
    assert document["validation_timeout_s"] == 600 and document["skipped"] is False
    assert document["n_invalidated_S0"] == 3 and document["n_units_treated"] == 3
    lines = [
        json.loads(x)
        for x in (folder / "raw_completions.jsonl").read_text("utf-8").split("\n")
        if x
    ]
    assert {row["changes_sha256"] for row in lines} == {document["hashes"]["changes_sha256"]}
    assert {row["config_sha256"] for row in lines} == {document["hashes"]["config_sha256"]}
    assert {row["kind"] for row in lines} == {"call", "validation"}
    assert not list((world[3] / "results").rglob("*.tmp"))
    # The S0 files were only read.
    assert not list(world[0].output.glob("mini/*/treatments.json"))


def test_a_missing_or_stale_s0_file_is_refused(world) -> None:
    _provider, client = _client(world[3])
    config, config_path, entries, _tmp = world
    (config.output / "mini" / f"{entries[0]['id']}.json").unlink()
    with pytest.raises(TreatError, match="run `ollab evolution s0s1`"):
        _run(world, client)


def test_a_changed_config_is_refused_before_any_call(world) -> None:
    provider, client = _client(world[3])
    world[1].write_text(world[1].read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")
    with pytest.raises(TreatError, match="config_sha256"):
        _run(world, client)
    assert provider.requests == []


def test_archive_lines_of_another_run_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "raw_completions.jsonl"
    first = TreatmentArchive(path, "c", "a" * 64, "b" * 64)
    first.append("call", "S2", "t", 0, {"raw_text": "x"})
    with pytest.raises(TreatError, match="changes_sha256"):
        TreatmentArchive(path, "c", "z" * 64, "b" * 64)
    with pytest.raises(TreatError, match="config_sha256"):
        TreatmentArchive(path, "c", "a" * 64, "z" * 64)


def test_the_lock_must_have_passed(world) -> None:
    lock = world[0].output / "lock.json"
    original = json.loads(lock.read_text(encoding="utf-8"))
    lock.write_text(json.dumps({**original, "passed": False}), encoding="utf-8")
    _provider, client = _client(world[3])
    with pytest.raises(S0S1Error, match="did not pass"):
        _run(world, client)


def test_only_and_unknown_ids(world) -> None:
    _provider, client = _client(world[3])
    done = _run(world, client, only=(world[2][1]["id"],))
    assert [i for i, _s, _p in done] == [world[2][1]["id"]]
    with pytest.raises(TreatError, match="unknown"):
        _run(world, client, only=("nope",))


# ---------------------------------------------------------------------------------- resumption


def _strip(document: dict) -> dict:
    """The document without the seconds, the resumed marks and the execution time."""

    def clean(node):
        if isinstance(node, dict):
            return {
                k: clean(v)
                for k, v in node.items()
                if not k.endswith("_s")
                and "elapsed" not in k
                and not k.startswith("validate_s")
                and k not in {"resumed", "tokens_source", "n_replayed_calls", "n_calls_resumed"}
                and not k.startswith("n_calls_seconds")
            }
        if isinstance(node, list):
            return [clean(x) for x in node]
        return node

    return clean(document)


def test_resumption_after_an_interruption_is_exact(world) -> None:
    reference_provider, reference_client = _client(world[3], cache="reference")
    _run(world, reference_client)
    reference = _strip(_doc(world))
    (world[3] / "results").rename(world[3] / "results_reference")

    provider, client = _client(world[3], FakeOllama(fail_on=5))
    with pytest.raises(RuntimeError, match="interrupted"):
        _run(world, client)
    assert not _file(world).exists()  # a change interrupted has no file
    archive = world[3] / "results" / "mini" / world[2][0]["id"] / "raw_completions.jsonl"
    before = archive.read_text(encoding="utf-8")
    archived_calls = [json.loads(x) for x in before.splitlines() if '"kind": "call"' in x]
    assert len(archived_calls) == 4  # the fifth call raised
    resumed_provider, resumed_client = _client(world[3], FakeOllama())  # same cache folder
    _run(world, resumed_client)
    # The old lines are untouched, and the archived calls were not asked of the model again.
    assert archive.read_text(encoding="utf-8").startswith(before)
    assert len(resumed_provider.requests) == len(reference_provider.requests) - 4
    assert _strip(_doc(world)) == reference
    document = _doc(world)
    # The four archived calls, and the third round of PizzaBase that repeats its second.
    assert document["n_replayed_calls"] == 5
    replayed = [
        r["call"]
        for u in document["units"]
        for t in ("S2", "S2c", "S3")
        for r in u[t]["rounds"]
        if r["call"] and r["call"]["resumed"]
    ]
    assert len(replayed) == 5
    hashes = {c["report"]["prompt_hash"] for c in archived_calls}
    from_archive = [call for call in replayed if call["prompt_hash"] in hashes]
    assert len(from_archive) == 4
    for call in from_archive:
        first = next(c for c in archived_calls if c["report"]["prompt_hash"] == call["prompt_hash"])
        # The seconds are those of the first archived line. The tokens come from the cache entry.
        assert call["llm_elapsed_s"] == first["report"]["llm_elapsed_s"]
        assert call["tokens_source"] == "cache_entry"
        assert call["prompt_eval_count"] == first["report"]["prompt_eval_count"]


def test_a_call_cached_but_not_archived_has_null_seconds_and_keeps_its_tokens(world) -> None:
    provider, client = _client(world[3])
    config, _config_path, _entries, _tmp = world
    # The process died after the cache write and before the archive line of this call.
    prompt = build_prompt(
        load_ontology(MINI),
        _n("CheeseTopping"),
        condition="A1",
        n_individuals=2,
        seed=0,
        prompt_version="v3",
    )
    request = LLMRequest(
        model="m",
        prompt=prompt,
        prompt_version="v3",
        temperature=0,
        seed=0,
        replicate_index=replicate_index("S2c", K),
        max_tokens=10,
    )
    stored = client.complete(request)
    assert stored.cached is False
    _run(world, client)
    cheese = _unit(_doc(world), "CheeseTopping")["S2c"]
    call = cheese["rounds"][0]["call"]
    assert call["resumed"] is True and call["llm_elapsed_s"] is None
    assert call["prompt_eval_count"] == stored.prompt_eval_count > 0
    cost = cheese["cost"]
    assert cost["n_calls_seconds_missing"] == 1 and cost["n_calls_resumed"] == 1
    assert cost["llm_elapsed_s"] == 0.0  # left out of the seconds, and counted
    assert all(r.prompt != prompt or r.replicate_index != 8 for r in provider.requests[1:])


def test_a_cut_last_archive_line_is_dropped_and_redone(world) -> None:
    _provider, client = _client(world[3], FakeOllama(fail_on=2))
    with pytest.raises(RuntimeError):
        _run(world, client)
    archive = world[3] / "results" / "mini" / world[2][0]["id"] / "raw_completions.jsonl"
    with archive.open("a", encoding="utf-8") as handle:
        handle.write('{"kind": "validation", "change_id"')  # died in the middle of a write
    _provider, client = _client(world[3], FakeOllama())
    _run(world, client)
    assert _doc(world)["n_units_treated"] == 3


def test_a_finished_change_is_skipped(world) -> None:
    _provider, client = _client(world[3])
    _run(world, client)
    provider, client = _client(world[3], FakeOllama(), cache="other")
    done = _run(world, client)
    assert [s for _i, s, _p in done] == ["already_complete"] * 2
    assert provider.requests == []


def test_max_units_is_a_trial_that_a_full_run_does_not_take_for_complete(world) -> None:
    _provider, client = _client(world[3])
    done = _run(world, client, max_units=1, only=(world[2][0]["id"],))
    assert done[0][1] == "run"
    trial = _doc(world)
    assert trial["max_units"] == 1 and trial["n_units_treated"] == 1
    assert trial["n_invalidated_S0"] == 3
    # The same request is complete. A full run is not, and it reuses the archived calls.
    again = _run(world, client, max_units=1, only=(world[2][0]["id"],))
    assert again[0][1] == "already_complete"
    provider, client = _client(world[3], FakeOllama())
    full = _run(world, client, only=(world[2][0]["id"],))
    assert full[0][1] == "run" and _doc(world)["n_units_treated"] == 3
    assert _doc(world)["max_units"] is None
    # A trial does not replace a complete change.
    with pytest.raises(TreatError, match="complete change"):
        _run(world, client, max_units=1, only=(world[2][0]["id"],))


def test_the_cache_folder_is_the_one_of_the_client(world) -> None:
    _provider, client = _client(world[3], cache="elsewhere")
    _run(world, client)
    assert list((world[3] / "elsewhere").rglob("*.json"))
    assert not (world[3] / "cache").exists()


def test_the_cli_command_exists() -> None:
    from typer.testing import CliRunner

    from ollab.cli import app

    result = CliRunner().invoke(app, ["evolution", "s2s3", "--help"])
    assert result.exit_code == 0
    for option in ("--config", "--output", "--cache-dir", "--max-units", "--only"):
        assert option in result.output


def test_the_model_load_is_done_once_and_kept_out_of_the_treatment_seconds(world) -> None:
    import time

    loads: list[int] = []

    def warmup() -> None:
        loads.append(1)
        time.sleep(0.3)

    _provider, client = _client(world[3])
    _run(world, client, warmup=warmup)
    document = _doc(world)
    assert len(loads) == 1  # the command passes one callable that loads the model once
    assert document["warmup_elapsed_s"] >= 0.3
    first = _unit(document, "CheeseTopping")["S2"]
    assert first["elapsed_s"] < 0.3
    # A change whose calls are all cached loads nothing.
    (world[3] / "results").rename(world[3] / "results_first")
    _run(world, client, warmup=warmup)
    assert len(loads) == 1 and _doc(world)["warmup_elapsed_s"] is None
