# 0.3 Workspace Migration Inventory

Status: historical migration inventory retained as design context. The current batch has implemented the schema, authorship, scoped-store, export/import, and capability foundations described below; the live boundary still denies non-owner `/v1/*` access until collaborative account workflows are complete.

## 1. Authentication and request identity

Current implementation facts after the first 0.3a migration:

- `src/humanity_os/auth.py` still owns the legacy `owner_identity` credential and login throttling, alongside opaque sessions and append-only authentication audit events.
- `owner_identity` remains a singleton row (`id = 1`) with one Argon2id password hash. Its credential hash is preserved during migration; this first slice does not yet implement multiple human login accounts.
- `auth_sessions` now has a nullable `principal_id` foreign key. Pre-migration sessions without an identity binding are revoked during the one-time migration; new browser sessions are created for an active principal.
- The central transactional migration runner now manages six schema versions, including migration 6 for local account handles and workspace invitations. It creates `principals`, `workspaces`, `workspace_memberships`, `service_identities`, `principal_credentials`, `workspace_capability_grants`, and the migration-5 `resource_authorship` registry.
- The legacy Argon2id owner hash is copied into `principal_credentials` and remains mirrored in `owner_identity` during the transition. Password verification and rotation use the principal-scoped credential; a revoked credential cannot fall back to the legacy mirror.
- The existing owner is backfilled as `principal:local-owner`, with one private personal workspace (`workspace:local-owner`) and an active Owner membership. A database trigger prevents removal/demotion of the last active workspace owner.
- All 18 portable domain tables now receive a non-null `workspace_id`, backfilled to the owner's personal workspace. Database triggers validate workspace existence, prevent ownership changes and workspace deletion, and reject cross-workspace parent/child links.
- Browser-session middleware resolves the active principal's workspace membership on each request and exposes `request.state.principal_id`, `workspace_id`, and `workspace_role`. Multiple memberships require the `X-Humanity-Workspace` header; non-members receive 403 and ambiguous selection receives 400.
- `WorkspaceAuthorizer` provides deny-by-default membership resolution and role capability checks. Reviewer approval capabilities require an explicit grant by an active Owner/Admin; grants are auditable, revocable, and can be reissued after revocation.
- Account login throttling uses a normalized, hashed handle bucket plus a hashed source-IP bucket; successful login clears both buckets.
- The optional `HUMANITY_OS_API_TOKEN` remains one shared bearer credential and does not identify a distinct human. It must not become a multi-user authorization bypass.
- Authentication audit events retain their event type and bounded subject format and are workspace-scoped to the local owner by default. The local account flow now supports principal-aware login, handle/IP throttling, and audit events for enrollment and membership changes.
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

1. **Done:** central schema-version registry and transactional migrations, versions 1–6.
2. **Done:** principals, workspaces, memberships, service identities, principal-scoped credentials, and the legacy owner/personal-workspace backfill.
3. **Done:** principal-bound browser sessions, revocation of unbound legacy sessions, and active-owner database protection.
4. **Done:** non-null `workspace_id` on all 18 portable domain tables, preserving record IDs and immutable history; same-workspace relationship triggers and immutable workspace ownership.
5. **Done:** compatibility-preserving schema 1.5.0 export/import. The legacy export endpoint explicitly refuses to mix any non-owner workspace data; imports default rows into the destination owner's personal workspace.
6. **Done for the current boundary:** deny-by-default `WorkspaceAuthorizer`, role capabilities, explicit Reviewer grants, auditable Owner/Admin grant/revocation, and per-request workspace membership resolution.
7. **Done for owner-scoped data paths:** capability checks and explicit workspace filters cover API routes, domain stores, search/context, citation verification, source retrieval, exports, imports, and agent history. The non-owner gate remains because this is not yet an enabled multi-user product.
8. **Done for the current private knowledge path:** per-resource authorship is written atomically and personal-private knowledge reads/updates/deletes/history/export filtering require the recorded human author where a principal is supplied.
9. Regression coverage now includes fresh/legacy migration, imported private visibility, source-detached round trips, relationship guards, selected-workspace export, and knowledge isolation. Full role-by-role collaborative negative coverage remains required before enabling additional human accounts.
10. **0.3c in PR #40:** invitation and handle tables, one-time token digests, atomic enrollment, account-handle login, per-handle/IP throttling, invitation expiry/revocation, workspace selection, People & Access UI, member role/status administration, Reviewer grants, and role-by-role non-owner API denial tests are implemented. A revoked membership cannot be reactivated or reassigned; it requires a new invitation. An invitation cannot be redeemed after its creator ceases to be an active Owner. The non-owner API gate remains closed pending exhaustive resource/store isolation and route/status acceptance coverage. Keep loopback-only network restrictions; remote access remains out of scope.

The five governance decisions are approved and recorded in `COLLABORATIVE_WORKSPACES.md`. Approval does not mean that later slices or remote access have shipped.


## 5.1 0.3c membership lifecycle hardening — 2026-12-07

- Owner authority now requires both an active Owner membership and an active principal identity, including direct store operations.
- Invitation redemption revalidates the creator's active principal and active Owner membership inside the enrollment transaction; an outstanding invite cannot outlive the creator's authority.
- Revoked memberships are terminal. The Owner can restore a suspended membership, but cannot reactivate or repurpose a revoked membership; the person must receive and accept a new invitation.
- Regression tests cover these invariants. Non-owner API access remains fail-closed while broader cross-workspace resource isolation is validated.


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
## 0.3c read-scope defaults: owner workspace fail-closed

