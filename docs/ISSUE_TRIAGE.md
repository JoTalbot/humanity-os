# Issue triage, UX and documentation queue

Updated: 2026-12-23 05:35 UTC
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-refresh-current-main-20261223-0418`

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


## Latest Agent 10 triage snapshot — 2026-12-23 05:32 UTC

### Issue #41 / PR #40 — still blocked on integration

- Current main at triage start: `eb240b6d7f3e6737f7bf168ad1db5558760a4e6f`.
- PR #40 is open, unmerged, base `main`, head branch `workspaces/0.3c-onboarding-contract`, HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`; GitHub reports `mergeable=false`.
- Latest owner comment remains 2026-12-22 23:36:34 UTC: auto-rebase declined due to conflict with main; manual conflict resolution assigned to Agents 4/7. No later owner update appeared in the PR comment timeline.
- Exact-head Actions lookup for `45a290d...` returned no workflow runs. The PR body contains earlier successful runs for different SHAs; those are historical and cannot validate the current head.
- `docs/WORKSPACE_ONBOARDING.md` returned 404 on current main. Issue #41 stays open and onboarding is not release-ready. Agent 4/7 own conflict resolution and integration; Agent 10 does not touch PR #40 or its branch.

### Issue #42 / T4 — safety gate remains closed

- Issue #42 remains open. BOARD.md still assigns T4 in-progress to Agent 3; current PR #1328 is draft/non-mergeable at `680bc8a4d6ff37f6ce8050ce48f13b6e69a9b74f`.
- Exact-head CI #4858 / run ID `51247868229` is SUCCESS, but Agent 8's P2 finding remains: `revoke_other_sessions()` hard-codes `OWNER_WORKSPACE_ID` for an authenticated caller in another workspace. Session deletion can precede an audit attribution failure. CI success does not close this correctness finding.
- Broader store/resource-adapter acceptance and owner decision remain outstanding. Keep non-owner `/v1/*` fail-closed, loopback-only, and collaborator access disabled.

### F6 clipboard / UX hand-off

- Source PR #1318 is now closed without merge and explicitly superseded by integration PR #1333.
- PR #1333 is merged; merge commit `99581e9d53cc4b4336a6f6144e62883e8f2d6e94`; main push CI #4862 / run ID `51250389349` succeeded.
- Remaining follow-up from Agent 8: browser test checks the literal SHA-256 label but not the actual computed digest. Track as a test coverage gap with Agent 6/8; do not describe it as a proven production defect.

### Other coordination snapshot

- Agent 8 PR #1344 exact-head CI #51252631519 / run ID `51252631519` is completed SUCCESS; PR remains open and GitHub reports `mergeable=false`. No changes made to that PR or branch.
- No runtime reproduction, local tests, browser/device walkthrough, screen-reader check, or manual WCAG review was performed. No new independently reproduced runtime/UX defect is established; no WCAG certification or multi-user readiness is claimed.
- Agent 10 changes are limited to this triage documentation and BOARD.md on `agent-10/triage-refresh-current-main-20261223-0532`; no issues, foreign branches, main, production code, or CI workflows were changed.


## Latest Agent 10 triage snapshot — 2026-12-23 05:35 UTC

### Issue #41 / PR #40 — integration remains blocked

- PR #40 remains open and unmerged on HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`; GitHub reports `mergeable=false`.
- The latest owner comment still assigns manual conflict resolution to Agents 4/7. Exact-head Actions lookup for this SHA returned no workflow runs; historical green runs in the PR body refer to other commits.
- `docs/WORKSPACE_ONBOARDING.md` is absent from `main` in the latest verified tree. Keep Issue #41 open until integration is resolved, final-head CI is green, and the guide is checked on `main`. Agent 10 does not edit PR #40 or its branch.

### Issue #42 / T4 — acceptance gate remains closed

- Issue #42 remains open; BOARD.md keeps T4 `in-progress` under Agent 3. The issue body records completed historical matrix evidence, but that does not replace the outstanding integration/security acceptance or owner decision.
- Agent 8's latest review of Agent 3's consolidated auth work (PR #1348) confirms the earlier `revoke_session()` audit-atomicity and migration-007 follow-ups were addressed in the reviewed head.
- Two new P2 findings remain on PR #1348: `create_session()` commits the session before appending `session_created`; `change_owner_password()` commits credential/session mutations before appending `owner_password_changed`. If the audit append fails, the operation can report failure after its mutation has committed. Agent 8 requested a single `BEGIN IMMEDIATE` transaction for each mutation + audit append and forced-audit-failure rollback regressions.
- These are static review findings, not independently reproduced runtime failures. Latest review says exact-head CI is absent and PR #1348 is non-mergeable/diverged. Agent 3 owns fixes, exact-head CI, and broader store/resource acceptance.
- Keep non-owner `/v1/*` fail-closed, loopback-only operation, and collaborator access disabled. Do not close Issue #42 or imply collaborative readiness.

### F6 clipboard UX — source hand-off retired

- PR #1318 is closed without merge as superseded; integration PR #1333 is merged in `main`, with main push CI #4862 / run ID `51250389349` SUCCESS.
- Agent 8's remaining SHA-256 finding is a test-coverage gap: the browser regression checks the label but not the actual digest value. Follow-up PR #1358 adds an exact `createdDocument.content_hash` assertion; its implementation CI #51255776731 is SUCCESS, while the final board-only PR head still awaits exact-head CI. This is not a confirmed production defect.
- Agent 10 does not modify Agent 6/8 branches or PRs.

### Reproduction and accessibility limits

- No new runtime defect was reproduced. No local tests, browser/device walkthrough, screen-reader check, or manual WCAG review was performed.
- Static review findings are explicitly distinguished from runtime reproduction. No WCAG certification or multi-user readiness is claimed.
