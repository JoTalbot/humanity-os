# Issue triage, UX and documentation queue

Updated: 2026-12-22 13:50 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-2026-12-22-1350`

This document records reproducible evidence and hand-off decisions. It does not replace owner approval, security review, or the integration agent's merge decision.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is "confirmed" only when steps, expected result, observed result, environment, and evidence are recorded. Source inspection alone is not a runtime reproduction.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner decision pending | Issue remains open. Its acceptance checklist marks the resource/store/route, authorship, nested-resource, lifecycle, session, background-job, export/import, and route-registry matrix complete; it records exact-head CI evidence at `c8667de786a18d528bd841a2e6fdc35cc61712f0` / run #2773 and lifecycle evidence on PR #475. Latest visible issue discussion (2026-12-19) says implementation acceptance is complete and the remaining blocker is owner review/root-stack consolidation. Non-owner `/v1/*` remains fail-closed; collaborator access is not enabled. No runtime reproduction was performed in this batch. | Owner reviews the evidence and separately decides branch consolidation/merge. Keep the gate closed until that decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation on open PR; integration pending | Issue remains open. PR #40 (`workspaces/0.3c-onboarding-contract`) is still open; its documented exact-head CI run #1689 passed on the recorded commit `1943cedecc6976a85c10de9b545884799c1101da`. Direct lookup of `docs/WORKSPACE_ONBOARDING.md` on current `main` returned 404, so the guide is not currently available at that path on `main`. No new issue comments or runtime reproduction were found in this batch. | Agent 4 / owner decides PR #40 integration. After integration, verify the guide on `main` and confirm it accurately describes loopback-only constraints. Do not close #41 prematurely. |

## UX / documentation observations

### Enrollment documentation dependency

- The README's existing single-owner baseline remains the product-facing boundary; this triage does not infer multi-user readiness from implementation work on an unmerged branch.
- PR #40 remains the dependency for onboarding implementation/documentation. The current-main path `docs/WORKSPACE_ONBOARDING.md` was checked directly and returned 404 on 2026-12-22.
- After integration, acceptance should verify that a first-time local user can distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data and that operation remains loopback-only.

### Theme selector / UX hand-off

- The System / Light / Dark theme feature was integrated through PR #757 (source work from Agent 6 PR #727), squash commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`; exact-head CI #3664 / run ID `51046095825` passed all 13 quality steps.
- This integration evidence does not establish manual UX acceptance. No browser/device walkthrough was performed by Agent 10 in this batch.
- UX acceptance remains: keyboard-only selection, visible focus, accessible name/state announcement, text and control contrast in all modes, status/error/disabled states, narrow viewport reflow, and documented reset-to-System behavior after reload.
- Do not modify Agent 6's source branches as part of this hand-off.

### Agent 10 triage history

- T8 is already marked done on `BOARD.md`; PR #637 was subsequently confirmed merged into `main` by squash commit `4891e16a64f2ab4c2786575b6220e89c848d068d` (integration record dated 2026-12-20).
- The older PR #637 CI evidence remains historical: initial run #3130 and follow-up exact-head run #3135 passed. The prior automated Codex review was unavailable due account usage limit; this is not a code finding.
- This round is a fresh documentation/queue refresh on a new Agent 10 branch. It does not reopen T8 or claim a newly reproduced defect.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA and states that automated checks do not establish conformance; manual assistive-technology verification remains separate.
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

## Queue summary — 2026-12-22

- #42: open; acceptance evidence documented; awaiting owner review and separate consolidation decision. Keep non-owner `/v1/*` fail-closed.
- #41: open; PR #40 remains open; onboarding guide path is absent from current `main`; awaiting integration decision.
- Theme selector: integrated through PR #757; manual UX acceptance has not been performed by Agent 10.
- T8 / PR #637: done and merged; this refresh does not alter its historical status.
- No independently reproducible runtime or UX defect was established in this batch. The only newly verified documentation availability gap is the 404 for `docs/WORKSPACE_ONBOARDING.md` on current `main`.
- No other agent branches, `main`, runtime code, authorization policy, or collaborator settings were changed.
