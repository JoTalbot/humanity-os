# Fail-closed API policy audit

**Scope:** static review of the current `main` snapshot represented by this branch, focused on the ASGI authentication/workspace middleware, `/v1/*` authorization, and the existing HTTP authorization tests.

**Disposition:** the current non-owner API boundary is fail-closed for authenticated principals with a resolved workspace context. No authorization bypass was identified in the reviewed middleware path. This is a bounded code review, not a penetration test, a complete endpoint-by-endpoint runtime verification, or a certification.

## Security invariants observed

1. **Network boundary precedes route handling.** The ASGI middleware rejects peers that are not loopback addresses (with `localhost` accepted as a hostname) before public-route exemptions or authentication. This protects direct ASGI/Uvicorn startup as well as the CLI launch path.
2. **Protected routes require authentication by default.** Only `/`, `/health`, `/auth/login`, and `/static/*` bypass the middleware's authentication requirement. The bypass does not bypass the loopback check.
3. **Session mutations require CSRF validation.** Cookie-session requests using methods other than GET/HEAD/OPTIONS require a valid `X-CSRF-Token`. A valid bearer credential is a separate authentication mechanism and does not use the cookie-CSRF branch.
4. **Workspace resolution is membership-gated.** Authenticated principals are resolved through `WorkspaceAuthorizer`; inactive/missing memberships are denied, and multiple active workspaces require an explicit `X-Humanity-Workspace` selection.
5. **Legacy bearer credentials are owner-only.** A valid configured bearer token maps to the fixed local owner principal and local owner workspace; it is not interpreted as a general service identity.
6. **Non-owner `/v1/*` requests are denied before capability evaluation and route execution.** The gate applies regardless of workspace role or Reviewer capability grants. The response is HTTP 403 and occurs before the request reaches the endpoint, preventing denied writes from producing endpoint side effects.
7. **Capability checks remain layered behind the non-owner gate.** Owner-facing requests are mapped to read/create/update/delete or dedicated sensitive capabilities such as `memory:approve`, `conflicts:resolve`, `claims:assess`, `evidence:review`, `agents:invoke`, and `workspace:manage`.

## Route-family policy snapshot

| Request family | Current middleware policy |
|---|---|
| `/v1/*` with non-owner principal and resolved workspace | Always 403; role/grant does not override transitional gate |
| `/v1/*` with local owner principal | Capability mapped from path and method, then checked by WorkspaceAuthorizer |
| `/auth/events` | `workspace:manage` |
| `/auth/password` and other protected non-`/v1` routes | Authentication/session CSRF plus route-level authorization where implemented |
| `/auth/login`, `/`, `/health`, `/static/*` | Authentication exemption; still subject to loopback-only network boundary |
| Unknown `/v1/*` path | Non-owners denied by blanket gate; owner receives default `resources:create` classification before FastAPI returns its route result |

## Important boundaries and residual risks

- **Do not relax the non-owner gate.** The middleware comment and migration inventory both describe it as a transitional safety boundary. Workspace-aware stores and author attribution are foundations, not proof that every resource family has a complete role/visibility policy. Keep the gate until account/invitation workflows and exhaustive route-family authorization tests are complete.
- **The capability map is path-string based.** Suffix and prefix classification (for example `/approve`, `/reject`, `/archive`, `/restore`, and nested route prefixes) is easy to drift as endpoints are added. The present blanket denial protects non-owners from that drift, but the map should be replaced by an explicit route/method policy registry or endpoint metadata before collaborative access is enabled.
- **Unknown owner paths default to create capability.** FastAPI may subsequently return 404/405, but this is not a least-privilege default. Future work should make unclassified `/v1/*` routes fail closed with 403/deny rather than assigning a write capability implicitly.
- **Test-only unauthenticated mode is a security-sensitive switch.** `allow_unauthenticated_local=True` can disable the normal authentication requirement when no token/owner password is configured. It exists for isolated tests only; do not enable it in a running service, wrapper, or deployment.
- **Bearer-token CSRF semantics differ intentionally from cookie sessions.** Treat the bearer token as a high-value secret: keep it out of browser-accessible storage, logs, URLs, and source control. The current compatibility token always acts as the local owner.
- **Loopback is not a remote-deployment boundary.** Do not place this prototype behind a reverse proxy or expose it to a LAN; proxy/client-address trust is not configured as a supported deployment mode.
- **This review does not prove every store query is isolated.** The non-owner gate is precisely what prevents unfinished collaborative data-access semantics from becoming reachable over HTTP.

## Existing automated evidence inspected

`tests/test_workspace_authorization.py` currently covers:
- active membership resolution and explicit workspace selection;
- baseline role capabilities and explicit Reviewer grant/revocation;
- non-member HTTP denial;
- blanket non-owner API denial for viewer/editor/reviewer principals;
- denied document write has no endpoint side effect;
- a valid Reviewer grant cannot bypass the transitional API gate;
- owner API access;
- non-owner password-change denial;
- owner/admin-only authentication event access;
- bearer-token resolution to the local owner principal/workspace;
- representative workspace scoping for knowledge, documents, and memory stores.

The existing suite is useful evidence for the boundary but is not exhaustive route inventory coverage.

## Required follow-up before enabling collaborators

1. Enumerate every registered `/v1/*` route and bind each HTTP method to an explicit capability and resource scope.
2. Make an unclassified `/v1/*` route deny by default; add tests for unknown paths, unsupported methods, and newly registered endpoints.
3. Add parameterized HTTP tests for every sensitive route family (approvals, conflict decisions, claim assessments, evidence reviews, agent invocation, exports, archive/restore, and document/context/answer routes) proving that viewer/editor/reviewer principals are denied before side effects, including when a Reviewer grant exists.
4. Keep cross-workspace and personal-private author negative tests at both store and HTTP layers; verify no data is returned through list, search, history, citations, context, export, or dependent-resource joins.
5. Remove or structurally isolate `allow_unauthenticated_local` from production construction paths; assert production startup cannot activate it.
6. Re-run exact-head CI after any policy or route change. Do not infer a passing CI result from a pending workflow.

## Files reviewed

- `src/humanity_os/app.py` — network/authentication middleware, workspace resolution, non-owner gate, capability mapping.
- `tests/test_workspace_authorization.py` — role, workspace, HTTP boundary, CSRF-adjacent and bearer-context coverage.
- `docs/WORKSPACE_MIGRATION_INVENTORY.md` — explicit transitional non-owner gate and store-scope caveats.
- `docs/LOCAL_DEVELOPMENT.md` — loopback, bearer compatibility, test-mode and deployment warnings.

**Conclusion:** retain the current owner-only `/v1/*` boundary. The principal security recommendation is not to enable collaborative API access until the route policy is explicit, unknown routes deny by default, and comprehensive HTTP-level negative tests cover all route families.
