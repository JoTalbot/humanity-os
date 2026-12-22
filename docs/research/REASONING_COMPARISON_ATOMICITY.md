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
