# Release readiness — 2026-12-23

## Published baseline

- HUMANITY OS `v0.2.0` is the current published release: published on 2026-12-28 from tag `v0.2.0`, commit `b1f34cd65ae01e3c5fa182a4c7a921f5b22e6d74`, release workflow run `52292970305`.
- `v0.1.0` is the previous published release; do not recreate or push either existing tag.
- The project version in `pyproject.toml` is `0.2.0`.
- Neither published release means the ongoing 0.3 collaborative-workspace implementation or the overall platform is complete.

## Adopted project decisions

- **License:** GNU AGPL-3.0-or-later for project code, specifications, and documentation unless a file carries a separate third-party notice. See [LICENSE](../LICENSE) and [LICENSE-DECISION.md](../LICENSE-DECISION.md).
- **Accessibility:** WCAG 2.2 AA is the design target. Manual WCAG verification was explicitly cancelled as a release gate. Automated axe-core evidence is retained; do not claim full WCAG conformance certification.
- **OCR real-world evaluation:** deferred; not a current release gate.
- **Clean-machine restore/crash-recovery exercise:** deferred; not a current release gate.
- **Independent security review:** deferred; not a mandatory release gate.
- Do not silently reinstate owner-deferred checks as blockers or describe them as passed.

## Continuous integration contract

The `.github/workflows/ci.yml` quality job runs on pull requests targeting the configured integration/agent branches and selected push branches. Its current quality sequence includes:

1. Install the sandbox/runtime and Python 3.11 toolchain.
2. Install the project development dependencies.
3. Run Ruff and the workspace JavaScript syntax check.
4. Run the pytest suite.
5. Run `pip-audit --skip-editable`. Only the editable local project is excluded; third-party dependencies remain audited.
6. Build both wheel and source distribution (sdist), then verify required package files and CLI entry points.
7. Install the wheel into a clean virtual environment and smoke-test both CLI entry points, packaged assets, a temporary SQLite-backed app, homepage, and static routes.
8. Install the sdist into a separate clean virtual environment and run the equivalent packaged-app smoke checks.
9. Run the automated axe-core browser audit against login and primary workspace views, including theme, keyboard, responsive-layout, Notes shortcut, and clipboard regressions.

The current workflow's full quality job has 15 steps. This inventory mirrors the workflow's step names and order; update it together with the workflow whenever a step is added, removed, renamed, or reordered:

1. `Checkout`
2. `Install and audit browser-audit dependencies`
3. `Install bubblewrap sandbox runtime`
4. `Set up Python`
5. `Install`
6. `Lint`
7. `Require a recorded decision for new research artifacts`
8. `Check workspace JavaScript syntax`
9. `Test`
10. `Dependency vulnerability audit`
11. `Build wheel and source distribution`
12. `Verify distribution contents`
13. `Install wheel in a clean virtual environment and smoke-test packaged app`
14. `Install source distribution in a clean virtual environment and smoke-test packaged app`
15. `WCAG 2.2 A/AA browser audit`

Treat evidence as exact-HEAD evidence: a successful run on an earlier commit does not validate a later branch HEAD. A cancelled or queued run is not a pass.

The browser audit pins Playwright `1.66.1` and axe-core `4.14.1` in the committed `package.json` and npm v3 `package-lock.json`. Both CI and Release use `npm ci`, so the transitive `playwright-core` dependency and package integrity hashes are installed from the committed lockfile. Update the manifest and lockfile together when intentionally changing browser-audit tooling.

## Release workflow contract

The release workflow is triggered by a `v*` tag push or manual dispatch from `main` with an explicit version input.

