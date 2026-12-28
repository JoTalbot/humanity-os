# Release process

HUMANITY OS releases are created only from a version tag that points to a commit already reachable from `main`.

## Published release baseline

- `v0.1.0` is already published and verified.
- The repository status records the release workflow and CI as successful on commit `89187ec43dcde39bbd0adf9373f5dd06c2c2effe`.
- `pyproject.toml` currently declares version `0.2.0`. The `v0.2.0` tag is not yet pushed: the version bump is the reviewed step that authorises the release, and the tag is pushed only after that commit is on `main`.

## Release gate

The `.github/workflows/release.yml` workflow runs when a `v*` tag is pushed or is manually dispatched from the current `main`. It:

1. Verifies the tag matches `project.version` in `pyproject.toml`.
2. Requires the GNU AGPL-3.0-or-later license metadata and the complete `LICENSE` text.
3. Verifies the tagged commit is an ancestor of `origin/main` (or, for manual dispatch, that the selected commit is the current `main` HEAD).
4. Runs Ruff, JavaScript syntax validation, the complete pytest suite, and `pip-audit`.
5. Builds wheel and source distributions and validates them with Twine.
6. Runs the automated WCAG 2.2 A/AA browser audit.
7. Generates SHA-256 checksums and publishes the GitHub Release with the distribution files attached.

Manual WCAG verification is not a release gate, per the owner's explicit decision. Automated accessibility evidence remains recorded, without claiming full WCAG 2.2 AA conformance certification.

The project license decision is adopted: **GNU AGPL-3.0-or-later**. Copyright remains with each respective author; contributions are licensed, not assigned. The license permits forks and lawful commercial use and does not grant project trademarks. See [LICENSE](../LICENSE), [LICENSE-DECISION.md](../LICENSE-DECISION.md), and [CONTRIBUTING.md](../CONTRIBUTING.md).

## Maintainer procedure for a future release

Do not repeat the `v0.1.0` release. The next intentional version is `0.2.0`, whose version bump is committed on `main`; the `v0.2.0` tag is pushed from that commit, which is what triggers the release:

```bash
git checkout main
git pull --ff-only origin main

# Confirm the exact version declared by the project.
python -c "import tomllib; print(tomllib.load(open('pyproject.toml', 'rb'))['project']['version'])"

# VERSION is the exact approved version, here 0.2.0.
git tag -a vVERSION -m "HUMANITY OS VERSION"
git push origin vVERSION
```

The tag push triggers the release workflow. A manually dispatched release must target the current `main` HEAD and supply the exact project version. If any automated gate fails, no GitHub Release is created. Do not bypass a failed gate by creating a release manually.

## Current status

The initial `v0.1.0` release is published and verified, with the repository status recording successful release workflow and CI execution on `89187ec43dcde39bbd0adf9373f5dd06c2c2effe`. The project version is now `0.2.0`; the `v0.2.0` tag is pushed from the commit that carries the bump, and every later release again requires a deliberate version increment and fresh exact-tag validation.

Manual accessibility verification has been explicitly cancelled as a release requirement. Real-world OCR evaluation, clean-machine restore/crash-recovery validation, and independent security review remain deferred by owner instruction and are not release gates.
