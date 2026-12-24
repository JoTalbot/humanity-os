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
- Knowledge and claim-graph reads, revision reads, exports, updates, and deletes that rely on private-resource authorship metadata must fail closed when the `resource_authorship` registry is absent; missing schema metadata is not permission to bypass private-author filtering.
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

## Store-adapter acceptance status

The route-level non-owner gate and store-level authorization are separate controls. Passing the route matrix does not prove that a store adapter independently scopes every operation, and a successful owner-path test does not prove that missing authorship metadata is handled safely.

For the current T4 acceptance work:

- Treat a missing `resource_authorship` registry in a database that still has current-schema migration markers as an integrity failure, not as a legacy database eligible for owner fallback.
- For every private-resource adapter, verify reads and mutations independently. At minimum, cover get/list plus update/delete where those operations exist; assert denied mutations leave the persisted record unchanged.
- Include both the owner principal and an unknown principal in negative tests. A missing principal or authorship row must not be interpreted as ownership.
- Exercise parent/child and relationship paths separately. A denial on a parent lookup does not prove that a child-ID, revision, export, or relationship query cannot expose the same private material.
- Keep the non-owner `/v1/*` gate enabled until the complete per-resource matrix is accepted. Do not infer adapter coverage from route-level 403 tests.

The focused missing-registry regressions in PRs #1715 and #1718 cover the `KnowledgeStore` private-record path: owner and unknown-principal reads/mutations are denied and persisted payloads are checked for mutation safety. PR #1734 adds a separate `ClaimAssessmentStore` slice: `list_for_claim` and `latest_for_claims` reads, plus create attempts, are checked for both the owner and an unknown principal when a current-schema database has lost `resource_authorship`; no assessment row may be written. At the time of this documentation update, PR #1734 reports no local test run, no exact-head CI run, and no formal review. These PRs are partial evidence, not proof for document stores, chunks, claims, evidence, memory, exports/imports, or all relationship adapters. Do not mark those adapters accepted until their own tests and exact-head CI evidence exist. None of these PRs is merged by this documentation update.
The focused missing-registry regressions provide only the following partial evidence; none of these open PRs is an accepted or merged adapter implementation:

- PRs #1715 and #1718 cover selected `KnowledgeStore` private-record read/mutation paths. They do not establish every KnowledgeStore operation, document/chunk/source-file coverage, or relationship-path isolation.
- PR #1734 covers a focused `ClaimAssessmentStore` missing-registry slice. Its latest reviewed contract was normalized, but the branch has no confirmed exact-head CI in the latest recorded review and is stale/diverged from current main. Treat it as HOLD, not accepted evidence.
- PR #1742 contains additional claim/evidence tests, but its latest reported branch is stale/diverged and lacks confirmed exact-head CI for the latest head. Earlier CI on another head is not transferable.
- PR #1760 covers `EvidenceAssessmentStore` owner/unknown/anonymous workspace-scope reads and denied creates. Exact-head CI run `51452289701` passed on its recorded final head and Agent 8 reported no actionable findings; however, this is workspace-scope evidence, not missing-registry acceptance, and the branch was reported diverged from main.
- PR #1773 adds `MemoryStore` missing-registry coverage for owner, unknown, and anonymous principals, including direct/paginated reads, events, approve/reject, archive, and no-side-effect assertions. Agent 8's COMMENT review found no actionable issue, but exact-head CI is not confirmed: a lookup for the PR head `b45524ff88babb6742aa49c371f5a4f64ff78be7` returned no workflow runs. The branch is 6 commits ahead / 3 behind current main and requires fresh-base reconciliation, exact-head CI, and review on the final head.
- The documentation refresh PR #1778 was closed without merging. Its branch is 2 commits ahead / 2 behind current main; its documentation and CI evidence must not be treated as integrated.

These are focused slices, not proof for document/chunk/source-file stores, every claim/evidence operation, memory export/import, revisions, event history beyond the tested paths, or every parent/child/relationship path. For each remaining adapter, require its own negative read/mutation coverage, unchanged-state assertions for denied writes, and exact-head CI on the final proposed commit. Reconcile stale branches with current main before treating their evidence as actionable. T4 remains in progress; keep non-owner `/v1/*` fail-closed, loopback-only operation, and collaborator access disabled.
