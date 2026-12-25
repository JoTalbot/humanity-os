# Outbox lifecycle: current-main revalidation and candidate acceptance gate

Status: research-only static audit. No dispatcher, adapter, worker, replay, or external delivery is enabled.

## Snapshot and provenance

- Current `main` audited: `e6c1cd398f792ac06a8a12b6d2f111256cabb018`.
- Receiver-side idempotency contract PR #2274 is merged. Merge commit: `dd0c140e38a2e4d53c62433ba759354b6b5bd01f`.
- Current `main` Contents API returned 404 for:
  - `src/humanity_os/agent_plan_execution.py`
  - `src/humanity_os/agent_plan_dispatch.py`
  - `tests/test_agent_plan_execution.py`
- Candidate PR #616 remains open and draft. Its API metadata reports head `6d6af91aea630d411f0042dfd59f4f73262eca51`; its body separately calls `4b0db3727f23b6f45aef8c1fcb737fb099909266` the exact current head. This head-reference discrepancy needs correction by the PR owner.
- Comparing candidate branch `test/agent-concurrent-outbox-outcome-20261219` with current `main`: 297 commits ahead / 326 behind, diverged; merge base `06dc41a398a76baca41f4ce92dcbc8b97d92e72d`. This is not a safe integration base. The candidate is not part of current `main`.

## Revalidated lifecycle gap in candidate PR #616

Static inspection of candidate `src/humanity_os/agent_plan_execution.py` confirms two connected gaps:

1. `complete_step()` updates the step to `completed`, then computes the execution status only from remaining step statuses. It does not query unresolved `agent_plan_execution_outbox` rows before allowing the execution to become `completed`.
2. `claim_outbox_operation()` selects the oldest row using only `workspace_id = ? AND status = 'pending'`. The selection does not join the parent execution or step, and therefore does not require the parent execution to remain dispatch-eligible or the parent step to remain eligible.

Consequently, a pending outbox row can remain after its parent execution becomes terminal and still satisfy the candidate claim query. This is a control-plane correctness gap, not a claim that any live delivery has occurred.

## Focused reproduction

A minimal in-memory SQLite reproduction used the candidate's exact pending-row selection predicate with a completed parent execution, completed parent step, and pending outbox row. The query still returned the pending operation. This confirms the predicate-level counterexample; it is not execution of the full candidate class, a repository test, a process-race test, or a provider delivery test.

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
- PR #616 is a stale, heavily diverged candidate and has a conflicting head reference in its body versus API metadata. Do not use it as a merge-ready implementation.
- PR #2274's protocol research is merged, but it does not implement the Outbox store, validate a provider's idempotency semantics, or close the lifecycle gap.
- No provider capability, live delivery, production behavior, power-loss durability, or exactly-once guarantee is validated here.

## Scope and validation

- Research note and `BOARD.md` only.
- One minimal SQLite predicate reproduction was run; no repository pytest/Ruff suite, benchmark, full-checkout execution, provider call, live delivery, CI dispatch, or hardware/runtime experiment was performed.
- No production source, tests, schema, workflow, Issue, foreign branch/PR, `main`, deployment, release, or delivery setting was changed.
- Agent 5 does not merge.
