# T2 Transactional Outbox: implementation sequence and acceptance blueprint

Status: research-only architecture plan. This document consolidates the current-main gap audit with the existing plan-step lifecycle and capability-revocation contracts. It is not a production implementation, deployment approval, or authorization to send external requests.

## Baseline and evidence

- Current baseline is the merge of Agent 5 PR #2491 into `main`, commit `3f18b3d332e615cd9fb8399104042488d6e44e1d`; its parent includes `65425d54db866d44d3333e609ea3e84b8d71fbdd`.
- PR #2491 (R187) refreshed the current-main audit. The six required production/store/acceptance paths were absent on the audited base: `src/humanity_os/agent_plan_execution.py`, `src/humanity_os/agent_plan_dispatch.py`, `tests/test_agent_plan_execution.py`, `tests/test_outbox.py`, `tests/test_outbox_store.py`, and `tests/test_agent_plan_execution_outcome_race.py`.
- Candidate PR #616 remains open Draft, has 34 changed paths, and compares 297 commits ahead / 408 behind the audited main. Its PR body and API metadata have also reported different head SHAs. It is evidence about a stale candidate, not a safe implementation base.
- Existing research contracts: `OUTBOX_PLAN_STEP_LIFECYCLE_INVARIANTS.md` and `OUTBOX_CAPABILITY_REVOCATION_AND_EVIDENCE_LIFECYCLE.md`. Receiver idempotency and crash-recovery contract was recorded in PR #2274. Synthetic SQLite probes are supporting evidence only.

The findings above do not establish that a production dispatcher exists, that any provider is configured, or that external delivery is enabled.

## Core invariants that must be implemented together

1. **Atomic intent creation:** a plan step's durable intent and its append-only event commit in the same database transaction as the parent state/lease check.
2. **Parent eligibility:** a claim is possible only while the exact parent execution and step remain dispatch-eligible. Check the predicate in the serialized transaction and in the conditional update; require exactly one affected row.
3. **No false completion:** a step cannot complete successfully while any child operation is pending, claimed, or unknown. A failed operation cannot be silently treated as successful delivery.
4. **Single attempt ownership:** each claim creates one durable attempt identity and fences stale workers with an unguessable claim token / version. Duplicate outcome writes must be idempotent or rejected without duplicate events.
5. **Ambiguity is not retryability:** after a request may have crossed the process/network boundary, timeout, crash, or lease expiry transitions the operation to `unknown`. Do not automatically replay it.
6. **Stable receiver identity:** the operation ID, operation version, idempotency key, and payload digest remain stable across reconciliation and any explicitly permitted retry. A retry must not mint a new logical operation.
7. **Revocation fences future sends:** evidence/approval expiry or revocation blocks new claims atomically. It cannot prove that an already in-flight remote request had no effect. A late result may reconcile only the original attempt.
8. **Audit atomicity:** every accepted state transition and its event commit together. A rejected claim/completion leaves no token, attempt, dispatch event, or partial audit record.
9. **No network inside DB transactions:** commit the claim and authorization snapshot, then make the network call outside the transaction. Persist the authenticated outcome in a separate transaction.
10. **Fail closed:** unknown provider semantics, missing approval, stale capability evidence, scope mismatch, uncertain clock, or incomplete receiver idempotency means no dispatch.

## Recommended implementation sequence

### Slice A — persistence and transition model (no dispatcher)

- Add the smallest production schema/store surface for operations, attempts, and append-only events, with explicit workspace and parent execution/step foreign-key or equivalent consistency checks.
- Define allowed state transitions centrally. Reject unknown states and illegal transitions rather than normalizing them.
- Persist immutable operation version, idempotency key, payload digest, creation timestamp, retry deadline, and parent identity.
- Keep provider credentials and raw secrets out of operation/event payloads. Store only references to separately controlled secret material.
- Add migration rollback/upgrade tests and SQLite integrity assertions.

**Exit gate:** unit tests prove schema constraints, transition rejection, immutable identity, event atomicity, and workspace isolation. No worker or provider module is started.

### Slice B — transactionally fenced claims and parent lifecycle

- Implement claim selection and conditional update under one `BEGIN IMMEDIATE` transaction.
- Re-check parent execution state, parent step state, lease owner/token/expiry, capability revision, revocation sequence, and retry deadline inside that transaction.
- Ensure step completion and operation claim serialize against each other. A completed parent can never acquire a new claim.
- On parent cancellation/recovery, cancel only operations proven not to have been sent. Claimed/possibly-sent operations become `unknown`, not `cancelled`.

