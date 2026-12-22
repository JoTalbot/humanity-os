# HUMANITY OS

**Open, human-centred intelligence infrastructure for the long-term benefit of humanity.**

## Mission

Expand humanity's ability to understand, learn, create, preserve knowledge, and solve shared problems while protecting human agency.

## Strategic charter

- Mission: human development, civilization development, and scientific progress.
- Stewardship: humanity as the intended beneficiary; no single company, model, or person should control the system.
- Intelligence: hybrid personal + collective.
- Access: open and free core.
- Horizon: continuous evolution without a planned end date.

## Product sequence

1. **HUMANITY ONE** — personal knowledge and intelligence workspace.
2. **HUMANITY NETWORK** — interoperable agents and federated knowledge exchange.
3. **HUMANITY CIVILIZATION** — open infrastructure for education, research, and shared problem-solving.

## First milestone

Build a useful, independently deployable personal product first. The initial release focuses on private knowledge, source-aware assistance, explicit personal memory, portability, and model-provider replaceability.

## Principles

Human agency; personal data sovereignty; open protocols; verifiable knowledge provenance; least privilege; accountable automation; independent implementations; backward-compatible evolution.

## Current implementation

The HUMANITY ONE local prototype provides private-by-default SQLite knowledge records, CRUD operations, search, cursor pagination, and versioned JSON export. It supports a single local owner identity with Argon2id password hashing, opaque 12-hour server-side sessions, logout and password-rotation revocation, CSRF checks for cookie-authenticated mutations, and persistent login throttling (five failed attempts per owner/source-IP bucket in 15 minutes trigger a 15-minute lockout). Authentication security events are recorded in a local append-only SQLite audit table without storing credentials or raw IP addresses. Configure or rotate the owner password interactively with `humanity-os --set-owner-password` or through the authenticated browser Security tab; browser rotation verifies the current password and revokes all sessions. The Security tab also lists active browser sessions and can revoke all sessions except the current one. Optional shared bearer-token authentication remains available through `HUMANITY_OS_API_TOKEN`; generate a token with `humanity-os --generate-api-token`.

It supports consistent SQLite snapshots through `humanity-os --backup-to PATH`, and password-encrypted AES-256-GCM backups through `humanity-os --encrypted-backup-to PATH`. Encrypted backup verification is available with `--verify-encrypted-backup PATH`; guarded restore is available with `--restore-encrypted-backup PATH --safety-backup PATH --confirm-restore`. The encrypted envelope uses scrypt key derivation and authenticated encryption; the passphrase is never stored. Losing it makes that backup unrecoverable. The restore operation creates an encrypted pre-restore safety backup at the explicitly supplied path. Plain backup verification remains available through `--verify-backup PATH`.

