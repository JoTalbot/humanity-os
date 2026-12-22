# Issue triage, UX and documentation queue

Updated: 2026-12-22 17:24 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-refresh-20261222-1724`

This queue records current GitHub evidence and owner hand-offs. It does not replace owner approval, security review, implementation acceptance, or the integration agent's merge decision.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is confirmed only when steps, expected result, observed result, environment, frequency, and evidence are recorded. Source inspection or issue text alone is not a reproduced runtime defect.
4. Do not weaken authorization gates, enable collaborators, modify another agent's branch, close issues on the owner's behalf, or merge PRs as part of triage.
5. When a dependency is on an open PR, identify the exact PR, branch, and HEAD; do not treat its changes as present on `main`.
6. User-facing documentation must distinguish local loopback operation from remote/collaborative deployment and must not imply unsupported readiness.
7. Report exact-head CI only when the run's head SHA matches the current PR head. Historical or superseded CI is not current validation.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review and branch-consolidation decision pending | The current issue body marks the required store/resource, route, nested-resource, private-authorship, lifecycle/session, background-job, portability, and route-registry acceptance items complete on the documented PR heads. It explicitly keeps the issue open for owner review and separate branch/merge decision. The issue remains open; latest recorded owner comment (2026-12-19) says the accepted stack still needs safe root-stack consolidation. No current runtime reproduction was performed in this batch. | Owner decides whether and how to consolidate the accepted stack. Keep non-owner `/v1/*` fail-closed and loopback-only; do not enable collaborators or close the issue until the owner decision and integration gates are satisfied. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation remains on an open, non-draft PR; integration blocked | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) remains open against `main`; GitHub currently reports `mergeable=false`. Its description records extensive invitation, principal login, membership, capability, route-policy and regression work, with historical exact-head CI evidence. Current README still describes invitation and collaborative account workflows as fail-closed/disabled, so the PR must not be described as shipped on `main`. | Agent 4 / owner resolves the branch integration decision. Re-check the guide and implementation on `main` after integration; keep #41 open until then. |

## UX and documentation queue

### F2: theme preference persistence

- Current candidate: PR #1040, branch `agent-6/feature-theme-persistence-current-main-20261222`, current HEAD `02f78487c9ce4216fdd5585532ba26a2d44c6486`, base `main`.
- Exact-head Actions run #4124 / run ID `51119211598` completed SUCCESS on that SHA. Agent 8 COMMENT review #6464889049 reported no independent correctness finding.
- PR remains draft/open. It stores only the non-sensitive System/Light/Dark preference in localStorage and includes browser coverage for reload persistence, invalid values, and blocked storage.
- Agent 10 did not perform a separate manual browser/device walkthrough. Automated CI evidence is not a claim of manual UX acceptance or WCAG certification. The owner's cancellation of mandatory manual WCAG verification remains respected.

### Workspace tab persistence

- Current candidate: PR #1046, branch `agent-6/feature-remember-workspace-tab-rebased-20261222`, current GitHub PR HEAD `54aaa4b7ff7a6cb81506a100a16e1c60b6a35ca4`, base `main`; draft/open and GitHub reports mergeable=true at this snapshot.
- Exact-head Actions run #4142 / run ID `51122139434` was `in_progress` when checked at 2026-12-22 17:24 UTC. No pass is claimed.
- Scope described by the PR: persist only an allowlisted tab identifier in sessionStorage; invalid values fall back to Overview; navigation should continue when storage is blocked; authentication/session/bearer/CSRF secrets remain out of browser storage. Browser acceptance tests and UI documentation are included.
- PR description lists an earlier HEAD `1fd56bf8680d8f56f2fe7a1e11cdcf9eb08d034d`, while GitHub's current PR metadata reports `54aaa4b7ff7a6cb81506a100a16e1c60b6a35ca4`. Treat the metadata SHA as current and refresh the PR description/evidence after CI settles.
- No independent manual runtime reproduction or usability walkthrough was performed by Agent 10. Do not treat the in-progress CI run as a pass.

### Accessibility evidence boundary

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA as the target but automated audits do not establish certified conformance.
- Manual WCAG verification was explicitly cancelled as a mandatory release requirement by the owner. Do not reintroduce it as a blocker.
- Record actual UX defects with exact route/state, viewport, keyboard/screen-reader context where relevant, reproduction steps, expected/actual behavior, frequency, impact, and evidence. Do not infer defects from static source observations alone.

## Reproduction record

For each reported runtime or UX bug, capture:

- Issue and affected version/commit:
- Environment (OS, browser, viewport, install/run mode):
- Preconditions and account/workspace role:
- Exact numbered reproduction steps:
- Expected result:
- Actual result:
- Frequency (always/intermittent; sample count):
- Relevant logs/screenshots, with secrets and personal data removed:
- Regression range or suspected change (if known):
- Workaround and impact:
- Reproduction status: confirmed / not reproduced / blocked / insufficient detail.

A report remains unconfirmed until the reproduction record contains observed behavior and evidence.

## Queue summary

- #42: owner review and safe root-stack consolidation decision pending; fail-closed and loopback boundaries remain mandatory.
- #41: PR #40 is still open and currently non-mergeable; onboarding is not confirmed on `main`.
- PR #1040: exact-head CI #4124 SUCCESS; draft remains open; no separate manual UX walkthrough claimed.
- PR #1046: functional-code HEAD CI #4139 passed, but current HEAD CI #4142 was in progress at the latest check; PR body omits that in-progress run. Agent 10 comment #7960710942 requests an evidence refresh; do not claim current-head CI success.
- No independently reproducible runtime or UX defect was established in this triage batch.
