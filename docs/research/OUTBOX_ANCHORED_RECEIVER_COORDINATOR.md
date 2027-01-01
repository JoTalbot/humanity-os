# Anchored receiver coordinator — cross-store crash-window research

Decision: implement as a research-only composition of existing prototypes.

## Scope

`outbox_anchored_receiver_coordinator.py` composes three existing fixtures:

- `SQLiteAttemptJournal`: authenticated local attempt history and durable
  count/head;
- `InMemoryMonotonicAnchor`: abstract monotonic compare-and-advance authority;
- `SQLiteFakeReceiver`: transactional receiver-side idempotency and synthetic
  effect ledger.

It is intentionally limited to one operation and one attempt. A later attempt
must not be allocated until a provider-specific reconciliation policy has
resolved the previous ambiguous outcome. The coordinator is not wired to
production dispatch, retry scheduling, APIs, or schemas.

## Enforced ordering

1. Verify the local signed history and the anchor's operation/key/scope
   identity.
2. Commit an HMAC-authenticated canonical SHA-256 request binding in the local journal. Include the same digest in the signed attempt record, so its chain head (and the anchor's monotonic tuple) commits to the exact request body; a resumed call with a different request fails closed.
3. Commit the signed local attempt record and count/head.
4. Advance the anchor from the exact previous generation/count/head using the
   stable request ID `<operation_id>:<attempt_index>`.
5. Verify the returned anchor tuple exactly matches the local history.
6. Persist a local anchor-confirmation marker.
7. Only then call the fake receiver with the persisted idempotency key.
8. On repeated invocation, reuse the same attempt and receiver identity; do not
   allocate a new attempt.

The local prepared record is conservative: it means the send may have started,
not that transport bytes were emitted. The anchor confirms monotonic evidence
state only; it does not prove receiver delivery or non-delivery.

## Fault-injection coverage

The regression suite injects process-like exceptions at each coordinator
boundary:

| Failure point | Durable state expected | Recovery behavior |
| --- | --- | --- |
| After local prepare | local record ahead of anchor | Retry the same CAS request |
| After anchor advance | local record and anchor agree | Verify tuple, persist local confirmation |
| After local confirmation | both stores agree; receiver untouched | Reuse the same attempt and call receiver |
| Before receiver call | both stores agree; receiver untouched | Reuse the same attempt and call receiver |
| After receiver commit | receiver effect committed, ACK may be lost | Same-key retry returns the original effect |

Additional regressions verify that a local database rollback behind a newer
anchor fails closed without calling the receiver. The coordinator also commits
a canonical request digest before preparing the attempt; a changed request is
rejected after every injected pre-send crash, before the receiver can create an
effect. The fake receiver independently checks the same canonical payload on
its idempotency key.

These are deterministic exception/fault-injection tests, not a proof of
machine power-loss behavior or real network delivery. The anchor object remains
in memory and therefore does not survive process restart in this prototype;
tests model a surviving abstract authority by retaining the same object across
coordinator reconstruction.

## Explicit limitations and next gates

- The anchor is not durable, remotely administered, or an independent failure
  domain. It cannot certify anti-rollback against its own rollback/compromise.
- The journal and fake receiver use local SQLite. WAL plus synchronous=FULL is
  a test profile, not storage-controller or power-loss certification.
- The fake receiver models a provider's idempotency behavior; no actual
  provider's scope, retention, lookup consistency, commit delay, or receipt
  semantics are established.
- Only one attempt is supported. Multi-attempt recovery must preserve the same
  idempotency key and reconcile the provider before appending another attempt.
- Key rotation, anchor outage, authority backup/restore, retention expiry,
  concurrent coordinators, and real VFS/network fault behavior remain separate
  acceptance work.

Issue #3039 remains open. This prototype provides a cross-store state-machine
experiment only; it does not establish production Outbox readiness, exactly
once delivery, or permission to replay an ambiguous operation.


## Concurrent first-dispatch race (new)

Two coordinators can both read an empty journal and the same generation-zero
anchor before either prepares an attempt. Without an expected-count guard on
the journal append, SQLite serializes the writes but does not make the second
writer reuse the first writer's attempt: it can append attempt index 1 after
the first writer commits index 0. The coordinator's single-attempt check then
fails closed, but the extra immutable record has already poisoned the operation.

The journal now exposes an optional `expected_attempt_count` compare-and-swap
inside the same `BEGIN IMMEDIATE` transaction as the append. The coordinator
uses expected count zero. A losing concurrent coordinator reloads and reuses
the sole committed attempt instead of allocating another one. Both callers use
the same anchor request ID and receiver idempotency identity, so the anchor CAS
and receiver effect remain idempotent.

A deterministic two-thread regression gates both coordinators after they have
read the empty anchor tuple, then releases them to race through journal
preparation. It asserts both dispatches return the same effect, exactly one
attempt is committed, the anchor count is one, and the receiver has one effect.
This validates same-process concurrent coordinators sharing SQLite and the
in-memory anchor model; it is not a multi-host or durable-anchor test.

### Process-level journal CAS probe

A separate four-process regression now opens independent SQLite connections,
synchronizes all writers at a barrier, and races four `append_attempt` calls
against `expected_attempt_count=0`. The expected outcome is exactly one
committed immutable attempt and three explicit `AttemptConflict` results;
the resulting count, sequence, signature chain, and head are reloaded and
verified after all workers exit. This isolates the local SQLite serialization
guarantee from the coordinator's in-process anchor model.

The process-level test does **not** establish multi-host coordinator safety:
the anchor remains in-memory and is not shared between processes. A durable,
independent anchor plus process-distributed coordinator testing remains a
separate acceptance gate.


## Multiple-attempt history across journal restart (Issue #3039 follow-up)

The journal-recovery regression writes two authenticated attempts for one
operation, closes the SQLite connection, reopens the database in a fresh
journal instance, and verifies that the recovered count, ordered records, and
chain head are unchanged. It recomputes negative-lookup finality from the
recovered records rather than a caller-supplied/default attempt count. In the
synthetic fixture, the latest transmission clears its 10-second
commit/visibility horizon while the first transmission remains inside the
60-second receipt-retention window; the classifier returns
`proven_not_applied` for the same persisted idempotency key.

A companion regression deletes one attempt row while leaving the operation
count/head intact. Reopen detects the truncated history (`attempt_count_mismatch`)
and returns no records, so the classifier cannot authorize replay from a
partial chain. These tests establish only local SQLite process-restart
reconstruction and detection of this partial-row-loss shape.

**Important limit:** the operation count/head and attempt rows live in the same
SQLite failure domain. An attacker, restore procedure, or stale backup that
rolls back the rows *and* the count/head together can produce a self-consistent
older history; the local HMAC chain cannot detect rollback if its whole state
is restored. The coordinator's current `InMemoryMonotonicAnchor` also does not
survive a real process restart. Therefore this experiment does not establish
anti-rollback, durable independent anchoring, multi-host recovery, or provider
retry authorization. Production design still needs an independently durable
monotonic authority (or provider reconciliation with equivalent guarantees),
plus fault-injection of backup/restore and key/anchor recovery. The coordinator
continues to reject multi-attempt histories before any receiver call.

### Whole-database stale-backup restore probe

A new regression snapshots the complete journal database before dispatch using
SQLite's online backup API, dispatches once (advancing both the abstract
anchor and fake receiver), then restores the complete pre-attempt database
image. This is deliberately stronger than deleting one attempt row or editing
the count/head columns: the stale image is internally self-consistent and
contains the original operation identity, but no prepared attempt.

