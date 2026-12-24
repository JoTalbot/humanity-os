# Workspace-scoped memory pagination index study

## Question

Do the current MemoryStore indexes support the actual workspace-scoped keyset
pagination predicates, or do they force scans/sorts as tenant count grows?

## Source audit

On the inspected `main` revision, `MemoryStore.list_proposals_page()`
filters by `workspace_id`, optionally filters by `status`, applies a
keyset predicate on `created_at,id`, and orders by those same columns.
`list_memories_page()` does the equivalent with `updated_at,id`.

The existing indexes are:

- proposals: `(status, created_at DESC)`
- items: `(status, updated_at DESC)`
- events: `(occurred_at DESC, id DESC)`

The page queries do not constrain status when the caller omits it. Neither
existing proposal nor item index begins with `workspace_id`; the event index
also does not include workspace scope. The pending-proposal count additionally
filters by both status and workspace. This is a candidate index/query-plan
mismatch, not proof of a production latency problem.

## Probe

Run:

```sh
python benchmarks/probe_memory_pagination_index_selectivity.py
```

The standard fixture contains 100 workspaces × 500 rows in each of
`memory_proposals` and `memory_items`. It compares the current index set
with candidate workspace-leading indexes for:

- all-status proposal pages;
- pending-only proposal pages;
- all-status memory pages;
- active/pending filtered pages;
- the pending proposal count.

The keyset predicate, ordering, and page size match the current store method.
The probe records `EXPLAIN QUERY PLAN`, rows returned, and p50/p95 timing over
30 repeats. It does not include the production authorship EXISTS predicate,
real application setup, concurrent writers, filesystem I/O, or HTTP overhead.

## Candidate index shapes

For proposals:

- `(workspace_id, created_at DESC, id DESC)`
- `(workspace_id, status, created_at DESC, id DESC)`

For items:

- `(workspace_id, updated_at DESC, id DESC)`
- `(workspace_id, status, updated_at DESC, id DESC)`

These are hypotheses to evaluate, not a production migration recommendation.
SQLite may choose different plans as cardinality and status selectivity change.
The extra indexes also increase write amplification, database size, and
migration work. A production decision needs representative workspace-size
skew, status distributions, authorship metadata, ANALYZE/statistics behavior,
write cost, and query plans on supported SQLite versions.

## Evidence boundary and next steps

This study is synthetic and must not be interpreted as production throughput,
latency, or capacity. The strongest result is structural: whether SQLite can
seek by workspace and preserve the requested order without a temp B-tree.

Before any adoption, run the same query shapes against a representative
anonymized database, include the actual resource-authorship predicate, measure
insert/update overhead and database growth, and verify that workspace and
principal isolation tests remain unchanged. No runtime or schema change is
proposed by this research batch.
