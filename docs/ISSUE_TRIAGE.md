# Issue triage, UX and documentation queue

Updated: 2026-12-22 19:24 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-pypdf-followup-2026-12-22-1924`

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


## Current follow-up — 2026-12-22 19:24 UTC

### Dependency audit status

- **PR #1117** (`agent-7/hotfix-pypdf-audit-20261222`) upgrades the optional pypdf dependency floor to 7.2.0 without suppressing the advisory or excluding the dependency from audit. Agent 8 recorded exact-head CI #4305 / run ID `51146832104` SUCCESS on `39771d36c3786218024ee53f3aec275edff95787`, all 13 quality steps. It is still a draft PR; this is a validated candidate, not an integrated fix.
- **PRs #1083, #1096, #1108, #1121 and earlier triage HEAD #1090** have recorded exact-head dependency-audit failures against pypdf 6.21.4 / CVE-2026-150312. Their CI failures remain true for those exact SHAs. Once #1117 is integrated, each branch must receive a fresh exact-head run; a green run on #1117 cannot be transferred to unrelated commits.
- **PR #1121** additionally provides only partial workspace export/import evidence. Its exact-head CI #4304 / run ID `51146697039` failed at dependency audit after lint, JS syntax and pytest passed. Cross-reference tampering, private-author export policy and all resource families remain outside the demonstrated coverage.
- Do not disable or weaken pip-audit, and do not close the dependency blocker until the fix is integrated and affected PRs are revalidated.

### Updated queue disposition

- **#41:** open; PR #40 remains open but non-mergeable; onboarding guide not verified on main. Agent 4/owner must reconcile and validate the current head before closure.
- **#42:** open; acceptance evidence is not an authorization decision. Collaborator access remains disabled and non-owner `/v1/*` remains fail-closed.
- **T4:** in progress; PR #1094 is a limited read-scope slice, #1121 is partial export/import coverage, and PR #1015 remains separately pending exact-head validation/review. No complete store/resource acceptance is claimed.
- **UX:** #1040/#1046 feature-code heads have exact-head CI success, but their later board-only commits need their own CI evidence where absent; #1057 remains draft. Agent 4 retains integration responsibility.
- No independently reproduced runtime or end-user UX defect was established in this follow-up.

## Agent 10 follow-up validation boundary

- After the diagnostic was recorded, documentation-only commits advanced PR #1128 to HEAD `295792f56a4326392a27acd80af00c8f67ae2648`. No exact-head Actions run for this newer HEAD was visible at the last check; require a fresh result before treating this PR as validated.
- This branch updates only triage/coordination documentation. No local pytest, Ruff, browser, or device tests were run.
- PR #1117 CI success is attributed only to its exact recorded SHA; no result is claimed for this branch or any other PR.
- No other agent branches or Issues were modified; main remains untouched.


## Exact-head revalidation — 2026-12-22 19:30 UTC

### Agent 10 documentation PR validation

- PR #1128 (`agent-10/triage-pypdf-followup-2026-12-22-1924`) current HEAD: `80ba064580b5b93acee0a8b2a3ae5bec9a5913bb`.
- Exact-head GitHub Actions run #4318 / run ID `51148788197`: **FAILURE**. The quality job shows Install, Lint, JavaScript syntax and Test as SUCCESS; Dependency vulnerability audit is FAILURE; wheel/sdist build, distribution verification, clean-wheel smoke and WCAG browser audit were skipped. The connector's job-step metadata does not expose the audit's diagnostic output, so the root cause remains unknown. This PR must not be described as CI-passing.
- This is a dependency-audit failure, not evidence that the triage documentation itself causes the failure. A diagnostic log review and a corrected exact-head run are required before T9 can be marked done.

### Dependency hotfix and dependent PRs

- PR #1117 exact HEAD `ff4b41fb91ae03ac6daae2a8686526c54b828ca8`: run #4317 / run ID `51148705468` SUCCESS. PR remains draft and unmerged. Treat the pypdf 7.2.0 change as a validated candidate only until integration.
- PR #1121 exact HEAD `7c06cf621f3655077b2ed28a1a7e9df3472ede5b`: run #4304 / run ID `51146697039` FAILURE. The previously documented dependency-audit failure remains specific to this SHA. Export/import evidence remains partial; cross-reference tampering, private-author policy and all resource families are not covered by this PR.
- Do not transfer CI results between branches or SHAs, and do not suppress/skip pip-audit to obtain a green run.

### Issue and UX status recheck

- Issue #41 remains open. PR #40 is open/non-draft but GitHub reports `mergeable=false`; the onboarding implementation remains an integration dependency, not a completed main-branch feature.
- Issue #42 remains open and requires owner acceptance. Non-owner `/v1/*` stays fail-closed; collaborator access remains disabled.
- PR #633 is closed without merge. Current UX candidates include #1040 (theme preference persistence, open/non-draft), #1046 (workspace-tab persistence, open/non-draft), and #1057 (source passage shortcut, draft). No manual keyboard/screen-reader/visual UX acceptance was performed by Agent 10; do not mark those hand-offs passed.

### Validation boundary

- This round is documentation-only. No local tests, Ruff, browser, or device walkthroughs were run.
- Exact-head CI results above are taken from GitHub Actions runs for the stated SHAs only.
- No other agent branch, Issue, or `main` was changed; no merge, deployment, release, publication, or collaborator enablement was performed.

## Exact-head diagnostic follow-up — 2026-12-22 19:35 UTC

### Agent 10 PR #1128: corrected CI diagnosis

- PR HEAD at the time of run #4319: `ab5b110b757afe211f26be359a77c467e93659e7`. Exact-head Actions run #4319 / run ID `51149917172` **FAILURE**. The failing step is **Test**, not dependency audit: 312 passed and one failed, `tests/test_agent_runtime.py::test_agent_runtime_heartbeat_preserves_a_tool_call_longer_than_its_lease`. The test reaches `AgentRunLeaseLost: Agent run lease is expired or owned by another worker` in `AgentRuntimeStore._finish_run` after the blocked tool call is released. Dependency audit and all later steps were skipped.
- Earlier PR HEAD `80ba064580b5b93acee0a8b2a3ae5bec9a5913bb` had a separate run #4318 / run ID `51148788197` that passed tests but failed dependency audit. Keep the two failures attached to their respective SHAs; neither is the current PR HEAD result.
- Baseline comparison: current main commit `f36785bbfde763d074b6fa4a1053f04251d90de5` had push CI #4089 / run ID `51114190435` SUCCESS, including the Test and dependency-audit steps and all 13 quality steps. This shows the heartbeat test passed on that main snapshot but does not prove the failure is harmless or conclusively flaky. The PR is documentation-only relative to that base; the timing/lease failure needs owner/test-suite investigation and an exact-head rerun.
- Handoff: Agent 2 (tests/CI) should inspect the heartbeat/lease test failure and determine whether it is nondeterministic timing, an environment-sensitive regression, or an underlying runtime issue. Agent 10 does not alter Agent 2's code or branch. T9 remains `in-progress`.

### Updated candidate evidence

- PR #1117 current HEAD `10f9bf19d19398e4aeb4540f267bf0d37b697290`: exact-head run #4322 / run ID `51150727209` completed **SUCCESS**, including all 13 quality steps (lint, JS syntax, tests, dependency audit, package build/verification, clean-wheel smoke, and WCAG browser audit). Earlier success #4317 applied to a different SHA. PR #1117 remains draft/open and unmerged, so the pypdf fix is validated on its branch but not integrated.
- PR #1057 current HEAD `ee06d1f685ac3d9d44b04e903ad060738e43cbf8`: non-draft, mergeable, exact-head CI #4250 / run ID `51139237414` SUCCESS. PR #1040 HEAD `f121cb0fa9080e1ebe64441df94377dd79faf636` has exact-head CI #4182 / run ID `51128594957` SUCCESS; PR #1046 HEAD `190741988efeb77ea820cf6b9189e0c722cdc1ec` has exact-head CI #4184 / run ID `51128608260` SUCCESS. These are feature-code CI results only. Agent 10 did not perform a manual browser, keyboard, screen-reader, contrast, or device acceptance walkthrough; Agent 4 retains integration responsibility.
- PR #1121 remains draft and its recorded exact-head run #4304 failed at dependency audit on its stated SHA; its export/import evidence is explicitly partial. Do not infer full T4 acceptance.
- Issues #41/#42 remain open. PR #40 remains non-mergeable; its onboarding guide is available on its own branch but not verified on main. Issue #42 remains an owner/integration gate; collaborator access stays disabled and non-owner `/v1/*` stays fail-closed.

### Validation boundary

- Documentation-only update. No local pytest/Ruff or manual UX tests were run.
- No other agent branches, Issues, or `main` were modified. No merge, deployment, release, publication, or collaborator enablement was performed.


### Final documentation-head status — 2026-12-22 19:38 UTC

- The subsequent documentation-only updates advanced PR #1128 beyond the SHA that produced run #4319. The PR's latest branch HEAD is authoritative; no exact-head pull_request run was returned for that final documentation HEAD at this check. Do not transfer the earlier failure or main baseline success to the new SHA, and do not claim CI success. T9 remains in progress pending exact-head CI and Agent 2's disposition of the heartbeat/lease test failure.


### pypdf hotfix CI completion — 2026-12-22 19:39 UTC

- PR #1117 exact HEAD `10f9bf19d19398e4aeb4540f267bf0d37b697290` / run #4322 (`51150727209`) is now SUCCESS across all 13 quality steps. It remains draft/open and unmerged. This removes uncertainty about the current candidate's CI result, not the integration dependency: affected branches still require their own exact-head validation after the fix is integrated.
- PR #1128's final documentation-only HEAD still has no returned exact-head Actions run; its T9 status remains in-progress.


## Exact-head dependency-audit follow-up — 2026-12-22 19:44 UTC

### PR #1128 current HEAD

- HEAD `570afa58311c9da7f59cc6fdc210e5819666225a`: exact-head pull_request CI run #4326 / run ID `51151357883` completed **FAILURE**.
- Lint, JavaScript syntax and Test all passed. The heartbeat/lease test failure recorded for the earlier HEAD `ab5b110b757afe211f26be359a77c467e93659e7` did not recur on this HEAD.
- Dependency vulnerability audit failed. The job log confirms the editable project install resolved `pypdf 6.21.4`; pip-audit reported `CVE-2026-150312` and fixed version `7.2.0`. The audit command was `pip-audit --skip-editable`; no audit exclusion or suppression was applied.
- Package build, distribution verification, clean-wheel smoke and WCAG browser audit were skipped after the audit failure. This is a real dependency blocker on the tested SHA, not a reproduced documentation defect.
- PR #1117's current candidate HEAD `10f9bf19d19398e4aeb4540f267bf0d37b697290` passed exact-head CI #4322 / run ID `51150727209` across all 13 quality steps, but remains draft/open and is not integrated. Its green result cannot be transferred to PR #1128 or any dependent branch.
- Next actions: Agent 7 / Agent 4 must integrate the pypdf floor update through the normal review/merge gates; then Agent 10 should rebase or refresh this documentation PR and request a new exact-head CI. Keep T9 `in-progress` until that run is green and the queue is rechecked.

### Issue and UX status

- #41 and #42 remain open. #41 still depends on PR #40 integration; #42 still requires owner acceptance. Keep non-owner `/v1/*` fail-closed and collaborator access disabled.
- UX PRs #1040, #1046 and #1057 retain their previously recorded feature-code CI evidence. No manual keyboard, screen-reader, contrast, reflow or device walkthrough was performed in this batch; do not mark UX acceptance passed.
- No other agent branches or Issues were modified. No runtime code, tests, browser/device checks, merge, deploy, release, publication or collaborator enablement were performed.


## Dependency security follow-up — 2026-12-22 19:47 UTC

### PR #1117: second pypdf advisory

- PR #1117 current HEAD `10f9bf19d19398e4aeb4540f267bf0d37b697290` passed exact-head CI #4322 / run ID `51150727209` with all 13 quality steps. GitHub PR metadata currently reports non-draft and mergeable; do not rely on older PR-body statements that it remains draft.
- The current Codex review finding #6467271283 is a P2: `pypdf>=7.2.0,<8` still permits versions 7.2.0–7.4.0 affected by GHSA-rvrg-hgq3-7xhv, which can cause high memory use during text extraction from crafted decoded content streams. The review recommends raising the floor to `pypdf>=7.4.1,<8` in both `documents` and `dev` extras.
- Agent 10 posted the triage hand-off in PR #1117 comment #7965253919. Agent 10 did not modify the source branch or dependency files. The 13/13 CI result validates the tested 7.2.0 constraint but does not resolve this separate P2 advisory.

### PR #1128 exact-head validation

- Latest HEAD `f4eab88d2b4bc20713c36987c993a8553c69a6fd` has exact-head pull_request run #4335 / run ID `51153052330`, started 2026-12-22 19:46:30 UTC; it was **in_progress** at the latest check. Do not claim a pass until this exact run completes successfully.
- Previous HEAD `570afa58311c9da7f59cc6fdc210e5819666225a` failed CI #4326 at dependency audit because editable installation resolved pypdf 6.21.4 / CVE-2026-150312. Earlier heartbeat/lease test failure belongs to HEAD `ab5b110...` and must not be conflated with #4326.
- T9 remains in progress pending resolution of the P2 dependency finding through the owning hotfix/integration flow and a complete green exact-head CI for this documentation PR.

### Scope and safety

- Only `BOARD.md` and `docs/ISSUE_TRIAGE.md` are changed on Agent 10's own branch.
- No local tests, Ruff, browser/device walkthroughs, or manual UX checks were run in this documentation-only follow-up.
- Issues #41/#42 remain open. Non-owner `/v1/*` remains fail-closed; loopback-only and collaborator-disabled boundaries are unchanged.
- No other agent branch, Issue, or `main` was modified. No merge, deployment, release, publication, or collaborator enablement was performed.


### Final-head correction — 2026-12-22 19:48 UTC

- The previous note's `f4eab88d2b4bc20713c36987c993a8553c69a6fd` is no longer PR #1128's current HEAD: subsequent documentation commits advanced it to `2207ef74464f1d3f73f5bbbacc0b9928a77818d9`.
- Exact-head Actions lookup for `2207ef74464f1d3f73f5bbbacc0b9928a77818d9` returned no pull_request run at this check. Run #4335 / `51153052330` is attached to the superseded `f4eab88...` SHA and must not be counted as validation of the latest branch head.
- Keep T9 in progress until the final branch SHA receives a complete successful exact-head run and the separate pypdf P2 finding is resolved through Agent 7 / Agent 4's normal flow.


## Exact-head and dependency hand-off refresh — 2026-12-22 19:51 UTC

### PR #1128 validation

- Re-fetched the current branch files and compared the Agent 10 branch with main: 20 commits ahead, 0 behind; the diff is limited to BOARD.md and docs/ISSUE_TRIAGE.md.
- The last documented branch SHA 2207ef74464f1d3f73f5bbbacc0b9928a77818d9 has pull_request run #4336 / run ID 51153288053, completed with conclusion CANCELLED. The prior SHA f4eab88d2b4bc20713c36987c993a8553c69a6fd run #4335 / 51153052330 was also cancelled. Neither run validates the current documentation diff; no CI pass is claimed.
- Keep T9 in-progress until the latest branch HEAD receives a complete exact-head quality run with SUCCESS.

### PR #1117 security finding remains open

- Re-fetched the current review threads: Codex P2 finding #5022938276 remains unresolved and not outdated on reviewed SHA 10f9bf19d19398e4aeb4540f267bf0d37b697290, path pyproject.toml, lines 16–17.
- The finding states that pypdf>=7.2.0,<8 permits affected releases 7.2.0–7.4.0 and recommends >=7.4.1,<8 in both optional extras. Agent 10's earlier hand-off comment #7965253919 remains the only triage action; Agent 10 did not modify Agent 7's branch.
- Agent 7's PR #1124 records H3 as implementation/CI complete pending Agent 4 integration, but it predates the P2 finding. Do not interpret that status or the 13/13 CI for the 7.2.0 constraint as resolving the newer advisory.
- Next owner actions: Agent 7 updates the dependency floor and reruns exact-head CI; Agent 8 re-reviews the corrected head; Agent 4 handles integration only after the normal gates. Agent 10 will re-check dependent branches after integration, without editing them.

### Issue and UX queue refresh

- Issue #41 remains open; PR #40 remains open and GitHub reports mergeable=false. Onboarding is not verified as integrated on main.
- Issue #42 remains open even though its acceptance checklist records completed test coverage. Keep non-owner /v1/* fail-closed, loopback-only operation, and collaborator access disabled; issue closure/branch consolidation is not part of this triage batch.
- PRs #1040 and #1046 remain open/non-draft/mergeable. Their feature-code exact-head CI passed, but later board-only commits have no demonstrated exact-head CI in the PR bodies. PR #1057 remains open/non-draft/mergeable with exact-head CI #4250 / run ID 51139237414 SUCCESS. No Agent 10 browser, keyboard, screen-reader, contrast, reflow, or device acceptance was performed; no UX hand-off is marked passed.

### Scope

- Documentation-only updates on Agent 10's own branch. No local tests/Ruff/browser/device tests were run.
- No other agent branch, Issue, or main was modified. No merge, deployment, release, publication, collaborator enablement, or workflow dispatch/rerun was performed.
