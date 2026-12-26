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

This inventory is a branch/evidence ledger, not an assertion that any proposal is present or accepted on the current default branch. The current-main snapshot for this documentation refresh is `a0bfeeeefc55ff1833cd412deb67760fc20990c2`.

- PR #1830 (`agent-3/document-binary-preflight-current-main-20261224-0415`) proposes a preflight check in `DocumentStore.create_binary()` before invoking the isolated parser, followed by a second authorization check inside the write transaction. Its regression is intended to prove that a missing authorship registry prevents parser invocation and leaves document/chunk/source tables empty. The PR remains open and is based on older main `de84efd890c52a52f520bb9820ba4789b60f9337`; do not transfer any validation to the current main or infer that this proposal is integrated.
- PR #1833 (`agent-3/document-source-authorship-row-fail-closed-20261224`) covers the distinct case where the registry table exists but the `document_sources` authorship row is missing. Its regression verifies that a previously attributed binary source becomes unreadable, source metadata is omitted, and retained bytes remain unchanged. Exact-head CI run `51507907824` passed on HEAD `a09cc3930de9708b23c1b4f028f0c1e41d018bec`, and Agent 8 reported no actionable test finding on that same HEAD. However, the branch is based on the older main `de84efd890c52a52f520bb9820ba4789b60f9337`; that evidence is historical until fresh-base reconciliation, exact-head CI, and review are repeated.
- PR #1852 is a closed, unmerged documentation-only snapshot. It does not establish that its matrix or WCAG wording is integrated. Reconcile its useful findings against the actual current-main files rather than treating the closed PR as accepted evidence.
- Earlier overlapping proposals #1806/#1807 and test/docs follow-ups #1817/#1823 remain historical branch evidence only. Their earlier exact-head CI results do not validate current-main behavior.

Accordingly, DocumentStore document/chunk/source-file acceptance remains **pending** on current `main`. The full T4 matrix also remains open for exports/imports, revisions, events, and cross-resource relationships. Preserve the non-owner `/v1/*` deny gate, loopback-only network boundary, and disabled collaborator access. Do not claim complete store/resource acceptance or WCAG certification from these partial PRs.

## T4 acceptance matrix — current-main snapshot 2026-12-24

This matrix is a release-control summary, not a claim that a partially implemented adapter is accepted. It was refreshed against current `main` HEAD `a0bfeeeefc55ff1833cd412deb67760fc20990c2`. The partial PR evidence described above remains branch-local unless and until its implementation, tests, and documentation are integrated and revalidated on a current base.

| Resource / operation family | Current acceptance state | Evidence boundary / remaining gate |
|---|---|---|
| KnowledgeStore private-resource paths | **Partial; not accepted** | PRs #1715/#1718 cover a narrow missing-registry path; remaining mutations, revisions, and relationship adapters are not accepted. |
| ClaimAssessmentStore | **Partial; not accepted** | PR #1734 is stale/diverged; its evidence is not current-main acceptance. |
| EvidenceAssessmentStore | **Partial; not accepted** | PR #1760 has narrow exact-head CI/review evidence but remains stale/diverged; no general adapter acceptance. |
| MemoryStore | **Partial; not accepted** | PR #1773 covers selected read/event/mutation paths; current-main integration remains pending. |
| DocumentStore documents/chunks/sources | **Pending** | Missing-registry reads, list/search, source retrieval, binary preflight, and delete/event paths require current-main evidence and complete preservation tests. |
| Claim/evidence relationships | **Pending** | Parent, child, relation, and assessment lookups must be independently checked for scope and authorship. |
| Exports/imports and revision histories | **Pending** | Each format, revision, and relationship path needs explicit scope and authorship regressions. |
| Audit and domain events | **Partial; not accepted** | Scope and selected producers are covered; event consumers and complete actor/resource attribution remain open. |
| Derived-resource writes | **Partial; not accepted** | Selected reasoning, decision, and assessment write paths have narrow guards; all producers and readers remain unaccepted. |

The non-owner `/v1/*` gate remains enabled. Loopback-only networking and disabled collaborator access remain mandatory until all rows are accepted through current-main implementation, focused regression coverage, exact-head CI, and independent review.

## Derived reasoning runs require intact authorship history — 2026-12-25

`ReasoningEngine.run()` persists a derived report and then records its workspace, actor, and visibility in `resource_authorship`. The shared `record_resource_authorship()` helper intentionally returns `False` when that registry is absent; a caller must not treat that compatibility result as proof that a workspace-era write is safe.

Reasoning run creation and comparison now reuse the MemoryStore migration integrity guard before graph traversal and again inside the write transaction. Workspace-era databases are denied when the exact version-5 `resource_authorship_registry` marker is missing or renamed, or when the registry table is absent. The write transaction is acquired before the final guard and insert, so the report cannot be appended without its authorship record. The focused regression covers both run and compare operations for missing-registry and invalid-marker states and verifies that no reasoning row is appended.

