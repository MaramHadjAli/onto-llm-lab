# Phase 3, record of the S0 and S1 run (19-20 December 2026)

This file records what the S0 and S1 run produced, the incidents met, and the figures that the next step inherits. It adds no rule. `docs/evolution.md` and `docs/evolution_draw.md` are unchanged. Every number below was computed by read-only scripts from the files in `results/kgen_evolution/<ontology>/`.

## Provenance

- Command: `ollab evolution s0s1 --config configs/evolution.yaml` from the repository root. The output folder is the one of the config, `results/kgen_evolution`. All 27 changes of `changes.json` were processed, in file order.
- Code: git tag `s0s1-code-v1`, commit `e5fe73502127e1335d3e249e6882a6ddb222c2dc`. The tag, `HEAD` and the committed `src/` are identical at the time of this record.
- Start: 19 December 2026, 17:29:11 (first change file time minus its `elapsed_s_this_execution`). End: 20 December 2026, 13:06:52 (last change file written).
- `changes_sha256`: `98053b6fb2d9bc29d307f1d2e33819246a019d50071ca4b28caf14a3d12624fb`
- `config_sha256`: `23bb8e041c35a2aed6140b614637aa49f880a5768c8a5ad761574b740c3aa79a`
- `concurrent_activity`: "none; Docker and virtual machines closed, no other Ollama use". `validation_timeout_s`: 600.
- Every archive line and every change file carries these two hashes. No change was resumed (`n_resumed_units` is 0 everywhere).

## Completeness

- 27 change files: 13 Pizza and 14 Wine. Their `change_id` values are exactly those of `changes.json`: none is missing and none is extra.
- Units per change: 29 for Pizza (`pizza.owl#Cajun` excluded, `parse_failed`) and 30 for Wine. No unit appears twice in any `validations.jsonl`, and each archive has one baseline line.
- The S1 scores stored in the files equal a recomputation from the per-unit fields.

## Result tables

Seconds are wall-clock and are not benchmarks. **S0 s** is the sum of the `validate_elapsed_s` of the units, the baseline of `O'` excluded, with the rule of incident I1: a unit in `validation_timeout` counts 600 s. **S1 s** is the stored `s1.total_elapsed_s`. TO is the number of units in `validation_timeout` under `O'`.

**Reading A** (principal) is the file as stored, with line 137 of `docs/evolution.md`: a unit with a non-empty SHACL part is invalidated even when HermiT did not finish. **Reading B** (sensitivity) takes the units in timeout out of F and V. `F` is the flagged units, `V` the invalidated units, `–` is null (empty denominator). When `V` is empty the recall is null and the precision is 0 whenever something is flagged.

### Per change

