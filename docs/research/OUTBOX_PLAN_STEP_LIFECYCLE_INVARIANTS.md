# Agent Plan Execution / Outbox lifecycle invariants

Status: research-only architecture finding against the unmerged candidate PR #616. This document does not describe current `main`, a deployed system, or an enabled delivery worker.

## Scope and source evidence

Reviewed the current PR #616 diff for `src/humanity_os/agent_plan_execution.py` on branch `test/agent-concurrent-outbox-outcome-20261219` (PR head observed during this batch: `6d6af91aea630d411f0042dfd59f4f73262eca51`). The candidate is an unmerged stacked branch. The research-only Transactional Outbox probe is tracked separately in PR #2230; it does not implement this candidate store.

Relevant candidate methods:

- `enqueue_external_operation()` requires a live step lease and atomically inserts a `pending` operation with its append-only enqueue event.
- `complete_step()` checks the live step lease and parent execution state, then marks the step completed. It does not inspect associated outbox operation states.
- `claim_outbox_operation()` expires stale claims to `unknown`, then selects the oldest `pending` operation by workspace/status. Its selection does not join the parent execution and step to verify that they remain dispatch-eligible.
- `cancel_execution()` cancels pending operations and converts claimed operations to `unknown` before cancelling unfinished steps.
- `recover_expired_steps()` marks an expired step and execution failed, cancels pending operations, and converts claimed operations to `unknown`.

The last two paths already recognize that an in-flight remote effect cannot safely be called cancelled: `unknown` is the correct reconciliation state when a claim may have reached a receiver. They do not close the independent completion/claim eligibility gap.

## Invariant

A plan step must not become `completed` while any operation it created is unresolved. A dispatcher must not claim an operation unless its parent execution and step are in an explicitly dispatch-eligible state. Both decisions must be serialized with the operation transition in the same SQLite write-transaction boundary.

Recommended conservative policy:

| Outbox state | May step complete successfully? | May dispatcher claim? | Required handling |
| --- | --- | --- | --- |
| `pending` | No | Only while parent execution is active and parent step is leased | Keep step open; claim under parent-state predicate |
| `claimed` | No | Already claimed; no second claim | Wait for outcome or lease recovery |
| `unknown` | No | No | Owner reconciliation required; never silently retry |
| `delivered` | Yes, subject to all other step checks | No | Terminal success |
| `failed` | No as successful completion | No | Fail/review step or explicit owner decision |
| `cancelled` | Only if cancellation is an explicitly valid terminal outcome for that step | No | Preserve cancellation audit and reason |

This policy intentionally does not equate `failed`, `unknown`, or `cancelled` with successful delivery. A product contract may choose a different terminal policy, but it must be explicit and tested.

## Required transaction guards

1. In `complete_step()`, while holding `BEGIN IMMEDIATE`, query all operations for the exact `(execution_id, step_index, workspace_id)`. Reject successful completion if any row is `pending`, `claimed`, or `unknown`. Treat `failed` as a failed/review outcome, not success. Do not rely on a pre-transaction read.
2. In `claim_outbox_operation()`, select only rows whose parent execution is in the dispatch-enabled state and whose parent step is still leased/dispatch-enabled. Repeat the same predicates in the conditional UPDATE and require exactly one affected row. Keep claim selection and update inside the existing `BEGIN IMMEDIATE` transaction.
3. Preserve the current cancellation/recovery rule: pending work can be cancelled atomically; a claimed operation whose remote result may be in flight becomes `unknown`, with credentials revoked. Never report a remote operation as cancelled merely because the local execution was cancelled.
4. Make execution-level completion derive from all step and outbox terminal states, rather than only the absence of non-completed steps.

## Regression matrix for the candidate owner

| Scenario | Expected durable result |
| --- | --- |
| Enqueue one operation, then call `complete_step()` before dispatch | Completion rejected; step remains leased; operation remains pending; no completion event |
| Enqueue two operations, deliver one, leave one pending, then complete | Completion rejected; delivered row stays delivered; pending row stays pending |
| Deliver all operations, then complete | Step and execution may complete; exactly one completion event |
| Cancel execution while operation is pending | Operation becomes cancelled; step/execution become cancelled; no claim is possible |
| Cancel execution while operation is claimed | Operation becomes unknown; claim credentials are revoked; no false claim of remote cancellation |
| Expire step lease while operation is pending | Recovery fails the step/execution and cancels pending intent in one transaction |
| Expire step lease while operation is claimed | Recovery fails the step/execution and converts the operation to unknown |
| Race claim against cancellation/recovery | SQLite serialization yields either a valid claim followed by unknown, or cancellation/recovery first and no claim; never a new claim under a terminal parent |
| Race completion against claim for a pending operation | Completion cannot commit while pending; claim cannot proceed after parent is terminal; no completed-step/pending-operation state |

For every rejected transition, assert full snapshots of execution, step, outbox rows, and append-only event history. Assert no duplicate or missing audit events and run `PRAGMA integrity_check`.

## Separation from existing concurrency coverage

PR #616's outcome-race test starts after an operation has already been enqueued and claimed. It races two calls to `record_outbox_outcome(..., outcome="delivered")` with identical live claim credentials and asserts exactly one callback commits. That is useful duplicate-finalization coverage, but it does not exercise whether the step can complete while work is pending or whether a terminal parent can still be claimed.

The synthetic probe in PR #2230 studies local SQLite outbox delivery semantics, claim-token fencing, crash windows, receiver idempotency, and bounded dead-letter behavior. It is not a substitute for integration tests against the candidate `AgentPlanExecutionStore`.

## Decision and safety boundary

Recommendation: retain this as an integration blocker for any future plan-execution/outbox delivery enablement. Do not enable a worker, scheduler, provider adapter, automatic replay, or external side effects on the strength of either the synthetic probe or the unmerged candidate tests.

This is a static review/research artifact only. No source code, tests, schema, runtime, workflow, Issue state, access setting, or other agent branch was changed. No local pytest/Ruff run or live external delivery was performed. It does not establish a defect in current `main` or production.
