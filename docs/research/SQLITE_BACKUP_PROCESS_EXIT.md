# Abrupt process termination before SQLite backup publication

Decision: close

**Status:** research-only confirmation  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Question

Does the pre-manifest recovery invariant survive abrupt process termination, rather than only a Python exception raised inside the publisher?

## Experiment

The regression `tests/test_sqlite_backup_process_exit.py` launches a separate Python process against a store that already has a published generation. The child completes the SQLite backup, validates it, renames the new generation into its immutable final name, and then calls `os._exit(73)` immediately before replacing `CURRENT.json`.

The parent process verifies all of the following:

- The child exited with the injected non-zero status, without running Python cleanup handlers.
- `CURRENT.json` remains byte-for-byte equivalent at the decoded JSON level to the previous manifest.
- A fresh reader still opens the previous generation and reads its original value.
- The newly completed generation remains as an orphan and passes SQLite `integrity_check`.

This is a deterministic process-termination experiment. It exercises abrupt user-process exit and bypasses `finally` cleanup, but it does not simulate kernel panic, power loss, storage-controller caches, torn writes, or loss of filesystem metadata.

## Finding

The tested pre-pointer invariant holds under abrupt process exit: the manifest remains the sole publication authority, and a completed generation that is not referenced by it must not be promoted automatically. The orphan is retained for diagnosis; no recovery scanner or deletion policy is introduced.

## Limits and follow-up

The test runs on the CI host's filesystem and does not establish power-loss durability or behavior on network filesystems. A future durability study would need disposable VM or hardware-backed crash testing across the explicitly supported OS/filesystem matrix. The post-pointer-replacement / pre-directory-fsync boundary remains a separate UNKNOWN outcome and is not covered by this experiment.

No production runtime, backup API, schema, or default behavior changes.
