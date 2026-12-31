# Outbox witness request-result ledger — idempotency requirements

Decision: close — исследовательская запись завершена; выводы остаются non-production, а реализация требует отдельного принятого implementation issue и независимой проверки гарантий.


Status: research-only refinement to the witness epoch/promotion proposal. No provider or production adapter is selected.

## Finding

The witness protocol requires retries of a committed compare-and-advance request to return its original result. A record containing only the *last* request ID/result is insufficient if a caller can retry an older request after a later generation has committed, unless the protocol explicitly rejects that retry and provides another authoritative resolution path.

This matters for delayed responses, process suspension, queue redelivery, operator recovery, and promotion replay. A request ID must never be reinterpreted as a new transition merely because a newer transition has replaced the witness's last-request fields.

## Required invariant

For each authority incarnation and logical operation, every committed request ID is permanently bound to one canonical request digest and one immutable terminal result:

`request_id -> (request_digest, prior_tuple, next_tuple, committed_result)`

- Same ID + byte-identical canonical request: return the original committed result, even after later generations.
- Same ID + different digest or tuple: reject as request equivocation; do not mutate authority state.
- Unknown ID: evaluate as a new request only if its exact expected tuple is still current.
- Known ID whose result record is missing, expired, or unverifiable: return typed uncertainty and quarantine. Never treat it as unknown/new.
- A lost response is resolved by the same request ID; callers must not allocate a replacement ID.

The ledger must be durable across process restart, backup/restore, authority promotion, and the full maximum recovery/retry horizon. If it is compacted, a durable tombstone containing at least the request ID, digest, and terminal disposition must remain. Deleting all evidence of a committed ID reopens the possibility of replaying a previously committed transition.

## State transition

A witness transaction must atomically:
1. Look up the request ID.
2. If found, compare canonical digest and all bound tuple fields, then return the stored result or reject equivocation.
3. If absent, compare the exact expected authority incarnation, epoch, generation, attempt count, and chain head.
4. Persist the next high-water tuple and immutable request-result row in the same transaction.
5. Commit both or neither.

The unique key should include the logical authority scope and request ID. Canonical encoding must be unambiguous; delimiter concatenation is not acceptable. A request-result row is not merely an audit log: it is part of the safety state required to resolve uncertainty.

## Required tests

| Scenario | Setup | Required result |
| --- | --- | --- |
| Delayed duplicate | Commit R1, then R2; retry R1 | Return R1's original result; do not change current tuple |
| Lost response | Commit R1 but drop response; retry R1 | Return byte-identical R1 result |
| Equivocation | Reuse R1 with a different digest or next tuple | Reject; current tuple unchanged |
| Concurrent duplicate | Two writers submit identical R1 concurrently | One transition; both observe the same committed result |
| Competing successor | Two distinct IDs advance from the same expected tuple | At most one commits; loser gets conflict and cannot dispatch |
| Unknown stale request | Submit a never-seen ID with an old expected tuple | Conflict; no transition |
| Missing result row | Preserve high-water tuple but remove R1 result | Typed integrity failure/quarantine, not new request |
| Retention boundary | Retry R1 after normal dedupe TTL | Tombstone still resolves R1 or operation remains quarantined |
| Promotion | Promote authority, then retry a pre-promotion request ID | Original result remains resolvable under the operation's stable identity |
| Restore | Restore an older authority snapshot missing later request rows | Independent witness detects epoch/high-water regression; no reset |

## Retention and compaction

The safe default is to retain request-result rows for the lifetime of the operation plus its audit/recovery obligations. Provider idempotency retention and witness request-result retention are separate clocks: expiry of the provider's dedupe key must never cause the witness to forget a committed attempt.

If storage constraints require compaction, compact only after a separately governed terminal state proves that no dispatch, retry, reconciliation, restore, or promotion can refer to the operation again. Preserve an authenticated tombstone set or Merkle-committed archive whose completeness can be verified during recovery. If completeness cannot be established, fail closed.

## Scope and non-claims

This requirement closes a protocol-specification gap; it does not implement a witness, prove cloud-provider semantics, or establish exactly-once delivery. A fake witness should implement the transaction atomically and run the matrix above before any provider SDK work. Real deployment still requires an independent promotion root, separated administrators and backup domains, strongly consistent reads, and sandbox restore drills. Unknown or incomplete state remains quarantined.
