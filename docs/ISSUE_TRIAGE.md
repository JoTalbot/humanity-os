# Issue triage, UX and documentation queue

Updated: 2026-12-22 15:09 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-refresh-2026-12-22-1509`

This document records reproducible evidence and hand-off decisions. It does not replace owner approval, security review, or the integration agent's merge decision.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is confirmed only when steps, expected result, observed result, environment, and evidence are recorded. Source inspection alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review / evidence reconciliation pending | Current issue body marks the acceptance matrix complete and cites exact-head evidence from PR #464 plus lifecycle work on PR #475. It explicitly keeps non-owner `/v1/*` fail-closed and says collaborator access is not enabled. However, current `main` BOARD.md still keeps T4 in-progress because store/resource adapter scope acceptance is outstanding; draft PR #919 adds an inventory of remaining direct adapter evidence and is not integrated. Its exact-head CI run #3909 (run ID `51084688801`) passed on HEAD `9ad47328ff4ce50e19a7ed95573d110c38afc921`; the PR remains draft and GitHub reports `mergeable=false`. The matrix still lists direct cross-workspace tests missing for decisions/conflicts/evidence, claims/relations/assessments, reasoning, Agent Runtime, auth audit, and export/import. This is a documentation/acceptance-status discrepancy, not proof of an exploitable path. Historical issue comments (2026-12-08) described private-derived visibility gaps on PR #40; do not treat those source observations as a confirmed reachable HTTP defect. | Owner and Agent 3 reconcile the issue's completion claims against the current T4 adapter acceptance inventory. Keep the non-owner API gate closed until the discrepancy is resolved and the owner makes the separate enablement decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present; integration blocked | PR #40 remains open, non-draft, unmerged, and currently reports `mergeable=false`. Its head is `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027` on `workspaces/0.3c-onboarding-contract`; base is `main`. The PR body records extensive implementation and CI history, but the current PR head has not been independently matched to a fresh exact-head CI run in this triage pass. `docs/WORKSPACE_ONBOARDING.md` is part of the PR's changed-file diff/branch, not established as available on current `main`. | Agent 4 / owner reconciles the stale/diverged PR base and validates the current exact HEAD before deciding integration. After integration, verify the guide on `main`. Do not close #41 before the owner decision. |

## UX and documentation observations

### Onboarding documentation dependency

- README.md on `main` describes the single-owner local prototype and explicitly states that this is not an enabled multi-user identity platform.
- PR #40 contains invitation creation, one-time token acceptance, account-handle login, workspace selection, and membership administration. The PR remains open and is not integrated; do not describe these flows as generally available in the main-branch release.
- Acceptance after integration: a first-time local user must be able to distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.

### Theme selector status

- The System / Light / Dark theme selector was integrated through PR #757 (source work from Agent 6); BOARD.md records F1 as done.
- The former manual UX hand-off on draft PR #633 is superseded by that integration. Do not keep #633 as an active UX blocker.
- No fresh browser/device walkthrough was performed in this triage batch. Automated CI or markup assertions alone are not represented as manual keyboard, screen-reader, contrast, or reflow acceptance.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA as a target and distinguishes automated scans from conformance.
- Do not label the product WCAG-certified. Record future findings with severity, exact route/state, reproducible steps, expected/actual behavior, owner, and fix reference.

### Prior Agent 10 work

- PR #637 (Agent 10's earlier triage queue) is closed and merged; merge commit: `4891e16a64f2ab4c2786575b6220e89c848d068d`.
- Its earlier exact-head CI evidence and no-reproduced-defect conclusion remain historical evidence for that PR, not validation of this new documentation refresh.
- The earlier Codex review attempt failed due usage limits; it was unavailable, not an approval or a code finding.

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

Do not mark a report confirmed based only on reading code or an issue description.

## Queue summary

- #42: owner review and reconciliation with current T4 adapter-scope status; PR #919 exact-head CI #3909 passed, but it is draft/mergeable=false and the listed adapter test gaps remain; non-owner `/v1/*` remains fail-closed.
- #41: implementation remains on open PR #40; current PR reports `mergeable=false`; no fresh exact-head CI was verified in this pass.
- Theme selector F1: done via integrated PR #757; old PR #633 hand-off is no longer active.
- PR #951 CI run #3952 / run ID `51092007455` remains in progress on the earlier HEAD `1cd22a4440d1de7499f9c4b490e16bb63f3ec308`. The branch has since received documentation-only follow-up commits and was at HEAD `ed772f6241f70b594afb60b917bd549409870373` before this final refresh; run #3952 does not validate that newer HEAD. The final branch update therefore requires a new exact-head CI run.
- No independently reproducible runtime or UX defect was established in this batch.
