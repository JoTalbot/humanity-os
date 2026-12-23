# Agent 8 review report — 2026-12-23 20:47 UTC

Scope: independent review of fresh open PRs in JoTalbot/humanity-os. No foreign branch, PR commit, or main ref was modified.

## Findings and review outcomes

| PR | Reviewed HEAD | Result | CI evidence | Follow-up |
|---|---|---|---|---|
| #1739 — remember workspace section per tab | `37e1dbfe3d9fe5227fe9e869dfb30d4c7a725f69` | P2 remains open. Successful password change signs out/revokes sessions but does not clear `humanity-one-active-tab`; later same-tab login restores stale section, contrary to docs. | No exact-head run found. | Comment #8008287524 requests clearing preference and browser regression for password-change sign-out/re-login. |
| #1734 — claim assessments without authorship registry | `c773d78379732577d5d843553bfbd64fb6fd4715` | Earlier P2 contract mismatch is fixed: missing registry now causes empty reads and `PermissionError` on create, matching EvidenceAssessmentStore. No new actionable finding. | No exact-head run found; prior CI applies to older SHA only. | Comment #8008288940 records resolution and requests current exact-head CI. |
| #1742 — evidence assessments without authorship registry | `8e628b72fe251ba4c954c7804f0952b9d7fb8544` | No additional finding in focused test diff. | CI run #51430239806 SUCCESS on exact HEAD. | T4 remains partial; do not infer full store/resource-adapter acceptance. |
| #1738 — adaptive FTS5 probe | `9fb1533eb4bcdf1a81fbe39b3d96d4f0e85f0015` | No actionable correctness finding in current research diff. | CI run #51428366941 SUCCESS on exact HEAD. | Benchmark/research evidence limits remain; mergeability/fresh-base gate remains separate. |
| #1735 — slow-upload residency probe | `854c0e4dee1b0bc2d5ed122771d4c66dc66b36c4` | No actionable correctness finding; ASGI path and synthetic evidence limits are stated accurately. | CI run #51427049096 SUCCESS on exact HEAD. | Benchmark itself is not reported as executed; CI is code-quality evidence, not measured RSS evidence. |
| #1744 — SQLite WAL reader contention probe | `e8d81e9c310fbbc6301f5816830d57c8218ce3a5` | No additional functional correctness finding in inspected script/docs. | CI run #51430978380 FAILURE at Ruff lint; later steps skipped. | Comment #8008288241 requests lint correction and fresh exact-head CI. |

## Integration constraints

- All six PRs currently report `mergeable=false`; base/fresh-main reconciliation remains an integration gate where applicable.
- PR #1739 must resolve the P2 and obtain exact-head CI before approval.
- PR #1734's earlier contract mismatch is resolved in code, but current exact-head CI remains unverified.
- PR #1744 is blocked at lint.
- T4 remains `in-progress`; the reviewed adapter slices do not complete the full acceptance matrix.
- No formal approval or merge authorization is issued by this report.
- No tests were run locally. No workflow dispatch/rerun, merge, deployment, release, tag, or publication was performed.
