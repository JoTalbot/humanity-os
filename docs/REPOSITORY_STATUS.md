# Repository status — 2026-12-05

## Current source of truth

- Repository: `JoTalbot/humanity-os`.
- Integration candidate: PR #35, branch `docs/reconcile-document-intelligence-status`, base `main`.
- The current OCR implementation is being developed on this candidate; its exact HEAD and CI state are recorded after the feature batch completes.
- `main` remains unchanged at `bb631d130ea6f9b75f77bab94fd48ac861142038`.
- PR #35 remains open and unmerged. No merge, release, publication, or deployment is authorized or performed.

## Validation

- The earlier isolated-parser implementation passed CI at [run #779](https://github.com/JoTalbot/humanity-os/actions/runs/47528594141). The OCR increment is a new code change and must be validated on its own exact HEAD.
- The workflow passed Ruff, pytest, pip-audit, wheel/sdist build, distribution-content verification, and clean-virtual-environment installation/application smoke checks.
- The sandbox filesystem review finding is fixed: the worker no longer mounts the host root filesystem. It receives explicit read-only Python runtime, system-library, application, and input mounts. A regression test rejects a root bind.
- The related inline review thread is resolved.
- Do not treat the earlier successful run as validation of the OCR increment. Manual operator acceptance remains deferred and production readiness is not established.

## Implemented product capabilities

HUMANITY ONE is a local-first, single-owner workspace with:
- Authenticated owner sessions, CSRF protection, login throttling, and a loopback-only network boundary.
- Knowledge records, evidence provenance, conflict review, reasoning snapshots, and source-aware retrieval.
- Explicit memory proposals with separate owner approval, append-only lifecycle events, and workspace portability.
- A constrained one-tool Agent Runtime with process identity, expiring leases, renewal, transactional recovery, and lease-fenced memory proposal side effects. This is not an OS sandbox or a multi-host runtime.
- A provider-neutral model gateway and source-grounded answer flow. No provider is configured by default; outbound model traffic remains disabled unless a provider is explicitly injected and the request opts in.
- TXT/Markdown ingestion and bounded PDF/DOCX ingestion. Binary originals, SHA-256, parser identity/version, PDF page count, and structured PDF page/DOCX paragraph/table locators are retained. Workspace export schema is 1.5.0.

## Document parser boundary

PDF/DOCX uploads are authenticated and capped at 10 MiB. PDF parsing is limited to 100 pages and 1,000,000 extracted characters. DOCX archives have entry-count, expanded-size, per-entry, compression-ratio, path, and active-content preflight checks.

Parsing runs in a separate Linux bubblewrap worker with private network/PID/IPC namespaces, explicit read-only runtime/application/input mounts, hidden writable home/temp areas, no capabilities, OS CPU/address-space/file-size/descriptor/process limits, and a 15-second parent-enforced timeout. The parent validates parser identity, source hash, text size, page count, locator kinds, and locator ranges before persistence. Unsupported hosts fail closed with HTTP 503. This is process isolation, not a complete container/VM boundary; keep the service loopback-only. Scanned-PDF OCR is now an explicit opt-in path (`?ocr=true`) inside the same isolated worker. It uses PDFium and Tesseract (English and Ukrainian), processes at most 10 scanned pages, preflights an 8-megapixel per-page render cap, and retains per-page engine/language/confidence provenance. Original PDF bytes and SHA-256 remain unchanged. This implementation awaits CI validation.

## Branch inventory

The latest branch search returned 21 branches, including `main` and the active documentation candidate. The previous baseline comparison found 17 branches with no unique commits, one dependabot branch with one workflow-only commit, and `feature/document-binary-ingestion` with divergent history and overlapping document-ingestion changes. Those per-branch counts are a dated snapshot, not current cleanup authorization. The available GitHub operations in this session do not expose a branch-delete operation, so physical cleanup to leave only `main` is not complete. Preserve branch history; do not delete, rewrite, or merge refs as part of routine feature work.

## Remaining priorities

1. **OCR validation.** Run focused parser/API tests and the full milestone CI on the new exact HEAD; then verify Tesseract availability and OCR quality on representative English/Ukrainian scans. OCR confidence is heuristic, not a truth score.
2. **Workspace usability.** Improve source navigation, document review, and citation traceability without weakening local-only access or owner approval.
3. **Privacy and operations.** Continue documenting unresolved recovery, MFA, retention, backup encryption, licensing, governance, and supported-platform decisions.
4. **Provider activation.** Keep real provider adapters disabled until disclosure, data classification, secret injection, retention terms, timeout/quota policy, and explicit opt-in are implemented.

## Current limits

This remains a single-owner, loopback-only local prototype. It is not a multi-user or production deployment. OCR is opt-in and not yet validated on real-world scans; password recovery, MFA, multi-tenant isolation, safe remote deployment, backup encryption at the application layer, and ratified public governance are not complete. Citation provenance checks do not prove semantic entailment or factual truth. Manual operator acceptance remains deferred and unvalidated; it is not a current development gate.

This file is the current repository-status snapshot. Older status and release-readiness snapshots are historical evidence tied to their recorded dates and commit SHAs.
