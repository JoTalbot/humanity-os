# Transactional outbox delivery semantics: design and failure-window probe

Status: research-only architecture proposal. No OutboxStore, worker, scheduler, external adapter, or production runtime change is proposed by this note.

## Why this research exists

The current Agent Runtime is an explicit, synchronous one-tool invocation boundary. It has no autonomous scheduler or background queue. Its existing write-capable memory proposal path verifies the live run lease inside SQLite BEGIN IMMEDIATE and commits the proposal, audit event, run completion, and terminal event atomically.

The Agent Runtime lease design already states that future side-effecting tools must use the same transaction/fencing contract or provide an explicit idempotency/compensation strategy. The repository's current main tree has no OutboxStore or agent_plan_execution implementation. T2 remains blocked on missing implementation and test targets. This note supplies a design decision aid; it does not unblock T2 or authorize new side effects.

## Core result

A transactional outbox can make the local state change and the intent to perform a later effect atomic. It cannot make an arbitrary remote side effect exactly-once by itself.

The critical crash window is:

1. Worker sends an effect to a receiver.
2. Receiver commits the effect.
3. Worker crashes before marking the outbox row delivered.
4. The lease expires and another worker retries the row.

The second worker must send again because the sender cannot distinguish "receiver committed, acknowledgement lost" from "receiver never received it". Therefore delivery is at-least-once. Exactly-once effect requires durable idempotency at the receiver, using a stable event ID that survives retries. A local outbox row marked delivered is not proof that the remote effect occurred exactly once.

## Proposed state machine

- pending: durable intent exists and is eligible at available_at.
- leased: one worker owns a time-bounded claim identified by both worker ID and a fresh opaque lease token.
- delivered: receiver accepted the event and the current lease owner committed acknowledgement.
- dead: bounded retry policy exhausted; operator review is required before any replay.

Allowed transitions:

- pending -> leased
- leased -> delivered
- leased -> pending (retry with backoff)
- leased -> dead (retry budget exhausted)
- expired leased -> leased (reclaim with a new token)

No transition from delivered to pending is automatic. Manual replay should create an explicit audited replay decision or a new event ID, not erase delivery history.

## Transaction and concurrency contract

1. The business mutation and outbox insert share one SQLite transaction. If either fails, both roll back.
2. A workspace-scoped dedupe constraint should be unique on (workspace_id, dedupe_key). The same key in a different workspace must not collide.
3. Claim selection and claim update execute under BEGIN IMMEDIATE. The update repeats the eligibility predicate and must affect exactly one row.
4. Each claim gets a new unpredictable lease token. A worker ID alone is not a sufficient fencing token because the same worker may reclaim an event; every reclaim rotates the opaque token.
5. Delivery occurs outside the SQLite write transaction. Holding a database lock across network I/O would turn provider latency into write contention and could stall unrelated local work.
6. Acknowledge, renew, retry, and dead-letter updates require status=leased, matching worker ID, matching token, and an unexpired lease. A stale worker cannot finalize a reclaimed event.
7. Keep attempt count and bounded error class/message metadata. Apply capped exponential backoff with jitter in a real worker; the probe uses deterministic backoff only for reproducibility.
8. The retry budget must also cover worker crashes that happen before a worker can call the retry path. On every claim/reaper pass, atomically move expired leases whose claim-attempt count has reached the limit to dead-letter; otherwise repeated claim-expire-crash cycles can run forever despite a nominal retry budget.
8. If per-aggregate ordering is required, persist an aggregate sequence and claim only the earliest undelivered event for that aggregate. Global FIFO should not be promised by a simple queue ordered by created_at.

## Idempotency and delivery guarantee

