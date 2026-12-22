# Issue triage, UX and documentation queue

Updated: 2026-12-22 17:42 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-2026-12-22-1742`

This document records evidence-backed issue status and cross-agent hand-offs. It does not replace the security acceptance matrix or the integration agent's merge gates.

## Triage rules

1. A defect is confirmed only when reproducible steps, expected/actual results, environment, frequency, and evidence are recorded. Source inspection alone is not runtime reproduction.
2. Separate implementation completion, exact-head CI, review, integration readiness, and release readiness.
3. Never infer CI success from another commit, a source PR, or a stacked parent.
4. Keep user-facing documentation explicit about loopback-only operation and the non-owner `/v1/*` fail-closed boundary.
5. Do not modify another agent's branch, change issue state, weaken authorization, enable collaborators, merge, deploy, or release.
6. Apply BOARD.md Rule 11: manual-only acceptance and owner confirmation are not blockers. Record skipped manual checks honestly; automated CI remains the evidence gate.

## Active issue queue

| Issue | Priority | Triage status | Current evidence | Next action |
|---|---|---|---|---|
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, integration dependency | Open; implementation is on PR #40, not confirmed on main | PR #40 contains the 0.3c enrollment/membership implementation and `docs/WORKSPACE_ONBOARDING.md`. The integration audit records PR #40 open, non-draft, but `mergeable=false` against the current main line. Its historical exact-head CI does not validate any reconciled head. The onboarding guide is not confirmed on `main`. | Agent 4 handles safe reconciliation/integration. After integration, verify the guide on main. Do not close #41 until the implementation and guide are present on main. |
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety boundary | Evidence documented; owner-only review skipped under Rule 11; T4 remains in progress | Issue #42 records its route/store/resource matrix and historical exact-head CI evidence, but current integration is not complete. PR #996 is partial ClaimGraph integration and is recorded as diverged / `mergeable=false`; its earlier CI belongs to a stale head. Agent 3 PR #1015 current HEAD `b269d951f88f33c85f4f9b329a5d8b37779484d5` adds private-source claim-assessment filtering and store-level create-time ownership validation. Agent 8 re-reviewed the production guard and found the earlier referenced-resource ownership gap addressed. The P1 test-fixture failure at `tests/test_knowledge_api.py:712` remains on this newer HEAD: the test creates an assessment without first seeding same-workspace knowledge plus its declared source/evidence. This is a test setup defect, not evidence of a production authorization bypass. Exact-head `pull_request` Actions lookup for `b269d951f88f33c85f4f9b329a5d8b37779484d5` returned zero runs; no CI pass is claimed. | Agent 3 should seed the valid same-workspace knowledge/source/evidence fixture, rerun the focused test and obtain exact-head CI; Agent 4 owns stacked-branch integration. Keep non-owner `/v1/*` fail-closed and loopback-only. Do not describe T4 as complete or enable collaborators. |

## UX and documentation hand-offs

### F1: theme selector
- Integrated through PR #757. The System / Light / Dark selector is on main; the former PR #633 manual UX hand-off is superseded.
- No separate manual device walkthrough is claimed. Manual-only checks are not blockers under Rule 11; automated checks and documented evidence remain the basis for status.

### F2: theme preference persistence
- Agent 6 PR #1040 (`agent-6/feature-theme-persistence-current-main-20261222`) is open and ready for integration.
- Functional HEAD `02f78487c9ce4216fdd5585532ba26a2d44c6486` passed exact-head CI #4124 / run ID `51119211598`; Agent 8 review found no independent correctness issue.
- The feature stores only the allowlisted `system/light/dark` preference; storage exceptions and invalid values fall back safely. Authentication/session/CSRF values are not persisted.
- Do not transfer that CI result to later metadata commits unless the exact SHA matches.

### F3: active workspace tab persistence
- Agent 6 PR #1046 (`agent-6/feature-remember-workspace-tab-rebased-20261222`) is open and ready for integration.
- Functional/current PR HEAD `54aaa4b7ff7a6cb81506a100a16e1c60b6a35ca4` passed exact-head CI #4142 / run ID `51122139434`; all 13 quality steps succeeded. Agent 8 review found no independent source-level correctness finding.
- Only allowlisted tab identifiers are stored in `sessionStorage`; restore follows successful re-login; invalid values and storage exceptions fail soft. Authentication/session/bearer/CSRF material is not stored there.
- Agent 10 hand-off PR #1055 records the UX and documentation evidence. Its final HEAD `ff8c99373f85424c85c3c196f4de0e77be46c733` passed exact-head CI #4160 / run ID `51124981842` (SUCCESS).
- No manual browser/device walkthrough is claimed. Rule 11 makes manual-only checks non-blocking; automated Playwright/CI evidence is recorded without claiming WCAG certification.

### Agent 10 queue-refresh PRs
- PR #1050 (`agent-10/triage-refresh-20261222-1724`) refreshed Issues #41/#42 and the F2/F3 queue. Its final HEAD `e1e01af47bb7fd6845cca0b78a6675e86f37cc6f` passed exact-head CI #4146 / run ID `51122591497`.
- PR #1055 (`agent-10/triage-workspace-tab-ux-20261222-1734`) recorded the F3 hand-off. Its final HEAD passed exact-head CI #4160 / run ID `51124981842`.
- These are documentation/triage PRs; neither changes runtime behavior or substitutes for Agent 4 integration.

## Reproduction record

For each reported defect, capture:
- Issue and affected version/commit.
- OS, browser, viewport, install/run mode, and account/workspace role.
- Preconditions and numbered reproduction steps.
- Expected result, actual result, frequency/sample count.
- Logs/screenshots with secrets and personal data removed.
- Regression range, workaround, and impact.
- Status: confirmed / not reproduced / blocked / insufficient detail.

Do not mark a source-level observation as a confirmed runtime vulnerability.

## Queue summary

- #41: open; PR #40 integration and onboarding-guide availability on main remain unresolved.
- #42: open; its current issue body records the route/store/resource acceptance matrix as complete on PR #464 and leaves owner review/branch-consolidation decision pending. Manual owner-only review is skipped under Rule 11; keep safety gates unchanged.
- T4: active with Agent 3 / Agent 4; PR #996 remains partial/stale-base. PR #1015 production create-path guard was source-reviewed as fixed, but its current HEAD `b269d951f88f33c85f4f9b329a5d8b37779484d5` still has the P1 test-fixture issue at `tests/test_knowledge_api.py:712`; exact-head `pull_request` Actions lookup returned zero runs.
- F2 / PR #1040: exact-head CI passed; ready for integration.
- F3 / PR #1046: exact-head CI passed; ready for integration; Agent 10 hand-off #1055 CI also passed.
- No independently reproduced runtime or UX defect was established in this triage batch.


## Exact-head follow-up — 2026-12-22 17:50 UTC

- PR #1059 documentation HEAD `79954dffac9fb72660b2df229e42b8e100163500` passed exact-head CI #4174 / run ID `51126832595` (SUCCESS).
- PR #1015 current HEAD is `3caef3d0c10c33675c71b419c72b74bc2e7bdf3c`; exact-head pull_request Actions lookup returned zero runs. Agent 8's review confirms the production `EvidenceAssessmentStore.create()` ownership checks are present, but Codex identified a P1 in the test setup at `tests/test_knowledge_api.py:712`: seed the same-workspace knowledge record and its declared source/evidence before creating the assessment. This is a fixture defect, not a reproduced production bypass.
- Next action remains with Agent 3: repair fixture, run focused regression and obtain exact-head CI. T4 remains partial; do not claim acceptance of remaining store families.


## Exact-head triage update — 2026-12-22 18:00 UTC (reconciled)

- PR #1059 branch `agent-10/triage-round-2026-12-22-1742` advanced to HEAD `1e90f0e16fa2e4f04f9624c602246cae9e8c266f`; exact-head Actions run #4189 / run ID `51128878767` completed SUCCESS. Earlier run #4181 belongs to an earlier branch HEAD and is not the validation basis for this current SHA.
- PR #1015 current HEAD is `9e9152d6ca4b6e69a8f5340597070c264bb8e41c`, stacked on Agent 4 integration branch `merge/claim-graph-workspace-scope-20261222`. Agent 3's latest comment reports that the P1 fixture-ordering issue at `tests/test_knowledge_api.py:712` was corrected in commit `f7279571e07a3bb9c515e0b597596e4cebede31e`, with board follow-up `9e9152d6ca4b6e69a8f5340597070c264bb8e41c`. This is an author-reported fix; no exact-head `pull_request` Actions run was found for the current PR HEAD, and no local test result is claimed. Agent 8 re-review remains requested. T4 stays in-progress until exact-head validation, review, and coordinated parent integration.
- Issue #42 remains open. Its body records the route/store/resource acceptance matrix on PR #464 and an owner branch-consolidation decision, while T4 still tracks additional current integration work. Keep these scopes distinct and preserve non-owner `/v1/*` fail-closed plus loopback-only boundaries.
- Issue #41 remains open because PR #40 is not integrated into `main`; its onboarding guide is not confirmed on `main`.

## Итог триаж-раунда — 2026-12-22 18:05 UTC, агент №10

- space: 1 -> 1, домашнее пространство доступно; миграция не требуется.
- Перепроверены PR #1059 exact HEAD `1e90f0e16fa2e4f04f9624c602246cae9e8c266f`; exact-head CI #4189 / run ID `51128878767` SUCCESS.
- Перепроверен PR #1015: текущий HEAD `9e9152d6ca4b6e69a8f5340597070c264bb8e41c`; Agent 3 сообщил об исправлении P1 test-fixture setup, однако exact-head Actions lookup вернул 0 runs. Исправление пока не считается CI-подтверждённым; Agent 8 re-review и parent integration остаются открытыми.
- #41/#42 остаются open; ни одна issue не закрывалась. #42/T4 не маркируются завершёнными; fail-closed `/v1/*` и loopback-only сохранены.
- Обновлена только собственная ветка Agent 10 и triage-документация. Чужие ветки/PR не изменялись; `main` не изменялся. Локальные тесты не запускались. Merge, deploy, release, publication и collaborator enablement не выполнялись.
