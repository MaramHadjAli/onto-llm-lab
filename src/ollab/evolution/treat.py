"""S2, S2c and S3 of docs/evolution.md (Treatments, Definitions, Metrics, Execution).

For each change of ``changes.json``, in the order of the file, the units that S0 marks as
invalidated (reading A of ``docs/evolution_s0s1.md``, read in the S0 output file) are treated
three times:

- **S2**: A1 regenerated under ``O'`` (replicate index ``1 + 3k``);
- **S2c**: A1 regenerated under the old ``O`` (replicate index ``2 + 3k``), validated against
  ``O'``;
- **S3**: the A2 loop started from the stored graph (round 0), with at most 3 repair calls whose
  prompt is the A1 prompt of ``O'`` plus the feedback (replicate index ``3 + 3k`` for all of them).

A change with no invalidated unit is skipped and recorded as such in its output file.

Files, under ``<output>/<ontology>/<change_id>/``:

- ``raw_completions.jsonl``: the append-only archive. One line per LLM call and one per validation,
  each with the hashes of ``changes.json`` and of the config. It is never emptied. A line from
  another run is refused. A line cut by a crash is dropped and the unit step is done again.
- ``treatments.json``: the output of the change. It is written to a temporary name and renamed when
  the change is complete, so a file that exists is a complete change.

A resumed call is read as the protocol says (Execution): the tokens come from the cache entry, and
the seconds from the first archived line of that call. A call that reached the cache before its
archive line was written has null seconds. It is left out of the seconds sum and counted.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from rdflib import Graph

from ollab.core.llm import LLMClient, LLMRequest, cache_key, hash_prompt
from ollab.core.ontology import load_ontology
from ollab.evolution.config import EvolutionConfig, resolve, sha256_file
from ollab.evolution.construct import build_ontology
from ollab.evolution.definitions import Sets, make_sets
from ollab.evolution.draw import to_change_from_record
from ollab.evolution.s0s1 import S0S1Error, _unit_report, check_inputs
from ollab.evolution.start import (
    StartingState,
    StartUnit,
    _archived_a1_text,
    load_starting_state,
)
from ollab.kgen.generate import (
    GenerationRecord,
    build_prompt,
    record_from_completion,
    undefined_terms,
)
from ollab.kgen.metrics import score_graph
from ollab.kgen.repair import is_clean, render_feedback, repair_prompt
from ollab.kgen.shapes import build_shapes
from ollab.kgen.validate_owl import VALIDATION_TIMEOUT_ERROR, ConsistencyReport, check_consistency
from ollab.kgen.validate_shacl import ShaclViolation, validate_shacl

SEED = 0
MAX_REPAIR_CALLS = 3
TREATMENTS = ("S2", "S2c", "S3")
ARCHIVE_NAME = "raw_completions.jsonl"
OUTPUT_NAME = "treatments.json"

METRICS = (
    "clean_repair_share",
    "elimination_share",
    "introduced_per_unit",
    "coverage_count_variation",
    "coverage_rate_variation",
)


class TreatError(S0S1Error):
    """A refusal of the S2, S2c, S3 command."""


def replicate_index(treatment: str, k: int) -> int:
    """``1 + 3k`` for S2, ``2 + 3k`` for S2c, ``3 + 3k`` for every S3 repair call."""
    return {"S2": 1, "S2c": 2, "S3": 3}[treatment] + 3 * k


# ------------------------------------------------------------------------------------ archive


class TreatmentArchive:
    """Append-only ``raw_completions.jsonl`` of one change."""

    def __init__(self, path: Path, change_id: str, changes_sha: str, config_sha: str) -> None:
        self.path = path
        self.header = {
            "change_id": change_id,
            "changes_sha256": changes_sha,
            "config_sha256": config_sha,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        self.calls: dict[tuple[str, str, int], dict[str, Any]] = {}
        self.validations: dict[tuple[str, str, int], dict[str, Any]] = {}
        self._read()

    def _read(self) -> None:
        if not self.path.is_file():
            return
        text = self.path.read_text(encoding="utf-8")
        # The last element is "" after a final newline, or a line cut by a crash.
        for line in text.split("\n")[:-1]:
            if not line.strip():
                continue
            row = json.loads(line)
            for key, value in self.header.items():
                if row.get(key) != value:
                    raise TreatError(
                        f"{self.path}: a line was written with {key}={row.get(key)!r}, "
                        f"this run has {value!r}; move the folder away to start the change again"
                    )
            key3 = (row["treatment"], row["target_class"], row["round"])
            table = self.calls if row["kind"] == "call" else self.validations
            table.setdefault(key3, row["report"])  # the first archived line is the one that counts
        if text and not text.endswith("\n"):
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write("\n")

    def append(
        self, kind: str, treatment: str, target_class: str, round_: int, report: dict[str, Any]
    ) -> None:
        row = {
            **self.header,
            "kind": kind,
            "treatment": treatment,
            "target_class": target_class,
            "round": round_,
            "report": report,
        }
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        key3 = (treatment, target_class, round_)
        (self.calls if kind == "call" else self.validations).setdefault(key3, report)


# ----------------------------------------------------------------- definitions (pure functions)


def evaluate_unit(
    *,
    induced: Mapping[str, Any],
    old: Sets,
    new: Sets | None,
    parsed: bool,
    n_individuals: int,
) -> dict[str, Any]:
    """Elimination and introduced violations of one treated unit (docs/evolution.md, Definitions).

    ``induced`` is the induced set of ``G0`` read in the S0 file, ``old`` the sets of ``G0`` against
    ``O'`` and ``new`` the sets of ``G1`` against ``O'`` (null when no validation was done).

    - not parsed: nothing is eliminated, the unit stays in the denominator (``unparsed``). Nothing
      was measured on the graph, so the introduced set is null;
    - parsed and HermiT did not finish: the unit is excluded, with the reason (``excluded``);
    - parsed, finished, no individual: nothing is eliminated and the unit stays (``empty``);
    - otherwise ``evaluated``. An induced element is eliminated when it is absent from the sets of
      ``G1``. A null ``U`` has no class to test.
    """
    shacl = tuple(induced["shacl_part"])
    unsat = tuple(induced["unsatisfiability_part"])
    inconsistency = int(induced["inconsistency_part"])
    n_induced = len(shacl) + inconsistency + len(unsat)
    base: dict[str, Any] = {
        "n_induced": n_induced,
        "induced": {
            "shacl": list(shacl),
            "inconsistency": inconsistency,
            "unsatisfiability": list(unsat),
        },
    }
    if not parsed:
        return {
            **base,
            "status": "unparsed",
            "exclusion_reason": None,
            "n_eliminated": 0,
            "eliminated": {"shacl": [], "inconsistency": 0, "unsatisfiability": []},
            "introduced": None,
            "cleanly_repaired": False,
        }
    if new is None or new.inconsistent is None:
        reason = None if new is None else (new.error or "hermit_not_finished")
        return {
            **base,
            "status": "excluded",
            "exclusion_reason": reason or "not_validated",
            "n_eliminated": None,
            "eliminated": None,
            "introduced": None,
            "cleanly_repaired": None,
        }
    new_u = new.unsatisfiable_set or frozenset()
    old_u = old.unsatisfiable_set or frozenset()
    eliminated_shacl = [m for m in shacl if m not in new.message_set]
    eliminated_inconsistency = int(inconsistency == 1 and new.inconsistent is not True)
    eliminated_unsat = [c for c in unsat if c not in new_u]
    if n_individuals < 1:  # dropping everything is not a repair
        eliminated_shacl, eliminated_inconsistency, eliminated_unsat = [], 0, []
    n_eliminated = len(eliminated_shacl) + eliminated_inconsistency + len(eliminated_unsat)
    intro_shacl = sorted(new.message_set - old.message_set)
    intro_inconsistency = int(new.inconsistent is True and old.inconsistent is not True)
    intro_unsat = sorted(new_u - old_u)
    size = len(intro_shacl) + intro_inconsistency + len(intro_unsat)
    return {
        **base,
        "status": "evaluated" if n_individuals >= 1 else "empty",
        "exclusion_reason": None,
        "n_eliminated": n_eliminated,
        "eliminated": {
            "shacl": eliminated_shacl,
            "inconsistency": eliminated_inconsistency,
            "unsatisfiability": eliminated_unsat,
        },
        "introduced": {
            "shacl": intro_shacl,
            "inconsistency": intro_inconsistency,
            "unsatisfiability": intro_unsat,
            "size": size,
        },
        "cleanly_repaired": bool(n_individuals >= 1 and n_eliminated == n_induced and size == 0),
    }


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def summarize(items: list[dict[str, Any]], timeout_s: float) -> dict[str, Any]:
    """The per-change values of Metrics, items 3 to 5, for the units of one treatment.

    Each item holds ``evaluation``, ``coverage`` and ``cost`` as built by the treatment code. A unit
    whose validation did not finish is out of the three elimination metrics, with its reason.
    """
    counted = [i for i in items if i["evaluation"]["status"] != "excluded"]
    excluded = [i for i in items if i["evaluation"]["status"] == "excluded"]
    induced = sum(i["evaluation"]["n_induced"] for i in counted)
    eliminated = sum(i["evaluation"]["n_eliminated"] for i in counted)
    introduced = [
        i["evaluation"]["introduced"]["size"]
        for i in counted
        if i["evaluation"]["introduced"] is not None
    ]
    cleanly = sum(1 for i in counted if i["evaluation"]["cleanly_repaired"])
    cov = [i["coverage"] for i in items if i["coverage"]["variation"] is not None]
    cost = [i["cost"] for i in items]
    tokens_missing = sum(c["n_tokens_missing"] for c in cost)
    prompt_tokens = None if tokens_missing else sum(c["prompt_eval_count"] or 0 for c in cost)
    eval_tokens = None if tokens_missing else sum(c["eval_count"] or 0 for c in cost)
    validate_rule = sum(c["validate_s_rule"] for c in cost)
    tokens = None if prompt_tokens is None or eval_tokens is None else prompt_tokens + eval_tokens
    return {
        "n_units": len(items),
        "n_excluded": len(excluded),
        "excluded": [
            {"target_class": i["target_class"], "reason": i["evaluation"]["exclusion_reason"]}
            for i in excluded
        ],
        "n_evaluated": len(counted),
        "n_unparsed": sum(1 for i in counted if i["evaluation"]["status"] == "unparsed"),
        "n_empty": sum(1 for i in counted if i["evaluation"]["status"] == "empty"),
        "n_cleanly_repaired": cleanly,
        "clean_repair_share": cleanly / len(counted) if counted else None,
        "n_induced": induced,
        "n_eliminated": eliminated,
        "elimination_share": eliminated / induced if induced else None,
        "introduced_per_unit": _mean([float(x) for x in introduced]),
        "n_introduced_null": len(counted) - len(introduced),
        "coverage_count_variation": _mean([float(c["variation"]) for c in cov]),
        "coverage_rate_variation": _mean(
            [c["rate_variation"] for c in cov if c["rate_variation"] is not None]
        ),
        "n_coverage_null": len(items) - len(cov),
        "cost": {
            "n_calls": sum(c["n_calls"] for c in cost),
            "n_calls_resumed": sum(c["n_calls_resumed"] for c in cost),
            "prompt_eval_count": prompt_tokens,
            "eval_count": eval_tokens,
            "n_calls_tokens_missing": tokens_missing,
            "llm_elapsed_s": sum(c["llm_elapsed_s"] for c in cost),
            "n_calls_seconds_missing": sum(c["n_calls_seconds_missing"] for c in cost),
            "n_validations": sum(c["n_validations"] for c in cost),
            "validate_elapsed_s_raw": sum(c["validate_elapsed_s_raw"] for c in cost),
            "validate_s_rule": validate_rule,
            "validation_timeout_s": timeout_s,
            "tokens_per_eliminated": (
                tokens / eliminated if tokens is not None and eliminated else None
            ),
        },
    }


def paired(first: dict[str, Any], second: dict[str, Any]) -> dict[str, float | None]:
    """``first - second`` for each metric, null when either value is null."""
    out: dict[str, float | None] = {}
    for name in METRICS:
        a, b = first[name], second[name]
        out[name] = None if a is None or b is None else a - b
    return out


# ------------------------------------------------------------------------------ the treatments


def _cache_entry(client: LLMClient, request: LLMRequest) -> dict[str, Any] | None:
    if client.cache is None:
        return None
    num_ctx = getattr(client.provider, "num_ctx", None)
    key = cache_key(
        client.provider.name,
        client.provider.endpoint,
        request,
        num_ctx=num_ctx if isinstance(num_ctx, int) else None,
    )
    return client.cache.get(key)


def _parse(turtle: str) -> Graph:
    graph = Graph()
    graph.parse(data=turtle, format="turtle")
    return graph


class ChangeTreater:
    """S2, S2c and S3 for the units of one change."""

    def __init__(
        self,
        *,
        entry: Mapping[str, Any],
        s0: Mapping[str, Any],
        config: EvolutionConfig,
        archive: TreatmentArchive,
        client: LLMClient,
        original: Any,
        prime: Any,
        built_path: Path,
        shapes: Graph,
        check: Callable[..., Any],
        shacl: Callable[..., Any],
        warmup: Callable[[], None] | None,
        log: Callable[[str], None],
    ) -> None:
        self.entry = entry
        self.k = int(entry["k"])
        self.config = config
        self.archive = archive
        self.client = client
        self.original = original
        self.prime = prime
        self.built_path = built_path
        self.shapes = shapes
        self.check = check
        self.shacl = shacl
        self.warmup = warmup
        self.say = log
        self.baseline = s0["s0"]["baseline_Oprime"]
        self.n_replayed_calls = 0
        self.warmup_s = 0.0  # the model load, kept out of the seconds of every treatment

    # -- one LLM call ------------------------------------------------------------------

    def _request(self, prompt: str, replicate: int) -> LLMRequest:
        return LLMRequest(
            model=self.config.model,
            prompt=prompt,
            prompt_version=self.config.prompt_version,
            temperature=self.config.temperature,
            seed=SEED,
            replicate_index=replicate,
            max_tokens=self.config.max_tokens,
        )

    def complete(
        self,
        treatment: str,
        target: str,
        round_: int,
        prompt: str,
        replicate: int,
        condition: str,
    ) -> tuple[GenerationRecord, dict[str, Any]]:
        request = self._request(prompt, replicate)
        prompt_hash = hash_prompt(request)
        archived = self.archive.calls.get((treatment, target, round_))
        if archived is not None:
            if archived["prompt_hash"] != prompt_hash or archived["replicate_index"] != replicate:
                raise TreatError(
                    f"{treatment} {target} round {round_}: the archived call has another prompt "
                    "or replicate index than this run builds"
                )
            entry = _cache_entry(self.client, request)
            call = dict(archived)
            if entry is not None:
                response = entry["response"]
                if response["text"] != archived["raw_text"]:
                    raise TreatError(
                        f"{treatment} {target} round {round_}: the cache entry differs from the "
                        "archived completion"
                    )
                call["prompt_eval_count"] = response.get("prompt_eval_count")
                call["eval_count"] = response.get("eval_count")
                call["tokens_source"] = "cache_entry"
            else:
                call["tokens_source"] = "archive"
            call["resumed"] = True  # the seconds stay those of the first archived line
        else:
            if self.warmup is not None and _cache_entry(self.client, request) is None:
                loading = time.perf_counter()
                self.warmup()
                self.warmup_s += time.perf_counter() - loading
            begin = time.perf_counter()
            response = self.client.complete(request)
            elapsed = time.perf_counter() - begin
            seconds = None if response.cached else elapsed
            if response.cached:
                # The same request was already answered inside this change (an S3 round that
                # gave the same text): the seconds are those of its first archived line.
                first = next(
                    (
                        row
                        for row in self.archive.calls.values()
                        if row["cache_key"] == response.cache_key
                        and row["llm_elapsed_s"] is not None
                    ),
                    None,
                )
                seconds = None if first is None else first["llm_elapsed_s"]
            report = {
                "replicate_index": replicate,
                "prompt_hash": prompt_hash,
                "cache_key": response.cache_key,
                "model": response.model,
                "provider": response.provider,
                "raw_text": response.text,
                "prompt_eval_count": response.prompt_eval_count,
                "eval_count": response.eval_count,
                "done_reason": response.done_reason,
                "cached": response.cached,
                "llm_elapsed_s": seconds,
            }
            self.archive.append("call", treatment, target, round_, report)
            call = {
                **report,
                "resumed": response.cached,
                "tokens_source": "cache_entry" if response.cached else "provider",
            }
        if call["resumed"]:
            self.n_replayed_calls += 1
        record = record_from_completion(
            self.prime,
            raw_text=call["raw_text"],
            condition=condition,  # type: ignore[arg-type]
            target_class=target,
            n_individuals=self.config.n_individuals,
            seed=SEED,
            model=call["model"],
            provider=call["provider"],
            temperature=self.config.temperature,
            prompt_version=self.config.prompt_version,
            prompt_hash=prompt_hash,
            replicate_index=replicate,
            prompt_eval_count=call["prompt_eval_count"],
            eval_count=call["eval_count"],
            done_reason=call["done_reason"],
            cached=call["cached"],
            llm_elapsed_s=call["llm_elapsed_s"],
        )
        return record, call

    # -- one validation against O' -----------------------------------------------------

    def assess(
        self, treatment: str, target: str, round_: int, generation: GenerationRecord
    ) -> dict[str, Any] | None:
        """HermiT then SHACL against ``O'``, as in S0. Null when the graph did not parse."""
        if not (generation.prefix_completed_parse_ok and generation.turtle):
            return None
        archived = self.archive.validations.get((treatment, target, round_))
        if archived is not None:
            return archived
        begin = time.perf_counter()
        report = self.check(
            self.built_path, generation.turtle, timeout_s=self.config.validation_timeout_s
        )
        middle = time.perf_counter()
        _conforms, found = self.shacl(self.built_path, generation.turtle, self.shapes)
        end = time.perf_counter()
        validation = _unit_report(report, found, begin, middle, end)
        self.archive.append("validation", treatment, target, round_, validation)
        return validation

    def sets_of(self, validation: dict[str, Any] | None) -> Sets | None:
        if validation is None:
            return None
        return make_sets(
            consistent=validation["consistent"],
            error=validation["error"],
            unsatisfiable_classes=validation["unsatisfiable_classes"],
            messages=validation["messages"],
            baseline_consistent=self.baseline["consistent"],
            baseline_unsatisfiable=self.baseline["unsatisfiable_classes"],
        )

    # -- round entries, cost, coverage -------------------------------------------------

    def round_entry(
        self,
        index: int,
        origin: str,
        generation: GenerationRecord,
        call: dict[str, Any] | None,
        validation: dict[str, Any] | None,
        clean: bool,
        feedback: str | None,
    ) -> dict[str, Any]:
        return {
            "round_index": index,
            "origin": origin,
            "parse_ok": generation.prefix_completed_parse_ok,
            "parse_error": generation.parse_error,
            "n_individuals": generation.n_individuals,
            "undefined_terms": list(generation.undefined_terms),
            "truncated": generation.truncated,
            "raw_text": generation.raw_text,
            "call": call,
            "validation": validation,
            "clean": clean,
            "feedback": feedback,
        }

    def cost_of(self, rounds: list[dict[str, Any]]) -> dict[str, Any]:
        calls = [r["call"] for r in rounds if r["call"] is not None]
        validations = [r["validation"] for r in rounds if r["origin"] != "stored"]
        validations = [v for v in validations if v is not None]
        missing_tokens = sum(
            1 for c in calls if c["prompt_eval_count"] is None or c["eval_count"] is None
        )
        timeout = self.config.validation_timeout_s
        return {
            "n_calls": len(calls),
            "n_calls_resumed": sum(1 for c in calls if c["resumed"]),
            "prompt_eval_count": sum(c["prompt_eval_count"] or 0 for c in calls),
            "eval_count": sum(c["eval_count"] or 0 for c in calls),
            "n_tokens_missing": missing_tokens,
            "llm_elapsed_s": sum(c["llm_elapsed_s"] or 0.0 for c in calls),
            "n_calls_seconds_missing": sum(1 for c in calls if c["llm_elapsed_s"] is None),
            "n_validations": len(validations),
            "validate_elapsed_s_raw": sum(v["validate_elapsed_s"] for v in validations),
            # The rule of docs/evolution_s0s1.md: a unit in validation_timeout counts the limit.
            "validate_s_rule": sum(
                timeout if v["error"] == VALIDATION_TIMEOUT_ERROR else v["validate_elapsed_s"]
                for v in validations
            ),
        }

    def coverage_of(self, target: str, g0: Graph, final: GenerationRecord) -> dict[str, Any]:
        """``coverage_count`` of ``G1`` minus that of ``G0``, against the signature under ``O'``."""
        null = {
            "count_G0": None,
            "count_G1": None,
            "variation": None,
            "rate_G0": None,
            "rate_G1": None,
            "rate_variation": None,
        }
        if not (final.prefix_completed_parse_ok and final.turtle):
            return null
        first = _coverage(self.prime, target, g0)
        second = _coverage(self.prime, target, _parse(final.turtle))
        rate = None
        if first[1] is not None and second[1] is not None:
            rate = second[1] - first[1]
        return {
            "count_G0": first[0],
            "count_G1": second[0],
            "variation": second[0] - first[0],
            "rate_G0": first[1],
            "rate_G1": second[1],
            "rate_variation": rate,
        }

    # -- S2 and S2c --------------------------------------------------------------------

    def regenerate(
        self, treatment: str, unit: StartUnit, s0_unit: Mapping[str, Any], prompt: str
    ) -> dict[str, Any]:
        target = unit.target_class
        begin = (time.perf_counter(), self.warmup_s)
        replicate = replicate_index(treatment, self.k)
        generation, call = self.complete(treatment, target, 0, prompt, replicate, "A1")
        validation = self.assess(treatment, target, 0, generation)
        undefined = generation.undefined_terms if generation.prefix_completed_parse_ok else ()
        clean = is_clean(
            parse_ok=generation.prefix_completed_parse_ok,
            undefined=undefined,
            consistency=_consistency(validation),
            n_violations=None if validation is None else validation["n_violations"],
        )
        rounds = [self.round_entry(0, "generated", generation, call, validation, clean, None)]
        return self.finish(treatment, unit, s0_unit, rounds, generation, validation, begin, None)

    # -- S3 ----------------------------------------------------------------------------

    def repair(
        self,
        unit: StartUnit,
        s0_unit: Mapping[str, Any],
        raw_text: str,
        a1_prompt: str,
    ) -> dict[str, Any]:
        target = unit.target_class
        begin = (time.perf_counter(), self.warmup_s)
        replicate = replicate_index("S3", self.k)
        graph0 = unit.graph()
        undefined0 = undefined_terms(self.prime, graph0)
        stored = _stored_validation_report(s0_unit)
        generation = _stored_generation(unit, raw_text, undefined0)
        validation: dict[str, Any] | None = stored
        clean = is_clean(
            parse_ok=True,
            undefined=undefined0,
            consistency=_consistency(stored),
            n_violations=stored["n_violations"],
        )
        rounds = [self.round_entry(0, "stored", generation, None, stored, clean, None)]
        index = 0
        while True:
            will_repair = (not clean) and index < MAX_REPAIR_CALLS
            if not will_repair:
                break
            feedback = render_feedback(
                parse_error=generation.parse_error,
                validation_ran=validation is not None,
                consistency=_consistency(validation),
                violations=_violations(validation),
                undefined=generation.undefined_terms
                if generation.prefix_completed_parse_ok
                else (),
                raw_text=generation.raw_text,
            )
            rounds[-1]["feedback"] = feedback
            index += 1
            generation, call = self.complete(
                "S3", target, index, repair_prompt(a1_prompt, feedback), replicate, "A2"
            )
            validation = self.assess("S3", target, index, generation)
            clean = is_clean(
                parse_ok=generation.prefix_completed_parse_ok,
                undefined=generation.undefined_terms
                if generation.prefix_completed_parse_ok
                else (),
                consistency=_consistency(validation),
                n_violations=None if validation is None else validation["n_violations"],
            )
            rounds.append(
                self.round_entry(index, "repair", generation, call, validation, clean, None)
            )
        stopped = "clean" if clean else "max_rounds"
        return self.finish("S3", unit, s0_unit, rounds, generation, validation, begin, stopped)

    # -- the record of one unit and one treatment --------------------------------------

    def finish(
        self,
        treatment: str,
        unit: StartUnit,
        s0_unit: Mapping[str, Any],
        rounds: list[dict[str, Any]],
        generation: GenerationRecord,
        validation: dict[str, Any] | None,
        begin: tuple[float, float],
        stopped: str | None,
    ) -> dict[str, Any]:
        old = Sets.model_validate(s0_unit["against_Oprime"])
        # A loop that stops at round 0 keeps the stored graph: its sets are those of S0, as read.
        new = old if rounds[-1]["origin"] == "stored" else self.sets_of(validation)
        evaluation = evaluate_unit(
            induced=s0_unit["induced"],
            old=old,
            new=new,
            parsed=generation.prefix_completed_parse_ok and bool(generation.turtle),
            n_individuals=generation.n_individuals,
        )
        return {
            "target_class": unit.target_class,
            "treatment": treatment,
            "replicate_index": replicate_index(treatment, self.k),
            "rounds": rounds,
            "n_repair_calls": sum(1 for r in rounds if r["origin"] == "repair"),
            "stopped": stopped or "single",
            "final": {
                "round_index": rounds[-1]["round_index"],
                "parse_ok": generation.prefix_completed_parse_ok,
                "n_individuals": generation.n_individuals,
                "sets_against_Oprime": None if new is None else json.loads(new.model_dump_json()),
            },
            "evaluation": evaluation,
            "coverage": self.coverage_of(unit.target_class, unit.graph(), generation),
            "cost": self.cost_of(rounds),
            "elapsed_s": time.perf_counter() - begin[0] - (self.warmup_s - begin[1]),
        }

    def treat_unit(
        self, unit: StartUnit, s0_unit: Mapping[str, Any], raw_text: str
    ) -> dict[str, Any]:
        """S2, S2c, then S3 for one invalidated unit."""
        target = unit.target_class
        kwargs = {
            "n_individuals": self.config.n_individuals,
            "seed": SEED,
            "prompt_version": self.config.prompt_version,
        }
        prompt_new = build_prompt(self.prime, target, condition="A1", **kwargs)
        prompt_old = build_prompt(self.original, target, condition="A1", **kwargs)
        changed = prompt_new != prompt_old
        self.say(f"  {target}: prompt_changed={changed}")
        result: dict[str, Any] = {
            "target_class": target,
            "prompt_changed": changed,
            "prompt_hash_Oprime": hash_prompt(self._request(prompt_new, 0)),
            "prompt_hash_O": hash_prompt(self._request(prompt_old, 0)),
            "induced_S0": s0_unit["induced"],
            "inconsistent_O": s0_unit["inconsistent_O"],
        }
        for treatment in TREATMENTS:
            self.say(f"  {target}: {treatment}")
            if treatment == "S2":
                result[treatment] = self.regenerate(treatment, unit, s0_unit, prompt_new)
            elif treatment == "S2c":
                # The prompt that produced the stored graph: the A1 prompt of the old ontology.
                result[treatment] = self.regenerate(treatment, unit, s0_unit, prompt_old)
            else:
                result[treatment] = self.repair(unit, s0_unit, raw_text, prompt_new)
        return result


