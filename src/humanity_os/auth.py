"""Single-owner password and opaque-session storage for the local prototype."""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from humanity_os.schema import OWNER_PRINCIPAL_ID, run_schema_migrations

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

    @staticmethod
    def _insert_audit_event(
        connection: sqlite3.Connection, event_type: str, subject: str | None = None
    ) -> None:
        if not event_type or len(event_type) > 64:
            raise ValueError("Audit event type must contain 1 to 64 characters")
        if subject is not None and len(subject) > 128:
            raise ValueError("Audit subject must not exceed 128 characters")
        connection.execute(
            "INSERT INTO auth_audit_events(occurred_at, event_type, subject) VALUES (?, ?, ?)",
            (datetime.now(UTC).isoformat(), event_type, subject),
        )

    def record_audit_event(self, event_type: str, subject: str | None = None) -> None:
        with self._connect() as connection:
            self._insert_audit_event(connection, event_type, subject)

    def list_audit_events(
        self, limit: int = 50, before_id: int | None = None,
        *, workspace_id: str | None = None,
    ) -> list[dict]:
        if not 1 <= limit <= 100:
            raise ValueError("Audit event limit must be between 1 and 100")
        with self._connect() as connection:
            columns = {
                row["name"] for row in connection.execute(
                    "PRAGMA table_info(auth_audit_events)"
                )
            }
            clauses: list[str] = []
            params: list[object] = []
            if before_id is not None:
                clauses.append("id < ?")
                params.append(before_id)
            if workspace_id is not None and "workspace_id" in columns:
                clauses.append("workspace_id = ?")
                params.append(workspace_id)
            sql = "SELECT id, occurred_at, event_type, subject FROM auth_audit_events"
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY id DESC LIMIT ?"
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
            connection.execute("BEGIN IMMEDIATE")
            # Timestamp the credential update only after obtaining the write lock.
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
            self._insert_audit_event(connection, "owner_password_changed")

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
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            # Evaluate the rate-limit window after acquiring the write lock.
            now = datetime.now(UTC)
            now_text = now.isoformat()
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

    def authenticate_owner_and_create_session(
        self, password: str
    ) -> tuple[str, str] | None:
        """Verify the owner credential and issue its session in one write transaction.

        Serializing this operation with password rotation prevents a login that
        verified an old password from issuing a fresh session after rotation.
        """
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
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
                return None
            if row is None:
                return None
            try:
                valid = _password_hasher.verify(row["password_hash"], password)
            except (VerifyMismatchError, InvalidHashError):
                valid = False
            if not valid:
                return None

            now = datetime.now(UTC)
            principal = connection.execute(
                "SELECT 1 FROM principals WHERE id = ? AND status = 'active'",
                (OWNER_PRINCIPAL_ID,),
            ).fetchone()
            if principal is None:
                return None
            connection.execute(
                """INSERT INTO auth_sessions(
                       token_hash, csrf_hash, created_at, expires_at, principal_id
                   ) VALUES (?, ?, ?, ?, ?)""",
                (
                    self._digest(token), self._digest(csrf), now.isoformat(),
                    (now + SESSION_TTL).isoformat(), OWNER_PRINCIPAL_ID,
                ),
            )
            connection.execute(
                """DELETE FROM auth_sessions
                   WHERE principal_id = ? AND expires_at <= ?""",
                (OWNER_PRINCIPAL_ID, now.isoformat()),
            )
            self._insert_audit_event(connection, "session_created", OWNER_PRINCIPAL_ID)
            self._insert_audit_event(connection, "login_succeeded", "owner")
        return token, csrf

    def create_session(self, principal_id: str) -> tuple[str, str]:
        if not isinstance(principal_id, str) or not principal_id.strip():
            raise ValueError("Session principal ID must be a non-empty string")
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = datetime.now(UTC)
            principal = connection.execute(
                "SELECT 1 FROM principals WHERE id = ? AND status = 'active'",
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
                """DELETE FROM auth_sessions
                   WHERE principal_id = ? AND expires_at <= ?""",
                (principal_id, now.isoformat()),
            )
            self._insert_audit_event(connection, "session_created", principal_id)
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

    def resolve_session_request(
        self, token: str, csrf: str | None = None
    ) -> tuple[str, bool] | None:
        """Resolve an active, unexpired session and its CSRF proof in one read.

        A missing/invalid CSRF token does not erase an otherwise valid session
        result; callers can preserve the distinction between 401 and 403.
        """
        now = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            row = connection.execute(
                """SELECT s.principal_id, s.csrf_hash
                   FROM auth_sessions AS s
                   JOIN principals AS p ON p.id = s.principal_id
                   WHERE s.token_hash = ?
                     AND s.expires_at > ?
                     AND p.status = 'active'""",
                (self._digest(token), now),
            ).fetchone()
        if row is None:
            return None
        csrf_valid = csrf is not None and secrets.compare_digest(
            row["csrf_hash"], self._digest(csrf)
        )
        return row["principal_id"], csrf_valid

    def validate_session(self, token: str) -> bool:
        return self.resolve_session_principal(token) is not None

    def validate_csrf(self, token: str, csrf: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT csrf_hash FROM auth_sessions WHERE token_hash = ?",
                (self._digest(token),),
            ).fetchone()
        return row is not None and secrets.compare_digest(row["csrf_hash"], self._digest(csrf))

    def list_sessions(self, current_token: str, *, principal_id: str) -> list[dict]:
        """List one principal's active sessions without exposing token digests."""
        if not isinstance(principal_id, str) or not principal_id.strip():
            raise ValueError("Session principal ID must be a non-empty string")
        current_digest = self._digest(current_token)
        with self._connect() as connection:
            # Serialize current-session validation with revocation and expiry cleanup.
            connection.execute("BEGIN IMMEDIATE")
            now = datetime.now(UTC).isoformat()
            current = connection.execute(
                """SELECT 1 FROM auth_sessions
                   WHERE token_hash = ? AND principal_id = ? AND expires_at > ?""",
                (current_digest, principal_id, now),
            ).fetchone()
            if current is None:
                raise PermissionError("Current session does not belong to principal")
            connection.execute(
                """DELETE FROM auth_sessions
                   WHERE principal_id = ? AND expires_at <= ?""",
                (principal_id, now),
            )
            rows = connection.execute(
                """SELECT token_hash, created_at, expires_at
                   FROM auth_sessions WHERE principal_id = ?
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

    def revoke_other_sessions(self, current_token: str, *, principal_id: str) -> int:
        """Revoke every active session for this principal except the current one."""
        if not isinstance(principal_id, str) or not principal_id.strip():
            raise ValueError("Session principal ID must be a non-empty string")
        current_digest = self._digest(current_token)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            now = datetime.now(UTC).isoformat()
            current = connection.execute(
                """SELECT 1 FROM auth_sessions
                   WHERE token_hash = ? AND principal_id = ? AND expires_at > ?""",
                (current_digest, principal_id, now),
            ).fetchone()
            if current is None:
                raise PermissionError("Current session does not belong to principal")
            cursor = connection.execute(
                """DELETE FROM auth_sessions
                   WHERE token_hash != ? AND principal_id = ?""",
                (current_digest, principal_id),
            )
            revoked = cursor.rowcount
            if revoked:
                self._insert_audit_event(connection, "other_sessions_revoked", principal_id)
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
            self._insert_audit_event(connection, "owner_password_changed")

    def revoke_session(self, token: str) -> None:
        """Revoke the exact opaque token and attribute the audit event to its stored principal."""
        digest = self._digest(token)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT principal_id FROM auth_sessions WHERE token_hash = ?", (digest,)
            ).fetchone()
            cursor = connection.execute(
                "DELETE FROM auth_sessions WHERE token_hash = ?", (digest,)
            )
            if cursor.rowcount:
                self._insert_audit_event(
                    connection, "session_revoked",
                    row["principal_id"] if row is not None else None,
                )
