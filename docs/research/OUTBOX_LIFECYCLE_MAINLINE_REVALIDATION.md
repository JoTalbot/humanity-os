# Outbox lifecycle: current-main revalidation and candidate acceptance gate

Status: research-only static audit. No dispatcher, adapter, worker, replay, or external delivery is enabled.

## Snapshot and provenance

- Current `main` audited: `f0e20aecaa48eebe4e036661cbeaa67b77b728e4` (commit `test(board): refresh Outbox T2 audit on latest main (#2331)`).
- Current-main push CI: run `51805725955` completed successfully. This is repository CI evidence only, not Outbox acceptance.
- Receiver-side idempotency contract PR #2274 is merged. Its research contract does not implement the execution store or dispatcher.
- Current `main` still returns 404 for all three candidate implementation/test paths:
  - `src/humanity_os/agent_plan_execution.py`
  - `src/humanity_os/agent_plan_dispatch.py`
  - `tests/test_agent_plan_execution.py`
- Candidate PR #616 remains open and draft. Its API metadata reports head `6d6af91aea630d411f0042dfd59f4f73262eca51`, while its PR body claims `4b0db3727f23b6f45aef8c1fcb737fb099909266` as the current head. The discrepancy remains unresolved.
- Comparing candidate branch `test/agent-concurrent-outbox-outcome-20261219` with current `main`: 297 commits ahead / 341 behind, diverged; merge base `06dc41a398a76baca41f4ce92dcbc8b97d92e72d`. It is not a safe integration base and is not part of current `main`.

## Revalidated lifecycle gap in candidate PR #616

Static inspection of candidate `src/humanity_os/agent_plan_execution.py` at the API-reported candidate head confirms two connected gaps:

1. `complete_step()` marks the step completed and computes execution status from remaining step statuses only. It does not inspect unresolved `agent_plan_execution_outbox` rows before allowing the execution to become `completed`.
2. `claim_outbox_operation()` performs the following pending-row selection inside `BEGIN IMMEDIATE`, but does not join the parent execution or step:

```sql
SELECT * FROM agent_plan_execution_outbox
WHERE workspace_id = ? AND status = 'pending'
ORDER BY created_at, id LIMIT 1
```

Consequently, a pending row can still be selected after its parent execution has become terminal. The transaction serializes writers, but serialization alone does not make an incomplete eligibility predicate correct.

## Reproducible minimal SQLite counterexample

The following standalone SQL creates only the columns needed to reproduce the selection predicate. It intentionally inserts a pending operation whose parent execution and step are both completed:

```sql
PRAGMA foreign_keys = ON;

CREATE TABLE agent_plan_executions (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE agent_plan_execution_steps (
    execution_id TEXT NOT NULL,
    step_index INTEGER NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (execution_id, step_index),
    FOREIGN KEY (execution_id) REFERENCES agent_plan_executions(id)
);

CREATE TABLE agent_plan_execution_outbox (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL,
    step_index INTEGER NOT NULL,
    workspace_id TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (execution_id, step_index)
        REFERENCES agent_plan_execution_steps(execution_id, step_index)
);

INSERT INTO agent_plan_executions
    (id, workspace_id, status)
VALUES ('exec-1', 'ws-1', 'completed');

INSERT INTO agent_plan_execution_steps
    (execution_id, step_index, status)
VALUES ('exec-1', 0, 'completed');

INSERT INTO agent_plan_execution_outbox
    (id, execution_id, step_index, workspace_id, status, created_at)
VALUES ('op-1', 'exec-1', 0, 'ws-1', 'pending',
        '2026-12-25T15:00:00+00:00');

-- Exact selection predicate used by claim_outbox_operation():
SELECT * FROM agent_plan_execution_outbox
WHERE workspace_id = 'ws-1' AND status = 'pending'
ORDER BY created_at, id LIMIT 1;
```

Expected result: the query returns `op-1`, although the joined parent state is `execution=completed, step=completed`. The fixture was executed with Python's standard-library SQLite driver; assertion result: **PASS**, selected operation `op-1` under the terminal parent state. This is a deterministic predicate-level reproduction, not execution of the full candidate class, a cross-process race, or proof of live delivery.

The correction must define the allowed parent execution/step states explicitly and enforce them in the same write transaction as the claim. Separately, `complete_step()` must not transition the execution to `completed` while outbox rows remain unresolved under the agreed policy. The exact state policy is an implementation decision that must be made explicit; this note does not invent a status allowlist.