After reopening the journal while retaining the newer anchor and receiver,
the coordinator rejects the empty local history as
`anchor_ahead_of_empty_local_history`. A receiver-call spy confirms the
coordinator does not contact the receiver again; the original synthetic effect
remains exactly one. This demonstrates the value of a genuinely independent
surviving monotonic authority against this modeled whole-file rollback.

The test is not a real power-loss, filesystem snapshot, remote-anchor, or
multi-host durability test. The anchor is still an in-memory object retained
by the test, and the receiver remains local SQLite. If the anchor is restored
from the same stale backup or is itself rolled back, this protection does not
hold. A production design must put the monotonic state in an independently
administered durable failure domain and test its own backup/restore and
recovery procedures.


## External-anchor implementation research (design candidates, not selected)

The stale-backup experiment narrows the required property: the anchor must be
outside the journal's restore/rollback failure domain, and its read/update
semantics must be strong enough that a stale local snapshot cannot pass a
compare-and-advance check.

Two candidate implementation shapes have suitable documented primitives:

1. **Conditional single-item authority.** Store one anchor item per operation
   with the immutable identity, generation, attempt count, chain head, and the
   last idempotent request/result tuple. Advance it with a conditional write
   that succeeds only when the expected generation/count/head still match.
   DynamoDB documents conditional writes as checking against the most recently
   updated item; its guidance recommends conditional updates rather than
   non-idempotent atomic counters when under/over-counting is unacceptable.
   A production adapter would still need strongly consistent reads, stable
   request IDs, idempotent lost-response recovery, access-control isolation,
   and an explicit backup/restore policy.
