# Phase 3: maintenance after an ontology change

This protocol was written before any Phase 3 code and before any Phase 3 run. It fixes the changes, the treatments, the definitions, and the metrics. A metric is not added, dropped, or redefined after a run has been seen. Treatments with a worse score are reported with the others. The points that were open in the first text are settled in the last section, `Decisions`.

**Edit of 18 December 2026.** This text replaces the first version. The edit settles the open points, corrects the definition of an invalidated unit, adds a second stratum of changes, adds a lock that must pass before any run, and adds an `Execution` section. No Phase 3 code has been written and no Phase 3 run has been made at the time of the edit.

**Edit of 19 December 2026.** This edit changes the targeted `disjoint` rule, states a limit of the targeted `range` rule, replaces the way a resumed run recovers its cost, and adds a candidate count before any draw. The rest of the text is unchanged, except one sentence of the targeted candidates that said how the strata differ. It is brought in line with the new limit. No Phase 3 code has been written and no Phase 3 run has been made at the time of this edit either.

**Second edit of 19 December 2026.** This edit records decisions taken after reading `candidates.json` (`results/kgen_evolution/candidates.json`) and before any draw. It changes the expected number of changes, stratifies the `delete` control by axiom type, and adds a limit on the `disjoint` lists. The rest of the text is unchanged. The numbers quoted elsewhere in this document for the first design (28, 12, 24, 40, and the replicate index 120) are not rewritten. Under `Changes`, the numbers of `changes.json` prevail over them. No draw has been made and no Phase 3 run has been made at the time of this edit.

## Question

An ontology changes from `O` to `O'` by one axiom, added or removed. Individuals were already generated against `O`. What should be done with them?

The candidates are: do nothing, revalidate everything, revalidate only what the change can reach, regenerate what broke, or repair what broke. The experiment measures what each costs and what each leaves wrong. It does not claim to find the best policy in general.

## Starting state

The starting state is the 30 A1 completions per ontology in `results/kgen_main` (Pizza and Wine, `qwen2.5:7b`, prompt `v3`, temperature 0, replicate index 0, 5 individuals requested, token cap 1500). The classes are the sorted draw of `select_classes` with class seed 0, as in `docs/metrics.md`.

No generation is run to build the starting state. The stored completion text and the stored validation against `O` are read from `results/kgen_main/<ontology>.json` and `raw_completions.jsonl`. `results/kgen_main_stalled` is not used.

A **unit** is one target class and its stored A1 graph. There are 60 units. The graph that is validated is the prefix-completed graph defined in `docs/prompt_versions.md`. A unit whose stored graph did not parse has no individuals to validate. It is left out of every Phase 3 metric and counted in `n_excluded`, with the reason `parse_failed`.

## Changes

Changes are produced by one script, with seed 0, before any graph is validated against any `O'`. The script writes `changes.json`: for each change the ontology, the stratum, the type, the axiom, the candidate count, and every candidate rejected before it. The hash of that file is recorded in the run output. A change is not replaced after a run has been seen.

There are two strata. They are reported separately and are never pooled.

- **uniform**: 26 changes expected, 12 for Pizza and 14 for Wine.
- **targeted**: 8 changes expected, 4 for each ontology. Only the types `disjoint` and `range`, 2 each. The targeted `functional` is empty (see below).

| type | uniform, Pizza / Wine | targeted, per ontology | what it is |
|---|---|---|---|
| `disjoint` | 4 / 4 | 2 | `DisjointWith` between two named classes |
| `functional` | 2 / 4 | 0 | a maximum cardinality of 1 on an object property, written as `owl:FunctionalProperty` |
| `range` | 4 / 4 | 2 | `rdfs:range` of a named class on an object property |
| `delete` | 2 / 2 | 0 | removal of one existing axiom, one `DisjointWith` and one of another type. This is the control |

The first design had 14 uniform and 6 targeted changes per ontology, 40 in total. `candidates.json` gave these counts before any draw: the `functional` list has 2 candidates for Pizza and 4 for Wine, and it is the same list for both strata. The uniform stratum needs 4 and takes every candidate (all 2 for Pizza, all 4 for Wine). The targeted stratum excludes the changes already drawn in the uniform stratum, so its `functional` list is empty by construction. The expected number of changes is 34, 26 uniform and 8 targeted. It is subject to the acceptance filter. The final number is the number of changes in `changes.json`. It is not changed after a run has been seen.

