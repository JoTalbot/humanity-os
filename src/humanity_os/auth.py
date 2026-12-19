"""Single-owner password and opaque-session storage for the local prototype."""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from humanity_os.schema import (
    OWNER_PRINCIPAL_ID,
    OWNER_WORKSPACE_ID,
    record_resource_authorship,
    run_schema_migrations,
)

SESSION_TTL = timedelta(hours=12)
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_BLOCK = timedelta(minutes=15)
LOGIN_MAX_ATTEMPTS = 5
_password_hasher = PasswordHasher(type=Type.ID)


class AuthStore:
    def __init__(self, database_path: str | Path) -> None:
        raw = str(database_path)
        self.database_path = str(Path(raw).expanduser()) if raw != ":memory:" else raw
        self._initialise()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialise(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS owner_identity (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    password_hash TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS auth_sessions (
                    token_hash TEXT PRIMARY KEY,
                    csrf_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_auth_sessions_expiry ON auth_sessions(expires_at)"
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS auth_login_limits (
                    bucket_key TEXT PRIMARY KEY,
                    window_started_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL,
                    blocked_until TEXT
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS auth_audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    occurred_at TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    subject TEXT,
                    workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
                )"""
            )
            audit_columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(auth_audit_events)"
                )
            }
            if "workspace_id" not in audit_columns:
                connection.execute(
                    "ALTER TABLE auth_audit_events ADD COLUMN workspace_id TEXT "
                    "NOT NULL DEFAULT 'workspace:local-owner'"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_auth_audit_events_workspace_time "
                "ON auth_audit_events(workspace_id, occurred_at DESC, id DESC)"
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS auth_audit_events_no_update
                   BEFORE UPDATE ON auth_audit_events
                   BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END"""
            )
            connection.execute(
                """CREATE TRIGGER IF NOT EXISTS auth_audit_events_no_delete
                   BEFORE DELETE ON auth_audit_events
                   BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END"""
            )
            run_schema_migrations(connection)

    @staticmethod
    def _digest(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def record_audit_event(
        self,
        event_type: str,
        subject: str | None = None,
        *,
        workspace_id: str | None,
        actor_id: str | None,
        actor_kind: str,
    ) -> None:
        if workspace_id is None:
            raise ValueError("Audit events require an explicit workspace scope")
        if not event_type or len(event_type) > 64:
            raise ValueError("Audit event type must contain 1 to 64 characters")
        if subject is not None and len(subject) > 128:
            raise ValueError("Audit subject must not exceed 128 characters")
        if actor_kind not in {"human", "service", "system"}:
            raise ValueError("Unsupported audit event actor kind")
        if actor_kind == "system" and actor_id is not None:
            raise ValueError("System audit events cannot carry an actor ID")
        if actor_kind != "system" and not actor_id:
            raise ValueError("Human and service audit events require an actor ID")
        with self._connect() as connection:
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            occurred_at = datetime.now(UTC).isoformat()
            cursor = connection.execute(
                "INSERT INTO auth_audit_events("
                "occurred_at, event_type, subject, workspace_id"
                ") VALUES (?, ?, ?, ?)",
                (occurred_at, event_type, subject, workspace_id),
            )
            # AuthStore can bootstrap an installation before all domain tables
            # exist and migration 5 can create the shared authorship registry.
            # Leave these legacy rows for the migration backfill; once the
            # registry exists, every new event must be attributed atomically.
            if registry is not None and not record_resource_authorship(
                connection,
                resource_type="auth_audit_events",
                resource_id=str(cursor.lastrowid),
                workspace_id=workspace_id,
                actor_kind=actor_kind,
                actor_id=actor_id,
                visibility="personal_private",
                created_at=occurred_at,
            ):
                raise RuntimeError(
                    "Audit event authorship registry is required for writes"
                )


    def list_workspace_principals(self, workspace_id: str) -> list[dict]:
        """List principals with an active membership in one explicit workspace."""
        if not workspace_id:
            raise ValueError("Principal listing requires an explicit workspace")
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT p.id, p.kind, p.display_name, m.role, m.status AS membership_status,
                          lifecycle.status AS lifecycle_status, lifecycle.updated_at
                   FROM workspace_memberships AS m
                   JOIN principals AS p ON p.id = m.principal_id
                   JOIN principal_lifecycle AS lifecycle ON lifecycle.principal_id = p.id
                   WHERE m.workspace_id = ? AND m.status = 'active'
                   ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END,
                            p.display_name COLLATE NOCASE, p.id""",
                (workspace_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def set_principal_lifecycle(
        self, principal_id: str, status: str, *, workspace_id: str, actor_id: str
    ) -> dict:
        """Change a member's global lifecycle only when the identity is workspace-local."""
        if status not in {"active", "suspended", "inactive"}:
            raise ValueError("Lifecycle status must be active, suspended, or inactive")
        if not principal_id or not workspace_id or not actor_id:
            raise ValueError("Principal, workspace, and actor are required")
        if principal_id == OWNER_PRINCIPAL_ID or principal_id == actor_id:
            raise PermissionError("The workspace owner and the acting principal cannot be changed here")
        now = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            member = connection.execute(
                """SELECT p.id, p.status AS legacy_status, lifecycle.status,
                          m.role, m.status AS membership_status
                   FROM principals AS p
                   JOIN principal_lifecycle AS lifecycle ON lifecycle.principal_id = p.id
                   JOIN workspace_memberships AS m ON m.principal_id = p.id
                   WHERE p.id = ? AND m.workspace_id = ? AND m.status = 'active'""",
                (principal_id, workspace_id),
            ).fetchone()
            if member is None:
                raise LookupError("Active workspace member not found")
            if member["role"] == "owner":
                raise PermissionError("A workspace owner cannot be deactivated")
            other_memberships = connection.execute(
                """SELECT COUNT(*) AS count FROM workspace_memberships
                   WHERE principal_id = ? AND status = 'active' AND workspace_id != ?""",
                (principal_id, workspace_id),
            ).fetchone()["count"]
            if other_memberships:
                raise PermissionError(
                    "This principal belongs to another active workspace; global lifecycle changes are blocked"
                )
            previous = member["status"]
            if previous == status:
                return {"principal_id": principal_id, "status": status, "changed": False}
            # Keep the legacy constrained status in sync. For inactive, the legacy
            # schema only supports active/suspended, so lifecycle remains authoritative.
            connection.execute(
                "UPDATE principals SET status = ? WHERE id = ?",
                ("active" if status == "active" else "suspended", principal_id),
            )
            connection.execute(
                """UPDATE principal_lifecycle SET status = ?, updated_at = ?
                   WHERE principal_id = ?""",
                (status, now, principal_id),
            )
            # Lifecycle state and its actor-attributed audit record commit together.
            cursor = connection.execute(
                """INSERT INTO auth_audit_events(
                       occurred_at, event_type, subject, workspace_id
                   ) VALUES (?, ?, ?, ?)""",
                (now, "principal_lifecycle_" + status, principal_id, workspace_id),
            )
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                "AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None or not record_resource_authorship(
                connection,
                resource_type="auth_audit_events",
                resource_id=str(cursor.lastrowid),
                workspace_id=workspace_id,
                actor_kind="human",
                actor_id=actor_id,
                visibility="personal_private",
                created_at=now,
            ):
                raise RuntimeError("Lifecycle audit authorship registry is required")
        return {"principal_id": principal_id, "status": status, "previous_status": previous, "changed": True}

    def list_audit_events(
        self, limit: int = 50, before_id: int | None = None,
        *, workspace_id: str | None, principal_id: str | None,
    ) -> list[dict]:
        if workspace_id is None:
            raise ValueError("Audit event reads require an explicit workspace scope")
        if not principal_id:
            raise ValueError("Audit event reads require an explicit principal identity")
        if not 1 <= limit <= 100:
            raise ValueError("Audit event limit must be between 1 and 100")
        with self._connect() as connection:
            columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(auth_audit_events)"
                )
            }
            if "workspace_id" not in columns:
                raise RuntimeError("Audit event workspace schema is unavailable")
            registry = connection.execute(
                "SELECT 1 FROM sqlite_master "
                "WHERE type = 'table' AND name = 'resource_authorship'"
            ).fetchone()
            if registry is None:
                return []

            clauses = ["auth_audit_events.workspace_id = ?"]
            params: list[object] = [workspace_id]
            if before_id is not None:
                clauses.append("auth_audit_events.id < ?")
                params.append(before_id)
            clauses.append(
                """
                EXISTS (
                    SELECT 1 FROM resource_authorship AS authorship
                    WHERE authorship.resource_type = 'auth_audit_events'
                      AND authorship.resource_id = CAST(auth_audit_events.id AS TEXT)
                      AND authorship.workspace_id = auth_audit_events.workspace_id
                      AND (
                          authorship.visibility = 'workspace'
                          OR authorship.actor_kind = 'system'
                          OR (
                              authorship.actor_kind = 'human'
                              AND authorship.actor_id = ?
                          )
                      )
                )
                """
            )
            params.append(principal_id)
            sql = (
                "SELECT auth_audit_events.id, auth_audit_events.occurred_at, "
                "auth_audit_events.event_type, auth_audit_events.subject "
                "FROM auth_audit_events WHERE " + " AND ".join(clauses)
            )
            sql += " ORDER BY auth_audit_events.id DESC LIMIT ?"
            params.append(limit)
            rows = connection.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def has_owner(self) -> bool:
        with self._connect() as connection:
            row = connection.execute("SELECT 1 FROM owner_identity WHERE id = 1").fetchone()
        return row is not None

    def set_owner_password(self, password: str) -> None:
        if len(password) < 12:
            raise ValueError("Owner password must contain at least 12 characters")
        password_hash = _password_hasher.hash(password)
        with self._connect() as connection:
            now = datetime.now(UTC).isoformat()
            connection.execute(
                """INSERT INTO owner_identity(id, password_hash, updated_at)
                   VALUES (1, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     password_hash = excluded.password_hash,
                     updated_at = excluded.updated_at""",
                (password_hash, now),
            )
            connection.execute(
                """INSERT INTO principal_credentials(
                       id, principal_id, credential_type, credential_hash,
                       created_at, updated_at, revoked_at
                   ) VALUES (
                       'credential:local-owner:password', ?, 'password', ?, ?, ?, NULL
                   )
                   ON CONFLICT(principal_id, credential_type) DO UPDATE SET
                       credential_hash = excluded.credential_hash,
                       updated_at = excluded.updated_at,
                       revoked_at = NULL""",
                (OWNER_PRINCIPAL_ID, password_hash, now, now),
            )
            connection.execute("DELETE FROM auth_sessions")
        self.record_audit_event(
            "owner_password_changed",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
            actor_kind="human",
        )

    def verify_owner_password(self, password: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT credential_hash AS password_hash, revoked_at
                   FROM principal_credentials
                   WHERE principal_id = ? AND credential_type = 'password'""",
                (OWNER_PRINCIPAL_ID,),
            ).fetchone()
            if row is None:
                # Retain compatibility with a database that has not completed
                # the principal-credential migration.
                row = connection.execute(
                    "SELECT password_hash FROM owner_identity WHERE id = 1"
                ).fetchone()
            elif row["revoked_at"] is not None:
                return False
        if row is None:
            return False
        try:
            return _password_hasher.verify(row["password_hash"], password)
        except (VerifyMismatchError, InvalidHashError):
            return False

    def consume_login_attempts(self, bucket_keys: tuple[str, ...]) -> int:
        """Atomically reserve an attempt across all login buckets.

        The transaction prevents concurrent requests from racing past the threshold.
        """
        now = datetime.now(UTC)
        now_text = now.isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = {
                key: connection.execute(
                    """SELECT window_started_at, attempts, blocked_until
                       FROM auth_login_limits WHERE bucket_key = ?""",
                    (key,),
                ).fetchone()
                for key in bucket_keys
            }
            retry_after = 0
            for row in rows.values():
                if row is not None and row["blocked_until"] is not None:
                    blocked_until = datetime.fromisoformat(row["blocked_until"])
                    retry_after = max(
                        retry_after,
                        int((blocked_until - now).total_seconds() + 0.999),
                    )
            if retry_after > 0:
                connection.rollback()
                return retry_after

            for key, row in rows.items():
                if row is None or now - datetime.fromisoformat(row["window_started_at"]) >= LOGIN_WINDOW:
                    window_started = now_text
                    attempts = 1
                else:
                    window_started = row["window_started_at"]
                    attempts = row["attempts"] + 1
                blocked_until = (now + LOGIN_BLOCK).isoformat() if attempts > LOGIN_MAX_ATTEMPTS else None
                if blocked_until is not None:
                    retry_after = max(retry_after, int(LOGIN_BLOCK.total_seconds()))
                connection.execute(
                    """INSERT INTO auth_login_limits(
                           bucket_key, window_started_at, attempts, blocked_until
                       ) VALUES (?, ?, ?, ?)
                       ON CONFLICT(bucket_key) DO UPDATE SET
                           window_started_at = excluded.window_started_at,
                           attempts = excluded.attempts,
                           blocked_until = excluded.blocked_until""",
                    (key, window_started, attempts, blocked_until),
                )
            return retry_after

    def clear_login_failures(self, bucket_key: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM auth_login_limits WHERE bucket_key = ?", (bucket_key,)
            )

    def create_session(self, principal_id: str) -> tuple[str, str]:
        """Create a session for an explicitly named active principal."""
        if not principal_id:
            raise ValueError("Session creation requires an explicit principal identity")
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        with self._connect() as connection:
            principal = connection.execute(
                """SELECT 1 FROM principals AS p
                   JOIN principal_lifecycle AS lifecycle ON lifecycle.principal_id = p.id
                   WHERE p.id = ? AND lifecycle.status = 'active'""",
                (principal_id,),
            ).fetchone()
            if principal is None:
                raise PermissionError("An active principal is required to create a session")
            connection.execute(
                """INSERT INTO auth_sessions(
                       token_hash, csrf_hash, created_at, expires_at, principal_id
                   ) VALUES (?, ?, ?, ?, ?)""",
                (
                    self._digest(token),
                    self._digest(csrf),
                    now.isoformat(),
                    (now + SESSION_TTL).isoformat(),
                    principal_id,
                ),
            )
            connection.execute(
                "DELETE FROM auth_sessions WHERE expires_at <= ?", (now.isoformat(),)
            )
        self.record_audit_event(
            "session_created",
            principal_id,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=principal_id,
            actor_kind="human",
        )
        return token, csrf

    def resolve_session_principal(self, token: str) -> str | None:
        """Return the active principal bound to a valid browser session."""
        now = datetime.now(UTC).isoformat()
        digest = self._digest(token)
        with self._connect() as connection:
            row = connection.execute(
                """SELECT s.expires_at, s.principal_id, lifecycle.status
                   FROM auth_sessions AS s
                   JOIN principal_lifecycle AS lifecycle ON lifecycle.principal_id = s.principal_id
                   WHERE s.token_hash = ?""",
                (digest,),
            ).fetchone()
            if row is None:
                return None
            if row["status"] != "active":
                # Suspension/revocation is a permanent session boundary. Delete
                # every session for this principal so reactivation cannot revive
                # credentials that were issued before the status change.
                connection.execute(
                    "DELETE FROM auth_sessions WHERE principal_id = ?",
                    (row["principal_id"],),
                )
                return None
            if row["expires_at"] <= now:
                connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (digest,))
                return None
        return row["principal_id"]

    def validate_session(self, token: str) -> bool:
        return self.resolve_session_principal(token) is not None

    def validate_csrf(self, token: str, csrf: str) -> bool:
        """Validate CSRF and permanently revoke sessions for inactive principals."""
        now = datetime.now(UTC).isoformat()
        digest = self._digest(token)
        with self._connect() as connection:
            row = connection.execute(
                """SELECT s.csrf_hash, s.principal_id, s.expires_at, lifecycle.status
                   FROM auth_sessions AS s
                   JOIN principal_lifecycle AS lifecycle ON lifecycle.principal_id = s.principal_id
                   WHERE s.token_hash = ?""",
                (digest,),
            ).fetchone()
            if row is None:
                return False
            if row["status"] != "active":
                connection.execute(
                    "DELETE FROM auth_sessions WHERE principal_id = ?",
                    (row["principal_id"],),
                )
                return False
            if row["expires_at"] <= now:
                connection.execute(
                    "DELETE FROM auth_sessions WHERE token_hash = ?", (digest,)
                )
                return False
        return secrets.compare_digest(row["csrf_hash"], self._digest(csrf))

    def list_sessions(
        self, current_token: str, *, workspace_id: str, principal_id: str
    ) -> list[dict]:
        """List sessions for the principal in an explicitly selected workspace."""
        if not workspace_id:
            raise ValueError("Session listing requires an explicit workspace scope")
        if not principal_id:
            raise ValueError("Session listing requires an explicit principal identity")
        now = datetime.now(UTC).isoformat()
        current_digest = self._digest(current_token)
        with self._connect() as connection:
            connection.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now,))
            rows = connection.execute(
                """SELECT token_hash, created_at, expires_at
                   FROM auth_sessions
                   WHERE principal_id = ?
                   ORDER BY created_at DESC""",
                (principal_id,),
            ).fetchall()
        return [
            {
                "created_at": row["created_at"],
                "expires_at": row["expires_at"],
                "is_current": secrets.compare_digest(row["token_hash"], current_digest),
            }
            for row in rows
        ]

    def revoke_other_sessions(
        self, current_token: str, *, workspace_id: str, principal_id: str
    ) -> int:
        """Revoke other sessions for the principal in an explicit workspace context."""
        if not workspace_id:
            raise ValueError("Session revocation requires an explicit workspace scope")
        if not principal_id:
            raise ValueError("Session revocation requires an explicit principal identity")
        current_digest = self._digest(current_token)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            sql = "DELETE FROM auth_sessions WHERE token_hash != ?"
            params: list[object] = [current_digest]
            if principal_id is not None:
                sql += " AND principal_id = ?"
                params.append(principal_id)
            cursor = connection.execute(sql, params)
            revoked = cursor.rowcount
        if revoked:
            self.record_audit_event(
                "other_sessions_revoked",
                f"count:{revoked}",
                workspace_id=workspace_id,
                actor_id=principal_id,
                actor_kind="human",
            )
        return revoked

    def change_owner_password(self, current_password: str, new_password: str) -> None:
        """Atomically verify and rotate the owner credential, revoking all sessions."""
        if len(new_password) < 12:
            raise ValueError("Owner password must contain at least 12 characters")
        new_hash = _password_hasher.hash(new_password)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT credential_hash AS password_hash, revoked_at
                   FROM principal_credentials
                   WHERE principal_id = ? AND credential_type = 'password'""",
                (OWNER_PRINCIPAL_ID,),
            ).fetchone()
            if row is None:
                row = connection.execute(
                    "SELECT password_hash FROM owner_identity WHERE id = 1"
                ).fetchone()
            elif row["revoked_at"] is not None:
                raise PermissionError("Owner password is not configured")
            if row is None:
                raise PermissionError("Owner password is not configured")
            try:
                _password_hasher.verify(row["password_hash"], current_password)
            except (VerifyMismatchError, InvalidHashError) as exc:
                raise PermissionError("Current password is incorrect") from exc
            now = datetime.now(UTC).isoformat()
            connection.execute(
                "UPDATE owner_identity SET password_hash = ?, updated_at = ? WHERE id = 1",
                (new_hash, now),
            )
            connection.execute(
                """INSERT INTO principal_credentials(
                       id, principal_id, credential_type, credential_hash,
                       created_at, updated_at, revoked_at
                   ) VALUES (
                       'credential:local-owner:password', ?, 'password', ?, ?, ?, NULL
                   )
                   ON CONFLICT(principal_id, credential_type) DO UPDATE SET
                       credential_hash = excluded.credential_hash,
                       updated_at = excluded.updated_at,
                       revoked_at = NULL""",
                (OWNER_PRINCIPAL_ID, new_hash, now, now),
            )
            connection.execute("DELETE FROM auth_sessions")
        self.record_audit_event(
            "owner_password_changed",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
            actor_kind="human",
        )

    def revoke_session(
        self, token: str, *, workspace_id: str, principal_id: str
    ) -> None:
        """Revoke a session only when its explicitly named principal owns it."""
        if not workspace_id:
            raise ValueError("Session revocation requires an explicit workspace scope")
        if not principal_id:
            raise ValueError("Session revocation requires an explicit principal identity")
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM auth_sessions WHERE token_hash = ? AND principal_id = ?",
                (self._digest(token), principal_id),
            )
        if cursor.rowcount:
            self.record_audit_event(
                "session_revoked",
                principal_id,
                workspace_id=workspace_id,
                actor_id=principal_id,
                actor_kind="human",
            )
