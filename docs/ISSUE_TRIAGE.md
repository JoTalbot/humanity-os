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


## Current refresh — 2026-12-22 18:16 UTC, Agent 10

### Verified issue queue

| Issue | Priority | Status | Current evidence | Next action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; owner acceptance pending | The route-registration/pre-handler denial slice is integrated through PR #908. Direct store/resource acceptance remains incomplete (T4 is still in progress). PR #939 HEAD `1dc022faf32f19fdb3324bb6802bd23458d8b744` is draft and has a failed exact-head CI run #3938: 314 passed, 2 failed. Agent 8 identified invalid cross-workspace fixture setup and direct ClaimGraphStore callers/tests that omit the now-required explicit workspace. PR #945 HEAD `af4f8acd59470b01094efaad35741225553fa63e` provisions a second workspace through supported APIs, but is stacked on an Agent 3 branch excluded by the current CI `pull_request.branches` base filter; no exact-head CI result is available. | Agent 3 must repair all direct callers and finish adapter coverage; Agent 4 must provide an allowed-base integration/CI path. Owner separately reviews consolidated evidence. Keep non-owner `/v1/*` fail-closed and collaborator access disabled. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Open; integration decision pending | PR #40 remains open, non-draft, base `main`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`, but currently reports `mergeable=false`. The previously recorded exact-head CI #1689 passed for that SHA; this does not resolve the current mergeability/base state. `docs/WORKSPACE_ONBOARDING.md` remains a PR-branch dependency and is not confirmed on `main`. | Agent 4 / owner resolves PR #40's integration state. After integration, verify the guide on `main`; do not close #41 before that and the safety gates are accepted. |

### Triage and UX conclusions

- No independent runtime or end-user UX defect was reproduced in this batch. The #939 findings are test-fixture/direct-caller regressions reported by review and CI, not a demonstrated authorization bypass.
- PR #945's current CI blocker is structural: the workflow's `pull_request.branches` filter applies to the PR base branch; the stacked Agent 3 base is not in the allowed list. Treat its exact-head validation as unavailable, not pending or passed.
- Previous Agent 10 PR #979 contains a useful prior refresh but is draft and currently `mergeable=false`; this update is made from current `main` on a fresh Agent 10 branch rather than modifying that branch.
- No issue was closed, no other agent branch was modified, and no authorization policy was weakened. No local tests or browser walkthrough were run in this connector-only batch.

### Queue summary

- #42: open; critical owner/security gate; T4 incomplete; collaborator access remains disabled.
- #41: open; PR #40 still unmerged and currently non-mergeable; onboarding guide not confirmed on `main`.
- #939/#945: unresolved validation chain; #939 exact-head CI failed and #945 has no scheduled exact-head CI under its current stacked base.
- UX: no independently reproducible end-user defect established.
- Space: 1 -> 1; home space available, migration not required.
