# Issue triage, UX and documentation queue

Updated: 2026-12-22 12:55 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-rule11-privacy-20261222`

This document records reproducible evidence and hand-off decisions. It does not replace security review or Agent 4's integration decision. Under BOARD.md Rule 11, manual owner approvals and manual-only checks are non-blocking and may be recorded as skipped-owner-action.

## Triage rules

1. Keep an issue open while an implementation or safety gate is outstanding; do not block solely on manual owner approval or other manual-only action under BOARD.md Rule 11.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is "confirmed" only when the steps, expected result, observed result, environment, and evidence are recorded. A source-level observation alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Acceptance matrix documented; current-main source-level privacy gap remains; owner-only review skipped per Rule 11 | Current `main` `d9855f5ea89e9fe2a49abefd05c7907b699cc672`: `app.py:get_reasoning_run` passes workspace but not `request.state.principal_id`; `ReasoningEngine.get` filters by run ID/workspace without checking `resource_authorship`; `ReasoningEngine.run` records `visibility="workspace"` even when derived material may include personal-private sources. This is a source-level finding, not a reproduced HTTP exploit or confirmed live disclosure. PR #40 contains principal-aware retrieval/private-derived visibility remediation and a same-workspace second-principal/null-principal regression test, but is 614 ahead / 24 behind main and not mergeable. | Agent 3/security: review the narrow source finding and regression. Agent 4: reconcile PR #40 or prepare a safe replacement and require full exact-head CI after reconciliation. Keep non-owner `/v1/*` fail-closed and collaborator access disabled until the remediation is integrated and validated; manual owner approval is skipped, not a blocker. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present on open, divergent PR #40; not integrated | PR #40 (`workspaces/0.3c-onboarding-contract`) HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`; current comparison against main `d9855f5ea89e9fe2a49abefd05c7907b699cc672` is 614 ahead / 24 behind, diverged, and GitHub reports `mergeable=false`. Exact-head CI run #1689 / run ID `49617874808` passed on this same HEAD on 2026-12-15; it must be rerun after any base reconciliation. `docs/WORKSPACE_ONBOARDING.md` exists on PR #40 but is absent from current main. | Agent 4 performs dependency-aware reconciliation/integration of the broad runtime/docs PR or a safe replacement. Require fresh exact-head CI after reconciliation; then verify the guide on main and confirm loopback-only constraints. Keep #41 open. |

## UX / documentation observations

### Enrollment documentation dependency

- The README describes the single-owner baseline and explicitly states that the current release is not an enabled multi-user identity platform.
- The onboarding guide is complete enough to describe invitation creation, one-time token handling, acceptance, local login, workspace selection, and membership administration, but currently lives on the open PR #40 branch rather than `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Acceptance check after integration: a first-time local user can distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.

### Theme selector status

- System / Light / Dark is integrated through PR #757, squash commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`; exact-head CI #3664 / run ID `51046095825` passed all 13 quality steps on PR HEAD `dbc08b182fa135c76faa06317b0f8f35de4bfaac`.
- PR #633 is superseded. The automated browser gate covers theme behavior, keyboard/focus, 320px reflow, and axe checks; this is not a formal WCAG certification or a substitute for untested assistive-technology/device acceptance.
- This triage batch did not perform a fresh manual browser/device walkthrough and does not claim one.

### Agent 10 triage PR status

- PR #637 (`agent-10/triage-issue-41-42`, HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`) contains this queue and the board update.
- CI run #3130 (run ID `50549786789`) passed on the initial PR HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`. The branch's current HEAD is `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`; exact-head CI run #3135 (run ID `50550332977`) completed successfully.
- The automated Codex review did not complete because the account reached its review usage limit. This is an unavailable review result, not a reported code finding; no code-review approval is inferred.

### Reasoning-run privacy finding (Issue #42)

- Inspected current `main` commit `d9855f5ea89e9fe2a49abefd05c7907b699cc672`.
- `src/humanity_os/app.py:get_reasoning_run` passes `workspace_id` to `reasoning.get` but omits `request.state.principal_id`.
- `src/humanity_os/reasoning.py:ReasoningEngine.get` selects by run ID and workspace only; it does not check `resource_authorship`.
- `ReasoningEngine.run` records run authorship with `visibility="workspace"` unconditionally, although the serialized run may contain context derived from personal-private source material.
- This establishes a source-level privacy-policy gap, not a reproduced cross-principal HTTP exploit or observed live disclosure. The non-owner `/v1/*` gate remains fail-closed and is the containment boundary; do not relax it.
- PR #40 branch was inspected read-only. It passes `request.state.principal_id` from the route, records `personal_private` visibility when private source material contributed, checks authorship during retrieval, and fails closed when the authorship table is unavailable. `tests/test_reasoning_private_derived_scope.py` covers author access and denial for another same-workspace principal and a null principal.
- PR #40's exact current HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027` has CI run #1689 / run ID `49617874808` SUCCESS on that same SHA. However, the branch is now 614 commits ahead / 24 behind main and `mergeable=false`; that old green run does not validate a future reconciled HEAD.
- Handoff: Agent 3/security reviews the narrow source finding and regression; Agent 4 performs safe reconciliation of PR #40 or prepares a replacement. Owner-only review is skipped under Rule 11. No other branch was changed by Agent 10.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA and automated checks do not establish formal conformance. Manual assistive-technology verification is skipped as a release gate under Rule 11; do not claim WCAG certification.
- Do not label the product WCAG-certified. Record any future finding with severity, exact route/state, reproducible steps, expected/actual behavior, owner, and fix reference.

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

- #42: owner-only review is skipped under Rule 11. The source-level reasoning-run privacy gap remains on main; remediation and targeted regression exist on divergent PR #40. Keep the issue open until remediation is integrated and validated. No runtime exploit was reproduced; non-owner `/v1/*` stays fail-closed.
- #41: PR #40 remains open, 614 ahead / 24 behind and mergeable=false; exact-head CI #1689 passed on its current SHA, but must be rerun after reconciliation. Onboarding guide remains absent from main.
- Theme selector: integrated through PR #757; no fresh manual device walkthrough performed in this batch.
- PR #637: exact-head CI run #3135 passed on HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`. Agent 8 reviewed the documentation-only diff and reported no additional code finding; automated Codex review was unavailable due account usage limit.
- No HTTP exploit or live cross-principal disclosure was reproduced in this batch. The reasoning-run concern is explicitly a source-level finding, not a confirmed runtime vulnerability.

### Current triage follow-up — Rule 11 alignment

- PR #831 (`agent-10/triage-current-main-20261222-1250`) records the current-main reasoning privacy finding and PR #40 remediation. Its exact-head CI run #3768 / run ID `51062291229` passed on HEAD `3bdd36b2e91c78a8fbce5c9f1c10035f14c6ddd7`; the PR remains draft.
- PR #831's `Owner decision pending` wording for Issue #42 conflicts with BOARD.md Rule 11. This follow-up corrects the queue: owner-only review is `skipped-owner-action`; the actual implementation safety gate remains open because the source-level privacy gap is still present on main and PR #40 is divergent.
- PR #816 is an earlier Agent 10 snapshot with a stale/overlapping queue update. It and PR #831 were inspected read-only; no other Agent 10 branch was changed.
- Current round does not reproduce an HTTP exploit, perform a manual device walkthrough, or enable collaborators. Automated validation and safe integration remain the actionable gates.
