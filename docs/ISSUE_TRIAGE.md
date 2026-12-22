# Issue triage, UX and documentation queue

Updated: 2026-12-22  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-refresh-2026-12-22-2133`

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


## Current evidence refresh — 2026-12-22 21:33 UTC, Agent 10

### Verified issue queue

| Issue | Priority | Current status | Evidence and disposition | Next owner action |
|---|---|---|---|---|
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Open; implementation PR #40 blocked | PR #40 remains open/non-draft and reports `mergeable=false`. Latest recorded exact-head Actions push run #4452 / run ID `51173707393` failed at pytest: **27 failed, 425 passed, 1 warning**. The dominant failure is workspace query-index creation against `memory_proposals` before required columns exist; additional failures cover migration version ordering, a nested relationship query expecting an `id`, and portable-import validation wording. This is a reproducible CI regression, not evidence of an authorization bypass. `docs/WORKSPACE_ONBOARDING.md` is not present on `main`; the README's single-owner baseline remains the accurate user-facing statement. | PR #40 owner resolves migration/schema ordering and remaining assertions, then obtains a full exact-head CI pass. Agent 4 handles integration only after current-head gates pass. Keep #41 open. |
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; T4 remains in-progress | Agent 3's current broad stack is represented by draft PR #203. Its body records exact HEAD `35f30d721670ab3a22945458fb131e05a57b4d67`, CI #2037 SUCCESS, **328 passed, 1 warning**, with Ruff, JS syntax, dependency-audit step, wheel/sdist, clean-wheel smoke and automated axe checks passed. PR #203 adds document private-authorship enforcement, principal propagation, memory and claim/evidence/agent-event workspace scoping. It remains draft and says full route/role/session/export-import matrix is not complete. Validation-only PRs #201/#199 explicitly must not be merged; store-slice PRs #157–#180 remain separate pieces of the active stack, not evidence of completed end-to-end acceptance. | Agent 3 continues the remaining resource/store/route acceptance; Agent 4 coordinates safe integration and exact-head CI. Keep non-owner `/v1/*` fail-closed, loopback-only, collaborators disabled, and #42 open. |

### Reproduction and UX disposition

- PR #40's failure is confirmed on the exact reported CI head. It is a migration/schema/test failure; no successful authorization bypass was demonstrated.
- PR #203's recorded exact-head CI success validates that PR head only. Draft state and incomplete acceptance scope prevent treating it as release-ready or as closure evidence for #42.
- PR #1175 exact-head CI run #4487 completed SUCCESS, but its branch is 3 commits ahead / 10 behind `main` (`diverged`). It is not a safe integration candidate; the current refresh is prepared on a fresh branch from `main`.
- No independent end-user UX defect or runtime authorization bypass was reproduced. No local tests or browser/device walkthrough were run.
- The onboarding guide remains unavailable on `main`; do not describe enrollment as available in the main-branch release.

### Queue summary

- #41: open; PR #40 has exact-head pytest failure (27 failed / 425 passed); onboarding guide absent from main.
- #42: open; PR #203 exact-head CI success is partial stack evidence only; T4 remains in progress.
- #199/#201 are validation-only and not merge candidates; #157–#180 represent individual slices in the active isolation stack.
- No independently reproduced runtime bypass or user-facing UX defect. No issue closed and no safety boundary relaxed.
