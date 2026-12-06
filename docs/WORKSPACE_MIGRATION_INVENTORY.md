# 0.3 Workspace Migration Inventory

Status: engineering inventory based on the current `main` implementation; no schema or runtime behavior is changed by this document.

## 1. Authentication and request identity

Current implementation facts after the first 0.3a migration:

- `src/humanity_os/auth.py` still owns the legacy `owner_identity` credential and login throttling, alongside opaque sessions and append-only authentication audit events.
- `owner_identity` remains a singleton row (`id = 1`) with one Argon2id password hash. Its credential hash is preserved during migration; this first slice does not yet implement multiple human login accounts.
- `auth_sessions` now has a nullable `principal_id` foreign key. Pre-migration sessions without an identity binding are revoked during the one-time migration; new browser sessions are created for an active principal.
- `principals`, `workspaces`, `workspace_memberships`, `service_identities`, `principal_credentials`, and `schema_migrations` are created by the central transactional migration runner in `src/humanity_os/schema.py`.
- The legacy Argon2id owner hash is copied into `principal_credentials` and remains mirrored in `owner_identity` during the transition. Password verification and rotation use the principal-scoped credential; a revoked credential cannot fall back to the legacy mirror.
- The existing owner is backfilled as `principal:local-owner`, with one private personal workspace (`workspace:local-owner`) and an active Owner membership. A database trigger prevents removal/demotion of the last active workspace owner.
- Browser-session middleware exposes `request.state.principal_id`; `request.state.workspace_id` remains unset until workspace-aware routing and authorization are implemented.
- Login throttling still uses the shared `owner` bucket plus a hashed source-IP bucket; account-specific throttling will be required when multiple login identities are introduced.
- The optional `HUMANITY_OS_API_TOKEN` remains one shared bearer credential and does not identify a distinct human. It must not become a multi-user authorization bypass.
- Authentication audit events still use an event type and free-form subject; actor/workspace attribution is a later migration that must preserve the portable export contract.
- The ASGI middleware enforces loopback-only access. This boundary remains in force; 0.3 does not enable remote access.

Consequences for 0.3:

1. Authentication must resolve a stable principal ID before workspace authorization runs.
2. Session rows need a principal reference and revocation must be checked against current membership on every request.
3. A shared bearer token cannot safely represent several humans. It must remain a single explicitly scoped service credential or be retired from human-facing multi-user flows; it must never silently impersonate an arbitrary member.
4. Login throttling must be keyed by the actual account/principal as well as the existing privacy-preserving source bucket.
5. Audit events need a stable actor reference and optional workspace context, while preserving historical event rows and their original meaning.
6. CLI maintenance and background agents need explicit service/worker identities, not a fabricated human principal.

## 2. Workspace-scoped data tables

The current portable export schema 1.5.0 identifies the following domain tables. They are all candidates for explicit workspace ownership unless a later design gives a specific table a different ownership model.

| Store/module | Tables | Important relationships / constraints |
|---|---|---|
| `store.py` | `knowledge`, `knowledge_revisions`, `decisions`, `knowledge_conflicts`, `evidence_assessments` | Revisions refer to a knowledge record by `record_id`; conflicts connect two knowledge IDs; evidence assessments refer to knowledge IDs. Revisions, decisions, and evidence assessments are append-only/immutable by trigger. |
| `documents.py` | `documents`, `document_chunks`, `document_sources` | Chunks and source binaries belong to a document; child rows cascade on document deletion. Content hashes are unique in the current database, which must be reviewed before becoming workspace-local uniqueness. |
| `memory.py` | `memory_proposals`, `memory_items`, `memory_events` | Items reference proposals; events reference proposals and/or memory items; event history is append-only. Proposals and approved memory have document/chunk source references. |
| `agent_runtime.py` | `agent_runs`, `agent_events` | Events reference runs; run leases and worker IDs are operational state. A run must record both its initiating principal and workspace, while worker identity remains a separate service identity. |
| `claim_graph.py` | `claims`, `claim_relations` | Claims reference knowledge; relations connect claims. Both tables are append-only. Cross-workspace links must be rejected at the database/service boundary. |
| `claim_assessments.py` | `claim_assessments` | Assessments reference claims and are append-only. |
| `reasoning.py` | `reasoning_runs` | Immutable derived reports must be scoped to the workspace and source snapshot used to create them. |

Authentication-only tables currently outside the portable domain export:

