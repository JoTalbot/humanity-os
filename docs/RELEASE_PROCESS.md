# Release process

HUMANITY OS releases are created only from a version tag that points to a commit already reachable from `main`.

## Release gate

The `.github/workflows/release.yml` workflow runs when a `v*` tag is pushed or is manually dispatched from the current `main`. It:

1. Verifies the tag matches `project.version` in `pyproject.toml`.
2. Requires the GNU AGPL-3.0-or-later license metadata and the complete `LICENSE` text.
3. Verifies the tagged commit is an ancestor of `origin/main` (or, for manual dispatch, that the selected commit is the current `main` HEAD).
4. Runs Ruff, JavaScript syntax validation, the complete pytest suite, and `pip-audit`.
5. Builds wheel and source distributions and validates them with Twine.
6. Runs the automated WCAG 2.2 A/AA browser audit.
7. Generates SHA-256 checksums and publishes the GitHub Release with the distribution files attached.

The project license decision is adopted: **GNU AGPL-3.0-or-later**. Copyright remains with each respective author; contributions are licensed, not assigned. The license permits forks and lawful commercial use and does not grant project trademarks. See [LICENSE](../LICENSE), [LICENSE-DECISION.md](../LICENSE-DECISION.md), and [CONTRIBUTING.md](../CONTRIBUTING.md).

## Maintainer procedure

After all current blockers in [Release Readiness](RELEASE_READINESS.md) are resolved:

```bash
git checkout main
git pull --ff-only origin main

# Confirm the exact version declared by the project.
python -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"

# Replace 0.1.0 with the exact version declared in pyproject.toml.
git tag -a v0.1.0 -m "HUMANITY OS 0.1.0"
git push origin v0.1.0
```

The tag push triggers the release workflow. A manually dispatched release must target the current `main` HEAD and supply the exact project version. If any gate fails, no GitHub Release is created. Do not bypass a failed gate by creating a release manually.

## Current status

The project license decision and WCAG 2.2 AA target are adopted. Exact-HEAD CI has passed, including 276 tests, packaging checks, dependency audit, clean-install smoke tests, and automated axe-core scans of the primary workspace screens.

No version tag or public GitHub Release has been created. Manual accessibility verification remains outstanding; see [Release Readiness](RELEASE_READINESS.md). The owner has explicitly deferred real-world OCR evaluation and clean-machine restore/crash-recovery validation, and has not made an independent security review mandatory.
