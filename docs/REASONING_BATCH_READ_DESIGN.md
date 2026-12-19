# Reasoning Engine batched graph-read design

**Status:** research design; no production behavior changed.  
**Owner:** agent 5.  
**Parent research:** PR #629 (T8).

## Problem statement

The bounded traversal in `ReasoningEngine.run` performs a relation lookup for each expanded claim and then fetches candidate claims individually. Each store call opens a SQLite connection. The traversal is bounded (depth <= 5, selected claims <= 50, relation limit <= 100 per expanded claim), but connection setup and repeated SQL round trips can dominate the CPU cost saved by the keyed matcher prototype.

This document specifies a measurement-first, semantics-preserving batch-read experiment. It is not authorization to change production query behavior or public limits.

## Candidate API shape

Prototype a single store operation with explicit inputs:

- ordered frontier claim IDs;
- workspace ID;
- principal ID (including the existing nullable/system semantics);
- per-claim relation limit (never above 100).

Return relations grouped by frontier claim ID, with deterministic order matching the existing `list_relations(claim_id=..., limit=100)` contract. Candidate claim payloads may be batch-loaded only after relation visibility is established, and must use the same workspace and private-knowledge authorship predicate as `get_claim`.

Do not accept an unrestricted global graph slice as a substitute for frontier-scoped reads.

## Required semantic invariants

1. **Workspace isolation:** every relation and claim is constrained to the requested workspace.
2. **Principal visibility:** when authorship checks apply, both endpoints of a relation must satisfy the same private-knowledge visibility predicate as the current implementation. A visible source must not make an invisible target readable, or vice versa.
3. **Traversal direction:** directed relations are traversed source-to-target only. `contradicts` and `duplicates` remain traversable from either endpoint.
4. **Bound preservation:** each frontier node receives at most 100 relation rows; a full 100-row result continues to set the existing truncation limitation. The aggregate batch must not accidentally turn this into a global 100-row cap.
5. **Stable ordering:** preserve `created_at DESC, id DESC` within each node's relation result and preserve the current BFS/frontier ordering.
6. **Duplicate handling:** a relation returned for both endpoints in one frontier must be processed once, without changing the current selected-relation semantics.
7. **No limit inflation:** keep depth <= 5, selected claims <= 50, and source/lineage caps unchanged.
8. **No inference changes:** no new truth scoring, edge inference, or completeness claims.

## SQL design questions to validate

- Use a bounded `VALUES`/temporary-table frontier and a window function (`ROW_NUMBER() OVER (PARTITION BY claim_id ORDER BY created_at DESC, id DESC)`) to enforce the per-node cap. Confirm the SQLite version floor supports the selected construct.
- For undirected lookup, associate each matching relation with each relevant frontier endpoint, then deduplicate by relation ID after applying per-endpoint limits. Do not deduplicate before the per-node cap, because that can change which node's bounded neighborhood is represented.
- Apply endpoint workspace and private-visibility checks in SQL before returning payloads; do not fetch broad payload sets and filter authorization in Python.
- Compare query plans with the existing source/target indexes. A batch query may need an additional composite index, but add none without measured evidence and migration/backup review.

## Benchmark matrix

Use deterministic synthetic local SQLite fixtures only. No external network, provider, or delivery calls.

| Shape | Fixture | Main risk |
|---|---|---|
| Sparse chain | 50 claims, one outgoing edge per node | Connection overhead dominates |
| Wide star | 50 claims, root degree >100 | Per-node truncation and stable top-100 behavior |
| Dense bounded graph | 50 claims, high edge density | Duplicate frontier associations and row volume |
| Mixed direction | Directed and symmetric edges | Accidental incoming traversal |
| Private endpoint | Public and private knowledge across two principals | Cross-principal data leakage |
| Multi-workspace | Identical claim IDs are impossible globally, but unrelated workspace populations | Missing workspace predicate |
| Repeated knowledge | Many claims reference a small number of knowledge records | Evidence/assessment cache effectiveness |

Record p50/p95 wall time, SQLite connection count, SQL statement count, rows read/returned, JSON validation time, selected claims/relations, truncation flags, and serialized response bytes. Compare the complete `ReasoningEngine.run` result, not only the SQL helper.

## Acceptance gates before any production proposal

- Differential tests compare the full ordered reasoning result between old and batched implementations across every fixture.
- Explicit two-principal and two-workspace tests prove no payload crosses visibility boundaries.
- Boundary tests cover 0, 99, 100, and >100 relations per frontier node.
- Query-count reduction is demonstrated independently from wall-clock noise.
- p95 improves on representative fixtures without a material regression on small graphs.
- Full repository tests and CI pass on the exact proposed commit.
- Agent 4 reviews and records the integration decision; this research branch does not merge itself.

## Recommendation

First implement the batch read as an isolated prototype behind direct store-level tests. Do not replace `ReasoningEngine.run` until semantic equivalence and visibility tests pass. Given the current 50-claim cap, prioritize round-trip and query-count measurements over increasing any graph limit.