| Ontology | Stratum | Type | Id | Units | TO | S0 s | S1 s | A recall | A precision | A F/V/F∩V | B recall | B precision | B F/V/F∩V |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pizza | uniform | disjoint | 23c966bdc3 | 29 | 0 | 50.5 | 0.22 | – | 0.000 | 2/0/0 | – | 0.000 | 2/0/0 |
| pizza | uniform | disjoint | 4005e15bc3 | 29 | 0 | 49.2 | 0.27 | – | 0.000 | 2/0/0 | – | 0.000 | 2/0/0 |
| pizza | uniform | disjoint | 503edc722c | 29 | 0 | 48.7 | 0.18 | – | 0.000 | 2/0/0 | – | 0.000 | 2/0/0 |
| pizza | uniform | disjoint | 662cc52371 | 29 | 0 | 48.7 | 0.22 | – | 0.000 | 3/0/0 | – | 0.000 | 3/0/0 |
| pizza | uniform | functional | 1e48351971 | 29 | 0 | 48.8 | 0.19 | – | 0.000 | 5/0/0 | – | 0.000 | 5/0/0 |
| pizza | uniform | range | 34aca55361 | 29 | 0 | 49.2 | 0.24 | 1.000 | 0.833 | 6/5/5 | 1.000 | 0.833 | 6/5/5 |
| pizza | uniform | range | 95087dbc1a | 29 | 0 | 49.6 | 0.36 | 1.000 | 0.833 | 6/5/5 | 1.000 | 0.833 | 6/5/5 |
| pizza | uniform | range | bf4d213946 | 29 | 0 | 48.8 | 0.30 | 1.000 | 0.160 | 25/4/4 | 1.000 | 0.160 | 25/4/4 |
| pizza | uniform | range | eaf89545a9 | 29 | 0 | 48.9 | 0.23 | 1.000 | 0.833 | 6/5/5 | 1.000 | 0.833 | 6/5/5 |
| pizza | uniform | delete | 23fd590db0 | 29 | 0 | 48.7 | 0.24 | – | 0.000 | 1/0/0 | – | 0.000 | 1/0/0 |
| pizza | uniform | delete | 9c4d0aa30c | 29 | 0 | 48.9 | 0.36 | – | 0.000 | 1/0/0 | – | 0.000 | 1/0/0 |
| pizza | targeted | range | 245775ad93 | 29 | 0 | 60.5 | 0.24 | 1.000 | 1.000 | 5/5/5 | 1.000 | 1.000 | 5/5/5 |
| pizza | targeted | range | e3af1776b3 | 29 | 0 | 53.6 | 0.24 | 1.000 | 0.625 | 8/5/5 | 1.000 | 0.625 | 8/5/5 |
| wine | uniform | disjoint | 18736d1245 | 30 | 0 | 664.1 | 0.17 | – | 0.000 | 4/0/0 | – | 0.000 | 4/0/0 |
| wine | uniform | disjoint | 9c57d36024 | 30 | 0 | 575.7 | 0.09 | – | 0.000 | 2/0/0 | – | 0.000 | 2/0/0 |
| wine | uniform | disjoint | d453fb1f18 | 30 | 0 | 549.9 | 0.09 | – | 0.000 | 2/0/0 | – | 0.000 | 2/0/0 |
| wine | uniform | disjoint | fb0c371d83 | 30 | 0 | 551.4 | 0.09 | – | 0.000 | 2/0/0 | – | 0.000 | 2/0/0 |
| wine | uniform | range | 3048cc773a | 30 | 0 | 1077.6 | 0.12 | 1.000 | 0.923 | 13/12/12 | 1.000 | 0.923 | 13/12/12 |
| wine | uniform | range | 7d41ca20be | 30 | 13 | 14637.9 | 0.12 | 1.000 | 1.000 | 1/1/1 | – | – | 0/0/0 |
| wine | uniform | range | ae52d60d17 | 30 | 0 | 2800.8 | 0.41 | 1.000 | 0.923 | 13/12/12 | 1.000 | 0.923 | 13/12/12 |
| wine | uniform | range | f95fcd6c9e | 30 | 0 | 1494.1 | 0.35 | 1.000 | 0.923 | 13/12/12 | 1.000 | 0.923 | 13/12/12 |
| wine | uniform | delete | 6267709bfd | 30 | 0 | 661.0 | 0.23 | – | 0.000 | 17/0/0 | – | 0.000 | 17/0/0 |
| wine | uniform | delete | ae801dc5a2 | 30 | 0 | 648.6 | 0.18 | – | 0.000 | 1/0/0 | – | 0.000 | 1/0/0 |
| wine | targeted | disjoint | 30d63b9d2e | 30 | 0 | 643.1 | 0.18 | 1.000 | 1.000 | 1/1/1 | 1.000 | 1.000 | 1/1/1 |
| wine | targeted | disjoint | afb1eb364c | 30 | 0 | 594.1 | 0.13 | 1.000 | 0.333 | 3/1/1 | 1.000 | 0.333 | 3/1/1 |
| wine | targeted | range | 6ba6c224df | 30 | 0 | 1228.5 | 0.11 | 1.000 | 1.000 | 21/21/21 | 1.000 | 1.000 | 21/21/21 |
| wine | targeted | range | f390963fdc | 30 | 5 | 3834.1 | 0.24 | 1.000 | 1.000 | 22/22/22 | 1.000 | 1.000 | 17/17/17 |

### Totals

Recall and precision are pooled over the units of the group (sums of F, V and F∩V). The two strata are never pooled in a recall or a precision. Per-ontology rows are descriptive only, as in the protocol.

**By stratum**

| Group | Changes | Units | TO | S0 s | S1 s | A recall | A precision | A F/V/F∩V | B recall | B precision | B F/V/F∩V |
|---|---|---|---|---|---|---|---|---|---|---|---|
| uniform | 21 | 619 | 13 | 24201.0 | 4.66 | 1.000 | 0.441 | 127/56/56 | 1.000 | 0.437 | 126/55/55 |
| targeted | 6 | 178 | 5 | 6414.1 | 1.13 | 1.000 | 0.917 | 60/55/55 | 1.000 | 0.909 | 55/50/50 |

**By ontology (descriptive)**

| Group | Changes | Units | TO | S0 s | S1 s | A recall | A precision | A F/V/F∩V | B recall | B precision | B F/V/F∩V |
|---|---|---|---|---|---|---|---|---|---|---|---|
| pizza | 13 | 377 | 0 | 654.0 | 3.29 | 1.000 | 0.403 | 72/29/29 | 1.000 | 0.403 | 72/29/29 |
| wine | 14 | 420 | 18 | 29961.1 | 2.50 | 1.000 | 0.713 | 115/82/82 | 1.000 | 0.697 | 109/76/76 |

