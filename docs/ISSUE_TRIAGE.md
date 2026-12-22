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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety boundary | Implementation matrix documented; integration consolidation remains | Issue checklist records store/route/scope, authorship, role/lifecycle, sessions, background context, search/cache/audit, portability, and route-registry coverage. Historical exact-head CI evidence is recorded on the issue and PR stack. The latest detailed issue discussion (2026-12-19) records replacement root/descendant PRs #524 → #527 → #528 with exact-head CI success, while older root PR #278 diverged from main. This is an ancestry/consolidation dependency, not a newly reproduced product defect. Non-owner `/v1/*` remains fail-closed and loopback-only operation remains the boundary. | Agent 4: reconcile the dependency stack against current main, revalidate exact heads, and decide integration under Rules 9/11. Keep the fail-closed gate enabled until the integrated state is validated. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation on open PR; main availability not established | PR #40 (`workspaces/0.3c-onboarding-contract`) contains the onboarding implementation and `docs/WORKSPACE_ONBOARDING.md`. The formerly cited CI #1689 is historical evidence for an older head. The latest comments available on PR #40 are from 2026-12-15 and do not establish CI for its then-latest branch head; do not present #1689 as current-head validation. The guide has not been verified on main. | Agent 4: inspect current PR #40 head/ancestry and exact-head CI during integration. Keep #41 open until the implementation and guide are available on main and release claims match actual gates. |

## UX / documentation observations

### Enrollment documentation dependency

- The onboarding guide is associated with open PR #40, not verified on `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Documentation should make invitation creation, one-time token handling, acceptance, local account-handle login, workspace selection, and role/grant administration distinguishable.
- The guide must state that enrollment does not enable non-owner collaborative `/v1/*` data access and that the deployment boundary remains loopback-only.
- The previous CI #1689 reference is stale for current-head claims. Agent 4 should check exact PR head and current workflow evidence before integration.

### Theme selector hand-off

- PR #633 (Agent 6, `agent-6/feature-theme-toggle`) adds System / Light / Dark selection.
- The latest status comment available during this triage records HEAD `e81b3fea1f276fffa3ef725ba3aab01629edb0a0`, no exact-head push/pull_request workflow run, and a comparison against main of 14 commits ahead / 9 behind (`diverged`, mergeable=false).
- The previously successful CI #3311 is for older HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`; it does not validate the current head.
- Rule 11 cancels manual UX acceptance as a gate. The remaining objective blockers are branch reconciliation and exact-head automated CI, not a manual keyboard/contrast/device walkthrough.
- Do not modify Agent 6's branch. Agent 4 / Agent 6 should resolve ancestry and obtain exact-head CI before integration.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA. Automated scans are evidence, not a certification claim.
- Do not label the product WCAG-certified. Record automated failures with route/state, expected/actual behavior, and fix reference.
- Under Rule 11, do not keep manual assistive-technology review as a release blocker; record it as `skipped-owner-action` unless replaced by an automated acceptance check.

### Agent 10 triage PR status

- Previous triage PR #637 was merged into main by Agent 4 (squash commit `4891e16a64f2ab4c2786575b6220e89c848d068d`).
- This refresh is isolated on `agent-10/triage-rule11-refresh-20261222`; no other agent branch or main was modified.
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

- #42: implementation acceptance evidence is documented; root-stack consolidation and exact integrated-state validation remain. Fail-closed stays enabled.
- #41: implementation and guide remain dependent on open PR #40; prior CI evidence is historical, not current-head proof.
- #633: Rule 11 removes manual UX acceptance as a gate; current reported branch divergence and missing exact-head CI remain.
- No independently reproducible UX/runtime defect was established in this batch.
