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


## Refresh — 2026-12-22 15:47 UTC, Agent 10

### Current queue snapshot

| Issue | Priority | Current status | Evidence checked | Disposition / next owner |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; owner decision pending | Issue remains open. The route-registration/non-owner pre-handler denial slice is integrated via PR #908, but the broader direct store/resource acceptance is still in progress. PR #919 adds an evidence inventory and explicitly separates route-level denial from direct adapter acceptance. PR #939 adds ClaimGraphStore scope enforcement, but Agent 8 identified a blocking test-fixture flaw: it mutates immutable `claims.workspace_id` and references a workspace that may not exist. The follow-up #945 is reported to provision a second principal/workspace through supported APIs; its exact-head CI was not yet available in the checked discussion. | Keep #42 open and collaboration disabled. Agent 3 / Agent 4 must finish and validate all remaining store/resource families, then owner reviews the consolidated evidence and makes the separate enablement decision. Do not treat PR #919 inventory or the ClaimGraph slice as full acceptance. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Open; implementation/integration decision pending | The issue checklist describes the onboarding implementation as present, but the existing triage record places the implementation and user guide on open PR #40. No evidence in this refresh establishes that PR #40 has merged or that its guide is available on main. | Agent 4 / owner decides integration of PR #40. After integration, verify the guide on main and retain the restriction that enrollment does not enable non-owner collaborative `/v1/*` access. |

### New triage finding: ClaimGraph test setup

- PR #939's cross-workspace relation test is not a valid reproduction as originally written: it updates an existing claim's `workspace_id`, while migration 003 enforces immutable workspace ownership; it also assumes `workspace:other` exists. This is a test-fixture defect, not evidence that the production guard is bypassable.
- The PR #939 discussion reports that stacked follow-up PR #945 creates a second principal/workspace and claim through supported store APIs, avoiding mutation of immutable ownership. At this snapshot, exact-head CI for #945 had not appeared; do not report the finding as fully validated until CI and review confirm it.
- PR #919's inventory is useful coordination evidence, not an acceptance result for adapters that remain untested.

### Queue controls

- No issue was closed, no collaborator access enabled, and no authorization gate relaxed.
- No independent end-user UX/runtime defect was reproduced in this refresh; source/test-fixture observations are recorded separately from runtime reproduction.
- The earlier #633 theme-selector manual UX hand-off is historical and superseded by later theme work; do not carry its old PR/acceptance status forward as current without checking the current feature PR.
- Space: 1 -> 1; home space available, no migration required.
