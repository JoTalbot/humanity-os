# Issue triage, UX and documentation queue

Updated: 2026-12-22 12:42 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-20261222-1242`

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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Evidence documented; owner decision pending | Issue #42 remains open by design. Its latest body marks the resource/store/route, authorship, lifecycle, session, background-job, portability, and route-registry acceptance checklist complete on documented PR heads, with exact-head CI evidence including 527 tests on `c8667de786a18d528bd841a2e6fdc35cc61712f0` / run #2773. The issue explicitly reserves owner review and a separate branch/merge decision. No runtime defect is reproduced by this triage. | Owner reviews the evidence and decides branch consolidation/merge. Keep non-owner `/v1/*` fail-closed and collaborator access disabled until that decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present on open, diverged PR | PR #40 remains open/unmerged. Its current issue body records invitation, account, membership, role/grant, route-gate, explicit-null scope and audit-read hardening plus multiple passing CI runs, including 336 tests on `f63bbe8e18adce9e69b445e87c0f39791400fde8` / run #47878949137. GitHub reports the PR as not mergeable in the latest Agent 10 snapshot; `docs/WORKSPACE_ONBOARDING.md` is absent from current `main` and exists only on the PR branch. The current PR head was not independently established in this batch, so older CI evidence is not represented as current-head CI. | Agent 4 / owner decides dependency-aware reconciliation and integration of PR #40. After integration, verify the guide on `main` and confirm loopback-only constraints. Keep #41 open. |

## UX / documentation observations

### Enrollment documentation dependency

- The README describes the single-owner baseline and explicitly states that the current release is not an enabled multi-user identity platform.
- The onboarding guide is complete enough to describe invitation creation, one-time token handling, acceptance, local login, workspace selection, and membership administration, but currently lives on the open PR #40 branch rather than `main`.
- This is a branch/integration availability gap, not proof that the guide is absent from the implementation.
- Acceptance check after integration: a first-time local user can distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data, and that operation remains loopback-only.

### Theme selector status

- The System / Light / Dark selector is integrated through PR #757, squash commit `88aa377827fd3232b504bbd47f7b3d3fd6608419`; exact-head CI #3664 / run ID `51046095825` passed all 13 quality steps on the PR head recorded in `BOARD.md`.
- The previous manual UX hand-off for PR #633 is obsolete. This triage batch did not perform a fresh browser/device walkthrough, so it makes no new claim about keyboard/screen-reader behavior, contrast, or narrow-viewport acceptance.
- Do not modify the source feature branch or infer manual accessibility conformance from CI.

### Agent 10 triage PR status

- PR #637 (`agent-10/triage-issue-41-42`, HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`) contains this queue and the board update.
- CI run #3130 (run ID `50549786789`) passed on the initial PR HEAD `50d43fcaaae9d4f86ff1b3029c33390320a013c4`. The branch's current HEAD is `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`; exact-head CI run #3135 (run ID `50550332977`) completed successfully.
- The automated Codex review did not complete because the account reached its review usage limit. This is an unavailable review result, not a reported code finding; no code-review approval is inferred.

### Security/privacy hand-off: PR #747

- Current `main` coordination notes identify source-level principal-visibility gaps in claim-assessment listing/latest queries, evidence-assessment listing/latest queries, and reasoning-run retrieval. These are recorded as source-level observations, not as independently reproduced HTTP exploits or confirmed runtime vulnerabilities.
- Non-owner `/v1/*` access remains fail-closed, which is the current containment boundary. This triage batch did not alter authorization code or attempt to bypass that gate.
- Handoff remains with Agent 3/security for source review, targeted regression design, and any remediation. Do not close the concern based only on the existence of the global API gate; do not describe it as an exploitable runtime bug without a reproducible request/expected/actual record.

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

- #42: acceptance evidence documented; owner review and separate branch/merge decision remain outstanding; safety gate stays closed.
- #41: PR #40 remains open/unmerged and diverged; current-head CI was not independently verified in this batch; onboarding guide is absent from main.
- PR #757: theme selector integrated; no fresh manual UX walkthrough performed in this batch.
- PR #747: source-level privacy concern remains a security hand-off to Agent 3; no runtime exploit independently reproduced.
- PR #637: exact-head CI run #3135 passed on current HEAD `0f6049d16b9cdc2e83d859a9ce307d6fd96f2ec8`. Agent 8 reviewed the documentation-only diff and reported no additional code finding; automated Codex review remains unavailable due account usage limit.
- No new independently reproducible UX/runtime defect was established from issue metadata and documentation in this batch. PR #747's previously recorded source-level privacy observations remain unconfirmed at runtime and are explicitly handed to Agent 3.
