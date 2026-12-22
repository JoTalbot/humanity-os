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
harness then reports median wall-clock time and the deterministic query count
(`N` per-root SELECTs versus one batch SELECT). Root batches are capped at 200 and duplicate root IDs are rejected;
the generated VALUES clause uses two bind parameters per root, plus three
request-level parameters, staying below SQLite's traditional 999-variable
limit.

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


## Bounded SQL equivalence spot-check

A separate Python/in-memory SQLite spot-check reconstructed the two query shapes
and exercised two principals across root counts 1, 5, 10, and 20. All eight
exact ordered-output comparisons passed. This was a focused SQL semantics
check, not execution of the committed CLI benchmark, repository pytest/Ruff,
file-backed WAL workload, or GitHub Actions; it supplies no latency claim.


## Boundary-case follow-up

The harness now runs deterministic pre-timing checks for zero limits, missing roots,
empty relation tables, duplicate-root rejection in both reference and batch readers,
negative-limit rejection, and the 200-root ceiling. These checks protect the
comparison contract from vacuous timing-only success. They remain synthetic fixture
checks and do not replace production-schema or authorization acceptance tests.