2. **Transactional authority.** Store the anchor row in a service offering
   serializable read-write transactions. A transaction reads the expected
   tuple, conditionally writes the next tuple and idempotency result, and
   commits atomically. Spanner documents serializable read-write transactions
   as atomic and externally consistent. This is a candidate primitive, not
   proof that a particular deployment's IAM, region, export, restore, or
   operator procedures preserve anti-rollback.

Neither primitive alone proves anti-rollback if an operator can restore the
anchor itself to an older snapshot, if a replica/read path is stale, or if the
same principals can rewrite history. Acceptance must include a distinct
administrative/backup failure domain, strongly consistent recovery reads,
monotonic generation checks, idempotent CAS replay, audit retention, and
fault-injection of anchor backup/restore. If any of those guarantees are
unknown, the coordinator must remain fail-closed and must not dispatch/replay.

References (vendor semantics; not a production endorsement):
- AWS DynamoDB, *Working with items and attributes* — conditional writes and
  atomic-counter caveats: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/WorkingWithItems.html
- AWS DynamoDB, *Read consistency* — strongly consistent read scope and
  limitations: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/HowItWorks.ReadConsistency.html
- Google Cloud Spanner, *Transactions overview* — atomic read-write
  transactions and serializable isolation: https://docs.cloud.google.com/spanner/docs/transactions
- Google Cloud Spanner, *TrueTime and external consistency* — externally
  consistent transaction ordering: https://docs.cloud.google.com/spanner/docs/true-time-external-consistency


## Transmission interval ordering under clock uncertainty

Attempt indexes encode dispatch order, but authenticated timestamp intervals can
still overlap when the clock uncertainty bounds are wider than the gap between
transmissions. Merely checking that each lower endpoint is nondecreasing is not
enough: a later attempt could have a lower bound before the previous attempt's
upper bound. The finality verifier now rejects that ambiguous history as
`attempt_time_interval_overlap`. It requires each later attempt's earliest
possible transmission time to be at or after the previous attempt's latest
possible transmission time. This is intentionally conservative: if the
available clock evidence cannot prove the chain order, the negative lookup
cannot authorize replay. The regression uses ordered lower endpoints with
intersecting intervals to distinguish this case from a plainly reversed chain.


## Lookup interval overlapping a possible transmission

A lookup-time uncertainty interval may overlap an authenticated attempt's
transmission interval. In that case the lower lookup endpoint does not prove
that the attempt had already been sent, so deriving a negative-finality age
would be unsound. The classifier now returns the explicit fail-closed state
`lookup_time_overlaps_attempt_interval` and identifies the affected and later
attempt indexes instead of raising a caller-visible validation exception.
This separates malformed interval input (which remains a ValueError) from a
valid but insufficiently precise observation interval. A regression verifies
that an overlap on the second attempt cannot authorize same-key replay.


## Concurrent coordinator dispatch convergence

A deterministic two-coordinator regression opens independent SQLite journal
and fake-receiver connections against the same local files. Both dispatchers
prepare the same immutable attempt and are synchronized immediately before the
anchor CAS. They therefore race the same stable request ID and identical
expected/next tuple. The in-memory anchor must return the committed result to
the loser as an idempotent request replay; both coordinators then confirm the
same tuple and the receiver's scope/idempotency-key ledger converges on one
effect.

This checks the composed local protocol under concurrent dispatch, rather than
only concurrent operation creation or isolated receiver-key races. It remains
a synthetic single-host SQLite test: it does not establish a distributed
provider's CAS semantics, independent anchor durability, power-loss safety,
or production exactly-once delivery.
