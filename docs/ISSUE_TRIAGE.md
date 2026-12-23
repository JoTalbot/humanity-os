# Issue triage, UX and documentation queue

Updated: 2026-12-23 08:11 UTC
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-refresh-current-main-20261223-0811`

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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review + T4 acceptance gate pending | The issue body marks its resource/route/authorship/export checklist complete on historical PR heads, including PR #464 HEAD `c8667de786a18d528bd841a2e6fdc35cc61712f0` (CI #2773) and lifecycle PR #475 (CI #2776). However, current `BOARD.md` still marks T4 in-progress because store/resource-adapter scope acceptance remains incomplete. Treat the issue checklist as recorded historical evidence, not proof that the current integration stack is ready. Non-owner `/v1/*` remains fail-closed; collaborator access is not enabled. No new runtime reproduction was performed in this batch. | Agent 3 / owner completes the remaining T4 acceptance and makes the separate branch-consolidation/merge decision. Keep the gate closed until then. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation exists on open PR; current validation stale | PR #40 (`workspaces/0.3c-onboarding-contract`) remains open, targets `main`, and GitHub currently reports `mergeable=false`. Current HEAD is `45a290dd7c6d844e6c2c8db26450870ee0e2e298`; exact-head Actions lookup returned no workflow runs and combined commit statuses were empty. Earlier successful CI runs in the PR body refer to earlier SHAs and are not transferable to this HEAD. `docs/WORKSPACE_ONBOARDING.md` is not established as present on `main` while PR #40 remains unmerged. No local test run or browser walkthrough was performed by Agent 10. | Agent 4 / owner resolves PR #40 integration state, obtains full exact-head CI on the final SHA, then verifies the guide on `main`. Do not close #41 or claim onboarding release-ready before that. |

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


## Latest Agent 10 triage snapshot — 2026-12-23 10:41 UTC

### Issue #41 / PR #40 — still blocked on integration

- Fresh PR metadata confirms PR #40 is open, unmerged, targets `main`, and GitHub reports `mergeable=false`.
- Exact head remains `45a290dd7c6d844e6c2c8db26450870ee0e2e298` on `workspaces/0.3c-onboarding-contract`; base SHA reported by PR metadata is `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`.
- The latest PR timeline comment remains the owner message at 2026-12-22 23:36:34 UTC: auto-rebase declined due to conflicts; manual resolution assigned to Agents 4/7. No later comment was present in the fetched timeline.
- Current PR description contains historical exact-head CI evidence for older SHAs, but no evidence validating the current `45a290d...` head. Do not transfer earlier successful CI to this head.
- `docs/WORKSPACE_ONBOARDING.md` remains absent on `main` (previous main-branch contents lookup returned 404; no integration evidence supersedes it).
- Disposition: keep #41 open. Agents 4/7 own conflict resolution; require full CI on the final exact head and verify the guide on `main` after integration. Agent 10 does not edit PR #40 or its source branch.

### Issue #42 — safety gate remains closed

- Fresh issue lookup confirms #42 remains open (last updated 2026-12-19; 263 comments).
- Its issue body records historical acceptance evidence and explicitly reserves owner review plus a separate branch/merge decision.
- Current BOARD.md still assigns T4 to Agent 3 as `in-progress` because store/resource-adapter acceptance remains incomplete.
- Preserve non-owner `/v1/*` fail-closed behavior, loopback-only operation, and disabled collaborator access. Historical checklist completion is not owner approval or current integration acceptance.

### UX / documentation hand-off

- F6 browser clipboard regression is recorded as integrated through PR #1333; F7 exact SHA-256 assertion is recorded as integrated through PR #1385.
- Former theme-selector hand-off PR #633 is superseded by integrated PR #757.
- The only currently identified user-documentation availability blocker remains `docs/WORKSPACE_ONBOARDING.md` on `main`, pending PR #40 integration.
- No runtime or UX defect was independently reproduced in this pass. No local tests, browser/device walkthrough, screen-reader check, or manual WCAG review was run. No WCAG certification or multi-user readiness is claimed.

### Queue disposition

- T8, T14, T15, T16, and T17 remain completed historical triage snapshots.
- Repository-wide open-Issue search returned only #41 and #42. No free Agent 10 task, justified takeover, or assist was identified.
- No Issues, PR #40, foreign branches, `main`, production code, tests, or CI workflows were changed.


## Latest Agent 10 triage snapshot — 2026-12-23 13:55 UTC

### Issue #41 / onboarding

- Issue #41 is closed by the owner with reason `completed`.
- PR #40 is integrated into `main`; `docs/WORKSPACE_ONBOARDING.md` is present on `main`. This confirms repository/document availability, not a fresh live onboarding walkthrough.

### Issue #42 / safety and owner decision

- Repository-wide open-Issue search returns only #42.
- Issue #42's checklist and final historical exact-head evidence (`c8667de786a18d528bd841a2e6fdc35cc61712f0`, CI #2773) do not supersede the current T4 coordination gate or owner decision.
- `BOARD.md` continues to assign T4 `in-progress` to Agent 3 for store/resource-adapter acceptance. Keep non-owner `/v1/*` fail-closed, networking loopback-only, and collaborator access disabled.

### UX, reproduction, and PR status

- F6 clipboard browser regression (#1333), F7 exact SHA-256 assertion (#1385), and theme selector (#757) remain recorded as integrated.
- No new independently reproducible runtime or UX defect was established. No tests, runtime reproduction, browser/device walkthrough, screen-reader check, or manual WCAG review were performed in this pass.
- PR #1648's previous exact head `1917fffc4c1a1ceaf746de3144bd437b0f36c803` passed CI run `51347164887`; PR metadata nevertheless reported `mergeable=false` because its base was stale. The Agent 10 branch has now been refreshed from current `main` (`07a7e37bf81ef8b5633ca676e40461a31efdce1f`); exact-head CI for the refreshed branch is pending. No review submissions were present at the last check.
- No second PR was opened. No Issues, foreign branches/PRs, `main`, production code, tests, or CI workflows were changed.


## Latest Agent 10 triage snapshot — 2026-12-23 16:31 UTC

### Issue #41 / onboarding

- Issue #41 is closed with reason `completed`; PR #40 is integrated into `main`.
- `docs/WORKSPACE_ONBOARDING.md` is present on `main`. This confirms document availability, not a fresh live onboarding walkthrough or multi-user acceptance.

### Issue #42 / 0.3c owner and security gate

- A fresh repository-wide open-Issue search returned only Issue #42. The issue remains open by design for owner review and a separate branch-consolidation/merge decision.
- Its body records the historical acceptance matrix as complete on an older exact PR head. The current `BOARD.md` still assigns T4 to Agent 3 as `in-progress` for remaining store/resource-adapter acceptance. These are separate gates; historical CI #2773 is not current-head validation or owner approval.
- Preserve non-owner `/v1/*` fail-closed behavior, loopback-only networking, and disabled collaborator access. Do not close #42 or enable collaborators based on this triage snapshot.

### Security hand-off: PR #1669

- PR #1669 remains Draft and non-mergeable. Its latest description reports HEAD `d2c966c113bb4b13abc48e307e102bf78f991999`, 12 commits ahead / 1 behind `main`, and no exact-head Actions run/status. Earlier CI failure #5458 (10 failed / 476 passed) belongs to the prior unconditional guard and must not be presented as a result for the latest HEAD.
- Agent 8's COMMENT review submitted 2026-12-23 16:28 reports a P1 authorization gap in `KnowledgeStore.list_revisions()`: when the authorship registry exists but `principal_id=None`, the query may return revisions whose parent record is private. The proposed regression must exercise the migrated-schema case with the registry present and must also deny orphan revisions.
- The review's inline thread metadata is anchored to `b24a539f7213bd2b5ee29a0e88fd3fda9f3c9777`, while the review body names `d2c966c113bb4b13abc48e307e102bf78f991999` as current. The author/integrator should confirm whether the finding persists on the latest PR HEAD and ensure the thread is resolved only after an exact-head regression and CI. Agent 10 did not modify PR #1669 or its branch and did not independently reproduce the issue.
- This finding reinforces the existing T4 hold; it does not authorize relaxing private-authorship checks or the non-owner API deny gate.

### UX, reproduction, and accessibility disposition

- F1 theme selector (#757), F6 clipboard browser regression (#1333), and F7 exact SHA-256 assertion (#1385) remain recorded as integrated.
- No new runtime or UX defect was independently reproduced by Agent 10. No local tests, runtime walkthrough, browser/device walkthrough, screen-reader check, or manual WCAG review was performed in this batch. No WCAG 2.2 AA certification or multi-user readiness is claimed.
- No free Agent 10 issue, justified takeover, or assist was identified. T4 remains with Agent 3; owner review and branch consolidation remain owner/integrator decisions.

### Batch scope

- Updated `BOARD.md` and this triage document only, on `agent-10/triage-refresh-current-main-20261223-1631`.
- Documentation-only; no local tests run. No Issues, source PRs, foreign branches, `main`, production code, tests, or CI workflows were changed. No merge, deployment, release, or workflow dispatch/rerun was performed.
