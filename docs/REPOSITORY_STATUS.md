## Repository status — 2026-12-05

## Current source of truth

- Repository: `JoTalbot/humanity-os`.
- Integration candidate: [PR #35](https://github.com/JoTalbot/humanity-os/pull/35), branch `docs/reconcile-document-intelligence-status`, base `main`.
- Latest implementation checkpoint: `1817fa25bbe9375ba547d41f57d1c13711e7c649`, **158 commits ahead / 0 behind** `main`.
- `main` remains unchanged at `bb631d130ea6f9b75f77bab94fd48ac861142038`.
- PR #35 remains open, unmerged, and mergeable. No merge, release, publication, or deployment has been performed.

## Latest completed batch

- Added authenticated original-source retrieval for PDF/DOCX. The stored binary is decoded and SHA-256 verified before response; PDF is inline, DOCX is an attachment, responses are no-store and nosniff.
- Added atomic document deletion across extracted text, chunks, and original binary.
- Memory-linked documents cannot be deleted without explicit `detach_memory_sources=true`. Confirmed detachment clears the source IDs but preserves memory content and appends a portable `source_detached` lifecycle event.
- Added source retrieval, integrity-failure, document deletion, provenance detachment, and export/import regressions.
- Added an end-to-end authenticated owner journey covering CSRF, knowledge, documents, source context, explicit memory approval, archive/restore, no-provider behavior, export secret exclusion, and logout.
- Added owner security controls: active browser-session inventory without secret disclosure, CSRF-protected revocation of other sessions, atomic current-password-verified rotation, full session revocation after rotation, and security-event visibility.
- Added four focused authentication-management regressions.
- Updated Document Intelligence, privacy, retention, workspace UI, acceptance, and release-readiness documentation.

## Exact CI evidence

- [CI run #924](https://github.com/JoTalbot/humanity-os/actions/runs/47551269776) and [PR CI run #925](https://github.com/JoTalbot/humanity-os/actions/runs/47551274883) passed on exact implementation HEAD `1817fa25bbe9375ba547d41f57d1c13711e7c649`: Ruff, Node syntax check, **261 passed / 1 warning**, pip-audit with no known vulnerabilities, wheel/sdist builds, distribution-content verification, and clean-virtual-environment packaged-app smoke test.
- The isolated scanned-PDF OCR integration test remains part of the suite. Its generated fixture does not establish real-world OCR quality.
- The parser worker does not mount the host root filesystem; it uses explicit read-only mounts and bounded process resources.

## Readiness boundary

The local 0.1 feature implementation is CI-validated. It is not a production-ready or certified release. Open decisions include encrypted backup/key recovery, legal stewardship and licensing, governance, retention guarantees, formal accessibility target/audit, password recovery/MFA/multi-user support, real-world OCR evaluation, and cross-platform clean-machine recovery. Manual operator acceptance remains deferred by owner and is not a current development gate. Remote deployment and external provider activation are outside the authorized scope.

## Implemented product capabilities

HUMANITY ONE is a local-first, single-owner workspace with:
- Authenticated owner sessions, CSRF protection, login throttling, browser session inventory/revocation, current-password-verified password rotation, and a loopback-only network boundary.
- Knowledge records, evidence provenance, conflict review, reasoning snapshots, and source-aware retrieval.
- Explicit memory proposals with separate owner approval, append-only lifecycle events, and workspace portability.
- A constrained one-tool Agent Runtime with process identity, expiring leases, renewal, transactional recovery, and lease-fenced memory proposal side effects. This is not an OS sandbox or a multi-host runtime.
- A provider-neutral model gateway and source-grounded answer flow. No provider is configured by default; outbound model traffic remains disabled unless a provider is explicitly injected and the request opts in.
- TXT/Markdown ingestion and bounded PDF/DOCX ingestion. Binary originals, SHA-256, parser identity/version, PDF page count, and structured PDF page/DOCX paragraph/table locators are retained. Workspace export schema is 1.5.0.

## Document parser boundary

PDF/DOCX uploads are authenticated and capped at 10 MiB. PDF parsing is limited to 100 pages and 1,000,000 extracted characters. DOCX archives have entry-count, expanded-size, per-entry, compression-ratio, path, and active-content preflight checks.

Parsing runs in a separate Linux bubblewrap worker with private network/PID/IPC namespaces, explicit read-only runtime/application/input mounts, hidden writable home/temp areas, no capabilities, OS CPU/address-space/file-size/descriptor/process limits, and a 15-second parent-enforced timeout. The parent validates parser identity, source hash, text size, page count, locator kinds, and locator ranges before persistence. Unsupported hosts fail closed with HTTP 503. This is process isolation, not a complete container/VM boundary; keep the service loopback-only. Scanned-PDF OCR is now an explicit opt-in path (`?ocr=true`) inside the same isolated worker. It uses PDFium and Tesseract (English and Ukrainian), processes at most 10 scanned pages, preflights an 8-megapixel per-page render cap, and retains per-page PDFium-renderer/Tesseract-engine/language/confidence provenance. Original PDF bytes and SHA-256 remain unchanged. The parser/OCR implementation passed the exact-head CI suite above; generated fixtures do not establish real-world OCR accuracy.

## Branch inventory

The latest branch search returned 21 branches, including `main` and the active documentation candidate. The previous baseline comparison found 17 branches with no unique commits, one dependabot branch with one workflow-only commit, and `feature/document-binary-ingestion` with divergent history and overlapping document-ingestion changes. Those per-branch counts are a dated snapshot, not current cleanup authorization. The available GitHub operations in this session do not expose a branch-delete operation, so physical cleanup to leave only `main` is not complete. Preserve branch history; do not delete, rewrite, or merge refs as part of routine feature work.

## Remaining priorities

1. **OCR validation.** Run focused parser/API tests and the full milestone CI on the new exact HEAD; then verify Tesseract availability and OCR quality on representative English/Ukrainian scans. OCR confidence is heuristic, not a truth score.
2. **OCR evaluation.** Validate representative English/Ukrainian scans from real devices; OCR confidence remains heuristic.
3. **Privacy and operations.** Resolve backup encryption/key recovery, password recovery/MFA, retention, licensing, governance, supported-platform and formal accessibility decisions.
4. **Provider activation.** Keep real provider adapters disabled until disclosure, data classification, secret injection, retention terms, timeout/quota policy, and explicit opt-in are implemented.

## Current limits

This remains a single-owner, loopback-only local prototype. It is not a multi-user or production deployment. OCR is opt-in and not yet validated on real-world scans; password recovery, MFA, multi-tenant isolation, safe remote deployment, backup encryption at the application layer, and ratified public governance are not complete. Citation provenance checks do not prove semantic entailment or factual truth. Manual operator acceptance remains deferred and unvalidated; it is not a current development gate.

This file is the current repository-status snapshot. Older status and release-readiness snapshots are historical evidence tied to their recorded dates and commit SHAs.
