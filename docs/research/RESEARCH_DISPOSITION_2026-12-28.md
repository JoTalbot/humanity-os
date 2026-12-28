# Research disposition — 2026-12-28

## Purpose

This record replaces the open-ended accumulation of research prototypes with a
recorded decision per probe. Every probe of the fresh backup/WAL/checkpoint
batch, every other probe of the same wave, and every open research pull
request has an explicit `implement` or `close` decision here, together with the
reason and the product state it was decided against.

A probe whose decision is `close` is closed. Its finding is recorded as a
constraint on the product, it is not reopened by a later duplicate, and a
duplicate of it does not merge.

## Method

The decision applies the operating gates of
[`RESEARCH_PORTFOLIO_MAP_2026-12-24.md`](RESEARCH_PORTFOLIO_MAP_2026-12-24.md):

- **Source freshness** — the probe was read against the current `main`, and the
  product state quoted below was read from the same tree.
- **Reproducibility** — the probe ships a checked-in command and deterministic
  assertions rather than a timing table.
- **Validation** — exact-head CI and a reviewed merge, not a local run.
- **External validity** — synthetic, local multi-process and production
  observations are labelled separately.
- **Adoption** — a product change needs an owner-confirmed contract, focused
  regression tests and the normal integration and security gates.

A probe is `implement` only when the product does not already satisfy the
finding **and** the finding can be adopted without a new owner contract. It is
`close` when the product already satisfies the finding, when the probe itself
concludes that production behaviour must not change, or when the finding
belongs to a subsystem the product does not have yet.

## Inventory and decisions

### Backup, restore and checkpoint

