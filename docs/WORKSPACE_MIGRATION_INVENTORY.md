# 0.3 Workspace Migration Inventory

Status: historical migration inventory retained as design context. The current batch has implemented the schema, authorship, scoped-store, export/import, and capability foundations described below; the live boundary still denies non-owner `/v1/*` access until collaborative account workflows are complete.

## 1. Authentication and request identity

Current implementation facts after the first 0.3a migration:

- `src/humanity_os/auth.py` still owns the legacy `owner_identity` credential and login throttling, alongside opaque sessions and append-only authentication audit events.
- `owner_identity` remains a singleton row (`id = 1`) with one Argon2id password hash. Its credential hash is preserved during migration; this first slice does not yet implement multiple human login accounts.
- `auth_sessions` now has a nullable `principal_id` foreign key. Pre-migration sessions without an identity binding are revoked during the one-time migration; new browser sessions are created for an active principal.
- The central transactional migration runner now manages five schema versions. It creates `principals`, `workspaces`, `workspace_memberships`, `service_identities`, `principal_credentials`, `workspace_capability_grants`, and the migration-5 `resource_authorship` registry.
- The legacy Argon2id owner hash is copied into `principal_credentials` and remains mirrored in `owner_identity` during the transition. Password verification and rotation use the principal-scoped credential; a revoked credential cannot fall back to the legacy mirror.
- The existing owner is backfilled as `principal:local-owner`, with one private personal workspace (`workspace:local-owner`) and an active Owner membership. A database trigger prevents removal/demotion of the last active workspace owner.
- All 18 portable domain tables now receive a non-null `workspace_id`, backfilled to the owner's personal workspace. Database triggers validate workspace existence, prevent ownership changes and workspace deletion, and reject cross-workspace parent/child links.
- Browser-session middleware resolves the active principal's workspace membership on each request and exposes `request.state.principal_id`, `workspace_id`, and `workspace_role`. Multiple memberships require the `X-Humanity-Workspace` header; non-members receive 403 and ambiguous selection receives 400.
- `WorkspaceAuthorizer` provides deny-by-default membership resolution and role capability checks. Reviewer approval capabilities require an explicit grant by an active Owner/Admin; grants are auditable, revocable, and can be reissued after revocation.
- Login throttling still uses the shared `owner` bucket plus a hashed source-IP bucket; account-specific throttling will be required when multiple login identities are introduced.
- The optional `HUMANITY_OS_API_TOKEN` remains one shared bearer credential and does not identify a distinct human. It must not become a multi-user authorization bypass.
- Authentication audit events retain their event type and bounded subject format and are workspace-scoped to the local owner by default. The current auth flow remains owner-oriented; richer per-account audit attribution is still a later migration.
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

The `auth_audit_events` table is included in the portable export as security audit metadata; it is listed separately above because it is authentication-owned and must gain actor/workspace attribution without losing historical meaning. The exact set and columns above must be reconciled against the actual SQLite catalog on every supported legacy schema before a migration is released. The portable export's table list is not a substitute for catalog inspection: operational tables and newer extension tables may not be part of that export.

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

1. **Done:** central schema-version registry and transactional migrations, versions 1–4.
2. **Done:** principals, workspaces, memberships, service identities, principal-scoped credentials, and the legacy owner/personal-workspace backfill.
3. **Done:** principal-bound browser sessions, revocation of unbound legacy sessions, and active-owner database protection.
4. **Done:** non-null `workspace_id` on all 18 portable domain tables, preserving record IDs and immutable history; same-workspace relationship triggers and immutable workspace ownership.
5. **Done:** compatibility-preserving schema 1.5.0 export/import. The legacy export endpoint explicitly refuses to mix any non-owner workspace data; imports default rows into the destination owner's personal workspace.
6. **Done for the current boundary:** deny-by-default `WorkspaceAuthorizer`, role capabilities, explicit Reviewer grants, auditable Owner/Admin grant/revocation, and per-request workspace membership resolution.
7. **Done for owner-scoped data paths:** capability checks and explicit workspace filters cover API routes, domain stores, search/context, citation verification, source retrieval, exports, imports, and agent history. The non-owner gate remains because this is not yet an enabled multi-user product.
8. **Done for the current private knowledge path:** per-resource authorship is written atomically and personal-private knowledge reads/updates/deletes/history/export filtering require the recorded human author where a principal is supplied.
9. Regression coverage now includes fresh/legacy migration, imported private visibility, source-detached round trips, relationship guards, selected-workspace export, and knowledge isolation. Full role-by-role collaborative negative coverage remains required before enabling additional human accounts.
10. Invitations and membership administration remain disabled. Keep loopback-only network restrictions; remote access also requires the separately approved recovery/MFA design.

