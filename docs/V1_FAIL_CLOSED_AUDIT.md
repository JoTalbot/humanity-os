# Fail-closed audit: `/v1/*` request boundary

Review date: 2026-12-20  
Scope: `src/humanity_os/app.py` HTTP middleware and registered `/v1/*` routes, with focused review of `tests/test_workspace_authorization.py`.  
Result: **Pass with conditions** for the current single-owner deployment boundary; **not approved for enabling collaborative API access**.

This is a source-and-test review, not a penetration test or proof of production network isolation.

## Current controls observed

1. The ASGI middleware derives the peer from `request.client.host`; it does not trust `Forwarded` or `X-Forwarded-For` to establish loopback. Non-loopback peers receive 403 before route dispatch.
2. Protected routes require a valid bearer token or resolved session by default. Bearer comparison uses `hmac.compare_digest`. Missing authentication receives 401 and `WWW-Authenticate: Bearer`.
3. Session-authenticated non-safe methods require a valid `X-CSRF-Token`. This covers POST, PUT, PATCH, DELETE and other methods outside GET/HEAD/OPTIONS.
4. Workspace resolution happens before route dispatch. Missing membership and invalid workspace selection are denied; unresolved workspace context is not silently synthesized for an authenticated principal.
5. The decisive `/v1/*` guard returns 403 for every resolved non-owner principal while legacy storage/query paths remain unsuitable for collaborative access. It executes before capability classification and route dispatch.
6. The capability layer distinguishes approval, export, archive/restore, conflict decisions, claim/evidence assessments, agent invocation, reads, updates and deletes. Owner access remains governed by the owner role.
7. The app-factory escape hatch `allow_unauthenticated_local=True` is documented as test-only; the production default is authenticated. Do not enable it in a deployed service.

## Route inventory and classification

The current route inventory was extracted from decorators in `app.py`. It includes:

- Answers/model: `POST /v1/answers/validate`, `/answers/context`, `/answers`, `/models/generate`, `/documents/answer`, `/evidence-independence/analyze` (classified as read/use capability).
- Decisions/conflicts: create and list/get decisions; create/list conflicts; conflict decision (special `conflicts:resolve` capability).
- Claims/reasoning/evidence: claim create/list/get; claim assessments (special `claims:assess`); claim relations; reasoning runs/compare/get; evidence independence analysis; evidence assessments (special `evidence:review`).
- Memory: proposal create/list/get; approve/reject (special `memory:approve`); memories list/get; archive/restore (special `resources:update`); memory events.
- Documents: create, file ingest, list/get/source, delete, search and context.
- Agents: list agents/tools, invoke (special `agents:invoke`), list runs/events.
- Knowledge/workspace: create/list/get/update/revisions/delete knowledge; workspace and knowledge exports (special `workspace:manage`).

The generic method mapping treats GET/HEAD/OPTIONS as read, PUT/PATCH as update, DELETE as delete, selected POST analysis/context endpoints as read, and remaining POST requests as create.

## Findings

### F1 — Generic capability fallback is not fail-closed for future routes

**Severity: Medium design risk; no current non-owner bypass demonstrated.**

For a `/v1/*` request that reaches capability classification, any POST path not in the explicit read/special-case branches falls through to `resources:create`. Other unrecognized methods also fall through to `resources:create`. This means a newly added route, typo, or unsupported method can inherit a create capability without an explicit route-level policy decision.

The current blanket non-owner 403 prevents this from granting collaborative access today, and the owner role already has broad authority. Therefore this is a future-regression risk rather than a demonstrated privilege escalation in the current deployment boundary.

**Required before collaborative access is enabled:** replace the generic fallback with an explicit method+path policy registry (or route metadata) and deny unknown combinations with 403/405. Add a test that enumerates every registered `/v1/*` method/path and fails if any route lacks an explicit policy. Keep the non-owner blanket gate until the owner approves removal after all stores enforce workspace and personal-private author scope.

### F2 — Existing HTTP regression coverage proves representative denial, not exhaustive route coverage

**Severity: Low test-coverage gap.**

`test_api_boundary_fails_closed_for_non_owner_until_store_scoping_is_complete` verifies a viewer GET and an editor POST are denied. This is useful evidence for the global guard, but it does not iterate over all registered `/v1/*` routes, methods, or principals. A later middleware reorder or route-specific exception could escape these representative assertions.

**Recommended follow-up:** parameterize the non-owner denial test over the registered route inventory and at least viewer/editor/reviewer principals. Include a state-changing request with valid CSRF to prove the 403 comes from the workspace gate rather than the CSRF check.

## Noted boundaries (not findings)

- `allow_unauthenticated_local=True` bypasses the normal authentication requirement when no token/owner is configured. It is intentionally used by isolated tests and is documented as test-only. Keep it out of production construction paths.
- A configured bearer token maps to the owner principal for legacy single-owner compatibility; it is not a multi-user identity credential. Keep it restricted to the local owner boundary.
- `GET /auth/sessions` and `DELETE /auth/sessions/others` are session-scoped self-service operations; password change explicitly checks the owner principal and browser session.
- The fail-closed non-owner gate is intentionally stricter than the per-route capability map. Do not remove it merely because individual stores have some workspace filters; the documented migration inventory requires end-to-end coverage.

## Evidence and disposition

- Source reviewed: `src/humanity_os/app.py` (middleware and all registered `/v1/*` decorators).
- Tests reviewed: `tests/test_workspace_authorization.py`, including workspace resolution, role capabilities, reviewer grants, and representative non-owner API denial.
- Policy context reviewed: `docs/WORKSPACE_MIGRATION_INVENTORY.md` and `docs/LOCAL_DEVELOPMENT.md`.
- No application authorization code was changed in this audit batch.
- T4 is complete as an audit record, with F1 and F2 tracked as follow-up hardening work. Collaborative API access remains disabled by the global non-owner 403.
