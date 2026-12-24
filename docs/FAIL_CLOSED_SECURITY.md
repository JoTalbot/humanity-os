# Fail-closed API security boundary

## Current policy

The application is a loopback-only, single-owner-enabled prototype. It is not a multi-user service. A successful workspace membership lookup or role grant does **not** enable collaborative access to API resources.

The HTTP middleware in `src/humanity_os/app.py` applies these checks in order:

1. **Network boundary:** reject peers that are not loopback before handling routes. The CLI bind restriction is not the only control; the ASGI middleware repeats the check.
2. **Public-route allowlist:** only the root UI, health endpoint, login endpoint, and static assets bypass normal authentication. Keep this list narrow.
3. **Authentication:** accept a valid opaque session or configured bearer token using constant-time token comparison. The legacy bearer token maps only to the owner principal and owner workspace; it is not a human identity or a collaborative credential.
4. **Workspace resolution:** resolve the session principal against an active membership. If the principal has multiple active workspaces, require an explicit workspace selection. Missing/inactive membership and invalid selection are denied.
5. **CSRF:** mutations authenticated by a cookie session alone (without a valid bearer token on the same request) require a valid `X-CSRF-Token`; safe read methods do not. The current middleware skips CSRF validation whenever a valid bearer token is also present. If both credentials are supplied, the session principal is still selected, but the valid bearer token triggers the CSRF exemption.
6. **Non-owner API gate:** every `/v1/*` request with a non-owner workspace context is rejected with HTTP 403 before route execution. This remains mandatory while the complete resource/store/author scope matrix has not been independently enabled.
7. **Capability authorization:** owner/workspace requests are checked against the route-derived capability. Role defaults are least-privilege; exceptional reviewer capabilities require explicit owner/admin grants.

The order is security-significant. Do not move route execution, body parsing with side effects, or resource lookup ahead of the non-owner gate. Do not infer permission from a role name, a valid session, or a successful membership resolution alone.

## Fail-closed invariants

- In the default authenticated mode, unknown or missing principal, inactive membership, and ambiguous workspace selection are denied without falling back to the owner workspace. The test-only `allow_unauthenticated_local=True` app-factory mode is an explicit exception: it can allow requests without principal/workspace context and handlers may use owner defaults; it is for isolated automated tests only and must never be enabled in a deployed service (see `docs/LOCAL_DEVELOPMENT.md`).
- A legacy bearer token is owner-only; it must not be repurposed as a multi-user token.
- Knowledge and claim-graph reads, revision reads, exports, updates, and deletes that rely on private-resource authorship metadata must fail closed when the `resource_authorship` registry is absent after migration 5 (`resource_authorship_registry`) is recorded as applied; the mere existence of the `schema_migrations` table is not proof that this migration has run. Missing schema metadata after that migration is not permission to bypass private-author filtering.
- Non-owner `/v1/*` requests remain denied even when the principal has a valid workspace membership or explicit reviewer grant.
- A capability not present in a role's baseline set is denied unless a separately authorized, auditable grant exists.
- Cookie-only authenticated state changes without a valid CSRF token are denied. A simultaneously valid bearer token currently exempts the request from CSRF validation, including when a session cookie is also present; do not describe mixed-credential requests as cookie-only.
- Non-loopback requests are denied even if the caller knows a valid session or bearer token.
- Do not weaken the gate to make invitation, membership, or workspace UI appear functional. Enrollment and collaborative data access are separate security decisions.

## Existing regression coverage

`tests/test_workspace_authorization.py` covers:

- active membership and explicit workspace selection;
- reviewer grant creation, revocation, and owner/admin-only grant administration;
- role baseline capabilities;
- non-member rejection and workspace context propagation;
- non-owner `/v1/knowledge` reads and document writes returning 403 without creating data;
- reviewer approval denial both before and after a valid explicit grant;
- owner access remaining available;
- non-owner owner-password change denial;
- owner/admin-only authentication event access; and
- legacy bearer-token resolution to the owner principal/workspace only; and
- a route-registration matrix that exercises every registered `/v1/*` method and proves the non-owner gate returns 403 before a probe handler executes.

Run the focused security suite from the repository root:

```sh
python -m pytest -q tests/test_workspace_authorization.py
```

Then run the full suite and the repository CI workflow. A focused test pass is not a substitute for exact-HEAD CI.

## Change-control checklist

For any future change to authentication, workspace resolution, middleware, or route capabilities:

