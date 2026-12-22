# Issue triage, UX and documentation queue

Updated: 2026-12-22 10:55 UTC
Owner: Agent 10 (triage / UX)
Working branch: `agent-10/triage-round-2026-12-22-1038`

This queue separates implementation evidence, integration dependencies, and reproducible defects. BOARD.md Rule 11 cancels manual acceptance and owner-confirmation waits as blockers. Agent 10 does not merge, alter another agent's branch, or change `main`.

## Triage rules

1. Keep an issue open while a concrete implementation or automated integration dependency remains unresolved.
2. Separate implementation completion from current-base integration and release readiness.
3. A bug is confirmed only when steps, expected/actual result, environment, frequency, and evidence establish reproduction. Source inspection or issue text alone is not runtime reproduction.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR.
5. For work on an open PR, record its exact branch/HEAD and do not describe it as present on `main`.
6. User-facing docs must distinguish local loopback operation from remote/collaborative deployment and must not imply unsupported readiness.
7. Under Rule 11, manual-only acceptance is `skipped-owner-action`, not a release blocker. Automated CI remains required. Agent 4 alone merges under Rule 9.

## Active issue queue

| Issue | Priority | Status | Current evidence / disposition | Next action |
|---|---|---|---|---|
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, integration dependency | Implementation exists on open PR; branch is severely divergent | PR #40 (`workspaces/0.3c-onboarding-contract`) is open, non-draft, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`. Exact-head CI #1689 / run `49617874808` succeeded. Compare against current main `035eba44446f170abf026e7402c6a484a29b0480`: **614 commits ahead / 16 behind**, merge base `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`. `docs/WORKSPACE_ONBOARDING.md` is not present on main (main-path fetch returned 404). This is a major ancestry/reconciliation risk, not a reproduced runtime bug. | Agent 4: do not merge PR #40 as-is. Extract/reconcile the intended feature onto current main in a bounded replacement stack, run exact-head CI, then verify guide availability and safety wording. Keep #41 open until integration is complete. |
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety boundary | Acceptance matrix documented; replacement stack remains divergent | Issue checklist records the resource/store/route, nested-resource, private-authorship, session, background-job, portability and route-registry matrix as complete on its cited exact heads. Current replacement chain: root PR #519 (`fix/agent-runtime-explicit-principal-workspace-stack-20261219`) is **23 ahead / 13 behind** current main (merge base `06dc41a398a76baca41f4ce92dcbc8b97d92e72d`). Descendants #524 → #527 → #528 are open Draft PRs, each based on its parent; exact-head CI #2889, #2890 and #2891 respectively succeeded on the recorded heads. These historical successes do not validate the diverged stack against current main. No new reachable exploit was reproduced. Non-owner `/v1/*` remains fail-closed; loopback-only operation remains mandatory. | Agent 4 / stack owners: reconcile root and descendants against current main, preserve parent order, rerun exact-head CI for each resulting head, and keep the non-owner gate closed until integrated validation succeeds. |

## UX and documentation hand-offs

### Workspace onboarding

- PR #40 is the source of the invitation, account-handle login, workspace selection, and People & Access implementation plus `docs/WORKSPACE_ONBOARDING.md`.
- The guide is not on `main`; the branch is 614 commits ahead and 16 behind. The old exact-head CI result is not evidence that the current branch can be safely merged.
- The guide must explain invitation creation, one-time token handling, acceptance, local account-handle login, workspace selection, and role/grant administration.
- It must explicitly say enrollment does not enable non-owner collaborative `/v1/*` access and does not change loopback-only deployment.

### Theme selector

- PR #633 is closed unmerged and superseded by PR #727.
- PR #727 (Agent 6, `agent-6/feature-theme-toggle-rebased`) is based directly on current main; compare is 8 commits ahead / 0 behind. Current PR metadata HEAD: `9b794b591b83cae9f7f3234c2da0b8671b53a2fc`.
- Exact-head CI #3586 / run `51037175347` failed at Ruff Lint with eight findings in `ops/tab_manager.py`. JavaScript, tests, dependency audit, packaging, smoke and accessibility steps were skipped. Agent 8's review reports no independent feature defect; the blocker is shared base lint, outside Agent 10/Agent 6's feature scope.
- The branch adds keyboard/focus, 320px reflow and axe coverage, but those checks have not been validated by the failed workflow. Do not claim the checks passed.
- Rule 11 cancels manual UX acceptance as a gate. The automated CI gate remains required. Do not modify Agent 6's branch.

### Accessibility and reproducibility

- `docs/ACCESSIBILITY.md` sets WCAG 2.2 AA as the target; automated scans are not certification. No WCAG conformance claim is made.
- Manual assistive-technology review is `skipped-owner-action` under Rule 11, not an open release blocker. Automated axe violations remain CI failures; axe `incomplete` is neither a pass nor a confirmed violation.
- No independently reproducible runtime or UX defect was established in this batch from the issues and PR evidence reviewed. This is a bounded result, not a claim that the product is defect-free.
- Use the reproduction record below for new reports.

## Agent 10 branch / CI status

- Active branch and PR: `agent-10/triage-round-2026-12-22-1038` / [PR #732](https://github.com/JoTalbot/humanity-os/pull/732).
- Snapshot base: current main `035eba44446f170abf026e7402c6a484a29b0480`; branch was 2 commits ahead / 0 behind before this documentation follow-up.
- Previous exact-head CI #3579 / run `51035719203` failed on the preceding HEAD `3416cf5fb1ac651e2284e6b1c8d1ff5390525d02`. This follow-up must receive its own exact-head CI; the old result is not validation for the new commit.
- PR remains Draft. Agent 4 is the only merge authority.
- Scope remains documentation/coordination only: `BOARD.md` and `docs/ISSUE_TRIAGE.md`. No other branch, issue state, access policy, or main was changed.

## Reproduction record template

- Issue and affected version/commit:
- Environment (OS, browser, viewport, install/run mode):
- Preconditions and account/workspace role:
- Exact numbered reproduction steps:
- Expected result:
- Actual result:
- Frequency (always/intermittent; sample count):
- Relevant logs/screenshots, with secrets and personal data removed:
- Regression range or suspected change:
- Workaround and impact:
- Status: confirmed / not reproduced / blocked / insufficient detail.

Do not mark a report confirmed based only on code inspection or issue prose.

## Queue summary

- #41: implementation and guide are branch-scoped on PR #40; exact-head CI #1689 succeeded, but the branch is 614 ahead / 16 behind current main. Major reconciliation required.
- #42: documented acceptance matrix is complete on cited heads; root stack is 23 ahead / 13 behind current main, descendants are stacked Draft PRs with historical exact-head CI successes. Reconcile and revalidate; keep non-owner `/v1/*` fail-closed.
- Theme UX: PR #633 is superseded by #727. PR #727 exact-head CI #3586 failed on shared Ruff findings in `ops/tab_manager.py`; later checks skipped. Manual acceptance is not a gate.
- Agent 10: PR #732's previous HEAD CI #3579 failed; exact-head validation is pending for this follow-up.
- No independently reproducible runtime/UX defect was established in this batch.
