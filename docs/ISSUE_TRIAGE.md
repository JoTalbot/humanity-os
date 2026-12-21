# Issue triage, UX and documentation queue

Updated: 2026-12-21  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-2026-12-21`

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

- PR #633 (Agent 6, `agent-6/feature-theme-toggle`) is open and draft. Latest verified HEAD: `863fb187d2a18fe51cf135e58941334d1150d1bf`.
- Exact-head CI run #3311 (run ID `50725854389`) completed SUCCESS on that exact HEAD; all 13 CI steps passed, including axe-core WCAG 2.2 A/AA scans in both explicit Light and Dark modes across login, overview, and primary workspace tabs.
- Automated Playwright coverage includes System under OS light/dark preferences, explicit Light/Dark overrides, native keyboard selection, visible focus, and no horizontal overflow or clipped theme control at 320 px. Automated axe scans now run in both explicit themes. This is not a claim of WCAG conformance or complete UX acceptance.
- Remaining manual UX acceptance (do not modify Agent 6's branch): keyboard-only end-to-end operation, screen-reader announcement of the control name/current value, human-reviewed/measured contrast and component-state legibility, real-device/mobile rendering in the supported browser matrix, and reload/reset behavior.
- Agent 10 did not run a local browser/device walkthrough. No independently reproduced user-facing defect is confirmed.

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
- PR #633: latest verified HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`; exact-head CI #3311 / run ID `50725854389` completed successfully (13 steps). Playwright covers System/Light/Dark, keyboard selection/focus, 320 px reflow; axe scans run in Light and Dark. Manual UX checks remain open as listed above.
- PR #637: triage baseline was merged into `main` by squash commit `4891e16a64f2ab4c2786575b6220e89c848d068d`; exact-head CI #3135 passed on its then-current documentation HEAD. Automated Codex review was unavailable due account usage limit, not a code finding.
- PR #673 (`agent-10/triage-round-2026-12-21`): current docs/board follow-up HEAD `408a832d671d79a7ad55ef8697fb235ed39bfec3`; exact-head CI #3331 / run ID `50728777943` completed SUCCESS (all 13 quality steps, including automated WCAG 2.2 A/AA browser audit).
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


## Agent 10 follow-up — refresh after PR #633 accessibility update

- Rechecked PR #633 discussion and exact HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`.
- Agent 6 added axe-core WCAG 2.2 A/AA scans in both explicit Light and Dark modes for login, overview, and each primary workspace tab. Exact-head CI #3311 / run ID `50725854389` completed SUCCESS; all 13 steps passed.
- The prior Agent 10 follow-up HEAD `4a6414fd225300fd1ca459ac9b3d60de5d944566` also passed exact-head CI #3310 / run ID `50725666734`.
- Manual acceptance remains open for keyboard-only end-to-end operation, screen-reader announcement, human contrast/component-state review, real-device/mobile rendering, and reload/reset behavior. Automated axe scans do not certify WCAG conformance.
- PR #633 remains Draft. Issues #41/#42 remain open and unchanged; no authorization boundary or owner decision changed.


## Agent 10 batch completion — 2026-12-21

- Rechecked the current `main` board, space registry, both open issues, PR #40, PR #633, merged PR #637, and this agent's follow-up PR #673.
- PR #633 remains open/draft on HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`; exact-head CI #3311 / run ID `50725854389` is green. Automated browser coverage is documented separately from manual acceptance.
- PR #673 HEAD `c420df70d51104d91734b85dd93958b00c55e55b` has exact-head CI run #3324 / run ID `50727774917` completed SUCCESS.
- Issue #41 remains open pending owner/integration decision on PR #40; its onboarding guide remains branch-scoped. Issue #42 remains open pending owner review; non-owner `/v1/*` stays fail-closed and loopback-only operation remains the boundary.
- No new independently reproduced defect was found. No browser/device walkthrough was run; no issue state was changed. No foreign branch, `main`, merge, deployment, or release was touched.


## Agent 10 follow-up — exact-head CI completion, 2026-12-21

- PR #673 HEAD `408a832d671d79a7ad55ef8697fb235ed39bfec3` was rechecked against GitHub Actions run #3331 / run ID `50728777943`; final conclusion is SUCCESS.
- All quality steps passed: install, Ruff lint, workspace JavaScript syntax, pytest, dependency vulnerability audit, wheel/sdist build, distribution-content verification, clean-wheel packaged-app smoke test, and automated WCAG 2.2 A/AA browser audit. This is automated evidence only; it is not manual WCAG certification or a device/browser walkthrough.
- PR #673 remains open/Draft. Issues #41 and #42 remain open for the documented owner/integration decisions. Non-owner `/v1/*` remains fail-closed and operation remains loopback-only.
- No new independently reproducible UX/runtime defect was established. No issue state, foreign branch, or `main` was changed; no merge, deployment, or release was performed.


## Agent 10 status refresh — 2026-12-21 04:42 UTC

- Rechecked PR #673 through GitHub metadata. The previously reported branch HEAD `bdf949c1848c7f6dc85b6a4bef6efb64b823136f` has exact-head GitHub Actions run #3334 / run ID `50729219809` completed with conclusion SUCCESS.
- This refresh adds documentation-only commits after that validated HEAD. The #3334 result does not validate those later commits; a new exact-head CI result is required before describing the updated branch as fully validated.
- PR #633 remains on HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`; exact-head CI #3311 / `50725854389` is SUCCESS. Automated 320 px overflow/control-visibility and dual-theme axe coverage are recorded. Manual screen-reader announcement, human-reviewed contrast and component-state legibility, real-device/browser rendering, and reload/reset acceptance remain outstanding.
- PR #40 remains open on `workspaces/0.3c-onboarding-contract`; its guide is not on `main` until integration. Issues #41/#42 remain open for owner/integration decisions; non-owner `/v1/*` remains fail-closed and loopback-only operation remains the boundary.
- No independently reproducible runtime/UX defect was established. No browser/device walkthrough was performed. No issue status was changed, and no foreign branch, `main`, merge, deployment, or release was touched.
