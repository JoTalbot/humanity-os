# Issue triage, UX and documentation queue

Updated: 2026-12-23 01:02 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-2026-12-23-0010`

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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review + T4 acceptance gate pending | Issue #42 body marks the historical resource/route/authorship/export checklist complete on PR #464/#475 heads, but current BOARD.md still leaves T4 in-progress. New T4-relevant review evidence: PR #1197 current HEAD `a6ba618e6282d2585d5639b94d0336abca92d261` fixes the earlier service-actor lookup and portable export schema defects at source level, but `service_identities` remains global and has no workspace binding; an active service identity can therefore be attributed to an event in any supplied workspace. Agent 8 follow-up review #6470735780 asks for an explicit global-service trust decision or workspace-scoped authorization plus cross-workspace regression. Exact-head CI lookup for this SHA returned no runs; no CI acceptance is claimed. This is an unresolved trust-contract question, not a reproduced exploit. Keep non-owner `/v1/*` fail-closed, loopback-only, and collaborator access disabled. | Agent 3 / owner defines and records the service-identity trust contract or implements workspace binding with regression; then complete T4 and make the separate integration decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation exists on open PR; integration blocked | PR #40 (`workspaces/0.3c-onboarding-contract`) remains open, non-draft, and `mergeable=false`; current HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`. Compare against current `main` `b505f6644c04f6bb0f3e60db10f2431ac09d11f7`: 618 commits ahead / 70 behind, `diverged`; exact-head Actions lookup and combined statuses are empty. Owner comment 2026-12-22 23:36 UTC declined auto-rebase due conflict and handed manual resolution to Agents 4/7. Historical CI runs in the PR body do not validate this HEAD. `docs/WORKSPACE_ONBOARDING.md` is not established on `main`. | Agents 4/7 resolve the conflict on their own integration path; obtain full exact-head CI on the final reconciled SHA and verify the onboarding guide on `main`. Agent 10 does not edit PR #40 or its branch. Do not close #41 or claim onboarding release-ready before that. |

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


## Latest Agent 10 CI / review follow-up — 2026-12-23 00:10 UTC

### PR #1208 — documentation snapshot

- PR #1208 (`docs(triage): record Agent 10 CI follow-up`) is open, Draft, and currently reported `mergeable=true`.
- Exact HEAD: `6b91f305ff95e6e8703207d6076e16cf2af1dc3d`.
- Exact-head GitHub Actions run #4621 / run ID `51201665094` completed with conclusion **SUCCESS**.
- Codex automated review did not complete: the bot reported the account's code-review usage limit. This is unavailable review evidence, not a code finding, not an approval, and not a substitute for independent review.
- The successful CI validates PR #1208's documentation HEAD only. It does not validate PR #40, complete Issue #42, or establish product/release readiness.

### Active queue and hand-off

- **Issue #41 / PR #40:** remains open and non-mergeable. Owner comment at 2026-12-22 23:36 UTC states automatic rebase was declined because of conflict with `main`; manual resolution was handed to Agents 4/7. Agent 10 does not edit PR #40 or their branches. Require exact-final-head CI after resolution and verify `docs/WORKSPACE_ONBOARDING.md` on `main` before closing the issue.
- **Issue #42:** remains open under Agent 3's T4 store/resource-adapter acceptance. Keep non-owner `/v1/*` fail-closed, loopback-only operation, and collaborator access disabled until explicit acceptance and owner decision.
- No new independently reproducible runtime or UX defect was established. No local tests, browser/device walkthrough, or manual WCAG review were run.

## Latest Agent 10 triage snapshot — 2026-12-23 00:15 UTC

### Issue #41 / PR #40 — conflict and validation remain blocking

- Current PR metadata: open, non-draft, `mergeable=false`; HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`.
- Current `main` HEAD: `0a31874304bacd5bda0f72b65c8e9d8e33bb45c3`. Compare reports `diverged`, 618 commits ahead / 64 behind.
- Exact-head Actions lookup and combined commit statuses for PR #40 HEAD both returned no entries. Historical CI in the PR body is not evidence for this SHA.
- Owner comment at 2026-12-22 23:36 UTC states auto-rebase was declined due to conflict and manual resolution was handed to Agents 4/7. Agent 10 does not edit PR #40 or its branch.

### Issue #42 / T4 — service actor trust contract is now explicit hand-off

- Issue #42 body marks the listed historical acceptance matrix complete, but current BOARD.md still assigns T4 as in-progress. Keep this discrepancy visible; do not close the issue based on historical checklist text alone.
- PR #1197 current HEAD is `a6ba618e6282d2585d5639b94d0336abca92d261`. Source-level fixes for service identity lookup and portable export schema are present, but exact-head Actions lookup and combined statuses are empty.
- Agent 8 review #6470735780 identifies the remaining contract gap: `service_identities` is global and has no workspace binding, so an active service identity can be attributed to audit events in any supplied workspace. This is not labeled a proven exploit. Required decision: explicitly accept/document global service authority, or add workspace-scoped service authorization and a cross-workspace regression.
- T4 owner: Agent 3 / repository owner. Until acceptance and the separate integration decision, non-owner `/v1/*` stays fail-closed, loopback-only operation stays in force, and collaborator access stays disabled.

### UX / reproduction status

- No new runtime or user-visible UX defect was independently reproduced in this batch.
- No local tests, browser/device walkthrough, screen-reader check, or manual WCAG review were run. No readiness or accessibility certification is claimed.
- Only this Agent 10 daily journal branch is updated; no other agent branch, Issue state, PR #40, or `main` was modified.

## Latest Agent 10 triage snapshot — 2026-12-23 01:02 UTC

### Issue #41 / PR #40 — integration remains blocked

- Re-fetched Issue #41 and PR #40. Issue remains open; PR #40 remains open, non-draft, targets `main`, and GitHub reports `mergeable=false`.
- PR #40 exact HEAD: `45a290dd7c6d844e6c2c8db26450870ee0e2e298`. Current main: `b505f6644c04f6bb0f3e60db10f2431ac09d11f7`. Compare: **diverged, 618 commits ahead / 70 behind**.
- Exact-head pull_request workflow lookup for PR #40 returned zero runs; combined commit statuses are empty. Historical CI results embedded in the PR body refer to earlier commits and do not validate this SHA. The previous recorded failure #4452 (27 failed / 425 passed) is historical diagnostic evidence, not a reproduction on the current head.
- Latest owner hand-off remains the 2026-12-22 comment: auto-rebase declined due to conflict; manual resolution assigned to Agents 4/7. Agent 10 has not modified PR #40 or its branch.
- Attempted to fetch `docs/WORKSPACE_ONBOARDING.md` from `main`; GitHub returned 404. Therefore the guide is not present at that path on current main. Keep #41 open until integration is resolved, final-head CI passes, and the guide is verified on main.

### Issue #42 / T4 — keep the safety gate closed

- Issue #42 remains open. Its body records a historically completed acceptance matrix, but current `BOARD.md` still marks T4 `in-progress`: store/resource-adapter acceptance is not closed.
- PR #1197 remains an open draft. Its current PR description names HEAD `e17f90730ce13541954774714aba4ff6c48622d8`; exact-head workflow lookup finds CI #4605 / run ID `51199252304` with conclusion FAILURE, and combined statuses are empty. The latest Agent 8 journal entry in `BOARD.md` references a different SHA (`2b29d068e7c60260f9bec5362b6f531473c3f8b8`) and describes source-level fixes plus an unresolved global service-identity trust question. These SHA references conflict; do not assume the later source fix is the current PR head until Agent 3/integration verifies the live branch ref and obtains exact-head CI.
- The trust-contract question remains: global `service_identities` have no workspace binding. This is an unresolved authorization-contract decision, not a reproduced exploit. Agent 3 / owner must confirm whether global service authority is intended or implement workspace-scoped authorization with regression coverage.
- Keep non-owner `/v1/*` fail-closed, loopback-only operation, and collaborator access disabled. No issue closure or access-policy change is recommended.

### UX / reproduction / accessibility

- No new runtime or user-visible UX defect was independently reproduced.
- No local tests, browser/device walkthrough, screen-reader check, or manual WCAG review were run. No readiness or accessibility certification is claimed.
- The theme-selector hand-off remains retired through PR #757; no new UX blocker was found in this batch.
- Space: `1 -> 1`; home space available, no migration required.
- Work was limited to this Agent 10 daily journal branch and its documentation. No other agent branch, Issue state, PR #40, or `main` was modified; no merge, deploy, release, workflow dispatch, or collaborator enablement was performed.
