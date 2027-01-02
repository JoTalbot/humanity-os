# Outbox concurrency probes: candidate parity and integration acceptance

Status: research-only static parity audit. This note does not validate current `main`, enable a dispatcher, or establish production delivery guarantees.

## Snapshot and sources

- Current `main` at audit: `ae2160a88dbc14c3f106a1f3d3cc4b224ab4ee52`.
- Candidate implementation: PR [#616](https://github.com/JoTalbot/humanity-os/pull/616), branch `test/agent-concurrent-outbox-outcome-20261219`, inspected HEAD `6d6af91aea630d411f0042dfd59f4f73262eca51`.
- Synthetic lifecycle race probe: PR [#2262](https://github.com/JoTalbot/humanity-os/pull/2262), inspected HEAD `6e4c1361fe00ca1304719ea65e9b63a911e23ebe`.
- Probe-validation follow-up: PR [#2261](https://github.com/JoTalbot/humanity-os/pull/2261), inspected HEAD `2d90cd19aa3a0f8136b9bdfe68dfb79e5940e99d`.
- Prior architecture invariant matrix: PR [#2233](https://github.com/JoTalbot/humanity-os/pull/2233), research item R57.

The candidate implementation and its test module are not present on the audited `main` snapshot: reads of `src/humanity_os/agent_plan_execution.py` and `tests/test_agent_plan_execution.py` on default branch returned 404. Therefore PR #616 evidence remains candidate-only.

## What the synthetic probes actually establish

PR #2262 adds a standalone SQLite state-machine model with independent connections and synchronized thread contenders. It exercises:

1. Claim racing execution cancellation. The probe retains both contender return values, checks that claim success agrees with the final `unknown` versus `cancelled` operation state, verifies claim-token clearing, exact event ordering, terminal parent/step state, and SQLite integrity.
2. Step completion racing a pending operation claim. The model expects completion rejection and a successful claim, then checks the full execution/step/operation snapshot and event sequence.

This closes the earlier probe-level evidence gap where the claim contender result was discarded. The probe is still a synthetic model: one execution, one step, one operation, fixed claim credentials, no lease-expiry/recovery path, no workspace authorization, and no call into `AgentPlanExecutionStore`. Its use of threads and local temporary SQLite files is not process-isolation or target-filesystem evidence.

PR #2261 is a separate probe-validation/concurrency follow-up. Its branch compare against the audited main is ahead-only, but connector check-run/status lookup returned no checks for either #2261 or #2262 at the time of this audit. No exact-head CI PASS is asserted here.

## Candidate implementation parity

The inspected PR #616 implementation uses `BEGIN IMMEDIATE` in the relevant methods, but the transaction boundary alone does not enforce the required cross-table predicates:

- `complete_step()` updates a live leased step to `completed` and recalculates execution status without querying `agent_plan_execution_outbox` for unresolved rows.
- `claim_outbox_operation()` selects the oldest pending row by workspace/status and conditionally changes that row to `claimed`, but does not join the parent execution and step to verify they remain dispatch-eligible.
- `cancel_execution()` and `recover_expired_steps()` already cancel pending rows and convert claimed rows to `unknown`, revoking claim credentials. This is the correct conservative treatment of a possibly in-flight remote effect, but it does not close the independent completion/claim gap.

The candidate test module already covers many adjacent cases, including concurrent claims, claim versus cancellation, claim outcome versus cancellation/recovery, and expiry recovery. The missing implementation-level pair is specifically the pair modeled by PR #2262: completion with unresolved outbox work, and dispatch claim against a terminal or otherwise ineligible parent.

## Required implementation-level acceptance tests

These tests must instantiate the real candidate store and use its persisted schema and APIs. They must not be replaced by another synthetic model.

| Test | Setup and operation | Required durable assertions |
| --- | --- | --- |
| Complete with pending intent | Create a real approved plan/execution, lease a step, enqueue one pending operation, call `complete_step()`. | Completion is rejected; step remains leased; execution remains active; operation remains pending; no `step_completed` event. |
| Complete with multiple operations | Enqueue two operations, resolve one as delivered, leave the other pending, then complete. | Completion is rejected; delivered row remains delivered; pending row remains pending; no completion event. |
| Complete with ambiguous outcome | Enqueue and claim an operation, expire/reconcile it to `unknown`, then attempt successful step completion. | Completion is rejected; operation remains unknown; no implicit replay or success event. |
| Claim after parent terminal | Seed a pending operation, transition its parent execution/step to a terminal or non-dispatchable state through supported store transitions, then call claim. | No claim returned; row remains pending or is explicitly cancelled by the terminal transition; no claim event/token. |
| Claim versus cancellation | Race real `claim_outbox_operation()` against real `cancel_execution()` on independent connections. | Either claim commits first and cancellation converts it to unknown with token cleared, or cancellation commits first and claim returns none. Never a claimed row under a cancelled parent. |
| Multiple-operation cancellation | Create several pending and claimed operations for one execution and cancel it. | Every pending row becomes cancelled; every claimed row becomes unknown; every credential is cleared; exactly one matching audit event per transition. |

For every rejected operation, assert the complete execution, step, outbox, and append-only event snapshots, plus `PRAGMA integrity_check`. Race tests should retain and assert every contender's return value or typed exception, not infer the winner only from final state.

## Required transaction predicates

1. In `complete_step()`, while holding the existing `BEGIN IMMEDIATE`, inspect all outbox rows for the exact execution, step, and workspace. Reject successful completion while any row is `pending`, `claimed`, or `unknown`. A `failed` row must follow an explicit failure/review policy; it must not silently count as successful delivery.
2. In `claim_outbox_operation()`, select only rows whose parent execution and step are in dispatch-eligible states. Repeat those parent-state predicates in the conditional update and require exactly one affected row.
3. Keep state predicates, row mutation, and append-only event insertion in the same write transaction. Do not rely on a pre-transaction eligibility read.
4. Preserve cancellation/recovery semantics: a pending intent may be cancelled before dispatch; a claimed operation whose remote result may be in flight becomes `unknown`, not `cancelled` or automatically retryable.

## Evidence boundaries and decision

- The #2262 probe is useful evidence that the proposed abstract transition rules can be expressed and checked under SQLite writer serialization.
- It is not a test of PR #616's `AgentPlanExecutionStore`; passing it cannot close the candidate implementation gaps above.
- PR #616 is unmerged and candidate-only. No finding here is a defect claim against current `main` or a deployed system.
- Current `main` has no Outbox implementation/test target in the inspected paths. T2 remains blocked.
- No local pytest/Ruff, full-checkout candidate test, multiprocess test, provider call, live delivery, deployment, or release was performed. No production worker, scheduler, adapter, replay, or external side effect was enabled.
