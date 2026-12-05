# Release readiness — 2026-12-05

## Integration and current source

- PR #35 is merged into `main` as squash commit [e88da3c7f9a31c1ed753b617c0712920784339b6](https://github.com/JoTalbot/humanity-os/commit/e88da3c7f9a31c1ed753b617c0712920784339b6).
- Follow-up commits added the AGPL legal notice to the interactive UI, packaged the license text, and added an end-to-end test for the notice.
- Latest verified main HEAD before this readiness update: `0d880361e757215ca05a16b587307f1a0c5ac444`.
- Exact-HEAD CI [run #47572748658](https://github.com/JoTalbot/humanity-os/actions/runs/47572748658) completed successfully.
- Branch cleanup workflow [run #47570053886](https://github.com/JoTalbot/humanity-os/actions/runs/47570053886) deleted all 20 non-main refs. A fresh branch query confirms `main` is the only remaining branch.

## Adopted owner decisions

- **License:** GNU AGPL-3.0-or-later for project code, specifications, and documentation unless a file carries a separate third-party notice. Contributors retain their copyright and license their contributions; no assignment is required. See [LICENSE](../LICENSE) and [LICENSE-DECISION.md](../LICENSE-DECISION.md).
- **Accessibility:** WCAG 2.2 AA is the approved target. See [ACCESSIBILITY.md](ACCESSIBILITY.md). Adoption is complete; conformance is not certified until manual verification is recorded.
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

This automated evidence is useful but does not establish full WCAG 2.2 AA conformance by itself.

## Remaining release work

1. Complete and record manual keyboard-only checks across login, knowledge, document upload/search/source navigation, memory approval, and security/session management.
2. Complete available screen-reader spot checks and manual contrast, reflow/zoom, focus-obscuration, and target-size verification. Fix and recheck any findings.
3. Run the release workflow for the exact version in `pyproject.toml`, then verify the GitHub Release assets and SHA-256 checksums.

The owner explicitly deferred real-world OCR evaluation and clean-machine restore/crash-recovery validation. These are later-cycle items, not current release blockers. The independent security review is also deferred and is not a mandatory gate.
