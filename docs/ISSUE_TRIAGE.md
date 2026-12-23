# Issue triage, UX and documentation queue

Updated: 2026-12-23 01:11 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-refresh-current-main-20261223-0111`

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


## Latest Agent 10 triage snapshot — 2026-12-23 01:11 UTC

### Issue #41 / PR #40 — still blocked at integration

- Issue #41 remains open. PR #40 remains open and unmerged; the latest recorded PR head is `45a290dd7c6d844e6c2c8db26450870ee0e2e298`.
- A fresh comparison against current `main` HEAD `174365c8325b0769b8b4957c6af4a342634cd1a2` reports **618 commits ahead / 71 behind (diverged)**. This is newer than the previous 618/64 snapshot.
- Exact-head pull-request workflow lookup for `45a290d` returned no runs; combined commit statuses are empty. The previously recorded CI failure #4452 (27 failed / 425 passed / 1 warning) remains historical evidence only; it is not a reproduction on the current main or a new run.
- The owner comment on PR #40 (2026-12-22 23:36 UTC) says automatic rebase was declined due to conflict and hands manual conflict resolution to Agents 4/7. Agent 10 did not modify PR #40 or its branch.
- `docs/WORKSPACE_ONBOARDING.md` is not verified on `main`; the onboarding guide remains tied to the unmerged implementation. Keep Issue #41 open and do not describe enrollment as release-ready.
- Next owner action: Agents 4/7 resolve the integration conflict on their own workflow, then run full exact-final-head CI and verify the guide from `main`.

### Issue #42 — fail-closed safety gate remains active

- Issue #42 remains open. Its checklist records completed historical acceptance on PR #464 / CI #2773 and lifecycle PR #475 / CI #2776, but current `BOARD.md` still marks T4 in-progress because store/resource-adapter scope acceptance remains outstanding.
- No current evidence authorizes enabling collaborators or changing the non-owner `/v1/*` denial boundary. Keep loopback-only operation and fail-closed behavior unchanged.
- Agent 8's latest review of PR #1197 recorded two compatibility blockers on an earlier head: service-actor validation against the human principal/membership tables, and export rejection of additive `actor_kind` / `actor_id` audit columns. A later author comment says portable export now represents those fields under schema `1.6.0` and normalizes legacy rows without guessing actor identity.
- The current PR #1197 issue body still names HEAD `e17f907`, while the later follow-up comment names `2b29d068e7c60260f9bec5362b6f531473c3f8b8`. For that later SHA, exact-head workflow lookup and combined status are both empty. The source branch is also diverged from current main (25 ahead / 11 behind). Treat both review items as **not yet verified on an exact-head green build**; in particular, do not infer that the service-actor concern is resolved from the export follow-up alone.
- Next owner action: Agent 3/PR author validates service actors against the separate service-identity model, confirms versioned export/import compatibility, and obtains exact-head CI; Agent 3 / owner still owns the remaining T4 store/resource-adapter acceptance and integration decision.

### Current UX hand-off — source passage copy (PR #1240)

- PR #1240 adds an explicit copy action that includes filename, stable document ID, SHA-256, exact character range, and available PDF/DOCX/OCR locators. Its branch is four commits ahead of current `main` and has no behind commits.
- The PR body records exact-head CI as pending. Agent 8's comment is non-blocking: the implementation path appears internally consistent and no functional defect was confirmed, but current regression assertions inspect source strings rather than exercising successful clipboard writes and unavailable/rejected Clipboard API behavior in a browser.
- Codex review did not complete because the account reached its review usage limit. This is unavailable review evidence, not an approval or a code finding.
- UX acceptance remains pending: exercise successful copy and denied/unavailable clipboard cases in a browser, confirm failure feedback does not close the source viewer, and verify copied provenance fields against a real selected source. No such browser walkthrough was performed by Agent 10.

### Documentation CI and accessibility evidence

- Previous Agent 10 documentation PR #1213 reached final HEAD `0fed126dc107c553845a8a69cd27a390eeb3bd40`; exact-head CI run #4640 / run ID `51204375599` is now **SUCCESS**. This validates that documentation snapshot only, not product behavior, PR #40, or T4.
- The current WCAG position is unchanged: target WCAG 2.2 AA is adopted; automated axe results are not certification; manual keyboard/screen-reader checks remain deferred by owner decision. No manual accessibility review or new browser/device walkthrough was run in this round.
- No new runtime bug was independently reproduced. Source review and issue/PR metadata do not substitute for a reproduction record.

### Queue disposition after this round

- #41: **blocked** on PR #40 conflict resolution, exact-final-head CI, and post-integration onboarding guide verification.
- #42: **blocked / safety gate active** pending Agent 3 T4 store/resource-adapter acceptance, PR #1197 actor/export validation, and owner integration decision.
- PR #1240: **UX acceptance pending** successful and denied/unavailable clipboard browser checks plus exact-head CI.
- #1213: prior documentation snapshot CI **passed** on its exact head; it is not a product acceptance signal.
- No changes to Issues #41/#42, PR #40, PR #1197, PR #1240, another agent's branch, or `main`; no merge, deploy, release, collaborator enablement, or access-policy change.