- `owner_identity` — singleton credential record.
- `auth_sessions` — opaque session and CSRF digests.
- `auth_login_limits` — throttling buckets.
- `principal_credentials` — principal-bound password credential hashes; never included in portable workspace export.
- `auth_audit_events` — append-only security event history; this table is included in portable export schema 1.5.0 and is not an extra table outside that export.

The `auth_audit_events` table is included in the portable export as security audit metadata; it is listed separately below because it is authentication-owned and must gain actor/workspace attribution without losing historical meaning. The exact set and columns above must be reconciled against the actual SQLite catalog on every supported legacy schema before a migration is released. The portable export's table list is not a substitute for catalog inspection: operational tables and newer extension tables may not be part of that export.

## 3. API surface requiring workspace scoping

The current `app.py` exposes global authenticated route families for:

- authentication and session management;
- decisions and conflicts;
- claims, claim relations, claim assessments, and reasoning runs;
- evidence assessments and evidence-independence reports;
- memory proposals, approvals/rejections, memory items, lifecycle events;
- document ingestion, document listing, source retrieval, deletion, search, and context preparation;
- agent discovery, tools, invocation, runs, and events;
- model capability/generation and document-answer workflows;
- knowledge CRUD, search, revisions, exports, and full workspace export.

The migration cannot be considered complete when only `/v1/knowledge` has a `workspace_id`. Every route above must either resolve a validated workspace scope or be explicitly classified as global infrastructure/identity administration. Background operations, citation resolution, pagination cursors, exports, and source downloads require the same scope.

## 4. Data model hazards to resolve during implementation

- **JSON payload duplication:** several domain tables store a complete Pydantic payload in a `payload` column. Any workspace migration must keep the relational `workspace_id` authoritative and ensure serialized payload fields cannot override it.
- **Uniqueness scope:** current global unique constraints (for example document content hashes and memory content hashes) may reveal that another workspace already has the same content. Decide which constraints should be global integrity constraints and which should become `UNIQUE(workspace_id, ...)`.
- **Cross-table integrity:** SQLite composite foreign keys require matching unique parent keys. Same-workspace ownership for knowledge/revision, document/chunk/source, proposal/memory/event, claim/relation/assessment, conflict endpoints, and agent run/event edges needs explicit composite-key design or transactionally enforced service constraints backed by negative tests.
- **Immutable history:** adding ownership must not rewrite, delete, or regenerate existing revision/event rows. Migration metadata must be separate from the immutable domain event history.
- **Append-only triggers:** existing triggers reject update/delete on several tables. The migration must be designed around additive columns/table rebuilds with foreign keys safely disabled only within a controlled transaction when SQLite requires it, followed by `foreign_key_check`.
- **Store initialization:** stores initialize tables independently and some use local additive `ALTER TABLE` migrations. A central schema migration/version mechanism is required before coordinating multi-table tenant migration; otherwise application startup can expose a partially upgraded schema.
- **Workspace export/import:** the portable schema currently exports workspace data but excludes owner credentials and live sessions. A future multi-workspace export must state whether it exports one workspace or all workspaces and must never silently bundle unrelated workspaces.
- **Agent authority:** agent IDs and worker leases are not human identities. The initiating principal, workspace, allowed capabilities, and approval provenance must be stored separately.
- **Service token:** the current shared bearer token is not multi-user authentication and must not bypass per-workspace authorization.

## 5. Safe implementation order and current progress

1. **Done in the first 0.3a slice:** central schema-version registry and transactional migration runner in `schema.py`.
2. **Done in the first 0.3a slice:** additive principals, workspaces, memberships, and service-identity tables; one private personal workspace and Owner membership are backfilled for the legacy owner.
3. **Done in the first 0.3a slice:** session rows gain a principal reference; unbound legacy sessions are revoked; request middleware resolves the active principal; a database guard preserves the last active workspace owner.
4. **Next:** build catalog-driven migration fixtures from exact supported legacy schemas and verify backup/restore behavior.
5. Add `workspace_id` to every domain table, preserve IDs/history, and enforce same-workspace relationships and indexes.
6. Introduce a deny-by-default authorization service and resolve workspace context from active membership on each request.
7. Convert every route, store method, search, export, citation, and background task to require a scoped context.
8. Add cross-workspace negative tests for every resource family before any invitation endpoint exists.
9. Only after the previous steps pass, add owner-created, single-use, expiring invitation enrollment and membership administration.
10. Keep loopback-only network restrictions. Remote access requires a separately approved deployment/security design and account recovery/MFA design.

The five governance decisions are approved and recorded in `COLLABORATIVE_WORKSPACES.md`. Approval does not mean that later slices or remote access have shipped.
