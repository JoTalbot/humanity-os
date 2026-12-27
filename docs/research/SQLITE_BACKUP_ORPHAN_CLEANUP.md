# SQLite backup orphan cleanup: advisory-lock coordination probe

## Question

The abrupt-exit experiment in the SQLite backup crash-boundary study showed
that same-directory staging keeps an incomplete snapshot away from the final
backup pathname, but a forced process exit can leave a staging database and
SQLite journal behind. Can a cleanup pass distinguish abandoned files from a
cooperating backup that is still active without relying on file age alone?

## Prototype model

`benchmarks/probe_sqlite_backup_orphan_cleanup.py` models a POSIX advisory
lock protocol:

1. Every cooperating backup writer opens one stable lock file in the
   application-owned backup directory and acquires an exclusive `flock`
   **before** creating a staging file.
2. The writer holds the lock through snapshot creation, verification,
   publication, and removal of the staging name.
3. Cleanup requests the same exclusive lock non-blockingly. If it is busy,
   cleanup skips the entire pass.
4. Once the lock is available, cleanup considers only exact staging-name
   matches and unlinks regular, single-link files. The probe includes the
   SQLite `-journal`, `-wal`, and `-shm` sidecar suffixes.

The lock file is deliberately persistent. Unlinking and recreating it can
split cooperating processes across different inodes and invalidate the
coordination protocol.

## Local probe result

On Linux, the probe returned PASS:

- A second open file description could not acquire the lock while the
  simulated writer held it; cleanup returned `busy` and preserved both
  staging and journal files.
- After lock release, cleanup removed the matching regular staging and
  journal files.
- A symlink using the staging naming pattern was skipped.
- An unrelated file was preserved.

This is a deterministic lock-behavior probe in one process using separate
file descriptors. It is not a multi-process scheduler, process-crash, or
real SQLite backup test. The earlier crash-boundary probe supplies the
abrupt-exit observation; this probe studies only cleanup coordination.

## What this does and does not establish

The model avoids age-only deletion **only if every writer follows the
protocol** and the lock implementation is reliable on the target filesystem.
It is not safe against non-cooperating processes that create, replace, or
mutate files in the backup directory. The directory must be private to the
application; production-grade path handling would need directory-descriptor
operations and a platform-specific no-follow strategy.

POSIX `flock` is not a portable Windows abstraction, and network or unusual
filesystems may not provide the assumed semantics. A single global exclusive
lock also serializes all backups and cleanup, potentially creating contention.
The probe does not measure that cost.

## Production gates (not performed)

Before adopting any cleanup design, separately validate:

- the backup directory's ownership, permissions, and symlink/path policy;
- lock behavior on every supported OS and filesystem;
- that all writers acquire the persistent lock before creating staging files;
- safe handling of partial publication, hard links, and SQLite sidecars;
- directory-descriptor-based enumeration and unlink behavior under races;
- contention and latency with concurrent backup workloads;
- crash/power-loss durability independently from process-exit cleanup.

A lock file must not be casually deleted as part of cleanup. No age threshold
or filename pattern alone proves that a file is abandoned.

## Safety boundary

Research-only prototype and note. No production source, schema, API, runtime,
workflow, deployment, or release behavior changed. No `BOARD.md` update was
made: open PR #2884 concurrently edits the shared board, so rule 13 requires
skipping the append. Agent 5 does not merge.
