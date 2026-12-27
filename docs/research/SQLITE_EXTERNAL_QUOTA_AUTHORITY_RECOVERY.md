# External quota authority: crash-safe admission and recovery protocol

## Scope and decision

This note turns the integrity-authority comparison into a concrete recovery protocol for a deployment where a separate service owns quota admission. It is a research design, not a production implementation or a claim of distributed atomicity.

The external authority is the source of truth for capacity. The application SQLite database is a local projection of authority-issued reservations plus application metadata. The application must never accept a reservation merely because a local row exists.

This ordering deliberately prefers a recoverable capacity leak over over-admission:

- authority commit succeeds, local projection fails: capacity remains reserved and can be reconstructed;
- local projection succeeds without authority commit: forbidden state; the application must not report admission success;
- authority is unavailable or its result is ambiguous: reject/defer the request and retry with the same idempotency key.

## Durable records

An authority reservation should include at least:

- globally unique idempotency key, scoped to tenant/principal and operation;
- immutable reservation ID;
- quota scope and normalized resource dimensions;
- amount reserved and authority generation;
- state (held, committed, release_pending, released);
- creation, expiry and last-transition timestamps;
- a monotonic authority sequence or generation suitable for reconciliation.

The authority enforces uniqueness on the idempotency key and serializes quota checks with reservation creation. Replaying the same key and identical request returns the existing reservation. Replaying it with different scope or amounts is a conflict, never a second admission.

The local SQLite projection stores the authority reservation ID, idempotency key, scope, amount, generation and local metadata. It is rebuildable and must not independently increase available quota.

## Admission protocol

1. Validate and canonicalize the request locally. Reject malformed scopes, non-finite/negative amounts, booleans masquerading as integers, and invalid TTLs before contacting the authority.
2. Call hold(idempotency_key, scope, amount, ttl) on the authority. The authority atomically checks all relevant limits and creates a durable held record in the same serialization boundary.
3. Persist or upsert the local projection using the authority-issued reservation ID and generation. Use a unique constraint on both authority ID and idempotency key. The write is idempotent.
4. Call commit(authority_reservation_id, idempotency_key) on the authority. A repeated commit returns the already committed state. The authority keeps the quota charged for held and committed states.
5. Only after step 4 returns a definitive committed result may the application report admission success.

The authority may combine steps 2 and 4 into one durable reserve operation if it can safely recover a missing local projection by replaying the same idempotency key. Keeping held explicit is useful when the local projection must exist before the caller can proceed, but it is not a substitute for a transaction spanning both stores.

## Crash and retry matrix

| Failure boundary | Durable authority state | Local projection | Safe retry/recovery |
| --- | --- | --- | --- |
| Before authority hold | absent | absent | Retry same idempotency key |
| Hold committed, response lost | held | absent | Retry same key; authority returns the existing hold |
| Hold acknowledged, process crashes before local write | held | absent | Reconciler recreates projection from authority record |
| Local write committed, process crashes before authority commit | held | present | Retry commit; do not create another reservation |
| Authority commit committed, response lost | committed | present | Retry commit; authority returns committed state |
| Commit acknowledged, caller response lost | committed | present | Retry whole request with same key; return same reservation |
| Local projection unavailable after authority commit | committed | absent/stale | Admission remains charged; repair projection from authority |

A timeout is not proof that a remote write failed. All retries must use the original idempotency key, and the client must query/replay the authority operation rather than generate a new key.

## Release protocol

Release is also a multi-step state machine; deleting the local row first and then freeing authority capacity creates ambiguity after a crash.

1. Request begin_release at the authority. It changes committed to release_pending but continues charging quota.
2. Persist a local tombstone/projection state for that authority reservation.
3. Call finalize_release. The authority changes release_pending to released and only then frees capacity.
4. Remove or compact local metadata asynchronously. The authority's durable transition remains the release source of truth.

