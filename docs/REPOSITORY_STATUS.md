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


## Release 0.2.0 — published

- The project version in `pyproject.toml` is `0.2.0`, and the release is
  published from tag `v0.2.0`, which points at commit
  `b1f34cd65ae01e3c5fa182a4c7a921f5b22e6d74`. That commit is reachable from
  `main` and carries the reviewed version bump.
- `0.2.0` is the HUMANITY ONE usability and knowledge workflow increment:
  server-cursor pagination across the knowledge workspace, per-record editing
  with immutable revision history, and memory proposal status filters with
  approve/reject controls.
- The 0.3 collaborative-workspace foundations are present in the tree — the
  authorship registry, workspace context resolution, and the capability model —
  but the non-owner API surface stays fail-closed, and two items of the 0.3c
  checklist are still open. `0.2.0` therefore does not represent collaborative
  workspaces as a released capability.
- Published evidence: release workflow run `52292970305` completed with the
  validation job and the publish job successful; the GitHub Release `v0.2.0`
  was published on 2026-12-28 with the wheel
  `humanity_os-0.2.0-py3-none-any.whl`, the sdist
  `humanity_os-0.2.0.tar.gz` and the checksum manifest `SHA256SUMS`; both
  distributions carry a signed attestation bound to the tagged commit, and
  `sha256sum --check SHA256SUMS` verifies the published assets.
- The first push of the `v0.2.0` tag pointed at commit `9dfaacca`, and its
  release run failed in the publish step: that job has no checkout, so `gh`
  could not resolve the repository and no release was created. The publish
  step was fixed in `b1f34cd6`, the tag was re-pointed at that commit, and
  run `52292970305` published the release from it.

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
- Schema migrations 1–6 now create principal-scoped credentials, private workspaces, memberships, service identities, auditable Reviewer capability grants, local account handles, and workspace invitations.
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


## Historical engineering batch — scoped persistence and portable identity — 2026-12-06 (superseded by PR #40 status below)

This section is the live status for the current branch; earlier sections are historical engineering notes.

- Workspace context is now propagated through decisions, conflicts, claims, claim/evidence assessments, reasoning and independence, memory lifecycle, documents and source verification, Agent Runtime history, answer/context/citation services, knowledge routes, and export routes. Current HTTP resource reads/writes use the resolved workspace rather than process-global state.
- Migration 5's `resource_authorship` registry is populated atomically for new core resources and idempotently backfilled for legacy rows. Portable import regenerates destination-owner authorship because local identity IDs are intentionally excluded from JSON. Immutable domain payloads, revision history, and audit events are not rewritten.
- The capability map is synchronized with the routes: ordinary read/create/update/delete capabilities are distinct; memory approval/rejection uses `memory:approve`; conflict decisions use `conflicts:resolve`; claim/evidence review and agent invocation use dedicated capabilities; workspace and knowledge exports plus auth-event access use `workspace:manage`. The non-owner `/v1/*` gate remains active and is documented as intentional.
- Portable schema 1.5.0 round-trips source-detached memory history, preserves imported private knowledge visibility for the destination owner, excludes authentication secrets, and scopes selected-workspace export. Database relationship triggers and store filters prevent cross-workspace resource access in the validated paths.
- Acceptance evidence on this branch: `.venv/bin/pytest -rs` — **301 passed, 2 skipped, 1 warning** (the two documented parser-environment skips); Ruff, Python compileall, JavaScript syntax, `git diff --check`, `pip-audit`, wheel/sdist build and metadata checks, distribution-content checks, and clean-wheel CLI/UI smoke checks passed. A manual round-trip check also covered `source_detached`, imported-private visibility, and cross-principal denial.
- This was the pre-0.3c enrollment snapshot. PR #40 subsequently implemented local invitations, account enrollment, workspace/member UI, and membership administration; these remain unreleased behind the non-owner API deny gate. Remote access, password recovery, MFA, and production readiness remain out of scope.


## Post-PR #39 integration and 0.3c preparation — 2026-12-07

