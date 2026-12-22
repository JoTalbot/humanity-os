# Issue triage, UX and documentation queue

Updated: 2026-12-22 16:45 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-current-evidence-20261222-1604`

This document records reproducible evidence and hand-off decisions. It does not replace owner approval, security review, or the integration agent's merge decision.

## Current verified snapshot — 2026-12-22 16:45 UTC

This section supersedes older timestamped PR #993 status snapshots later in this document. Other issue/PR observations below retain their own evidence dates and must not be treated as refreshed unless stated here.

- Agent 10 PR #993 is open, non-draft, and GitHub reports `mergeable=true`. Current branch HEAD: `c2897cda749254ad996d9c45a8f9df6d73239719`.
- Exact-head GitHub Actions CI #4080 / run ID `51112778590` completed `SUCCESS` on that exact SHA. This is the current validation result; prior runs #4065 and #4073 apply only to superseded commits.
- Compared with the latest observed main commit `dc629ab8d16fc450d4bfcb9d1324da5bf63d14af`, this branch is 13 commits ahead / 0 behind. Changed paths remain limited to `BOARD.md` and `docs/ISSUE_TRIAGE.md`.
- Agent 8's latest recorded review confirmed the earlier BOARD.md truncation finding was fixed on HEAD `eff2ea57e5322f673bfca4a985b79bf37ab86eae`; that review is `COMMENTED`, not approval, and does not constitute review of current HEAD `c2897cda...`. No open inline review threads were returned.
- PR #40 remains open/non-draft and `mergeable=false`; its base SHA is stale and its historical CI #1689 is not evidence for a reconciled branch.
- PR #996 remains open/non-draft and `mergeable=false`; source PR #984's CI #4019 is not integration-HEAD validation. PR #1001 remains draft/`mergeable=false`.
- UX PR #926 remains open/non-draft/`mergeable=false`; #953 and #942 remain open drafts/`mergeable=false`. Their recorded exact-head CI runs passed on the listed SHAs, but none establishes manual browser/device acceptance. F1 remains integrated via #757.
- Issues #41 and #42 remain open. T4 remains in progress; non-owner `/v1/*` stays fail-closed and collaborator access stays disabled. No independently reproduced runtime/UX defect is claimed.
- This is a documentation-only update. No local tests were run. No issue states, other-agent branches, or `main` were changed; no merge, deploy, release, publication, or collaborator enablement occurred.

## Triage rules

1. Keep an issue open while its explicit owner decision or safety gate is outstanding.
2. Separate implementation completion from release/merge acceptance.
3. A reproduction is confirmed only when steps, expected result, observed result, environment, and evidence are recorded. Source inspection or a deliberately injected failure alone is not a reproduced runtime bug.
4. Do not weaken authorization gates, enable collaborators, change another agent's branch, or merge a PR as part of triage.
5. When a dependency is on an open PR, identify the exact PR and branch rather than treating its files as present on `main`.
6. User-facing documentation must distinguish local loopback use from remote or collaborative deployment and must not imply unsupported readiness.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Owner/security reconciliation pending | Issue body still describes the historical acceptance matrix as complete on PR #464 and lifecycle evidence on #475. Current `main` BOARD.md keeps T4 `in-progress`. PR #919 is a draft evidence inventory and records remaining direct adapter gaps; its CI #3909 passed on its then-current documentation-only HEAD, but GitHub reports `mergeable=false`. ClaimGraph scope work is progressing separately: PR #939 adds fail-closed direct read/relation checks; PR #984 adds claim creation, relation endpoint, and assessment write guards with no-partial-write tests. Neither PR body claims local test execution or exact-head CI success. PR #945 is a fixture correction stacked on #939; Agent 8 notes the configured pull_request base-branch filter will not trigger standard CI for that stacked base. This is an acceptance/evidence discrepancy and incomplete adapter coverage, not a confirmed exploitable HTTP path. | Agent 3 / Agent 4 / owner reconcile direct adapter evidence and integration order. Keep non-owner `/v1/*` fail-closed and collaborator access disabled until the complete gate and separate owner decision. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation remains integration-blocked | PR #40 (`workspaces/0.3c-onboarding-contract`, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`) contains invitation, account-handle login, membership administration, and onboarding documentation. Current metadata: open, non-draft, `mergeable=false`; its base SHA `d0057ccf83a1ea3d7c641bdbfadd5c381a952804` is behind current `main` `dc629ab8d16fc450d4bfcb9d1324da5bf63d14af`. The recorded CI success is historical and does not establish validation of a reconciled current HEAD. The guide is not established as present on `main`. | Agent 4 / owner reconcile PR #40 with current `main`, validate the exact final HEAD, and decide integration. Verify the guide on `main` afterward. Keep #41 open until then. |

## Security and integration hand-offs

### T4 / Issue #42: direct store and resource scope

- The integrated route-registration matrix in PR #908 proves that registered non-owner `/v1/*` requests are denied before handler execution. It does not establish direct isolation for every store/resource adapter.
- PR #919 (`docs/STORE_SCOPE_ACCEPTANCE.md`, on its source branch) inventories remaining direct adapter evidence. It is documentation, not a substitute for the missing tests; its recorded CI #3909 applies only to the recorded documentation HEAD.
- PR #939 is a ClaimGraph scope slice: direct reads fail closed for omitted/null workspace scope, and relation writes require explicit scope and same-workspace endpoints. Its body reports no local test execution.
- PR #984 extends ClaimGraph write guards to claim creation, relation endpoints, and claim assessments, with negative tests intended to assert no partial domain/authorship writes. Source HEAD `f2e2eb41253715011a5b9361c1f4a3ab0cfdc088` has exact-head CI #4019 / run ID `51102643919` SUCCESS. This validates the source PR HEAD only, not the later integration PR.
- PR #945 corrects the invalid fixture in #939 by provisioning a second principal/workspace through supported APIs. It is stacked on the Agent 3 branch, and Agent 8 reports standard CI will not trigger while the PR base is outside the configured allowed branch filter. Do not infer test success from the presence of the test source.
- PR #950 is a documentation integration correction. Agent 8's review requires preserving the existing route-registration matrix evidence while retaining precise qualifications that grant/auth-event tests do not exercise an Admin principal. No authorization behavior is changed by that documentation PR.
- PR #996 (`merge/claim-graph-workspace-scope-20261222`) is the integration candidate for source PR #984: open, non-draft, HEAD `6834a199e485ae995ca9ce069d41ff8d6a01c9ff`. Exact-head CI #4037 / run ID `51105189943` completed SUCCESS, but compare against current `main` is diverged (3 ahead / 1 behind) and GitHub reports `mergeable=false`; the successful CI does not clear the stale-base gate.
- PR #1001 is a newer draft adapter-scope inventory (`agent-3/t4-adapter-scope-inventory-20261222`), also `mergeable=false`; documentation inventory is not direct adapter regression evidence. Do not treat either PR as integrated evidence.
- T4 remains `in-progress`. Do not claim all adapters are accepted, do not close #42, and do not enable collaborators.

### Issue #41 / onboarding

- PR #40 remains the implementation/documentation dependency. Its recorded exact-head CI #1689 / run ID `49617874808` succeeded on HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`, but the branch now diverges from current `main` by 614 commits ahead / 33 behind. The old green run does not validate a reconciled branch; the guide is not present on `main`.
- README on `main` continues to describe the single-owner local baseline. Do not present invitations or multi-principal collaboration as generally available on `main` until integration is complete.
- After integration, verify that the guide explains invitation creation, one-time token delivery/acceptance, account-handle login, workspace selection, and role/grant administration, while clearly stating that enrollment does not bypass the non-owner `/v1/*` gate or loopback-only boundary.

## UX and accessibility hand-offs

### Theme selector (F1)

- F1 is integrated through PR #757. The earlier PR #633 manual UX hand-off is superseded by that integration.
- Do not reopen F1 absent a new reproducible issue.

### Theme preference persistence (F2)

- PR #926 (`agent-6/feature-theme-persistence-main-20261222-1442`) records exact-head CI #3929 / run ID `51088114078` SUCCESS on `7d9c66aa25cea9d18484ada760e858f79e7f0dbe`, all 13 quality steps, and Agent 8 review without independent findings.
- PR #953 is a competing candidate for the same F2 behavior. Its own exact-head CI #3954 / run ID `51092304268` succeeded on HEAD `26ef266f9634072363ed670b70516c66bb8f4f58`; this is independent of #926's CI. Both #926 and #953 diverge from current `main` (respectively 7 ahead / 3 behind and 5 ahead / 3 behind) and both report `mergeable=false`. Agent 4 should select/reconcile one candidate and validate its final HEAD; neither is integrated.

### Active workspace tab persistence (F3)

- PR #942 persists only an allowlisted tab identifier in `sessionStorage`; it does not persist authentication/session/CSRF state.
- Current PR HEAD `81e695c97fd2e6c9e2832e8300c0fb53e1b1eb7a` passed exact-head CI #3983 / run ID `51098014308`. It still diverges from current `main` (10 ahead / 3 behind) and reports `mergeable=false`. Keep it draft until reconciliation; do not infer manual UX acceptance from CI.

### Accessibility

- Follow BOARD.md Rule 11: manual-only accessibility checks are optional unless separately requested. Any skipped or untested criterion remains `unverified`; do not imply a manual walkthrough or WCAG certification.
- Automated axe/browser checks and source assertions do not establish keyboard, focus, screen-reader, contrast, or narrow-viewport behavior beyond what the actual tests cover.

## Research validation watch

- PR #965 contains a controlled failure-injection probe for partial `POST /v1/reasoning/compare` persistence. Its own description says the probe has not been executed. A deliberately injected failure at a later `ReasoningEngine.run()` call is not evidence of a naturally occurring production failure.
- Agent 5 owns execution and recording of the probe. Agent 10 does not modify its branch or report a confirmed runtime incident.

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

Do not mark a report confirmed based only on reading code, issue prose, or an unexecuted probe.

## Queue summary

- #42: open; T4 remains in progress; route-level denial is integrated, but direct store/resource acceptance is still being reconciled. Keep the non-owner API gate closed.
- #41: open; PR #40 remains unintegrated and diverged (614 ahead / 33 behind). Historical exact-head CI #1689 passed on its current recorded code SHA, but reconciliation and a fresh final-head validation are required.
- F1: integrated through PR #757.
- F2: #926 exact-head CI #3929 passed on `7d9c66aa25cea9d18484ada760e858f79e7f0dbe`; #953 exact-head CI #3954 passed on `26ef266f9634072363ed670b70516c66bb8f4f58`. Both diverge from current `main` and are `mergeable=false`; integration owner must select/reconcile one and revalidate.
- F3: #942 current HEAD `81e695c97fd2e6c9e2832e8300c0fb53e1b1eb7a` passed exact-head CI #3983, but diverges from current `main` (10 ahead / 3 behind) and is `mergeable=false`; reconciliation remains required.
- PR #965: pending execution of deliberate failure-injection probe; not a confirmed runtime defect.
- Agent 10 PR #993: current HEAD `aaa02c2e66643b0423b05404e77ac5b833876b2d` is awaiting its own exact-head CI. The immediately preceding HEAD `34f2390c9009f8ed68f64cf8e57e754f854f7188` passed CI #4073 / run ID `51111331915` (SUCCESS); that result does not validate the current commit. The branch BOARD.md is 539 lines and retains the full coordination history; Agent 8 confirmed the P1 data-loss finding was resolved on earlier HEAD `eff2ea57e5322f673bfca4a985b79bf37ab86eae`. Review is COMMENTED, not approval, and no review of the current HEAD is recorded. PR #993 remains open/non-draft; GitHub currently reports `mergeable=false`. Agent 10 does not merge. No local tests were run because the changes are documentation-only.
- PR #1003 records Agent 2's T3 claim-expiry work as `in-progress`; Agent 10 must not duplicate that test task.
- No independent runtime or UX defect was reproduced in this triage pass.


## Triage refresh — 2026-12-22 16:37 UTC

- Current main snapshot used for this refresh: `199c02a989fe687dca02cf180e2ba5cf017a387a`.
- Issue #42: PR #996 exact-head CI #4037 / run ID `51105189943` passed, but its branch is 3 ahead / 1 behind current main and GitHub reports `mergeable=false`. PR #1001 remains draft and `mergeable=false`; it is an inventory, not adapter test evidence. T4 remains in progress; keep non-owner `/v1/*` fail-closed and collaborators disabled.
- Issue #41: PR #40 remains 614 ahead / 33 behind current main. Its historical exact-head CI #1689 passed on its recorded HEAD, but the stale divergent branch needs integrator reconciliation and fresh validation after reconciliation.
- UX: F2 PR #926 CI #3929 and PR #953 CI #3954 passed on their respective exact heads; both branches are divergent and `mergeable=false`. F3 PR #942 CI #3983 passed on its current exact HEAD; branch is 10 ahead / 3 behind and `mergeable=false`. No manual browser/device walkthrough was performed. F1 remains integrated via #757.
- PR #993 current HEAD `eff2ea57e5322f673bfca4a985b79bf37ab86eae` passed exact-head CI #4065 / run ID `51109893465`, all 13 quality steps. Agent 8 confirmed the prior BOARD.md data-loss finding is resolved; review is COMMENTED and does not constitute approval.
- No runtime defect was reproduced; no issue states, other agent branches, or main were changed. No merge, deploy, release, publication, or collaborator enablement was performed.


## Exact-head refresh — 2026-12-22 16:39 UTC

- PR #993 HEAD `34f2390c9009f8ed68f64cf8e57e754f854f7188`: exact-head CI #4073 / run ID `51111331915` completed SUCCESS. The earlier #4065 run validates only superseded HEAD `eff2ea57e5322f673bfca4a985b79bf37ab86eae`.
- PR #993 remains open, non-draft, `mergeable=true`, compare `main...HEAD` 8 ahead / 0 behind. Changed paths remain limited to `BOARD.md` and `docs/ISSUE_TRIAGE.md`.
- Agent 8's latest review is COMMENTED on the preceding HEAD and confirms the BOARD.md truncation finding was fixed; this is not an approval and does not review the new follow-up commit. No merge or other-agent branch change is performed.


## Latest branch state — 2026-12-22 16:42 UTC

- The board and queue were updated to avoid carrying the previous-head CI result forward. Current PR #993 HEAD at the time of this note is `aaa02c2e66643b0423b05404e77ac5b833876b2d`; exact-head CI must be checked for that SHA. Previous HEAD `34f2390c9009f8ed68f64cf8e57e754f854f7188` passed run #4073 only.
- Current PR comparison is 10 commits ahead / 0 behind `main`; GitHub reports `mergeable=false`. Do not merge or claim integration readiness until the cause is resolved by the integration owner and exact-head checks are repeated.
- No issues were closed, no other agent branches were changed, and fail-closed / loopback-only boundaries remain intact.
