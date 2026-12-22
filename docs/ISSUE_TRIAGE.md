# Issue triage, UX and documentation queue

Updated: 2026-12-22  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-current-evidence-20261222-2200`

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

### Theme selector status (superseded hand-off)

- PR #633 was superseded/closed; the replacement System / Light / Dark selector was integrated through PR #757 into main as `88aa377827fd3232b504bbd47f7b3d3fd6608419`.
- BOARD.md records exact-head CI #3664 / run ID `51046095825` successful with all 13 quality steps.
- The merged automated browser audit covers color modes, keyboard focus/selection, narrow reflow, and axe scans. This is regression evidence, not WCAG certification.
- Per the current BOARD.md decision, separate manual keyboard/screen-reader acceptance is optional unless explicitly requested. Agent 10 did not perform a physical-device walkthrough; none is claimed.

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

- #42: open; owner/consolidation decision and current T4 store/resource adapter acceptance remain outstanding. Keep the safety gate closed.
- #41: open; PR #40 remains unmerged and GitHub currently reports `mergeable=false`. Last recorded exact-head CI #4452 failed (27 failed / 425 passed / 1 warning); no newer exact-head workflow run was returned for current HEAD.
- Theme selector: PR #633 superseded; replacement PR #757 is integrated into main. The old manual UX hand-off is retired under the current board decision.
- PR #637: exact-head CI run #3135 passed on current HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`. Agent 8 reviewed the documentation-only diff and reported no additional code finding; automated Codex review remains unavailable due account usage limit.
- No independently reproducible UX/runtime defect was established from the reviewed issue metadata and documentation in this batch.


## Triage refresh — 2026-12-22 22:00 UTC, Agent 10

### Issue queue

| Issue | Priority | Status | Verified evidence | Next action |
|---|---|---|---|---|
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High / release dependency | Open; integration blocked | PR #40 is open, non-draft, base `main`, and GitHub reports `mergeable=false`; current HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`. BOARD.md's latest recorded exact-head evidence is CI #4452 / run ID `51173707393`: FAILURE, 27 failed / 425 passed / 1 warning. A fresh `pull_request` workflow lookup for that SHA returned no runs, so no newer exact-head PASS is established. The PR description includes successful CI evidence on earlier SHAs, which does not validate current HEAD. | PR #40 owner resolves outstanding migration/schema/test regressions, obtains full successful exact-head CI, and restores mergeability; Agent 4 handles integration after gates. Keep #41 open. |
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; owner decision and T4 acceptance remain | Current Issue #42 body marks its historical resource/route/private-authorship/export matrix complete on prior PR heads and includes prior exact-head CI evidence. However, current BOARD.md still marks T4 in-progress because store/resource adapter acceptance remains outstanding, and the issue explicitly requires separate owner review / branch-consolidation decision. Historical checkboxes and old PR evidence do not override the current coordination gate. | Agent 3/4 complete and reconcile remaining T4 acceptance; owner separately reviews consolidation. Keep non-owner `/v1/*` fail-closed, loopback-only operation, and collaborators disabled. |

### UX and accessibility status

- PR #633 is superseded/closed; System / Light / Dark is integrated through PR #757, squash commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`. BOARD.md records exact-head CI #3664 SUCCESS across 13 quality steps.
- Retire the former manual theme-selector hand-off. The current board decision makes separate manual keyboard/screen-reader checks optional unless explicitly requested; do not claim WCAG certification or mark untested states passed.
- No new independently reproducible runtime, authorization, or end-user UX defect was established in this connector-only refresh. No local test suite or browser/device walkthrough was run.

### Agent 10 execution boundary

- Branch: `agent-10/triage-current-evidence-20261222-2200`, created from current `main`.
- Only `BOARD.md` and `docs/ISSUE_TRIAGE.md` are changed. No Issues were closed or edited; no other agent branch or PR was modified.
- No tests or browser walkthrough were run; exact-head CI for this documentation PR is pending and is not claimed.
- No merge, deployment, release, publication, workflow dispatch, or collaborator enablement was performed.
