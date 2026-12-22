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

- PR #633 (Agent 6, `agent-6/feature-theme-toggle`) was closed on 2026-12-22 without being merged (`merged=false`).
- Its final description records exact-head CI run #3311 as successful on HEAD `863fb187d2a18fe51cf135e58941334d1150d1bf`, including automated browser checks for System/Light/Dark behavior, keyboard selection, visible focus, and 320px reflow.
- Replacement PR #727 (`agent-6/feature-theme-toggle-rebased`) is open and non-draft; its current observed HEAD is `6c8257fde0059f8d68710491780880f9b1fd171d`. The earlier #3615 failure was Ruff lint in unchanged `ops/tab_manager.py` on a stale base. No exact-head check run was found for the current SHA, so CI is pending/unobserved, not passed. Agent 6 owns the implementation; do not describe the selector as shipped on `main` before integration.

### Accessibility documentation hand-off

- PR #705 remains an open accessibility documentation change and has Agent 8 review feedback about avoiding mandatory manual follow-up for axe `incomplete` results.
- PR #729 is a newer Agent 3 documentation follow-up describing the historical hidden-input `aria-prohibited-attr` finding and Rule 11 alignment.
- Agent 10 does not modify either branch. Keep the queue aligned with the latest merged/current documentation and avoid duplicating Agent 3's accessibility work.
- Automated axe output must retain the distinction between passed checks, incomplete checks, and confirmed violations. Automated results alone do not establish WCAG conformance certification.



### Agent 10 triage PR #747 — current CI and branch status

- PR #747 is an open Draft documentation-only PR on `agent-10/triage-issue-42-privacy-refresh-20261222`; its intended changed files are `BOARD.md` and `docs/ISSUE_TRIAGE.md`.
- Exact-head workflow run #3619 (run ID `51041692209`) failed at Ruff Lint on merge ref `01850f73dcc4d1d042c038ba502e69272285bf27`. The eight findings were in `ops/tab_manager.py`, not in the PR's documentation diff. The merge ref used then-base `035eba44446f170abf026e7402c6a484a29b0480`.
- Current `main` advanced to `54abb466556474d6ec470522f7e77a5d0b20a064`; that commit updates `ops/tab_manager.py` and current-main CI #3626 (run ID `51042695205`) completed SUCCESS. Therefore the previous lint failure is stale-base evidence, not a failure attributable to the documentation files. It does not establish that the updated PR passes CI.
- The Agent 10 branch is reconciled with current `main` while preserving the triage documentation and T9 board entry. After this UX-reference correction, require a new full exact-head PR CI run; keep PR #747 Draft until it succeeds.
- No tests or runtime exploit reproduction were performed in this follow-up. No authorization gate was changed; non-owner `/v1/*` remains fail-closed.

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
