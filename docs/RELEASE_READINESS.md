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

## 0.3 release-gate checkpoint — 2027-01-02 (R1196)

This checkpoint supersedes the earlier R1180 snapshot above for current-main status. The R1180 CI results remain valid only for their recorded commit SHAs.

- Observed `main` HEAD: `4e1d4875ea9ec954ab61ecb6fead1ea68ebcf0fa`, as recorded by the Agent 4 integration audit R1195.
- Exact-SHA push workflow #53266108864 for that main commit completed **SUCCESS**. Its `quality` job passed all 15 workflow-declared steps, plus the runner's `Set up job` step (16 numbered steps in the Actions job view). This evidence applies only to the exact main SHA above; results do not transfer to later commits.
- `pyproject.toml` remains `0.2.0`; the latest recorded published baseline remains `v0.2.0`. This checkpoint does not authorize a version bump, tag, release, deployment, or access expansion.
- GitHub Issue #3096 remains **OPEN/P1** and continues to control 0.3 release eligibility. Implementation merges and focused regression tests close only their explicitly demonstrated acceptance slices; they do not satisfy the complete release matrix.
- Keep non-owner `/v1/*` access denied, collaborator data access disabled, and networking loopback-only until every required role/status, revocation, cross-tenant non-observability, last-owner, agent-authority, and migration acceptance criterion is evidenced.
- WCAG 2.2 AA remains the design target. The owner-deferred manual verification is not reinstated as a release blocker, and automated axe-core browser results must not be represented as conformance certification.
- The workflow file `.github/workflows/ci.yml` declares 15 steps under the `quality` job. GitHub Actions also displays a runner-generated `Set up job` step, so the job view shows 16 numbered steps before post-job cleanup. Treat the committed workflow as the source of truth for the 15 authored steps; update this inventory whenever the workflow changes. Evidence remains exact-HEAD evidence.

This is a metadata/documentation checkpoint only. It does not claim local tests, runtime probes, manual accessibility verification, complete security review, release-candidate validation, or 0.3 acceptance.

## 0.3 release-gate synchronization checkpoint — 2027-01-02 (R1197)

