# Delivery Roadmap

## 0 — Foundation
Deliver constitution draft, architecture, data model, agent contract, threat model, governance, product spec and acceptance criteria. Exit: consistency review complete; open decisions recorded.

## 1 — Personal Core
Implement private workspace, identity, authorisation, event history, storage adapters, versioned full-workspace export, verified deletion, backup and restore. Exit: export coverage and secret exclusion verified; deletion requires an explicit offline confirmation and a verified safety backup; restore demonstrated.

## 2 — HUMANITY ONE
Implement provider-neutral model gateway, document ingestion, source-aware search, provenance, explicit memory, responsive UI and local deployment. Local text/Markdown ingestion, chunk-level lexical retrieval, bounded source-grounded context preparation, provenance-only citation validation, provider-backed answer synthesis with explicit per-request consent, evidence-aware reasoning context, an explicit owner-approved memory API, and a responsive local workspace UI now exist. PDF/DOCX/OCR, semantic retrieval/reranking, semantic citation-support assessment, and a dedicated memory review workflow remain open. Exit: primary journey works end-to-end; no model provider receives data without explicit configuration and user disclosure.

## 3 — Agent Runtime
Implement bounded lifecycle, capabilities, approvals, tool adapters, quotas, cancellation and audit. Exit: tests prove agents cannot exceed permissions.

## 4 — Release hardening
Complete focused engineering review, privacy and accessibility evaluation, dependency/build validation, documentation review, and the milestone-based RC test campaign. Exit: documented limitations, no unresolved release-blocking defect, reproducible automated build/validation evidence, and an explicit owner decision on deferred operational acceptance. Manual operator acceptance is currently deferred and is not a development gate. A separate independent security review is not part of this delivery plan.

## 5 — Public 0.1
Publish source, specs, reproducible build, deployment/operator guides, known limitations and contribution process. Exit: an independent developer can install, operate and extend the system.

## Post-0.1 delivery sequence

- **0.2 — HUMANITY ONE usability and knowledge workflows:** complete cursor-based browsing across the knowledge workspace; add practical record editing and immutable history navigation; improve memory review and source inspection; keep provider use opt-in and local-first.
- **0.3 — Collaborative workspaces:** define multi-owner identity, roles, tenancy boundaries, shared knowledge visibility, and accountable approvals before implementation.
- **0.4 — Agent collaboration:** introduce explicitly approved multi-step plans, bounded execution graphs, per-step audit, cancellation, quotas, and human checkpoints. No autonomous external side effects by default.
- **0.5 — Opt-in federation prototype:** interoperable exchange with explicit consent, provenance preservation, revocation, and anti-capture safeguards.
- **1.0 — Mature open infrastructure:** only after independent implementations and governance/security maturity.

The 0.2 usability increment now includes server-cursor pagination for Notes, memory proposals, and the approved memory library, alongside record editing, immutable history, and lifecycle filters. The 0.1 release remains a completed milestone; later roadmap items are not implied to be implemented.

## Delivery discipline
Work in coherent milestone batches. Run targeted checks during development and the configured integration, migration, recovery and security-related engineering checks at the release-candidate milestone. Never claim a test passed unless executed and recorded.

## 0.2 validation — 2026-12-06

