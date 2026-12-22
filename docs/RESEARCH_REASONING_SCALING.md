# Reasoning Engine scaling research — 2026-12-22

## Scope and evidence

This is a source-level performance investigation of the current `ReasoningEngine.run()` implementation on `main` (baseline commit `4d70c1ec765ded14721144f88851fb47240de8c8`). No runtime measurements are claimed: this connector session did not execute the repository or a representative SQLite workload. The observations below are algorithmic hypotheses to validate, not demonstrated production bottlenecks.

Relevant implementation: `src/humanity_os/reasoning.py`; contract and current bounds: `docs/REASONING_ENGINE.md`.

## Findings

### R1 — repeated relation scan while deriving dependency paths (low, measurable candidate)

For every traversed path, the engine walks each adjacent claim pair and calls `next(... for edge in selected_relations.values())` to find the matching `depends_on` edge. Let:

- V = selected claims (request bound: at most 50),
- E = selected relations (at most 100 per expanded claim, therefore bounded by roughly 5,000),
- P = emitted traversal paths (at most V),
- D = path length (at most max_depth + 1, with max_depth <= 5).

The lookup work is O(P × D × E), even though the desired relation is keyed by an ordered pair of claim IDs. Build a one-pass dictionary keyed by `(source_claim_id, target_claim_id)` for `depends_on` relations, then perform O(1)-average lookups. Preserve deterministic behavior if malformed/legacy data contains multiple matching edges: either retain the first edge in the existing iteration order or explicitly test and document the chosen rule. Do not change path selection or relation visibility.

This is a bounded optimization candidate, not yet justified for implementation: the hard request limits may make its absolute cost small.

### R2 — repeated claim fetches for the same not-yet-selected neighbor (low)

During breadth-first traversal, a neighbor that is not yet in `selected` is loaded with `get_claim()`. Before it is selected by another path, multiple edges can cause repeated reads of the same claim. A request-local cache keyed by claim ID, including cached misses, could reduce duplicate SQLite lookups. It must remain local to a single run and preserve the exact workspace/principal arguments on every first lookup; never use a process-global cache because access context and concurrent writes differ.

### R3 — per-visited-node adjacency reads are intentional but should be counted (informational)

The implementation issues one bounded `list_relations(limit=100)` read for each expanded node. This avoids the previous global-latest-edge omission and is semantically safer, but creates an N+1 query shape bounded by the 50-node request limit. Any future batching must preserve workspace/principal filtering, deterministic ordering, and the per-node edge cap. Instrument query counts before considering a more complex query.

### R4 — edge-cap signal is conservative (correctness/observability follow-up)

The code sets `relation_limit_hit` when `len(edges) == 100`. This correctly errs toward warning when the page is full, but cannot distinguish exactly 100 total relations from more than 100 truncated relations. If the store API later supports a cheap `has_more`/101st-row probe, use it to report actual truncation. Do not remove the warning or increase the cap without a separate product/security decision.

### R5 — structured pair comparisons are quadratic but tightly bounded (not a priority)

Potential contradiction and temporal-difference discovery compares selected claims pairwise: at most 50 claims, hence at most 1,225 unordered pairs per run. This is explicit, deterministic, and currently bounded by the API contract. Avoid premature indexing or changing normalization semantics absent benchmark evidence.

## Reproducible benchmark plan

Before optimizing, add or run a benchmark against the real `ReasoningEngine` and SQLite stores. Use deterministic synthetic fixtures, no external provider/network, and report environment details.

| Workload | Claims | Relations per visited claim | Depth | Shape | Purpose |
|---|---:|---:|---:|---|---|
| tiny | 10 | 4 | 3 | chain + branches | baseline overhead |
| typical | 30 | 20 | 3 | bounded mixed graph | representative request |
| dense | 50 | 100 | 5 | high-degree directed + symmetric edges | configured upper bound |
| duplicate-neighbor | 50 | 100 | 5 | many edges converge on same unselected IDs | expose repeated get_claim reads |
| lineage-heavy | 50 | 20 | 5 | many distinct knowledge/source records up to 500 sources | include independence analysis cost |

For each case, run at least 30 warm iterations after fixture setup and report median, p95, maximum, and peak Python allocation (e.g. `tracemalloc`). Keep database setup and fixture creation outside the timed region. Record SQLite query counts by operation (`list_relations`, `get_claim`, knowledge reads, assessment reads, independence queries) using a test-only counting wrapper; do not add production logging of user data. Run a correctness comparison against the current implementation: selected claim IDs, relation IDs, paths, dependency paths, evidence, limitations, and persisted snapshot schema must remain identical.

Benchmark both cold and warm SQLite cache conditions if practical. Do not publish absolute latency claims without recording Python/SQLite versions, storage medium, fixture seed, and machine details.

## Recommended next experiment

Prototype R1 and R2 behind a benchmark-only patch, then compare the five workloads above against the unchanged baseline. Keep the optimization only if it produces a repeatable improvement in dense/duplicate-neighbor cases without a material regression in typical cases and with byte-equivalent normalized output. Add focused tests for duplicate matching `depends_on` edges, cached missing neighbors, and workspace/principal isolation before proposing production code.

## Non-goals and epistemic limits

- No inference about truth, evidence quality, or source independence.
- No external network/provider calls and no changes to provider consent.
- No changes to authorization, workspace isolation, loopback-only deployment, fail-closed gates, or relation semantics.
- No claim that the current implementation is too slow; measurement is the next gate.
