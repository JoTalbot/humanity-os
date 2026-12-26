# Document deduplication uniqueness scope

**Status:** research-only schema reproduction; no production defect or incident is asserted.

## Source observation

On the audited `main` snapshot, `src/humanity_os/documents.py` creates the `documents` table with `content_hash TEXT NOT NULL UNIQUE` alongside a separate `workspace_id TEXT NOT NULL` column. Both text and binary ingestion derive `content_hash` from normalized extracted text and insert the row under the active workspace. The binary source's original-byte `source_sha256` is stored separately in `document_sources`; it does not participate in the document uniqueness constraint.

Consequently, the uniqueness key is repository-wide/database-wide rather than workspace-scoped. If two workspaces ingest the same normalized text, the second insert encounters the global unique constraint even though its workspace differs. The existing integrity-error translation reports a generic identical-content error. This can couple availability across workspace boundaries and, depending on API observability, may expose a coarse duplicate-existence signal.

## Checked-in probe

Run:

```sh
python benchmarks/probe_document_dedup_workspace_scope.py
```

The stdlib SQLite micro-probe reproduces the two constraint shapes:

- Global `UNIQUE(content_hash)`: first workspace inserts; a second workspace with the same hash is rejected.
- Composite `UNIQUE(workspace_id, content_hash)`: repeated content in one workspace is rejected, while the same hash in another workspace is accepted.

Expected assertions are deterministic and require no external dependencies.

## Interpretation and design options

1. **Keep global uniqueness intentionally.** This maximizes cross-workspace deduplication but makes one workspace's content affect another workspace's ability to ingest it. This is difficult to reconcile with strong tenant isolation unless the shared-dedup contract is explicit and its side channels are accepted.
2. **Scope uniqueness to workspace.** A composite unique key preserves per-workspace deduplication while allowing independent copies. This is the simplest isolation-aligned model, but it may require migration/index changes and review of every query/upsert/import path that assumes globally unique content hashes.
3. **Separate source identity from extracted-content identity.** Preserve original-byte SHA-256 for provenance, and use a workspace-scoped normalized-content key for deduplication. This avoids treating different source files with identical extracted text as the same source object.

## Limits / adoption gates

- The probe reproduces SQLite constraint semantics; it does not instantiate `DocumentStore`, parse real PDF/DOCX files, call an API route, or exercise migration/import/export code.
- No timing, throughput, corpus, privacy-attack, or production impact measurement is claimed.
- Before any schema change: audit migration history, foreign keys, indexes, export/import semantics, source-row cardinality, and existing duplicate handling; add multi-workspace integration tests proving no cross-workspace existence/availability signal and no regressions in same-workspace deduplication.
- Keep non-owner `/v1/*` access fail-closed, loopback-only deployment, and collaborators disabled until the full acceptance gate is complete.
