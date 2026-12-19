# Local development

Requires Python 3.11+.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
humanity-os
```

The API binds to `127.0.0.1:8765`; interactive OpenAPI docs are at `http://127.0.0.1:8765/docs`. The default SQLite database is `~/.humanity-os/knowledge.sqlite3`; override it with `HUMANITY_OS_DB`.

## Owner identity and sessions

Configure the local owner password from the machine running the service:

```bash
humanity-os --set-owner-password
```

The password is entered interactively (not as a command-line argument), must contain at least 12 characters, and is stored as an Argon2id password hash. Changing it revokes every active session. There is one local owner identity in this prototype, not a multi-user account system.

Log in with `POST /auth/login` and JSON body `{"password":"..."}`. On success, the server sets an opaque, random, HttpOnly, SameSite=Strict session cookie and returns a CSRF token. Keep the CSRF token in client memory and send it as `X-CSRF-Token` on state-changing requests made with the cookie. The cookie is valid for 12 hours; logout at `POST /auth/logout` revokes the server-side session. Session tokens are stored only as SHA-256 digests. Password changes revoke all sessions.

The cookie is marked Secure when the request uses HTTPS. The ASGI application itself rejects every non-loopback peer, including requests to `/health`; the CLI also refuses non-loopback bind addresses. This second check is intentional: starting the exported ASGI app directly with Uvicorn must not bypass the network boundary. Do not place it behind a public reverse proxy or expose it to a LAN. Principal/workspace migrations, memberships, capabilities, authorship metadata, and workspace-scoped store paths now exist, but additional human account access is still disabled by a fail-closed non-owner `/v1/*` gate. Password recovery, account recovery, multi-factor authentication, session management UI, and general API rate limiting remain unimplemented. Protect the host account and encrypted backups. A shared bearer token remains available as an optional compatibility mechanism; prefer owner sessions for interactive clients.

## Bearer-token compatibility

Generate a cryptographically random 256-bit token with `humanity-os --generate-api-token`, then set `HUMANITY_OS_API_TOKEN` in the server environment. If configured, protected API routes accept that bearer token for legacy single-owner compatibility. It does not identify a human principal or resolve a workspace, so it is not a multi-user authorization credential and must not be used to bypass workspace membership checks. Before collaborative accounts are enabled, replace this compatibility path with an explicitly scoped service identity or disable it. Never commit or log the token.

## API

- `POST /auth/login`: create an owner session.
- `POST /auth/logout`: revoke the current session (requires CSRF header).
- `GET /health`: health status.
- `POST /v1/knowledge`: create a private-by-default knowledge record.
- `GET /v1/knowledge?q=...`: search record content; supports pagination.
- `GET /v1/knowledge/{id}`: read one record.
- `PUT /v1/knowledge/{id}`: update a record.
- `DELETE /v1/knowledge/{id}`: delete a record.
- `GET /v1/knowledge/export`: export knowledge records only (legacy, incomplete interchange format).
- `GET /v1/workspace/export`: authenticated, versioned workspace export with provenance, revisions, decisions, claim graph, assessments, reasoning history and security audit metadata.

Authentication is fail-closed by default: if neither an owner password nor a bearer token is configured, every protected route returns `401`; `/health` remains available to loopback clients. Configure the owner password locally with the CLI before using the API. Once an owner password is set, protected routes require a valid owner session or configured bearer token. Cookie-authenticated state-changing requests require a valid CSRF token. The `allow_unauthenticated_local=True` app-factory option exists only for isolated automated tests and must never be enabled in a deployed service.

## Isolated PDF/DOCX parsing

Binary document parsing requires Linux and bubblewrap. On Debian/Ubuntu install it with:

```bash
sudo apt-get update
sudo apt-get install -y bubblewrap tesseract-ocr tesseract-ocr-ukr fonts-dejavu-core
```

The worker fails closed if bubblewrap or the required namespaces are unavailable. Explicit OCR (`?ocr=true`) additionally requires Tesseract with English and Ukrainian language data at `/usr/share/tesseract-ocr/5/tessdata`; PDFium and Pillow are installed by the `documents` and `dev` extras. It runs with a private network/PID namespace, read-only runtime/application filesystem, hidden host home directories, no capabilities, and OS CPU/address-space/file/descriptor/process limits. The parent enforces a 15-second timeout and validates the bounded worker response before opening the SQLite transaction. On unsupported platforms, text/Markdown ingestion remains available but PDF/DOCX ingestion returns HTTP 503. Do not replace this behavior with an in-process fallback.

## SQLite backup

Create and verify a consistent snapshot:

```bash
humanity-os --backup-to "$HOME/humanity-backups/knowledge-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
humanity-os --verify-backup "$HOME/humanity-backups/knowledge-YYYYMMDDTHHMMSSZ.sqlite3"
```

Backup creation refuses to overwrite an existing file, creates it with owner-only permissions where supported, and checks SQLite integrity. Verification checks SQLite integrity and validates every stored knowledge record. Backups contain personal data; store them on encrypted storage.

Stop the server before restore:

```bash
humanity-os --restore-from "$HOME/humanity-backups/known-good.sqlite3" \
  --safety-backup "$HOME/humanity-backups/pre-restore-$(date -u +%Y%m%dT%H%M%SZ).sqlite3" \
  --confirm-restore
```

Restore validates a regular-file source, rejects safety-backup paths that alias the active database or any SQLite sidecar, creates a non-overwriting safety snapshot, stages and verifies the replacement, checkpoints the active database, removes stale WAL/SHM/rollback-journal sidecars, then atomically replaces the database. Backup destinations are also rejected if they alias the active database or one of its sidecars. These are local CLI operations, not network endpoints.

