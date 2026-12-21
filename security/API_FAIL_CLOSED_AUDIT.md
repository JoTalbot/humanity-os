# /v1 API fail-closed authorization audit

Date: 2026-12-21  
Scope: route registration and the HTTP authorization middleware in `src/humanity_os/app.py`, plus the workspace authorizer and authorization regression tests.

## Result

The inspected `/v1/*` surface is protected by the ASGI middleware before route dispatch. With normal application settings, requests without a valid owner session or configured bearer token receive HTTP 401. A bearer token resolves only to the local owner principal and owner workspace. A browser session is re-resolved on each request; state-changing cookie-authenticated requests require a valid CSRF token.

The current non-owner gate is deliberately deny-by-default: every authenticated non-owner request under `/v1/*` is rejected with HTTP 403 until all resource adapters consistently enforce workspace and personal-private author scope. This is a safety boundary, not a claim that collaborative access is complete.

## Capability classification

| Request class | Middleware capability |
|---|---|
| GET, HEAD, OPTIONS | `resources:read` |
| PUT, PATCH | `resources:update` |
| DELETE | `resources:delete` |
| POST to answer validation/context/generation, model generation, document search/context, or evidence-independence analysis | `resources:read` |
| Memory proposal approval/rejection | `memory:approve` |
| Workspace/knowledge export | `workspace:manage` |
| Memory archive/restore | `resources:update` |
| Conflict decision | `conflicts:resolve` |
| Claim assessment creation | `claims:assess` |
| Evidence assessment creation | `evidence:review` |
| Agent invocation | `agents:invoke` |
| Other POST operations | `resources:create` |

The capability check is applied only after principal and workspace resolution. The workspace authorizer is deny-by-default for missing/inactive membership and missing capability grants. The owner compatibility path remains tied to the local owner identity; the bearer token does not create a general service identity.

## Explicitly public paths and network boundary

Only the UI root, health endpoint, login endpoint, and static assets bypass API authentication. The loopback peer check runs before these exceptions, so direct ASGI/Uvicorn startup does not bypass the network boundary. Do not deploy behind a proxy or expose the service to a LAN/public network under the current trust model.

## Residual risks / follow-up

- The middleware uses a method/path capability classifier rather than a declarative route-to-capability registry. New sensitive POST routes must be added to the dedicated capability cases or explicitly to the read-only POST allowlist; otherwise they inherit `resources:create`. Keep route additions paired with authorization tests.
- The non-owner deny gate must not be removed until every route, store, search, export, citation, and background operation consumes verified workspace and author context.
- `allow_unauthenticated_local=True` is an app-factory test escape hatch only. It must not be enabled in deployed services.
- Loopback-only access, authentication-by-default, CSRF checks, and the non-owner deny gate are release-blocking security invariants.

## Verification checklist

- [x] Inspected all registered `/v1/*` route decorators and middleware capability branches.
- [x] Confirmed unauthenticated-by-default and loopback-only behavior in the application implementation and threat-model documentation.
- [x] Confirmed explicit non-owner deny gate and owner-only bearer-token mapping.
- [ ] Re-run the repository's full test and CI suite on the resulting pull request head.