def _consistency(validation: dict[str, Any] | None) -> ConsistencyReport | None:
    if validation is None:
        return None
    return ConsistencyReport(
        consistent=validation["consistent"],
        unsatisfiable_classes=tuple(validation["unsatisfiable_classes"]),
        error=validation["error"],
    )


def _violations(validation: dict[str, Any] | None) -> tuple[ShaclViolation, ...] | None:
    """The feedback needs the distinct messages only: it deduplicates and sorts them."""
    if validation is None:
        return None
    return tuple(ShaclViolation(individual="", shape="", message=m) for m in validation["messages"])


def _coverage(ontology: Any, target: str, graph: Graph) -> tuple[int | None, float | None]:
    metrics = score_graph(
        ontology,
        target,
        parsed=graph,
        parse_ok=True,
        truncated=None,
        consistency=None,
        violations=None,
        baseline=None,
    )
    return metrics.coverage_count, metrics.coverage_rate


def _stored_validation_report(s0_unit: Mapping[str, Any]) -> dict[str, Any]:
    """The validation of ``G0`` against ``O'``, from S0. Round 0 of S3 does not validate again."""
    sets = s0_unit["against_Oprime"]
    return {
        "consistent": sets["consistent"],
        "error": sets["error"],
        "unsatisfiable_classes": [],
        "messages": list(sets["messages"]),
        "n_violations": s0_unit["n_violations_Oprime"],
        "hermit_elapsed_s": s0_unit["hermit_elapsed_s"],
        "shacl_elapsed_s": s0_unit["shacl_elapsed_s"],
        "validate_elapsed_s": s0_unit["validate_elapsed_s"],
        "source": "S0",
    }


