# Collaborative Workspaces — 0.3 Architecture Proposal

Status: architecture baseline with a partially implemented, fail-closed workspace boundary. Identity, membership, capability, workspace-column, authorship, and scoped-store foundations are implemented; additional human accounts remain disabled until the remaining collaborative workflows and end-to-end negative tests are complete.

## 1. Goal and non-goals

0.3 evolves HUMANITY ONE from one local owner into multiple people collaborating in explicitly bounded workspaces. It must preserve personal data sovereignty while allowing people to share selected knowledge, review proposals, and make accountable decisions together.

This increment is not a public hosted multi-tenant service, social network, anonymous public collaboration system, or permission to expose the current loopback-only server. Remote deployment, federation, public registration, and autonomous external actions remain out of scope.

## 2. Current baseline and migration constraint

The current implementation retains one legacy `owner_identity` credential row and a single local SQLite database, but also has principal-bound sessions, a private personal workspace, memberships, role capabilities, workspace columns on portable domain tables, and a resource-authorship registry. HTTP requests resolve workspace context on every request. The API intentionally remains single-owner for now: non-owner principals are denied at the `/v1/*` data boundary until every collaborative workflow is enabled and exhaustively tested. A visibility label alone is not an access-control boundary.

The 0.3 implementation must be additive and migration-first. Existing data must be assigned to one private personal workspace for the existing owner without changing record IDs, content, provenance, revisions, memory lifecycle, or audit history. Existing installations must remain usable after a failed migration, and the migration must be idempotent and backed by a verified pre-migration database copy.

## 3. Core domain model

- **Principal**: a human account identity. Authentication credentials and sessions belong to a principal, not to a workspace.
- **Workspace**: the tenant and authorization boundary. Every workspace has a stable opaque ID, name, creation metadata, and lifecycle state.
- **Membership**: a principal's relationship to a workspace, with role, status, grantor, and timestamps. Membership is explicit and revocable.
- **Workspace resource**: a knowledge record, document, memory proposal, approved memory item, decision, conflict, agent run, or other collaborative object owned by exactly one workspace unless a future federation protocol explicitly defines otherwise.
- **Audit event**: an append-only record identifying the acting principal, workspace, action, target, timestamp, and minimal change metadata. It must not copy secrets or unnecessary private content.

A principal may belong to many workspaces. A workspace may have multiple owners. The system must prevent removal or demotion of the last active owner unless ownership is transferred atomically in the same transaction.

## 4. Roles and authorization

Initial workspace roles:

| Role | Read | Create/edit own permitted resources | Review/approve | Manage members/settings |
|---|---|---|---|---|
| Owner | All workspace-shared resources; private resources only when an explicit privacy policy grants access | Yes | Yes | Yes; multiple owners allowed |
| Admin | All workspace-shared resources; private resources only when an explicit privacy policy grants access | Yes | Only when explicitly granted by workspace policy | Yes, except transfer/remove owners |
| Editor | Resources visible to the workspace | Yes, subject to resource policy | No by default | No |
| Reviewer | Resources explicitly submitted or shared for review | No by default; may add review annotations | Yes, only for assigned review actions | No |
| Viewer | Resources visible to the workspace | No | No | No |

Authorization must be enforced server-side for every read, write, export, search, attachment, citation, history, and agent/tool operation. Hiding a UI control is never an authorization check. Deny by default; validate both workspace membership and resource visibility on every request. A resource ID supplied by a caller must never be enough to cross workspace boundaries.

Role names are starting policy vocabulary, not a hard-coded substitute for capability checks. Sensitive actions (workspace export, deletion, ownership changes, memory approval, conflict resolution, and agent execution) require explicit capabilities and audit events. Approval authority is always attributable to a human principal; agent output cannot approve its own proposal.

## 5. Visibility and sharing rules

- `private`: visible only to its author and workspace owners/admins where the workspace policy explicitly allows administrative access; default is not automatically visible to every member.
- `workspace`: visible to active members according to their role and resource-specific policy.
- `public`: disabled in the initial 0.3 implementation. Public publication requires a separate explicit publication workflow, disclosure, and revocation/retention policy; it must not mean merely "shared".

The current `shared` value must be migrated conservatively to `workspace` visibility only inside the newly created personal workspace; it must not make content visible outside that workspace. Existing `public` values, if any, must be preserved as data but treated as non-public until a future publication workflow is designed. No cross-workspace sharing is allowed in 0.3.

