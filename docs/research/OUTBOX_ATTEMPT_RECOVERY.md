# Outbox durable write-before-send and crash recovery

Decision: close — preserve as a production design gate; no production storage,
worker, schema, or transport changes are justified by this synthetic model.

Status: deterministic research model only. No database, provider, or network
is contacted.

## Protocol invariant

An attempt's immutable identity, idempotency key, scope, capability revision,
and timing bounds must be durably committed together before transport can be
invoked. The send path must require a durable send marker. An acknowledgement
must be durably recorded before the operation is considered complete.

This ordering distinguishes an intent from evidence that a send may have
started. It cannot eliminate the ambiguous window between committing the send
marker and knowing whether the remote side accepted the request.

## Crash-window matrix

| Crash point / durable state | What recovery can prove | Safe default |
| --- | --- | --- |
| Before intent commit; no durable record | No authorized send exists under the protocol | Do not send; rebuild a fresh intent |
| After atomic intent + bounds commit, before send marker | Transport was not invoked if every sender enforces the marker gate | Send first time |
| After send marker commit, before/during transport | A send may or may not have reached the provider | Reconcile by authoritative remote lookup |
| Provider accepted, local acknowledgement not committed | Remote side effect may exist; local state is ambiguous | Lookup, or replay only under a proven same-key dedupe contract |
| After acknowledgement commit | Completion is durable | Complete without resend |

The send marker is a conservative uncertainty boundary, not proof that bytes
left the process. A crash immediately after the marker but before the socket
call produces the same durable state as a crash after remote acceptance when
the acknowledgement was lost.

## Recovery decision model

The prototype at `research_prototypes/outbox_attempt_recovery.py` maps durable
stage and explicit provider guarantees to a recovery action. It requires both
provider idempotency deduplication and a contract that replaying the exact same
key and payload is safe before choosing a retry. An authoritative remote lookup
takes precedence. If neither proof is available, recovery quarantines the
operation rather than guessing.

Run:

```bash
python research_prototypes/outbox_attempt_recovery.py
pytest -q tests/test_outbox_attempt_recovery.py
```

## Required production proofs

1. Intent, idempotency key, scope, capability revision, and all timing bounds
   share one atomic durable commit.
2. No code path can call transport without observing the committed send
   marker and the same immutable attempt identity.
3. A durable marker is monotonic and cannot be reset to make an uncertain
   attempt appear unsent.
4. Provider lookup is authoritative for the exact account, region, endpoint,
   idempotency key, and retention window; otherwise it cannot resolve ambiguity.
5. Same-key replay semantics cover concurrent duplicates, payload mismatch,
   key retention, provider failover, and late acceptance—not merely a nominal
   HTTP idempotency header.
6. Remote acceptance followed by local crash remains recoverable after process
   restart and host replacement; no process-local clock or memory is trusted.
7. Evidence chain completeness and the chain head are committed atomically with
   the attempt state, and signing-key rotation preserves verification.
8. Exhausted lookup/replay evidence yields an explicit indeterminate terminal
   state with operator-visible remediation, not false negative finality.

## Non-claims

The model does not establish database transaction isolation, fsync guarantees,
transport invocation ordering, provider behavior, or exactly-once delivery.
Exactly-once effects require an external deduplication/transaction contract;
a local outbox alone cannot prove that a remote side effect happened once.
