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

The current incremental evidence is deliberately adapter-specific:

- PRs #1715 and #1718 cover the `KnowledgeStore` missing-registry private-record path for owner and unknown principals, including denied reads/mutations and persisted-payload preservation. Their results do not establish coverage for other stores or relationship paths.
- PR #1734 normalizes the `ClaimAssessmentStore` missing-registry contract: reads return no rows and create attempts raise `PermissionError` before persistence. Its latest recorded HEAD has no confirmed exact-head CI and the branch is stale/diverged from current `main`; earlier CI/review evidence must not be carried forward.
- PR #1760 adds anonymous-principal checks to `EvidenceAssessmentStore` reads and denied creates. Exact-head CI run `51452289701` passed on HEAD `ff796ff8331b3960744e942a0c05e12d8d4c5eff`, and the recorded independent review found no actionable finding. This is still one narrow slice on a stale/diverged branch; the result does not validate later commits or a fresh-base integration.
- PR #1742 records the related owner/unknown-principal `EvidenceAssessmentStore` and `ClaimAssessmentStore` cases, but its latest documentation/board HEAD has no confirmed exact-head CI and the branch is stale/diverged. Do not transfer the earlier test-head CI result to that final HEAD.
- PR #1773 adds `MemoryStore` missing-registry coverage for owner, unknown, and anonymous principals across direct/paginated reads, event reads, approve/reject, and archive, with mutation/event-history preservation assertions. The latest Agent 8 review records exact-head CI success and no actionable code finding, but also flags the branch as stale/diverged from current `main`; fresh-base reconciliation and new exact-head validation are still required.
- T22 documentation work is complete through merged PR #1741. Later documentation-only branches #1782/#1790 are not integration evidence for the current `main`; #1782 remains stale/diverged and must not be treated as current accepted documentation.

These are partial adapter slices, not proof for all document/chunk/source-file paths, claims and evidence relationships, exports/imports, revision histories, audit events, or cross-resource relationship adapters. The full store/resource acceptance matrix remains open. Do not mark any adapter accepted without its own current-main regression coverage, exact-head CI, and review. Do not infer that a PR being open, reviewed, or green on an earlier HEAD authorizes collaboration.


## Evidence freshness and pending DocumentStore acceptance — 2026-12-24

The adapter list above records only evidence that was available when each item was reviewed. The following newer work must not be mistaken for accepted coverage on `main`:

- The Agent 3 branch `agent-3/document-store-missing-authorship-fail-closed-20261224` proposes a DocumentStore guard for a missing `resource_authorship` registry in a current-schema database, and denies the affected operations rather than treating missing metadata as ownership. Its proposed scope includes document/chunk/source reads, list/search, delete, and both create paths; its regressions cover denied reads/search/deletes and prevention of partial writes on denied creation. This branch is not evidence of merged or accepted behavior on `main`; require fresh-base reconciliation, exact-head CI, and independent review before counting it.
- PR #1806/#1807 cover overlapping document/source preflight and write-boundary work. Their earlier exact-head CI results apply only to the recorded SHAs. The branches were reported diverged/non-mergeable and overlap each other; do not combine their results or treat either as an accepted current-main adapter.
- PR #1817 is test-only evidence for denial and absence of document/chunk/source rows. Its recorded CI success applies only to HEAD `b8409d9c7fdf56e18184c2b21ee2ed5a3490ace8`; the branch is diverged and retains an unresolved Markdown formatting review comment. It does not establish production guard behavior on current `main`.
- PR #1823 is documentation-only: it clarifies the distinction between a parser resource-consumption gap and a demonstrated data disclosure/write. Its recorded CI success does not validate parser runtime behavior or close any DocumentStore acceptance cell; the branch is diverged and held for reconciliation.

Accordingly, DocumentStore document/chunk/source-file acceptance remains **pending** on current `main`. The full T4 matrix also remains open for exports/imports, revisions, events, and cross-resource relationships. Preserve the non-owner `/v1/*` deny gate, loopback-only network boundary, and disabled collaborator access. Do not claim a complete store/resource acceptance or WCAG certification from these partial PRs.


## T4 acceptance matrix — current-main snapshot 2026-12-24

This matrix is a release-control summary, not a claim that a partially implemented adapter is accepted. It was reconciled against current `main` HEAD `39e058b2c48d7efdcbaa90fce21a535f634e0f1c` (2026-12-24). Branch-local PR evidence remains unaccepted unless its implementation, tests, and documentation are integrated and revalidated on a current base.

