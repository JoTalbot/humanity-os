# Repository status — 2026-12-05

## Source of truth

- Default branch: `main`.
- PR #35 was squash-merged into `main`: [merge commit e88da3c7f9a31c1ed753b617c0712920784339b6](https://github.com/JoTalbot/humanity-os/commit/e88da3c7f9a31c1ed753b617c0712920784339b6).
- The integration includes isolated PDF/DOCX ingestion, opt-in OCR pipeline, source lifecycle, authentication/session controls, AGPL licensing, and the WCAG 2.2 AA target.
- Follow-up commits added the packaged AGPL license notice and UI legal footer, plus an end-to-end assertion for the legal notice.
- Branch cleanup workflow [run #47570053886](https://github.com/JoTalbot/humanity-os/actions/runs/47570053886) deleted all 20 non-main branches. A fresh GitHub branch query confirms exactly one branch remains: `main`.
- Latest verified main HEAD before this status refresh: `0d880361e757215ca05a16b587307f1a0c5ac444`.
- Exact-HEAD CI [run #47572748658](https://github.com/JoTalbot/humanity-os/actions/runs/47572748658) completed successfully.

## Owner decisions

- Project-wide license: **GNU AGPL-3.0-or-later**. Copyright stays with each author/contributor; contributions are licensed, not assigned. The license permits forks and lawful commercial use and does not grant project trademarks.
- Accessibility target: **WCAG 2.2 AA**, approved by the owner. Adoption is complete; conformance is not certified until all required manual and assistive-technology checks are evidenced.
- Representative real-world OCR evaluation: explicitly deferred by the owner; not a current completion gate.
- Clean-machine encrypted-backup restore and crash-recovery exercise: explicitly deferred by the owner; not a current completion gate.
- Independent security review is not mandatory and remains deferred until the owner explicitly requests it.

## Verified engineering evidence

The exact-HEAD CI run #47572748658 passed:
- Ruff lint and JavaScript syntax validation.
- Full pytest suite: **276 passed**, one warning.
- Dependency vulnerability audit.
- Wheel and source distribution build and content checks.
- Clean virtual-environment installation and packaged CLI/UI smoke tests.
- axe-core WCAG 2.2 A/AA scan on login, overview, notes, documents, memory review, agents, and security screens; no violations or incomplete axe checks were reported.
- A basic keyboard focus visibility assertion.

Automated accessibility checks do not replace the remaining manual keyboard, screen-reader, contrast, zoom/reflow, focus-obscuration, and target-size verification.

## Product boundary for 0.1

- Single-owner, local-only workspace; loopback-only API. No external provider is configured by default.
- Linux is the supported runtime for isolated PDF/DOCX/OCR parsing; bubblewrap is required and unsupported hosts fail closed.
- MFA, multi-user isolation, remote password recovery, and remote deployment are outside the 0.1 scope.
- Backup passphrases are owner-held and cannot be recovered by HUMANITY OS.

## Remaining work

1. Complete and record manual WCAG 2.2 AA verification, including keyboard-only workflows and available screen-reader checks; fix any findings.
2. Run the release workflow for the version declared in `pyproject.toml` only after the accessibility evidence is complete.
3. Verify the published release artifacts and checksums.

OCR real-world evaluation and clean-machine restore/crash-recovery validation remain deferred by owner instruction and must not be resumed until explicitly requested.
