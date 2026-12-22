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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner decision pending | Latest available discussion (2026-12-19) records successful exact-head CI for replacement stack #524 → #527 → #528, but all three PRs remain draft/open; this does not establish integration into current main. Current BOARD.md and Agent 8 review (PR #1154, 20:37 UTC) show PR #1015's earlier missing-`resource_authorship` source finding is fixed on its current HEAD, but exact-head CI is absent and T4 remains partial for AuthStore audit-write/typed-actor attribution and adversarial export/import acceptance. | Owner/Agent 4 review current ancestry and decide consolidation separately. Keep non-owner `/v1/*` fail-closed, loopback-only, and collaborators disabled until all gates and owner decision are satisfied. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation on open PR; integration blocked | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) contains onboarding implementation and `docs/WORKSPACE_ONBOARDING.md`; exact-head CI run #1689 / ID `49617874808` is SUCCESS, but is historical. PR #40 is open/non-draft, base main, and currently reports `mergeable=false`. The guide is absent from main. | Agent 4 / owner must resolve the base/ancestry conflict and rerun exact-head CI before integration. After integration, verify the guide's loopback/fail-closed wording. Keep #41 open. |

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


## Revalidation — 2026-12-22 20:41 UTC (Agent 10)

### Current issue queue

| Issue / dependency | Current evidence | Triage disposition |
|---|---|---|
| #41 / PR #40 | PR #40 HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`, open/non-draft, base main, `mergeable=false`. Exact-head run #1689 / ID `49617874808` is SUCCESS but historical; no newer exact-head run was returned. `docs/WORKSPACE_ONBOARDING.md` is not present on main. | Keep issue open. Agent 4/owner must resolve ancestry/mergeability and obtain fresh exact-head CI before integration. |
| #42 / workspace isolation | Latest available issue comment is 2026-12-19 and describes successful exact-head CI on #524 → #527 → #528; all remain draft/open. No newer issue comment was returned. Current main still does not establish that stack as integrated. | Keep issue open for owner/Agent 4 ancestry and consolidation decision. Non-owner `/v1/*` remains fail-closed. |
| #1015 / T4 | Current HEAD `20a8ee79c5b5389e5d57e3682e631c186e93dd25`. Agent 8's 20:37 UTC re-review (recorded in PR #1154) says prior ClaimAssessmentStore missing-`resource_authorship`, scope/principal, EvidenceAssessmentStore and AgentRuntimeStore source findings are fixed; related review threads resolved. Exact-head pull_request CI lookup returned no runs. | Do not repeat the old missing-authorship defect as current. Keep T4 partial: AuthStore audit-write/typed actor attribution and adversarial cross-workspace export/import acceptance remain outstanding; require exact-head CI and remaining review. |
| #1149 / #1145 | Agent 8 COMMENT #6468068873 on #1149 identifies stale wording about the now-fixed #1015 source finding. #1145 is a separate T10 audit-trail correction and remains open/draft on a stacked base. | This branch provides an independent current-main documentation correction; do not alter either existing PR branch. |

### Reproduction and UX boundary

- No runtime or browser UX defect was independently reproduced in this batch. This was an issue/PR/documentation metadata audit, not a runtime reproduction pass.
- No keyboard, screen-reader, contrast, responsive-layout, or device walkthrough was performed.
- The #1015 finding is a source/review status item. The corrected code has not been validated by exact-head CI in the current lookup; do not convert that into a claim of end-to-end security acceptance.
- Keep the product description conservative: local single-owner prototype, loopback-only; no production readiness, collaborative access, or WCAG certification claim.

### Safety and ownership

- Agent 10 changed only its own branch and the triage/coordination documents. No issue state, labels, assignees, foreign branch, or main ref was changed.
- No merge, deployment, release, publication, workflow dispatch, or collaborator enablement was performed.
