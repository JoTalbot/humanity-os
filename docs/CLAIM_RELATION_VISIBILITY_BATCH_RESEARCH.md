# Claim relation visibility-aware batch-read research

## Question

Does a bounded multi-root SQLite read remain semantically equivalent and reduce
query overhead when it includes the production-shaped workspace predicate and
both-endpoint private-knowledge visibility checks?

## Method

`benchmarks/benchmark_claim_relation_visibility_batch_reads.py` builds a
standard-library in-memory SQLite fixture with the same relevant table shapes:
`knowledge`, `resource_authorship`, `claims`, and `claim_relations`.
It compares the per-root query shape with a bounded VALUES + window-function
batch. Both variants apply the same workspace filter and independently verify
visibility for the source and target claim's knowledge record. The fixture
contains two workspaces, shared and private knowledge, and two human authors.

For each case, exact ordered payload equality is asserted before timing. The
harness reports median wall-clock time and deterministic query count
(`N` per-root SELECTs versus one batch SELECT). Root batches are capped at 200
and duplicate root IDs are rejected. Two bind parameters per root plus three
request-level parameters keep the generated VALUES clause below SQLite's
traditional 999-variable limit.

The reference reader now enforces the production `ClaimGraphStore.list_relations`
contract: `limit` must be in the inclusive range 1..100. The batch reader enforces
the same range, plus its own 200-root ceiling. This prevents an apparently
equivalent benchmark from accepting inputs that the production store rejects.

Run:

```bash
python benchmarks/benchmark_claim_relation_visibility_batch_reads.py
```

Optional fixture controls: `--claims`, `--relations`, and `--repeats`.

## Evidence boundary

- This is a controlled synthetic SQLite experiment, not an application/ORM
  benchmark and not production latency or SLO evidence.
- It does not exercise the full ClaimGraphStore lifecycle, database file I/O,
  WAL contention, concurrent writers, or application serialization.
- The visibility fixture models the relevant SQL predicates but is not a
  substitute for authorization acceptance tests.
- Query-count reduction is deterministic; latency is machine-, cache-, and
  data-distribution-dependent. Small batches may lose to per-root reads.
- No production query, schema, authorization policy, or runtime behavior is
  changed or recommended by this research alone.

## Decision rule

Consider runtime adoption only after a separate integration test runs the
candidate query against the real application schema and asserts workspace
isolation, both-endpoint visibility, ordering, per-root LIMIT semantics,
duplicate-root rejection, and snapshot expectations. Require exact-head CI and
representative file-backed WAL measurements before claiming an operational
improvement.

## Boundary-case follow-up

The committed harness checks empty root sets, missing roots, empty relation
tables, duplicate-root rejection in both reader paths, valid limits at 1, 3,
and 100, rejection of 0, negative, and 101 limits in both readers, and the
200-root batch ceiling before timing. These are deterministic synthetic-fixture
checks, not production-schema or authorization acceptance tests.
