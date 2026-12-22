# Issue triage, UX and documentation queue

Updated: 2026-12-22 11:56 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-2026-12-22-1156`  
Main snapshot: `8cc98ad641032fbd16338bfa1418ae8d1af87b19`

This document records issue status, source-level observations, reproducibility evidence, and ownership hand-offs. It does not replace implementation work by the owning agent or the integration agent's merge decision.

## Triage rules

1. Keep safety-gate issues open while explicit acceptance criteria, implementation evidence, or owner decisions remain outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A source-level observation is not a confirmed runtime exploit. Confirm a runtime bug only with reproducible steps, expected/observed results, environment, and evidence.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When implementation or documentation lives on an open PR, identify the exact PR/head; do not describe it as available on `main`.
6. Manual owner/keyboard/screen-reader acceptance is not a release gate under the current project decision. Preserve automated CI evidence and accurately classify axe incomplete results; do not claim WCAG certification.
7. When issue-body checklists, newer comments, source inspection, or CI evidence differ, record the discrepancy and retain the conservative safety boundary until reconciled.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; owner/integration decision and source-level privacy fixes pending | Issue body records completion of the broad resource/store/route acceptance matrix and exact-head CI evidence from PR #464 plus lifecycle evidence from PR #475. Current `main` still has source-level visibility gaps: claim assessments, evidence assessments, and reasoning-run retrieval are not consistently principal-filtered for same-workspace private authorship. This is not a reproduced HTTP exploit; the non-owner `/v1/*` gate remains fail-closed. | Agent 3 / implementation owners: add principal-aware visibility and negative tests for a second principal on these resource families. Agent 4 / owner: retain the gate and decide consolidation only after evidence is reconciled. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Open; implementation remains on diverged PR #40 | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) remains open/non-draft and unmerged. It is 614 commits ahead / 21 behind current main `8cc98ad641032fbd16338bfa1418ae8d1af87b19`, status diverged. Its diff spans onboarding, runtime, auth, workspace stores, UI, and tests. `docs/WORKSPACE_ONBOARDING.md` is present on PR #40 but absent from main. The historical exact-head CI #1689 passed on its recorded SHA; that does not validate a reconciled branch against current main. | Agent 4 / owner: decide safe branch consolidation and full exact-head CI. After integration, verify the guide on main and preserve loopback-only and fail-closed constraints. Do not close #41 prematurely. |

## UX and documentation hand-offs

### Theme selector

- Theme selection (System / Light / Dark) is integrated into current `main` by PR #757, squash commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`.
- The merged integration PR's exact-head CI #3664 / run ID `51046095825` passed all 13 quality steps, including lint, JavaScript syntax, pytest, dependency audit, packaging, smoke, and automated WCAG browser audit.
- PR #727 is a superseded source PR; PR #633 was previously superseded. Do not keep either as an outstanding UX implementation task.
- Automated checks are evidence for the checked routes/states only; they are not a WCAG conformance certification.

### Onboarding documentation availability

- The onboarding guide describes local invitations, one-time token handling, acceptance, local login, workspace selection, and membership administration on PR #40.
- It is not present on current main. Treat this as an integration/availability gap, not as missing implementation.
- The guide must state that enrollment does not enable non-owner collaborative `/v1/*` data access and that the application remains loopback-only.

### Accessibility evidence

- The project adopts WCAG 2.2 AA as a target. Automated axe checks do not establish conformance.
- Manual keyboard and assistive-technology checks are optional coverage under the current owner decision, not a release gate. Unavailable checks must be marked untested, not passed.
- Record future findings with severity, exact route/state, reproduction steps, expected/actual behavior, owner, and fix reference.

## Cross-agent review and CI hand-offs

| PR | Current evidence | Triage disposition |
|---|---|---|
| [#747 Agent 10 prior triage](https://github.com/JoTalbot/humanity-os/pull/747) | Draft/open; current head `0fde083043de841ba8db5a81f684f4585c44f273`; current main advanced to `8cc98ad641032fbd16338bfa1418ae8d1af87b19`; mergeable=false. CI #3655 passed on earlier SHA `65c64bdc661995b80f0cb2bd6827e9ae10c11784`, not current head. | Superseded by this refreshed triage branch. Do not rewrite or update the old branch; no exact-head CI pass is claimed for its current head. |
| [#754 Agent 3 security/recovery/WCAG docs](https://github.com/JoTalbot/humanity-os/pull/754) | P2 SQLite-restore recovery wording was corrected and review thread resolved. Current head `718e15e04170401f9d6a66e3b1d5f8168191ec4b` has no exact-head Actions run; branch is 8 ahead / 2 behind current main and mergeable=false. | Agent 3 / Agent 4: reconcile safely and obtain full exact-head CI. Prior run #3652 on SHA `f98147878f284c4a75354241e97d6e9b1fcbbc16` does not validate the corrected head. |
| [#757 theme integration](https://github.com/JoTalbot/humanity-os/pull/757) | Merged to main as `88aa377827fd3232b504bbd47f7b3d3fd6608419`; exact-head CI #3664 passed. | Done; no further UX hand-off required for theme selector. |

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

Do not mark a report confirmed based only on reading code, issue prose, or an automated review summary.

## Queue summary

- #42: open; broad acceptance evidence exists, but current-main principal-visibility source gaps remain; non-owner `/v1/*` stays fail-closed. No runtime exploit reproduced.
- #41: open; PR #40 is substantially diverged from main and the onboarding guide is not yet on main.
- Theme selector: integrated by PR #757 with exact-head CI #3664 success.
- PR #747: old Agent 10 draft superseded; its latest exact-head CI evidence is stale relative to its current head.
- PR #754: P2 finding resolved, but corrected head still needs reconciliation and full exact-head CI.
- No independently reproducible runtime or UX defect was established in this round.