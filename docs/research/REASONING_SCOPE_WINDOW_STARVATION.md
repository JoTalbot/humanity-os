# Research: reasoning traversal candidate-window starvation

## Question

Can exact scope and temporal filtering after the per-node relation cap hide
older graph neighbors that do match the requested reasoning filters?

## Source audit

On the inspected `main` source:

- `ReasoningEngine.run()` requests at most 100 relations for each visited
  claim through `ClaimGraphStore.list_relations()`.
- `list_relations()` orders the combined incoming/outgoing relation set by
  `created_at DESC, id DESC` and applies `LIMIT 100`.
- Only after this bounded query does `ReasoningEngine.run()` fetch candidate
  claims and apply exact `scope` / `temporal_scope` matching.
- The engine documents the 100-edge neighborhood bound and records a
  limitation when 100 relations are returned. It does not report how many
  candidates were rejected by the request's scope/time filters.

This creates a possible filter-after-limit starvation mode. If the newest
100 visible edges point to claims outside the requested scope/time, an older
matching edge is never examined. The existing limitation says additional
edges may be omitted, but does not distinguish omitted matching candidates
from out-of-scope candidates.

This is a source-level architectural observation, not evidence that a real
workspace currently has this graph shape or that users have received
incomplete answers.

## Probe

Run:

```sh
python benchmarks/probe_reasoning_scope_window.py
```

Optional controls:

```sh
python benchmarks/probe_reasoning_scope_window.py --repeats 30 --max-nodes 30
```

The standard-library probe creates deterministic in-memory SQLite graphs
with newest-first distractor edges followed by older matching edges. It
compares the current query shape (limit first, then exact scope/time filter)
against a diagnostic candidate query that applies both exact filters before
the same 100-row limit. It also reports larger post-filter windows (120/160),
rows examined, selected neighbors, recall against the bounded node budget,
and p50/p95 query time.

The fixture includes scope-only, temporal-only, combined scope+time skew, and
balanced distributions. The combined-skew assertion expects the current
100-edge window to select zero matching neighbors while filter-before-limit
recovers the selectable matching neighbors, subject to the same max-node cap.

## Interpretation

The critical variable is not merely graph degree. It is the position of
eligible neighbors inside the recency-ordered 100-edge window. A larger
post-filter window can recover matches, but increases work and remains
bounded: no fixed over-fetch factor guarantees recall under arbitrary skew.
A filter-before-limit query is a useful comparison, not a drop-in patch. Any
implementation must preserve both-endpoint workspace/authorship visibility,
directed versus symmetric edge semantics, deterministic ordering, and
bounded SQL work.

Potential follow-up designs:

1. Apply exact scope/time predicates to joined endpoint claims before
   limiting, while retaining the existing ACL predicates and relation order.
2. Use bounded keyset continuation over the relation order until the node
   budget is full or a strict examined-edge budget is reached.
3. Expose an explicit completeness indicator distinguishing node-budget,
   relation-window, and post-filter rejection truncation.

Do not silently increase the 100-edge cap or claim complete graph coverage.
The correct policy requires workload data and security-preserving query tests.

## Limitations

- Synthetic fixture; no repository checkout, production database, or
  `ReasoningEngine.run()` invocation.
- The probe isolates candidate-window ordering, not claim fetches, evidence
  assembly, lineage analysis, contradiction comparison, or persisted runs.
- Query timings are local diagnostics and are not production latency or
  throughput estimates.
- It does not model concurrent writes, WAL contention, private-resource ACL
  predicates, malformed records, or cross-workspace data.
- The filter-before-limit SQL is a conceptual comparator. Production
  adoption needs a dedicated query plan/index review and regression tests for
  all authorization and graph traversal invariants.

## Scope

Research-only. No production runtime, tests, schema, dependencies, API,
auth/ACL policy, CI workflow, or existing agent branch changed. No production
migration or merge recommendation is made from this synthetic result.


## Measurement semantics audit

A follow-up review of the probe's reporting contract identifies two labels that
must not be over-interpreted:

- `rows_examined` currently reports the number of rows returned to Python by
  SQLite, not the number of index/table entries visited internally by the
  SQLite query planner. It is therefore a result-row count, not a database
  work counter. The probe does not expose SQLite VM-step counts or actual rows
  scanned.
- The current p95 helper selects the lower order statistic at
  `floor((n - 1) * 0.95)`. With the default nine repetitions this selects
  index 7 (the eighth sorted sample), not a nearest-rank p95 (which would be
  the maximum sample for nine observations). Treat the reported p95 as a
  lower-order diagnostic, not a statistically robust tail-latency estimate.

These reporting limitations do not change the deterministic starvation
assertions or selected-neighbor counts. They do limit interpretation of query
work and tail latency. Any later performance comparison should rename the
first metric to `rows_returned`, use a documented percentile convention, and
collect SQLite VM-step/query-plan evidence before making query-cost claims.
