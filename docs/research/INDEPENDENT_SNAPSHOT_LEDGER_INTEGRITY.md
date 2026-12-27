# Independent integrity for bounded SQLite snapshot admission

## Status and decision

Research-only design note. No production code, schema, authorization path, or quota behavior changes here.

The TTL-bucket prototype bounds aggregate reads to at most 900 integer-second expiry buckets per scope when the maximum reservation TTL is 900 seconds. A primary bucket table plus a shadow copy detects one-sided drift, but the two copies are not independent evidence: a writer capable of changing both can undercount the same live reservations in both. The existing adversarial regression demonstrates the consequence: with two live reservations and a quota of two, a coherent undercount in both aggregate copies can allow a third reservation before the reservation-derived audit detects the discrepancy.

**Decision:** do not describe the current bounded bucket path as fail-closed against a writer who can coherently alter the SQLite database. The prototype is suitable only under a narrower trust assumption: all writes are performed by the trusted storage implementation, and database-file tampering/corruption is detected by a separately scheduled full audit before its freshness deadline. If arbitrary or compromised database writers are in scope, quota admission needs an integrity authority outside that writer's control, or it must verify the reservation source of truth atomically.

## Threat model

Distinguish these cases; they have different guarantees:

| Failure / actor | Two in-database bucket copies | Full reservation-derived audit | Independent authority |
|---|---|---|---|
| Ordinary concurrent API callers using the same implementation | BEGIN IMMEDIATE serializes admission; transactional dual writes preserve consistency | Detects latent drift | Not required for this case |
| One bucket row is lost, changed, or relabelled | Detectable by comparing primary and shadow copies | Detectable | Detectable |
| Both copies receive the same plausible undercount | Not detectable from the two copies alone | Detectable, but after any intervening over-admission | Detectable if authority is independent and checked before commit |
| DB-file writer can alter reservations and both aggregates | Not a security boundary | Detects inconsistency only if source rows remain trustworthy | Only if the authority and its key/state are inaccessible to that writer |
| Restore/replay of an older, internally valid DB image | May appear consistent | May appear consistent | Requires freshness/rollback protection outside the restored image |
| Process crash during one SQLite transaction | SQLite transaction atomicity should roll back the transaction | Can verify after reopen | Still requires recovery protocol for cross-system commits |

The last two rows matter: an authenticated value stored beside the data it authenticates is not independent of an attacker who can replace both. A valid old MAC can also be replayed with an old database image unless freshness is anchored elsewhere.

## Candidate designs

### A. Reservation source-of-truth verification in the admission transaction

Under BEGIN IMMEDIATE, read all unexpired reservation rows, derive exact global and principal totals using Python integers, check quotas, and insert the new reservation before commit.

- Integrity: strongest design when the reservation table is the trusted source of truth and all writers follow the same transaction protocol.
- Cost: O(active reservations) per admission; the scan lengthens SQLite's single-writer critical section.
- Operational simplicity: highest; no cross-store consistency protocol or key lifecycle.
- Appropriate when correctness dominates and measured active-reservation cardinality is modest.

This is the reference implementation against which bounded designs should be compared. Do not replace it based only on a read-only aggregation microbenchmark.

### B. Periodic full audit with a freshness gate

Keep bounded bucket reads, but persist the last successful full audit time and fail closed once its maximum age is exceeded.

- Detects coordinated bucket drift only when the audit runs.
- Does not prevent the first over-admission after corruption and before the next audit.
- A timestamp stored in the same writable database is not a trustworthy audit freshness anchor against a database-file writer; that writer can backdate it.
- Can be useful for accidental application bugs only if the database writer is trusted and the audit scheduler is reliable.

This is an operational detection strategy, not an independent integrity authority.

### C. Keyed per-bucket authentication

Store a keyed MAC over a canonical encoding of each aggregate bucket, with the key held outside the SQLite database and unavailable to the DB-file writer.

- Detects unauthorized modification of a bucket value or its scope/expiry key.
- Does not by itself prevent deletion of a bucket unless the expected key set is independently committed.
- Does not prevent replay of an older valid bucket and MAC.
- Does not protect against a process that can both access the MAC key and write the database.
- Requires key rotation, recovery, backup/restore, and constant-time verification design.

A MAC can make a useful integrity layer, but it is not a complete quota proof or rollback defense.

### D. External monotonic integrity authority

Maintain an authenticated digest/epoch or authoritative quota state in a separate service or storage domain that the SQLite writer cannot rewrite. Admission must verify and advance this authority with a well-defined transaction protocol.

- Can protect against coherent DB-file tampering and rollback if the authority is genuinely independent.
- Introduces a distributed commit problem: updating SQLite and the external authority cannot be made atomic by a local SQLite transaction alone.
- Requires explicit crash states, idempotency keys, reconciliation, fencing, availability behavior, and recovery procedures.
- A fail-closed outage policy may reject admissions during authority unavailability; a fail-open policy forfeits the quota guarantee.
- This is materially more complex than the local-first SQLite prototype and may be disproportionate unless the threat model requires it.

Do not prototype this as a simple “write DB, then update service” sequence and call it atomic. A crash between those steps leaves a split-brain reservation/accounting state. Any candidate must specify prepare/commit, durable intent, retries, and reconciliation before implementation.

## Recommended research sequence

1. Keep the current correlated-undercount regression as a permanent negative security test. It records a known unsupported threat, not an accepted behavior.
2. Implement a simple reservation-scan reference path in the same benchmark harness and treat its exact totals as the oracle.
3. Benchmark full reserve transactions (not just aggregation) at 1k, 10k, 100k, and 1M active reservations, with DELETE and WAL, multiple principal distributions, and concurrent reserve/release workers. Report p50/p95/p99, SQLITE_BUSY, transaction duration, rows visited, DB/WAL growth, and audit cost.
4. Add process-kill/reopen tests around reservation insertion, bucket updates, and expiry cleanup; distinguish transaction atomicity from power-loss/filesystem durability.
5. If the full scan is too expensive, prototype MAC-authenticated buckets with the key outside the DB and test modification, deletion, key rotation, and valid-image replay separately. Treat replay as a separate requirement that needs an external monotonic anchor.
6. Only investigate an external authority if the threat model explicitly includes a malicious/compromised DB writer and the deployment can tolerate the extra dependency and fail-closed availability trade-off.

## Acceptance gates before any production claim

- State the trusted-writer and database-file access assumptions explicitly.
- Demonstrate exact quota enforcement under concurrent reserve/release workloads.
- Demonstrate that every corruption class either fails before admission or is explicitly documented as detection-after-the-fact.
- Test rollback/replay separately from in-place tampering.
- Define backup/restore, key rotation, crash recovery, and authority outage behavior.
- Run the checked-in full-transaction benchmark on the exact candidate commit; do not infer throughput from the bounded row-count proof.
- Obtain independent review and exact-final-head CI before integration.

## Source context

- SQLite transaction behavior and writer serialization: https://www.sqlite.org/lang_transaction.html
- SQLite WAL mode and its same-host shared-memory requirements: https://www.sqlite.org/wal.html

These references describe SQLite's transaction and WAL mechanics; they do not establish the security of the proposed application-level integrity schemes.
