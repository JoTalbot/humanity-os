# Transactional Outbox and plan-step lifecycle invariant

Status: research-only protocol model. This note and its companion probe do not add a production OutboxStore, dispatcher, scheduler, external adapter, or autonomous execution path.

## Finding

A durable outbox intent and its parent plan step must share an explicit lifecycle contract. The candidate Agent Plan Execution stack in PR #616 showed two independent control-flow gaps:

1. `complete_step()` can mark a step completed while associated operations remain pending, claimed, or outcome-unknown.
2. `claim_outbox_operation()` can select pending operations without requiring the parent execution to remain active and the parent step to remain dispatch-eligible.

That permits a terminal-looking plan step to retain undispatched external intent, or permits a dispatcher to claim work after its parent has become terminal. This is evidence from an unmerged candidate branch only, not current `main` or deployed behavior.

## Recommended invariant

A step may transition from `leased` to `completed` only when every operation created by that step is explicitly reconciled to a terminal outcome. Recommended default:

- `delivered`: reconciled success; does not block completion.
- `cancelled`: explicitly reconciled cancellation before dispatch or through a documented provider cancellation contract; does not block completion.
- `pending`, `claimed`, `unknown`, `dead`: block completion.
- `unknown` is not success. It represents an ambiguous remote outcome and requires explicit reconciliation.
- Cancellation before a claim can be explicitly recorded as `cancelled`; cancellation after a claim may race with a remote effect and must remain `unknown` until reconciled.
- `dead` is not success. It requires an explicit owner/operator decision, such as an audited cancellation or a retry/replay that preserves event identity and history.

Claim eligibility must be checked inside the same `BEGIN IMMEDIATE` transaction as the claim update:

- parent execution status is `running`;
- parent step status is `leased` (or another explicitly approved dispatchable state);
- operation status is `pending` and its availability time has arrived;
- the conditional update affects exactly one row.

Step completion must also use `BEGIN IMMEDIATE`, re-check unresolved child operations in that transaction, and update the step only if its execution remains active and the step remains leased. This serializes the claim-vs-complete race: either the claim commits first and completion sees a claimed operation, or completion commits first and the later claim predicate rejects the terminal step.

## Cancellation and ambiguity

Cancellation is not equivalent to a successful delivery. If an operation is still pending and provably undispatched, cancellation may atomically mark it cancelled with an append-only event. If it is already claimed, a remote request may be in flight; cancellation cannot safely assume that no effect occurred. Mark the outcome unknown or retain a cancellation-requested state, block step completion, and reconcile against the receiver/provider. Never silently erase the intent.

## Companion deterministic probe

Run:

```sh
python benchmarks/probe_outbox_step_lifecycle.py
```

The standard-library-only SQLite probe checks:

1. premature step completion is rejected without changing the state/event snapshot;
2. a pending operation can be claimed while its execution is running and step leased;
3. a claimed operation blocks step completion;
4. explicit delivery reconciliation permits completion;
5. a completed parent step cannot be claimed;
6. an unknown outcome blocks completion;
7. a cancelled execution cannot dispatch a pending operation;
8. a dead-letter operation blocks completion until explicit reconciliation;
9. explicit cancellation before claim is a reconciled terminal outcome;
10. cancellation after claim remains unknown and blocks completion.

The probe is a design model, not a substitute for tests against the actual Agent Plan Execution implementation. It does not exercise multi-process contention, network delivery, migrations, workspace isolation, cancellation races against real providers, or production code.

## Required implementation regressions before T2 acceptance

- enqueue -> premature complete -> verify no step transition and no event append;
- enqueue -> claim -> complete -> verify completion denied;
- complete -> claim race with a barrier and two SQLite connections; exactly one legal ordering wins;
- execution cancellation before claim -> claim denied;
- cancellation after claim -> outcome remains ambiguous until explicit reconciliation;
- unknown and dead-letter rows block completion;
- successful delivery and explicit cancellation permit completion;
- parent execution terminal state blocks all new claims;
- assert complete durable row snapshots and append-only event histories after every denied transition;
- retain the existing duplicate callback / stale-claim-token tests independently.

No production implementation or T2 acceptance is implied by passing this probe. External delivery must remain disabled until the implementation, focused tests, review, and exact-head CI are integrated on `main`.