## Security and dependency maintenance

The full CI workflow runs Ruff, pytest, and the third-party dependency audit (`python scripts/audit_dependencies.py`). The audit checks every installed third-party distribution and excludes only the local `humanity-os` package because it is not published to PyPI; it does not ignore vulnerable dependencies. Dependabot checks Python dependencies and GitHub Actions weekly. These project-owned checks are the planned security validation for this prototype. Independent security review, external audit, and penetration testing are not required or planned as release gates.

## Security boundary

This is a local, single-owner-enabled prototype, not a hosted multi-user service. Workspace membership, capability, authorship, and scoped-query foundations are present, but non-owner data access remains deliberately disabled until the collaborative workflow is validated. Password recovery, MFA, session UI, remote deployment hardening, and general API rate limiting are not implemented. Independent security review, external audit, and penetration testing are not release gates; project-owned CI, regression tests, dependency auditing, and operational checks remain required. Both the CLI and ASGI middleware enforce loopback-only access. Direct ASGI/Uvicorn startup does not bypass the restriction. Do not expose it through a reverse proxy or to a LAN. Export and backup files contain personal data.

## Local checks

```bash
pytest
ruff check .
pip-audit
```

## Portable workspace export and deletion

The full export endpoint is `GET /v1/workspace/export`. It is protected by the normal owner-session or bearer-token boundary and returns format `humanity-os-workspace`, schema version `1.5.0`, a UTC export timestamp and a SHA-256 digest over the canonical document before the integrity block is added. The export includes domain tables and security audit metadata. It intentionally excludes owner password hashes, active session/CSRF token hashes, login-throttling buckets, environment bearer tokens, SQLite internals and derived indexes. Do not treat the legacy knowledge-only export as a complete workspace export.

Create a portable export from the machine running the service:

```bash
humanity-os --export-workspace "$HOME/humanity-backups/workspace-$(date -u +%Y%m%dT%H%M%SZ).json"
```

The command refuses to overwrite an existing path and creates the file with owner-only permissions where supported. The digest detects accidental changes; it is not a digital signature and does not prove who created the export.

Import a portable export into the local workspace (stop the service first):

```bash
humanity-os --import-workspace-from "$HOME/humanity-backups/workspace-YYYYMMDDTHHMMSSZ.json" \
  --safety-backup "$HOME/humanity-backups/pre-import-$(date -u +%Y%m%dT%H%M%SZ).sqlite3" \
  --confirm-restore
```

Import validates the format, schema version, canonical SHA-256 digest, row shapes, domain payloads and foreign-key integrity in a staging database. It creates and verifies a non-overwriting safety backup before atomically replacing the active database. Password hashes, owner identity, sessions, CSRF state and login throttling are not portable and are not imported; configure a new owner password after import. The security audit event history is included. A successful import does not delete the source export or any other copies.

Full workspace deletion is an offline, destructive CLI operation. Stop the HUMANITY OS service first, then run:

```bash
humanity-os --delete-workspace \
  --safety-backup "$HOME/humanity-backups/pre-delete-$(date -u +%Y%m%dT%H%M%SZ).sqlite3" \
  --confirm-delete
```

The command creates and verifies a separate non-overwriting SQLite safety backup before deleting the active database and its `-wal`, `-shm`, and rollback-journal (`-journal`) sidecars. It refuses symlinked database paths. There is no HTTP deletion endpoint. The retained safety backup is a deliberate recovery copy, so deletion is not complete erasure while that backup exists. Other copies, filesystem snapshots, host-level backups, exports and storage-provider retention are outside this command's control and must be managed separately. Store backups encrypted, restrict access, and follow [the data retention policy](DATA_RETENTION.md). The command cannot guarantee cryptographic erasure from SSDs, snapshots or external backup systems.

## Development-time validation cadence

Full CI is intentionally not run after every feature-branch push. The complete workflow runs on pushes to `main` or on an explicit manual dispatch. During feature work, prefer a focused test selection only when a feature batch is complete or a critical invariant changes. Documentation-only changes do not require pytest.

The full workflow still includes Ruff, pytest, the third-party dependency audit, wheel/sdist packaging checks and a clean-virtual-environment application smoke test. Run it at substantial integration milestones and against the exact HUMANITY ONE 0.1 RC candidate. See [DEVELOPMENT_CADENCE.md](DEVELOPMENT_CADENCE.md) for the policy and test-selection matrix.


## Password-encrypted SQLite backups

Create an encrypted backup (the command asks for a passphrase twice and verifies the resulting archive):

```bash
humanity-os --encrypted-backup-to "$HOME/.humanity-os/backups/workspace.hosb"
```

Verify the encrypted archive without retaining a plaintext copy:

```bash
humanity-os --verify-encrypted-backup "$HOME/.humanity-os/backups/workspace.hosb"
```

Restore an encrypted archive while the application is stopped:

```bash
humanity-os --restore-encrypted-backup "$HOME/.humanity-os/backups/workspace.hosb" \
  --safety-backup "$HOME/.humanity-os/backups/pre-restore.hosb" \
  --confirm-restore
```

The restore command asks for the passphrase and authenticates the archive before changing the active database. It creates an authenticated encrypted pre-restore safety backup at the supplied path before replacing the active database. The backup passphrase is never stored by HUMANITY OS. Losing it makes the archive unrecoverable. Store it separately in a trusted password manager, and test recovery using disposable data before relying on the archive.
