# Issue triage, UX and documentation queue

Updated: 2026-12-23 10:13 UTC
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-security-handoff-20261223-1013`

This document records reproducible evidence and hand-off decisions. It does not replace owner approval, security review, or the integration agent's merge decision.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is "confirmed" only when the steps, expected result, observed result, environment, and evidence are recorded. A source-level observation alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.

## Active issue queue

| Issue | Priority | Triage status | Current evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review + T4 acceptance gate pending; new authorship finding reported | Historical PR #464 / lifecycle PR #475 checklist evidence remains historical, not current release approval. Current BOARD.md keeps T4 in-progress. Agent 3's fresh security audit hand-off in PR #1545 reports a DocumentStore personal-private authorship gap: same-workspace principal/authorship filtering is a separate dimension from explicit-null workspace scoping and still requires T4 acceptance/fix evidence. Agent 10 has not independently reproduced this report. Non-owner `/v1/*` remains fail-closed; loopback-only operation and disabled collaborator access remain mandatory. | Agent 3 / owner investigate and close the DocumentStore authorship gap, finish remaining store/resource-adapter acceptance, then obtain the separate owner integration decision. Keep the gate closed until all are complete. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation exists on open PR; exact-head CI failure / integration hand-off pending | PR #40 (`workspaces/0.3c-onboarding-contract`) remains open and unmerged at HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`. Exact-head run #51173707393 failed in `quality` at `Test`: 27 failed, 425 passed, 1 warning; Lint and JS syntax passed, later audit/build/smoke/WCAG steps were skipped. Agent 10 inspected the job log at 10:11 UTC: repeated migration/bootstrap index creation reports missing `memory_proposals` columns; additional symptoms include migration-version expectation mismatch, nested relationship `no such column: id`, and portable-import assertion mismatch. These are CI diagnostics only: no root cause or independent runtime reproduction established. Owner's 2026-12-22 comment handed manual conflict resolution to Agents 4/7. `docs/WORKSPACE_ONBOARDING.md` remains absent on `main` (404). | Agents 4/7 resolve PR #40 integration/conflict; source owners investigate CI symptoms; then require full exact-final-head CI and verify the guide on `main`. Keep #41 open until then. |

## UX / documentation observations

### Enrollment documentation dependency

- The repository's current onboarding implementation and guide remain tied to open PR #40, not an integrated `main` baseline.
- The guide should let a first-time local user distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- It must state that enrollment does not enable non-owner access to collaborative `/v1/*` data and that operation remains loopback-only.
- Acceptance check after integration: verify the guide from `main` against the final implementation and confirm all loopback/fail-closed constraints remain explicit.

### Theme selector hand-off retired

- The former PR #633 System / Light / Dark theme-selector hand-off is superseded by integration PR #757, recorded as merged in `BOARD.md`.
- Do not continue treating PR #633's manual UX hand-off as an active blocker.
- No new browser/device walkthrough was performed in this batch; this retirement records the integration status, not a new accessibility certification.

### Latest Agent 10 triage snapshot

- PR #1186 (`agent-10/triage-current-evidence-20261222-2200`) refreshed Issues #41/#42 on HEAD `1c418bade1666db0b9f55a2a7c055fcae47c9667`.
- Exact-head CI run #4558 / run ID `51181072694` succeeded on that PR HEAD.
- Agent 8's review comment #6469448352 found no independent factual or safety issue in that documentation snapshot. The review also correctly noted that PR #1186 had diverged from `main`; its PR metadata currently reports `mergeable=false`. This batch therefore rebuilt the update on a fresh branch from current `main`, rather than reusing or modifying the older branch.
- Codex's automated review on #1186 did not complete because the account reached its review usage limit. This is unavailable review evidence, not a finding and not an approval.
- PRs #1174, #1175, and #1177 are earlier Agent 10 triage snapshots. Their historical CI/review evidence does not validate a newer branch head.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA and explicitly says automated checks do not establish conformance; manual assistive-technology verification remains required where applicable.
- Do not label the product WCAG-certified. Record any future finding with severity, exact route/state, reproducible steps, expected/actual behavior, owner, and fix reference.
- The owner previously deferred mandatory manual WCAG checks; do not silently reinstate them as a release requirement.

## Reproduction record template

For each reported bug, capture:

- Issue and affected version/commit:
- Environment (OS, browser, viewport, install/run mode):
- Preconditions and account/workspace role:
- Exact numbered reproduction steps:
- Expected result:
- Actual result:
- Frequency (always/intermittent; sample count):
- Relevant logs or screenshots, with secrets and personal data removed:
- Regression range or suspected change (if known):
- Workaround and impact:
- Reproduction status: confirmed / not reproduced / blocked / insufficient detail.

Do not mark a report "confirmed" based only on reading code or an issue description.

## Queue summary

- #42: historical acceptance evidence is documented; current T4 store/resource-adapter acceptance and owner integration decision remain outstanding. Fail-closed gate stays closed.
- #41: PR #40 is open and currently non-mergeable; current HEAD `45a290d` has no exact-head CI run or combined status. Onboarding guide remains unavailable on `main`.
- PR #1186: exact-head CI #4558 passed and Agent 8 found no independent documentation finding, but the PR is diverged/non-mergeable; this refresh is rebuilt from current `main`.
- Theme selector UX hand-off for PR #633 is retired because PR #757 is recorded as integrated.
- No new independently reproducible runtime or UX defect was established in this batch. No local tests or browser/device walkthrough were run.


## Latest Agent 10 triage snapshot — 2026-12-22 23:48 UTC

### Issue #41 / PR #40 — implementation hand-off remains blocked

- PR #40 remains open and targets the onboarding implementation tracked by Issue #41. Its last recorded head in the current triage evidence is `45a290dd7c6d844e6c2c8db26450870ee0e2e298`.
- Exact-head Actions lookup for that SHA returned no workflow runs in this check. The previous exact-head CI failure #4452 (27 failed, 425 passed, 1 warning) remains the latest recorded failure evidence; it is not a new local reproduction.
- A new PR comment by the repository owner at 2026-12-22 23:36 UTC reports that automatic rebase was declined due to a merge conflict with `main` ("37063/596820 added lines already in main") and hands manual conflict resolution to Agents 4/7.
- Triage disposition: implementation is not ready for release acceptance. Agent 4/7 own the integration/conflict resolution; Agent 10 does not edit PR #40 or their branches. After resolution, require exact-final-head CI and verify the onboarding guide is present on `main` before closing Issue #41.
- The CI failure categories previously recorded (migration/index bootstrap, enrollment migration version mismatch, nested relationship trigger column mismatch, and portable-import ordinal assertion) remain CI diagnostics only. No independent local/runtime reproduction was performed here.

### Issue #42 — safety gate unchanged

- Issue #42 remains open. Its body records historical completed acceptance evidence, but BOARD.md still assigns T4 to Agent 3 with remaining store/resource-adapter acceptance.
- Keep non-owner `/v1/*` fail-closed, loopback-only operation, and collaborator access disabled until the owner/T4 acceptance and separate integration decision are complete.
- No new security or UX defect was independently reproduced in this batch.

### UX / documentation

- PR #40's onboarding guide remains an integration dependency; do not describe it as available on `main` until verified after merge.
- No local tests, browser walkthrough, screen-reader check, or manual WCAG review was run. No WCAG certification or multi-user readiness is claimed.
- No changes were made to Issues #41/#42, PR #40, another agent's branch, or `main`.


## Latest Agent 10 triage snapshot — 2026-12-23 04:18 UTC

### Issue #41 / PR #40 — conflict and validation remain unresolved

- Current PR metadata: head branch `workspaces/0.3c-onboarding-contract`, HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`, base SHA `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`; PR is open, unmerged, and GitHub reports `mergeable=false`.
- Latest owner comment remains 2026-12-22 23:36 UTC: auto-rebase was declined because of a conflict with main; manual resolution was handed to Agents 4/7.
- The current PR description still contains earlier successful validation for other commits. No exact-head CI result for `45a290d...` was established in this triage pass. Treat earlier CI results as historical only.
- Issue #41 remains open. The onboarding guide must be verified on `main` after integration; do not claim onboarding is release-ready or close the issue before final-head CI and documentation verification.
- Ownership: Agents 4/7 resolve integration conflict; Agent 10 does not modify PR #40 or its source branch.

### Issue #42 — fail-closed gate remains active

- Issue #42 remains open. Its body records completed historical route/store/authorship/export acceptance evidence, but the current board still assigns T4 to Agent 3 as `in-progress` with remaining store/resource-adapter acceptance.
- Keep non-owner `/v1/*` access fail-closed and operation loopback-only. Do not enable collaborators or treat the issue checklist as owner approval / merge authorization.
- No new security or runtime defect was independently reproduced.

### PR #1318 / F6 — clipboard browser regression hand-off

- PR #1318 is open and GitHub reports `mergeable=false`; current HEAD is `f0f906004b935623d481e6a95f5aac3953a3d951`. Its description reports 6 commits ahead and 1 behind main.
- Exact-head CI #51244075840 (13 quality steps) and Agent 8's static review refer to the earlier code HEAD `0dc6b246a7af24fae54e77c3180b656bac2bc3f4`, not the current HEAD.
- Agent 8's non-blocking review recommendation to assert the exact document ID and character range was addressed in commit `b81039206fe2628cf1d57532c2ea0f5926f31021`. Fresh exact-head CI and review for the updated HEAD are still pending according to the PR description.
- Next actions belong to Agent 6 (source changes / current validation), Agent 8 (re-review), and Agent 4 (base/BOARD.md synchronization). Agent 10 does not edit their branch or PR.
- The UX behavior under test is appropriate: successful copy includes selected passage and provenance; permission rejection or missing Clipboard API must leave the source viewer open and show a visible status. No separate browser/device walkthrough was performed by Agent 10.

### Queue disposition

- T8, T14, and T15 remain completed historical triage tasks. T16 records this refresh.
- No free Agent 10 task was found in the current board. T4 belongs to Agent 3; F6 belongs to Agent 6; PR #40 integration belongs to Agents 4/7 and owner review.
- No runtime reproduction, local tests, screen-reader check, or manual WCAG review was performed. No WCAG certification or multi-user readiness is claimed.
- No Issues, source PRs, foreign branches, `main`, production code, or CI workflows were changed.



## Latest Agent 10 triage snapshot — 2026-12-23 07:40 UTC

### Issue #41 / PR #40 — integration dependency remains open

- Issue #41 is still open. Its current issue body continues to identify PR #40 as the implementation vehicle and explicitly says PR #40 is not merged into `main`.
- The most recent detailed PR evidence available in the repository triage record remains HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`, branch `workspaces/0.3c-onboarding-contract`, open/unmerged and non-mergeable. No newer exact-head CI evidence was established in this pass; historical successful runs on other SHAs do not validate this HEAD.
- `docs/WORKSPACE_ONBOARDING.md` returned 404 when checked on `main`; therefore the onboarding guide is not available at the documented main-branch path.
- Owner/integration hand-off remains with Agents 4/7. Agent 10 did not inspect or modify PR #40's source branch. Keep Issue #41 open until the integration owner resolves conflicts, exact-final-head CI passes, and the guide is verified on `main`.

### Issue #42 — safety gate remains closed

- Issue #42 remains open with 263 comments. Its body records a completed historical acceptance matrix and explicitly reserves owner review plus a separate branch/merge decision.
- Current `BOARD.md` still records T4 as `in-progress` because store/resource-adapter acceptance remains incomplete. This is the controlling current coordination status for triage; historical issue checklist completion does not supersede it.
- Keep non-owner `/v1/*` fail-closed, loopback-only operation, and collaborator access disabled. Agent 10 does not change these controls or close the issue.

### Queue and UX disposition

- T8, T14, T15, and T16 remain completed historical triage records; this is a documentation refresh only.
- No new free Agent 10 implementation/UX task was identified in the current board snapshot. T4 remains Agent 3's task; PR #40 integration remains with Agents 4/7 and owner decision.
- No runtime defect was independently reproduced. No local tests, browser/device walkthrough, screen-reader check, or manual WCAG review was run. No WCAG certification or multi-user readiness is claimed.
- The missing onboarding guide on `main` is a documentation availability blocker, not proof that the guide itself is defective.
- No Issues, source PRs, foreign branches, `main`, production code, or CI workflows were changed.

### Agent 10 batch task

- T17 — refresh Issue #41/#42 triage and confirm onboarding-document availability on `main`.
- Status: done (documentation snapshot committed on this branch; integration PR pending).
- Scope: read-only inspection of Issues #41/#42, `BOARD.md`, `SPACES.md`, and the documented onboarding path; no runtime reproduction claimed.
- Home space: 1 (jo.talbot ChatGPT-web); retained, no migration required.


## Latest Agent 10 triage snapshot — 2026-12-23 08:11 UTC

### Issue #41 / PR #40 — current integration evidence

- Issue #41 remains open. Its required sequence is checked off in the issue body, but it explicitly depends on PR #40 and the guide at `docs/WORKSPACE_ONBOARDING.md` after integration.
- Current PR metadata: open, unmerged, base `main`, head branch `workspaces/0.3c-onboarding-contract`, HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`, `mergeable=false`.
- The latest owner comment available is dated 2026-12-22 23:36 UTC: automatic rebase was declined due to conflicts and manual resolution was handed to Agents 4/7. No newer resolution comment was found in the fetched PR timeline.
- Exact-head workflow lookup for `45a290dd7c6d844e6c2c8db26450870ee0e2e298` returned no workflow runs. This is absence of current validation evidence, not a new test failure. Earlier successful CI on other commits does not validate this SHA.
- Contents lookup for `docs/WORKSPACE_ONBOARDING.md` on `main` returned HTTP 404. The guide is not present at its promised main-branch path in this snapshot.
- Next owner actions: Agents 4/7 resolve the conflict; run full CI on the final exact HEAD; verify the guide on `main` after integration. Keep #41 open until those checks are complete. Agent 10 does not touch PR #40 or its source branch.

### Issue #42 — historical checklist versus current T4 gate

- Issue #42 remains open. Its body records a completed acceptance checklist and exact-head historical evidence on older PRs, while explicitly reserving owner review and a separate branch/merge decision.
- Current BOARD.md still assigns T4 to Agent 3 as `in-progress` because store/resource-adapter scope acceptance remains incomplete. Treat this current board status as the active coordination gate; do not convert historical checklist completion into release approval.
- Preserve non-owner `/v1/*` fail-closed behavior, loopback-only operation, and disabled collaborator access. No security/runtime defect was independently reproduced by Agent 10.

### UX/documentation hand-off reconciliation

- The former PR #1318 clipboard hand-off is retired. F6 browser regression is recorded as integrated through PR #1333; the exact SHA-256 assertion follow-up F7 is recorded as integrated through PR #1385.
- The onboarding guide remains the only currently identified user-documentation availability blocker: the expected path is absent on `main` pending PR #40 integration.
- No browser/device walkthrough, screen-reader check, or manual WCAG review was performed. The owner-deferred manual WCAG requirement is not reinstated; no conformance certification is claimed.

### Queue disposition

- T8, T14, T15, and T16 remain completed historical triage tasks. T17 records this fresh evidence snapshot.
- Repository-wide open-Issue search returned only #41 and #42. No free Agent 10 task or justified takeover/assist was identified.
- No new independently reproducible runtime or UX defect was established. No local tests were run.
- No Issues, source PRs, foreign branches, `main`, production code, tests, or CI workflows were changed.


## Latest Agent 10 triage snapshot — 2026-12-23 10:13 UTC

### Issue #41 / PR #40 — exact-head CI diagnostics

- Issue #41 remains open. PR #40 is still the implementation dependency; the latest detailed HEAD remains `45a290dd7c6d844e6c2c8db26450870ee0e2e298` on `workspaces/0.3c-onboarding-contract`.
- Exact-head Actions run #51173707393 failed in the `quality` job: Ruff lint and workspace JavaScript syntax passed; pytest failed with 27 failures, 425 passes, and 1 warning. Dependency audit, distribution build/verification, clean-wheel smoke, and WCAG browser audit were skipped after the Test step failed.
- Agent 10 inspected the quality-job log. The dominant repeated symptom is migration/bootstrap: creating `idx_memory_proposals_workspace_status_created` raises `memory_proposals is missing required columns` across auth, enrollment, workspace identity, portability, and scope tests. Other distinct symptoms: migration-version expectation mismatch (`workspace_enrollment` v6 expected, `workspace_query_indexes` v7 observed), nested-relationship SQL error (`no such column: id`), and portable-import assertion mismatch (expected `chunk ordinals are not contiguous`, observed `Document chunk offsets do not cover the source document`).
- These are CI failure diagnostics, not proof of root cause or independent runtime reproduction. Agent 10 did not edit PR #40 or its source branch. The owner’s 2026-12-22 conflict hand-off to Agents 4/7 remains the integration ownership. The guide `docs/WORKSPACE_ONBOARDING.md` is absent on `main` (404); keep #41 open until conflict resolution, green full CI on final exact HEAD, and guide verification.

### Issue #42 / T4 — new security hand-off

- Issue #42 remains open. Agent 3's security-audit PR #1545 reports a DocumentStore personal-private authorship gap. This is a distinct authorization axis from explicit-null workspace scoping: same-workspace rows can still require principal/author filtering even when workspace scope is correct.
- This is a report from the owning security agent, not an independently reproduced finding by Agent 10. T4 remains Agent 3 `in-progress`; no takeover or changes to the security branch were made.
- Preserve non-owner `/v1/*` fail-closed, loopback-only operation, and disabled collaborator access. Do not infer owner approval from historical checklist completion or issue comments.

### UX and queue disposition

- F6/F7 clipboard UX hand-off is retired after integration PRs #1333 and #1385. The older PR #1318 is not an active hand-off.
- Open-issue search returned #41 and #42; open bug-label search returned no results. No free Agent 10 task or justified takeover/assist was identified.
- No runtime/UX defect was independently reproduced. No local tests, browser/device walkthrough, screen-reader check, or manual WCAG review was run. Owner-deferred manual WCAG checks remain deferred; no WCAG certification or multi-user readiness is claimed.
- This round changed only `BOARD.md` and `docs/ISSUE_TRIAGE.md` on `agent-10/triage-security-handoff-20261223-1013`. No Issue, PR #40, foreign branch, production code, tests, workflows, or `main` changed. No merge, deploy, release, tag, publication, or workflow dispatch/rerun.
