# Security Threat Model 0.1

## Assets
Personal data, credentials, keys, private knowledge, agent permissions, federation trust, audit history, software supply chain and availability.

## Threats and controls

- Prompt injection: retrieved content is untrusted data; isolate instructions from data.
- Excessive agent authority: capability allowlists, short-lived scoped grants, approval gates.
- Provider leakage: data classification, minimisation, provider disclosure and local-model option.
- Account takeover: Argon2id password hashes, opaque server-side sessions, 12-hour expiry, logout revocation, password-rotation revocation, HttpOnly/SameSite=Strict cookies and CSRF token validation for cookie-authenticated mutations.
- Session database theft: only SHA-256 digests of random 256-bit session tokens and CSRF tokens are stored; host/database access remains security-critical.
- Brute force: five failed attempts per owner and source-IP bucket within a 15-minute window trigger a 15-minute lockout; successful login clears both counters. Client IP is taken from the direct ASGI peer, not an untrusted forwarded header. Distributed attacks and denial-of-service lockout still require edge controls.
- Authentication audit: password changes, login failures/successes, rate limiting, session creation and revocation are recorded without credentials or raw IP addresses. SQLite triggers reject event updates and deletes; this is application-level tamper resistance, not protection against an attacker with full database-file control.
- Shared-token disclosure: optional bearer token, cryptographic token generation, constant-time comparison and environment/secret-manager injection.
- Anonymous API exposure: authentication is fail-closed by default when no owner password or bearer token exists; protected routes return 401. The unauthenticated mode is an explicit app-factory option reserved for isolated tests.
- Network-boundary bypass: both the CLI bind validation and ASGI middleware enforce loopback-only access. The ASGI middleware checks the actual peer address for every route, including health, so direct Uvicorn startup cannot silently expose the prototype.
- Federation spoofing: signed node identity, key rotation and revocation.
- Malicious update: reproducible builds, signed releases, provenance and review.
- Audit tampering: append-only design, external checkpoints and access separation.
- Data loss/ransomware: SQLite backup creation and integrity verification are implemented; restore is covered by automated tests. Application-level backup encryption is not implemented, so backup files require host/storage-layer access controls and encryption where appropriate.
- Incomplete export: the full workspace export uses an explicit allowlist covering domain records, provenance, immutable history, reasoning and security audit metadata; credential/session material and live secrets are excluded.
- Destructive deletion: full workspace deletion is offline-only, requires explicit confirmation and a separate verified pre-deletion backup, and removes the active SQLite database plus WAL/SHM sidecars. Retained backups, snapshots and external copies remain outside the deletion boundary.
- Hallucinations: evidence references, uncertainty labels and independent verification.
- Denial of service: quotas, rate limits and graceful degradation.

## Invariants
Private by default; no self-escalation; external side effects authorised and audited; secrets excluded from prompts/logs by default; federation opt-in and revocable; security failure stops the affected operation.

## Release gates
The owner identity and session implementation is single-user local functionality, not a complete identity platform. Password recovery, MFA, session inspection/revocation UI, multi-user isolation, general API rate limits, origin policy, TLS/edge configuration, and comprehensive secret-scanning controls remain incomplete. Dependency vulnerability auditing is part of the configured CI workflow. Independent security review is not required or planned as a release gate. The API must remain loopback-only, and protected routes must remain authenticated by default. Do not expose it to a LAN or public internet.

Before broad public deployment: complete the configured automated RC validation, export/deletion verification, incident response planning, privacy/legal decisions and a public residual-risk register. Manual operator acceptance, including a clean-machine restore walkthrough, is deferred by owner and is not a current development gate. Workspace deletion is not a claim of cryptographic erasure; retained safety backups and external copies require separate retention and disposal controls.

## Document ingestion risks