This closes only the derived `reasoning_runs` write boundary. It does not accept every derived-resource producer, store adapter, event consumer, API route, or the full T4 matrix. Keep non-owner `/v1/*` access fail-closed, networking loopback-only, and collaborator access disabled.

## Decision records — fail-closed authorship writes

Decision creation is a derived-resource write and must not commit an unattributed row when workspace identity metadata is damaged. Before resolving related knowledge IDs, and again inside the immediate SQLite write transaction, `KnowledgeStore.create_decision()` requires the exact version-5 `resource_authorship_registry` migration marker and the authorship table whenever workspace migration evidence exists. The authorship insert must also succeed before the transaction can commit.

A genuinely pre-workspace database with no durable identity markers retains its legacy owner-only compatibility path. Missing registries, renamed/missing version-5 markers, or partial workspace identity schemas are integrity failures. The focused regression covers missing-registry and renamed-marker denial and asserts that neither the decision row nor its authorship row is committed. This is one derived-write slice only; it does not complete T4 acceptance.

## Decision authorship guard — integration evidence

The derived decision-write guard described above was integrated through PR #2167 on 2026-12-25. The resulting `main` commit is `955bf6a0cd0fcc48bbf149741aedfa3aa695bd74`; the repository's exact-main push CI run `51737778333` completed successfully on that commit. This is CI evidence for the integrated repository head, not a claim that local tests were run in the connector-only environment. The guard remains a narrow derived decision write boundary and does not complete T4 or authorize collaborator access.

## Claim and evidence assessments require intact authorship history — 2026-12-25

Creating a claim assessment or evidence assessment is a derived-resource write. Both `ClaimAssessmentStore.create()` and `EvidenceAssessmentStore.create()` must reject workspace-era databases when the exact version-5 `resource_authorship_registry` migration marker is missing or renamed, or when the `resource_authorship` table is absent. A table-presence check alone is insufficient because a damaged migration ledger must not be treated as valid authorship history.

Each write acquires an immediate SQLite transaction before the integrity check and parent lookup. The assessment row and its authorship row are then committed atomically; a failed or unavailable authorship insert aborts the entire operation. Focused regressions cover both stores against missing registry and invalid version-5 marker states and compare complete assessment and authorship table snapshots before and after denial.

This closes only the ClaimAssessmentStore and EvidenceAssessmentStore create boundaries. It does not accept assessment reads, other derived-resource producers, all Store adapters, or the complete T4 matrix. Keep non-owner `/v1/*` access fail-closed, networking loopback-only, and collaborator access disabled.

## Claim and evidence assessment writes — integration evidence

The ClaimAssessmentStore and EvidenceAssessmentStore authorship-integrity guards described above were integrated through PR #2163 on 2026-12-25. The PR's exact source HEAD was `e245c6682c098a1c9be2311451ba4ec39e9da4cc`; exact-head CI run `51742830972` completed successfully. Both create paths check the exact version-5 migration marker and authorship registry before parent lookup, then hold an immediate SQLite write transaction across the assessment and authorship inserts. Four focused regressions cover both stores against missing-registry and invalid-marker states and compare complete assessment/authorship snapshots before and after denial.

This integration evidence applies only to the two assessment create/write boundaries. It does not accept assessment reads, other derived-resource producers, all Store adapters, or the complete T4 matrix. The connector-only batch did not run local pytest or Ruff. Keep non-owner `/v1/*` access fail-closed, networking loopback-only, and collaborator access disabled.


## Integrated fail-closed slices — evidence refresh 2026-12-26

The following entries record narrow changes that have since been integrated into `main`. They supersede neither the historical branch snapshots above nor the remaining T4 acceptance gates. Merge status is not equivalent to complete resource acceptance; CI evidence is recorded only where an exact run and result were present in the repository board at this refresh.