Each change has a position `k` in `changes.json`, counted from 0, over all the changes of the file: the uniform stratum first (Pizza, then Wine, in drawing order), then the targeted stratum (Pizza, then Wine, in drawing order).

The same drawing rule applies to every type and to both strata. Only the candidate list differs.

**Present names.** For an ontology, `P_C` is the set of named classes that are the object of an `rdf:type` triple in at least one of its stored A1 graphs. The classes excluded by `select_classes` (`Thing`, `Nothing`, and its exclusion list) are not in `P_C`. `P_P` is the set of object properties of the ontology that are the predicate of at least one triple in at least one stored A1 graph. Only graphs that parsed contribute.

**Uniform candidates**, each list sorted by IRI:

- `disjoint`: unordered pairs `{a, b}` with `a` and `b` in `P_C`, `a` different from `b`, and no asserted `DisjointWith` or `AllDisjointClasses` on that pair in `O`.
- `functional`: properties in `P_P` with no asserted functional axiom in `O`.
- `range`: pairs `(p, C)` with `p` in `P_P`, `C` in `P_C`, and no asserted range of `C` on `p` in `O`.
- `delete`: asserted axioms of kind `DisjointWith`, `Domain`, `Range`, `Functional`, or `Cardinality` that `build_shapes(O)` translates, and whose named classes or property meet `P_C` or `P_P`.

**Targeted candidates.** The uniform candidates that co-occur in at least one stored graph, and that are not already a uniform change of the same ontology:

- `disjoint`: a pair `{a, b}` such that, in at least one stored graph, at least one individual carries both `rdf:type x` and `rdf:type y`, where `x` is `a` or an asserted subclass of `a`, and `y` is `b` or an asserted subclass of `b`. Asserted subclasses are those of the S1 signature: the transitive closure of `SubClassOf` axioms between two named classes, read in `O`. The reason is that SHACL runs with `inference: none`. A disjointness breaks an individual only when that individual carries both types explicitly. Two classes that type different individuals of one graph cannot produce a violation, so the earlier rule (the two classes type individuals of the same graph) is dropped;
- `functional`: the property is the predicate of at least one triple of a stored graph. This is the definition of `P_P`, so for this type the targeted list is the uniform list minus the properties already drawn. The stratum differs from the uniform one for `disjoint`, and not for `functional`. For `range` see Limits;
- `range`: the property is a predicate and the class is an `rdf:type` object in the same stored graph.

There is no targeted `delete`.

**Draw.** One generator `numpy.random.default_rng(0)` per ontology and per stratum. The types are processed in the order `disjoint`, `functional`, `range`, `delete`. For each type the generator draws one permutation of the candidate list. The list is scanned in that order and the first acceptable candidates are kept, up to 4 per type in the uniform stratum and 2 per type in the targeted stratum. The `delete` control is drawn as described below. A type with fewer candidates than it needs keeps fewer changes.

**Delete control.** The control is stratified by axiom type, because 400 of the 420 Pizza candidates are `DisjointWith`. The `delete` candidates are split into two sublists, each sorted by axiom id: `DisjointWith`, and the other kinds (`Domain`, `Range`, `Functional`, `Cardinality`). Each ontology gets one change from each sublist, drawn uniformly in its sublist, with the same generator and in the same sweep order: after the `range` step, the generator draws one permutation of the `DisjointWith` sublist and then one permutation of the other sublist. Each is scanned, and the first accepted candidate is kept. If a sublist is empty, or if none of its candidates is accepted, the control has one change for that ontology, and this is noted in the dated edit that records the final counts.

**Acceptance.** `O'` is built and HermiT is run on it alone, with the validation timeout. A candidate is accepted when that run finishes consistent and `O'` has no unsatisfiable class that `O` does not have. Any other candidate is rejected and logged with its reason. This filter reads the ontologies only. It never reads a graph or a graph's result. If fewer candidates than needed are accepted, the type keeps fewer changes. It is not filled from another type or from another stratum.

The uniform draw is not stratified to make the change hit a graph. Many uniform changes may therefore invalidate no unit. That is a result and it is reported (see Metrics). The targeted stratum exists so that the treatments are also seen on changes that touch stored graphs.

The `delete` changes are a control. Removing an axiom removes constraints, so no unit that was consistent against `O` should be invalidated. If one is, the validation or the construction of `O'` has a bug, and it is fixed before any other number is read. A control that invalidates such a unit is not reported as a finding. The units already inconsistent against `O` are the exception described under Definitions.

