# Phase 3, readings of the protocol for S2, S2c and S3 (20 December 2026)

This file is written before the full S2, S2c and S3 run. It records how the code reads the protocol where the protocol leaves a choice, and what the run will treat. It adds no rule. `docs/evolution.md`, `docs/evolution_draw.md` and `docs/evolution_s0s1.md` are unchanged. The list of units in section 4 was read from the S0 files in `results/kgen_evolution/<ontology>/` by a read-only script.

## 1. Provenance

- Command: `ollab evolution s2s3 --config configs/evolution.yaml` from the repository root. It reads the S0 files of the S0 and S1 run in the output folder of the config, `results/kgen_evolution`, and writes `treatments.json` and `raw_completions.jsonl` for each change under `results/kgen_evolution/<ontology>/<change_id>/`. The LLM cache is `cache/llm` unless `--cache-dir` or `LLM_CACHE_DIR` says otherwise.
- Code: git tag `s2s3-code-v1`, commit `c28f4f0429939498acf5017d91fcf1665d1c6a8a` ("Phase 3 step 4: S2, S2c and S3 treatments"). At the time of this record `HEAD` is that commit and the working tree was clean before this file was added.
- `changes_sha256`: `98053b6fb2d9bc29d307f1d2e33819246a019d50071ca4b28caf14a3d12624fb` (SHA-256 of `results/kgen_evolution/changes.json`).
- `config_sha256`: `23bb8e041c35a2aed6140b614637aa49f880a5768c8a5ad761574b740c3aa79a` (SHA-256 of `configs/evolution.yaml`).
- Both hashes are written in every archive line and every `treatments.json`. A resume is refused if either one changes, or if the S0 file of the change carries other hashes.

## 2. Readings of the protocol

**Stop of S3 at round 0.** Protocol: "The loop stops when a round is clean under the rule of `docs/metrics.md` against `O'`, or after 3 repair calls." Round 0 is the stored graph, so the rule applies to it too. A stored graph that is clean against `O'` stops the loop at round 0 and no repair call is made. `docs/metrics.md` defines clean as follows: "A round is clean when all of the following hold: `parse_ok` is true; `undefined_terms` is empty; HermiT finished with `consistent` true; SHACL ran and returned zero violations." The rule does not look at unsatisfiable classes. A stored graph whose only induced violation is an unsatisfiable class could therefore stop at round 0. In the S0 files, among the 111 invalidated units, 0 have under `O'` a consistent graph with 0 SHACL violation (`undefined_terms` is not stored in S0, but it can only lower this count), so no unit is clean at round 0 and the stop at round 0 is not expected in the full run. The acceptance filter of the draw (`docs/evolution.md`, Acceptance) rejects a change whose `O'` has an unsatisfiable class that `O` does not have, which agrees with this count. The rule stays in the code for the case where it applies. The stop reason is stored with the unit.

**Unparsed graph.** Protocol: "A graph that does not parse, or has no individual, eliminates nothing. [...] These units stay in the denominator as not eliminated, and are counted as `n_unparsed` and `n_empty`." The code follows this for the elimination metrics. Where the protocol defines no value, the code stores the introduced set of an unparsed graph as null. The unit is left out of the mean of introduced violations per unit and is counted apart (`n_unparsed`). It stays in the denominator of the elimination and clean-repair shares. A unit whose validation times out after a treatment is an exclusion (protocol, decision 10): it is left out of the three elimination metrics, with its reason, and counted.

**Replay of the same text in one change.** In S3 all repair calls of a change share one replicate index. When a later round produces the same previous output as an earlier one, the prompt is identical and the LLM cache answers. The protocol rule on replays applies: "The LLM seconds of a replayed call are read from the first line of that call in the archive of the change". The code applies it to a replay inside one execution as well as to a replay after a restart. The call is marked `resumed`, its tokens are read from the cache entry, and its seconds are those of the first archived call with the same cache key. The seconds of S3 can therefore exceed its wall-clock time.