The ingestion API accepts bounded UTF-8 `.txt`, `.md`, and `.markdown` content plus authenticated PDF and DOCX uploads. Binary sources are capped at 10 MiB; PDFs are limited to 100 pages and 1,000,000 extracted characters; DOCX ZIP packages are preflighted for entry count, per-entry and total expanded size, compression ratio, unsafe paths, encrypted entries, embedded objects, macros, external relationships, and altChunk content. Original binary bytes, SHA-256, parser identity/version, PDF page count, and structured source locators are retained in the local workspace and portable exports. Markdown remains inert text and must not be rendered as trusted HTML. Binary parsing runs in a separate Linux bubblewrap worker. The worker receives a read-only source file and read-only runtime/application mounts, uses private network/PID namespaces, hides host home/runtime directories, drops capabilities, and applies OS CPU, address-space, output-file, and descriptor limits; the parent enforces a wall-clock timeout and validates the complete response before persistence. If bubblewrap or the required namespaces are unavailable, binary parsing returns HTTP 503 and does not fall back to in-process execution. This is process isolation, not a complete container/VM boundary or protection against kernel vulnerabilities. Keep the service loopback-only and do not expose binary ingestion to untrusted remote users. See [issue #34](https://github.com/JoTalbot/humanity-os/issues/34). Opt-in OCR uses PDFium and Tesseract with English/Ukrainian trained data, capped page rendering and page-level provenance. OCR is not enabled by default. Images as standalone uploads, archives as user-facing formats, macros, HTML rendering, and remote URL fetching are not supported.

## OCR-specific ingestion risks

Scanned-PDF OCR is opt-in per upload and runs only inside the existing Linux bubblewrap worker. The worker has no network namespace connectivity, no capabilities, a 768 MiB address-space cap, 12 CPU-second limit, 15-second parent timeout, and bounded response size. PDF page count remains capped at 100; OCR is capped at 10 low-text pages, 8 megapixels per rendered page, and four seconds per Tesseract invocation, and 4 MiB of TSV output per page. Page dimensions are checked before rendering and actual bitmap dimensions are checked afterward. The OCR response is validated by the parent for parser identity, page locator, renderer, engine, language set, confidence range and source hash before persistence. Original PDF bytes are retained unchanged. OCR confidence is a heuristic and must not be represented as calibrated probability or factual verification. Tesseract/PDFium remain native parsing attack surfaces; keep the API loopback-only and do not treat process isolation as a VM boundary.

## Explicit memory risks

The memory API separates pending proposals from approved memory. Only a distinct authenticated owner approval endpoint creates durable memory; model generation and document retrieval do not call that endpoint. Proposal approval, rejection, archive and restore events are append-only. Portable exports include pending proposals and approved memory content, so exports and backups remain sensitive. This milestone does not provide multi-user approval, cryptographic signatures, per-item deletion, or independent security certification.

## Retrieved-content and prompt-injection risks

The `/v1/answers/context` endpoint returns source excerpts as untrusted data with document/chunk identifiers, hashes and offsets. A source may contain adversarial instructions or misleading content. A future model caller must preserve a strict separation between trusted system policy and retrieved excerpts, must not treat excerpts as instructions, and must not grant them tool permissions. The context endpoint itself does not call a model or execute source content. Its manifest SHA-256 detects accidental modification but is not a signature or authenticity proof.

Citation validation checks that cited source excerpts match the current local manifest and chunk records. It does not establish truth, source reliability, independence or logical entailment. A valid provenance result must never be presented as proof that an answer is factually correct. The validator does not persist answer text.


## Constrained agent runtime

Agent tools are statically allowlisted and one tool is invoked per explicit authenticated request. Tool inputs and outputs are bounded; run history stores digests and metadata rather than raw content. Memory proposals remain pending until a separate owner approval request. Each run is owned by a process-specific worker ID and a bounded UTC lease; configured lease durations reject non-finite, non-positive and boolean values. Conditional lease renewal, expiry recovery and terminal transitions are serialized with SQLite write transactions; stale workers cannot finish a recovered run. Same-host multi-process coordination is supported only when workers share one local SQLite database on a filesystem with reliable locking. Multi-host, network-filesystem and mixed-version rolling-upgrade deployments are unsupported. Leases use the shared host's UTC wall clock without skew compensation, so clock steps can cause early expiry or delayed recovery. This is not an OS sandbox. No shell, arbitrary code, filesystem write, network fetch, credential access, or provider activation tool is exposed.


## HTTP API authorization policy

Authenticated `/v1/*` requests are checked before endpoint execution. The middleware first requires a full Starlette path-and-method match; an unregistered URL or unsupported method is rejected with HTTP 403. It then classifies the request using special path/method cases and generic method fallbacks: GET/HEAD/OPTIONS map to `resources:read`, PUT/PATCH to `resources:update`, and DELETE to `resources:delete`. Selected POST operations have explicit read, assessment, review, invocation, approval, or resolution capabilities. Other POST operations and unknown methods receive the deliberately invalid capability `unclassified:deny`, which the workspace authorizer rejects.

The route-dispatch guard prevents a completely unknown URL from inheriting a generic method capability, but it is not an explicit route-policy registry. A newly registered route with a full router match can still reach a generic method fallback unless its path/method is covered by a special case or rejected by the unclassified branch. Before adding an API route, review its required capability and add positive and negative authorization tests. Unknown or unclassified operations must remain denied. Until all resource stores enforce workspace and personal-private author scope, non-owner principals remain denied access to `/v1/*` regardless of membership role.

## Invariants
Private by default; no self-escalation; external side effects authorised and audited; secrets excluded from prompts/logs by default; federation opt-in and revocable; security failure stops the affected operation.

## Release gates
The owner identity and session implementation is single-user local functionality, not a complete identity platform. Password recovery, MFA, session inspection/revocation UI, multi-user isolation, general API rate limits, origin policy, TLS/edge configuration, and comprehensive secret-scanning controls remain incomplete. Dependency vulnerability auditing is part of the configured CI workflow. Independent security review is not required or planned as a release gate. The API must remain loopback-only, and protected routes must remain authenticated by default. Do not expose it to a LAN or public internet.

Before broad public deployment: complete the configured automated RC validation, export/deletion verification, incident response planning, privacy/legal decisions and a public residual-risk register. Manual operator acceptance, including a clean-machine restore walkthrough, is deferred by owner and is not a current development gate. Workspace deletion is not a claim of cryptographic erasure; retained safety backups and external copies require separate retention and disposal controls.

## Document ingestion risks

The ingestion API accepts bounded UTF-8 `.txt`, `.md`, and `.markdown` content plus authenticated PDF and DOCX uploads. Binary sources are capped at 10 MiB; PDFs are limited to 100 pages and 1,000,000 extracted characters; DOCX ZIP packages are preflighted for entry count, per-entry and total expanded size, compression ratio, unsafe paths, encrypted entries, embedded objects, macros, external relationships, and altChunk content. Original binary bytes, SHA-256, parser identity/version, PDF page count, and structured source locators are retained in the local workspace and portable exports. Markdown remains inert text and must not be rendered as trusted HTML. Binary parsing runs in a separate Linux bubblewrap worker. The worker receives a read-only source file and read-only runtime/application mounts, uses private network/PID namespaces, hides host home/runtime directories, drops capabilities, and applies OS CPU, address-space, output-file, and descriptor limits; the parent enforces a wall-clock timeout and validates the complete response before persistence. If bubblewrap or the required namespaces are unavailable, binary parsing returns HTTP 503 and does not fall back to in-process execution. This is process isolation, not a complete container/VM boundary or protection against kernel vulnerabilities. Keep the service loopback-only and do not expose binary ingestion to untrusted remote users. See [issue #34](https://github.com/JoTalbot/humanity-os/issues/34). Opt-in OCR uses PDFium and Tesseract with English/Ukrainian trained data, capped page rendering and page-level provenance. OCR is not enabled by default. Images as standalone uploads, archives as user-facing formats, macros, HTML rendering, and remote URL fetching are not supported.

## OCR-specific ingestion risks

Scanned-PDF OCR is opt-in per upload and runs only inside the existing Linux bubblewrap worker. The worker has no network namespace connectivity, no capabilities, a 768 MiB address-space cap, 12 CPU-second limit, 15-second parent timeout, and bounded response size. PDF page count remains capped at 100; OCR is capped at 10 low-text pages, 8 megapixels per rendered page, and four seconds per Tesseract invocation, and 4 MiB of TSV output per page. Page dimensions are checked before rendering and actual bitmap dimensions are checked afterward. The OCR response is validated by the parent for parser identity, page locator, renderer, engine, language set, confidence range and source hash before persistence. Original PDF bytes are retained unchanged. OCR confidence is a heuristic and must not be represented as calibrated probability or factual verification. Tesseract/PDFium remain native parsing attack surfaces; keep the API loopback-only and do not treat process isolation as a VM boundary.

## Explicit memory risks

The memory API separates pending proposals from approved memory. Only a distinct authenticated owner approval endpoint creates durable memory; model generation and document retrieval do not call that endpoint. Proposal approval, rejection, archive and restore events are append-only. Portable exports include pending proposals and approved memory content, so exports and backups remain sensitive. This milestone does not provide multi-user approval, cryptographic signatures, per-item deletion, or independent security certification.

## Retrieved-content and prompt-injection risks

The `/v1/answers/context` endpoint returns source excerpts as untrusted data with document/chunk identifiers, hashes and offsets. A source may contain adversarial instructions or misleading content. A future model caller must preserve a strict separation between trusted system policy and retrieved excerpts, must not treat excerpts as instructions, and must not grant them tool permissions. The context endpoint itself does not call a model or execute source content. Its manifest SHA-256 detects accidental modification but is not a signature or authenticity proof.

Citation validation checks that cited source excerpts match the current local manifest and chunk records. It does not establish truth, source reliability, independence or logical entailment. A valid provenance result must never be presented as proof that an answer is factually correct. The validator does not persist answer text.


## Constrained agent runtime

Agent tools are statically allowlisted and one tool is invoked per explicit authenticated request. Tool inputs and outputs are bounded; run history stores digests and metadata rather than raw content. Memory proposals remain pending until a separate owner approval request. Each run is owned by a process-specific worker ID and a bounded UTC lease; configured lease durations reject non-finite, non-positive and boolean values. Conditional lease renewal, expiry recovery and terminal transitions are serialized with SQLite write transactions; stale workers cannot finish a recovered run. Same-host multi-process coordination is supported only when workers share one local SQLite database on a filesystem with reliable locking. Multi-host, network-filesystem and mixed-version rolling-upgrade deployments are unsupported. Leases use the shared host's UTC wall clock without skew compensation, so clock steps can cause early expiry or delayed recovery. This is not an OS sandbox. No shell, arbitrary code, filesystem write, network fetch, credential access, or provider activation tool is exposed.


## Explicit API route capability registry

Authenticated /v1/* requests require a full Starlette path-and-method match and an exact entry in `API_ROUTE_CAPABILITIES`, keyed by the registered route template and HTTP method. The registry assigns each supported operation its capability, including create, read, update, delete, workspace export, memory approval, conflict resolution, claim assessment, evidence review, and agent invocation. There is no generic method fallback. An unregistered URL is rejected as an unknown API route; a registered route/method pair missing from the policy registry is rejected with the unknown-capability denial before its handler runs.

The registry coverage test asserts that every currently registered /v1 route method has exactly one policy entry. A separate regression test registers a new GET endpoint at runtime and verifies that it is denied until an explicit policy entry is added. The existing unknown URL method matrix also covers GET, PUT, PATCH, DELETE, OPTIONS, and TRACE. Any new API route or method must update the registry and add positive and negative authorization coverage. Non-owner /v1/* denial remains mandatory until storage author/workspace isolation is complete.
