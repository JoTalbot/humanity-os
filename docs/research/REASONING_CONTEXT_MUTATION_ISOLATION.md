# Reasoning context bounding: nested input mutation

## Question

Does `_bounded_reasoning_context()` mutate the caller's reasoning-context object while constructing the bounded provider payload, and what is the cost of isolating the nested records?

## Source audit

Audited `src/humanity_os/answering.py` on the `main` base used by this batch (`6f45899139589f13dc188138f2ba256b7682bcff`).

The initial `compact` projection uses `context.get(key)`, so the `claims`, `relations`, and `evidence` lists initially reference the caller's original lists and dictionaries. The function later slices each outer list with `compact[key] = compact[key][:limit]`; therefore the subsequent `pop()` operations act on new outer lists and do **not** remove members from the caller's outer lists.

However, the loop rewrites fields on the shared nested dictionaries:
- claims: `statement` and `evidence_ids`;
- relations: `rationale`;
- evidence: `excerpt` and `assessments`.

Those assignments are visible through the original context object. The `evidence_independence` projection is reconstructed into new dictionaries/lists and is not the same aliasing path.

The current `/v1/answers` route obtains this context through `reasoning_run.model_dump(mode="json")`, making it request-local in the inspected call path. The source audit does not establish a cross-request cache mutation, persisted-data mutation, user-visible regression, or production incident. It does establish a non-obvious in-place side effect in a helper that otherwise appears to build a bounded copy.

## Reproduction and candidate

`benchmarks/probe_reasoning_context_mutation_isolation.py` mirrors the relevant projection and clipping operations with stdlib-only synthetic dictionaries. It compares:
1. the current shallow-projection shape;
2. full `copy.deepcopy()`;
3. a targeted copy of only the claim, relation, and evidence item dictionaries.

The probe asserts that all three produce identical bounded output, that the shallow shape changes all five nested field groups, and that both isolated candidates preserve the input object. It also verifies that outer list membership is unchanged by the current shape.

## Synthetic measurements

Python 3.13.5, 25 in-process repetitions per size; milliseconds, median / p95:

| Items per claims/relations/evidence list | Current-shaped shallow | Targeted item-dict copy | Full deepcopy |
|---:|---:|---:|---:|
| 8 | 0.082 / 0.115 | 0.082 / 0.086 | 0.197 / 0.221 |
| 50 | 41.577 / 44.190 | 41.781 / 42.367 | 42.399 / 43.479 |
| 200 | 61.894 / 64.946 | 60.796 / 62.086 | 63.812 / 65.780 |

The larger-size timings are dominated by repeated JSON serialization in the budget-trimming loop. These are single-process synthetic Python measurements, not application latency or capacity estimates. The targeted-copy timing is effectively indistinguishable from the current-shaped probe at these sizes; full deepcopy adds a modest cost in this fixture.

## Recommendation and gates

If the helper is intended to be non-mutating, copy the item dictionaries for `claims`, `relations`, and `evidence` before rewriting their fields. A full recursive deepcopy is unnecessary for the mutations currently present in the audited function. Add a focused regression that snapshots the input, invokes the helper under a budget that triggers clipping, and asserts:
- the original nested fields and list values are unchanged;
- bounded output remains byte-for-byte/structure-equivalent to the current policy;
- existing truncation and provider prompt bounds remain unchanged.

This is a narrow implementation recommendation, not a production fix. Confirm helper purity as an intended contract before changing runtime behavior.

## Validation boundary

- The checked-in standalone probe was executed with Python 3.13.5; correctness assertions passed and produced the measurements above.
- No repository pytest, Ruff, package build, full application integration, or exact-head GitHub Actions CI was run in this connector-only batch.
- No production code, tests, dependencies, schema, API, auth/ACL, CI workflows, `main`, or foreign branches changed.
- No production defect, user impact, or performance SLO is claimed.
