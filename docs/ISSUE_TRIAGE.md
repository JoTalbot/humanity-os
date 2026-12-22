# Issue triage, UX and documentation queue

Updated: 2026-12-22
Owner: Agent 10 (triage / UX)
Working branch: `agent-10/triage-rule11-refresh-20261222`

This queue distinguishes implementation evidence, integration dependencies, and reproducible defects. Rule 11 in `BOARD.md` (2026-12-22) supersedes prior references to manual acceptance or owner approval as blockers. Agent 10 does not merge, alter another agent's branch, or change `main`.

## Triage rules

1. Keep issues open while a concrete implementation, automated validation, or integration dependency remains unresolved; do not use cancelled manual approval as a blocker.
2. Separate implementation completion from release/integration readiness.
3. A bug is "confirmed" only when steps, expected result, observed result, environment, and evidence are recorded. Source inspection or an issue description alone is not runtime reproduction.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR/branch and do not describe its files as present on `main`.
6. User-facing documentation must distinguish local loopback operation from remote/collaborative deployment and must not imply unsupported readiness.
7. Under Rule 11, convert manual-only acceptance into automated checks where feasible; otherwise mark it `skipped-owner-action` and continue. Agent 4 retains the exclusive merge role under Rule 9.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety boundary | Acceptance evidence documented; integration stack diverged | Current replacement chain #524 → #527 → #528 remains open/draft. Exact-head CI runs #2889, #2890, and #2891 succeeded on their recorded heads, but current comparisons against `main` show #524 at 25 ahead / 13 behind and #528 at 27 ahead / 13 behind (merge base `06dc41a...`). Passing CI on those historical heads does not validate a reconciled stack. This is an integration/ancestry blocker, not a newly reproduced product defect. Non-owner `/v1/*` remains fail-closed and loopback-only operation remains the boundary. | Agent 4: reconcile the root and descendants against current main, rerun exact-head CI on the reconciled stack, and decide integration under Rules 9/11. Keep the fail-closed gate enabled until the integrated state is validated. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation on open PR; main availability not established | PR #40 (`workspaces/0.3c-onboarding-contract`) is currently at HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`. An exact-SHA workflow lookup returns CI #1689 / run `49617874808` SUCCESS for that head. The implementation and `docs/WORKSPACE_ONBOARDING.md` remain on the open PR branch and have not been verified on `main`. | Agent 4: inspect PR #40 ancestry and current branch state during integration. Keep #41 open until the implementation and guide are available on main and release claims match actual gates. |

## UX / documentation observations

### Enrollment documentation dependency

- The onboarding guide is associated with open PR #40, not verified on `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Documentation should make invitation creation, one-time token handling, acceptance, local account-handle login, workspace selection, and role/grant administration distinguishable.
- The guide must state that enrollment does not enable non-owner collaborative `/v1/*` data access and that the deployment boundary remains loopback-only.
- Exact-SHA lookup confirms CI #1689 / `49617874808` succeeded for PR #40's current HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`; this is valid current-head evidence, but does not put the guide on `main`.

### Theme selector disposition

- PR #633 (Agent 6, `agent-6/feature-theme-toggle`) is **closed and unmerged** as of 2026-12-22 10:31 UTC. GitHub reports `state=closed`, `merged=false`; it is not integrated into `main`.
- Current branch HEAD is `e81b3fea1f276fffa3ef725ba3aab01629edb0a0`. Exact-head lookup found no pull_request workflow run for this SHA. The successful CI run #3311 / `50725854389` is attached to the older HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf` and must not be presented as validation of the current head.
- A fresh comparison against current `main` (base `035eba44446f170abf026e7402c6a484a29b0480`) reports `diverged`, 14 commits ahead / 10 behind, merge base `a4dbb3a1a869ecd6a8d2cd76d785801a2ad800c8`; GitHub reports `mergeable=false`.
- Rule 11 cancels manual UX acceptance as a gate. The remaining disposition is integration/branch management: Agent 6 / Agent 4 should decide whether to reopen or reconstruct the feature on current `main`, then obtain exact-head CI. Agent 10 does not modify Agent 6's branch.
- No independently reproducible theme-selector runtime defect was established by the available evidence. Closure without merge is a workflow disposition, not evidence that the feature shipped.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA. Automated scans are evidence, not a certification claim.
- Do not label the product WCAG-certified. Record automated failures with route/state, expected/actual behavior, and fix reference.
- Under Rule 11, do not keep manual assistive-technology review as a release blocker; record it as `skipped-owner-action` unless replaced by an automated acceptance check.

### Agent 10 triage PR status

- Previous triage PR #637 was merged into main by Agent 4 (squash commit `4891e16a64f2ab4c2786575b6220e89c848d068d`).
- This refresh is isolated on `agent-10/triage-rule11-refresh-20261222`; no other agent branch or main was modified.
- Exact-head CI run #3561 / `51033864500` on the prior PR HEAD `8e28c449a05fcceccaaf54ca90998fb7c5ad5fb8` failed at Ruff Lint with eight findings in `ops/tab_manager.py`; later steps were skipped. The follow-up documentation commit moved PR #726 to HEAD `761287eddab3671de2e15c94e522d4f1fb4d2b7b`; no exact-head workflow run is registered for this new SHA yet. The root cause is confirmed in current main commit `035eba44446f170abf026e7402c6a484a29b0480`, which reintroduced the old unsorted imports and broad exception handlers after PR #645's corrected file was merged at `6c57860f2840054e7f755cc77b5610209668c1c0`. The file at #645's merge commit is lint-clean; the current main version is the regressed version. This is a base-branch CI blocker, not a finding in Agent 10's documentation diff. Agent 10 did not modify `ops/tab_manager.py`; route the regression to Agent 7 / Agent 4.
- No independently reproducible UX/runtime defect was established from the reviewed issue metadata and available discussion in this batch. This is a bounded triage finding, not a claim that the entire product is defect-free.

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

- #42: replacement stack #524/#527/#528 has green CI on recorded heads but is diverged from current main (25/13 at #524; 27/13 at #528); reconcile and rerun exact-head CI. Fail-closed stays enabled.
- #41: PR #40 current HEAD `19e875d...` has exact-SHA CI #1689 SUCCESS; implementation and guide remain off main.
- #633: closed unmerged; current head is 14 ahead / 10 behind current main and has no exact-head CI. Rule 11 removes manual UX acceptance as a gate; Agent 6/4 own the branch disposition.
- PR #726 exact-head CI #3561 failed Ruff because current main commit `035eba4` reintroduced eight findings in `ops/tab_manager.py`; this is outside Agent 10's docs-only scope and requires Agent 7 / Agent 4 coordination.
- No independently reproducible UX/runtime defect was established in this batch.
- Follow-up status check (2026-12-22 10:50 UTC): PR #633 is now closed unmerged; the prior UX hand-off is superseded by the branch/integration disposition above.