The five governance decisions are approved and recorded in `COLLABORATIVE_WORKSPACES.md`. Approval does not mean that later slices or remote access have shipped.


## 6. API enforcement status — 2026-12-06

- The ASGI middleware maps authenticated `/v1/*` requests to workspace capabilities. Read, create, update, and delete are distinct capabilities; sensitive review endpoints use `memory:approve`, `conflicts:resolve`, `claims:assess`, and `evidence:review`; agent invocation uses `agents:invoke`; workspace exports and auth-event access use `workspace:manage`.
- The legacy bearer token is resolved to `principal:local-owner` and `workspace:local-owner` only.
- **Fail-closed transitional boundary:** every non-owner principal is denied access to `/v1/*`, regardless of membership role or Reviewer grant. This is an intentional product boundary, not a substitute for the scoped service layer: all current owner-facing paths still receive explicit workspace context and private knowledge receives principal filtering.
- Role and Reviewer-grant policy is tested directly in `WorkspaceAuthorizer`; HTTP tests verify the non-owner denial, no mutation on denied writes, owner access, audit-event restrictions, and bearer-token context.
- Do not remove the non-owner gate until invitations, account workflows, and exhaustive role-by-role negative tests are complete.



## 7. Resource authorship registry — migration 5

- Added a separate resource_authorship metadata table for all 18 portable resource families. It records resource type/ID, workspace, actor kind/ID, visibility, and creation time.
- The migration backfills pre-existing rows to the local owner principal in the private personal workspace. It does not rewrite domain payloads, append-only event rows, or immutable revision history.
- Actor references are validated against principals for human actors and service_identities for service actors. Author/resource/workspace identity is immutable after insertion; visibility is stored separately for later authorized policy changes.
- The backfill is idempotent and waits until all 18 resource tables exist, matching the staged initialization behavior of the earlier workspace migration.
- Enforced for the current owner-scoped boundary: core create methods atomically add authorship rows; knowledge reads, updates, deletes, history, and legacy knowledge export apply workspace/principal predicates; portable workspace import regenerates destination-owner authorship for imported rows. The non-owner `/v1/*` denial remains mandatory because invitations and collaborative account workflows are not shipped.
- Remaining implementation slice: complete user-facing account/invitation workflows and exhaustive role-by-role negative tests before relaxing the API gate.



### 7.1 Validation evidence

