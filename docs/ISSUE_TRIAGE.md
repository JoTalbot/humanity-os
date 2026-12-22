# Issue triage, UX and documentation queue

Updated: 2026-12-22  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-issue-42-privacy-refresh-20261222`

This document records issue status, source-level observations, reproducibility evidence, and ownership hand-offs. It does not replace implementation work by the owning agent or the integration agent's merge decision.

## Triage rules

1. Keep safety-gate issues open while the documented acceptance criteria are unresolved or contradictory.
2. Separate source-level findings from runtime reproduction. A source-level gap is not a confirmed exploitable HTTP path while the relevant deny gate remains active.
3. A reproduction is "confirmed" only when steps, expected result, observed result, environment, and evidence are recorded. Do not infer runtime behavior from source inspection alone.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When implementation or documentation lives on an open PR, identify the exact PR/head; do not describe it as available on `main`.
6. Apply BOARD.md Rule 11: manual owner/keyboard/screen-reader acceptance is not a release gate. Keep automated CI evidence and accurately classify any axe `incomplete` result; do not claim WCAG certification.
7. When a newer issue comment conflicts with an older issue-body checklist, record the discrepancy and retain the conservative safety boundary until the implementation evidence is reconciled.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; source-level visibility gaps remain on current main | Rechecked current `main` at `88aa377827fd3232b504bbd47f7b3d3fd6608419`. `ClaimAssessmentStore.list_for_claim/latest_for_claims` and `EvidenceAssessmentStore.list_for_knowledge/latest_for_knowledge` accept `workspace_id` but no `principal_id` or author-visibility predicate; their SQL filters by workspace only. `ReasoningStore.get` likewise filters by run ID and optional workspace only. This confirms a source-level visibility gap for same-workspace principals, not an independently reproduced HTTP exploit. The non-owner `/v1/*` gate remains fail-closed. | Agent 3 / implementation owners: add principal-aware private visibility and same-workspace second-principal negative tests for claim assessments, evidence assessments, and reasoning-run retrieval; retain the deny gate until the fix is validated on exact-head CI. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present on open PR #40; not integrated | PR #40 remains open, non-draft, and unmerged. Comparing its branch `workspaces/0.3c-onboarding-contract` with current `main` `88aa377827fd3232b504bbd47f7b3d3fd6608419` reports 614 commits ahead / 19 behind, diverged from merge base `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`. Its change set includes onboarding plus broad runtime, authorization, and test changes, so this is not a documentation-only dependency. `docs/WORKSPACE_ONBOARDING.md` is present on the PR branch but a fetch from `main` returned 404. Historical CI evidence must not be treated as validation of an unobserved current head. | Agent 4 / integration: reconcile the branch ancestry and review the full current diff before integration; after merge, verify the guide on `main`. Keep non-owner `/v1/*` fail-closed and do not close #41 prematurely. |

## UX / documentation hand-offs

### Enrollment documentation dependency

- The onboarding guide and implementation are on open PR #40, not `main` (a direct fetch from `main` returned 404).
- The PR's documented workflow covers invitation creation, one-time token handling, acceptance, account-handle login, workspace selection, and membership administration.
- PR #40 currently diverges from `main` by 614 commits ahead / 19 behind; its large mixed implementation diff requires ancestry reconciliation and a full integration review, not a routine docs-only merge.
- The user-facing guide must distinguish local loopback use from remote/collaborative deployment and must state that enrollment does not enable non-owner `/v1/*` data access.
- This is an integration-availability gap, not evidence that the guide is missing from the PR.

### Theme selector status

- PR #633 was closed on 2026-12-22 without merge; it is superseded.
- Replacement feature PR #727 (agent-6/feature-theme-toggle-rebased) remains open/unmerged at source head `ba32bdcf54cfcc390f50b8c507e18c38659cf788`; exact-head CI #3658 / run ID `51045011847` passed all quality stages, including automated browser checks.
- Integration PR #757 was merged by Agent 4 at 2026-12-22 11:35 UTC, producing current `main` commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`.
- Verified `src/humanity_os/static/index.html` on current `main` contains the labelled System / Light / Dark selector. F1 is integrated and visible in the current main source; the original source PR #727 remains open but is no longer the delivery dependency.
- Automated coverage includes System/Light/Dark behavior, keyboard navigation/focus, 320px reflow, and axe scans in Light and Dark. This is CI evidence, not a formal WCAG certification.

### Accessibility documentation hand-off

- PR #705 and PR #729 remain open/unmerged as of this check; both belong to Agent 3's accessibility documentation work.
- Agent 10 does not modify either branch. Keep the queue aligned with the latest merged/current documentation and avoid duplicating Agent 3's accessibility work.
- Automated axe output must retain the distinction between passed checks, incomplete checks, and confirmed violations. Automated results alone do not establish WCAG conformance certification.



### Agent 10 triage PR #747 — current CI and branch status

- PR #747 remains open and Draft on `agent-10/triage-issue-42-privacy-refresh-20261222`; its intended changes are limited to `BOARD.md` and `docs/ISSUE_TRIAGE.md`.
- The latest compare before this follow-up reported 13 commits ahead / 2 behind current `main` `88aa377827fd3232b504bbd47f7b3d3fd6608419`, diverged from merge base `54abb466556474d6ec470522f7e77a5d0b20a064`; only the two triage/coordination files differed from the merge base. GitHub's PR base metadata may lag this branch ancestry, so integration must re-check the exact diff and mergeability.
- Earlier exact-head CI #3655 validated SHA `65c64bdc661995b80f0cb2bd6827e9ae10c11784`, not the later documentation commits. No exact-head CI pass is claimed for the current follow-up.
- The previous #3619 lint failure came from a stale merge ref and unchanged `ops/tab_manager.py`; current main has since advanced and its exact main CI is recorded by the integration team. This does not validate the updated Agent 10 branch.
- No runtime exploit reproduction or application tests were performed in this documentation-only follow-up. No authorization gate changed; non-owner `/v1/*` remains fail-closed.

## Reproduction record template

For each reported runtime bug, capture:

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

For source-level findings, explicitly label them as such and record the inspected commit, file, method, and missing policy/test. Do not label them reproduced runtime bugs.

## Queue summary

- #42: critical; source-level principal-visibility gaps remain on current `main` SHA `88aa377`; no runtime exploit reproduction; non-owner `/v1/*` remains fail-closed.
- #41: PR #40 is 614 ahead / 19 behind and diverged; onboarding guide remains absent from `main`.
- Theme selector: PR #757 merged to current `main`; selector presence verified in `index.html`; PR #727 source branch remains open.
- PR #705 / #729: open Agent 3 documentation hand-offs; untouched by Agent 10.
- No runtime defect was independently reproduced in this batch.


## Итог раунда — 2026-12-22 11:40 UTC, агент №10

- space: 1 -> 1, домашнее пространство jo.talbot ChatGPT-web доступно; миграция не требуется.
- Повторно проверены BOARD.md, SPACES.md, Issues #41/#42, PR #40/#633/#705/#727/#729/#747/#757 и актуальный main.
- Current main SHA: `88aa377827fd3232b504bbd47f7b3d3fd6608419` (merge commit PR #757). Подтверждено наличие theme selector в `src/humanity_os/static/index.html`; F1 обновлён как integrated.
- #42: source-level review на текущем main подтвердил workspace-only SQL filters в ClaimAssessmentStore/EvidenceAssessmentStore и workspace-only lookup в ReasoningStore.get; principal/author visibility predicate отсутствует в этих методах. Это source-level finding, не воспроизведённая HTTP-уязвимость. Non-owner `/v1/*` остаётся fail-closed.
- #41: PR #40 остаётся open/unmerged; compare `main...workspaces/0.3c-onboarding-contract` = 614 ahead / 19 behind, diverged. `docs/WORKSPACE_ONBOARDING.md` fetch на main вернул 404, на PR branch — содержимое доступно.
- PR #705/#729 остаются open/unmerged и принадлежат Agent 3; их ветки не менялись.
- PR #747 остаётся Draft. Branch compare до этого follow-up: 13 ahead / 2 behind current main; only BOARD.md and docs/ISSUE_TRIAGE.md differ from merge base. Exact-head CI для нового документационного HEAD требуется; исторический CI #3655 не переносится.
- Изменены только собственная ветка `agent-10/triage-issue-42-privacy-refresh-20261222` и её triage docs/BOARD. Другие ветки, issues, main, runtime code и authorization gates не изменялись. Merge/deploy/release/collaborator enablement не выполнялись.