## Lock before any run

The lock has two steps. Both are run before any draw and before any validation of a stored graph against an `O'`.

### Step 1: round trip

The script that builds `O'` is run once with no change. The ontology it writes, `O_rt`, is used to validate the stored graphs of the 60 units, with the same code, the same shapes construction, and the same `validation_timeout_s` as S0. The result is compared with the validation stored in `results/kgen_main` for each unit:

- `consistent` (the inconsistent flag);
- the sorted tuple of unsatisfiable classes;
- the set of SHACL messages.

The baseline unsatisfiable classes of `O_rt` are compared with the stored baseline of the ontology. This is added because `U` is defined by a difference with that baseline.

The comparison is exact. If one unit differs on one of these values, or the baseline differs, the run does not start, and the differing units are written to `lock.json`. A unit whose stored `consistent` is null (an expired validation) is compared on its SHACL messages only. A unit whose stored graph did not parse has nothing to compare. The lock is run again after any change to the construction script, and its result is stored with the run.

### Step 2: candidate count

Before any draw, a script prints, for each ontology, stratum, and type, the number of candidates. It writes the counts to `candidates.json`. It reads the stored graphs and the ontologies, and it reads no validation result. It does not run HermiT or SHACL. The counts are those of the candidate lists, before the acceptance filter.

If a list has fewer candidates than the type needs (4 or 2), the type keeps fewer changes. This rule is already written under Draw. The number of changes actually kept per ontology, stratum, and type is known after the draw and its acceptance filter. It is written in this document by a dated edit before the first S0. The count and the draw are not repeated with another seed or another rule after they have been seen.

## Treatments

Each treatment runs once per change.

**S0: full revalidation.** All 30 graphs of the ontology are validated against `O'`: HermiT on `O'` plus the graph, and SHACL with `build_shapes(O')`, the same validator and the same `inference: none` as Phase 2. S0 fixes the ground truth. It also records the validation seconds of every unit and the baseline seconds of `O'`.

**S1: targeted detection.** S1 does not call a model. It flags a unit when the signature of the graph meets the signature of the change.

- The signature of a graph is the set of named classes used as an `rdf:type` object and the set of properties used as a predicate, excluding `rdf:type`.
- The signature of a change is the named classes and properties of the changed axiom, plus every asserted subclass of those classes. Asserted subclasses are the transitive closure of `SubClassOf` axioms between two named classes, read in the ontology that contains the axiom (`O'` for an addition, `O` for a deletion). Sub-properties are not added.

Only flagged units would be revalidated. S1 is scored against S0. Its seconds are computed, not re-run (see Metrics).

**S2: regeneration.** Every unit that S0 marks as invalidated is regenerated with A1 under `O'`: the A1 prompt is built from `O'`, with the same model, prompt version, temperature, token cap, and individual count. The new graph is validated against `O'` as in S0. Each S2 record stores `prompt_changed`: true when the A1 prompt built from `O'` differs from the A1 prompt built from `O` for that class, and false otherwise. The prompt hash is stored with it.

**S2c: re-draw control.** The same units as S2, the same number of calls, regenerated with A1 under the old ontology `O`, the prompt that produced the stored graph. The new graph is validated against `O'`. S2c is the draw an unchanged prompt gives. It separates the effect of the changed prompt from the effect of drawing again.

**S3: repair.** Every unit that S0 marks as invalidated is repaired with the A2 loop. Round 0 is the stored old graph, not a cache read. Its feedback is built from its validation against `O'`, in the format of `docs/prompt_versions.md` (parse error, OWL line, SHACL messages, undefined terms from `O'`, previous output). Rounds 1 to 3 are repair calls. The repair prompt is the A1 prompt built from `O'` plus that feedback. The loop stops when a round is clean under the rule of `docs/metrics.md` against `O'`, or after 3 repair calls. The feedback reports every violation of the old graph against `O'`, including those it already had against `O`. The loop does not target only the induced ones.

S2 and S3 act on the units S0 marks as invalidated, not on the units S1 flags. S1 is evaluated as a detector. It is not chained into S2 or S3.

