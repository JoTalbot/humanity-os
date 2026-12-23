# SQLite restore process-termination matrix

## Purpose

This probe complements the source-level restore audit in R10 by exercising
process-termination boundaries around a simplified SQLite snapshot replacement
sequence. It is intended to check the expected old-or-new visibility boundary
and the pre-restore safety-backup invariant.

Run:

```sh
python benchmarks/probe_sqlite_restore_crash_matrix.py
```

The probe uses only the Python standard library and a temporary directory. A
spawned child process performs the replacement sequence; the parent terminates
it at a named boundary and then reopens the database independently.

## Boundaries covered

| Boundary | Expected active database | Expected safety backup |
| --- | --- | --- |
| Before safety backup | old | absent |
| After safety backup | old | old |
| After staged copy | old | old |
| After staged verification | old | old |
| After WAL checkpoint | old | old |
| After sidecar cleanup | old | old |
| After atomic replacement | new | old |

Every present database is checked with `PRAGMA integrity_check` and its
payload is read after the child has exited.

## Local evidence

Executed the committed probe logic in the available Linux/Python environment. All seven forced process-termination boundaries passed. At each boundary the active database reopened with `PRAGMA integrity_check = ok`; the active payload remained `old` through sidecar cleanup and became `new` only after replacement. The safety backup was absent before it was created and contained the `old` payload at every later boundary. The child exited from SIGTERM (exit code -15). These are single-environment synthetic process-kill observations, not power-loss evidence.

## Interpretation

The probe models the ordering visible in `KnowledgeStore.restore()`: verify
source, create a separate safety backup, stage a copy in the database directory,
verify staging, checkpoint the active database, remove SQLite sidecars, and
replace the active path with `os.replace()`.

A passing result supports only this narrow process-termination model. It does
not execute `KnowledgeStore.restore()`, prove behavior with real concurrent
application connections, test SQLite recovery after kernel/power failure, or
establish persistence across storage-controller caches. The model does not
claim that `os.replace()` alone provides power-loss durability.

A killed process can leave an orphaned staging file because Python's
`finally` block does not run after forced termination. The temporary test
directory is removed by the parent after each complete run; production orphan
cleanup remains a separate operational question.

## Acceptance follow-up

Before treating restore as power-loss durable, test on supported filesystems
and storage configurations with explicit file and directory synchronization
policy, controlled VM power-off or block-device fault injection, and recovery
verification from an independent process. Keep the safety backup until the
restored database has passed post-restart validation.