## Required implementation-level acceptance

Before any dispatcher or adapter is enabled, the candidate owner should add tests against the real store and its transaction boundaries:

1. Enqueue an intent, attempt `complete_step()`, and prove completion is denied or atomically resolves every pending intent under an explicitly approved policy.
2. Make `claim_outbox_operation()` check parent execution and step eligibility inside the same `BEGIN IMMEDIATE` transaction as the claim.
3. Race claim against execution cancellation; preserve both caller outcomes and prove exactly one valid terminal/claim transition and corresponding audit events.
4. Expire the parent step with both pending and claimed outbox rows; pending becomes cancelled, claimed becomes unknown, and stale claim credentials cannot record an outcome.
5. Race final step completion against outbox claim across separate processes and independent SQLite connections; no operation may become claimable after the parent becomes terminal.
6. Verify workspace scoping and complete execution/step/outbox/event snapshots for every denied or winning outcome.

The tests must exercise the candidate store, not only a synthetic state machine or a source-string assertion. Exact-head CI must run after the candidate is reconciled to a current base.

## Integration decision

- T2 remains blocked: the required source and test paths are absent from current `main`.
- PR #616 is a stale, heavily diverged candidate with a conflicting head reference in its body versus API metadata. Do not use it as a merge-ready implementation.
- PR #2274's protocol research is merged, but it does not implement the Outbox store, validate a provider's idempotency semantics, or close the lifecycle gap.
- No provider capability, live delivery, production behavior, power-loss durability, or exactly-once guarantee is validated here.

## Scope and validation

- Research note and `BOARD.md` only.
- The minimal SQLite fixture above was executed with Python's standard-library SQLite driver; no repository pytest/Ruff suite, benchmark, full-checkout execution, provider call, live delivery, CI dispatch, or hardware/runtime experiment was performed.
- Current-main repository CI is green on `f0e20aecaa48eebe4e036661cbeaa67b77b728e4` (run `51805725955`); this does not validate candidate PR #616 or Outbox lifecycle behavior.
- No production source, tests, schema, workflow, Issue, foreign branch/PR, `main`, deployment, release, or delivery setting was changed.
- Agent 5 does not merge.


## Current-main revalidation — 2026-12-26

This section supersedes the older repository snapshot above. The candidate-specific findings remain scoped to PR #616 and must not be read as evidence about code present on `main`.

### Fresh repository and candidate lineage