**Exit gate:** independent-connection/process races for claim-vs-cancel, claim-vs-recovery, claim-vs-complete, duplicate claim, and duplicate outcome. Assert all final execution, step, operation, attempt, and event snapshots, not only returned exceptions.

### Slice C — crash windows and reconciliation (still no live provider)

Exercise the full boundary around a simulated receiver:

| Failure window | Required durable result | Automatic retry |
| --- | --- | --- |
| Before claim transaction commits | No claim or attempt | Eligible for a later fresh claim |
| After claim commit, before send is provably started | Revoke/fence claim; record safe not-sent evidence | Only if not-sent is definitive |
| Request may have been sent, response absent | `unknown`, original attempt retained | No |
| Receiver committed, client crashed before outcome commit | `unknown` until receiver lookup/reconciliation | No blind replay |
| Authenticated success for original attempt arrives late | `delivered` for that same attempt | No |
| Authenticated definitive rejection arrives late | `failed` for that same attempt | No |
| Outcome belongs to stale/wrong attempt or scope | Reject and audit; durable operation unchanged | No |
| Revocation commits before claim | No claim/token/attempt/dispatch event | No |

**Exit gate:** deterministic fault injection at every boundary, same-attempt late-result reconciliation, stable idempotency identity, and proof that no ambiguous case becomes pending automatically.

### Slice D — capability and provider contract (sandbox only, separately authorized)

- Require immutable capability evidence and an explicit owner approval tied to exact evidence revision/digest, account, region, endpoint, side-effect type, and validity interval.
- Revalidate exact runtime scope immediately before each claim. Persist the authorization revision IDs and revocation sequence used by the claim.
- Add provider-specific sandbox tests for idempotency retention, lookup/reconciliation, definitive vs ambiguous errors, and rate-limit semantics.
- Do not infer retry safety from HTTP status alone. Provider-specific semantics must be documented and tested.

**Exit gate:** independent security review plus owner approval of the provider/account/region/side-effect scope. This document grants neither.

### Slice E — operational dispatch (not part of this research authorization)

Only after Slices A–D pass and separate owner authorization: implement a disabled-by-default worker, bounded concurrency, lease renewal, shutdown fencing, observability, and operator-controlled reconciliation. Keep replay/manual redrive disabled until an explicit policy and acceptance suite exist. No automatic replay of `unknown`.

## Minimum acceptance matrix

| Area | Required cases |
| --- | --- |
| Isolation | Cross-workspace read/claim/outcome rejected; no identifier probing |
| Parent lifecycle | Pending operation blocks completion; terminal parent blocks claim; cancellation/recovery serializes with claim |
| Leases | Expired/reassigned lease rejected; stale worker cannot write outcome |
| Concurrency | Two claimers yield one attempt; duplicate outcome yields one terminal event |
| Crash recovery | Crash before send vs after possible send distinguished; ambiguous state stays unknown |
| Idempotency | Same logical operation retains key/version/digest; receiver duplicate returns same logical result |
| Revocation | Revoke-before-claim blocks claim; revoke-after-claim fences future attempts; late original outcome reconciles only original attempt |
| Audit | State/event atomicity, append-only ordering, no event for rejected transitions |
| Resource bounds | Bounded claim batch, bounded retry scan, bounded event reads, explicit lock/busy timeout behavior |
| Upgrade | Existing DB migration, restart recovery, and rollback/compatibility behavior tested |

For every negative case, assert absence of partial rows and events. For every positive transition, assert the complete before/after snapshot. Run races against the real store with independent connections/processes, not only an in-memory state machine.

## Explicit non-goals and release boundary

- No production source, schema, API, workflow, worker, scheduler, provider adapter, credentials, or delivery setting is changed by this research plan.
- No provider calls, external messages, replay, deployment, or release are performed.
- Synthetic SQLite probes and generic repository CI do not constitute production Outbox acceptance.
- PR #616 must not be revived or merged as-is. Any implementation should start from a fresh `main` branch in a separately authorized, narrowly scoped change.
- T2 remains **BLOCKED** until real-store acceptance, independent review, provider-specific sandbox evidence, and explicit owner authorization are all complete.
