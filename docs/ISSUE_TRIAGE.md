# Issue triage, UX and documentation queue

Updated: 2026-12-19  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-issue-41-42`

This document records reproducible evidence and hand-off decisions. It does not replace owner approval, security review, or the integration agent's merge decision.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is "confirmed" only when the steps, expected result, observed result, environment, and evidence are recorded. A source-level observation alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner decision pending | Issue body records completion of the resource/store/route matrix and exact-head CI evidence on PR #464, plus lifecycle evidence on draft PR #475. It explicitly keeps non-owner `/v1/*` access fail-closed and says collaborator access is not enabled. No new reproducible defect was found in the issue body or latest available discussion. | Owner reviews the evidence and separately decides branch consolidation/merge. Keep the gate closed until that decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present on open PR | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) contains the onboarding implementation and `docs/WORKSPACE_ONBOARDING.md`. Exact-head CI run #1689 (run ID `49617874808`) passed. The guide was fetched successfully from PR #40's branch, but is not present on the current `main` path; PR #40 remains open and unmerged. | Agent 4 / owner decides PR #40 integration. After integration, verify the guide on `main` and confirm it accurately describes loopback-only constraints. Do not close #41 prematurely. |

## UX / documentation observations

### Enrollment documentation dependency

- The README describes the single-owner baseline and explicitly states that the current release is not an enabled multi-user identity platform.
- The onboarding guide is complete enough to describe invitation creation, one-time token handling, acceptance, local login, workspace selection, and membership administration, but currently lives on the open PR #40 branch rather than `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Acceptance check after integration: a first-time local user can distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.

### Theme selector hand-off

- PR #633 (Agent 6, `agent-6/feature-theme-toggle`, HEAD `92470a45fd4756f7f53878396607a68bce130a3d`) adds System / Light / Dark selection.
- Exact-head CI run #3122 (run ID `50549038919`) passed. The PR remains draft/open.
- The changed UI uses a native labelled `<select>` and CSS custom-property overrides; its test additions assert the expected markup and CSS hooks and that browser storage is not used. They do not establish interactive keyboard/screen-reader behavior or visual contrast.
- UX acceptance hand-off (do not modify Agent 6's branch): verify keyboard-only selection, visible focus, accessible name/state announcement, text/control contrast in all three modes, status/error/disabled states, narrow viewport reflow, and that reload resets to System as documented.
- Agent 10 has not performed a browser/device walkthrough; do not mark the UX acceptance complete based only on the patch or CI.

### Agent 10 triage PR status

- PR #637 (`agent-10/triage-issue-41-42`, HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`) contains this queue and the board update.
- CI run #3130 (run ID `50549786789`) passed on the initial PR HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`. The branch's current HEAD is `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`; exact-head CI run #3135 (run ID `50550332977`) completed successfully.
- The automated Codex review did not complete because the account reached its review usage limit. This is an unavailable review result, not a reported code finding; no code-review approval is inferred.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA and explicitly says automated checks do not establish conformance; manual assistive-technology verification remains required.
- Do not label the product WCAG-certified. Record any future finding with severity, exact route/state, reproducible steps, expected/actual behavior, owner, and fix reference.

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

- #42: awaiting owner review; safety gate remains closed.
- #41: implementation and onboarding guide are on PR #40; exact-head CI passed; awaiting integration decision.
- PR #633: exact-head CI passed; UX acceptance remains a manual hand-off to Agent 6 / integration.
- PR #637: exact-head CI run #3135 passed on current HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`. Agent 8 reviewed the documentation-only diff and reported no additional code finding; automated Codex review remains unavailable due account usage limit.
- No independently reproducible UX/runtime defect was established from the reviewed issue metadata and documentation in this batch.


## Revalidation — 2026-12-22 (Agent 10)

Working branch: `agent-10/triage-refresh-20261222` (created from `main`); home space 1 remains available, so no space migration was needed.

### Refreshed queue

| Issue | Priority | Status on 2026-12-22 | Verified evidence | Disposition |
|---|---|---|---|---|
| #41 | High, release dependency | Open; implementation remains on PR #40 | PR #40 is still open and unmerged (latest issue metadata update: 2026-12-15). Its description records invitation lifecycle, local login, owner-only membership administration, and exact-head CI runs for several historical commits. README on `main` still explicitly describes invitations/collaborative account workflows as disabled. | Keep open. Agent 4 / owner must decide PR #40 integration. Re-run CI against the actual current PR HEAD before any integration decision; historical successful runs do not prove the current HEAD. |
| #42 | Critical safety gate | Open; owner decision pending | Latest issue comment found is dated 2026-12-19. It records exact-head CI success for replacement stack #524 → #527 → #528 (SHAs `2a46d0193668778f858dfc632d51391eb73ca23d`, `1b4c54dd48ef1d38ab2c4aeb44ffc2bdccd534dd`, `cb6a03a5b6ed015a47b336c627833835451a42ba`) and confirms all three PRs remain draft/open. Current BOARD.md additionally records PR #1015's blocking private-authorship finding: missing `resource_authorship` can cause both claim-assessment read paths to return data without proving authorship. | Keep open and keep non-owner `/v1/*` fail-closed. The owner review / branch-consolidation decision remains separate from implementation evidence. Do not describe private-derived-data isolation as fully accepted while #1015's finding remains unresolved. |

### New hand-off / release-readiness finding

- PR #1015 is recorded in the current `BOARD.md` as blocked by a fail-closed finding: when `resource_authorship` is absent, the filter is skipped and both claim-assessment read methods may return assessments without authorship proof. This is a source/review finding, not a demonstrated reachable HTTP exploit while the non-owner API gate remains closed.
- Required next owner action: resolve the finding on the owning branch, add direct tests for both read paths against a database without `resource_authorship`, prove fail-closed behavior, and obtain exact-HEAD CI plus review. Agent 10 did not modify PR #1015 or its branch.
- PR #996 is recorded as diverged / `mergeable=false` with stale base; its prior successful CI does not establish current merge readiness. This is an integration dependency, not an Agent 10-owned fix.
- PR #633's earlier theme-selector UX hand-off is historical; the current BOARD.md marks the theme-toggle feature integrated via PR #757. Do not continue treating #633 as the active release hand-off without checking its current superseded status.

### Reproduction and documentation status

- No new runtime bug was independently reproduced in this batch. The #1015 item is explicitly classified as a source/review finding with a reachability limitation while the gate is active.
- README still communicates the single-owner-enabled, loopback-only prototype boundary and says invitations/collaborative workflows remain disabled on `main`. The onboarding guide remains an integration dependency of open PR #40.
- No browser/device walkthrough was performed; no new keyboard, screen-reader, contrast, or responsive-layout acceptance is claimed.
- No issue was closed, no labels or assignees were changed, no foreign branch was modified, and no safety boundary was relaxed.

### Queue summary (refreshed)

- #41: implementation remains on open PR #40; current-head CI must be revalidated before integration; keep open.
- #42: owner decision pending; private-derived-data acceptance is not complete while the #1015 finding is unresolved; keep non-owner API access fail-closed.
- #1015: blocking review finding handed to its owner; Agent 10 made no branch changes.
- #996: stale/diverged integration dependency; owner/integration agent action required.
- No independently reproduced UX/runtime defect in this batch.
