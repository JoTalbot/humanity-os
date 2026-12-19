# 0.3c workspace acceptance — latest validation

Date: 2026-12-09

## Current candidate

- Repository: `JoTalbot/humanity-os`
- Candidate branch: `workspaces/0.3c-onboarding-contract`
- Exact code candidate: `b78d658bbb84d1b3f227167192e44c341bc13669`
- Base: `main` at `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`
- Pull request: [#40](https://github.com/JoTalbot/humanity-os/pull/40), open and unmerged
- Comparison at code-candidate validation time: 194 commits ahead and 0 behind `main`; no change to `main`.

## Exact-head validation

GitHub Actions [run #48179114702](https://github.com/JoTalbot/humanity-os/actions/runs/48179114702) completed successfully for candidate `b78d658bbb84d1b3f227167192e44c341bc13669`.

All 13 quality steps passed:

1. Runner and dependency setup, including browser/OCR prerequisites
2. Ruff lint
3. Workspace JavaScript syntax
4. Pytest: **356 passed, 1 warning**
5. Dependency vulnerability audit: no known vulnerabilities reported for audited dependencies
6. Wheel and source distribution build
7. Distribution content verification
8. Clean virtual-environment wheel install, CLI entry point, workspace and UI asset smoke tests
9. Automated axe-core WCAG 2.2 A/AA browser audit across login and all primary workspace tabs

The single warning is the existing Starlette/httpx TestClient deprecation warning. The audit reports no known vulnerabilities in audited dependencies; the local `humanity-os` package is not published on PyPI and therefore is not audited as a PyPI dependency. The browser audit reported no violations; one `aria-prohibited-attr` check on the memory-review screen remains incomplete. This is not a manual WCAG conformance claim. Manual WCAG acceptance and independent security review remain deferred by owner decision.

## Documentation-head revalidation

The documentation synchronization commits brought the branch to `5d49a96c2eaee03631f3ce83be698c21edfb1551`. GitHub Actions [run #48179592175](https://github.com/JoTalbot/humanity-os/actions/runs/48179592175) also completed successfully on that documentation head: all 13 quality steps, **356 pytest tests passed with 1 existing Starlette/httpx deprecation warning**, dependency audit, package builds and clean-install smoke tests, and automated axe browser audit. The audit reported no violations and two incomplete `aria-prohibited-attr` checks, on Notes and Memory Review. This run confirms the documentation-only follow-up did not regress the candidate.

## Workspace export privacy fix

A new regression test reproduced a real issue: a workspace Owner could export a personal-private knowledge record authored by another member. The endpoint returned the private record instead of denying the export.

The fix now:

- passes the authenticated principal ID from the HTTP route into `KnowledgeStore.export_workspace`;
- checks the selected workspace's personal-private authorship before exporting;
- refuses export when another principal owns private resources in the selected workspace;
- refuses workspace-mode export when authorship metadata or workspace scope columns are incomplete;
- verifies authorship metadata for domain rows before including them;
- preserves legacy single-owner export for databases that predate the workspace identity schema;
- returns HTTP 403 without exposing record IDs or private content when the privacy policy blocks export.

The regression tests verify that an Owner cannot export another member's private record and that the record's author can export their own private record. The red run reproduced both missing behaviors; the exact-head green run contains **356 passing tests**.

## Acceptance coverage now present

The current branch includes regression coverage for:

- Owner-default and explicit-`None` scope on knowledge, revisions, documents, memory, claims/relations, assessments, agent history, and authentication audit reads.
- Explicit second-workspace reads and writes for selected knowledge, documents, memory, claims and agent-runtime paths.
- Known foreign knowledge/document/memory/claim identifiers through nested HTTP routes, including revisions, sources, assessments, relations, events, archive, and export paths.
- Memory proposal and approved-memory cursor pagination isolation.
- Private-derived claim/evidence assessment and reasoning visibility for the originating author.
- Owner/Admin/Editor/Reviewer/Viewer capability and role boundaries, Reviewer grants, inactive principals, suspended/revoked memberships, and already-issued session denial.
- Explicit route/method policy coverage and a side-effect-free non-owner denial gate for every registered `/v1/*` route.
- Workspace-attributed enrollment and membership audit events.
- Workspace export refusal when private authorship cannot be established for the requesting principal.

These are meaningful slices, not a complete proof for every resource operation and every matrix cell.

## Remaining acceptance work — issue #42

Keep the non-owner `/v1/*` denial and loopback-only network boundary in place while completing:

- Enumerate every operation for every store family: get/list/create/update/delete, latest-per-resource, pagination/cursors, search, history, and all import/export variants.
- For each operation, cover owner workspace, authorized and unauthorized second workspace, unknown workspace, omitted scope, and explicit `workspace_id=None`.
- Verify personal-private authorship filtering for every resource family that can expose private source material; Owner/Admin must not gain implicit access to another author's private data.
- Complete known-foreign-parent and known-foreign-child tests for documents/chunks/source files, claims/relations/assessments, evidence assessments, memory sources/items/events, and agent runs/events.
- Verify workspace propagation through search indexes, caches, citation resolution, generated context, background work, cursors, and agent/tool calls.
- Complete the role/status matrix, including every applicable Reviewer grant and workspace switching after membership changes.
- Assert rejected cross-workspace operations have no write, audit, cache, job, or other side effects.
- Verify every import/export variant cannot leak or reassign authorship or foreign-workspace records.

Any failure must be fixed while the non-owner API gate remains closed. Passing the matrix is a prerequisite to considering collaborative API enablement, not automatic authorization to enable it.

## Change and release boundaries

- No change to `main`.
- PR #40 remains open and unmerged; no merge is authorized by this validation note.
- No public release, remote hosting, federation, public registration, or deployment is authorized.
- Independent security review and manual WCAG 2.2 AA acceptance remain deferred.
## Enrollment audit attribution and suspended-session regression — 2026-12-09

- PR head: `c953c8dc36475e049445f7ca6f7b713a5720472a`; PR integration merge ref tested by Actions: `fd882396c2abc9893a33a3d5236737270fa6b3e8` (PR #40 against `main` at `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`).
- GitHub Actions run [#48226719798](https://github.com/JoTalbot/humanity-os/actions/runs/48226719798) completed successfully: all 13 quality steps passed; **359 pytest tests passed, 1 existing Starlette/httpx TestClient deprecation warning**.
- Ruff, workspace JavaScript syntax, dependency vulnerability audit, wheel/source distribution build, distribution verification, clean-wheel install and packaged-app smoke test all passed. The audit reported no known vulnerabilities in audited dependencies; the local `humanity-os` package is unpublished on PyPI and is not audited as a PyPI dependency.
- Automated axe-core WCAG 2.2 A/AA scans passed across login and primary workspace tabs with no violations. Two checks remain incomplete (`aria-prohibited-attr` on Notes and Memory Review); this is not manual WCAG certification.
- The run includes the regression asserting that a session issued before principal suspension is rejected with HTTP 401 and cannot mutate data, plus enrollment-audit workspace attribution coverage for invitation create/accept/revoke, reviewer grant/revoke, and membership changes. The latter verifies events appear only in the selected workspace audit listing and are not misattributed to `workspace:local-owner`.
- This validation closes the enrollment audit attribution finding and confirms the current PR integration candidate is green. It does **not** complete issue #42: full operation-by-operation scope combinations, all nested-resource families, import variants, background/cache/citation propagation, and the exhaustive role/status matrix remain open.
- Non-owner `/v1/*` access remains fail-closed; loopback-only remains enforced. PR #40 remains open and unmerged; `main` is unchanged. No public release, remote hosting, federation, registration, or deployment is authorized.

## Assessment latest-view negative-scope regression — 2026-12-09

- Exact code commit: `b10b6101d4df7bc02fd9bed5db414107cd953ffb`.
- GitHub Actions [run #48293157430](https://github.com/JoTalbot/humanity-os/actions/runs/48293157430) completed successfully on that exact commit: all 13 quality steps passed; **360 pytest tests passed, 1 existing Starlette/httpx TestClient deprecation warning**.
- The regression matrix now explicitly asserts that latest claim/evidence queries return no rows when `workspace_id=None`, and that latest evidence queries return no rows for an unknown workspace. These are additional negative-scope assertions, not proof of the complete store-operation matrix.
- Ruff, workspace JavaScript syntax, dependency vulnerability audit, wheel/source distribution build and verification, clean-wheel install and packaged-app smoke tests all passed. No known vulnerabilities were reported for audited dependencies; the unpublished local `humanity-os` package is not audited as a PyPI dependency.
- Automated axe-core WCAG 2.2 A/AA scan reported no violations. Two checks remain incomplete (`aria-prohibited-attr` on Notes and Memory Review); this is automated evidence, not manual WCAG conformance.
- Issue #42 remains open. The remaining operation, resource, nested-ID, private-authorship, role/status, side-effect, import/export, and background/cache/search/citation propagation cells listed above are not claimed complete.
- PR #40 remains open and unmerged; `main` is unchanged. Non-owner `/v1/*` access remains fail-closed and loopback-only remains enforced. No release, remote hosting, federation, registration, or deployment is authorized.

## Claim-graph scope and private-derived visibility regressions — 2026-12-09

- Claim graph read-scope commit `38370a9dcf97fe1ba8f4a4376cfa45412992eb24` passed exact-head Actions run [#48322510065](https://github.com/JoTalbot/humanity-os/actions/runs/48322510065): all 13 quality steps, **360 pytest tests passed, 1 existing Starlette/httpx TestClient deprecation warning**.
- The follow-up private-derived visibility commit `dbfacfc8a9e82093e1af07fbbba2e4061772d1d7` passed exact-head Actions run [#48322946658](https://github.com/JoTalbot/humanity-os/actions/runs/48322946658), again with all 13 quality steps and **360 pytest tests passed, 1 existing warning**.
- Claim graph regressions cover owner-default behavior for explicit `workspace_id=None`, empty results for unknown workspaces, and author-only visibility of claims derived from private knowledge. A relation is hidden from a reader who cannot access either endpoint claim.
- Automated axe-core WCAG 2.2 A/AA scans reported no violations. Two checks remain incomplete (`aria-prohibited-attr` on Notes and Memory Review); no manual WCAG conformance is claimed. The unpublished local package is not audited as a PyPI dependency.
- These are additional targeted cells only. Issue #42 remains open for the remaining operation-by-operation scope, nested-resource, private-authorship, role/status, side-effect, import/export, and background/cache/search/citation propagation matrix.
- Non-owner `/v1/*` access remains fail-closed; loopback-only remains enforced. PR #40 remains open and unmerged; `main` is unchanged. No release, remote hosting, federation, registration, or deployment is authorized.


## Original document source-file workspace isolation — 2026-12-09

- Regression coverage now exercises `DocumentStore.get_source_file` against a source row stored in a second workspace: owner-workspace scope, explicit `workspace_id=None`, and an unknown workspace return no bytes; the matching workspace returns the exact original binary bytes.
- Exact PR-head commit `964bcb083f5fcdd8395c0e858440439ab116085c` passed GitHub Actions [run #48331094273](https://github.com/JoTalbot/humanity-os/actions/runs/48331094273): all 13 quality steps passed, **360 pytest tests passed with 1 existing Starlette/httpx TestClient deprecation warning**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke test, and automated axe-core WCAG 2.2 A/AA scan.
- Axe reported no violations. The Notes and Memory Review screens retain one incomplete `aria-prohibited-attr` check each; this is not manual WCAG conformance. The unpublished local package is not included in the PyPI dependency audit.
- This closes only the original binary source-file read-scope case. Issue #42 remains open for the full operation/scope matrix, all private-derived resource families, nested foreign IDs, role/status and workspace-switch coverage, side-effect-free denials, import/export, and background/cache/search/citation/agent propagation.
- Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 remains open and unmerged; `main` is unchanged. No release, deployment, remote hosting, or federation is authorized.


## Nested claim-assessment parent isolation regression — 2026-12-14

- Added a route-level regression to `tests/test_assessment_workspace_matrix.py` on commit `c8dc7653d99f6571aa8ead662b0ae2286c4cb56d`.
- The test creates a claim and its assessment in a second workspace, then switches the same authenticated session to the owner workspace and attempts both nested assessment-history read and assessment creation using the known foreign claim ID.
- Both nested operations must return the generic `404 Claim not found`; direct database assertions confirm the existing assessment remains present exactly once and no second assessment was inserted.
- This adds a known-foreign-parent/known-child route cell for claim assessments. It does not cover every claim relation/evidence/memory nested route or the complete operation matrix.
- No test command was run in this iteration. Exact-head CI is not yet available for this commit; do not treat the regression as passing until CI executes on the exact head.
- Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 remains open/unmerged, PR #43 remains draft, and `main` is unchanged.


## Agent event route foreign-run isolation — 2026-12-14

- Added `test_agent_event_route_does_not_resolve_known_foreign_workspace_run` in `tests/test_agent_runtime.py` (test commit `1d5447f1c238f9978f4ef1300ff50e5dc6b12ebd`).
- The same authenticated principal owns two workspaces, creates and completes an agent run in the second workspace, confirms its event is visible there, then switches to the owner workspace and queries `/v1/agents/events` using the known foreign `run_id`. The route must return an empty collection; `/v1/agents/runs` must likewise omit the foreign run.
- This covers a route-level known-ID cross-workspace read for agent run events. It does not complete all agent event mutations, background job, or full Issue #42 matrix cells.
- No test command was run for this addition. Exact-head CI remains unverified until a workflow run reports against the final branch head.
- Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 stays open/unmerged and `main` remains unchanged.
\n\n## Evidence-assessment foreign-parent route regression — 2026-12-14\n\n- Added route-level assertions to `tests/test_assessment_workspace_matrix.py::test_claim_and_evidence_assessment_stores_respect_explicit_workspace_scope`. After switching the authenticated session from the second workspace to the owner workspace, listing evidence assessments for the known foreign knowledge ID and attempting to create another assessment both must return HTTP 404. A database assertion confirms the existing evidence-assessment row count remains unchanged.\n- Test commit: `162d03de31173f0b2b611a94156df2e47e0a6f2a`.\n- This closes one nested evidence-assessment parent route read/write cell only. It does not complete all evidence-assessment store operations or Issue #42.\n- No local test command was run. GitHub currently exposes no workflow run or combined status for this exact commit; no test/CI success is claimed.\n- Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 stays open/unmerged and `main` remains unchanged.\n

## Direct claim foreign-ID route regression — 2026-12-14

- Added `GET /v1/claims/{known_foreign_claim_id}` rejection coverage after switching the authenticated session to the owner workspace. The route must return 404 for a claim stored only in the second workspace.
- Test commit: `2b955a607da1ab4388b95e0697088239cd1a13ba`.
- This adds one direct claim read cell; it does not complete claim relation, private-authorship, or the full Issue #42 matrix.
- No local test command was run and exact-head CI is not yet verified. No pass is claimed.
- Keep non-owner `/v1/*` fail-closed and loopback-only. PR #40 remains open/unmerged; `main` unchanged.


## CI lint correction — 2026-12-14

- Exact-head CI run `49409579149` on `c2d538736a9e9d19ab6c8b31d898eea8a487b1b8` failed at Ruff lint before JavaScript checks or pytest ran. The sole reported issue was import ordering in `tests/test_workspace_export_privacy.py`.
- Corrected the import grouping in commits `a39d2753cdd2ca47f7fb69137823daf38187c683` and `c89adb5869f9f87c9ac349e28435e137589e89ee`; the latter is the intended corrected import order.
- A new push-triggered exact-head CI run is required. Until it completes, no pytest or full quality pass is claimed for the latest head.


## Foreign claim-relation route coverage — 2026-12-14

- Extended `tests/test_assessment_workspace_matrix.py` to create a relation between two claims in the second workspace, then switch the authenticated session to the owner workspace.
- `GET /v1/claim-relations?claim_id=<known_foreign_claim_id>` must return 404; `POST /v1/claim-relations` using the two foreign claim IDs must also return 404.
- Test commit: `83fe26f44cb86fb6ed0812cb57c70080b2c66587`.
- The test adds one nested relation-history/read and relation-create negative route cell. It does not complete all claim relation store operations or Issue #42.
- Earlier CI run `49409579149` failed at Ruff before pytest; import order was corrected in `c89adb5869f9f87c9ac349e28435e137589e89ee`. The new test commit still requires exact-head CI; no pass is claimed.


## Agent-runtime startup recovery workspace isolation — 2026-12-15

- Exact code/test candidate: `64bff04a68791eef1740265ce6e10ea2e467fc8c` on `workspaces/0.3c-onboarding-contract`.
- GitHub Actions [run #49531854475](https://github.com/JoTalbot/humanity-os/actions/runs/49531854475) completed successfully on that exact HEAD. All quality steps passed.
- Pytest: **395 passed, 1 warning**. The warning is the existing Starlette/httpx TestClient deprecation warning.
- Ruff and workspace JavaScript syntax passed. Dependency audit reported **no known vulnerabilities**. Wheel and source distribution build and verification passed. Clean virtual-environment wheel install, CLI entry point, workspace and UI asset smoke tests passed.
- Automated axe-core WCAG 2.2 A/AA scan passed for login and all primary workspace tabs with no reported violations. The `aria-prohibited-attr` check remains incomplete on Notes and Memory Review; this is automated evidence, not manual WCAG certification.
- The runtime now constrains startup recovery to `OWNER_WORKSPACE_ID`; an omitted/explicit `None` recovery scope is treated as the owner workspace, never as a global cross-workspace sweep. Regression tests assert that an expired foreign-workspace run remains running and receives no recovery-failure event during store startup, and that explicit `workspace_id=None` recovers only owner-local runs.
- The earlier request-scoped lease recovery test remains in place and verifies maintenance triggered in one workspace does not recover a foreign workspace's expired run.
- This closes the identified global startup-recovery side-effect path for agent runs. It does not complete the broader agent/tool invocation matrix or issue #42's full resource-by-resource acceptance criteria.
- PR #40 remains open and unmerged; `main` is unchanged. Non-owner `/v1/*` access remains fail-closed and loopback-only remains enforced. No public release, remote hosting, federation, registration, or deployment is authorized.


## Exact-head workspace portability validation — 2026-12-15

- Tested commit: `04a7f078562345b85c2f8ac3465b4c74faac7fe7` on `workspaces/0.3c-onboarding-contract`.
- GitHub Actions run [#49544938615](https://github.com/JoTalbot/humanity-os/actions/runs/49544938615) completed with conclusion `success`; all 13 quality job steps passed.
- Pytest: **411 passed, 1 warning**. The warning is the existing Starlette/httpx TestClient deprecation warning.
- Ruff and workspace JavaScript syntax passed. Dependency audit reported **no known vulnerabilities**. Wheel and source distribution build/verification passed. Clean virtual-environment wheel installation, CLI entry point, workspace, and UI asset smoke tests passed.
- Automated axe-core WCAG 2.2 A/AA scan passed for login and all primary workspace tabs. The `aria-prohibited-attr` rule remains incomplete on Notes and Memory Review; no manual WCAG 2.2 AA certification is claimed.
- Review of `tests/test_workspace_export_privacy.py` confirms targeted coverage for private document source-file bytes and authorship transfer, memory proposal/item/event authorship transfer, and private claim/evidence/assessment/relation authorship reconstruction. This corrects the earlier inventory note that these resource families were wholly outstanding; the full adversarial import/export matrix is still incomplete.
- PR #40 remains open and unmerged. `main` is unchanged. Non-owner `/v1/*` remains fail-closed and loopback-only remains enforced. Issue #42 remains open.
## Exact-head local bootstrap and isolation-fixture validation — 2026-12-15

- Preserved the explicit allow_unauthenticated_local bootstrap behavior: only when this option is enabled, no API token is configured, and no owner password exists, the local request receives the owner principal and owner workspace. The ASGI loopback boundary remains active; once credentials are configured, normal authentication is required.
- Corrected the agent-run isolation regression fixture so the foreign run is actually created in a second workspace; owner-default listing is then required to exclude it.
- Kept ReasoningEngine.get explicit-None behavior aligned with the existing contract: None resolves to the legacy owner workspace, while a concrete foreign workspace remains isolated and private authorship remains actor-scoped.
- Exact tested code/test HEAD: 3d17097ef886b6002578a02f8e2021e1b47b4216 on workspaces/0.3c-onboarding-contract.
- GitHub Actions [#49560838129](https://github.com/JoTalbot/humanity-os/actions/runs/49560838129) completed successfully: all 13 quality steps passed, **422 pytest tests passed with 1 existing Starlette/httpx TestClient deprecation warning**, Ruff and JavaScript syntax passed, dependency audit reported no known vulnerabilities, wheel/sdist build and verification passed, and the clean-environment packaged-app smoke test passed.
- Automated axe-core WCAG 2.2 A/AA scan passed for login and all primary workspace tabs. aria-prohibited-attr remains an incomplete check on Notes and Memory Review; this is not manual WCAG 2.2 AA certification.
- PR #40 remains open and unmerged. main is unchanged. Non-owner /v1/* access remains fail-closed, loopback-only remains enforced, and Issue #42 remains open.

## Agent completion workspace-isolation regression — 2026-12-15

- Added `test_finish_run_rejects_foreign_workspace_without_mutating_run_or_events` to `tests/test_agent_lease_workspace_scope.py`.
- The regression attempts to finish a known run using a different workspace scope and asserts the run row and event count remain unchanged; the owning workspace can then finish the run normally and append its completion event.
- Test commit: `634672e84572593b15d420701e8565f0c1cf502a`. Exact-head CI has not yet run on this change; no test pass is claimed.
- Non-owner `/v1/*` remains fail-closed, loopback-only remains enforced, PR #40 remains open/unmerged, PR #43 remains draft and stacked on #40, and `main` is unchanged. Issue #42 remains open.

## Agent lease fixture CI correction — 2026-12-15

- CI run `49566354432` on `117d8fb17f897b669408bf0a259eaf047280b416` failed in three agent-recovery tests because their fixtures bypassed the coordinated workspace schema, referenced a workspace that had not been created, or attempted to recreate the existing owner workspace. This was test setup failure; no production-code defect was established by that run.
- Corrected the fixtures to initialize the application schema and create only the required non-owner workspaces: `4dd408d6bd259ced8d11ab28f252be318634fe7f` and `ea203e08b6a5b963d955b23528d29d5eb3c727ab`.
- Added a denied cross-workspace `finish_run` regression and corrected its run scope to use the initialized owner workspace: `634672e84572593b15d420701e8565f0c1cf502a` and `25028f63ab0a06c38474064c89cfad1fe2689243`.
- Exact-head CI is pending for the corrected code and tests. No pass is claimed until the run for the final PR head completes.
- PR #40 remains open/unmerged, PR #43 remains draft and stacked on #40, `main` is unchanged, non-owner `/v1/*` remains fail-closed, and loopback-only operation remains enforced.

## Deterministic recovery lease fixture — 2026-12-15

- Exact-head CI on `d6f49dc9c1e96d4866985632296468645083731f` completed with 426 passed / 1 failed. The remaining failure was isolated to the private-authorship recovery test: it assumed the app's production 60-second lease expired after 31 seconds. This is a test-clock/fixture mismatch, not evidence of a production isolation failure.
- Updated the test to explicitly set its run lease expiry before invoking recovery, making the scenario deterministic: commit `cb7fa41f1c08ad5bdf181fa962ff415bb1d12b02`.
- Exact-head CI for this correction is pending. Earlier lint and workspace JavaScript syntax checks passed; no overall CI pass is claimed.
- PR #40 remains open/unmerged; `main` remains unchanged; PR #43 remains draft and stacked on PR #40.

## Exact-head CI success — 2026-12-15

- PR #40 head `d13e91c091ad7c252186861493466c10369291ac` completed GitHub Actions run [#49567845953](https://github.com/JoTalbot/humanity-os/actions/runs/49567845953) successfully; all workflow steps passed.
- Pytest: **427 passed, 1 warning** (existing Starlette/httpx TestClient deprecation warning). Ruff, workspace JavaScript syntax, dependency vulnerability audit, wheel/source distribution build and verification, clean-environment wheel/app smoke test, and automated axe browser audit all passed.
- axe reported no incomplete checks on login, overview, documents, agents, security, or people/access. It still reports `aria-prohibited-attr` as incomplete on Notes and Memory Review. The workflow pass is not manual WCAG 2.2 AA certification.
- The passing run validates the agent lease fixture correction and the workspace-isolation regressions present at this exact PR head, including the private claim assessment history/latest-view test. It does not close Issue #42 or prove every acceptance-matrix cell.
- PR #40 remains open/unmerged; PR #43 remains draft; `main` is unchanged. Non-owner `/v1/*` remains fail-closed and loopback-only operation remains enforced.

## Explicit API route-policy completeness regression — 2026-12-15

- Added `test_every_registered_v1_route_method_has_explicit_workspace_capability` to enumerate FastAPI's registered `/v1/*` routes and declared HTTP methods and require an explicit capability classification for each.
- This protects the fail-closed middleware policy from silently growing an unclassified route when new endpoints are added. It does not enable non-owner API access or replace resource-level scope tests.
- Test commit: `b7d6be9340987bcf20e68ec584c6abb83607283c`. Exact-head CI is pending.
