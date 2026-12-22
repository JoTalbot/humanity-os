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

- `private`: visible only to its recorded human author by default. Owners and administrators receive no implicit inspection access; an explicit, auditable policy grant is required.
- `workspace`: visible to active members according to their role and resource-specific policy.
- `public`: disabled in the initial 0.3 implementation. Public publication requires a separate explicit publication workflow, disclosure, and revocation/retention policy; it must not mean merely "shared".

The current `shared` value must be migrated conservatively to `workspace` visibility only inside the newly created personal workspace; it must not make content visible outside that workspace. Existing `public` values, if any, must be preserved as data but treated as non-public until a future publication workflow is designed. No cross-workspace sharing is allowed in 0.3.

Derived resources must not become a side channel around source privacy. A conflict, decision, assessment, reasoning result, answer context, citation, or agent artifact that references personal-private knowledge is visible only when the requesting principal is authorized to see every referenced private source. Owners and administrators do not inherit access from their role. Missing source or derived-resource authorship metadata fails closed. Derived writes validate source references in the selected workspace and record the derived resource's own authorship atomically.

The current KnowledgeStore implementation applies this rule to conflict and decision creation, reads, lists, and conflict resolution. Their API handlers pass the authenticated principal; direct store reads without a principal cannot reveal records backed by another human's personal-private knowledge.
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
8. Invitations, membership administration, and collaborative UI remain disabled until the fail-closed boundary is intentionally lifted after that validation.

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
- **0.3c — invitations and membership administration**: **NOT ENABLED** — expiring invitations, role management, revocation UI, and multi-account login remain future work.
- **0.3d — collaborative workflows**: **OWNER-SCOPED FOUNDATION COMPLETE** — workspace columns, authorship writes, scoped domain stores, exports, search/context/citation paths, and agent history are implemented; the broader multi-account workflow remains behind the fail-closed gate.
- **0.3e — UI and migration validation**: **IN PROGRESS** — migration, import/export, private-visibility, source-detachment, and cross-workspace regression coverage is present; workspace switcher, member management, and collaborative UI remain future work.

No remote hosting, federation, public publishing, or autonomous external side effects are included in 0.3.

## 12. Implementation inventory

The current codebase's authentication, SQLite tables, request routes, data relationships, and migration hazards are mapped in [WORKSPACE_MIGRATION_INVENTORY.md](WORKSPACE_MIGRATION_INVENTORY.md). That inventory is the implementation checklist companion to this architecture proposal. It confirms that all resource families, not only knowledge records, need tenant scoping before invitations or multi-user UI can be enabled.


## 12. 0.3c enforcement boundary — 2026-12-19

The workspace-isolation acceptance tranche is implemented behind a deliberately closed collaboration gate:

- Every registered `/v1/*` route method is classified by capability. The route-level denial matrix proves that non-owner requests, unjoined-workspace selections, and unknown-workspace selections are rejected before persistent side effects.
- Request handlers use the resolved `request.state.workspace_id` and `request.state.principal_id`; they do not fall back to the local owner identity when request context is absent.
- Workspace membership grants access only to workspace-visible resources. Personal-private resources remain author-only, including when the caller is an Owner or Admin. A null principal is not an owner identity, and a missing authorship registry hides private Knowledge rows rather than exposing them.
- Knowledge and Memory pagination cursors are bound to the current workspace/principal context (and their query/status filter). Replaying a cursor from another workspace or principal is rejected; the underlying queries remain independently workspace-filtered.
- Document search, answer-context construction, citation verification, claims, assessments, reasoning, memory lifecycle events, agent runs/events, and authentication audit events retain the selected workspace and principal through their read/write paths.
- Agent Runtime run creation, heartbeat/lease renewal, completion, and expiry recovery carry an explicit workspace. Run and event authorship retain the initiating principal; recovery is scoped to the workspace being processed.
- There is no shared/distributed data cache or external job queue. Reasoning assessment memoization is local to one invocation. The agent heartbeat/lease/recovery lifecycle is the only background-like execution path in this tranche.
- Workspace and knowledge exports require explicit workspace and principal scopes. Full database backups remain local-owner backup/restore operations and are not exposed as cross-workspace API exports. Portable imports are explicit local-owner operations.

The non-owner API gate remains fail-closed. Invitations, public registration, remote hosting, federation, and general collaborator access are not enabled by this work. The automated axe scan remains in CI; manual WCAG review is deferred and no manual WCAG 2.2 AA acceptance is claimed.


**Validation record:** CI [#2768](https://github.com/JoTalbot/humanity-os/actions/runs/50485888359) on SHA `87cd5f3c494a3fda213edf1b820c6fbdf0f442b7` passed 527 tests, Ruff, JavaScript syntax, dependency audit (65 third-party distributions, no known vulnerabilities), wheel/sdist verification, clean-wheel smoke, and automated axe. Axe incomplete checks on Notes and Memory Review remain documented; manual WCAG review is deferred. The latest PR #464 check suite validates this architecture note.
