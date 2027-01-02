# T4 security evidence: current-main checkpoint

Snapshot date: 2026-12-29 23:57 UTC  
Observed `main` HEAD: `55cc8186891d3ace5f499b4fcf6b03d2b5c49687`  
Exact-SHA push CI: run `52638318367`, conclusion `success`.

This checkpoint records evidence boundaries. A green repository workflow is not blanket security acceptance, and a test added for one operation does not prove every route or store is safe.

## Changes integrated since the previous security snapshot

The previous checkpoint in `docs/FAIL_CLOSED_SECURITY.md` was anchored to `daab0976dfe2537abd121734cfb51c5f7387b31e`.

- **Memory event-read integrity (PR #3152):** event reads now validate the resource-authorship migration history and registry before querying. Duplicate migration versions are rejected alongside malformed or missing marker history. Evidence is limited to this MemoryStore event-read integrity boundary.
- **Existing-session authorization (PR #3160):** regressions cover denial after membership revocation or principal suspension for an already-issued session, plus selected owner-read/write and stale-role downgrade cases. This is not exhaustive route-by-role or tenant-isolation coverage.
- **Workflow trigger allowlists (PR #3151):** tests pin selected CI, release, and branch-audit event and branch-filter boundaries. They do not replace review of repository settings, branch protection, secrets, or GitHub organization policy.
- **Client-side agent-run JSON export (PR #3153):** export is a projection of already-loaded metadata onto six explicit fields. It does not add server-side authorization, tenant isolation, or a new T4 acceptance.
- **Security evidence documentation (PR #3167):** records the above bounded evidence and preserves the existing fail-closed release posture.

## Release and deployment posture

Issue [#3096](https://github.com/JoTalbot/humanity-os/issues/3096) remains OPEN / P1. The complete role-by-route and resource/operation matrix remains incomplete, including:

- owner, admin, editor, reviewer, viewer, non-member, suspended, and revoked behavior across every `/v1/*` route;
- next-request revocation and suspension across all relevant read and write paths;
- cross-tenant non-observability for direct IDs, search, cursors, exports, source URLs, citation IDs, and history;
- last-active-owner protection across all lifecycle operations;
- agent authority boundaries and human attribution;
- fresh, populated, interrupted, and retried migration preservation;
- independent review and integration of PR #40; and
- validation on the exact final release candidate.

Until those gates are complete, non-owner `/v1/*` access remains denied, collaborator access remains disabled, and the service remains loopback-only. Do not infer remote-deployment readiness or release enablement.

## Accessibility and evidence limits

WCAG 2.2 AA remains the design target. Manual WCAG verification was explicitly deferred by the owner; this checkpoint does not claim manual conformance or certification.

The exact-main CI success above validates only the recorded SHA. It does not validate this branch's eventual HEAD, and no CI result transfers across commits. This documentation checkpoint performs no runtime probe, penetration test, manual accessibility check, or independent security audit.

## Acceptance rule

Keep T4 **in progress** until every resource/operation family has current-main implementation evidence, focused positive and negative regressions, denied-mutation state-preservation checks, exact-final-HEAD CI, and independent review. Keep the non-owner API gate, loopback-only boundary, and disabled collaborator access unchanged until the owner-approved release conditions are met.


## Post-merge current-main refresh — 2026-12-30 00:10 UTC

The previous checkpoint was integrated by PR #3168. The live `main` ref now
points to `33799ae1bd478d4bf113976d727fb9579063803e`; the preceding checkpoint
was anchored to `55cc8186891d3ace5f499b4fcf6b03d2b5c49687`. The exact-SHA
push workflow run `52643010994` for `33799ae1bd478d4bf113976d727fb9579063803e`
was **IN_PROGRESS** at inspection time. Do not mark this main revision green
until that exact run completes successfully. The predecessor's successful
run `52638318367` does not transfer to the newer SHA.

PR #3168 adds this focused evidence checkpoint only. Its merge and the
documentation-only changes do not add a new security control or close any
T4 resource/operation gap. The evidence for PRs #3151, #3152, #3153, #3160,
and #3167 remains limited to the named workflow-trigger tests, MemoryStore
event-read integrity, client-side agent-run metadata export, and selected
existing-session authorization regressions described above. No broader
route-by-role, tenant-isolation, or Store-adapter acceptance is inferred.

Issue #3096 remains OPEN / P1 and release-blocking. Keep non-owner `/v1/*`
access denied, collaborator access disabled, and networking loopback-only.
The full T4 matrix remains incomplete. WCAG 2.2 AA remains the design target;
manual verification and certification are not claimed.

This post-merge refresh is documentation-only. No local tests, runtime probes,
penetration tests, CI dispatch/reruns, or manual keyboard/screen-reader/device
checks were run. The in-progress main workflow is evidence only for its exact
SHA when completed; it does not validate this documentation branch's eventual
HEAD.


## T4 security evidence snapshot — current main, 2026-12-30 00:37 UTC

This snapshot is anchored to live `main` HEAD
`f49623bc37cd300f26d132ed2325b5e91b7c9600`. The exact-SHA push CI
workflow run `52645417137` completed with conclusion **SUCCESS** on this
commit. This validates the repository quality workflow for this exact tree;
it is not blanket security acceptance.

Compared with the previous security snapshot at
`daab0976dfe2537abd121734cfb51c5f7387b31e`, `main` is 3 commits ahead
and 0 behind. The intervening diff is limited to `BOARD.md`,
`docs/FAIL_CLOSED_SECURITY.md`, and
`docs/security/T4_CURRENT_MAIN_EVIDENCE_2026-12-29.md`. No application
source or test path changed in that interval, so no new security control or
expanded T4 acceptance is inferred from those documentation/ledger commits.

### Narrow current-main evidence reconciliation

- **Authentication audit reads:** the current-main `AuthStore.list_audit_events()`
  rejects a missing `auth_audit_events.workspace_id` column with
  `PermissionError` rather than dropping the workspace predicate. The
  damaged-scope regression is present on `main`. This is the narrow read
  guard tracked by T57 / merged PR #2135; it does not accept audit writes or
  other audit consumers.
- **Derived reasoning-run authorship:** commit
  `1b0f2450c87fe28cfa51ccb8b822c2306b1e387c` is present in the current-main
  history. `ReasoningEngine.run()` verifies the exact persisted authorship
  tuple before commit. Regressions cover a false-returning helper and a
  SQLite `RAISE(IGNORE)` trigger; the denied operation leaves neither the
  derived run nor its authorship row persisted. This remains one narrow
  derived-write boundary, not general Store acceptance.
- **Portable workspace export migration history:** the current-main shared
  authorship-history guard normalizes `OverflowError` from non-finite SQLite
  migration-version values to `PermissionError`. The export regression
  inserts positive infinity into a REAL migration-version column, expects
  denial, and compares complete knowledge, revision, and authorship snapshots
  before and after. This accepts only that tested export-preflight failure
  mode, not portable import, legacy knowledge export, or encrypted backup /
  restore.

The full T4 route/resource/operation matrix remains incomplete. In
particular, exhaustive role-by-route behavior, cross-tenant non-observability
for direct IDs/search/cursors/exports/sources/citations/history,
last-active-owner lifecycle protection, agent-authority boundaries,
migration preservation/retry coverage, independent review and integration
of PR #40, and exact-release-candidate validation remain outstanding.
Issue #3096 remains OPEN / P1. Keep non-owner `/v1/*` access fail-closed,
collaborator access disabled, and networking loopback-only.

WCAG 2.2 AA remains the design target. Manual WCAG verification was
explicitly deferred; no manual conformance or certification is claimed.
This documentation-only refresh ran no local tests, runtime probes,
penetration tests, CI dispatch/reruns, or manual keyboard, screen-reader,
or device checks. The successful CI run belongs only to the exact `main`
SHA above, not this branch's eventual HEAD. T4 remains in progress.


## Live-main reconciliation after integration ledger R957 — 2026-12-30 00:43 UTC

After the 00:37 evidence snapshot above, integration ledger PR #3171 advanced
`main` from `f49623bc37cd300f26d132ed2325b5e91b7c9600` to
`02b1b8a92d540b5e522216975caeaf1c50785d03`. The intervening commit changes
`BOARD.md` only; no application or test path changed. Exact-main push CI
run `52647679337` for `02b1b8a92d540b5e522216975caeaf1c50785d03` was
**IN_PROGRESS** at this recheck. The earlier SUCCESS run `52645417137`
belongs to predecessor `f49623bc37cd300f26d132ed2325b5e91b7c9600` and
must not be transferred to the newer main SHA.

This branch is based on the current `main` ancestry: 3 commits ahead / 0
behind, with the delta limited to `BOARD.md` and the two security evidence
documents. The current-main security controls and regressions described in
the preceding snapshot are unchanged by R957. Do not describe current main
as CI-green until run `52647679337` completes successfully. The PR's own
exact-head CI is a separate gate and remains pending until observed on its
final HEAD.


## Exact-main CI reconciliation after integration ledger R958 — 2026-12-30 00:52 UTC

The live `main` HEAD remains
`02b1b8a92d540b5e522216975caeaf1c50785d03`. Its exact-SHA push workflow
run `52647679337` completed with conclusion **SUCCESS**. This is repository
workflow evidence for that exact main tree only; it is not blanket security
acceptance and does not validate this documentation branch's eventual HEAD.

The intervening R958 change is ledger-only. No application source or test
path changed, so no new security control or expanded T4 acceptance is
inferred. The narrow T53 authentication-audit read guard, T66
reasoning-run authorship check, and T81 portable-export migration-history
overflow regression remain bounded to the operations and failure modes
described in the preceding checkpoint.

Issue #3096 remains OPEN / P1 and release-blocking. The complete
role-by-route and resource/operation matrix, cross-tenant non-observability,
all-route revocation and suspension, last-active-owner lifecycle coverage,
agent-authority boundaries, migration preservation/retry, independent
review and integration of PR #40, and exact-release-candidate validation
remain outstanding. Non-owner `/v1/*` access remains fail-closed;
collaborator access remains disabled and networking remains loopback-only.

WCAG 2.2 AA remains the design target. Manual keyboard, screen-reader,
device, or WCAG conformance certification is not claimed. This
documentation-only checkpoint ran no local tests, runtime probes,
penetration tests, CI dispatch/reruns, or manual accessibility checks.
T4 remains in progress.


## Workflow-permission regression integrated — 2026-12-30 01:32 UTC

Observed `main` HEAD: `d2c4fef995ba316d9c2311c550f55a23ac69ce23`  
Exact-SHA push CI: run `52654510235`, **SUCCESS**.

Since the previous checkpoint, PR #3165 added
`tests/test_workflow_permission_security.py` and was merged at the observed
main HEAD. Its exact-head pull_request CI run `52648222764` completed
**SUCCESS** on source SHA
`fdea2e21033a504026d804e3603a4d43c7bc44cc`.

The regression suite asserts exact permission maps for the CI workflow
(`contents: read`), branch inventory workflow
(`contents: read`, `pull-requests: read`), and release workflow
(`contents: read`). It separately pins the release validation job's
`contents: read`, `id-token: write`, and `attestations: write` scopes
and the publication job's `actions: read`, `attestations: read`, and
`contents: write` scopes. It rejects malformed/non-mapping YAML, duplicate
explicit keys, and the tested permission widening; it preserves valid YAML
merge-key override semantics.

Evidence boundary: these are repository-file regression tests, not a live
inspection of effective GitHub token permissions, organization/repository
settings, branch protection, secret access, or third-party action behavior.
PR #3165 did not change production workflow configuration and does not add
route authorization, tenant isolation, Store-adapter coverage, or acceptance
of any additional T4 resource/operation family.

Issue #3096 remains OPEN / P1 and release-blocking. Non-owner `/v1/*`
access remains fail-closed; collaborator access remains disabled and
networking remains loopback-only. The full T4 matrix, cross-tenant
non-observability, all-route revocation/suspension, last-active-owner
lifecycle coverage, agent-authority boundaries, migration preservation and
retry, independent PR #40 review/integration, and exact-release-candidate
validation remain outstanding.

WCAG 2.2 AA remains the design target; manual keyboard, screen-reader,
device, or conformance certification is not claimed. No local tests, runtime
probes, penetration tests, CI dispatch/reruns, or manual accessibility checks
were performed for this documentation-only update. The successful CI run
applies only to the exact main SHA above, not this branch's eventual HEAD.


## Workflow-permission regression follow-up after PR #3174 merge — 2026-12-30 01:43 UTC

`main` now points to `786c7f30807ebd3280bb2407ef5ad197f37e18b7`, the merge commit for PR #3174. That PR refreshed this evidence file and `docs/FAIL_CLOSED_SECURITY.md` against the `d2c4fef995ba316d9c2311c550f55a23ac69ce23` snapshot and documented the bounded workflow-permission regression evidence from PR #3165. The exact-SHA push workflow run `52656718387` for the new merge commit was **IN_PROGRESS** at 01:42 UTC. The prior SUCCESS on `d2c4fef...` is not transferable to this merge commit.

No new application control, effective token-permission guarantee, organization/repository setting, branch-protection enforcement, secrets policy, third-party action permission, runtime authorization behavior, or additional T4 resource/operation family is accepted by this follow-up. The evidence remains a repository-file regression boundary only.

Issue #3096 remains OPEN / P1 and release-blocking. Non-owner `/v1/*` access remains fail-closed; collaborator access remains disabled; networking remains loopback-only. The full T4 matrix, cross-tenant non-observability, all-route revocation/suspension, last-active-owner lifecycle, agent-authority boundaries, migration preservation/retry, independent PR #40 review/integration, and exact-release-candidate validation remain outstanding.

WCAG 2.2 AA remains the design target, not manual conformance certification. No local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual keyboard, screen-reader, or device checks were performed. T4 remains in progress.


## Current-main refresh after PR #3178 — 2026-12-30 02:20 UTC

Observed `main` HEAD: `99116f8a71c363689b591a64c3f0416200ec1709`. Exact-SHA push CI run `52661024799` completed with conclusion **SUCCESS** on this exact commit. This is repository quality-workflow evidence for this SHA only; it is not blanket security acceptance and does not transfer to other commits.

PR #3178 changes `docs/RELEASE_READINESS.md` and `tests/test_ci_release_readiness_inventory.py`. Its scope aligns the release-readiness guide with the provenance validation and publication job permission scopes and adds focused assertions for those documented scopes. No application source path changed in this commit. The test assertions and documentation do not prove effective permissions granted by GitHub at runtime, repository/organization settings, branch protection, secret access, or third-party action behavior. No new runtime security control or T4 resource/operation family is accepted by this change.

Issue #3096 remains OPEN / P1 and release-blocking. The complete role-by-route and resource/operation matrix, cross-tenant non-observability, all-route revocation/suspension, last-active-owner lifecycle coverage, agent-authority boundaries, migration preservation/retry, independent review and integration of PR #40, and exact-release-candidate validation remain outstanding. Non-owner `/v1/*` access remains fail-closed; collaborator access remains disabled; networking remains loopback-only.

WCAG 2.2 AA remains the design target. Manual keyboard, screen-reader, device, or conformance certification is not claimed. This documentation-only refresh performed no local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual accessibility checks. T4 remains in progress.


## Current-main reconciliation after PR #3180 — 2026-12-30 02:35 UTC

- Observed current `main` HEAD: `e040a63056ea643e08d361ccddf9c81b3fd5126f`.
- Compare to the previous evidence anchor `99116f8a71c363689b591a64c3f0416200ec1709`: 1 ahead / 0 behind; the sole commit changes only the two T4 security evidence documents (+20 lines total).
- The combined commit-status lookup for `e040a63056ea643e08d361ccddf9c81b3fd5126f` returned no contexts. Exact-SHA Actions success is therefore unverified; the prior `52661024799` SUCCESS belongs only to `99116f8...`.
- No application code, tests, workflows, authorization behavior, or Store controls changed. This checkpoint accepts no additional T4 control or resource/operation family.

Issue #3096 remains OPEN / P1. Non-owner `/v1/*` remains fail-closed; collaborator access remains disabled; networking remains loopback-only. The complete role-by-route/resource-operation matrix, cross-tenant non-observability, all-route revocation/suspension, last-active-owner lifecycle, agent-authority boundaries, migration preservation/retry, independent PR #40 review/integration, and exact-release-candidate validation remain outstanding.

WCAG 2.2 AA remains the design target; manual keyboard, screen-reader, device, or conformance certification is not claimed. No local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual accessibility checks were performed. T4 remains in progress.


## Agent Runtime history-read guard merged — 2026-12-30 04:03 UTC

- Current `main` HEAD observed: `d6162ff3e93dd05ed084cd59ebe8d72e19222943`.
- PR #3184 merged at 03:47:12 UTC as merge commit `3f5d02058c0e033bbda7368698d77561f3a7c7f2`; source head `734ab8644db96fabf1b724976d8aac513e378e1a` passed exact-head quality workflow #52671408395.
- Exact-main push workflow #52675658321 is **IN_PROGRESS** on the observed `main` SHA. No main-CI SUCCESS is claimed yet.
- Accepted evidence is limited to Agent Runtime `list_runs()` and `list_events()` validating authorship migration history before private-scope filtering. Missing post-v5 registry denies owner and non-owner reads; a genuine pre-workspace database retains the narrow owner-local legacy path. Other event families, exports/imports, and the full T4 matrix remain unaccepted.

Issue #3096 remains OPEN / P1. Non-owner `/v1/*` stays fail-closed; collaborators remain disabled; networking remains loopback-only. The complete role-by-route/resource-operation matrix, cross-tenant non-observability, all-route revocation/suspension, last-active-owner lifecycle, agent-authority boundaries, migration preservation/retry, independent PR #40 review/integration, and exact-release-candidate validation remain outstanding.

WCAG 2.2 AA remains a target, not manual conformance certification. This docs-only evidence refresh ran no local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual accessibility checks. T4 remains in progress.


## Agent Runtime migration-marker regression evidence — 2026-12-30 04:18 UTC

- Current `main` HEAD observed: `fc66012b0d20c0768a341322ddbc0135caa37507`; exact-main push workflow `52677733783` was IN_PROGRESS at observation. Do not claim it as SUCCESS.
- PR #3193 merged at 04:17:25 UTC as `dfbc569bffae4cc751b0bf9ddb52c012795a158d`. Source head `191c7671664bdab1d8f29c61ab88fc6c81a6a2fc` passed exact-head pull_request CI `52677062870` (SUCCESS).
- The focused test adds missing-marker and renamed-marker cases while retaining the `resource_authorship` table. Both owner and non-owner history reads (`list_runs()`, `list_events()`) must fail with `PermissionError` for damaged v5 migration metadata.
- PR #3193 changes only `tests/test_agent_runtime.py` and `BOARD.md`; no production source changed. This is regression evidence, not a new runtime control or acceptance of the full T4 matrix. PR #3184's distinct missing-registry guard and true pre-workspace compatibility case remain separately bounded evidence.

Issue #3096 remains OPEN / P1. Non-owner `/v1/*` remains fail-closed; collaborators remain disabled; networking remains loopback-only. The full role-by-route/resource-operation matrix, cross-tenant non-observability, all-route revocation/suspension, last-active-owner lifecycle, agent-authority boundaries, migration preservation/retry, independent PR #40 review/integration, and exact-release-candidate validation remain outstanding.

WCAG 2.2 AA remains a target, not manual conformance certification. No local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual accessibility checks were performed for this documentation-only refresh. T4 remains in progress.


## Current-main reconciliation — 2026-12-31 14:55 UTC (Agent 3 R1029)

- Observed current `main` HEAD: `df138f7867901512408f722eaaef5e487fc87951`.
- Agent 3 checkpoint branch was fast-forwarded to this exact SHA. A fresh compare reports `identical` (0 ahead / 0 behind); there is no branch-only application or test change.
- Exact-SHA push workflow run #52984706029 for `df138f7867901512408f722eaaef5e487fc87951` was **IN_PROGRESS** when inspected. Do not describe this SHA as CI-green until that run completes successfully. The earlier SUCCESS on `3c9fcc38d3e8466478a27bfb370d7cd892cd5f99` does not transfer.
- Issue #3096 remains OPEN / P1. The role-by-route/resource-operation matrix, cross-tenant non-observability, full revocation/suspension coverage, last-active-owner lifecycle, agent-authority boundaries, migration preservation/retry, and exact-release-candidate validation remain open.
- Keep non-owner `/v1/*` fail-closed, collaborator access disabled, and networking loopback-only. WCAG 2.2 AA remains a design target; manual verification/certification is not claimed.
- This is a static Git/CI metadata checkpoint only. No runtime probes, penetration tests, local tests, manual accessibility checks, access expansion, release, or deployment were performed.


## R1030 direct AgentRuntime authority boundary — current-main reconciliation — 2026-12-31 15:27 UTC

- Current `main` HEAD: `3c50cfab9ac89e21f25cf974cb636b8304f7a4cf` (PR #3339 merge commit).
- Exact-SHA push CI run #52988766601 completed **SUCCESS** on this exact main SHA. This is repository CI evidence only; it is not a penetration test, independent security audit, or blanket T4 acceptance.
- PR #3339's source head `c1394b31229ecc6ea8aa8282103f9f743ea9f91c` passed exact-head pull_request CI #52987184003 (**SUCCESS**) before merge.
- The merged R1030 change enforces an active human principal and active membership in the selected workspace at the `AgentRuntime.invoke` service boundary before run/event creation or tool side effects. Its tests cover spoofed principal/workspace selection, suspended principal or membership, missing workspace/identity data, and non-human service identities. This is bounded evidence for the direct AgentRuntime invocation boundary only; it does not prove every indirect job, adapter, tool, or service path, nor complete Issue #3096 acceptance.
- At this observation, the Agent 3 branch was synchronized with current `main` at `3c50cfab9ac89e21f25cf974cb636b8304f7a4cf`: 3 commits ahead / 0 behind. This was a point-in-time ancestry statement and is superseded by the later reconciliation below.

Issue #3096 remains **OPEN/P1** and release-blocking. The complete role/status/resource-operation matrix, cross-tenant non-observability, all relevant existing-session revocation/suspension paths, last-active-owner lifecycle, indirect agent-authority paths, migration preservation/retry, and exact release-candidate validation remain open or partial. Keep non-owner `/v1/*` fail-closed, collaborator access disabled, and networking loopback-only. WCAG 2.2 AA remains the design target; manual verification is deferred and no conformance certification is claimed.

This checkpoint is a static source/PR/CI metadata reconciliation. No local tests, runtime probes, penetration tests, or manual accessibility checks were performed. CI results apply only to the exact SHAs named above. No access expansion, deployment, tag, or release is authorized.


## Current-main ancestry reconciliation after PR #3338 — 2026-12-31 15:35 UTC (Agent 3 R1029)

- Current `main` HEAD observed: `a2171e681ead5b81e057a34850600e48195b16cb` (PR #3338 merge).
- PR #3340's prior head `5ac8ed7f7963ea62cf3a420fd06348e369fd7d56` was 5 commits ahead / 1 behind current `main`; its review gate reported DIRTY. No foreign branch or `main` ref was modified.
- The Agent 3 branch was reconciled with a two-parent merge commit `f850ab7f9e10b1b17679bbf17d8fb3df4054fd43`, with current `main` as first parent and the prior Agent 3 head preserved as second parent. Compare now reports 6 commits ahead / 0 behind, clean ancestry, and only `BOARD.md` plus this security evidence document differ from current `main`.
- PR #3340 base SHA was refreshed to `a2171e681ead5b81e057a34850600e48195b16cb`; GitHub reports mergeable. The prior exact-head CI #52990806596 SUCCESS applies only to the old head `5ac8ed7f7963ea62cf3a420fd06348e369fd7d56`. CI run #52991660752 is IN_PROGRESS on the synchronized merge head `f850ab7f9e10b1b17679bbf17d8fb3df4054fd43`; no result is claimed until it completes.
- This was a history/metadata and documentation reconciliation only. No application code, tests, access policy, foreign branch, release, or deployment was changed. Issue #3096 remains OPEN/P1; non-owner `/v1/*` remains fail-closed, collaborators disabled, networking loopback-only. WCAG 2.2 AA remains a target without manual conformance certification.