## 6. Authentication and sessions

Authentication identifies a principal independently of any workspace. A session contains a principal identity and session metadata; it does not carry a permanently selected role. Workspace authorization is resolved from current membership on each request so revocation takes effect without waiting for session expiry.

The current singleton owner login must be migrated to one principal while retaining the existing password hash where safe and revoking pre-migration sessions. New account enrollment and invitation acceptance require an explicit, abuse-resistant flow; public self-registration is not assumed. Password recovery, MFA, external identity providers, and remote identity verification remain separate decisions and must not be implied by this design.

## 7. API and application boundary

All workspace-scoped endpoints must require an explicit workspace context, either through a validated route segment or a server-resolved active workspace. The server must verify membership before loading or returning resource data. Avoid trusting a client-supplied `workspace_id` without an independent membership check.

Proposed route families (illustrative, not a frozen contract):

- `/v1/workspaces` — list and create workspaces available to the principal.
- `/v1/workspaces/{workspace_id}/members` — list, invite, change role, suspend, and revoke membership.
- `/v1/workspaces/{workspace_id}/knowledge` — workspace-scoped knowledge CRUD/search/history/export.
- `/v1/workspaces/{workspace_id}/memory` — proposals, approvals, lifecycle, and event history.
- `/v1/workspaces/{workspace_id}/decisions` and `/conflicts` — accountable collaborative review.
- `/v1/workspaces/{workspace_id}/agents` — only explicitly permitted tools and runs, with the initiating principal recorded.

Existing single-workspace endpoints may remain as compatibility wrappers for the personal workspace during migration, but they must call the same authorization-aware service layer. Avoid duplicating business logic or leaving a legacy route that bypasses workspace checks.

## 8. Storage and migration sequence

1. **Implemented:** principals, principal-scoped credentials, workspaces, memberships, service identities, and Reviewer capability grants using versioned transactional SQLite migrations.
2. **Implemented:** one private personal workspace and active Owner membership for the legacy owner.
3. **Implemented:** non-null `workspace_id` on all 18 portable domain tables, with an additive default/backfill that preserves primary keys and provenance.
4. **Implemented:** workspace indexes, immutable ownership guards, workspace deletion protection, and database triggers enforcing same-workspace parent/child links. These are trigger-backed checks, not composite foreign keys.
5. **Implemented:** portable schema 1.5.0 compatibility. The legacy export refuses non-owner workspace data; import assigns rows to the destination owner's personal workspace.
6. **Implemented for the current owner-scoped boundary:** route/store/query/export/search/citation/background paths now receive explicit workspace context; resource writes register authorship atomically; private knowledge reads require the recorded human author. The non-owner data gate remains active while the broader collaborative policy is not enabled.
7. **Implemented in the current regression suite:** fresh/legacy migration, scoped knowledge access, portable round-trip, imported-private visibility, and cross-workspace relationship/export checks. Broader role-by-role tests remain required before enabling additional accounts.
8. Invitation, enrollment, membership administration, and collaborative UI are implemented in PR #40 but are not release-enabled. Non-owner `/v1/*` data access remains denied until the complete route/store/role/status and cross-workspace acceptance matrix passes.

SQLite migration must run transactionally where supported, be safe to retry, and fail closed if any record cannot be mapped. Backups must exclude secrets exactly as current export rules require; database backups remain sensitive.

## 9. Required invariants and test plan

- No principal can read or mutate a resource outside an active membership and permitted visibility.
- Revoked or suspended membership loses access on the next request, even with an existing session.
- Resource IDs, search terms, pagination cursors, exports, source URLs, citation IDs, and history endpoints cannot be used as cross-tenant oracles.
- All linked records and provenance references remain within one workspace unless a separately approved share object is introduced later.
- The last active workspace owner cannot be removed or demoted.
- Every membership, role, approval, export, deletion, and privileged agent action records the acting principal and workspace.
- Memory proposals remain pending until an authorized human reviewer approves them.
- An agent cannot grant itself membership, role elevation, approval authority, or cross-workspace access.
- Migration tests cover fresh databases, populated 0.1 databases, interrupted/retried migration, and preservation of IDs/content/history.
- API tests exercise every endpoint as owner, admin, editor, reviewer, viewer, non-member, suspended member, and revoked member.
- UI tests are supplementary; server-side authorization tests are mandatory.

## 10. Approved product and governance decisions

The owner approved the following defaults on 2026-12-06. They are binding implementation constraints for 0.3:

