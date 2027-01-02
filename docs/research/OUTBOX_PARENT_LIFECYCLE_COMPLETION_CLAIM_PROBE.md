# Outbox parent lifecycle: independent-process completion/claim probe

Status: research-only synthetic SQLite prototype. This is not the HUMANITY OS production store and does not authorize dispatch.

## Why this probe exists

The T2 blueprint requires two predicates to be enforced inside serialized write transactions:

- a step cannot complete successfully while one of its Outbox operations is unresolved;
- a dispatcher cannot claim a pending operation after its parent execution or step is no longer dispatch-eligible.

The existing `probe_outbox_sqlite_linearization.py` focuses on claim-versus-capability-revocation. This companion probe isolates the parent-lifecycle boundary and runs the completion/claim contenders in separate OS processes with independent SQLite connections.

## Model and transaction boundaries

`benchmarks/probe_outbox_parent_lifecycle.py` creates a disposable database with four tables: execution, step, operation, and append-only event.

- `claim()` starts `BEGIN IMMEDIATE`, selects a pending operation joined to an active execution and leased step, repeats those parent predicates in the conditional update, checks that exactly one row changed, appends the claim event, and commits.
- `complete_step()` starts `BEGIN IMMEDIATE`, verifies the exact parent state, rejects when any operation is `pending`, `claimed`, or `unknown`, rejects `failed` rather than silently treating it as success, and only then completes the step/execution and appends its event.
- The snapshot records execution, step, every operation, ordered events, and `PRAGMA integrity_check`.
- The race uses two separate processes and independent SQLite connections, synchronized by a process event. Child cleanup is bounded and attempts terminate then kill if necessary.

The probe deliberately has no provider, network request, worker, scheduler, credentials, workspace authorization, or production schema dependency.

## Executed results

Command:

```sh
python benchmarks/probe_outbox_parent_lifecycle.py --rounds 100
```

Observed output on the local Python 3.13 / SQLite environment:

```text
pending operation -> completion rejected
claimed + pending operations -> completion rejected
all operations delivered -> step and execution complete
terminal parent -> claim rejected, operation unchanged
independent-process race: {'rounds': 100, 'claim_wins': 100, 'completion_wins': 0}
```

Interpretation:

1. Completion is rejected while pending intent exists.
2. Completion remains rejected when one operation is claimed and another remains pending.
3. Once all operations are marked delivered in the fixture, step and execution completion are permitted.
4. A pending operation under an already terminal parent is not claimable and remains unchanged.
5. In 100 synchronized process races, the claim transaction committed and the completion transaction rejected every time. This is expected because completion is not eligible in either serialized order while the operation remains pending: if completion acquires the writer lock first, it must reject; if claim wins first, completion must observe the claimed row and reject.

The 100/100 result is a single-host observation, not a probability estimate or proof across filesystems, SQLite builds, process start methods, or production load. The probe checks integrity after every race, but it is not a substitute for repeated target-host stress testing.

## What this does and does not establish

Established for this disposable model: the specified SQL predicates and `BEGIN IMMEDIATE` transaction shape preserve the parent/operation invariant in the tested process races and ordered cases.

Not established: correctness of any HUMANITY OS production class; actual `AgentPlanExecutionStore` behavior; lease expiry/recovery; cancellation races; workspace isolation; event idempotency under retries; provider-specific idempotency; crash/power-loss durability; WAL checkpoint behavior; external delivery; or exactly-once effects.

The probe manually marks fixture operations delivered to exercise the permitted completion path. It does not implement an outcome API or authenticate a receiver result.

## Next implementation acceptance gate

A future, separately authorized production implementation must port these invariants into the real store and test them against its actual schema and APIs:

- completion versus pending, claimed, unknown, and failed operation states;
- claim versus terminal execution/step transitions;
- claim versus cancellation and lease recovery;
- multiple operations per step and exact workspace scoping;
- full durable snapshots and append-only event assertions for both contenders;
- independent processes/connections on the target filesystem, followed by exact-head CI and independent review.

Do not revive stale PR #616 on the strength of this probe. Keep T2 blocked; no automatic replay, provider call, worker enablement, or external delivery is authorized.

## Scope

Only this benchmark and the Agent 5 research status in `BOARD.md` are changed in this batch. No production source, schema, API, tests, workflow, runtime, credential, provider, delivery setting, deployment, release, or `main` was changed. Agent 5 does not merge.