- **Concurrency:** tag pushes and manual dispatches for the same normalized release version share a version-scoped concurrency group. `queue: max` preserves pending candidates (up to GitHub's limit); an active publication is not cancelled.
- **Validation/build job:** has `contents: read`, `id-token: write`, `attestations: write`, and `issues: read`. The `issues: read` scope is used only to check Issue #3096 before a 0.3 release; the attestation scopes are required to generate signed SLSA provenance for the wheel and source distribution; they do not grant repository-content write access. The job checks the project version, license metadata, release identity, and main ancestry; installs dependencies; runs Ruff, JavaScript syntax, pytest, and dependency audit; builds and verifies wheel/sdist; runs automated accessibility checks; and clean-installs/smoke-tests both distributions.
- **Artifact hand-off:** the validation job creates SHA-256 checksums and uploads the validated distributions as a run-specific artifact.
- **Publication job:** receives `actions: read`, `attestations: read`, `contents: write`, and `issues: read`. The attestation read scope verifies signed SLSA provenance, `issues: read` rechecks Issue #3096 immediately before publication to close the validation-to-publication time-of-check/time-of-use window, and `contents: write` creates the GitHub Release. The job does not check out or execute repository source. It downloads the artifact from the same workflow run, verifies each artifact's provenance and `SHA256SUMS`, rechecks that Issue #3096 is closed as completed, and only then creates the GitHub Release.
- **Publication scope:** this workflow creates GitHub Releases and attaches distributions/checksums. It does not publish to PyPI or deploy production.

A release is not considered complete merely because validation/build passed. Confirm that the publish job completed and the intended GitHub Release exists with its expected wheel, sdist, and checksum file.

## Current release readiness

- The `v0.1.0` and the `0.2.0` releases are complete: the validation job and the publish job of the release workflow both completed successfully, and the `v0.2.0` GitHub Release exists with its wheel, its sdist and its checksum manifest.
- The `0.2.0` release was authorised by the reviewed version bump in `pyproject.toml` and built from the tagged commit `b1f34cd65ae01e3c5fa182a4c7a921f5b22e6d74`, which is reachable from `main`.
- What `0.2.0` represents is the HUMANITY ONE usability and knowledge workflow increment: server-cursor pagination across the knowledge workspace, per-record editing with immutable revision history, and memory proposal status filters with approve/reject controls. The 0.3 collaborative-workspace foundations are present in the tree but their API surface stays fail-closed, so they are not represented as a released capability.
- Post-0.1 development is ongoing. Workspace-isolation and agent-runtime changes must be integrated and validated before they can be represented as part of a future release.
- The current main CI snapshot is independent of a release run; no new tag, release, PyPI publication, or deployment is performed by routine CI.

## Future release procedure

1. Select an intentional new version and update `pyproject.toml` in a reviewed commit.
2. Ensure the candidate commit is reachable from `main`; for manual dispatch, use the current `main` HEAD.
3. Trigger the release workflow using the matching `v<version>` tag or manual version input.
4. Confirm every validation/build gate and the separate publication job succeeds for that exact run.
5. Verify the resulting GitHub Release target and attached wheel, sdist, and `SHA256SUMS`; independently check the checksums after download.
6. Record the release tag, target commit, workflow run, and published assets in the release log.

Manual WCAG verification, owner-deferred OCR evaluation, clean-machine restore/crash-recovery validation, and independent security review are not current release blockers. No production deployment or PyPI publication should be inferred from a successful GitHub Release.


## Superseding 0.3 release-gate checkpoint — 2027-01-02

Observed integration state for this checkpoint:

- Current `main` HEAD: `8e9ffa0e90695ff7e8681f5aecd9c97cfdd603a3` (merge commit for Agent 3 PR #3565).
- Agent 3 PR #3565 exact-head quality workflow #53262437315 completed **SUCCESS**, including the WCAG 2.2 A/AA browser audit. The follow-up documentation PR #3569 head `acfeae3c83d6614de68b2e7b86df01da8d804aee` also passed exact-head quality workflow #53263319744 with all 16 substantive steps successful. These are commit-specific results, not a substitute for validation of a later or different commit.
- The exact-main push workflow #53262996028 for `8e9ffa0e90695ff7e8681f5aecd9c97cfdd603a3` subsequently completed **SUCCESS**; its `quality` job passed all 16 substantive steps, including the WCAG 2.2 A/AA browser audit.
- `pyproject.toml` remains version `0.2.0`; the published baseline remains `v0.2.0`. No 0.3 tag or release is authorized by this checkpoint.
- GitHub Issue #3096 remains **OPEN** and is the controlling 0.3 release-eligibility gate. Its checklist remains incomplete.

The remaining acceptance areas recorded in Issue #3096 are:

- Exhaustive negative API coverage for owner, admin, editor, reviewer, viewer, non-member, suspended, and revoked identities across every registered `/v1/*` endpoint.
- Proof that membership revocation and suspension take effect on the next request, including an already-established session.
- Cross-tenant non-observability for identifiers, search, pagination cursors, exports, source URLs, citation IDs, and history endpoints.
- Last-active-human-owner lifecycle protection.
- Proof that agents cannot grant membership, elevate roles, grant approval authority, or cross workspace boundaries.
- Fresh, populated legacy, interrupted, and retried migration tests preserving IDs, content, and history.
- Keep non-owner data access disabled until the complete role-by-role and data-isolation matrix passes.
- Validate the eventual release candidate on the exact tag commit.

Merged implementation PRs and focused passing tests close only their explicitly covered slices; they do not implicitly satisfy the full matrix. Preserve the current fail-closed policy: non-owner `/v1/*` denied, collaborator data access disabled, and networking loopback-only. WCAG 2.2 AA remains the design target; manual verification remains owner-deferred, and automated axe-core success is not a conformance certification.

This checkpoint records repository metadata and the existing issue checklist only. It does not claim local tests, runtime probes, manual accessibility checks, a complete security review, release-candidate validation, or 0.3 acceptance.

## Superseding 0.3 release-gate checkpoint — 2027-01-02 (R1200)

Observed integration state for this checkpoint:

- Current `main` HEAD: `dc127e6dc5120bc12f2a51f69189ac72c4745bb8`, including merged PR #3593.
- PR #3593 adds human-owner/admin authorization to direct reviewer-capability revocation, serializes grant lookup and authorization with the revocation write lock, and records grant/revoke audit events with human authorship attribution. Its tests cover service-principal and non-admin denial, inactive principal/membership denial, active human admin success, audit attribution, and fail-closed behavior when the authorship audit schema is missing.
- Exact-SHA push CI #53288688269 for `dc127e6dc5120bc12f2a51f69189ac72c4745bb8` was **IN_PROGRESS** when inspected. No SUCCESS is claimed for this main HEAD. Earlier CI results apply only to their own exact commits.
- GitHub Issue #3096 remains **OPEN/P1** and is the controlling 0.3 release-eligibility gate. Its remaining checklist still includes exhaustive role-by-role API denial coverage, next-request revocation/suspension with existing sessions, cross-tenant non-observability, last-active-owner lifecycle protection, complete agent-authority denial, migration recovery/preservation, and exact-tag release-candidate validation.
- The project version remains `0.2.0`; the published baseline remains `v0.2.0`. This checkpoint does not authorize a 0.3 tag, release, publication, deployment, or expansion of collaborator access.

Preserve the existing fail-closed policy: non-owner `/v1/*` requests remain denied, collaborator data access remains disabled, and networking remains loopback-only. The PR #3593 capability-authority tests close only their specifically covered helper-level slice; they do not satisfy the complete Issue #3096 agent-authority or release-acceptance matrix.

WCAG 2.2 AA remains the design target. Manual verification remains owner-deferred; automated axe-core evidence is not a conformance certification. This checkpoint is based on repository and Actions metadata only and does not claim local test execution, runtime probes, manual accessibility checks, complete security review, or 0.3 acceptance.

## Superseding 0.3 release-gate checkpoint — 2027-01-02 (R1202)

Observed integration state after PR #3594:

- Current `main` HEAD: `98ec2ca534f8a457acf2999d5189a91b1ddd16fb`, the merge commit for PR #3594.
- PR #3594 adds an authenticated HTTP regression for `POST /v1/documents/context`: it proves a selected workspace receives no foreign workspace passages, document IDs, or private marker, while the originating workspace can retrieve its own source. Exact-head pull_request CI #53288952067 completed SUCCESS, including pytest, dependency audit, distribution builds/smoke tests, and the automated WCAG 2.2 A/AA browser audit. This closes one focused generated-context isolation cell only.
- Exact-SHA push CI #53290334927 for current `main` `98ec2ca534f8a457acf2999d5189a91b1ddd16fb` was IN_PROGRESS when inspected; no main-CI SUCCESS is claimed.
- Agent 3 PR #3595 remains OPEN/DRAFT. Its exact-head pull_request CI #53290054157 completed SUCCESS across all 16 substantive quality steps. Its current compare is 3 commits ahead / 1 behind `main` (DIVERGED), merge base `dc127e6dc5120bc12f2a51f69189ac72c4745bb8`; aggregate changed paths remain `BOARD.md` and `docs/RELEASE_READINESS.md`. GitHub reports `mergeable=true`; formal reviews and inline review threads are absent. The passing CI applies only to PR head `b4ba3a7dd57d39fdfb5f2cc53aeb09576ff0b11b`, not to any later commit.
- GitHub Issue #3096 remains OPEN/P1 and continues to block 0.3 release eligibility. The remaining matrix still includes exhaustive role/status route denial, next-request revocation and suspension with existing sessions, cross-tenant non-observability across remaining resources, last-active-owner lifecycle protection, complete agent-authority denial, migration recovery/preservation, and exact-tag release-candidate validation.
- The project version remains `0.2.0`, and the published baseline remains `v0.2.0`. No 0.3 tag, release, publication, deployment, or collaborator-access expansion is authorized by this checkpoint.

Preserve the fail-closed policy: non-owner `/v1/*` remains denied, collaborator data access remains disabled, and networking remains loopback-only. PR #3594's test closes only the generated-document-context isolation cell; it does not satisfy the complete cross-tenant matrix or overall 0.3 acceptance. Automated axe-core evidence is not manual WCAG conformance certification.


## Superseding 0.3 release-gate checkpoint — 2027-01-02 (R1205)

Observed integration state after PR #3595:

- Current `main` HEAD: `9dfe2525a7f8c3c99a045f90f5f1e5bd893f1fba`, the merge commit for PR #3595; its first parent is `98ec2ca534f8a457acf2999d5189a91b1ddd16fb`.
- PR #3595 is **MERGED**, not OPEN/DRAFT. Its merged scope is documentation-only: `BOARD.md` and `docs/RELEASE_READINESS.md`. The PR body records that it refreshed release evidence for PR #3594 and included an Agent 3 ledger update. The actual merged diff appends the R1200 and R1202 checkpoints; it does not contain a separate R1204 checkpoint. This entry supersedes the stale R1202 wording that described PR #3595 as still open.
- PR #3595 exact-head pull_request workflow #53290743588 completed **SUCCESS** on head `2d28b88f083b4a6e4905f4833108da0090881da1`. The exact-main push workflow #53291919737 completed **SUCCESS** on current `main` HEAD `9dfe2525a7f8c3c99a045f90f5f1e5bd893f1fba`. These results apply only to their recorded commits.
- PR #3594 remains integrated as the focused authenticated `POST /v1/documents/context` tenant-isolation regression. Its exact-head pull_request CI #53288952067 completed **SUCCESS**. This closes only that generated-context isolation test cell.
- GitHub Issue #3096 remains **OPEN/P1** and continues to block 0.3 release eligibility. Outstanding acceptance includes exhaustive role/status coverage for every `/v1/*` route, non-member denial, next-request revocation/suspension with existing sessions, cross-tenant non-observability across remaining resources, last-active-owner lifecycle protection, complete agent-authority denial, migration recovery and preservation, and exact-tag release-candidate validation.
- Project version remains `0.2.0`; published baseline remains `v0.2.0`. No 0.3 tag, release, publication, deployment, or collaborator-access expansion is authorized by this checkpoint.

Preserve fail-closed behavior: non-owner `/v1/*` requests remain denied, collaborator data access remains disabled, and networking remains loopback-only. WCAG 2.2 AA remains the design target; manual verification is owner-deferred, and automated axe-core success is not conformance certification. This checkpoint uses repository and Actions metadata only; it does not claim local tests, runtime probes, manual accessibility verification, complete security review, or 0.3 acceptance.

## Superseding 0.3 release-gate checkpoint — 2027-01-02 (R1221)

- Current `main` HEAD at this checkpoint: `3fc216dd09b3a05eb3f76e93ba530a8a1820cfe0`.
- Agent 3 PR #3595 is **MERGED** at merge commit `9dfe2525a7f8c3c99a045f90f5f1e5bd893f1fba`. Its final head `2d28b88f083b4a6e4905f4833108da0090881da1` passed exact-head pull_request CI #53290743588. The PR changed only `BOARD.md` and this release-readiness document; no inline review threads were present. Earlier text stating that PR #3595 remained OPEN/DRAFT is superseded by this checkpoint.
- Exact-SHA push workflow #53294039623 for current `main` was **IN_PROGRESS** when inspected. No SUCCESS is claimed for this main SHA, and prior commit-specific CI results do not transfer.
- No open PR with head `agent-3/*` was found in the live open-PR inventory. Therefore no open Agent 3 DIRTY conflict required editing or resolution.
- GitHub Issue #3096 remains **OPEN/P1** and continues to block 0.3 release eligibility. The remaining role/status API denial, next-request revocation/suspension, cross-tenant non-observability, last-owner lifecycle, agent-authority, migration recovery, and exact-tag validation gates remain outstanding.
- Preserve fail-closed behavior: non-owner `/v1/*` denied, collaborator data access disabled, and networking loopback-only. The focused PR #3594 and documentation PR #3595 do not establish overall 0.3 acceptance. WCAG 2.2 AA remains the design target; manual verification remains owner-deferred, and automated browser evidence is not certification.

This checkpoint records GitHub/Actions metadata only. It does not claim local tests, runtime probes, manual accessibility checks, complete security review, release-candidate validation, or 0.3 acceptance.

## Superseding Agent 3 DIRTY/synchronization checkpoint — 2027-01-02 (R1222)

- Current `main` HEAD: `f514a9706d98cace4dfadcd81e9ac1c236f31d6c`.
- Agent 3 PR #3598 head before synchronization: `92035f3142fe1bce050d1557c465b763c53a83e0`; it was OPEN/DRAFT, reported `mergeable=false` / `dirty`, and compared as 2 commits ahead / 3 behind. No inline review threads or formal reviews were present.
- The three main commits after merge base `3fc216dd09b3a05eb3f76e93ba530a8a1820cfe0` changed the same documentation paths (`BOARD.md` and `docs/RELEASE_READINESS.md`). The sync tree was therefore reconciled on top of current main rather than blindly replacing either side: it retains main's R1205 evidence and Agent 4 ledger entries, plus Agent 3's unique R1221 board row and R1221 release-readiness checkpoint.
- A two-parent synchronization commit preserves the prior Agent 3 head as first parent and current main as second parent. Only the owned branch `agent-3/dirty-pr-sync-audit-r1205-20270102` is updated, guarded by its expected prior head; no force-push is used.
- The updated PR head requires fresh exact-head pull_request CI. No prior CI result transfers to the new SHA. No local tests or CI reruns are claimed or performed.
- PR #3598 remains OPEN/DRAFT; this synchronization is not a merge approval. No main/foreign-branch edits, merge, deployment, tag, release, takeover, or access-policy change occurred.

Issue #3096 remains OPEN/P1 and blocks 0.3 release eligibility. Preserve fail-closed behavior: non-owner `/v1/*` denied, collaborator data access disabled, networking loopback-only. WCAG 2.2 AA remains the design target; manual verification is owner-deferred, and automated evidence is not certification. This checkpoint records GitHub metadata only and does not claim 0.3 acceptance.