**Ollama settings.** `configs/evolution.yaml` has no field for the provider settings. The code uses those of the `kgen_main` command: the Ollama URL of the environment (`OLLAMA_BASE_URL`, default local), a request timeout of 600 s, `keep_alive` of -1, and one short warm-up call before the first generation of an execution. The warm-up is not archived and not counted in a treatment; its seconds are stored once per file as `warmup_elapsed_s`. Model `qwen2.5:7b`, prompt `v3`, temperature 0, seed 0, `max_tokens` 1500, `num_ctx` 16384 and 5 individuals come from the config.

**Bootstrap across changes.** Protocol: "Every interval is a percentile bootstrap of the mean over changes". This step does not compute it. Each `treatments.json` holds the values of its own change and the paired differences S2 - S2c and S3 - S2 (S2 - S2c also split by `prompt_changed`). The aggregation with intervals, the cost of full regeneration and the tables of the report belong to a later step.

## 3. How time is counted

- LLM seconds of a call generated in the current execution are its wall-clock seconds. A replayed call (after a restart, or inside one execution) takes its tokens from the cache entry and its seconds from the first archived line of that call in the archive of the change.
- A call that reached the cache but has no archived line (interruption between the cache write and the archive line) has null seconds. It is left out of the seconds metric and counted, and its tokens are kept.
- Validation seconds are the `validate_elapsed_s` of each validation. As in `docs/evolution_s0s1.md`, a unit in `validation_timeout` counts `validation_timeout_s`, 600 s, in every total of seconds, whatever its stored value. The raw files are not modified.
- Seconds are wall-clock and are not benchmarks. The tokens are the uncached `prompt_eval_count` and `eval_count`.

## 4. Units treated

The units are the units with `invalidated` true in the `s0` part of each S0 file (reading A of `docs/evolution_s0s1.md`, which includes a unit in timeout whose SHACL part is not empty). Each is treated by S2, S2c and S3. The indexes are those of the protocol: for the change at position `k` of `changes.json`, S2 = 1 + 3k, S2c = 2 + 3k, S3 = 3 + 3k.

14 changes have at least one invalidated unit and 111 units are treated: 29 for Pizza (6 changes) and 82 for Wine (8 changes). The 13 other changes have none and are recorded as skipped (`skipped` true, `skip_reason` `no_invalidated_unit`), without a call.

