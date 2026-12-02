# Repository status — 2026-12-02

## Current source of truth

- Repository: `JoTalbot/humanity-os`
- Active branch: `main`
- Current main HEAD at this inspection: `bb631d130ea6f9b75f77bab94fd48ac861142038` — `feat: complete PDF and DOCX document ingestion`.
- The PDF/DOCX implementation is merged. It is not an outstanding design-only task.

## Validation

- Main HEAD CI run: [run #774](https://github.com/JoTalbot/humanity-os/actions/runs/46908418404) — completed successfully.
- The quality job completed Ruff, pytest, pip-audit, wheel/sdist build, distribution-content verification, and clean-virtual-environment application smoke test.
- PR #35 contains the isolated parser implementation, but no workflow run or combined status is attached to its latest head in this inspection; it is not CI-validated or merged.
- This validates the exact main HEAD above. Do not infer that manual operator acceptance or production readiness has been completed.

## Implemented product capabilities

HUMANITY ONE is a local-first, single-owner workspace with:
- Authenticated owner sessions, CSRF protection, login throttling, and a loopback-only network boundary.
- Knowledge records, evidence provenance, conflict review, reasoning snapshots, and source-aware retrieval.
- Explicit memory proposals with separate owner approval, append-only lifecycle events, and workspace portability.
- A constrained one-tool Agent Runtime with process identity, expiring leases, renewal, transactional recovery, and lease-fenced memory proposal side effects. This is not an OS sandbox or a multi-host runtime.
- Provider-neutral model gateway and source-grounded answer flow. No provider is configured by default; outbound model traffic remains disabled unless a provider is explicitly injected and the request opts in.
- TXT/Markdown ingestion and bounded PDF/DOCX ingestion. Binary originals, SHA-256, parser identity/version, PDF page count, and structured PDF page/DOCX paragraph/table locators are retained. Workspace export schema is 1.5.0 with import compatibility for earlier schemas.

## Document parser boundary

PDF/DOCX uploads are authenticated and capped at 10 MiB. PDF parsing is limited to 100 pages and 1,000,000 extracted characters. DOCX archives have entry-count, expanded-size, per-entry, compression-ratio, path, and active-content preflight checks.

Parsing now runs in a separate Linux bubblewrap worker with a private network/PID namespace, read-only runtime/application mounts, hidden home directories, no capabilities, OS CPU/address-space/output-file/descriptor/process limits, and a 15-second parent-enforced timeout. The parent validates parser identity, source hash, text size, page count, locator kinds, and locator ranges before persistence. Unsupported hosts fail closed with HTTP 503. This is process isolation, not a complete container/VM boundary; keep the service loopback-only. OCR for scanned PDFs is a separate later stage.

## Branch inventory

The baseline branch search, before opening this documentation PR, returned 20 refs: `main` plus 19 other branches. The current documentation branch for PR #35 is an additional temporary ref. Comparing each branch against `main` found:
- 17 branches with zero unique commits, strictly behind `main`.
- `dependabot/github_actions/actions/checkout-7`: one unique workflow-only commit and 166 commits behind.
- `feature/document-binary-ingestion`: 33 commits ahead and 2 behind, with a divergent history and file changes overlapping the merged document-ingestion work. Do not delete or merge it without reviewing that diff.
- The available GitHub operations in this session can search and update refs but do not expose a branch-delete operation. Physical cleanup to leave only `main` is therefore not complete.

At baseline inspection there were no open pull requests; this documentation correction is now tracked in [PR #35](https://github.com/JoTalbot/humanity-os/pull/35). Older branch refs are not equivalent to unmerged product work; compare their trees before any cleanup.

## Remaining priorities

1. **OCR.** Treat scanned-PDF OCR as a separate optional pipeline with explicit resource, provenance, and quality limits. Parser isolation is implemented on PR #35 and awaits CI validation.
2. **Workspace usability.** Improve source navigation and document review without weakening local-only access or owner approval.
4. **Provider activation.** Keep real provider adapters disabled until owner-facing disclosure, data classification, secret injection, retention terms, timeout/quota policy, and explicit opt-in are implemented.

## Current limits

This remains a single-owner, loopback-only local prototype. It is not a multi-user or production deployment. OCR, password recovery, MFA, multi-tenant isolation, safe remote deployment, backup encryption at the application layer, and ratified public governance are not complete. Citation provenance checks do not prove semantic entailment or factual truth. Manual operator acceptance remains deferred and unvalidated; it is not a current development gate.