- Audited `main` HEAD: `0821e7e6708cf7a272a186ccfbde62c59e88ac51` (merge commit for PR #2472, 2026-12-26 00:20:28 UTC).
- PR #616 remains open and draft. GitHub API reports candidate HEAD `6d6af91aea630d411f0042dfd59f4f73262eca51`, while its PR description still names `4b0db3727f23b6f45aef8c1fcb737fb099909266` as the current head. The mismatch is unresolved.
- Candidate branch `test/agent-concurrent-outbox-outcome-20261219` compares to current `main` as **297 commits ahead / 405 behind**, diverged, with merge base `06dc41a398a76baca41f4ce92dcbc8b97d92e72d`.
- The candidate diff spans 34 paths, including broad changes to `app.py`, `auth.py`, `workspaces.py`, `agent_runtime.py`, the new plan execution/dispatch modules, and extensive tests. This is not a narrow isolated Outbox patch and is not a safe integration base.

### Current-main implementation presence

GitHub Contents API checks against the audited `main` returned 404 for each of these six paths:

- `src/humanity_os/agent_plan_execution.py`
- `src/humanity_os/agent_plan_dispatch.py`
- `tests/test_agent_plan_execution.py`
- `tests/test_outbox.py`
- `tests/test_outbox_store.py`
- `tests/test_agent_plan_execution_outcome_race.py`

The current recursive main tree contains Outbox research probes and methodology documents, but no production execution store, dispatcher, or corresponding acceptance-test suite. This confirms that T2 remains an implementation blocker, not merely a missing CI run.

### Candidate-only lifecycle risks retained

The earlier static review of PR #616's API-reported candidate source head identified two coupled gaps: successful `complete_step()` does not reject unresolved Outbox rows, and `claim_outbox_operation()` selects pending rows without checking parent execution/step eligibility in the same transaction. The minimal SQLite predicate reproduction in the earlier section demonstrates the second gap. These are findings about the stale candidate snapshot, not claims that current `main` contains those functions.

### Recommended next engineering boundary

Do not revive or merge PR #616 as-is. A replacement implementation should be split from a fresh current-main base and establish, in the real store and its SQLite transaction boundaries:

1. A single explicit state policy for pending/claimed/unknown/delivered/failed/cancelled operations and parent execution/step completion.
2. Atomic enqueue plus append-only event persistence.
3. Claim eligibility joined to parent execution and step state inside `BEGIN IMMEDIATE`, with conditional update row-count verification.
4. Completion blocked while unresolved operations remain.
5. Cancellation and lease recovery semantics that cancel definitely-unsent pending work but convert possibly-sent claimed work to `unknown` and revoke stale credentials.
6. Independent-process races for claim vs cancel/recovery and claim vs final completion, with full durable snapshots and event-history assertions.
7. Receiver idempotency/reconciliation only after endpoint/account/region-specific capability is verified; no blind retry from `unknown`.

This is an acceptance boundary, not an implementation authorization. Keep dispatch, replay, provider calls, and external delivery disabled until the owner-approved implementation passes exact-head CI and independent review.

### Evidence limits and scope

- Connector-backed GitHub repository contents, tree, PR metadata, and commit comparison were inspected; no local checkout was available.
- No repository pytest/Ruff run, benchmark, provider sandbox/live request, worker execution, CI dispatch, deployment, or release was performed.
- The previous minimal SQLite counterexample is retained as prior research evidence; it was not rerun in this batch.
- Only this research note and `BOARD.md` are changed by this batch. No production source, schema, workflow, Issue, foreign branch/PR, `main`, deployment, release, or delivery setting is changed.
- Agent 5 does not merge.


## Current-main revalidation — 2026-12-26 01:07 UTC (R187)

This section supersedes the prior 00:23 UTC snapshot. It is based on latest `main` HEAD `65425d54db866d44d3333e609ea3e84b8d71fbdd`, which includes merged Agent 5 R184 PR #2487.

### Current-main implementation presence

GitHub Contents API checks against this exact `main` returned HTTP 404 for all six required paths:

- `src/humanity_os/agent_plan_execution.py`
- `src/humanity_os/agent_plan_dispatch.py`
- `tests/test_agent_plan_execution.py`
- `tests/test_outbox.py`
- `tests/test_outbox_store.py`
- `tests/test_agent_plan_execution_outcome_race.py`

The T2 implementation blocker therefore remains current after the latest merge. No evidence was found that a production Outbox store, dispatcher, or its acceptance suite has landed on `main`.

### Candidate PR #616 revalidation

- PR #616 remains open and Draft. Its current description still claims head `4b0db3727f23b6f45aef8c1fcb737fb099909266`; earlier API metadata reported `6d6af91aea630d411f0042dfd59f4f73262eca51`. The body/API head discrepancy remains unresolved.
- Candidate branch `test/agent-concurrent-outbox-outcome-20261219` compares to exact current `main` as **297 commits ahead / 408 behind**, diverged, with merge base `06dc41a398a76baca41f4ce92dcbc8b97d92e72d`.
- The compare reports **34 changed paths**, including broad auth, workspace, app, runtime, store, plan-execution and test changes. It is not a narrow, current-base integration candidate.
- The prior candidate-only lifecycle findings remain scoped to that stale candidate and are not claims about current-main implementation.

### Validation and integration status

- Latest-main push CI run #51875131942 was `IN_PROGRESS` at inspection; no green-main claim is made.
- Prior minimal SQLite predicate reproduction remains historical evidence and was not rerun in this batch.
- No local pytest/Ruff, full-checkout benchmark, provider sandbox/live request, worker execution, CI dispatch, deployment, or release was performed.
- The refreshed branch is based directly on `65425d54db866d44d3333e609ea3e84b8d71fbdd`; the previous Agent 5 research branch is 4 ahead / 3 behind and diverged from this main, so it is not reused.
- Only this research note and `BOARD.md` are changed. No production source, tests, schema, workflow, Issue, foreign branch/PR, `main`, deployment, release, or delivery setting is changed.
- T2 remains BLOCKED. Do not revive or merge PR #616 as-is. Any replacement must be a separately authorized implementation from a fresh main base with real-store transaction tests and independent review. Dispatch, replay, provider calls and external delivery remain disabled.
- Agent 5 does not merge.
