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

The validation-before-write ordering is valuable: missing roots and invalid filters are rejected before any run is created. It does not protect against failures during traversal, evidence assembly, serialization, SQLite writes, disk I/O, or concurrent database contention.

## Failure scenario

For a comparison with roots A, B, and C:
- A is traversed, serialized, and committed by run(A).
- B is traversed, serialized, and committed by run(B).
- C fails during traversal or persistence (for example, a transient SQLite operational error).
- The API returns an error; rows for A and B remain in reasoning_runs.

The exact error response depends on the exception path. This scenario has not been reproduced by a runtime test in this research pass; it is a control-flow and transaction-boundary finding from the current implementation.

## Impact and boundaries

- A failed comparison can have side effects despite returning no comparison result.
- Retrying the request can create a second set of immutable runs for the same logical request.
- Run history can contain orphaned component runs that were never delivered as part of a successful comparison.
- The issue does not imply cross-workspace disclosure; existing workspace scoping and authorization checks remain separate and must not be weakened.
- This does not establish that every comparison failure produces partial rows; failures before the first persistence do not.

## Recommended prototype direction

Separate construction from persistence:
1. Extract a side-effect-free builder that returns a ReasoningRun without inserting it.
2. Build every component run and the comparison summary before writing any rows.
3. Persist all component runs and corresponding authorship records inside one explicit SQLite transaction on one connection.
4. Commit once; on any insert/authorship error, roll back the entire batch.
5. Keep the single-run API by using the same builder and a one-row persistence helper.

The transaction must include both reasoning_runs and resource_authorship; atomicity across only payload rows would leave inconsistent provenance metadata.

### Snapshot consistency is a separate guarantee

Atomic writes alone do not guarantee that all component runs were computed from one graph snapshot. The current implementation opens separate connections for each run(), so concurrent graph additions may be visible to later roots but not earlier ones.

If comparison semantics require a consistent snapshot, add a read-only snapshot phase that loads bounded graph/evidence inputs for every root under one SQLite read transaction, then build in memory and close the read transaction before opening the short write transaction. This avoids holding a reserved writer lock while traversal and report assembly execute. Preserve all workspace/principal filters in every snapshot query.

Do not solve this by disabling append-only triggers, weakening workspace predicates, or exposing partially committed rows.

## Acceptance tests for a future implementation

1. **All-or-none persistence:** inject a failure on the second component-run insert; assert the endpoint fails and counts of reasoning_runs and comparison authorship rows are unchanged.
2. **Build failure:** make the second root's traversal raise; assert no component run is persisted.
3. **Success:** compare 2–10 roots; assert all component runs and authorship rows appear together after success.
4. **Single-run parity:** ordinary POST /v1/reasoning/runs behavior and response remain unchanged.
5. **Workspace isolation:** run failure/success tests with distinct workspaces and principals; no cross-workspace rows or authorship records are visible.
6. **Snapshot consistency (if adopted):** coordinate a concurrent graph insert between root traversals and prove all component runs use the same pre-insert or post-insert snapshot, never a mixture.
7. **Append-only invariants:** update/delete triggers remain active and backup verification still validates each persisted run.

## Measurement plan

Before optimizing, benchmark existing and prototype paths with 2, 5, and 10 roots; graph sizes of 100, 1,000, and 10,000 claims; sparse and dense neighborhoods; and warm/cold SQLite caches. Record p50/p95 latency, SQL statement count, rows read/written, database busy/locked errors, and peak memory. Keep graph generation deterministic and report SQLite version, journal mode, page/cache settings, hardware, and exact commit SHA. Do not publish synthetic timings as production performance claims.

## Recommendation

Treat all-or-none persistence as the first correctness gate. Treat consistent-snapshot semantics as an explicit product/contract decision. Prototype the builder plus batch persistence behind tests before changing the API contract or claiming the comparison operation is atomic.


## Prototype follow-up — transaction boundary probe

A standard-library executable probe now models the two persistence records that must move together: the append-only `reasoning_runs` payload and its `resource_authorship` provenance row.