| Resource / operation family | Current acceptance state | Evidence boundary / remaining gate |
|---|---|---|
| KnowledgeStore private-resource paths | **Partial; not accepted** | PRs #1715/#1718 cover selected missing-registry read/mutation cases on their branches. Reconcile to current main and validate list/get/update/delete, private-author filtering, and unchanged state after denial. |
| ClaimAssessmentStore | **Partial; not accepted** | PR #1734 describes missing-registry read/create denial. Its recorded branch evidence is stale and lacks confirmed exact-head CI; refresh the base and validate the final HEAD. |
| EvidenceAssessmentStore | **Partial; not accepted** | PR #1760 covers anonymous-principal read/create cases on a stale branch; PR #1742 adds related owner/unknown-principal cases but its final HEAD lacks confirmed exact-head CI. Reconcile and validate both principal classes and mutation non-effects on one current base. |
| MemoryStore and event history | **Partial; not accepted** | PR #1773 covers selected read and mutation paths, but the branch is stale/diverged and prior review identified an event-history assertion gap. Require full event-row/content preservation checks and fresh-base CI/review. |
| DocumentStore documents, chunks, and source files | **Pending** | PR #1830 proposes a parser preflight for a missing registry; PR #1833 covers a missing per-source authorship row. Both are branch-local proposals based on an older main and do not establish accepted current-main coverage. Require coordinated current-base implementation, positive/negative tests, exact-head CI, and independent review. |
| Export and import paths | **Partial; not accepted** | The current-main aggregate export guard rejects a missing registry in current-schema databases; `tests/test_workspace_export_privacy.py::test_workspace_export_fails_closed_when_current_schema_authorship_registry_is_missing` covers that case. This is a narrow export guarantee, not full export/import acceptance: malformed per-resource metadata, all resource families, and round-trip state-integrity remain pending. |
| Revision histories | **Partial; not accepted** | Merged PR #1854 adds missing-registry and missing parent/revision authorship regressions for owner and unknown-principal reads, with payload-preservation assertions. Anonymous-principal follow-up PR #1867 is branch-local and has no exact-head CI; full revision-operation and current-main acceptance remain pending. |
| Audit / domain event reads and writes | **Partial; not accepted** | PR #1858 proposes fail-closed handling for missing `auth_audit_events.workspace_id`; exact-head CI was pending in the latest review snapshot. PR #1863 covers `agent_events` missing-authorship writes, but its reviewed branch is behind current main and needs fresh-base reconciliation, new exact-head CI, and re-review. Domain-event reads and other event stores remain pending. |
| Cross-resource relationships (claims/evidence/attachments) | **Pending** | Exercise direct-ID, parent/child, list, and relationship traversal independently; prove hidden/private endpoints cannot be reached through a visible neighbor. |

Acceptance requires, for each row independently: implementation on a current-main-derived branch, focused negative and positive regressions, denied-mutation state preservation, exact-head CI, and independent review. A green run on an earlier or diverged HEAD is historical evidence only. Until the full matrix is accepted, keep the non-owner `/v1/*` gate, loopback-only boundary, and disabled collaborator access unchanged.



## Workspace export requires intact authorship metadata

A workspace export is an aggregate read across resource families. On a database with current-schema migration markers, the absence of `resource_authorship` is an integrity failure: export must raise `PermissionError` before reading domain rows rather than skip the private-author filter. The legacy owner-only export path remains available only for databases without the workspace identity migration schema. Regression coverage is in `tests/test_workspace_export_privacy.py::test_workspace_export_fails_closed_when_current_schema_authorship_registry_is_missing`. This narrow check does not complete export/import acceptance or authorize non-owner API access.


## Knowledge revision history — missing authorship evidence

Revision history is private source material when its parent knowledge record has
`visibility = 'private'`. A missing `resource_authorship` table or missing
authorship rows must not turn that history into an owner-readable fallback.

The current `KnowledgeStore.list_revisions()` query denies results when the
registry is absent and requires matching human authorship for private records.
The focused regressions in Agent 3's revision-history batch cover both a missing
registry and missing parent/revision authorship rows. They also assert that
denial does not mutate revision payloads.

This is a narrow regression slice, not acceptance of all revision, export,
event, or cross-resource paths. Keep the non-owner `/v1/*` gate enabled until
each resource/operation has current-main coverage, exact-head CI, and review.


## T4 evidence refresh — current main 2026-12-24

Current-main reference: `39e058b2c48d7efdcbaa90fce21a535f634e0f1c`. The latest confirmed push workflow result is for the preceding main HEAD `3079275f0aef43afbd5bf565a2bf9e6d9181ed58` (run `51519610498` SUCCESS); it is historical evidence and must not be transferred to the current HEAD or any open feature branch.

- **Revision history:** PR #1854 is integrated and adds narrow missing-registry / missing-authorship-row regressions for owner and unknown-principal reads, including revision-payload preservation. PR #1867 adds anonymous-principal coverage on a separate branch; its final HEAD has no confirmed exact-head workflow run and remains unaccepted.
- **Authentication audit events:** PR #1858 is a branch-local missing-workspace-scope guard proposal. The latest review snapshot had no exact-head CI result; do not count it as accepted.
- **Agent runtime events:** PR #1863 is a narrow missing-authorship-registry write guard for `agent_events`. Its reviewed HEAD passed CI and static review, but the branch is behind current main; fresh-base reconciliation and new exact-head validation are required before integration.
- **DocumentStore:** PRs #1830 and #1833 address distinct failure modes (missing registry before binary parsing, and missing per-source authorship row). They remain branch-local and do not establish current-main acceptance.
- **Export/import:** the current-main aggregate export guard and missing-registry regression are present. This is one narrow guard only; import-side missing/malformed authorship metadata and complete resource-family round-trip privacy/state-integrity remain pending.

Do not transfer CI or review results across SHAs. T4 remains in progress. Keep non-owner `/v1/*` fail-closed, loopback-only operation, and collaborator access disabled until every matrix row is accepted independently.
