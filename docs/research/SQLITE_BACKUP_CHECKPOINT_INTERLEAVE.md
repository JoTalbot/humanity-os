# SQLite online-backup and WAL-checkpoint interleaving

**Status:** research-only deterministic probe; no production behavior change.  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Question

Can a WAL writer commit and a separate `PASSIVE` checkpoint run from an online-backup progress callback without producing an inconsistent backup? Does the backup progress sequence expose a restart/rebase after the source changes?

This complements the existing backup/writer interleave probe: that probe verifies a coherent snapshot when a writer commits during `Connection.backup()`, but it does not explicitly run a checkpoint between backup steps. It also complements the WAL reader/checkpoint probes, which do not include the online-backup API.

## Method

`benchmarks/probe_sqlite_backup_checkpoint_interleave.py` creates a disposable WAL database with:

- a batch marker containing the expected row count;
- a generation watermark;
- records linked to each batch by a foreign key.

The online backup copies a bounded number of pages per step. On the first progress callback, a second connection commits a complete writer batch and advances the generation watermark in the same transaction. A third connection immediately runs `PRAGMA wal_checkpoint(PASSIVE)`. The backup then continues.

The resulting destination is checked using `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, marker-to-row counts, and generation-to-batch parity. The final source and backup row counts must agree. A streaming SHA-256 digest also covers every ordered `(batch_id, ordinal, payload)` tuple using fixed-width signed integer fields and an explicit payload-length prefix. The digest reads in 256-row batches, so it does not materialize the full record set in memory; a same-count payload edit changes the digest. It rejects non-integer SQLite identifier storage classes and non-TEXT payloads rather than truncating REAL values or silently changing the framed representation.

SQLite's default Python text decoder rejects malformed UTF-8 stored under TEXT affinity with `sqlite3.OperationalError` during row retrieval. A focused regression pins that fail-closed behavior: the digest does not receive replacement-decoded text or produce a misleading digest for invalid byte sequences.

Callback page-count/remaining observations are retained to detect a progress restart/rebase signal after the source write.

Run:

```sh
python benchmarks/probe_sqlite_backup_checkpoint_interleave.py --pages-per-step 1
pytest -q tests/test_sqlite_backup_checkpoint_interleave.py
```

## Local observation

Environment: Python 3.13.5, SQLite 3.46.1, local temporary filesystem. With 240 seed rows, a 24-row writer batch, 512-byte payloads, and both one-page and eight-page backup steps:

- the writer committed during backup and the passive checkpoint returned `(busy=0, log_frames=9, checkpointed_frames=9)`;
- backup progress exposed a rebase/restart signal as the source page count grew from 40 to 43;
- the destination contained all 264 rows, matching the final source, with generation/batch parity, `integrity_check=ok`, and zero foreign-key errors;
- the content digest comparison and same-row-count payload-mutation regression were added in the follow-up; post-change execution is pending;
- the WAL file still occupied 37,112 bytes after the passive checkpoint, illustrating why allocation size is not a direct measure of remaining checkpoint work.

The original focused pytest module passed all 6 cases before the digest follow-up. The current module now includes additional payload, storage-class, UTF-8, insertion-order, identity-substitution, and multi-fetch-batch regressions; this expanded module has not yet been executed. Ruff is not available in the connector runtime. These are small synthetic observations, not performance conclusions.

## Interpretation

The experiment exercises three concurrent SQLite roles in one process: online backup, a writer, and a passive checkpointer. A successful result means the final backup remained internally coherent under this deterministic interleave, the passive checkpoint call returned a non-busy result, and the ordered record identities/payloads matched the final source snapshot by digest. The digest is a practical content-equivalence check, not a cryptographic authenticity proof: it does not protect against an attacker who can rewrite both compared databases or the measurement code. The page-count/remaining trace can show whether backup work was restarted or rebased after the source changed.

`PASSIVE` is intentionally used: it attempts checkpoint progress without waiting for readers or writers. Its `(busy, log_frames, checkpointed_frames)` tuple must be interpreted as progress evidence; WAL file size alone is not a reliable measure of remaining checkpoint work. This probe does not infer that every WAL frame must be checkpointed during backup.

## Limits

- Synthetic schema and local temporary filesystem only; no production `KnowledgeStore` instance is exercised.
- The digest covers the `records` table's ordered identity and payload, not schema objects, indexes, triggers, all database pages, or external files; structural checks remain separate. SHA-256 equality is evidence of content equivalence for this selected projection, not proof of backup authenticity.
- Invalid UTF-8 TEXT is rejected by SQLite's default decoder before digest framing; this is a read failure, not a digest-level validation of raw database bytes.
- One writer commit and one passive checkpoint are injected. This is not a sustained-write or starvation benchmark.
- The test does not characterize FULL, RESTART, or TRUNCATE checkpoint blocking; those modes have different waiting semantics and require separate bounded-time experiments.
- It does not establish power-loss, OS-crash, storage-cache, network-filesystem, multi-host, or cross-platform durability.
- The backup's internal restart/rebase behavior is SQLite implementation behavior, not an application-level consistency defect by itself.
- No SQLite pragmas, application transaction boundaries, backup defaults, or production code are changed.

## Decision

Keep production backup and checkpoint policy unchanged. Treat this as mechanism-level evidence only. A production decision requires repeated size-scaled runs, sustained writer rates, concurrent reader snapshots, all checkpoint modes, actual store-schema verification, digest CPU/throughput measurements, and measurements on the supported deployment filesystem.

## References

- SQLite WAL and checkpoint behavior: https://www.sqlite.org/wal.html
- SQLite Online Backup API: https://www.sqlite.org/backup.html
- SQLite backup locking and step semantics: https://www.sqlite.org/c3ref/backup_finish.html


## Digest boundary follow-up

The focused regression module now also pins two independent properties of the digest:
- changing a record's (batch_id, ordinal) identity while keeping the total row count and payload values unchanged changes the digest;
- a 513-row fixture crosses the 256-row fetchmany() boundary twice, exercising the streaming loop rather than only its first batch.

These tests protect against a count-preserving identity substitution and accidental truncation at a fetch boundary. They do not establish a memory ceiling for arbitrary payload sizes: each fetched batch still holds up to 256 decoded payload values, so peak Python memory depends on payload width. The digest remains a projection check, not a whole-file checksum or authenticity mechanism.

The new regressions were added after the previously recorded validation. They have not been executed on this branch head; exact-head CI must validate them before any pass is claimed.