**By ontology and stratum**

| Group | Changes | Units | TO | S0 s | S1 s | A recall | A precision | A F/V/F∩V | B recall | B precision | B F/V/F∩V |
|---|---|---|---|---|---|---|---|---|---|---|---|
| pizza / uniform | 11 | 319 | 0 | 539.8 | 2.81 | 1.000 | 0.322 | 59/19/19 | 1.000 | 0.322 | 59/19/19 |
| pizza / targeted | 2 | 58 | 0 | 114.1 | 0.48 | 1.000 | 0.769 | 13/10/10 | 1.000 | 0.769 | 13/10/10 |
| wine / uniform | 10 | 300 | 13 | 23661.1 | 1.85 | 1.000 | 0.544 | 68/37/37 | 1.000 | 0.537 | 67/36/36 |
| wine / targeted | 4 | 120 | 5 | 6300.0 | 0.65 | 1.000 | 0.957 | 47/45/45 | 1.000 | 0.952 | 42/40/40 |

**By stratum and type**

| Group | Changes | Units | TO | S0 s | S1 s | A recall | A precision | A F/V/F∩V | B recall | B precision | B F/V/F∩V |
|---|---|---|---|---|---|---|---|---|---|---|---|
| uniform / disjoint | 8 | 236 | 0 | 2538.2 | 1.33 | – | 0.000 | 19/0/0 | – | 0.000 | 19/0/0 |
| uniform / functional | 1 | 29 | 0 | 48.8 | 0.19 | – | 0.000 | 5/0/0 | – | 0.000 | 5/0/0 |
| uniform / range | 8 | 236 | 13 | 20206.8 | 2.13 | 1.000 | 0.675 | 83/56/56 | 1.000 | 0.671 | 82/55/55 |
| uniform / delete | 4 | 118 | 0 | 1407.2 | 1.01 | – | 0.000 | 20/0/0 | – | 0.000 | 20/0/0 |
| targeted / disjoint | 2 | 60 | 0 | 1237.3 | 0.31 | 1.000 | 0.500 | 4/2/2 | 1.000 | 0.500 | 4/2/2 |
| targeted / range | 4 | 118 | 5 | 5176.8 | 0.83 | 1.000 | 0.946 | 56/53/53 | 1.000 | 0.941 | 51/48/48 |

All 27 changes, counts and seconds only: 797 units, 18 TO, S0 30615.1 s, S1 5.79 s.

## Incidents

### I1. Console pause in `wine-targeted-range-f390963fdc`

- One unit, `wine#TableWine` of that change, has `validate_elapsed_s` = 39710.2 s instead of about 600 s (`hermit_elapsed_s` 39710.0 s). Its status is `validation_timeout`, like the four other timeouts of the change (600.3 to 600.6 s). The stored `elapsed_s_this_execution` of the change equals the sum of its units plus the baseline within 0.9 s, so the pause sits inside this one unit. The probable cause is a pause of the console window: the process resumed at 12:23:22 on 20 December, when the operator interacted with the window, and the Windows power log holds no sleep or wake event for the period. This is an inference, not a direct observation. `perf_counter` keeps counting during a pause, so the timeout was seen only when the process resumed.
- Confirmation by comparison with the trial. The trial of 19 December (`%TEMP%\ollab_s0s1_trial`, same code, same change) was compared with the run, unit by unit, on `consistent`, `error`, `n_violations`, the messages, the list of unsatisfiable classes, the induced status and the S1 flag. **`wine-targeted-range-f390963fdc`: 30 units compared, 0 difference.** **`pizza-targeted-range-e3af1776b3`: 29 units compared, 0 difference.** In the trial `TableWine` also ended in `validation_timeout`, at 600.3 s, and the same five Wine units timed out in both (`TableWine`, `VintageYear`, `WhiteBordeaux`, `WhiteBurgundy`, `WhiteLoire`).
- Rule, declared before this record analysed the seconds: in every total of seconds, a unit in `validation_timeout` counts `validation_timeout_s` (600 s), whatever its stored `validate_elapsed_s`. This applies to all 18 units in timeout, so the rule treats every change alike.
- The raw files are not modified. The S0 total of the 27 changes is 69735.2 s as stored and 30615.1 s with the rule (about 30 600 s, 8.5 h). The tables above use the corrected value.

### I2. `wine-uniform-range-7d41ca20be`: baseline of `O'` in timeout