- Assign an immutable event ID at enqueue time and pass it to the receiver as its idempotency key on every attempt.
- The receiver must persist the idempotency key atomically with the effect. A cache with a shorter retention period than the retry/replay horizon is insufficient.
- If the receiver has no durable idempotency facility, classify the effect as at-least-once with possible duplicates. For irreversible actions, require a compensating action or explicit owner confirmation; do not claim exactly-once.
- A sender-side unique dedupe key prevents duplicate intent creation, not duplicate remote effects.
- A receiver's idempotency scope must include tenant/workspace or an equivalent authenticated principal boundary; never allow one workspace to collide with another.

## Security and data minimization

- An outbox is a durable queue of authority-bearing work, not merely a transport table. Store the minimum immutable payload needed for dispatch; prefer resource IDs plus content/version digests over copied document bodies or credentials.
- Bind each row to workspace and initiating principal/actor metadata. Apply the current authorization policy before dispatch, and define whether revocation cancels queued work or leaves it reviewable. Do not infer authorization from the fact that an event was once enqueued.
- Keep credentials and bearer tokens out of payloads, audit details, exception text, and retry logs.
- A worker must not gain broader capabilities than the explicitly approved tool that created the intent. The outbox must not become a generic shell/network executor or bypass the current tool allowlist.
- Define retention, deletion, export/import, and dead-letter inspection policy before storing user content in queued payloads.

## Operational boundaries

- The current supported coordination boundary is same-host processes sharing one local SQLite database on a filesystem with reliable locking. No multi-host or network-filesystem guarantee follows from this prototype.
- No background scheduler exists in the current Agent Runtime. Adding an outbox would require a separately approved worker lifecycle, startup/shutdown behavior, lease renewal, health reporting, bounded concurrency, and explicit enablement.
- Provider/network adapters, retries of real effects, autonomous plan execution, and automatic replay are out of scope.
- A future implementation must preserve explicit owner initiation and approval for consequential effects.

## Probe and observations

Run:

    python benchmarks/probe_outbox_delivery_semantics.py

The standard-library-only synthetic probe exercises:

- atomic commit of a domain mutation and outbox intent;
- workspace-scoped dedupe;
- two concurrent claimers;
- crash after receiver commit but before sender acknowledgement;
- receiver-side idempotency versus a non-idempotent duplicate;
- stale lease-token fencing, including reclaim by the same worker ID followed by a rejected stale-token acknowledgement;
- delayed retry and bounded dead-letter transition;
- repeated worker crashes before retry/ack and lease-expiry dead-lettering;
- rollback of the domain mutation when outbox dedupe rejects the enqueue.

Observed validation for the fresh-main research head:

- The standalone probe was executed against the checked-in logic in a local Python runtime: all 10 protocol assertions passed.
- The resulting fixture ended with three delivered rows and two dead-letter rows; the receiver idempotency table contained one durable effect while the deliberately non-idempotent sink recorded two delivery effects after the simulated crash/reclaim window.
- The same-worker scenario confirmed that reclaiming with the same worker ID rotates the lease token, rejects acknowledgement from the stale claim object, and accepts acknowledgement from the replacement claim.
- The crash-loop scenario confirmed that two expired claim attempts are consumed even when neither worker calls retry(), and the next poll dead-letters the event.
- Duplicate enqueue rejection rolled back the paired business mutation.
- Exact-head GitHub Actions CI run #51763889371 completed SUCCESS on commit 8fd2647451a3d0418c232399ef2e5e8b1ed0b78b. Its quality job passed lint, JavaScript syntax, repository tests, dependency audit, wheel/source-distribution build and verification, clean-install smoke tests, and automated WCAG 2.2 A/AA browser audit.
- Agent 8 submitted COMMENT review #6506362492 on this exact research diff and found no additional actionable correctness defect. This is a static review, not an approval.

These are deterministic synthetic SQLite observations, not production measurements, network delivery tests, multi-process stress results, or proof of a real external adapter's behavior. The concurrency fixture uses threads in one process. GitHub CI validates repository quality and the script's lintability; the 10-assertion standalone probe result above is a separate execution.

## Decision and next gates

Recommendation: retain the current no-background-queue runtime boundary. Treat the outbox as a future optional primitive only when a concrete side-effecting capability has an approved product requirement, receiver idempotency contract, workspace authorization model, retention policy, and operator recovery path.

