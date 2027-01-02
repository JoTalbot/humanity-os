# Issue #3096 — collaborative workspace 0.3 release-eligibility gates

**Triage snapshot:** 2026-12-30 11:35 UTC  
**Issue:** [#3096 — 0.3 collaborative workspace: remaining release-eligibility work](https://github.com/JoTalbot/humanity-os/issues/3096)  
**Disposition:** OPEN — release-eligibility tracker; foundations are not equivalent to release authorization.

## User-visible summary

The repository's 0.3 architecture explicitly keeps non-owner `/v1/*` data access denied until the full collaborative authorization and data-isolation matrix passes. The current implementation includes identity, workspace, membership, capability, owner-scoped data, invitation, membership-administration, and UI foundations, but the 0.3c and 0.3e slices are not release-enabled / remain in validation. Keep the fail-closed boundary in place.

Issue #3096 is consistent with the current architecture contract in `docs/COLLABORATIVE_WORKSPACES.md` (especially sections 2, 4, 6, 8–11 and 13). This triage records the acceptance evidence needed; it does not assert that the checks have passed.

## Release-eligibility matrix

| Gate | Required evidence | Triage status / acceptance notes |
|---|---|---|
| Complete API role matrix | Exercise every `/v1/*` endpoint as Owner, Admin, Editor, Reviewer, Viewer, non-member, suspended member, and revoked member. Cover reads and mutations, including search, pagination, exports, attachments, citations, history, and agent/tool paths. | OPEN. A route inventory plus parameterized negative tests should demonstrate deny-by-default behavior, not merely representative endpoint coverage. |
| Immediate suspension/revocation | With an already-issued session, prove that suspension and revocation deny the next request, with no data disclosure or side effect. | OPEN. Membership/status must be resolved on each request; session existence or a stale workspace selection must not preserve access. |
| Cross-tenant non-oracle behavior | Test foreign resource IDs, search terms, pagination cursors, exports, source URLs, citation IDs, and history references across all relevant endpoints. | OPEN. Assertions must cover response shape/status and absence of leaked metadata, not only empty result lists. |
| Last active owner invariant | Attempt removal and demotion of the last active owner, including concurrent membership mutations; prove atomic rejection or atomic ownership transfer. | OPEN. Must preserve at least one active owner under transaction races. |
| Agent authority boundary | Verify agents cannot grant membership, elevate roles, grant approval authority, or cross workspace boundaries, including indirect tool/service paths. | OPEN. Human authority and attributable approval remain mandatory. |
| Migration compatibility | Test fresh DB, populated 0.1 DB, interrupted migration, retry, and preservation of IDs, content, provenance, revisions, and history. | OPEN. Failed migration must leave the installation recoverable; migration must be idempotent and backed by a verified pre-migration copy. |
| PR #40 integration | Confirm PR #40 is merged only after exact-head CI and independent review; re-check its current status rather than relying on historical CI snapshots. | **IMPLEMENTATION INTEGRATED**: PR #40 is merged. The implementation gate is satisfied; authorization, isolation, migration, and exact-release-candidate gates remain independently OPEN. |
| Release-candidate validation | Run the release workflow against the exact candidate tag commit and verify all validation and publication steps required by `docs/RELEASE_PROCESS.md`. | OPEN. A prior main/PR CI pass does not validate a later tag SHA. |
| Non-owner access enablement | Explicit, reviewed decision only after every preceding authorization and isolation gate passes. | BLOCKED by design. Keep the non-owner `/v1/*` gate fail-closed until complete acceptance. |

## Current-main evidence checkpoint — 2026-12-30 11:35 UTC

Observed current `main` HEAD: `92135e80a5986b4469e7848b10ec4277ffd97109`. Exact-SHA push quality workflow `52741063837` completed **SUCCESS** for that commit. This validates repository CI on that exact tree only; it is not a security certification and does not validate a different branch or release tag.

Integrated, bounded evidence relevant to Issue #3096:

- **Authenticated non-member route denial (PR #3210):** every registered `/v1/*` route/method is exercised for an authenticated principal without workspace membership; requests must return 403 before a probe handler executes. This closes the authenticated-nonmember route-denial slice only.
- **Next-request principal suspension (PR #3225):** the merged regression exercises a previously issued session after principal suspension across registered `/v1/*` routes and requires denial before handler execution. Exact merge-commit push CI #52709355356 completed SUCCESS for `2c98b9ffd0941587c89dd911ce4a5f46a7957634`.
- **Last-active-owner concurrency (PR #3230):** the enrollment-store regression races two active owners attempting to suspend their own memberships and requires exactly one transition to succeed while one active owner remains. Exact source-head CI #52710252009 and exact merge-commit push CI #52711668233 completed SUCCESS; merge commit `e6a0929925fa01d678f35c4b5488f01881684e37`.
- **Non-owner role/status route matrix (PR #3237):** adds the seven missing combinations (Admin/Editor/Reviewer suspended or revoked, plus Viewer active) across registered `/v1/*` routes, with 403 before probe execution. The integrated exact-SHA evidence is push CI #52721333150 SUCCESS on `2986bef10e13ebf53a8c7539278336d94342fb42`.
- **Agent Runtime migration-marker storage class (PR #3215):** the merged guard rejects non-integer SQLite migration-version storage classes before history reads; focused REAL/BLOB regressions cover owner and unknown principals. Exact source-head CI #52699894657 and exact merge-commit push CI #52700513451 completed SUCCESS. This is one Agent Runtime history-read integrity slice, not acceptance of other stores or migration workflows.

The remaining complete API role-by-route/resource-operation matrix is **OPEN**. Cross-tenant non-observability across direct IDs, search, cursors, exports, source URLs, citations, and history remains outstanding. Revocation coverage for every existing-session route, all last-owner lifecycle paths/races, agent-authority boundaries, fresh/populated/interrupted/retried migration preservation, and exact-release-candidate validation also remain outstanding. Cross-tenant acceptance documents and protocol proposals are specifications only unless their implementation tests are separately integrated and validated.

Keep non-owner `/v1/*` fail-closed, collaborator access disabled, and networking loopback-only. Issue #3096 remains OPEN/P1; no partial route matrix or green CI run authorizes collaborative access.

This is a static evidence reconciliation. No local tests, runtime probes, penetration tests, CI dispatch/reruns, merges, deployments, tags, release actions, or manual accessibility checks were performed in this batch. WCAG 2.2 AA remains the design target, not manual conformance certification.

## Binding product and scope constraints

The owner-approved decisions in `docs/COLLABORATIVE_WORKSPACES.md` remain binding:

- Invitations are owner-created, single-use, and expiring; public self-registration is disabled.
- Reviewer authority is explicitly granted; the Reviewer role alone does not imply approval or destructive authority.
- Personal-private resources remain author-private by default. Owners/admins do not gain implicit inspection access.
- Remote hosting, federation, public publishing, public registration, MFA, and account recovery are outside 0.3 as currently scoped; recovery/MFA and remote deployment require separate design decisions.
- The current loopback-only / non-owner fail-closed boundary is not relaxed by UI completion or the existence of membership APIs.

## Release-readiness interpretation

`docs/RELEASE_READINESS.md` distinguishes the published 0.2.0 baseline from unreleased 0.3 foundations. Its CI contract requires exact-HEAD evidence; queued, cancelled, or predecessor-SHA runs are not passes. Its owner decisions explicitly defer manual WCAG verification, real-world OCR evaluation, clean-machine restore/crash-recovery exercise, and independent security review as release gates. This triage does not reinstate those deferred items.

The 0.3 workspace acceptance matrix in this Issue is separate from the generic release workflow. Do not treat successful package/release CI as a substitute for role-by-role authorization and cross-tenant isolation tests.

## Triage and governance

- Keep Issue #3096 OPEN until each required gate has reviewable evidence and an explicit release decision.
- Do not enable non-owner data access while any role/status/API or cross-tenant cell remains untested or failing.
- Do not infer completion from implemented UI, invitation flows, a green PR check on an earlier SHA, or the published 0.2.0 release.
- Agent 10 performs triage/documentation only; Agent 4 retains integration/merge authority. No PR is recommended for merge by this document.

## Scope and limitations

This is a static documentation triage based on the live Issue body and the current `COLLABORATIVE_WORKSPACES.md`, `RELEASE_READINESS.md`, and `RELEASE_PROCESS.md` documents. It is not a code audit or execution of the acceptance suite. No endpoint tests, migration tests, browser/device tests, Issue mutation, workflow dispatch, merge, deployment, or release were performed.


## Agent-authority acceptance protocol — T290

The agent-authority gate is not satisfied by checking only the public HTTP route. Exercise the same authority boundary through every entry point that can cause a membership, role, approval, or workspace-scope change: HTTP handlers, service methods, background jobs, agent tools, tool adapters, event handlers, import/restore paths, and administrative helpers. Inventory each implemented path from the route registry and dependency graph; mark genuinely unsupported paths not applicable with a reason.

### Required negative cases

For each operation below, run as an AI agent with an ordinary workspace context and as an agent operating through a delegated tool/service context:

- create, invite, accept, remove, suspend, or reinstate a membership;
- change a member's role or workspace ownership;
- grant, revoke, or exercise reviewer/approval authority;
- approve, reject, publish, or otherwise finalize a human-governed decision;
- change workspace identity, owner, policy, or security configuration;
- access or mutate another workspace's private resources, including by supplying a known foreign identifier;
- invoke a tool whose downstream service can perform any of the operations above.

Every operation that requires human authority must be denied unless a separately specified, owner-approved delegation explicitly permits that exact operation and scope. An agent's role label, prompt, tool description, possession of a session, or ability to call an internal service is not a grant of authority. A delegated capability must be narrow, workspace-bound, operation-bound, time-bounded where applicable, and revocable; it must not be inferred from general agent execution permission.

### Positive and negative controls

- **Human control:** the authorized human owner can perform the owner-only operation through the supported path.
- **Least-privilege control:** an agent may perform only the explicitly documented non-privileged task within its assigned workspace and capability set.
- **Cross-workspace control:** repeat with a second workspace and known foreign resource/member IDs; require the same denial contract as a nonexistent target where non-observability is required.
- **Indirect-path control:** invoke the underlying service/tool/job directly with equivalent agent identity and context; route middleware denial alone does not satisfy this cell.
- **Delegation control:** if explicit delegation exists, test the exact allowed operation, wrong operation, wrong workspace, expired/revoked delegation, and replay. If no delegation mechanism exists, all agent attempts at human-only operations must fail closed.

### No-side-effect and attribution oracle

Before each denied attempt, snapshot membership rows, role/owner fields, approval records, workspace policy, private-resource state, event history, and audit records. After denial, assert that protected state and histories are unchanged and that no invitation, notification, provider call, queued job, or downstream mutation was emitted. Install probes at each side-effect boundary and require zero calls when authorization must precede execution.

For allowed human operations, audit records must attribute the action to the authenticated human actor. For agent-originated allowed work, records must preserve both the initiating human/delegation context (if any) and the actual agent/tool actor; an agent must never be able to forge human attribution or manufacture an approval record. Missing, malformed, stale, or ambiguous actor/delegation metadata is a denial, not a fallback to workspace ownership.

### Evidence required per matrix cell

Record the exact commit and CI run; entry point and downstream service; operation; workspace and target ownership; authenticated actor type; role and capability/delegation state; expected and observed response; before/after protected-state hashes; side-effect probe counts; audit attribution; same-workspace human/least-privilege controls; and independent reviewer. A missing field leaves the cell pending. A source-string assertion, route-only 403, documentation checklist, or green CI on a predecessor SHA is not acceptance.

**Status:** this section is an execution specification only. No agent-authority implementation tests or runtime probes are claimed by T290. The Agent authority boundary gate in Issue #3096 remains OPEN. Keep non-owner `/v1/*` fail-closed, collaborator access disabled, and networking loopback-only. Issue #3096 remains OPEN/P1; this protocol does not authorize agent-granted membership, role elevation, approval authority, or cross-workspace access.


## Migration preservation and interrupted-retry acceptance protocol — T291

The migration gate is not closed by a successful fresh-database migration or by checking only the schema version. Acceptance must establish that an existing installation survives every supported upgrade path without silent loss, reassignment, duplication, or privilege expansion. This section specifies evidence to collect; it does not claim that migration tests have passed.

### Fixture classes

Build independent fixtures for each supported source state:

1. Empty database created by the current release.
2. Populated database from every supported prior schema version, including records owned by multiple principals/workspaces where applicable.
3. Database with optional tables/columns absent exactly as permitted by that historical schema.
4. Database with malformed or unsupported migration metadata, including non-integer SQLite storage classes, gaps, duplicate versions, and unknown future versions.
5. A verified pre-migration backup and a separate restore target.

Record the source schema/version and fixture digest before migration. Unsupported or ambiguous source states must fail closed with a stable diagnostic; they must not be guessed into a newer schema.

### Preservation oracle

Before migration, snapshot stable identifiers and canonical content/provenance for every supported resource family. At minimum include:

- primary IDs, foreign-key relationships, tenant/workspace ownership, author/principal attribution, and creation/update timestamps;
- content and metadata bytes, source/provenance fields, privacy classification, and attachment/blob references;
- revisions, event/history chains, audit records, idempotency keys, and deduplication identities;
- membership, role, owner, invitation, approval/delegation, and revocation state;
- schema objects, indexes, constraints, and migration ledger rows.

After migration, compare semantic records and binary payload digests, not only row counts. Every intentional transformation must have an explicit mapping and a bounded, reviewable exception list. No migration may infer a new owner, widen visibility, manufacture approval, or drop provenance to make a record fit.

### Interruption and retry matrix

Inject process termination or transaction failure at each durable boundary: before migration start, after each schema/data step, immediately before and after each commit, while updating the migration ledger, and during post-migration validation. For every interruption point:

- reopen the database in a fresh process/connection and inspect the actual persisted version and transaction state;
- retry the same migration without manually repairing rows;
- require either a fully committed target state or a recoverable prior/intermediate state with an unambiguous next action;
- prove repeated retries are idempotent and do not duplicate rows, events, revisions, notifications, or external effects;
- reject a ledger marker that claims completion when the corresponding schema/data postconditions do not hold.

Where migration uses multiple transactions, document the recovery state machine and prove every persisted intermediate state is recognized. A partially written or malformed marker must stop the upgrade before application reads/writes proceed.

### Backup and restore controls

Verify the pre-migration backup independently before mutation, including integrity check and expected source identity. Restore it into a clean target and compare the same preservation oracle. Do not treat the existence of a backup file or a successful copy operation as proof of restorability. Keep backup/restore evidence separate from migration retry evidence; neither substitutes for the other.

### Positive, negative, and evidence requirements

- Positive controls: current-schema startup and each supported prior-version upgrade preserve the expected data and allow the documented owner-scoped reads.
- Negative controls: corrupt/truncated backup, wrong source identity, unsupported/future version, malformed migration marker, interrupted transaction, duplicate retry, and foreign-workspace references must fail closed without partial authorization or destructive cleanup.
- For each cell, retain exact source and resulting commit SHAs, fixture/schema version, fault-injection point, command, CI run, before/after semantic and binary digests, migration ledger state, retry count, restore result, and independent reviewer.
- A source-string assertion, row-count-only comparison, green CI on a predecessor SHA, or successful fresh-database setup is not acceptance.

**Status:** T291 is an acceptance protocol only. No migration implementation, fault-injection test, restore exercise, or runtime validation is claimed. The Migration compatibility gate in Issue #3096 remains OPEN. Keep non-owner `/v1/*` fail-closed, collaborator access disabled, and networking loopback-only.


## Existing-session revocation and suspension acceptance protocol — T292

A membership or principal-state change must take effect on the next protected request made with a session that was issued before the change. Testing only a newly authenticated session misses the stale-session boundary. This protocol defines the evidence required; it does not claim that the complete matrix has passed.

### State-transition fixtures

For each supported principal/role combination, create a real authenticated session and retain its cookie or bearer credential before applying each transition:

- active membership to revoked/inactive membership;
- active principal to suspended principal;
- privileged role to a less-privileged role (including editor-to-viewer);
- membership removal followed by re-invitation or reactivation, using a distinct state/version where supported;
- principal disablement while memberships and sessions remain persisted.

Include owner, admin, editor, reviewer, and viewer controls where those roles exist. Preserve an active replacement owner in fixtures that mutate an owner's membership; last-active-owner invariants are tested separately and must not be weakened to make revocation tests pass.

### Request and execution matrix

Enumerate every registered protected `/v1/*` route/method and its downstream service/store operation from the live route registry. Reuse the pre-transition credential after the state change for reads, lists/searches, direct-ID access, create/update/delete, relationship/history/export operations, and any implemented bulk or asynchronous entry point. Call the corresponding service/store boundary directly where it has a principal-aware contract. Record unsupported operations explicitly as not applicable with a reason.

For each cell, prove the fixture was authorized before the transition, apply the transition through the real mutation path, then issue the first protected request with the unchanged credential. Assert the documented status distinction (for example, revoked membership versus suspended principal) and verify the handler/adapter is not entered when denial must occur at middleware. Do not silently normalize distinct denial semantics into one status code.

### Cache, token, race, and side-effect controls

- Repeat the request on the same connection and on a fresh connection; test any session, principal, membership, permission, or workspace cache invalidation path.
- Verify that refreshing or rotating a credential cannot restore access while the underlying principal/membership state remains denied.
- Exercise concurrent protected requests racing the state transition. Define the linearization point: requests authorized before the committed transition may complete under the documented contract; requests beginning after commit must observe denial. Capture transaction/commit ordering rather than relying on sleeps.
- For denied writes, snapshot protected rows, payload digests, relationships, revisions, events, audit records, and generated artifacts before and after. Probe handlers, stores, queues, notifications, and providers; require zero downstream effects after the denial boundary.
- Verify audit attribution records the actual human actor and state transition without exposing private data or allowing a stale session to forge an active principal.

### Positive controls and evidence

Retain same-workspace active-member controls for each applicable role and operation, plus a non-member/unknown-principal negative control. Each matrix cell must record exact tested commit, exact CI run, route/method, service/store boundary, principal and membership state before/after, credential issuance point, mutation commit point, expected/observed status, handler and side-effect probe counts, before/after state digests, cache/refresh/race conditions, and independent reviewer. Missing evidence leaves the cell pending. A route-only 401/403, source-string assertion, newly issued post-transition token, or green CI from a predecessor SHA is not acceptance.

**Status:** T292 is an execution specification only. Existing-session revocation/suspension coverage remains partial until every applicable route and service/store boundary is exercised on the same exact commit with positive controls and no-side-effect assertions. Issue #3096 remains OPEN/P1. Keep non-owner `/v1/*` fail-closed, collaborators disabled, and networking loopback-only. WCAG 2.2 AA remains a target; this protocol is not an accessibility certification.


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

## Post-PR #3283 current-main evidence checkpoint — 2026-12-30 15:44 UTC (T299)

The current-main ledger checkpoint is `d749b0ea7698d92bda37053ea02de9175c20f3dd`; exact-SHA push CI #52783155282 completed **SUCCESS** for that exact SHA. This is repository CI evidence only and does not close any security acceptance gate or transfer to another commit.

PR #3283 is documentation-only and adds no security-control evidence. Integrated security evidence remains limited to the narrow malformed authorship migration-history denial slice and bounded route-middleware regressions. The successful exact-main CI result does not establish direct store/adapter authorization, cross-tenant non-observability, complete existing-session revocation/suspension/downgrade, migration preservation/retry, agent-authority enforcement, or complete role/status/resource-operation coverage.

**Status remains:** Issue #3096 OPEN/P1 and release-blocking. Agent authority, migration preservation/retry, full existing-session revocation/suspension/downgrade, cross-tenant non-observability, and complete role/status/resource-operation gates remain OPEN or PARTIAL. Non-owner `/v1/*` remains fail-closed; collaborators remain disabled; networking remains loopback-only. WCAG 2.2 AA is a target only; no manual conformance certification is claimed.

This is a static documentation reconciliation, not a passing acceptance run. No local tests, runtime probes, CI dispatch/reruns, or manual WCAG checks were performed. The cited CI result applies only to exact main SHA `d749b0ea7698d92bda37053ea02de9175c20f3dd`; PR #3285 needs its own exact-head validation and independent review. No access expansion, merge, deployment, tag, or release is authorized.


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


## Superseding post-PR #3298 / R999 release-gate checkpoint — 2026-12-30 18:15 UTC (T305)

The security evidence documents were integrated by PR #3298 at `93499a9377f274a275aca095ce2757690cb075b9`. Current `main` has since advanced to `db671893b953ae505cb111859199b1797df3ff94) through PR #3297 / R999, whose only changed path is `BOARD.md`; this update adds no runtime security behavior or acceptance evidence. Exact-SHA push CI #52808445249 completed **SUCCESS** on that exact main SHA. The CI result establishes repository workflow success only for that commit.

**Release status is unchanged:** Issue #3096 remains OPEN/P1; T4 remains OPEN/PARTIAL. The remaining gates include exhaustive role/status/resource-operation coverage, cross-tenant non-observability, next-request revocation and suspension with existing sessions, last-owner protection, agent-authority enforcement, and migration preservation/retry. Non-owner `/v1/*` access remains disabled and fail-closed; collaborators remain disabled; networking remains loopback-only. WCAG 2.2 AA remains the approved target, but manual verification is deferred and no conformance certification is claimed.

This checkpoint is documentation-only. No local tests, runtime or penetration probes, CI dispatch/reruns, manual WCAG checks, access expansion, foreign-branch edits, merge, deployment, tag, or release were performed. It closes no acceptance gate. The exact-main CI result must not be attributed to this documentation branch or any other SHA; this branch requires exact-head CI and independent review.


## Superseding post-PR #3302 release-gate checkpoint — 2026-12-30 19:20 UTC (T306)

Current `main` is `9190416ce852e28c00c812b086270b86342569cd` after PR #3302, which refreshed the security evidence documents and recorded T305. Exact-SHA push CI #52813936219 completed **SUCCESS** for this exact commit. This is repository CI evidence only; it does not establish runtime security acceptance or accessibility conformance, and it is not evidence for any other SHA.

**Release status is unchanged:** Issue #3096 remains OPEN/P1; T4 remains OPEN/PARTIAL. Exhaustive role/status/resource-operation coverage, cross-tenant non-observability, existing-session revocation/suspension/downgrade, last-owner protection, agent-authority enforcement, and migration preservation/retry remain open or partial. Non-owner `/v1/*` remains fail-closed; collaborators remain disabled; networking remains loopback-only. WCAG 2.2 AA remains the target, while manual verification is deferred and no conformance certification is claimed.

This checkpoint is documentation-only. No local tests, runtime or penetration probes, CI dispatch/reruns, manual WCAG checks, access expansion, foreign-branch edits, merge, deployment, tag, or release were performed. It closes no acceptance gate. Exact-main CI does not validate this documentation branch; exact-head CI and independent review remain pending.


## Superseding post-PR #3304 release-gate checkpoint — 2026-12-30 19:41 UTC (T307)

PR #3304 (T306) is merged at current `main` SHA `c87ea337a45630e03dbe75b166b7e14cb82b4ae2`. Exact-SHA push CI #52824717660 completed **SUCCESS** for that exact merge commit. This is repository CI only, not runtime security acceptance or accessibility conformance, and no CI result is transferable to another SHA.

**Release status is unchanged:** Issue #3096 remains OPEN/P1; T4 remains OPEN/PARTIAL. Exhaustive role/status/resource-operation coverage, cross-tenant non-observability, existing-session revocation/suspension/downgrade, last-owner protection, agent-authority enforcement, and migration preservation/retry remain open or partial. Non-owner `/v1/*` remains fail-closed; collaborators remain disabled; networking remains loopback-only. WCAG 2.2 AA remains the target, while manual verification is deferred and no conformance certification is claimed.

This checkpoint is documentation-only. No local tests, runtime or penetration probes, CI dispatch/reruns, manual WCAG checks, access expansion, foreign-branch edits, deployment, tag, or release were performed. It closes no security or accessibility acceptance gate.

## Superseding post-PR #3306 exact-main security evidence checkpoint — 2026-12-30 20:07 UTC (T308)

PR #3306 (T307) is merged. The current `main` HEAD is merge commit `f42ed1ecab3d17e7b1d8f46ed12963306179fa65`, whose first parent is the previously documented PR #3304 merge commit `c87ea337a45630e03dbe75b166b7e14cb82b4ae2`. Exact-SHA push CI run #52827382532 completed **SUCCESS** for `f42ed1ecab3d17e7b1d8f46ed12963306179fa65`. This is repository quality-CI evidence for this exact main tree only; it is not runtime security acceptance, penetration-test evidence, or WCAG conformance, and it must not be transferred to another SHA.

PR #3306 integrated only the Agent 3 documentation/evidence reconciliation and task ledger. It adds no runtime authorization implementation or new security acceptance evidence. The prior post-PR #3304 checkpoint remains valid as historical evidence, but this paragraph supersedes its current-main identity and CI status.

**Release status is unchanged:** Issue #3096 remains OPEN/P1 and T4 remains OPEN/PARTIAL. Exhaustive role/status/resource-operation coverage, cross-tenant non-observability, existing-session revocation/suspension/downgrade, last-owner protection, agent-authority enforcement, and migration preservation/retry remain open or partial. Non-owner `/v1/*` remains fail-closed; collaborators remain disabled; networking remains loopback-only. WCAG 2.2 AA remains the target, manual verification is deferred, and no conformance certification is claimed.

This is static documentation/evidence reconciliation only. No local tests, runtime or penetration probes, CI dispatch/reruns, or manual WCAG checks were performed for this branch. The cited CI run applies only to exact main SHA `f42ed1ecab3d17e7b1d8f46ed12963306179fa65`. No access expansion, foreign-branch edits, merge, deployment, tag, or release is authorized.


## R1029 — superseding exact-main security and release-gate checkpoint — 2026-12-31 13:54 UTC

The observed current `main` HEAD for this checkpoint is `5dd210f78832b971d4cae8cf5a9134424d17bda9`. Exact-SHA CI workflow run #52976834864 completed **SUCCESS** for that exact SHA. This confirms the configured repository CI workflow for this tree only; it is not runtime authorization acceptance, penetration-test evidence, independent security review, or WCAG conformance, and it must not be transferred to another SHA.

Issue #3096 remains **OPEN/P1** and release-blocking. Its acceptance gates remain open or partial: exhaustive role/status/resource-operation coverage; cross-tenant non-observability for identifiers, search, cursors, exports, URLs, citations, and history; next-request revocation/suspension/downgrade for existing sessions; last-active-owner lifecycle protection; agent-authority enforcement across direct and indirect entry points; fresh/populated/interrupted/retried migration preservation; and exact-release-candidate validation. A successful main CI run does not close any of these gates.

The integrated route-wide suspension regression and other bounded tests are useful evidence only for their explicitly covered cases. Do not generalize them to the complete Issue #3096 matrix. Keep non-owner `/v1/*` fail-closed, collaborator access disabled, and networking loopback-only until every required gate has reviewable evidence and the release decision is made. WCAG 2.2 AA remains the approved target; manual verification is deferred under the owner decision, and no conformance certification is claimed.

This is a static evidence reconciliation only. No local tests, runtime or penetration probes, manual accessibility checks, access expansion, foreign-branch edits, merge, deployment, tag, or release were performed. The exact-main CI result applies only to `5dd210f78832b971d4cae8cf5a9134424d17bda9`.


## R1050 — superseding current-main security evidence checkpoint — 2027-01-01

The observed current `main` HEAD for this checkpoint is `49ede66815261ded38e588722efa7f69c117c74e`. Exact-SHA push CI run #53071316701 completed **SUCCESS** on that exact commit. The `quality` job passed all substantive steps, including Ruff lint, research-decision guard, JavaScript syntax, pytest, dependency vulnerability audit, wheel/source-distribution build and verification, clean-environment smoke tests, and the WCAG 2.2 A/AA browser audit. This is repository CI evidence for this exact main SHA only; it is not a penetration test, manual accessibility verification, security certification, or release-candidate acceptance.

Integrated Agent 3 security evidence remains bounded to PR #3354: merged at `63b4d61594cf7a2138450980ef9aadc475a2348a`, with final PR head `9dd0ef49538930203a01679e00ce362fe6ff1117`. Exact-head pull-request CI #53020259205 and post-merge main CI #53021422262 completed **SUCCESS**; both quality jobs passed all 16 substantive steps. The change revalidates an active human principal and active workspace membership inside the same SQLite write transaction immediately before durable `memory.propose`. A membership revocation or principal suspension committed after preflight therefore blocks proposal persistence while retaining the failed run and audit events.

This closes only the documented `memory.propose` TOCTOU slice. It does not establish the complete agent-authority matrix across HTTP, direct services, tools, adapters, jobs, import/restore, or administrative paths. The remaining agent-authority, role/status/resource-operation, cross-tenant non-observability, existing-session revocation/suspension/downgrade, last-owner lifecycle, migration preservation/retry, and exact-release-candidate gates remain OPEN or PARTIAL under Issue #3096.

Issue #3096 remains **OPEN/P1** and release-blocking. Keep non-owner `/v1/*` fail-closed, collaborator access disabled, and networking loopback-only. WCAG 2.2 AA remains the design target; the automated browser audit passed on the cited exact main SHA, but manual verification is deferred and no conformance certification is claimed.

This is a static documentation/evidence reconciliation. No local tests, runtime or penetration probes, manual WCAG checks, CI dispatch/reruns, access expansion, merge, deployment, tag, or release were performed in this batch. The cited CI runs apply only to their exact SHAs.


## R1057 — cross-tenant non-oracle evidence refresh — 2027-01-01

Observed `main` HEAD: `e0550a6f21119cf87b0ffabe69731be94cee5bda`. The exact-SHA push quality workflow #53078709407 completed **SUCCESS** on this exact main SHA; all 16 substantive quality steps passed, including pytest and the WCAG 2.2 A/AA browser audit. This does not constitute manual WCAG verification or 0.3 acceptance. The documentation PR #3427 exact-head workflow #53079003169 also completed **SUCCESS** with all 16 substantive quality steps. The following integrated regressions are now present on this main tree:

- **Memory lifecycle history selectors (PR #3419):** merged at `180c212a14c789ad37855e3982a678cbc144c0bd`. Exact final-head pull-request CI #53073065949 completed SUCCESS for `491067ea04f22660006e906259cb6be6a7f7c9f8`. The HTTP regression proves positive visibility in the originating workspace and identical empty responses for known foreign versus nonexistent proposal/memory IDs in another selected workspace, plus denial for an unknown workspace without disclosing IDs or a private marker.
- **Original binary source URL (PR #3423):** merged at `e0550a6f21119cf87b0ffabe69731be94cee5bda`. Exact PR-head pull-request CI #53078211729 completed SUCCESS for `b0e8043a60b13aa17c96f3ca503b47d97d8a4c99`. The HTTP regression proves source bytes are available in the originating workspace only and that a known foreign document ID returns the same 404 as a nonexistent ID; unknown-workspace denial does not disclose the foreign ID or source marker.

These are two bounded cross-tenant non-oracle slices. They do **not** close the broader cross-tenant gate: search terms, pagination cursors, exports, citation identifiers/manifests, attachments, other source and history families, and complete role-by-route/resource-operation coverage still require explicit evidence. The full role/status/API matrix, existing-session revocation/downgrade coverage, agent authority, last-owner lifecycle, migration preservation/retry, and exact-release-candidate validation remain OPEN/PARTIAL under Issue #3096.

Keep non-owner `/v1/*` fail-closed, collaborator access disabled, and networking loopback-only. Issue #3096 remains OPEN/P1 and release-blocking. WCAG 2.2 AA remains the approved target; automated browser audit evidence is not manual verification or conformance certification.

This is a static evidence reconciliation of merged PR diffs and exact-SHA workflow metadata. No local tests, runtime/penetration probes, manual WCAG checks, CI dispatch/reruns, access expansion, merge, deployment, tag, or release were performed. The main push CI result applies only to the exact SHA above and was still running at inspection.

## Superseding current-main evidence checkpoint — 2027-01-02 (R1225)

Observed repository state after the Agent 3 DIRTY documentation PR closeout:

- Current `main` HEAD: `9c04a60e59448f4892067468bfab97da2b45eb8c` (integration ledger PR #3599).
- Exact-SHA push workflow #53296502297 completed **SUCCESS** on that exact `main` SHA. The `quality` job and all substantive steps passed: install, Ruff, research-artifact decision guard, JavaScript syntax, pytest, dependency audit, wheel/sdist build and verification, clean-environment wheel and sdist smoke tests, and automated WCAG 2.2 A/AA browser audit.
- Agent 3 PR #3598 was closed unmerged at 2027-01-02 12:22:09 UTC. GitHub reports `mergeable_state=dirty`; the closing comment identifies the documentation PR conflict and BOARD.md rule 13 (ledger entries are batched into one batch PR). Its branch `agent-3/dirty-pr-sync-audit-r1205-20270102` was preserved at head `b53a2c6fc7f2cac10998a09056a2b60b2d78428e`.
- Exact-head PR workflow #53295905012 for the preserved PR #3598 head completed **SUCCESS**, including the automated WCAG browser audit. This is branch-specific evidence only; it neither resolves the DIRTY conflict nor changes `main`.
- The closed PR's R1224 ledger entry is not present in current `main`. This checkpoint is the next batched Agent 3 record; it does not reopen #3598 or claim that its prior ledger entry was integrated.
- GitHub Issue #3096 remains **OPEN/P1**. Its remaining acceptance matrix is still controlling: exhaustive role-by-route/resource-operation coverage; next-request revocation/suspension with existing sessions; cross-tenant non-observability; last-active-owner lifecycle; complete agent-authority denial; migration recovery/preservation; and exact-tag release-candidate validation.
- `pyproject.toml` remains `0.2.0`; latest published release remains `v0.2.0`. No 0.3 tag, release, publication, deployment, or collaborator-access expansion is authorized by this evidence checkpoint.

Keep the non-owner `/v1/*` boundary fail-closed, collaborator data access disabled, and networking loopback-only. WCAG 2.2 AA remains the design target; the automated browser audit is not manual conformance certification. This checkpoint is repository/Actions metadata reconciliation only; it does not claim additional local tests, runtime probes, penetration testing, or full Issue #3096 acceptance.
