# Fail-closed API security boundary

## Current policy

The application is a loopback-only, single-owner-enabled prototype. It is not a multi-user service. A successful workspace membership lookup or role grant does **not** enable collaborative access to API resources.

The HTTP middleware in `src/humanity_os/app.py` applies these checks in order:

1. **Network boundary:** reject peers that are not loopback before handling routes. The CLI bind restriction is not the only control; the ASGI middleware repeats the check.
2. **Public-route allowlist:** only the root UI, health endpoint, login endpoint, and static assets bypass normal authentication. Keep this list narrow.
3. **Authentication:** accept a valid opaque session or configured bearer token using constant-time token comparison. The legacy bearer token maps only to the owner principal and owner workspace; it is not a human identity or a collaborative credential.
4. **Workspace resolution:** resolve the session principal against an active membership. If the principal has multiple active workspaces, require an explicit workspace selection. Missing/inactive membership and invalid selection are denied.
5. **CSRF:** mutations authenticated by a cookie session alone (without a valid bearer token on the same request) require a valid `X-CSRF-Token`; safe read methods do not. The current middleware skips CSRF validation whenever a valid bearer token is also present. If both credentials are supplied, the session principal is still selected, but the valid bearer token triggers the CSRF exemption.
6. **Non-owner API gate:** every `/v1/*` request with a non-owner workspace context is rejected with HTTP 403 before route execution. This remains mandatory while the complete resource/store/author scope matrix has not been independently enabled.
7. **Capability authorization:** owner/workspace requests are checked against the route-derived capability. Role defaults are least-privilege; exceptional reviewer capabilities require explicit owner/admin grants.

The order is security-significant. Do not move route execution, body parsing with side effects, or resource lookup ahead of the non-owner gate. Do not infer permission from a role name, a valid session, or a successful membership resolution alone.

## Fail-closed invariants

- In the default authenticated mode, unknown or missing principal, inactive membership, and ambiguous workspace selection are denied without falling back to the owner workspace. The test-only `allow_unauthenticated_local=True` app-factory mode is an explicit exception: it can allow requests without principal/workspace context and handlers may use owner defaults; it is for isolated automated tests only and must never be enabled in a deployed service (see `docs/LOCAL_DEVELOPMENT.md`).
- A legacy bearer token is owner-only; it must not be repurposed as a multi-user token.
- Non-owner `/v1/*` requests remain denied even when the principal has a valid workspace membership or explicit reviewer grant.
- A capability not present in a role's baseline set is denied unless a separately authorized, auditable grant exists.
- Cookie-only authenticated state changes without a valid CSRF token are denied. A simultaneously valid bearer token currently exempts the request from CSRF validation, including when a session cookie is also present; do not describe mixed-credential requests as cookie-only.
- Non-loopback requests are denied even if the caller knows a valid session or bearer token.
- Do not weaken the gate to make invitation, membership, or workspace UI appear functional. Enrollment and collaborative data access are separate security decisions.

## Existing regression coverage

`tests/test_workspace_authorization.py` covers:

- active membership and explicit workspace selection;
- reviewer grant creation, revocation, and owner/admin-only grant administration;
- role baseline capabilities;
- non-member rejection and workspace context propagation;
- non-owner `/v1/knowledge` reads and document writes returning 403 without creating data;
- reviewer approval denial both before and after a valid explicit grant;
- owner access remaining available;
- non-owner owner-password change denial;
- owner/admin-only authentication event access; and
- direct authentication-audit reads return no rows without an explicit workspace scope or when a legacy schema lacks the scope column;
- legacy bearer-token resolution to the owner principal/workspace only; and
- a route-registration matrix that exercises every registered `/v1/*` method and proves the non-owner gate returns 403 before a probe handler executes.

Run the focused security suite from the repository root:

```sh
python -m pytest -q tests/test_workspace_authorization.py
```

Then run the full suite and the repository CI workflow. A focused test pass is not a substitute for exact-HEAD CI.

## Change-control checklist

For any future change to authentication, workspace resolution, middleware, or route capabilities:

1. Add a negative test for the denied principal/role and assert that no write or side effect occurred.
2. Add a positive owner regression test so the safety gate does not accidentally disable the supported local workflow.
3. Cover both cookie-session and bearer-token paths where relevant.
4. Verify loopback rejection and CSRF behavior remain intact.
5. Review route matching for new `/v1/*` endpoints; they must pass through the same middleware.
6. Keep the non-owner gate in place until every resource, revision, event, export, and relationship store has complete workspace and personal-private author filtering and the project explicitly changes the deployment boundary.

## Explicit non-claims

This source review and the listed tests do not constitute a penetration test, formal independent security audit, or approval for remote deployment. Password recovery, MFA, general API rate limiting, and safe remote deployment remain separate unfinished controls. Keep the service loopback-only.


## Authentication audit scope limitation

`AuthStore.list_audit_events()` must fail closed: an omitted workspace scope or a schema without the `workspace_id` column returns no rows. A scoped query must always include an exact workspace predicate before pagination.

The append path is a separate outstanding acceptance item. `record_audit_event()` still accepts no explicit workspace or typed actor identity, so current producers can rely on the migration's local-owner default. This does not prove correct attribution for future multi-principal events. Do not treat the read-side fix as completion of audit-event store acceptance; actor/workspace-aware writes, producer propagation, legacy handling, and secret-exclusion regressions remain required.


## Authentication audit write attribution

Every new authentication audit event must include an explicit workspace ID and a typed actor:
- human and service events require an existing identity ID;
- system events must have no actor ID;
- the workspace must already exist;
- missing attribution is a programming error, not a reason to fall back to a global or implicit write.

The SQLite migration adds actor metadata to legacy audit rows as system with no actor ID, preserving historical events without inventing an author. New writes validate the workspace and actor identity before insertion; human actors require active workspace membership, and service actors must have `status = 'active'` in both application and database checks. Suspended or revoked service identities cannot author new events. Audit rows remain append-only. Login failures and rate-limit events are system-attributed; owner credential and session lifecycle events are human-attributed when an active workspace membership is unambiguous. Session creation without a unique active membership is recorded as a system event rather than falsely attributing it to an unverified actor. Portable workspace exports use schema version `1.6.0` and include `workspace_id`, `actor_kind`, and `actor_id` for audit events.

This migration does not enable non-owner API access. The route/store acceptance matrix and the /v1/* non-owner denial gate remain in force.


## Atomic session revocation and forward migration

Both single-session logout and "revoke other sessions" must validate the caller's active principal/workspace membership before mutation. The session deletion and corresponding `session_revoked` or `other_sessions_revoked` audit append share one SQLite transaction; if attribution validation or the audit insert fails, the deletion is rolled back. The HTTP logout route returns a denial rather than reporting success when the selected workspace is no longer valid.

Migration 007 reinstalls the resource-authorship actor guards with active-identity checks. This is intentionally a forward migration: changing migration 005 alone would not update triggers in databases that had already recorded version 005. Existing installations therefore receive the corrected insert/update triggers when migration 007 is applied.

These changes do not relax the non-owner `/v1/*` denial gate or the loopback-only network boundary.


## Resource authorship workspace binding

A human resource author must be an active principal with an active membership in the exact workspace recorded on the resource-authorship row. An active principal or membership in a different workspace is insufficient. Enforce this in both insert and update guards. Service authors remain global active identities until explicit service-to-workspace membership semantics are designed; their active status alone does not grant human membership or API access.

Migration 007 reinstalls these guards for existing databases, while migration 005 applies the same rule to fresh installations. Regression coverage must reject orphan and cross-workspace human authors while accepting an active member in the exact workspace.
