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


## 0.3c technical acceptance update — 2026-12-19

- The workspace isolation and role/capability acceptance stack is documented in PR #464 and child PR #474. Exact-head CI #2773 passed 527 tests on the recorded PR #464 head; CI #2774 passed 534 tests on PR #474's exact head.
- Draft PR #475 completes the distinct human principal `inactive` lifecycle and immediate session revocation. Exact-head CI [#2778](https://github.com/JoTalbot/humanity-os/actions/runs/50488713554) passed on the final head `6f5df24c286a790b78a7a02bc6511b4edd423092`, including lint, JavaScript syntax, pytest, dependency audit, wheel/sdist build and verification, clean-wheel smoke test, and automated axe browser audit.
- Automated axe reported no violations and two incomplete `aria-prohibited-attr` checks on Notes and Memory Review. Manual WCAG verification remains explicitly deferred; this is not a manual WCAG 2.2 AA certification.
- Technical implementation evidence for the current 0.3c acceptance stack is complete, but this is not release authorization. PRs remain Draft/open, Issue #42 remains open for owner review and the separate branch/merge decision, and the non-owner `/v1/*` gate remains fail-closed.
- No PR merge, deployment, collaborator enablement, public registration, remote hosting, federation, or autonomous external actions are included.

- CI trigger coverage for stacked pull requests targeting `feat/**` and `docs/**` is proposed separately in Draft PR [#478](https://github.com/JoTalbot/humanity-os/pull/478), based on `main`. Its exact-head CI [#2780](https://github.com/JoTalbot/humanity-os/actions/runs/50488752075) passed on `42b27b229f9fb5b2642b51d397caafe7909fbaed`; the trigger change will take effect for the default workflow only after an approved merge.
- The documentation update in PR #476 itself passed exact-head CI [#2779](https://github.com/JoTalbot/humanity-os/actions/runs/50488726713) on `963aa5786e59a1fe26831ff43f82f6632c5335ae`. Test-only fixture corrections in PR #477 passed exact-head CI #2777 on `e0dfbf6c916f2fb8fff5ddbf5d383bb20d42719d`.
