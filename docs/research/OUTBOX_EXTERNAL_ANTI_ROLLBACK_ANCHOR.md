# Outbox external anti-rollback anchor — protocol research

Status: design recommendation / not implemented

Decision: implement

## Problem

The SQLite attempt journal atomically stores signed attempt rows, the attempt
count, and the chain head. It detects partial truncation and inconsistent
rewrites, but it cannot detect a coordinated rollback of the entire database:
an attacker or restore procedure can replace the rows, count, and head with an
older mutually consistent snapshot. The journal's HMAC key does not solve this
if the attacker can restore the whole database while the same key remains
available to the verifier.

A second SQLite file, WAL database, or backup on the same host is not an
independent anti-rollback anchor merely because it is a separate path. It may
share the same administrator, snapshot, filesystem, backup, restore, or
storage failure domain.

## Required anchor contract

A production candidate needs an authority outside the journal's rollback
domain. Its minimum per-operation state is:

- immutable operation identity: operation ID, idempotency-key fingerprint,
  and exact scope fingerprint;
- monotonic sequence number;
- current authenticated attempt-chain head;
- an authority-issued version / generation;
- retention and identity metadata sufficient to prevent accidental reuse.

The anchor must provide an atomic compare-and-advance operation:

`advance(operation, expected_generation, expected_count, expected_head,
new_count, new_head, request_id)`

It succeeds only if the stored generation/count/head exactly match the
expected tuple, and the new count is exactly the old count plus one. The
operation must be idempotent for a stable `request_id`: a retry after a lost
response returns the original outcome rather than advancing twice. The
authority must reject lower generations, count regression, identity changes,
and competing updates from stale writers.

A read must return an authenticated, current tuple. The trust claim depends on
the authority's actual implementation: durable monotonic storage, access
control that prevents the journal writer from restoring or rewriting anchor
state, authenticated transport, key custody, backup/restore semantics, and
auditable administrative operations. A remote service, TPM-backed monotonic
primitive, or consensus-backed append-only service are candidate classes, not
interchangeable guarantees. Each requires platform-specific validation.

## Safe write ordering

The caller must not start transport until both the local journal and external
anchor agree on the same attempt.

1. Under the local SQLite writer lock, allocate the next index, sign the
   attempt, and commit the immutable row plus count/head as a *prepared,
   send-may-have-started* record.
2. Call anchor compare-and-advance from the previously verified tuple to the
   new count/head. Include a stable request ID derived from the operation and
   attempt index. Do not treat timeout as failure: read/query the same request
   ID or retry idempotently until its outcome is known.
3. Persist a local anchor-confirmed marker only after the anchor response is
   verified. Re-read the local history and anchor tuple and require exact
   identity/count/head equality.
4. Only then may transport begin. The durable attempt marker remains
   conservative: after a crash it means the send may have started, even if the
   crash happened immediately before the first byte was sent.
5. Before allocating another attempt, reconcile the previous attempt using the
   same idempotency key and the provider's reviewed evidence contract. Do not
   interpret an anchor acknowledgement as proof of delivery or non-delivery.

The local prepared record is committed before anchor advancement so a crash
cannot leave an anchor pointing to an attempt that was never durably recorded
locally. Transport is after both stores agree, so an unanchored local record
cannot authorize a send.

## Crash and recovery matrix

| Failure point | Local journal | External anchor | Recovery rule |
| --- | --- | --- | --- |
| Before local commit | old tuple | old tuple | No send was permitted; retry preparation. |
| After local commit, before anchor CAS | new prepared tuple | old tuple | No send was permitted. Verify local chain, then retry the same CAS request. |
| Anchor CAS committed, response lost | new prepared tuple | new tuple | Query/retry the same request ID; never issue a second increment. |
| After anchor advance, before local confirmation | new prepared tuple | new tuple | Verify exact equality and persist confirmation; still no send occurred. |
| After local confirmation, before send | new confirmed tuple | new tuple | Treat send as possibly started; reconcile provider before any new attempt. |
| During/after transport | new confirmed tuple | new tuple | Outcome may be ambiguous; use same-key provider reconciliation. |
| Local DB restored behind anchor | old/missing tuple | newer tuple | Fail closed. Do not lower anchor or infer a missing attempt. |
| Anchor unavailable or identity mismatch | any | unknown/mismatch | Fail closed; no transport and no negative-finality decision. |
| Anchor itself rolled back or compromised | apparently matching old tuple | apparently matching old tuple | Not detectable by this protocol alone; this is an explicit trust assumption and requires external audit / stronger hardware or quorum guarantees. |

## Important non-guarantees

- The anchor proves monotonic evidence state only within its own trust model.
  It does not prove that a provider received bytes, committed a side effect, or
  retained a receipt.
- A local prepared record plus anchor advancement is deliberately conservative:
  it may record an attempt that was never transmitted.
- The anchor cannot make a weak provider negative lookup authoritative. The
  provider must still supply authenticated, same-key, same-scope evidence with
  bounded commit delay, replication lag, retention, and clock uncertainty.
- An anchor outage reduces availability. The safe behavior is to stop before
  transport, not to bypass the anchor.
- Key rotation, operation deletion, retention expiry, disaster recovery, and
  cross-region failover need explicit monotonic migration protocols. Restoring
  an old anchor backup must never silently lower a generation.

## Acceptance experiments before implementation

1. Build a deterministic fake anchor with CAS, monotonic generations,
   idempotent request IDs, lost-response simulation, and competing writers.
2. Fault-inject every row in the crash matrix; assert that transport is never
   enabled unless local and anchor tuples agree.
3. Restore the local database to an older snapshot and assert fail-closed
   behavior against a newer anchor.
4. Simulate anchor timeout after commit and prove idempotent retry cannot
   increment twice.
5. Test identity/scope substitution, stale generation, duplicate request ID
   with altered payload, key rotation, and anchor retention expiry.
6. Validate the chosen real anchor's persistence, access-control, backup,
   restore, quorum/TPM and operational-audit guarantees independently.

## Decision

Implement the anchor protocol only as a separate research prototype after the
owner selects a concrete anchor trust domain and failure model. Do not add a
second local database and call it anti-rollback protection. Do not connect this
design to production dispatch, retry scheduling, or public APIs. Issue #3039
remains open until the external anchor and provider evidence contracts are
reviewed and tested against a durable fake receiver and the real persistence
boundary.
