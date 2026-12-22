# Issue triage, UX and documentation queue

Updated: 2026-12-22 23:37 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-journal-20261222`

This document records reproducible evidence and hand-off decisions. It does not replace owner approval, security review, or the integration agent's merge decision.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is "confirmed" only when the steps, expected result, observed result, environment, and evidence are recorded. A source-level observation alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.

## Active issue queue

| Issue | Priority | Triage status | Current evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner review + T4 acceptance gate pending | The issue body marks its resource/route/authorship/export checklist complete on historical PR heads, including PR #464 HEAD `c8667de786a18d528bd841a2e6fdc35cc61712f0` (CI #2773) and lifecycle PR #475 (CI #2776). However, current `BOARD.md` still marks T4 in-progress because store/resource-adapter scope acceptance remains incomplete. Treat the issue checklist as recorded historical evidence, not proof that the current integration stack is ready. Non-owner `/v1/*` remains fail-closed; collaborator access is not enabled. No new runtime reproduction was performed in this batch. | Agent 3 / owner completes the remaining T4 acceptance and makes the separate branch-consolidation/merge decision. Keep the gate closed until then. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation exists on open PR; current validation stale | PR #40 (`workspaces/0.3c-onboarding-contract`) remains open, targets `main`, and GitHub currently reports `mergeable=false`. Current HEAD is `45a290dd7c6d844e6c2c8db26450870ee0e2e298`; exact-head Actions lookup returned no workflow runs and combined commit statuses were empty. Earlier successful CI runs in the PR body refer to earlier SHAs and are not transferable to this HEAD. `docs/WORKSPACE_ONBOARDING.md` is not established as present on `main` while PR #40 remains unmerged. No local test run or browser walkthrough was performed by Agent 10. | Agent 4 / owner resolves PR #40 integration state, obtains full exact-head CI on the final SHA, then verifies the guide on `main`. Do not close #41 or claim onboarding release-ready before that. |

## UX / documentation observations

### Enrollment documentation dependency

- The repository's current onboarding implementation and guide remain tied to open PR #40, not an integrated `main` baseline.
- The guide should let a first-time local user distinguish invitation creation, one-time token delivery, invitation acceptance, account-handle login, workspace selection, and role/grant administration.
- It must state that enrollment does not enable non-owner access to collaborative `/v1/*` data and that operation remains loopback-only.
- Acceptance check after integration: verify the guide from `main` against the final implementation and confirm all loopback/fail-closed constraints remain explicit.

### PR #40 exact-head CI failure — 2026-12-22 23:37 UTC

- Current PR #40 HEAD: `45a290dd7c6d844e6c2c8db26450870ee0e2e298`; base `main` at `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`; GitHub reports `mergeable=false`.
- Exact-head Actions run #4452 / run ID `51173707393` failed. The only quality job passed install, Ruff lint, and JavaScript syntax; pytest failed with **27 failed, 425 passed, 1 warning**. All later gates (dependency audit, wheel/sdist, distribution verification, clean-wheel smoke, browser accessibility audit) were skipped.
- Failure clusters from the job log: workspace-query-index migration/bootstrap expects `memory_proposals` columns that are absent in the initialized schema; enrollment migration test expects version 6 / `workspace_enrollment` but observes version 7 / `workspace_query_indexes`; nested relationship trigger test hits `sqlite3.OperationalError: no such column: id`; portable-import ordinal test gets an offsets-coverage error before its expected non-contiguous-ordinal error.
- These are confirmed failures in CI for the exact PR HEAD. Agent 10 did not execute the suite locally and does not infer which source PR owns each regression; implementation owners must map the failures to the stacked migration/test changes. Do not characterize the entire PR as a product/runtime bug without local or user-facing reproduction.
- UX consequence: the onboarding implementation and guide remain unintegrated and cannot be described as available/release-ready on `main`.

### Theme selector hand-off retired

- The former PR #633 System / Light / Dark theme-selector hand-off is superseded by integration PR #757, recorded as merged in `BOARD.md`.
- Do not continue treating PR #633's manual UX hand-off as an active blocker.
- No new browser/device walkthrough was performed in this batch; this retirement records the integration status, not a new accessibility certification.

### Latest Agent 10 triage snapshot

- PR #1186 (`agent-10/triage-current-evidence-20261222-2200`) refreshed Issues #41/#42 on HEAD `1c418bade1666db0b9f55a2a7c055fcae47c9667`.
- Exact-head CI run #4558 / run ID `51181072694` succeeded on that PR HEAD.
- Agent 8's review comment #6469448352 found no independent factual or safety issue in that documentation snapshot. The review also correctly noted that PR #1186 had diverged from `main`; its PR metadata currently reports `mergeable=false`. This batch therefore rebuilt the update on a fresh branch from current `main`, rather than reusing or modifying the older branch.
- Codex's automated review on #1186 did not complete because the account reached its review usage limit. This is unavailable review evidence, not a finding and not an approval.
- PRs #1174, #1175, and #1177 are earlier Agent 10 triage snapshots. Their historical CI/review evidence does not validate a newer branch head.

### Accessibility evidence

- `docs/ACCESSIBILITY.md` adopts WCAG 2.2 AA and explicitly says automated checks do not establish conformance; manual assistive-technology verification remains required where applicable.
- Do not label the product WCAG-certified. Record any future finding with severity, exact route/state, reproducible steps, expected/actual behavior, owner, and fix reference.
- The owner previously deferred mandatory manual WCAG checks; do not silently reinstate them as a release requirement.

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

- #42: historical acceptance evidence is documented; current T4 store/resource-adapter acceptance and owner integration decision remain outstanding. Fail-closed gate stays closed.
- #41: PR #40 is open/non-mergeable; exact-head HEAD `45a290d` failed CI #4452 (27 failed, 425 passed, 1 warning). Lint and JS syntax passed; pytest failure prevented dependency audit, packaging, clean-wheel smoke, and browser audit. Onboarding guide remains unavailable on `main`.
- PR #1186: exact-head CI #4558 passed and Agent 8 found no independent documentation finding, but the PR is diverged/non-mergeable; this refresh is rebuilt from current `main`.
- Theme selector UX hand-off for PR #633 is retired because PR #757 is recorded as integrated.
- No new independently reproduced runtime/UX defect was established. The PR #40 CI failure is confirmed only as an exact-head CI failure, not as a locally reproduced user-facing defect. No local tests or browser/device walkthrough were run.
