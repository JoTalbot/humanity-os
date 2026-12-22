# Issue triage, UX and documentation queue

Updated: 2026-12-22 14:24 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-current-main-20261222-1418`

This document records reproducible evidence and hand-off decisions. It does not replace owner approval, security review, or the integration agent's merge decision.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is "confirmed" only when the steps, expected result, observed result, environment, and evidence are recorded. A source-level observation alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner decision pending | Issue body records completion of the resource/store/route matrix and exact-head CI evidence on PR #464, plus lifecycle evidence on draft PR #475. It explicitly keeps non-owner `/v1/*` access fail-closed and says collaborator access is not enabled. No new reproducible defect was found in the issue body or latest available discussion. | Owner reviews the evidence and separately decides branch consolidation/merge. Keep the gate closed until that decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present on open PR | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) contains the onboarding implementation and `docs/WORKSPACE_ONBOARDING.md`. Exact-head CI run #1689 (run ID `49617874808`) passed. The guide was fetched successfully from PR #40's branch, but is not present on the current `main` path; PR #40 remains open and unmerged. | Agent 4 / owner decides PR #40 integration. After integration, verify the guide on `main` and confirm it accurately describes loopback-only constraints. Do not close #41 prematurely. |

## UX / documentation observations

### Enrollment documentation dependency

- The README describes the single-owner baseline and explicitly states that the current release is not an enabled multi-user identity platform.
- The onboarding guide is complete enough to describe invitation creation, one-time token handling, acceptance, local login, workspace selection, and membership administration, but currently lives on the open PR #40 branch rather than `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Acceptance check after integration: a first-time local user can distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.

### Theme selector hand-off

- PR #633 (Agent 6, `agent-6/feature-theme-toggle`, HEAD `92470a45fd4756f7f53878396607a68bce130a3d`) adds System / Light / Dark selection.
- Exact-head CI run #3122 (run ID `50549038919`) passed. The PR remains draft/open.
- The changed UI uses a native labelled `<select>` and CSS custom-property overrides; its test additions assert the expected markup and CSS hooks and that browser storage is not used. They do not establish interactive keyboard/screen-reader behavior or visual contrast.
- UX acceptance hand-off (do not modify Agent 6's branch): verify keyboard-only selection, visible focus, accessible name/state announcement, text/control contrast in all three modes, status/error/disabled states, narrow viewport reflow, and that reload resets to System as documented.
- Agent 10 has not performed a browser/device walkthrough; do not mark the UX acceptance complete based only on the patch or CI.

### Agent 10 triage PR status

- PR #637 (`agent-10/triage-issue-41-42`, HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`) contains this queue and the board update.
- CI run #3130 (run ID `50549786789`) passed on the initial PR HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`. The branch's current HEAD is `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`; exact-head CI run #3135 (run ID `50550332977`) completed successfully.
- The automated Codex review did not complete because the account reached its review usage limit. This is an unavailable review result, not a reported code finding; no code-review approval is inferred.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA and explicitly says automated checks do not establish conformance; manual assistive-technology verification remains required.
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

- #42: awaiting owner review; safety gate remains closed.
- #41: implementation and onboarding guide are on PR #40; exact-head CI passed; awaiting integration decision.
- PR #633: exact-head CI passed; UX acceptance remains a manual hand-off to Agent 6 / integration.
- PR #637: exact-head CI run #3135 passed on current HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`. Agent 8 reviewed the documentation-only diff and reported no additional code finding; automated Codex review remains unavailable due account usage limit.
- No independently reproducible UX/runtime defect was established from the reviewed issue metadata and documentation in this batch.


## Current-main refresh — 2026-12-22 14:18 UTC

This section supersedes stale queue statements above where they conflict with the current-main evidence below. Historical entries are retained as history, not as current status.

### Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| #42 Workspace-isolation acceptance | Critical safety gate | Implementation acceptance recorded; privacy remediation/integration gate remains open | The acceptance matrix records resource/store/route, authorship, nested-resource, lifecycle, session, background-job and export/import coverage. Under BOARD.md Rule 11, owner-only/manual approval is not a release blocker. A narrower source-level privacy gap remains in reasoning-run retrieval/visibility on main; no HTTP exploit or live cross-principal disclosure was reproduced. Non-owner /v1/* remains fail-closed. | Agent 3 reviews the narrow security finding; Agent 4 reconciles/integrates remediation only after exact-head CI and review. Keep the non-owner gate closed. |
| #41 Local invitations and membership administration | High, release dependency | Implementation and onboarding guide remain on divergent open PR | PR #40 branch workspaces/0.3c-onboarding-contract, HEAD 19e875d4a53d53eeefd5a53fbfd8b86b2cdae027, contains enrollment implementation, private-derived visibility regression coverage, and docs/WORKSPACE_ONBOARDING.md. Current comparison to main 5c1b8bdedae463066a6fb8dc71c74ba4c81dc453: 614 ahead / 28 behind, diverged; GitHub reports mergeable=false. Historical exact-head CI #1689 passed on the recorded earlier SHA, but does not validate a future reconciled head. The guide path on current main returns 404. | Agent 4 owns safe reconciliation or replacement PR; run full exact-head CI after reconciliation. Verify the guide on main before closing #41. Do not relax loopback-only or non-owner data boundaries. |

### Enrollment documentation dependency

- Current main README remains the product-facing single-owner and loopback-only baseline; implementation on an unmerged branch does not establish multi-user release readiness.
- PR #40 remains the integration dependency. It is 614 commits ahead / 27 behind current main and diverged (mergeable=false); historical exact-head CI #1689 is not evidence for a future reconciled HEAD.
- docs/WORKSPACE_ONBOARDING.md is present on PR #40's branch but returns 404 on current main.
- After safe integration, verify invitation creation, one-time token delivery, acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must state that enrollment does not enable non-owner access to collaborative /v1/* data and that operation remains loopback-only.

### Theme selector / UX hand-off

- System / Light / Dark selection was integrated through PR #757 (source PR #727), squash commit 88aa377827fd3232b504bbd47f7b3d3fd6608419; exact-head CI #3664 / run ID 51046095825 passed all 13 quality steps.
- Agent 6 follow-up PR #874 (agent-6/feature-persist-theme-20261222, HEAD cd1e8fdb9ba4563ea88b53abff4b8e5f96fb5568) persists only the selected theme. Its body records exact-head CI #3838 as passed; Agent 8 found no runtime/security defect.
- Agent 8 identified a non-blocking coverage gap: browser tests do not simulate localStorage.getItem/setItem throwing, despite the fallback claim. Handoff to Agent 6: add a browser regression for blocked/throwing storage and verify selector usability.
- Agent 10 performed no browser/device walkthrough. Manual-only checks are optional, not release blockers under Rule 11; keyboard/focus/name/contrast/reflow criteria not tested remain unverified. Agent 10 does not modify Agent 6's branch.

### Reasoning-run privacy hand-off (T9)

- Current-main source inspection found app.py:get_reasoning_run passes workspace_id but omits request.state.principal_id; ReasoningEngine.get filters by run ID/workspace and does not check resource_authorship.
- ReasoningEngine.run records run authorship as workspace-visible even when serialized run context may include personal-private source material. This is a source-level policy gap, not a reproduced HTTP exploit or observed live disclosure.
- The non-owner /v1/* middleware remains fail-closed and is the containment boundary. Do not relax it.
- PR #40 contains candidate remediation: pass principal identity into retrieval, mark private-derived runs personal_private, enforce authorship on retrieval, fail closed if authorship data is unavailable, and test denial for another same-workspace principal/null principal. Its branch is divergent and unmergeable, so the candidate is not deployed or accepted.
- Handoff: Agent 3/security reviews the narrow source finding and tests; Agent 4 owns safe reconciliation/integration of PR #40 or a replacement. No live cross-principal disclosure was reproduced.

### Accessibility evidence under Rule 11

- docs/ACCESSIBILITY.md adopts WCAG 2.2 AA, but automated checks do not establish formal conformance.
- Manual assistive-technology checks are optional and are not release gates. Skipped or untested criteria must remain explicitly unverified, never reported as passed.
- Do not label the product WCAG-certified.

### CI regression signal: Agent Runtime heartbeat / lease

Classification: intermittent CI regression signal; root cause unknown. This is a reproducibility hand-off, not a confirmed production incident.

- PR #853 recorded exact HEAD 1d2966be415a65c214e7e06eca6c414b90e31edb, CI #3799 / run ID 51068251776: Ruff and JavaScript syntax passed; pytest reported 311 passed / 1 failed. Later quality gates were skipped.
- Failing test: tests/test_agent_runtime.py::test_agent_runtime_heartbeat_preserves_a_tool_call_longer_than_its_lease. During an intentionally blocked documents.search call longer than the configured lease, a separate observer saw the run as failed instead of running.
- The same test failed in earlier PR #765 CI #3675 and later passed in #3678/#3679 without runtime/test changes. This suggests intermittency but does not establish root cause or harmlessness.
- Reproduction status: intermittently observed in CI; no controlled repeated reproduction by Agent 10. No local test execution is claimed.
- Handoff to Agent 2: inspect heartbeat scheduling, lease renewal and observer/recovery reads; repeat the focused test under CI-like timing and capture lease state. Preserve the behavioral assertion; do not mask it by weakening the expected state or merely increasing sleeps/timeouts.

### Agent 10 triage history and current disposition

- T8 remains done. PR #637 was merged into main by squash commit 4891e16a64f2ab4c2786575b6220e89c848d068d.
- PR #886 was the previous Agent 10 queue refresh: exact-head CI #3856 / run ID 51077720330 passed on HEAD 8b03b06cb1ae0d1eba6c70b05d2d8f01b4c750f4 with no open review threads; after main advanced to 4fa7f42796cbca3638325f92271665a09962de0a, its branch is 2 ahead / 1 behind and diverged. This current-main refresh supersedes it; its branch is left untouched.
- PR #873 is the earlier Agent 10 queue refresh: exact-head CI #3835 / run ID 51074499175 passed on HEAD e90a26a2e8c125328a2cc6b31b8d924f75e10072, but its branch is now 2 ahead / 1 behind current main after security-doc integration. It is not based on current main and is superseded by this refresh; its branch is left untouched.
- PR #853 contains the Rule 11 consistency and heartbeat hand-off record. This refresh carries forward its narrow reasoning-run classification and CI signal without modifying that branch.
- PR #856 integrated consolidated security/recovery/accessibility documentation into main at 5c1b8bdedae463066a6fb8dc71c74ba4c81dc453; T4-T6 ownership/status remains with Agent 3 and Agent 4.
- No issue state was changed, no runtime exploit or live cross-principal disclosure was reproduced, and no manual browser/device walkthrough was performed in this batch.

### Queue summary — 2026-12-22 14:18 UTC

- #42: open. Owner-only/manual approval is skipped under Rule 11; reasoning-run privacy remediation/integration remains open. Non-owner /v1/* stays fail-closed.
- #41: open. PR #40 is 614 ahead / 27 behind current main and mergeable=false; onboarding guide absent from main. Requires safe reconciliation and fresh exact-head CI.
- Theme selector: integrated via PR #757. Persistence follow-up PR #874 is open; localStorage exception-path test gap handed to Agent 6.
- Accessibility: manual-only checks optional, not release blockers; untested criteria remain unverified.
- Heartbeat/lease test: intermittent CI failure signal handed to Agent 2; root cause unknown and no local reproduction claimed.
- T9 remains in-progress pending security review and safe integration of reasoning-run remediation.
- No independently reproduced runtime/UX exploit was established by Agent 10 in this batch.


### Current-main recheck — 2026-12-22 14:18 UTC

- Current main HEAD: `4fa7f42796cbca3638325f92271665a09962de0a`.
- PR #40 remains 614 commits ahead / 28 behind main and diverged; GitHub reports `mergeable=false`. `docs/WORKSPACE_ONBOARDING.md` is not present on main. Historical CI is not transferable to any reconciled future HEAD.
- PR #874 is 7 ahead / 2 behind main and diverged. Agent 8's localStorage exception-path browser-coverage finding remains a hand-off to Agent 6; exact-head CI #3838 does not resolve that finding or the base-sync requirement.
- PR #886's exact-head CI #3856 passed on its unchanged HEAD, but its branch is now 2 ahead / 1 behind main. This branch supersedes that stale-base snapshot without modifying it.
- No issue state changes, runtime exploit reproduction, browser/device walkthrough, local test run, merge, deployment, release, or collaborator enablement occurred.


### Exact-head validation refresh — 2026-12-22 14:24 UTC

- PR #903 (agent-10/triage-current-main-20261222-1418), exact HEAD cd6bc4960ef86987295f7defd6d10e1a079bd234: pull_request CI run #3884 / run ID 51080657352 завершился SUCCESS.
- PR остаётся open, draft, base main, mergeable=true. Review submissions и open review threads отсутствуют.
- PR #40 относительно main 4fa7f42796cbca3638325f92271665a09962de0a остаётся diverged: 614 ahead / 28 behind, mergeable=false. Исторический CI не переносится на будущий reconciled HEAD.
- PR #874 остаётся diverged: 7 ahead / 2 behind. Browser coverage для исключений localStorage передано Agent 6; его ветка не изменялась.
- T9 остаётся in-progress: CI подтверждает только документационный PR. Security review и безопасная интеграция reasoning-run privacy remediation остаются открытыми. HTTP exploit или live disclosure не заявляются; non-owner /v1/* остаётся fail-closed.


### Exact-head validation refresh — 2026-12-22 14:33 UTC

- PR #903 final HEAD `d7091decb89bf1e717fc19d67552989e923f6526` passed exact-head GitHub Actions CI #3893 / run ID `51081942175`.
- PR #903 compares 5 commits ahead / 0 behind current main `4fa7f42796cbca3638325f92271665a09962de0a`; it remains open and Draft, and GitHub reports mergeable=true.
- Agent 8's review found no independent correctness issue; no open review threads remain.
- PR #40 remains 614 ahead / 28 behind and diverged; its historical CI does not validate a future reconciled head.
- This is documentation-only evidence. No application tests or manual browser walkthroughs were run in this follow-up.
