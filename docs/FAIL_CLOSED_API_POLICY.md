# Fail-closed API authorization policy

## Scope and security invariant

All protected API routes under `/v1/*` require an authenticated principal and a resolvable active workspace context. The current product is single-owner/local-only: a resolved principal other than `principal:local-owner` is denied on every `/v1/*` request with HTTP 403. Memberships, roles, and capability grants are not a promise that collaborative API access is enabled.

The denial is deliberate. Do not remove or narrow this gate until every resource, search, export, citation, background, and agent-runtime path enforces workspace scope and personal-private author visibility, with adversarial regression coverage.

## Request decision order

1. **Network boundary:** the ASGI middleware checks the actual peer address on every route, including `/health`; non-loopback peers receive 403. The CLI bind check is an additional boundary, not a replacement.
2. **Public bootstrap paths:** `/`, `/health`, `/auth/login`, and `/static/*` bypass authentication only after the loopback check.
3. **Authentication:** protected routes accept a valid owner session or configured bearer token. Invalid/missing credentials receive 401 when authentication is required. Bearer comparison is constant-time.
4. **Workspace resolution:** an authenticated principal must resolve to an active membership and, where multiple workspaces exist, an explicit workspace selection. Missing/inactive membership receives 403; ambiguous selection receives 400; unauthorized selection receives 403.
5. **Collaborative API gate:** any non-owner principal with a workspace context is denied on `/v1/*` with 403, before route dispatch.
6. **CSRF:** cookie-session mutations require a valid `X-CSRF-Token`; safe methods do not. The bearer-token compatibility path is not a browser cookie session.
7. **Capability authorization:** owner/workspace requests are checked against the route's required capability. Unknown mutation patterns default to `resources:create`; unknown roles/capabilities are denied by the authorizer.

## Capability mapping

| Request class | Required capability |
|---|---|
| GET/HEAD/OPTIONS under `/v1/*` | `resources:read` |
| PUT/PATCH | `resources:update` |
| DELETE | `resources:delete` |
| ordinary POST | `resources:create` |
| `/approve`, `/reject` | `memory:approve` |
| workspace/knowledge export | `workspace:manage` |
| conflict `/decision` | `conflicts:resolve` |
| claim assessments POST | `claims:assess` |
| evidence assessments POST | `evidence:review` |
| agent `/invoke` | `agents:invoke` |
| explicitly read-only POST endpoints (answer validation/context, document search/context/answer, evidence-independence analysis, model generation) | `resources:read` |

The route mapping is implemented in `src/humanity_os/app.py`; role baselines and explicit reviewer grants are implemented in `src/humanity_os/workspaces.py`.

## Exceptions and non-goals

- `allow_unauthenticated_local=True` is an app-factory escape hatch for isolated tests only. It is not a supported deployment mode and must not be used to expose a service.
- The root, health, login, and static paths are intentionally public to loopback clients; this does not make the API public.
- This policy does not enable multi-user access, invitations, remote deployment, or network-filesystem operation.
- Do not treat a successful owner request as evidence that a non-owner can safely access a resource.

## Required regression evidence before changing the gate

Keep tests for missing credentials, invalid sessions, non-membership, inactive membership, ambiguous workspace selection, non-owner denial across `/v1/*`, CSRF failures, role/capability denial, explicit reviewer grants and revocation, loopback rejection, and owner success. Any proposed exception must have a narrowly scoped route/method test proving that it cannot expose owner-private data.
