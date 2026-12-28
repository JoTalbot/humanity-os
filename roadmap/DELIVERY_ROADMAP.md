# Delivery Roadmap

## 0 — Foundation
Deliver constitution draft, architecture, data model, agent contract, threat model, governance, product spec and acceptance criteria. Exit: consistency review complete; open decisions recorded.

## 1 — Personal Core
Implement private workspace, identity, authorisation, event history, storage adapters, versioned full-workspace export, verified deletion, backup and restore. Exit: export coverage and secret exclusion verified; deletion requires an explicit offline confirmation and a verified safety backup; restore demonstrated.

## 2 — HUMANITY ONE
Implement provider-neutral model gateway, document ingestion, source-aware search, provenance, explicit memory, responsive UI and local deployment. Local text/Markdown ingestion, chunk-level lexical retrieval, bounded source-grounded context preparation, provenance-only citation validation, provider-backed answer synthesis with explicit per-request consent, evidence-aware reasoning context, an explicit owner-approved memory API, and a responsive local workspace UI now exist. PDF/DOCX/OCR, semantic retrieval/reranking, semantic citation-support assessment, and a dedicated memory review workflow remain open. Exit: primary journey works end-to-end; no model provider receives data without explicit configuration and user disclosure.

## 3 — Agent Runtime
Implement bounded lifecycle, capabilities, approvals, tool adapters, quotas, cancellation and audit. Exit: tests prove agents cannot exceed permissions.

## 4 — Release hardening
Complete focused engineering review, privacy and accessibility evaluation, dependency/build validation, documentation review, and the milestone-based RC test campaign. Exit: documented limitations, no unresolved release-blocking defect, reproducible automated build/validation evidence, and an explicit owner decision on deferred operational acceptance. Manual operator acceptance is currently deferred and is not a development gate. A separate independent security review is not part of this delivery plan.

## 5 — Public 0.1
Publish source, specs, reproducible build, deployment/operator guides, known limitations and contribution process. Exit: an independent developer can install, operate and extend the system.

## Post-0.1 delivery sequence

- **0.2 — HUMANITY ONE usability and knowledge workflows:** complete cursor-based browsing across the knowledge workspace; add practical record editing and immutable history navigation; improve memory review and source inspection; keep provider use opt-in and local-first.
- **0.3 — Collaborative workspaces:** define multi-owner identity, roles, tenancy boundaries, shared knowledge visibility, and accountable approvals before implementation.
- **0.4 — Agent collaboration:** introduce explicitly approved multi-step plans, bounded execution graphs, per-step audit, cancellation, quotas, and human checkpoints. No autonomous external side effects by default.
- **0.5 — Opt-in federation prototype:** interoperable exchange with explicit consent, provenance preservation, revocation, and anti-capture safeguards.
- **1.0 — Mature open infrastructure:** only after independent implementations and governance/security maturity.

The 0.2 usability increment now includes server-cursor pagination for Notes, memory proposals, and the approved memory library, alongside record editing, immutable history, and lifecycle filters. The 0.1 release remains a completed milestone; later roadmap items are not implied to be implemented.

## 0.2 release decision — 2026-12-28

- The `0.2.0` version bump is committed on `main` and the `v0.2.0` tag is pushed
  from that commit, which is what triggers the release workflow. The version
  bump is the reviewed step that authorises the release; nothing is published
  without it.
- The release is published: tag `v0.2.0` at commit
  `b1f34cd65ae01e3c5fa182a4c7a921f5b22e6d74`, release workflow run
  `52292970305`, with the wheel, the sdist and `SHA256SUMS` attached to the
  GitHub Release.
- `0.2.0` represents the HUMANITY ONE usability and knowledge workflow
  increment, which the roadmap above already records as delivered:
  server-cursor pagination for Notes, memory proposals and the approved memory
  library; per-record editing with immutable revision history; and the memory
  status filters with approve/reject controls.
- The 0.3 collaborative-workspace work is **not** represented in `0.2.0`. The
  foundations are in the tree, the non-owner API surface is still fail-closed,
  and the 0.3c checklist below still has two open items: populating authorship
  atomically from every store create path, and enforcing author-only
  personal-private visibility together with workspace-scoped
  read/update/delete/search/export paths. Those two items are the remaining
  work before a `0.3.0` release could be honest.
- A `0.3.0` release is therefore not authorised by this commit, and the
  `v0.3.0` tag must not be created while those items are open.

## Research disposition — 2026-12-28

- The fresh research wave is no longer an open backlog. Every probe of the
  backup/WAL/checkpoint batch, every other probe of the same wave, and every
  open research pull request has an explicit `implement` or `close` decision
  with its reason in
  [`docs/research/RESEARCH_DISPOSITION_2026-12-28.md`](../docs/research/RESEARCH_DISPOSITION_2026-12-28.md).
- One probe was adopted: backup verification now streams one payload row at a
  time instead of materialising every table, so verification memory no longer
  grows linearly with the size of the store.
