# Fail-closed HTTP and workspace access policy

## Security boundary

The FastAPI middleware in `src/humanity_os/app.py` is the first HTTP security boundary. It checks the actual ASGI peer address before routing or serving public resources. Non-loopback peers receive HTTP 403, including requests to `/health`. Forwarding headers are not used to establish trust. The supported deployment remains loopback-only; this check is not a firewall or a safe reverse-proxy configuration.

The following routes are intentionally reachable without an authenticated principal, but still only from a loopback peer:

| Route | Reason |
|---|---|
| `GET /` | Render the local login/workspace shell |
| `GET /health` | Local liveness response; contains no workspace data |
| `POST /auth/login` | Establish an owner session |
| `/static/*` | Serve first-party UI assets |

All other routes require an authenticated owner session or a valid configured bearer token when authentication is enabled. Production defaults to authentication required. The `allow_unauthenticated_local=True` application option is a test/development escape hatch and must not be enabled for an exposed service.

## Session and mutation rules

- Owner sessions are resolved server-side; invalid, expired, or revoked sessions do not establish a principal.
- Cookie-authenticated state-changing requests require a valid `X-CSRF-Token`. Safe read methods do not require the CSRF header.
- Bearer authentication is an explicit compatibility mechanism. A valid bearer token resolves only to the local owner principal and owner workspace; it does not select an arbitrary principal or workspace.
- Workspace context must resolve from an active membership. Missing/inactive membership and unauthorized workspace selection are denied; ambiguous owner workspace selection requires an explicit workspace header.
- Authorization is enforced in middleware/service code, not by hiding UI controls.

## Transitional non-owner deny rule

Every `/v1/*` data request from a principal other than `principal:local-owner` is denied with HTTP 403, even if that principal has an active membership, an editor/reviewer role, or an explicit Reviewer capability grant. This is intentional until every storage adapter enforces workspace and personal-private authorship scope end to end. A visibility label or membership role is not a substitute for row-level authorization.

This gate applies to reads and writes. Tests verify that a non-owner viewer cannot read knowledge, an editor cannot create a document, a reviewer cannot approve memory, and even an explicit reviewer grant cannot bypass the gate. The document store is asserted unchanged after the denied write. Owner access remains available. Related tests also cover non-membership denial, explicit workspace selection, owner-only password management, owner/admin-only auth-event access, and bearer-token owner context.

## Fail-closed response matrix

| Condition | Expected result |
|---|---|
| Non-loopback peer, any path | 403 before route handling |
| Missing/invalid authentication on protected route | 401 |
| Invalid or missing CSRF token on cookie-authenticated mutation | 403 |
| Missing/inactive workspace membership | 403 |
| Multiple eligible workspaces without explicit selection | 400 |
| Unauthorized workspace selection | 403 |
| Non-owner principal on any `/v1/*` route | 403, no data mutation |
| Unknown agent/tool or ungranted capability | Deny; no fallback capability |
| Parser sandbox unavailable for binary document parsing | 503; no in-process parser fallback |

## Change-control requirements

Do not weaken the non-owner `/v1/*` gate because a UI route, role, capability, or visibility field appears to permit access. Removal requires every data store and route to enforce workspace and personal-private author scope, plus negative cross-workspace tests for reads, writes, exports, source chunks, revisions, memory, agent runs/events, and audit data. Until then, keep the gate intact.

Any new HTTP route must be reviewed for authentication, CSRF, workspace context, and authorization. A route outside `/v1/*` does not automatically inherit the transitional non-owner deny rule; it needs an explicit authorization decision and tests. Keep public routes limited to the four documented purposes above. Do not expose the service to a LAN or public network.
