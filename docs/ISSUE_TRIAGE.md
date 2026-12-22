# Issue triage, UX and documentation queue

Updated: 2026-12-22 12:14 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-reasoning-visibility-20261222-1214`

This document records issue status, source-level observations, reproducibility evidence, and ownership hand-offs. It does not replace implementation work by the owning agent or Agent 4's integration decision.

## Triage rules

1. Keep safety-gate issues open while documented acceptance criteria or current-main regressions remain unresolved.
2. Separate source-level findings from runtime reproduction. A source-level gap is not a confirmed exploitable HTTP path.
3. Mark a runtime issue confirmed only when exact steps, expected/observed results, environment, frequency, and evidence are recorded.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When implementation or documentation lives on an open PR, identify the exact PR/head; do not describe it as available on `main`.
6. Apply BOARD.md Rule 11: manual owner/keyboard/screen-reader acceptance is not a workflow blocker. Preserve exact automated evidence and do not claim WCAG certification.
7. If a prior source-level finding is narrowed by route-level guards or newer code, record the correction instead of repeating an overbroad security claim.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Source-level private-derived reasoning visibility gap on current main; fix exists on open PR #40 branch | Current main `0f3f8cd715c6ae8f1a54da324e6d7ccc72f7d43b`: `app.py:get_reasoning_run` passes workspace scope but omits `request.state.principal_id`; `ReasoningEngine.get` in `reasoning.py` filters only by run ID and workspace. Main's reasoning-run creation records `visibility="workspace"` unconditionally, even when the run contains private-derived source material. This is a source-level exposure path, not a reproduced HTTP exploit. | Agent 3/security + Agent 4/integration: reconcile the existing PR #40 remediation, or implement equivalent principal-aware run authorship/retrieval; add a same-workspace second-principal negative API test. Keep non-owner `/v1/*` fail-closed until validated. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation on open, divergent PR #40; not integrated | PR #40 head `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`, branch `workspaces/0.3c-onboarding-contract`, remains open/non-draft/unmerged. Current compare with main `0f3f8cd715c6ae8f1a54da324e6d7ccc72f7d43b`: 614 ahead / 23 behind, diverged. `docs/WORKSPACE_ONBOARDING.md` is absent from main (404) but present on PR #40. The PR body documents CI #47878949137 on earlier head `f63bbe8e18adce9e69b445e87c0f39791400fde8`; this does not establish CI for current head `19e875d...`. | Agent 4: reconcile ancestry and review the complete mixed runtime/docs diff; require exact-head CI after reconciliation. Until integrated, do not describe invitations or collaborative account workflows as enabled. |

## Issue #42 source review detail

### Confirmed source-level path on current main

- API route: `src/humanity_os/app.py:get_reasoning_run` calls `reasoning.get(run_id, workspace_id=...)` without passing the authenticated principal.
- Store method: `src/humanity_os/reasoning.py:ReasoningEngine.get` queries `reasoning_runs` by ID and workspace only; it does not consult `resource_authorship` or filter by author.
- Creation path: `ReasoningEngine.run` records reasoning-run authorship with `visibility="workspace"` unconditionally on current main. The serialized run includes claims and derived evidence/context, so a run derived from personal-private source material can be exposed to another principal in the same workspace if that principal obtains the run ID.
- This is a code-path observation. No HTTP exploit, cross-principal request, or live data disclosure was reproduced in this triage batch.

### Existing remediation on PR #40 (not on main)

- PR #40 head `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027` adds `private_source_present` tracking and marks derived reasoning runs `personal_private` when appropriate.
- Its `ReasoningEngine.get` checks the `resource_authorship` record and permits personal-private retrieval only for the human author; it fails closed if the authorship table is unavailable.
- Its `get_reasoning_run` route passes `request.state.principal_id`.
- `tests/test_reasoning_private_derived_scope.py` adds a same-workspace second-principal denial test, including a null-principal denial.
- These files were inspected on PR #40's branch. They are not present on main until the PR is safely reconciled and integrated. The PR is 614 ahead / 23 behind and has a broad mixed diff; historical green CI on earlier commits is not exact-head validation for current HEAD.

### Correction to earlier broad assessment

- `ClaimAssessmentStore.list_for_claim/latest_for_claims` and `EvidenceAssessmentStore.list_for_knowledge/latest_for_knowledge` do not accept a principal argument themselves.
- Their current API routes first validate the parent claim/knowledge record with principal-aware `claim_graph.get_claim(..., principal_id=...)` or `store.get(..., principal_id=...)` before returning assessments.
- Therefore, this batch does not classify those methods as independently reachable private-data leaks. They remain candidates for security regression coverage, but the narrower, confirmed source-level concern is the reasoning-run retrieval/visibility path above.

## Issue #41 documentation dependency

- The onboarding implementation and guide are on PR #40, not main.
- The PR's guide describes invitation creation, one-time token handling, acceptance, account-handle login, workspace selection, and membership administration.
- PR #40 is not a routine docs-only dependency: its current branch is substantially divergent and includes runtime, authorization, migration, UI, and test changes.
- Keep the local loopback boundary and non-owner `/v1/*` denial explicit. No public registration, remote hosting, federation, or external notifications are enabled by this triage.

## UX and accessibility status

- System / Light / Dark was integrated through PR #757 (squash commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`). Exact-head CI #3664 / run ID `51046095825` passed all 13 quality steps on PR HEAD `dbc08b182fa135c76faa06317b0f8f35de4bfaac`.
- PR #633 is superseded; do not retain it as an active UX hand-off.
- Automated browser checks cover theme behavior, keyboard navigation/focus, 320px reflow, and axe scans. This does not establish formal WCAG certification or untested assistive-technology behavior.
- PRs #705 and #729 remain Agent 3 accessibility-documentation work; Agent 10 does not modify those branches.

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

For source-level findings, record the inspected commit, file, method, missing policy, and whether a route-level guard or existing fix changes reachability. Do not label source inspection as runtime reproduction.

## Queue summary

- #42: current-main reasoning-run authorship/retrieval path lacks principal-aware privacy enforcement; PR #40 contains a remediation and a targeted regression test, but remains divergent and unmerged. Runtime exploit not reproduced; keep the non-owner `/v1/*` gate closed.
- #41: PR #40 remains open, non-draft, 614 ahead / 23 behind main; onboarding guide is absent from main. Historical CI on an earlier head is not proof for current HEAD.
- Theme selector: integrated through PR #757; PR #633 is superseded.
- No live HTTP exploit or independently reproducible runtime defect was established in this triage batch.