**Replicate indexes.** Every Phase 3 generation call has its own replicate index, so that no call replays an earlier one from the cache and the token counts are real. For the change with position `k` in `changes.json` (counted from 0, over the 40 changes of both strata): S2 uses `1 + 3k`, S2c uses `2 + 3k`, S3 uses `3 + 3k` for all of its repair calls. The largest index is 120. `LLMRequest.replicate_index` accepts any non-negative integer and `cache_key` includes it, so these values are valid and no two calls of the experiment share a cache entry (read in `ollab.core.llm`). The starting state is replicate 0. The index is stored on the request and in the cache key. It is not written into the prompt.

## Definitions

For a graph `G` and an ontology `X`, three sets are read from the validation of `G` against `X`:

- `M(G, X)`: the distinct SHACL message strings (`message`), the granularity at which the repair loop already reports violations;
- `I(G, X)`: true when HermiT finishes and reports the ontology plus `G` as inconsistent, false when it finishes consistent, null otherwise;
- `U(G, X)`: the unsatisfiable classes of the run minus the unsatisfiable classes of `X` alone, as `new_unsatisfiable_classes` in `docs/metrics.md`. It is the empty set when `I(G, X)` is true. An inconsistent run has no class list, and this is a convention of this protocol, not a claim that no class is unsatisfiable. It is null only when HermiT does not finish.

`M(G, O)`, `I(G, O)`, and `U(G, O)` are read from the stored A1 record. The values against `O'` come from S0.

**Induced violations of a unit.** For the stored graph `G0` of a unit:

- the SHACL part is the set `M(G0, O') \ M(G0, O)`;
- the inconsistency part is 1 when `I(G0, O')` is true and `I(G0, O)` is false, and 0 otherwise;
- the unsatisfiability part is the set `U(G0, O') \ U(G0, O)`.

The **induced set** of a unit is the union of those three parts. A **violation induced by the change** is one element of it. An inconsistency counts as one element.

**Invalidated.** A unit is invalidated when its induced set is not empty. It is not invalidated when the induced set is empty and HermiT finished for the unit against `O` and against `O'`. Its status is null only when HermiT did not finish for it, against `O` or against `O'`. It is left out of the metrics that need the status, and the reason is stored (`consistency.error`, for example `validation_timeout`). A unit with a non-empty SHACL part is invalidated even if HermiT did not finish.

**Already inconsistent against `O`.** A unit with `I(G0, O)` true has `U(G0, O)` empty by the convention above. If it is consistent against `O'`, every class of `U(G0, O')` is then read as induced, which can happen after a deletion. These units are counted apart (`n_inconsistent_O`), per change and per type, and they stay in the invalidated share. They are listed by name in the output so that a reader can see which changes they come from. A unit inconsistent against both `O` and `O'` has an empty induced inconsistency part and an empty unsatisfiability part.

**Eliminated.** After a treatment, a unit has a new graph `G1` (S2, S2c) or a repaired graph `G1` (S3), validated against `O'`. An induced violation is **eliminated** when `G1` parsed, has at least one individual, the validation finished, and the element is absent: the message is not in `M(G1, O')`, the inconsistency is not present, and the class is not in `U(G1, O')`. A graph that does not parse, or has no individual, eliminates nothing. Dropping everything is not a repair. These units stay in the denominator as not eliminated, and are counted as `n_unparsed` and `n_empty`.

**Introduced violations.** The introduced set of `G1` is `M(G1, O') \ M(G0, O')`, plus an inconsistency of `G1` that `G0` did not have against `O'`, plus `U(G1, O') \ U(G0, O')`. It is measured against the old graph against `O'`, so the violations that `G0` already had against both ontologies are not introduced. The three parts are stored.

A unit is **cleanly repaired** by a treatment when all of its induced violations are eliminated and its introduced set is empty.

Messages that name a focus term (count constraints) are matched as strings. A regenerated graph that names another term can show a message as new when the constraint is the same. This bias is not removed. It is the same for S2, S2c, and S3, and S2c is the control for it.

## Metrics

The unit of analysis for the confidence intervals is the **change**, not the unit. The 30 graphs of one change share one `O'`, so they are not independent draws of the change.

Per change, the values below are computed first. Then they are summarised by stratum and by change type (`disjoint`, `functional`, `range`, `delete`). The uniform stratum has 8 changes per type for the first three and 4 for the control. The targeted stratum has 4 per type. The two strata are reported in separate tables. A row never mixes them, and no estimate is pooled across strata. The stratum and type is the primary aggregate. One additional row per stratum, `added-axiom`, pools the types `disjoint`, `functional`, and `range` of that stratum: 24 changes in the uniform stratum, 12 in the targeted one. The per-ontology means are descriptive.

