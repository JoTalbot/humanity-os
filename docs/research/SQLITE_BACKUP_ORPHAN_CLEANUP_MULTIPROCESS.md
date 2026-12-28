# SQLite backup orphan cleanup: cross-process crash-recovery probe

## Research question

The original orphan-cleanup probe used separate file descriptors in one
process. That establishes a useful flock property, but it does not prove
that a cleanup process respects a backup writer in another process or that a
dead writer releases its lock so abandoned staging files can be reclaimed.

## Experiment

Run:

```sh
pytest -q tests/test_sqlite_backup_orphan_cleanup_multiprocess.py
```

The test starts a child Python process that:

1. opens the persistent maintenance lock file;
2. acquires an exclusive POSIX flock;
3. creates a matching staging database name and SQLite journal sidecar;
4. publishes a ready marker while retaining the lock.

The parent invokes the existing cleanup function while the child is alive.
Cleanup must return `busy` and preserve both files. The parent then terminates
the writer process without its normal unlock path. After the child exits, the
parent retries cleanup; the kernel-released advisory lock must permit removal
of both matching regular files.

## Expected invariant

- A cooperating live writer in a distinct process prevents cleanup.
- Process termination releases the kernel advisory lock.
- A subsequent cleanup pass removes only the exact staging name and its
  recognized sidecar; it does not depend on file age.
- The test always reaps its child process, including assertion-failure paths.

## Evidence boundary

This is a POSIX process-level coordination test against the existing
research-only prototype. It improves on the same-process file-descriptor probe,
but it is not a power-loss test, a hostile-directory defense, or proof that
all production backup writers acquire the lock. It does not validate
network-filesystem semantics, Windows portability, directory-descriptor race
hardening, or backup publication durability. The lock protocol remains safe
only when every cooperating writer holds the stable lock from before stage
creation through publication and cleanup.

No production backup path, schema, runtime, workflow, or deployment behavior
is changed. This is research evidence only.