- Domain-store read APIs for knowledge records/revisions, conflicts, decisions and exports, documents/chunks/source files, memory proposals/items/events, claims/relations, claim assessments, evidence assessments, reasoning runs, and agent runs/events now resolve omitted or explicit `workspace_id=None` to the owner's personal workspace rather than issuing an unscoped query.
- Authenticated HTTP handlers continue to pass the resolved workspace explicitly. This change hardens direct/library callers that omit the workspace argument and legacy local callers that explicitly pass `None`.
- Cross-workspace regression coverage verifies that knowledge reads, revisions, updates, deletes and exports, document/source reads, memory reads/events, and agent run/event reads cannot retrieve or mutate second-workspace records through an omitted or explicit-`None` scope.
- Database triggers reject cross-workspace links for document chunks, claims/knowledge, claim relations, claim assessments, evidence assessments, memory sources/items/events, and agent events. Regression tests now exercise cross-workspace rejection for document chunks, claim assessments, agent events, and knowledge revisions.
- This is a stronger fail-closed boundary, not a declaration that every isolation case is complete. Explicit workspace-ID authorization, private authorship visibility, pagination, export/import, nested resource paths, and the full role/status matrix remain part of the 0.3c acceptance matrix. The non-owner /v1/* gate stays closed until that matrix passes.

## 0.3c follow-up: authentication audit scope

- `AuthStore.list_audit_events` now resolves omitted/explicit `None` workspace scope to `OWNER_WORKSPACE_ID`, preventing a direct store call from dropping the workspace predicate.
- Regression coverage seeds audit events in the owner and a second workspace and verifies that explicit `None` returns only the owner event.
- API access for non-owner principals remains fail-closed; this is a defensive store-default fix, not approval to enable collaboration.



## 0.3c acceptance matrix — store default-scope tranche — 2026-12-07

The latest regression tranche exercises both omitted/default and explicit `workspace_id=None` behavior against records seeded in the owner workspace and a second workspace.

| Resource family | Default/None read coverage | Cross-workspace relationship coverage | Release status |
|---|---|---|---|
| Knowledge and revisions | get/list/revisions/update/delete/export | knowledge revision ownership | Covered by regression tests |
| Documents, chunks, source files | list/get/source/chunk/search/context | document-to-chunk | Covered by regression tests |
| Memory proposals, items, events | proposal/item/event reads and pagination scope | proposal/item/event and source links | Covered by regression tests |
| Agent runs and events | run/event list and run-specific event reads | run-to-event | Covered by regression tests |
| Decisions and conflicts | get/list and conflict mutation scope | conflict endpoints | Default/None read tests added; full relationship matrix remains |
| Claims and claim relations | get/list and relation list | claim-to-knowledge and relation endpoints | Default/None read tests added; full relationship matrix remains |
| Claim assessments | per-claim and latest-per-claims | claim-to-assessment | Default/None read tests added; full relationship matrix remains |
| Evidence assessments | per-knowledge and latest-per-knowledge | knowledge/evidence ownership | Default/None read tests added; full relationship matrix remains |
| Authentication audit events | owner-default and explicit None | workspace attribution migration | Owner-default isolation test added |

These tests verify that direct store/library calls cannot silently become unscoped when a caller passes `None`. They do not establish that every resource API, cursor, nested route, import/export path, or authorization role is ready for collaboration.

### Still required before any non-owner API enablement

- Exercise explicit second-workspace IDs for every store operation, including reads, writes, updates, deletes, pagination, latest-per-resource queries, and export/import.
- Verify that private-authorship filtering composes with workspace filtering for every resource family that can expose private source material.
- Enumerate nested resource routes and prove that parent IDs from another workspace cannot be used to access child resources, even when the child identifier is known.
- Verify suspended and revoked memberships across every authenticated route, including already-issued sessions and active workspace selection.
- Verify role/capability behavior for Owner, Admin, Editor, Reviewer (with and without each grant), and Viewer; keep the explicit non-owner API deny gate in place during this work.
- Validate background jobs, citations, generated context, search indexes, cache keys, and all export/import variants against workspace boundaries.

**Current release decision:** non-owner `/v1/*` access remains denied. The matrix expansion is test coverage only; it does not enable collaboration. Independent security review and manual WCAG 2.2 AA acceptance remain deferred until separately requested.



## 0.3c session and store-default regression tranche — 2026-12-07

- Existing browser sessions are now explicitly tested against membership suspension and revocation. Workspace membership is re-resolved on each request; changing a membership to suspended or revoked makes the already-issued session fail closed with HTTP 403.
- Claim relations, claim assessments, evidence assessments, decisions, and knowledge conflicts now have both omitted-argument and explicit `workspace_id=None` regression assertions for the owner-default scope.
- The existing non-owner API gate remains covered across every registered `/v1/*` route for Admin, Editor, Reviewer, and Viewer, including Reviewer with an otherwise valid grant.
- The latest full CI run for commit `a2b15328c8319ba163a9bcc3c17321259209c926` completed successfully, including lint, JavaScript syntax, tests, dependency audit, distribution build/verification, clean wheel install/smoke test, and automated WCAG browser audit. This result applies to that commit; the current follow-up regression tranche requires its own CI result.
- No change to the release boundary: non-owner `/v1/*` remains denied; loopback-only access remains enforced. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.

## Private-derived visibility hardening — 2026-12-08

- Claim assessments and evidence assessments now inherit personal-private visibility from their source knowledge; creating a derived assessment for private knowledge requires the source author.
- Principal-aware list/latest queries exclude derived assessments when the requesting principal is not the private source author.
- Reasoning runs that include private source knowledge are registered as personal-private, and retrieval checks the initiating principal's authorship. Reasoning also passes principal context into latest claim/evidence assessment reads.
- Enrollment audit events now carry explicit workspace attribution. Legacy databases gain a compatibility `workspace_id` column defaulting to the local owner workspace.
- Exact-head CI for `94943be7efefad3534b26fdeab34060ffb590d70` passed all 13 quality steps: 345 pytest tests passed (1 warning), lint, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated axe browser audit.
- This is a targeted hardening slice, not completion of the workspace-isolation acceptance matrix. Nested routes, search/history/export/import, background work, role/status combinations, session switching, and broader side-effect-free denial cases remain open. Non-owner `/v1/*` access stays fail-closed.


## 0.3c authorization regression follow-up — 2026-12-08

- The authorization regression tranche now explicitly covers suspended and revoked workspace memberships, including Admin-role principals; both states deny workspace resolution and capability use.
- Suspended principal identity is tested separately from membership status, ensuring an Admin membership does not override an inactive principal state. The principal status used by the schema is `suspended`; unsupported synthetic statuses are not used in tests.
- Private-derived assessment creation now has negative coverage for non-authors, with assertions that denied claim/evidence assessment creation leaves no assessment or authorship side effects. Unknown and omitted workspace scopes are also checked for non-disclosure.
- Enrollment audit workspace attribution and personal-private visibility of derived claim/evidence assessments and reasoning outputs remain covered by the preceding hardening tranche.
- Exact-head commit [`01fe8ce2a9393c61a75b0fc6fb3c75cf72281643`](https://github.com/JoTalbot/humanity-os/commit/01fe8ce2a9393c61a75b0fc6fb3c75cf72281643) passed CI run [#48153179853](https://github.com/JoTalbot/humanity-os/actions/runs/48153179853): **350 pytest tests passed** (one Starlette/httpx deprecation warning), Ruff lint, workspace JavaScript syntax, dependency audit, wheel/source build and verification, clean-wheel install/smoke test, and axe-core WCAG 2.2 A/AA scans across login and all primary workspace tabs. Axe reported no violations; two screens retained an `aria-prohibited-attr` incomplete check, which is recorded as incomplete rather than a failure or conformance certification.
- The automated accessibility scan is not a substitute for the manual WCAG verification explicitly deferred by the owner. Independent security review also remains deferred.
- The release gate is unchanged: non-owner `/v1/*` access remains denied, loopback-only access remains enforced, and PR #40 remains open. No collaborative API access is enabled by this test tranche.
- Next acceptance work: complete the explicit second-workspace matrix for nested resource IDs and all store operations, then verify pagination/search/context/citation and export/import boundaries, followed by background-task and session/workspace-switch coverage. Any gap must be fixed while the non-owner gate remains closed.

## 0.3c acceptance matrix — explicit workspace, pagination, nested routes and exports — 2026-12-08

- KnowledgeStore now has explicit second-workspace coverage for get/list/export/update/revision-history/delete, alongside negative owner/default-scope checks.
- DocumentStore coverage exercises known foreign document and chunk identifiers, source-file/source-chunk retrieval, source verification, search and prepared context under explicit and owner-default scopes.
- MemoryStore proposal and approved-memory pagination now walk cursor pages in a second workspace and assert every page remains within the selected workspace; owner/default pages must not include second-workspace rows.
- Agent runtime coverage checks explicit second-workspace run/event list reads while omitted and explicit-null scopes remain owner-only.
- HTTP regressions use known foreign knowledge/document IDs to verify owner-default detail, revision, delete, document, and source routes return not-found without mutating the foreign records. Knowledge export is separately checked under owner-default and explicitly selected second-workspace scopes.
- Exact-head CI for this tranche is pending on commit 6d1dfbcdb063831e88f9f9c23bec34fae782b36f; no result is claimed until that run completes.
- One earlier intermediate test run on 84e9b10 failed because a regression called a nonexistent AgentRuntimeStore.get_run method. The unsupported assertion was removed; the actual supported run/event list APIs remain tested. The failure did not justify weakening authorization assertions.
- Remaining acceptance gaps include full explicit-workspace coverage for every operation in the remaining resource families, all import/export variants, deeper nested routes for claims/assessments and memory/agent children, search-index/cache/background-job/citation propagation, complete role/status and workspace-switch matrices, and side-effect-free denial checks.
- Release boundary unchanged: non-owner /v1/* remains denied, loopback-only remains enforced, and PR #40 remains open. Manual WCAG acceptance and independent security review remain deferred by owner decision.

## 0.3c exact-head validation refresh — 2026-12-09

- Candidate head `3136f509d948cd47e22a491e052505a04ab1856d` was validated by GitHub Actions run [#48171769870](https://github.com/JoTalbot/humanity-os/actions/runs/48171769870).
- All 13 quality steps passed: Ruff, workspace JavaScript syntax, **354 pytest tests passed with 1 existing Starlette/httpx deprecation warning**, dependency audit (no known vulnerabilities), wheel/sdist build and verification, clean-wheel install and packaged-app smoke tests, and automated axe-core WCAG 2.2 A/AA browser scan.
- This confirms the candidate's current automated CI baseline only. It does not close issue #42 or establish manual WCAG conformance.
- The latest acceptance summary is maintained in [WORKSPACE_0_3C_LATEST_VALIDATION.md](WORKSPACE_0_3C_LATEST_VALIDATION.md).
- Non-owner `/v1/*` data access remains fail-closed; loopback-only access remains enforced. PR #40 remains open and unmerged. No release, remote hosting, federation, or deployment is authorized.


## 0.3c exact-head validation refresh — 2026-12-09

- Candidate `15060c29edf055c3c80840ab83a7ae00b3aaa59d` passed GitHub Actions [run #48173084819](https://github.com/JoTalbot/humanity-os/actions/runs/48173084819): all 13 quality steps passed, including **354 pytest tests passed with 1 Starlette/httpx deprecation warning**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel installation and packaged-app smoke tests, and automated axe-core WCAG 2.2 A/AA browser scans.
- Dependency audit reported no known vulnerabilities in audited dependencies; the local `humanity-os` package was not published on PyPI and was therefore not audited as a PyPI dependency. Axe reported no violations, with two incomplete `aria-prohibited-attr` checks; this is not manual WCAG certification.
- The run validates the candidate at the recorded SHA. It does not close issue #42 or authorize changing the non-owner API gate.
- PR #40 remains open and unmerged; `main` is unchanged. Loopback-only operation and non-owner `/v1/*` denial remain in force. No public release, remote hosting, federation, or deployment is authorized.


## 0.3c workspace export privacy hardening — 2026-12-09

- Regression coverage reproduced a workspace export leak: an Owner could export a personal-private knowledge record authored by another member. The test-first red run failed as expected; the fix now passes in exact-head CI [#48179114702](https://github.com/JoTalbot/humanity-os/actions/runs/48179114702).
- `KnowledgeStore.export_workspace` now receives the requesting principal, blocks exports containing another principal's personal-private resources, fails closed when workspace-mode authorship/scope metadata is incomplete, and verifies authorship rows before exporting domain records. Legacy single-owner databases without the workspace identity schema retain their existing export path.
- `GET /v1/workspace/export` passes the authenticated principal and returns a generic 403 when the privacy policy blocks the export. Tests cover denial to the Owner and successful export by the private record's author.
- Exact-head run #48179114702 passed all 13 quality steps: **356 pytest tests passed with 1 existing Starlette/httpx deprecation warning**, lint, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke tests, and automated axe browser audit. One incomplete `aria-prohibited-attr` check remains on memory-review; no axe violations were reported. The local package is not published on PyPI and was not audited as a PyPI dependency.
- This closes one concrete export privacy defect, not issue #42. All other operation/import-export, background propagation, nested-resource, role/status, and side-effect-free denial matrix gaps remain open.
- PR #40 remains open and unmerged; `main` is unchanged. Non-owner `/v1/*` remains denied and loopback-only access remains enforced. No public release, remote hosting, federation, or deployment is authorized.

## 0.3c assessment latest-view negative scope coverage — 2026-12-09

- Regression commit `b10b6101d4df7bc02fd9bed5db414107cd953ffb` adds explicit negative-scope assertions for latest claim/evidence queries: `workspace_id=None` yields no rows, and unknown-workspace latest evidence yields no rows.
- Exact-head Actions run [#48293157430](https://github.com/JoTalbot/humanity-os/actions/runs/48293157430) passed all 13 quality steps and **360 pytest tests** (one existing Starlette/httpx TestClient deprecation warning).
- This closes only the listed negative latest-view cases. It does not establish complete operation coverage for every store, every scope combination, or every resource family. Issue #42 remains the acceptance tracker for those gaps.
- The non-owner `/v1/*` denial and loopback-only boundary remain unchanged.

## 0.3c claim graph scope and private-derived visibility coverage — 2026-12-09

- Added read-scope regressions for `ClaimGraphStore.get_claim`, `list_claims`, and `list_relations`: explicit `workspace_id=None` resolves to the owner workspace and unknown-workspace reads return no records. Exact-head CI [#48322510065](https://github.com/JoTalbot/humanity-os/actions/runs/48322510065) passed all 13 steps and 360 tests.
- Added private-authorship regressions for claims derived from private knowledge and claim relations whose endpoints have different visibility. A non-author cannot read the private claim or a relation involving it, while a shared claim remains visible. Exact-head CI [#48322946658](https://github.com/JoTalbot/humanity-os/actions/runs/48322946658) passed all 13 steps and 360 tests.
- Both runs retained one existing Starlette/httpx TestClient deprecation warning. These focused tests do not close the full Issue #42 matrix; remaining resource operations, nested children, other private-derived families, role/status, side-effect, import/export, and background propagation cells remain outstanding.
- The non-owner `/v1/*` denial and loopback-only boundary remain unchanged.


## Original document source-file workspace isolation — 2026-12-09

- Regression coverage now exercises `DocumentStore.get_source_file` against a source row stored in a second workspace: owner-workspace scope, explicit `workspace_id=None`, and an unknown workspace return no bytes; the matching workspace returns the exact original binary bytes.
- Exact PR-head commit `964bcb083f5fcdd8395c0e858440439ab116085c` passed GitHub Actions [run #48331094273](https://github.com/JoTalbot/humanity-os/actions/runs/48331094273): all 13 quality steps passed, **360 pytest tests passed with 1 existing Starlette/httpx TestClient deprecation warning**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke test, and automated axe-core WCAG 2.2 A/AA scan.
- Axe reported no violations. The Notes and Memory Review screens retain one incomplete `aria-prohibited-attr` check each; this is not manual WCAG conformance. The unpublished local package is not included in the PyPI dependency audit.
- This closes only the original binary source-file read-scope case. Issue #42 remains open for the full operation/scope matrix, all private-derived resource families, nested foreign IDs, role/status and workspace-switch coverage, side-effect-free denials, import/export, and background/cache/search/citation/agent propagation.
- Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 remains open and unmerged; `main` is unchanged. No release, deployment, remote hosting, or federation is authorized.


## Agent-run workspace completion isolation — 2026-12-14

- Added a foreign-run-ID regression for `AgentRuntimeStore`: owner-default, explicit `workspace_id=None`, and unknown-workspace reads cannot expose another workspace's run or event history.
- The regression reproduced a concrete mutation gap: `finish_run` scoped the initial read/list APIs but its terminal SQL update matched only the run ID, worker, and lease. A known foreign run ID could therefore be completed from the wrong workspace, and the completion event could be attributed to that caller-supplied scope.
- `AgentRuntimeStore._finish_run` now includes `workspace_id` in the SQL update predicate and treats a workspace mismatch as the same generic missing/already-finished result. The test verifies the foreign run remains running and its event history unchanged after a rejected cross-workspace completion, then verifies successful completion in the owning workspace.
- Exact-head commit `ec030b362cfceeb8a7f1b7dfd424f1071d4747b3` passed GitHub Actions [run #49378092609](https://github.com/JoTalbot/humanity-os/actions/runs/49378092609): all 13 quality steps, **373 pytest tests passed**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke tests, and automated axe browser audit. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes one agent-run mutation-scope cell only. It does not complete issue #42. Non-owner `/v1/*` access remains fail-closed; loopback-only remains enforced. PR #40 remains open and unmerged; `main` is unchanged. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.


## Document-answer workspace and private-author propagation — 2026-12-14

- Added `tests/test_answer_workspace_scope.py` to exercise the complete `DocumentAnswerService.answer` path with an injected provider, not only retrieval helpers.
- The regression proves a principal cannot send another author's personal-private document to the configured provider, a document from a second workspace is not included when answering in the owner workspace, and the same document is included with a citation only when the explicitly selected second workspace is supplied.
- Both denied cases raise `NoSourceContext` before provider invocation; the test asserts the provider received zero prompts. The authorized case asserts the provider prompt contains the selected workspace's source and excludes the owner's private source, and the returned citation points to the selected workspace document.
- Exact-head commit `583aa0c576b1d176b1a2bb77385a4307c58fc92e` passed GitHub Actions [run #49379674592](https://github.com/JoTalbot/humanity-os/actions/runs/49379674592): all 13 quality steps, **374 pytest tests passed**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke tests, and automated axe browser audit. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes a focused generated-answer/provider-context scope cell; it does not establish background-task/cache propagation or close issue #42. Non-owner `/v1/*` remains fail-closed, loopback-only remains enforced, PR #40 remains open/unmerged, and `main` is unchanged. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.


## Private-derived reasoning-run visibility regression — 2026-12-14

- Added `tests/test_reasoning_private_derived_scope.py` to verify a reasoning run derived from personal-private knowledge is readable by its author only, even by an active workspace Admin. An anonymous/system principal also receives no result. The author's read remains available.
- This exercises the derived `reasoning_runs` authorship record and its private visibility, rather than relying only on source/claim read filtering.
- First CI attempt exposed a test fixture/API mismatch (`ClaimGraphStore.create_claim` does not accept `principal_id`); the fixture was corrected without changing production behavior. No tests were skipped or weakened.
- Exact final test HEAD `e91621546f2588398289fe077f4fb803105a2976` passed GitHub Actions [#49381879265](https://github.com/JoTalbot/humanity-os/actions/runs/49381879265): all 13 quality steps, **375 pytest tests passed**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke tests, and automated axe browser audit. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes one derived-reasoning authorship visibility cell only. It does not complete Issue #42 or establish background/cache propagation. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 stays open/unmerged; `main` is unchanged. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.


## Workspace-scoped agent lease operations — 2026-12-14

- `AgentRuntimeStore.renew_run_lease` and `owned_lease_transaction` now include `workspace_id` in their conditional UPDATE predicates. A worker with a known foreign run ID can no longer renew a lease or open the side-effect transaction through another workspace scope.
- `AgentRuntime.invoke` carries its initiating workspace into heartbeat renewals and the memory-proposal transaction. Existing owner-local callers retain the owner-workspace default.
- Added `tests/test_agent_lease_workspace_scope.py`: with one worker identity and a known foreign run ID, owner-scope renewal and transaction acquisition are rejected; the correct workspace can renew and enter the transaction.
- Exact test HEAD `710bf282f729c1f96dcaf6a5ebb62118ddbf802e` passed [CI #49383691156](https://github.com/JoTalbot/humanity-os/actions/runs/49383691156): **376 pytest tests passed**, Ruff, JS syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke tests, and automated axe audit; all 13 quality steps passed. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes a specific agent lease workspace-scope cell only. It does not establish complete background-job/principal propagation or close Issue #42. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 remains open/unmerged and `main` unchanged. Independent security review and manual WCAG acceptance remain deferred.


## Existing-session membership revalidation — 2026-12-14

- Added `tests/test_issued_session_membership_scope.py` to exercise a browser session that was already issued before membership changes. It verifies active membership permits the request, suspension immediately blocks the same session, restoring membership plus adding a second membership requires explicit workspace selection, selecting that workspace succeeds, and revoking the selected membership immediately blocks the same still-issued session.
- This confirms the HTTP middleware re-resolves principal status and active workspace membership on each request rather than trusting workspace membership cached at session creation. No production-code change was needed; the test locks in the existing fail-closed behavior.
- The initial CI attempt found an unused test import (removed), and the next run exposed a time-sensitive existing agent-lease test fixture that used a fixed timestamp; it was corrected to use the live UTC clock, preserving the lease-expiry assertion rather than weakening it.
- Exact test HEAD `b0d29044263509fa8fec076db016d2f90d4e040a` passed [CI #49386389378](https://github.com/JoTalbot/humanity-os/actions/runs/49386389378): **377 pytest tests passed**, Ruff, JS syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke tests, and automated axe browser audit; all 13 quality steps passed. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes the already-issued-session membership revalidation cell for the exercised active/suspended/revoked and workspace-switch transitions. It does not close the broader role/status matrix or all route authorization cells. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 stays open/unmerged; `main` is unchanged. Independent security review and manual WCAG acceptance remain deferred.


## Memory pagination cursor scope binding — 2026-12-14

- Memory proposal and approved-library cursors now carry a versioned scope envelope containing the timestamp/record position, workspace ID, and requesting principal ID. A cursor replayed under a different workspace or principal is rejected as an invalid pagination cursor.
- Every page query still independently applies the authenticated workspace predicate and personal-private authorship filter. The cursor is a pagination position, not an authorization credential; the scope envelope is base64-encoded, not a cryptographic signature, so it does not replace request authentication or SQL scope enforcement.
- Added `tests/test_memory_pagination_cursor_scope.py` covering cross-workspace replay, cross-principal replay, and continued pagination in the originating scope.
- Exact implementation/test HEAD `7bcc768393fa794f6ec80c9bcee45d72e774afeb` passed [CI #49388985754](https://github.com/JoTalbot/humanity-os/actions/runs/49388985754): **378 pytest tests passed**, Ruff, JS syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke tests, and automated axe browser audit; all 13 quality steps passed. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes a focused pagination-context replay cell only. It does not close all search, cursor, cache, role/status, nested-resource, background propagation, or import/export cells in Issue #42. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 remains open/unmerged and `main` remains unchanged. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.


## Knowledge-list pagination cursor scope binding — 2026-12-14

- Extended the same versioned workspace/principal-bound cursor contract to KnowledgeStore.list and the /v1/knowledge API. The cursor includes the record position plus workspace and principal context; cross-workspace or cross-principal replay is rejected before applying the page position. The endpoint accepts up to 1024 characters to accommodate the scoped envelope.
- Added tests/test_knowledge_pagination_cursor_scope.py and updated the existing workspace authorization regression to require a foreign knowledge cursor to be rejected. Tests cover correct continuation, cross-workspace replay, and cross-principal replay. Existing SQL workspace and personal-private authorship filters remain independently enforced.
- Earlier CI attempts caught two integration issues: the standalone store test had not initialized identity/workspace schema, and an existing authorization test still used the old unscoped cursor API. Both fixtures/assertions were corrected; no assertions were skipped or weakened. A generated line-break formatting issue was also corrected before the passing run.
- Exact tested HEAD d34efba2031f0819d40fdd4ac3d07b0ce5f7586b passed CI #49392028136: 379 pytest tests passed, Ruff, JS syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke tests, and automated axe browser audit; all 13 quality steps passed. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes the focused knowledge-list cursor replay cell only. It does not close all Issue #42 search/cache/role/status/nested-resource/background/import-export acceptance cells. Non-owner /v1/* remains fail-closed; loopback-only remains enforced. PR #40 remains open/unmerged; main unchanged. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.


## Workspace-scoped agent lease recovery — 2026-12-14

Request-triggered expired-run recovery is now scoped to the workspace initiating `start_run` or `list_runs`. Both the candidate SELECT and terminal UPDATE include the workspace predicate. Startup recovery remains an explicit global maintenance pass for legacy/orphaned rows. Regression coverage verifies that listing or starting an owner-workspace run can recover an expired owner run without mutating an expired run in another workspace. This is a focused acceptance cell; global startup maintenance remains privileged system behavior and should be revisited if startup is later moved into a tenant-facing process.


## Workspace-leading document chunk index — 2026-12-14

Added `idx_document_chunks_workspace_document` on `(workspace_id, document_id, ordinal)` to support workspace-bounded document retrieval and ordered chunk access without relying only on the legacy document-leading index. Fresh schemas create it in `DocumentStore`; legacy schemas create it only after the workspace migration has added `workspace_id`, avoiding startup failures against pre-migration tables. Regression coverage verifies index creation on fresh document-store databases. Search SQL continues to constrain both document and chunk rows to the selected workspace and independently applies personal-private authorship predicates.

## Workspace-scoped agent recovery acceptance — 2026-12-14

Added a regression proving that expired agent-run recovery invoked for one workspace updates only that workspace's run and appends its failure event with the same `workspace_id`; an expired run in another workspace remains running. This covers one background-operation isolation cell only. Global worker recovery remains intentionally available when no workspace filter is supplied; the full Issue #42 background/cache/search/citation/context matrix remains open.

## Workspace export combined-scope regression — 2026-12-14

Added `tests/test_workspace_export_privacy.py::test_workspace_export_combines_workspace_and_private_author_filters`, which evaluates workspace selection and personal-private authorship together: the owner-workspace export excludes another workspace's record; exporting the second workspace as a different principal is denied when it would include another member's personal-private record; the author can export that workspace and receives only its own workspace rows. This verifies the store-level export filters compose correctly, but does not authorize the `/v1/workspace/export` route for non-owners or close the remaining import/export matrix. Non-owner `/v1/*` remains fail-closed.

## Citation verification workspace boundary — 2026-12-14

Added `tests/test_answer_workspace_scope.py::test_citation_validation_rejects_a_valid_manifest_from_another_workspace`. It builds a valid answer-context manifest from a second workspace, then verifies that citation provenance succeeds only when validation uses that same workspace. Owner-workspace, omitted-scope (`None`), and unknown-workspace validation all reject the otherwise valid manifest as `source_mismatch`. This protects citation verification from treating a caller-supplied valid manifest as authority to cross workspace boundaries. It is a focused store/service acceptance cell; authenticated non-owner API access remains fail-closed and the full citation/cache/answer matrix remains open.

## Denied-request side-effect acceptance — 2026-12-14

Added `tests/test_workspace_authorization.py::test_non_owner_denials_leave_domain_and_audit_state_unchanged`. The regression seeds owner-scoped document, knowledge, and pending memory-proposal sentinels, then attempts non-owner document create/delete, knowledge update/delete, proposal creation, and proposal approval. Every request must be rejected at the non-owner `/v1/*` boundary with HTTP 403. A before/after snapshot verifies that document/chunk data, knowledge, proposal state, and workspace audit events remain unchanged. This demonstrates side-effect-free denial for these representative mutation families; it does not replace the exhaustive route-by-route matrix or authorize collaborative access.

## Agent history combined workspace/authorship boundary — 2026-12-14

Added `tests/test_agent_runtime.py::test_agent_history_combines_workspace_and_private_authorship_filters`. The regression creates completed agent runs in the owner workspace and a second workspace, authored by different principals. Each principal can list only its own run and events in its own workspace. Crossed combinations (owner principal in the second workspace, and second-workspace principal in the owner workspace) return no run or event rows. This verifies that workspace predicates and personal-private authorship filtering compose for agent history, rather than either filter being treated as sufficient alone. It is store-level acceptance only; non-owner `/v1/*` remains fail-closed and no collaborative API access is enabled.

## Portable import workspace-scope injection guard — 2026-12-14

Added `tests/test_workspace_portability.py::test_portable_import_rejects_foreign_workspace_scope_injected_into_rows`. The test takes a valid portable export, injects a `workspace_id` field into a knowledge row, recomputes the canonical SHA-256 integrity digest, and attempts import into a database containing an existing record. Import must reject the row shape despite the valid digest; the active target record remains unchanged and no safety backup is created. This proves the portable schema does not accept caller-controlled local workspace reassignment merely because the outer document is correctly re-signed. It covers one import-table family, not every table or the full import matrix.

## Portable import scope-injection guard across populated tables — 2026-12-14

Expanded the portable-import regression to populate multiple resource families (knowledge and revisions, a document with nested chunks, memory proposal/history, and audit rows), inject a foreign `workspace_id` into every populated exported row, and recompute the canonical SHA-256 digest. Import must reject the unexpected field before replacing the target database or creating its safety backup. This broadens the prior knowledge-only regression across the populated export payload, while remaining one adversarial fixture rather than a complete per-table import matrix.


### 2026-12-14 nested claim-assessment route scope

- `tests/test_assessment_workspace_matrix.py` now verifies that an authenticated session switched to the owner workspace cannot read or create assessments under a known claim ID owned by a second workspace. Both nested routes must return 404, and persisted assessment counts remain unchanged.
- Regression commit: `c8dc7653d99f6571aa8ead662b0ae2286c4cb56d`; documentation follow-up: `5eecb46e1b97e332e084fa0b4242bcf15befad9b`.
- This closes one nested claim-assessment parent/child scope cell only. Evidence assessments, relations, memory, documents, and agent nested routes retain their separate acceptance requirements. No test/CI result is claimed for this new commit.


### Agent event route scope regression — 2026-12-14

- `tests/test_agent_runtime.py::test_agent_event_route_does_not_resolve_known_foreign_workspace_run` now verifies that a known agent `run_id` from another workspace cannot retrieve events after switching the authenticated session to the owner workspace. It also verifies the foreign run is absent from the owner workspace run listing.
- Test commit: `1d5447f1c238f9978f4ef1300ff50e5dc6b12ebd`. This is route-level read coverage for one agent history path only; broader agent events, worker context propagation, and remaining Issue #42 cells are still outstanding.
- Test not run locally; exact-head CI not yet confirmed. Do not infer passing status from prior CI runs.
\n\n### Evidence-assessment foreign-parent route regression — 2026-12-14\n\n- `tests/test_assessment_workspace_matrix.py::test_claim_and_evidence_assessment_stores_respect_explicit_workspace_scope` now checks the HTTP evidence-assessment history and create routes against a known knowledge parent from another workspace. After switching to the owner workspace, both operations must return 404 and the existing assessment row count must remain unchanged.\n- Test commit: `162d03de31173f0b2b611a94156df2e47e0a6f2a`. This covers one nested route read/write cell; broader evidence-assessment operation and private-authorship coverage remains outstanding.\n- Test not run locally; exact-head CI not yet confirmed. Do not infer a passing result from earlier runs.\n

## Direct claim route foreign-ID regression — 2026-12-14

Added a route-level assertion to `tests/test_assessment_workspace_matrix.py`: after switching the authenticated session from a second workspace to the owner workspace, `GET /v1/claims/{known_foreign_claim_id}` must return 404. This complements the existing nested claim-assessment and evidence-assessment foreign-parent checks. It is one direct-resource read cell only; no claim relation or broader operation matrix is implied. Exact-head CI has not been checked for this commit; do not claim the test passed. Non-owner `/v1/*` remains fail-closed and loopback-only remains enforced.


## Validation follow-up — export privacy test lint — 2026-12-14

GitHub Actions run `49409579149` failed in Ruff on an import-order issue in `tests/test_workspace_export_privacy.py`; all subsequent checks, including pytest, were skipped. The import grouping was corrected in `c89adb5869f9f87c9ac349e28435e137589e89ee`. Await a new exact-head CI run before treating the export/private-authorship regression as validated. This is a lint correction only; it does not change application behavior or the non-owner API deny gate.


## Claim-relation foreign-parent route coverage — 2026-12-14

Added route regression coverage in `tests/test_assessment_workspace_matrix.py` (`83fe26f44cb86fb6ed0812cb57c70080b2c66587`): a known claim ID and its relation, created in a second workspace, must not be readable or usable to create a relation after switching to the owner workspace. Both relation history lookup by foreign claim ID and relation creation with foreign endpoints must return 404. This is a focused route-level negative test, not a full relation operation matrix. Exact-head CI remains pending after the previous Ruff-only failure; do not claim this test passed until the latest head has a green run.

## Private-resource portable import/export coverage — 2026-12-15

Added regression coverage for author-only export and local-owner transfer of private knowledge, documents plus their chunks, and memory proposals. For each family, a non-author export is denied; the recorded author can export; the imported resource remains personal-private and is attributed to the new local owner rather than trusting the source-local principal ID. The document test also verifies chunk authorship. This expands coverage across three source-resource families, but does not close all import/export variants: source files, derived evidence/claim resources, private history events, and malformed or adversarial payload combinations still require review. Non-owner `/v1/*` access remains fail-closed.


## Private portability coverage reconciliation — 2026-12-15

A review of the current test suite found that several import/export cells previously listed as outstanding are already implemented in `tests/test_workspace_export_privacy.py`:

- `test_private_document_export_import_transfers_document_and_chunk_authorship` verifies author-only export, preservation of the original source-file bytes and SHA-256, and transfer of document, chunk, and source-file authorship to the new local owner.
- `test_private_memory_proposal_export_import_transfers_authorship` verifies proposal, approved-memory, and memory-event privacy/authorship transfer.
- `test_private_claim_evidence_and_relation_export_import_rebuilds_local_authorship` verifies private claim, claim assessment, evidence assessment, and derived relation visibility after import; an additional workspace admin does not gain implicit access.
- Existing portability regressions also reject cross-workspace claim references, malformed scope injection, and broken claim links before target replacement.

These are store/import-export acceptance cells, not proof that every export/import variant or every malformed payload combination is covered. Remaining work includes a systematic table-by-table adversarial payload matrix, route-level export/import authorization coverage, and complete cross-resource operation coverage. Keep non-owner `/v1/*` fail-closed.

Exact-head validation: commit `04a7f078562345b85c2f8ac3465b4c74faac7fe7`, GitHub Actions run `49544938615`: 411 pytest tests passed; Ruff, JavaScript syntax, dependency audit, wheel/sdist verification, clean-wheel smoke tests, and automated axe browser audit completed successfully. One existing Starlette/httpx TestClient deprecation warning remains. The axe scan reports incomplete `aria-prohibited-attr` checks on Notes and Memory Review; this is not manual WCAG certification.


## Document deletion workspace-boundary regression — 2026-12-15

- Extended `test_document_search_context_and_source_reads_are_workspace_scoped` to exercise destructive operations against a known document ID in a second workspace.
- Deletion with the owner workspace, explicit `workspace_id=None`, and an unknown workspace must return `False`; the document must remain readable in its actual workspace. Deletion scoped to the actual workspace succeeds and the document is then absent.
- This closes one document-store destructive-operation scope cell. It does not establish the complete document operation matrix or authorize non-owner HTTP data access. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced.
- Implementation commit: `fc69f3524551cce6a767e3cb3b35966d1dd9fce2`. Await exact-head CI before treating the new regression as validated.


## Existing-session workspace switching after membership revocation — 2026-12-15

- Added `test_existing_session_workspace_switch_rechecks_membership_after_revocation`.
- One authenticated principal starts with active editor membership in the owner workspace and a second shared workspace, switches successfully between both using `X-Humanity-Workspace`, then loses only the second membership through revocation.
- The already-issued browser session receives 403 when switching into the revoked workspace while continuing to access its still-active workspace. This demonstrates request-time membership re-resolution during workspace switching, not merely session creation-time authorization.
- Regression test commit: `2dd0ab56e6d2a86648cc1187feb1ffb7144a3515`. Exact-head CI is pending; do not count this case as validated until it passes.


## Private citation provenance remains author-scoped — 2026-12-15

- Extended `test_citation_validation_rejects_a_valid_manifest_from_another_workspace` with a same-workspace admin case.
- A valid citation manifest built from an author's personal-private document verifies for that author but returns `unverified/source_mismatch` for a workspace admin. This ensures a correct digest and shared workspace membership do not override source-level privacy.
- Regression test commit: `4392cae29fcd3052f7f4d4ad77362a0e638fd8f9`. Await exact-head CI before treating this case as validated.


## Private claim assessment history and latest views — 2026-12-15

- Added `test_private_claim_assessments_remain_author_scoped_across_history_and_latest`.
- Exercises both `list_for_claim` and `latest_for_claims`: the author can read their private assessment; a same-workspace Admin cannot; unknown workspace returns no rows; omitted/explicit-None scope resolves only to the legacy owner workspace.
- Verifies a same-workspace Admin cannot create an assessment against another author's private claim, and that the denied attempt has no database side effect.
- Regression test commit: `3cde9a3d36fbef54046762ae808ec099ec21884f`. Exact-head CI pending.

## Adversarial document-source import provenance — 2026-12-15

- Added parameterized regressions for a re-signed portable export that forges document source locator metadata: negative offsets, unsupported locator kinds, and end offsets beyond extracted text.
- Each case must be rejected before replacing the active target database or creating the safety backup; the pre-existing target knowledge row must remain intact.
- Test commit: `d6bfd2c1f2938bd7944807d80dba0041639adbd0`. Exact-head CI is pending. This covers source-locator metadata validation, not the full table-by-table adversarial import matrix.


## PDF source locator page validation — 2026-12-15

- Hardened portable-import validation so locator offsets must be actual integers (booleans are rejected despite Python's bool/int inheritance).
- PDF page locators must use an actual integer page number in the inclusive range 1..page_count, and the source media type must be PDF.
- Added re-signed adversarial-import cases for boolean offsets, page zero, boolean page numbers, and page numbers beyond the source PDF's declared page count. Each case asserts rejection before target replacement and before safety-backup creation.
- This closes a narrow provenance-metadata validation gap. DOCX locator schema validation and the remaining table-by-table adversarial import matrix are still outstanding. Non-owner `/v1/*` remains fail-closed; loopback-only operation remains enforced.
- Implementation commit: `eb648e4e02749b47bf5ccf809d3630cf9bce5791`; regression tests: `1bba103da0adee8c388ed7c8d0713381ebcdefb7`. Await exact-head CI for these changes.


## PDF and DOCX source-locator schema hardening — 2026-12-15

- Portable import now rejects boolean offsets (Python booleans are not accepted as integer offsets), invalid PDF page values, and PDF page references beyond the source's declared page count.
- DOCX paragraph locators require a non-negative integer paragraph index. DOCX table-row locators require non-negative integer table/row/cell indexes and string cell text; source media type must match the locator family.
- Adversarial, re-signed import regressions assert rejection before target database replacement and before safety-backup creation for malformed PDF and DOCX locator metadata.
- The first exact-head run exposed an overly narrow expected-error regex in the new PDF tests (the validator correctly raised the more specific page-validation error). The test expectation was broadened to the stable locator-error family; no validation was weakened.
- PDF/DOCX provenance metadata checks are narrower than the full import matrix. Remaining work includes exhaustive malformed payload coverage for every exported table, cross-resource consistency, and route-level authorization coverage. Non-owner `/v1/*` remains fail-closed; loopback-only operation remains enforced.
- PDF validator commit: `eb648e4e02749b47bf5ccf809d3630cf9bce5791`; PDF tests: `1bba103da0adee8c388ed7c8d0713381ebcdefb7`; expectation correction: `8089d5cb91f707f95cae5ec9370716f4fedd9e46`; DOCX validator: `899ad6cf9fe4cf3b8568cc59bfe9b44ab9616358`; DOCX tests: `bb55211322d5ceb75b5b75fb6a58ad63912d78bf`. Await exact-head CI before counting these additions as validated.


## Strict integer validation for portable document rows — 2026-12-15

- Portable import now requires document character and chunk counts, chunk ordinals, and chunk start/end offsets to be actual integers; Python booleans are rejected even though they are subclasses of `int`.
- Added re-signed adversarial import cases for boolean values in each of those five fields. Each case verifies rejection before the active target database is replaced and before a safety backup is created.
- This closes a narrow malformed-document-metadata cell. It does not complete the table-by-table import matrix or authorize non-owner API access. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced.
## Workspace-leading memory query indexes — 2026-12-15

- Added schema migration 7 with workspace-leading composite indexes for `memory_proposals` (`workspace_id, status, created_at, id`), `memory_items` (`workspace_id, status, updated_at, id`), and `memory_events` (`workspace_id, occurred_at, id`).
- These indexes support tenant-bounded filtering and ordering; they do not replace SQL workspace predicates or personal-private authorship checks.
- Added `tests/test_memory_workspace_indexes.py` for fresh initialization and migration reapplication to an existing workspace database.
- This performance improvement does not close Issue #42. Non-owner `/v1/*` remains fail-closed and loopback-only operation remains enforced.


## Audit-event explicit-null workspace scope — 2026-12-15

- `AuthStore.list_audit_events()` retains the legacy owner-workspace default when the caller omits `workspace_id`.
- An explicitly supplied `workspace_id=None` now returns an empty result before opening SQLite, rather than silently falling back to the owner workspace.
- Regression coverage verifies omitted-scope owner behavior, explicit second-workspace filtering, and fail-fast no-database-access behavior for explicit null scope.
- This closes one audit-store scope cell only. It does not complete the broader Issue #42 audit-event, route, or role/status matrix. Non-owner `/v1/*` remains fail-closed; loopback-only operation remains enforced.
- Exact-head CI has not yet been observed for this change; no test pass is claimed.


## Audit-event write workspace scope — 2026-12-15

- `AuthStore.record_audit_event()` now accepts an explicit keyword-only `workspace_id` and writes that workspace ID into the audit row.
- Omitting the argument preserves the local-owner default for existing owner-only callers.
- Explicit `workspace_id=None` is a fail-closed no-op before opening SQLite; an unscoped event is never silently attributed to the owner workspace.
- Regression coverage verifies owner-default writes, explicit second-workspace writes, and no database access for explicit-null writes.
- This closes one audit-store write-scope cell only. It does not complete the broader Issue #42 matrix or authorize non-owner API access.


## Audit API selected-workspace isolation — 2026-12-15

- Added route-level regression coverage for `GET /auth/events` when the owner has more than one active workspace membership.
- The test creates distinct audit events in the owner and second workspace, selects each workspace through `X-Humanity-Workspace`, and asserts that each response contains only its selected workspace's event.
- It also checks that an unknown workspace selection is denied.
- This complements store-level explicit-null read/write coverage; it does not complete Issue #42's full role/status, authorship, or background-operation matrix.


## Audit-event initiating-principal attribution — 2026-12-15

- Added an additive nullable `principal_id` column to `auth_audit_events`; existing databases gain the column without rewriting prior rows.
- `AuthStore.record_audit_event()` accepts explicit workspace and principal attribution. Explicit `workspace_id=None` remains a fail-closed no-op.
- Audit reads return the stored principal ID alongside event type, subject, timestamp, and workspace-filtered rows.
- Successful owner login events now identify the owner principal. Failed or rate-limited unauthenticated attempts are not falsely attributed to the owner.
- Regression coverage checks persistence through the store and selected-workspace API reads. This is a narrow audit attribution slice, not the full Issue #42 matrix.


## Auth-session audit actor propagation — 2026-12-15

- Session creation records the initiating principal in the dedicated `principal_id` field, retaining the existing subject value for compatibility.
- Revocation of other sessions and logout events retain the authenticated principal responsible for the action.
- Authenticated owner password changes are attributed to the owner principal; setup-time password initialization remains unattributed because no authenticated actor is available.
- Regression tests cover session creation, session revocation, password-change attribution, and cross-principal audit visibility within a selected workspace.