- Memory proposal and approved-memory library now use server-side keyset pagination, independent previous/next navigation, status-filter reset, and an exact pending-proposal count.
- Automated CI run [#47576389632](https://github.com/JoTalbot/humanity-os/actions/runs/47576389632) passed on commit `7fffbd9b0cdeeaee74c83c659d04559c8f9b9d42`, including lint, JavaScript syntax, pytest, dependency audit, wheel/sdist build, package verification, clean-environment smoke test, and automated axe WCAG 2.2 A/AA browser audit.
- Manual WCAG verification, independent security review, clean-machine restore/crash-recovery exercise, and representative real-world OCR evaluation remain deferred by explicit owner decision.

## 0.3 identity, workspace ownership, and authorization foundation — 2026-12-06

- Added [Collaborative Workspaces architecture proposal](COLLABORATIVE_WORKSPACES.md) and the [workspace migration inventory](WORKSPACE_MIGRATION_INVENTORY.md), mapping the authentication boundary, 18 portable domain tables, route families, relationship constraints, and migration hazards.
- The owner approved all five policy defaults: owner-created single-use expiring invitations; private workspace creation by any authenticated principal with quotas; explicit Reviewer capabilities with high-impact actions reserved to Owner/Admin; no implicit admin access to personal-private records; and separate recovery/MFA design before remote deployment.
- Implemented schema migrations 1–4: principal-scoped credentials, workspaces, memberships, service identities, Reviewer capability grants, and a private personal workspace for the legacy owner.
- Backfilled `workspace_id` across all 18 portable domain tables, preserving existing IDs and history. Database triggers enforce known workspace IDs, immutable ownership, workspace deletion protection, and same-workspace relationships.
- Preserved portable schema 1.5.0 compatibility. Legacy exports remain owner-workspace-only and reject mixed/non-owner workspace data; imports assign rows to the destination personal workspace.
- Added deny-by-default membership resolution, role capability checks, explicit Reviewer grants, and per-request workspace context in ASGI middleware.
- This is still not complete multi-user support. Every route/store/search/export/citation/background operation must consume the resolved workspace and capability context; author-only personal-private visibility, multi-account login, invitations, and collaborative UI remain unfinished.
- Loopback-only access remains enforced. The shared bearer token has no human principal or workspace context and must not be used as a multi-user authorization path.
- Authorization/capability CI runs [#47630530923](https://github.com/JoTalbot/humanity-os/actions/runs/47630530923) and [#47630641577](https://github.com/JoTalbot/humanity-os/actions/runs/47630641577) passed all 13 steps, including tests, dependency audit, package verification, smoke test, and automated axe WCAG 2.2 A/AA audit.


### 0.3b API authorization boundary — 2026-12-06

- Added route-level capability enforcement for authenticated API requests, with dedicated permissions for memory approval, conflict resolution, claim/evidence review, and agent invocation.
- The legacy bearer token resolves only to the local owner principal/workspace; authentication audit events require Owner/Admin.
- A temporary non-owner deny gate protects personal-private records because store-level workspace and author filters are not complete. This gate is an intentional safety control, not collaborative-access completion.
- Tests cover role denial, denied-write side effects, owner access, audit-log access, and legacy bearer context. The exact-head CI run was still completing package smoke and automated accessibility checks at the time of the status entry.
- Remaining 0.3b work: persist per-record author attribution, pass explicit workspace scope through every store and derived workflow, implement author-only private visibility, and add cross-workspace negative tests. Only then may the non-owner gate be reconsidered.



### 0.3c — Resource authorship foundation (in progress)

- [x] Add a separate authorship registry for the 18 portable resource families without rewriting immutable domain rows.
- [x] Backfill legacy resources to the local owner principal and private personal workspace.
- [x] Validate human/service actor references and make authorship identity immutable.
- [x] Add an idempotent backfill test covering resources and immutable revisions.
- [ ] Populate authorship atomically from every store create path using explicit request principal/workspace context.
- [ ] Enforce author-only personal-private visibility and workspace-scoped read/update/delete/search/export paths.
- [ ] Pass cross-workspace and non-author negative tests before reconsidering the non-owner API denial.



#### 0.3c validation — 2026-12-06

- Exact-head code/test CI run [#47632279351](https://github.com/JoTalbot/humanity-os/actions/runs/47632279351) passed all 13 workflow steps, including 299 passing tests.
- The automated axe workflow passed with incomplete aria-prohibited-attr checks on Notes and Memory Review; no claim of manual WCAG certification is made.
- The next gate remains author/workspace context on every create/read/update/delete/search/export path plus cross-workspace negative tests. The temporary non-owner API denial stays enabled.


#### 0.3d — Atomic authorship writes (in progress)

- [x] Add a transaction-scoped authorship metadata writer.
- [x] Attribute KnowledgeStore creates and immutable revision snapshots.
- [x] Attribute text/binary documents, chunks, and original-source metadata.
- [x] Attribute memory proposals, approved items, and lifecycle events.
- [x] Pass explicit request principal/workspace into core HTTP create and review operations.
- [x] Test authorship rows for knowledge revisions, documents/chunks, proposals, approved memories, and memory events.
- [ ] Add workspace/author filtering to all reads, updates, deletes, search, context building, and exports.
- [ ] Verify dependent document-memory links and event histories cannot cross workspace boundaries.
- [ ] Pass cross-workspace and non-author private-resource negative tests before relaxing the non-owner API gate.

- [x] Persist explicit workspace_id on knowledge/revisions, documents/chunks/source metadata, and memory proposals/items/events, matching authorship metadata and enabling existing database ownership triggers to validate the insert relationships.

- Exact-head code CI run #47633970054 passed lint, JavaScript syntax, 300 pytest tests, dependency audit, wheel/sdist build and verification, and clean-environment package smoke test. Final browser audit status remains pending until the workflow concludes.


#### 0.3e — Knowledge workspace-scoped reads and mutations (in progress)

- [x] Add workspace-qualified KnowledgeStore detail/list/update/delete queries.
- [x] Restrict personal-private knowledge reads to the recorded human author.
- [x] Scope immutable revision history to its workspace.
- [x] Forward authenticated workspace/principal context from core Knowledge HTTP routes.
- [x] Add integration tests for cross-workspace read/update/delete isolation and private author visibility.
- [ ] Scope knowledge/workspace exports and all dependent Knowledge relationships.
- [ ] Apply equivalent workspace/author boundaries to DocumentStore and MemoryStore.
- [ ] Scope remaining stores, search/context joins, and event histories.
- [ ] Complete cross-workspace and non-author negative tests before changing the non-owner API gate.

- Latest exact-head CI run for this tranche: [#47634607152](https://github.com/JoTalbot/humanity-os/actions/runs/47634607152), pending at documentation time.


- Compatibility follow-up: initial CI run [#47634607152](https://github.com/JoTalbot/humanity-os/actions/runs/47634607152) exposed four legacy portable-import test failures because the new store defaults assumed the local workspace ID. The HTTP routes continue to pass workspace explicitly; legacy direct store calls now retain an unscoped compatibility default, and revision writes inherit the imported row's workspace. Corrective code commit: `eef36afcce9e1cb06ae2d94d0c02121aafa11e33`. Exact-head CI run [#47634869541](https://github.com/JoTalbot/humanity-os/actions/runs/47634869541) is in progress; its test result is not yet known.

- Import compatibility refinement: portable imports intentionally do not serialize local authorship identities. Legacy direct store calls therefore omit the optional `principal_id` and preserve the historical read behavior; authenticated HTTP Knowledge routes always provide the resolved principal, activating personal-private author filtering. Workspace-scoped HTTP queries still pass `workspace_id` explicitly. Latest exact-head CI run [#47635019128](https://github.com/JoTalbot/humanity-os/actions/runs/47635019128) is running; no green status is claimed yet.


#### 0.3c workspace isolation acceptance — status 2026-12-17

- [x] Additive resource-authorship registry and legacy backfill for the 18 portable resource families.
- [x] Core write-path authorship for knowledge/revisions, documents/chunks/source metadata, memory proposals/items/events.
- [x] Workspace/principal scoping improvements across knowledge, documents, memory, claims/assessments, reasoning, answer context/citations, agent runtime, and portable exports in the validated paths.
- [x] Route/method capability registry coverage, including duplicate-registration rejection (PR #264; exact-head CI #2195 passed).
- [x] Focused private portable-import authorship coverage (PR #266; exact-head CI #2194 passed), workspace export principal enforcement (PR #267; exact-head CI #2204 passed), and explicit-principal export regression (PR #268; exact-head CI #2207 passed).
- [x] Agent invocation run/event provenance regression (PR #269; exact-head CI #2209 passed).
- [ ] Complete resource-by-resource operation matrix, nested foreign-parent/known-child checks, role/grant/status and session lifecycle matrix, background/cache/search/context propagation matrix, and all export/import variants.
- [ ] Reconcile stacked draft branches and review exact-head CI evidence before considering any merge or release decision.
- [ ] Keep non-owner `/v1/*` access denied until Issue #42 exit criteria are met. No collaborator enablement, remote hosting, federation, or deployment is authorized by this roadmap update.


#### 0.3c workspace isolation acceptance — completion candidate 2026-12-19

- [x] Complete the resource-by-resource operation inventory and map the six scope axes (owner, authorized second workspace, unjoined second workspace, unknown workspace, omitted scope, explicit null scope) to store-level and all-route regression evidence.
- [x] Complete nested foreign-parent/known-child coverage across documents/chunks, claims/relations/assessments, evidence, memory, and Agent Runtime runs/events.
- [ ] Confirm the complete role/grant/status/session matrix for Owner, Admin, Editor, Reviewer, and Viewer with passing exact-head CI; reviewer grants/revocation; suspended principals/memberships; revoked memberships; and already-issued session revalidation.
- [x] Complete background/lease/recovery, answer-context, citation, search/index, request-local cache, audit-event, and agent/tool workspace/principal propagation evidence.
- [x] Bind Knowledge and Memory pagination cursors to workspace/principal scope (and query/status filters); reject cross-scope replay.
- [x] Verify portable workspace/knowledge export-import and full/encrypted backup-restore behavior for private authorship and foreign-workspace preservation.
- [x] Keep the non-owner `/v1/*` API gate fail-closed; no collaborator enablement, public registration, remote hosting, federation, or deployment.
- [x] Update the migration inventory, collaborative-workspace architecture, privacy model, repository status, local-development/release instructions, and delivery roadmap with the implementation and validation evidence.
- [ ] Reconcile stacked Draft branches and make any merge/release decision only with explicit approval. No PR in this stack is merged by this batch.

The current exact-head CI attached to [PR #464](https://github.com/JoTalbot/humanity-os/pull/464) is authoritative for release readiness. CI #2712 passed 519 tests and the full packaging/smoke/axe pipeline on its source/test revision, but surfaced two non-failing warnings; the PR follow-up replaces the deprecated TestClient backend with `httpx2` and audits every installed third-party distribution while excluding only the unpublished local project package. The exact-head checks validate those follow-up changes and this documentation revision. The axe scan has incomplete checks on Notes and Memory Review; manual WCAG review remains deferred and no manual WCAG 2.2 AA certification is claimed.
