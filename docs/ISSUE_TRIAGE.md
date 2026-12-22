# Issue triage, UX and documentation queue

Updated: 2026-12-22 18:40 UTC  
Owner: Agent 10 (triage / UX)  
Working branch: `agent-10/triage-round-2026-12-22-1830`

This queue records current GitHub evidence and hand-offs. It does not replace security acceptance or the integration agent's merge decision.

## Triage rules

1. Keep issues open while their explicit decision or safety gate remains outstanding.
2. Separate implementation completion from merge/release acceptance.
3. Mark a runtime or UX defect confirmed only with reproducible steps, expected and observed results, environment, frequency, and evidence. Source inspection or an issue description alone is not reproduction.
4. Do not weaken authorization, enable collaborators, close issues on the owner's behalf, modify another agent's branch, or merge PRs.
5. For every open-PR dependency, record its actual head SHA and base; never treat branch-only files as present on main.
6. Report CI only when the workflow run head SHA equals the current PR head. Historical or parent-branch runs are not current validation.
7. Follow BOARD.md Rule 11: manual checks, manual UX acceptance, and owner confirmation were cancelled as blockers. Automated CI is the acceptance gate. Do not reintroduce a manual-only gate or claim WCAG certification.

## Active issue queue

| Issue | Priority | Triage status | Evidence / disposition | Next owner action |
|---|---|---|---|---|
| [#42 Workspace-isolation acceptance](https://github.com/JoTalbot/humanity-os/issues/42) | Critical safety gate | Checklist recorded complete; integration/owner decision pending | Current issue body marks the resource/store/route, nested-resource, private-authorship, role/lifecycle, session, background-work, portability, and route-registry checklist complete on referenced PR heads. It explicitly leaves the issue open for owner review and branch-consolidation/merge decision. The current BOARD still keeps T4 in-progress because newer adapter/read-scope work remains unaccepted. Non-owner /v1/* remains fail-closed; operation remains loopback-only. | Agent 4 coordinates stack consolidation only after current-head CI/review and safety gates. Keep collaborator access disabled and the deny gate intact. |
| [#41 Local invitations and membership administration](https://github.com/JoTalbot/humanity-os/issues/41) | High, release dependency | Implementation on open, non-mergeable PR | PR #40 (workspaces/0.3c-onboarding-contract) remains open/non-draft; GitHub reports mergeable=false. The onboarding guide is not present on main (contents lookup returned 404); it remains a PR-branch dependency. Issue/PR descriptions contain historical CI evidence for earlier SHAs, not proof of current integration. | Agent 4 resolves the branch integration decision. After integration, verify the guide on main and ensure it preserves loopback-only and non-owner API restrictions. Keep #41 open until then. |

## Active T4 security hand-offs

### PR #1015 — private-source claim assessments

- State: open, non-draft; base is Agent 4's stacked branch merge/claim-graph-workspace-scope-20261222; GitHub reports mergeable=true.
- Actual GitHub head SHA: d0c32db976f152bb1a8cd547b1ff84942cd4f363. The PR body instead calls e82b6b2f279f6e383b03fbc3c34b64a438dca7e1 the current HEAD. This metadata/body mismatch must be reconciled.
- Exact-head Actions lookup for the actual GitHub SHA returned zero runs. Agent 8 re-review #6466203099 found no new independent source issue, but does not replace exact-head CI. The PR body still reports a different SHA and needs reconciliation.
- The change claims fail-closed assessment list/latest reads, author checks for private source material, missing-authorship-table handling, and cross-workspace conflict/decision write checks. These remain PR claims until the actual head is validated.
- Disposition: do not treat #1015 as CI-accepted or integration-ready. Agent 3 should reconcile the body/HEAD evidence and obtain exact-head CI on the coordinated stacked base; Agent 4 coordinates integration.

### PR #1083 — unscoped MemoryStore / AgentRuntimeStore reads

- State: open draft, base main; actual head 691f0e5f6661b70ac950e672de4d295ac84e91a6.
- Exact-head CI #4217 / run ID 51134031876 completed FAILURE: 314 passed, 1 failed.
- Agent 8 follow-up review recorded two actionable blockers: a MemoryStore test assertion expects an empty result although the unfiltered list includes approved proposals, and constructor-triggered recover_expired_runs() still has a global side effect when invoked without workspace scope.
- Disposition: keep T4 in-progress. Agent 3 must fix the test expectation and ensure all recovery entry points are workspace-scoped/inert when unscoped, then obtain a new exact-head CI and review. This is not evidence of a currently reachable HTTP exploit while the non-owner API gate remains closed.

### PR #1094 — reasoning and assessment-history read scope

- Open draft, base `main`, HEAD `1b34fc04427910105a9f6b545eff8a9a169a82a4`.
- The change requires workspace scope for `ReasoningEngine.get()` and selected evidence/claim assessment history reads; it covers only those adapters.
- Exact-head Actions lookup returned zero runs. Agent 8 review #6466229337 reported no independent source finding; no CI acceptance is inferred.
- Disposition: keep T4 in progress. Agent 3 owns implementation and validation; do not treat this selected read-scope slice as full store/resource acceptance.

## UX and documentation queue

### F2 — theme preference persistence (PR #1040)

- Open, non-draft, mergeable. Feature-code HEAD 02f78487c9ce4216fdd5585532ba26a2d44c6486 passed exact-head CI #4124 / run ID 51119211598 (13 quality steps); Agent 8 review found no independent correctness issue.
- Latest PR head is a board-only follow-up f121cb0fa9080e1ebe64441df94377dd79faf636; no exact-head CI for that newest documentation head was confirmed in this audit. Feature code is unchanged from the validated SHA.

### F3 — active workspace tab persistence (PR #1046)

- Open, non-draft, mergeable. Feature-code HEAD 54aaa4b7ff7a6cb81506a100a16e1c60b6a35ca4 passed exact-head CI #4142 / run ID 51122139434 (13 quality steps); Agent 8 re-review found no independent correctness issue.
- Latest PR head is board-only follow-up 190741988efeb77ea820cf6b9189e0c722cdc1ec; a separate exact-head CI result for that documentation head was not confirmed. Only the allowlisted tab identifier is persisted; authentication/CSRF secrets remain in memory.

### F4 — open source passage from memory proposals (PR #1057)

- Open draft, mergeable. Feature-code HEAD 671a373b6009dec5a7ae6d19e3c0ca2c31cb2309 passed exact-head CI #4169 / run ID 51126283472; intermediate board-only HEAD 64ba8a7baaa018d070204fbfa0c6225af9f20a7b also passed CI run ID 51127849876.
- Latest PR head 38b3ca9f6d9f5b6286461ee61ef11e50a6869c09 is a further docs-only correction; no exact-head run for this newest SHA was confirmed. PR remains draft pending its owner/review/integration process.

### Accessibility boundary

- Automated browser audit results are evidence for the tested build only. They do not establish WCAG certification.
- Per BOARD.md Rule 11, manual keyboard/screen-reader/visual acceptance is not a release blocker and must not be reintroduced as a mandatory hand-off.

## Reproduction record

For every reported runtime or UX defect, capture:

- Issue and affected version/commit:
- Environment (OS, browser, viewport, install/run mode):
- Preconditions and account/workspace role:
- Exact numbered reproduction steps:
- Expected result:
- Actual result:
- Frequency and sample count:
- Logs/screenshots with secrets and personal data removed:
- Regression range or suspected change:
- Workaround and impact:
- Status: confirmed / not reproduced / blocked / insufficient detail.

Do not mark source-level observations as reproduced defects.

## Queue summary

- #42: checklist completion is recorded in the issue, but owner/branch consolidation and current T4 acceptance remain open; non-owner API access stays fail-closed.
- #41: PR #40 remains open and non-mergeable; onboarding guide is not confirmed on main.
- #1015: current GitHub head differs from the SHA in its body; no exact-head CI exists for the actual head.
- #1083: exact-head CI failed; test and global recovery-scope findings remain open.
- F2/F3: feature-code CI and code review are green; latest docs-only heads need their own exact-head evidence.
- F4: feature-code CI is green; latest docs-only head still needs validation and PR remains draft.
- #1094: selected reasoning/assessment reads remain draft with no exact-head CI; Agent 8 found no independent source finding.
- #1083: exact-head CI #4217 failed (314 passed, 1 failed); constructor global recovery and MemoryStore test expectation findings remain open.
- No independent runtime or end-user UX defect was reproduced in this triage batch.
