# Fail-closed API security boundary

## Current policy

The application is a loopback-only, single-owner-enabled prototype. It is not a multi-user service. A successful workspace membership lookup or role grant does **not** enable collaborative access to API resources.

The HTTP middleware in `src/humanity_os/app.py` applies these checks in order:

1. **Network boundary:** reject peers that are not loopback before handling routes. The CLI bind restriction is not the only control; the ASGI middleware repeats the check.
2. **Public-route allowlist:** only the root UI, health endpoint, login endpoint, and static assets bypass normal authentication. Keep this list narrow.
3. **Authentication:** accept a valid opaque session or configured bearer token using constant-time token comparison. The legacy bearer token maps only to the owner principal and owner workspace; it is not a human identity or a collaborative credential.
4. **Workspace resolution:** resolve the session principal against an active membership. If the principal has multiple active workspaces, require an explicit workspace selection. Missing/inactive membership and invalid selection are denied.
5. **CSRF:** mutations authenticated by a cookie session alone (without a valid bearer token on the same request) require a valid `X-CSRF-Token`; safe read methods do not. A request with a valid session cookie requires a valid `X-CSRF-Token` for state-changing methods even when a valid bearer token is also present. When both credentials are supplied, the session principal remains selected and the cookie-session CSRF requirement still applies. A bearer-only request has no cookie-session CSRF requirement.
6. **Non-owner API gate:** every `/v1/*` request with a non-owner workspace context is rejected with HTTP 403 before route execution. This remains mandatory while the complete resource/store/author scope matrix has not been independently enabled.
7. **Capability authorization:** owner/workspace requests are checked against the route-derived capability. Role defaults are least-privilege; exceptional reviewer capabilities require explicit owner/admin grants.

The order is security-significant. Do not move route execution, body parsing with side effects, or resource lookup ahead of the non-owner gate. Do not infer permission from a role name, a valid session, or a successful membership resolution alone.

## Fail-closed invariants

- In the default authenticated mode, unknown or missing principal, inactive membership, and ambiguous workspace selection are denied without falling back to the owner workspace. The test-only `allow_unauthenticated_local=True` app-factory mode is an explicit exception: it can allow requests without principal/workspace context and handlers may use owner defaults; it is for isolated automated tests only and must never be enabled in a deployed service (see `docs/LOCAL_DEVELOPMENT.md`).
- A legacy bearer token is owner-only; it must not be repurposed as a multi-user token.
- Knowledge and claim-graph reads, revision reads, exports, updates, and deletes that rely on private-resource authorship metadata must fail closed when the `resource_authorship` registry is absent; missing schema metadata is not permission to bypass private-author filtering.
- Memory-event reads and writes must validate the resource-authorship migration history and registry before querying or mutating event state. A missing, malformed, duplicated, renamed, or storage-class-invalid migration marker, or a missing registry after the workspace migration, must fail closed; do not silently return an empty event history or fall back to unscoped rows.
- Private-resource author checks must match both `actor_kind = 'human'` and the principal ID. Service/system actor IDs are a separate identity namespace and must never authorize a human, even if their identifier strings collide.
- Non-owner `/v1/*` requests remain denied even when the principal has a valid workspace membership or explicit reviewer grant.
- A capability not present in a role's baseline set is denied unless a separately authorized, auditable grant exists.
- Any state-changing request with a valid session cookie is denied without a valid CSRF token, including requests that also carry a valid bearer token. Bearer-only requests do not use cookie-session CSRF validation.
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
- legacy bearer-token resolution to the owner principal/workspace only;
- a route-registration matrix that exercises every registered `/v1/*` method and proves the non-owner gate returns 403 before a probe handler executes; and
- service-versus-human actor-ID collision regressions for claim creation, claim assessments, and evidence assessments.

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

- Treat a missing `resource_authorship` registry in a database that still has current-schema migration markers as an integrity failure, not as a legacy database eligible for owner fallback.
- For every private-resource adapter, verify reads and mutations independently. At minimum, cover get/list plus update/delete where those operations exist; assert denied mutations leave the persisted record unchanged.
- Include both the owner principal and an unknown principal in negative tests. A missing principal or authorship row must not be interpreted as ownership.
- Exercise parent/child and relationship paths separately. A denial on a parent lookup does not prove that a child-ID, revision, export, or relationship query cannot expose the same private material.
- Keep the non-owner `/v1/*` gate enabled until the complete per-resource matrix is accepted. Do not infer adapter coverage from route-level 403 tests.

The current incremental evidence is deliberately adapter-specific:

