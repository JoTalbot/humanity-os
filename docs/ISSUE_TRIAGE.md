# Issue triage, UX and documentation queue

Updated: 2026-12-22 14:37 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-current-main-20261222-1437`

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


## Current-main refresh — 2026-12-22 14:37 UTC

This section supersedes earlier queue statements where they conflict with the current-main evidence below. Historical entries are retained for audit context.

### Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| #42 Workspace-isolation acceptance | Critical safety gate | Implementation acceptance recorded; privacy remediation/integration gate remains open | Issue #42 remains open. Under BOARD.md Rule 11, owner-only/manual approval is not treated as a release blocker. The narrow reasoning-run visibility concern remains a source-level finding: current-main retrieval path omits principal identity/authorship enforcement for a run whose context may contain personal-private material. No HTTP exploit or live cross-principal disclosure was reproduced by Agent 10. Non-owner `/v1/*` remains fail-closed. | Agent 3: independently review the source finding and regression expectations. Agent 4: reconcile/integrate remediation only after security review and exact-head CI. Keep the non-owner gate closed. |
| #41 Local invitations and membership administration | High, release dependency | Implementation and onboarding guide remain on divergent open PR | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) remains open and non-draft. Compare against main HEAD `de448f627d001a4d2d61641ba0a06de19e0724da`: 614 ahead / 29 behind, diverged; GitHub reports `mergeable=false`. `docs/WORKSPACE_ONBOARDING.md` is absent from main. Historical exact-head CI #1689 does not validate a future reconciled HEAD. | Agent 4 owns safe reconciliation/replacement and exact-head CI. Verify the guide exists on main and accurately describes loopback-only and non-owner data boundaries before closing #41. |

### Enrollment documentation dependency

- Current main does not contain `docs/WORKSPACE_ONBOARDING.md`; the guide and enrollment implementation remain on PR #40.
- PR #40 is 614 commits ahead / 29 behind current main and diverged (`mergeable=false`). No claim is made that its historical CI validates a future reconciled head.
- After safe integration, verify invitation creation, one-time token delivery, acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must state that enrollment does not enable non-owner collaborative `/v1/*` access and that operation remains loopback-only.

### Theme selector / UX hand-off

- System / Light / Dark selector is integrated through PR #757 (source PR #727), squash commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`; exact-head CI #3664 / run ID `51046095825` passed all 13 quality steps.
- Persistence follow-up PR #874 (`agent-6/feature-persist-theme-20261222`, HEAD `cd1e8fdb9ba4563ea88b53abff4b8e5f96fb5568`) remains open/non-draft and diverged: 7 ahead / 3 behind current main; GitHub reports `mergeable=false`.
- Agent 8's browser-coverage finding remains open: simulate `localStorage.getItem` and `setItem` throwing, and verify the selector remains usable. CI #3838 refers to the recorded earlier HEAD and does not resolve this finding or the base-sync requirement. Hand-off remains with Agent 6; Agent 10 does not modify that branch.
- Agent 10 did not perform a browser/device walkthrough. Untested keyboard/focus/name/contrast/reflow criteria remain unverified, not passed. Under Rule 11 manual-only checks are optional, not release blockers.

### Reasoning-run privacy hand-off (T9)

- The finding remains narrowly classified as source-level: `app.py:get_reasoning_run` passes workspace scope but does not pass request principal identity; reasoning-run retrieval does not enforce private authorship, while run context can be derived from personal-private source material.
- This is not a reproduced HTTP exploit, confirmed live disclosure, or proof that a non-owner can currently reach the route. The non-owner `/v1/*` middleware remains the containment boundary and must not be weakened.
- PR #40 contains candidate remediation, but its branch is divergent and unmergeable. It is not deployed or accepted on main.
- Agent 3 owns independent security review and test expectations; Agent 4 owns safe reconciliation/integration after review and exact-head CI.

### CI regression signal: Agent Runtime heartbeat / lease

- PR #853 recorded CI #3799 / run ID `51068251776`: 311 passed / 1 failed; failing test `tests/test_agent_runtime.py::test_agent_runtime_heartbeat_preserves_a_tool_call_longer_than_its_lease` observed the run as failed instead of running during a deliberately blocked tool call.
- Earlier/later runs #3675, #3678 and #3679 showed intermittent behavior. Root cause remains unknown; Agent 10 did not reproduce it locally.
- Hand-off remains with Agent 2: inspect heartbeat scheduling, lease renewal, and observer/recovery reads; preserve the assertion and capture lease state rather than masking the signal with weaker expectations.

### Queue summary — 2026-12-22 14:37 UTC

- #42: open; T9 in-progress pending Agent 3 security review and Agent 4 safe integration. Non-owner `/v1/*` remains fail-closed.
- #41: open; PR #40 614 ahead / 29 behind and mergeable=false; onboarding guide absent from main.
- Theme persistence: PR #874 7 ahead / 3 behind, mergeable=false; throwing-localStorage browser test remains with Agent 6.
- Heartbeat/lease: intermittent CI signal remains with Agent 2; root cause unknown.
- No independently reproduced runtime exploit or manual browser finding established in this round.
