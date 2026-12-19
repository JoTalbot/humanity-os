# Reasoning Engine scalability research

**Status:** exploratory research and algorithm prototype; no production behavior changed.  
**Baseline inspected:** `main` at `92254d9c533a93eb8558356cd17e5d42752f3eee`.  
**Owner:** agent 5.

## Executive summary

The bounded Reasoning Engine is deliberately capped at depth 5 and 50 selected claims. Its main scalability exposure is not unbounded graph traversal: it is repeated SQLite access during bounded breadth-first traversal, plus pairwise structured-claim matching. A semantics-preserving keyed matching prototype materially reduces the latter's synthetic CPU cost, but at the current 50-claim API ceiling the absolute saving is below one millisecond on the benchmark host. This is a low-risk optimization candidate, not a release blocker.

## Architecture observations

1. `ReasoningEngine.run` performs breadth-first traversal and fetches each visited claim's adjacent relations with `ClaimGraphStore.list_relations(claim_id=..., limit=100)`. The current worst-case fetch envelope is up to 100 relation rows per expanded node, with at most 50 selected claims. Each relation lookup opens its own SQLite connection; candidate claims are fetched individually as well.
2. A neighborhood returning exactly 100 edges sets a limitation flag. The API therefore bounds work, but high-degree nodes can have omitted edges. The result already discloses this limitation rather than presenting the neighborhood as complete.
3. Potential contradictions and temporal differences are detected by comparing every selected claim pair. This is quadratic in selected claim count: at the current maximum of 50, there are at most 1,225 candidate pairs.
4. Declared dependency paths scan selected relations for each adjacent path pair. This is another avoidable repeated scan, though bounded by the selected graph size.
5. Evidence and lineage analysis is separately bounded (including a 500-source lineage cap); a full benchmark must include those costs before drawing end-to-end throughput conclusions.

## Prototype and microbenchmark

`benchmarks/benchmark_reasoning_matching.py` compares the current pairwise structured-field matching semantics with a keyed prototype. It groups claims by normalized subject/predicate/object, exact scope, and modality, then compares only claims sharing a key. It preserves:
- case-folding and whitespace normalization of proposition terms;
- exact scope and modality matching;
- the existing temporal-difference precedence when both time labels are non-empty and differ;
- opposite-polarity contradiction matching otherwise;
- original input ordering in emitted pair identifiers.

The benchmark verifies output equivalence before timing. On the execution host, using 9 repetitions and a deterministic synthetic corpus:

| Claims | Pairwise reference | Keyed prototype | Speedup |
|---:|---:|---:|---:|
| 50 | 0.731 ms | 0.057 ms | 12.84× |
| 100 | 1.917 ms | 0.117 ms | 16.44× |
| 250 | 12.993 ms | 0.443 ms | 29.32× |
| 500 | 50.374 ms | 0.681 ms | 73.98× |
| 1,000 | 194.913 ms | 1.271 ms | 153.38× |
| 2,500 | 1,265.069 ms | 3.709 ms | 341.12× |

These are algorithm microbenchmarks, not API or database throughput measurements. The 100–2,500 claim rows are exploratory stress sizes beyond the current API maximum. Real-world distributions with a single very large identical-proposition bucket can still require quadratic pair output; the index cannot remove the cost of emitting genuinely matching pairs.

## Recommendations

### P1 — instrument before changing persistence

Add optional benchmark instrumentation around relation-list calls, claim fetches, knowledge fetches, evidence-assessment fetches, lineage analysis, and serialization. Capture query counts and wall time separately. Keep instrumentation out of persisted audit records and default user-facing payloads.

### P2 — batch bounded graph reads

Prototype a workspace- and principal-filtered batch query that fetches adjacency for the frontier in one SQLite round trip, and batch-loads candidate claim payloads. Preserve all current visibility predicates, directed/symmetric edge semantics, deterministic ordering, 100-edge-per-node cap, and explicit truncation limitations. Do not weaken authorization to improve throughput.

### P3 — adopt indexed proposition matching only with equivalence tests

The keyed matcher is a straightforward candidate for production if tests cover empty/whitespace terms, Unicode case-folding, null/empty temporal labels, exact scope/modality, duplicate claims, and stable pair ordering. At 50 nodes, this is a micro-optimization; batch SQLite reads are more likely to dominate end-to-end latency.

### P4 — benchmark realistic end-to-end graph shapes

Before changing defaults, measure sparse chains, wide stars (>100 edges at the root), dense subgraphs, many claims sharing one knowledge record, one-claim-per-record, high evidence fan-out, and lineage-heavy workspaces. Report p50/p95, query counts, selected/omitted nodes and edges, and serialized response bytes. Keep all load generation local and synthetic.

## Risks and non-goals

- No semantic inference or truth scoring is introduced.
- No source retrieval, provider calls, or external network traffic is part of this research.
- Do not raise API depth/node/edge/source limits based on microbenchmark results alone.
- Do not claim complete graph coverage when a per-node edge cap is reached.
- The prototype is not wired into production; it is a measurement and design artifact only.

## Reproduction

```bash
python benchmarks/benchmark_reasoning_matching.py
python benchmarks/benchmark_reasoning_matching.py --sizes 10 25 50 --repeats 15
```