- PRs #1715 and #1718 cover the `KnowledgeStore` missing-registry private-record path for owner and unknown principals, including denied reads/mutations and persisted-payload preservation. Their results do not establish coverage for other stores or relationship paths.
- PR #1734 normalizes the `ClaimAssessmentStore` missing-registry contract: reads return no rows and create attempts raise `PermissionError` before persistence. Its latest recorded HEAD has no confirmed exact-head CI and the branch is stale/diverged from current `main`; earlier CI/review evidence must not be carried forward.
- PR #1760 adds anonymous-principal checks to `EvidenceAssessmentStore` reads and denied creates. Exact-head CI run `51452289701` passed on HEAD `ff796ff8331b3960744e942a0c05e12d8d4c5eff`, and the recorded independent review found no actionable finding. This is still one narrow slice on a stale/diverged branch; the result does not validate later commits or a fresh-base integration.
- PR #1742 records the related owner/unknown-principal `EvidenceAssessmentStore` and `ClaimAssessmentStore` cases, but its latest documentation/board HEAD has no confirmed exact-head CI and the branch is stale/diverged. Do not transfer the earlier test-head CI result to that final HEAD.
- `DocumentStore` on current `main` now has missing-registry guards for document/chunk/source reads, list/search, delete, and text/binary creation. Existing regressions cover current-schema registry removal for reads and text creation; this batch adds a binary-create regression proving parser output is not persisted when the registry is missing. The regression asserts zero document, chunk, and source rows after denial. Exact-head CI and independent review for this fresh-main test addition are pending; this is not yet a complete document/chunk/source-file acceptance matrix.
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
| Agent Runtime lifecycle writes | **Partial; one narrow guard integrated** | PR #2122 adds fail-closed detection of the surviving `knowledge.workspace_id` marker and preserves genuine pre-v5 legacy bootstrap. Exact-head CI and review are recorded below. This does not accept event reads/list/export, audit/domain events, or other resource families. |
| Audit / domain event reads and writes | **Pending** | No new acceptance evidence in this batch. Validate explicit workspace and actor attribution, missing-scope denial, and row-for-row preservation after rejected mutations; do not infer coverage from authentication audit alone. |
| Cross-resource relationships (claims/evidence/attachments) | **Partial; not accepted** | Current `main` integrates ClaimGraphStore relation-read authorship enforcement (PR #1923), missing-registry relation-write denial (PR #1904), and claim-row authorship enforcement for `get_claim()` / `list_claims()` (PR #1930). These are narrow claim-graph slices; Evidence/Document attachment traversal, all direct-ID/parent-child/list paths, and full cross-resource isolation remain unaccepted. |

Acceptance requires, for each row independently: implementation on a current-main-derived branch, focused negative and positive regressions, denied-mutation state preservation, exact-head CI, and independent review. A green run on an earlier or diverged HEAD is historical evidence only. Until the full matrix is accepted, keep the non-owner `/v1/*` gate, loopback-only boundary, and disabled collaborator access unchanged.


## Workspace export requires intact authorship metadata

A workspace export is an aggregate read across resource families. On a database with current-schema migration markers, the absence of `resource_authorship` is an integrity failure: export must raise `PermissionError` before reading domain rows rather than skip the private-author filter. The legacy owner-only export path remains available only for databases without the workspace identity migration schema. Regression coverage is in `tests/test_workspace_export_privacy.py::test_workspace_export_fails_closed_when_current_schema_authorship_registry_is_missing`. This narrow check does not complete export/import acceptance or authorize non-owner API access.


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
when a database has workspace migration markers but its
`resource_authorship` registry is missing. The relation table is append-only,
and creating an unattributed edge would make the graph inconsistent with the
store's read-side fail-closed behavior.

The current-main audit found that relation creation denied missing authorship
only when an endpoint was private. Workspace-visible endpoints could therefore
reach the insert path after the registry had been removed; `record_resource_authorship()`
returns `False` when the registry is absent, so the edge could be committed
without an authorship row. The current T4 fix rejects relation creation before
endpoint inspection whenever workspace migration metadata exists but the
authorship registry does not. The legacy owner-only fallback remains limited
to databases without `schema_migrations`.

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


## Current-main evidence refresh — 2026-12-24 18:08 UTC

The current default-branch HEAD is `35e5b95aad2b382665ab180ac4b4a072238cbe8e` (PR #2011). Compared with its parent `1979f5236b36ccd6aa5bdf47590228497ca773f0`, this commit changes only `.github/workflows/ci.yml` and `.github/workflows/release.yml`: the browser-audit dependency installation and `npm audit --audit-level=high` step now run earlier, before the later quality gates. It does not change application authentication, workspace authorization, store adapters, route registration, or the resource-authorship schema.

Therefore this CI ordering change does not add or remove any T4 adapter-acceptance evidence. The ClaimGraphStore slices listed above remain narrow, and the pending/partial rows in the acceptance matrix remain unaccepted. The audit/domain-event, DocumentStore attachment traversal, EvidenceAssessmentStore, ClaimAssessmentStore, MemoryStore, export/import, and complete revision/relationship paths still require their own current-main regressions, denied-mutation preservation assertions, exact-head CI, and independent review.

The earlier snapshot identifiers in this document are historical checkpoints, not the current default-branch HEAD. Use `35e5b95aad2b382665ab180ac4b4a072238cbe8e` as the current-main reference for this refresh. Preserve the non-owner `/v1/*` deny gate, loopback-only boundary, and disabled collaborator access; no security adapter is newly accepted by this evidence refresh.


## T4 current-main evidence refresh — 2026-12-25 00:01 UTC

The default branch is currently `042cf74ada94fdd9db3d7d831eb1cf992eb65dd6`. Its latest commit integrates the OD-010 research consolidation (PR #2106); it does not change application authorization, route policy, Store adapters, or authorship enforcement. Therefore this main advance adds no T4 security acceptance evidence.

Agent Runtime evidence remains deliberately narrow and branch-local:

- PR #2105 (`agent-3/t4-agent-runtime-ledger-integrity-refresh-20261224-2332`, HEAD `25b57f90220e868053b2aa8af773b18fa918f253`) adds a guard for damaged workspace migration schema and focused lifecycle-write regressions. Its exact-head quality check `51686552068` completed SUCCESS on that SHA. The PR is still draft/open, has no independent review, and is based on `0f00e1530619549efd50ca22d989914c42cd83da`, the prior main snapshot; it must be reconciled with current main and revalidated before integration. The successful check does not establish merge readiness or T4 completion.
- PR #2099 (`agent-3/agent-runtime-event-read-missing-registry-20261224-2253`, HEAD `1a6bb69af1830332912966f031f1ea2b73d97362`) is a separate read/list guard. Its recorded base is `9b0e6a6ab43ef06d83e5f5e18b944e9ae60c5156`; no exact-head workflow run/status or independent review was found for that HEAD. It remains branch-local and unaccepted.
- PR #2095 (`agent-3/agent-runtime-authorship-marker-repair-20261224`, HEAD `77b2ee245d3380c62f12a9c077e27562873f2f4a`) retains the Agent 8 P1 partial-identity-schema finding (#8048709413). Its previously recorded green CI does not resolve the security finding; it remains HOLD and is not superseded by treating the lifecycle-write PR as broader coverage.

No Agent Runtime read/list/export, authentication audit, domain-event, or other Store/resource family is accepted by these narrow lifecycle-write changes. The resource/operation matrix above remains partial/pending. Do not transfer CI or review evidence between different HEADs or PRs. Preserve non-owner `/v1/*` fail-closed behavior, loopback-only networking, and disabled collaborators. T4 remains in progress; no adapter acceptance or WCAG certification is claimed.


## Agent Runtime damaged-schema marker: knowledge.workspace_id

The Agent Runtime lifecycle-write integrity guard treats the `knowledge.workspace_id`
column as durable evidence that workspace migration has begun. This marker
remains meaningful when the identity tables (`principals`, `workspaces`,
and `workspace_memberships`) have been removed from a damaged database.

Accordingly, a database that retains `knowledge.workspace_id` but has a
missing, empty, or pre-v5 migration ledger must not take the legacy owner-only
bootstrap path. The guard checks both surviving identity tables and the
`knowledge` table's columns before allowing the legacy return. A true pre-v5
runtime database with no workspace identity markers retains compatibility.

The focused regression covers all three damaged-ledger states and verifies
that rejected `start_run()` leaves both `agent_runs` and `agent_events`
unchanged. This remains a narrow Agent Runtime lifecycle-write guard; it does
not accept read/list/export or other resource families. Keep non-owner
`/v1/*` fail-closed, loopback-only networking, and collaborators disabled.


## Current-main Agent Runtime lifecycle-write evidence — 2026-12-25 01:39 UTC

The current default-branch HEAD for this refresh is `231c70ada005f86333130746c854519c5832b717`. PR #2122 (`agent-3/agent-runtime-knowledge-marker-fail-closed-20261225`, HEAD `0dc5f3173e81db83c6b9face859b2436b364eff0`) was merged on 2026-12-25 at 01:34 UTC. It restores `knowledge.workspace_id` as durable workspace-migration evidence when all identity tables have been removed, rejects missing/empty/pre-v5 migration ledgers in that damaged-schema case, and retains the genuine pre-v5 legacy path when no workspace markers survive.

Validation is specific to PR #2122's exact HEAD: CI run `51698489523` completed SUCCESS. Its quality job passed lint, JavaScript syntax, tests, dependency audit, wheel/source builds, distribution verification, packaged-app smoke tests, and the automated WCAG 2.2 A/AA browser audit. Agent 8 left COMMENT review `6502901055` on the same HEAD and reported no new actionable defect. Local tests and manual keyboard/screen-reader review were not performed in this connector-only batch; the automated audit is not a WCAG conformance certification.

PR #2118 remains a separate open proposal and must not inherit PR #2122's CI/review evidence. The merged guard is one narrow Agent Runtime lifecycle-write integrity slice only. Agent Runtime read/list/export, authentication audit, domain events, other Store adapters, and the broader resource/operation matrix remain pending or partial. Do not mark T4 complete or relax the non-owner `/v1/*` deny gate, loopback-only networking, or disabled collaborator access based on this change.

## Authentication audit reads require an intact workspace scope — 2026-12-25

`AuthStore.list_audit_events()` must never return audit rows without applying
the selected workspace predicate. If the `auth_audit_events.workspace_id`
column is missing or the schema is damaged after initialization, the read
raises `PermissionError` instead of silently omitting the scope filter. The
normal `workspace_id=None` call remains scoped to `OWNER_WORKSPACE_ID`; it is
not interpreted as permission to issue an unscoped query.

The focused regression seeds owner and foreign-workspace audit rows, removes
the scope column after store initialization, and asserts that listing is
denied. This protects the authentication-audit read boundary only; it does
not accept audit writes, other audit consumers, or the full T4 resource/
operation matrix. Keep non-owner `/v1/*` access fail-closed, networking
loopback-only, and collaborator access disabled until the complete acceptance
matrix is independently validated.

## Authentication audit writes require an intact workspace scope — 2026-12-25

`AuthStore.record_audit_event()` must refuse to append an event when the
`auth_audit_events.workspace_id` column is missing or the table schema is
damaged after initialization. The writer supplies `OWNER_WORKSPACE_ID` explicitly rather than relying on
a database default. A missing scope column raises `PermissionError` before
any audit row is inserted, and a present-but-defaultless column still receives
the explicit owner workspace value.

The focused regression seeds owner and foreign-workspace audit rows, removes
the scope column after store initialization, attempts a new write, and
compares the complete remaining event tuples before and after the denied
operation. Together with the read-side guard above, this protects the narrow
authentication-audit missing-scope boundary for both append and listing.
It does not establish typed actor attribution, audit-write coverage across
other consumers, domain-event acceptance, or the full T4 resource/operation
matrix. Keep non-owner `/v1/*` access fail-closed, networking loopback-only,
and collaborator access disabled.


## Enrollment audit writers require an intact workspace scope — 2026-12-25

The EnrollmentStore writes workspace invitation, membership, and reviewer-capability
audit events inside the same SQLite transaction as the corresponding state
transition. All such writes now pass through one scope-checking helper. If
auth_audit_events.workspace_id is absent, the helper raises PermissionError
and the enclosing transaction rolls back the invitation or membership change.
The focused regression removes the scope column, attempts invitation creation,
and verifies both invitation and audit rows remain unchanged.

This covers the centralized EnrollmentStore audit writer path only. It does
not establish typed actor attribution or acceptance of every audit/domain-event
producer, consumer, or resource adapter in T4. Keep non-owner /v1/* access
fail-closed, networking loopback-only, and collaborator access disabled.


## Document deletion source-detachment events require intact authorship history — 2026-12-25

When `DocumentStore.delete()` detaches a document cited by a memory proposal
or approved memory, it directly appends a `source_detached` row to
`memory_events`. This is a separate event producer from the centralized
MemoryStore lifecycle writer and must enforce the same migration-integrity
boundary before changing proposal or memory source references.

The deletion transaction now calls the MemoryStore authorship-registry guard
before any source fields are cleared or event rows are appended. Missing or
renamed v5 `resource_authorship_registry` migration history is denied even
when the registry table itself still exists. The regression checks both
damaged-marker forms and compares complete document, proposal, memory, and
event rows before and after denial.

This closes only the direct `source_detached` producer boundary. It does not
accept every document deletion path, domain-event producer/consumer, store
adapter, or the full T4 matrix. Keep non-owner `/v1/*` access fail-closed,
networking loopback-only, and collaborator access disabled.


## Memory lifecycle events require intact authorship history — 2026-12-25

Memory proposal creation, approval, rejection, archive, and restore all append
rows to `memory_events`. On a workspace-era database, these operations must
refuse to proceed if the exact v5 `resource_authorship_registry` migration
marker or the `resource_authorship` table is missing. A surviving workspace
identity table or `knowledge.workspace_id` column without valid v5 history is
damaged migration state, not permission to use the legacy owner-only path.

The guard runs inside the same SQLite transaction as the lifecycle mutation.
A denied operation therefore preserves proposal status, memory rows, and the
complete event history. Genuine pre-workspace legacy databases with no durable
workspace identity markers retain their compatibility path.

This is one MemoryStore event-write boundary only. It does not accept all
domain-event producers/consumers, other store adapters, or the full T4 matrix.
Keep non-owner `/v1/*` access fail-closed, networking loopback-only, and
collaborator access disabled.


## Derived reasoning runs require intact authorship history — 2026-12-25

`ReasoningEngine.run()` persists a derived report and then records its
workspace, actor, and visibility in `resource_authorship`. The shared
`record_resource_authorship()` helper intentionally returns `False` when
that registry is absent; a caller must not treat that compatibility result as
proof that a workspace-era write is safe.

Reasoning run creation and comparison now reuse the MemoryStore migration
integrity guard before graph traversal and again inside the write transaction.
Workspace-era databases are denied when the exact version-5
`resource_authorship_registry` marker is missing or renamed, or when the
registry table is absent. The write transaction is acquired before the final
guard and insert, so the report cannot be appended without its authorship
record. The focused regression covers both run and compare operations for
missing-registry and invalid-marker states and verifies that no reasoning row
is appended.

This closes only the derived `reasoning_runs` write boundary. It does not
accept every derived-resource producer, store adapter, event consumer, API
route, or the full T4 matrix. Keep non-owner `/v1/*` access fail-closed,
networking loopback-only, and collaborator access disabled.


## Decision records — fail-closed authorship writes

Decision creation is a derived-resource write and must not commit an unattributed
row when workspace identity metadata is damaged. Before resolving related
knowledge IDs, and again inside the immediate SQLite write transaction,
`KnowledgeStore.create_decision()` requires the exact version-5
`resource_authorship_registry` migration marker and the authorship table
whenever workspace migration evidence exists. The authorship insert must also
succeed before the transaction can commit.

A genuinely pre-workspace database with no durable identity markers retains its
legacy owner-only compatibility path. Missing registries, renamed/missing
version-5 markers, or partial workspace identity schemas are integrity failures.
The focused regression covers missing-registry and renamed-marker denial and
asserts that neither the decision row nor its authorship row is committed.
This is one derived-write slice only; it does not complete T4 acceptance.


## Decision authorship guard — integration evidence

The derived decision-write guard described above was integrated through PR #2167
on 2026-12-25. The resulting `main` commit is
`955bf6a0cd0fcc48bbf149741aedfa3aa695bd74`; the repository's exact-main push
CI run `51737778333` completed successfully on that commit. This is CI evidence
for the integrated repository head, not a claim that local tests were run in
the connector-only environment. The guard remains a narrow derived decision
write boundary and does not complete T4 or authorize collaborator access.

## Claim and evidence assessments require intact authorship history — 2026-12-25

Creating a claim assessment or evidence assessment is a derived-resource write.
Both `ClaimAssessmentStore.create()` and `EvidenceAssessmentStore.create()`
must reject workspace-era databases when the exact version-5
`resource_authorship_registry` migration marker is missing or renamed, or
when the `resource_authorship` table is absent. A table-presence check alone
is insufficient because a damaged migration ledger must not be treated as
valid authorship history.

Each write acquires an immediate SQLite transaction before the integrity
check and parent lookup. The assessment row and its authorship row are then
committed atomically; a failed or unavailable authorship insert aborts the
entire operation. Focused regressions cover both stores against missing
registry and invalid version-5 marker states and compare complete assessment
and authorship table snapshots before and after denial.

This closes only the ClaimAssessmentStore and EvidenceAssessmentStore create
boundaries. It does not accept assessment reads, other derived-resource
producers, all Store adapters, or the complete T4 matrix. Keep non-owner
`/v1/*` access fail-closed, networking loopback-only, and collaborator
access disabled.


## Claim and evidence assessment writes — integration evidence

The ClaimAssessmentStore and EvidenceAssessmentStore authorship-integrity guards described above were integrated through PR #2163 on 2026-12-25. The PR's exact source HEAD was `e245c6682c098a1c9be2311451ba4ec39e9da4cc`; exact-head CI run `51742830972` completed successfully. Both create paths check the exact version-5 migration marker and authorship registry before parent lookup, then hold an immediate SQLite write transaction across the assessment and authorship inserts. A missing or invalid marker, missing registry, or unsuccessful authorship insert prevents the write from committing. Four focused regressions cover both stores against missing-registry and invalid-marker states and compare complete assessment/authorship snapshots before and after denial.

This integration evidence applies only to the two assessment create/write boundaries. It does not accept assessment reads, other derived-resource producers, all Store adapters, or the complete T4 matrix. The connector-only batch did not run local pytest or Ruff. Keep non-owner `/v1/*` access fail-closed, networking loopback-only, and collaborator access disabled.



## Integrated fail-closed slices — evidence refresh 2026-12-26

The following entries record narrow changes that have since been integrated into
`main`. They supersede neither the historical branch snapshots above nor the
remaining T4 acceptance gates. Merge status is not equivalent to complete
resource acceptance; CI evidence is recorded only where an exact run and result
were present in the repository board at this refresh.

- **Authentication audit scope (PR #2148):** the read and write paths now reject
  a missing `auth_audit_events.workspace_id` scope. The writer supplies
  `OWNER_WORKSPACE_ID` explicitly; EnrollmentStore audit writes share the
  state-transition transaction so a missing scope rolls back the associated
  invitation or membership mutation. Exact-head CI run `51723925470`
  succeeded on PR source HEAD
  `0326c54fa905f1ff600122c400cbc1ecf8785866`. This does not establish typed
  actor attribution or every audit/domain-event producer and consumer.
- **Memory lifecycle events (PR #2154):** proposal create/approve/reject/archive/
  restore event writes require intact v5 authorship migration history, with
  guards inside the mutation transaction. The initial CI attempt failed on a
  lifecycle ordering regression; the follow-up moved the guard ahead of private
  scope lookup in approve/reject/archive before the PR was merged. Do not treat
  the initial failed run as a pass or infer a separately recorded green exact-
  head run from the merge entry.
- **Document source-detachment producer (PR #2157):** `DocumentStore.delete()`
  checks the MemoryStore authorship migration guard before clearing source
  references or appending `source_detached` events. Missing and renamed v5
  markers are covered by full-row preservation regressions. The recorded merge
  entry does not provide exact-head CI evidence; none is claimed here.
- **Derived reasoning runs (PR #2161):** run creation and comparison check
  authorship integrity before graph traversal and again inside the immediate
  write transaction, preventing a report without its authorship row. This is
  limited to derived reasoning writes; the board records the merge but no
  exact-head CI run identifier for this slice.
- **Claim/evidence assessment writes (PR #2163):** both create paths validate
  the exact v5 marker and registry before parent lookup and commit assessment
  plus authorship atomically. Four focused regressions cover missing registry
  and invalid marker for both stores. Exact-head CI run `51742830972`
  succeeded on source HEAD
  `e245c6682c098a1c9be2311451ba4ec39e9da4cc`. Assessment reads remain outside
  this write-slice evidence.
- **Derived decision writes (PR #2167):** `KnowledgeStore.create_decision()`
  checks the v5 marker/registry before source resolution and inside the
  immediate transaction, and requires authorship insertion to succeed before
  commit. The recorded exact-main push CI run `51737778333` succeeded on
  integrated main commit `955bf6a0cd0fcc48bbf149741aedfa3aa695bd74`.

These entries document integrated, narrow write/read boundaries only. They do
not accept the remaining DocumentStore read/list/export paths, assessment reads,
all event consumers, every derived-resource producer, revision/export/import
variants, or cross-resource relationships. T4 remains in progress. Preserve
the non-owner `/v1/*` deny gate, loopback-only network boundary, and disabled
collaborator access. Automated axe results are not manual WCAG 2.2 AA
conformance certification; manual review remains deferred.

## T4 evidence refresh — current main 2026-12-26

This is a current-main evidence snapshot, not an acceptance of the referenced PRs. It was checked against `main` at `bd0180f35ec9c58d370512964c219f3f77d78dc3`. The PRs below are still open, branch-local proposals. Their code and test results must not be described as integrated into `main`.

- **DocumentStore migration-history guard — PR #2707.** Current PR HEAD: `de9bdb5a2f00fdd8d525c8d33440a5924a4b4913`. Exact-head quality run `51956120363` failed in the Test step: 24 failed / 723 passed. Ruff and JavaScript syntax passed; dependency audit, packaging, install smoke tests, and automated WCAG checks were skipped. The remaining failures show that the guard rejects supported owner-local/legacy DocumentStore fixtures because `workspace_id` columns are treated as proof of a migrated workspace schema; two assertions also still expect the older `authorship registry` error wording. The branch is 10 commits ahead / 6 behind current `main` and has diverged. It overlaps PR #2710 in `src/humanity_os/documents.py` and `tests/test_documents.py`; do not integrate the branches independently. HOLD for a documented positive legacy-schema discriminator, focused compatibility and damaged-ledger regressions, fresh-main reconciliation, exact-final-head CI, and review.
- **KnowledgeStore read-history guard — PR #2709.** Current PR HEAD: `3713ff35f210b76748098b6e3e45c9dd7e5bb87f`. Exact-head quality run `51955786578` failed in the Test step: 12 failed / 734 passed. Ruff and JavaScript syntax passed; later quality gates, including automated WCAG, were skipped. Failures span current-schema and legacy owner-local fixtures, so the shared migration-history guard's compatibility contract must be reconciled without permitting damaged workspace-era databases to fall back to owner access. The branch is 8 commits ahead / 6 behind current `main` and has diverged. HOLD for fixture/compatibility remediation, fresh-main reconciliation, exact-final-head CI, and review.
- **Claim/Evidence assessment read-history guard — PR #2718.** Current PR HEAD: `58f27dd189874ef649681898864324c68a61267e`. The four history/latest read variants check the shared authorship-history guard before reading payloads; the focused missing-registry and renamed-v5-marker cases cover both stores. Agent 8's static review reported no actionable P1/P2 on this HEAD. Exact-head Actions/check-run lookup returned no runs or status contexts: CI is **UNVERIFIED**, not passed. The branch is 5 commits ahead / 4 behind current `main` and has diverged. HOLD for fresh-main reconciliation and full exact-final-head CI.
- **Documents cursor pagination — PR #2710 (Agent 6).** This is an integration dependency, not an Agent 3 task. Its current HEAD `7bb161e293384ed8e0f3d0fbdcc71b285f9cc835` has exact-head quality run `51956450673` failing in Test: 744 passed / 1 failed, due to a stale PDF/DOCX upload-handler source assertion in `tests/test_workspace_ui.py:290`. Its branch is 15 commits ahead / 1 behind current `main` and has diverged. It also changes the DocumentStore implementation/test files touched by #2707. Agent 3 must not edit Agent 6's branch; Agent 4/6/3 should coordinate a single consolidated implementation and then run CI on the final integrated HEAD.

No PR above is accepted by this snapshot. No CI result is transferred from an earlier or superseded SHA. No local tests, runtime probes, CI dispatch/reruns, manual screen-reader/device WCAG review, or production/deployment checks were performed for this documentation batch. Keep non-owner `/v1/*` access fail-closed, networking loopback-only, and collaborators disabled. T4 remains in progress; automated WCAG workflow results do not constitute manual WCAG 2.2 AA conformance certification.


## T4 evidence refresh — current branch and CI state 2026-12-26 15:05 UTC

This refresh rechecked the four open security PRs against the current `main`
ref and their current PR heads. The comparison is a moving snapshot; it does
not modify or accept any source branch.

| PR | Exact PR HEAD | Exact-head validation evidence | Current comparison with `main` | Gate |
|---|---|---|---|---|
| #2706 DocumentStore marker guard | `921298c21a7f28a9c8be0810d45ad353c5da77b1` | Last recorded exact-head CI #51954137010 failed; no later successful run was evidenced in this refresh. | 4 ahead / 25 behind; diverged. | HOLD; retain Agent 3 ownership and coordinate with #2707/#2710 before touching shared DocumentStore files. |
| #2707 DocumentStore authorship history | `de9bdb5a2f00fdd8d525c8d33440a5924a4b4913` | Exact-head CI #51956120363 failed: 24 failed / 723 passed. Ruff and JS syntax passed; audit, packaging, smoke and automated WCAG gates were skipped. | 10 ahead / 24 behind; diverged. | HOLD; resolve valid v1–v4 legacy-ledger compatibility and standalone DocumentStore initialization without weakening damaged-ledger denial; consolidate with #2706/#2710. |
| #2709 KnowledgeStore read history | `3713ff35f210b76748098b6e3e45c9dd7e5bb87f` | Exact-head CI #51955786578 failed: 12 failed / 734 passed. Downstream quality gates, including automated WCAG, were skipped. | 8 ahead / 24 behind; diverged. | HOLD; reconcile current-main/legacy fixture compatibility and obtain exact-final-head CI plus review. |
| #2718 assessment read history | `58f27dd189874ef649681898864324c68a61267e` | Exact-head Actions/check-run lookup previously returned no run/status context; CI remains UNVERIFIED, not passed. | 5 ahead / 22 behind; diverged. | HOLD; reconcile current main and obtain full exact-final-head CI. |

The ahead/behind counts above are the result of a fresh compare against the
current `main` ref at 15:05 UTC; earlier counts in historical entries must not
be reused. PRs remain open Drafts and GitHub reports them non-mergeable. No
source implementation is accepted by this refresh, and no CI result is
transferred from a previous or superseded SHA.

This connector-only documentation batch did not run local pytest/Ruff,
runtime probes, browser/device/screen-reader checks, manual WCAG review, or
CI dispatch/reruns. The failed CI runs did not reach their downstream
automated accessibility gates. Manual WCAG 2.2 AA certification is not
claimed. Preserve non-owner `/v1/*` fail-closed behavior, loopback-only
networking, and disabled collaborator access. T4 remains in progress; Issue
#42 remains open for owner review and the separate branch-consolidation
decision.

## Derived reasoning runs — authorship insert confirmation

The migration-integrity guard is necessary but not sufficient: the shared
`record_resource_authorship()` helper returns a boolean, and every derived
writer must check it. `ReasoningEngine.run()` now raises
`PermissionError` if the helper does not confirm the authorship insert. The
exception occurs inside the same `BEGIN IMMEDIATE` transaction as the
`reasoning_runs` insert, so SQLite rolls back the report rather than
committing an unattributed derived resource.

Focused regressions cover both ways an authorship insert can fail without
raising from SQLite: a helper that returns `False`, and a
`BEFORE INSERT ... RAISE(IGNORE)` trigger that silently suppresses the row.
The latter verifies the exact persisted authorship tuple (resource type and ID,
workspace, actor kind and ID, visibility, and timestamp) before the transaction
can commit. If that row is absent, `ReasoningEngine.run()` raises
`PermissionError` inside the same `BEGIN IMMEDIATE` transaction, so the
derived report is rolled back. The regression compares both reasoning-run
and authorship rows before and after denial. This is a narrow derived-write
guard; it does not broaden the accepted T4 matrix. Keep non-owner `/v1/*`
access fail-closed, networking loopback-only, and collaborator access disabled.

## Authentication audit reads require an intact workspace scope

`AuthStore.list_audit_events()` must never return audit rows without applying
the selected workspace predicate. If the `auth_audit_events.workspace_id`
column is missing or the schema is otherwise damaged, the read raises
`PermissionError` instead of silently omitting the scope filter. The legacy
single-owner column migration is performed during store initialization; a
runtime schema-damage condition after initialization is not a reason to fall
back to an unscoped query.

The focused regression seeds owner and foreign-workspace audit rows, removes
the scope column after initialization, and asserts that even an owner-workspace
listing is denied. This protects the read boundary only; it does not accept
authentication audit event writes, other audit consumers, or the full T4
resource/operation matrix. Keep non-owner `/v1/*` access fail-closed,
networking loopback-only, and collaborator access disabled until the complete
acceptance matrix is independently validated.
## Agent Runtime partial-identity schema integrity — 2026-12-25

Agent Runtime event writes must distinguish a genuine legacy single-owner database from a workspace database whose identity schema or migration ledger was partially removed.

The check is intentionally asymmetric:

- A pristine legacy Agent Runtime database, or a pre-v5 migration ledger with no workspace identity tables, may retain the owner-local compatibility path.
- The presence of any durable workspace identity primitive (`principals`, `workspaces`, `workspace_memberships`, `service_identities`, `principal_credentials`, `workspace_capability_grants`, `workspace_invitations`, or `resource_authorship`) without a valid v5 `resource_authorship_registry` migration marker is treated as damaged migration history and denied.
- A v5-or-later ledger requires the exact v5 marker name and the `resource_authorship` table. A later migration row cannot substitute for a missing or renamed v5 marker.
- Agent Runtime's own `agent_runs.workspace_id` and `agent_events.workspace_id` columns are not used as identity markers because the runtime creates those columns for legacy compatibility.

The guard runs before a new `agent_runs` row is inserted and again before an event row is appended. This makes rejected starts side-effect-free and protects later lifecycle events. The focused regression parameterizes every durable identity-table marker and verifies both run and event tables remain empty after denial; a pre-v5 ledger without identity markers retains the legacy bootstrap path.

This is a narrow Agent Runtime lifecycle-write integrity guard. It does not accept Agent Runtime read/list/export paths, authentication audit events, domain events, or any other Store/resource family. Keep non-owner `/v1/*` fail-closed, loopback-only networking, and collaborators disabled. Exact-head CI and independent review are required before integration; no broader T4 acceptance is claimed.

## Malformed authorship migration ledger fails closed — 2026-12-26

The shared MemoryStore authorship-history guard validates the migration-ledger
shape before reading its version/name pairs. A workspace-era database with a
missing `name` column, unreadable ledger, or invalid version value is denied
with `PermissionError`; SQLite parsing errors and `OverflowError` from converting
non-finite REAL versions (for example positive infinity) must not escape as raw
exceptions or trigger legacy compatibility fallback. A genuinely pre-workspace
owner-local database with no durable identity markers and no migration ledger
retains its existing compatibility path.

The existing FTS5 parity probe creates a version-only migration ledger after
DocumentStore initialization and asserts that both the production search path
and the candidate path fail closed. A focused probe regression also inserts a
non-finite REAL migration version and verifies it is normalized to `PermissionError`. This change normalizes that damaged-ledger
failure; it does not accept any additional store adapter or complete T4.
Exact-final-head CI and independent review remain required. Preserve non-owner
`/v1/*` denial, loopback-only networking, and disabled collaborator access.
## Portable workspace export requires intact authorship migration history — 2026-12-26

`KnowledgeStore.export_workspace()` is an aggregate read across domain tables,
including personal-private resources and security audit metadata. Checking only
that `resource_authorship` exists is insufficient: a damaged database can retain
the table while its version-5 `resource_authorship_registry` migration marker
has been deleted, renamed, or made unreadable.

The export now invokes the shared MemoryStore authorship-history guard before
reading any exported domain table. It rejects a missing/renamed v5 marker and
malformed migration-ledger structure as `PermissionError`; a genuine pre-workspace
owner-local database retains the shared guard's narrow compatibility behavior.
This is separate from the existing foreign personal-private authorship check,
which still denies the entire aggregate export when any included private resource
belongs to another human principal.

Focused regressions cover a deleted marker, renamed marker, and ledger missing
its required `name` column. Each case verifies that export is denied and that
complete knowledge, revision, and authorship snapshots remain unchanged.

This closes only the portable workspace export preflight. It does not accept
legacy knowledge export, portable import authorship reconstruction, encrypted
full-database backup/restore, every exported table's per-resource authorship
completeness, or the full T4 import/export matrix. Import's canonical digest,
schema/row validation, target safety backup, and destination-owner authorship
reconstruction remain distinct controls and require their own acceptance evidence.
Keep non-owner `/v1/*` access fail-closed, networking loopback-only, and
collaborator access disabled.


## Portable export overflow regression — 2026-12-26

The portable export preflight also normalizes `OverflowError` raised while
parsing migration-ledger versions. SQLite can store a non-finite REAL value
such as positive infinity even when the column was intended to hold integer
migration versions. Such a ledger is malformed and must produce the same
fail-closed `PermissionError` as other damaged migration metadata, not leak
an uncaught conversion exception.

A focused export regression inserts a non-finite REAL migration version and
asserts that export is denied while the knowledge, revision, and authorship
snapshots remain unchanged. This is a narrow malformed-ledger regression; it
does not accept other export/import paths or complete T4.


## T4 acceptance boundary refresh — 2026-12-28

This is a documentation-only boundary refresh, not a new runtime acceptance result.
The integrated, narrowly scoped write protections already recorded above remain
accepted only for their named operations: authentication-audit writes, Memory
lifecycle event writes, DocumentStore `source_detached` deletion events,
derived reasoning-run writes, Claim/Evidence assessment writes, and derived
decision writes. Their individual merge/CI evidence remains attached to the
corresponding PR/commit records; this summary does not transfer validation to
other code paths.

The following areas remain outside the accepted T4 matrix unless separately
implemented, reviewed, and validated on the exact final commit: resource read
and list paths; cross-resource relationships and graph traversal; all
DocumentStore and KnowledgeStore operations beyond the specific accepted
slices; portable import and authorship reconstruction; legacy knowledge
export; encrypted full-database backup/restore; and complete route/store
acceptance across owner, non-owner, anonymous, and damaged-schema cases.

The Agent 3 board entries for malformed-authorship-ledger handling (T80) and
portable-export overflow handling (T81) describe focused follow-up changes, not
broad adapter acceptance. T80 was integrated through PR #2727 on 2026-12-28;
its merge commit `1112ca1a191e9be64d9486f202c58b3f3c62413f` has exact-commit
push CI run #52222673441 completed SUCCESS. This closes only the focused
normalization slice: malformed SQLite/schema/version metadata is rejected as
`PermissionError`, including non-finite REAL values. It does not accept
additional adapters, establish general migration preservation, or complete
the T4 matrix. T81 remains subject to its own exact-final-head CI and review.
Do not infer that a green run on a predecessor SHA, a docs-only refresh, or a
successful narrow regression proves the complete T4 matrix. Reconcile each
candidate with current `main` before considering integration; preserve its
owner branch until that owner/integrator workflow is complete.

Security invariants remain unchanged: non-owner `/v1/*` access is denied by
default, networking remains loopback-only, and collaborator access remains
disabled. This batch did not run local tests, runtime probes, CI dispatch/reruns,
or manual WCAG/keyboard/screen-reader/device checks. WCAG 2.2 AA remains the
adopted design target; neither this note nor automated CI constitutes a manual
conformance certification. T4 remains in progress.

## Documentation integrity refresh — 2026-12-29

The acceptance boundary above is intentionally narrow. The literal escaped
newline before the historical MemoryStore PR entry has been corrected so that
the entry renders as a separate Markdown list item rather than as text joined
to the preceding DocumentStore paragraph.

This is a documentation-format correction only. It does not change the
underlying acceptance state, transfer historical CI/review evidence to
current commits, or close any T4 resource/operation matrix cell. In particular,
the malformed-authorship-ledger and portable-export overflow follow-ups remain
subject to exact-final-head validation and review as recorded above.

Preserve the existing fail-closed non-owner API gate, loopback-only network
boundary, and disabled collaborator access. Automated accessibility checks
remain evidence of their tested UI paths only; they are not manual WCAG 2.2 AA
conformance certification.

## Migration-ledger version storage class is part of the trust boundary — 2026-12-29

The shared MemoryStore authorship-history guard validates the SQLite storage
class of every `schema_migrations.version` value before using the ledger to
establish that workspace migration v5 was reached. A value that SQLite returns
as REAL or TEXT is not accepted, even if Python or SQLite could coerce it to the
integer `5`. The v5 marker is trusted only when its version is stored as an
INTEGER and its name is exactly `resource_authorship_registry`.

This rejects coerced values such as REAL `5.0` and TEXT `'5'` before the
migration history can authorize the workspace authorship registry. The check
is shared by MemoryStore's guarded lifecycle paths and is also inherited by
the portable workspace-export preflight through that shared guard. It does not
prove the integrity of unrelated migration ledgers, accept additional Store
adapters or read/export/import paths, or complete the T4 acceptance matrix.
Exact-final-head CI and independent review remain required for any unmerged
follow-up. Preserve non-owner `/v1/*` denial, loopback-only networking, and
disabled collaborator access.


## T4 security evidence snapshot — 2026-12-29 03:11 UTC

This snapshot is anchored to `main` HEAD
`d0d9a2999b082acb5524e8bb2f4460ed925a8cbe`. The exact-main push
workflow run `52438985872` was queued when checked; current-main CI is
therefore **PENDING**, not passed. A later green run must be checked against
the exact same SHA before this status is changed.

- **Persisted reasoning-run authorship — PR #3059.** Merged on 2026-12-29
  (`1b0f2450c87fe28cfa51ccb8b822c2306b1e387c`). The narrow guard requires
  `record_resource_authorship()` to confirm the insert before the
  `ReasoningEngine.run()` transaction can commit. A false helper result
  or silently ignored insert raises `PermissionError` and rolls back the
  derived report. The recorded exact-head quality run for the PR head
  `1f7b5206723a02a5abd15796a4b46683a369fcfb` completed successfully.
  This accepts only the derived reasoning-run write path described above;
  it does not accept other derived-resource writers or the full T4 matrix.
- **SQLite migration-ledger storage class — PR #3063.** Merged on 2026-12-29
  (`a45a706a3dd6894524c548a97f1cbb5312dd1ae4`). Its documentation records
  that the v5 authorship marker is trusted only when the version is stored as
  SQLite INTEGER and the marker name is exact. The exact-main quality run
  `52432830646` passed on that merge commit. This is documentation of
  the already-integrated guard, not a new implementation or expanded adapter
  acceptance.
- **T4 evidence refresh — PR #3066.** Closed without merge on 2026-12-29.
  Its documentation-only changes are not present on `main` and must not
  be treated as integrated evidence. The branch was left unmerged; this fresh
  snapshot does not import its stale-base assertions.

No evidence is transferred from a predecessor SHA to the current `main`
HEAD. This snapshot did not run local tests, runtime probes, CI dispatch/reruns,
manual WCAG review, or screen-reader/device checks. WCAG 2.2 AA remains the
adopted target, not a manual conformance certification. T4 remains in progress.
Preserve the non-owner `/v1/*` deny gate, loopback-only networking, and
disabled collaborator access until every resource/operation family has
current-main implementation, focused regressions, exact-head CI, and
independent review.


## T4 security evidence snapshot — 2026-12-29 03:58 UTC

This snapshot is anchored to current `main` HEAD `1b2eee9181bf44598fc86a5afab6ef3fd48f1ecb`. The repository's current-main exact-head quality CI was reported green at this SHA in the live Agent 2 batch record. This is main-commit evidence only; it does not transfer CI or review evidence to any new branch created from this snapshot.

- **Persisted reasoning-run authorship — PR #3059.** Integrated in commit `1b0f2450c87fe28cfa51ccb8b822c2306b1e387c`. The guard requires the authorship insert to be confirmed before the reasoning-run transaction can commit. This remains limited to the derived reasoning-run write path.
- **SQLite migration-ledger storage class — PR #3063.** Integrated in commit `a45a706a3dd6894524c548a97f1cbb5312dd1ae4`. The v5 authorship marker is trusted only with SQLite INTEGER storage and the exact marker name. This is a narrow migration-history integrity guard, not acceptance of other stores.
- **T4 evidence refresh — PR #3069.** Integrated documentation records the above narrow evidence and explicitly excludes the unmerged PR #3066 snapshot. PR #3066 was closed without merge; none of its branch-only documentation is treated as current-main evidence.
- **Remaining boundary.** The full T4 resource/operation matrix remains incomplete. Do not infer complete adapter acceptance for reads/lists, cross-resource relationships, portable import/authorship reconstruction, legacy knowledge export, encrypted backup/restore, or all owner/non-owner/anonymous/damaged-schema combinations from these narrow write-path guards.

This snapshot does not run tests, runtime probes, CI dispatch/reruns, or manual accessibility checks. The exact-main CI status above is not evidence for this documentation branch's eventual HEAD; its own pull-request run must complete on the exact final SHA. WCAG 2.2 AA remains the adopted design target, not a manual conformance certification. Preserve the non-owner `/v1/*` deny gate, loopback-only networking, and disabled collaborator access until every resource/operation family has current-main implementation, focused regressions, exact-head CI, and independent review.


## T4 security evidence refresh — current-main handoff, 2026-12-29 05:23 UTC

The latest board-level live integration snapshot available to this documentation batch records current `main` at `d0d9a2999b082acb5524e8bb2f4460ed925a8cbe` (R841). Its exact-main push quality workflow was still **IN_PROGRESS** at the time of that snapshot. This section records that SHA and status as a handoff reference only; it does not claim that this is still the live tip at review time or that CI subsequently passed. Re-fetch the branch tip and exact-SHA workflow before changing the status.

The already-integrated narrow evidence remains:

- **Persisted reasoning-run authorship — PR #3059:** integrated in `1b0f2450c87fe28cfa51ccb8b822c2306b1e387c`; only the derived reasoning-run write transaction is covered.
- **SQLite migration-ledger storage class — PR #3063:** integrated in `a45a706a3dd6894524c548a97f1cbb5312dd1ae4`; the v5 marker requires SQLite INTEGER storage and the exact marker name. Exact-main quality run `52432830646` passed on that merge commit.
- **Documentation evidence refresh — PR #3069:** the later 03:58 UTC security snapshot records this documentation refresh as integrated. PR #3066 was closed without merge, so its branch-only assertions are excluded.

No predecessor-SHA CI result is transferable to the recorded `d0d9...` tip or to this documentation branch. The full T4 matrix remains incomplete: read/list operations, relationship traversal, import/authorship reconstruction, legacy export, encrypted backup/restore, and full owner/non-owner/anonymous/damaged-schema combinations remain outside accepted evidence unless independently implemented and validated. Preserve the non-owner `/v1/*` deny gate, loopback-only networking, and disabled collaborator access. This docs-only batch did not run tests, runtime probes, CI dispatch/reruns, or manual WCAG/keyboard/screen-reader/device checks. WCAG 2.2 AA remains the target, not a manual conformance certification.

## T4 security evidence refresh — mixed session/bearer CSRF, 2026-12-29 05:48 UTC

This refresh is anchored to current `main` HEAD `5e62ec8f2c01e7c197e156fd4a335f7c46a18660`. The exact-main push CI run `52458763378` completed successfully on that SHA. This is current-main validation evidence; it does not retroactively establish a separate exact-head run for an earlier PR commit or complete the broader T4 matrix.

- **Mixed session + bearer CSRF — PR #3081.** Integrated in merge commit `27eec87261827a7b9f39fd34c7d849f6009c413a`, which is an ancestor of the recorded current main. A state-changing request carrying a valid session cookie must include a valid `X-CSRF-Token`, even when a valid bearer token is also present. The session principal remains selected when both credentials are supplied. Bearer-only requests remain exempt from cookie-session CSRF validation. The merged regression covers mixed credentials without CSRF (403), mixed credentials with CSRF (200), and bearer-only (200). The PR's opening record said no exact-head Actions run was visible; do not invent a PR-head CI result. Current-main CI above validates the integrated tree at `5e62ec8...`.
- **Current-main evidence handoff — PR #3082 / T267.** The documentation handoff was integrated in merge commit `00a3196920fa0691ce194d6148762ab2ba9ba0ea`, an ancestor of this main tip. Its dated snapshot correctly recorded the then-current `d0d9...` main CI as IN_PROGRESS rather than PASS. This refresh supersedes that stale-tip handoff with the verified `5e62ec8...` current-main snapshot.

The accepted security boundary remains narrow: non-owner `/v1/*` access is denied before route execution, networking remains loopback-only, and collaborator access remains disabled. The full T4 matrix is still incomplete; the narrow write-path guards and CSRF regression do not establish acceptance for all reads/lists, relationship traversal, portable import/authorship reconstruction, legacy export, encrypted backup/restore, or every owner/non-owner/anonymous/damaged-schema combination. No evidence is transferred between SHAs.

This documentation update did not run local tests, runtime probes, CI dispatch/reruns, or manual WCAG/keyboard/screen-reader/device checks. WCAG 2.2 AA remains the adopted target, not a manual conformance certification. Keep these fail-closed boundaries until the remaining resource/operation families have current-main implementation, focused regressions, exact-head CI, and independent review.

## T4 security evidence snapshot — current-main refresh, 2026-12-29 06:16 UTC

This snapshot is anchored to the verified `main` HEAD
`ffc653383bbff23a26c80d69652b88a160543b47`. The exact-SHA push workflow
run `52462878693` was **IN_PROGRESS** when checked. It is not a passing
result. Re-fetch the main ref and workflow run before treating this snapshot
as current or changing its CI status. This main-tree evidence does not validate
the separate documentation branch created for this refresh.

- **Mixed session/bearer CSRF — PR #3081.** Integrated in ancestor commit
  `27eec87261827a7b9f39fd34c7d849f6009c413a`. A state-changing request
  carrying a valid session cookie requires a valid `X-CSRF-Token`, even if
  a valid bearer token is also present. The session principal remains selected
  when both credentials are supplied; bearer-only requests remain exempt from
  cookie-session CSRF validation. The merged regression covers mixed
  credentials without CSRF (403), mixed credentials with CSRF (200), and
  bearer-only (200). No separate PR-head CI result is asserted here.
- **Current-main security documentation handoff — PR #3082 / T267.**
  Integrated in ancestor commit
  `00a3196920fa0691ce194d6148762ab2ba9ba0ea`. The earlier snapshot correctly
  recorded its then-current main CI as in progress; this refresh supersedes
  that stale SHA handoff without transferring validation between commits.
- **Previously integrated narrow controls.** Persisted reasoning-run
  authorship (PR #3059) and SQLite v5 authorship migration-marker storage-class
  validation (PR #3063) remain accepted only for their named write/history
  guards. Their evidence does not establish acceptance of other Store adapters,
  read/list operations, or the full T4 matrix.

The full T4 resource/operation matrix remains incomplete. In particular,
read/list operations, relationship traversal, portable import/authorship
reconstruction, legacy knowledge export, encrypted backup/restore, and the
complete owner/non-owner/anonymous/damaged-schema combinations remain outside
accepted evidence unless separately implemented, reviewed, and validated on
the exact final commit. Preserve non-owner `/v1/*` denial, loopback-only
networking, and disabled collaborator access.

This documentation-only refresh did not run local tests, runtime probes,
CI dispatch/reruns, or manual WCAG/keyboard/screen-reader/device checks.
WCAG 2.2 AA remains the adopted target, not a manual conformance certification.
T4 remains in progress.


## T4 security evidence snapshot — post-merge current main, 2026-12-29 06:43 UTC

This follow-up is anchored to current `main` HEAD `b58ac5a540f94655ef5889ee5bdf24e893f87d7f`. The exact-SHA `quality` check run `52465014645` completed successfully on this exact commit at 06:34:45 UTC. PR #3088 merged the T268 documentation refresh in commit `b58ac5a540f94655ef5889ee5bdf24e893f87d7f`; the integrated snapshot records the evidence available at its pre-merge base and does not transfer CI results across SHAs.

The accepted scope remains unchanged: PR #3081's mixed session/bearer CSRF regression and the narrowly documented T4 controls are integrated, but broad resource read/list authorization, cross-resource traversal, portable import/authorship reconstruction, legacy knowledge export, encrypted backup/restore, and full owner/non-owner/anonymous/damaged-schema coverage remain outside accepted evidence. Preserve non-owner `/v1/*` denial, loopback-only networking, and disabled collaborator access.

This post-merge documentation update did not run local tests, runtime probes, CI dispatch/reruns, or manual WCAG/keyboard/screen-reader/device checks. WCAG 2.2 AA remains the adopted target, not a manual conformance certification. T4 remains in progress; exact-main CI success is not a substitute for the remaining implementation, focused regressions, and independent review.


## T4 security evidence snapshot — post-merge current main, 2026-12-29 07:25 UTC

This snapshot is anchored to current `main` HEAD `42120c5159de5448da1b7b2e92bf7c7d2f017997`. The exact-SHA `quality` check run `162324012051` completed successfully on this exact commit at 07:21:54 UTC. This confirms the repository quality workflow for this tree; it does not establish acceptance of security paths that remain outside the narrow evidence below.

The prior T268 documentation refresh was integrated by PR #3088 in merge commit `b58ac5a540f94655ef5889ee5bdf24e893f87d7f`. The current main advances beyond that merge through PR #3090, which is a SQLite WAL readiness serialization-failure test-only change. No new security control or expanded T4 acceptance is inferred from that unrelated change.

The accepted security scope remains limited to the named controls already recorded above: mixed session/bearer CSRF protection, persisted reasoning-run authorship confirmation, and SQLite migration-marker storage-class validation, alongside the previously documented narrow write-path protections. Do not generalize these results to other Store adapters or operations.

The T4 resource/operation matrix remains incomplete. Read/list authorization, cross-resource relationship traversal, portable import and authorship reconstruction, legacy knowledge export, encrypted backup/restore, and the full owner/non-owner/anonymous/damaged-schema combinations remain outside accepted evidence until separately implemented and validated on their exact final commits. Preserve non-owner `/v1/*` denial, loopback-only networking, and disabled collaborator access.

This documentation-only refresh ran no local tests, runtime probes, CI dispatch/reruns, or manual WCAG/keyboard/screen-reader/device checks. The cited quality run belongs only to the exact main SHA above. WCAG 2.2 AA remains the adopted target, not a manual conformance certification. T4 remains in progress.


## T4 security evidence snapshot — live main refresh, 2026-12-29 21:02 UTC

This snapshot is anchored to the live `main` HEAD `343064a02c9b3c79032c9d94c4a1cc7666641695`, observed from the repository's `main` branch ref at 21:02 UTC. The exact-SHA GitHub Actions `quality` check run `162807747593` (workflow run `52612978327`) was **IN_PROGRESS** at the time of inspection. The commit status endpoint returned `pending` with no status contexts. Do not describe this main revision as CI-passing until this exact check completes successfully; results from predecessor SHAs do not transfer.

The current main advances beyond the previous post-merge evidence snapshot at `42120c5159de5448da1b7b2e92bf7c7d2f017997`. The intervening visible main history includes integration-ledger and issue-triage documentation updates; no additional T4 security control is inferred from those documentation-only changes. The narrow controls recorded in the earlier snapshots remain limited to their named code paths and exact commits.

Issue [#3096](https://github.com/JoTalbot/humanity-os/issues/3096) remains **OPEN** and continues to track release-eligibility work. Its outstanding gates include exhaustive owner/admin/editor/reviewer/viewer/non-member/suspended/revoked route coverage; next-request revocation and suspension behavior; cross-tenant ID, search, cursor, export, source, citation and history isolation; last-active-owner protection; agent authority boundaries; migration preservation/retry coverage; independent review and integration of PR #40; and exact-release-candidate validation. The non-owner `/v1/*` gate therefore remains fail-closed. No collaborator access or release enablement is inferred.

The full T4 resource/operation matrix remains incomplete. In particular, do not infer complete acceptance for all Store reads/lists, cross-resource relationships, portable import/authorship reconstruction, legacy knowledge export, encrypted backup/restore, or every owner/non-owner/anonymous/damaged-schema combination from the narrow integrated guards documented above.

This documentation-only refresh ran no local tests, runtime probes, CI dispatch/reruns, or manual keyboard, screen-reader, or device checks. The observed main CI run is not evidence for this branch's eventual HEAD. WCAG 2.2 AA remains the adopted target, not a manual conformance certification. Preserve non-owner `/v1/*` denial, loopback-only networking, and disabled collaborator access until the complete release matrix is implemented and validated on exact final commits.


## T4 security evidence snapshot — post-merge live main, 2026-12-29 21:53 UTC

This snapshot is anchored to the verified `main` HEAD
`9065866e2fa96143fbc3db2e40a66bba3aa4f37d`. The exact-SHA GitHub Actions
`CI` workflow run `52621030752` completed with conclusion
`success` on this commit. This confirms the repository workflow for
this exact tree only; it does not certify controls or resource operations that
remain outside the accepted security evidence below.

The main tree advances beyond the previous T4 snapshot at
`343064a02c9b3c79032c9d94c4a1cc7666641695`. The intervening merged
change PR #3153 adds a client-side CSV export for the latest 30 already-loaded
agent-run metadata records. Its documented scope is limited to six metadata
columns, current UI filters, formula neutralization, and no additional API
request. It does not add or validate server-side authorization, tenant
isolation, run-history access control, or any other T4 security control. No
security acceptance is inferred from this UI feature or its passing CI.

The previously accepted security scope remains narrow and tied to the exact
commits and paths recorded in the earlier snapshots. Do not generalize those
guards to other Store adapters, read/list operations, relationship traversal,
or export/import flows.

Issue #3096 remains the release-eligibility blocker. Outstanding requirements
still include exhaustive role-by-route authorization; next-request revocation
and suspension; cross-tenant ID, search, cursor, export, source, citation, and
history isolation; last-active-owner protection; agent-authority boundaries;
migration preservation and retry behavior; independent review and integration
of PR #40; and exact-release-candidate validation. Non-owner `/v1/*`
access therefore remains fail-closed. Collaborator access remains disabled,
and networking remains loopback-only.

The full T4 resource/operation matrix remains incomplete, including broad
read/list authorization, cross-resource relationships, portable import and
authorship reconstruction, legacy knowledge export, encrypted backup/restore,
and complete owner/non-owner/anonymous/damaged-schema combinations. None is
accepted by this documentation refresh.

This docs-only update ran no local tests, runtime probes, CI dispatch/reruns,
or manual keyboard, screen-reader, or device checks. The successful CI run
belongs to the exact main SHA above, not to this branch's eventual HEAD.
WCAG 2.2 AA remains the adopted target, not a manual conformance
certification. Preserve non-owner `/v1/*` denial, loopback-only
networking, and disabled collaborator access until the complete release
matrix is implemented and validated on exact final commits.


## T4 security evidence snapshot — post-merge current main, 2026-12-29 23:29 UTC

This snapshot is anchored to current `main` HEAD
`daab0976dfe2537abd121734cfb51c5f7387b31e`. The exact-SHA GitHub
Actions push workflow run `52635847167` completed with conclusion
`success` on this commit. This validates the repository workflow for this
exact tree only; it does not establish acceptance of controls or operations
outside the evidence explicitly listed here.

Since the prior snapshot at `9065866e2fa96143fbc3db2e40a66bba3aa4f37d`,
the integrated changes add the following bounded evidence:

- **Memory event-read integrity:** `MemoryStore.list_events()` now invokes
  the same resource-authorship migration-history/registry preflight used by
  event writes. The preflight rejects duplicate migration versions in addition
  to malformed, non-integer, missing, or invalid marker history. Focused
  regressions cover missing/renamed markers, missing migration metadata,
  malformed schema, coerced/non-finite versions, and duplicate versions.
  This supports only the MemoryStore event-read integrity boundary; it is not
  acceptance of all MemoryStore reads, other stores, or the full T4 matrix.
- **Existing-session authorization regressions:** merged PR #3160 adds
  focused tests proving that an already-issued session is denied after
  membership revocation or principal suspension, and that owner read/write
  requests are denied after the corresponding authorization change while
  preserving an active-owner invariant and denied-write immutability. The
  tests also cover stale editor-to-viewer write denial. These are regression
  evidence for the tested cases, not exhaustive route/role/tenant coverage or
  proof that every revocation path is complete.
- **Workflow trigger boundaries:** integrated security tests pin the CI,
  release, and branch-audit workflow event allowlists, reject privileged
  `pull_request_target`/unexpected automatic triggers, and pin CI branch
  filters. This is workflow-configuration regression coverage, not a
  substitute for GitHub-hosted repository policy review.
- **Agent-run JSON export:** the UI export remains a client-side projection of
  already-loaded, filtered metadata onto six explicit fields. It makes no
  additional API request and excludes arguments, results, traces, and session
  identifiers. This feature and its tests do not add server-side
  authorization, tenant isolation, or a new T4 security acceptance.

Issue #3096 remains OPEN / P1 and release-blocking. The complete
role-by-route and resource/operation matrix, next-request revocation and
suspension across all routes, cross-tenant non-observability, last-active-owner
protection across all lifecycle paths, agent-authority boundaries, migration
preservation/retry coverage, independent review and integration of PR #40,
and exact-release-candidate validation remain outstanding. Non-owner
`/v1/*` requests therefore remain fail-closed; collaborator access remains
disabled and networking remains loopback-only.

Do not generalize the evidence above to untested Store adapters, broad
read/list operations, relationship traversal, portable import/authorship
reconstruction, legacy knowledge export, encrypted backup/restore, or every
owner/non-owner/anonymous/damaged-schema combination. T4 remains in progress.

This documentation-only refresh ran no local tests, runtime probes, CI
dispatch/reruns, or manual keyboard, screen-reader, or device checks. The
successful CI run belongs only to the exact main SHA above, not this branch's
eventual HEAD. WCAG 2.2 AA remains the adopted target, not a manual conformance
certification. Preserve the non-owner `/v1/*` denial, loopback-only
networking, and disabled collaborator access until the complete release matrix
is implemented and validated on exact final commits.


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

The live `main` HEAD remains `02b1b8a92d540b5e522216975caeaf1c50785d03`.
Its exact-SHA push workflow run `52647679337` has now completed with
conclusion **SUCCESS**. This is repository workflow evidence for that exact
main tree only. The intervening R958 commit relative to the prior evidence
snapshot is ledger-only; no new application security control or expanded T4
acceptance is inferred.

The narrow T53, T66, and T81 controls and their focused regressions remain
the only additional current-main evidence reconciled in this checkpoint.
Issue #3096 remains OPEN / P1 and release-blocking. The complete T4
role-by-route and resource/operation matrix, cross-tenant non-observability,
all-route revocation/suspension, last-active-owner lifecycle coverage,
agent-authority boundaries, migration preservation/retry, independent PR
#40 review/integration, and exact-release-candidate validation remain
outstanding. Non-owner `/v1/*` access remains fail-closed; collaborator
access remains disabled and networking remains loopback-only.

WCAG 2.2 AA remains the design target. No manual keyboard, screen-reader,
device, or WCAG conformance certification is claimed. No local tests,
runtime probes, penetration tests, CI dispatch/reruns, or deployment checks
were performed in this documentation-only reconciliation. The exact-main
SUCCESS does not validate this PR's new head; the PR requires fresh exact-head
CI after this commit.


## T4 security evidence snapshot — workflow-permission regression integrated, 2026-12-30 01:32 UTC

This checkpoint is anchored to live `main` HEAD
`d2c4fef995ba316d9c2311c550f55a23ac69ce23`. Exact-SHA push CI run
`52654510235` completed with conclusion **SUCCESS** on that commit. This
validates the repository quality workflow for this exact tree only; it is not
blanket security acceptance and does not validate this documentation branch's
eventual HEAD.

Since the previous checkpoint at
`02b1b8a92d540b5e522216975caeaf1c50785d03`, main includes the merged
workflow-permission regression from PR #3165. The added
`tests/test_workflow_permission_security.py` pins exact YAML permission maps
for the CI workflow, branch-inventory workflow, and release workflow, plus
the release validation and publication jobs. It rejects malformed and
non-mapping YAML, duplicate explicit mapping keys, and widened permission
maps in the tested CI/branch-audit jobs. It also verifies that an explicit
YAML key can override an inherited merge-key value without being mistaken
for a duplicate. The exact-head PR CI run
`52648222764` completed **SUCCESS** on source head
`fdea2e21033a504026d804e3603a4d43c7bc44cc`; PR #3165 was subsequently
merged at main commit `d2c4fef995ba316d9c2311c550f55a23ac69ce23`.

This is configuration-regression evidence only. The tests inspect repository
workflow YAML; they do not prove GitHub organization/repository settings,
branch-protection enforcement, secrets policy, permissions granted to every
third-party action, or runtime authorization behavior. No production
workflow permission configuration changed in this PR, and no new Store,
tenant-isolation, route-authorization, or T4 resource/operation control is
accepted by this evidence.

Issue #3096 remains OPEN / P1 and release-blocking. The complete
role-by-route and resource/operation matrix, cross-tenant non-observability,
all-route revocation and suspension, last-active-owner lifecycle coverage,
agent-authority boundaries, migration preservation/retry, independent
review and integration of PR #40, and exact-release-candidate validation
remain outstanding. Non-owner `/v1/*` access remains fail-closed;
collaborator access remains disabled and networking remains loopback-only.

WCAG 2.2 AA remains the design target. Manual keyboard, screen-reader,
device, or WCAG conformance certification is not claimed. This documentation
refresh ran no local tests, runtime probes, penetration tests, CI
dispatch/reruns, or manual accessibility checks. The successful CI run
belongs only to the exact `main` SHA above, not this branch's eventual HEAD.
T4 remains in progress.


## T4 evidence reconciliation after PR #3174 merge — 2026-12-30 01:43 UTC

The current `main` HEAD is `786c7f30807ebd3280bb2407ef5ad197f37e18b7`, created by merge of PR #3174. That PR refreshed the two security evidence documents for the workflow-permission regression already integrated through PR #3165. Exact-SHA push CI run `52656718387` was **IN_PROGRESS** when observed at 01:42 UTC; no SUCCESS is claimed until that exact run completes successfully.

The added evidence remains limited to repository YAML regression assertions: exact permission maps for selected workflows/jobs, malformed/non-mapping YAML rejection, duplicate explicit-key rejection, and valid merge-key override behavior. It does not establish effective GitHub token permissions, organization/repository settings, branch protection, secrets access, third-party action permissions, or runtime authorization.

Issue #3096 remains OPEN / P1 and release-blocking. The complete T4 role-by-route/resource-operation matrix, cross-tenant non-observability, all-route revocation/suspension, last-active-owner lifecycle, agent-authority boundaries, migration preservation/retry, independent PR #40 review/integration, and exact-release-candidate validation remain outstanding. Non-owner `/v1/*` remains fail-closed; collaborator access remains disabled; networking remains loopback-only.

WCAG 2.2 AA remains the design target. No manual keyboard, screen-reader, device, or conformance certification is claimed. This documentation-only reconciliation ran no local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual accessibility checks. T4 remains in progress.


## Current-main evidence refresh — 2026-12-30

The current `main` HEAD is `99116f8a71c363689b591a64c3f0416200ec1709`. Exact-SHA push CI run `52661024799` completed **SUCCESS** for this exact commit. This validates the repository quality workflow on that SHA only; it is not a security certification and does not validate any other branch HEAD.

PR #3178 changed `docs/RELEASE_READINESS.md` and `tests/test_ci_release_readiness_inventory.py` to align release-readiness documentation with the SLSA provenance validation/publication permission scopes and test those documented scopes. No application source path changed. These repository-file assertions do not prove effective GitHub token permissions, organization/repository settings, branch protection, secrets access, or third-party action behavior. No new runtime security control or T4 resource/operation acceptance is inferred.

Issue #3096 remains OPEN / P1. Keep non-owner `/v1/*` access fail-closed, collaborator access disabled, and networking loopback-only. The complete T4 matrix and exact-release-candidate gates remain outstanding. WCAG 2.2 AA remains the design target; manual conformance certification is not claimed. T4 remains in progress.


## Current-main reconciliation after documentation-only PR #3180 — 2026-12-30 02:35 UTC

Observed current `main` HEAD: `e040a63056ea643e08d361ccddf9c81b3fd5126f`.
Compared with the prior checkpoint `99116f8a71c363689b591a64c3f0416200ec1709`,
this is one commit ahead / zero behind and changes only
`docs/FAIL_CLOSED_SECURITY.md` and
`docs/security/T4_CURRENT_MAIN_EVIDENCE_2026-12-29.md` (+20 lines total).
The update is documentation-only; no application source, tests, workflow
configuration, runtime authorization, or Store behavior changed.

The combined commit-status lookup for this exact SHA returned no status
contexts. An exact-SHA Actions conclusion was not confirmed in this check;
do not claim CI success or transfer the prior `52661024799` result from
`99116f8a...` to this commit. No new security control or T4
resource/operation family is accepted by this reconciliation.

Issue #3096 remains OPEN / P1 and release-blocking. Non-owner `/v1/*`
remains fail-closed, collaborator access remains disabled, and networking
remains loopback-only. The complete T4 role-by-route/resource-operation
matrix, cross-tenant non-observability, all-route revocation/suspension,
last-active-owner lifecycle, agent-authority boundaries, migration
preservation/retry, independent PR #40 review/integration, and
exact-release-candidate validation remain outstanding.

WCAG 2.2 AA remains the design target, not manual conformance
certification. No local tests, runtime probes, penetration tests, CI
dispatch/reruns, or manual accessibility checks were performed for this
documentation-only evidence refresh. T4 remains in progress.

## Agent Runtime history reads require intact authorship migration state — 2026-12-30

`AgentRuntimeStore.list_runs()` and `list_events()` must validate the same
workspace-authorship migration history as lifecycle writes before querying
history. A missing `resource_authorship` registry after the v5 workspace
migration is an integrity failure for every principal, including the owner;
it must raise `PermissionError` rather than fall back to unfiltered owner
history. A genuine pre-workspace runtime database with no surviving workspace
identity markers retains its owner-local compatibility path. The focused
regressions distinguish these cases and verify both run and event reads.
This is a narrow Agent Runtime history-read guard, not acceptance of export,
other event families, or the complete T4 resource/operation matrix.

Keep non-owner `/v1/*` fail-closed, loopback-only networking, and collaborator
access disabled. Exact-head CI and independent review are required before
integration; T4 remains in progress.


## Agent Runtime history-read guard integrated — 2026-12-30 04:03 UTC

Current `main` HEAD observed for this checkpoint: `d6162ff3e93dd05ed084cd59ebe8d72e19222943`. It includes merge commit `3f5d02058c0e033bbda7368698d77561f3a7c7f2` for PR #3184, merged at 03:47:12 UTC. The source PR head was `734ab8644db96fabf1b724976d8aac513e378e1a`; its exact-head pull_request quality workflow #52671408395 completed SUCCESS. The current-main push workflow #52675658321 is **IN_PROGRESS** on the exact observed main SHA at 04:03 UTC; do not treat it as a pass until it completes.

The merged slice is limited to Agent Runtime history reads: `list_runs()` and `list_events()` validate the authorship migration/registry before private-scope filtering. A missing post-v5 `resource_authorship` registry fails closed for owner and non-owner; a genuine pre-workspace legacy database retains the narrow owner-local compatibility path. The focused regression and documentation are part of PR #3184. This does not accept other event families, exports/imports, or the complete T4 resource/operation matrix.

Issue #3096 remains OPEN / P1 and release-blocking. Non-owner `/v1/*` remains fail-closed; collaborator access remains disabled; networking remains loopback-only. Outstanding gates still include the complete role-by-route/resource-operation matrix, cross-tenant non-observability, all-route revocation/suspension, last-active-owner lifecycle, agent-authority boundaries, migration preservation/retry, independent review/integration of PR #40, and exact-release-candidate validation.

WCAG 2.2 AA remains the target, not manual conformance certification. This evidence-only refresh ran no local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual accessibility checks. The in-progress main workflow is not a successful result. T4 remains in progress.


## Agent Runtime migration-marker regressions integrated — 2026-12-30 04:18 UTC

Current `main` HEAD observed: `fc66012b0d20c0768a341322ddbc0135caa37507`. PR #3193 merged at 04:17:25 UTC as commit `dfbc569bffae4cc751b0bf9ddb52c012795a158d`. Its source head `191c7671664bdab1d8f29c61ab88fc6c81a6a2fc` passed exact-head pull_request CI run `52677062870` (COMPLETED / SUCCESS). The exact-main push workflow `52677733783` is IN_PROGRESS for the observed `fc66012...` SHA; no current-main CI success is claimed.

PR #3193 adds parameterized Agent Runtime history-read regressions for a missing v5 migration marker and a renamed v5 migration marker while confirming that `resource_authorship` still exists. For both owner and non-owner principals, `list_runs()` and `list_events()` must raise `PermissionError` matching the migration-marker failure. This complements, but does not replace, PR #3184's missing-authorship-registry guard and genuine pre-workspace legacy-compatibility regression. PR #3193 changes tests and the shared task ledger only; it adds no production source control. The accepted evidence is therefore a focused regression boundary for migration-marker integrity, not broader T4 acceptance.

Issue #3096 remains OPEN / P1 and release-blocking. Non-owner `/v1/*` remains fail-closed; collaborator access remains disabled; networking remains loopback-only. The complete role-by-route/resource-operation matrix, cross-tenant non-observability, all-route revocation/suspension, last-active-owner lifecycle, agent-authority boundaries, migration preservation/retry, independent review/integration of PR #40, and exact-release-candidate validation remain outstanding.

WCAG 2.2 AA remains the target, not manual conformance certification. This documentation-only refresh ran no local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual accessibility checks. T4 remains in progress.


## Current-main non-member route-denial evidence — 2026-12-30 06:46 UTC

Current `main` checkpoint: merge commit `3a7c60da2447c3164a80ceff0e559c3109ab4364` for PR #3210. The push workflow for this exact commit, run #52696241483, completed SUCCESS. This is repository CI evidence for that exact commit, not a security certification or validation of any later branch head.

PR #3210 adds `tests/test_workspace_nonmember_route_matrix.py`. It creates an active authenticated principal with no workspace membership, enumerates registered `/v1/*` route/method pairs, and requires HTTP 403 for each. A dedicated probe route additionally verifies that denial occurs before its handler executes. The PR is merged. This closes only the authenticated-nonmember route-denial regression slice; it does not establish cross-tenant non-observability, complete role/resource-operation coverage, all-route revocation or suspension, last-active-owner lifecycle, agent-authority boundaries, or migration preservation/retry.

PR #3201 remains separate partial evidence for member role/status combinations. Its prior exact-head CI result and branch divergence/review limitations are not upgraded by PR #3210. Do not combine the two focused regressions into a claim that the full Issue #3096 matrix is complete.

Issue #3096 remains OPEN / P1 and release-blocking. Non-owner `/v1/*` remains fail-closed; collaborator access remains disabled; networking remains loopback-only. Outstanding gates include cross-tenant non-observability, complete role-by-route/resource-operation coverage, next-request revocation/suspension, last-active-owner lifecycle, agent-authority boundaries, migration preservation/retry, independent review/integration of PR #40, and exact-release-candidate validation.

WCAG 2.2 AA remains the design target, not manual conformance certification. This documentation-only update ran no local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual keyboard, screen-reader, device, or accessibility checks. T4 remains in progress.


## Current-main suspension and last-owner race evidence — 2026-12-30 08:30 UTC

Current `main` HEAD: `e6a0929925fa01d678f35c4b5488f01881684e37`. This checkpoint records two narrowly scoped, merged regressions and their exact-commit CI evidence:

- PR #3225 is integrated at `2c98b9ffd0941587c89dd911ce4a5f46a7957634`. Exact merge-commit push CI run #52709355356 completed **SUCCESS**. Its existing-session regression suspends a previously authenticated member, then requires every registered `/v1/*` route/method to return HTTP 401 before the route handler executes. This covers next-request principal suspension for the exercised route registry; it is not proof of every revocation path or every resource/operation authorization rule.
- PR #3230 is integrated at the current `main` HEAD `e6a0929925fa01d678f35c4b5488f01881684e37`. Exact-head pull-request CI run #52710252009 completed **SUCCESS** for source head `fb4adcb2deb5c6e63a2c9f5e19fa06ffbb299384`; exact merge-commit push CI run #52711668233 completed **SUCCESS** for the merge commit. Its service-level race regression drives two active owners concurrently through `EnrollmentStore.update_membership` attempting to suspend their own memberships. It requires exactly one update and one rejection, with one active owner remaining. The existing raw-SQL trigger race regression remains a separate lower-level check.

These are bounded regression results, not a general security certification. They do not establish the complete role-by-route/resource-operation matrix, cross-tenant non-observability, all revocation and suspension variants, agent-authority boundaries, migration preservation/retry, or exact-release-candidate acceptance.

Issue #3096 remains OPEN / P1 and release-blocking. Keep non-owner `/v1/*` fail-closed, collaborator access disabled, and networking loopback-only until every outstanding release gate is independently satisfied. WCAG 2.2 AA remains the target; no manual conformance certification is claimed. This documentation-only checkpoint ran no local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual accessibility checks. The CI results above belong only to the exact source/merge commits named; the documentation branch requires its own exact-head CI.


## T284 evidence checkpoint integration — 2026-12-30

The documentation checkpoint from T284 was integrated by PR #3232 at `4eeac51dc8b2125fd7d6d86445c304e07cc230f7`. Exact-main push CI run #52714077645 completed **SUCCESS** for that commit. The integrated text records the bounded PR #3225 existing-session suspension route regression and PR #3230 concurrent last-active-owner self-suspension regression, with their exact source/merge-commit CI references. T284 is therefore complete as a documentation/evidence task. This does **not** close Issue #3096 or accept the full T4 matrix: non-owner `/v1/*` remains fail-closed, collaborators remain disabled, and networking remains loopback-only. WCAG 2.2 AA remains a target without manual conformance certification. No additional runtime, penetration, or manual accessibility testing is claimed.

## Current-main non-owner role/status route-denial evidence — 2026-12-30

Current main checkpoint for this evidence: 2986bef10e13ebf53a8c7539278336d94342fb42, which integrated PR #3237. Exact-SHA push CI run #52721333150 completed **SUCCESS** on that commit, including lint, JavaScript syntax, pytest, dependency audit, wheel/source-distribution verification, clean-install smoke tests, and the automated WCAG 2.2 A/AA browser audit. This is automated repository CI evidence for that exact commit only; it is not a security certification, manual WCAG conformance certification, or validation of this documentation branch.

PR #3237 adds seven non-owner role/status combinations to the route-wide /v1/* denial regression: admin/editor/reviewer in suspended and revoked states, plus an active viewer. Each registered route/method must return HTTP 403 before a probe handler executes. The PR is merged and adds test coverage, not a runtime authorization control. Treat this as a bounded expansion of the role/status route matrix; it does not establish every owner/member/non-member/resource-operation or cross-tenant case.

Earlier evidence remains separately scoped: PR #3225 covers next-request denial for an existing suspended-principal session across registered /v1/* routes; PR #3230 covers concurrent owner self-suspension through EnrollmentStore.update_membership, preserving one active owner. These focused regressions are not interchangeable and must not be combined into blanket authorization acceptance.

Issue #3096 remains OPEN / P1 and release-blocking. Keep non-owner /v1/* fail-closed, collaborator access disabled, and networking loopback-only. Remaining gates include exhaustive role-by-route/resource-operation coverage, cross-tenant non-observability (including identifiers, search, cursors, exports, source URLs, citations and histories), all revocation/suspension variants, agent-authority boundaries, migration preservation/retry, independent PR #40 review/integration, and exact-release-candidate validation. WCAG 2.2 AA remains the design target; no manual conformance certification is claimed.

This documentation-only batch ran no local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual accessibility checks. The successful CI result above belongs only to exact main SHA 2986bef10e13ebf53a8c7539278336d94342fb42; this documentation branch requires its own exact-head CI. No source, test, workflow, runtime authorization, or accessibility behavior changed.


## Cross-tenant non-observability acceptance matrix — T288

Cross-tenant isolation is not established by a route returning HTTP 403 alone. Until the
matrix below is implemented, exercised against every relevant adapter, and independently
reviewed, keep non-owner `/v1/*` access fail-closed, collaborator access disabled, and
networking loopback-only.

For each private resource family (documents, chunks, source files, knowledge/claim graphs,
claims, evidence assessments, memory events, agent runs/events, revisions, exports, and
relationship/child records), test two distinct tenants with deliberately distinguishable
sentinel values and identifiers. For each family, cover:

- **Direct identifiers:** get/read/update/delete by another tenant's known ID; denial or
  indistinguishable not-found behavior must not reveal existence, metadata, or mutation.
- **Collection and search:** list, pagination, filters, full-text search, counts, sort order,
  and empty/non-empty result behavior must not expose foreign rows or their existence.
- **Derived references:** parent/child IDs, revisions, source URLs, citations, graph edges,
  relationship endpoints, and history cursors must not resolve to foreign material.
- **Exports and bulk paths:** export, import, batch operations, and generated archives must
  apply the same tenant and private-author scope as direct reads.
- **Mutation preservation:** denied update/delete/create/link operations must leave all
  persisted rows, payloads, relationships, event histories, and audit state unchanged.
- **Identity boundaries:** repeat negative cases for owner, active non-owner, inactive or
  revoked membership, suspended principal, unknown principal, and missing authorship
  metadata where those states are meaningful. A missing principal or authorship record
  is never evidence of ownership.
- **Side effects:** assert that denial happens before parsers, probes, provider calls, or
  other side-effecting handlers execute; record exact status and response-shape expectations.

The test fixture must prove that each sentinel belongs to tenant A and is absent from
tenant B before the request. Include positive same-tenant controls so an isolation fix
cannot pass by disabling all access. Run the matrix against both the HTTP route and the
underlying store/adapter API: route middleware and store-level authorization are separate
boundaries. For search and pagination, assert that foreign sentinels do not affect result
contents, counts, ordering, cursors, or continuation behavior.

Acceptance evidence must identify the exact commit, route/resource-operation pairs,
principal and membership state, expected/observed response, side-effect assertions,
persisted-state comparison, CI run, and independent reviewer. A source-string assertion,
a route-wide 403 test, or a single adapter regression is only a bounded slice and must not
be described as full cross-tenant acceptance.

Current status: this is an acceptance specification, not proof that the matrix has passed.
Issue #3096 remains OPEN/P1 and release-blocking. No collaborator access or remote bind is
authorized by this document. WCAG 2.2 AA remains a target; manual conformance certification
is not claimed.


## T288 execution protocol — deterministic cross-tenant oracle checks

The acceptance matrix above is a specification only. When implementation tests are added, use
this execution protocol so a passing assertion cannot accidentally measure only the outer
HTTP gate:

1. **Fixture proof:** create tenant A and tenant B with separate principals. Seed at least
   two tenant-A records and one tenant-B control in each applicable resource family. Give
   every record a unique sentinel in its title, body, metadata, relationship target, and
   binary payload where supported. Before each negative case, prove the sentinel and ID
   exist in A and are absent from B using a privileged fixture assertion that is not part
   of the request under test.
2. **Operation inventory:** enumerate the actual public route/method pairs and the
   corresponding store/adapter methods. Record unsupported operations as not applicable
   with a reason; do not silently omit them. Exercise direct get, list, search, pagination,
   update, delete, relationship traversal, revision/history, export, import, and bulk
   operations wherever implemented.
3. **Principal inventory:** execute each applicable case as tenant-B owner, active
   non-owner, suspended principal, revoked/inactive membership, unknown principal, and
   missing/invalid authorship metadata. Keep tenant-A owner and same-tenant positive
   controls. Do not treat a role label or membership lookup as a substitute for a real
   principal-state fixture.
4. **Non-observability assertions:** for a foreign identifier, assert the documented
   denial contract consistently (prefer indistinguishable not-found where the API
   contract requires it). Compare status, response schema, error class/message, and
   exposed metadata against a nonexistent-ID control. For list/search, assert that adding
   or removing tenant-A sentinels does not change tenant-B rows, totals, ordering,
   facets, cursor contents, or continuation results. Do not require byte-identical
   timing; instead avoid timing claims unless a separately designed statistical test
   has adequate repetitions and controls.
5. **No-side-effect assertions:** snapshot all relevant rows and relationship edges before
   denied writes. After each denied create/update/delete/link/import operation, compare
   persisted rows, payload hashes, revision/event history, audit rows, and generated
   artifacts. Install parser/handler/provider probes and require zero calls when denial
   is specified to precede those effects.
6. **Dual-boundary execution:** call the HTTP route and the store/adapter method directly
   with equivalent principal and workspace context. A route-level denial does not count
   as store-level coverage. Where the store API has no principal-aware contract, record
   that gap explicitly rather than manufacturing an authorization assertion.
7. **Evidence record:** retain the exact commit SHA, test command, CI run URL and conclusion,
   route and adapter identifiers, resource family, operation, principal state, foreign
   sentinel/ID, nonexistent-ID control, expected and observed response, before/after
   state hashes, probe counts, and reviewer identity. Any missing field makes that cell
   pending, not passed.

A matrix cell is accepted only when its negative case, same-tenant positive control,
non-observability comparison, and side-effect/persistence assertions all pass on the same
tested commit. A later commit requires fresh exact-head CI. A documentation checklist,
source inspection, route-wide denial test, or green run from an earlier SHA cannot close a
cell. Record partial results per cell; never roll them up into a blanket T4 acceptance
claim.

This protocol does not authorize enabling collaborative access. Issue #3096 remains
OPEN/P1; non-owner /v1/* remains fail-closed, collaborators remain disabled, and networking
remains loopback-only. WCAG 2.2 AA remains the target without manual conformance
certification.


## Current-main non-owner role/status route-denial evidence — T286

PR #3237 is integrated on `main` at source/merge checkpoint `2986bef10e13ebf53a8c7539278336d94342fb42`. Exact-SHA push CI run #52721333150 completed **SUCCESS** for that commit. The regression adds seven non-owner role/status combinations (admin, editor, and reviewer in suspended and revoked states, plus an active viewer) across every registered `/v1/*` route/method. Each case expects HTTP 403 before the probe handler executes.

This is bounded route-middleware evidence only. It does not prove direct store/adapter authorization, cross-tenant non-observability, the complete owner/member/resource-operation matrix, or T4 acceptance. Keep the route-wide non-owner gate enabled; collaborators remain disabled and networking remains loopback-only. Issue #3096 remains OPEN/P1 and release-blocking.

The cited CI result belongs only to the exact source commit above. This documentation branch has not yet received exact-head CI or independent review. No local tests, runtime probes, penetration tests, CI dispatch/reruns, or manual WCAG checks were performed for this docs-only checkpoint. WCAG 2.2 AA remains the target, not manual conformance certification.


## T292 — existing-session revocation and suspension evidence boundary

The companion acceptance tracker defines the required pre-transition credential, state-transition, route/service, cache, race, and no-side-effect matrix for revocation, suspension, and role downgrade. This is a specification, not a claim that the full matrix has passed. Existing-session evidence must use credentials issued before the mutation and must cover the first protected request after the mutation; newly issued credentials alone are insufficient. Keep the non-owner `/v1/*` gate fail-closed, collaborators disabled, and networking loopback-only until every applicable route and service/store boundary has exact-commit evidence. Issue #3096 remains OPEN/P1. WCAG 2.2 AA remains the target without manual conformance certification.


## T4 acceptance-gate status crosswalk — 2026-12-30

The acceptance protocols are deliberately separated from implementation evidence. Use `docs/ISSUE_3096_ACCEPTANCE_GATES.md` as the execution specification and this section as the security-documentation index. A protocol being written or marked complete as a documentation task does not mean its gate has passed.

| Gate | Specification / bounded evidence | Acceptance status |
| --- | --- | --- |
| Agent authority | T290 defines HTTP, service, job, tool, event, import/restore entry points, delegation limits, attribution and no-side-effect oracles. | OPEN. No complete implementation matrix or runtime acceptance is claimed. |
| Migration preservation and retry | T291 defines legacy/populated fixtures, semantic and binary preservation, durable-boundary fault injection, idempotent retry, backup integrity and restore controls. | OPEN. No migration fault-injection suite or restore exercise is claimed. |
| Existing-session revocation / suspension / downgrade | T292 defines pre-transition credentials, next-request behavior, route/service inventory, cache refresh, race linearization and denied-write side-effect checks. | OPEN. Bounded route regressions elsewhere in this document do not satisfy the complete route-and-store matrix. |
| Cross-tenant non-observability | T288 defines resource/operation coverage, direct and derived identifiers, search/cursors/exports, dual HTTP/store boundaries and persistence oracles. | OPEN. Specification is not passing cross-tenant evidence. |
| Role/status and non-member route denial | Merged PRs #3210, #3225 and #3237 provide bounded route-middleware regressions on their named commits. | PARTIAL. They do not establish direct store authorization, all resource operations, or cross-tenant non-observability. |
| WCAG 2.2 AA | Automated browser audits run in qualifying CI workflows. | TARGET ONLY. No manual conformance certification is claimed; manual checks remain deferred. |

### Evidence discipline

- Every accepted matrix cell must identify the exact tested commit and exact-head CI result, its route and service/store boundary, principal and membership state, positive control, expected/observed result, and no-side-effect/persistence oracle where applicable.
- A documentation protocol, source inspection, route-only denial, green CI from a predecessor SHA, or a neighboring test does not close another gate.
- Preserve each gate as OPEN or PARTIAL until its own applicable cells pass and receive independent review. Do not roll bounded regressions into blanket T4 acceptance.
- Issue #3096 remains OPEN/P1 and release-blocking. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. This crosswalk authorizes no access expansion, deployment, or release.

This is a documentation-only status index. It adds no implementation or test evidence and does not change the acceptance criteria in the companion tracker.


## Post-PR #3272 current-main evidence checkpoint — 2026-12-30 14:07 UTC

The current default-branch checkpoint for this refresh is `0cf2fc1b6001b378d2077c38aba9a8c5d5725eac`. It includes PR #3272, which reconciles the narrow T80 migration-ledger/authorship-history denial evidence. The exact-SHA push workflow run #52766367926 completed **SUCCESS** for this commit. This establishes repository CI for that exact main commit and the named narrow regression only; it does not establish complete Store-adapter coverage, migration preservation/retry acceptance, cross-tenant isolation, or T4 completion.

Agent 3 documentation PRs #3257 (`agent-3/t4-revocation-cross-tenant-evidence-20261230-1211`) and #3258 (`agent-3/issue-3096-post-3254-evidence-20261230`) were subsequently **closed without merge**. Their proposed documentation changes are not part of `main` and must not be cited as integrated evidence. This checkpoint supersedes their open/pending disposition in earlier integration snapshots; it does not imply that their content was accepted or that any underlying gate passed.

Issue #3096 remains OPEN/P1 and release-blocking. The Agent-authority, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and full role/status/resource-operation gates remain OPEN or PARTIAL as specified above. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. WCAG 2.2 AA remains the target; manual verification is deferred and no conformance certification is claimed.

This is a documentation/evidence reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, or manual WCAG checks were performed for this branch. The successful CI run belongs only to exact main SHA `0cf2fc1b6001b378d2077c38aba9a8c5d5725eac`; this documentation branch requires its own exact-head CI. No access expansion, merge, deployment, tag, or release is authorized.


## Post-PR #3273 current-main evidence checkpoint — 2026-12-30 14:23 UTC

The current default-branch checkpoint is `d6e96f3df80e35ea1cac746d272f390f7967587b`. PR #3273 merged at this exact commit and changes only `BOARD.md` (one insertion); it is an integration-ledger update, not new application, test, or security evidence. Exact-SHA push CI run #52769156159 completed **SUCCESS** for this commit. This validates the repository quality workflow on this exact main SHA only; it does not close any T4 acceptance gate.

The previous security evidence checkpoint at `0cf2fc1b6001b378d2077c38aba9a8c5d5725eac` remains the commit containing PR #3272 and its narrow T80 migration-ledger/authorship-history denial evidence. PR #3273 adds no runtime control and does not expand that evidence. PRs #3257 and #3258 remain closed unmerged; their proposed documentation is not integrated evidence.

Issue #3096 remains OPEN/P1 and release-blocking. Agent authority, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and full role/status/resource-operation acceptance remain OPEN or PARTIAL. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. WCAG 2.2 AA remains the target; manual verification is deferred and no conformance certification is claimed.

This is a static documentation/evidence reconciliation. No local tests, runtime or penetration probes, CI dispatch/reruns, or manual WCAG checks were performed for this branch. The successful CI run belongs only to exact main SHA `d6e96f3df80e35ea1cac746d272f390f7967587b`; this documentation branch requires its own exact-head CI. No access expansion, merge, deployment, tag, or release is authorized.


## Post-R991 / PR #3277 current-main evidence checkpoint — 2026-12-30 15:12 UTC

The live default-branch HEAD for this checkpoint is `32afdfc5c16226626f78d8e166bae11fed3c6a23` (PR #3277, an Agent 2 board/CI-ownership ledger update; its parent is `f0a0af38ad164e7e8e909e46c1bc227b698568c4`). The preceding R991 ledger records that PR #3276 and PR #3270 merged before that parent commit, and that exact-main push CI run #52774727992 completed SUCCESS on parent SHA `f0a0af38ad164e7e8e909e46c1bc227b698568c4`. Do not transfer that CI result to the newer board-only HEAD `32afdfc5c16226626f78d8e166bae11fed3c6a23`; exact-head CI for this checkpoint was not independently verified at authoring time.

PR #3277 changes the integration ledger only and contributes no new application behavior, security-control implementation, or acceptance evidence. The latest integrated security evidence remains limited to the previously recorded narrow T80 malformed authorship migration-history denial slice. No broader Store-adapter, export/import, migration preservation/retry, cross-tenant isolation, agent-authority, or complete existing-session revocation acceptance is inferred from these merges or the board-only update.

Issue #3096 remains OPEN/P1 and release-blocking. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. Agent authority, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and full role/status/resource-operation acceptance remain OPEN or PARTIAL. WCAG 2.2 AA remains the target; manual verification is deferred and no conformance certification is claimed.

This is a static documentation/evidence reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, or manual WCAG checks were performed. The successful CI run cited above belongs only to exact parent SHA `f0a0af38ad164e7e8e909e46c1bc227b698568c4`; this documentation branch and current main HEAD require their own exact-head validation. No access expansion, merge, deployment, tag, or release is authorized.


## Post-PR #3279 exact-main evidence checkpoint — 2026-12-30 15:25 UTC (T298)

The current `main` checkpoint is merge commit `76e289fedc57e9fbaca196d76b6e200ee0ecd29b` for PR #3279. Exact-SHA push CI run #52780373771 completed **SUCCESS** on this commit. This is repository CI evidence for this exact main tree; it is not security acceptance, a manual WCAG certification, or evidence for any other SHA.

PR #3279 is a documentation/evidence refresh following PR #3277. Its scope is limited to `BOARD.md`, `docs/FAIL_CLOSED_SECURITY.md`, and `docs/ISSUE_3096_ACCEPTANCE_GATES.md`; it adds no application authorization implementation or new runtime/test security evidence. The successful exact-main CI result must not be promoted into passing evidence for Store adapters, export/import, migration preservation/retry, cross-tenant isolation, agent authority, or complete existing-session revocation/suspension/downgrade.

Issue #3096 remains OPEN/P1 and release-blocking. T4 remains OPEN/PARTIAL. Keep non-owner `/v1/*` fail-closed, collaborator access disabled, and networking loopback-only. WCAG 2.2 AA remains the approved target; no manual conformance certification is claimed.

This is a static documentation/evidence reconciliation. No local tests, runtime or penetration probes, CI dispatch/reruns, or manual WCAG checks were performed for this branch. The cited CI run belongs only to exact main SHA `76e289fedc57e9fbaca196d76b6e200ee0ecd29b`. No access expansion, merge, deployment, tag, or release is authorized.

## Post-PR #3283 current-main T4 evidence checkpoint — 2026-12-30 15:44 UTC (T299)

The current `main` checkpoint is `d749b0ea7698d92bda37053ea02de9175c20f3dd`, produced by PR #3283. Exact-SHA push CI run #52783155282 completed **SUCCESS** on this exact commit. This confirms repository CI for this main tree only; it does not add security-control evidence, establish exact-head CI for PR #3285, or close any T4 gate.

PR #3283 is a documentation/evidence reconciliation and contributes no new runtime security evidence. The integrated evidence remains limited to the narrow malformed authorship migration-history denial slice and previously documented bounded route-middleware regressions. No passing evidence is inferred for untested store adapters, cross-tenant non-observability, complete existing-session revocation/suspension/downgrade, migration preservation/retry, agent-authority enforcement, or the full role/status/resource-operation matrix.

Issue #3096 remains OPEN/P1 and release-blocking. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. Agent authority, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and full role/status/resource-operation acceptance remain OPEN or PARTIAL. WCAG 2.2 AA remains the target; no manual conformance certification is claimed.

This is a static documentation/evidence reconciliation. No local tests, runtime or penetration probes, CI dispatch/reruns, or manual WCAG checks were performed. The cited CI run belongs only to exact main SHA `d749b0ea7698d92bda37053ea02de9175c20f3dd`; PR #3285 requires its own exact-head validation and independent review. No access expansion, merge, deployment, tag, or release is authorized.


## Post-PR #3285 merged-main security evidence checkpoint — 2026-12-30 16:09 UTC (T301)

The live default-branch HEAD is merge commit `aaec598ccf64db6c68e8e8bb316b37fbe2c10fa7`, which confirms PR #3285 is merged. This corrects the prior T299 checkpoint's stale statement that PR #3285 still required exact-head validation and independent review. The merge confirms integration of the documentation/evidence reconciliation only; it does not create new runtime authorization evidence, close a T4 gate, or establish a CI result for this new main SHA. Exact-main CI for `aaec598ccf64db6c68e8e8bb316b37fbe2c10fa7` was not independently verified in this checkpoint.

PR #3288 (T300), the separate WCAG 2.2 A/AA criterion inventory, remains OPEN / Draft on `agent-3/wcag-aa-coverage-map-20261230` at HEAD `0822132e92f3e7b38f2f5ffa5d27976975f71c4d` as last observed. It is 3 commits ahead / 2 behind the then-current main, GitHub reports `mergeable=false`, and no exact-head pull_request CI or formal review was present. Its proposed inventory is not yet integrated into main and must not be treated as accepted evidence. No changes were made to that owner-held branch.

Issue #3096 remains OPEN/P1 and release-blocking. T4 remains OPEN/PARTIAL: agent authority, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and complete role/status/resource-operation coverage remain OPEN or PARTIAL. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. WCAG 2.2 AA remains the target; manual verification is deferred and no conformance certification is claimed.

This checkpoint is documentation-only. No local tests, runtime or penetration probes, CI dispatch/reruns, manual WCAG checks, access expansion, merge, deployment, tag, or release were performed. CI status must be verified against the exact commit being evaluated; no result is inferred from a predecessor SHA.


## Post-PR #3286 / R998 exact-main security evidence checkpoint — 2026-12-30 16:58 UTC (T302)

The current `main` HEAD is `4d7fbfaa6e56e3f552dd4fd734153604b59cd0a1`. Agent 4's R998 live integration audit records exact-head push CI run #52791554060 as COMPLETED / SUCCESS (`quality`) for this exact SHA. This is repository quality-CI evidence only; it is not a security acceptance run, runtime probe, or WCAG conformance certification.

PR #3286 (Agent 2 / R996) is merged and changes the integration ledger only. It adds no application authorization implementation or security acceptance evidence. PR #3288, the Agent 3 WCAG 2.2 A/AA criterion inventory, is CLOSED with `merged_at=null`; its proposed `docs/ACCESSIBILITY.md` inventory is not integrated evidence on `main`. Do not infer criterion coverage, audit completion, or conformance from that closed proposal. The earlier merged PR #3285 remains a documentation/evidence reconciliation only.

Issue #3096 remains OPEN/P1 and release-blocking. T4 remains OPEN/PARTIAL: agent-authority enforcement, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and complete role/status/resource-operation acceptance remain OPEN or PARTIAL. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. WCAG 2.2 AA remains the target; manual verification is deferred and no conformance certification is claimed.

This T302 update is documentation-only. No local tests, runtime or penetration probes, CI dispatch/reruns, manual WCAG checks, access expansion, foreign-branch edits, merge, deployment, tag, or release were performed. CI run #52791554060 applies only to exact main SHA `4d7fbfaa6e56e3f552dd4fd734153604b59cd0a1`; no result is inferred for another SHA. No T4 gate is closed by this checkpoint.


## Superseding current-main checkpoint — 2026-12-30 16:59 UTC

A subsequent live compare shows that `main` advanced one commit beyond the R998 checkpoint: current main is `41625a762fb593ac51ca3aa7854f93637ebb8024`, with the sole intervening change limited to `BOARD.md`. That board-only commit contributes no application behavior or security acceptance evidence. Exact-main push workflow run #52797086934 for `41625a762fb593ac51ca3aa7854` is currently **IN_PROGRESS**; do not reuse the prior SUCCESS from `4d7fbfaa6e56e3f552dd4fd734153604b59cd0a1` as validation for this newer SHA. The branch's documentation conclusions remain unchanged: Issue #3096 OPEN/P1, T4 OPEN/PARTIAL, non-owner `/v1/*` fail-closed, collaborators disabled, networking loopback-only, and WCAG 2.2 AA target only with no manual certification. No new security acceptance is inferred from the board-only advancement.


## Post-PR #3294 exact-main security evidence checkpoint — 2026-12-30 17:36 UTC (T303)

The current `main` HEAD is `a55e85b8d49ff26d9f2d7b27b96de06422f0e544`. PR #3294 is merged and contributes a documentation-only security evidence reconciliation; it does not add application authorization behavior or new runtime security acceptance evidence. Exact-main push CI run #52800008688 completed **SUCCESS** for this exact SHA. This confirms repository CI only, not security acceptance, penetration-test coverage, or WCAG conformance.

The preceding T302 checkpoint is superseded for current-main identity and CI status. Its evidence boundaries remain valid: Issue #3096 is OPEN/P1 and release-blocking; T4 remains OPEN/PARTIAL; non-owner `/v1/*` remains fail-closed, collaborators remain disabled, and networking remains loopback-only. Agent-authority enforcement, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and complete role/status/resource-operation acceptance remain OPEN or PARTIAL. WCAG 2.2 AA remains the target; manual verification is deferred and no conformance certification is claimed.

PR #3294's merge and exact-main CI do not close any T4 gate or establish evidence for a different commit. This checkpoint is static documentation/evidence reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, manual WCAG checks, access expansion, foreign-branch edits, merge, deployment, tag, or release were performed.


## Superseding T304 current-main checkpoint — 2026-12-30 17:50 UTC

PR #3299 merged at commit `a021ba0bb809b87d7f892701a6e7cedcce8200e2`, which is the current `main` HEAD for this checkpoint. Exact-SHA push workflow run #52805676835 completed **SUCCESS** for that exact commit. This validates repository CI for this exact tree only; it is not runtime security acceptance, penetration-test evidence, or WCAG conformance.

T304's earlier correction remains in force: `4b9c42ec6f324d9b5cf9be296dc8ba61c7fe97ac` was a `BOARD.md` blob SHA, not a commit SHA. The authoritative prior-main checkpoint was `a55e85b8d49ff26d9f2d7b27b96de06422f0e544` with exact-main CI #52800008688 SUCCESS. This new checkpoint supersedes that prior-main identity with `a021ba0bb809b87d7f892701a6e7cedcce8200e2` and run #52805676835; CI results are not transferable between SHAs.

PR #3298's previous head `769ca2f34539e4796de2f02c04810611d9e23bca` was 6 commits ahead / 1 behind the then-current main after PR #3299 merged. This T304 branch update incorporates the current main as first parent and preserves the corrected evidence checkpoint. The updated PR head requires its own exact-head CI. The earlier mechanical review applies only to the old head and is not an independent human approval. Codex review could not complete because the configured usage limit was reached; no independent review is claimed.

Issue #3096 remains OPEN/P1 and release-blocking; T4 remains OPEN/PARTIAL. Agent-authority enforcement, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and complete role/status/resource-operation acceptance remain OPEN or PARTIAL. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. WCAG 2.2 AA remains the target; manual verification is deferred and no conformance certification is claimed.

Documentation and task-ledger reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, manual WCAG checks, access expansion, merge, deployment, tag, or release were performed. This checkpoint closes no security or accessibility acceptance gate.


## Superseding post-PR #3298 / R999 current-main checkpoint — 2026-12-30 18:15 UTC (T305)

PR #3298 merged at commit `93499a9377f274a275aca095ce2757690cb075b9`. A subsequent one-commit advance on `main` is `db671893b953ae505cb111859199b1797df3ff94`, the R999 / PR #3297 integration-ledger update, which changes only `BOARD.md` and contributes no application behavior or security acceptance evidence. Exact-SHA push CI run #52808445249 completed **SUCCESS** for `db671893b953ae505cb111859199b1797df3ff94`. This is repository CI evidence for that exact main tree only; it is not runtime security acceptance, penetration-test evidence, or WCAG conformance, and it must not be transferred to another SHA.

The preceding T304 security-documentation checkpoint was integrated by PR #3298. PR #3297 is board-only and adds no security-control evidence. The current evidence boundary therefore remains unchanged: Issue #3096 is OPEN/P1 and release-blocking; T4 remains OPEN/PARTIAL; agent-authority enforcement, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and complete role/status/resource-operation acceptance remain OPEN or PARTIAL. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. WCAG 2.2 AA remains the target; manual verification is deferred and no conformance certification is claimed.

This is static documentation/evidence reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, manual WCAG checks, access expansion, foreign-branch edits, merge, deployment, tag, or release were performed. This checkpoint closes no security or accessibility acceptance gate. The successful CI run applies only to exact main SHA `db671893b953ae505cb111859199b1797df3ff94`; the new documentation branch requires its own exact-head CI and independent review.


## Superseding post-PR #3302 exact-main checkpoint — 2026-12-30 19:20 UTC (T306)

PR #3302 advanced `main` to exact commit `9190416ce852e28c00c812b086270b86342569cd`. Its changes refresh the security and Issue #3096 evidence documents after PR #3298 and record T305; this commit adds no new runtime security control or acceptance evidence. Exact-SHA push CI run #52813936219 completed **SUCCESS** for this exact main commit. This establishes repository CI success for this tree only, not runtime security acceptance, penetration-test evidence, or WCAG conformance. CI evidence must not be transferred to another SHA.

The evidence boundary is unchanged: Issue #3096 remains OPEN/P1 and release-blocking; T4 remains OPEN/PARTIAL. Agent-authority enforcement, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and complete role/status/resource-operation acceptance remain OPEN or PARTIAL. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. WCAG 2.2 AA remains the target; manual verification is deferred and no conformance certification is claimed.

This is documentation/evidence reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, manual WCAG checks, access expansion, foreign-branch edits, merge, deployment, tag, or release were performed. This checkpoint closes no security or accessibility acceptance gate. The successful run applies only to exact main SHA `9190416ce852e28c00c812b086270b86342569cd`; this branch requires its own exact-head CI and independent review.


## Superseding post-PR #3304 exact-main checkpoint — 2026-12-30 19:41 UTC (T307)

PR #3304 (T306) is confirmed merged. The resulting current `main` merge commit is `c87ea337a45630e03dbe75b166b7e14cb82b4ae2`. Exact-SHA push CI run #52824717660 completed **SUCCESS** for this exact commit. This is repository CI evidence for this exact tree only; it does not establish runtime security acceptance, penetration-test evidence, or WCAG conformance, and it must not be transferred to another SHA.

The merge integrates only the documentation/evidence reconciliation and BOARD checkpoint from T306. It adds no runtime security control and closes no T4 acceptance gate. Issue #3096 remains OPEN/P1 and release-blocking; T4 remains OPEN/PARTIAL. Agent-authority enforcement, migration preservation/retry, complete existing-session revocation/suspension/downgrade, cross-tenant non-observability, and complete role/status/resource-operation acceptance remain OPEN or PARTIAL. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. WCAG 2.2 AA remains the target; manual verification is deferred and no conformance certification is claimed.

This is static documentation/evidence reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, manual WCAG checks, access expansion, foreign-branch edits, merge, deployment, tag, or release were performed in this batch. The successful run applies only to exact main SHA `c87ea337a45630e03dbe75b166b7e14cb82b4ae2`.

## Superseding post-PR #3306 exact-main security evidence checkpoint — 2026-12-30 20:07 UTC (T308)

PR #3306 (T307) is merged. The current `main` HEAD is merge commit `f42ed1ecab3d17e7b1d8f46ed12963306179fa65`, whose first parent is the previously documented PR #3304 merge commit `c87ea337a45630e03dbe75b166b7e14cb82b4ae2`. Exact-SHA push CI run #52827382532 completed **SUCCESS** for `f42ed1ecab3d17e7b1d8f46ed12963306179fa65`. This is repository quality-CI evidence for this exact main tree only; it is not runtime security acceptance, penetration-test evidence, or WCAG conformance, and it must not be transferred to another SHA.

PR #3306 integrated only the Agent 3 documentation/evidence reconciliation and task ledger. It adds no runtime authorization implementation or new security acceptance evidence. The prior post-PR #3304 checkpoint remains valid as historical evidence, but this paragraph supersedes its current-main identity and CI status.

**Release status is unchanged:** Issue #3096 remains OPEN/P1 and T4 remains OPEN/PARTIAL. Exhaustive role/status/resource-operation coverage, cross-tenant non-observability, existing-session revocation/suspension/downgrade, last-owner protection, agent-authority enforcement, and migration preservation/retry remain open or partial. Non-owner `/v1/*` remains fail-closed; collaborators remain disabled; networking remains loopback-only. WCAG 2.2 AA remains the target, manual verification is deferred, and no conformance certification is claimed.

This is static documentation/evidence reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, or manual WCAG checks were performed for this branch. The cited CI run applies only to exact main SHA `f42ed1ecab3d17e7b1d8f46ed12963306179fa65`. No access expansion, foreign-branch edits, merge, deployment, tag, or release is authorized.


## Superseding current-main security evidence checkpoint — 2026-12-30 20:33 UTC (T309)

The current default-branch HEAD is `b27ba87bea9a335ca2fed2df6e01c06e1783b587`. Relative to the T308 checkpoint at `f42ed1ecab3d17e7b1d8f46ed12963306179fa65`, the two intervening commits modify only `BOARD.md`, `docs/FAIL_CLOSED_SECURITY.md`, and `docs/ISSUE_3096_ACCEPTANCE_GATES.md`; no application/runtime paths changed in that comparison. Exact-SHA push CI run #52832614117 completed **SUCCESS** for `b27ba87bea9a335ca2fed2df6e01c06e1783b587`. This is repository CI evidence for that exact tree only. It is not runtime security acceptance, penetration-test evidence, or WCAG conformance, and must not be transferred to another SHA.

This checkpoint supersedes T308's current-main identity and CI reference. The intervening commits are documentation/task-ledger changes and add no runtime authorization control or new security acceptance evidence. No security gate is closed by this refresh.

**Release status is unchanged:** Issue #3096 remains OPEN/P1 and T4 remains OPEN/PARTIAL. Exhaustive role/status/resource-operation coverage, cross-tenant non-observability, existing-session revocation/suspension/downgrade, last-owner protection, agent-authority enforcement, and migration preservation/retry remain open or partial. Non-owner `/v1/*` remains fail-closed; collaborators remain disabled; networking remains loopback-only. WCAG 2.2 AA remains the target, manual verification is deferred, and no conformance certification is claimed.

This is static documentation/evidence reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, or manual WCAG checks were performed. The cited CI run applies only to exact main SHA `b27ba87bea9a335ca2fed2df6e01c06e1783b587`; this new branch requires its own exact-head CI and independent review. No access expansion, foreign-branch edits, merge, deployment, tag, or release is authorized.


## Superseding latest-main security evidence checkpoint — 2026-12-30 20:54 UTC (T309)

The current default-branch HEAD is `82e19fc6156dc1f61eb1e15db26aebb418bb0191`. Its only commit since the T309 checkpoint at `b27ba87bea9a335ca2fed2df6e01c06e1783b587` is R1007 / PR #3311, which changes `BOARD.md` only; it adds no application/runtime behavior or security acceptance evidence. Exact-SHA push CI run #52837803550 was observed **IN_PROGRESS** for `82e19fc6156dc1f61eb1e15db26aebb418bb0191` at this checkpoint. Do not infer success until that exact run completes, and do not transfer its result to any other SHA.

This supersedes the prior T309 current-main identity and exact-main CI reference. The documentation branch remains documentation/task-ledger only and adds no runtime authorization control. No security gate is closed by this refresh.

**Release status is unchanged:** Issue #3096 remains OPEN/P1 and T4 remains OPEN/PARTIAL. Exhaustive role/status/resource-operation coverage, cross-tenant non-observability, existing-session revocation/suspension/downgrade, last-owner protection, agent-authority enforcement, and migration preservation/retry remain open or partial. Non-owner `/v1/*` remains fail-closed; collaborators remain disabled; networking remains loopback-only. WCAG 2.2 AA remains the target, manual verification is deferred, and no conformance certification is claimed.

This is static documentation/evidence reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, or manual WCAG checks were performed. The cited CI run applies only to exact main SHA `82e19fc6156dc1f61eb1e15db26aebb418bb0191` and was still running when observed. The updated PR head requires its own exact-head CI and independent review. No access expansion, foreign-branch edits, merge, deployment, tag, or release is authorized.
