# Privacy Model 0.1

## Scope and assumptions

HUMANITY OS 0.1 is a single-owner, local-first prototype. It is not a hosted multi-tenant service. Its default API boundary is loopback-only and authentication is required by default. The owner is responsible for operating-system access, device encryption, backup storage, and any network or reverse-proxy configuration around the host.

The project's mission and humanity-ownership direction do not establish a legal ownership structure, data-controller status, or a guarantee of confidentiality. Governance, jurisdiction, legal basis, and institutional accountability remain open decisions.

## Data categories

| Category | Examples | 0.1 handling |
| --- | --- | --- |
| Workspace content | Knowledge records, text/Markdown documents, document chunks, pending memory proposals, approved memory, claims, decisions | Stored locally; private visibility is the default |
| Provenance | Sources, evidence links, excerpts, locators and derivation lineage | Stored with associated knowledge |
| Historical records | Revisions, conflict decisions, evidence/claim assessments, reasoning runs | Append-only where implemented; included in portable export |
| Security audit metadata | Event type, timestamp and bounded subject | Stored locally and included in portable export; does not include password or session tokens |
| Authentication secrets | Argon2id password hash, session/CSRF token hashes, login throttle buckets | Stored locally; excluded from portable JSON export |
| Runtime secrets | Optional bearer token from environment configuration | Not stored in workspace tables; excluded from export |
| Derived/runtime data | SQLite indexes, schema internals, temporary files, process state | Recreated by the application or managed by the operator; not part of portable export |
| Operational copies | SQLite backups, portable exports, filesystem snapshots and host logs | Outside automatic lifecycle management; operator controls access and retention |

## Data flow boundaries

- The 0.1 application does not upload workspace content to a HUMANITY OS cloud service. Document ingestion accepts bounded UTF-8 text/Markdown and bounded PDF/DOCX binaries; parsing is isolated locally. It does not fetch URLs or execute Markdown/HTML. Model-provider processing remains disabled unless a provider is explicitly injected and an individual request opts in.
- The authenticated `/v1/answers/context` endpoint assembles bounded evidence from local chunks only. The `/v1/answers/validate` endpoint compares cited excerpts with the local source records; it does not persist answer text or assert semantic correctness. It returns source IDs, hashes and offsets; it does not call a model, persist prompts, or write memory. Retrieved text is untrusted data and may contain prompt injection. See [ANSWER_CONTEXT.md](ANSWER_CONTEXT.md).
- Memory proposals are not durable memory. Only a separate authenticated owner approval request creates an active memory item; model generation and document retrieval have no approval path. See [EXPLICIT_MEMORY.md](EXPLICIT_MEMORY.md).
- The model gateway contract is present, but no provider is configured by default and no network-backed provider is included. Any future provider connection must be explicit, documented, opt-in, and disclose the exact data sent. See [MODEL_GATEWAY.md](MODEL_GATEWAY.md).
- `POST /v1/answers` can send the query and bounded local excerpts only when the request explicitly sets `allow_provider_processing: true` and the host has injected a provider. It returns source-chunk citation metadata, does not persist prompts/completions, and does not claim semantic entailment. With the default unconfigured gateway, consent alone cannot activate outbound processing.
- The answer service rechecks the full retrieved chunks after model generation. If local evidence changed or disappeared during the provider call, the generated answer is discarded with HTTP 409 instead of being returned with stale provenance.

- The local API is loopback-only. A future remote-access mode requires a separate threat model, secure transport, identity, session, abuse-control and deployment review.
- Logs and backups are controlled by the host and operator. Operators must not place passwords, bearer tokens, session cookies or raw private content in logs or unprotected backup locations.

## Export and import

The versioned workspace export schema 1.5.0 contains domain records, provenance, text/Markdown content, extracted PDF/DOCX text and chunks, original binary bytes, parser metadata and source locators, pending memory proposals, approved memory and lifecycle events, Agent Runtime run/event metadata, append-only history, reasoning records and security audit metadata. Exports from schemas 1.0.0–1.4.0 remain importable. All source content is included in plaintext and must be protected like other private workspace content. SQLite backups can additionally be wrapped in a password-derived AES-256-GCM envelope using scrypt; the passphrase is not stored or recoverable by the application. Encrypted backup authentication detects wrong passphrases and file modification. Encrypted restore also writes an authenticated encrypted pre-restore safety backup before replacing the active database. It excludes owner identity/password hashes, session and CSRF hashes, login throttling buckets, environment bearer tokens, derived indexes and SQLite implementation metadata.