- Current main HEAD: `8f3e1b5db0ade849db5c8d76dd51b6e45cae91d3`. Exact-SHA push workflow #53267662306 completed **SUCCESS**.
- The preceding Agent 3 PR #3571 head `025f12257d29d96fcccaa0a13d55b5d366bf31ca` passed exact-head pull_request workflow #53267492217 (**SUCCESS**); all 16 substantive quality steps completed successfully, including pytest, dependency audit, wheel/sdist packaging and smoke tests, and the WCAG 2.2 A/AA browser audit. This result applies only to that preceding SHA.
- The Agent 3 documentation branch has now been synchronized with the current main tree using a two-parent commit, preserving the original Agent 3 head as first parent and current main as second parent. Main-side content was retained; the only Agent 3-owned paths are BOARD.md and this release-readiness document.
- The new synchronization commit requires its own exact-head CI run. No earlier CI result is carried forward to the new SHA.
- Issue #3096 remains **OPEN/P1**. The 0.3 release gate remains blocked; pyproject.toml remains 0.2.0, and the published baseline remains v0.2.0.
- Preserve fail-closed policy: non-owner /v1/* denied, collaborator data access disabled, and networking loopback-only. WCAG 2.2 AA remains the design target; owner-deferred manual verification is not reinstated, and automated axe-core success is not conformance certification.

This is a documentation and ancestry synchronization checkpoint only. It does not claim 0.3 acceptance, full security review, manual accessibility verification, release-candidate validation, or authorize merge, tag, release, deployment, or access expansion.

## 0.3 release-gate synchronization checkpoint — 2027-01-02 (R1198)

- Current `main` HEAD: `4a25b59812f5df5f646c334e9116afc11ebebef2`.
- The Agent 3 documentation branch `agent-3/release-gate-evidence-refresh-r1196-20270102` has been synchronized to that exact main tree with a two-parent commit. The previous Agent 3 head is the first parent and current `main` is the second parent; `BOARD.md` and this document are retained on top of the current main tree.
- Before synchronization, the branch compared as 7 commits ahead / 2 behind. The aggregate changed paths were limited to `BOARD.md` and `docs/RELEASE_READINESS.md`; no main-side source conflict was present.
- The previous exact-head pull_request workflow #53268721463 for SHA `2e47a59dae55dfa212558da57dbd95d6edec702e` completed **SUCCESS**. This evidence does not validate the new synchronization SHA; a fresh exact-head CI result is required.
- Issue #3096 remains **OPEN/P1** and the 0.3 release gate remains blocked. `pyproject.toml` remains `0.2.0`, with published baseline `v0.2.0`.
- Preserve fail-closed policy: non-owner `/v1/*` denied, collaborator data access disabled, and networking loopback-only. WCAG 2.2 AA remains the design target; owner-deferred manual verification is not reinstated, and automated axe-core results are not conformance certification.

This is a documentation and ancestry synchronization checkpoint only. It does not claim 0.3 acceptance, complete security review, manual accessibility verification, release-candidate validation, or authorize merge, tag, release, deployment, or access expansion.

## 0.3 release-gate synchronization checkpoint — 2027-01-02 (R1199)

- PR #3575 was merged; current `main` observed at `b5e4e6ffe9972437bf7d1d8b0409f4d92984b267`.
- PR #3571 became `mergeable_state=dirty` after `main` advanced. Its aggregate Agent 3 diff remained limited to `BOARD.md` and `docs/RELEASE_READINESS.md`; no source-code paths were involved.
- Reconciled the documentation PR with a two-parent commit, preserving the previous Agent 3 head as first parent and current `main` as second parent. Main-side content was retained, and Agent 3 checkpoints R1196-R1198 were reapplied to the current main documents.
- New synchronized commit: `b751d9ce2b3a9e871766fae81ebd6aa85d176c66`. A fresh exact-head CI result is required; prior successful runs do not validate this SHA.
- Issue #3096 remains **OPEN/P1**; the 0.3 release gate remains blocked. Fail-closed access policy and WCAG evidence qualifications remain unchanged.

This is a documentation and ancestry reconciliation only. It does not claim 0.3 acceptance, complete security review, manual accessibility verification, or authorize merge, tag, release, deployment, or access expansion.

## 0.3 release-gate synchronization checkpoint — 2027-01-02 (R1202)

- Current `main` HEAD: `fc6404c66eb2210164a8068b19355b0757c68a53`; exact-SHA push workflow #53275564351 completed **SUCCESS**.
- Agent 3's previous branch HEAD `b5ad866e991a6414fd3d74392f04cb8e038f3366` passed exact-head pull_request workflow #53275175360 (**SUCCESS**). This result does not validate the new synchronization commit.
- The Agent 3 branch was synchronized with current `main` using a two-parent commit, preserving the previous Agent 3 HEAD as first parent and current main as second parent. The aggregate PR diff remains limited to `BOARD.md` and this document; main-side source changes were retained.
- The new synchronization HEAD requires its own exact-head CI run. A missing or queued run is not a pass.
- Issue #3096 remains **OPEN/P1**. The 0.3 release gate remains blocked; `pyproject.toml` remains `0.2.0`, and the published baseline remains `v0.2.0`.
- Preserve fail-closed policy: non-owner `/v1/*` denied, collaborator data access disabled, and networking loopback-only. WCAG 2.2 AA remains the design target; owner-deferred manual verification is not reinstated, and automated axe-core results are not conformance certification.

This is a documentation and ancestry synchronization checkpoint only. It does not claim 0.3 acceptance, complete security review, manual accessibility verification, release-candidate validation, or authorize merge, tag, release, deployment, or access expansion.

## 0.3 release-gate synchronization checkpoint — 2027-01-02 (R1212)

- Current `main` HEAD: `1b989fae0573e19258e3a37ca1e4f89f3385a84c` (PR #3583); the two main-side commits since the prior merge base modify tests only and are retained unchanged.
- Agent 3 previous HEAD `3041dd03e02ae9871af0fb57eb93210eb7d97bb8` passed exact-head pull_request workflow #53281344110 (**SUCCESS**). This does not validate the replayed documentation/ledger head.
- The owned branch was lease-guarded reset to current `main`, then the existing Agent 3 `BOARD.md` and this document were replayed before this checkpoint. No source paths are introduced by Agent 3.
- The resulting branch is based on current `main`; exact-head CI must run on the new final SHA. Prior CI results do not transfer.
- PR #3571 remains OPEN/DRAFT with no inline review threads or formal reviews. Do not infer approval from green CI.
- Issue #3096 remains **OPEN/P1**; 0.3 release eligibility remains blocked. Preserve non-owner `/v1/*` denial, disabled collaborator data access, and loopback-only networking. WCAG 2.2 AA remains the design target; manual verification remains owner-deferred and automated axe-core results are not certification.

This is a documentation and ancestry synchronization checkpoint only. It does not claim 0.3 acceptance, complete security review, manual accessibility verification, release-candidate validation, or authorize merge, tag, release, deployment, or access expansion.


## Superseding release-gate evidence checkpoint — 2027-01-02 (R1214)

- Current `main` HEAD: `1b989fae0573e19258e3a37ca1e4f89f3385a84c`. Exact-SHA push workflow #53282090477 completed **SUCCESS** for this commit. This is main-branch evidence only; it does not validate the separate Agent 3 documentation branch.
- The owned Agent 3 branch is based on this exact `main` SHA. Its current aggregate diff is limited to `BOARD.md` and `docs/RELEASE_READINESS.md`; no source or workflow paths are changed.
- PR #3571 was closed without merge at `2027-01-02T10:08:34Z`; its `merged_at` field is absent. It was not reopened and no replacement PR was created. The branch is retained as Agent 3's working branch; do not describe its changes as integrated.
- Exact-head workflow lookup for the current Agent 3 branch SHA `5ed75581b253b369f4b69458bf1c1aaaaa0fe09a` returned no pull-request runs and its combined commit status is empty. Agent 3 branch validation is therefore **PENDING / UNVERIFIED**. The prior PR workflow success applies only to its earlier SHA.
- Issue #3096 remains **OPEN/P1** and continues to block 0.3 release eligibility. No completion of the full authorization, cross-tenant isolation, migration-preservation, agent-authority, or release-candidate matrix is inferred from focused merged work.
- Preserve fail-closed policy: non-owner `/v1/*` denied, collaborator data access disabled, networking loopback-only. WCAG 2.2 AA remains the design target; manual verification remains owner-deferred, and automated axe-core results are not conformance certification.

This checkpoint records current repository and Actions metadata only. It does not claim local tests, runtime probes, complete security review, manual accessibility verification, 0.3 acceptance, or authorize merge, tag, release, deployment, or access expansion.