def _stored_generation(
    unit: StartUnit, raw_text: str, undefined: tuple[str, ...]
) -> GenerationRecord:
    """A record for the stored graph. It is not a call: round 0 of S3 reads no cache entry."""
    return GenerationRecord(
        condition="A2",
        seed=SEED,
        target_class=unit.target_class,
        provider="stored",
        model="stored",
        temperature=0.0,
        prompt_version="v3",
        prompt_hash="stored",
        strict_parse_ok=True,
        lenient_parse_ok=True,
        prefix_completed_parse_ok=True,
        parse_error=None,
        n_requested=0,
        n_individuals=_count_individuals(unit.graph()),
        n_type_triples=0,
        n_property_triples=0,
        undefined_terms=undefined,
        turtle=unit.turtle,
        raw_text=raw_text,
    )


def _count_individuals(graph: Graph) -> int:
    from ollab.kgen.generate import _individual_count

    return _individual_count(graph)


# --------------------------------------------------------------------------- run over changes


def _summary(units: list[dict[str, Any]], timeout_s: float) -> dict[str, Any]:
    def items(treatment: str, flag: bool | None = None) -> list[dict[str, Any]]:
        out = []
        for unit in units:
            if flag is not None and unit["prompt_changed"] is not flag:
                continue
            record = unit[treatment]
            out.append(
                {
                    "target_class": unit["target_class"],
                    "evaluation": record["evaluation"],
                    "coverage": record["coverage"],
                    "cost": record["cost"],
                }
            )
        return out

    summary: dict[str, Any] = {t: summarize(items(t), timeout_s) for t in TREATMENTS}
    summary["paired"] = {
        "S2_minus_S2c": paired(summary["S2"], summary["S2c"]),
        "S3_minus_S2": paired(summary["S3"], summary["S2"]),
    }
    split: dict[str, Any] = {}
    for label, flag in (("prompt_changed_true", True), ("prompt_changed_false", False)):
        s2, s2c = summarize(items("S2", flag), timeout_s), summarize(items("S2c", flag), timeout_s)
        split[label] = {"S2": s2, "S2c": s2c, "S2_minus_S2c": paired(s2, s2c)}
    summary["by_prompt_changed"] = split
    return summary


