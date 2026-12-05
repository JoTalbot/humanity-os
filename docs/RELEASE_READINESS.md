# Release readiness — 2026-12-05

## Current candidate

- Repository: `JoTalbot/humanity-os`.
- Candidate: [PR #35](https://github.com/JoTalbot/humanity-os/pull/35), branch `docs/reconcile-document-intelligence-status`.
- Latest validated implementation checkpoint: `632f1a8fffddb1ad86eea60f76a59b08ce675adb`.
- PR #35 is open and mergeable, **177 commits ahead / 0 behind** `main`; it is not merged.
- `main` remains unchanged at `bb631d130ea6f9b75f77bab94fd48ac861142038`.
- Exact-HEAD CI passed: [push #962](https://github.com/JoTalbot/humanity-os/actions/runs/47558257957) and [PR #963](https://github.com/JoTalbot/humanity-os/actions/runs/47558262919).
- Validation: **276 tests passed, 1 warning**; Ruff and Node syntax checks passed; `pip-audit` found no known vulnerabilities; wheel and sdist builds and distribution-content checks passed; clean-venv package, CLI, and UI smoke tests passed.

## Engineering milestones

| Milestone | Status | Evidence |
|---|---|---|
| 75%: encrypted backup foundation and reliable restore safety copy | Complete | AES-256-GCM/scrypt create, verify and restore; encrypted pre-restore snapshot; tamper/wrong-passphrase/destination collision tests |
| 90%: OCR measurement, accessibility smoke coverage, release automation | Complete | Bounded CER/WER evaluator, generated OCR fixture, accessibility smoke tests, tag-gated release workflow |
| Final public release | Blocked | Owner/legal decisions and real-world validation evidence remain outstanding |

## Product boundary for 0.1

- Supported product: single-owner, local-only workspace. API remains loopback-only; no external provider is configured by default.
- MFA, multi-user isolation, remote deployment, and remote password recovery are outside the 0.1 scope. The local owner can rotate/reset the password through the local CLI.
- Isolated PDF/DOCX/OCR parsing requires Linux bubblewrap. Non-Linux parsing fails closed; Linux is the supported 0.1 runtime target.
- Backup passphrases are owner-held and not recoverable by HUMANITY OS. Store them separately in a trusted password manager.

## Remaining gates before public release

1. **License and governance:** `LICENSE-DECISION.md` states that no license is asserted. No `LICENSE` file exists, and `pyproject.toml` contains placeholder license metadata. The owner must choose the licensing model for code and documentation/specifications and resolve contributor rights, trademarks, stewardship, and governance with appropriate legal/IP review. The release workflow intentionally blocks publication until a real license and resolved metadata exist.
2. **Real-world OCR:** supply a private representative English/Ukrainian scan corpus with human-checked page transcripts. Run `humanity-os-ocr-eval`, inspect critical fields, and record results. Generated CI fixtures are not a substitute.
3. **Accessibility:** select a formal conformance target (recommended starting point: WCAG 2.2 AA) and complete a full manual/assistive-technology audit. Current smoke tests do not prove conformance.
4. **Operational recovery:** perform a clean Linux restore and crash-recovery exercise with disposable data. CI tests cover backup/restore logic but do not establish operational recovery readiness.
5. **Integration:** after the preceding gates are resolved, review and merge PR #35, create a version tag matching `pyproject.toml` on `main`, and require the release workflow to pass. No tag or public release has been created.

## Release decision

The engineering 90% milestone is reached, but **the final public release is not ready**. These remaining gates cannot be honestly completed by changing code or editing a percentage. Do not merge, tag, publish, deploy, or claim 100% readiness until they are resolved.
