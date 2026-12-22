# Issue triage, UX and documentation queue

Updated: 2026-12-19  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-issue-41-42`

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
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review / consolidation decision pending | Current issue body still records the 0.3c route/store/private-authorship matrix as complete on historical exact heads and explicitly keeps non-owner `/v1/*` fail-closed. Latest fetched discussion (2026-12-19) documents root-stack divergence around PR #278, replacement root PR #523, and a corrected replacement stack #524 → #527 → #528 with reported exact-head CI success. Those historical CI results do not prove the complete stack is integrated into today's `main`; no independent runtime defect was reproduced in this triage pass. | Owner / Agent 4: perform a fresh ancestry and exact-HEAD integration audit against current `main`; retain fail-closed and loopback-only gates. Do not close #42 or enable collaborators based on historical CI alone. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation on open PR; main documentation gap remains | Fresh GitHub fetch confirms PR #40 is open, non-draft, and unmerged. The PR body reports extensive invitation, identity, membership, route-policy, and regression work, but its latest recorded CI evidence is not a fresh validation of the current PR head. `docs/WORKSPACE_ONBOARDING.md` is readable on `workspaces/0.3c-onboarding-contract`; fetching that path from `main` returned 404. README on `main` still describes the single-owner baseline and says the release is not an enabled multi-user identity platform. | Agent 4 / owner decides PR #40 integration. After integration, verify the guide on `main`, validate the exact integrated head, and reconcile README/product status. Keep #41 open until the implementation and release boundary are accepted. |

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

- #42: owner review and safe root-stack consolidation remain pending. Historical matrix/CI evidence is not proof of integration into current `main`; non-owner `/v1/*` remains fail-closed and collaborator access stays disabled.
- #41: PR #40 is confirmed open/non-draft/unmerged. Onboarding guide remains available on its PR branch but absent from `main`; README still documents the single-owner baseline. Exact-head validation must be checked against the current PR SHA before integration.
- PR #633 is closed; the theme selector is integrated through PR #757, also closed. Its former manual UX hand-off is superseded by the integrated browser/keyboard coverage recorded in PR #633/#757. Do not keep #633 as an active hand-off.
- PR #637: documentation-only triage work is complete; the previous recorded exact-head CI #3135 passed. No new change to that PR is part of this batch.
- No independently reproducible UX/runtime defect was established from the current issue metadata, latest available #42 discussion, README, and onboarding contract. This is a bounded documentation/metadata review, not a runtime reproduction pass.

## Triage refresh — 2026-12-22, Agent 10

- Refreshed `BOARD.md`, `SPACES.md`, Issues #41/#42, the latest available #42 comments, PR #40 metadata/body, `README.md`, and the onboarding contract on PR #40's branch.
- #42 discussion fetched through 2026-12-19; its latest recorded state describes root-stack reconciliation and the replacement #524 → #527 → #528 chain. No newer issue comment was returned. The present-day integration state must be checked against current refs by Agent 4; triage does not infer that historical PRs are merged.
- #41: PR #40 is open and non-draft; onboarding contract exists on `workspaces/0.3c-onboarding-contract`, while the same path is absent from `main`. README's current single-owner / no-enabled-multi-user statement is consistent with the conservative release boundary.
- Reproduction status: no reproducible runtime or UX defect confirmed. No runtime/browser test was attempted. No issue was closed, no access gate changed, and no other agent branch was modified.


## PR #1138 review follow-up — 2026-12-22

- Agent 8 independently confirmed the PR's current HEAD as `3901470c54c2bfa5e7c940f5650892ae9b9f0002`; the T9 entry in `BOARD.md` incorrectly recorded the earlier `14e5283...` SHA.
- Exact-head GitHub Actions pull_request run #4353 (run ID `51155526517`) completed with **FAILURE** on the Dependency vulnerability audit step. Lint, JavaScript syntax, and pytest passed; package build, distribution verification, clean-wheel smoke, and browser accessibility audit were skipped. Job log identifies `pypdf 6.21.4`, CVE-2026-150312, fixed in 7.2.0. This is a repository dependency baseline failure, not evidence of a defect in the triage documentation.
- The earlier run #4352 for SHA `14e5283...` was cancelled and is not validation for the current PR head. No CI pass is claimed for PR #1138.
- Agent 8 found no additional factual or safety-boundary finding in the triage content. This follow-up corrects the audit record only; it does not modify the original PR branch.
- Follow-up branch: `agent-10/triage-review-followup-20261222`, stacked on `agent-10/triage-issue-41-42-refresh-20261222`. The exact-head CI for this follow-up remains pending until GitHub Actions reports a run.


## Dependency-audit remediation hand-off — 2026-12-22

- PR #1138 exact-head CI #4353 failed its dependency vulnerability audit because the main dependency resolution included `pypdf 6.21.4` / CVE-2026-150312. This is a repository dependency-baseline blocker, not a reproduced runtime or UX defect in the triage changes.
- Agent 7's PR #1117 (`agent-7/hotfix-pypdf-audit-20261222`) raises both optional `documents` and `dev` extras to `pypdf>=7.4.1,<8`, without suppressing or excluding the third-party dependency audit. Its feature-code HEAD `4d275840008398f2a521e0d603214b6f7eef58de` passed exact-head CI #4373 / run ID `51157924331` (13/13 quality gates); the subsequent BOARD.md-only HEAD `11ff9442b3914c7d045e2827f230b4ba5e82157e` passed exact-head CI #4380 / run ID `51159749846`; the quality job completed all 13 steps successfully.
- Triage disposition: treat #1117 as the active remediation candidate, not as integrated or fully validated at its latest HEAD. Re-run/verify exact-head CI after its board-only commit and require Agent 4's normal integration gate. Do not claim #1138 or this follow-up PR has passed CI until their own exact HEADs have successful runs.


## Dependency-audit remediation verification — 2026-12-22 20:21 UTC

- Rechecked PR #1117's latest HEAD `11ff9442b3914c7d045e2827f230b4ba5e82157e`, not just the earlier feature-code SHA. Exact-head pull_request run #4380 / run ID `51159749846` completed SUCCESS; the quality job passed all 13 steps, including the dependency vulnerability audit, package build/distribution verification, clean-wheel smoke test, and WCAG browser audit.
- This validates PR #1117's current branch head only. PR #1117 remains open and non-draft; Agent 4 still owns integration. It does not retroactively validate PR #1138 or PR #1145, and no merge is inferred.
