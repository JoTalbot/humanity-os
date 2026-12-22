# Fail-closed audit: authenticated `/v1/*` API boundary

Audit date: 2026-12-22  
Scope: ASGI authentication middleware, workspace resolution, capability enforcement, and registered HTTP route coverage.

## Decision

**Keep the non-owner `/v1/*` deny gate enabled.** The current API is still a single-owner local application. Workspace membership and role records are not, by themselves, authorization to access the legacy data adapters. Do not enable additional human principals or remove the gate as part of routine route work.

## Request decision order

The current middleware in `src/humanity_os/app.py` applies these checks in order:

1. Verify the actual ASGI peer address is loopback. Forwarded client-IP headers are not used to relax this check.
2. Allow only the explicitly public paths (`/`, `/health`, `/auth/login`) and static assets to continue without authentication.
3. Validate a bearer credential using constant-time comparison, and/or resolve the opaque session to its active principal.
4. Resolve current workspace membership on each authenticated request. Missing/inactive membership is denied; multiple memberships require an explicit `X-Humanity-Workspace` selection.
5. Require authentication by default. The `allow_unauthenticated_local` app-factory switch is an explicit isolated-test mode and must not be enabled by production entry points.
6. Require a valid CSRF token for cookie-session mutations (unless the request also presents the valid bearer credential).
7. Deny every non-owner principal on `/v1/*`, before capability mapping or route execution. This gate intentionally takes precedence over Reviewer grants.
8. For requests that pass the transitional gate, map the route/method to a capability and call `WorkspaceAuthorizer.require_capability`. Unknown capability names are denied by the authorizer.

## Capability mapping

| Request class | Required capability |
|---|---|
| GET/HEAD/OPTIONS | `resources:read` |
| PUT/PATCH | `resources:update` |
| DELETE | `resources:delete` |
| Ordinary POST creation | `resources:create` |
| Memory proposal approve/reject | `memory:approve` |
| Memory archive/restore | `resources:update` |
| Conflict decision | `conflicts:resolve` |
| Claim assessment creation | `claims:assess` |
| Evidence assessment creation | `evidence:review` |
| Agent invocation | `agents:invoke` |
| Workspace/knowledge export | `workspace:manage` |
| Authentication audit events | `workspace:manage` |

The middleware's route classification is a second layer, not a replacement for handler-level resource scoping. Keep sensitive actions explicitly classified before the generic method mapping.

## Automated coverage

The authorization tests cover active membership resolution, explicit workspace selection, baseline role capabilities, explicit/revocable Reviewer grants, denied writes without side effects, owner access, bearer-token owner context, and the invariant that a Reviewer grant cannot bypass the non-owner API gate.

The route-matrix regression test enumerates every registered `/v1/*` route and its declared HTTP methods and asserts that a valid non-owner session receives HTTP 403 before the handler executes. This is intended to catch future routes that accidentally omit the global gate.

## Residual risks and release conditions

- Owner-facing routes remain dependent on the correctness of their explicit workspace/principal arguments and the store-level scoping tests. The non-owner gate is a compensating boundary, not proof that every adapter is independently tenant-safe.
- The shared legacy bearer token resolves only to `principal:local-owner`; it is not a multi-user identity mechanism.
- The isolated unauthenticated app-factory option is intentionally available to tests. Production launchers must continue to use the default authenticated mode.
- Do not remove the non-owner gate until account/invitation workflows, complete resource/store scoping, and exhaustive role-by-role negative tests have landed and passed.
- Keep loopback-only binding and the ASGI peer check. Do not expose the prototype to a LAN or public reverse proxy.
- Any new sensitive route must receive a dedicated capability mapping and a negative authorization test. A UI-hidden action is not an access-control boundary.

## Files reviewed

- `src/humanity_os/app.py`
- `src/humanity_os/auth.py`
- `src/humanity_os/workspaces.py`
- `tests/test_workspace_authorization.py`
- `docs/COLLABORATIVE_WORKSPACES.md`
- `docs/WORKSPACE_MIGRATION_INVENTORY.md`
- `security/THREAT_MODEL.md`
