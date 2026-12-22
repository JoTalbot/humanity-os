"""Single-owner password and opaque-session storage for the local prototype."""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID, run_schema_migrations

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
                    subject TEXT
                )"""
            )
            audit_columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(auth_audit_events)"
                )
            }
            if "actor_kind" not in audit_columns:
                connection.execute("ALTER TABLE auth_audit_events ADD COLUMN actor_kind TEXT")
            if "actor_id" not in audit_columns:
                connection.execute("ALTER TABLE auth_audit_events ADD COLUMN actor_id TEXT")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_auth_audit_events_time ON auth_audit_events(occurred_at DESC)"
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
        workspace_id: str,
        actor_kind: str | None,
        actor_id: str | None = None,
    ) -> None:
        """Append an audit event with explicit scope and typed actor provenance.

        A pre-workspace-migration database may not yet have a workspace_id column.
        The caller still supplies scope, and the coordinated migration assigns the
        legacy local-owner scope later. Actor attribution is never inferred.
        """
        if not event_type or len(event_type) > 64:
            raise ValueError("Audit event type must contain 1 to 64 characters")
        if subject is not None and len(subject) > 128:
            raise ValueError("Audit subject must not exceed 128 characters")
        if not workspace_id or not workspace_id.strip():
            raise ValueError("Audit workspace_id is required")
        if actor_kind not in {None, "human", "service", "system", "anonymous"}:
            raise ValueError("Unsupported audit actor kind")
        if actor_kind in {"human", "service"} and not actor_id:
            raise ValueError("Human and service audit actors require an actor_id")
        if actor_kind not in {"human", "service"} and actor_id is not None:
            raise ValueError("Non-principal audit actors cannot carry an actor_id")
        with self._connect() as connection:
            if actor_kind == "human":
                principal = connection.execute(
                    """SELECT p.kind
                       FROM principals AS p
                       JOIN workspace_memberships AS m ON m.principal_id = p.id
                       WHERE p.id = ? AND m.workspace_id = ?
                         AND p.status = 'active' AND m.status = 'active'""",
                    (actor_id, workspace_id),
                ).fetchone()
                if principal is None or principal["kind"] != "human":
                    raise ValueError(
                        "Audit human actor must be an active principal in the audit workspace"
                    )
            elif actor_kind == "service":
                service = connection.execute(
                    """SELECT id FROM service_identities
                       WHERE id = ? AND status = 'active'""",
                    (actor_id,),
                ).fetchone()
                if service is None:
                    raise ValueError("Audit service actor must be an active service identity")
            columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(auth_audit_events)"
                )
            }
            timestamp = datetime.now(UTC).isoformat()
            if "workspace_id" not in columns and workspace_id != OWNER_WORKSPACE_ID:
                raise RuntimeError(
                    "Only the local-owner workspace can be audited before workspace migration"
                )
            if "workspace_id" in columns:
                connection.execute(
                    """INSERT INTO auth_audit_events(
                           occurred_at, event_type, subject, workspace_id, actor_kind, actor_id
                       ) VALUES (?, ?, ?, ?, ?, ?)""",
                    (timestamp, event_type, subject, workspace_id, actor_kind, actor_id),
                )
            else:
                connection.execute(
                    """INSERT INTO auth_audit_events(
                           occurred_at, event_type, subject, actor_kind, actor_id
                       ) VALUES (?, ?, ?, ?, ?)""",
                    (timestamp, event_type, subject, actor_kind, actor_id),
                )

    def list_audit_events(
        self, limit: int = 50, before_id: int | None = None,
        *, workspace_id: str | None = None,
    ) -> list[dict]:
        if not 1 <= limit <= 100:
            raise ValueError("Audit event limit must be between 1 and 100")
        if not workspace_id:
            return []
        with self._connect() as connection:
            columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(auth_audit_events)"
                )
            }
            if "workspace_id" not in columns:
                return []
            actor_select = "actor_kind, actor_id" if {
                "actor_kind", "actor_id"
            }.issubset(columns) else "NULL AS actor_kind, NULL AS actor_id"
            clauses: list[str] = ["workspace_id = ?"]
            params: list[object] = [workspace_id]
            if before_id is not None:
                clauses.append("id < ?")
                params.append(before_id)
            sql = (
                "SELECT id, occurred_at, event_type, subject, "
                + actor_select
                + " FROM auth_audit_events WHERE "
                + " AND ".join(clauses)
                + " ORDER BY id DESC LIMIT ?"
            )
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
            "owner_password_changed", workspace_id=OWNER_WORKSPACE_ID,
            actor_kind=None, actor_id=None,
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

    def create_session(
        self, principal_id: str = OWNER_PRINCIPAL_ID
    ) -> tuple[str, str]:
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        now = datetime.now(UTC)
        with self._connect() as connection:
            principal = connection.execute(
                "SELECT kind FROM principals WHERE id = ? AND status = 'active'",
                (principal_id,),
            ).fetchone()
            if principal is None:
                raise PermissionError("An active principal is required to create a session")
            membership = connection.execute(
                """SELECT 1 FROM workspace_memberships
                   WHERE principal_id = ? AND workspace_id = ? AND status = 'active'""",
                (principal_id, OWNER_WORKSPACE_ID),
            ).fetchone()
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
            "session_created", principal_id, workspace_id=OWNER_WORKSPACE_ID,
            actor_kind=principal["kind"] if membership is not None else None,
            actor_id=principal_id if membership is not None else None,
        )
        return token, csrf

    def resolve_session_principal(self, token: str) -> str | None:
        """Return the active principal bound to a valid browser session."""
        now = datetime.now(UTC).isoformat()
        digest = self._digest(token)
        with self._connect() as connection:
            row = connection.execute(
                """SELECT s.expires_at, s.principal_id
                   FROM auth_sessions AS s
                   JOIN principals AS p ON p.id = s.principal_id
                   WHERE s.token_hash = ? AND p.status = 'active'""",
                (digest,),
            ).fetchone()
            if row is None:
                return None
            if row["expires_at"] <= now:
                connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (digest,))
                return None
        return row["principal_id"]

    def validate_session(self, token: str) -> bool:
        return self.resolve_session_principal(token) is not None

    def validate_csrf(self, token: str, csrf: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT csrf_hash FROM auth_sessions WHERE token_hash = ?",
                (self._digest(token),),
            ).fetchone()
        return row is not None and secrets.compare_digest(row["csrf_hash"], self._digest(csrf))

    def list_sessions(
        self, current_token: str, *, principal_id: str | None = OWNER_PRINCIPAL_ID
    ) -> list[dict]:
        """List one principal's active sessions without exposing token digests."""
        now = datetime.now(UTC).isoformat()
        current_digest = self._digest(current_token)
        with self._connect() as connection:
            connection.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now,))
            sql = """SELECT token_hash, created_at, expires_at
                     FROM auth_sessions"""
            params: list[object] = []
            if principal_id is not None:
                sql += " WHERE principal_id = ?"
                params.append(principal_id)
            sql += " ORDER BY created_at DESC"
            rows = connection.execute(sql, params).fetchall()
        return [
            {
                "created_at": row["created_at"],
                "expires_at": row["expires_at"],
                "is_current": secrets.compare_digest(row["token_hash"], current_digest),
            }
            for row in rows
        ]

    def revoke_other_sessions(
        self, current_token: str, *, principal_id: str | None = OWNER_PRINCIPAL_ID
    ) -> int:
        """Revoke every active session for this principal except the current one."""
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
            actor_kind = "system" if principal_id is None else None
            actor_id = None
            if principal_id is not None:
                with self._connect() as connection:
                    principal = connection.execute(
                        """SELECT p.kind
                           FROM principals AS p
                           JOIN workspace_memberships AS m ON m.principal_id = p.id
                           WHERE p.id = ? AND m.workspace_id = ? AND m.status = 'active'""",
                        (principal_id, OWNER_WORKSPACE_ID),
                    ).fetchone()
                if principal is not None:
                    actor_kind = principal["kind"]
                    actor_id = principal_id
            self.record_audit_event(
                "other_sessions_revoked", f"count:{revoked}",
                workspace_id=OWNER_WORKSPACE_ID,
                actor_kind=actor_kind, actor_id=actor_id,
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
            "owner_password_changed", workspace_id=OWNER_WORKSPACE_ID,
            actor_kind="human", actor_id=OWNER_PRINCIPAL_ID,
        )

    def revoke_session(self, token: str) -> None:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT s.principal_id, p.kind,
                          EXISTS(
                              SELECT 1 FROM workspace_memberships AS m
                              WHERE m.principal_id = s.principal_id
                                AND m.workspace_id = ? AND m.status = 'active'
                          ) AS active_member
                   FROM auth_sessions AS s
                   LEFT JOIN principals AS p ON p.id = s.principal_id
                   WHERE s.token_hash = ?""",
                (OWNER_WORKSPACE_ID, self._digest(token)),
            ).fetchone()
            cursor = connection.execute(
                "DELETE FROM auth_sessions WHERE token_hash = ?", (self._digest(token),)
            )
        if cursor.rowcount and row is not None:
            actor_kind = (
                row["kind"]
                if row["active_member"] and row["kind"] in {"human", "service"}
                else None
            )
            self.record_audit_event(
                "session_revoked", "owner", workspace_id=OWNER_WORKSPACE_ID,
                actor_kind=actor_kind,
                actor_id=row["principal_id"] if actor_kind is not None else None,
            )
