# Research: atomic persistence for reasoning comparisons

**Date:** 2026-12-22  
**Owner:** Agent 5 (research)  
**Status:** architecture finding; implementation not included

## Executive summary
ReasoningEngine.compare() validates all requested roots before starting work, but then calls run() once per root. Each run() persists its ReasoningRun in its own SQLite connection/transaction. A failure while building or persisting a later run can therefore leave earlier runs committed even though the comparison request fails and no ReasoningComparison response is returned.

This is a partial-write failure mode, not evidence that stored rows are corrupt. Earlier immutable runs remain in the ledger without a durable comparison parent/manifest explaining the partial batch.

## Code-path evidence
1. compare() first resolves every root and validates the scope/temporal filters.
2. It then builds runs with a list comprehension that calls self.run(...) sequentially.
3. run() writes one row to reasoning_runs and its resource-authorship row using its own connection context.
4. reasoning_runs is append-only, so a later failure cannot roll back an earlier call's committed row.

## Failure scenario
For a comparison with roots A, B, and C, A and B can be committed before C fails during traversal or persistence. The API then returns an error while earlier immutable runs remain. The exact error response depends on the exception path.

## Impact and boundaries
- A failed comparison can have side effects despite returning no comparison result.
- Retrying can create another set of immutable runs for the same logical request.
- This does not imply cross-workspace disclosure; workspace scoping and authorization remain separate.
- Failures before the first persistence do not create partial rows.

## Recommended prototype direction
1. Extract a side-effect-free builder that returns a ReasoningRun without inserting it.
2. Build every component run and comparison summary before writing rows.
3. Persist all component runs and corresponding authorship records inside one explicit SQLite transaction on one connection.
4. Commit once; on any insert/authorship error, roll back the entire batch.
5. Keep the single-run API by using the same builder and a one-row persistence helper.

The transaction must include both reasoning_runs and resource_authorship. Atomic writes alone do not guarantee one graph snapshot: if comparison semantics require snapshot consistency, load bounded graph/evidence inputs for every root under one SQLite read transaction, then build in memory and perform a short write transaction. Preserve all workspace/principal filters.

## Prior probe evidence
Earlier standalone probes validate SQLite transaction behavior, migration 005 constraints, and the production migration/authorship helper on minimal synthetic fixtures. They do not prove ReasoningEngine runtime atomicity or workspace authorization correctness. See the detailed probe scripts in this directory.

## Production application failure-injection follow-up — compare route
`docs/research/compare_atomic_batch_runtime_probe.py` exercises the actual application initialization, production SQLite migrations, API route, and ReasoningEngine instance. It creates two roots through normal knowledge/claim routes, then injects a failure at entry to the second `ReasoningEngine.run()` call while the first call remains unmodified.

Expected observation: failed HTTP comparison response with exactly one committed `reasoning_runs` row and its matching `resource_authorship` row.

Run from the repository root:

```bash
python docs/research/compare_atomic_batch_runtime_probe.py
```

**Harness correction:** the app's ASGI middleware rejects non-loopback clients. Starlette's default TestClient hostname (`testclient`) therefore cannot exercise these routes. The probe explicitly sets its client address to `127.0.0.1`. This correction is code-inspected but the probe still has not been executed.

**Evidence boundary:** the second-root failure is deliberately injected at the `run()` call boundary. It characterizes the partial-commit behavior but does not simulate disk failure, SQLite contention, or a naturally occurring traversal defect. It does not implement atomic comparison persistence or establish compare-wide read-snapshot consistency. No execution result is claimed until the probe is run with repository dependencies.


## Acceptance tests for a future implementation

1. All-or-none persistence: inject a failure on the second component-run insert; assert the endpoint fails and both reasoning_runs and comparison authorship counts remain unchanged.
2. Build failure: make the second root's traversal raise; assert no component run is persisted.
3. Success: compare 2–10 roots; assert all component runs and authorship rows appear together after success.
4. Single-run parity: ordinary POST /v1/reasoning/runs behavior and response remain unchanged.
5. Workspace isolation: run success/failure tests across distinct workspaces and principals; no cross-workspace rows or authorship records are visible.
6. Snapshot consistency, if required: coordinate a concurrent graph insert between root traversals and prove all component runs use one consistent pre-insert or post-insert snapshot.
7. Append-only invariants: update/delete guards remain active and backup verification still validates persisted runs.

## Measurement plan

Before optimizing, benchmark existing and prototype paths with 2, 5, and 10 roots; graph sizes of 100, 1,000, and 10,000 claims; sparse and dense neighborhoods; and warm/cold SQLite caches. Record p50/p95 latency, SQL statement count, rows read/written, database busy/locked errors, and peak memory. Keep graph generation deterministic and report SQLite version, journal mode, page/cache settings, hardware, and exact commit SHA. Synthetic timings must not be presented as production performance claims.

## Prior probe evidence and limitations

- `compare_atomic_batch_probe.py` models the payload/authorship pair in a stdlib SQLite fixture and checks rollback after an injected mid-batch error, successful batch commit, and append-only behavior. Its original fixture was simplified.
- The schema-fidelity follow-up expanded the fixture with workspaces, principals, service identities, actor-kind/visibility checks, foreign keys, and relevant triggers. It still hand-built the fixture and did not invoke the production migration/helper.
- `compare_atomic_batch_production_probe.py` imports production `src/humanity_os/schema.py` and calls the real `_migration_005_resource_authorship()` and `record_resource_authorship()`. Its domain tables remain minimal synthetic fixtures; it does not instantiate the full app, ReasoningEngine, HTTP routes, workspace authorization predicates, or graph/evidence stores.
- The current runtime probe moves the experiment to real application initialization, migrations, API routes, and ReasoningEngine. Its injected failure occurs before the second run() body, not during a natural traversal or storage failure. The loopback TestClient correction is code-inspected but has not been executed.

None of these probes implements the production atomicity fix. Workspace authorization correctness and compare-wide read-snapshot consistency remain separate, unproven requirements. Repository pytest, Ruff, and CI status must be reported independently from standalone probe results.
