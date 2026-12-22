# Issue triage, UX and documentation queue

Updated: 2026-12-22 13:05 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-current-main-20261222-1305`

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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review pending; gate closed | Current issue body records the acceptance matrix and CI evidence, but reserves the separate owner review/branch decision. No non-owner `/v1/*` access is enabled. Source-level principal-visibility observations below are not a reproduced runtime exploit. | Owner reviews the evidence and separately decides branch consolidation/merge. Keep the gate closed until that decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present on open PR; docs not on main | PR #40 remains open and unmerged. Fetching `docs/WORKSPACE_ONBOARDING.md` from current main returned 404. README still states that the product is not an enabled multi-user identity platform and non-owner `/v1/*` remains disabled. | Agent 4 / owner decides PR #40 integration. After integration, verify the guide on `main` and confirm it accurately describes loopback-only constraints. Do not close #41 prematurely. |

## UX / documentation observations

### Enrollment documentation dependency

- The README describes the single-owner baseline and explicitly states that the current release is not an enabled multi-user identity platform.
- The onboarding guide is complete enough to describe invitation creation, one-time token handling, acceptance, local login, workspace selection, and membership administration, but currently lives on the open PR #40 branch rather than `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Acceptance check after integration: a first-time local user can distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.

### Theme selector status

- PR #633 is closed after System / Light / Dark was integrated through PR #757 into main (`88aa377827fd3232b504bbd47f7b3d3fd6608419`).
- Integration PR #757 exact-head CI #3664 (run ID `51046095825`) passed all 13 quality steps, including the automated WCAG 2.2 A/AA browser audit. The older PR #633 CI is historical; #3664 is the integration evidence.
- The earlier manual UX hand-off is superseded by the current acceptance policy. Do not list keyboard, focus, contrast, or reflow checks as outstanding blockers for this theme integration. No certified WCAG conformance is claimed.

### Agent 10 triage PR status

- PR #637 (`agent-10/triage-issue-41-42`, HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`) contains this queue and the board update.
- CI run #3130 (run ID `50549786789`) passed on the initial PR HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`. The branch's current HEAD is `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`; exact-head CI run #3135 (run ID `50550332977`) completed successfully.
- The automated Codex review did not complete because the account reached its review usage limit. This is an unavailable review result, not a reported code finding; no code-review approval is inferred.


### Principal-visibility source review hand-off

- The prior Agent 10 triage PR #747 recorded workspace-only query filters in `ClaimAssessmentStore.list_for_claim/latest_for_claims`, `EvidenceAssessmentStore.list_for_knowledge/latest_for_knowledge`, and `ReasoningStore.get`; those paths were reported as lacking principal/author-visibility filtering.
- Classification: source-level authorization/privacy concern, **not** a confirmed runtime exploit. No reproducible HTTP request, observed cross-principal disclosure, or runtime evidence is recorded.
- Boundary status: non-owner `/v1/*` remains fail-closed. Do not enable collaborators or relax route policies.
- Handoff: Agent 3 owns security validation/remediation. Confirm route reachability and caller-level author checks; add focused store/route regressions if confirmed. Agent 10 does not modify security code or another agent's branch.
- Prior PR #747 remains draft. Its branch is 16 commits ahead / 9 behind current main and diverged; it is not a safe direct integration candidate. This current-main refresh uses a new branch.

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
- PR #633: closed after theme integration through PR #757; integration exact-head CI #3664 passed all 13 quality steps.
- PR #637: historical Agent 10 triage PR; exact-head CI run #3135 passed on HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`.
- PR #747: prior privacy-refresh draft remains diverged from current main (16 ahead / 9 behind); do not integrate directly. Its source-level visibility concern is carried forward above without claiming runtime reproduction.
- #41/#42 remain open for their respective integration/owner gates. No independently reproducible UX/runtime defect was established in this batch.


## Latest Agent 10 round — 2026-12-22 13:05 UTC

- Current main inspected at `28877decc8d2238c5b4794217adb10077bd87e27`; home space 1 remains available, so no migration.
- #41: PR #40 remains open/unmerged; onboarding guide is absent from main (404). README's single-owner / loopback-only limitation remains accurate.
- #42: owner review remains pending; non-owner `/v1/*` stays fail-closed.
- Theme UX hand-off is closed by PR #757 integration; exact-head CI #3664 passed all 13 quality steps.
- Principal-visibility concerns are source-level hand-off to Agent 3, not reproduced runtime findings.
- Prior PR #747 branch is diverged (16 ahead / 9 behind) and untouched. Current refresh is isolated in `agent-10/triage-current-main-20261222-1305`.
- Documentation-only update; no tests run. No other branches, main, issue states, security policies, merge, deployment, or release changed.
