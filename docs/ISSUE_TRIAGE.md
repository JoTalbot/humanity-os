# Issue triage, UX and documentation queue

Updated: 2026-12-22 15:40 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-current-status-20261222-1540`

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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; safety gate remains closed | Issue #42 still records acceptance evidence from PRs #464/#475. Route-registration and pre-handler denial coverage is now integrated via PR #908 (main commit `de448f627d001a4d2d61641ba0a06de19e0724da`); BOARD.md still tracks remaining store/resource adapter acceptance under T4. Non-owner `/v1/*` remains fail-closed; collaborator access is not enabled. No independently reproduced runtime disclosure was established in this triage. | Continue store/resource acceptance under Agent 3/T4. Keep non-owner data access closed; do not close #42 based only on route-matrix integration. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation on stale/diverged PR | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) contains onboarding implementation and `docs/WORKSPACE_ONBOARDING.md`, but the guide returns 404 on current `main`. Current comparison: 614 commits ahead / 30 behind; GitHub reports `mergeable=false`; 56 files changed (11,462 additions / 491 deletions). Historical exact-head CI run #1689 (run ID `49617874808`) passed on that SHA, but it does not validate a reconciled branch or current main integration. | Agent 4 must plan dependency-aware reconciliation and request fresh exact-head CI after the branch is reconciled. Do not merge or close #41 based on the historical CI. |

## UX / documentation observations

### Enrollment documentation dependency

- The README describes the single-owner baseline and explicitly states that the current release is not an enabled multi-user identity platform.
- The onboarding guide is complete enough to describe invitation creation, one-time token handling, acceptance, local login, workspace selection, and membership administration, but currently lives on the open PR #40 branch rather than `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Acceptance check after integration: a first-time local user can distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.

### Theme selector status

- PR #633 is closed; the System / Light / Dark selector was integrated through PR #757 (squash commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`). Exact-head CI #3664 / run ID `51046095825` passed all 13 quality steps on the integration candidate.
- Rule 11 in BOARD.md cancels mandatory manual acceptance gates. No browser/device or assistive-technology walkthrough is claimed here; untested interaction details remain unverified, but they are not a pending release blocker under the current board rule.
- Do not reopen a duplicate UX hand-off or infer WCAG conformance from automated checks.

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


### Current triage verification — 2026-12-22 15:40 UTC

- Issue search returned two open repository issues: #41 and #42. Their state remains open; no issue was closed or edited in this round.
- PR #40 remains open/non-draft but diverged from main (614 ahead / 30 behind, mergeable=false). Its only observed CI success is historical exact-head run #1689 on `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`; no claim is made that a reconciled HEAD has passed CI.
- PR #853 (`agent-10/triage-rule11-consistency-20261222`) exact-head CI #3814 / run ID `51071210924` passed on `f77fc00940b7b035752b6001fd32376545122ecf`. Agent 8's review confirms the heartbeat/lease failure remains an intermittent regression signal with unknown root cause; the documentation-only green run does not prove the runtime race fixed.
- PR #873 (`agent-10/triage-round-2026-12-22-1350`) exact-head CI run ID `51074499175` passed on `e90a26a2e8c125328a2cc6b31b8d924f75e10072`, but the branch is now 2 commits ahead / 4 behind main and GitHub reports mergeable=false. Treat it as a stale triage snapshot; this fresh branch supersedes it for current queue evidence.
- T9 privacy hand-off remains source-level only: current evidence narrows the concern to reasoning-run retrieval/visibility. No HTTP exploit or cross-principal disclosure was reproduced. Keep this separate from confirmed runtime bugs.
- No changes were made to runtime code, auth, API policy, other agents' branches, or issue state. No tests were run for this documentation-only update.
