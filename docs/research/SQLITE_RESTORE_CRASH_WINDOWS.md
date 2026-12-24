# Research: SQLite restore crash windows

## Question

What durable state is observable if a process terminates between the major steps of the current `KnowledgeStore.restore()` sequence?

## Source inspected

Current `main` at `d9983b0b217cea987d672cc4aec1579dfadf4b2f`, primarily `src/humanity_os/store.py`.

The restore path verifies the source backup, creates a safety backup, copies the source into a same-directory temporary SQLite file, verifies the staged copy, checkpoints the active database, removes active SQLite sidecars, atomically replaces the active database, and reinitializes the stores. The temporary file is removed in a Python `finally` block.

## Probe

Run:

```bash
python benchmarks/probe_restore_crash_windows.py
```

The standard-library-only harness creates disposable old/new SQLite databases and starts a separate worker for each injected termination point. The worker exits abruptly with `os._exit(73)`, bypassing Python cleanup. The parent reopens the active database and checks `integrity_check`, exact old/new payload digest, row count, initialization marker, safety-backup integrity, and leftover staging artifacts.

## Synthetic observations

Python 3.13.5 / SQLite 3.46.1; 1,000 rows in each synthetic database:

| Termination point | Active DB | Safety backup | Staging artifacts |
|---|---|---|---|
| After safety backup | Old, integrity OK | Valid | None |
| After staged copy | Old, integrity OK | Valid | Staged DB and its sidecars |
| After checkpoint | Old, integrity OK | Valid | Staged DB and its sidecars |
| After active sidecar unlink | Old, integrity OK | Valid | Staged DB and its sidecars |
| After atomic replace | New, integrity OK | Valid | Staged SQLite sidecars may remain |
| After reinitialization | New, integrity OK | Valid | Staged SQLite sidecars may remain |

The active database was always one complete snapshot in these runs; no mixed/partially copied payload was observed. Abrupt termination bypassed the `finally` cleanup, leaving temporary artifacts after staging began. The artifacts are operational clutter, not evidence of active-database corruption. The post-replace sidecars are associated with the temporary staging filename and require separate inspection before cleanup; do not delete them blindly.

## Interpretation and limits

- The sequence has a clear old/new visibility boundary at `os.replace()` in this synthetic local-filesystem model.
- The Python `finally` cleanup handles ordinary exceptions, not process death or power loss. Stale `.restore-*` artifacts can therefore remain after an abrupt process exit.
- The test is a process-termination experiment, not a power-cut test. It does not establish fsync/directory-entry durability across kernel crash, storage-controller behavior, network filesystems, or Windows semantics.
- The caller contract says the application must be stopped. This probe does not test concurrent live connections, multi-process races, or the safety of deleting sidecars while another process has the database open.
- No production data-loss defect or recovery guarantee is claimed.

## Research recommendations

1. Consider a narrowly scoped startup/operator diagnostic for stale `.restore-*.sqlite3*` artifacts, reporting paths and sizes without deleting them automatically.
2. If cleanup is ever automated, require a clear ownership/age rule and prove no restore process is active; never infer safety from filename alone.
3. A separate durability study would need explicit file and parent-directory fsync experiments plus a disposable VM/filesystem crash harness.
4. Keep the existing stop-all-processes precondition and safety-backup requirement. This research does not justify changing production restore behavior.

## Scope

Research-only prototype. No production code, tests, schema, dependencies, API, auth/ACL, CI workflows, or restore semantics changed.
