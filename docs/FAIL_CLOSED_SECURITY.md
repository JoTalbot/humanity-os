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


## Store-level acceptance gap: document resources

The current `DocumentStore` adapter is not yet independently accepted for collaborative/private-author isolation. This is a separate gate from the HTTP non-owner denial and from workspace-only filtering.

Source inspection of `src/humanity_os/documents.py` identifies these remaining requirements:

- The public store methods do not accept a requesting `principal_id`; `workspace_id` alone cannot distinguish two authors' `personal_private` resources inside the same workspace.
- `get`, `get_source_file`, `get_source_chunk`, `verify_source`, `list`, `search`, `prepare_context`, and `delete` therefore need a consistent author-visibility decision in addition to workspace matching. Every document, chunk, and source join must preserve the same workspace and author boundary.
- `create` and `create_binary` attempt to write document/chunk/source authorship in the same transaction, but `record_resource_authorship()` currently returns `False` when the registry table is absent. A caller must not treat that no-op as proof that attribution was persisted.
- Tests must cover two human principals in one workspace, private document and chunk invisibility across authors, source-file and citation/context retrieval, deletion isolation, missing or incomplete authorship metadata, and atomic no-partial-write behavior.
- Positive owner/local-workspace behavior and portable-import compatibility must remain covered. Any compatibility path must be explicit; it must not turn a missing principal or registry into an unscoped read.

The recent document-store workspace-scope follow-up (PR #1485) addresses omitted/null workspace scope; it does not, by itself, prove same-workspace personal-private author isolation. The recent registry-absence follow-up (PR #1490) targets KnowledgeStore and ClaimGraphStore; it does not establish the DocumentStore contract.

**Current containment:** the non-owner `/v1/*` middleware denial remains mandatory, and the service remains loopback-only. Do not enable collaborator access or describe the adapter as accepted until the author-aware store contract and negative tests pass on an exact reviewed HEAD.

This inventory is a source-level gap report, not a claim that the above tests or production protections have already been implemented.