- The remaining probes close because the product already satisfies their
  finding, because the probe itself concludes that production behaviour must
  not change, or because the finding belongs to a subsystem the product does
  not have yet.
- Standing rule: a research pull request merges only when it states an
  `implement` or `close` decision for itself. A probe decided as `close` does
  not merge, and a duplicate of it is closed as a duplicate.
- The rule is enforced by `ops/research/check_research_decision.py`, which
  runs in CI and fails a pull request that adds a research note without a
  recorded decision, or that adds a probe without such a note.

## Delivery discipline
Work in coherent milestone batches. Run targeted checks during development and the configured integration, migration, recovery and security-related engineering checks at the release-candidate milestone. Never claim a test passed unless executed and recorded.

## 0.2 validation — 2026-12-06

- Memory proposal and approved-memory library now use server-side keyset pagination, independent previous/next navigation, status-filter reset, and an exact pending-proposal count.
- Automated CI run [#47576389632](https://github.com/JoTalbot/humanity-os/actions/runs/47576389632) passed on commit `7fffbd9b0cdeeaee74c83c659d04559c8f9b9d42`, including lint, JavaScript syntax, pytest, dependency audit, wheel/sdist build, package verification, clean-environment smoke test, and automated axe WCAG 2.2 A/AA browser audit.
- Manual WCAG verification, independent security review, clean-machine restore/crash-recovery exercise, and representative real-world OCR evaluation remain deferred by explicit owner decision.

## 0.3 identity, workspace ownership, and authorization foundation — 2026-12-06

- Added [Collaborative Workspaces architecture proposal](COLLABORATIVE_WORKSPACES.md) and the [workspace migration inventory](WORKSPACE_MIGRATION_INVENTORY.md), mapping the authentication boundary, 18 portable domain tables, route families, relationship constraints, and migration hazards.
- The owner approved all five policy defaults: owner-created single-use expiring invitations; private workspace creation by any authenticated principal with quotas; explicit Reviewer capabilities with high-impact actions reserved to Owner/Admin; no implicit admin access to personal-private records; and separate recovery/MFA design before remote deployment.
- Implemented schema migrations 1–6: principal-scoped credentials, workspaces, memberships, service identities, Reviewer capability grants, local account handles, and workspace invitations.
- Backfilled `workspace_id` across all 18 portable domain tables, preserving existing IDs and history. Database triggers enforce known workspace IDs, immutable ownership, workspace deletion protection, and same-workspace relationships.
- Preserved portable schema 1.5.0 compatibility. Legacy exports remain owner-workspace-only and reject mixed/non-owner workspace data; imports assign rows to the destination personal workspace.
- Added deny-by-default membership resolution, role capability checks, explicit Reviewer grants, and per-request workspace context in ASGI middleware.
- This is still not complete multi-user support. Every route/store/search/export/citation/background operation must consume the resolved workspace and capability context; author-only personal-private visibility, multi-account login, invitations, and collaborative UI remain unfinished.
- Loopback-only access remains enforced. The shared bearer token has no human principal or workspace context and must not be used as a multi-user authorization path.
- Authorization/capability CI runs [#47630530923](https://github.com/JoTalbot/humanity-os/actions/runs/47630530923) and [#47630641577](https://github.com/JoTalbot/humanity-os/actions/runs/47630641577) passed all 13 steps, including tests, dependency audit, package verification, smoke test, and automated axe WCAG 2.2 A/AA audit.


### 0.3b API authorization boundary — 2026-12-06

- Added route-level capability enforcement for authenticated API requests, with dedicated permissions for memory approval, conflict resolution, claim/evidence review, and agent invocation.
- The legacy bearer token resolves only to the local owner principal/workspace; authentication audit events require Owner/Admin.
- A temporary non-owner deny gate protects personal-private records because store-level workspace and author filters are not complete. This gate is an intentional safety control, not collaborative-access completion.
- Tests cover role denial, denied-write side effects, owner access, audit-log access, and legacy bearer context. The exact-head CI run was still completing package smoke and automated accessibility checks at the time of the status entry.
- Remaining 0.3b work: persist per-record author attribution, pass explicit workspace scope through every store and derived workflow, implement author-only private visibility, and add cross-workspace negative tests. Only then may the non-owner gate be reconsidered.



### 0.3c — Resource authorship foundation (in progress)

- [x] Add a separate authorship registry for the 18 portable resource families without rewriting immutable domain rows.
- [x] Backfill legacy resources to the local owner principal and private personal workspace.
- [x] Validate human/service actor references and make authorship identity immutable.
- [x] Add an idempotent backfill test covering resources and immutable revisions.
- [x] Populate authorship atomically from every store create path using explicit request principal/workspace context.
- [x] Enforce author-only personal-private visibility and workspace-scoped read/update/delete/search/export paths.
- [x] Pass cross-workspace and non-author negative tests before reconsidering the non-owner API denial.



## 0.3c acceptance — 2026-12-28

The three open 0.3c items are closed. The acceptance evidence is the state of
the tree, not a plan.

- **Authorship population from every create path.** Three create paths did not
  attribute their resource: authentication audit events, enrollment audit
  events, and the baseline revision that the store seeds for a record that
  predates revision history. All three now record their authorship in the
  same transaction as the write. A workspace audit event has no individual
  author, so it is attributed to the principal accountable for the workspace
  rather than to the system: a system-authored row would make the aggregate
  workspace export refuse to run, because the export only accepts
  system-authored rows whose type it can trace back to a personal-private
  parent.
- **Author-only personal-private visibility and workspace-scoped paths.** The
  knowledge, document and memory stores scope every read, update, delete,
  search, context-building and export path by workspace, and hide a
  personal-private resource from a principal that did not author it. The
  aggregate workspace export refuses to run when the workspace holds another
  principal's personal-private resource, instead of disclosing it.
- **Cross-workspace and non-author negative coverage.**
  `tests/test_cross_workspace_negative_coverage.py` states the negative case
  once, over the families the checklist named as open: knowledge, documents
  and memory, including the dependent relationships, the exports and the event
  histories. It covers both halves of the negative case — a principal that
  shares the workspace but did not author the resource, and a foreign
  workspace — and asserts that the record itself is untouched afterwards.
  `tests/test_authorship_population.py` states that every domain row has
  exactly one authorship row.
- **The non-owner API denial stays in place.** The acceptance items are met,
  but lifting the non-owner `/v1/*` denial is a separate owner decision about
  the whole collaborative surface, not a consequence of this checklist. The
  fail-closed behaviour is unchanged.


#### 0.3c validation — 2026-12-06

- Exact-head code/test CI run [#47632279351](https://github.com/JoTalbot/humanity-os/actions/runs/47632279351) passed all 13 workflow steps, including 299 passing tests.
- The automated axe workflow passed with incomplete aria-prohibited-attr checks on Notes and Memory Review; no claim of manual WCAG certification is made.
- The next gate remains author/workspace context on every create/read/update/delete/search/export path plus cross-workspace negative tests. The temporary non-owner API denial stays enabled.


#### 0.3d — Atomic authorship writes (in progress)

- [x] Add a transaction-scoped authorship metadata writer.
- [x] Attribute KnowledgeStore creates and immutable revision snapshots.
- [x] Attribute text/binary documents, chunks, and original-source metadata.
- [x] Attribute memory proposals, approved items, and lifecycle events.
- [x] Pass explicit request principal/workspace into core HTTP create and review operations.
- [x] Test authorship rows for knowledge revisions, documents/chunks, proposals, approved memories, and memory events.
- [ ] Add workspace/author filtering to all reads, updates, deletes, search, context building, and exports.
- [ ] Verify dependent document-memory links and event histories cannot cross workspace boundaries.
- [ ] Pass cross-workspace and non-author private-resource negative tests before relaxing the non-owner API gate.

- [x] Persist explicit workspace_id on knowledge/revisions, documents/chunks/source metadata, and memory proposals/items/events, matching authorship metadata and enabling existing database ownership triggers to validate the insert relationships.

- Exact-head code CI run #47633970054 passed lint, JavaScript syntax, 300 pytest tests, dependency audit, wheel/sdist build and verification, and clean-environment package smoke test. Final browser audit status remains pending until the workflow concludes.


#### 0.3e — Knowledge workspace-scoped reads and mutations (in progress)

- [x] Add workspace-qualified KnowledgeStore detail/list/update/delete queries.
- [x] Restrict personal-private knowledge reads to the recorded human author.
- [x] Scope immutable revision history to its workspace.
- [x] Forward authenticated workspace/principal context from core Knowledge HTTP routes.
- [x] Add integration tests for cross-workspace read/update/delete isolation and private author visibility.
- [ ] Scope knowledge/workspace exports and all dependent Knowledge relationships.
- [ ] Apply equivalent workspace/author boundaries to DocumentStore and MemoryStore.
- [ ] Scope remaining stores, search/context joins, and event histories.
- [ ] Complete cross-workspace and non-author negative tests before changing the non-owner API gate.

- Latest exact-head CI run for this tranche: [#47634607152](https://github.com/JoTalbot/humanity-os/actions/runs/47634607152), pending at documentation time.


- Compatibility follow-up: initial CI run [#47634607152](https://github.com/JoTalbot/humanity-os/actions/runs/47634607152) exposed four legacy portable-import test failures because the new store defaults assumed the local workspace ID. The HTTP routes continue to pass workspace explicitly; legacy direct store calls now retain an unscoped compatibility default, and revision writes inherit the imported row's workspace. Corrective code commit: `eef36afcce9e1cb06ae2d94d0c02121aafa11e33`. Exact-head CI run [#47634869541](https://github.com/JoTalbot/humanity-os/actions/runs/47634869541) is in progress; its test result is not yet known.

- Import compatibility refinement: portable imports intentionally do not serialize local authorship identities. Legacy direct store calls therefore omit the optional `principal_id` and preserve the historical read behavior; authenticated HTTP Knowledge routes always provide the resolved principal, activating personal-private author filtering. Workspace-scoped HTTP queries still pass `workspace_id` explicitly. Latest exact-head CI run [#47635019128](https://github.com/JoTalbot/humanity-os/actions/runs/47635019128) is running; no green status is claimed yet.


## 0.3c onboarding and membership implementation contract — 2026-12-07

The implementation contract is in [docs/WORKSPACE_ONBOARDING.md](../docs/WORKSPACE_ONBOARDING.md). It fixes the delivery order and acceptance criteria for:
- Owner-created, single-use, expiring invitation capabilities with hashed-at-rest tokens and atomic consumption;
- local principal handles and multi-principal login while preserving legacy owner credentials;
- Owner-only invitation and membership administration;
- active-membership workspace listing and server-validated selection;
- immediate authorization changes after suspension/revocation;
- role-matrix, cross-workspace, migration-compatibility, and secret-exposure regression tests.

PR #40 contains the 0.3c enrollment and membership slice: versioned enrollment schema, hashed single-use invitations, atomic account creation, unique local handles, account-handle login, Owner-only invitation/member administration, Reviewer capability grants, People & Access UI, invitation acceptance, and active-membership workspace selection. Invitations are limited to Editor, Reviewer, and Viewer; Admin promotion is separate, and ownership transfer is reserved for a dedicated atomic workflow. Later hardening requires an active principal as well as active Owner membership to create or sponsor invitations; revoked memberships are terminal and require a new invitation for re-enrollment. Parameterized HTTP tests cover the non-owner API denial for Admin, Editor, Reviewer, and Viewer. Code/test commits `3a3d223d5836155b31cf28cf3d5a98d7d5701ee1` and `3cc4659c4269e139e8b0d5306e7244d24666fba5` are under exact-head CI validation. This is not yet full collaborative access: the non-owner `/v1/*` gate and loopback-only boundary remain active until the complete role-by-role and cross-workspace data-isolation matrix is validated. Public registration, password recovery, MFA, remote hosting, and federation remain deferred.

PR #39 is merged as `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`; exact-main CI run [#47717483368](https://github.com/JoTalbot/humanity-os/actions/runs/47717483368) passed all quality steps.


### 0.3c lifecycle hardening — 2026-12-07

- [x] Require active principal identity and active Owner membership for owner-authorized enrollment operations.
- [x] Revalidate the inviter's active Owner status during invitation acceptance.
- [x] Make revoked memberships terminal while preserving explicit restoration of suspended memberships.
- [x] Add HTTP regression coverage for Admin, Editor, Reviewer, and Viewer at the non-owner API boundary.
- [ ] Complete resource-by-resource isolation and role/status acceptance coverage before proposing any relaxation of the non-owner API gate.

## 0.3c exact-head validation refresh — 2026-12-09

- Candidate head `3136f509d948cd47e22a491e052505a04ab1856d` was validated by GitHub Actions run [#48171769870](https://github.com/JoTalbot/humanity-os/actions/runs/48171769870).
- All 13 quality steps passed: Ruff, workspace JavaScript syntax, **354 pytest tests passed with 1 existing Starlette/httpx deprecation warning**, dependency audit (no known vulnerabilities), wheel/sdist build and verification, clean-wheel install and packaged-app smoke tests, and automated axe-core WCAG 2.2 A/AA browser scan.
- This confirms the candidate's current automated CI baseline only. It does not close issue #42 or establish manual WCAG conformance.
- The latest acceptance summary is maintained in [WORKSPACE_0_3C_LATEST_VALIDATION.md](WORKSPACE_0_3C_LATEST_VALIDATION.md).
- Non-owner `/v1/*` data access remains fail-closed; loopback-only access remains enforced. PR #40 remains open and unmerged. No release, remote hosting, federation, or deployment is authorized.


## 0.3c exact-head validation refresh — 2026-12-09

- Candidate `15060c29edf055c3c80840ab83a7ae00b3aaa59d` passed GitHub Actions [run #48173084819](https://github.com/JoTalbot/humanity-os/actions/runs/48173084819): all 13 quality steps passed, including **354 pytest tests passed with 1 Starlette/httpx deprecation warning**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel installation and packaged-app smoke tests, and automated axe-core WCAG 2.2 A/AA browser scans.
- Dependency audit reported no known vulnerabilities in audited dependencies; the local `humanity-os` package was not published on PyPI and was therefore not audited as a PyPI dependency. Axe reported no violations, with two incomplete `aria-prohibited-attr` checks; this is not manual WCAG certification.
- The run validates the candidate at the recorded SHA. It does not close issue #42 or authorize changing the non-owner API gate.
- PR #40 remains open and unmerged; `main` is unchanged. Loopback-only operation and non-owner `/v1/*` denial remain in force. No public release, remote hosting, federation, or deployment is authorized.


## 0.3c workspace export privacy hardening — 2026-12-09

- Regression coverage reproduced a workspace export leak: an Owner could export a personal-private knowledge record authored by another member. The test-first red run failed as expected; the fix now passes in exact-head CI [#48179114702](https://github.com/JoTalbot/humanity-os/actions/runs/48179114702).
- `KnowledgeStore.export_workspace` now receives the requesting principal, blocks exports containing another principal's personal-private resources, fails closed when workspace-mode authorship/scope metadata is incomplete, and verifies authorship rows before exporting domain records. Legacy single-owner databases without the workspace identity schema retain their existing export path.
- `GET /v1/workspace/export` passes the authenticated principal and returns a generic 403 when the privacy policy blocks the export. Tests cover denial to the Owner and successful export by the private record's author.
- Exact-head run #48179114702 passed all 13 quality steps: **356 pytest tests passed with 1 existing Starlette/httpx deprecation warning**, lint, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke tests, and automated axe browser audit. One incomplete `aria-prohibited-attr` check remains on memory-review; no axe violations were reported. The local package is not published on PyPI and was not audited as a PyPI dependency.
- This closes one concrete export privacy defect, not issue #42. All other operation/import-export, background propagation, nested-resource, role/status, and side-effect-free denial matrix gaps remain open.
- PR #40 remains open and unmerged; `main` is unchanged. Non-owner `/v1/*` remains denied and loopback-only access remains enforced. No public release, remote hosting, federation, or deployment is authorized.
## 0.3c acceptance checkpoint — 2026-12-09

- PR #40 integration candidate passed Actions run [#48226719798](https://github.com/JoTalbot/humanity-os/actions/runs/48226719798): 13/13 quality steps, **359 passed, 1 existing warning**, dependency audit, package build/verification, clean-wheel smoke test, and automated axe scan.
- Enrollment audit events are workspace-attributed for invitation and membership lifecycle operations; regression tests verify workspace-local audit visibility. Existing sessions are denied after principal suspension.
- This checkpoint does not close issue #42 or authorize collaborator data access. Remaining release gate: exhaustive store-operation scope matrix, private authorship across resource families, nested parent/child isolation, all role/status and workspace-switch combinations, background/cache/search/citation propagation, import/export variants, and side-effect-free denials.
- Non-owner `/v1/*` remains fail-closed; loopback-only boundary remains. PR #40 stays open/unmerged and `main` stays unchanged. Manual WCAG acceptance and independent security review remain deferred.

## 0.3c latest-assessment scope regression — 2026-12-09

- [x] Add negative-scope assertions for latest claim/evidence views: explicit `workspace_id=None` returns no rows, and an unknown workspace returns no latest evidence rows.
- [x] Validate exact commit `b10b6101d4df7bc02fd9bed5db414107cd953ffb` with Actions [#48293157430](https://github.com/JoTalbot/humanity-os/actions/runs/48293157430): all 13 quality steps passed; **360 pytest tests passed, 1 existing Starlette/httpx deprecation warning**.
- [ ] Complete the remaining issue #42 matrix: all store operations and scope combinations, private authorship, nested foreign IDs, role/status and session switching, side-effect-free denial, import/export, and background/cache/search/citation/agent propagation.
- Non-owner `/v1/*` access remains fail-closed and loopback-only remains enforced. PR #40 remains open/unmerged; no change to `main` and no release/deployment authorization.

## 0.3c claim graph isolation regressions — 2026-12-09

- [x] Add owner-default and unknown-workspace negative scope coverage for claim graph reads (`get_claim`, `list_claims`, `list_relations`). Exact-head CI [#48322510065](https://github.com/JoTalbot/humanity-os/actions/runs/48322510065) passed all 13 quality steps and 360 tests.
- [x] Add author-only visibility coverage for claims derived from private knowledge and relations involving an inaccessible private claim. Exact-head CI [#48322946658](https://github.com/JoTalbot/humanity-os/actions/runs/48322946658) passed all 13 quality steps and 360 tests.
- [ ] Complete remaining Issue #42 cells across store operations, nested resource families, private-derived data, role/status/session/workspace switching, side-effect-free denials, import/export, and background/cache/search/citation/agent propagation.
- Non-owner `/v1/*` remains fail-closed and loopback-only remains enforced. PR #40 remains open/unmerged; `main` unchanged; no release or deployment authorized.


## Original document source-file workspace isolation — 2026-12-09

- Regression coverage now exercises `DocumentStore.get_source_file` against a source row stored in a second workspace: owner-workspace scope, explicit `workspace_id=None`, and an unknown workspace return no bytes; the matching workspace returns the exact original binary bytes.
- Exact PR-head commit `964bcb083f5fcdd8395c0e858440439ab116085c` passed GitHub Actions [run #48331094273](https://github.com/JoTalbot/humanity-os/actions/runs/48331094273): all 13 quality steps passed, **360 pytest tests passed with 1 existing Starlette/httpx TestClient deprecation warning**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke test, and automated axe-core WCAG 2.2 A/AA scan.
- Axe reported no violations. The Notes and Memory Review screens retain one incomplete `aria-prohibited-attr` check each; this is not manual WCAG conformance. The unpublished local package is not included in the PyPI dependency audit.
- This closes only the original binary source-file read-scope case. Issue #42 remains open for the full operation/scope matrix, all private-derived resource families, nested foreign IDs, role/status and workspace-switch coverage, side-effect-free denials, import/export, and background/cache/search/citation/agent propagation.
- Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 remains open and unmerged; `main` is unchanged. No release, deployment, remote hosting, or federation is authorized.


## Document-answer workspace and private-author propagation — 2026-12-14

- Added `tests/test_answer_workspace_scope.py` to exercise the complete `DocumentAnswerService.answer` path with an injected provider, not only retrieval helpers.
- The regression proves a principal cannot send another author's personal-private document to the configured provider, a document from a second workspace is not included when answering in the owner workspace, and the same document is included with a citation only when the explicitly selected second workspace is supplied.
- Both denied cases raise `NoSourceContext` before provider invocation; the test asserts the provider received zero prompts. The authorized case asserts the provider prompt contains the selected workspace's source and excludes the owner's private source, and the returned citation points to the selected workspace document.
- Exact-head commit `583aa0c576b1d176b1a2bb77385a4307c58fc92e` passed GitHub Actions [run #49379674592](https://github.com/JoTalbot/humanity-os/actions/runs/49379674592): all 13 quality steps, **374 pytest tests passed**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke tests, and automated axe browser audit. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes a focused generated-answer/provider-context scope cell; it does not establish background-task/cache propagation or close issue #42. Non-owner `/v1/*` remains fail-closed, loopback-only remains enforced, PR #40 remains open/unmerged, and `main` is unchanged. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.


## Private-derived reasoning-run visibility regression — 2026-12-14

- Added `tests/test_reasoning_private_derived_scope.py` to verify a reasoning run derived from personal-private knowledge is readable by its author only, even by an active workspace Admin. An anonymous/system principal also receives no result. The author's read remains available.
- This exercises the derived `reasoning_runs` authorship record and its private visibility, rather than relying only on source/claim read filtering.
- First CI attempt exposed a test fixture/API mismatch (`ClaimGraphStore.create_claim` does not accept `principal_id`); the fixture was corrected without changing production behavior. No tests were skipped or weakened.
- Exact final test HEAD `e91621546f2588398289fe077f4fb803105a2976` passed GitHub Actions [#49381879265](https://github.com/JoTalbot/humanity-os/actions/runs/49381879265): all 13 quality steps, **375 pytest tests passed**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke tests, and automated axe browser audit. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes one derived-reasoning authorship visibility cell only. It does not complete Issue #42 or establish background/cache propagation. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 stays open/unmerged; `main` is unchanged. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.


## Workspace-scoped agent lease operations — 2026-12-14

- `AgentRuntimeStore.renew_run_lease` and `owned_lease_transaction` now include `workspace_id` in their conditional UPDATE predicates. A worker with a known foreign run ID can no longer renew a lease or open the side-effect transaction through another workspace scope.
- `AgentRuntime.invoke` carries its initiating workspace into heartbeat renewals and the memory-proposal transaction. Existing owner-local callers retain the owner-workspace default.
- Added `tests/test_agent_lease_workspace_scope.py`: with one worker identity and a known foreign run ID, owner-scope renewal and transaction acquisition are rejected; the correct workspace can renew and enter the transaction.
- Exact test HEAD `710bf282f729c1f96dcaf6a5ebb62118ddbf802e` passed [CI #49383691156](https://github.com/JoTalbot/humanity-os/actions/runs/49383691156): **376 pytest tests passed**, Ruff, JS syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke tests, and automated axe audit; all 13 quality steps passed. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes a specific agent lease workspace-scope cell only. It does not establish complete background-job/principal propagation or close Issue #42. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 remains open/unmerged and `main` unchanged. Independent security review and manual WCAG acceptance remain deferred.


## Existing-session membership revalidation — 2026-12-14

- Added `tests/test_issued_session_membership_scope.py` to exercise a browser session that was already issued before membership changes. It verifies active membership permits the request, suspension immediately blocks the same session, restoring membership plus adding a second membership requires explicit workspace selection, selecting that workspace succeeds, and revoking the selected membership immediately blocks the same still-issued session.
- This confirms the HTTP middleware re-resolves principal status and active workspace membership on each request rather than trusting workspace membership cached at session creation. No production-code change was needed; the test locks in the existing fail-closed behavior.
- The initial CI attempt found an unused test import (removed), and the next run exposed a time-sensitive existing agent-lease test fixture that used a fixed timestamp; it was corrected to use the live UTC clock, preserving the lease-expiry assertion rather than weakening it.
- Exact test HEAD `b0d29044263509fa8fec076db016d2f90d4e040a` passed [CI #49386389378](https://github.com/JoTalbot/humanity-os/actions/runs/49386389378): **377 pytest tests passed**, Ruff, JS syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke tests, and automated axe browser audit; all 13 quality steps passed. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes the already-issued-session membership revalidation cell for the exercised active/suspended/revoked and workspace-switch transitions. It does not close the broader role/status matrix or all route authorization cells. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 stays open/unmerged; `main` is unchanged. Independent security review and manual WCAG acceptance remain deferred.


## Memory pagination cursor scope binding — 2026-12-14

- Memory proposal and approved-library cursors now carry a versioned scope envelope containing the timestamp/record position, workspace ID, and requesting principal ID. A cursor replayed under a different workspace or principal is rejected as an invalid pagination cursor.
- Every page query still independently applies the authenticated workspace predicate and personal-private authorship filter. The cursor is a pagination position, not an authorization credential; the scope envelope is base64-encoded, not a cryptographic signature, so it does not replace request authentication or SQL scope enforcement.
- Added `tests/test_memory_pagination_cursor_scope.py` covering cross-workspace replay, cross-principal replay, and continued pagination in the originating scope.
- Exact implementation/test HEAD `7bcc768393fa794f6ec80c9bcee45d72e774afeb` passed [CI #49388985754](https://github.com/JoTalbot/humanity-os/actions/runs/49388985754): **378 pytest tests passed**, Ruff, JS syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke tests, and automated axe browser audit; all 13 quality steps passed. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes a focused pagination-context replay cell only. It does not close all search, cursor, cache, role/status, nested-resource, background propagation, or import/export cells in Issue #42. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 remains open/unmerged and `main` remains unchanged. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.


## Knowledge-list pagination cursor scope binding — 2026-12-14

- Extended the same versioned workspace/principal-bound cursor contract to KnowledgeStore.list and the /v1/knowledge API. The cursor includes the record position plus workspace and principal context; cross-workspace or cross-principal replay is rejected before applying the page position. The endpoint accepts up to 1024 characters to accommodate the scoped envelope.
- Added tests/test_knowledge_pagination_cursor_scope.py and updated the existing workspace authorization regression to require a foreign knowledge cursor to be rejected. Tests cover correct continuation, cross-workspace replay, and cross-principal replay. Existing SQL workspace and personal-private authorship filters remain independently enforced.
- Earlier CI attempts caught two integration issues: the standalone store test had not initialized identity/workspace schema, and an existing authorization test still used the old unscoped cursor API. Both fixtures/assertions were corrected; no assertions were skipped or weakened. A generated line-break formatting issue was also corrected before the passing run.
- Exact tested HEAD d34efba2031f0819d40fdd4ac3d07b0ce5f7586b passed CI #49392028136: 379 pytest tests passed, Ruff, JS syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke tests, and automated axe browser audit; all 13 quality steps passed. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes the focused knowledge-list cursor replay cell only. It does not close all Issue #42 search/cache/role/status/nested-resource/background/import-export acceptance cells. Non-owner /v1/* remains fail-closed; loopback-only remains enforced. PR #40 remains open/unmerged; main unchanged. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.

## Workspace-scoped agent recovery acceptance — 2026-12-14

Added a regression proving that expired agent-run recovery invoked for one workspace updates only that workspace's run and appends its failure event with the same `workspace_id`; an expired run in another workspace remains running. This covers one background-operation isolation cell only. Global worker recovery remains intentionally available when no workspace filter is supplied; the full Issue #42 background/cache/search/citation/context matrix remains open.

## Workspace export combined-scope regression — 2026-12-14

Added `tests/test_workspace_export_privacy.py::test_workspace_export_combines_workspace_and_private_author_filters`, which evaluates workspace selection and personal-private authorship together: the owner-workspace export excludes another workspace's record; exporting the second workspace as a different principal is denied when it would include another member's personal-private record; the author can export that workspace and receives only its own workspace rows. This verifies the store-level export filters compose correctly, but does not authorize the `/v1/workspace/export` route for non-owners or close the remaining import/export matrix. Non-owner `/v1/*` remains fail-closed.

## Citation verification workspace boundary — 2026-12-14

Added `tests/test_answer_workspace_scope.py::test_citation_validation_rejects_a_valid_manifest_from_another_workspace`. It builds a valid answer-context manifest from a second workspace, then verifies that citation provenance succeeds only when validation uses that same workspace. Owner-workspace, omitted-scope (`None`), and unknown-workspace validation all reject the otherwise valid manifest as `source_mismatch`. This protects citation verification from treating a caller-supplied valid manifest as authority to cross workspace boundaries. It is a focused store/service acceptance cell; authenticated non-owner API access remains fail-closed and the full citation/cache/answer matrix remains open.

## Denied-request side-effect acceptance — 2026-12-14

Added `tests/test_workspace_authorization.py::test_non_owner_denials_leave_domain_and_audit_state_unchanged`. The regression seeds owner-scoped document, knowledge, and pending memory-proposal sentinels, then attempts non-owner document create/delete, knowledge update/delete, proposal creation, and proposal approval. Every request must be rejected at the non-owner `/v1/*` boundary with HTTP 403. A before/after snapshot verifies that document/chunk data, knowledge, proposal state, and workspace audit events remain unchanged. This demonstrates side-effect-free denial for these representative mutation families; it does not replace the exhaustive route-by-route matrix or authorize collaborative access.

## Agent history combined workspace/authorship boundary — 2026-12-14

Added `tests/test_agent_runtime.py::test_agent_history_combines_workspace_and_private_authorship_filters`. The regression creates completed agent runs in the owner workspace and a second workspace, authored by different principals. Each principal can list only its own run and events in its own workspace. Crossed combinations (owner principal in the second workspace, and second-workspace principal in the owner workspace) return no run or event rows. This verifies that workspace predicates and personal-private authorship filtering compose for agent history, rather than either filter being treated as sufficient alone. It is store-level acceptance only; non-owner `/v1/*` remains fail-closed and no collaborative API access is enabled.

## Portable import workspace-scope injection guard — 2026-12-14

Added `tests/test_workspace_portability.py::test_portable_import_rejects_foreign_workspace_scope_injected_into_rows`. The test takes a valid portable export, injects a `workspace_id` field into a knowledge row, recomputes the canonical SHA-256 integrity digest, and attempts import into a database containing an existing record. Import must reject the row shape despite the valid digest; the active target record remains unchanged and no safety backup is created. This proves the portable schema does not accept caller-controlled local workspace reassignment merely because the outer document is correctly re-signed. It covers one import-table family, not every table or the full import matrix.

## Portable import scope-injection guard across populated tables — 2026-12-14

Expanded the portable-import regression to populate multiple resource families (knowledge and revisions, a document with nested chunks, memory proposal/history, and audit rows), inject a foreign `workspace_id` into every populated exported row, and recompute the canonical SHA-256 digest. Import must reject the unexpected field before replacing the target database or creating its safety backup. This broadens the prior knowledge-only regression across the populated export payload, while remaining one adversarial fixture rather than a complete per-table import matrix.


### 0.3c acceptance progress — 2026-12-14

Added route-level negative coverage for claim assessments when a caller supplies a known claim ID from another workspace: nested history read and create both return 404 after switching to the owner workspace, and persisted assessment rows remain unchanged. Evidence: test commit `c8dc7653d99f6571aa8ead662b0ae2286c4cb56d`; validation record `5eecb46e1b97e332e084fa0b4242bcf15befad9b`. This is one additional matrix cell only. No test or CI success is claimed for this unexecuted change. Issue #42 remains open; non-owner `/v1/*` stays fail-closed and no collaborator API enablement is authorized.


### 0.3c agent history route coverage — 2026-12-14

Added targeted cross-workspace route coverage for agent history: a known `run_id` from a second workspace cannot be used to retrieve `/v1/agents/events` or surface the run through `/v1/agents/runs` after switching to the owner workspace. Test commit `1d5447f1c238f9978f4ef1300ff50e5dc6b12ebd`. The test is not yet executed and exact-head CI is not confirmed. Issue #42 remains open; collaborator API access stays fail-closed.
\n\n### 0.3c evidence-assessment route isolation — 2026-12-14\n\nAdded targeted cross-workspace coverage for evidence-assessment history and creation. A known knowledge parent from a second workspace returns 404 for both operations after switching to the owner workspace, and the database confirms no extra assessment was created. Test commit `162d03de31173f0b2b611a94156df2e47e0a6f2a`. The test is not yet executed and exact-head CI is not confirmed. Issue #42 remains open; collaborator API access stays fail-closed.\n

### 0.3c workspace isolation update — 2026-12-14

Added direct foreign-claim-ID HTTP read coverage to PR #40 (`2b955a607da1ab4388b95e0697088239cd1a13ba`): a claim created in a second workspace is not resolvable through the owner workspace route. This is one additional negative-read acceptance cell. It does not enable collaborative access or satisfy Issue #42. Exact-head CI remains unverified for this commit; retain the non-owner API deny gate.


### Validation note — 2026-12-14

The exact-head CI run preceding the export privacy test import correction failed at Ruff lint only; pytest and downstream quality steps were skipped. The import grouping was corrected in `c89adb5869f9f87c9ac349e28435e137589e89ee`. Await the new exact-head CI result before counting that regression as validated. No production authorization change was made; non-owner `/v1/*` remains fail-closed.


### Claim relation route acceptance update — 2026-12-14

Added foreign-claim relation route tests in PR #40 (`83fe26f44cb86fb6ed0812cb57c70080b2c66587`): relation history lookup by a known foreign claim ID and relation creation using foreign endpoints both require HTTP 404. These are focused route acceptance cells only. Exact-head CI remains pending following a prior Ruff import-order failure and correction; non-owner `/v1/*` remains fail-closed.


### Workspace-leading memory query indexes — 2026-12-15

Added schema migration 7 with workspace-first indexes for memory proposal status/creation ordering, approved memory status/update ordering, and memory event ordering. Added fresh-schema and upgrade regression coverage. This is query-path hardening only, not completion of the workspace isolation acceptance matrix. Keep non-owner `/v1/*` fail-closed pending Issue #42.
