# Immutable SQLite backup generations and atomic manifest publication

**Decision: implement**

**Status:** research prototype; not production backup policy.  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Design

Do not replace a mutable destination database pathname. Store each completed
backup as a uniquely named, immutable SQLite generation:

- `generation-<random-id>.sqlite` is created as a same-directory staging file.
- SQLite's online backup API copies a consistent source snapshot into staging.
- The target is checked with `integrity_check` and `foreign_key_check`.
- The completed generation file is fsynced, renamed to its unique final name,
  and the containing directory is fsynced.
- A small `CURRENT.json` manifest containing the generation filename and
  SHA-256 is written, fsynced, atomically replaced, and followed by a directory
  fsync. The manifest is the only mutable publication pointer.

Readers read and validate the manifest once, verify the selected generation's
digest, then open that immutable file read-only. An already-open reader remains
on its original generation while later publishers advance the manifest. New
readers observe either the previous or next complete manifest, never a
main-file/WAL-sidecar mixture.

## Crash-state analysis

| Crash point | Expected state |
| --- | --- |
| During source backup / before generation rename | Previous manifest remains current; incomplete staging file may remain |
| After generation rename, before manifest replacement | Previous manifest remains current; complete but unreferenced generation is an orphan |
| During manifest staging write | Previous manifest remains current; manifest staging file may remain |
| After atomic manifest replacement | New generation is visible; if the following directory fsync fails, the call reports failure but the visible pointer has changed and power-loss durability is unknown |
| During reader lifetime while a new generation is published | Reader remains attached to its immutable generation |

Concurrent publishers currently use atomic last-writer-wins manifest replacement;
there is no compare-and-swap or publisher lock. Each completed generation is
unique and valid, and the manifest should reference one complete generation,
but callers needing publication ordering must serialize publishers externally.
The prototype does not automatically delete staging files or old generations.
Age alone is not proof that a publisher or reader is gone. Safe garbage
collection needs an explicit lease/reference protocol or an offline maintenance
window. This is an intentional disk-usage tradeoff, not an omission to hide.

## Validation scope

`tests/test_sqlite_backup_generations.py` covers:
- an open reader retaining generation N while a new reader sees N+1;
- simulated failure before manifest replacement, preserving the old current
  generation while leaving a complete orphan;
- rejection of path traversal in manifest filenames and digest tampering;
- the visible-new-pointer / reported-failure state when directory fsync fails after manifest replacement.

These include deterministic single-process fault-injection tests and a
multi-process simultaneous-publisher probe. They do not prove power-loss
durability or serialize publication order. Multi-process
reader/writer contention, power-loss durability on supported filesystems,
the post-replacement directory-fsync failure state is characterized but still
requires filesystem-specific power-loss testing, and safe generation
reclamation remains required before production adoption.

## Decision rationale

Implement the immutable-generation + atomic-manifest design as the research
direction. Do not adopt it in `KnowledgeStore` yet. The prototype deliberately
does not add automatic garbage collection, does not modify production backup
or restore behavior, and does not claim cross-platform durability guarantees.
