# Release readiness — 2026-12-05

## Integration

- PR #35 is merged into `main` as squash commit [e88da3c7f9a31c1ed753b617c0712920784339b6](https://github.com/JoTalbot/humanity-os/commit/e88da3c7f9a31c1ed753b617c0712920784339b6).
- Follow-up main commits added the AGPL legal notice to the interactive UI, packaged the license text, and added an end-to-end test for the notice.
- Latest known main commit: `22596154ed28cc97eb41d8bcb38920943d65a3a1`.
- Exact-HEAD CI for this final commit was not available from the connected run query. Do not treat earlier CI as validation of these last changes.

## Adopted owner decisions

- **License:** GNU AGPL-3.0-or-later for project code, specifications, and documentation unless a file carries a separate third-party notice. Contributors retain their copyright and license their contributions; no assignment is required. See [LICENSE](../LICENSE) and [LICENSE-DECISION.md](../LICENSE-DECISION.md).
- **Accessibility:** WCAG 2.2 AA is the approved target. See [ACCESSIBILITY.md](ACCESSIBILITY.md). Adoption is complete; conformance verification is not yet complete.
- **OCR real-world evaluation:** deferred by owner, not a current gate. Resume only when explicitly requested.
- **Clean-machine restore/crash-recovery exercise:** deferred by owner, not a current gate. Resume only when explicitly requested.

## Repository cleanup

The owner-confirmed cleanup workflow [run #47570053886](https://github.com/JoTalbot/humanity-os/actions/runs/47570053886) successfully deleted all 20 non-main branch refs. A fresh GitHub branch query independently confirms that `main` is the only remaining branch.

## Remaining release work

1. Run and pass CI on the exact latest main SHA.
2. Complete WCAG 2.2 AA automated, keyboard, screen-reader, contrast, reflow, focus, and target-size checks; fix findings.
3. Delete all non-main branch refs, preserving `main` only.
4. Create a version tag matching `pyproject.toml` and verify the release workflow.

The owner explicitly deferred real-world OCR evaluation and clean-machine restore/crash-recovery validation. These are tracked for a later cycle and must not be presented as current blockers.
