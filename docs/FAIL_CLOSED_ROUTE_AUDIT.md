# Fail-closed API route audit

**Reviewed against:** `main` at `577d0e358bd53a44614527b04e8f2491524a418f`  
**Scope:** ASGI request boundary, workspace authorization, capability checks, and the HTTP regression evidence.  
**Disposition:** No bypass was established by this source review. This is a code/documentation audit, not a penetration test or a certification.

## Request decision order

The middleware in `src/humanity_os/app.py` applies the following checks in order:

1. **Peer boundary:** parse the ASGI peer address and reject anything that is not loopback (HTTP 403). This check precedes the public-route exceptions, so even health and login are loopback-only.
2. **Narrow public surface:** only `/`, `/health`, `/auth/login`, and `/static/*` bypass application authentication. No `/v1/*` route is in this allowlist.
3. **Authentication:** accept a valid owner session or a configured bearer token. Session resolution is server-side; the bearer token is compared with `hmac.compare_digest`. If authentication is required and neither credential is valid, return 401.
4. **CSRF:** cookie-authenticated state-changing requests require a valid `X-CSRF-Token`. This check is not applied to bearer-token requests.
5. **Workspace context:** resolve the principal's active membership and selected workspace. Missing/inactive membership is denied; ambiguous workspace selection returns 400 rather than guessing.
6. **Transitional non-owner gate:** every authenticated non-owner principal is denied at the `/v1/*` boundary with 403. Role membership or a Reviewer grant does not override this gate.
7. **Capability authorization:** owner requests and any non-`/v1/*` protected routes continue through the route/capability policy. Sensitive actions use dedicated capabilities rather than a generic write permission.

## Route-family policy

| Route family | Boundary / required behavior |
|---|---|
| `/`, `/static/*` | Login UI assets only; loopback peer check still applies. Static content must not contain secrets. |
| `/health` | Loopback-only health response; not a remote readiness endpoint. |
| `/auth/login` | Loopback-only credential entry; login throttling and session creation remain in the auth store. |
| `/auth/*` protected management | Valid owner session or bearer authentication as implemented; cookie mutations require CSRF. Session inventory/revocation and password changes must never return token material. |
| `/v1/*` | Authentication + workspace resolution + CSRF for cookie mutations + unconditional non-owner denial. Owner requests then face route capability checks. |
| Export / audit endpoints | Treat exports and authentication-event history as sensitive; the capability map assigns `workspace:manage` to workspace/knowledge exports and auth-event access. |

The non-owner denial is an intentional release boundary. It must not be removed merely because workspace tables, roles, memberships, or scoped-store foundations exist. The repository status and collaborative-workspace documentation both state that collaborative access is not enabled.

## Evidence reviewed

- `src/humanity_os/app.py`: peer loopback check, exact public-route allowlist, session/bearer resolution, CSRF check, workspace resolution, and non-owner `/v1/*` gate.
- `tests/test_workspace_authorization.py`: active membership and explicit workspace selection; baseline role capabilities; Reviewer grant/revocation; HTTP middleware context; non-owner API denial and denied-write side effects.
- `docs/WORKSPACE_MIGRATION_INVENTORY.md`, `docs/COLLABORATIVE_WORKSPACES.md`, and `docs/REPOSITORY_STATUS.md`: documented transitional boundary and reasons it remains active.

## Fail-closed invariants for future changes

- Keep the loopback peer check before every route exemption. Do not trust forwarded headers as a substitute for the ASGI peer address.
- Keep the public-route allowlist exact. New unauthenticated endpoints require explicit security review.
- Keep the non-owner `/v1/*` gate until every store and derived workflow enforces workspace and author visibility, invitations/account workflows are enabled, and role-by-role negative HTTP tests cover every route family.
- A missing principal, membership, workspace selection, capability, CSRF token, or required configuration must deny the request; do not fall back to owner context.
- Denied writes must have no database side effects. Add tests for both status code and unchanged persisted state.
- Keep sensitive operations on dedicated capabilities: memory approval, conflict resolution, claim assessment, evidence review, agent invocation, and workspace management.
- Keep `allow_unauthenticated_local=True` confined to isolated test fixtures. The default is false; never enable it in a deployed service.
- Do not expose this prototype through a LAN, public reverse proxy, or multi-host deployment. The application is explicitly loopback-only.

## Remaining validation

This review did not exercise a live server from a non-loopback host, perform adversarial header/proxy testing, or exhaustively enumerate every registered route at runtime. Before changing the boundary, add a generated route inventory test that asserts every `/v1/*` route is covered by the middleware and its intended capability, plus negative tests for unknown/new routes. Retain exact-head CI evidence for the resulting change.
