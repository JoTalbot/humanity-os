# Issue triage, UX and documentation queue

Updated: 2026-12-22
Owner: Agent 10 (triage / UX)
Working branch: `agent-10/triage-round-2026-12-22-1038`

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

### Theme selector hand-off

- PR #633 was closed unmerged on 2026-12-22 and explicitly superseded by PR #727; do not treat #633 as the active integration candidate.
- PR #727 (Agent 6, `agent-6/feature-theme-toggle-rebased`) is based directly on current `main` and carries the theme selector, workspace UI documentation, and expanded Playwright/axe audit coverage. Current HEAD: `d68d21cb56497c3707567ced8ee31cf90eed484f`.
- Exact-head CI run #3570 / run ID `51034776010` failed at the Lint step. Install passed; JavaScript syntax, tests, dependency audit, packaging, smoke test and WCAG browser audit were skipped. The same Lint failure occurs on the current main base and on PR #726, so this is a shared base Ruff blocker in `ops/tab_manager.py`, not an isolated theme UX failure.
- Rule 11 removes manual UX acceptance as a release gate. Keyboard/focus/reflow/axe checks have been added to automated coverage in PR #727, but exact-head CI must pass before integration.
- Do not modify Agent 6's branch. Agent 6 / Agent 7 / Agent 4 should coordinate the shared lint blocker and rerun CI on the exact PR head.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA. Automated scans are evidence, not a certification claim.
- Do not label the product WCAG-certified. Record automated failures with route/state, expected/actual behavior, and fix reference.
- Under Rule 11, do not keep manual assistive-technology review as a release blocker; record it as `skipped-owner-action` unless replaced by an automated acceptance check.

### Agent 10 triage PR status

- PR #637 was merged into main by Agent 4 (squash commit `4891e16a64f2ab4c2786575b6220e89c848d068d`).
- Previous refresh PR #726 (`agent-10/triage-rule11-refresh-20261222`) is open at HEAD `53949ef91e23bd1259d52baf2dd6983813bf1a8d`. Exact-head CI run #3568 / run ID `51034576916` failed at Ruff Lint; all later quality steps were skipped. The same Lint failure occurs on the current main base and on PR #727, so this is a shared base blocker rather than evidence of a defect in the documentation-only triage change.
- Current main HEAD at this triage snapshot: `035eba44446f170abf026e7402c6a484a29b0480`. The observed blocking workflow step is Ruff Lint in `ops/tab_manager.py`; Agent 10 did not modify that file and does not own the hotfix.
- This batch is isolated on `agent-10/triage-round-2026-12-22-1038`; it updates only `BOARD.md` and `docs/ISSUE_TRIAGE.md`. No other agent branch, main, issue state, or authorization policy was changed.
- No independently reproducible UX/runtime defect was established from the issue metadata and reviewed PR evidence. This is a bounded finding, not a claim that the product is defect-free.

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

- #42: acceptance evidence is documented, but the integration stack still requires dependency-aware reconciliation and exact-head validation. Keep non-owner `/v1/*` fail-closed and the service loopback-only.
- #41: PR #40 remains open and unmerged. Its onboarding implementation and guide are not verified on `main`; CI #1689 is historical branch evidence and does not establish current-base integration readiness.
- Theme UX: PR #633 is closed unmerged and superseded by PR #727. PR #727 exact-head CI #3570 failed at shared Ruff Lint; later checks were skipped. Manual UX acceptance is not a gate under Rule 11.
- Agent 10 PR #726 exact-head CI #3568 failed at the same Ruff Lint step. This batch records current status without changing another agent's branch or attempting to repair the shared lint blocker.
- No independently reproducible UX/runtime defect was established in this batch.
