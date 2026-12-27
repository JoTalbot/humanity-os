# SQLite backup publication: abrupt-process-exit boundaries

## Question

What remains visible if the process terminates without running Python cleanup
handlers while `sqlite3.Connection.backup()` is still copying pages? Does
same-directory staging preserve the no-overwrite property at publication?

## Probe

`benchmarks/probe_sqlite_backup_crash_boundaries.py` creates a synthetic
SQLite source and starts a child process for each strategy:

- **Direct final path:** reserve the final name with `O_CREAT | O_EXCL`, then
  copy the snapshot directly into it.
- **Staged path:** create a same-directory temporary file, copy into it, then
  publish with `os.link(staging, final)`.

The child calls `os._exit()` from the backup progress callback while pages
remain. This intentionally bypasses `finally` and exception handlers. The
parent inspects the final path and any staging leftovers. A separate case
checks that hard-link publication rejects an already-existing destination,
preserves its bytes, and permits removal of the staging file.

## Observed result

On Python 3.13.5 / SQLite 3.46.1, using 12,000 rows with 1,024-byte payloads:

- Direct-to-final left the final pathname present, but it could not expose the
  expected `records` table after the forced exit.
- Staging left the final pathname absent. The staging database and its SQLite
  journal remained as orphaned files.
- Hard-link publication rejected an existing destination with
  `FileExistsError`; the sentinel bytes were unchanged and the staging file
  was removed.

The direct strategy therefore leaves a misleading final name after abrupt
process exit. Staging improves publication visibility but does not by itself
provide orphan cleanup or crash durability.

## Operational implications (not implementation recommendations)

A production design based on staging would still need a separately reviewed
orphan policy. Candidate policies include an explicit maintenance command or
startup cleanup restricted to a private, application-owned backup directory
and a strict staging-name pattern. Cleanup must not delete arbitrary files,
follow symlinks, race active backups, or infer ownership from age alone.
Cross-process locking or unique per-operation staging names may be required.

A durability claim would additionally require platform-specific file and
directory synchronization analysis. This probe does not test power loss,
kernel crash, directory-entry persistence, network filesystems, Windows
semantics, cross-process reader scheduling, or production-scale latency.

## Reproduction

```bash
python benchmarks/probe_sqlite_backup_crash_boundaries.py
```

The JSON output includes interpreter/SQLite versions, child exit codes,
final-path integrity and row counts, staging leftovers, and the no-overwrite
result. A passing result means only that the stated synthetic invariants held
for this run.

## Safety boundary

Research artifacts only. No production code, schema, API, workflow, credentials,
runtime, deployment, or release behavior is changed. The probe does not modify
`BOARD.md`: current open PRs #2784, #2792, and #2736 are known BOARD.md editors,
so rule 13 requires skipping the shared-board append when there is a conflict.