The export's SHA-256 digest detects accidental modification; it is not a signature, encryption, identity proof or authenticity guarantee. Anyone with access to an export can read its included personal content. Store exports encrypted and restrict access.

Portable import validates the version, exact table set, table columns, row shapes, digest, domain payloads and foreign-key integrity in a staging database. It creates a verified safety backup before replacing the active database. Authentication identity and live sessions are reset; configure a new owner password after import.

## Deletion and retention

Workspace deletion is an offline CLI operation requiring explicit confirmation and a verified pre-deletion safety backup. The service must be stopped. The command removes the active SQLite database and its WAL/SHM sidecars after checkpointing the WAL. Authenticated per-document deletion removes the active document text, chunks, and original binary; when approved/pending memory cites a document, the owner must explicitly confirm provenance detachment, which preserves memory content and records an append-only event.

This is not total erasure. The safety backup is deliberately retained, and portable exports, copied databases, snapshots, provider backups, host logs and storage-media remnants are outside the application's deletion boundary. Per-record knowledge deletion also retains immutable revision snapshots by design; use full workspace deletion when the intended operation is removal of the entire active local dataset. See [DATA_RETENTION.md](DATA_RETENTION.md) for operator guidance. 0.1 does not enforce automatic retention expiry or cryptographic erasure.

## User rights and governance limitations

0.1 provides owner-controlled local export, import and workspace deletion. The 0.3 foundation also stores principals, memberships, capabilities, workspace ownership, and resource authorship, but it does not enable additional human account access, invitations, delegated data-subject workflows, automated legal holds, formal consent management, jurisdiction-specific compliance guarantees, or independent certification. These remain release blockers for deployments that require them.

## Design principles

1. Minimize collection and external transmission.
2. Keep personal workspace content local by default.
3. Separate user content from authentication secrets.
4. Make export scope and deletion boundaries explicit.
5. Preserve auditability without exporting live credentials.
6. Require explicit owner action for destructive operations.
7. Do not claim stronger privacy, security, or erasure properties than the implementation demonstrates.


## 7. Workspace principals and personal-private fail-closed behavior

A workspace ID and a principal ID are separate parts of request identity. A missing principal is never interpreted as the local owner, and Owner/Admin capabilities do not override personal-private authorship.

- Personal-private Knowledge records, revisions, and derived resources are visible only to the recorded human author. Reads, lists, updates, deletes, history reads, and exports must apply the same author filter.
- When `principal_id` is null, private Knowledge records are hidden from reads and are not updateable/deletable through the store. If the authorship registry is missing, potentially private Knowledge rows and orphaned private history are hidden rather than treated as shared.
- Documents, chunks/source files, claims/relations, claim and evidence assessments, memory items/proposals/events, reasoning results, and agent runs/events preserve the corresponding parent authorship boundary.
- Workspace/knowledge exports require explicit non-empty workspace and principal identity. The HTTP export routes use the authenticated request context; local CLI backup/restore remains a separate owner-controlled full-database operation. Encrypted full-database restore preserves the resource-authorship row and private visibility, and a workspace Admin still cannot read the restored author's private record.
- Knowledge cursors are bound to the selected workspace, principal, and query. Memory proposal/library cursors are bound to the selected workspace, principal, and status. Cursor scope is a pagination-integrity guard; authorization and data visibility continue to be enforced by the underlying workspace/principal-filtered queries.
- The only application memoization identified in this path is the per-invocation reasoning assessment cache. It is local to one reasoning call and is not shared between workspaces or requests.

The current implementation and regression mapping are recorded in `docs/WORKSPACE_MIGRATION_INVENTORY.md`. Collaboration remains fail-closed until the exact-head PR checks and the separate release decision are complete.