Retries of both transitions are idempotent. If the local store is unavailable, the reservation stays charged until the release can be completed or an operator-approved reconciliation resolves it. Expiry is an authority-side transition, not a local cleanup decision.

Concurrent release retries must also converge when multiple workers read `committed` before either performs the `release_pending` transition. The worker that loses the compare-and-set race should re-read the authority record: continue from `release_pending`, or repair the projection and return if it is already `released`. Treating the expected-state mismatch as a terminal failure makes an otherwise idempotent retry depend on timing.

## Reconciliation and restore

The authority exposes a monotonically increasing generation/sequence and a paginated, authenticated change feed. A reconciler:

- reads changes after the last durably applied sequence;
- upserts missing or stale local projections idempotently;
- applies tombstones for released/expired reservations;
- commits projection updates and the applied sequence in one local SQLite transaction;
- detects sequence gaps and restarts from a trusted checkpoint;
- never interprets absence from one incomplete page as deletion.

After restoring an older SQLite backup, the local applied sequence will lag the authority. Rebuild or replay from the authority before enabling quota-sensitive operations. A restored database must not roll back the authority generation or resurrect released capacity.

The change feed needs stable pagination semantics, retention longer than the maximum supported offline/restore interval, and a snapshot/bootstrap operation when the checkpoint predates retained history. If the authority cannot provide a complete replay, keep admission disabled until a trusted full reconciliation completes.

## Safety invariants

1. Every successful application admission maps to exactly one authority reservation in committed state.
2. Every held or committed reservation consumes quota; only released or authority-expired reservations free it.
3. A given idempotency key maps to at most one immutable request and one authority reservation.
4. The local projection cannot grant quota, release quota, or override authority state.
5. Unavailable, stale, ambiguous, or unreconciled authority state fails closed.
6. Restore/replay cannot decrease the authority generation or convert a released reservation back to committed.
7. Reconciliation is idempotent and sequence-contiguous; a gap blocks quota-sensitive work.

These invariants prevent over-admission at the cost of temporary capacity leakage and reduced availability during partitions. They do not make the two databases atomically committed.

## Required fault-injection tests

Before implementation, a prototype should inject process termination and lost acknowledgements at every durable boundary in both admission and release. At minimum test:

- two concurrent requests at the exact global and per-principal quota boundary;
- same idempotency key retried concurrently with identical and conflicting payloads;
- authority commit succeeds but its response is lost;
- authority hold succeeds and local projection write fails;
- local projection write succeeds and authority commit is delayed/unavailable;
- release begins, then process crashes before local tombstone;
- local tombstone commits, then authority finalization response is lost;
- authority expires a hold while the client is offline;
- stale SQLite backup restored after later commits and releases;
- change-feed page replay, duplicate delivery, retention gap and checkpoint corruption;
- authority partition, failover, stale replica and generation rollback attempts.

For every injected boundary, assert quota usage from the authority's durable records, no duplicate reservations, and eventual local projection convergence after retries. A benchmark that measures only latency without these invariants is insufficient.

## Operational gates and unresolved questions

- Define the authority's durability/failover guarantee and whether acknowledged commits survive leader loss.
- Specify idempotency-key retention and the maximum retry/offline window.
- Bound held-reservation TTL and define safe expiry when a client may have committed local work.
- Define tenant/principal migration and quota-scope changes without double charging.
- Protect the authority's administrative and backup paths separately from the application database.
- Measure authority serialization latency, contention, failover pauses, reconciliation lag, and the cost of held-capacity leaks.
- Define operator procedures for irreconcilable local/authority state; never resolve mismatches by silently increasing available quota.

## Non-goals

This protocol does not provide a distributed transaction, exactly-once network delivery, or availability during authority partitions. It does not justify moving quota enforcement to an external service without workload measurements and a separately reviewed threat model. The same-file primary/shadow SQLite design remains unsuitable as an independent integrity authority against coherent database modification or whole-file rollback.
