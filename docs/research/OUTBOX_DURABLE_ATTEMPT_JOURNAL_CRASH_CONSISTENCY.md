# Outbox durable attempt journal: crash-consistency gates

Status: research-only architecture and acceptance plan. This document does not enable an Outbox, dispatcher, provider adapter, automatic replay, or exactly-once claim.

Decision: close

Rationale: the current product has no approved durable Outbox/provider side-effect contract to adopt, and this research explicitly recommends no production runtime or provider-dispatch change. The durable-store and crash-consistency work remains a future candidate only after an owner-approved side-effect contract and implementation scope exist. This note records the safety boundary; it does not authorize an implementation or merge as an adopted product change.

## Question and finding

The synthetic attempt-evidence prototypes establish logical properties: immutable per-attempt timing bounds, authenticated ordered evidence, rejection of truncated history against an expected count/head, and fail-closed handling of ambiguous post-send recovery. They do not establish survival across process termination, OS crash, power loss, storage reordering, backup/restore, or key rotation.

A hash/HMAC chain can detect modification, reordering, and gaps among available records. It cannot prove that the final record was persisted, that a valid prefix is complete, or that completeness metadata survived the same crash as the records. A count/head stored beside the journal in the same rollback-prone database is not an independent anti-rollback anchor.

SQLite transaction commit provides atomic database visibility, but durability depends on journal mode, synchronous setting, VFS, filesystem, and storage behavior. Atomic file replacement is not equivalent to durable file contents and directory metadata after power loss. Successful write/close is not proof that data reached stable storage. Process-kill tests are not power-loss tests because the kernel page cache remains alive.

## Proposed persistence boundary

Prefer one SQLite database transaction for the authoritative attempt journal, operation state, completeness metadata, and audit event. Keep provider I/O outside every SQLite write transaction.

Each immutable attempt record should bind:
- operation ID, workspace/scope fingerprint, stable idempotency-key reference, and canonical request digest;
- monotonically allocated attempt index and immutable attempt ID;
- adapter identity/version and capability-contract revision;
- bounded transmission-time interval and per-attempt commit/replication/clock/safety bounds;
- explicit intent, pre-send marker, send-may-have-started, and acknowledgement states;
- previous-record digest and authenticated record digest;
- audit metadata, excluding credentials and raw sensitive payloads.

Within one BEGIN IMMEDIATE transaction:
1. Verify operation ownership, authorization freshness, expected state, and expected journal count/head.
2. Allocate the next attempt index; reject gaps, duplicate IDs, or stale expected head.
3. Insert the immutable attempt record.
4. Advance operation count/head and state/version using compare-and-swap predicates.
5. Append the corresponding audit event.
6. Commit all changes together.

The dispatcher crosses a conservative ambiguity boundary:
- A durable intent means no send was authorized yet.
- A durable send-may-have-started marker means the request may have escaped, even if the process crashed before writing bytes. Recovery treats the outcome as ambiguous.
- After network I/O, persist acknowledgement/result in a separate short transaction, guarded by operation version and attempt identity.
- Never hold a database write lock while waiting on the network.

This ordering sacrifices some retry availability: a crash after the send marker but before the socket write may require reconciliation. It avoids treating an uncertain send as a proven non-send.

## SQLite durability profile to test

Pin and record the actual runtime values and environment:
- PRAGMA journal_mode (WAL or rollback journal);
- PRAGMA synchronous (document the chosen FULL/EXTRA policy and rationale);
- foreign-key setting, SQLite version, compile options, and VFS name;
- filesystem type/mount options, OS/kernel, storage medium, and local vs network path;
- WAL checkpoint policy and behavior with readers pinning old frames;
- backup procedure and restore validation.

WAL plus synchronous=FULL is a conservative candidate profile, not a universal guarantee across every VFS, filesystem, controller cache, or power-loss model. EXTRA has mode-specific implications and must be evaluated against the chosen journal mode. Do not silently downgrade settings or treat a PRAGMA return value as proof of physical-media behavior.

If a supported environment cannot substantiate the durability profile, keep automatic replay disabled and retain unknown for ambiguous operations.

## Crash-consistency matrix

The future real-store suite should terminate a child process at each boundary, reopen the database in a fresh process, and compare operation state, journal rows, count/head, audit events, and receiver ledger.

| Fault point | Allowed recovered state | Forbidden result |
| --- | --- | --- |
| Before intent transaction | No attempt exists; no request sent | Phantom attempt or request |
| During intent transaction before commit | Entire transaction absent | Partial record/count/head/event |
| Immediately after intent commit | Complete intent visible | Count/head mismatch |
| Before send-marker commit | No request may be sent | Request sent without durable marker |
| During send-marker transaction | Marker entirely present or absent; sender sends only after confirmed commit | Request sent when commit outcome is unknown |
| After send-marker commit, before socket write | Unknown / reconciliation required | Automatic retry based on presumed no-send |
| During request / after receiver commit before response | Unknown until authoritative reconciliation | Marked failed or new key allocated |
| After response, before acknowledgement commit | Unknown; same key remains pinned | Acknowledgement inferred from process memory |
| During acknowledgement transaction | Entire acknowledgement+event+state transition present or absent | Delivered state without matching event |
| During WAL checkpoint | Database recoverable under documented SQLite guarantees | Treat checkpoint as provider acknowledgement |
| During backup | Validated snapshot or rejected backup | Restore from unvalidated file copy |
| Restore older snapshot | Rollback detected by external anchor or replay disabled | Accept stale count/head as current complete history |

