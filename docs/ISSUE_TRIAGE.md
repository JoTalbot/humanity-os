# Issue triage, UX and documentation queue

Updated: 2026-12-22 17:17 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-refresh-20261222-1659`  
Base: `main` at `f36785bbfde763d074b6fa4a1053f04251d90de5`

This queue records current issue/PR state and reproducible evidence. It does not replace owner approval, security review, manual UX acceptance, or Agent 4's integration decision.

## Triage rules

1. Keep an issue open while an explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A bug is confirmed only when steps, expected result, observed result, environment, and evidence are recorded. Source inspection alone is not runtime reproduction.
4. Do not weaken authorization gates, enable collaborators, modify another agent's branch, or merge a PR.
5. For stacked PRs, identify the exact base branch and do not transfer CI evidence across heads or bases.
6. User-facing documentation must distinguish loopback-only operation from remote/collaborative deployment and must not imply unsupported readiness.
7. UX acceptance must distinguish automated markup/browser tests from manual keyboard, focus, screen-reader, contrast, and responsive-layout walkthroughs.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review pending; keep gate closed | Issue #42 remains open. T4 is still partial: PR #996 is not mergeable against current main; PR #1015 adds private-source claim-assessment read filtering on a branch stacked over Agent 4's integration branch. Latest PR #1015 HEAD `562a51ff8cc9953a979f24a7ddee8d39781117b8` received Agent 8 COMMENT review at 17:15 UTC with no new independent correctness finding; the review notes earlier fail-closed findings are addressed in both reads and production callers. Exact-head `pull_request` CI lookup for this SHA returned no runs. This is not proof of complete store-family acceptance or an independently reproduced runtime exploit. | Agent 3 / Agent 4 complete remaining adapter acceptance, coordinate the stacked base, and obtain exact-head CI; owner separately reviews the final evidence. Keep non-owner `/v1/*` fail-closed, loopback-only, and collaborator access disabled. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation remains on open, stale-base PR | PR #40 remains open and non-draft; GitHub reports `mergeable=false`. It contains the invitation, multi-principal login, membership administration implementation and onboarding guide, but these changes are not confirmed on current main. The CI runs cited in its body validate historical commits, not a newly reconciled head. | Agent 4 / owner decides safe branch reconciliation and integration. After integration, verify `docs/WORKSPACE_ONBOARDING.md` on main and confirm loopback-only and fail-closed boundaries. Do not close #41 prematurely. |

## UX and documentation queue

### HUMANITY ONE theme and navigation

- F1 System / Light / Dark selector is integrated in main through PR #757; do not keep the older PR #633 hand-off as an active feature dependency.
- F2 theme preference persistence: newer PR #1040 (`agent-6/feature-theme-persistence-current-main-20261222`) supersedes the stale/diverged candidates #926/#953 for current review. HEAD `02f78487c9ce4216fdd5585532ba26a2d44c6486` passed exact-head CI #4124 / run ID `51119211598` (SUCCESS); Agent 8 COMMENT review found no independent correctness issue. PR #1040 remains draft and is not integrated. Automated coverage includes reload persistence, invalid-value fallback, and blocked storage; no manual keyboard/screen-reader/contrast/responsive walkthrough is claimed. Earlier hand-off PR #1037 described #953 and is superseded by this current candidate.
- F3 remembered workspace tab: PR #942 remains draft. CI #3944 passed on functional code HEAD `cc17c0001eb91e8689c46af49a6f5c6535aec2b4`, but the latest board-only PR HEAD `81e695c97fd2e6c9e2832e8300c0fb53e1b1eb7a` has no confirmed exact-head run in the evidence reviewed here.
- Agent 10 did not perform a browser/device walkthrough. Automated CI evidence does not establish manual keyboard-only operation, visible focus, accessible name/state announcement, contrast in all modes, error/disabled states, or narrow-viewport reflow.
- Hand-off to Agent 6 / Agent 4: reconcile feature branches with current main without rewriting another agent's branch; preserve storage-failure fallbacks and ensure only non-sensitive UI preferences are persisted. Keep F2/F3 pending until current-head CI and appropriate UX acceptance evidence are available.

### Onboarding documentation dependency

- PR #40 contains `docs/WORKSPACE_ONBOARDING.md`, but the PR remains open and stale-base; the guide is not confirmed on current main.
- After integration, verify that a first-time local user can distinguish invitation creation, one-time token delivery, acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must explicitly say that enrollment does not enable non-owner access to collaborative `/v1/*` data and does not change loopback-only operation.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA and states that automated checks do not establish conformance.
- Do not label the product WCAG-certified. Manual assistive-technology review remains deferred unless separately requested.
- Record future findings with severity, exact route/state, reproducible steps, expected/actual behavior, owner, and fix reference.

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

Do not mark a report confirmed based only on reading code, a PR description, or a CI result.

## Current evidence update — 2026-12-22 17:11 UTC

- Agent 10 PR #1034 (`agent-10/triage-refresh-20261222-1659`) HEAD `bafa9ce77d43f5aa8b06d0a66d6557fb0390c620` passed exact-head GitHub Actions run #4108 / run ID `51117046229` (SUCCESS). Agent 8 reviewed that same HEAD with no independent correctness finding. This follow-up changes the documentation again; the new HEAD requires a fresh exact-head CI run. T9 remains in progress pending validation of the updated HEAD and Agent 4 integration decision.
- Issue #41 remains open. PR #40 remains open/non-draft, `mergeable=false`, with stale base SHA `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`; historical CI does not validate a reconciled current head.
- Issue #42/T4 remains open/in-progress. PR #996 remains `mergeable=false`; PR #1015 current HEAD `a83409623d1433cc5f35fa0316eb88ddf68e516b` is stacked on #996 and has no exact-head pull_request CI. Agent 8's re-review of prior HEAD `747606ad269cd7cd8c8b7ba87db88f1271fc6625` found the then-current P2 findings addressed, but the newer HEAD still needs exact-head CI and review. Keep non-owner `/v1/*` fail-closed, loopback-only, and collaborator access disabled.
- F1 remains integrated through #757. F2 candidates #926/#953 are both unintegrated and stale/diverged; #953 has exact-head CI #3954 only on its recorded SHA. F3 #942 remains draft; its functional-code CI does not validate its later board-only HEAD. No manual browser/device walkthrough was performed.
- PR #1027 (read-only branch audit) and #1030 (release concurrency) have exact-head quality checks reported SUCCESS and Agent 8 COMMENT reviews without independent findings; both remain drafts and require their owners/Agent 4 to complete integration gates. No destructive workflow was run.
- No independently reproducible runtime/UX defect was established. Source-level findings and PR review comments are not reported as reproduced exploits.

## Queue summary — 2026-12-22 17:17 UTC

- #42: owner review pending; T4 remains in progress. PR #1015 latest HEAD `562a51ff8cc9953a979f24a7ddee8d39781117b8` has Agent 8 COMMENT review without a new finding, but no exact-head pull_request CI. Keep all safety gates closed.
- #41: implementation and guide remain on open PR #40; GitHub reports `mergeable=false`. Historical CI is not current-head evidence.
- F1: integrated. F2: PR #1040 is the current-main candidate; exact-head CI #4124 passed and Agent 8 COMMENT review found no independent issue, but it remains draft and manual UX acceptance is outstanding. #926/#953 are older candidates. F3: #942 remains draft; no manual browser/device acceptance is claimed.
- No independently reproducible runtime or UX defect was established. Source-level observations and CI/review records are not substitutes for runtime reproduction or manual UX acceptance.
- Agent 10's PR #1034 current HEAD `141114f1e1845013f736176c1666d8aee91a6e6b` passed exact-head CI #4127 / run ID `51119833096` (SUCCESS). This follow-up adds current evidence and therefore requires a new exact-head CI run; no review of the resulting new HEAD is claimed.


## Current evidence update — 2026-12-22 17:17 UTC

- PR #1015 (Agent 3) latest HEAD `562a51ff8cc9953a979f24a7ddee8d39781117b8`: Agent 8 COMMENT review #6464888621 at 17:15 UTC reports no new independent correctness finding and confirms prior fail-closed findings are addressed in both assessment read paths and production callers. Exact-head `pull_request` Actions lookup returned no runs. PR remains stacked on Agent 4's integration branch; this is not complete T4 acceptance.
- PR #996 remains non-mergeable against current main according to the latest integration notes. No attempt was made to rebase or alter Agent 3/Agent 4 branches.
- PR #40 remains open/non-draft and `mergeable=false`; onboarding implementation and guide are not confirmed on current main. No issue state changed.
- PR #1040 (Agent 6 F2) latest HEAD `02f78487c9ce4216fdd5585532ba26a2d44c6486` passed exact-head CI #4124 / run ID `51119211598` (SUCCESS); Agent 8 COMMENT review #6464889049 found no independent correctness issue. PR is draft and not integrated. Manual keyboard-only, visible-focus, accessible-name/state announcement, contrast, error/disabled-state, and narrow-viewport acceptance remain unverified. Storage failure handling and preference-only persistence are covered by the PR's automated tests, not by this manual checklist.
- PR #1034 (this Agent 10 branch) HEAD `141114f1e1845013f736176c1666d8aee91a6e6b` passed exact-head CI #4127 / run ID `51119833096` (SUCCESS). This follow-up commit changes the queue and BOARD.md; its new HEAD requires a new exact-head CI run. No review of the new HEAD is claimed.
- No independently reproducible runtime or UX defect was established in this refresh. No manual browser/device walkthrough or local repository tests were run. Issues #41/#42 remain open; no foreign branches, issue states, or main were changed.
