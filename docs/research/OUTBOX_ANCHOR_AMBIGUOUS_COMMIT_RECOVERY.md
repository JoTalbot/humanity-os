# Outbox anchor ambiguous-commit recovery

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.

Status: research protocol decision; no provider adapter or production dispatcher is implemented.

## Problem statement

A conditional anchor advance can commit while its response is lost. The caller cannot infer from a timeout whether the transition committed. Treating the timeout as a failed write and allocating a new request ID is unsafe: it can create a second logical transition or make a later retry indistinguishable from a new attempt.

The recovery key is the **same stable request ID and byte-identical transition payload**. The anchor must atomically persist the transition and its request-result record. A retry or authoritative request lookup must return the original result, not execute another transition.

## Required request identity

For every advance, persist a canonical request envelope containing:

- protocol/schema version;
- immutable operation ID and scope fingerprint;
- authority incarnation and epoch;
- exact expected tuple: generation, attempt count, chain head;
- exact successor tuple;
- stable request ID;
- digest of the canonical envelope.

The request ID must be stable across process restarts and network retries. It must not be derived from wall-clock time, a retry counter allocated after the timeout, or a new random value on each call. Canonical serialization must be versioned and unambiguous; delimiter concatenation is not sufficient.

The anchor's idempotency ledger binds request ID to the full request digest and committed result. Same ID + same digest returns the original result. Same ID + different digest is a hard conflict. A missing request-result record after an uncertain response is not proof that the transition did not commit.

## Recovery state machine

1. **Prepare once.** Persist the immutable local attempt and its request envelope before calling the anchor. The local journal must reject a changed payload for the same operation.
2. **Submit CAS.** Call `advance(expected, successor, request_id, request_digest)`. The anchor atomically checks the exact expected tuple, advances it, and stores the request result in one transaction.
3. **Definitive success.** Verify that the returned incarnation, epoch, generation, count, and chain head exactly match the locally authenticated successor. Only then record local confirmation.
4. **Definitive conflict.** A stale expected tuple is not retried with a new request ID. Read the authoritative tuple and request result. Continue only if the same request ID resolves to the exact intended successor; otherwise quarantine.
5. **Ambiguous outcome (timeout, connection reset, process death).** Do not allocate another request ID, attempt index, or provider idempotency key. Resolve the same request ID through an authoritative, strongly consistent path. If the interface supports idempotent `advance` replay, resubmit the identical envelope. The anchor must return the stored result if it already committed.
6. **Exact committed result found.** Verify the complete result against the local journal and record local confirmation. If the local journal is missing or behind the committed result, recover the exact authenticated record from a trusted source or quarantine; never synthesize it from the compact anchor tuple.
7. **No conclusive result.** If the authority is unavailable, reads are stale, the request ledger is missing, or identity/epoch cannot be verified, quarantine. No receiver call and no local-only fallback.
8. **Receiver boundary.** The receiver may be called only after the anchor result and local authenticated journal agree on the exact successor tuple.

## Outcome matrix

| Fault window | What may be true | Permitted recovery | Forbidden action |
| --- | --- | --- | --- |
| Request never reached anchor | No transition committed | Retry identical request ID and payload | Allocate a new request ID |
| Anchor committed; response lost | Tuple and request result committed | Resolve/replay same request ID; verify exact result | Assume failure and advance again |
| Anchor rejected stale expected tuple | Another successor may have won | Read authority and resolve this request ID | Overwrite winner or silently rebase |
| Anchor committed; local confirmation lost | Anchor is ahead of local confirmation only | Verify request result and write idempotent local confirmation | Call receiver before verification |
| Local journal restored behind anchor | Attempt evidence is missing locally | Restore exact authenticated journal record or quarantine | Reconstruct a transmission from the anchor head |
| Anchor read unavailable or stale | Commit status is unknown | Quarantine until authoritative resolution | Fall back to SQLite-only dispatch |
| Request ID exists with another digest | Identity collision or tampering | Hard fail and quarantine | Treat as a retry or overwrite ledger row |
| Authority incarnation/epoch changed | Promotion or stale endpoint may be involved | Run explicit promotion/reconciliation protocol | Accept same tuple under a different authority |

## Typed interface contract

A provider-neutral adapter should expose operations equivalent to:

- `read_authoritative(operation_id)` — strongly consistent read including authority incarnation and epoch;
- `advance(expected_tuple, next_tuple, request_id, request_digest)` — atomic CAS plus durable request-result insertion;
- `resolve_request(request_id, request_digest)` — authoritative lookup of the exact committed result, distinguishing not-found from unavailable/unknown;
- `get_authority_incarnation()` — identity that cannot be silently replaced by restoring an old database image.

Outcomes must be typed, not booleans: committed, replayed-committed, definitive-conflict, request-payload-conflict, not-found, unavailable/unknown, stale-read, and identity-regression. A timeout is always **unknown**, never a definitive failure.

A `not-found` result is actionable only if the provider guarantees the lookup is authoritative and the request ledger's retention exceeds the complete retry/recovery horizon. If that guarantee is absent, not-found remains unknown and dispatch stays quarantined.

## Retention and restore requirements

- Request-result records must outlive every retry, delayed-delivery, backup-restore, and operator-recovery window in which an old caller could replay the request.
- Expiring the result before that horizon invalidates safe ambiguity resolution. The operation must remain quarantined; do not mint a replacement request ID.
- Backup/restore must not roll back the request-result ledger independently of the monotonic witness or promotion root.
- A restored anchor incarnation must not become authoritative merely because it is reachable at the old endpoint. Promotion requires a separately authorized, strictly increasing epoch.
- Wall-clock timestamps are audit metadata; they cannot resolve commit ordering.

## Required deterministic tests before a cloud adapter

1. Commit then drop the response; same-ID/same-payload retry returns the original result and creates exactly one generation.
2. Drop the request before commit; same-ID retry commits exactly once.
3. Commit, restart the caller, and resolve by request ID without allocating a new attempt.
4. Reuse the request ID with a changed expected tuple, successor, scope, or digest; reject without changing authority state.
5. Race two distinct request IDs from the same expected tuple; exactly one commits.
6. Return a stale read after an ambiguous response; caller quarantines and never invokes the receiver.
7. Expire or omit the request-result row while the outcome is ambiguous; caller quarantines rather than interpreting absence as failure.
8. Restore an old anchor image behind the same endpoint; incarnation/epoch verification rejects it.
9. Make the authority unavailable during resolution; no receiver invocation occurs.
10. Crash after anchor commit but before local confirmation; restart resolves the same request and confirms without a second advance.

Tests against an in-memory fake prove only state-machine behavior. Cloud acceptance requires fault injection against the exact provider configuration, consistency mode, request-result retention, IAM separation, backup/restore process, and authority-routing controls.

## Decision

The current local coordinator's `after_anchor_advance` failpoint demonstrates one narrow restart path: a surviving anchor tuple ahead of local confirmation can be compared with the authenticated journal before receiver invocation. It does not model a real transport timeout, a durable remote request-result ledger, stale provider reads, or anchor loss.

Keep the coordinator research-only and single-attempt. Before any multi-attempt or production adapter work, implement a fake anchor with explicit ambiguous-commit injection and request-result resolution, then pass the matrix above. Unknown outcomes remain quarantined; no production replay is authorized.
