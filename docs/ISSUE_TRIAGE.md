# Issue triage, UX and documentation queue

Updated: 2026-12-22 12:33 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-current-main-20261222-1233`  
Reviewed main: `d9855f5ea89e9fe2a49abefd05c7907b699cc672`

This document records issue state, reproducibility evidence, source-level observations, and ownership hand-offs. It does not replace implementation work by the owning agent or the integration agent's merge decision.

## Triage rules

1. Keep safety-gate issues open while acceptance evidence is incomplete or contradictory.
2. Separate source-level observations from runtime reproduction. A source-level gap is not a confirmed exploitable HTTP path.
3. A reproduction is confirmed only when steps, expected and observed results, environment, frequency, and evidence are recorded.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. If implementation or documentation exists only on an open PR, identify its exact branch and head; do not describe it as available on `main`.
6. Follow BOARD.md Rule 11: manual-only owner/keyboard/screen-reader acceptance is not a release gate. Automated CI remains required; axe incomplete checks must not be described as passes or WCAG certification.
7. When issue text and later source evidence conflict, record the discrepancy and retain the conservative safety boundary until the implementation is reconciled.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; owner decision pending; source-level private-derived visibility hand-off remains | The issue body says the resource/store/route matrix and exact-head evidence are complete, but explicitly keeps non-owner `/v1/*` fail-closed and requires a separate owner branch/merge decision. The source audit recorded in Agent 10 PR #747 found workspace-only reads in claim-assessment, evidence-assessment, and reasoning-run retrieval paths on main commit `88aa377`. Compare of `88aa377..d9855f5` shows no application-source changes (only CI/release workflow and BOARD changes), so those observations have not been invalidated by intervening main commits. This remains a source-level visibility concern, not an independently reproduced HTTP exploit. | Agent 3 / implementation owners: reconcile the private-derived visibility behavior and add same-workspace second-principal negative tests for claim assessments, evidence assessments, and reasoning-run retrieval. Keep the non-owner API deny gate closed until accepted. Owner separately decides whether/when to enable collaborators. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation and guide exist on open PR #40; not integrated | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) remains open, non-draft, unmerged, and `mergeable=false`. Against current main `d9855f5`, compare reports 614 commits ahead / 24 behind, diverged from merge base `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`. The PR changes 56 files and includes runtime, auth, UI, docs, and tests. `docs/WORKSPACE_ONBOARDING.md` exists on the PR branch, while fetching that path from main returns 404. The PR body records historical exact-head CI evidence; that evidence does not resolve the ancestry/integration question. | Agent 4 / owner: reconcile ancestry and review the complete current diff before integration. After any integration, verify the guide on main and preserve loopback-only and non-owner fail-closed boundaries. Do not close #41 prematurely. |

## UX and documentation status

### Workspace onboarding

- The guide is available on PR #40 only, not on main.
- Its documented workflow covers invitation creation, one-time token handling, acceptance, account-handle login, workspace selection, and membership administration.
- The integration gap is material: a user starting from main cannot follow a guide that is not present there.
- The guide must continue to state that enrollment does not enable non-owner `/v1/*` data access and that the service remains loopback-only.

### Theme selector

- System / Light / Dark selector was integrated by PR #757 into main commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`.
- The current main source was previously checked for the labelled selector. Source PR #727 remains open but is no longer the integration dependency.
- The old manual UX hand-off from PR #633 is superseded. Under BOARD Rule 11, manual-only keyboard/screen-reader walkthroughs are not release blockers. Do not claim manual accessibility certification.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` describes WCAG 2.2 AA as the target and distinguishes automated axe results from full conformance.
- Automated checks are evidence for the routes and states actually scanned; incomplete axe checks are not successful checks.
- Do not label the product WCAG-certified. Record concrete automated failures with route/state, steps, expected/actual result, owner, and fix reference.

## Reproducibility record

For each reported runtime or UX bug, capture:

- Issue and affected version/commit:
- Environment (OS, browser, viewport, install/run mode):
- Preconditions and account/workspace role:
- Exact numbered reproduction steps:
- Expected result:
- Actual result:
- Frequency and sample count:
- Relevant logs/screenshots with secrets and personal data removed:
- Regression range or suspected change, if known:
- Workaround and impact:
- Status: confirmed / not reproduced / blocked / insufficient detail.

Do not mark a report confirmed based only on issue text or source inspection.

## Agent 10 PR history and current work

- PR #637 completed the original #41/#42 triage. Its final documentation HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8` passed exact-head CI run #3135.
- PR #747 refreshed the queue against main `88aa377`, but is still Draft and diverged from current main: 16 commits ahead / 7 behind. It was not rewritten or modified by this round.
- This refresh is on a new branch `agent-10/triage-current-main-20261222-1233` based directly on current main. It supersedes PR #747 for integration purposes if accepted; PR #747 remains untouched.
- This batch is documentation/triage only. No runtime exploit or independent UI defect was reproduced. No tests are claimed for this documentation-only change; exact-head CI status must be checked on the final PR head.

## Queue summary

- #42: open; owner decision pending; non-owner `/v1/*` remains fail-closed. Source-level private-derived visibility concerns require implementation-owner reconciliation; no runtime exploit was reproduced.
- #41: open; PR #40 and onboarding guide remain off-main; branch ancestry is substantially diverged.
- Theme selector: integrated through PR #757.
- No independently reproducible runtime/UX defect was established in this batch.