- PR #39, `Enforce workspace-scoped resource access`, was squash-merged as `d0057ccf83a1ea3d7c641bdbfadd5c381a952804`.
- Exact-main CI run [#47717483368](https://github.com/JoTalbot/humanity-os/actions/runs/47717483368) completed successfully. All 13 quality steps passed, including Ruff, JavaScript syntax, pytest, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated axe browser audit.
- PR #39 adds workspace-scoped resource access across agent/document/memory/knowledge paths and regression tests for document and memory isolation, owner-password restrictions, private revision history, and deletion behavior.
- Added [WORKSPACE_ONBOARDING.md](WORKSPACE_ONBOARDING.md) as the implementation contract for 0.3c: single-use expiring invitations, local principal handles, atomic enrollment, multi-principal login, Owner-only membership administration, workspace selection, and required negative tests.
- At the time of this preparation note, implementation had not yet begun. The later PR #40 section below supersedes that status. The fail-closed non-owner API gate remains mandatory.
- Current branch inventory contains `main`, the merged PR head branch `arena/ec01dc9b-humanity-os`, and three Dependabot branches for cryptography, pypdf, and pypdfium2. The latter four refs are not part of the release source of truth. Branch deletion and Dependabot PR merges were not performed.
- Open Dependabot PRs #36–#38 remain unmerged and require their own exact-head compatibility checks and explicit merge authorization.
- Next implementation milestone: deliver 0.3c in the sequence and acceptance order documented in [WORKSPACE_ONBOARDING.md](WORKSPACE_ONBOARDING.md). Keep loopback-only operation, defer recovery/MFA and remote hosting, and do not relax the non-owner API gate as part of the first enrollment implementation.


## 0.3c backend implementation — PR #40

- Added schema migration 6 for unique principal handles and workspace invitations.
- Added an enrollment service with 256-bit random invitation tokens, SHA-256 digest-only storage, expiry, revocation, atomic one-time consumption, and atomic principal/credential/membership creation.
- Added Owner-session-only invitation create/list/revoke endpoints and loopback-only invitation acceptance.
- Added account-handle login using Argon2id credentials, opaque principal-bound sessions, and per-handle plus per-source-IP throttling. The legacy owner password login remains compatible.
- New accounts can authenticate, and the local UI now includes invitation acceptance, People & Access, Reviewer capability controls, and active-membership workspace selection. Owner-only member listing and role/status updates are implemented, with a transactional guard against demoting or suspending the last active Owner. Invitations are restricted to Editor, Reviewer, and Viewer; Admin promotion is a separate Owner action, and ownership transfer is deliberately unavailable pending a dedicated atomic workflow. The non-owner API deny gate remains active until the full collaborative role and data-isolation matrix is validated.
- Exact-head CI run [#47738589811](https://github.com/JoTalbot/humanity-os/actions/runs/47738589811) passed on `0df2bb2281b1b536433f4759698932024d2a415e`, including all 13 quality steps. This run validates the role-boundary hardening and regression tests. PR #40 remains open and unmerged.


## 0.3c role-boundary hardening — 2026-12-07

- Invitation creation now accepts only Editor, Reviewer, and Viewer, matching the onboarding contract. Admin promotion remains an explicit Owner-controlled membership change.
- Membership updates cannot assign Owner to a non-owner account; ownership transfer requires a separate dedicated atomic workflow. Existing Owners remain Owners unless a future explicit transfer flow is implemented.
- The invitation form and member-role editor reflect these constraints. Regression tests cover rejected Admin/Owner invitations, rejected implicit ownership transfer, and UI choices.
- Workspace selection and People & Access UI were verified in the branch; they are no longer listed as outstanding. The non-owner `/v1/*` gate remains intentionally closed pending full data-isolation validation.

## 0.3c explicit API authorization policy — 2026-12-07

- Replaced verb-based fallback authorization for `/v1/*` with an explicit registry keyed by exact FastAPI route template and HTTP method.
- Every registered API route must now be deliberately classified as read, create, update, delete, workspace management, or a dedicated review/agent capability. A newly added route or unreviewed method remains denied until policy is added.
- Added a regression test that enumerates all registered `/v1/*` route/method pairs and fails if any are unclassified; additional assertions cover sensitive review, agent invocation, export, and CRUD capabilities.
- The non-owner `/v1/*` fail-closed gate remains in place. This policy hardening does not enable collaborator access or remote hosting; the full resource/author/cross-workspace isolation matrix is still required before that gate can be removed.
- Code commit: `7504d97e466264c9cb5bbcf4447ffa4fb6694fcb`; route-policy tests commit: `5ba4749d675dd4ca77f79acda6c608c60c21e814`.
- Exact-head CI run [#47739226569](https://github.com/JoTalbot/humanity-os/actions/runs/47739226569) passed all 13 quality steps on the route-policy code-and-test commit, including **327 passed** in pytest, dependency audit, distribution build/verification, clean-environment smoke test, and automated axe browser audit.
- The current documentation head `ab0901b33b3c0a35588256cce4f5c21eba27f067` also passed all 13 quality steps in exact-head CI run [#47739280372](https://github.com/JoTalbot/humanity-os/actions/runs/47739280372).


## 0.3c membership lifecycle hardening — 2026-12-07

- Active Owner checks now require both an active membership and an active principal identity, including direct enrollment-store calls.
- Invitation redemption revalidates the inviter's active principal and active Owner membership inside the same transaction. Invitations cannot be redeemed after their creator loses that authority.
- Revoked memberships are terminal: suspended memberships may be restored, but revoked memberships cannot be reactivated or reassigned. A new invitation and acceptance are required.
- Parameterized HTTP tests cover the non-owner API gate for Admin, Editor, Reviewer, and Viewer. Additional enrollment tests cover revoked membership and inactive inviter cases.
- Code commit `3a3d223d5836155b31cf28cf3d5a98d7d5701ee1`; test commit `3cc4659c4269e139e8b0d5306e7244d24666fba5`; documentation head `0fd68d6d32ad89054c50d4a3c5963a37c613ad64`. Exact-head CI is tracked in the PR.
- PR #40 remains open and unmerged. Non-owner `/v1/*` access remains denied until full resource/store isolation and route/status acceptance coverage pass.

## 0.3c private-derived visibility hardening — 2026-12-08

- Claim/evidence assessments inherit personal-private visibility from private source knowledge, and principal-aware list/latest reads filter those derived records for non-authors.
- Reasoning runs containing private source knowledge are marked personal-private; retrieval is author-checked and reasoning propagates principal context into derived assessment reads.
- Enrollment audit events now persist explicit workspace attribution; legacy audit schemas receive a compatibility workspace column defaulted to the local owner workspace.
- Exact-head CI run [#48149505415](https://github.com/JoTalbot/humanity-os/actions/runs/48149505415) passed all 13 quality steps on `94943be7efefad3534b26fdeab34060ffb590d70`: **345 passed, 1 warning**, lint, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated axe browser audit.
- Workspace isolation acceptance remains incomplete and tracked in issue #42. Non-owner `/v1/*` data access remains fail-closed; no remote access or release boundary was enabled. PR #40 remains open and unmerged.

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
## 0.3c enrollment audit attribution and session regression — 2026-12-09

- Closed the enrollment audit attribution finding: invitation creation/acceptance/revocation, Reviewer grant/revocation, and membership changes now write audit events with the originating workspace ID. Regression coverage verifies selected-workspace visibility and absence from the local-owner audit listing.
- Existing sessions are revalidated against principal status; a session issued before principal suspension is rejected with HTTP 401, and a denied write leaves no document behind.
- PR #40 head `c953c8dc36475e049445f7ca6f7b713a5720472a` passed PR integration CI run [#48226719798](https://github.com/JoTalbot/humanity-os/actions/runs/48226719798), testing merge ref `fd882396c2abc9893a33a3d5236737270fa6b3e8`: all 13 quality steps, **359 pytest tests passed with 1 existing Starlette/httpx deprecation warning**, dependency audit, wheel/sdist verification, clean-wheel smoke test, and automated axe browser scan.
- Axe reported no violations; Notes and Memory Review each retain one incomplete `aria-prohibited-attr` check. Manual WCAG acceptance and independent security review remain deferred.
- This is not completion of issue #42. Non-owner `/v1/*` access remains denied, loopback-only remains enforced, PR #40 remains open/unmerged, and `main` is unchanged.

## 0.3c assessment latest-view scope regression — 2026-12-09

- Exact candidate commit `b10b6101d4df7bc02fd9bed5db414107cd953ffb` passed GitHub Actions [run #48293157430](https://github.com/JoTalbot/humanity-os/actions/runs/48293157430): all 13 quality steps, **360 pytest tests passed with 1 existing Starlette/httpx TestClient deprecation warning**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke tests, and automated axe-core browser audit.
- Added negative-scope assertions for latest claim/evidence views: explicit `workspace_id=None` returns no rows; an unknown workspace returns no latest evidence rows. This is incremental coverage only and does not close the full matrix in issue #42.
- Automated axe reported no violations; Notes and Memory Review retain incomplete `aria-prohibited-attr` checks. This is not manual WCAG certification. The unpublished local package is not included in the PyPI dependency audit.
- Issue #42 remains open. Non-owner `/v1/*` access remains denied, loopback-only remains enforced, PR #40 remains open/unmerged, and `main` is unchanged.

## 0.3c claim-graph privacy and scope regression — 2026-12-09

- Claim-graph scope tests on `38370a9dcf97fe1ba8f4a4376cfa45412992eb24` passed exact-head CI [#48322510065](https://github.com/JoTalbot/humanity-os/actions/runs/48322510065): 13/13 quality steps and **360 pytest tests passed, 1 existing warning**.
- Private-derived claim graph visibility tests on `dbfacfc8a9e82093e1af07fbbba2e4061772d1d7` passed exact-head CI [#48322946658](https://github.com/JoTalbot/humanity-os/actions/runs/48322946658): 13/13 quality steps and **360 pytest tests passed, 1 existing warning**.
- Claim and relation reads now have explicit regression assertions for owner-default/unknown workspace scope and author-only access to claims derived from private knowledge. Relations are hidden if either endpoint claim is private to another principal.
- Axe reported no violations; Notes and Memory Review retain incomplete `aria-prohibited-attr` checks. Automated evidence is not manual WCAG certification. Issue #42 remains open; non-owner `/v1/*` remains denied, loopback-only remains enforced, PR #40 remains open/unmerged, and `main` is unchanged.


## Original document source-file workspace isolation — 2026-12-09

- Regression coverage now exercises `DocumentStore.get_source_file` against a source row stored in a second workspace: owner-workspace scope, explicit `workspace_id=None`, and an unknown workspace return no bytes; the matching workspace returns the exact original binary bytes.
- Exact PR-head commit `964bcb083f5fcdd8395c0e858440439ab116085c` passed GitHub Actions [run #48331094273](https://github.com/JoTalbot/humanity-os/actions/runs/48331094273): all 13 quality steps passed, **360 pytest tests passed with 1 existing Starlette/httpx TestClient deprecation warning**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke test, and automated axe-core WCAG 2.2 A/AA scan.
- Axe reported no violations. The Notes and Memory Review screens retain one incomplete `aria-prohibited-attr` check each; this is not manual WCAG conformance. The unpublished local package is not included in the PyPI dependency audit.
- This closes only the original binary source-file read-scope case. Issue #42 remains open for the full operation/scope matrix, all private-derived resource families, nested foreign IDs, role/status and workspace-switch coverage, side-effect-free denials, import/export, and background/cache/search/citation/agent propagation.
- Non-owner `/v1/*` remains fail-closed; loopback-only remains enforced. PR #40 remains open and unmerged; `main` is unchanged. No release, deployment, remote hosting, or federation is authorized.


## Agent-run workspace completion isolation — 2026-12-14

- Added a foreign-run-ID regression for `AgentRuntimeStore`: owner-default, explicit `workspace_id=None`, and unknown-workspace reads cannot expose another workspace's run or event history.
- The regression reproduced a concrete mutation gap: `finish_run` scoped the initial read/list APIs but its terminal SQL update matched only the run ID, worker, and lease. A known foreign run ID could therefore be completed from the wrong workspace, and the completion event could be attributed to that caller-supplied scope.
- `AgentRuntimeStore._finish_run` now includes `workspace_id` in the SQL update predicate and treats a workspace mismatch as the same generic missing/already-finished result. The test verifies the foreign run remains running and its event history unchanged after a rejected cross-workspace completion, then verifies successful completion in the owning workspace.
- Exact-head commit `ec030b362cfceeb8a7f1b7dfd424f1071d4747b3` passed GitHub Actions [run #49378092609](https://github.com/JoTalbot/humanity-os/actions/runs/49378092609): all 13 quality steps, **373 pytest tests passed**, Ruff, JavaScript syntax, dependency audit, wheel/sdist build and verification, clean-wheel install/smoke tests, and automated axe browser audit. One existing Starlette/httpx TestClient deprecation warning remains.
- This closes one agent-run mutation-scope cell only. It does not complete issue #42. Non-owner `/v1/*` access remains fail-closed; loopback-only remains enforced. PR #40 remains open and unmerged; `main` is unchanged. Independent security review and manual WCAG 2.2 AA acceptance remain deferred.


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


### Workspace isolation update — 2026-12-14

A new regression on `workspaces/0.3c-onboarding-contract` exercises nested claim-assessment routes with a known foreign parent ID and an existing assessment child. Switching the authenticated session to the owner workspace causes both history read and create attempts to return 404; the database assertions verify no assessment mutation. Test commit: `c8dc7653d99f6571aa8ead662b0ae2286c4cb56d`; validation note: `5eecb46e1b97e332e084fa0b4242bcf15befad9b`. This is targeted coverage, not completion of Issue #42. Tests and exact-head CI have not yet been run for this change. Non-owner `/v1/*` remains fail-closed; `main` is unchanged.


### Workspace isolation update — agent event route — 2026-12-14

Added a regression for an authenticated principal querying `/v1/agents/events` with a known run ID from another selected workspace. Events are visible in the owning workspace and absent after switching to the owner workspace; the run listing also excludes the foreign run. Evidence: `1d5447f1c238f9978f4ef1300ff50e5dc6b12ebd`. The test has not been run and exact-head CI is not yet verified. This closes one targeted route-level read cell, not the complete Issue #42 matrix. Non-owner `/v1/*` remains fail-closed; `main` unchanged.
\n\n### Workspace isolation update — evidence-assessment routes — 2026-12-14\n\nAdded a regression proving that a known knowledge ID from another workspace cannot be used to list evidence-assessment history or create a new assessment after switching the authenticated session to the owner workspace. Both routes must return 404, and the stored assessment count must remain unchanged. Evidence: `162d03de31173f0b2b611a94156df2e47e0a6f2a`. The test has not been run and exact-head CI is not verified. This is one targeted route-level cell, not completion of Issue #42. Non-owner `/v1/*` remains fail-closed; `main` unchanged.\n

## Workspace isolation progress — 2026-12-14

PR #40 received an additional route-level regression in commit `2b955a607da1ab4388b95e0697088239cd1a13ba`: a known claim ID from a second workspace must return HTTP 404 when fetched after the authenticated session switches to the owner workspace. This is a focused negative-read cell, not completion of Issue #42. The test was not run locally and exact-head CI is not yet confirmed. PR #40 remains open and unmerged; `main` is unchanged; non-owner `/v1/*` remains fail-closed.


## CI follow-up — 2026-12-14

The latest CI attempt before the import-order correction (`49409579149`, head `c2d538736a9e9d19ab6c8b31d898eea8a487b1b8`) failed at Ruff lint on `tests/test_workspace_export_privacy.py`; pytest and later quality steps were skipped. The import grouping was corrected in `c89adb5869f9f87c9ac349e28435e137589e89ee`. A new exact-head run is required; no test pass is claimed until it completes.


## Claim relation isolation follow-up — 2026-12-14

PR #40 now includes route-level regression coverage (`83fe26f44cb86fb6ed0812cb57c70080b2c66587`) requiring foreign claim relation history lookup and relation creation to return HTTP 404 after switching to another workspace. This closes two narrow negative-route cells only. The preceding CI run failed at Ruff lint before pytest; import ordering was corrected, and exact-head CI for the new regression remains pending. No production authorization behavior changed; non-owner `/v1/*` remains fail-closed.


## Workspace-leading memory query indexes — 2026-12-15

Schema migration 7 adds workspace-first composite indexes for memory proposals, approved memory items, and memory events. Regression coverage is in `tests/test_memory_workspace_indexes.py`, including an existing-database upgrade path. This improves workspace-bounded query ordering but does not change authorization or close Issue #42. Exact-head CI is pending; non-owner `/v1/*` remains fail-closed.
