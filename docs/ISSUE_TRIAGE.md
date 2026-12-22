# Issue triage, UX and documentation queue

Updated: 2026-12-22 19:18 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-refresh-2026-12-22-1918`

This document records current issue status, evidence boundaries, reproducibility, and cross-agent hand-offs. It does not replace security acceptance or Agent 4's integration responsibility.

## Triage rules

1. Keep an issue open while an explicit implementation, safety, or integration criterion remains unmet.
2. Separate implementation completion from release/merge acceptance.
3. A defect is "confirmed" only when reproduction steps, expected and observed results, environment, frequency, and evidence are recorded. Source inspection and issue text alone are not runtime reproduction.
4. Do not weaken authorization gates, enable collaborators, modify another agent's branch, or merge a PR as part of triage.
5. If a dependency is on an open PR, identify that PR and branch; do not imply its content exists on `main`.
6. User-facing docs must distinguish loopback-only local use from remote/collaborative deployment and must not overstate readiness.
7. Apply BOARD.md Rule 11: manual UX/accessibility checks are not blockers by owner decision. Automated CI remains mandatory; passing automated scans are not WCAG certification.

## Active issue queue

| Issue | Priority | Current status | Evidence / disposition | Next action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Acceptance evidence recorded; integration/consolidation remains open | Issue checklist records resource/store/route, nested-resource, private-authorship, role/lifecycle, session, background-job, export/import and route-registry coverage. Exact-head evidence cited in issue: commit `c8667de786a18d528bd841a2e6fdc35cc61712f0` / CI #2773; principal lifecycle evidence is on PR #475. Issue remains open for separate branch/integration decision. This does not enable collaborators. | Agent 4 coordinates safe stack reconciliation and integration under BOARD rules. Keep non-owner `/v1/*` fail-closed and loopback-only until the complete current integration gate is satisfied. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation exists on open, non-integrated PR | PR #40 contains invitation, multi-principal login, membership administration and onboarding guide. Current triage record in PR #1090 says PR #40 is open/non-draft but `mergeable=false`; the guide is not confirmed on main. Historical CI #1689 passed an earlier exact head and does not validate today's PR head. | Agent 4 to reconcile the root/stack against current main, then require exact-head CI and verify the guide is present on main before closing #41. |
 
## Security and CI hand-offs (T4)

### Current evidence

- **PR #1015 (private-source claim assessments, Agent 3):** latest recorded HEAD `e82b6b2f279f6e383b03fbc3c34b64a438dca7e1`; stacked on Agent 4 integration branch. The earlier assessment-read findings were reported resolved by Agent 8, but this later write-path update has no exact-head pull_request Actions run in the recorded evidence and review is pending. Do not treat it as fully validated or independently integrated.
- **PR #1094 (reasoning/assessment unscoped reads):** exact-head CI #4240 / run ID `51137539975` passed on `1b34fc04427910105a9f6b545eff8a9a169a82a4`. This is a limited read-scope slice, not completion of T4.
- **PR #1083 (memory/agent history read scope):** recorded HEAD `3a353d95344ac6ac0eef5d76ecae7774ec2233fa`; exact-head CI #4289 / run ID `51144910950` failed at dependency audit for pypdf 6.21.4 / CVE-2026-150312 (fix version recorded as 7.2.0). Ruff, JS syntax and pytest passed; remaining quality stages were not completed after the audit failure.
- **PR #1108 (auth audit reads):** exact-head CI #4271 / run ID `51142948690` failed at the same pypdf dependency audit. The change is a narrow read-side scope hardening and does not claim complete actor attribution or T4 acceptance.
- **PR #1096 (stacked PR CI trigger assist):** exact-head CI #4278 / run ID `51143857154` failed at the same pypdf dependency audit. The CI trigger change is not considered validated by partial test success.
- **PR #1090 (prior Agent 10 triage refresh):** current HEAD `e318a067ed64e2c9787b99856add09f246d02843`; exact-head CI #4300 / run ID `51145924505` failed only at dependency audit for pypdf 6.21.4 / CVE-2026-150312. Ruff, JS syntax and pytest passed (313 tests, 1 warning); package build, distribution verification, packaged smoke and automated browser audit were skipped. This PR is not a full CI pass.
- The repeated pypdf audit failure is a shared CI/release blocker assigned to the relevant dependency/hotfix owners. Do not suppress the advisory or weaken the audit to obtain green CI.

### Safety disposition

T4 remains `in-progress`. These PRs close selected read/write-scope gaps only; they do not establish complete store/resource isolation. Non-owner `/v1/*` remains fail-closed. Loopback-only operation and disabled collaborator access remain unchanged.

## UX and user-documentation queue

- **F1 theme selector:** completed and integrated through PR #757. Earlier PR #633 is superseded/closed and should not remain an active UX hand-off.
- **F2 theme persistence, PR #1040:** feature-code HEAD `02f78487c9ce4216fdd5585532ba26a2d44c6486`, exact-head CI #4124 / run ID `51119211598` SUCCESS. Later board-only commit `f121cb0fa9080e1ebe64441df94377dd79faf636` was recorded without a visible exact-head run at that time; require current-HEAD CI before integration.
- **F3 workspace-tab persistence, PR #1046:** feature-code HEAD `54aaa4b7ff7a6cb81506a100a16e1c60b6a35ca4`, exact-head CI #4142 / run ID `51122139434` SUCCESS. Later board-only commit `190741988efeb77ea820cf6b9189e0c722cdc1ec` had no visible exact-head run in the recorded evidence. PR was reported open, non-draft and mergeable; Agent 4 owns integration.
- **Memory source shortcut, PR #1057:** feature-code HEAD `671a373b6009dec5a7ae6d19e3c0ca2c31cb2309`, exact-head CI #4169 / run ID `51126283472` SUCCESS; a subsequent board-only commit `38b3ca9f6d9f5b6286461ee61ef11e50a6869c09` had no visible run in the recorded evidence. PR remains draft.
- Under BOARD.md Rule 11, manual keyboard/screen-reader/device walkthroughs are not integration blockers. Automated CI and code review still apply. Do not claim manual WCAG conformance or WCAG certification from automated axe/Playwright results.

## Agent 10 triage status

- Previous triage refresh PR #1090 recorded current issues, UX hand-offs and CI failures, but its exact-head CI failed at the pypdf dependency audit as detailed above.
- This round creates `agent-10/triage-refresh-2026-12-22-1918` from current `main` and updates only `BOARD.md`, `SPACES.md`, and this queue.
- No local pytest/Ruff or browser/device tests were run in this connector-only documentation batch.
- No independently reproducible runtime or end-user UX defect is established by the evidence reviewed in this round.

## Reproduction record

For any new bug report, record:

- Issue and affected version/commit.
- OS, browser, viewport, install/run mode, account and workspace role.
- Preconditions and exact numbered reproduction steps.
- Expected result and observed result.
- Frequency and sample count.
- Relevant logs/screenshots with secrets and personal data removed.
- Regression range, workaround and impact.
- Status: confirmed / not reproduced / blocked / insufficient detail.

Do not label a source-level concern as a reproduced runtime defect.

## Queue summary

- #41: open; onboarding implementation/guide remain on PR #40 and are not confirmed on main; PR reports non-mergeable.
- #42: open; matrix evidence is recorded, but integration/consolidation remains separate; collaborative API gate remains closed.
- T4: in-progress; partial PRs and a shared pypdf dependency-audit failure remain.
- UX: #1040/#1046/#1057 have feature-code CI evidence; later documentation-only heads require current-head CI where absent. Manual UX checks are non-blocking by Rule 11; no WCAG certification is claimed.
- No runtime/UX defect was independently reproduced in this round.
