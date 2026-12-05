# Repository status — 2026-12-05

## Current source of truth

- Repository: `JoTalbot/humanity-os`.
- Active integration candidate: [PR #35](https://github.com/JoTalbot/humanity-os/pull/35), branch `docs/reconcile-document-intelligence-status`, base `main`.
- Current candidate HEAD: `71d92dc8583c147846017fe4bc874d045eb6667a` on `docs/reconcile-document-intelligence-status`.
- Candidate is **179 commits ahead / 0 behind** `main`; compare status is `ahead`, with merge base `bb631d130ea6f9b75f77bab94fd48ac861142038`.
- `main` remains unchanged at `bb631d130ea6f9b75f77bab94fd48ac861142038`.
- PR #35 is open and GitHub reports it mergeable; it is not merged. No merge, tag, public release, publication, or deployment has been performed.
- Exact-current-HEAD CI: [push run](https://github.com/JoTalbot/humanity-os/actions/runs/47560196410) and [PR run](https://github.com/JoTalbot/humanity-os/actions/runs/47560201700), both successful. The quality job completed Ruff, Node syntax validation, pytest, pip-audit, wheel/sdist build, distribution-content verification, and clean-virtual-environment package smoke tests.

## Readiness

**Engineering readiness: 90%. Final public release readiness: blocked.**

The 75% and 90% engineering milestones have been reached on the candidate branch. The latest exact-HEAD CI reports **276 tests passed, 1 warning**, Ruff and JavaScript syntax checks passed, pip-audit found no known vulnerabilities, wheel and source distribution builds passed, distribution contents were verified, and a clean-virtual-environment package/CLI/UI smoke test passed.

The 90% figure is an engineering milestone estimate, not a claim that the product is legally cleared, validated on representative private scans, accessibility-certified, or ready for public distribution.

## Completed engineering work

- Single-owner local workspace with Argon2id authentication, opaque sessions, CSRF protection, login throttling, loopback-only API enforcement, session inventory/revocation, and password rotation.
- Workspace portability, integrity checks, provenance/history handling, explicit owner-controlled memory lifecycle, and constrained local Agent Runtime.
- Bounded PDF/DOCX parsing in a no-network Linux bubblewrap worker; optional PDFium/Tesseract OCR is opt-in and isolated.
- Document-original retrieval with SHA-256 verification, transactional document deletion, explicit memory-source detachment, and append-only audit history.
- Offline OCR evaluator with Unicode normalization, per-page CER/WER, per-language reporting, manifest path containment, and resource bounds.
- Generated English OCR fixture threshold test. This proves the pipeline and evaluator execute; it is not representative real-scanner validation.
- Automated accessibility smoke tests for labels, landmarks, unique IDs, named buttons, focus styling, and reduced motion. These do not constitute a formal WCAG audit.
- Password-encrypted SQLite backup create/verify/restore using scrypt and AES-256-GCM. Encrypted restore creates an encrypted pre-restore safety copy; wrong passphrases and tampering fail closed. A regression confirms that an authenticated but invalid SQLite payload cannot replace the active workspace and that the encrypted safety copy remains recoverable.
- Tag-triggered release workflow checks version/tag agreement, a real license file and resolved metadata, tag ancestry on `main`, full quality/security gates, distributions, Twine validation, and SHA-256 checksums before GitHub Release publication.

## Final release gates

1. **License and governance decision:** `LICENSE-DECISION.md` explicitly says no license is asserted. There is no `LICENSE` file and `pyproject.toml` still has placeholder license metadata. Code, documentation/specification licensing, contributor rights, trademarks, stewardship, and governance require an explicit owner decision and appropriate legal/IP review. The release workflow intentionally blocks publication until this is resolved.
2. **Real-world OCR evidence:** a private, representative English/Ukrainian corpus with human-checked page transcripts is required. Run `humanity-os-ocr-eval`, review critical fields, and record device/scan conditions and per-language results. No such corpus is present in the repository or CI.
3. **Accessibility conformance:** choose a formal target (WCAG 2.2 AA is a reasonable starting point) and complete a manual/assistive-technology audit. Current smoke tests are not certification.
4. **Operational recovery evidence:** execute a clean Linux restore and crash-recovery exercise with disposable data on the supported runtime. CI tests cover backup/restore logic, but do not replace an operator recovery exercise.
5. **Integration and publication:** after the preceding gates are resolved, review and merge PR #35, tag a commit on `main` matching `pyproject.toml`, and require the release workflow to pass. No tag or release currently exists.

## Product boundary for 0.1

- Single-owner, local-only workspace; loopback-only API. No external provider is configured by default.
- Linux is the supported runtime for isolated PDF/DOCX/OCR parsing; bubblewrap is required and unsupported hosts fail closed.
- MFA, multi-user isolation, remote password recovery, remote deployment, and external provider activation are outside the 0.1 scope.
- Backup passphrases are owner-held and cannot be recovered by HUMANITY OS. Store them separately in a trusted password manager.
- Manual operator acceptance remains deferred by owner and is not treated as a routine development gate; the clean restore/crash-recovery evidence above remains a release-readiness gate.

## Release decision

The **90% engineering milestone is complete**. The final public release is **not ready**. Licensing/governance, representative OCR validation, formal accessibility conformance, and operational recovery evidence remain substantive gates. Do not add a placeholder license, fabricate OCR evidence, or claim a certification to make the release workflow green.