Every interval is a percentile bootstrap of the mean over changes, from `ollab.core.stats.bootstrap_ci`: 9999 resamples, confidence 0.95, bootstrap RNG seed 0, linear quantile interpolation. The interval is stored with the estimate, the number of changes, the resample count, and the seed. With 4 or 8 changes per row the intervals are wide. No significance test is run. Paired comparisons use the within-change difference and the bootstrap of its mean. A change enters a paired metric only when both values are non-null. The number dropped is stored.

**Null values and exclusions** follow `docs/metrics.md`. A change value is null when its denominator is 0. A null is not a zero. The aggregate is the unweighted mean of the non-null change values, and the number of changes left out is reported. A change with no invalidated unit is kept in the invalidation share, with value 0, and is null in every metric that needs invalidated units. If every change of a type is null, the estimate and the interval are null.

1. **Invalidated share.** Invalidated units divided by units with a non-null status, for the change. Reported per stratum and type, with the number of changes that invalidate nothing and `n_inconsistent_O`. The raw count of induced violations per change is reported beside it, without an interval.

2. **S1 against S0.** For a change, let `F` be the flagged units and `V` the invalidated units. *Recall* is `|F ∩ V| / |V|`, null when `V` is empty. *Precision* is `|F ∩ V| / |F|`, null when `F` is empty. The precision is that of the flag. A flagged unit is then validated for real, so S1 reports no unit as invalidated that S0 does not. Units with a null status are out of both sets.
   *Validation seconds saved* for a change is the sum of the S0 `validate_elapsed_s` of the unflagged units, minus the measured seconds to compute the signatures. It is computed from the S0 measurements. S1 is not run a second time. The baseline run on `O'` is paid by S0 and by S1, so it is not in the difference. Seconds are totals per change and are summarised across changes with the same interval.

3. **Elimination.** For S2, S2c, and S3, over the invalidated units of a change:
   - *clean-repair share*: cleanly repaired units divided by invalidated units. This is the primary metric of the "eliminated without introducing" question;
   - *elimination share*: eliminated induced violations divided by induced violations, counted per element;
   - *introduced per unit*: the mean size of the introduced set.

   A unit whose validation against `O'` after the treatment does not finish is left out of all three, with its reason, and counted in `n_excluded`.
   The paired differences S2 − S2c and S3 − S2 are reported for each metric. S2 − S2c is also reported for the units with `prompt_changed` true alone, and for the units with `prompt_changed` false alone, as a descriptive split. A unit with `prompt_changed` false has the same prompt in S2 and S2c, and the two differ only by the replicate index.

4. **Cost.** LLM calls per change, and uncached `prompt_eval_count` and `eval_count`, summed per change and per treatment. For S3 the sum includes every repair round. The old graph in round 0 costs nothing. A missing token count leaves the change out of that sum, and the exclusion is counted, as in `docs/metrics.md`. Tokens per eliminated violation is reported as a ratio of totals and is null when nothing is eliminated.

5. **Coverage variation.** For each invalidated unit with a parsed `G0` and `G1`, `coverage_count` of `G1` minus `coverage_count` of `G0`, both computed against the signature of the target class under `O'`, as defined in `docs/metrics.md`. The change value is the mean of those differences. It is reported for S2, S2c, and S3, with `coverage_rate` beside it. A parse failure on either side makes the unit value null.

**Full regeneration.** Regenerating every class after a change costs `N` calls per change, `N = 30` per ontology, for the same prompt and model. That figure is computed, with the mean uncached tokens per A1 call of the starting state. It is not measured, and no run backs it.

Wall-clock seconds are stored with the machine conditions (`concurrent_activity`). They are not benchmarks. Seconds of S0 and S1 are comparable only inside one run, as in `docs/metrics.md`.

## Execution

The run is resumable per ontology and per change. Each change writes one output file, `results/kgen_evolution/<ontology>/<change_id>.json`, holding S0, S1, S2, S2c, and S3 for that change, with the hash of `changes.json`, the hash of the config, and the lock result. The file is written to a temporary name and renamed when the change is complete, so a file that exists is a complete change.

A second execution reads the existing files and skips every change that has one, if the two hashes match. It runs the others. A change interrupted in the middle has no file and is run again from its start. Each change writes its own archive, `results/kgen_evolution/<ontology>/<change_id>/raw_completions.jsonl`. The file is opened in append mode and is never emptied. `CompletionArchive` of Phase 2 empties its file when it starts, so it is not used as it is for Phase 3.

