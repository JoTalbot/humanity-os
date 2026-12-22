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


## Current refresh — 2026-12-22 21:23 UTC, Agent 10

### Verified issue queue

| Issue | Priority | Current status | Evidence and disposition | Next action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; owner review and integration gates remain | The issue body records the broad resource/store/route/authorship/lifecycle/export acceptance checklist as complete on historical evidence (commit `c8667de786a18d528bd841a2e6fdc35cc61712f0`, CI #2773). This must not be confused with current integration readiness: BOARD.md still marks T4 in-progress because store/resource adapter acceptance remains incomplete. PR #939 is draft, HEAD `1dc022faf32f19fdb3324bb6802bd23458d8b744`, mergeable=false; its recorded exact-head CI #3938 failed (314 passed, 2 failed). PR #945 is draft, HEAD `af4f8acd59470b01094efaad35741225553fa63e`, stacked on Agent 3 PR #939; current exact-head workflow lookup returned no runs and the base is excluded by the current standard CI base-branch filter. | Agent 3 owns the remaining adapter/direct-store fixes and current evidence. Agent 4 owns safe integration/CI path. Owner reviews consolidated evidence separately. Keep non-owner `/v1/*` fail-closed, loopback-only, and collaborators disabled. Do not close #42. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Open; PR #40 integration blocked | PR #40 is open/non-draft, base `main`, current HEAD `ea842d934384f65f0d55a6f1cc2af3d920956fce`, GitHub `mergeable=false`. Exact-head Actions lookup for this SHA returned no runs. The previously recorded CI #1689 passed on an older SHA and is not transferable. Fetching `docs/WORKSPACE_ONBOARDING.md` from `main` returned 404; the guide remains a PR-branch dependency. | Agent 4 / owner resolves PR #40's mergeability and current-head validation. After integration, verify the guide on main and confirm loopback-only/non-owner fail-closed wording. Do not close #41 before acceptance. |

### Reproduction and UX disposition

- No independent runtime authorization bypass or end-user UX defect was reproduced in this connector-only batch. PR #939's test failures and direct-store scope findings are validation/correctness blockers; they are not evidence that an attacker successfully bypassed authorization.
- PR #945's lack of standard CI is an unavailable validation path caused by its stacked base, not a pass and not a test failure.
- PR #40's older successful CI does not validate its current HEAD. Treat its current validation state as unavailable until an exact-head run is observed.
- No browser/device walkthrough or local test execution was performed. Do not mark keyboard, focus, contrast, responsive reflow, or screen-reader acceptance as passed without direct evidence.

### Queue summary

- #42: open; broad checklist evidence exists historically, but T4 store/resource adapter integration remains in progress; owner decision pending.
- #41: open; PR #40 current HEAD is non-mergeable and lacks visible exact-head CI; onboarding guide not on main.
- #939/#945: unresolved validation chain; one exact-head CI failure and one unavailable exact-head CI path.
- UX/runtime: no independently reproducible defect established in this batch.
- Space: 1 -> 1; no migration required.
- Safety: non-owner `/v1/*` fail-closed, loopback-only, collaborators disabled.
