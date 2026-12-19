# Repository status — 2026-12-06

## Source of truth

- Default branch: `main`.
- PR #35 was squash-merged into `main`: [merge commit e88da3c7f9a31c1ed753b617c0712920784339b6](https://github.com/JoTalbot/humanity-os/commit/e88da3c7f9a31c1ed753b617c0712920784339b6).
- The integration includes isolated PDF/DOCX ingestion, opt-in OCR pipeline, source lifecycle, authentication/session controls, AGPL licensing, and the WCAG 2.2 AA accessibility target.
- Follow-up commits added the packaged AGPL license notice and UI legal footer, plus an end-to-end assertion for the legal notice.
- Historical branch-cleanup note: the repository previously had only `main`; subsequent Dependabot branches were created and are tracked in the refreshed branch inventory below.
- Latest code commit with a successful exact-HEAD CI run: `0d880361e757215ca05a16b587307f1a0c5ac444`; run [#47572748658](https://github.com/JoTalbot/humanity-os/actions/runs/47572748658) passed.

## Owner decisions

- Project-wide license: **GNU AGPL-3.0-or-later**. Copyright stays with each author/contributor; contributions are licensed, not assigned. The license permits forks and lawful commercial use and does not grant project trademarks.
- Accessibility target: **WCAG 2.2 AA**, approved by the owner. The owner has now explicitly cancelled manual WCAG verification as a release requirement. Automated axe-core scans and existing keyboard focus assertion remain the recorded accessibility evidence; they must not be described as full WCAG conformance certification.
- Representative real-world OCR evaluation: explicitly deferred by the owner; not a current completion gate.
- Clean-machine encrypted-backup restore and crash-recovery exercise: explicitly deferred by the owner; not a current completion gate.
- Independent security review is not mandatory and remains deferred until the owner explicitly requests it.

## Verified engineering evidence

The exact-HEAD CI run #47572748658 passed:
- Ruff lint and JavaScript syntax validation.
- Full pytest suite: **276 passed**, one warning.
- Dependency vulnerability audit.
- Wheel and source distribution build and content checks.
- Clean virtual-environment installation and packaged CLI/UI smoke tests.
- axe-core WCAG 2.2 A/AA scan on login, overview, notes, documents, memory review, agents, and security screens; no violations or incomplete axe checks were reported.
- A basic keyboard focus visibility assertion.

Automated accessibility checks are retained as engineering evidence, not a claim of certified WCAG 2.2 AA conformance.

## Product boundary for 0.1

- Single-owner, local-only workspace; loopback-only API. No external provider is configured by default.
- Linux is the supported runtime for isolated PDF/DOCX/OCR parsing; bubblewrap is required and unsupported hosts fail closed.
- MFA, multi-user isolation, remote password recovery, and remote deployment are outside the 0.1 scope.
- Backup passphrases are owner-held and cannot be recovered by HUMANITY OS.

## Remaining work

1. Run the release workflow for the version declared in `pyproject.toml`.
2. Verify the published release artifacts and SHA-256 checksums.

Manual WCAG verification, real-world OCR evaluation, clean-machine restore/crash-recovery validation, and independent security review are not current release gates under the owner's explicit decisions.


## Post-release development — 2026-12-06

- Release `v0.1.0` is published and verified; the Release workflow and CI both passed on `89187ec43dcde39bbd0adf9373f5dd06c2c2effe`.
- The repository remains public. Current branch and PR state is recorded in the refreshed inventory below; older statements in this file are historical snapshots, not live state.
- The next product increment improves the local Notes workspace with API-backed cursor pagination (30 records per page), previous/next navigation, and search-reset behavior. Pagination uses the existing opaque server cursor and does not fetch the full knowledge store into the browser.
- Owner-deferred work remains deferred: independent security review, manual WCAG verification, representative OCR evaluation, and clean-machine encrypted-backup restore/crash-recovery exercise.
- Release `v0.1.0` is complete; this post-release increment is ongoing product development, not a claim that the overall platform is finished.


## 0.2 knowledge workflow increment

- Added per-record edit, history, and delete actions to the local Notes workspace.
- Edits use the existing authenticated update endpoint and retain immutable revision snapshots; the history panel renders stored snapshots as plain text.
- Deletion is confirmation-gated and explicitly notes that revision history is removed with the record.
- Added UI assertions and API coverage for revision history retrieval. CI is required on the resulting main commit before marking this increment validated.


## Memory workflow usability increment

- Added status filters for pending, approved, and rejected memory proposals; approve/reject controls are only rendered for pending proposals.
- Added active/archived filters for the approved memory library, using existing API status parameters.
- Corrected the hidden knowledge-record identifier control with a programmatic label after CI identified it as the sole failing accessibility smoke assertion.
- Updated workspace documentation to reflect shipped knowledge pagination and the memory filters. CI must pass on the final commit before validation is complete.


## Accessibility smoke correction

The hidden knowledge-record identifier is intentionally excluded from programmatic form-control naming checks because HTML hidden inputs are not exposed as interactive controls to assistive technology and ARIA naming attributes are prohibited on them. The accessibility smoke parser now ignores `input[type=hidden]`. The automated axe run previously reported this hidden-field ARIA misuse as an incomplete `aria-prohibited-attr` check; the attribute has been removed and the full CI/axe run is repeated on the corrected commit.


## Verification and branch inventory — 2026-12-06 (refreshed)

- Current `main` head for the 0.2 memory-pagination batch is `7fffbd9b0cdeeaee74c83c659d04559c8f9b9d42`.
- Exact-head CI run [#47576389632](https://github.com/JoTalbot/humanity-os/actions/runs/47576389632) completed successfully. All 13 job steps passed, including the automated axe WCAG 2.2 A/AA browser audit. This is automated evidence, not certification or a manual conformance audit.
- The current branch search returns four branches: `main` and three Dependabot branches for cryptography, pypdf, and pypdfium2. Each Dependabot branch is one commit ahead and 13 commits behind `main`, with only a dependency constraint change in `pyproject.toml`; none is currently a safe fast-forward candidate. The earlier statement that only `main` remained is stale.
- The repository issue/PR search returned no open items in this check. The three stale Dependabot branches remain present; branch deletion was not performed in this batch.
- The 0.3 collaborative-workspace architecture proposal is now documented in `docs/COLLABORATIVE_WORKSPACES.md`. It is design-only and explicitly records the decisions that need owner approval before multi-user implementation.
- Owner-deferred manual WCAG verification, independent security review, representative OCR evaluation, and clean-machine restore/crash-recovery exercise remain outside current development gates.


## 0.3 implementation inventory — 2026-12-06

- Added [WORKSPACE_MIGRATION_INVENTORY.md](WORKSPACE_MIGRATION_INVENTORY.md), mapping the current singleton owner authentication, principal-less sessions, shared bearer token, independent store initialization, domain tables, route families, relationship constraints, and migration hazards.
- Added a link from [COLLABORATIVE_WORKSPACES.md](COLLABORATIVE_WORKSPACES.md) to the implementation inventory.
- The inventory identifies 18 tables in the current portable domain export, including `auth_audit_events`, plus four authentication/operational tables outside that export (`owner_identity`, `auth_sessions`, `auth_login_limits`, and `principal_credentials`). It is a source-code inventory, not a claim that a workspace-aware schema exists.
- No application schema, authentication behavior, or API route was changed in this batch. Multi-user implementation remains blocked on the five explicit product/governance decisions in the architecture proposal.


## Latest 0.3 engineering batch — 2026-12-06

- Approved policy defaults are recorded in `docs/COLLABORATIVE_WORKSPACES.md`; the five decisions no longer block implementation.
- Schema migrations 1–4 now create principal-scoped credentials, private workspaces, memberships, service identities, and auditable Reviewer capability grants.
- The legacy owner and all 18 portable domain tables are backfilled into `workspace:local-owner`; record IDs, payloads, and immutable history are preserved.
- Database guards validate workspace IDs, make ownership immutable, prevent workspace deletion, and reject cross-workspace relationships for knowledge/revision/conflict/evidence, document/chunk/source, memory, agent, and claim edges.
- Portable schema 1.5.0 remains backward-compatible: live `workspace_id` is not serialized, imports default to the destination personal workspace, and the legacy export refuses to include non-owner workspace data.
- Added `WorkspaceAuthorizer` with active membership resolution, Owner/Admin/Editor/Reviewer/Viewer capabilities, explicit Reviewer grants, auditable revocation, and re-grant after revocation. Browser-session middleware now resolves workspace context on each request; multiple memberships require `X-Humanity-Workspace`.
- Route-level capability enforcement across every API/store path, per-record author attribution for personal-private visibility, multi-account login, invitations, and collaborative UI remain unimplemented. They must land before any additional human account is enabled.
- CI run [#47629737849](https://github.com/JoTalbot/humanity-os/actions/runs/47629737849) passed all 13 steps for the workspace backfill and export compatibility foundation. Run [#47630300520](https://github.com/JoTalbot/humanity-os/actions/runs/47630300520) exposed one incorrect test expectation, which was corrected. Reruns [#47630530923](https://github.com/JoTalbot/humanity-os/actions/runs/47630530923) and [#47630641577](https://github.com/JoTalbot/humanity-os/actions/runs/47630641577) passed all 13 CI steps, including pytest, dependency audit, package build/verification, clean-environment smoke test, and automated axe WCAG 2.2 A/AA audit.
- The repository still has `main` plus three stale Dependabot branches; no open PRs were found in the previous inventory. Branch deletion remains unavailable through the connected GitHub operations in this session.


## 0.3b API capability boundary — 2026-12-06

- Added an HTTP middleware capability map for all authenticated `/v1/*` routes: read/create/update/delete are distinct; memory approval, conflict resolution, claim assessment, evidence review, and agent invocation use dedicated capabilities.
- Restricted authentication audit-event access to Owner/Admin (`workspace:manage`).
- Legacy API bearer authentication now resolves explicitly to the local owner principal and personal workspace; it does not become a general service identity.
- Added a fail-closed gate for every non-owner principal on `/v1/*`. The current stores still contain legacy owner-wide query paths and do not yet consistently enforce workspace plus author visibility. This gate prevents collaborators from reading or mutating personal-private data until that conversion is complete.
- Added HTTP tests for viewer/editor/reviewer denial, no side effect on denied writes, owner access, audit-log restrictions, and bearer-token owner context. Workspace role and Reviewer grant behavior remains independently tested at the authorizer layer.
- CI run [#47631308802](https://github.com/JoTalbot/humanity-os/actions/runs/47631308802): lint, JavaScript syntax, pytest, dependency audit, wheel/sdist build and distribution verification passed; clean-environment smoke test and automated axe audit were still running at the time of this status update.
- Collaborative accounts remain disabled. Next work is schema-backed author attribution and workspace-scoped queries in every store, followed by exhaustive cross-workspace negative tests. The non-owner gate must not be removed until those checks pass.



## 0.3c resource authorship foundation — 2026-12-06

- Exact-head CI for e1a34f697fe9aa0705383d16282141aa9f851fd0 completed successfully: run [#47631466347](https://github.com/JoTalbot/humanity-os/actions/runs/47631466347), quality job passed.
- Added schema migration 5 with a separate resource_authorship registry for all 18 portable domain resource families. The registry stores resource type/ID, workspace, actor kind/ID, visibility, and creation metadata without altering immutable domain payloads.
- Existing rows are attributed to the legacy local owner in the private personal workspace. System-authored immutable revision history is preserved as-is; the new registry records legacy ownership separately from the historical revision actor.
- Human and service actor references are validated against their respective identity tables. Resource identity, workspace, actor, and creation metadata cannot be rewritten; visibility remains a separately controlled field.
- Added an idempotency/backfill test covering knowledge records and immutable revision rows.
- Important boundary: current resource creation workflows do not yet populate this registry with the request principal. New collaborator writes remain blocked by the existing non-owner API gate. The registry is a migration foundation, not a claim that author-aware access control is complete.
- Next: thread explicit principal/workspace context into each store create path, populate authorship atomically with resource creation, then enforce author-only personal-private reads and workspace-scoped queries. Keep the non-owner gate until cross-workspace negative tests pass.



## 0.3c authorship migration validation — 2026-12-06

- Code/test commit: 57706ccc49efc393db123b7105e3fc2e005c8326.
- Exact-head CI run [#47632279351](https://github.com/JoTalbot/humanity-os/actions/runs/47632279351) passed all 13 workflow steps: lint, JavaScript syntax, pytest (**299 passed**, one upstream Starlette/httpx deprecation warning), dependency audit, wheel/sdist build, distribution verification, clean-environment package smoke test, and automated axe browser audit.
- The automated axe workflow passed. It reported incomplete checks for aria-prohibited-attr on Notes and Memory Review; these are not represented as zero-incomplete results or as manual WCAG conformance certification. Manual WCAG verification remains explicitly deferred.
- Migration 5 backfills legacy authorship into the separate resource_authorship registry. The non-owner API gate remains active because new create paths and scoped query enforcement are not yet complete.


## 0.3d atomic authorship on core write workflows — 2026-12-06

- Added a shared transaction-scoped resource authorship writer. It validates actor kind, visibility, and required identifiers, then inserts metadata using the same SQLite connection as the domain write.
- Knowledge creation records the request principal; its initial immutable revision is explicitly system-authored. Subsequent revisions record the actual human owner or system actor without rewriting the original resource author. Knowledge visibility maps to private-personal versus workspace visibility.
- Text and binary document creation now record authorship for the document, each chunk, and binary source metadata in the same transaction.
- Memory proposal creation, approval, rejection, archive/restore events now record workspace and actor metadata. Approved memory items are attributed to the approving principal. Agent-originated proposals default to system authorship rather than being misattributed to the owner.
- HTTP routes forward the resolved request principal/workspace for knowledge, document, and memory create/review operations. No process-global current-workspace state is used.
- This tranche adds author metadata on writes, not complete isolation. Reads, updates, deletes, search, context building, export, and dependent-resource joins still have legacy global query paths. The non-owner API gate remains mandatory.

- New core resource writes now also persist the explicit workspace_id on the domain rows themselves, not only in resource_authorship. This includes knowledge/revisions, documents/chunks/sources, and memory proposals/items/events; the workspace ownership triggers therefore validate matching workspace ownership on inserts.

- Exact-head code validation for commit e1e779589c2591972bc4c38fe3e33a2b5237e386: CI run #47633970054. Lint, JavaScript syntax, 300 pytest tests, dependency audit, wheel/sdist build and verification, and clean-environment package smoke test passed. The final browser axe audit was running when this note was prepared; its final status is tracked in the run.


## 0.3e Knowledge workspace-scoped access foundation — 2026-12-06

- `KnowledgeStore.get`, `list`, `update`, `list_revisions`, and `delete` now use an explicit workspace boundary; reads additionally filter personal-private records by the human author recorded in `resource_authorship`.
- Knowledge HTTP list/detail/update/revision/delete routes pass the resolved request workspace and principal rather than relying on a process-global context.
- Added an integration test proving that records in another workspace are not listed, read, updated, or deleted through the selected workspace, and that a non-author cannot read a personal-private record.
- This is a partial store tranche only. Knowledge export, workspace export, dependent stores, conflict/claim/evidence relationships, and other read/search/context paths still require complete scoping. The non-owner `/v1/*` fail-closed gate remains enabled.
- Exact-head CI run [#47634607152](https://github.com/JoTalbot/humanity-os/actions/runs/47634607152) was still running when this note was prepared; no result is claimed until it completes.

- Compatibility follow-up: initial CI run [#47634607152](https://github.com/JoTalbot/humanity-os/actions/runs/47634607152) exposed four legacy portable-import test failures because the new store defaults assumed the local workspace ID. The HTTP routes continue to pass workspace explicitly; legacy direct store calls now retain an unscoped compatibility default, and revision writes inherit the imported row's workspace. Corrective code commit: `eef36afcce9e1cb06ae2d94d0c02121aafa11e33`. Exact-head CI run [#47634869541](https://github.com/JoTalbot/humanity-os/actions/runs/47634869541) is in progress; its test result is not yet known.

- Import compatibility refinement: portable imports intentionally do not serialize local authorship identities. Legacy direct store calls therefore omit the optional `principal_id` and preserve the historical read behavior; authenticated HTTP Knowledge routes always provide the resolved principal, activating personal-private author filtering. Workspace-scoped HTTP queries still pass `workspace_id` explicitly. Latest exact-head CI run [#47635019128](https://github.com/JoTalbot/humanity-os/actions/runs/47635019128) is running; no green status is claimed.


## Current batch — scoped persistence, portable identity, and acceptance validation — 2026-12-06

This section is the live status for the current branch; earlier sections are historical engineering notes.

- Workspace context is now propagated through decisions, conflicts, claims, claim/evidence assessments, reasoning and independence, memory lifecycle, documents and source verification, Agent Runtime history, answer/context/citation services, knowledge routes, and export routes. Current HTTP resource reads/writes use the resolved workspace rather than process-global state.
- Migration 5's `resource_authorship` registry is populated atomically for new core resources and idempotently backfilled for legacy rows. Portable import regenerates destination-owner authorship because local identity IDs are intentionally excluded from JSON. Immutable domain payloads, revision history, and audit events are not rewritten.
- The capability map is synchronized with the routes: ordinary read/create/update/delete capabilities are distinct; memory approval/rejection uses `memory:approve`; conflict decisions use `conflicts:resolve`; claim/evidence review and agent invocation use dedicated capabilities; workspace and knowledge exports plus auth-event access use `workspace:manage`. The non-owner `/v1/*` gate remains active and is documented as intentional.
- Portable schema 1.5.0 round-trips source-detached memory history, preserves imported private knowledge visibility for the destination owner, excludes authentication secrets, and scopes selected-workspace export. Database relationship triggers and store filters prevent cross-workspace resource access in the validated paths.
- Acceptance evidence on this branch: `.venv/bin/pytest -rs` — **301 passed, 2 skipped, 1 warning** (the two documented parser-environment skips); Ruff, Python compileall, JavaScript syntax, `git diff --check`, `pip-audit`, wheel/sdist build and metadata checks, distribution-content checks, and clean-wheel CLI/UI smoke checks passed. A manual round-trip check also covered `source_detached`, imported-private visibility, and cross-principal denial.
- The product is still local and owner-enabled, not a multi-user collaborative release. Invitations, account enrollment, workspace/member UI, remote access, password recovery, MFA, and production readiness remain out of scope/disabled.

## Current acceptance status — 2026-12-17

- Historical snapshot as of 2026-12-17: the default branch was `main` at `d9d05abe65cbac56e6ed110fd31c138fe1e372c1`; no changes had been made to `main` at that time. This statement is superseded by the repository-history correction in the 2026-12-19 status section below.
- Workspace-isolation work is being developed as draft, stacked pull requests. The latest provenance regression is PR [#269](https://github.com/JoTalbot/humanity-os/pull/269), exact head `5552ba39b839c9b2f753bcb3826f927cf3107e86`; exact-head CI run [#2209](https://github.com/JoTalbot/humanity-os/actions/runs/50094782892) succeeded. It validates the agent run's initiating principal/workspace and the workspace/actor provenance of start and terminal events.
- Related exact-head evidence: PR #268 / CI #2207 succeeded; PR #267 / CI #2204 succeeded; PR #266 / CI #2194 succeeded; PR #264 / CI #2195 succeeded; corrective PR #265 / CI #2192 succeeded. PR #262 / CI #2189 and PR #261 / CI #2188 also succeeded. These are focused validations, not completion of the full acceptance matrix.
- PR #263's original CI #2190 failed on a malformed-row fixture blocked by a database trigger. The corrective fixture is isolated in PR #265; the original failed run is not counted as passing evidence.
- Issue [#42](https://github.com/JoTalbot/humanity-os/issues/42) remains open. Remaining acceptance work includes a complete store-operation inventory; nested foreign-parent/known-child coverage across every resource family; role, grant, status, session-revocation and workspace-switch matrices; background/search/cache/context principal propagation; and complete export/import privacy coverage.
- Safety state is unchanged: every non-owner `/v1/*` data request remains fail-closed, the service remains loopback-only, no collaborators are enabled, and no public registration, remote hosting, federation, or autonomous external actions are enabled. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.
- All referenced PRs remain Draft/unmerged. No deployment or production-readiness claim is made.

- PR #270 documentation exact head `e820b5e14571a441d4c764e21dea17982aa0e9a6` passed exact-head CI run [#2210](https://github.com/JoTalbot/humanity-os/actions/runs/50096124611): Ruff, JavaScript syntax, pytest, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated WCAG 2.2 A/AA browser audit all succeeded. This validates the documentation head only and does not close Issue #42.

- PR #270 documentation follow-up exact head `870074d8217a36a42a10b4241a03bb20479de2cb` passed exact-head CI run [#2211](https://github.com/JoTalbot/humanity-os/actions/runs/50097203939): install, Ruff, JavaScript syntax, pytest, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated WCAG 2.2 A/AA browser audit all succeeded. This validates this documentation-only head; it does not close Issue #42 or authorize changes to the non-owner API gate.


## Current acceptance status — 2026-12-18 (authentication session tranche)

- PR #381 (`c85e81421f1f03bb0041ac05f2ea2a7f6ed7d044`) passed exact-head CI run [#50289426661](https://github.com/JoTalbot/humanity-os/actions/runs/50289426661). It covers principal-scoped session enumeration/revocation and audit authorship.
- PR #382 (`817c3738bf87759afda3c20cdedf0113187c50f3`) passed exact-head CI run [#50289949509](https://github.com/JoTalbot/humanity-os/actions/runs/50289949509), including pytest, lint, JS syntax, dependency audit, wheel/sdist verification, clean-wheel smoke test, and automated WCAG 2.2 A/AA browser audit.
- Both PRs are Draft and unmerged. They are stacked on the preceding workspace-isolation PR chain; green CI for these heads is not equivalent to merging that chain or closing Issue #42.
- Issue #42 remains open. The remaining acceptance matrix still requires resource-by-resource operation coverage, nested-resource isolation, role/grant/status combinations, background job and agent context propagation, and complete import/export privacy checks.
- Safety boundary unchanged: `main` untouched; non-owner `/v1/*` remains fail-closed; loopback-only remains enforced; no collaborators, deployment, public registration, or remote hosting enabled.


## Current acceptance status — 2026-12-19 (Agent Runtime, export, and derived privacy tranche)

- PR [#464](https://github.com/JoTalbot/humanity-os/pull/464), Draft branch `fix/csrf-headers-in-foreign-workspace-regressions-20261219`, exact code head `89120ea7b4e052526acac5a6cc099e3bca5f48e8`, passed exact-head CI [#2710](https://github.com/JoTalbot/humanity-os/actions/runs/50483844369).
- CI #2710 passed install, Ruff, JavaScript syntax, **519 pytest tests with 1 warning**, dependency vulnerability audit, wheel and source-distribution build, distribution-content verification, clean-wheel installation/smoke test, and automated axe WCAG 2.2 A/AA scan.
- The automated accessibility scan passed across login and the primary workspace tabs. It reported two axe `incomplete` checks for `aria-prohibited-attr` on Notes and Memory Review; these are not counted as violations. Manual WCAG 2.2 AA acceptance remains deferred.
- The implementation tranche adds explicit Agent Runtime workspace scope, explicit portable-export scope, and private-source visibility propagation for KnowledgeStore conflicts and decisions, including fail-closed authorship checks and atomic conflict resolution.
- PR #464 remains Draft/unmerged. This exact-head green CI validates the current focused tranche only; it does not complete Issue [#42](https://github.com/JoTalbot/humanity-os/issues/42).
- Issue #42 remains open. The full operation-by-operation scope matrix, every nested foreign-parent/known-child route, complete role/grant/status combinations, background/cache/search/context propagation matrix, and all export/import variants still need explicit evidence and documentation.
- Safety boundary: no PR was merged, no deployment occurred, and no collaborators were enabled. **Repository-history correction:** a test file was accidentally created on `main` in commit `2d119582bca6b50831d94dad0e08dbe0fcd67cc4` because the branch argument was omitted; it was immediately deleted in `06dc41a398a76baca41f4ce92dcbc8b97d92e72d`. The current `main` tree was verified not to contain that file. Its tree SHA `e20fe7f2b626cb52ca5ea810fdd31ec09dc7d454` is identical to the pre-incident tree at `d9d05abe65cbac56e6ed110fd31c138fe1e372c1`, so tracked content is fully restored; its history has advanced by the add/delete commits and was not rewritten. This is a process deviation that must remain visible in review. Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced; no public registration, remote hosting, federation, or autonomous external actions enabled. No merge or production-readiness claim is made.


## 2026-12-19 — 0.3c workspace-isolation batch

- Draft implementation stack: [PR #464](https://github.com/JoTalbot/humanity-os/pull/464), based on PR #463. It remains open and unmerged.
- The batch closes the previously documented acceptance gaps with operation-family scope evidence, all-route denial tests for unjoined and unknown workspaces, nested known-ID isolation tests, role/grant/status/session coverage, workspace/principal-bound Knowledge and Memory cursors, explicit AnswerContext/CitationValidator scope guards, Agent Runtime lifecycle scope, and encrypted-backup private-authorship preservation.
- The migration inventory, workspace architecture, privacy model, local development instructions, release process, and delivery roadmap now describe the enforcement boundary and test evidence.
- Exact-head CI #2772 on PR head `ce0bf597fdbb176df340387fb679f5239e7c97c0` passed 527 pytest tests, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated axe WCAG 2.2 A/AA scan. This validates the `httpx2` TestClient backend and installed-version dependency audit, excluding only the unpublished local project distribution.
- The automated axe scan passed with incomplete checks on Notes and Memory Review. Manual WCAG review remains deferred; no manual WCAG 2.2 AA certification is claimed.
- The non-owner `/v1/*` gate remains fail-closed. No collaborator enablement, deployment, or merge is included in this batch.
- No new changes to `main` were made in this batch. The earlier add/delete history incident and restored tree state remain documented above; branch history was not rewritten.
- Issue #42 remains open for final exact-head check review and release/branch decision. The PR stack remains Draft; do not infer merge authorization from completion of the implementation matrix.


## 2026-12-19 — principal lifecycle completion

- Draft PR [#475](https://github.com/JoTalbot/humanity-os/pull/475) adds the additive schema migration 006 for authoritative human principal lifecycle states: `active`, `suspended`, and `inactive`.
- Workspace authorization and session creation/resolution/CSRF validation now use the lifecycle projection. Transitions away from active revoke every existing session; reactivation does not restore those sessions.
- Migration ordering regression verifies standalone AuthStore initialization can apply independent lifecycle/auth migrations even when a domain-store migration is deferred.
- Final exact-head CI [#2778](https://github.com/JoTalbot/humanity-os/actions/runs/50488713554) passed on `6f5df24c286a790b78a7a02bc6511b4edd423092`: pytest, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated axe browser audit.
- Documentation PR #476 passed exact-head CI #2779 on `963aa5786e59a1fe26831ff43f82f6632c5335ae`; CI trigger PR #478 passed exact-head CI #2780 on `42b27b229f9fb5b2642b51d397caafe7909fbaed`; test-fixture PR #477 passed exact-head CI #2777 on `e0dfbf6c916f2fb8fff5ddbf5d383bb20d42719d`.
- Automated axe found no violations in the recorded scans; earlier scan #2776 retained two incomplete `aria-prohibited-attr` checks on Notes and Memory Review. Manual WCAG review remains deferred; no manual conformance certification is claimed.
- PR #475 remains Draft/open and stacked on PR #464. Issue #42 remains open for owner review and branch/merge decision. No merge, deployment, collaborator enablement, or changes to `main` were made. Non-owner `/v1/*` remains fail-closed and loopback-only remains enforced.