Before implementation:

1. Identify the first concrete side effect and its owner-approved semantics.
2. Decide whether duplicate delivery is safe and how the receiver durably deduplicates.
3. Specify workspace/principal authorization at enqueue and dispatch time.
4. Specify per-aggregate ordering, retry budget, dead-letter review, manual replay, and retention.
5. Add crash-window, stale-worker, concurrent-claim, rollback, migration, export/import, and workspace-isolation tests.
6. Keep real external delivery disabled until the exact implementation head has focused tests and CI evidence.

This research does not change production behavior, accept T2, complete Agent Runtime autonomy, or approve any external integration.


## References

- SQLite, Transaction Control: BEGIN IMMEDIATE starts a write transaction immediately and can return SQLITE_BUSY when another writer is active. This supports a short claim/update critical section, not holding a write transaction open during network delivery: https://www.sqlite.org/lang_transaction.html
- AWS Prescriptive Guidance, Transactional outbox pattern: describes the dual-write problem, atomic persistence of state plus event intent, duplicate delivery, transaction rollback, and ordering considerations: https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html
- Amazon SQS, at-least-once delivery: standard queues may deliver duplicates and consumers should be idempotent: https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues-at-least-once-delivery.html

These references support general design semantics only. They do not validate the repository prototype, its local SQLite locking assumptions, or any future HUMANITY OS implementation.


## Same-worker reclaim follow-up — 2026-12-25

The probe now reclaims one expired event using the same worker ID, verifies that the lease token changes, rejects acknowledgement with the old claim object while the replacement lease is live, and accepts acknowledgement with the replacement claim. This isolates per-claim fencing from worker identity. This added assertion passed in the 10-assertion standalone execution recorded above.


## Step/outbox lifecycle invariant — 2026-12-25

A separate static inspection of the stacked Agent Plan Execution candidate (PR #616, branch `test/agent-concurrent-outbox-outcome-20261219`; not merged to `main`) exposed a lifecycle invariant that the current duplicate-outcome race test does not cover:

- `enqueue_external_operation()` can create a `pending` outbox row while a plan step is leased.
- `complete_step()` transitions that step to `completed` without checking whether its outbox rows are still `pending`, `claimed`, or `unknown`.
- `claim_outbox_operation()` selects pending rows by workspace/status only; it does not join back to require an eligible parent execution/step state.

Therefore, on this candidate code path, a caller can enqueue an operation, complete its plan step before dispatch, and a dispatcher can subsequently claim the still-pending operation. The plan can report the step (and potentially execution) completed while the associated external effect remains outstanding. This is a static control-flow finding from the unmerged PR branch, not a claim about current `main` or deployed behavior.

Required design decision before accepting the Outbox/plan-execution integration:

1. Define whether a plan step is allowed to complete before all operations it created reach a terminal, reconciled state. Recommended default: no.
2. Make `complete_step()` enforce the invariant transactionally. At minimum, block completion while any associated operation is `pending`, `claimed`, or `unknown`; `unknown` must require explicit reconciliation, not be treated as success. Define whether `failed` blocks completion or moves the step to a failed/review state.
3. Make `claim_outbox_operation()` enforce parent execution/step eligibility in the same `BEGIN IMMEDIATE` transaction, so a stale or terminal step cannot create new dispatch work. If dispatch-after-step-completion is intentionally desired, document that as a distinct workflow state rather than calling the step complete.
4. Add regressions for enqueue -> premature complete -> claim, plus cancellation/recovery races and the permitted terminal outcomes. Assert both durable state and append-only event history.

This gap is independent of the duplicate-callback race covered by the current test: that test proves only that two concurrent `record_outbox_outcome(..., outcome="delivered")` calls using one claim cannot both commit. It does not prove that dispatch eligibility and plan-step completion are coordinated. No code in PR #616 or any other agent branch was changed by this research note.
