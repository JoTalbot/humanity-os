# Release process

HUMANITY OS releases are created only from a version tag that points to a commit already reachable from `main`.

## Release gate

The `.github/workflows/release.yml` workflow runs when a `v*` tag is pushed. It:

1. Verifies the tag matches `project.version` in `pyproject.toml`.
2. Requires a real `LICENSE` file and resolved license metadata.
3. Verifies the tagged commit is an ancestor of `origin/main`.
4. Runs Ruff, JavaScript syntax validation, the complete pytest suite, and `pip-audit`.
5. Builds wheel and source distributions and validates them with Twine.
6. Generates SHA-256 checksums and publishes the GitHub Release with the distribution files attached.

The workflow deliberately fails closed when the license is unresolved. A public repository without an explicit license is not a valid open-source release, regardless of how polished its README looks.

## Maintainer procedure

After all release blockers in [Release Readiness](RELEASE_READINESS.md) are resolved:

```bash
# Update [project].version in pyproject.toml and commit the release candidate to main.
git checkout main
git pull --ff-only origin main

# Confirm the version and release checks before tagging.
python -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"
ruff check .
pytest
pip-audit

# Replace 0.1.0 with the exact version declared in pyproject.toml.
git tag -a v0.1.0 -m "HUMANITY OS 0.1.0"
git push origin v0.1.0
```

The tag push triggers the release workflow. If any gate fails, no GitHub Release is created. Do not bypass a failed gate by creating a release manually.

## Current status

No version tag or public GitHub Release is created by this engineering batch. The repository's license and governance decisions are still unresolved; the release workflow will block publication until the owner completes them.