1. Add a negative test for the denied principal/role and assert that no write or side effect occurred.
2. Add a positive owner regression test so the safety gate does not accidentally disable the supported local workflow.
3. Cover both cookie-session and bearer-token paths where relevant.
4. Verify loopback rejection and CSRF behavior remain intact.
5. Review route matching for new `/v1/*` endpoints; they must pass through the same middleware.
6. Keep the non-owner gate in place until every resource, revision, event, export, and relationship store has complete workspace and personal-private author filtering and the project explicitly changes the deployment boundary.

## Explicit non-claims

This source review and the listed tests do not constitute a penetration test, formal independent security audit, or approval for remote deployment. Password recovery, MFA, general API rate limiting, and safe remote deployment remain separate unfinished controls. Keep the service loopback-only.

## Store-adapter acceptance status

The route-level non-owner gate and store-level authorization are separate controls. Passing the route matrix does not prove that a store adapter independently scopes every operation, and a successful owner-path test does not prove that missing authorship metadata is handled safely.

For the current T4 acceptance work:

- Treat a missing `resource_authorship` registry as an integrity failure only after migration 5 (`resource_authorship_registry`) is recorded as applied. The existence of the `schema_migrations` table alone is insufficient: the migration runner creates the ledger before applying individual migrations, and application bootstrap can construct Agent Runtime before the migration runner completes. Do not block that pre-migration bootstrap state.
- For every private-resource adapter, verify reads and mutations independently. At minimum, cover get/list plus update/delete where those operations exist; assert denied mutations leave the persisted record unchanged.
- Include both the owner principal and an unknown principal in negative tests. A missing principal or authorship row must not be interpreted as ownership.
- Exercise parent/child and relationship paths separately. A denial on a parent lookup does not prove that a child-ID, revision, export, or relationship query cannot expose the same private material.
- Keep the non-owner `/v1/*` gate enabled until the complete per-resource matrix is accepted. Do not infer adapter coverage from route-level 403 tests.

The current incremental evidence is deliberately adapter-specific:

- PRs #1715 and #1718 cover the `KnowledgeStore` missing-registry private-record path for owner and unknown principals, including denied reads/mutations and persisted-payload preservation. Their results do not establish coverage for other stores or relationship paths.
- PR #1734 normalizes the `ClaimAssessmentStore` missing-registry contract: reads return no rows and create attempts raise `PermissionError` before persistence. Its latest recorded HEAD has no confirmed exact-head CI and the branch is stale/diverged from current `main`; earlier CI/review evidence must not be carried forward.
- PR #1760 adds anonymous-principal checks to `EvidenceAssessmentStore` reads and denied creates. Exact-head CI run `51452289701` passed on HEAD `ff796ff8331b3960744e942a0c05e12d8d4c5eff`, and the recorded independent review found no actionable finding. This is still one narrow slice on a stale/diverged branch; the result does not validate later commits or a fresh-base integration.
- PR #1742 records the related owner/unknown-principal `EvidenceAssessmentStore` and `ClaimAssessmentStore` cases, but its latest documentation/board HEAD has no confirmed exact-head CI and the branch is stale/diverged. Do not transfer the earlier test-head CI result to that final HEAD.
- PR #1773 adds `MemoryStore` missing-registry coverage for owner, unknown, and anonymous principals across direct/paginated reads, event reads, approve/reject, and archive, with mutation/event-history preservation assertions. The latest Agent 8 review records exact-head CI success and no actionable code finding, but also flags the branch as stale/diverged from current `main`; fresh-base reconciliation and new exact-head validation are still required.
- T22 documentation work is complete through merged PR #1741. Later documentation-only branches #1782/#1790 are not integration evidence for the current `main`; #1782 remains stale/diverged and must not be treated as current accepted documentation.

These are partial adapter slices, not proof for all document/chunk/source-file paths, claims and evidence relationships, exports/imports, revision histories, audit events, or cross-resource relationship adapters. The full store/resource acceptance matrix remains open. Do not mark any adapter accepted without its own current-main regression coverage, exact-head CI, and review. Do not infer that a PR being open, reviewed, or green on an earlier HEAD authorizes collaboration.


## Evidence freshness and pending DocumentStore acceptance — 2026-12-24

This inventory is a branch/evidence ledger, not an assertion that any proposal is present or accepted on the current default branch. The current-main snapshot for this documentation refresh is `a0bfeeeefc55ff1833cd412deb67760fc20990c2`.