def read_s0(path: Path, hashes: Mapping[str, Any]) -> dict[str, Any]:
    """The S0 and S1 file of a change. It has to exist, and carry the hashes of this run."""
    if not path.is_file():
        raise TreatError(f"missing {path}: run `ollab evolution s0s1` first")
    document = json.loads(path.read_text(encoding="utf-8"))
    for name in ("changes_sha256", "config_sha256"):
        if document["hashes"].get(name) != hashes[name]:
            raise TreatError(
                f"{path}: S0 was run with {name}={document['hashes'].get(name)!r}, "
                f"this run has {hashes[name]!r}"
            )
    return document


def run_treatments(
    config: EvolutionConfig,
    *,
    config_path: Path,
    client: LLMClient,
    cwd: Path | None = None,
    changes_path: Path | None = None,
    output: Path | None = None,
    only: tuple[str, ...] = (),
    max_units: int | None = None,
    load: Callable[..., StartingState] | None = None,
    raw_texts: Callable[..., dict[str, str]] | None = None,
    check: Callable[..., Any] | None = None,
    shacl: Callable[..., Any] | None = None,
    build: Callable[..., Any] = build_ontology,
    warmup: Callable[[], None] | None = None,
    log: Callable[[str], None] | None = None,
) -> list[tuple[str, str, Path]]:
    """S2, S2c and S3 for each change of ``changes.json``, in the order of the file.

    Returns ``(change_id, status, path)`` with ``status`` one of ``run``, ``no_invalidated_unit``
    (skipped, and recorded in the output file) and ``already_complete``. The S0 files are read from
    ``config.output``. ``output`` replaces it for the files written. ``max_units`` keeps the first
    units only (a trial): the file says so, and a full run does not take it for a finished change.
    """
    if max_units is not None and max_units < 1:
        raise TreatError("max_units must be positive")
    load = load or load_starting_state
    raw_texts = raw_texts or _stored_raw_texts
    check = check or check_consistency
    shacl = shacl or validate_shacl
    say = log or (lambda _text: None)
    changes_path = changes_path or resolve(config.output, cwd) / "changes.json"
    lock = check_inputs(config, changes_path, cwd)
    document = json.loads(changes_path.read_text(encoding="utf-8"))
    entries = document["changes"]
    unknown = set(only) - {e["id"] for e in entries}
    if unknown:
        raise TreatError(f"unknown change ids: {sorted(unknown)}")
    if only:
        entries = [e for e in entries if e["id"] in set(only)]
    read_from = resolve(config.output, cwd)
    destination = resolve(output or config.output, cwd)
    hashes = {
        "changes_sha256": sha256_file(changes_path),
        "config_sha256": sha256_file(config_path),
        "lock_sha256": lock["lock_sha256"],
        "lock_passed": lock["lock_passed"],
    }
    once = _once(warmup)
    sources = {Path(p).stem: resolve(Path(p), cwd) for p in config.ontologies}
    states: dict[str, StartingState] = {}
    raws: dict[str, dict[str, str]] = {}
    done: list[tuple[str, str, Path]] = []
    for entry in entries:
        name = entry["ontology"]
        source = sources[name]
        folder = destination / name / entry["id"]
        final_path = folder / OUTPUT_NAME
        if final_path.is_file():
            existing = json.loads(final_path.read_text(encoding="utf-8"))
            same = all(
                existing["hashes"].get(key) == hashes[key]
                for key in ("changes_sha256", "config_sha256")
            )
            if same and existing.get("max_units") == max_units:
                say(f"{entry['id']}: already complete, skipped")
                done.append((entry["id"], "already_complete", final_path))
                continue
            if same and existing.get("max_units") is None and max_units is not None:
                raise TreatError(
                    f"{final_path} is a complete change: --max-units would replace it by a trial"
                )
        s0_path = read_from / name / f"{entry['id']}.json"
        s0 = read_s0(s0_path, hashes)
        s0_hashes = {**hashes, "s0_file_sha256": sha256_file(s0_path)}
        invalidated = [u for u in s0["s0"]["units"] if u["invalidated"] is True]
        started = time.perf_counter()
        base = {
            "change": dict(entry),
            "hashes": s0_hashes,
            "validation_timeout_s": config.validation_timeout_s,
            "concurrent_activity": config.concurrent_activity,
            "model": config.model,
            "prompt_version": config.prompt_version,
            "temperature": config.temperature,
            "max_tokens": config.max_tokens,
            "num_ctx": config.num_ctx,
            "n_individuals": config.n_individuals,
            "seed": SEED,
            "replicate_indexes": {t: replicate_index(t, int(entry["k"])) for t in TREATMENTS},
            "max_units": max_units,
            "n_invalidated_S0": len(invalidated),
        }
        if not invalidated:
            say(f"{entry['id']}: no invalidated unit, skipped (recorded)")
            _write(
                final_path,
                {
                    **base,
                    "skipped": True,
                    "skip_reason": "no_invalidated_unit",
                    "n_units_treated": 0,
                    "units": [],
                    "summary": None,
                    "elapsed_s_this_execution": time.perf_counter() - started,
                },
            )
            done.append((entry["id"], "no_invalidated_unit", final_path))
            continue
        if name not in states:
            states[name] = load(config, source, cwd=cwd)
            raws[name] = raw_texts(config, source, cwd=cwd)
        chosen = invalidated if max_units is None else invalidated[:max_units]
        say(f"{entry['id']}: k={entry['k']}, {len(chosen)} of {len(invalidated)} invalidated units")
        with tempfile.TemporaryDirectory(prefix="ollab-s2-", ignore_cleanup_errors=True) as tmp:
            built = build(source, Path(tmp), to_change_from_record(entry["axiom"]))
            prime = load_ontology(built.path)
            treater = ChangeTreater(
                entry=entry,
                s0=s0,
                config=config,
                archive=TreatmentArchive(
                    folder / ARCHIVE_NAME,
                    entry["id"],
                    hashes["changes_sha256"],
                    hashes["config_sha256"],
                ),
                client=client,
                original=load_ontology(source),
                prime=prime,
                built_path=built.path,
                shapes=build_shapes(prime).graph,
                check=check,
                shacl=shacl,
                warmup=once,
                log=say,
            )
            by_name = {u.target_class: u for u in states[name].units}
            units = [
                treater.treat_unit(by_name[u["target_class"]], u, raws[name][u["target_class"]])
                for u in chosen
            ]
        _write(
            final_path,
            {
                **base,
                "skipped": False,
                "n_units_treated": len(units),
                "units": units,
                "summary": _summary(units, config.validation_timeout_s),
                "n_replayed_calls": treater.n_replayed_calls,
                "warmup_elapsed_s": treater.warmup_s if treater.warmup_s else None,
                "elapsed_s_this_execution": time.perf_counter() - started,
            },
        )
        done.append((entry["id"], "run", final_path))
    return done


def _once(function: Callable[[], None] | None) -> Callable[[], None] | None:
    """``function`` runs on its first call only (the model is loaded once per execution)."""
    if function is None:
        return None
    state = {"done": False}

    def run() -> None:
        if not state["done"]:
            state["done"] = True
            function()

    return run


def _write(path: Path, document: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _stored_raw_texts(
    config: EvolutionConfig, source: Path, *, cwd: Path | None = None
) -> dict[str, str]:
    """The raw A1 completion of each stored unit (``results/kgen_main/raw_completions.jsonl``)."""
    return _archived_a1_text(resolve(config.start, cwd) / "raw_completions.jsonl", source.stem)