The send-marker commit outcome unknown case must be handled by reopening and reading the authoritative database before any network action. If the database cannot be read or operation identity cannot be reconciled, quarantine it.

## Completeness anchor and rollback

A hash chain plus count/head in the same database detects internal inconsistency but cannot detect restoration of an older, internally valid database image. Rollback detection needs a trust anchor outside the rollback domain, for example an independently durable monotonic sequence/head held by a trusted authority, a remote append-only audit/receipt service with authenticated compare-and-swap, or a hardware-backed monotonic primitive with an explicit threat model.

The anchor protocol has a dual-write problem. If the remote anchor advances before SQLite commits, recovery sees anchor-ahead-of-local and must fail closed or replay missing committed records from a separately durable source; it must not invent them. If SQLite commits first and the anchor update is lost, recovery sees local-ahead-of-anchor and must reconcile the suffix before dispatch. A two-phase prepare/commit protocol or idempotent remote append API can narrow this gap, but adds an availability dependency and still needs explicit recovery semantics.

Do not label a same-database count/head as rollback protection. Without an independent anchor, document only corruption/gap detection for the currently restored database image, not anti-rollback.

## Key lifecycle and adapter provenance

The authenticated journal is only as trustworthy as its signing-key lifecycle and the component allowed to create records.

Before production acceptance:
- signing keys are held by a dedicated key service or protected secret store, never embedded in the database or source tree;
- each record identifies a key ID and algorithm/version, not key material;
- verification supports an explicit overlap window for rotation; old keys remain available for historical verification through the journal retention period;
- revocation and compromise quarantine affected history rather than silently re-signing it;
- adapter identity/version and capability-contract digest are bound into each attempt record;
- only an authenticated adapter registry can authorize capability snapshots; caller-supplied bounds are not trusted;
- a changed adapter or capability contract cannot retroactively weaken an earlier attempt's bounds.

A valid MAC proves possession of a key, not that the signer was authorized, uncompromised, or truthful. Provenance and authorization require separate evidence.

## Fault-injection and benchmark plan

Separate correctness gates from performance measurements.

Correctness:
1. Spawn a writer process and terminate it at every transaction/network boundary above.
2. Reopen with a fresh process and verify database integrity, journal continuity, count/head, state transitions, and audit-event correspondence.
3. Use a deterministic fake receiver with a durable dedupe ledger surviving process restarts; count effects by stable key.
4. Inject delayed responses, lost acknowledgements, duplicate concurrent requests, stale leases, malformed records, truncated history, old valid backup restore, and key rotation/revocation.
5. Repeat with WAL checkpoint pressure, long-lived readers, disk-full/I/O errors, read-only reopen, and backup/restore.
6. Run destructive power-loss testing only in an isolated disposable VM/device with a documented fault model. SIGKILL is process-crash coverage only.

Performance:
- Measure p50/p95/p99 transaction latency, fsync/commit latency, WAL growth, checkpoint pause, lock wait, and throughput at 1/2/4/8 concurrent writers.
- Report database size, attempt-record size, event count, filesystem/VFS, synchronous mode, CPU/storage class, and warm/cold-cache conditions.
- Compare only configurations passing the same correctness suite. Never trade durability away silently for throughput.
- Do not infer multi-host or network-filesystem safety from same-host process tests.

## Acceptance gates before enabling any real provider

1. Concrete owner-approved side effect, endpoint, account/region, and receiver idempotency contract.
2. Real SQLite store with immutable attempt journal and transactional count/head/event updates.
3. Independent completeness/rollback strategy, or explicit documented decision that anti-rollback is out of scope and automatic replay remains constrained.
4. Approved and tested key custody, rotation, revocation, and adapter provenance.
5. Process-crash matrix green on exact implementation head; power-loss claims limited to environments actually tested.
6. Backup/restore and old-snapshot rollback tests green.
7. Fake-receiver fault injection proves one remote effect under stable-key replay; ambiguous or unverifiable states remain unknown.
8. Independent security review and operational runbook for quarantine/reconciliation.
9. Explicit product approval to enable the worker; no background queue is implied by this research.

## Decision

Do not implement a generic durable Outbox or enable provider dispatch based on synthetic HMAC prototypes alone. First approve a concrete side-effect contract and build the real-store crash-consistency harness. Until then, retain the synchronous runtime boundary and disabled automatic replay as the safe default.

No production source, schema, runtime, workflow, dependency, provider, credential, deployment, or release was changed. No provider was contacted. No physical power-loss experiment or benchmark was run. This is a research protocol and test plan, not a durability certification.

## References

- SQLite transaction control: https://www.sqlite.org/lang_transaction.html
- SQLite PRAGMA synchronous: https://www.sqlite.org/pragma.html#pragma_synchronous
- SQLite WAL: https://www.sqlite.org/wal.html
- SQLite backup API: https://www.sqlite.org/backup.html
- SQLite atomic commit: https://www.sqlite.org/atomiccommit.html