- **Authentication audit scope (PR #2148):** the read and write paths now reject a missing `auth_audit_events.workspace_id` scope. The writer supplies `OWNER_WORKSPACE_ID` explicitly; EnrollmentStore audit writes share the state-transition transaction so a missing scope rolls back the associated invitation or membership mutation. Exact-head CI run `51723925470` succeeded on PR source HEAD `0326c54fa905f1ff600122c400cbc1ecf8785866`. This does not establish typed actor attribution or every audit/domain-event producer and consumer.
- **Memory lifecycle events (PR #2154):** proposal create/approve/reject/archive/restore event writes require intact v5 authorship migration history, with guards inside the mutation transaction. The initial CI attempt failed on a lifecycle ordering regression; the follow-up moved the guard ahead of private scope lookup in approve/reject/archive before the PR was merged. Do not treat the initial failed run as a pass or infer a separately recorded green exact-head run from the merge entry.
- **Document source-detachment producer (PR #2157):** `DocumentStore.delete()` checks the MemoryStore authorship migration guard before clearing source references or appending `source_detached` events. Missing and renamed v5 markers are covered by full-row preservation regressions. The recorded merge entry does not provide exact-head CI evidence; none is claimed here.
- **Derived reasoning runs (PR #2161):** run creation and comparison check authorship integrity before graph traversal and again inside the immediate write transaction, preventing a report without its authorship row. This is limited to derived reasoning writes; the board records the merge but no exact-head CI run identifier for this slice.
- **Claim/evidence assessment writes (PR #2163):** both create paths validate the exact v5 marker and registry atomically. Four focused regressions cover missing registry and invalid marker for both stores. Exact-head CI run `51742830972` succeeded on source HEAD `e245c6682c098a1c9be2311451ba4ec39e9da4cc`. Assessment reads remain outside this write-slice evidence.
- **Derived decision writes (PR #2167):** `KnowledgeStore.create_decision()` checks the v5 marker/registry before source resolution and inside the immediate transaction, and requires authorship insertion to succeed before commit. The recorded exact-main push CI run `51737778333` succeeded on integrated main commit `955bf6a0cd0fcc48bbf149741aedfa3aa695bd74`.

These entries document integrated, narrow write/read boundaries only. They do not accept the remaining DocumentStore read/list/export paths, assessment reads, all event consumers, every derived-resource producer, revision/export/import variants, or cross-resource relationships. T4 remains in progress. Preserve the non-owner `/v1/*` deny gate, loopback-only network boundary, and disabled collaborator access. Automated axe results are not manual WCAG 2.2 AA conformance certification; manual review remains deferred.


## T4 evidence refresh — current main 2026-12-26

This is a current-main evidence snapshot, not an acceptance of the referenced PRs. It was checked against `main` at `bd0180f35ec9c58d370512964c219f3f77d78dc3`. The PRs below are still open, branch-local proposals. Their code and test results must not be described as integrated into `main`.

- **DocumentStore migration-history guard — PR #2707.** Current PR HEAD: `de9bdb5a2f00fdd8d525c8d33440a5924a4b4913`. Exact-head quality run `51956120363` failed in the Test step: 24 failed / 723 passed. Ruff and JavaScript syntax passed; dependency audit, packaging, install smoke tests, and automated WCAG checks were skipped. The remaining failures show that the guard rejects supported owner-local/legacy DocumentStore fixtures because `workspace_id` columns are treated as proof of a migrated workspace schema; two assertions also still expect the older `authorship registry` error wording. The branch is 10 commits ahead / 6 behind current `main` and has diverged. It overlaps PR #2710 in `src/humanity_os/documents.py` and `tests/test_documents.py`; do not integrate the branches independently. HOLD for a documented positive legacy-schema discriminator, focused compatibility and damaged-ledger regressions, fresh-main reconciliation, exact-final-head CI, and review.
- **KnowledgeStore read-history guard — PR #2709.** Current PR HEAD: `3713ff35f210b76748098b6e3e45c9dd7e5bb87f`. Exact-head quality run `51955786578` failed in the Test step: 12 failed / 734 passed. Ruff and JavaScript syntax passed; later quality gates, including automated WCAG, were skipped. Failures span current-schema and legacy owner-local fixtures, so the shared migration-history guard's compatibility contract must be reconciled without permitting damaged workspace-era databases to fall back to owner access. The branch is 8 commits ahead / 6 behind current `main` and has diverged. HOLD for fixture/compatibility remediation, fresh-main reconciliation, exact-final-head CI, and review.
- **Claim/Evidence assessment read-history guard — PR #2718.** Current PR HEAD: `58f27dd189874ef649681898864324c68a61267e`. The four history/latest read variants check the shared authorship-history guard before reading payloads; the focused missing-registry and renamed-v5-marker cases cover both stores. Agent 8's static review reported no actionable P1/P2 on this HEAD. Exact-head Actions/check-run lookup returned no runs or status contexts: CI is **UNVERIFIED**, not passed. The branch is 5 commits ahead / 4 behind current `main` and has diverged. HOLD for fresh-main reconciliation and full exact-final-head CI.
- **Documents cursor pagination — PR #2710 (Agent 6).** This is an integration dependency, not an Agent 3 task. Its current HEAD `7bb161e293384ed8e0f3d0fbdcc71b285f9cc835` has exact-head quality run `51956450673` failing in Test: 744 passed / 1 failed, due to a stale PDF/DOCX upload-handler source assertion in `tests/test_workspace_ui.py:290`. Its branch is 15 commits ahead / 1 behind current `main` and has diverged. It also changes the DocumentStore implementation/test files touched by #2707. Agent 3 must not edit Agent 6's branch; Agent 4/6/3 should coordinate a single consolidated implementation and then run CI on the final integrated HEAD.
 
No PR above is accepted by this snapshot. No CI result is transferred from an earlier or superseded SHA. No local tests, runtime probes, CI dispatch/reruns, manual screen-reader/device WCAG review, or production/deployment checks were performed for this documentation batch. Keep non-owner `/v1/*` access fail-closed, networking loopback-only, and collaborators disabled. T4 remains in progress; automated WCAG workflow results do not constitute manual WCAG 2.2 AA conformance certification.
