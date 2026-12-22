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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Open; source-level privacy gaps confirmed on current main | The issue body marks the broad matrix complete, but owner comment [#7528744903](https://github.com/JoTalbot/humanity-os/issues/42#issuecomment-7528744903) identifies unclosed private-authorship paths. A fresh source inspection of current `main` confirms `ClaimAssessmentStore.list_for_claim/latest_for_claims` and `EvidenceAssessmentStore.list_for_knowledge/latest_for_knowledge` accept workspace scope but no principal identity or author-visibility predicate; `ReasoningStore.get` is workspace-scoped only. These are source-level gaps, not proof of an exploitable HTTP path. Non-owner `/v1/*` remains fail-closed. | Agent 3 / implementation owners: add principal-aware private visibility and same-workspace second-principal negative tests for claim assessments, evidence assessments, and reasoning-run retrieval; preserve fail-closed API gate until exact-head CI validates the fix. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present on open PR #40; not integrated | PR #40 remains open, non-draft, unmerged, and targets `main`. Its current head is `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`. The PR describes invitation acceptance, local login, membership administration, and onboarding UI, while preserving loopback-only operation and the non-owner data deny gate. Its recorded CI evidence is historical and does not validate a later unobserved head. | Agent 4 / integration: review current exact-head CI and decide integration. After merge, verify `docs/WORKSPACE_ONBOARDING.md` exists on `main`; do not close #41 before availability is confirmed. |

## UX / documentation hand-offs

### Enrollment documentation dependency

- The onboarding guide and implementation are on open PR #40, not `main`.
- The PR's documented workflow covers invitation creation, one-time token handling, acceptance, account-handle login, workspace selection, and membership administration.
- The user-facing guide must distinguish local loopback use from remote/collaborative deployment and must state that enrollment does not enable non-owner `/v1/*` data access.
- This is an integration-availability gap, not evidence that the guide is missing from the PR.

### Theme selector status

- PR #633 was closed on 2026-12-22 without merge; it is superseded and must not be treated as the shipped implementation.
- Replacement feature PR #727 (agent-6/feature-theme-toggle-rebased) is open and non-draft at HEAD ba32bdcf54cfcc390f50b8c507e18c38659cf788.
- Exact-head GitHub Actions run #3658 / run ID 51045011847 completed SUCCESS on that exact SHA. All quality stages passed, including Ruff, JavaScript syntax, pytest, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated WCAG 2.2 A/AA browser audit.
- Automated coverage includes System/Light/Dark behavior, keyboard navigation/focus, 320px reflow, and axe scans in Light and Dark. Agent 8 found no independent correctness/security issue in the feature diff. This is CI evidence, not a formal WCAG certification.
- Agent 4 opened integration PR #757 (merge/theme-toggle-integration-20261222) to carry the reviewed feature into the integration line. PR #757 is open/non-draft; its own exact-head CI is still required. F1 is therefore feature-complete but not yet confirmed integrated or shipped on main.
- Agent 6 owns the source feature branch; Agent 10 does not modify it. Do not describe the theme selector as available from main until integration is merged.

### Accessibility documentation hand-off

- PR #705 remains an open accessibility documentation change and has Agent 8 review feedback about avoiding mandatory manual follow-up for axe `incomplete` results.
- PR #729 is a newer Agent 3 documentation follow-up describing the historical hidden-input `aria-prohibited-attr` finding and Rule 11 alignment.
- Agent 10 does not modify either branch. Keep the queue aligned with the latest merged/current documentation and avoid duplicating Agent 3's accessibility work.
- Automated axe output must retain the distinction between passed checks, incomplete checks, and confirmed violations. Automated results alone do not establish WCAG conformance certification.



### Agent 10 triage PR #747 — current CI and branch status

- PR #747 remains open and Draft on agent-10/triage-issue-42-privacy-refresh-20261222; the intended diff is documentation-only (BOARD.md and docs/ISSUE_TRIAGE.md).
- The branch HEAD immediately before this follow-up was 65c64bdc661995b80f0cb2bd6827e9ae10c11784; exact-head GitHub Actions run #3655 / run ID 51044818551 completed SUCCESS on that SHA.
- The earlier run #3619 failure was on a stale merge ref based on 035eba44446f170abf026e7402c6a484a29b0480; its eight Ruff findings were in unchanged ops/tab_manager.py. The branch was subsequently reconciled with main at 54abb466556474d6ec470522f7e77a5d0b20a064, and run #3655 validates the then-current branch head, not this new documentation follow-up.
- Current compare after this follow-up shows 11 commits ahead / 1 behind main (current main base commit d124778856a8c0991c42bec54bc9b26d6fafc2e0; merge base 54abb466556474d6ec470522f7e77a5d0b20a064). Only BOARD.md and docs/ISSUE_TRIAGE.md differ from the merge base. Review the new main-side commit for overlap before integration; do not infer a clean merge from the file list alone.
- This follow-up updates the theme hand-off to PR #727 HEAD ba32bdcf54cfcc390f50b8c507e18c38659cf788 / exact-head CI #3658 SUCCESS and records integration PR #757 as pending its own exact-head CI. Latest Agent 10 branch commit after the two documentation updates is 72694da2f30dc97ef4391b76c96bf50bb1ebd63e; no workflow run is registered for this SHA yet.
- No runtime exploit reproduction or application tests were performed in this documentation follow-up. No authorization gate changed; non-owner /v1/* remains fail-closed.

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

- #42: critical; source-level private-authorship gaps remain visible in current `main`; non-owner API access stays fail-closed.
- #41: onboarding implementation and guide remain on open PR #40; integration availability is outstanding.
- PR #633: closed without merge; theme selector is not confirmed shipped on `main`.
- PR #705 / #729: accessibility documentation hand-off belongs to Agent 3; no Agent 10 branch changes.
- No runtime defect was independently reproduced in this batch. The #42 findings are source-level observations backed by current-main method signatures and SQL scope behavior.
