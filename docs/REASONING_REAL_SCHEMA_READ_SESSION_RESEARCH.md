# Real-schema SQLite read-session prototype

**Status:** executable research prototype; no production adapter or runtime change.  
**Owner:** Agent 5.  
**Branch:** `agent-5/research-real-schema-read-session`.

## Research question

Do the SQLite snapshot and query-only properties previously demonstrated with synthetic tables hold when a read transaction observes the actual HUMANITY OS persistence schema and a concurrent writer uses the application's normal API/store path?

## Method

Run:

```bash
python benchmarks/prototype_reasoning_real_schema_snapshot.py
```

The script:

1. Creates a temporary database, explicitly enables WAL, and initializes the real application through `create_app`.
2. Uses normal local API paths to create source-backed knowledge, revisions, authorship, two claims, a typed claim relation, a claim assessment, and an evidence assessment.
3. Opens a separate read-only SQLite connection (`mode=ro`), enables `PRAGMA query_only = ON`, begins one read transaction, and establishes its snapshot by counting rows in seven real workspace-scoped tables: `knowledge`, `knowledge_revisions`, `claims`, `claim_relations`, `claim_assessments`, `evidence_assessments`, and `resource_authorship`.
4. Requires non-zero initial rows in the claim, relation, and assessment tables. This prevents an empty-table count from being mistaken for exercising those persistence paths.
5. Reads back `PRAGMA query_only` and requires the value to be `1`; then attempts a write and requires a read-only rejection. Because the connection also uses `mode=ro`, this validates the combined read-only/query-only guard, not the independent effect of either setting.
6. While the reader remains open, creates a second source-backed knowledge record and repeats the claim, relation, and assessment writes through the application's normal API paths (separate writer connections).
7. Repeats the table counts through the original reader and requires exact equality with its pre-write counts.
8. Verifies the reader connection is closed after context exit, then opens a fresh connection and checks the expected row-count delta for every table.

The benchmark deliberately scopes all counts to `workspace:local-owner`; it does not infer or bypass authorization. The reader connection is explicitly read-only and its rollback/close is guaranteed by a context manager, including exceptional exits.

## What this prototype can establish

A successful run demonstrates, on the real application tables and normal API writer path, that:

- one explicit WAL read transaction retains a consistent workspace-scoped snapshot while normal API writes commit;
- the fixture actually populates and rechecks claim relations, claim assessments, and evidence assessments rather than merely counting empty tables;
- a fresh connection sees the expected committed rows after the reader closes;
- the reader reports `PRAGMA query_only = 1`, and the combined `mode=ro` plus `query_only` guard rejects a write (the fixture does not isolate which guard caused the rejection);
- the prototype's reader lifecycle rolls back and closes its connection on exit.

This is a deterministic lifecycle/consistency test, not a throughput benchmark and not a production Reasoning Engine integration.

## Explicit limitations

- It does not route `ReasoningEngine.run()` or `compare()` through the read session.
- It does not prove private-resource authorship filtering, workspace membership authorization, or visibility parity; it only constrains the fixture reads to the owner workspace.
- It does not compare the current independent-store implementation with a shared-session implementation for full result parity.
- It does not yet cover all assessment/lineage query semantics, simultaneous multi-process writers, cancellation, wall-clock duration limits, or checkpoint recovery distributions.
- The benchmark does not change global SQLite settings in the application database; WAL is enabled only on its temporary fixture.
- This remains a row-count consistency fixture. It does not prove that every production query returns semantically identical objects under a shared connection.

## Next production gates

Before any runtime adoption, add caller-owned connection methods to each participating store without changing existing public behavior, then prove differential parity for:

- root lookup, bounded BFS traversal, symmetric versus directed edges, deterministic ordering, and the 100-edge truncation behavior;
- workspace predicates and private knowledge authorship checks on both endpoints of relations;
- latest claim/evidence assessment selection and source lineage/independence;
- all roots and alternatives in `ReasoningEngine.compare()` sharing one snapshot;
- success, exception, cancellation, timeout, and persistence-failure cleanup;
- bounded read-phase duration, no provider/network wait inside the transaction, and writes only after the read transaction closes;
- WAL bytes, checkpoint log/checkpointed frames, writer latency, and checkpoint catch-up under staggered concurrent readers.

No production runtime, schema, API, authorization policy, graph limits, WAL tuning, or other agent branch is modified by this research batch.


## Automated execution coverage

`tests/test_reasoning_real_schema_read_session.py` invokes the standalone benchmark with the current Python interpreter in a subprocess from the repository root. The test enforces a 60-second timeout, requires exit code zero, and checks the benchmark's explicit PASS marker. Because the repository CI runs `pytest`, an exact-head green quality job now also demonstrates that this CLI experiment executed successfully in CI. A CI result for a different HEAD does not validate this test addition. This automated execution still establishes only the fixture's stated snapshot/lifecycle properties; it does not establish throughput, ACL parity, production readiness, or Reasoning Engine integration.
