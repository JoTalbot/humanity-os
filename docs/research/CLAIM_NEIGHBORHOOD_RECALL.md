# Claim-neighborhood recall under high-degree skew

## Question

How much temporal coverage does the current bounded graph traversal retain
when a claim has more neighbors than the per-node relation cap and the run's
node budget?

## Source audit

On the inspected main HEAD, ReasoningEngine.run() asks
ClaimGraphStore.list_relations() for at most 100 relations per visited claim.
The store orders them by created_at DESC, id DESC. The engine then stops
adding new claims when max_nodes is reached (API maximum: 50). The result
already reports a limitation when a visited node has 100 or more relations.

For a high-degree root whose returned edges all lead to distinct eligible
claims, the effective first-hop selection is therefore the newest 49
neighbors, not a representative sample of the whole neighborhood. This is
a bounded, deterministic recency policy with an explicit omission warning;
it is not evidence of incorrect authorization or a hidden unbounded query.

## Probe

benchmarks/probe_claim_neighborhood_recall.py builds an in-memory SQLite
star graph and compares:

- Current-shaped retrieval: newest 100 rows, then the 49-neighbor node budget.
- Research-only stratified retrieval: 10 rows from each of 10 recency deciles,
  interleaved before applying the same 49-neighbor budget.
- Keyset continuation: number of 100-row pages required to enumerate all
  relations without duplicates.

Python 3.13 / SQLite 3.46.1, 15 timing repetitions:

| Degree | Current 49 selected age bands | Stratified 49 age bands | Current p50/p95 ms | Stratified p50/p95 ms | Pages for full coverage |
|---:|---:|---:|---:|---:|---:|
| 100 | 5/10 | 10/10 | 0.0478 / 0.0502 | 0.1211 / 0.1457 | 1 |
| 1,000 | 1/10 | 10/10 | 0.0474 / 0.0525 | 0.8030 / 0.8630 | 10 |
| 10,000 | 1/10 | 10/10 | 0.0490 / 0.0637 | 9.0697 / 10.9655 | 100 |

The age-band metric is a synthetic coverage diagnostic, not semantic recall:
older relations are not necessarily more useful, independent, or correct.
The stratified prototype improves age spread but costs ten OFFSET queries and
is deliberately not proposed as a production replacement.

## Interpretation

- The existing 100-edge cap plus 50-node cap can strongly favor recent
  neighbors on high-degree claims.
- The API's limitation text is important and should remain; consumers must not
  interpret a bounded run as a complete neighborhood.
- Increasing the one-shot cap is not automatically safer: it increases query
  and materialization work and still creates a hard cutoff.
- Keyset continuation provides complete enumeration over multiple bounded
  pages, but a multi-request reasoning contract needs a stable snapshot or
  explicit mutation semantics to avoid gaps/duplicates while the graph changes.
- Stratified selection is a candidate only if product semantics prefer temporal
  coverage over strict recency. It must preserve workspace/visibility predicates
  in every band query.

## Recommendation / adoption gates

Keep current behavior unchanged for now. Before changing traversal semantics:

1. Decide whether recency or neighborhood coverage is the intended contract.
2. If completeness matters, design a continuation token bound to workspace,
   root, filters, sort order, and a stable snapshot/version.
3. Preserve visibility/authorship predicates inside every page query.
4. Add integration tests for equal timestamps, concurrent inserts, hidden
   endpoints, duplicate/symmetric edges, and the 50-node stop condition.
5. Measure file-backed SQLite, WAL, concurrent writers, query count, memory,
   and p50/p95 on representative degree distributions.

This is a source audit and synthetic mechanism probe only. It does not measure
production graph recall, latency, or correctness, and it changes no runtime
behavior.
