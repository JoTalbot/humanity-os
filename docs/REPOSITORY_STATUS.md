# Repository status — 2026-12-05

## Source of truth

- Default branch: `main`.
- PR #35 was squash-merged into `main`: [merge commit e88da3c7f9a31c1ed753b617c0712920784339b6](https://github.com/JoTalbot/humanity-os/commit/e88da3c7f9a31c1ed753b617c0712920784339b6).
- The integration includes isolated PDF/DOCX ingestion, opt-in OCR pipeline, source lifecycle, authentication/session controls, AGPL licensing, WCAG 2.2 AA target, and the owner-approved deferrals.
- Follow-up main commits added the packaged AGPL license notice and UI legal footer, plus an end-to-end assertion for the legal notice.
- Latest main update adds `.github/workflows/prune-branches.yml`, a manually dispatched owner-confirmed workflow that deletes every branch except `main` and verifies the result.
- Exact latest-main CI has not yet been confirmed through the connected run query; run the existing CI workflow manually from Actions if the push-triggered run does not appear.

## Owner decisions

- Project-wide license: **GNU AGPL-3.0-or-later**. Copyright stays with each author/contributor; contributions are licensed, not assigned. The license does not prevent forks or lawful commercial use, and does not grant project trademarks.
- Accessibility target: **WCAG 2.2 AA**, approved by the owner. The target and verification plan are documented in [ACCESSIBILITY.md](ACCESSIBILITY.md). Conformance is not claimed until checks are completed.
- Representative real-world OCR evaluation: explicitly deferred by the owner; not a current completion gate.
- Clean-machine encrypted-backup restore and crash-recovery exercise: explicitly deferred by the owner; not a current completion gate.

## Branch inventory

GitHub currently reports 21 branches: `main` plus 20 non-main branches.

- 18 non-main branches have no unique commits relative to `main` and are stale.
- `dependabot/github_actions/actions/checkout-7` has one unique commit; the checkout v7 workflow change is already included in `main`.
- `feature/document-binary-ingestion` has 33 unique commits and is two commits behind `main`; its 11 changed paths overlap code that evolved in the merged implementation. It was not blindly merged.
- PR #35's head branch remains after merge.
- The connected GitHub actions available for this session do not expose branch deletion. No branch has been deleted in this batch. The requested single-branch cleanup is therefore not complete.

## Product boundary for 0.1

- Single-owner, local-only workspace; loopback-only API. No external provider is configured by default.
- Linux is the supported runtime for isolated PDF/DOCX/OCR parsing; bubblewrap is required and unsupported hosts fail closed.
- MFA, multi-user isolation, remote password recovery, and remote deployment are outside the 0.1 scope.
- Backup passphrases are owner-held and cannot be recovered by HUMANITY OS.

## Remaining work

1. Run full CI on the exact latest `main` HEAD after license/UI changes.
2. Finish WCAG 2.2 AA verification and fix any findings; do not claim conformance prematurely.
3. Delete all 20 non-main branches after preserving the merged source of truth. The connected GitHub tool currently lacks a delete-ref action.
4. Create and validate a versioned release only after the exact-HEAD checks and accessibility verification pass.

OCR real-world evaluation and clean-machine restore/crash-recovery validation remain deferred by owner instruction and should not be resumed until explicitly requested.
