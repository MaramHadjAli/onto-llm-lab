# Phase 3, record of the draw (19 December 2026)

This file records the outcome of `ollab evolution changes --config configs/evolution.yaml` (seed 0). It adds no rule. `docs/evolution.md` is unchanged (sha256 6aa6b796f9658e71b103c02a69e8cbcf3132a63896466819b1522a7f3546dba2), and this is the hash recorded in `lock.json`, `candidates.json` and `changes.json`. Where the protocol was silent, section 2 states how the code reads it. No treatment (S0 to S3) had been run when this was written.

## 1. Result

27 changes were kept (21 uniform, 6 targeted); the protocol expected 34 (26 uniform, 8 targeted), subject to the acceptance filter. The final number is 27. It is not changed after a run has been seen.

| Ontology | Stratum | Type | Kept / needed | Candidates | Rejected (reason) |
|---|---|---|---|---|---|
| Pizza | uniform | disjoint | 4 / 4 | 560 | 0 |
| Pizza | uniform | functional | 1 / 4 | 2 | 1 (new unsatisfiable class) |
| Pizza | uniform | range | 4 / 4 | 205 | 22 (new unsatisfiable class) |
| Pizza | uniform | delete, DisjointWith | 1 / 1 | 400 | 0 |
| Pizza | uniform | delete, other | 1 / 1 | 20 | 0 |
| Pizza | targeted | disjoint | 0 / 2 | 83 | 83 (new unsatisfiable class; 80 nested pairs, 3 not nested) |
| Pizza | targeted | functional | 0 / 2 | 1 (2 before exclusion) | 1 (new unsatisfiable class) |
| Pizza | targeted | range | 2 / 2 | 67 (68 before exclusion) | 13 (new unsatisfiable class) |
| Wine | uniform | disjoint | 4 / 4 | 741 | 0 |
| Wine | uniform | functional | 0 / 4 | 4 | 4 (1 reasoner error, 3 inconsistent ontology) |
| Wine | uniform | range | 4 / 4 | 387 | 2 (inconsistent ontology) |
| Wine | uniform | delete, DisjointWith | 1 / 1 | 1 | 0 |
| Wine | uniform | delete, other | 1 / 1 | 36 | 0 |
| Wine | targeted | disjoint | 2 / 2 | 38 | 9 (inconsistent ontology) |
| Wine | targeted | functional | 0 / 2 | 4 | 4 (1 reasoner error, 3 inconsistent ontology) |
| Wine | targeted | range | 2 / 2 | 187 | 0 |

Pizza has two unsatisfiable classes in the original ontology (CheeseyVegetableTopping, IceCream). They are in the baseline of `changes.json` and are not counted as new unsatisfiable classes.

## 2. Readings of the protocol

1. The exclusion of the targeted stratum removes only the uniform changes that were kept. A uniform candidate that the filter rejected stays in the targeted list, is scanned again and is rejected again with the same reason, because the filter looks only at O' and is deterministic. The protocol's remark that the targeted `functional` list is empty by construction holds only if every uniform candidate is kept. It was not the case here, but the result is the same: no targeted `functional` change is kept.
2. The permutation of each list is drawn after the exclusion.
3. A candidate for which HermiT fails (a property that is not simple cannot be in a cardinality restriction; this is the case of `locatedIn` in Wine) is rejected with the reason `reasoner_error`, which is different from `inconsistent_ontology`.

## 3. Consequences for the analysis

- The `functional` type has one change (Pizza, uniform). It has no confidence interval. For Wine it is reported as "no admissible change".
- The targeted stratum has 6 changes (2 Pizza range, 2 Wine disjoint, 2 Wine range). It is described without confidence intervals and without inference. Pizza targeted `disjoint` is empty: every candidate creates a new unsatisfiable class.
- The uniform stratum carries the inference, with the 21 changes, reported by type where a type has at least 4 changes.

## 4. Reproducibility

The draw was run twice. Before the second run, `candidates.json` was regenerated: only the two lines `config_sha256` and `protocol_sha256` differed, all counts were identical. The second `changes.json` differs from the first only by `candidates_sha256`. Hashes in `changes.json`: candidates b3e954580a17d495a5eeaba86a59b10b76f34bfdbec11dbee1bb9121b60381a2, config 23bb8e041c35a2aed6140b614637aa49f880a5768c8a5ad761574b740c3aa79a, protocol 6aa6b796f9658e71b103c02a69e8cbcf3132a63896466819b1522a7f3546dba2, lock dc735edef6a4ca56a12ff7b14ebc644f52dca30cadfb98616d577051006abfba.
