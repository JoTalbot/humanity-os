# Knowledge-list substring search: scaling envelope

**Status:** research-only benchmark; no production optimization is accepted.

## Question

How does the current `KnowledgeStore.list(query=...)` substring filter scale
when matching records are recent, sparse, old, or absent?

This is distinct from document-chunk search: the measured path is the knowledge
list API's real store method, including connection setup, SQL execution, and
Pydantic model validation.

## Source-level observation

The current implementation in `src/humanity_os/store.py` builds a query with:

- an exact `workspace_id = ?` predicate;
- optional personal-private visibility checks when the authorship registry is
  present;
- optional `payload LIKE '%term%'` with escaped wildcard characters;
- optional keyset cursor predicate on `created_at` and `id`;
- descending `created_at, id` ordering and a bounded result limit.

The explicit knowledge ordering index is
`idx_knowledge_created_id(created_at DESC, id DESC)`. A leading-wildcard
substring predicate on serialized JSON payload is not a selective B-tree
lookup. SQLite can walk the ordering index, but sparse and no-match queries
may inspect a large fraction of the workspace-visible records before filling
the page (or proving there are no results). The optional authorship predicate
also changes the effective candidate set.

This is a performance hypothesis from query shape, not a correctness,
authorization, or availability finding. The workspace and authorship predicates
must remain in the database query in any future optimization.

## Benchmark

Run:

```sh
python benchmarks/benchmark_knowledge_list_search_scaling.py
python benchmarks/benchmark_knowledge_list_search_scaling.py \
  --sizes 1000 5000 10000 --repeats 11 --limit 50
pytest -q tests/test_knowledge_list_search_benchmark.py
```

The harness seeds records through the real `KnowledgeStore.create()` method,
then measures the real `KnowledgeStore.list()` method. It records setup time,
per-query samples, median/p95 latency, result count, known corpus match count,
and SQLite's query plan. Cases include:

- **recent_dense:** matches among the newest 50 rows, expected early stop;
- **sparse:** one match per 1,000 rows;
- **old_single:** only the oldest row matches;
- **no_match:** no row matches.

The corpus is deterministic in match placement and timestamp ordering. Run on
an otherwise idle machine, keep the Python/SQLite build and filesystem fixed,
and compare repeated runs rather than selecting the best sample.

## Interpretation

- Recent dense matches are an early-exit control case.
- Sparse, old-only, and no-match cases expose scan amplification as corpus size
  grows.
- `p95` is a nearest-rank percentile over the reported samples; very small
  repeat counts are exploratory only.
- Seeding cost is reported separately and is not included in query latency.
- The benchmark does not claim production hardware SLOs or multi-workspace
  throughput.

## Optimization decision gate

If the sparse/no-match cases show material growth, the next experiment should
compare the current scan with a derived search index while preserving exact
observable behavior. Before any production change, prove:

1. Literal substring and wildcard escaping semantics remain unchanged.
2. Workspace and personal-private authorship filtering occurs before results
   leave SQLite; candidate retrieval must not expose cross-workspace IDs.
3. Keyset pagination remains deterministic under equal timestamps.
4. Create, update, delete, import, restore, and migration keep the derived index
   synchronized atomically or make it safely rebuildable.
5. Fallback behavior is explicit if an optional SQLite extension is unavailable.
6. Representative multilingual and Unicode case-folding cases have parity
   tests; FTS token matching is not assumed equivalent to Python substring
   matching.

## Evidence boundary

This harness measures a synthetic corpus using the real local store methods.
It does not model realistic record-size distributions, concurrent writers,
cold caches, multiple workspaces, network filesystems, or a production
deployment. No production code, schema, API, dependency, authorization policy,
or CI workflow is changed by this research batch.