1. **Enrollment**: only workspace owners create invitations. Each invitation is single-use and expires. Public self-registration is disabled.
2. **Workspace creation**: any authenticated principal may create a private workspace, subject to quotas. Workspace creation does not publish or share its contents.
3. **Reviewer authority**: Reviewer capabilities are granted explicitly by workspace policy. High-impact actions remain restricted to Owner/Admin; a Reviewer role alone does not imply approval or destructive authority.
4. **Personal-private visibility**: personal-private records are visible only to their author by default. Owners and administrators do not receive implicit inspection access; access requires an explicit policy grant.
5. **Recovery and MFA**: account recovery and MFA are a separate design decision required before any remote or hosted deployment. Remote access remains disabled.

These decisions do not authorize federation, public publishing, public registration, or remote hosting. Quota values, recovery mechanics, and MFA methods remain implementation/design details to settle before their respective features ship.

## 11. Delivery slices

- **0.3a — identity and tenant schema**: **FOUNDATION COMPLETE** — principals, credentials, workspaces, memberships, additive migration, personal-workspace backfill, and ownership guards.
- **0.3b — authorization service**: **FOUNDATION COMPLETE, ACCOUNT ACCESS DISABLED** — membership resolution, role capabilities, Reviewer grants, request workspace context, route capability checks, and the transitional non-owner deny gate are implemented.
- **0.3c — invitations and membership administration**: **IMPLEMENTED IN PR #40; NOT RELEASE-ENABLED** — versioned invitation/handle schema, Owner-only invitation and membership administration, atomic single-use acceptance, Argon2id local credentials, account-handle login, workspace selection, and People & Access UI are implemented. The non-owner `/v1/*` gate remains active until the complete role-by-role and data-isolation matrix passes.
- **0.3d — collaborative workflows**: **OWNER-SCOPED FOUNDATION COMPLETE** — workspace columns, authorship writes, scoped domain stores, exports, search/context/citation paths, and agent history are implemented. Cross-workspace data paths have regression coverage, but the collaborative account boundary remains fail-closed.
- **0.3e — UI and migration validation**: **IMPLEMENTED / VALIDATION IN PROGRESS** — migration, import/export, private-visibility, source-detachment, workspace switcher, member management, and collaborative UI are present. Remaining work is exhaustive role/status/API negative coverage and final validation; this status does not authorize enabling non-owner data access.

No remote hosting, federation, public publishing, or autonomous external side effects are included in 0.3.

## 12. Implementation inventory

The current codebase's authentication, SQLite tables, request routes, data relationships, and migration hazards are mapped in [WORKSPACE_MIGRATION_INVENTORY.md](WORKSPACE_MIGRATION_INVENTORY.md). That inventory is the implementation checklist companion to this architecture proposal. It confirms that all resource families, not only knowledge records, need tenant scoping before invitations or multi-user UI can be enabled.


## 13. 0.3c execution contract

The implementation-ready contract is maintained in [WORKSPACE_ONBOARDING.md](WORKSPACE_ONBOARDING.md). Its invitation lifecycle, local principal handle, multi-account authentication compatibility, Owner-only membership administration, workspace selection, and atomic enrollment transaction have been implemented in PR #40. The route capability registry and role-boundary regression tests are also implemented.

The remaining release gate is the complete route/store/role/status acceptance matrix, including negative tests for every non-owner role and revoked or suspended memberships. PR #40 has been merged, but implementation does not imply release enablement: the existing non-owner API deny gate remains active until the complete acceptance matrix and release-candidate validation pass on `main`.
## 0.3c validation update — enrollment audit attribution — 2026-12-09

- Enrollment audit rows for invitation creation, acceptance and revocation, Reviewer capability grant/revocation, and membership changes are explicitly attributed to the workspace where the operation occurred. Regression tests prove these events are visible in that workspace's audit listing and absent from the local-owner listing.
- Existing sessions are rechecked against current principal status; suspension invalidates an already-issued session, and the denied mutation is side-effect-free.
- PR #40 integration CI run [#48226719798](https://github.com/JoTalbot/humanity-os/actions/runs/48226719798) passed all 13 quality steps with **359 pytest tests passed and 1 existing deprecation warning**. Automated axe scans reported no violations, with two incomplete checks; this is not manual WCAG acceptance.
- This validation does not satisfy the complete isolation matrix. Keep non-owner `/v1/*` access denied and the loopback-only boundary in force until issue #42 exit criteria are met.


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
