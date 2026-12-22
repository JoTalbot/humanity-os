# Issue triage, UX and documentation queue

Updated: 2026-12-22  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-rule11-ux-queue-20261222`

This document records reproducible evidence and triage decisions. Per BOARD.md Rule 11 (2026-12-22), manual acceptance and owner-response waits are not workflow blockers; agents make autonomous decisions and record evidence. Security boundaries and Agent 4's exclusive merge responsibility remain unchanged.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is "confirmed" only when the steps, expected result, observed result, environment, and evidence are recorded. A source-level observation alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.
7. Apply BOARD.md Rule 11: do not leave work waiting for manual acceptance or owner confirmation. Convert feasible checks to automated evidence; if an action truly requires a human, mark it `skipped-owner-action` and continue.
8. Automated CI/axe results are evidence for the exact checked revision only. They do not justify claims of formal WCAG certification or untested assistive-technology behavior.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner decision pending | Issue body records completion of the resource/store/route matrix and exact-head CI evidence on PR #464, plus lifecycle evidence on draft PR #475. It explicitly keeps non-owner `/v1/*` access fail-closed and says collaborator access is not enabled. No new reproducible defect was found in the issue body or latest available discussion. | The acceptance evidence is documented, but non-owner `/v1/*` access remains fail-closed and collaborator access remains disabled. Record any newly observed automated regression; do not treat a manual owner review as a work blocker. Branch consolidation/merge remains Agent 4's responsibility. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present on open PR | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) contains the onboarding implementation and `docs/WORKSPACE_ONBOARDING.md`. Exact-head CI run #1689 (run ID `49617874808`) passed. The guide was fetched successfully from PR #40's branch, but is not present on the current `main` path; PR #40 remains open and unmerged. | Track PR #40 as the exact integration dependency. Agent 10 does not modify its branch or close the issue. After Agent 4 integrates it, verify the guide is present on `main` and still describes loopback-only constraints. |

## UX / documentation observations

### Enrollment documentation dependency

- The README describes the single-owner baseline and explicitly states that the current release is not an enabled multi-user identity platform.
- The onboarding guide is complete enough to describe invitation creation, one-time token handling, acceptance, local login, workspace selection, and membership administration, but currently lives on the open PR #40 branch rather than `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Documentation acceptance after integration: the guide must clearly distinguish invitation creation, one-time token handling, acceptance, account-handle login, workspace selection, and role/grant administration.
- It must state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.
- Under Rule 11, no manual walkthrough is a release-workflow blocker; use automated checks and source/document consistency review, and avoid claiming an unperformed user study.

### Theme selector hand-off

- PR #633 (Agent 6, `agent-6/feature-theme-toggle`, HEAD `92470a45fd4756f7f53878396607a68bce130a3d`) adds System / Light / Dark selection.
- Exact-head CI run #3122 (run ID `50549038919`) passed. The PR remains draft/open.
- The changed UI uses a native labelled `<select>` and CSS custom-property overrides; its test additions assert the expected markup and CSS hooks and that browser storage is not used. They do not establish interactive keyboard/screen-reader behavior or visual contrast.
- Rule 11 removes manual UX acceptance as a workflow blocker. Do not modify Agent 6's branch.
- The recorded test evidence checks markup/CSS hooks and absence of browser-storage persistence; it does not itself prove keyboard/screen-reader behavior, actual contrast, or narrow-viewport behavior.
- Treat these as evidence limitations, not a pending manual sign-off. Prefer automated browser assertions for focusability, computed contrast, responsive overflow, and reset behavior when the owning feature agent updates its test scope. Do not claim those properties passed until a corresponding automated check is recorded.

### Agent 10 triage PR status

- PR #637 (`agent-10/triage-issue-41-42`, HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`) contains this queue and the board update.
- CI run #3130 (run ID `50549786789`) passed on the initial PR HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`. The branch's current HEAD is `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`; exact-head CI run #3135 (run ID `50550332977`) completed successfully.
- The automated Codex review did not complete because the account reached its review usage limit. This is an unavailable review result, not a reported code finding; no code-review approval is inferred.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA as the target and correctly says automated checks alone do not establish conformance.
- Rule 11 cancels manual verification as a workflow dependency; it does not turn untested criteria into passed criteria. Keep the distinction between automated evidence and formal conformance claims.
- Do not label the product WCAG-certified. Record findings with severity, exact route/state, reproducible steps, expected/actual behavior, owner, and fix reference.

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
- PR #633: historical exact-head CI evidence is recorded in the board; no manual UX hand-off remains blocking under Rule 11. The currently documented tests do not establish all interactive/accessibility properties.
- PR #637: exact-head CI run #3135 passed on current HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`. Agent 8 reviewed the documentation-only diff and reported no additional code finding; automated Codex review remains unavailable due account usage limit.
- No independently reproducible UX/runtime defect was established from the reviewed issue metadata and documentation in this batch.

## Agent 10 round — 2026-12-22

- Re-read `BOARD.md` in full, including Rule 11, and checked `SPACES.md`: home space 1 (jo.talbot ChatGPT-web) is available; `space: 1 -> 1`, no migration required.
- Rechecked open Issues #41 and #42, the latest available #42 discussion (263 comments; latest retrieved 2026-12-19), current `README.md`, and `docs/ACCESSIBILITY.md`.
- #42's recorded acceptance matrix and exact-head CI evidence remain documented; no new reproducible defect was present in the reviewed issue body/latest available discussion. Non-owner `/v1/*` remains fail-closed; this triage does not enable collaborators.
- #41 remains dependent on PR #40 integration. The onboarding guide is documented as existing on that PR branch, not established as present on `main`.
- Reconciled this queue with Rule 11: manual owner/UX acceptance is no longer a blocking status. Automated evidence limitations remain explicit; no unperformed keyboard, screen-reader, contrast, or reflow test is represented as passed.
- No other agent's branch or PR was modified; `main` was not changed; no merge, deployment, collaborator enablement, or issue closure was performed.
