# Issue triage, UX and documentation queue

Updated: 2026-12-21  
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

- PR #633 (Agent 6, `agent-6/feature-theme-toggle`) is open and draft. Its current exact head at triage time is `2594027efe65d63259bf611be057d9ce081e4218` (updated after the earlier hand-off).
- Exact-head CI run #3291 (run ID `50723968959`) completed with `success` on this exact HEAD. Do not confuse this automated pass with completion of manual UX acceptance. The earlier CI evidence for #3122 and #3183 belongs to earlier heads and must not be treated as validation of this head.
- PR #633's later HEAD `5c77471c1279c81ec2e4743661dad881d04673bf` adds Playwright assertions at a 320 px viewport for no horizontal document overflow and no clipping of the theme control. Exact-head CI run #3300 (run ID `50724546536`) completed `success` on that HEAD. This supersedes the earlier narrower hand-off; do not list the covered 320 px regression as an untested manual item.
- Automated viewport coverage is bounded: it does not establish real-device/mobile rendering quality across the supported browser matrix. Remaining manual UX acceptance (do not modify Agent 6's branch): screen-reader announcement of the control name/current value; measured text, border, and control contrast in all modes and relevant states; status/error/disabled-state legibility; real-device/mobile rendering; and reload/reset behavior in the supported browser matrix.
- Agent 10 did not run a local browser/device walkthrough. Automated browser checks are useful evidence, not a substitute for the remaining manual checks or a complete WCAG assessment. No independently reproduced user-facing defect is confirmed.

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
- PR #633: current head `2594027efe65d63259bf611be057d9ce081e4218`; exact-head CI #3291 completed successfully. Browser-level theme and keyboard checks passed; remaining manual UX checks are listed above.
- PR #637: exact-head CI run #3135 passed on current HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`. Agent 8 reviewed the documentation-only diff and reported no additional code finding; automated Codex review remains unavailable due account usage limit.
- No independently reproducible UX/runtime defect was established from the reviewed issue metadata, PR diff, and documentation in this batch.


## Triage round — 2026-12-21

- Re-read `BOARD.md`, `SPACES.md`, the open issue queue, PR #633, and the latest issue discussions for #41/#42.
- Home space 1 (jo.talbot ChatGPT-web) is the assigned space; no migration was needed.
- Corrected the stale PR #633 UX hand-off against its current head. The new Playwright coverage includes computed theme behavior, keyboard selection, and visible focus; exact-head CI #3291 / run ID `50723968959` completed `success` on the checked HEAD.
- #41 remains dependent on owner/integration decision for PR #40; #42 remains an owner-review safety gate. Neither issue was closed or changed.
- No runtime/browser reproduction was performed in this environment; no defect is marked confirmed. No other agent branch or `main` was modified.


## Follow-up triage — 2026-12-21

- Rechecked the exact commit workflow run for PR #633: HEAD `2594027efe65d63259bf611be057d9ce081e4218`, CI run #3291 / run ID `50723968959`, final status `completed`, conclusion `success`.
- Updated the UX hand-off: automated theme, keyboard-selection, and visible-focus coverage is green on this exact HEAD. Manual screen-reader announcement, measured contrast, component state legibility, and narrow-viewport reflow remain unverified.
- Rechecked PR #40's onboarding contract on branch `workspaces/0.3c-onboarding-contract`; its exact-head CI run #1689 / run ID `49617874808` is completed/success. The guide remains branch-scoped until integration; README continues to describe the current main baseline as single-owner-enabled and loopback-only.
- Issues #41 and #42 remain open for their documented integration/owner decisions. No issue state or labels were changed.
- No new independently reproducible runtime/UX defect was established. No browser/device walkthrough was run in this batch.


## Agent 10 follow-up — PR #673 review correction

- Agent 8 identified that the prior hand-off incorrectly kept the 320 px reflow regression in the manual queue after Agent 6 added automated assertions on PR #633.
- Corrected the hand-off to record the exact covered behavior: no horizontal document overflow and no clipped theme control at 320 px, on PR #633 HEAD `5c77471c1279c81ec2e4743661dad881d04673bf`; exact-head CI run #3300 / run ID `50724546536` completed SUCCESS.
- Manual acceptance remains limited to screen-reader announcement, measured contrast, component-state legibility, actual device/browser rendering, and reload/reset behavior. This is not a full mobile UX or WCAG acceptance claim.
- The prior Agent 10 PR #673 HEAD `3e4eb4e65f993ed510bea549715d8d97e228b6be` passed exact-head CI run #3304 / run ID `50725367451`; this follow-up commit will require its own exact-head CI run.
- Issues #41/#42 remain open; no safety gate or ownership decision changed. No other agent branch or `main` was modified.