- PR #1830 (`agent-3/document-binary-preflight-current-main-20261224-0415`) proposes a preflight check in `DocumentStore.create_binary()` before invoking the isolated parser, followed by a second authorization check inside the write transaction. Its regression is intended to prove that a missing authorship registry prevents parser invocation and leaves document/chunk/source tables empty. The PR remains open and is based on older main `de84efd890c52a52f520bb9820ba4789b60f9337`; do not transfer any validation to the current main or infer that this proposal is integrated.
- PR #1833 (`agent-3/document-source-authorship-row-fail-closed-20261224`) covers the distinct case where the registry table exists but the `document_sources` authorship row is missing. Its regression verifies that a previously attributed binary source becomes unreadable, source metadata is omitted, and retained bytes remain unchanged. Exact-head CI run `51507907824` passed on HEAD `a09cc3930de9708b23c1b4f028f0c1e41d018bec`, and Agent 8 reported no actionable test finding on that same HEAD. However, the branch is based on the older main `de84efd890c52a52f520bb9820ba4789b60f9337`; that evidence is historical until fresh-base reconciliation, exact-head CI, and review are repeated.
- PR #1852 is a closed, unmerged documentation-only snapshot. It does not establish that its matrix or WCAG wording is integrated. Reconcile its useful findings against the actual current-main files rather than treating the closed PR as accepted evidence.
- Earlier overlapping proposals #1806/#1807 and test/docs follow-ups #1817/#1823 remain historical branch evidence only. Their earlier exact-head CI results do not validate current-main behavior.

Accordingly, DocumentStore document/chunk/source-file acceptance remains **pending** on current `main`. The full T4 matrix also remains open for exports/imports, revisions, events, and cross-resource relationships. Preserve the non-owner `/v1/*` deny gate, loopback-only network boundary, and disabled collaborator access. Do not claim complete store/resource acceptance or WCAG certification from these partial PRs.


## T4 acceptance matrix — current-main snapshot 2026-12-24

This matrix is a release-control summary, not a claim that a partially implemented adapter is accepted. It was refreshed against current `main` HEAD `a0bfeeeefc55ff1833cd412deb67760fc20990c2`. The partial PR evidence described above remains branch-local unless and until its implementation, tests, and documentation are integrated and revalidated on a current base.

