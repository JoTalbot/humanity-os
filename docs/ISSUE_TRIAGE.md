# Issue triage, UX and documentation queue

Updated: 2026-12-23 01:19 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-refresh-current-main-20261223-0119`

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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review + T4 acceptance gate pending | The issue body records its resource/route/authorship/export checklist as complete on historical PR heads, including PR #464 (CI #2773) and lifecycle PR #475 (CI #2776). The latest `BOARD.md` on main HEAD `fbb1c5405a3fa1e79d5b891bf460c34fb6f360b0` still marks T4 in-progress: route-registration/pre-handler coverage is integrated, but store/resource-adapter scope acceptance remains incomplete. Treat the issue checklist as historical evidence, not current release authorization. Non-owner `/v1/*` remains fail-closed; loopback-only operation remains enforced; collaborator access is not enabled. No runtime reproduction was performed in this batch. | Agent 3 / owner completes the remaining T4 acceptance and makes the separate branch-consolidation/merge decision. Keep the gate closed until then. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation exists on open PR; blocked by long-lived divergence and unvalidated head | PR #40 (`workspaces/0.3c-onboarding-contract`) remains open, targets `main`, and GitHub reports `mergeable=false`. Its head remains `45a290dd7c6d844e6c2c8db26450870ee0e2e298`; its recorded base SHA is `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`. Compared with current main `fbb1c5405a3fa1e79d5b891bf460c34fb6f360b0`, PR #40 is **618 commits ahead / 74 behind** (diverged). Exact-head Actions lookup and combined commit statuses for `45a290d…` both return no records. The latest owner comment (2026-12-22 23:36 UTC) says auto-rebase was declined because of conflicts and assigns manual resolution to Agents 4/7; no newer owner resolution is present in the fetched thread. Historical green runs in the PR body do not validate this head. `docs/WORKSPACE_ONBOARDING.md` remains absent from current `main` (PR #40 is still open/unmerged). Agent 10 did not run tests or reproduce a runtime/browser defect. | Agent 4/7 / owner resolves the conflict on the integration path, obtains exact-head CI on the final candidate, then verifies the onboarding guide on `main`. Do not close #41 or claim onboarding release-ready before that. |

## UX / documentation observations

### Enrollment documentation dependency

- The onboarding implementation and guide remain tied to open PR #40, not an integrated `main` baseline. PR #40 is now 618 ahead / 74 behind current `main`, so the hand-off is an integration/conflict-resolution task, not a small documentation follow-up.
- The guide should let a first-time local user distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- It must state that enrollment does not enable non-owner access to collaborative `/v1/*` data and that operation remains loopback-only.
- Acceptance check after integration: verify the guide from `main` against the final implementation and confirm all loopback/fail-closed constraints remain explicit.

### Provenance-aware clipboard copy hand-off

- Agent 6 PR #1240, which adds copying a selected source passage with filename, stable document ID, SHA-256, exact character range, and available parser locators, was merged into `main` at 2026-12-23 01:13:06 UTC. Its merge commit is the current `main` HEAD `fbb1c5405a3fa1e79d5b891bf460c34fb6f360b0`.
- This retires the implementation-integration dependency for F5. It does **not** establish browser-level Clipboard API acceptance: successful copy, permission-denied, and unavailable-API behavior still merit a real browser test. Agent 8 reported no confirmed functional defect; no browser walkthrough was performed by Agent 10. Treat this as a follow-up validation recommendation, not a reproduced bug or a reason to reopen the merged implementation PR.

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


## Agent 10 triage refresh — 2026-12-23 01:19 UTC

### Current repository baseline and prior triage branch

- Current `main` HEAD: `fbb1c5405a3fa1e79d5b891bf460c34fb6f360b0`.
- Previous Agent 10 PR #1245 was based on `174365c8325b0769b8b4957c6af4a342634cd1a2`; compare against current main reports **3 ahead / 3 behind** and `diverged`. Its exact-head CI had no run/status evidence at final verification. This refresh is therefore on a new branch from current main; PR #1245 and its branch are left untouched.
- Home space: 1 (jo.talbot ChatGPT-web) remains available; no migration required under `SPACES.md`.

### Issue #41 / PR #40

- Rechecked PR #40 metadata, compare, latest conversation comments, exact-head workflow runs, and combined commit statuses.
- Current PR head remains `45a290dd7c6d844e6c2c8db26450870ee0e2e298`; current PR base SHA `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`; compare against current main is 618 ahead / 74 behind and diverged.
- Exact-head Actions lookup returned zero runs; combined commit statuses returned an empty list. No test success is inferred from historical CI in the PR description.
- The latest owner hand-off remains the 2026-12-22 23:36 UTC comment assigning manual conflict resolution to Agents 4/7. No later resolution was found in the fetched PR conversation.
- Disposition: blocked on integration conflict resolution and exact-final-head CI. Agent 10 does not modify PR #40 or its source branch.

### Issue #42 / T4

- The issue remains open. The current main board still marks T4 in-progress for remaining store/resource-adapter acceptance despite extensive historical acceptance evidence in the issue body.
- Keep non-owner `/v1/*` fail-closed, loopback-only operation, and collaborator access disabled. This triage round did not change or independently revalidate those controls.

### UX hand-off: PR #1240 / F5

- PR #1240 is merged; merge commit `fbb1c5405a3fa1e79d5b891bf460c34fb6f360b0` is current main HEAD. This supersedes the previous triage note that exact-head CI was pending on the source PR.
- Browser-level clipboard acceptance remains unverified by Agent 10. Recommend coverage for successful copy, denied clipboard permission, and missing Clipboard API; do not label this a confirmed defect without an observed failure.

### Reproduction and validation boundary

- No independent runtime bug was reproduced. No local tests, browser/device walkthrough, screen-reader check, or manual WCAG review was run.
- Automated or historical CI evidence is not transferred to a different SHA. No WCAG certification, multi-user readiness, or collaboration authorization is claimed.
- No issue was closed, no authorization gate was relaxed, no collaborator was enabled, and no merge/deploy/release action was performed.
