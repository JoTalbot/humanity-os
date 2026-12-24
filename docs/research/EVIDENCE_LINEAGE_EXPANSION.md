# Evidence-lineage expansion envelope

**Status:** research-only, synthetic benchmark. No production defect or user-visible latency claim is established.

## Question

What response-size and in-process allocation envelope can the current bounded
`EvidenceIndependenceEngine` produce when its per-request source limit is
fully used and the declared derivation graph has high fan-in?

## Source audit

- `IndependenceQuery` accepts at most 50 knowledge records and 500 sources.
- `KnowledgeCreate.sources` accepts at most 100 sources per record.
- Each source can declare at most 100 derivation parents.
- The engine memoizes root traversal within each record, then emits
  `lineage_roots` for every source and a `DependentSourceCluster` for each
  shared root with multiple members.
- The response therefore expands graph structure into both per-source root
  lists and cluster member lists. The request's 500-source cap bounds input
  cardinality, but it does not directly bound serialized output to 500 items.

## Probe

`benchmarks/probe_evidence_lineage_expansion.py` calls the current production
engine against in-memory records. It exercises three acyclic shapes:

- **chain:** each source derives from its immediate predecessor;
- **star:** every non-root source derives from one root;
- **dense DAG:** the first half are independent roots and every source in the second half derives from all roots.

The dense DAG intentionally maximizes shared-root fan-out within the per-source parent cap
and the existing 100-source-per-record and 500-source-per-request limits.
The default full-budget case is five records × 100 sources, repeated five
times. The probe reports median elapsed time, peak Python allocations measured
by `tracemalloc`, serialized JSON bytes, edge count, lineage-root references,
cluster count, and cluster-member references.

Run:
```sh
PYTHONPATH=src python benchmarks/probe_evidence_lineage_expansion.py
PYTHONPATH=src python benchmarks/probe_evidence_lineage_expansion.py --shape chain
PYTHONPATH=src python benchmarks/probe_evidence_lineage_expansion.py --shape star
```

## Interpretation

The engine's memoized traversal avoids recomputing each node's root set after
its first visit, but output construction remains proportional to the number of
root references and cluster-member references emitted. In a dense DAG, those
collections can be quadratic in the number of sources **per record**, even
though input source count is capped. The current limits make this a bounded
resource envelope, not an unbounded graph traversal.

A local algorithm-only model of the root/cluster loops (not the production engine) confirmed the structural expansion for five records × 100 sources: chain and star each emit 500 lineage-root references and 500 cluster-member references; the dense-DAG fixture emits 12,500 declared edges, 12,750 lineage-root references, 250 dependent clusters, and 12,750 cluster-member references. These are deterministic shape counts, not latency or memory claims. The repository benchmark itself calls the production engine and should be run in a checkout before quoting engine timings.

The probe is deliberately an in-memory engine benchmark. It excludes SQLite
read/deserialization, HTTP middleware, response compression, concurrent
requests, and real-world lineage distributions. `tracemalloc` measures Python
allocations, not total process RSS or native allocator overhead. Timings are
local synthetic observations, not production forecasts.

## Recommendation

Do not change production limits or response shape from this probe alone.
Before any production optimization, collect representative lineage fixtures
and measure endpoint latency, serialized response size, concurrent-request
memory, and SQLite/model deserialization. If the dense-DAG envelope is
material, consider an explicit output-reference budget or an opt-in summary
mode, but preserve the current semantics and make truncation explicit rather
than silently dropping lineage.

No truth score, inferred independence, source reputation, or automatic
evidence weighting is proposed.
