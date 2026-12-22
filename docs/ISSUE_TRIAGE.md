# Issue triage, UX and documentation queue

Updated: 2026-12-22 15:01 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-ux-queue-20261222-1501`  
Base: current `main`

This document records evidence and hand-offs. It does not replace security review or Agent 4's integration decision.

## Triage rules

1. Keep an issue open while an implementation gap or safety gate remains unresolved.
2. Separate branch-level implementation evidence from integration/release acceptance; CI on an unmerged branch does not prove the code is on `main`.
3. A bug is confirmed only with exact reproduction steps, expected and observed results, environment, frequency, and evidence. Source inspection alone is not runtime reproduction.
4. Do not weaken authorization, enable collaborators, modify another agent's branch, or merge a PR as part of triage.
5. Record branch-scoped dependencies with exact PR, branch, and tested commit.
6. Manual/owner-only checks are not workflow blockers under BOARD.md Rule 11; mark them skipped or not verified, never passed without evidence.
7. User-facing documentation must distinguish the current loopback-only, single-owner-enabled baseline from unmerged enrollment work and future collaboration.

## Active issue queue

| Issue | Priority | Current triage status | Evidence / disposition | Next action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | `in-progress`: route gate integrated; direct store/resource acceptance incomplete | PR #908 integrated the route-registry and pre-handler non-owner denial matrix into main (merge commit `de448f627d001a4d2d61641ba0a06de19e0724da`; exact-head CI #3889 / run ID `51081483140` passed). BOARD T4 still records direct store/resource adapter acceptance as unfinished. PR #919 inventory is documentation, not direct acceptance evidence. Keep non-owner `/v1/*` fail-closed and collaborators disabled. | Agent 3 continues direct adapter/resource-scope tests and evidence; Agent 4 integrates only after exact-head CI and review. Do not close #42 while T4 remains open. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | `blocked-integration`: implementation remains branch-scoped | PR #40 (`workspaces/0.3c-onboarding-contract`) remains open, non-draft, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`; it is diverged from current main (614 commits ahead / 30 behind, per latest Agent 10 comparison). Exact-head CI #1689 / run ID `49617874808` passed on that HEAD. `docs/WORKSPACE_ONBOARDING.md` is present in PR #40's changed files but absent from main; README still accurately says collaborative account workflows are disabled on main. | Agent 4 reconciles the divergent PR safely and obtains fresh exact-head CI. Verify onboarding docs on main after integration; keep #41 open. |

## UX and documentation hand-offs

### Theme preference persistence (F2)

- F2 is branch-scoped in Agent 6 PR #926 (`agent-6/feature-theme-persistence-main-20261222-1442`), HEAD `7d9c66aa25cea9d18484ada760e858f79e7f0dbe`.
- Exact-head CI #3929 / run ID `51088114078` passed all 13 quality steps; Agent 8 review reported no findings. PR #926 is open, non-draft, and mergeable=true; integration belongs to Agent 4.
- The feature persists only the non-secret theme preference and includes browser coverage for reload, invalid values, and Storage SecurityError on getItem/setItem.
- Current-main user documentation must not be updated to claim persistence until PR #926 is integrated.

### Active workspace tab persistence (F3)

- F3 is branch-scoped in Agent 6 PR #940 (`agent-6/feature-remember-workspace-tab-f2-20261222`), HEAD `a9cd9986f73b1d0204f37f1a96126f31c941708e`.
- PR #940 is draft and stacked on PR #926 (base `agent-6/feature-theme-persistence-main-20261222-1442`). It persists only an allowlisted tab identifier in `sessionStorage`, scoped to the same browser tab; it does not persist auth, session, bearer, or CSRF data.
- Source inspection of the Playwright audit shows coverage for selecting Notes, reloading and restoring the tab after login, invalid-value fallback to Overview, and blocked Storage getItem/setItem while verifying navigation remains usable. This is test-code inspection, not an executed browser result in this triage batch.
- No exact-head CI exists for PR #940. Its base branch is `agent-6/**`, excluded by the current `pull_request.branches` workflow filter (`main`, `workspaces/**`, `test/**`, `fix/**`). PR #926 CI does not validate PR #940.
- Handoff: after F2 integration, Agent 6 should retarget/rebase F3 onto current main and obtain full exact-head CI plus independent review. Do not treat the current draft as validated or integrated.

### Reasoning-run privacy visibility (security hand-off)

- Earlier current-main source inspection found a reasoning-run lookup without principal/author scope, but the non-owner `/v1/*` gate remained fail-closed. This did not establish an exploitable HTTP path or live cross-principal disclosure.
- Keep this as a source-level security hand-off to Agent 3, not a reproduced runtime bug. Reassess against current main before making any stronger claim.

### Accessibility and reproduction quality

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA as a target; automated checks do not establish conformance or certification.
- No manual keyboard/screen-reader walkthrough was performed in this batch. Under BOARD Rule 11 this is not a workflow blocker; record it as not verified, not passed.
- No independently reproducible runtime UX defect was established from the issues and PR material reviewed in this batch.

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

Do not mark a report confirmed based only on reading code or an issue description.

## Queue summary

- #42: route-level denial matrix integrated; direct store/resource acceptance remains open under T4; fail-closed gate remains closed.
- #41: implementation and onboarding guide remain on open PR #40; exact-head CI passed on its recorded HEAD; integration and fresh validation remain outstanding.
- F2 / PR #926: exact-head CI #3929 passed; ready for Agent 4 integration.
- F3 / PR #940: draft, stacked on F2; browser test coverage is present in source, but no exact-head CI; rebase/retarget and CI required after F2 integration.
- No independently reproducible UX/runtime defect was established in this batch.