| Resource / operation family | Current acceptance state | Evidence boundary / remaining gate |
|---|---|---|
| KnowledgeStore private-resource paths | **Partial; not accepted** | PRs #1715/#1718 cover selected missing-registry read/mutation cases on their branches. Reconcile to current main and validate list/get/update/delete, private-author filtering, and unchanged state after denial. |
| ClaimAssessmentStore | **Partial; not accepted** | PR #1734 describes missing-registry read/create denial. Its recorded branch evidence is stale and lacks confirmed exact-head CI; refresh the base and validate the final HEAD. The merged ClaimGraphStore claim-row guard in PR #1930 is a separate path and does not accept ClaimAssessmentStore. |
| EvidenceAssessmentStore | **Partial; not accepted** | PR #1760 covers anonymous-principal read/create cases on a stale branch; PR #1742 adds related owner/unknown-principal cases but its final HEAD lacks confirmed exact-head CI. Reconcile and validate both principal classes and mutation non-effects on one current base. |
| MemoryStore and event history | **Partial; not accepted** | PR #1773 covers selected read and mutation paths, but the branch is stale/diverged and prior review identified an event-history assertion gap. Require full event-row/content preservation checks and fresh-base CI/review. |
| DocumentStore documents, chunks, and source files | **Pending** | PR #1830 proposes missing-registry parser preflight for binary creation; PR #1833 tests missing per-source authorship-row denial and byte preservation. Both are open, branch-local proposals based on older main. Require one coordinated current-main implementation/test stack, exact-head CI, and independent review. |
| Export and import paths | **Pending** | A narrow workspace-export missing-registry guard is documented above, but no complete per-resource proof that private authorship and workspace boundaries survive export/import, including malformed or missing registry state. Test both denied access and persisted-state integrity. |
| Revision histories | **Pending** | A narrow KnowledgeStore revision-history missing-registry/authorship regression is documented above. Parent-resource checks alone are insufficient; validate anonymous/unknown principals, private and orphan revisions, and ensure revision content cannot bypass parent visibility across all revision adapters. |
| Audit / domain event reads and writes | **Pending** | No new acceptance evidence in this batch. Validate explicit workspace and actor attribution, missing-scope denial, and row-for-row preservation after rejected mutations; do not infer coverage from authentication audit alone. |
| Cross-resource relationships (claims/evidence/attachments) | **Partial; not accepted** | Current `main` integrates ClaimGraphStore relation-read authorship enforcement (PR #1923), missing-registry relation-write denial (PR #1904), and claim-row authorship enforcement for `get_claim()` / `list_claims()` (PR #1930). These are narrow claim-graph slices; Evidence/Document attachment traversal, all direct-ID/parent-child/list paths, and full cross-resource isolation remain unaccepted. |

Acceptance requires, for each row independently: implementation on a current-main-derived branch, focused negative and positive regressions, denied-mutation state preservation, exact-head CI, and independent review. A green run on an earlier or diverged HEAD is historical evidence only. Until the full matrix is accepted, keep the non-owner `/v1/*` gate, loopback-only boundary, and disabled collaborator access unchanged.


## Workspace export requires intact authorship metadata

A workspace export is an aggregate read across resource families. After migration 5 (`resource_authorship_registry`) is recorded as applied, the absence of `resource_authorship` is an integrity failure: export must raise `PermissionError` before reading domain rows rather than skip the private-author filter. The presence of `schema_migrations` without an applied version-5 row is not sufficient to activate this guard; it can represent an in-progress bootstrap/upgrade. Preserve the pre-workspace legacy behavior only for genuinely pre-workspace schemas. Regression coverage is in `tests/test_workspace_export_privacy.py::test_workspace_export_fails_closed_when_current_schema_authorship_registry_is_missing`. This narrow check does not complete export/import acceptance or authorize non-owner API access.


## Knowledge revision history — missing authorship evidence

Revision history is private source material when its parent knowledge record has
`visibility = 'private'`. A missing `resource_authorship` table or missing
authorship rows must not turn that history into an owner-readable fallback.

The current `KnowledgeStore.list_revisions()` query denies results when the
registry is absent and requires matching human authorship for private records.
The focused regressions in Agent 3's revision-history batch cover both a missing
registry and missing parent/revision authorship rows. They also assert that
denial does not mutate revision payloads.

This is a narrow regression slice, not acceptance of all revision, export,
event, or cross-resource paths. Keep the non-owner `/v1/*` gate enabled until
each resource/operation has current-main coverage, exact-head CI, and review.


## Claim graph relation creation — missing authorship registry

`ClaimGraphStore.create_relation()` must not use the legacy owner-only fallback
when migration 5 (`resource_authorship_registry`) has an applied row but its
`resource_authorship` registry is missing. The existence of the
`schema_migrations` table alone is not sufficient. The relation table is append-only,
and creating an unattributed edge would make the graph inconsistent with the
store's read-side fail-closed behavior.

The current-main audit found that relation creation denied missing authorship
only when an endpoint was private. Workspace-visible endpoints could therefore
reach the insert path after the registry had been removed; `record_resource_authorship()`
returns `False` when the registry is absent, so the edge could be committed
without an authorship row. The required T4 guard must reject relation creation before endpoint inspection when migration 5 (`resource_authorship_registry`) is recorded as applied but the authorship registry is missing. Do not use the mere existence of `schema_migrations` as the predicate: an empty or pre-v5 ledger can be created before migration 5 runs. The implementation of that migration-5 predicate remains a separate work item, not a claim made by this documentation. Preserve legacy behavior for genuinely pre-workspace schemas.

The focused regression creates two workspace-visible claims, removes the
registry from the migrated database, attempts a relation, and verifies that
`PermissionError` is raised and the relation table remains unchanged. This
closes one relation-write gap only; cross-resource relationship reads and the
remaining store/operation matrix are still pending exact-head CI and review.

## Claim graph relation reads — missing relation authorship row

A relation row is readable only when its own `claim_relations` authorship record
exists in the same workspace, in addition to both endpoint claims being visible.
A missing relation-authorship row is an integrity failure: do not infer that the
row is readable merely because its endpoints are visible. The read query fails
closed for this case and preserves the append-only relation row; repair or
reconciliation is a separate owner-controlled operation.

The focused regression deletes only the relation's authorship row, confirms
that the relation disappears from `list_relations()`, and verifies that the
underlying relation payload remains unchanged. This is one narrow read-path
guard, not acceptance of all cross-resource relationship adapters.


## Claim graph claims — missing claim authorship row

A claim is readable only when its own `claims` authorship row exists in the
same workspace. Visibility of the parent knowledge record does not substitute
for attribution of the claim itself. When the authorship registry exists but a
claim's row is missing, `get_claim()` and `list_claims()` omit that claim;
they do not fall back to parent visibility or owner identity. The append-only
claim payload remains unchanged. This is a narrow read-path guard and does not
accept the broader claim graph or cross-resource relationship matrix.


## Current-main claim-graph evidence refresh — 2026-12-24

The T4 matrix was rechecked against current `main` HEAD `a0bfeeeefc55ff1833cd412deb67760fc20990c2`. Three narrow ClaimGraphStore protections are now integrated:

- PR #1923: relation reads require the relation's own authorship row as well as visible endpoints; a missing row hides the relation without mutating its append-only payload.
- PR #1904: relation creation fails closed when workspace migration markers exist but the authorship registry is missing; denied writes leave the relation table unchanged.
- PR #1930: `get_claim()` and `list_claims()` require the claim's own authorship row; a missing row hides the claim without mutating its append-only payload.

Together these establish only selected ClaimGraphStore read/write behavior. They do not accept EvidenceAssessmentStore, ClaimAssessmentStore, DocumentStore attachment traversal, or the complete cross-resource relationship matrix. Exact-head CI/review evidence for each merged implementation is governed by its own PR record; this documentation refresh does not manufacture or transfer validation evidence.

The audit/domain-event row remains pending. Authentication audit events, Agent Runtime events, and domain events are distinct resource families and must be checked independently for explicit workspace/actor attribution, missing-registry behavior, and row-for-row state preservation on denied operations.

Keep the non-owner `/v1/*` gate, loopback-only network boundary, and disabled collaborator access unchanged. T4 remains in progress; no adapter is accepted by this documentation refresh.


## Migration marker semantics for authorship fail-closed guards — 2026-12-24

The authoritative transition is the applied migration record for version 5,
named `resource_authorship_registry`, not the existence of the
`schema_migrations` table.

The migration runner creates the ledger before iterating individual
migrations. Application startup can also construct `AgentRuntimeStore` and
run recovery before the coordinated migration runner applies migration 5.
Consequently, an empty ledger or a ledger containing only earlier versions is
a valid pre-migration/bootstrap state. A guard that treats table existence as
proof that migration 5 completed can reject normal application startup.

Apply this distinction consistently to Agent Runtime event writes, workspace
export, and store-level missing-authorship checks:

- Before migration 5 is recorded as applied, do not classify the absent
  registry as post-migration corruption solely because the ledger table exists.
  Allow the normal migration/bootstrap sequence to create the registry.
- After migration 5 is recorded as applied, a missing registry is an
  integrity failure. Deny the protected read/write before exposing or
  mutating resource rows; denied mutations must preserve run, event, relation,
  export-source, and other relevant persisted state.
- A database with no workspace migration schema remains subject to its
  explicitly documented legacy owner-only compatibility behavior. Do not
  conflate that legacy state with a partially applied migration ledger.
- Tests must cover an empty migration ledger followed by successful
  `create_app()` migration, as well as a fully migrated database whose
  authorship registry is subsequently removed. Assert both successful
  bootstrap and fail-closed post-migration behavior.

This clarification documents the migration boundary; it does not claim that
the Agent Runtime fix, audit/domain-event family, or full T4 resource matrix
has been accepted. Keep non-owner `/v1/*` denied, the service loopback-only,
and collaborator access disabled.

## Implementation status for the migration-marker boundary — review clarification, 2026-12-24

The migration-5 rule above is the required target contract; this documentation-only
PR does not implement that contract across the stores. In the current implementation
reviewed for this PR, `KnowledgeStore` paths in
`src/humanity_os/store.py` and `ClaimGraphStore.create_relation()` in
`src/humanity_os/claim_graph.py` still contain missing-authorship predicates
keyed to the existence of `schema_migrations` rather than an applied version-5
migration record. The related store and workspace-export predicates are also
migration work items; this PR changes no runtime predicate and does not accept
any of those adapters or export behavior.

Each affected path must be updated separately to distinguish an empty/pre-v5
migration ledger from a database where migration 5 was applied and the registry
was subsequently removed. That implementation requires focused bootstrap and
post-migration regressions, denied-operation state-preservation assertions where
writes are involved, exact-head CI, and independent review. Until those gates are
met, the relevant adapters/export paths remain **pending or partial, not accepted**;
T4 remains in progress and the non-owner `/v1/*` gate stays enabled.
