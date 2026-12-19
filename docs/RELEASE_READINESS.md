# Release readiness — 2026-12-19

## Published baseline

- HUMANITY OS `v0.1.0` has been published and verified.
- The repository status records the release workflow and CI as successful on commit `89187ec43dcde39bbd0adf9373f5dd06c2c2effe`.
- The project version declared in `pyproject.toml` is `0.1.0`.
- This confirms the initial public release. It does not mean the ongoing 0.3 collaborative-workspace implementation or the overall platform is complete.

## Adopted owner decisions

- **License:** GNU AGPL-3.0-or-later for project code, specifications, and documentation unless a file carries a separate third-party notice. Contributors retain their copyright and license their contributions; no assignment is required. See [LICENSE](../LICENSE) and [LICENSE-DECISION.md](../LICENSE-DECISION.md).
- **Accessibility:** WCAG 2.2 AA remains the approved design target. The owner explicitly cancelled manual WCAG verification as a release gate. Automated axe-core evidence is retained, but no full WCAG conformance certification is claimed.
- **OCR real-world evaluation:** deferred by owner, not a current gate. Resume only when explicitly requested.
- **Clean-machine restore/crash-recovery exercise:** deferred by owner, not a current gate. Resume only when explicitly requested.
- **Independent security review:** not mandatory; deferred until the owner explicitly requests it.

## Evidence for the published 0.1.0 release

The repository status records successful CI and release workflow execution on `89187ec43dcde39bbd0adf9373f5dd06c2c2effe`. The documented release workflow validates the project version and AGPL license, runs lint and JavaScript checks, pytest and dependency audit, builds and verifies wheel/source distributions, runs the automated browser accessibility audit, generates SHA-256 checksums, and publishes the GitHub Release.

The earlier exact-head validation on `0d880361e757215ca05a16b587307f1a0c5ac444` (CI run [#47572748658](https://github.com/JoTalbot/humanity-os/actions/runs/47572748658)) passed 276 tests and the documented packaging, dependency, smoke, and automated accessibility checks. This is historical validation evidence, not a substitute for the later release workflow on the published release commit.

## Current release readiness

- The initial `v0.1.0` release is complete.
- The current `0.1.0` project version remains the published baseline; do not create or push another `v0.1.0` tag.
- Any future release requires an intentional version increment, a release candidate commit reachable from `main`, and a successful release workflow for that exact version/tag.
- Current post-0.1 development is ongoing. Workspace isolation and agent-runtime changes must be integrated and validated before they can be represented as part of a future release.

## Future release execution

1. Choose and commit an intentional new version in `pyproject.toml`.
2. Ensure the candidate commit is reachable from `main`.
3. Run the release workflow for the exact version and tag.
4. Confirm the workflow completed successfully and published the GitHub Release.
5. Verify attached wheel/source distributions and SHA-256 checksums.

Manual WCAG verification is not a release gate. Owner-deferred OCR evaluation, clean-machine restore/crash-recovery validation, and independent security review are not current release blockers.