- The baseline run on `O'` ended in `validation_timeout` at 600.4 s, although the draw had accepted this change because HermiT finished on `O'` (docs/evolution.md, Acceptance). HermiT alone on the same `O'`, run once on an idle machine on 20 December with a delay of 1800 s, finished consistent in 427.6 s of wall clock (build of `O'` included), with no unsatisfiable class. That run is a diagnostic. It is stored nowhere in the results and is used for no figure.
- 26 of the 30 units have a null status (14 with `baseline_not_finished (against O')`, 12 with `validation_timeout (against O')`) and 4 are evaluable: 3 not invalidated and 1 invalidated (`WhiteBurgundy`, invalidated by its SHACL part while in timeout).
- The change is kept as recorded and is not run again. It is excluded from the S0 metrics that need a status and it is counted in the report. For transparency the tables above show it as stored: reading A has one flagged and invalidated unit for it (`F/V/F∩V` = 1/1/1), reading B none. Without this change the Wine and uniform totals of reading A lose that unit.

### I3. Timeouts

- 18 units in `validation_timeout` under `O'`, in 2 changes, both Wine: `wine-targeted-range-f390963fdc` (5) and `wine-uniform-range-7d41ca20be` (13). Pizza has none. No change has all its units in timeout. S1 recall is 1 in both readings in every change where it is defined.

## Consequences for S2, S2c and S3

S2, S2c and S3 act on the units that S0 marks as invalidated (docs/evolution.md, Treatments), not on the units S1 flags.

- Units invalidated by S0, reading A: **Pizza 29**, **Wine 82**. Of the Wine units, 6 are in timeout under `O'` and are invalidated by their SHACL part. One of them belongs to the change of I2: without that change Wine has 81.
- Changes with at least one invalidated unit (reading A):

| Ontology | Stratum | Type | Id | Invalidated units |
|---|---|---|---|---|
| pizza | uniform | range | pizza-uniform-range-34aca55361 | 5 |
| pizza | uniform | range | pizza-uniform-range-95087dbc1a | 5 |
| pizza | uniform | range | pizza-uniform-range-bf4d213946 | 4 |
| pizza | uniform | range | pizza-uniform-range-eaf89545a9 | 5 |
| pizza | targeted | range | pizza-targeted-range-245775ad93 | 5 |
| pizza | targeted | range | pizza-targeted-range-e3af1776b3 | 5 |
| wine | uniform | range | wine-uniform-range-3048cc773a | 12 |
| wine | uniform | range | wine-uniform-range-7d41ca20be | 1 |
| wine | uniform | range | wine-uniform-range-ae52d60d17 | 12 |
| wine | uniform | range | wine-uniform-range-f95fcd6c9e | 12 |
| wine | targeted | disjoint | wine-targeted-disjoint-30d63b9d2e | 1 |
| wine | targeted | disjoint | wine-targeted-disjoint-afb1eb364c | 1 |
| wine | targeted | range | wine-targeted-range-6ba6c224df | 21 |
| wine | targeted | range | wine-targeted-range-f390963fdc | 22 |

- 13 changes have no invalidated unit: uniform delete 4, uniform disjoint 8, uniform functional 1. The `delete` controls, the uniform `disjoint` changes and the uniform `functional` change have none, so S2, S2c and S3 have nothing to treat there, while S1 flags units that S0 does not invalidate.

**Estimated duration of step 4 (S2, S2c, S3), in hours.** It is an estimate, not a measurement. The A1 calls are taken from `results/kgen_noise` (qwen2.5:7b, uncached: Pizza 44.3 s, Wine 63.3 s), the repair calls from `results/kgen_main` (Wine 50.2 s, 41 calls) and `results/phase2a_tiny` (Pizza 47.1 s, 3 calls), the validation seconds from the S0 files, and 29 of the 30 units of `kgen_main` used the 3 repair rounds. The baseline of `O'`, the model loading and any timeout of a baseline are not counted.

| Ontology | Scenario | S2 | S2c | S3 | Total | Share of the total |
|---|---|---|---|---|---|---|
| pizza | low | 0.33 | 0.33 | 0.70 | 1.37 | 18 % |
| pizza | base | 0.38 | 0.38 | 1.15 | 1.91 | 11 % |
| pizza | high | 0.43 | 0.43 | 1.40 | 2.26 | 9 % |
| wine | low | 1.56 | 1.56 | 3.12 | 6.23 | 82 % |
| wine | base | 3.33 | 3.33 | 9.00 | 15.66 | 89 % |
| wine | high | 4.76 | 4.76 | 13.25 | 22.77 | 91 % |
| both | low | | | | 7.6 | 100 % |
| both | base | | | | 17.6 | 100 % |
| both | high | | | | 25.0 | 100 % |

The total is **7.6 h, 17.6 h and 25.0 h** (low, base, high). Wine is 82 %, 89 % and 91 % of it.
