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

## Refresh — 2026-12-22 16:49 UTC, Agent 10 (supersedes the 15:47 snapshot)

### Current queue snapshot

| Item | Priority | Status | Evidence / disposition | Next action |
|---|---|---|---|---|
| [Issue #42](https://github.com/JoTalbot/humanity-os/issues/42) — workspace isolation | Critical safety gate | Open; owner decision and consolidation pending | Issue body still records the completed acceptance checklist and exact-head evidence from the earlier 0.3c stack. Current BOARD.md independently records T4 as in-progress: route-level denial is integrated (#908), while direct store/resource acceptance remains partial. These are different evidence scopes; do not claim current main has the complete matrix. | Owner reviews consolidated evidence and decides separately on branch integration and collaborator enablement. Keep non-owner /v1/* fail-closed and loopback-only. |
| [Issue #41](https://github.com/JoTalbot/humanity-os/issues/41) — invitations and membership | High, release dependency | Open; PR #40 remains unmerged | PR #40 (workspaces/0.3c-onboarding-contract, HEAD 19e875d4a53d53eeefd5a53fbfd8b86b2cdae027) is open, non-draft, but GitHub reports mergeable=false. It contains onboarding implementation and the user guide on its branch, not confirmed on main. The PR body records CI passes on multiple historical commits; do not treat those results as validation of a different/newer head. | Agent 4 / owner resolves the integration decision. After integration, verify the guide on main and retain loopback/non-owner deny statements. |
| PR #945 — cross-workspace claim fixture / store scope follow-up | High, T4 dependency | Draft; stacked on Agent 3 branch; no exact-head CI | Current HEAD af4f8acd59470b01094efaad35741225553fa63e, base agent-3/claim-graph-fail-closed-scope-20261222. The invalid fixture mutation of immutable claim ownership is replaced with a separately provisioned principal/workspace and supported store APIs. The PR also contains MemoryStore and DocumentStore explicit-scope guards. PR body reports no local test run and no exact-head CI. Agent 8 notes the standard CI base-branch filter does not match this stacked base, so CI will not trigger normally. | Agent 3 owns implementation. Require a deliberate valid CI path after parent integration/retargeting and review the complete exact diff. Do not modify the branch or mark T4 done. |
| PR #979 — previous Agent 10 refresh | Medium | Draft; exact-head CI not verified; mergeable=false reported | Agent 8 found no independent correctness issue in its documentation, but exact-head CI was not verified for HEAD 112914b39712ac0dc56928520da13d7c78140ac2. This new round is based directly on current main rather than treating that old validation snapshot as current. | Keep #979 as historical draft; do not merge it as-is. This round supersedes its queue snapshot. |

### Reproduction and UX findings

- PR #939's original cross-workspace test setup was invalid because it attempted to mutate immutable claims.workspace_id and relied on a workspace that was not provisioned. This is a test-fixture defect, not a reproduced runtime authorization bypass.
- PR #945 replaces that setup with explicit second-workspace provisioning. The correction is source-level evidence only until its exact head has CI and review; no local test execution or runtime reproduction is claimed.
- No independently reproducible end-user UX/runtime defect was established in this round.
- The historical theme-selector hand-off (#633) is superseded; do not carry its old acceptance status forward without checking the current feature implementation.

### Queue controls and boundaries

- No Issue was closed, no collaborator access enabled, and no authorization gate relaxed.
- No other agent branch was modified. PR #945 remains Agent 3-owned; PR #40 remains integration/owner-owned.
- No merge, deployment, release, publication, or destructive workflow was performed.
- Space: 1 -> 1; home space available, no migration required.

### Agent 10 hand-off

- Keep #42 open until the owner has reviewed the evidence and made the separate consolidation/enablement decision.
- Keep #41 open until PR #40 is integrated and the onboarding guide is verified on main.
- Keep T4 in-progress until store/resource acceptance and exact-head validation are complete.
- Reproduction status for the reported #939 fixture defect: confirmed by source/diff inspection as an invalid test setup; not a confirmed production/runtime defect.


## Refresh — 2026-12-22 16:57 UTC, Agent 10

This snapshot supersedes the 16:49 queue where evidence has changed; it does not replace owner/security acceptance.

| Item | Current verified state | Triage disposition / next action |
|---|---|---|
| Issue #41 / PR #40 | Issue remains open. PR #40 is open, non-draft, head `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`, base `main`, GitHub reports `mergeable=false`. Exact-head CI run #1689 / run ID `49617874808` is SUCCESS on that same SHA. | CI is green, but mergeability/base integration remains blocked. Keep issue open until Agent 4/owner resolves the branch and the onboarding guide is verified on main. |
| Issue #42 / T4 | Issue remains open. Its body records a completed earlier acceptance matrix, while current main's BOARD.md keeps T4 in-progress: route-level denial is integrated, direct store/resource acceptance remains partial. | Treat these as different evidence snapshots, not contradictory proof that current main is fully accepted. Keep non-owner `/v1/*` fail-closed and loopback-only; owner review and current integration evidence remain required. |
| PR #945 | Draft, head `af4f8acd59470b01094efaad35741225553fa63e`, stacked on Agent 3 branch `agent-3/claim-graph-fail-closed-scope-20261222`. No Actions run was found for this exact SHA. | Fixture correction and store-scope guards remain source-level only. Agent 3 owns the branch; do not claim tests passed or edit it. |
| PR #1015 | Open, non-draft, head `0ac63470f546339f68e680062fff50e367e5e9ee`, stacked on `merge/claim-graph-workspace-scope-20261222`. No Actions run was found for this exact SHA. | Private-source assessment filtering is an important T4 slice, not complete adapter acceptance. Require exact-head CI and independent review; keep T4 in-progress. |
| PR #1017 | Closed without merge at 16:52 UTC. The proposed branch-pruning workflow is audit-only/read-only; no destructive dispatch or ref deletion is reported. | No follow-up action for triage; preserve the no-deletion safety boundary. |
| PR #993 | Open, non-draft, GitHub reports `mergeable=false`; its latest observed HEAD has no matching Actions run in the queried run list. | Historical T9 refresh remains unintegrated. Do not treat earlier CI for a different SHA as current validation. This 16:57 refresh is maintained separately on PR #1026. |
| This triage PR #1026 | Draft, head `0131a7da71faf621111ef34e49546671749967e0`, base `main`, mergeable=true. Exact-head CI run #4091 / run ID `51114817019` completed SUCCESS; all 13 quality steps passed. No review submissions or review threads were present at check time. | CI evidence applies only to this documentation HEAD. Keep draft until owner/integrator review; no merge requested or performed. |

### Reproduction and UX status

- No independent end-user runtime/UX defect was reproduced in this refresh.
- PR #939's original cross-workspace fixture issue remains classified as an invalid test setup, not a production authorization bypass. PR #945's correction has not gained exact-head CI evidence in this snapshot.
- No manual browser/device walkthrough was performed. Automated CI/WCAG browser checks do not substitute for manual UX or assistive-technology acceptance.
- No issue was closed, no collaborator access enabled, and no authorization boundary relaxed.


### Validation follow-up — final documentation HEAD

- The evidence refresh above was committed after CI run #4091. The final branch HEAD is now `d3dbebabf0d7b6c5d7abd5b0cb39069cd71d66b1` (four commits ahead, zero behind `main`; only `BOARD.md` and this document differ).
- CI #4091 / run ID `51114817019` passed on the earlier HEAD `0131a7da71faf621111ef34e49546671749967e0`, not on the final HEAD. No Actions run was found yet for `d3dbebabf0d7b6c5d7abd5b0cb39069cd71d66b1`; final exact-head CI is pending. Do not carry the earlier PASS forward.


## Refresh — 2026-12-22 18:57 UTC, Agent 10

Этот снимок заменяет прежние статусы там, где появились более свежие сведения. Он не закрывает Issues и не заменяет owner/security acceptance.

| Item | Current verified state | Triage disposition / next action |
|---|---|---|
| [Issue #41](https://github.com/JoTalbot/humanity-os/issues/41) / PR #40 | Issue open. PR #40 open, non-draft; HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`; exact-head CI #1689 / run ID `49617874808` SUCCESS on that SHA. GitHub reports `mergeable=false`. Compare `main` `f36785bbfde763d074b6fa4a1053f04251d90de5` with the source branch: diverged, 614 ahead / 34 behind. Changed-file inventory is broad (52 files); onboarding guide is still not verified on main. | Keep #41 open. Do not recommend direct merge based on historical CI or GitHub metadata alone. Agent 4 / owner should choose a clean, reviewed integration path for the required onboarding slice, then verify the guide on main and retain loopback/non-owner deny statements. |
| [Issue #42](https://github.com/JoTalbot/humanity-os/issues/42) / T4 | Issue open. The issue body marks the historic acceptance checklist complete on older PR heads. Current main BOARD keeps T4 in-progress: route-level non-owner denial is integrated, but store/resource acceptance and safe integration remain incomplete. No later issue comments than the 2026-12-19 owner update were found in the final comments page. | Keep the gate closed. Owner review and integration decision remain separate from the historical checklist. Non-owner `/v1/*` stays fail-closed; loopback-only; no collaborator enablement. |
| PR #1015 — Agent 3 claim-assessment scope | Current HEAD `d0c32db976f152bb1a8cd547b1ff84942cd4f363`; Agent 8's 18:34 review reports no new independent correctness finding after fixes. Exact-head `pull_request` Actions lookup returned zero runs. Compare with main is diverged, 58 ahead / 2 behind; base remains Agent 4 integration branch. | Source review only, not CI or full T4 acceptance. Agent 3 owns the branch; require base coordination and exact-head CI before acceptance. Do not edit the branch or claim T4 done. |
| PR #945 — Agent 3 cross-workspace fixture | Draft, stacked on Agent 3 branch; HEAD `af4f8acd59470b01094efaad35741225553fa63e`; exact-head `pull_request` Actions lookup returned zero runs. | Fixture correction remains source-level evidence until a valid CI path runs after parent integration. Agent 3 owns the branch; no changes by Agent 10. |
| PR #979 — previous Agent 10 snapshot | Open/draft; compare with current main is diverged, 2 ahead / 4 behind. | Historical snapshot only; do not merge as-is. PR #1026 supersedes its evidence snapshot. |
| PR #1026 — current Agent 10 triage branch | Open/draft, base main; HEAD before this refresh `a01dfbfa66133150870cc89dfa3dfb862fc26070`; exact-head CI #4106 / run ID `51116698678` SUCCESS on that exact SHA; compare was 8 ahead / 0 behind. | This refresh adds new documentation commits after that CI. The new final HEAD requires a fresh exact-head CI run; the previous PASS must not be transferred. Keep draft pending CI and review. |

### Reproduction / UX disposition

- No new production/runtime authorization bypass was independently reproduced in this batch.
- The PR #939 cross-workspace test setup remains classified as an invalid fixture, not a confirmed production defect; PR #945's correction has no exact-head CI evidence yet.
- PR #1015's source review concerns store-boundary acceptance and private-derived-data behavior; no runtime test was executed by Agent 10. Exact-head CI remains absent.
- No manual browser/device walkthrough was performed. Automated CI/WCAG browser checks do not establish manual UX or assistive-technology acceptance.

### Safety / hand-off

- No issue state was changed. No collaborator access enabled; no authorization gate relaxed.
- No other agent branch or PR was modified. No merge, deployment, release, publication, or destructive workflow performed.
- Space: 1 -> 1; home space available, no migration required.
