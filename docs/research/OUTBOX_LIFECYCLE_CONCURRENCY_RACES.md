# Outbox lifecycle concurrency probe

Status: research-only synthetic SQLite model. This is not the HUMANITY OS Outbox implementation and does not validate the unmerged candidate PR #616, current `main`, a deployed worker, or an external provider.

## Question

Can transaction serialization preserve the parent/child lifecycle invariants when an Outbox claim races with execution cancellation, or when step completion races with a pending operation claim?

The existing lifecycle model describes the required state predicates, but sequential transitions do not exercise competing transactions. This prototype adds two independent-connection contenders synchronized at a start barrier. Each contender uses its own SQLite connection and `BEGIN IMMEDIATE`.

## Scenarios

1. **Claim versus cancellation.** If cancellation obtains the write reservation first, the pending operation becomes `cancelled` and the claim predicate must reject it. If claim wins first, cancellation must convert the claimed operation to `unknown`, clear its claim token, and cancel the parent. A claimed remote effect is not reported as cancelled.
2. **Step completion versus claim.** A pending operation must make successful step completion fail, regardless of which contender obtains the write reservation first. The claim may then proceed while the parent is still active, leaving the step leased and operation claimed.

Every trial retains both contender results and checks that the claim return value matches the terminal operation state. It also checks the exact append-only event sequence: claim-first must emit `claimed`, then `cancel_reconciled_unknown`; cancel-first must emit only `cancel_reconciled_cancelled`. The completion race checks the full parent/step/operation snapshot, claim token, and event sequence. Each trial also checks `PRAGMA integrity_check`. The script does not require both legal cancellation orderings to appear in a finite run.
Every cancellation trial retains the claim contender's boolean result and checks it against the terminal operation state, cleared claim token, and ordered event sequence. A claim result of `true` must produce `unknown` plus `claimed` → `cancel_reconciled_unknown`; `false` must produce `cancelled` plus `cancel_reconciled_cancelled`. This prevents an always-failing claim implementation from passing as a claim-first trial. The completion/claim scenario also checks its exact event sequence. Each trial checks the terminal snapshot and `PRAGMA integrity_check`; it does not require both cancellation orderings to appear in a finite run.

## Run

```bash
python benchmarks/probe_outbox_lifecycle_races.py --trials 100
```

Use a larger trial count (for example, `--trials 1000`) when collecting repeatability evidence. Each trial uses fresh temporary database files. The model intentionally uses threads with separate SQLite connections: it exercises SQLite writer-lock serialization, but it is not a process-isolation or target-filesystem test.

## Invariants checked

- A cancelled execution is not left with a pending or claimed operation.
- If cancellation follows a claim, the operation becomes `unknown` and the claim token is cleared.
- A pending operation blocks successful step completion.
- A claimed operation remains attached to a leased step and running execution in the completion/claim scenario.
<<<<<<< HEAD
- The claim contender's boolean result agrees with `cancelled` versus `unknown` terminal state.
- Event ordering matches the winning transaction and cancellation reconciliation.
- The completion/claim race preserves the running parent, leased step, claim token, and single `claimed` event.
- SQLite integrity remains `ok` after each scenario.

=======
- SQLite integrity remains `ok` after each scenario.



## Local synthetic execution (2026-12-25)

A source-equivalent local copy of the corrected probe was executed in an isolated Linux container with Python 3.13 and SQLite 3.46.1:

- 100 cancellation-vs-claim trials completed: 57 cancel-first outcomes (cancelled, no token, cancel_reconciled_cancelled) and 43 claim-first outcomes (unknown, no token, claimed then cancel_reconciled_unknown).
- 100 completion-vs-claim trials completed: all 100 rejected completion and left the step leased with the operation claimed.
- Every trial passed PRAGMA integrity_check; the checked snapshots matched the contender return values and ordered events.

This validates the synthetic model's two legal transaction orderings on this local temporary filesystem only. It is not execution against the repository's production Outbox, candidate PR #616, a multiprocess topology, or a deployment filesystem. No production inference follows. Exact-head CI remains a separate gate.

>>>>>>> refs/remotes/origin/agent-5/research-outbox-concurrency-ci-fix-20261225
## Interpretation and limits

The prototype can expose errors in this small state machine and provide repeatable concurrency scaffolding. It cannot establish that the candidate store uses the same SQL predicates, transaction boundaries, event semantics, lease rules, or schema. It does not model multiple processes, crashes, remote delivery, receiver idempotency, retries, dead-letter policy, power loss, or production workload distributions.

A green repository CI run would establish code-quality checks only. It would not establish empirical race coverage unless this script is explicitly executed and its output retained. Before any implementation decision, the same scenarios must be ported to tests against the actual candidate implementation, with assertions over the complete execution, step, operation, and append-only event snapshots.

No production code, schema, worker, scheduler, provider adapter, runtime, external side effect, or deployment is changed. T2 remains blocked until the implementation and real integration tests exist on the appropriate source branch.