- Migration 5 and its idempotent legacy-backfill test passed in exact-head CI run [#47632279351](https://github.com/JoTalbot/humanity-os/actions/runs/47632279351): 299 pytest tests passed, one dependency deprecation warning.
- Lint, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-environment package smoke test, and automated axe browser workflow also passed.
- The axe report included incomplete aria-prohibited-attr checks on Notes and Memory Review. This does not constitute manual WCAG verification or conformance certification; manual review remains deferred by owner decision.


### 7.2 Atomic authorship for core write workflows

- The shared record_resource_authorship helper writes metadata inside the domain transaction and validates human/service/system actor semantics and visibility values.
- Knowledge resources and immutable revisions, text/binary documents, document chunks and source metadata, memory proposals, approved memory items, and memory lifecycle events now receive authorship metadata.
- HTTP routes pass request.state.principal_id and request.state.workspace_id explicitly. The owner-only legacy local context remains the fallback for local compatibility; no mutable global workspace state is used.
- Agent-originated memory proposals are recorded as system-authored unless an explicit service identity is supplied.
- Knowledge visibility private maps to personal_private; shared and public map to workspace visibility in the metadata registry.
- Implemented: reads, updates, deletes, search, context building, citation verification, export/import, source retrieval, and cross-resource joins now receive workspace context. Knowledge private visibility also receives principal filtering; other current resource families are workspace-visible and remain protected by the non-owner gate until their collaborative policy is enabled.

- The 0.3d write path now persists workspace_id in the underlying core domain rows as well as the authorship registry. New knowledge/revisions, documents/chunks/source metadata, memory proposals/items/events carry the same explicit workspace value, allowing existing same-workspace database triggers to validate parent/child relationships.

- Code commit e1e779589c2591972bc4c38fe3e33a2b5237e386 passed lint, JavaScript syntax, 300 pytest tests, dependency audit, wheel/sdist build and verification, and clean-environment package smoke test in run #47633970054. The final axe browser audit was still in progress at documentation time; no final result is claimed here.


## 0.3e — KnowledgeStore scoped query tranche

- `get` and `list` filter by explicit workspace; personal-private knowledge additionally requires matching human authorship when the authorship registry exists.
- `update` selects and updates only within the supplied workspace; `delete` is workspace-qualified; revision history is filtered by record and workspace.
- Knowledge HTTP list/detail/update/revision/delete routes forward the request workspace and principal.
- Integration coverage includes workspace separation, update/delete non-interference, and private-record author visibility.
- Completed in the current batch: workspace filters for conflicts, claims, evidence, decisions, memory, documents, reasoning, agent history, answer/context/citation paths, and workspace/knowledge exports. The batch does not authorize enabling non-owner API access; invitations and complete role-by-role negative coverage remain outstanding.


- Compatibility follow-up: initial CI run [#47634607152](https://github.com/JoTalbot/humanity-os/actions/runs/47634607152) exposed four legacy portable-import test failures because the new store defaults assumed the local workspace ID. The HTTP routes continue to pass workspace explicitly; legacy direct store calls now retain an unscoped compatibility default, and revision writes inherit the imported row's workspace. Corrective code commit: `eef36afcce9e1cb06ae2d94d0c02121aafa11e33`. Exact-head CI run [#47634869541](https://github.com/JoTalbot/humanity-os/actions/runs/47634869541) is in progress; its test result is not yet known.

- Import compatibility refinement: portable imports intentionally do not serialize local authorship identities. Legacy direct store calls therefore omit the optional `principal_id` and preserve the historical read behavior; authenticated HTTP Knowledge routes always provide the resolved principal, activating personal-private author filtering. Workspace-scoped HTTP queries still pass `workspace_id` explicitly. Latest exact-head CI run [#47635019128](https://github.com/JoTalbot/humanity-os/actions/runs/47635019128) is running; no green status is claimed yet.


## 8. Acceptance evidence and remaining gaps — 2026-12-17

- PR #267 implements principal-aware workspace export and rejects export when it would disclose another human's personal-private resources. Exact head `f3cdb95d7bc6c2cafa3fa2817a39e52ca2d81911` passed CI #2204.
- PR #268 adds a store-level regression for explicit-principal export; exact-head CI #2207 passed. PR #266 verifies portable import rebuilds destination-local private authorship for documents, chunks, memory proposals/items, and memory lifecycle events; exact-head CI #2194 passed.
- PR #269 verifies agent-run author/workspace provenance and lifecycle-event workspace attribution; exact-head CI #2209 passed. Agent history private-author filtering is separately implemented in open PR #158; it must remain part of the review/stack reconciliation and must not be mistaken for merged `main` behavior.
- PR #264 verifies complete `/v1/*` route/method capability registration and rejects duplicate registrations; exact-head CI #2195 passed. Corrective PR #265 validates the pre-existing malformed agent-event fixture case; exact-head CI #2192 passed.
- The evidence above is focused and exact-head-specific. It does not establish that every resource/store operation, nested relationship, role/status combination, background workflow, or export/import variant is covered.
- Required remaining work is tracked in Issue #42. Do not remove the non-owner `/v1/*` fail-closed gate based on partial green CI. Continue to require exact-head validation and side-effect-free denials; do not weaken tests to obtain a green run.


## Authentication session isolation acceptance — 2026-12-18

- PR #381 adds an authenticated-session regression proving that a workspace Admin can enumerate/revoke only sessions belonging to the initiating principal, preserves the owner's independent session, and attributes the audit event to the acting Admin principal. Exact-head CI run [#50289426661](https://github.com/JoTalbot/humanity-os/actions/runs/50289426661) passed.
- PR #382 changes session resolution so that encountering a suspended/non-active principal permanently deletes all of that principal's issued sessions. Reactivating the principal cannot revive the old credentials. The regression covers multiple sessions, suspension, purge, and reactivation.
- Exact head for PR #382: `817c3738bf87759afda3c20cdedf0113187c50f3`. Exact-head CI run [#50289949509](https://github.com/JoTalbot/humanity-os/actions/runs/50289949509) completed successfully: install, Ruff, JavaScript syntax, pytest, dependency vulnerability audit, wheel/sdist build, distribution verification, clean-wheel smoke test, and automated WCAG 2.2 A/AA browser audit all passed.
- PRs #381 and #382 are stacked Draft pull requests and remain unmerged. This evidence validates the session-isolation slice only; it does not complete Issue #42 or authorize collaborative API access.
- Keep the non-owner `/v1/*` deny gate and loopback-only boundary unchanged. No collaborator enablement, deployment, or change to `main` is authorized by these results.


## 9. 0.3c workspace-isolation follow-up — 2026-12-19

- PR [#464](https://github.com/JoTalbot/humanity-os/pull/464) adds explicit workspace scope to Agent Runtime lifecycle operations and scopes startup recovery and completion-failure lookups to the selected workspace. The CLI now passes the owner workspace and principal explicitly to portable export; the store export API rejects missing or empty scope.
- The portable export validates supported table schemas before the authorship/export authorization path. Unknown workspace exports return no workspace rows.
- Conflict and decision resources now inherit the effective visibility of every referenced knowledge record. Store creation rejects inaccessible or foreign private references; get/list operations filter inaccessible derivatives; conflict resolution rechecks source visibility in the same immediate transaction as the state change. Reads fail closed if the derived resource's authorship row is missing, and writes roll back if authorship cannot be recorded.
- Regression tests include `test_agent_run_completion_requires_matching_workspace_without_side_effects`, `test_conflicts_and_decisions_inherit_private_knowledge_visibility`, and `test_conflict_and_decision_writes_roll_back_without_authorship_registry`, alongside the existing memory lifecycle, nested-resource, export/import, session, and route-boundary tests.
- Exact code head `89120ea7b4e052526acac5a6cc099e3bca5f48e8` passed exact-head CI run [#2710](https://github.com/JoTalbot/humanity-os/actions/runs/50483844369): Ruff, JavaScript syntax, **519 pytest tests (1 warning)**, dependency audit, wheel/sdist build, distribution verification, clean-wheel smoke test, and automated axe WCAG 2.2 A/AA scan all passed.
- The axe run reported two `incomplete` checks (`aria-prohibited-attr`) on Notes and Memory Review; these were not reported as violations and the automated scan passed. Manual WCAG 2.2 AA review remains deferred as approved.
- PR #464 is Draft and unmerged. This focused green run does not establish completion of every Issue #42 acceptance cell. The resource-by-resource operation matrix, nested foreign-parent/known-child matrix, all role/grant/status combinations, background/cache/search/context propagation matrix, and complete export/import matrix still require reconciliation and evidence. Keep the non-owner `/v1/*` deny gate and loopback-only boundary in place.


### 9.1 Public workspace-scoped operation inventory

This is the current callable operation surface found in the scoped persistence and request-context modules. The inventory distinguishes database-level backup/restore and static catalog operations from tenant data operations.

| Store/service | Workspace-scoped operations | Principal-sensitive behavior |
|---|---|---|
| `KnowledgeStore` | `create`, `get`, `list`, `update`, `list_revisions`, `delete`, `create_conflict`, `get_conflict`, `list_conflicts`, `decide_conflict`, `create_decision`, `get_decision`, `list_decisions`, `encode_cursor`, `decode_cursor`, `export_workspace`, `export_all` | Private knowledge, revisions, conflict/decision source references, and export authorization. `backup`, `restore`, `verify_backup`, and `checkpoint_database` operate on the whole local database and are not workspace query methods. |
| `DocumentStore` | `create`, `create_binary`, `get`, `get_source_file`, `delete`, `prepare_context`, `get_source_chunk`, `verify_source`, `list`, `search` | Document, chunk, source-file, and derived context visibility follows document/chunk authorship. |
| `MemoryStore` | `create_proposal`, `get_proposal`, `list_proposals_page`, `list_proposals`, `approve`, `reject`, `get_memory`, `list_memories_page`, `list_memories`, `set_archived`, `list_events` | Proposal/item authorship, private source-document access, and lifecycle-event filtering. |
| `ClaimGraphStore` | `create_claim`, `get_claim`, `list_claims`, `create_relation`, `list_relations` | Claim and relation visibility follows referenced knowledge authorship and workspace parentage. |
| `ClaimAssessmentStore` | `create`, `list_for_claim`, `latest_for_claims` | Assessment reads inherit claim and source visibility. |
| `EvidenceAssessmentStore` | `create`, `list_for_knowledge`, `latest_for_knowledge` | Assessment reads inherit referenced knowledge visibility. |
| `ReasoningEngine` | `run`, `compare`, `get` | Input claims, assessments, source references, and stored reasoning results are scoped by workspace and principal. |
| `EvidenceIndependenceEngine` | `analyze` | Source-lineage and independence analysis is scoped by workspace and principal. |
| `CitationValidator` | `validate` | Citation resolution and source checks use the initiating workspace and principal. |
| `AnswerContextBuilder` | `build` | Context, omitted-source reporting, and citations use the initiating workspace and principal. |
| `AgentRuntimeStore` | `start_run`, `renew_run_lease`, `owned_lease_transaction`, `recover_expired_runs`, `finish_run`, `list_runs`, `list_events` | Every run lifecycle operation and event query requires workspace context; history is also principal-filtered. |
| `AgentRuntime` | `invoke` | Tool authorization, input reads, tool results, and run/event provenance retain the initiating workspace and principal. `list_agents` and `list_tools` are static catalog reads, not tenant data operations. |
| `AuthStore` | `record_audit_event`, `list_audit_events`, `list_sessions`, `revoke_other_sessions`, `revoke_session` | Audit events are workspace/principal scoped. Sessions are principal-owned global identity objects; session enumeration/revocation is principal-scoped and routes additionally require the selected workspace capability. Login credential verification and session-token resolution are global identity operations. |
| `WorkspaceAuthorizer` | `resolve_workspace`, `require_capability`, `grant_reviewer_capability`, `revoke_capability` | Membership, workspace, principal, role, grant, and revocation state are checked on each request; revoke resolves workspace from the stored grant. |

### 9.2 Operation-matrix coverage status

The inventory above is a surface map, not a claim that every operation has passed every required matrix cell. Existing regression coverage is distributed across `test_workspace_authorization.py`, `test_workspace_portability.py`, `test_workspace_route_classification.py`, `test_workspace_api_denial_matrix.py`, `test_document_parent_child_isolation.py`, `test_memory.py`, `test_workspace_private_derived_visibility.py`, `test_workspace_unknown_scope_matrix.py`, `test_reasoning_get_workspace_scope.py`, `test_agent_runtime.py`, `test_agent_runtime_private_history_visibility.py`, and the auth/session tests.

| Required axis | Current evidence | Completion |
|---|---|---|
| Owner workspace | Covered across scoped store, API, memory, document, reasoning, agent, and session tests. | Partial by operation |
| Authorized second workspace | Positive membership and selected-workspace cases exist for selected stores and workspace switching. | Partial by operation |
| Unauthorized second workspace | Non-owner API gate and side-effect-free denial matrix cover the current disabled-collaboration boundary. | Partial by route/resource |
| Unknown workspace | `test_workspace_unknown_scope_matrix.py` checks read-side isolation across knowledge, documents, memory, claims/assessments, reasoning, agent runs/events, audit events, answer context, citations, and independence analysis; export has separate empty/hidden coverage. | Broad read-side coverage; write paths and every operation are not yet exhaustive |
| Omitted workspace scope | Required-argument and no-fallback regressions exist across selected stores and runtime paths. | Not yet exhaustive for every operation |
| Explicit `workspace_id=None` | Pre-database rejection regressions exist across selected stores and runtime paths. | Not yet exhaustive for every operation |

Knowledge pagination cursors now bind to workspace, principal, and query in the cursor payload; `test_knowledge_pagination_cursor_is_bound_to_workspace_principal_and_query` rejects reuse under another workspace, principal, or query. Memory proposal/item cursors and every latest-per-resource, search, history, and export/import operation still need their own evidence mapped to the six scope axes where applicable. Keep Issue #42 open until that mapping is complete and every applicable cell passes on an exact PR head.


## 9. 0.3c security and workspace-isolation acceptance matrix — 2026-12-19

This section supersedes the earlier partial-coverage notes in §8. It records the expanded regression matrix in the open Draft stack; it does not imply that the PR has been merged or that collaborative access has been enabled.

### 9.1 Scope axes

| Axis | Regression evidence |
|---|---|
| Owner workspace | Per-store owner-workspace reads, writes, histories, search, and exports are exercised by the resource-family tests below. |
| Authorized second workspace | Knowledge, documents, memory, claims, assessments, reasoning, evidence, and agent-runtime tests create a second workspace and verify that the selected workspace controls the result. |
| Unjoined second workspace | `test_every_api_method_denies_unjoined_workspace_selection_without_side_effects` exercises every registered `/v1/*` method and compares persistent database state before and after. |
| Unknown workspace | `test_unknown_workspace_cannot_read_known_resources_across_store_families` covers known resource IDs; `test_every_api_method_denies_unknown_workspace_selection_without_side_effects` exercises every registered `/v1/*` method and verifies no persistent side effects. |
| Omitted scope | Store/service contract tests call methods without a workspace argument and require a failure rather than an owner-workspace fallback. |
| Explicit `workspace_id=None` | Store/service contract tests require rejection before database access; the API middleware independently rejects an unresolved workspace selection. |

### 9.2 Store and service operation coverage

The operation inventory below names the public methods in the current implementation. Methods that do not exist for an append-only resource are intentionally not exposed; state changes use the resource's explicit transition method and append-only event/history records.

| Resource family | Public operations enumerated | Regression evidence |
|---|---|---|
| KnowledgeStore | `create`, `get`, `list`, `update`, `delete`, `list_revisions`, `create_conflict`, `get_conflict`, `list_conflicts`, `decide_conflict`, `create_decision`, `get_decision`, `list_decisions`, `encode_cursor`, `decode_cursor`, `export_workspace`, `import_workspace`, `export_all`, `checkpoint_database`, `backup`, `verify_backup`, `restore` | `test_knowledge_api.py`, `test_knowledge_create_scope.py`, `test_knowledge_export_scope.py`, `test_workspace_authorization.py`, `test_workspace_portability.py`, `test_workspace_export_private_authorship.py`, `test_encrypted_backups.py` |
| DocumentStore | `create`, `create_binary`, `get`, `get_source_file`, `get_source_chunk`, `list`, `search`, `prepare_context`, `verify_source`, `delete` | `test_documents.py`, `test_document_parent_child_isolation.py`, `test_document_parser_isolation.py`, `test_workspace_unknown_scope_matrix.py` |
| MemoryStore | `create_proposal`, `get_proposal`, `list_proposals`, `list_proposals_page`, `approve`, `reject`, `get_memory`, `list_memories`, `list_memories_page`, `set_archived`, `list_events` | `test_memory.py`, `test_workspace_unknown_scope_matrix.py` |
| ClaimGraphStore | `create_claim`, `get_claim`, `list_claims`, `create_relation`, `list_relations` | `test_claim_graph.py`, `test_claim_private_relation_creation.py`, `test_claim_assessment_parent_child_isolation.py` |
| ClaimAssessmentStore | `create`, `list_for_claim`, `latest_for_claims`, `verify_rows` | `test_claim_assessments.py`, `test_claim_assessment_parent_child_isolation.py`, `test_workspace_unknown_scope_matrix.py` |
| EvidenceAssessmentStore | `create`, `list_for_knowledge`, `latest_for_knowledge`, `verify_rows` | `test_evidence_verification.py`, `test_evidence_workspace_scope.py`, `test_workspace_unknown_scope_matrix.py` |
| ReasoningEngine | `run`, `compare`, `get`, `verify_rows` | `test_reasoning_engine.py`, `test_reasoning_get_workspace_scope.py`, `test_workspace_private_derived_visibility.py` |
| EvidenceIndependenceEngine | `analyze` | `test_independence.py`, `test_independence_comparison.py`, `test_workspace_unknown_scope_matrix.py` |
| AnswerContextBuilder and CitationValidator | `build`, `validate` | `test_answer_context.py`, `test_citation_verification.py`, `test_citation_validation_api_private_authorship.py` |
| AgentRuntimeStore and AgentRuntime | `start_run`, `renew_run_lease`, `owned_lease_transaction`, `recover_expired_runs`, `finish_run`, `list_runs`, `list_events`, `list_agents`, `list_tools`, `invoke` | `test_agent_runtime.py`, `test_agent_runtime_private_history_visibility.py`, `test_workspace_unknown_scope_matrix.py` |
| AuthStore | `record_audit_event`, `list_audit_events`, `create_session`, `resolve_session_principal`, `validate_session`, `validate_csrf`, `list_sessions`, `revoke_other_sessions`, `revoke_session`, `change_owner_password`, `has_owner`, `set_owner_password`, `verify_owner_password`, `consume_login_attempts`, `clear_login_failures` (the last five are global owner/authentication operations, not workspace data reads) | `test_auth_session_*.py`, `test_auth_events_api_visibility.py`, `test_workspace_membership_session_revocation.py` |
| WorkspaceAuthorizer | `resolve_workspace`, `require_capability`, `grant_reviewer_capability`, `revoke_capability` | `test_workspace_authorization.py`, `test_workspace_inactive_principal.py`, `test_workspace_route_classification.py`, `test_workspace_api_denial_matrix.py` |

Append-only resources deliberately do not expose arbitrary update/delete operations: claim/relation/assessment history, reasoning runs, memory lifecycle events, agent lifecycle events, and authentication audit events use immutable records and explicit transition methods where applicable. Agent run status is changed only through lease-checked completion/recovery; memory proposal/item state changes use approve/reject/archive/restore transitions.
 
### 9.3 Derived and stateful paths

- Knowledge pagination cursors are versioned and bound to a digest of the selected workspace, principal, and query. Memory proposal/library cursors are bound to the selected workspace, principal, and status. Cross-workspace, cross-principal, and cross-filter replay is rejected by dedicated tests.
- Latest-per-resource assessment reads retain workspace and principal scope; search/index paths use the selected workspace, and answer context/citation verification pass the same request context into document reads.
- Revision history, memory lifecycle events, agent lifecycle events, and authentication audit events are separately scoped and tested.
- The application has no shared or distributed data cache. The reasoning assessment memoization dictionary is local to a single reasoning invocation and is not retained on the engine instance or reused across requests.
- There is no external job queue. The background-like agent heartbeat, lease, and expired-run recovery paths carry an explicit workspace; run authorship retains the initiating principal.
- Workspace/knowledge exports require explicit workspace and principal scope. Full database and encrypted backups are local-owner backup/restore operations, not workspace API exports. Portable import is an explicit local-owner operation; authorship metadata is rebuilt from the importing owner's local identity rather than exposed as a portable identity registry.

### 9.4 Personal-private authorship

Personal-private data is visible only to its recorded human author. Owner/admin role does not bypass authorship. A missing or null principal is not interpreted as the local owner: private Knowledge records and their revisions are hidden from such reads and mutations. Knowledge reads also fail closed for private rows when the authorship registry is absent. Derived claims, assessments, reasoning results, memory items, documents, and agent history inherit the corresponding private-parent boundary.

### 9.5 Role and status matrix

The regression matrix covers Owner, Admin, Editor, Reviewer, and Viewer baseline capabilities; each reviewer grant and revocation; and each role against suspended-principal, suspended-membership, and revoked-membership states. The schema supports human principal states `active` and `suspended`; membership states are `active`, `suspended`, and `revoked`. Unsupported `inactive`/`revoked` human-principal values are rejected by the database constraint rather than silently accepted. Already-issued sessions are revalidated after membership/principal suspension or revocation.

### 9.6 Validation evidence and remaining release gate

- Full CI run **#2712** passed **519 tests** and completed wheel/sdist build, distribution-content verification, clean-wheel smoke test, and the automated axe scan. It exposed two non-failing warnings: Starlette's deprecated httpx TestClient backend and pip-audit's inability to find the unpublished local `humanity-os` package on PyPI.
- The follow-up in the current Draft PR replaces the TestClient dependency with `httpx2` and audits every installed third-party distribution at its installed version while excluding only the local project distribution. No third-party vulnerability is ignored.
- The axe scan reported no violations but retained incomplete checks on Notes and Memory Review. Manual WCAG review remains deferred; the automated scan is still part of CI.
- The exact-head CI attached to the final PR #464 revision is the release gate. Do not enable non-owner collaboration or merge this stack to `main` until that exact-head run is green and the PR/issue evidence is reviewed.
