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
- Added schema migration 5 with a separate resource_authorship registry for all 18 portable domain resource families. The registry stores resource type/ID, workspace, actor kind/ID, visibility, and creation metadata without altering immutable domain payloads or event rows.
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

- Import compatibility refinement: portable imports intentionally do not serialize local authorship identities. Legacy direct store calls therefore omit the optional `principal_id` and preserve the historical read behavior; authenticated HTTP Knowledge routes always provide the resolved principal, activating personal-private author filtering. Workspace-scoped HTTP queries still pass `workspace_id` explicitly. Latest exact-head CI run [#47635019128](https://github.com/JoTalbot/humanity-os/actions/runs/47635019128) is running; no green status is claimed yet.


## Current batch — scoped persistence, portable identity, and acceptance validation — 2026-12-06

This section is the live status for the current branch; earlier sections are historical engineering notes.

- Workspace context is now propagated through decisions, conflicts, claims, claim/evidence assessments, reasoning and independence, memory lifecycle, documents and source verification, Agent Runtime history, answer/context/citation services, knowledge routes, and export routes. Current HTTP resource reads/writes use the resolved workspace rather than process-global state.
- Migration 5's `resource_authorship` registry is populated atomically for new core resources and idempotently backfilled for legacy rows. Portable import regenerates destination-owner authorship because local identity IDs are intentionally excluded from JSON. Immutable domain payloads, revision history, and audit events are not rewritten.
- The capability map is synchronized with the routes: ordinary read/create/update/delete capabilities are distinct; memory approval/rejection uses `memory:approve`; conflict decisions use `conflicts:resolve`; claim/evidence review and agent invocation use dedicated capabilities; workspace and knowledge exports plus auth-event access use `workspace:manage`. The non-owner `/v1/*` gate remains active and is documented as intentional.
- Portable schema 1.5.0 round-trips source-detached memory history, preserves imported private knowledge visibility for the destination owner, excludes authentication secrets, and scopes selected-workspace export. Database relationship triggers and store filters prevent cross-workspace resource access in the validated paths.
- Acceptance evidence on this branch: `.venv/bin/pytest -rs` — **301 passed, 2 skipped, 1 warning** (the two documented parser-environment skips); Ruff, Python compileall, JavaScript syntax, `git diff --check`, `pip-audit`, wheel/sdist build and metadata checks, distribution-content checks, and clean-wheel CLI/UI smoke checks passed. A manual round-trip check also covered `source_detached`, imported-private visibility, and cross-principal denial.
- The product is still local and owner-enabled, not a multi-user collaborative release. Invitations, account enrollment, workspace/member UI, remote access, password recovery, MFA, and production readiness remain out of scope/disabled.


## 2026-12-19 — auth/session integration and authorization snapshot

- Draft PR #540 combines the explicit-null Agent Runtime workspace guard with the auth/session hardening chain. Exact HEAD `dceaef463944d1fd725c06f833887b427828955f` passed CI run #2920: Ruff, JavaScript syntax, pytest, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated axe browser audit.
- The auth/session changes preserve atomic credential/session mutations and audit writes, serialize login/password rotation and rate-limit timing under SQLite write transactions, resolve browser session identity and CSRF proof together, and keep bearer identity separate from browser-cookie identity.
- Draft child PR #541 ports the snapshot-consistent workspace capability decision from PR #513 onto the validated #540 base. It checks active principal, membership, role capability, and delegated Reviewer grant within one read snapshot without a write reservation for every authorization check.
- Source PR #513 exact HEAD `ddb4743f35616a45d96709aad082c4be7e528bb1` passed CI #2853. PR #541's combined exact-head CI is still required; no combined pass is claimed here.
- These Draft candidates do not alter `main`, merge PRs, enable collaborators, or change the fail-closed non-owner `/v1/*` boundary. Issue #42 remains open for the separate owner review and consolidation decision.


## 2026-12-19 — Agent Runtime recovery validation (PRs #542–#544)

- Draft PR #542 combines the auth/session hardening candidate with snapshot-consistent workspace capability authorization. Exact HEAD `5be66ba6511884dd28fd76015cf47cc80d85d534` passed CI run #2922, including Ruff, JavaScript syntax, pytest, dependency audit, wheel/sdist build and verification, clean-wheel packaged-app smoke test, and automated axe browser audit.
- Draft PR #543 extends that exact validated base with cancellation rollback and lease recovery. Exact HEAD `757729067b3524e6969e85d5b7949cca569fd99e` passed CI run #2925 across all quality steps. Cancellation simulation does not itself prove recovery from an OS process kill.
- Draft PR #544 adds a Linux worker-process termination regression. It starts a workspace-scoped run in a separate process, terminates the process before terminal commit, waits for lease expiry, then creates a fresh store and asserts an interrupted failure plus exactly one terminal failure event.
- PR #544 targets the integration branch `test/agent-runtime-integration-base-20261219`, whose exact base is PR #543 HEAD `757729067b3524e6969e85d5b7949cca569fd99e`. After the documentation synchronization, PR #544 exact HEAD is `08536095cd335882aa37cea965cb38fa7bb2186e`.
- Exact-head CI run [#2927](https://github.com/JoTalbot/humanity-os/actions/runs/50518885210) passed on `08536095cd335882aa37cea965cb38fa7bb2186e`. Its single `quality` job completed all 13 quality steps successfully: environment setup, bubblewrap, install, Ruff, JavaScript syntax, pytest, dependency audit, wheel/sdist build, distribution verification, clean-wheel smoke test, and automated axe browser audit. This is automated accessibility evidence, not manual WCAG certification. Earlier run #2926 passed on the prior PR #544 HEAD.
- The process-kill regression covers abrupt worker termination on the Linux CI host; it is not a multi-host or network-filesystem recovery test.
- All three PRs remain Draft candidates. No PR was merged, `main` was not changed, collaborators remain disabled, and non-owner `/v1/*` remains fail-closed. Issue #42 remains open for owner review and branch-consolidation decision.


## 2026-12-19 — PR #544 exact-head validation update

- PR #544 documentation synchronization commit `231ebe91f14b7500935a3e33e8a97c327382485a` is the current exact HEAD; its base remains PR #543 HEAD `757729067b3524e6969e85d5b7949cca569fd99e`.
- Exact-head CI run [#2928](https://github.com/JoTalbot/humanity-os/actions/runs/50519066862) completed successfully on `231ebe91f14b7500935a3e33e8a97c327382485a`. All 13 quality steps passed, including pytest, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated axe browser audit.
- Automated axe results are engineering evidence only; they are not manual WCAG 2.2 AA certification. The process-kill regression covers abrupt worker termination on the Linux CI host, not multi-host or network-filesystem recovery.
- PR #544 remains Draft. PRs #542–#544 remain unmerged; `main` is unchanged, collaborators remain disabled, and non-owner `/v1/*` remains fail-closed. Issue #42 remains open for the separate owner review and branch-consolidation decision.


## 2026-12-19 — Agent Runtime process and race hardening (PRs #545–#549)

- Draft PR #545 verifies that abruptly killing a Linux worker while a lease-fenced memory-proposal transaction is open rolls back both the uncommitted proposal and its memory audit event; exact-head CI run #2931 passed.
- Draft PR #546 verifies completion versus expired-lease recovery as a single-winner process race across five independent local SQLite databases; exact-head CI run #2932 passed.
- Draft PR #547 verifies lease renewal versus expiry recovery as a single-winner process race across five independent local SQLite databases; exact-head CI run #2933 passed.
- Draft PR #548 adds bounded cleanup to both race regressions: normal join, then terminate, then kill, while skipping process objects that were never started. Exact-head CI run #2934 passed all 13 quality steps, including pytest, dependency audit, package build/verification, clean-wheel smoke test, and automated axe browser audit.
- Draft PR #549 centralizes the shared process cleanup helper and adds unit coverage for unstarted workers, normally completed workers, terminate escalation, and kill escalation. Exact-head CI is required before this refactor is considered validated.
- These tests exercise same-host Linux processes and local SQLite only. They do not establish multi-host, network-filesystem, power-loss, or storage-device guarantees.
- All candidates remain Draft. No PR is merged, main is unchanged, collaborators remain disabled, non-owner /v1/* remains fail-closed, and Issue #42 remains open for owner review.


## 2026-12-19 — owner-gated Agent Runtime plan proposals (next stacked candidate)

- PR #549 exact-head CI run #2937 passed all 13 quality steps on `9ea18c345a46c200c8d987fbc4ca3b63f0a12a76`.
- The next stacked candidate adds persisted Agent Runtime plan proposals with one to ten explicit, profile-allowlisted tool steps, bounded arguments, a SHA-256 plan digest, workspace-scoped reads, and append-only proposal/decision audit events.
- Plans begin in `awaiting_approval`. Owner approval and cancellation are explicit, mutually exclusive terminal decisions serialized with SQLite `BEGIN IMMEDIATE`. Only the owner principal can manage plans.
- Approval does not execute steps. Plan execution, autonomous scheduling, resume/retry, and side-effect orchestration remain intentionally absent in this increment. Existing explicit one-tool invocation is unchanged.
- Exact-head CI is required before this candidate is considered validated. It remains Draft and is stacked on PR #549; no merge, release, or deployment is performed.
- `main` remains unchanged, collaborators remain disabled, non-owner `/v1/*` remains fail-closed, and Issue #42 remains open for owner review.


## 2026-12-19 — Agent Runtime plan execution control foundation (PR #551 candidate)

- PR #550 exact-head CI run #2939 passed all 13 quality steps on `4bd00575d325f77b7a22719e85e0bec2dadb3420`, including pytest, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and WCAG 2.2 A/AA browser audit.
- The next stacked candidate adds internal SQLite control state for approved plans: ordered per-step records, worker-bound lease tokens, lease expiry recovery that fails closed without automatic retry, explicit owner confirmation checkpoints, cancellation that revokes unfinished step leases, and append-only audit events.
- This is not an executor: no tools are invoked, no background worker or scheduler is started, and no HTTP execution endpoints are exposed. A future executor must cooperatively enforce cancellation and lease ownership around side effects and receive separate API/security/crash-recovery coverage.
- Exact-head CI is required. The candidate remains Draft and is stacked on PR #550; no merge, release, or deployment is performed.
- `main` remains unchanged, collaborators remain disabled, non-owner `/v1/*` remains fail-closed, and Issue #42 remains open for owner review.
