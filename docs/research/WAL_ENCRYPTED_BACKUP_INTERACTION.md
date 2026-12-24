# SQLite WAL writes during encrypted backup creation

## Question

What happens when a consistent SQLite online backup is taken while a writer is
committing WAL transactions, and the resulting snapshot is then encrypted using
the repository's AES-256-GCM envelope helper?

This combines two previously separate mechanisms: online SQLite backup under
WAL writers and streaming encrypted-envelope resource scaling. It is a
research-only integration probe, not a production change.

## Source-level observations

- `KnowledgeStore.backup()` uses `sqlite3.Connection.backup()`, checks
  `PRAGMA integrity_check`, verifies the expected knowledge table, and removes
  an incomplete destination on failure.
- `encrypt_backup_file()` reads and encrypts the completed snapshot in 1 MiB
  chunks, authenticates the envelope header, writes the GCM tag, flushes, and
  fsyncs the new destination.
- Encrypted backup creation therefore has two sequential phases: materialize a
  plaintext SQLite snapshot in a private temporary directory, then stream that
  snapshot into the encrypted envelope. The online-backup phase and encryption
  phase do not overlap in the current helper contract.

## Probe

Run from an installed development checkout:

```bash
python benchmarks/probe_wal_encrypted_backup_interaction.py
```

The standard-library harness creates a disposable file-backed WAL database,
seeds deterministic rows, and compares:
1. an idle-writer online backup; and
2. an online backup while a background writer commits bounded transactions.

Both snapshots are checked with SQLite integrity_check, contiguous record IDs,
payload/hash equality, and consistent transaction markers. The resulting
snapshot is encrypted with the repository's exact `encrypt_backup_file()`
implementation. The report includes backup/encryption durations, snapshot and
envelope sizes, writer commit p50/p95, row counts, and process high-water RSS
delta.

Options `--rows`, `--writer-batches`, and `--batch-size` control fixture size
and concurrent write volume. The benchmark uses disposable temporary files and
a synthetic payload; it never opens a user's workspace database.

## Interpretation limits

- The synthetic table is not the full HUMANITY OS schema, migrations,
  authorship registry, indexes, triggers, or production row-size distribution.
- This does not measure multi-process contention, API/ASGI traffic, filesystem
  cache pressure, disk saturation, power-loss behavior, restore duration, or
  encrypted backup verification.
- The reported `ru_maxrss` delta is process high-water RSS in platform units;
  it is not PSS, peak system memory, or a production capacity estimate.
- SQLite's online backup API may restart work when the source changes. The probe
  records writer latency and validates a transaction-consistent snapshot, but
  does not establish a hard upper bound on backup duration under sustained load.
- No production tuning, WAL checkpoint policy, chunk-size change, or parallel
  backup recommendation follows from this synthetic probe.

## Adoption gates

Before any production conclusion, repeat with the real initialized schema and
representative document/source payload distributions; test multiple writer
processes, sustained writes, realistic storage, restore + verification, and
peak RSS/PSS. Preserve the existing authenticated envelope format and
fail-closed restore behavior. Do not stream a live SQLite database file
directly as a substitute for SQLite's online backup API.


## Local exploratory run

An equivalent local mechanism harness (not the checked-in CLI) ran on
Python 3.13.5 / SQLite 3.46.1 / cryptography 46.0.4. Both arms used a
70,000-row, 512-byte payload fixture and the same SQLite backup page settings:

| Scenario | Snapshot rows | Backup ms | Encryption ms | Snapshot bytes | Envelope bytes |
|---|---:|---:|---:|---:|---:|
| Idle writer | 70,000 | 284.33 | 212.91 | 47,919,104 | 47,919,178 |
| Concurrent writer | 70,000 | 1,301.65 | 154.83 | 47,927,296 | 47,927,370 |

The concurrent arm began with 20,000 rows and committed 500 transactions of
100 rows while backup ran. All 70,000 rows were present in the resulting
snapshot; integrity_check, contiguous IDs, payload hashes, and transaction
markers passed. Writer commit p50/p95 were 0.37 / 3.42 ms in that single run.
The idle arm had no writer commits. Envelope overhead was 74 bytes in both
cases.

These are single exploratory observations. The concurrent arm's longer backup
time is consistent with online-backup work overlapping active WAL writes, but
the run does not establish causality, a stable slowdown factor, or a bound.
Encryption times are noisy single samples and should not be compared as a
throughput claim. The local cryptography version was below the repository's
declared minimum, so exact-dependency CI remains necessary.
