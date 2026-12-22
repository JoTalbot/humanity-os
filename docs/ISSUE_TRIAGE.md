# Issue triage, UX and documentation queue

Updated: 2026-12-22 18:10 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-2026-12-22-1810`

This document records reproducible evidence and hand-off decisions. It does not replace owner approval, security review, or the integration agent's merge decision.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is "confirmed" only when the steps, expected result, observed result, environment, and evidence are recorded. A source-level observation alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.
7. Re-check the current PR head and its actual base before carrying forward earlier CI/review evidence. A successful run on a parent or previous SHA does not validate a newer head.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review / consolidation decision pending | Current issue body marks the documented resource/store/route, nested-resource, private-authorship, role/lifecycle, session, background-work, portability, and route-registry acceptance checklist complete on the referenced PR heads. The issue explicitly remains open for owner review and a separate branch-consolidation/merge decision. This is not proof that the entire stack is integrated into `main`; non-owner `/v1/*` remains fail-closed. No new issue comment after the 2026-12-19 owner update was returned in this review. | Owner reviews the recorded evidence and decides separately whether/how to consolidate the stack. Keep collaborator access disabled and the fail-closed gate closed until the authorized integration and acceptance decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation present on open PR; integration pending | PR #40 (`workspaces/0.3c-onboarding-contract`) contains invitation, multi-principal login, membership administration, route capability registry, tests, and onboarding implementation. Its latest issue body is dated 2026-12-15 and still says the PR is open/unmerged. `docs/WORKSPACE_ONBOARDING.md` is a PR-branch dependency, not confirmed present on `main`. Historical exact-head CI results remain evidence for the SHAs stated in PR #40, not for any later unverified head. | Agent 4 / owner decides integration of PR #40. After integration, verify the onboarding guide on `main` and check that it accurately preserves loopback-only and non-owner API restrictions. Do not close #41 before that check. |

## Active implementation / integration hand-offs

### Workspace-isolation follow-ups (Issue #42 / T4)

- PR #945 (`agent-3/claim-graph-fail-closed-scope-20261222` base; draft) is a test-fixture correction for the cross-workspace claim relation regression. Its description states that the original fixture mutated immutable workspace ownership and assumed a workspace existed; the correction provisions a second principal/workspace and creates records through supported APIs.
- Agent 8's review note on #945 says the standard CI workflow's `pull_request.branches` filter does not include its current stacked base branch. Therefore the standard workflow will not trigger while the PR targets that base. This is a workflow/base eligibility blocker, not a test failure and not evidence that the corrected fixture passes. Re-check after parent integration or an approved base change; do not modify Agent 3's branch.
- PR #1015 adds private-source claim-assessment scope protections and tests. Its current description reports a later write-path follow-up, but says no exact-head pull_request CI was found for the current head and independent review of the latest write-path changes is pending. An earlier review of an earlier head is not current-head approval.
- PR #1061 is explicitly stacked on #1015 and remains draft. Its description reports no exact-head CI for its current head and pending independent review of the auth-audit follow-up. Treat it as dependent on #1015 and Agent 4's integration coordination.
- These PR descriptions establish implementation activity and validation gaps, not a reproduced production exploit. The non-owner `/v1/*` denial remains an essential containment boundary.
- The integration agent's latest recorded audit also identifies PR #996 as diverged / non-mergeable at its last inspected snapshot. Re-check current refs before relying on that historical state; do not touch its branch.

### Enrollment documentation dependency

- PR #40 contains `docs/WORKSPACE_ONBOARDING.md`, but the guide is not confirmed on `main` while PR #40 remains open and unmerged.
- After integration, verify that a first-time local user can distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- The guide must clearly state that enrollment does not enable non-owner access to collaborative `/v1/*` data and that operation remains loopback-only.
- Do not imply public registration, remote hosting, federation, password recovery, MFA, or multi-user release readiness.

## UX / accessibility observations

### Theme selector

- The System / Light / Dark selector was integrated through PR #757 (source feature PR #727) according to the current coordination board. The older PR #633 hand-off is historical and is not an active acceptance item unless a new regression is reported.
- No new reproducible theme-selector defect was established in this batch.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA and distinguishes automated checks from conformance.
- Automated axe/browser success does not establish manual keyboard, screen-reader, focus, contrast, or reflow acceptance. Manual review was deferred by owner decision; do not label the product WCAG-certified or claim manual acceptance.
- Record any future finding with severity, exact route/state, reproducible steps, expected/actual behavior, owner, and fix reference.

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

- #42: acceptance checklist is documented as complete on referenced PR heads; owner review and safe consolidation decision remain pending. Non-owner `/v1/*` remains fail-closed.
- #41: implementation remains on open PR #40; integration and post-integration documentation verification remain pending.
- #945: corrected fixture awaits a CI-eligible base / parent integration; no pass is claimed.
- #1015: current-head CI and review of latest write-path follow-up are not confirmed.
- #1061: draft stacked follow-up; current-head CI and review are not confirmed; dependent on #1015.
- No independently reproducible runtime or UX defect was established from the reviewed issue and PR records in this batch.
