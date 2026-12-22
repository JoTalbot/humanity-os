# Reasoning Engine performance research — 2026-12-22

## Executive summary

This is a source-level performance and scalability review of the current `ReasoningEngine.run` implementation on `main` (baseline commit `035eba44446f170abf026e7402c6a484a29b0480`). It is an architecture audit and benchmark plan, **not a runtime benchmark report**: no timing, throughput, or memory measurements were collected in this batch.

The current engine is deliberately bounded (`max_depth <= 5`, `max_nodes <= 50`, at most 100 directly linked relations per visited claim, and at most 500 sources for independence analysis). Those limits protect latency and prompt size, but they do not by themselves bound the number of SQLite connection opens tightly enough or make every stage linear.

The most actionable optimization candidate is to reduce repeated SQLite connection setup and per-node claim lookups while preserving the current workspace/principal filters. The clearest CPU hotspot at the configured graph size is the pairwise structured-contradiction scan. The highest correctness/scalability risk is the fixed per-node 100-edge slice: it is reported as a limitation, but a high-degree node's older edges can remain undiscoverable.

## Reviewed execution path

The audit covered `src/humanity_os/reasoning.py`, `src/humanity_os/claim_graph.py`, and `docs/REASONING_ENGINE.md`.

1. Root lookup calls `ClaimGraphStore.get_claim`.
2. Breadth-first traversal calls `list_relations(claim_id=...)` once for each visited node below the depth limit. Each candidate not already selected is fetched with `get_claim`.
3. The engine loads each selected knowledge record and latest evidence assessments, then builds evidence references.
4. It runs bounded source-lineage analysis for the selected knowledge IDs.
5. It compares selected structured claims pairwise for potential contradictions and temporal differences.
6. It derives explicit `depends_on` paths, persists an append-only reasoning snapshot, and returns it.

Graph store methods open their own SQLite connections. Consequently, a single reasoning run performs multiple short-lived connections rather than sharing one read transaction across the graph read phase. This is not automatically a defect: it keeps store APIs isolated and each query bounded. It does mean the run does not have an explicit single-snapshot consistency boundary across all graph reads.

## Complexity and query-shape assessment

Let:
- `V` = selected claims (maximum 50),
- `R` = selected relations (at most 100 fetched for each visited claim, before deduplication),
- `K` = distinct parent knowledge records,
- `P` = returned traversal paths (at most V in the current BFS tree representation),
- `D` = maximum path depth (maximum 5).

| Stage | Current shape | Approximate bound / concern |
|---|---|---|
| Root lookup | One claim lookup | O(1) indexed lookup expected |
| BFS adjacency | One relation-list query per expanded claim | Up to V bounded list calls; each result is capped at 100 |
| Candidate hydration | One claim lookup per newly encountered candidate | Can approach O(R) extra lookups before the V-node cap stops expansion |
| Knowledge/evidence | One knowledge read and one latest-assessment read per distinct knowledge record | O(K) store calls; actual SQL count depends on store implementation |
| Lineage | One bounded analysis over selected knowledge IDs | Capped at 500 sources; can be the dominant stage for evidence-heavy records |
| Structured pair scan | Every selected claim pair | O(V²), at most 1,225 pairs when V=50 |
| Dependency path extraction | For each path edge, scan selected relations for a matching dependency edge | Up to O(P × D × R) in the straightforward implementation |
| Persistence | One append-only insert | O(serialized snapshot size) |

The pairwise scan's absolute upper bound is small under today's 50-node API cap. It should not be optimized before measuring: string normalization and Pydantic model construction may matter more than the raw pair count, and raising the node cap would change that calculus quadratically.

The dependency-path derivation has a more obvious avoidable repeated scan. Build a dictionary keyed by `(source_claim_id, target_claim_id)` for selected `depends_on` edges once, then resolve each adjacent path pair in O(1) expected time. This is a low-risk local optimization candidate, but should be benchmarked against a representative graph before implementation.

## Fixed 100-edge adjacency cap

`list_relations` sorts by `created_at DESC, id DESC` and limits each claim to 100 rows. `ReasoningEngine.run` treats a returned length of exactly 100 as a limit hit. This is safe and explicit, but has two implications:

- A node with more than 100 incident relations may repeatedly expose only its newest slice; older relationships are not reachable through this run.
- Exactly 100 total edges is conservatively reported as a possible truncation even if there is no 101st edge.

Do not silently raise the limit or remove the limitation signal. Preferred follow-up: cursor/keyset pagination over the stable `(created_at, id)` order, bounded by a total relation budget per run. Preserve workspace and principal visibility predicates on every page. Return a distinct truncation indicator only when a subsequent page exists.

