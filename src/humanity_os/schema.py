"""Central, transactional SQLite schema migrations for identity and workspaces."""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

OWNER_PRINCIPAL_ID = "principal:local-owner"
OWNER_WORKSPACE_ID = "workspace:local-owner"


def _migration_001_identity_workspaces(connection: sqlite3.Connection) -> None:
    """Create identity/workspace primitives and conservatively bootstrap the local owner."""
    connection.execute(
        """CREATE TABLE IF NOT EXISTS principals (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL CHECK (kind IN ('human', 'service')),
            display_name TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'suspended')),
            created_at TEXT NOT NULL
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS workspaces (
            id TEXT PRIMARY KEY,
            slug TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('personal', 'shared')),
            privacy_mode TEXT NOT NULL DEFAULT 'private'
                CHECK (privacy_mode IN ('private', 'workspace')),
            created_by_principal_id TEXT NOT NULL REFERENCES principals(id),
            created_at TEXT NOT NULL
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS workspace_memberships (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            principal_id TEXT NOT NULL REFERENCES principals(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'editor', 'reviewer', 'viewer')),
            status TEXT NOT NULL CHECK (status IN ('active', 'suspended', 'revoked')),
            created_at TEXT NOT NULL,
            UNIQUE (workspace_id, principal_id)
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS service_identities (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('active', 'suspended', 'revoked')),
            created_at TEXT NOT NULL
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_workspace_memberships_principal "
        "ON workspace_memberships(principal_id, status)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_workspace_memberships_workspace "
        "ON workspace_memberships(workspace_id, status, role)"
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS workspace_memberships_keep_owner_on_delete
           BEFORE DELETE ON workspace_memberships
           WHEN OLD.role = 'owner' AND OLD.status = 'active'
             AND NOT EXISTS (
               SELECT 1 FROM workspace_memberships
               WHERE workspace_id = OLD.workspace_id AND role = 'owner'
                 AND status = 'active' AND id != OLD.id
             )
           BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS workspace_memberships_keep_owner_on_update
           BEFORE UPDATE OF role, status, workspace_id ON workspace_memberships
           WHEN OLD.role = 'owner' AND OLD.status = 'active'
             AND NOT EXISTS (
               SELECT 1 FROM workspace_memberships
               WHERE workspace_id = OLD.workspace_id AND role = 'owner'
                 AND status = 'active' AND id != OLD.id
             )
             AND (NEW.role != 'owner' OR NEW.status != 'active'
                  OR NEW.workspace_id != OLD.workspace_id)
           BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
    )

    now = datetime.now(UTC).isoformat()
    connection.execute(
        """INSERT OR IGNORE INTO principals(id, kind, display_name, status, created_at)
           VALUES (?, 'human', 'Local owner', 'active', ?)""",
        (OWNER_PRINCIPAL_ID, now),
    )
    connection.execute(
        """INSERT OR IGNORE INTO workspaces(
               id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
           ) VALUES (?, 'personal-owner', 'Personal workspace', 'personal', 'private', ?, ?)""",
        (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, now),
    )
    connection.execute(
        """INSERT OR IGNORE INTO workspace_memberships(
               id, workspace_id, principal_id, role, status, created_at
           ) VALUES ('membership:local-owner', ?, ?, 'owner', 'active', ?)""",
        (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, now),
    )

    columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(auth_sessions)")
    }
    if "principal_id" not in columns:
        connection.execute(
            "ALTER TABLE auth_sessions ADD COLUMN principal_id TEXT "
            "REFERENCES principals(id)"
        )
        # Pre-migration sessions were not bound to an identity. Revoke rather than
        # guessing which principal they should authenticate as.
        connection.execute("DELETE FROM auth_sessions")

    owner = connection.execute(
        """SELECT 1 FROM workspace_memberships
           WHERE workspace_id = ? AND principal_id = ? AND role = 'owner' AND status = 'active'""",
        (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
    ).fetchone()
    if owner is None:
        raise RuntimeError("Local personal workspace is missing its active owner membership")


def _migration_002_principal_credentials(connection: sqlite3.Connection) -> None:
    """Move the legacy owner password hash into principal-scoped credentials."""
    connection.execute(
        """CREATE TABLE IF NOT EXISTS principal_credentials (
            id TEXT PRIMARY KEY,
            principal_id TEXT NOT NULL REFERENCES principals(id) ON DELETE CASCADE,
            credential_type TEXT NOT NULL CHECK (credential_type IN ('password')),
            credential_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            revoked_at TEXT,
            UNIQUE (principal_id, credential_type)
        )"""
    )
    legacy = connection.execute(
        "SELECT password_hash, updated_at FROM owner_identity WHERE id = 1"
    ).fetchone()
    if legacy is not None:
        connection.execute(
            """INSERT OR IGNORE INTO principal_credentials(
                   id, principal_id, credential_type, credential_hash,
                   created_at, updated_at, revoked_at
               ) VALUES (
                   'credential:local-owner:password', ?, 'password', ?, ?, ?, NULL
               )""",
            (
                OWNER_PRINCIPAL_ID,
                legacy["password_hash"],
                legacy["updated_at"],
                legacy["updated_at"],
            ),
        )


_MIGRATIONS = (
    (1, "identity_and_workspace_primitives", _migration_001_identity_workspaces),
    (2, "principal_scoped_credentials", _migration_002_principal_credentials),
)


def run_schema_migrations(connection: sqlite3.Connection) -> int:
    """Apply pending migrations atomically and return the current schema version."""
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL
        )"""
    )
    for version, name, migration in _MIGRATIONS:
        applied = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = ?", (version,)
        ).fetchone()
        if applied is not None:
            if applied["name"] != name:
                raise RuntimeError(f"Schema migration {version} name mismatch")
            continue
        connection.execute("BEGIN IMMEDIATE")
        try:
            migration(connection)
            connection.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, datetime.now(UTC).isoformat()),
            )
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise RuntimeError(
                    f"Schema migration {version} produced foreign-key violations"
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    row = connection.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
    return int(row["version"] or 0)
