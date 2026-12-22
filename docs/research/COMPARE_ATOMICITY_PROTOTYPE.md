# Research: compare-wide transaction contract

**Date:** 2026-12-22  
**Owner:** Agent 5 (research)  
**Status:** design/prototype contract; production implementation not included

## Confirmed current boundary

On `main`, `ReasoningEngine.run()` finishes graph/evidence assembly, constructs a `ReasoningRun`, then opens a connection and writes (1) `reasoning_runs` and (2) its `resource_authorship` row. `compare()` calls `run()` sequentially for each validated root. Each component therefore commits independently. The application-level failure-injection probe on the parent research branch is intended to characterize this behavior, but remains unexecuted; this document does not upgrade that probe to runtime evidence.

Relevant source locations at the inspected main snapshot:
- `src/humanity_os/reasoning.py`: `run()` persistence block immediately before `compare()`.
- `src/humanity_os/reasoning.py`: `compare()` validates roots and then builds `runs` by sequential `self.run(...)` calls.
- `record_resource_authorship()` is part of the same persistence operation and must not be omitted from rollback assertions.

## Proposed separation of phases

The smallest safe design separates pure construction from durable writes:

1. **Validate:** resolve every requested root and apply the existing workspace/principal and scope predicates. Preserve the current fail-closed behavior; no fallback to unscoped reads.
2. **Build:** call a side-effect-free `_build_run(...)` for every root. It performs graph/evidence traversal and returns a fully validated `ReasoningRun`, but does not open a write connection or insert anything.
3. **Summarize:** compute the complete `ReasoningComparison` from the in-memory runs before persistence. This ensures summary/model-validation failures cannot leave committed component rows.
4. **Persist:** pass all runs to one `_persist_runs(...)` operation. On one connection, insert every run and its matching authorship row, then commit once.
5. **Return:** return the already-built comparison only after the transaction commits successfully.

Single-run behavior should use the same primitives: `run() = _build_run() + _persist_runs([run])`. Keep the public route, response schema, actor attribution, and append-only triggers unchanged.

## Transaction pseudocode (illustrative, not production code)

```python
def _persist_runs(self, runs, *, workspace_id, principal_id):
    connection = self._connect()
    try:
        connection.execute("BEGIN IMMEDIATE")
        for run in runs:
            connection.execute(
                "INSERT INTO reasoning_runs(id, created_at, payload, workspace_id) "
                "VALUES (?, ?, ?, ?)",
                (run.id, run.created_at.isoformat(),
                 run.model_dump_json(), workspace_id),
            )
            record_resource_authorship(
                connection,
                resource_type="reasoning_runs",
                resource_id=run.id,
                workspace_id=workspace_id,
                actor_kind="human" if principal_id is not None else "system",
                actor_id=principal_id,
                visibility="workspace",
                created_at=run.created_at.isoformat(),
            )
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()
```

The pseudocode deliberately keeps traversal, evidence analysis, comparison aggregation, and serialization outside the writer transaction. `BEGIN IMMEDIATE` is a candidate to acquire the write reservation before the batch; confirm the repository's busy-timeout and transaction conventions before adopting it. Catching `BaseException` here is solely to guarantee rollback before re-raising cancellation/system-exit exceptions; do not swallow or translate the original exception. If rollback itself fails, preserve the original failure and attach rollback/close failures as notes rather than replacing it.

A Python `sqlite3.Connection` context manager commits or rolls back but does **not** close the connection. The current `with self._connect() as connection:` form therefore does not itself guarantee deterministic connection closure. The batch helper should use explicit `try/finally: connection.close()` (or an equivalent closing wrapper) so the writer lock and file descriptor lifecycle are explicit.

## Required failure and parity matrix

| Scenario | Expected durable state | Required assertion |
|---|---|---|
| First or later root fails during build | No new comparison run rows | Counts unchanged before/after |
| Comparison summary/model validation fails | No new comparison run rows | Counts unchanged before/after |
| First run insert fails | No new run or authorship rows | Both tables unchanged |
| Later run insert fails | No new run or authorship rows | Earlier inserts in same batch rolled back |
| Later authorship insert fails | No new run or authorship rows | Payload and provenance roll back together |
| Commit fails | No success response | Error propagates; verify SQLite outcome with fault injection |
| Successful 2–10 root comparison | Exactly N runs and N matching authorship rows | All rows visible after success |
| Single-run route | Existing response and one run/authorship pair | Public API parity |
| Workspace/principal mismatch | No rows outside authorized scope | Existing ACL predicates remain fail-closed |
| Append-only guards | No UPDATE/DELETE permitted | Existing triggers remain active |

Use deterministic failure injection at the second run insert and at the second authorship write. Also retain the existing second-`run()`-failure probe as a separate build-failure scenario. Do not treat an injected Python exception as evidence of disk-full or power-loss behavior.

## Read snapshot is a separate contract

Atomic writes do not make all component runs observe one graph/evidence snapshot. Today each `run()` performs reads independently; a concurrent graph mutation may be visible to a later root but not an earlier one.

If product semantics require a consistent comparison snapshot, stores need an explicit read-session/connection boundary so all root traversal and evidence reads can share one SQLite read transaction. Preserve workspace and principal predicates on every query. Finish and close the read snapshot before opening the write transaction; do not hold a writer reservation during graph traversal or evidence aggregation. If snapshot consistency is not required, document that comparison components are individually bounded observations rather than one point-in-time graph view.

## Performance and operational gates

Measure existing and prototype paths with 2, 5, and 10 roots; sparse, dense, and mixed-degree graphs; and warm/cold cache states. Capture p50/p95 latency, SQL statements, rows read/written, peak memory, SQLITE_BUSY/LOCKED outcomes, SQLite version, journal mode, busy timeout, hardware, and exact commit SHA. Separate build time from write-transaction duration. No benchmark claim is valid until the application-level probe and repository test suite have actually run.

## Evidence boundary and next gate

This is an architecture contract derived from source inspection, not an implementation or test result. Parent PR #965 contains a real-app failure-injection probe, but it has not been executed and its stacked base is excluded by the current CI base-branch filter. Next gate: execute that probe in a dependency-complete checkout, then implement the builder/persistence split behind the failure matrix in a separately reviewed research prototype. Do not retarget or rewrite parent/neighbor branches as part of this document-only batch.
