# SQLite backup destination publication: direct file vs staged atomic visibility

## Question

Can a concurrent observer open the final backup path while `KnowledgeStore.backup()` is still constructing the SQLite snapshot, and what visibility difference does same-directory staging make?

## Source observation

At the inspected repository `main` source, `src/humanity_os/store.py` implements `KnowledgeStore.backup()` by:

1. reserving the final destination with `os.open(..., O_CREAT | O_EXCL | O_WRONLY, 0o600)`;
2. closing that descriptor;
3. opening the reserved path as a SQLite destination and calling `source.backup(target)`;
4. running `PRAGMA integrity_check` and checking for the `knowledge` table;
5. unlinking the destination if a Python exception is caught.

The `O_EXCL` reservation preserves no-overwrite behavior and mode `0600`. However, the final pathname exists before SQLite has copied a complete database. A concurrent observer may therefore see an empty or incomplete database during the copy. The exception cleanup does not cover abrupt process termination, host failure, or power loss.

## Prototype

`benchmarks/probe_sqlite_backup_publication.py` compares direct-to-final creation with a same-directory staging file. The staged path is populated and integrity-checked before publication; `os.link(staging, final)` atomically creates the final name and retains no-overwrite semantics (it fails if the final name already exists). The temporary file is then unlinked.

Same-directory placement is intentional: hard links require both names to be on the same filesystem. The temporary file is created with `mkstemp` permissions (normally `0600`). The probe fsyncs the completed staging file before publication but does not claim directory-entry durability across every filesystem/platform.

## Expected evidence and limitations

- Direct-to-final: the final name is visible before the first backup page is copied; a reader can encounter SQLite errors or an incomplete schema.
- Staged publication: the final name remains absent throughout the copy and appears only after the completed file is published.
- The probe records visibility observations from a progress callback and validates final integrity/row count.
- This is a synthetic, single-process callback experiment. It does not simulate abrupt process death, power loss, concurrent OS scheduling, cross-process readers, network filesystems, or filesystem-specific hard-link semantics.
- It does not measure production backup latency or recommend a production change.

## Adoption gates (not performed)

Before considering production adoption, separately verify: platform/filesystem support for hard-link publication; directory fsync behavior and crash durability; cleanup of abandoned staging files; permission preservation; no-overwrite races; symlink/path handling; Windows behavior; and multi-process readers attempting to open the final name during copy. A portable alternative may require a platform-specific no-replace rename primitive or a carefully reviewed fallback.

## Safety boundary

Research-only benchmark and note. No production source, schema, API, workflow, credentials, runtime, deployment, or release behavior is changed. No BOARD.md append is made in this batch: live open PRs #2784, #2792, and #2736 are already editing BOARD.md, so the rule-13 conflict guard requires skipping the shared ledger append.