The API includes source/evidence provenance and an explicit human-reviewed conflict queue; conflicts are never auto-resolved. Portable workspace transfer is available through `humanity-os --export-workspace PATH` and the guarded `--import-workspace-from PATH --safety-backup PATH --confirm-restore` workflow. Offline full-workspace deletion requires `--delete-workspace --safety-backup PATH --confirm-delete`; stop the service first. Local Document Intelligence accepts bounded UTF-8 `.txt` and Markdown content plus authenticated PDF/DOCX uploads capped at 10 MiB. It preserves original binary bytes, SHA-256, parser metadata, PDF page counts, and PDF/DOCX structural source locators; extracted text is chunked with exact offsets and exposed through source-aware lexical search and bounded local context packets. The local UI links document entries, search results, prepared-context citations, and answer citations to the exact indexed source chunk, showing character offsets and overlapping PDF/DOCX parser locators. PDF/DOCX parsing runs in a separate Linux bubblewrap worker with a private network/PID namespace, read-only runtime/application mounts, no capabilities, OS CPU/memory/file limits, bounded output, and a parent-enforced timeout. Binary ingestion fails closed with HTTP 503 when bubblewrap or required namespaces are unavailable; it never falls back to in-process parsing. This is process isolation, not a complete container/VM security boundary; keep the service loopback-only. Scanned-PDF OCR is available only when explicitly requested with `ocr=true`; it uses PDFium and Tesseract inside the same isolated worker and is bounded to 10 low-text pages, 8 megapixels per page, 4 seconds per page, and 4 MiB of TSV output. Original PDF bytes and SHA-256 remain unchanged; page-level provenance records the PDFium renderer, Tesseract engine, language set, and mean word confidence. English and Ukrainian Tesseract data are required. OCR confidence is heuristic, not proof of correctness. The offline `humanity-os-ocr-eval` utility measures CER/WER against human-transcribed page text; see `docs/OCR_EVALUATION.md`. The tagged release workflow validates the license, main ancestry, complete test suite, dependency audit, and built distributions before publishing; see `docs/RELEASE_PROCESS.md`. The `/v1/answers` flow requires strict per-request provider-processing consent, invokes only an explicitly injected provider, validates generated `[S#]` labels against retrieved passages, and rechecks exact source chunks after generation; no provider is configured by default. A responsive local browser workspace is served at `/` and covers notes, documents, memory review and one-tool local agent runs; see `docs/WORKSPACE_UI.md` and `docs/AGENT_RUNTIME.md`. Explicit memory proposals remain pending until a separate owner approval request promotes them to durable memory; proposal, approval, rejection, archive and restore events are auditable. Workspace export schema 1.5.0 includes document content, chunks, original PDF/DOCX bytes, parser provenance, structured source locators, and explicit memory lifecycle records. The provider-neutral model gateway contract is documented in `docs/MODEL_GATEWAY.md`; no provider or outbound model traffic is enabled by default. See `docs/LOCAL_DEVELOPMENT.md`, `docs/PRIVACY_MODEL.md` and `docs/DATA_RETENTION.md` for exact export scope, secret exclusions, backup policy and deletion limits. For a clean-machine validation procedure and evidence template, see [the Operator Acceptance Runbook](docs/OPERATOR_ACCEPTANCE.md); current release blockers are tracked in [Release Readiness](docs/RELEASE_READINESS.md). The API remains loopback-only. This remains a single-owner-enabled local prototype, not an enabled multi-user identity platform. Principal/workspace migrations, memberships, capabilities, authorship, scoped domain stores, and portable workspace isolation foundations are present, but non-owner `/v1/*` access, invitations, and collaborative account workflows remain fail-closed/disabled. Password recovery, MFA, general API rate limiting, safe remote deployment, internal security hardening validation, legal review, and ratified public governance are not complete. No production readiness is claimed.

See [the fail-closed HTTP/workspace policy](docs/FAIL_CLOSED_POLICY.md), `constitution/`, `architecture/`, `specifications/` (including the knowledge provenance contract), `security/`, `federation/`, `governance/`, `product/`, `roadmap/`, and `docs/`. Run locally with `python -m pip install -e '.[dev]'` then `humanity-os`.

Citation validation is exposed through `/v1/answers/validate`. It verifies citation provenance against the supplied manifest and current local source records; it does not verify semantic support, truth, or entailment. The generated answer flow likewise reports provenance-resolved citations, not semantic proof that a cited passage supports each claim.

## Development status

See [the current repository status and next engineering priorities](docs/REPOSITORY_STATUS.md).

## Open license and stewardship

HUMANITY OS is licensed under the GNU Affero General Public License v3.0 or later (AGPL-3.0-or-later). Copyright remains with each respective author; contributors do not assign their copyright to the repository owner. Covered modified versions must preserve notices and meet the source-sharing requirements of the license, including for network use. See [LICENSE](LICENSE), [license and stewardship policy](LICENSE-DECISION.md), and [contribution rules](CONTRIBUTING.md). The license permits forks and commercial use; it does not grant project trademarks or transfer authorship.

## Accessibility

The approved accessibility target is WCAG 2.2 AA. See [the accessibility implementation and verification plan](docs/ACCESSIBILITY.md). Adoption of the target is not a claim of certified conformance.