## Read-session and snapshot-consistency trade-off

A shared read connection can reduce connection churn and give the traversal a coherent SQLite read snapshot, but it must not become a process-global connection or workspace context. Any prototype should:
- create a connection per run (or per explicit read-session object);
- begin a read transaction before root lookup and keep it through graph/evidence reads;
- pass the session explicitly to store methods, with existing standalone methods retaining their current behavior;
- apply `workspace_id` and `principal_id` to every claim and relation query, including batched hydration;
- close/rollback in `finally` and never share a connection across threads/tasks;
- keep append-only run persistence outside the read transaction, or use a clearly documented transaction boundary that avoids upgrading a long-running read transaction unexpectedly.

A read session is a consistency feature as much as a micro-optimization. It should be validated with a concurrent-writer test: while a reasoning read is in progress, insert a new claim/relation and prove that the run contains a coherent pre-write or post-write view, never a mixed graph. The current behavior should be characterized first rather than assumed inconsistent in every deployment.

## Reproducible benchmark matrix

Before changing production code, add a benchmark harness that creates an isolated temporary SQLite database and records:
- wall time (median and p95 across at least 30 runs after warm-up);
- peak Python allocations (tracemalloc peak);
- SQLite statement count and connection-open count;
- selected claims, fetched relations, evidence references and lineage sources;
- whether the run hit node, depth, per-node relation, or lineage bounds.

Use deterministic seeds and these graph shapes:

| Scenario | Claims | Degree shape | Evidence | Purpose |
|---|---:|---|---:|---|
| small/local | 10 | degree 2–3 | 10 sources | baseline overhead |
| medium/sparse | 50 | degree 3–5 | 50 sources | expected bounded workload |
| medium/hub | 50 | one root degree 100+, remaining degree 2 | 50 sources | adjacency truncation and hydration |
| dense bounded | 50 | degree near 100 | 200 sources | worst-case graph reads and pair scan |
| evidence-heavy | 50 | degree 3–5 | 500 sources | lineage-stage cost |
| high-overlap | 50 | repeated propositions and opposite polarity | 50 sources | contradiction scan |
| concurrency | 50 | readers plus one writer | 50 sources | snapshot behavior and lock waits |

Run each scenario against:
1. current implementation;
2. batched claim hydration only;
3. indexed dependency-path lookup only;
4. explicit per-run read session;
5. paginated adjacency with a total run budget.

Keep SQLite journal mode, synchronous setting, cache size, Python version, filesystem, and warm/cold cache state in the report. Do not compare runs from different environments as if they were a controlled benchmark.

## Recommended experiment order

1. **Instrument first:** count SQL statements, connection opens, and per-stage elapsed time without changing semantics.
2. **Low-risk CPU prototype:** index selected `depends_on` edges once; compare output byte-for-byte at the model-data level.
3. **Batch hydration prototype:** fetch candidate claims in bounded batches, preserving the same visibility predicate and traversal ordering.
4. **Read-session prototype:** explicitly test snapshot semantics and lock duration; do not assume fewer connections always means lower tail latency.
5. **Adjacency pagination:** replace the ambiguous 100-row slice with keyset pagination and a total relation budget; add a hub-graph regression test.
6. **Only then tune limits:** API limits are product/safety boundaries, not benchmark knobs to increase casually.

## Acceptance criteria for any optimization

- Identical selected claim IDs, relation IDs, path order, evidence references, contradiction candidates, temporal differences, dependency paths, and limitation semantics for all existing fixtures.
- No cross-workspace or private-author visibility regression; test both claim and relation reads.
- No automatic truth classification, evidence scoring, contradiction adjudication, external fetch, or provider invocation added.
- Deterministic traversal ordering across repeated runs on an unchanged database.
- A measurable improvement in the targeted metric on at least the medium and hub/evidence-heavy scenarios, with no material p95 regression on the small/local case.
- Full exact-head CI, including dependency audit and packaged smoke gates, before integration.

## Decision

**Do not merge a speculative performance refactor from this audit alone.** The current hard bounds are useful and the 50-node cap keeps the pairwise scan finite. First collect stage-level measurements. The likely next prototype is a per-run read session plus batched candidate hydration, but only if instrumentation shows connection/query overhead is material and the concurrent-writer test proves the intended snapshot semantics.

This report makes no claim that a benchmark was executed or that the current implementation is production-scalable. It is a source-grounded hypothesis and a reproducible measurement plan.