A call that already reached the LLM cache is replayed when the change is run again, and is marked `resumed`. The token counts of a replayed call are read from the cache entry, which keeps the cost stored when the call was generated. The cache entry does not keep the seconds of the generation. The LLM seconds of a replayed call are read from the first line of that call in the archive of the change, which a restart does not remove. If the interruption came after the cache write and before the archive line, the seconds are null. That call is left out of the seconds metric and counted, and its tokens are kept. The cost metrics therefore do not count a replay as free.

The summary is recomputed from the per-change files and the archive, with no model call, as `ollab kgen recompute` does for Phase 2.

The cost of the full run is estimated at 5 to 12 hours on this machine. This is an estimate made before any run. It is not a measurement, it is not a result, and it is replaced by the measured cost of the first completed change.

## Validation timeout

Every Phase 3 config defines `validation_timeout_s: 600`. This applies to the baseline run on each `O'`, to S0, to S2, to S2c, and to every S3 round, and it is the same for every unit. Two earlier runs stalled in the class-reading step without that limit (`results/kgen_main_stalled`, `results/kgen_llama_stalled`). A Phase 3 config without the field is rejected.

An expired unit is the "HermiT does not finish" case of `docs/metrics.md`: `consistent` null and `error` equal to `validation_timeout`. It is excluded from the metrics that need that value, with its reason, and counted. It is not coded as invalidated, as eliminated, or as clean.

## Limits

**Temperature 0 is not a replay.** The noise study (`results/kgen_noise`) found that without the cache a generation at temperature 0 is not deterministic on this machine: 32 of 40 groups differ between replicates, with aggregate metrics that stay close. An unchanged prompt therefore gives a new draw, not the same graph. Only the cache replays a completion exactly. For that reason S2 is compared with S2c, and each Phase 3 call has its own replicate index.

**Full regeneration is not run.** Its cost is calculated, not measured.

**Scope.** One model (`qwen2.5:7b`), two ontologies (Pizza and Wine), one axiom per change, three added-axiom types and one deletion type, 40 changes in two strata, one draw of the changes. There is no change of names, no change of the class set, no sequence of changes. The results do not generalise outside that frame: not to another model, another ontology, or a larger change. A change of the uniform stratum may touch no stored graph. A policy that looks cheap on such changes is not shown to be cheap on changes that matter. The targeted stratum is drawn among changes that co-occur in a stored graph. It is not a sample of the changes an ontology engineer would make.

Per-change values come from one generation per unit and treatment. The effect of the draw is part of what is measured, which is why S2c exists. The starting state is itself one draw. The validator is the Phase 2 validator: SHACL with `inference: none` sees only explicit types, and the shapes cover a fixed subset of axioms (`docs/shacl_mapping.md`). A violation the shapes cannot express is not seen by any treatment.

For `range`, the targeted rule overlaps the uniform list: a property that is used is enough to produce violations, since the range shape asks every object of the property to carry the explicit type. The targeted stratum brings little that is new for this type.

For `disjoint`, the targeted list of Pizza has 83 candidates, and 80 of them are a class and its superclass carried by the same individual. The acceptance filter will reject them, because the subclass becomes unsatisfiable. Only 3 candidates are not nested, for 2 changes, and the uniform draw may take one of them. The type may then keep fewer than 2 changes. The uniform `disjoint` is expected to invalidate a unit rarely: a pair is drawn uniformly among many, and an individual breaks a disjointness only when it carries both types explicitly.

## Decisions

Decisions of 18 December 2026. Each point says what was open in the first text, and what is decided. All of them precede any code and any run.