The probe injects an exception after the second component run has inserted both records, then verifies SQLite's connection context rolls back the entire batch (0 run rows / 0 authorship rows). It also verifies a successful three-run batch commits all six rows and that the append-only UPDATE trigger still rejects mutation.

Run with:

```bash
python docs/research/compare_atomic_batch_probe.py
```

**Evidence boundary:** this validates SQLite transaction behavior and the proposed all-or-none persistence shape in an isolated schema. It does not import or execute `ReasoningEngine`, `record_resource_authorship`, the production schema, workspace authorization queries, or the HTTP endpoint. It is not proof that the production implementation is atomic. Snapshot consistency remains a separate read-path requirement.


## Schema-fidelity follow-up — migration 005 constraints

The first transaction probe used a simplified authorship table. This follow-up aligns the relevant registry shape with production migration 005: `workspaces`, `principals`, `service_identities`, and `resource_authorship` include the production actor-kind and visibility CHECKs, workspace foreign key, actor-existence trigger, and immutable authorship identity trigger. The write helper follows the production human-owner call shape (`actor_kind="human"`, explicit principal/workspace, `visibility="workspace"`).

The expanded probe retains the mid-batch rollback and success checks, and additionally asserts that the run append-only trigger and authorship identity guard reject mutation and that an unknown human principal cannot be recorded.

Run with:

```bash
python docs/research/compare_atomic_batch_probe.py
```

**Evidence boundary:** this remains a hand-built SQLite fixture mirroring the relevant migration/helper contract. It does not invoke `_migration_005_resource_authorship`, `record_resource_authorship`, the full production schema, or `ReasoningEngine`; it does not establish runtime atomicity or workspace authorization correctness. The exact production migration and helper remain the source of truth for any future integration test.


## Production-migration follow-up — invoke the real schema code

A second probe, `docs/research/compare_atomic_batch_production_probe.py`, now imports `src/humanity_os/schema.py` from this checkout and calls the actual `_migration_005_resource_authorship()` and `record_resource_authorship()` functions. It creates the migration's required domain-table names with minimal columns needed by the real backfill routine, applies migration 005, and then performs the injected-failure and successful batch writes using the real authorship helper.

The probe also checks that migration 005 returns `False` and does not create `resource_authorship` when its prerequisite domain tables are incomplete. This moves the experiment beyond a hand-copied authorship DDL/trigger fixture: the registry DDL, actor validation triggers, identity immutability trigger, and backfill path come from production source.

Run from the repository root:

```bash
python docs/research/compare_atomic_batch_production_probe.py
```

**Evidence boundary:** the domain tables are still minimal synthetic fixtures; the probe does not instantiate the full application schema, `ReasoningEngine`, HTTP routes, workspace authorization predicates, or production graph/evidence stores. It proves only that the actual migration/helper code participates in an atomic SQLite write transaction when called on this fixture. It is not repository pytest/Ruff/CI evidence and does not establish that `ReasoningEngine.compare()` has been changed.


## Production application failure-injection follow-up — compare route

A third probe, `docs/research/compare_atomic_batch_runtime_probe.py`, now exercises the actual application initialization, production SQLite migrations, API route, and `ReasoningEngine` instance. It creates two roots through the normal knowledge/claim routes, then injects a failure at entry to the second `ReasoningEngine.run()` call while the first call is left unmodified.

The expected observation is a failed HTTP comparison response with exactly one committed `reasoning_runs` row and its matching `resource_authorship` row. This closes the earlier evidence gap between static control-flow inspection and the real application persistence path: the first run's side effect survives a later component failure.

Run from the repository root:

```bash
python docs/research/compare_atomic_batch_runtime_probe.py
```

**Evidence boundary:** the probe uses the real application schema, route, and first component-run implementation, but the second-root failure is deliberately injected at the `run()` call boundary. It characterizes the existing partial-commit behavior; it does not simulate disk failure, SQLite contention, or a naturally occurring traversal defect. It does not implement atomic comparison persistence, alter workspace authorization, or establish compare-wide read-snapshot consistency. Run under the repository's normal test dependencies; no execution result is claimed until run.
