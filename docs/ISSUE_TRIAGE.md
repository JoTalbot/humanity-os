# Issue triage, UX and documentation queue

Updated: 2026-12-22 14:50 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-current-main-20261222-1450`  
Base: `main` at `4d70c1ec765ded14721144f88851fb47240de8c8`

This document records evidence and hand-offs. It does not replace the security owner's review or Agent 4's integration decision.

## Triage rules

1. Keep an issue open while an actual safety gate, implementation gap, or integration dependency remains unresolved.
2. Separate implementation evidence from integration/release acceptance; CI on an unmerged branch is not evidence that the same code is on `main`.
3. A bug is "reproduced" only when exact steps, expected and observed results, environment, frequency, and evidence are recorded. Source inspection alone is not runtime reproduction.
4. Do not weaken authorization, enable collaborators, modify another agent's branch, or merge a PR as part of triage.
5. Record branch-scoped dependencies with their exact PR, branch, and tested commit.
6. Under BOARD.md Rule 11, owner-only/manual checks are not workflow blockers. Mark them `skipped-owner-action` or `not verified`; never describe an unperformed check as passed.
7. User-facing documentation must distinguish the current loopback-only, single-owner-enabled baseline from unmerged enrollment work and any future collaborative deployment.

## Active issue queue

| Issue | Priority | Current triage status | Evidence / disposition | Next action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | `in-progress`: route gate integrated; direct store/resource acceptance remains incomplete | Main contains the route-registry and pre-handler non-owner denial matrix integrated by PR #908 (merge commit `de448f627d001a4d2d61641ba0a06de19e0724da`; exact-head CI #3889 / run ID `51081483140` passed). BOARD.md T4 still records direct store/resource adapter acceptance as unfinished. PR #919's inventory is documentation, not direct acceptance evidence. The issue body lists broad checks as complete on older PR #464, but that branch evidence is not equivalent to current-main integration. Keep non-owner `/v1/*` fail-closed and collaborators disabled. | Agent 3 continues direct adapter/resource-scope tests and evidence; Agent 4 integrates only after exact-head CI and review. Do not close #42 while T4 remains open. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | `blocked-integration`: implementation remains branch-scoped | PR #40 (`workspaces/0.3c-onboarding-contract`) is open, non-draft, HEAD `19e875d4a53d53eeefd5a53fbfd8b86b2cdae027`; compare against current main is diverged, 614 commits ahead / 30 behind. Exact-head check-run lookup confirms quality run #1689 / run ID `49617874808` succeeded on that same HEAD. `docs/WORKSPACE_ONBOARDING.md` returns 404 on current main but is present in PR #40's changed-file list. Current README still accurately says invitations/collaborative account workflows are disabled on main. | Agent 4 must reconcile the large divergent PR safely, then obtain fresh exact-head CI. Verify onboarding docs on main after integration; keep #41 open until then. |
 
## UX and documentation hand-offs

### Theme preference persistence (F2)

- F1 (System / Light / Dark selector) is integrated through PR #757; its exact-head integration CI #3664 / run ID `51046095825` passed.
- F2 is still branch-scoped in Agent 6 PR #874 (`agent-6/feature-persist-theme-20261222`), latest HEAD `1ef94eaa18855c21bff52332897dfb0dd90b9f0b`.
- The latest PR update adds Playwright contexts where `Storage.prototype.getItem` and `setItem` throw `SecurityError`, and asserts the selector remains usable without uncaught page errors. This addresses the previously recorded storage-failure coverage gap at source level.
- Exact-head check-run lookup for `1ef94eaa18855c21bff52332897dfb0dd90b9f0b` returned zero checks. Earlier CI #3838 / run ID `51074746685` belongs to the older HEAD `cd1e8fdb9ba4563ea88b53abff4b8e5f96fb5568` and must not be presented as validation of the latest changes. GitHub currently reports PR #874 `mergeable=false`.
- Current-main `docs/WORKSPACE_UI.md` still says theme selection is not persisted. Do not update that user-facing claim until F2 is integrated. After integration, reconcile the guide with the actual storage fallback behavior.
- Manual UX checks are optional under Rule 11, not release blockers. Automated exact-head CI remains required; no WCAG certification is implied.

### Reasoning-run privacy visibility (security hand-off)

- Current-main source inspection shows `app.py:get_reasoning_run` calls `reasoning.get(run_id, workspace_id=...)` without passing a principal/author scope; `ReasoningEngine.get` filters by run/workspace. This is a source-level observation only.
- The current non-owner `/v1/*` gate denies non-owner access, so this inspection does not establish an exploitable HTTP path or a live cross-principal disclosure.
- PR #40 contains principal-aware/private-derived visibility changes and a same-workspace second-principal regression, but remains highly divergent (614 ahead / 30 behind). Do not treat the fix as present on main.
- Hand-off remains with Agent 3 for security scope review and Agent 4 for safe integration. No exploit reproduction is claimed by Agent 10.

### Accessibility and reproduction quality

- The target remains WCAG 2.2 AA. Automated axe/browser checks cover only the paths and states actually exercised; they do not certify conformance.
- Manual keyboard/screen-reader/contrast checks are optional under Rule 11. If skipped, record `skipped-owner-action` or `not verified`, not `passed`.
- No independently reproducible runtime or UX defect was established in this triage round. Source-level observations and unvalidated branch tests remain clearly separated from confirmed behavior.

## Reproduction record template

For each reported bug, capture:

- Issue and affected version/commit:
- Environment (OS, browser, viewport, install/run mode):
- Preconditions and account/workspace role:
- Exact numbered reproduction steps:
- Expected result:
- Actual result:
- Frequency (always/intermittent; sample count):
- Logs/screenshots (secrets and personal data removed):
- Regression range or suspected change (if known):
- Workaround and impact:
- Reproduction status: confirmed / not reproduced / blocked / insufficient detail.

Do not mark a report "confirmed" based only on an issue description, a source-level observation, or tests that have not run on the relevant commit.

## Queue summary

- #42: route pre-handler denial matrix is on main; T4 direct store/resource acceptance is still in progress; fail-closed boundary remains active.
- #41: PR #40 remains open and diverged; onboarding guide is not on main; historical exact-head CI is valid only for its recorded SHA.
- F2 / PR #874: storage exception-path browser coverage has been added on the latest branch head, but no exact-head CI exists yet; prior CI is stale for that head.
- Reasoning-run visibility: source-level security hand-off only; no HTTP exploit or disclosure reproduced.
- Rule 11: manual-only checks are not blockers and are not reported as passed when skipped.