1. **Invalidated status.** Open: `U(G, X)` was null for an inconsistent run, which made the status of a unit that was already inconsistent null. Decided: `U` is the empty set when `I` is true, and the status is null only when HermiT does not finish for `O` or `O'`. Units already inconsistent against `O` are counted apart.
2. **Strata.** Open: a uniform draw would give many changes that touch no stored graph. Decided: a second `targeted` stratum of 12 changes, reported separately from the 28 `uniform` changes and never pooled with them. For `functional` the targeted rule gives the same candidates as the uniform one.
3. **Writing `O'` and the lock.** Open: whether an ontology written by the construction script gives the same HermiT and SHACL results as the original file. Decided: a lock before any run (section `Lock before any run`). The run does not start if one of the 60 stored validations is not reproduced exactly.
4. **Cardinality type.** Open: `owl:FunctionalProperty` or a class restriction with `max 1`. Decided: `owl:FunctionalProperty`.
5. **Violation identity.** Open: the shape id of a property shape is a blank node and is not stable between `O` and `O'`. Decided: the exact message string. `shapes.py` is not changed. The bias for count-constraint messages stays, as stated under Definitions.
6. **S3 entry point.** Open: `run_a2` requires a cached A1 completion. Decided: S3 is a new function that starts from a given graph. `run_a2` is not changed. The repair prompt is the A1 prompt built from `O'` plus the feedback.
7. **S1 signature.** Open: whether to add sub-properties. Decided: not added. Subclasses follow named `SubClassOf` axioms only. The recall of S1 measures what this leaves out.
8. **Values against `O`.** Open: read from the stored records, or recomputed. Decided: read from `results/kgen_main`, and checked by the lock.
9. **S1 seconds.** Open: computed or timed in a second run. Decided: computed from the S0 per-unit seconds.
10. **Elimination edge cases.** Open: how a parse failure, an empty graph, and a timeout after a treatment are counted. Decided as written under Definitions and Metrics: a parse failure or an empty graph is not eliminated and stays in the denominator, and a post-treatment timeout is an exclusion.
11. **Aggregate row.** Open: whether to report the pooled `added-axiom` row. Decided: it is reported, once per stratum, and never across strata.
12. **Replicate indexes.** Open: whether `ollab.core.llm` accepts `1 + 3k`, `2 + 3k`, `3 + 3k` and keys the cache on them. Decided: it does. `replicate_index` is a non-negative integer without an upper bound and is part of `cache_key`. The values are computed with `k` over the 40 changes.
13. **Config.** Open: extend `KgenConfig` or not. Decided: a class `EvolutionConfig` in a new module. `KgenConfig` is not changed. It carries `validation_timeout_s: 600`, `prompt_version: v3`, `temperature: 0`, `max_tokens: 1500`, `num_ctx: 16384`, `n_individuals: 5`, the model, and `concurrent_activity`.
14. **Execution.** Open: how an interrupted run is resumed, and what it costs. Decided: section `Execution`.

15. **Targeted `disjoint` rule (19 December 2026).** Open: whether two classes that type different individuals of one graph are a useful candidate. Decided: no, because SHACL with `inference: none` needs one individual that carries both types, directly or through an asserted subclass. The rule is rewritten.
16. **Targeted `range` (19 December 2026).** Open: whether the targeted rule gives a different list. Decided: it largely overlaps the uniform list, and this is stated in Limits. The rule is kept.
17. **Cost of a resumed call (19 December 2026).** Open: where the cost of a replayed call is read. Decided: tokens from the cache entry, seconds from the first archived line of the change, one append-only archive per change.
18. **Candidate count (19 December 2026).** Open: how many candidates each list has. Decided: a count step before any draw, written to `candidates.json`, and the kept counts are written in a dated edit before the first S0.

19. **Functional lists (19 December 2026).** Open: how many candidates the `functional` lists have. Decided: 2 for Pizza and 4 for Wine, the same list for both strata. The uniform stratum takes them all and the targeted `functional` is empty by construction. The expected number of changes is 34, 26 uniform and 8 targeted, subject to the acceptance filter. The final number is that of `changes.json`.
20. **Stratified control (19 December 2026).** Open: whether a uniform draw of the `delete` control would test anything, since 400 of the 420 Pizza candidates are `DisjointWith`. Decided: one `DisjointWith` change and one change of another type per ontology, drawn uniformly in their sublist, with the same generator and the same sweep order. If a sublist is empty or has no accepted candidate, the control has one change for that ontology, and this is noted.
21. **Disjoint lists (19 December 2026).** Open: whether the nested pairs should be removed from the targeted `disjoint` list. Decided: not removed. The rule is unchanged, the acceptance filter rejects them, and the limit is stated under Limits.
22. **Counts (19 December 2026).** Open: which numbers of changes the document fixes. Decided: the table under `Changes` gives the expected numbers, and `changes.json` gives the final ones. The replicate indexes of Decision 12 are computed with the positions in `changes.json`.

No point is left open. A point found open during the code is written in a dated edit of this file before the run that depends on it.
