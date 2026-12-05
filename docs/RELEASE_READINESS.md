# Release readiness — 2026-12-05

## Current candidate

- Repository: `JoTalbot/humanity-os`.
- Candidate: [PR #35](https://github.com/JoTalbot/humanity-os/pull/35), branch `docs/reconcile-document-intelligence-status`.
- Exact current HEAD and CI state are authoritative in the PR checks; do not reuse a previous checkpoint as evidence for a later commit.
- The candidate includes the adopted AGPL-3.0-or-later license, package SPDX metadata, contributor ownership policy, and WCAG 2.2 AA target.
- OCR accuracy evaluation on representative real-world scans is explicitly **deferred by the owner** and is not a current completion gate. Resume only when the owner requests it.
- Clean-machine encrypted-backup restore and crash-recovery exercise is explicitly **deferred by the owner** and is not a current completion gate. Resume only when the owner requests it.
- WCAG 2.2 AA is the approved target. The implementation and verification plan is in [ACCESSIBILITY.md](ACCESSIBILITY.md); conformance must not be claimed until the planned checks are completed.

## Branch audit

- 18 stale branches have no unique commits relative to `main`.
- `dependabot/github_actions/actions/checkout-7` has one unique commit; the checkout v7 change is already present in the candidate CI workflow.
- `feature/document-binary-ingestion` has 33 unique commits and is two commits behind `main`, with 11 changed paths overlapping files that have since evolved on the candidate. It must be semantically reconciled or archived; a blind merge is unsafe.
- The connected GitHub action set available in this session does not expose a delete-ref/delete-branch operation. Do not fake branch deletion by force-moving refs. The remaining branches cannot be removed through the current connector.

## Engineering milestones

| Milestone | Status | Evidence |
|---|---|---|
| 75%: encrypted backup foundation and guarded restore implementation | Complete | AES-256-GCM/scrypt create, verify and restore; encrypted pre-restore safety snapshot; regression coverage |
| 90%: isolated document ingestion, opt-in OCR, source lifecycle, authentication controls | Complete | Exact-HEAD CI on prior checkpoint; see PR #35 checks |
| Licensing decision | Complete | AGPL-3.0-or-later selected; LICENSE and SPDX package metadata added |
| Accessibility target | Complete | WCAG 2.2 AA adopted; implementation and verification plan published |
| Real-world OCR evaluation | Deferred by owner | Resume only when explicitly requested |
| Clean-machine restore/crash-recovery exercise | Deferred by owner | Resume only when explicitly requested |

## Product boundary for 0.1

- Supported product: single-owner, local-only workspace. API remains loopback-only; no external provider is configured by default.
- MFA, multi-user isolation, remote deployment, and remote password recovery are outside the 0.1 scope.
- Isolated PDF/DOCX/OCR parsing requires Linux bubblewrap. Non-Linux parsing fails closed; Linux is the supported 0.1 runtime target.
- Backup passphrases are owner-held and not recoverable by HUMANITY OS. Store them separately in a trusted password manager.

## Remaining implementation/integration work

1. Complete the WCAG 2.2 AA implementation and verification work; do not claim certified conformance prematurely.
2. Reconcile or archive the divergent document-ingestion branch without losing unique functionality.
3. Merge the validated candidate to `main` after exact-HEAD CI passes.
4. Remove all non-main branches after their contents are reconciled or confirmed obsolete.
5. Validate a versioned release on `main`.

## Release decision

The owner has resolved the license selection, accessibility target, and deferral of OCR and operational recovery validation. Remaining work is implementation/integration. The repository is not yet in the requested single-branch state. Do not claim final completion until GitHub confirms that only `main` remains and the final release checks pass.
