# Release process

HUMANITY OS releases are created only from a version tag that points to a commit already reachable from `main`.

## Published release baseline

- `v0.1.0` is already published and verified.
- The repository status records the release workflow and CI as successful on commit `89187ec43dcde39bbd0adf9373f5dd06c2c2effe`.
- `pyproject.toml` declares version `0.2.0`, and the `v0.2.0` release is published from tag `v0.2.0`, which points at commit `b1f34cd65ae01e3c5fa182a4c7a921f5b22e6d74`.

## Release gate

The `.github/workflows/release.yml` workflow runs when a `v*` tag is pushed or is manually dispatched from the current `main`. It:

1. Verifies the tag matches `project.version` in `pyproject.toml`.
2. Requires the GNU AGPL-3.0-or-later license metadata and the complete `LICENSE` text.
3. Verifies the tagged commit is an ancestor of `origin/main` (or, for manual dispatch, that the selected commit is the current `main` HEAD).
4. For a `v0.3.*` release, requires Issue #3096 to be closed with state reason `completed`. The check runs in the validation job before dependency installation, distribution builds, provenance generation, and artifact upload. Missing/invalid repository identity, an open or not-planned issue, malformed API output, API failure, and lookup timeout all block publication. Non-0.3 releases skip this workspace-specific check.
5. Runs Ruff, JavaScript syntax validation, the complete pytest suite, and `pip-audit`.
6. Builds wheel and source distributions and validates them with Twine.
7. Runs the automated WCAG 2.2 A/AA browser audit and clean-environment smoke tests for both distributions.
8. Generates SHA-256 checksums, signs distribution provenance, and uploads the validated artifacts for the separate publication job.
9. The publication job verifies provenance and checksums before creating the GitHub Release. It does not check out or execute repository source.

The Issue #3096 check uses read-only Issues permission and fails closed if GitHub cannot confirm completion. Closing the issue as `not_planned` does not satisfy the gate. A successful workflow on an earlier commit is not evidence for a later tag commit.

Manual WCAG verification is not a release gate, per the owner's explicit decision. Automated accessibility evidence remains recorded, without claiming full WCAG 2.2 AA conformance certification.

The project license decision is adopted: **GNU AGPL-3.0-or-later**. Copyright remains with each respective author; contributions are licensed, not assigned. The license permits forks and lawful commercial use and does not grant project trademarks. See [LICENSE](../LICENSE), [LICENSE-DECISION.md](../LICENSE-DECISION.md), and [CONTRIBUTING.md](../CONTRIBUTING.md).

## Maintainer procedure for a future release

Do not repeat the `v0.1.0` or the `v0.2.0` release. Choose the next intentional version, commit its version bump on `main`, and push the matching tag from that commit, which is what triggers the release:

```bash
git checkout main
git pull --ff-only origin main

# Confirm the exact version declared by the project.
python -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"

# VERSION is the exact approved version that was committed to pyproject.toml.
git tag -a vVERSION -m "HUMANITY OS VERSION"
git push origin vVERSION
```

The tag push triggers the release workflow. A manually dispatched release must target the current `main` HEAD and supply the exact project version. If any automated gate fails, no GitHub Release is created. Do not bypass a failed gate by creating a release manually.

## Current status

The initial `v0.1.0` release is published and verified, with the repository status recording successful release workflow and CI execution on `89187ec43dcde39bbd0adf9373f5dd06c2c2effe`. The `v0.2.0` release is published and verified as well: the tag `v0.2.0` points at `b1f34cd65ae01e3c5fa182a4c7a921f5b22e6d74`, release workflow run `52292970305` completed successfully in both the validation job and the publish job, and the GitHub Release `v0.2.0` carries the wheel, the sdist and `SHA256SUMS`. Every later release again requires a deliberate version increment and fresh exact-tag validation.

Manual accessibility verification has been explicitly cancelled as a release requirement. Real-world OCR evaluation, clean-machine restore/crash-recovery validation, and independent security review remain deferred by owner instruction and are not release gates.
