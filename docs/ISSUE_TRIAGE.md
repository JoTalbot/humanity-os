# Issue triage, UX and documentation queue

Updated: 2026-12-22 16:59 UTC  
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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review pending; keep gate closed | Issue body marks the broad route/store/workspace acceptance matrix complete on historical PR #464 evidence, but current T4 work is still in progress. PR #996 is stale/diverged from main and not mergeable; PR #1015 adds fail-closed private-source claim-assessment reads on top of the integration branch for #996. PR #1015 is stacked on Agent 4's integration branch (parent PR #996, which remains stale/diverged and `mergeable=false`). Current source HEAD is `a83409623d1433cc5f35fa0316eb88ddf68e516b`; exact-head pull_request CI is not available. Agent 8's re-review of preceding HEAD `747606ad269cd7cd8c8b7ba87db88f1271fc6625` found the earlier findings addressed: both reads fail closed without workspace/authorship scope, no-principal reads allow only shared/public, and production callers pass principal_id. That review is not a review of the newer HEAD. T4 remains partial; this is not an independently reproduced runtime exploit or complete adapter acceptance. | Agent 3 / Agent 4 complete remaining adapter acceptance and exact-head validation; owner separately reviews the final evidence. Keep non-owner `/v1/*` fail-closed, loopback-only, and collaborator access disabled. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation remains on open, stale-base PR | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) contains the onboarding implementation and guide. GitHub currently reports `mergeable=false`; its base SHA is `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`, behind the current main snapshot. Historical CI runs cited in the PR body refer to earlier commits and do not validate a reconciled current head. No implementation was verified on current main in this batch. | Agent 4 / owner decides safe branch reconciliation and integration. After integration, verify `docs/WORKSPACE_ONBOARDING.md` on main and confirm loopback-only and fail-closed boundaries. Do not close #41 prematurely. |

## UX and documentation queue

### HUMANITY ONE theme and navigation

- F1 System / Light / Dark selector is integrated in main through PR #757; do not keep the older PR #633 hand-off as an active feature dependency.
- F2 theme preference persistence: PR #926 is open/non-draft with exact-head CI #3929 on `7d9c66aa25cea9d18484ada760e858f79e7f0dbe`, but its base is stale and GitHub reports `mergeable=false`. PR #953 is a separate draft candidate; exact-head CI #3954 passed on `26ef266f9634072363ed670b70516c66bb8f4f58`, but that branch is 5 ahead / 4 behind current main and `mergeable=false`. Neither candidate is integrated. Agent 10's UX hand-off is recorded separately in PR #1037; no manual screen-reader/device walkthrough is claimed.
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

## Queue summary — 2026-12-22 16:59 UTC

- #42: owner review pending; T4 remains in progress. PR #1015's missing-authorship-table fail-closed fix is on a stacked Agent 3 branch and has no exact-head CI result; no runtime exploit was independently reproduced. Keep all safety gates closed.
- #41: implementation and guide remain on PR #40; GitHub reports stale-base `mergeable=false`. Historical CI is not current-head evidence.
- F1: integrated. F2: PR #926 is the best evidenced candidate but stale-base; #953 is draft and lacks exact-head validation. F3: #942 is draft; functional-head CI does not validate its latest board-only head.
- No independently reproducible runtime or UX defect was established in this batch. Manual browser/device UX acceptance was not performed.
- PR #993 is a prior Agent 10 documentation branch; its evidence must be evaluated against its own latest HEAD, not copied as current-main evidence. This batch uses a fresh branch from current main.

