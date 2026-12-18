# Experiment outputs

Scripts write CSV and JSON results here. Phase 0 does not run an LLM experiment, so there is no result table yet. Do not add hand-written numbers. The README and the report may quote a figure only after a script has written it in this directory.

`kgen_smoke.json` is pipeline smoke only; model too small; not usable for any claim. Do not cite it in the README or in the report.


`kgen_main/` holds the output of the main grid run (`configs/kgen_main.yaml`): per-ontology unit records, `raw_completions.jsonl` and `summary.json`, written by `ollab kgen run`. A first launch hung inside the consistency check. A validation timeout was added afterwards and the grid was rerun; see `docs/metrics.md`, section Validation timeout.
