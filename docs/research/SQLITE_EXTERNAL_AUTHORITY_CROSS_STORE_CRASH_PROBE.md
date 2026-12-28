# Cross-store checkpoint and external-anchor crash probe

## Question

The checkpoint protocol persists local SQLite progress and advances an external
trust anchor in separate durability domains. Which states are observable when
the writer process exits between those commits, and why can no ordering make
the two stores one atomic transaction?

## Probe

`tests/test_quota_checkpoint_external_authority_crash_probe.py` creates two
independent SQLite files:

- a local checkpoint containing sequence, cursor, and operation ID;
- an authority stand-in containing sequence, digest, and publication receipt.

A child process uses `os._exit()` to bypass cleanup at five boundaries. The
parent reopens both files, checks the exact durable tuple in each store, and
classifies the state using only the observed local and authority records.

The authority stand-in is intentionally another local SQLite file. It models
independent commit ordering and receipt visibility only; it does not model
network partitions, a remote service's consensus protocol, authenticated CAS,
replication, or failover.

## Crash matrix

| Boundary | Local checkpoint | Authority anchor | Recovery classification |
| --- | --- | --- | --- |
| Before local prepare | Previous sequence/cursor; no intent | Previous anchor | Re-verify page |
| After local prepare commit | New checkpoint/cursor + operation-bound intent | Previous anchor | Retry the same CAS and operation ID |
| After authority CAS commit, before response | New checkpoint/cursor + intent | Target anchor + receipt | Read authority receipt and complete idempotently |
| Authority-first negative control | Previous local checkpoint; no intent | Target anchor + receipt | Fail closed: authority is ahead of local evidence |
| Local backup rollback after CAS | Restored old checkpoint; no intent | Target anchor + receipt | Fail closed: authority is ahead of local evidence |

## Findings

1. The local prepare record must commit before external publication. It carries
   the operation ID and exact target so a retry cannot silently invent a new
   operation after an ambiguous response.
2. A crash after prepare but before CAS is recoverable: local evidence is
   durable and the authority is still at the expected predecessor. Retry the
   same compare-and-swap with the same operation ID.
3. A crash after CAS but before the caller receives the response is also
   recoverable only if the authority exposes a durable, authenticated receipt
   for that operation. Recovery must read the authority; a local "success"
   marker is not proof that the CAS committed.
4. Advancing the authority before persisting the local checkpoint/intent can
   leave the trusted anchor ahead of all local evidence. The negative control
   demonstrates this state and requires fail-closed recovery.
5. Restoring an older local backup after authority advancement produces the
   same observed local/authority pair as the unsafe authority-first ordering.
   The two records alone cannot distinguish those causes. Recovery must fail
   closed in either case; diagnosing rollback versus ordering failure requires
   additional trusted backup-generation or operation-history evidence.

## Protocol implications

- Commit the validated checkpoint, cursor, and operation-bound prepare intent
  atomically in one local SQLite transaction.
- Only then issue an idempotent external CAS that compares the full expected
  anchor tuple and binds the target tuple to the same operation ID.
- On timeout or lost response, query/replay the same operation; do not assume
  failure and do not generate a new operation ID.
- Complete only after reading an authenticated authority receipt and matching
  the exact local checkpoint, cursor, and source-snapshot metadata.
- If the anchor is ahead of local evidence, or local evidence conflicts with
  the receipt, fail closed and require trusted replay/restore.

The probe confirms that two independent commits are not atomic. It does not
prove the external service's CAS or receipt implementation, nor does it test
OS crash, power loss, filesystem durability, concurrent publishers, authority
failover, or a production network. Those remain acceptance requirements for
an adapter and supported deployment stack.

## Scope

Research-only. No runtime persistence, quota admission, schema, production
authority client, deployment, or release behavior is changed. The probe is a
fault-injection model of cross-store commit windows, not a distributed
transaction implementation.
