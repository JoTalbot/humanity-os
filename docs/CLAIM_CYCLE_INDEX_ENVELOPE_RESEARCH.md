# Claim dependency cycle-check index envelope

## Question

Does the existing `claim_relations(source_claim_id, created_at DESC)` index efficiently support the recursive dependency-cycle check in `ClaimGraphStore.create_relation`, which repeatedly filters by `source_claim_id`, `relation='depends_on'`, and `workspace_id` while reading `target_claim_id`?

This is a synthetic query-shape experiment. It does not change the application or recommend an index migration.

## Method

- Python 3.13.5, SQLite 3.46.1, Linux x86_64; in-memory SQLite fixtures.
- Three DAG shapes: a long chain (deep traversal), a star (high fan-out), and a binary tree (mixed depth/fan-out).
- 1,000 / 10,000 / 50,000 claim nodes. Each fixture adds non-dependency and other-workspace decoy rows; relation-row counts are reported by the script.
- Compare the current source/time index with a candidate covering index: `(source_claim_id, relation, workspace_id, target_claim_id)`.
- Execute the same recursive CTE and workspace/relation predicates. Validate both a reachable positive case and an unreachable negative case before timing. The timed negative case traverses the complete reachable component.
- 25 repetitions per cell; report median and nearest-rank p95. Fixture creation and index build are outside the timed interval.

Run: `python benchmarks/benchmark_claim_cycle_index_envelope.py`

## Results

Median query time in milliseconds (current index → candidate composite index):

| Topology | Nodes | Current p50 | Composite p50 | Median change |
|---|---:|---:|---:|---:|
| Chain | 1,000 | 0.805 | 0.606 | -24.7% |
| Chain | 10,000 | 8.546 | 7.292 | -14.7% |
| Chain | 50,000 | 53.037 | 36.378 | -31.4% |
| Star | 1,000 | 0.820 | 0.636 | -22.4% |
| Star | 10,000 | 10.083 | 8.353 | -17.2% |
| Star | 50,000 | 59.047 | 42.163 | -28.6% |
| Binary | 1,000 | 0.873 | 0.666 | -23.7% |
| Binary | 10,000 | 11.163 | 9.013 | -19.3% |
| Binary | 50,000 | 64.474 | 46.570 | -27.8% |

SQLite's query plan used the candidate as a covering index for both the seed and recursive steps. The current index search constrained only `source_claim_id`, leaving relation/workspace filtering and target lookup to row processing.

p95 was noisier than p50, including one 10,000-node star cell with a candidate-index p95 outlier. Treat the median pattern as a hypothesis, not a latency guarantee.

## Interpretation and decision

- The candidate composite index reduced median recursive-query time in all nine synthetic cells (roughly 15–31%).
- The effect persisted across deep, wide, and mixed graph shapes, which supports further validation against an application-shaped database.
- This does **not** establish end-to-end `create_relation` improvement. The timed region excludes `BEGIN IMMEDIATE` contention, inserts, authorship writes, connection setup, JSON serialization, and request overhead.
- The experiment does not measure index size, insert cost, WAL growth, lock wait, multi-writer behavior, or realistic graph distributions.
- No production index, schema, migration, API, authorization, workspace, or transaction behavior is changed. Do not adopt the candidate from this experiment alone.

## Next evidence needed before adoption

1. Repeat against a copy of a representative application database with realistic relation/workspace proportions.
2. Measure index bytes and write amplification, plus end-to-end `create_relation` latency under competing writers.
3. Verify the candidate query plan and cycle-rejection behavior across supported SQLite versions.
4. Compare p50/p95 over multiple fresh processes and randomized case order to reduce cache/order effects.
5. Obtain independent review and exact-head CI for any later implementation proposal.
