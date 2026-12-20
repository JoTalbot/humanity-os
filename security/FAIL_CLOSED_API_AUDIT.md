# Fail-closed audit: authenticated `/v1/*` boundary

**Audit date:** 2026-12-20  
**Scope:** ASGI authentication middleware, workspace resolution, capability dispatch, and the existing authorization regression tests on the audited `main` snapshot.  
**Disposition:** No bypass was established in the inspected implementation. Keep the transitional non-owner denial in place; this audit is not approval to enable collaborative access.

## Security invariants

1. **Network boundary precedes route exemptions.** The middleware checks the actual ASGI peer address and rejects non-loopback clients with `403` before allowing `/`, `/health`, `/auth/login`, or static assets. The CLI bind check is a second layer, not a replacement.
2. **Authentication is required by default.** With the normal app-factory settings, protected routes require a valid owner session or configured bearer token. A missing/invalid credential returns `401`; a configured token must be at least 32 characters and is compared with `hmac.compare_digest`.
3. **Bearer compatibility is owner-only.** A valid legacy bearer token resolves to `OWNER_PRINCIPAL_ID` and `OWNER_WORKSPACE_ID`; it is not a general service identity.
4. **Session writes require CSRF.** Cookie-authenticated non-safe methods require a valid `X-CSRF-Token`; missing or invalid values return `403`.
5. **Workspace selection and membership fail closed.** Workspace resolution errors return `400` for required selection and `403` for denied access.
6. **Non-owner API access remains denied.** Every authenticated non-owner principal with a resolved workspace is denied on `/v1/*` before capability dispatch. This applies regardless of membership role or Reviewer grant and protects legacy owner-wide store paths.
7. **Capabilities are differentiated.** Read methods map to `resources:read`; PUT/PATCH to `resources:update`; DELETE to `resources:delete`; sensitive approval, conflict, claim assessment, evidence review, agent invocation, and export operations map to dedicated capabilities. The explicitly enumerated read-only POST endpoints map to `resources:read`; other POST endpoints map to `resources:create`.
8. **Authentication audit events are restricted.** `/auth/events` requires `workspace:manage`.

## Public/unauthenticated exceptions

- `GET /`, `GET /health`, `POST /auth/login`, and `/static/*` are exempt from application authentication, but not from the loopback peer check.
- `allow_unauthenticated_local=True` is an explicit app-factory escape hatch used by isolated tests. It must not be enabled in a deployed service. The default is `False`.
- Health availability does not imply that data/API routes are public.

## Existing regression evidence

The current authorization test module includes coverage for:
- non-member denial and required workspace selection;
- non-owner denial on protected API routes and owner access;
- denial of reviewer approval and other privileged actions;
- no mutation when a denied write is attempted;
- owner/admin-only audit-event access;
- legacy bearer token resolving only to the local owner context;
- owner password changes being denied to non-owners.

Store-level tests additionally exercise workspace scoping, personal-private author visibility, document/source lookup, memory records/events, and revision-history visibility. These are defense-in-depth checks; they do not justify removing the HTTP non-owner gate.

## Release gates / follow-up

- Keep non-owner `/v1/*` denial enabled until every route and store path has workspace **and** author scoping, and the full role-by-role negative HTTP matrix passes.
- Do not treat a membership role, Reviewer grant, visibility label, or possession of the legacy bearer token as permission to cross workspace/private-author boundaries.
- Before changing the gate, require an explicit owner decision and a separate review of invitation/account lifecycle, session recovery, and route-by-route authorization.
- Keep `allow_unauthenticated_local=True` confined to isolated tests; deployment configuration must retain the default.
- Re-run the full CI suite against the exact proposed integration head. This documentation audit did not execute tests or claim a fresh CI result.

## Source files inspected

- `src/humanity_os/app.py` — loopback, authentication, CSRF, workspace resolution, non-owner gate, and capability middleware.
- `docs/LOCAL_DEVELOPMENT.md` — deployment/authentication caveats and explicit test-only unauthenticated mode.
- `docs/WORKSPACE_MIGRATION_INVENTORY.md` — transitional boundary and store migration conditions.
- `security/THREAT_MODEL.md` — network and anonymous API threat assumptions.
- `tests/test_workspace_authorization.py` — HTTP authorization and store-scope regression coverage.

**Limitations:** This is a source/documentation audit of the current default-branch snapshot, not a penetration test, dynamic route enumeration, or independent verification of the deployment environment.