| Probe | Decision | Reason |
|---|---|---|
| `SQLITE_BACKUP_VERIFICATION_MEMORY` | **implement** | The product fetched every payload of every table before validating anything, so verification memory grew linearly with the size of the store. Verification now streams one payload at a time (pull request #2998). |
| `SQLITE_BACKUP_WAL_CONCURRENCY` | close | The product publishes through the SQLite online backup API (`source.backup(target)`) and never copies the raw `.db` file, so the finding that a live-WAL backup must not copy the main file is already satisfied. |
| `SQLITE_BACKUP_SOURCE_PATH_IDENTITY` | close | The note's own decision is to keep production behaviour unchanged; a descriptor-relative mitigation needs a separate portability and WAL-sidecar design review. The product opens the source through its normal connection factory and claims no pathname identity. |
| `SQLITE_BACKUP_CALLBACK_ABORT` | close | Research-only by its own safety boundary. The product copies with the default single step, so the restart behaviour the probe describes cannot arise there. |
| `SQLITE_BACKUP_CONCURRENT_WRITES` | close | A duplicate of `SQLITE_ONLINE_BACKUP_WRITER_CHURN`: the progress callback of the online backup is not monotonic under concurrent writes, the completed backup is a consistent snapshot, and the risk is liveness rather than integrity. The note is in `main`, because the production queue merged #2995 before this record was written; it is kept as a duplicate and the branch is preserved. |
| `SQLITE_ONLINE_BACKUP_WRITER_CHURN` | close | The finding is a liveness risk for chunked backups. The product copies in one step, which holds the read transaction for the whole copy and cannot be restarted by a concurrent writer. |
| `SQLITE_BACKUP_ATOMIC_PUBLICATION` | close | The publication prototype stays a prototype. The note's coordination requirement for long-lived readers is already a precondition of the product's restore path, which requires the application to be stopped first. |
| `SQLITE_BACKUP_PUBLICATION_WAL_SIDECAR` | close | Duplicate of `SQLITE_RESTORE_WAL_SIDECARS`: stale WAL replay after replacing only the main database file is already characterized, and the product restore contract requires quiescence/checkpoint/sidecar handling. The fresh-reader case adds detail, not a new production mechanism. |
| `SQLITE_BACKUP_CRASH_BOUNDARIES` | close | Research-only by its own safety boundary; its staging and no-overwrite invariants are already what the product's restore implements. |
| `SQLITE_BACKUP_ORPHAN_CLEANUP` | close | The note requires a single-writer startup guarantee the application does not make. Exclusive-startup cleanup remains the precondition, so the prototype is not adopted. |
| `SQLITE_BACKUP_ORPHAN_CLEANUP_MULTIPROCESS` | close | The lock protocol is safe only while every cooperating writer holds the stable lock, and no production backup path does that yet. |
| `SQLITE_BACKUP_CLEANUP_DIRECTORY_DESCRIPTORS` | close | The probe demonstrates the limitation of the prototype against a hostile directory, not a product defect; the product has no startup sweep to protect. |
| `SQLITE_BACKUP_CHECKPOINT_INTERLEAVE` | close | Its digest and WAL-mode publication regressions already landed with the note, and the product publishes through the online-backup path. |
| `SQLITE_RESTORE_PUBLISH_CRASH_PROBE` | close | The sequence is a research candidate. The product's restore already stages on the same filesystem, validates before publishing, refuses to replace a symlink and keeps a pre-restore safety backup. |
| `SQLITE_RESTORE_REPLACEMENT_DURABILITY` | close | The note's recommendation is to keep production code unchanged on this evidence and to keep atomic visibility distinct from durable commit. |
| `SQLITE_RESTORE_WAL_SIDECARS` | close | Its candidate contract is what the product's restore already does: quiesce, checkpoint, stage, publish atomically, keep the pre-restore backup until the post-publication check passes. |
| `SQLITE_CHECKPOINT_PROCESS_CRASH_PROBE` | close | Research-only. The product keeps the durable checkpoint tuple and does not treat a checkpoint result as a reason to discard the database. |

### WAL and checkpoint behaviour

| Probe | Decision | Reason |
|---|---|---|
| `SQLITE_WAL_CHECKPOINT_STARVATION` | close | The product treats a busy `wal_checkpoint(TRUNCATE)` as a hard stop, which is exactly what the probe requires. The remedy is operational — stop the readers — not a code change. |
| `SQLITE_WAL_MULTI_READER_STARVATION` | close | The probe requires that a busy truncate stays a hard stop and that sidecars are not removed on that evidence; the product already refuses to publish on a busy checkpoint. |
| `SQLITE_WAL_AUTOCHECKPOINT_READER_RETENTION` | close | The product never relies on `wal_autocheckpoint`; it issues an explicit `TRUNCATE` checkpoint under operator control, so the auto-checkpoint threshold cannot be mistaken for a size cap. |
| `SQLITE_WAL_READER_PINNING` | close | No correctness defect is claimed; the guidance is operational (bounded read transactions). |
| `SQLITE_WAL_SNAPSHOT_UPGRADE` | close | The read-modify-write paths of the product (`update`, `delete`, `create_decision`) open their write transaction with `BEGIN IMMEDIATE`, and the remaining write paths write before they read, so a stale read-to-write upgrade is not reachable. The note itself states that it does not justify changing application transaction modes. |
| `SQLITE_WAL_TRANSACTION_BOUNDARIES` | close | A static survey of transaction boundaries; it produced no defect and changes no mode. |
| `SQLITE_WAL_RECOVERY_PROBE` | close | Research-only; the product keeps relying on its durable checkpoint tuple and its external-authority protocol. |
| `SQLITE_WRITER_LOCK_FAIRNESS` | close | A local characterisation of writer-slot acquisition fairness. The product makes no FIFO admission promise, and fairness would need an admission queue the product does not have; the probe is the harness that would measure such a queue if one were built. |
| `SQLITE_MULTIPROCESS_WRITER_FAIRNESS` | close | The multi-process counterpart: equal fixed-work completion with a varying retry volume and tail wait. The measurement characterises SQLite's own admission rather than a product contract, and the note states that it does not show FIFO admission. |
| `SQLITE_BUSY_ADMISSION_RETRY` | close | The prototype bounds a retry around `BEGIN IMMEDIATE` and classifies only the exact `SQLITE_BUSY` result as retryable, which is the right shape, but the note requires caller-specific metrics, cancellation semantics, transaction-level integration tests and an explicit idempotency and revalidation review before adoption. That is a per-caller contract, so the prototype is not wired into the connection factories. |

### Upload spool

| Probe | Decision | Reason |
|---|---|---|
| `ASGI_UPLOAD_SPOOL_ADMISSION` | close | A process-local byte budget, which the note states is not a production quota service. No production upload behaviour, request contract or deployment setting is changed. |
| `ASGI_UPLOAD_SPOOL_CANCELLATION` | close | The probe's requirements — parser consumes the staged file before context exit, cancellation semantics for parser subprocesses, reconciliation with live uploads — are the reasons the current in-memory route has not been replaced. |
| `UPLOAD_SPOOL_ORPHAN_CLEANUP` | close | The note requires a single-writer startup guarantee or a reviewed lease protocol; neither exists, so the prototype is not wired into startup. |
| `UPLOAD_SPOOL_DIRFD_ANCHORING` | close | The directory descriptor prevents root-path substitution but does not pin each child between inspection and unlink, so the note states the sweep must not be used without the exclusive-startup guarantee. |
| `UPLOAD_SPOOL_CONCURRENCY_PROTOCOL` | close | The note's decision is to keep the directory-descriptor sweep and the cooperative lock out of application startup. |

### External authority and quota

| Probe | Decision | Reason |
|---|---|---|
| `SQLITE_EXTERNAL_QUOTA_AUTHORITY_RECOVERY` | close | The note states that it does not justify moving quota enforcement to an external service without workload measurements and a separately reviewed threat model. |
| `SQLITE_EXTERNAL_AUTHORITY_CROSS_STORE_CRASH_PROBE` | close | A fault-injection model of cross-store commit windows, not a distributed transaction implementation; the product has no external authority client. |
| `EXTERNAL_QUOTA_AUTHORITY_CONTENTION` | close | Measures serialization and lock-wait behaviour on one host; it does not establish multi-host coordination, and the product has no authority service. |
| `QUOTA_AUTHORITY_EVENT_REPLAY` | close | The projection validates the reservation state machine in the prototype; the product has no external authority to replay. |
| `QUOTA_EVENT_CHAIN_INTEGRITY` | close | A linear hash-chain prototype for a journal the product does not maintain; the note frames the deployment guarantees as a decision to record, not as a code change. |
| `QUOTA_EVENT_SEMANTIC_AUDIT` | close | A measurement harness over placeholder chain digests; it is not an authority implementation. |
| `QUOTA_PAGED_CHECKPOINT_PUBLICATION` | close | The note pins the impossibility boundary for an anti-rollback external anchor. That anchor mechanism does not exist yet, so the note stays a boundary definition. |
| `ADMISSION_AUDIT_WRITE_AMPLIFICATION` | close | The note requires a benchmark on the real schema with realistic reservation counts before any conclusion; the admission ledger it describes is not a product surface. |
| `RECOVERY_QUORUM_INTERSECTION` | close | The finding was already implemented in the research prototype, which now rejects a `JOINT` target whose configuration ID equals the active configuration ID. The product has no external-anchor recovery path yet. |
| `SQLITE_GENERATION_COUNTER_EXHAUSTION` | close | The probe covers a helper with no counterpart in the product's quota or reservation path. |

### Open research pull requests

| Pull request | Decision | Reason |
|---|---|---|
| #2995 — SQLite backup restarts under concurrent writes | close | The question is already answered by the merged `SQLITE_ONLINE_BACKUP_WRITER_CHURN.md`, and the product copies in one step, so the probe cannot change product behaviour. The production queue merged this pull request before this record was written, so the note is in `main` as a recorded duplicate; the branch is preserved. |
| #2984 — WAL checkpoint modes under pinned readers | close | The checkpoint-mode and reader-starvation questions are already answered by the merged WAL notes listed above; the new notes add no new mechanism. The branch is preserved. |
| #2968 — independent checkpoint rollback witness | close | `QUOTA_PAGED_CHECKPOINT_PUBLICATION.md` is already in `main`, and the remaining prototypes describe a quorum witness for an external authority the product does not have. The branch is preserved. |

## What the decisions changed

One probe was adopted:

- **Streaming backup verification** (pull request #2998). `verify_backup()`
  validates one payload row at a time instead of materialising every table.
  The knowledge table stays mandatory, the optional payload tables stay
  optional, the returned knowledge-record count is unchanged, and a malformed
  payload still fails closed with the same exception boundary. The new test
  is a real guard: against the previous implementation it fails with a peak of
  5.6 MiB for 4.9 MiB of payload.

## Standing rule

A research pull request may only be merged when it states an `implement` or
`close` decision for itself, with the reason, and when that decision is
consistent with this record. A probe decided as `close` does not merge; its
finding is either already recorded in `main` or recorded here. A duplicate of
a closed probe is closed as a duplicate.

The requirement is enforced, not only documented.
`ops/research/check_research_decision.py` runs in CI and fails a pull request
that adds a research note without a recorded decision, or that adds a probe
without such a note. The gate fails closed: when the changed files cannot be
determined, the requirement cannot be verified and the run fails.

This stops the accumulation of probes that change nothing, and it makes the
remaining backlog visible: every probe that is still open has a question that
has not been answered yet.

## Scope and limitations

This record covers the fresh backup/WAL/checkpoint batch, the other probes of
the same wave, and the open research pull requests. Coverage was checked
against `main`: every research note added to `main` up to this commit is named
in one of the tables above. It is not a re-audit of
the research notes that are already merged in `main`: a scan of those notes
for an unimplemented product recommendation returns notes that state their own
result — "no production change proposed", "keep production behaviour
unchanged", or "before adoption, …" — and the two that carry an adoption
contract (`OUTBOX_CAPABILITY_REVOCATION_AND_EVIDENCE_LIFECYCLE.md` and
`OUTBOX_T2_IMPLEMENTATION_ACCEPTANCE_BLUEPRINT.md`) describe an outbox adapter
registry that the product does not contain, so they stay contracts for a
subsystem that does not exist yet.

A `close` decision is not a judgement that the probe was worthless. It records
that the product already satisfies the finding, or that adopting the finding
needs an owner contract that has not been given.
