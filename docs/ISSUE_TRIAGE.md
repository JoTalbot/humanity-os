# Issue triage, UX and documentation queue

Updated: 2026-12-22  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-current-evidence-20261222-2128`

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


## Current evidence refresh — 2026-12-22 21:28 UTC, Agent 10

### Verified issue queue

| Issue | Priority | Current status | Evidence and disposition | Next owner action |
|---|---|---|---|---|
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Open; PR #40 blocked by exact-HEAD test failures | PR #40 is open, non-draft, unmerged, base `main`, current HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`; GitHub reports `mergeable=false`. Exact-HEAD Actions push run #4452 (run ID `51173707393`) completed FAILURE. Quality job reached pytest: **27 failed, 425 passed, 1 warning**. Most failures share `RuntimeError: Cannot create workspace query index idx_memory_proposals_workspace_status_created: memory_proposals is missing required columns`; the migration-order assertion expected `(6, workspace_enrollment)` but observed `(7, workspace_query_indexes)`. Other failures include a nested relationship query referencing missing `id` and a portable-import assertion whose actual validation message differs from the expected chunk-ordinal message. This is an observed CI regression on the exact current SHA, not a runtime exploit reproduction. `docs/WORKSPACE_ONBOARDING.md` still returns 404 from `main`; README continues to describe the single-owner baseline. | PR #40 owner must resolve migration/schema ordering and the remaining assertions, then obtain a new exact-head full CI pass. Agent 4 / owner handles integration only after mergeability and validation gates are satisfied. Keep #41 open. |
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; owner review and T4 integration acceptance remain pending | Issue body retains historical broad acceptance evidence (commit `c8667de786a18d528bd841a2e6fdc35cc61712f0`, CI #2773), but current `BOARD.md` still marks T4 in-progress because store/resource adapter acceptance is incomplete. PR #939 remains draft, HEAD `1dc022faf32f19fdb3324bb6802bd23458d8b744`, `mergeable=false`; exact-head PR CI #3938 failed (314 passed, 2 failed). PR #945 remains draft and stacked on #939 at HEAD `af4f8acd59470b01094efaad35741225553fa63e`; no exact-head Actions run was found. | Agent 3 owns remaining adapter/direct-store acceptance. Agent 4 owns safe integration/ancestry and CI path. Owner reviews consolidated evidence separately. Keep non-owner `/v1/*` fail-closed, loopback-only, and collaborators disabled; do not close #42. |

### Reproduction and UX disposition

- The PR #40 test failure is reproducible in GitHub Actions on the exact current HEAD; it is a test/initialization/migration failure, not proof of a successful authorization bypass.
- PR #939's failed tests and incomplete adapter coverage remain correctness/integration blockers, not evidence of an attacker crossing the authorization boundary.
- PR #945 has no exact-head workflow run in the inspected Actions data; absence of a run is neither success nor failure.
- No independent end-user UX defect or runtime authorization bypass was reproduced in this connector-only batch. No local test execution or browser/device walkthrough was performed.
- The onboarding guide remains unavailable on `main`; the README's single-owner baseline is still the accurate current user-facing statement. Do not describe enrollment as available in the main-branch release.

### Queue summary

- #41: open; PR #40 current exact-head Actions run #4452 failed at pytest (27 failed / 425 passed); guide absent from main.
- #42: open; T4 remains in progress; historical acceptance evidence does not replace current adapter integration and owner review.
- #939/#945: unresolved Agent 3 stack; no branch modifications by Agent 10.
- No new independently reproduced runtime/UX defect. No issue was closed and no safety boundary was relaxed.
