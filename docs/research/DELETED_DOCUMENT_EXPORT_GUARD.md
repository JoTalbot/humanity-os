# Deleted document authorship rows and workspace export gating

## Question

Does deleting a private document remove every registry row that can still affect a later workspace export?

## Source audit (main snapshot `fcf9dbb3f948096f07ebd1a7c58a2d3fcd4541aa`)

- `DocumentStore.delete()` starts an immediate transaction and deletes the document row. `document_chunks` and `document_sources` declare `ON DELETE CASCADE`, so their payload rows are removed with the document.
- The migration-created `resource_authorship` table uses polymorphic `(resource_type, resource_id)` keys and has no foreign key back to resource tables. Document deletion does not issue deletes for the `documents`, `document_chunks`, or `document_sources` authorship entries.
- `record_resource_authorship()` defaults to `visibility="personal_private"`; document, chunk, and binary-source authorship rows are private unless explicitly overridden.
- `KnowledgeStore.export_workspace()` checks `resource_authorship` for foreign personal-private rows before assembling its export. For ordinary document/chunk/source entries, this guard does not join back to a live resource row.

## Reproduction

`benchmarks/probe_deleted_private_document_export_guard.py` creates a minimal SQLite fixture with the same relevant FK and polymorphic-registry shape, then executes the document deletion and the document-related slice of the export privacy predicate.

Expected fixture result:

- Before deletion, a foreign private document correctly blocks the requester's export.
- After deletion, the three payload tables are empty, but three authorship rows remain and the same export guard still denies the export.
- Removing those registry rows in the fixture makes the guard allow export, assuming no other foreign-private resources exist.

This is a deterministic schema/query reproduction, not an invocation of `DocumentStore.delete()` or `KnowledgeStore.export_workspace()` themselves. The full guard SQL is copied into the probe and its four bind parameters are exercised. Additional assertions establish that candidate metadata cleanup allows the deleted-only fixture, a live foreign-private knowledge row still denies, and an orphan in another workspace does not affect the selected workspace. This does not establish a production incident or prove that the current single-owner/local-only deployment is affected. The impact is relevant to a collaborative workspace containing a private resource authored by another member.

## Interpretation

The deletion boundary removes document content and binary source rows from the active database, but leaves resource-author metadata. Because the export privacy gate treats that metadata as a live private resource, a deleted foreign-private document can continue to block aggregate workspace export.

This is a metadata-retention / export-availability coupling, not evidence that deleted document content remains in the active domain tables. It does not change the documented limitation that backups, portable exports, snapshots, and external copies are outside active-database deletion.

## Options for a production decision

1. Delete only the corresponding document/chunk/source authorship rows in the same transaction as document deletion. This reduces metadata residue but discards resource-attribution history; it needs an explicit retention decision and regression coverage.
2. Keep registry rows as audit metadata, but make export privacy checks distinguish live resources from intentionally retained tombstones. This requires a documented tombstone contract and careful treatment of event references.
3. Add a first-class deletion/tombstone record with minimal non-content metadata, then have export and audit code reason over that lifecycle explicitly.

Do not silently delete all authorship records or weaken the export guard. Any implementation must preserve fail-closed behavior for live foreign-private resources and test that a live private resource still blocks export while a deleted one follows the chosen retention contract.

## Evidence boundary

- Source audit: current-main Python source and schema.
- Synthetic SQLite probe: fixture-level FK cascade and complete copied export-predicate behavior; deleted-only DENY, cleanup ALLOW, live foreign-private DENY, cross-workspace isolation all asserted.
- Not run: production store integration tests, migration tests, pytest, Ruff, package build, or exact-head CI.
- No production code, schema, API, tests, auth/ACL, CI workflow, main, or foreign branch changes.
- OD-009 remains open; this research does not settle retention policy.
