# Data Retention and Disposal Policy 0.1

This policy describes what the local prototype retains and what its export and deletion commands can actually remove. It is an operator policy, not an automated retention engine.

## Retention classes

| Data class | Default behavior | Operator responsibility |
| --- | --- | --- |
| Active workspace database | Retained until the owner deletes or replaces it | Protect the host and database; keep the service local-only |
| Knowledge revisions, decisions, claims and assessments | Append-only history; no automatic expiry | Treat as user-owned workspace history; export before destructive changes |
| Authentication audit events | Append-only and included in portable exports | Review privacy needs before sharing an export; events contain metadata, not credentials or raw IP addresses |
| Password hashes, sessions, CSRF hashes and login limits | Stored only in the local database; excluded from portable exports | Reconfigure the owner password after portable import; do not copy live database files casually |
| Portable JSON exports | Remain until manually deleted | Encrypt storage, restrict access, and remove obsolete copies |
| SQLite backups and pre-operation safety backups | Remain until manually deleted; the application does not expire them | Verify backups, retain at least one encrypted offline recovery copy, and delete obsolete copies under owner control |
| SQLite WAL/SHM sidecars | Managed by SQLite while the database is active | Never delete live sidecars; stop the service and create a verified backup before offline disposal |
| OS snapshots, cloud/provider backups and other external copies | Outside application control | Configure retention and deletion with each host, filesystem and provider |
| Application/service logs | Outside the workspace export | Configure host log rotation and ensure secrets are not logged |

## Recommended operator baseline

For a single-owner local node, the suggested starting policy is:

- Keep routine encrypted backups for 30 days. HUMANITY OS supports password-encrypted SQLite backup files; keep the passphrase separately in a trusted password manager.
- Keep at least one verified offline backup while the workspace is in active use.
- Keep a pre-import or pre-deletion safety backup until the owner has verified the resulting state and explicitly decides whether to retain or delete that recovery copy.
- Remove obsolete portable exports and backups manually after confirming that another required recovery copy exists.
- Review external snapshots and provider retention separately; deleting the active database does not delete those copies.

These are recommendations, not enforced defaults. HUMANITY OS 0.1 performs no automatic backup expiry or retention-based deletion. Use `humanity-os --encrypted-backup-to PATH` to create an authenticated encrypted backup and `--verify-encrypted-backup PATH` to authenticate and validate it. The passphrase is not recoverable by the application. Encrypted restore currently creates a plaintext pre-restore safety backup at the supplied `--safety-backup` path; store that path on encrypted storage and protect it as sensitive data.

## Deletion boundaries

The offline `--delete-workspace` command requires a separate verified safety backup and explicit confirmation. It removes the active SQLite database and its `-wal` and `-shm` sidecars after the operator stops the service. It does not remove the safety backup, portable exports, copied databases, filesystem snapshots, provider backups, host logs or storage-media remanence.

Portable import replaces the active database only after creating a verified pre-import backup. It does not migrate owner credentials or active sessions. A new owner password must be configured after import.

The project does not claim cryptographic erasure, physical-media sanitization or deletion from external backup systems. Where stronger disposal is required, operators must use encrypted storage and follow the host/provider's documented key-destruction and retention controls.

## Release boundary

A future release may add a reviewed retention configuration and auditable backup inventory. Automatic deletion must not be introduced until retention defaults, recovery guarantees, backup discovery and owner approval behavior have explicit contracts and tests.

## Document content and deletion

Text/Markdown content, extracted PDF/DOCX text and chunks, parser locators, and retained PDF/DOCX originals are stored in the active SQLite database and included in portable workspace exports (schema 1.5.0). Export files and safety backups therefore contain full source material.

The authenticated `DELETE /v1/documents/{document_id}` operation removes the document, its chunks, and its retained original binary from the active workspace transactionally. A knowledge-record DELETE remains a different operation: immutable revision snapshots are retained, and a record referenced by a conflict cannot be deleted until that conflict is resolved. If pending or approved memory references the document, deletion is refused by default. The owner must explicitly pass `detach_memory_sources=true`; this preserves the memory text, clears its document/chunk citation fields, and appends a `source_detached` event to memory history. The detachment event is portable and does not imply that the source still exists.

Deletion affects only the active workspace database. Existing JSON exports, SQLite backups, copied databases, snapshots, and storage-media remnants are not erased. This is not cryptographic erasure. No automatic document retention expiry is implemented; protect and dispose of all copies as sensitive personal data.

## Explicit memory

Pending memory proposals, approved memory items and append-only lifecycle events are stored in the local SQLite database and included in workspace exports (schema 1.5.0). Archiving changes visibility in the memory lifecycle but does not erase content or event history. Document-source detachment is separately audited and preserves memory text. The current prototype has no independent memory-item deletion or automatic expiry workflow.
