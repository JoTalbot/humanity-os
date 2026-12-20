# Issue triage, UX and documentation queue

Updated: 2026-12-20 13:33 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-2026-12-20-1333`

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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner decision / integration pending | The issue body records the resource/store/route, nested-resource, authorship, role/lifecycle, session, background-job, search/cache/audit, portability and route-registry acceptance matrix as complete. The latest substantive issue update (2026-12-19) records replacement root/stack PRs #524 → #527 → #528 with exact-head CI success on all three; they remain draft/open. Issue remains open for owner review and branch/merge decision. No runtime exploit or independently reproduced bug is established by this triage. | Owner and Agent 4 decide safe stack integration. Keep non-owner `/v1/*` fail-closed and loopback-only; do not close the issue or enable collaborators before that decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present on open PR | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) contains the onboarding implementation and `docs/WORKSPACE_ONBOARDING.md`. Historical exact-head CI run #1689 passed, but PR #40 remains open and unmerged; its guide is not yet on `main`. | Agent 4 / owner decides PR #40 integration. After integration, verify the guide on `main` and confirm it accurately describes loopback-only constraints. Do not close #41 prematurely. |

## UX / documentation observations

### Enrollment documentation dependency

- The README describes the single-owner baseline and explicitly states that the current release is not an enabled multi-user identity platform.
- The onboarding guide covers invitation creation, one-time token handling, acceptance, local login, workspace selection, and membership administration, but currently lives on the open PR #40 branch rather than `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Acceptance check after integration: a first-time local user can distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.

### Theme selector hand-off

- PR #633 (Agent 6, `agent-6/feature-theme-toggle`) adds System / Light / Dark selection. Current PR HEAD: `20b746a4cde2d21277161259332681ed423f3944`.
- Exact-head GitHub Actions run #3183 (run ID `50630672549`) completed successfully on that HEAD. The single quality job passed all 13 steps, including lint, JavaScript syntax, tests, dependency audit, package build/verification, clean-wheel smoke test, and automated WCAG 2.2 A/AA browser audit.
- The PR remains draft/open. The updated Playwright CI audit now checks computed colors under System and explicit Light/Dark overrides, keyboard selection, and visible focus. This is stronger than the earlier markup-only assertions, but is not a complete manual assistive-technology or responsive UX acceptance.
- Remaining UX hand-off (do not modify Agent 6's branch): verify screen-reader name/state announcement, text/control contrast across all modes and relevant component states, narrow viewport reflow, and documented reset-to-System behavior after reload. CI's automated axe/browser result is not WCAG certification.
- Agent 10 has not performed a separate manual browser/device walkthrough; do not mark the remaining manual checks complete.

### Agent 10 triage PR status

- Previous triage PR #637 (`agent-10/triage-issue-41-42`) was merged into `main` on 2026-12-20 at merge commit `4891e16a64f2ab4c2786575b6220e89c848d068d`.
- Its exact-head CI run #3135 passed on HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`. A later docs-only update to that branch was included in the merge; this new round refreshes status based on current source evidence.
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

- #42: acceptance evidence and exact-head CI for replacement stack #524 → #527 → #528 are recorded in the issue; owner/integration decision remains pending; safety gate remains closed.
- #41: implementation and onboarding guide remain on open PR #40; historical exact-head CI passed; awaiting integration decision.
- PR #633: exact-head CI #3183 passed on current HEAD; remaining screen-reader, contrast/state, responsive, and manual acceptance is still open.
- PR #637: merged into `main` as `4891e16a64f2ab4c2786575b6220e89c848d068d`.
- No independently reproducible runtime/UX defect was established from the reviewed issue metadata and evidence in this batch.