| Ontology | Stratum | Type | k | Replicates S2 / S2c / S3 | Change id | Units | Classes |
|---|---|---|---|---|---|---|---|
| Pizza | uniform | range | 5 | 16 / 17 / 18 | `pizza-uniform-range-34aca55361` | 5 | American, AmericanHot, Food, NonVegetarianPizza, Pizza |
| Pizza | uniform | range | 6 | 19 / 20 / 21 | `pizza-uniform-range-eaf89545a9` | 5 | American, AmericanHot, Food, NonVegetarianPizza, Pizza |
| Pizza | uniform | range | 7 | 22 / 23 / 24 | `pizza-uniform-range-bf4d213946` | 4 | American, AmericanHot, Food, NonVegetarianPizza |
| Pizza | uniform | range | 8 | 25 / 26 / 27 | `pizza-uniform-range-95087dbc1a` | 5 | American, AmericanHot, Food, NonVegetarianPizza, Pizza |
| Wine | uniform | range | 15 | 46 / 47 / 48 | `wine-uniform-range-3048cc773a` | 12 | Anjou, Beaujolais, EarlyHarvest, Medoc, Riesling, RoseWine, SweetRiesling, WhiteBurgundy, WhiteTableWine, WhiteWine, WineTaste, Zinfandel |
| Wine | uniform | range | 16 | 49 / 50 / 51 | `wine-uniform-range-f95fcd6c9e` | 12 | Anjou, Beaujolais, EarlyHarvest, Medoc, Riesling, RoseWine, SweetRiesling, WhiteBurgundy, WhiteTableWine, WhiteWine, WineTaste, Zinfandel |
| Wine | uniform | range | 17 | 52 / 53 / 54 | `wine-uniform-range-ae52d60d17` | 12 | Anjou, Beaujolais, EarlyHarvest, Medoc, Riesling, RoseWine, SweetRiesling, WhiteBurgundy, WhiteTableWine, WhiteWine, WineTaste, Zinfandel |
| Wine | uniform | range | 18 | 55 / 56 / 57 | `wine-uniform-range-7d41ca20be` | 1 | WhiteBurgundy |
| Pizza | targeted | range | 21 | 64 / 65 / 66 | `pizza-targeted-range-e3af1776b3` | 5 | American, AmericanHot, Food, NonVegetarianPizza, Pizza |
| Pizza | targeted | range | 22 | 67 / 68 / 69 | `pizza-targeted-range-245775ad93` | 5 | American, AmericanHot, Food, NonVegetarianPizza, Pizza |
| Wine | targeted | disjoint | 23 | 70 / 71 / 72 | `wine-targeted-disjoint-30d63b9d2e` | 1 | SweetRiesling |
| Wine | targeted | disjoint | 24 | 73 / 74 / 75 | `wine-targeted-disjoint-afb1eb364c` | 1 | ItalianWine |
| Wine | targeted | range | 25 | 76 / 77 / 78 | `wine-targeted-range-f390963fdc` | 22 | AlsatianWine, Anjou, Beaujolais, Chardonnay, DryRiesling, Medoc, Meritage, PinotBlanc, RedBordeaux, Riesling, RoseWine, TableWine, VintageYear, WhiteBordeaux, WhiteBurgundy, WhiteLoire, WhiteTableWine, WhiteWine, WineDescriptor, WineGrape, WineTaste, Zinfandel |
| Wine | targeted | range | 26 | 79 / 80 / 81 | `wine-targeted-range-6ba6c224df` | 21 | AlsatianWine, Anjou, Beaujolais, Chardonnay, CotesDOr, DryRiesling, EarlyHarvest, Margaux, Pauillac, PinotBlanc, RedBordeaux, RoseWine, SweetRiesling, VintageYear, WhiteBurgundy, WhiteLoire, WhiteTableWine, WineDescriptor, WineGrape, WineTaste, Zinfandel |

Skipped (no invalidated unit): `pizza-uniform-disjoint-23c966bdc3`, `pizza-uniform-disjoint-4005e15bc3`, `pizza-uniform-disjoint-503edc722c`, `pizza-uniform-disjoint-662cc52371`, `pizza-uniform-functional-1e48351971`, `pizza-uniform-delete-23fd590db0`, `pizza-uniform-delete-9c4d0aa30c`, `wine-uniform-disjoint-18736d1245`, `wine-uniform-disjoint-9c57d36024`, `wine-uniform-disjoint-d453fb1f18`, `wine-uniform-disjoint-fb0c371d83`, `wine-uniform-delete-ae801dc5a2`, `wine-uniform-delete-6267709bfd`.

## 5. Test run

To test the code, one run of 2 units (`American` and `AmericanHot`) was made on `pizza-uniform-range-34aca55361` with `--max-units 2`. Its output folder and its LLM cache were temporary folders outside the repository. Its outputs are not kept in the repository and serve no result. The folders `results/kgen_evolution` and `cache/llm` received no file from it (their file lists, sizes and times were identical before and after).

The replicate indexes of the earlier steps were read in the files, and in the 430 entries of `cache/llm` (the `request.replicate_index` field):

- `results/kgen_main`: index 0 only (354 archived lines). `results/kgen_llama_a0a1`: index 0 only (120 lines). The two stalled folders, `results/kgen_main_stalled` and `results/kgen_llama_stalled`: index 0 only (19 and 9 lines).
- `results/kgen_noise`: indexes 0, 1 and 2 (40 lines each).
- `cache/llm`: 350 entries with index 0, 40 with index 1, 40 with index 2.

The 14 treated changes have `k` from 5 to 26, so their indexes run from 16 (S2 of `k` = 5) to 81 (S3 of `k` = 26). The indexes 1 and 2 of the noise study are below 16, and no index of this step is 0, 1 or 2. The cache key includes the replicate index, so no entry of an earlier step has the same key as a call of the full run. An earlier entry could only be read by a call of this step with an index in {0, 1, 2}, and there is none. The entries written by the full run come in addition to the 430 above.
