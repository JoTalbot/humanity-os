# Versioned API security boundary

## Current policy

The application is a loopback-only, single-owner-enabled prototype. The workspace schema and role/capability model are foundations, not an invitation system. **Every authenticated non-owner principal is denied every `/v1/*` request with HTTP 403**, even if the principal has an active membership or an explicit Reviewer grant. This transitional gate must remain until collaborative account workflows and exhaustive role-by-role, cross-workspace negative tests are complete.

The middleware applies the checks in this order:

1. **Network boundary:** reject any peer that is not loopback. This is enforced inside ASGI as well as by the CLI.
2. **Public route allowlist:** only the root page, health check, login route, and static assets bypass protected-route authentication.
3. **Authentication:** resolve an opaque session to its active principal, or compare the configured bearer token in constant time. Missing/invalid credentials fail closed with 401.
4. **Workspace resolution:** require an active principal and active membership. A missing membership returns 403; ambiguous multi-workspace selection returns 400 until `X-Humanity-Workspace` selects an active membership.
5. **Session CSRF:** cookie-authenticated state-changing requests require a valid `X-CSRF-Token`. Bearer-token compatibility requests do not use cookie CSRF.
6. **Non-owner data gate:** deny non-owner principals on `/v1/*` before capability evaluation or route dispatch. Reviewer grants do not override this gate.
7. **Capability check:** for the owner-facing boundary, apply the route/method capability mapping below. Unknown capability names are denied by `WorkspaceAuthorizer`.

The optional `allow_unauthenticated_local=True` app-factory setting exists only for isolated automated tests. It must never be enabled in a deployed service: routes use the local owner compatibility context when a test app intentionally has no authenticated principal.

## Capability mapping

| Request class | Required capability |
|---|---|
| `GET`, `HEAD`, `OPTIONS` on `/v1/*` | `resources:read` |
| `POST` to answer validation/context, model generation, document search/context/answer, or evidence-independence analysis | `resources:read` |
| `POST` to `/v1/agents/{id}/invoke` | `agents:invoke` |
| `POST` to `/v1/claims/{id}/assessments` | `claims:assess` |
| `POST` to `/v1/evidence-assessments` | `evidence:review` |
| `POST` to a path ending `/approve` or `/reject` | `memory:approve` |
| `POST` to a conflict `/decision` path | `conflicts:resolve` |
| `POST` to workspace/knowledge export | `workspace:manage` |
| `POST` to a path ending `/archive` or `/restore` | `resources:update` |
| Other `POST` requests | `resources:create` |
| `PUT` or `PATCH` | `resources:update` |
| `DELETE` | `resources:delete` |

Only `GET`, `HEAD`, `OPTIONS`, `POST`, `PUT`, `PATCH`, and `DELETE` are accepted as versioned-API method classes. Other methods are rejected with 405 before route dispatch. A route that does not exist still returns the framework's 404; the method allowlist does not create a route or authorize an action by itself.

The legacy bearer token maps only to `principal:local-owner` and `workspace:local-owner`. It is a single-owner compatibility mechanism, not a general service identity or multi-user credential.

## Regression evidence

`tests/test_workspace_authorization.py` covers:

- missing/inactive principals and missing memberships;
- explicit workspace selection when a principal has multiple memberships;
- baseline role capabilities and explicit Reviewer grants/revocation;
- non-owner denial for viewer reads, editor writes, and reviewer approval attempts;
- no document side effect after a denied write;
- the fact that a valid Reviewer grant cannot bypass the non-owner `/v1/*` gate;
- owner access and bearer-token resolution to the owner principal/workspace;
- rejection of unsupported versioned-API methods before route dispatch.

The central middleware gate is deliberately broader than individual endpoint tests: adding a new `/v1/*` route does not make it available to non-owner principals. Any future relaxation requires a separately reviewed change, complete workspace/author filtering on every read/write/search/export path, and negative tests proving no cross-workspace or personal-private data access.

## Operational limits

Do not expose the application to a LAN, public reverse proxy, or multi-host deployment. Password recovery, MFA, general API rate limiting, invitations, and collaborative account workflows are not implemented. Do not enable remote access or remove the non-owner gate as a documentation-only change.
