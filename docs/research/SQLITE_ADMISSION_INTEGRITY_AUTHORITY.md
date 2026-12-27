# SQLite snapshot admission: integrity authority decision

## Decision

The TTL-bucket prototype is a bounded-read optimization, not an integrity boundary. Its primary and shadow aggregate tables are stored in the same SQLite database and are updated by the same transaction. They detect accidental single-copy drift, missing rows, malformed values, and many partial-corruption cases, but they cannot independently authenticate the reservation count when both copies are coherently modified.

The adversarial regression in `tests/test_sqlite_expiry_bucket_admission_probe.py` demonstrates the consequence: if both global aggregate copies are under-counted consistently, `reserve()` can admit a reservation beyond the configured global quota. A later source-of-truth audit detects the inconsistency but cannot prevent the first over-admission.

**Do not describe the dual-ledger design as fail-closed against an actor or fault capable of coherently modifying the SQLite database.** The prototype remains research-only.

## Integrity-authority options

| Option | Detects coherent DB edits? | Detects rollback to an older valid DB image? | Atomic with SQLite reservation? | Operational cost |
| --- | --- | --- | --- | --- |
| Primary + shadow tables in the same DB | No | No | Yes | Low; bounded hot-path reads |
| Recompute aggregates from reservations inside the same `BEGIN IMMEDIATE` transaction | Yes, for DB-internal aggregate drift | No, if the entire DB is rolled back | Yes | O(active reservations) work per admission |
| HMAC over aggregate state with key stored in the same DB | No meaningful protection | No | Yes | Adds complexity without a separate trust domain |
| HMAC with key held outside the DB | Detects unauthorized edits to authenticated fields, assuming key secrecy | No, a prior valid MAC/state pair can be replayed | No cross-system atomicity | Key provisioning, rotation, availability and recovery |
| External monotonic generation / append-only authority | Yes, if independently protected | Can detect stale generations | No, unless the external authority participates in admission | Network dependency, consensus/durability and failure handling |
| Dedicated quota service owning the counters | Yes, within its own trust boundary | Depends on service durability | It can serialize admission itself | Additional service and availability boundary |

## Recommended decision boundary

1. **Single-host, modest reservation volume, no hostile database writer:** retain the simplest correct design. Recompute reservation-derived usage under the same SQLite `BEGIN IMMEDIATE` transaction and benchmark the real active-reservation distribution. Do not optimize away the source-of-truth check until the measured cost justifies a separate authority.
2. **High reservation volume with a hostile/corruption threat model:** move quota admission to an independently protected authority that serializes reservations. A signing key alone is insufficient if the database can be rolled back or if the DB transaction and external counter update can commit independently.
3. **If external authenticated state is explored:** specify crash ordering before implementation. Test crashes after each durable write, retries with the same idempotency key, lost acknowledgements, authority unavailability, key rotation, backup restore, and stale-database replay. Define whether uncertainty rejects admission (fail closed) and how operators reconcile a DB/authority mismatch without silently increasing quota.

## Threat model

- **Accidental single-row or single-table damage:** constraints, partial indexes, shadow comparisons and explicit audits provide useful detection.
- **Coordinated modification of all tables in one SQLite file:** same-file shadow data is not independent evidence; a full source-of-truth recomputation or external authority is needed.
- **Database file replacement or rollback:** neither duplicate aggregates nor an in-database HMAC provides freshness. A separately durable monotonic anchor or independently owned counter is required.
- **Compromised process with write access to both DB and key material:** an HMAC does not protect against that process. The key must be isolated from the database writer and its privileges.
- **Crash between DB and external-authority writes:** without a protocol that makes admission idempotent and recoverable, the system can leak quota or permanently reserve capacity. A distributed transaction should not be assumed.

## Benchmark plan before choosing a production design

Compare three implementations with identical quota semantics and a single writer:

- reservation scan under `BEGIN IMMEDIATE`;
- TTL buckets plus shadow table and a mandatory periodic audit;
- an external authority prototype with idempotent reservation IDs.

Vary active reservations (1k, 10k, 100k, 1m), TTL distribution (uniform and hot expiry buckets), principal cardinality (1, 100, 10k), concurrent callers, and injected corruption/rollback. Record admission p50/p95/p99, transaction hold time, rows visited, WAL growth/checkpoint delay, lock wait, audit detection latency, and the number of over-admissions before detection. Include cold and warm cache runs and repeat each case.

A design is not accepted solely because its median latency is lower. Report correctness under injected failures and tail latency under contention alongside throughput.

## Acceptance gates

- The authority and threat model are explicit; no claim of hostile-writer protection is made for same-file shadow tables.
- Quota check and reservation creation are atomic within the chosen authority.
- Retry and crash recovery are idempotent and cannot double-admit.
- Rollback/restore behavior is specified and tested.
- Failures of the authority reject new admissions without silently bypassing quotas.
- Performance evidence uses reproducible workloads and reports tail latency and correctness together.
- No production integration, schema/API change, or deployment is implied by this research note.
