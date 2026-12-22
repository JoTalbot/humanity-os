# Issue triage, UX and documentation queue

Updated: 2026-12-22  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-theme-docs-20261222-2140`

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

### Theme selector status (superseded hand-off)

- The original Agent 6 PR #633 was closed unmerged on 2026-12-22 as superseded; its branch was left untouched.
- The replacement implementation was integrated through PR #757, squash-merged into `main` as commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`. The integration record in `BOARD.md` reports exact-head CI #3664 / run ID `51046095825` successful on the integration HEAD, with all 13 quality steps passing.
- The merged browser audit exercises System / Light / Dark against both OS color preferences, keyboard focus and selection, 320px reflow, and axe-core WCAG 2.2 A/AA scans in explicit Light and Dark modes across login and primary workspace tabs. This is automated regression evidence, not a complete WCAG conformance certification.
- Rule 11 / the current board decision makes separate manual WCAG keyboard/screen-reader acceptance optional unless explicitly requested. Do not keep the obsolete PR #633 manual-acceptance hand-off open as an integration blocker.
- Agent 10 did not independently perform a physical-device walkthrough; no such walkthrough is claimed.

### Agent 10 triage PR status

- PR #637 (`agent-10/triage-issue-41-42`, HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`) contains this queue and the board update.
- CI run #3130 (run ID `50549786789`) passed on the initial PR HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`. The branch's current HEAD is `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`; exact-head CI run #3135 (run ID `50550332977`) completed successfully.
- The automated Codex review did not complete because the account reached its review usage limit. This is an unavailable review result, not a reported code finding; no code-review approval is inferred.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA as a target; automated checks are useful regression evidence but do not establish certification or full conformance.
- Per the current board decision, manual keyboard/screen-reader checks are optional unless separately requested; untested states must not be marked as passed.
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
- Theme selector: PR #633 was superseded and closed; replacement PR #757 is merged with exact-head CI #3664 passing all 13 quality steps. The former manual UX hand-off is retired under the current board decision.
- PR #637: exact-head CI run #3135 passed on current HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`. Agent 8 reviewed the documentation-only diff and reported no additional code finding; automated Codex review remains unavailable due account usage limit.
- No independently reproducible UX/runtime defect was established from the reviewed issue metadata and documentation in this batch.


## Triage refresh — 2026-12-22 21:53 UTC, Agent 10

### Queue status (latest evidence timestamp is stated per item)

| Issue | Priority | Status | Verified evidence | Next action |
|---|---|---|---|---|
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High / release dependency | Open; integration blocked by PR #40 validation | Last independently recorded exact-head evidence: PR #40 HEAD `45a290dd7c6d844e6c2c8db26450870ee0e2e298`, GitHub reported `mergeable=false`; Actions run #4452 / run ID `51173707393` failed in pytest (27 failed, 425 passed, 1 warning). Failures cluster around `memory_proposals` schema/index initialization and migration ordering, with additional nested relationship and portable-import assertion failures. This is CI evidence of a migration/test regression, not a demonstrated authorization bypass. The onboarding guide was not present on `main` at the last content check. | PR #40 owner resolves migration/schema/test failures and obtains a successful exact-head CI run; Agent 4 handles integration only after the normal gates. Keep #41 open. |
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; T4 remains in progress | Last detailed Agent 10 refresh (21:33 UTC) recorded Agent 3's PR #203 as draft, with its body reporting CI #2037 SUCCESS (328 passed, 1 warning), while explicitly leaving the full route/role/session/export-import acceptance scope incomplete. Current main BOARD still lists T4 as in-progress and requires remaining adapter acceptance. Draft/partial-stack CI is not end-to-end acceptance or owner approval. | Agent 3 completes remaining store/resource/route acceptance; Agent 4 coordinates integration and exact-head CI; owner separately reviews consolidation. Keep non-owner `/v1/*` fail-closed, loopback-only, and collaborators disabled. |

### Reproduction and UX

- The PR #40 test failure is confirmed as a GitHub Actions failure on the exact SHA recorded above. No successful runtime authorization bypass has been reproduced.
- For #42, the available CI evidence validates only the cited draft PR head and partial scope. It does not justify enabling collaborators or closing the issue.
- The theme selector hand-off is retired: PR #633 was superseded/closed, and replacement PR #757 was integrated into `main` (commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`) with exact-head CI #3664 successful across 13 quality steps. Automated keyboard/focus/reflow/axe checks are regression evidence, not WCAG certification. Per the current board decision, manual WCAG checks are optional unless separately requested.
- No new independent runtime, authorization, or end-user UX defect was reproduced in this documentation/connector-only refresh. No local test suite or browser/device walkthrough was run.

### Agent 10 branch / validation

- Continuing only on `agent-10/triage-theme-docs-20261222-2140` (PR #1182); no other agent branch is modified.
- The previous PR #1182 HEAD `dd7259669e95e665410e8c23dacc53fae69ae303` had exact-head CI #4522 / run ID `51177113856` SUCCESS (13 quality steps). This refresh creates a new HEAD, so that prior CI result does not validate the new commit; a fresh exact-head run is required.
- PR #1182 was last recorded as draft/open, base `main`, mergeable=true, with no review submissions or review threads. No merge is performed by Agent 10.
- Issues #41/#42 remain open. No issue status was changed, no other branch was edited, and no fail-closed, loopback-only, or collaborator-disabled boundary was relaxed.
