# Release readiness — 2026-12-05

## Integration and current source

- PR #35 is merged into `main` as squash commit [e88da3c7f9a31c1ed753b617c0712920784339b6](https://github.com/JoTalbot/humanity-os/commit/e88da3c7f9a31c1ed753b617c0712920784339b6).
- Follow-up commits added the AGPL legal notice to the interactive UI, packaged the license text, and added an end-to-end test for the notice.
- Latest code commit with successful exact-HEAD CI: `0d880361e757215ca05a16b587307f1a0c5ac444`.
- Exact-HEAD CI [run #47572748658](https://github.com/JoTalbot/humanity-os/actions/runs/47572748658) completed successfully.
- Branch cleanup deleted all 20 non-main refs; a fresh branch query confirms `main` is the only remaining branch.

## Adopted owner decisions

- **License:** GNU AGPL-3.0-or-later for project code, specifications, and documentation unless a file carries a separate third-party notice. Contributors retain their copyright and license their contributions; no assignment is required. See [LICENSE](../LICENSE) and [LICENSE-DECISION.md](../LICENSE-DECISION.md).
- **Accessibility:** WCAG 2.2 AA remains the approved design target. The owner explicitly cancelled manual WCAG verification as a release gate. Automated axe-core evidence is retained, but no full WCAG conformance certification is claimed.
- **OCR real-world evaluation:** deferred by owner, not a current gate. Resume only when explicitly requested.
- **Clean-machine restore/crash-recovery exercise:** deferred by owner, not a current gate. Resume only when explicitly requested.
- **Independent security review:** not mandatory; deferred until the owner explicitly requests it.

## Exact-HEAD verification

CI run #47572748658 passed:
- Ruff and JavaScript syntax checks.
- Full test suite: **276 passed**, one warning.
- Dependency vulnerability audit.
- Wheel and source distribution build and content validation.
- Clean virtual-environment wheel install, CLI, workspace, and UI asset smoke tests.
- axe-core WCAG 2.2 A/AA scan across login, overview, notes, documents, memory review, agents, and security screens, with no violations and no incomplete checks.
- Basic keyboard focus visibility assertion.

The above run validated code commit `0d880361e757215ca05a16b587307f1a0c5ac444`. Documentation-only commits followed it; the release workflow must validate the exact current `main` HEAD before publishing.

## Release execution

The manual WCAG verification requirement has been removed at the owner's direction. The remaining release work is:
1. Run the release workflow for the exact version in `pyproject.toml` against current `main`.
2. Confirm the workflow completed successfully and published the GitHub Release.
3. Verify attached wheel/source distributions and SHA-256 checksums.

The owner explicitly deferred real-world OCR evaluation and clean-machine restore/crash-recovery validation. These are later-cycle items, not current release blockers. The independent security review is also deferred and is not a mandatory gate.

## DevOps operator addendum — 2026-12-20

This addendum reflects the current `.github/workflows/ci.yml`, `.github/workflows/release.yml`, and `pyproject.toml` on `main`. It supplements, and does not supersede, the owner decisions above.

### CI coverage and gates

- Pull requests targeting `main`, `workspaces/**`, `test/**`, or `fix/**` run the CI workflow. Pushes run on `main` and `docs/reconcile-document-intelligence-status`; manual dispatch is also available.
- The quality job runs Python 3.11 install, Ruff, JavaScript syntax validation, pytest, `pip-audit`, wheel/sdist build and content verification, clean-venv wheel installation with CLI and HTTP/UI asset smoke checks, and the Chromium/axe browser audit.
- Require a successful run for the exact candidate HEAD. A successful run for a parent or earlier PR revision is stale evidence.
- Automated accessibility output is regression evidence only; do not convert it into a manual WCAG certification claim or reintroduce the owner-cancelled manual audit gate.

### Release workflow contract

- A pushed `v*` tag or manual workflow dispatch can start the release workflow.
- The tag must equal `v<project.version>`; `LICENSE` must exist and project license metadata must be resolved.
- For tag releases, the tagged commit must be an ancestor of `main`. Manual dispatch is restricted to `main` and the dispatched SHA must equal the fetched current `origin/main` SHA.
- Release quality gates repeat Ruff, JavaScript syntax, pytest, dependency audit, and the automated browser audit. The workflow builds wheel and sdist, runs `twine check`, writes `SHA256SUMS`, then creates a GitHub Release targeting the validated SHA.
- This is GitHub Release publication only: no PyPI upload or production deployment is configured.

### Post-release verification

After an explicitly authorized release, verify the release tag and target SHA, download both distributions, compare their SHA-256 hashes with `SHA256SUMS`, and smoke-test the wheel in a clean Python 3.11 environment. Record the tag, source SHA, workflow run, release URL, artifact hashes, and any limitations.

### Reproducibility follow-up

Both CI and release install Playwright and axe-core through unpinned npm package names without a committed lockfile. This makes the browser-audit toolchain less reproducible than the Python dependency set. Track pinning the browser-audit dependencies and browser version as a separate DevOps improvement; do not silently change versions in a release-readiness documentation patch.

### Operational boundary

Do not create tags, dispatch releases, publish artifacts, deploy, merge PRs, or modify `main` without the appropriate explicit authorization. No deployment workflow is defined in the current repository.
