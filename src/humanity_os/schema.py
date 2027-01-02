"""Central, transactional SQLite schema migrations for identity and workspaces."""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

OWNER_PRINCIPAL_ID = "principal:local-owner"
OWNER_WORKSPACE_ID = "workspace:local-owner"


_WORKSPACE_OWNERSHIP_TABLES = (
    "knowledge",
    "knowledge_revisions",
    "decisions",
    "knowledge_conflicts",
    "evidence_assessments",
    "documents",
    "document_chunks",
    "document_sources",
    "memory_proposals",
    "memory_items",
    "memory_events",
    "agent_runs",
    "agent_events",
    "claims",
    "claim_relations",
    "claim_assessments",
    "reasoning_runs",
    "auth_audit_events",
)


def record_resource_authorship(
    connection: sqlite3.Connection,
    *,
    resource_type: str,
    resource_id: str,
    workspace_id: str,
    actor_kind: str,
    actor_id: str | None,
    visibility: str = "personal_private",
    created_at: str | None = None,
) -> bool:
    """Atomically attribute one newly-created resource when the registry is installed."""
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'resource_authorship'"
    ).fetchone()
    if exists is None:
        return False
    if actor_kind not in {"human", "service", "system"}:
        raise ValueError("Unsupported resource author kind")
    if visibility not in {"personal_private", "workspace"}:
        raise ValueError("Unsupported resource visibility")
    if not resource_type or not resource_id or not workspace_id:
        raise ValueError("Resource authorship identifiers cannot be blank")
    if actor_kind == "system" and actor_id is not None:
        raise ValueError("System authorship cannot carry an actor ID")
    if actor_kind != "system" and not actor_id:
        raise ValueError("Human and service authorship require an actor ID")
    connection.execute(
        """INSERT INTO resource_authorship(
               resource_type, resource_id, workspace_id, actor_kind, actor_id,
               visibility, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (resource_type, resource_id, workspace_id, actor_kind, actor_id,
         visibility, created_at or datetime.now(UTC).isoformat()),
    )
    return True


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


def _verify_workspace_index(
    connection: sqlite3.Connection,
    *,
    index_name: str,
    table_name: str,
    expected_columns: tuple[str, ...],
) -> None:
    """Reject a same-named workspace index with a different SQLite definition."""
    index_row = connection.execute(
        "SELECT tbl_name FROM sqlite_master WHERE type = 'index' AND name = ?",
        (index_name,),
    ).fetchone()
    index_list_row = next(
        (
            row
            for row in connection.execute(f'PRAGMA index_list("{table_name}")')
            if row["name"] == index_name
        ),
        None,
    )
    actual_columns = [
        (row["name"], bool(row["desc"]), row["coll"])
        for row in connection.execute(f'PRAGMA index_xinfo("{index_name}")')
        if row["key"]
    ]
    expected = [(column, False, "BINARY") for column in expected_columns]
    if (
        index_row is None
        or index_row["tbl_name"] != table_name
        or index_list_row is None
        or index_list_row["unique"]
        or index_list_row["partial"]
        or actual_columns != expected
    ):
        raise RuntimeError(
            f"Cannot verify workspace index {index_name}: "
            "existing index definition does not match the migration"
        )


def _migration_003_domain_workspace_ownership(connection: sqlite3.Connection) -> bool | None:
    """Backfill every existing domain row into the owner's private workspace."""
    tables = _WORKSPACE_OWNERSHIP_TABLES
    existing_tables = {
        row["name"]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    # AuthStore is also used independently in tests and maintenance tools. Do not
    # mark this migration complete until every store has initialized its tables.
    if not set(tables).issubset(existing_tables):
        return False
    migrated_tables: set[str] = set()
    for table in tables:
        if table not in existing_tables:
            continue
        columns = {
            row["name"] for row in connection.execute(f'PRAGMA table_info("{table}")')
        }
        if "workspace_id" not in columns:
            # A constant default makes the migration additive and also scopes future
            # legacy single-owner inserts. New multi-user paths must pass an explicit
            # workspace_id; membership authorization is a separate required layer.
            connection.execute(
                f'''ALTER TABLE "{table}" ADD COLUMN workspace_id TEXT NOT NULL
                    DEFAULT 'workspace:local-owner' '''
            )
        index_name = f"idx_{table}_workspace_id"
        connection.execute(
            f'CREATE INDEX IF NOT EXISTS "{index_name}" '
            f'ON "{table}"(workspace_id)'
        )
        _verify_workspace_index(
            connection,
            index_name=index_name,
            table_name=table,
            expected_columns=("workspace_id",),
        )
        migrated_tables.add(table)

    if "document_chunks" in migrated_tables:
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_document_chunks_workspace_document "
            "ON document_chunks(workspace_id, document_id, ordinal)"
        )
        _verify_workspace_index(
            connection,
            index_name="idx_document_chunks_workspace_document",
            table_name="document_chunks",
            expected_columns=("workspace_id", "document_id", "ordinal"),
        )

    for table in sorted(migrated_tables):
        trigger = f"validate_{table}_workspace_insert"
        connection.execute(
            f'''CREATE TRIGGER IF NOT EXISTS "{trigger}"
                BEFORE INSERT ON "{table}"
                WHEN NOT EXISTS (
                    SELECT 1 FROM workspaces WHERE id = NEW.workspace_id
                )
                BEGIN SELECT RAISE(ABORT, 'unknown workspace_id'); END'''
        )
        trigger = f"validate_{table}_workspace_update"
        connection.execute(
            f'''CREATE TRIGGER IF NOT EXISTS "{trigger}"
                BEFORE UPDATE OF workspace_id ON "{table}"
                WHEN NOT EXISTS (
                    SELECT 1 FROM workspaces WHERE id = NEW.workspace_id
                )
                BEGIN SELECT RAISE(ABORT, 'unknown workspace_id'); END'''
        )
        trigger = f"immutable_{table}_workspace_id"
        connection.execute(
            f'''CREATE TRIGGER IF NOT EXISTS "{trigger}"
                BEFORE UPDATE OF workspace_id ON "{table}"
                WHEN NEW.workspace_id != OLD.workspace_id
                BEGIN SELECT RAISE(ABORT, 'workspace ownership changes require a controlled migration'); END'''
        )

    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS workspaces_no_delete
           BEFORE DELETE ON workspaces
           BEGIN SELECT RAISE(ABORT, 'workspace deletion requires an explicit archival workflow'); END"""
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS workspaces_id_immutable
           BEFORE UPDATE OF id ON workspaces
           WHEN NEW.id != OLD.id
           BEGIN SELECT RAISE(ABORT, 'workspace IDs are immutable'); END"""
    )

    # Guard relational edges at the database boundary. This is deliberately
    # conservative: a child row cannot connect records from different workspaces.
    relationships = (
        ("knowledge_revisions", "record_id", "knowledge", "id", False),
        ("knowledge_conflicts", "record_a_id", "knowledge", "id", False),
        ("knowledge_conflicts", "record_b_id", "knowledge", "id", False),
        ("evidence_assessments", "knowledge_id", "knowledge", "id", False),
        ("document_chunks", "document_id", "documents", "id", False),
        ("document_sources", "document_id", "documents", "id", False),
        ("memory_proposals", "source_document_id", "documents", "id", True),
        ("memory_proposals", "source_chunk_id", "document_chunks", "id", True),
        ("memory_items", "proposal_id", "memory_proposals", "id", False),
        ("memory_items", "source_document_id", "documents", "id", True),
        ("memory_events", "proposal_id", "memory_proposals", "id", True),
        ("memory_events", "memory_id", "memory_items", "id", True),
        ("agent_events", "run_id", "agent_runs", "id", False),
        ("claims", "knowledge_id", "knowledge", "id", False),
        ("claim_relations", "source_claim_id", "claims", "id", False),
        ("claim_relations", "target_claim_id", "claims", "id", False),
        ("claim_assessments", "claim_id", "claims", "id", False),
    )
    for child, child_key, parent, parent_key, nullable in relationships:
        if child not in migrated_tables or parent not in migrated_tables:
            continue
        condition = f"NEW.{child_key} IS NOT NULL AND " if nullable else ""
        mismatch = (
            f'''{condition}NOT EXISTS (
                SELECT 1 FROM "{parent}" AS parent_row
                WHERE parent_row."{parent_key}" = NEW."{child_key}"
                  AND parent_row.workspace_id = NEW.workspace_id
            )'''
        )
        for operation in ("INSERT", "UPDATE"):
            suffix = "insert" if operation == "INSERT" else "update"
            trigger = f"validate_{child}_{child_key}_{suffix}_workspace"
            connection.execute(
                f'''CREATE TRIGGER IF NOT EXISTS "{trigger}"
                    BEFORE {operation} ON "{child}"
                    WHEN {mismatch}
                    BEGIN SELECT RAISE(ABORT, 'cross-workspace relationship denied'); END'''
            )

    # Chunk references are keyed independently from document IDs.
    if "memory_items" in migrated_tables and "document_chunks" in migrated_tables:
        for operation, suffix in (("INSERT", "insert"), ("UPDATE", "update")):
            connection.execute(
                f'''CREATE TRIGGER IF NOT EXISTS "validate_memory_items_source_chunk_{suffix}_workspace"
                    BEFORE {operation} ON memory_items
                    WHEN NEW.source_chunk_id IS NOT NULL AND NOT EXISTS (
                        SELECT 1 FROM document_chunks AS chunk_row
                        WHERE chunk_row.id = NEW.source_chunk_id
                          AND chunk_row.workspace_id = NEW.workspace_id
                    )
                    BEGIN SELECT RAISE(ABORT, 'cross-workspace relationship denied'); END'''
            )


def _migration_004_workspace_capability_grants(connection: sqlite3.Connection) -> None:
    """Store explicit, auditable reviewer grants under owner/admin control."""
    connection.execute(
        """CREATE TABLE IF NOT EXISTS workspace_capability_grants (
            id TEXT PRIMARY KEY,
            workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            principal_id TEXT NOT NULL REFERENCES principals(id) ON DELETE CASCADE,
            capability TEXT NOT NULL CHECK (capability IN (
                'memory:approve', 'conflicts:resolve', 'claims:assess', 'evidence:review'
            )),
            granted_by_principal_id TEXT NOT NULL REFERENCES principals(id),
            granted_at TEXT NOT NULL,
            revoked_at TEXT,
            revoked_by_principal_id TEXT REFERENCES principals(id)
        )"""
    )
    connection.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_workspace_capability_grants_active
           ON workspace_capability_grants(workspace_id, principal_id, capability)
           WHERE revoked_at IS NULL"""
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS workspace_capability_grants_require_admin
           BEFORE INSERT ON workspace_capability_grants
           WHEN NOT EXISTS (
               SELECT 1 FROM workspace_memberships AS target
               WHERE target.workspace_id = NEW.workspace_id
                 AND target.principal_id = NEW.principal_id
                 AND target.status = 'active'
                 AND target.role = 'reviewer'
           ) OR NOT EXISTS (
               SELECT 1 FROM workspace_memberships AS grantor
               WHERE grantor.workspace_id = NEW.workspace_id
                 AND grantor.principal_id = NEW.granted_by_principal_id
                 AND grantor.status = 'active'
                 AND grantor.role IN ('owner', 'admin')
           )
           BEGIN SELECT RAISE(ABORT, 'active owner or admin membership required to grant capability'); END"""
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS workspace_capability_grants_no_delete
           BEFORE DELETE ON workspace_capability_grants
           BEGIN SELECT RAISE(ABORT, 'capability grants are revoked, not deleted'); END"""
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS workspace_capability_grants_revoke_require_admin
           BEFORE UPDATE OF revoked_at, revoked_by_principal_id ON workspace_capability_grants
           WHEN OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL
             AND NOT EXISTS (
               SELECT 1 FROM workspace_memberships AS revoker
               WHERE revoker.workspace_id = OLD.workspace_id
                 AND revoker.principal_id = NEW.revoked_by_principal_id
                 AND revoker.status = 'active'
                 AND revoker.role IN ('owner', 'admin')
             )
           BEGIN SELECT RAISE(ABORT, 'active owner or admin membership required to revoke capability'); END"""
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS workspace_capability_grants_immutable
           BEFORE UPDATE ON workspace_capability_grants
           WHEN NEW.id != OLD.id
             OR NEW.workspace_id != OLD.workspace_id
             OR NEW.principal_id != OLD.principal_id
             OR NEW.capability != OLD.capability
             OR NEW.granted_by_principal_id != OLD.granted_by_principal_id
             OR NEW.granted_at != OLD.granted_at
             OR (OLD.revoked_at IS NOT NULL AND (
                 NEW.revoked_at != OLD.revoked_at
                 OR NEW.revoked_by_principal_id != OLD.revoked_by_principal_id
             ))
           BEGIN SELECT RAISE(ABORT, 'capability grant history is immutable'); END"""
    )


_RESOURCE_AUTHORSHIP_TABLES = (
    "knowledge", "knowledge_revisions", "decisions", "knowledge_conflicts",
    "evidence_assessments", "documents", "document_chunks", "document_sources",
    "memory_proposals", "memory_items", "memory_events", "agent_runs",
    "agent_events", "claims", "claim_relations", "claim_assessments",
    "reasoning_runs", "auth_audit_events",
)


def backfill_resource_authorship(
    connection: sqlite3.Connection,
    *,
    actor_id: str = OWNER_PRINCIPAL_ID,
    workspace_id: str | None = None,
) -> int:
    """Attribute unregistered domain rows to the destination personal owner.

    Portable exports deliberately omit local identity IDs. Import therefore calls
    this idempotent backfill after inserting rows, not only during migration 5.
    """
    existing_tables = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    if "resource_authorship" not in existing_tables:
        return 0
    inserted = 0
    for table in _RESOURCE_AUTHORSHIP_TABLES:
        if table not in existing_tables:
            continue
        columns = {
            row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')
        }
        if "workspace_id" not in columns:
            continue
        if table == "knowledge_revisions":
            resource_id = "record_id || ':' || CAST(revision AS TEXT)"
        elif table == "document_sources":
            resource_id = "document_id"
        else:
            resource_id = "id"
        clauses = ""
        filter_params: tuple[object, ...] = ()
        if workspace_id is not None:
            clauses = " WHERE workspace_id = ?"
            filter_params = (workspace_id,)
        cursor = connection.execute(
            f'''INSERT OR IGNORE INTO resource_authorship(
                    resource_type, resource_id, workspace_id, actor_kind,
                    actor_id, visibility, created_at
                )
                SELECT ?, {resource_id}, workspace_id, 'human', ?,
                       CASE WHEN workspace_id = ? THEN 'personal_private' ELSE 'workspace' END,
                       ?
                FROM "{table}"{clauses}''',
            (table, actor_id, OWNER_WORKSPACE_ID,
             datetime.now(UTC).isoformat(), *filter_params),
        )
        inserted += cursor.rowcount
    return inserted


def _migration_005_resource_authorship(connection: sqlite3.Connection) -> bool | None:
    """Record legacy resource authorship without rewriting immutable domain rows."""
    tables = _RESOURCE_AUTHORSHIP_TABLES
    existing_tables = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    if not set(tables).issubset(existing_tables):
        return False

    connection.execute(
        """CREATE TABLE IF NOT EXISTS resource_authorship (
            resource_type TEXT NOT NULL,
            resource_id TEXT NOT NULL,
            workspace_id TEXT NOT NULL REFERENCES workspaces(id),
            actor_kind TEXT NOT NULL CHECK (actor_kind IN ('human', 'service', 'system')),
            actor_id TEXT,
            visibility TEXT NOT NULL CHECK (visibility IN ('personal_private', 'workspace')),
            created_at TEXT NOT NULL,
            PRIMARY KEY (resource_type, resource_id),
            CHECK (
                (actor_kind IN ('human', 'service') AND actor_id IS NOT NULL)
                OR (actor_kind = 'system' AND actor_id IS NULL)
            )
        )"""
    )
    connection.execute(
        """CREATE INDEX IF NOT EXISTS idx_resource_authorship_scope
           ON resource_authorship(workspace_id, actor_kind, actor_id, visibility)"""
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS resource_authorship_actor_valid_insert
           BEFORE INSERT ON resource_authorship
           WHEN (NEW.actor_kind = 'human' AND NOT EXISTS (
                    SELECT 1 FROM principals WHERE id = NEW.actor_id
                ))
             OR (NEW.actor_kind = 'service' AND NOT EXISTS (
                    SELECT 1 FROM service_identities WHERE id = NEW.actor_id
                ))
           BEGIN SELECT RAISE(ABORT, 'resource author identity does not exist'); END"""
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS resource_authorship_actor_valid_update
           BEFORE UPDATE OF actor_kind, actor_id ON resource_authorship
           WHEN (NEW.actor_kind = 'human' AND NOT EXISTS (
                    SELECT 1 FROM principals WHERE id = NEW.actor_id
                ))
             OR (NEW.actor_kind = 'service' AND NOT EXISTS (
                    SELECT 1 FROM service_identities WHERE id = NEW.actor_id
                ))
           BEGIN SELECT RAISE(ABORT, 'resource author identity does not exist'); END"""
    )
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS resource_authorship_identity_immutable
           BEFORE UPDATE ON resource_authorship
           WHEN NEW.resource_type != OLD.resource_type
             OR NEW.resource_id != OLD.resource_id
             OR NEW.workspace_id != OLD.workspace_id
             OR NEW.actor_kind != OLD.actor_kind
             OR NEW.actor_id IS NOT OLD.actor_id
             OR NEW.created_at != OLD.created_at
           BEGIN SELECT RAISE(ABORT, 'resource authorship identity is immutable'); END"""
    )

    backfill_resource_authorship(connection)
    return True


def _migration_006_workspace_enrollment(connection: sqlite3.Connection) -> None:
    """Create local invitation and unique account-handle storage."""
    connection.execute(
        """CREATE TABLE IF NOT EXISTS principal_handles (
            handle TEXT PRIMARY KEY COLLATE NOCASE,
            principal_id TEXT NOT NULL UNIQUE REFERENCES principals(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL
        )"""
    )
    connection.execute(
        """CREATE TABLE IF NOT EXISTS workspace_invitations (
            id TEXT PRIMARY KEY,
            token_hash TEXT NOT NULL UNIQUE,
            workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'editor', 'reviewer', 'viewer')),
            invited_by_principal_id TEXT NOT NULL REFERENCES principals(id),
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            consumed_at TEXT,
            accepted_by_principal_id TEXT REFERENCES principals(id)
        )"""
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_workspace_invitations_pending "
        "ON workspace_invitations(workspace_id, expires_at, consumed_at)"
    )


def _migration_007_workspace_query_indexes(connection: sqlite3.Connection) -> bool | None:
    """Add workspace-leading indexes once the ownership migration has scoped memory tables."""
    indexes = (
        (
            "idx_memory_proposals_workspace_status_created",
            "memory_proposals",
            "workspace_id, status, created_at DESC, id DESC",
        ),
        (
            "idx_memory_items_workspace_status_updated",
            "memory_items",
            "workspace_id, status, updated_at DESC, id DESC",
        ),
        (
            "idx_memory_events_workspace_time",
            "memory_events",
            "workspace_id, occurred_at DESC, id DESC",
        ),
    )

    # Migration 3 may be deferred while independent stores are initialized.
    # Preflight every present table before creating any index, so a legacy
    # memory table without workspace_id cannot leave a partially indexed schema.
    table_columns_by_name: dict[str, set[str]] = {}
    for index_name, table_name, columns in indexes:
        table_columns = {
            row["name"]
            for row in connection.execute(f'PRAGMA table_info("{table_name}")')
        }
        if not table_columns:
            # A missing store is still an incomplete schema: defer the entire
            # index migration instead of recording a partial set of indexes.
            return False
        table_columns_by_name[table_name] = table_columns
        required_columns = {
            column.removesuffix(" DESC") for column in columns.split(", ")
        }
        if "workspace_id" not in table_columns:
            return False
        if not required_columns.issubset(table_columns):
            raise RuntimeError(
                f"Cannot create workspace query index {index_name}: "
                f"{table_name} is missing required columns"
            )

    for index_name, table_name, columns in indexes:
        if table_name not in table_columns_by_name:
            continue
        connection.execute(
            f'CREATE INDEX IF NOT EXISTS "{index_name}" '
            f'ON "{table_name}"({columns})'
        )

        # IF NOT EXISTS accepts any pre-existing object with this name, even
        # when its table, key order, sort direction, or uniqueness is wrong.
        # Verify the actual SQLite index metadata before recording migration 7.
        index_row = connection.execute(
            "SELECT tbl_name FROM sqlite_master WHERE type = 'index' AND name = ?",
            (index_name,),
        ).fetchone()
        index_list_row = next(
            (
                row
                for row in connection.execute(f'PRAGMA index_list("{table_name}")')
                if row["name"] == index_name
            ),
            None,
        )
        expected_columns = []
        for column in columns.split(", "):
            name, *direction = column.split()
            expected_columns.append((name, bool(direction and direction[0].upper() == "DESC")))
        actual_columns = [
            (row["name"], bool(row["desc"]))
            for row in connection.execute(f'PRAGMA index_xinfo("{index_name}")')
            if row["key"]
        ]
        if (
            index_row is None
            or index_row["tbl_name"] != table_name
            or index_list_row is None
            or index_list_row["unique"]
            or index_list_row["partial"]
            or actual_columns != expected_columns
        ):
            raise RuntimeError(
                f"Cannot verify workspace query index {index_name}: "
                "existing index definition does not match the migration"
            )
    return True


def _migration_008_active_human_owner_guard(connection: sqlite3.Connection) -> None:
    """Make database owner-retention triggers count only active human principals."""
    connection.execute("DROP TRIGGER IF EXISTS workspace_memberships_keep_owner_on_delete")
    connection.execute("DROP TRIGGER IF EXISTS workspace_memberships_keep_owner_on_update")
    connection.execute("DROP TRIGGER IF EXISTS principals_keep_active_workspace_owner")
    connection.execute(
        """CREATE TRIGGER workspace_memberships_keep_owner_on_delete
           BEFORE DELETE ON workspace_memberships
           WHEN OLD.role = 'owner' AND OLD.status = 'active'
             AND NOT EXISTS (
               SELECT 1
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = OLD.workspace_id
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'
                 AND principal.kind = 'human'
                 AND membership.id != OLD.id
             )
           BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
    )
    connection.execute(
        """CREATE TRIGGER workspace_memberships_keep_owner_on_update
           BEFORE UPDATE OF role, status, workspace_id ON workspace_memberships
           WHEN OLD.role = 'owner' AND OLD.status = 'active'
             AND NOT EXISTS (
               SELECT 1
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = OLD.workspace_id
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'
                 AND principal.kind = 'human'
                 AND membership.id != OLD.id
             )
             AND (NEW.role != 'owner' OR NEW.status != 'active'
                  OR NEW.workspace_id != OLD.workspace_id)
           BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
    )
    connection.execute(
        """CREATE TRIGGER principals_keep_active_workspace_owner
           BEFORE UPDATE OF status ON principals
           WHEN OLD.kind = 'human' AND OLD.status = 'active' AND NEW.status = 'suspended'
             AND EXISTS (
               SELECT 1
               FROM workspace_memberships AS target
               WHERE target.principal_id = OLD.id
                 AND target.role = 'owner'
                 AND target.status = 'active'
                 AND NOT EXISTS (
                   SELECT 1
                   FROM workspace_memberships AS membership
                   JOIN principals AS principal ON principal.id = membership.principal_id
                   WHERE membership.workspace_id = target.workspace_id
                     AND membership.role = 'owner'
                     AND membership.status = 'active'
                     AND principal.status = 'active'
                     AND principal.kind = 'human'
                     AND membership.principal_id != OLD.id
                 )
             )
           BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
    )


def _migration_009_active_human_owner_kind_guard(connection: sqlite3.Connection) -> None:
    """Prevent changing the final active human owner's principal kind."""
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS principals_keep_active_human_owner_kind
           BEFORE UPDATE OF kind ON principals
           WHEN OLD.kind = 'human' AND OLD.status = 'active'
             AND NEW.kind != 'human'
             AND EXISTS (
               SELECT 1
               FROM workspace_memberships AS target
               WHERE target.principal_id = OLD.id
                 AND target.role = 'owner'
                 AND target.status = 'active'
                 AND NOT EXISTS (
                   SELECT 1
                   FROM workspace_memberships AS membership
                   JOIN principals AS principal ON principal.id = membership.principal_id
                   WHERE membership.workspace_id = target.workspace_id
                     AND membership.role = 'owner'
                     AND membership.status = 'active'
                     AND principal.status = 'active'
                     AND principal.kind = 'human'
                     AND membership.principal_id != OLD.id
                 )
             )
           BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
    )


def _migration_010_active_human_owner_membership_identity_guard(
    connection: sqlite3.Connection,
) -> None:
    """Prevent reassigning the final active human owner's membership identity."""
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS workspace_memberships_keep_human_owner_identity
           BEFORE UPDATE OF principal_id ON workspace_memberships
           WHEN OLD.role = 'owner' AND OLD.status = 'active'
             AND NEW.principal_id != OLD.principal_id
             AND NOT EXISTS (
               SELECT 1
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = OLD.workspace_id
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'
                 AND principal.kind = 'human'
                 AND membership.id != OLD.id
             )
           BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
    )


def _migration_011_active_human_owner_revocation_guard(
    connection: sqlite3.Connection,
) -> None:
    """Keep the final active human owner from being suspended or revoked."""
    connection.execute("DROP TRIGGER IF EXISTS principals_keep_active_workspace_owner")
    connection.execute(
        """CREATE TRIGGER principals_keep_active_workspace_owner
           BEFORE UPDATE OF status ON principals
           WHEN OLD.kind = 'human' AND OLD.status = 'active'
             AND NEW.status != 'active'
             AND EXISTS (
               SELECT 1
               FROM workspace_memberships AS target
               WHERE target.principal_id = OLD.id
                 AND target.role = 'owner'
                 AND target.status = 'active'
                 AND NOT EXISTS (
                   SELECT 1
                   FROM workspace_memberships AS membership
                   JOIN principals AS principal ON principal.id = membership.principal_id
                   WHERE membership.workspace_id = target.workspace_id
                     AND membership.role = 'owner'
                     AND membership.status = 'active'
                     AND principal.status = 'active'
                     AND principal.kind = 'human'
                     AND membership.principal_id != OLD.id
                 )
             )
           BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
    )


def _migration_012_active_human_owner_delete_guard(
    connection: sqlite3.Connection,
) -> None:
    """Prevent deleting a principal who is a workspace's final active human owner."""
    connection.execute(
        """CREATE TRIGGER IF NOT EXISTS principals_keep_active_workspace_owner_on_delete
           BEFORE DELETE ON principals
           WHEN OLD.kind = 'human' AND OLD.status = 'active'
             AND EXISTS (
               SELECT 1
               FROM workspace_memberships AS target
               WHERE target.principal_id = OLD.id
                 AND target.role = 'owner'
                 AND target.status = 'active'
                 AND NOT EXISTS (
                   SELECT 1
                   FROM workspace_memberships AS membership
                   JOIN principals AS principal ON principal.id = membership.principal_id
                   WHERE membership.workspace_id = target.workspace_id
                     AND membership.role = 'owner'
                     AND membership.status = 'active'
                     AND principal.status = 'active'
                     AND principal.kind = 'human'
                     AND membership.principal_id != OLD.id
                 )
             )
           BEGIN SELECT RAISE(ABORT, 'workspace must retain an active owner'); END"""
    )


_MIGRATIONS = (
    (1, "identity_and_workspace_primitives", _migration_001_identity_workspaces),
    (2, "principal_scoped_credentials", _migration_002_principal_credentials),
    (3, "domain_workspace_ownership", _migration_003_domain_workspace_ownership),
    (4, "workspace_capability_grants", _migration_004_workspace_capability_grants),
    (5, "resource_authorship_registry", _migration_005_resource_authorship),
    (6, "workspace_enrollment", _migration_006_workspace_enrollment),
    (7, "workspace_query_indexes", _migration_007_workspace_query_indexes),
    (8, "active_human_owner_guard", _migration_008_active_human_owner_guard),
    (9, "active_human_owner_kind_guard", _migration_009_active_human_owner_kind_guard),
    (10, "active_human_owner_membership_identity_guard", _migration_010_active_human_owner_membership_identity_guard),
    (11, "active_human_owner_revocation_guard", _migration_011_active_human_owner_revocation_guard),
    (12, "active_human_owner_delete_guard", _migration_012_active_human_owner_delete_guard),
)


def _validate_trigger_postcondition(
    connection: sqlite3.Connection, migration_version: int, trigger_name: str
) -> None:
    """Reject same-name triggers whose SQL no longer enforces the migration guard."""
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = ?",
        (trigger_name,),
    ).fetchone()
    sql = " ".join((row["sql"] or "").lower().split()) if row else ""
    if trigger_name.startswith("validate_memory_items_source_chunk_"):
        required = (
            "before ", " on memory_items ", "document_chunks",
            "new.source_chunk_id", "new.workspace_id", "raise(abort",
        )
    elif trigger_name.startswith("validate_"):
        required = (
            "before ",
            "new.workspace_id",
            "raise(abort",
        )
        if trigger_name.endswith("_workspace"):
            required += ("parent_row.workspace_id = new.workspace_id",)
        else:
            required += ("workspaces where id = new.workspace_id",)
    elif trigger_name.startswith("immutable_"):
        required = (
            "before update", "new.workspace_id", "old.workspace_id", "raise(abort",
        )
    elif trigger_name == "workspaces_no_delete":
        required = ("before delete on workspaces", "raise(abort")
    elif trigger_name == "workspaces_id_immutable":
        required = (
            "before update of id on workspaces", "new.id", "old.id", "raise(abort",
        )
    elif trigger_name.startswith("resource_authorship_actor_valid_"):
        operation = (
            "update of actor_kind, actor_id"
            if trigger_name.endswith("_update")
            else "insert"
        )
        required = (
            f"before {operation} on resource_authorship",
            "new.actor_kind = 'human'",
            "not exists ( select 1 from principals where id = new.actor_id )",
            "new.actor_kind = 'service'",
            "not exists ( select 1 from service_identities where id = new.actor_id )",
            "raise(abort",
        )
    elif trigger_name == "resource_authorship_identity_immutable":
        required = (
            "before update on resource_authorship", "new.resource_type",
            "old.resource_type", "new.resource_id", "old.resource_id",
            "new.workspace_id", "old.workspace_id", "new.actor_id",
            "old.actor_id", "raise(abort",
        )
    elif trigger_name == "workspace_memberships_keep_owner_on_delete":
        required = (
            "before delete on workspace_memberships",
            "old.role = 'owner'",
            "old.status = 'active'",
            "from workspace_memberships as membership",
            "join principals as principal",
            "principal.id = membership.principal_id",
            "membership.id != old.id",
            "membership.role = 'owner'",
            "membership.status = 'active'",
            "principal.status = 'active'",
            "principal.kind = 'human'",
            "raise(abort",
        )
    elif trigger_name == "workspace_memberships_keep_owner_on_update":
        required = (
            "before update of role, status, workspace_id on workspace_memberships",
            "old.role = 'owner'",
            "old.status = 'active'",
            "from workspace_memberships as membership",
            "join principals as principal",
            "principal.id = membership.principal_id",
            "membership.id != old.id",
            "membership.role = 'owner'",
            "membership.status = 'active'",
            "principal.status = 'active'",
            "principal.kind = 'human'",
            "new.role != 'owner'",
            "new.status != 'active'",
            "new.workspace_id != old.workspace_id",
            "raise(abort",
        )
    elif trigger_name == "principals_keep_active_human_owner_kind":
        required = (
            "before update of kind on principals", "old.kind = 'human'",
            "old.status = 'active'", "new.kind != 'human'",
            "from workspace_memberships as target", "target.principal_id = old.id",
            "target.role = 'owner'", "target.status = 'active'",
            "from workspace_memberships as membership", "join principals as principal",
            "principal.id = membership.principal_id",
            "membership.workspace_id = target.workspace_id",
            "membership.principal_id != old.id", "membership.role = 'owner'",
            "membership.status = 'active'", "principal.status = 'active'",
            "principal.kind = 'human'", "raise(abort",
        )
    elif trigger_name == "workspace_memberships_keep_human_owner_identity":
        required = (
            "before update of principal_id on workspace_memberships",
            "old.role = 'owner'", "old.status = 'active'",
            "new.principal_id != old.principal_id",
            "from workspace_memberships as membership", "join principals as principal",
            "principal.id = membership.principal_id",
            "membership.workspace_id = old.workspace_id", "membership.id != old.id",
            "membership.role = 'owner'", "membership.status = 'active'",
            "principal.status = 'active'", "principal.kind = 'human'", "raise(abort",
        )
    elif trigger_name == "principals_keep_active_workspace_owner_on_delete":
        required = (
            "before delete on principals",
            "old.kind = 'human'",
            "old.status = 'active'",
            "from workspace_memberships as target",
            "target.principal_id = old.id",
            "target.role = 'owner'",
            "target.status = 'active'",
            "from workspace_memberships as membership",
            "join principals as principal",
            "principal.id = membership.principal_id",
            "membership.workspace_id = target.workspace_id",
            "membership.principal_id != old.id",
            "membership.role = 'owner'",
            "membership.status = 'active'",
            "principal.status = 'active'",
            "principal.kind = 'human'",
            "raise(abort",
        )
    elif trigger_name == "principals_keep_active_workspace_owner":
        required = (
            "before update of status on principals",
            "old.kind = 'human'",
            "old.status = 'active'",
            "from workspace_memberships as target",
            "target.principal_id = old.id",
            "target.role = 'owner'",
            "target.status = 'active'",
            "from workspace_memberships as membership",
            "join principals as principal",
            "principal.id = membership.principal_id",
            "membership.workspace_id = target.workspace_id",
            "membership.principal_id != old.id",
            "membership.role = 'owner'",
            "membership.status = 'active'",
            "principal.status = 'active'",
            "principal.kind = 'human'",
            "raise(abort",
        )
        status_guard_valid = (
            "new.status = 'suspended'" in sql or "new.status != 'active'" in sql
        ) if migration_version == 8 else "new.status != 'active'" in sql
        if not status_guard_valid:
            raise RuntimeError(
                f"Schema migration {migration_version} postcondition failed: "
                f"invalid trigger {trigger_name}"
            )
    else:
        return
    if not sql or any(fragment not in sql for fragment in required):
        raise RuntimeError(
            f"Schema migration {migration_version} postcondition failed: "
            f"invalid trigger {trigger_name}"
        )


def _validate_applied_migration_postconditions(
    connection: sqlite3.Connection,
    applied_migrations: dict[int, str],
    *,
    skip_versions: frozenset[int] = frozenset(),
) -> None:
    """Reject durable markers whose required schema effects are missing."""
    if 3 not in skip_versions and applied_migrations.get(3) == "domain_workspace_ownership":
        required_objects = [
            ("index", f"idx_{table}_workspace_id")
            for table in _WORKSPACE_OWNERSHIP_TABLES
        ]
        required_objects.extend(
            (kind, f"{prefix}_{table}_{suffix}")
            for table in _WORKSPACE_OWNERSHIP_TABLES
            for kind, prefix, suffix in (
                ("trigger", "validate", "workspace_insert"),
                ("trigger", "validate", "workspace_update"),
                ("trigger", "immutable", "workspace_id"),
            )
        )
        workspace_relationships = (
            ("knowledge_revisions", "record_id", "knowledge"),
            ("knowledge_conflicts", "record_a_id", "knowledge"),
            ("knowledge_conflicts", "record_b_id", "knowledge"),
            ("evidence_assessments", "knowledge_id", "knowledge"),
            ("document_chunks", "document_id", "documents"),
            ("document_sources", "document_id", "documents"),
            ("memory_proposals", "source_document_id", "documents"),
            ("memory_proposals", "source_chunk_id", "document_chunks"),
            ("memory_items", "proposal_id", "memory_proposals"),
            ("memory_items", "source_document_id", "documents"),
            ("memory_events", "proposal_id", "memory_proposals"),
            ("memory_events", "memory_id", "memory_items"),
            ("agent_events", "run_id", "agent_runs"),
            ("claims", "knowledge_id", "knowledge"),
            ("claim_relations", "source_claim_id", "claims"),
            ("claim_relations", "target_claim_id", "claims"),
            ("claim_assessments", "claim_id", "claims"),
        )
        required_objects.extend(
            (
                "trigger",
                f"validate_{child}_{child_key}_{suffix}_workspace",
            )
            for child, child_key, _parent in workspace_relationships
            for suffix in ("insert", "update")
        )
        required_objects.extend(
            (
                "trigger",
                f"validate_memory_items_source_chunk_{suffix}_workspace",
            )
            for suffix in ("insert", "update")
        )
        required_objects.extend(
            (
                ("index", "idx_document_chunks_workspace_document"),
                ("trigger", "workspaces_no_delete"),
                ("trigger", "workspaces_id_immutable"),
            )
        )
        for table in _WORKSPACE_OWNERSHIP_TABLES:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table,),
            ).fetchone()
            if exists is None:
                raise RuntimeError(
                    f"Schema migration 3 postcondition failed: missing table {table}"
                )
            columns = {
                row["name"]
                for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            if "workspace_id" not in columns:
                raise RuntimeError(
                    f"Schema migration 3 postcondition failed: "
                    f"{table}.workspace_id is missing"
                )
        for object_type, object_name in required_objects:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = ? AND name = ?",
                (object_type, object_name),
            ).fetchone()
            if exists is None:
                raise RuntimeError(
                    "Schema migration 3 postcondition failed: "
                    f"missing {object_type} {object_name}"
                )
            if object_type == "trigger":
                _validate_trigger_postcondition(connection, 3, object_name)
            if object_type == "index":
                expected_columns = (
                    ("workspace_id", "document_id", "ordinal")
                    if object_name == "idx_document_chunks_workspace_document"
                    else ("workspace_id",)
                )
                actual_columns = tuple(
                    row["name"]
                    for row in connection.execute(
                        f'PRAGMA index_info("{object_name}")'
                    )
                )
                if actual_columns != expected_columns:
                    raise RuntimeError(
                        "Schema migration 3 postcondition failed: "
                        f"invalid index {object_name} columns"
                    )

    if applied_migrations.get(5) == "resource_authorship_registry":
        authorship_objects = (
            ("table", "resource_authorship"),
            ("index", "idx_resource_authorship_scope"),
            ("trigger", "resource_authorship_actor_valid_insert"),
            ("trigger", "resource_authorship_actor_valid_update"),
            ("trigger", "resource_authorship_identity_immutable"),
        )
        for object_type, object_name in authorship_objects:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = ? AND name = ?",
                (object_type, object_name),
            ).fetchone()
            if exists is None:
                raise RuntimeError(
                    "Schema migration 5 postcondition failed: "
                    f"missing {object_type} {object_name}"
                )
            if object_type == "trigger":
                _validate_trigger_postcondition(connection, 5, object_name)
            if object_type == "index":
                index_row = connection.execute(
                    "SELECT tbl_name FROM sqlite_master "
                    "WHERE type = 'index' AND name = ?",
                    (object_name,),
                ).fetchone()
                index_list_row = next(
                    (
                        row
                        for row in connection.execute(
                            'PRAGMA index_list("resource_authorship")'
                        )
                        if row["name"] == object_name
                    ),
                    None,
                )
                index_columns = tuple(
                    (row["name"], row["desc"], row["coll"])
                    for row in connection.execute(
                        f'PRAGMA index_xinfo("{object_name}")'
                    )
                    if row["key"]
                )
                if (
                    index_row is None
                    or index_row["tbl_name"] != "resource_authorship"
                    or index_list_row is None
                    or index_list_row["unique"] != 0
                    or index_list_row["partial"] != 0
                    or index_columns
                    != (
                        ("workspace_id", 0, "BINARY"),
                        ("actor_kind", 0, "BINARY"),
                        ("actor_id", 0, "BINARY"),
                        ("visibility", 0, "BINARY"),
                    )
                ):
                    raise RuntimeError(
                        "Schema migration 5 postcondition failed: "
                        f"invalid index {object_name}"
                    )

    if applied_migrations.get(9) == "active_human_owner_kind_guard":
        trigger_name = "principals_keep_active_human_owner_kind"
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone()
        if exists is None:
            raise RuntimeError(
                "Schema migration 9 postcondition failed: "
                f"missing trigger {trigger_name}"
            )
        _validate_trigger_postcondition(connection, 9, trigger_name)

    if applied_migrations.get(10) == "active_human_owner_membership_identity_guard":
        trigger_name = "workspace_memberships_keep_human_owner_identity"
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone()
        if exists is None:
            raise RuntimeError(
                "Schema migration 10 postcondition failed: "
                f"missing trigger {trigger_name}"
            )
        _validate_trigger_postcondition(connection, 10, trigger_name)

    if applied_migrations.get(11) == "active_human_owner_revocation_guard":
        trigger_name = "principals_keep_active_workspace_owner"
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone()
        if exists is None:
            raise RuntimeError(
                "Schema migration 11 postcondition failed: "
                f"missing trigger {trigger_name}"
            )
        _validate_trigger_postcondition(connection, 11, trigger_name)

    if applied_migrations.get(12) == "active_human_owner_delete_guard":
        trigger_name = "principals_keep_active_workspace_owner_on_delete"
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ?",
            (trigger_name,),
        ).fetchone()
        if exists is None:
            raise RuntimeError(
                "Schema migration 12 postcondition failed: "
                f"missing trigger {trigger_name}"
            )
        _validate_trigger_postcondition(connection, 12, trigger_name)

    if applied_migrations.get(8) == "active_human_owner_guard":
        owner_guard_triggers = (
            "workspace_memberships_keep_owner_on_delete",
            "workspace_memberships_keep_owner_on_update",
            "principals_keep_active_workspace_owner",
        )
        for trigger_name in owner_guard_triggers:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = ?",
                (trigger_name,),
            ).fetchone()
            if exists is None:
                raise RuntimeError(
                    "Schema migration 8 postcondition failed: "
                    f"missing trigger {trigger_name}"
                )
            _validate_trigger_postcondition(connection, 8, trigger_name)


def _validate_schema_migration_ledger(
    connection: sqlite3.Connection,
    *,
    skip_postcondition_versions: frozenset[int] = frozenset(),
) -> None:
    """Reject ambiguous or unsupported migration history before changing the schema."""
    expected_names = {version: name for version, name, _ in _MIGRATIONS}
    ledger_object = connection.execute(
        "SELECT type FROM sqlite_master WHERE name = 'schema_migrations'"
    ).fetchone()
    if ledger_object is None or ledger_object[0] != "table":
        raise RuntimeError("Malformed schema migration ledger")
    try:
        rows = connection.execute(
            """SELECT version, name, applied_at,
                      typeof(version), typeof(name), typeof(applied_at)
               FROM schema_migrations"""
        ).fetchall()
    except sqlite3.DatabaseError as exc:
        raise RuntimeError("Malformed schema migration ledger") from exc

    seen_versions: dict[int, str] = {}
    for row in rows:
        version, name, applied_at, version_type, name_type, timestamp_type = row
        if version_type != "integer":
            raise RuntimeError("Non-integer schema migration version")
        version = int(version)
        if version in seen_versions:
            raise RuntimeError(f"Duplicate schema migration version {version}")
        if version not in expected_names:
            raise RuntimeError(f"Unknown schema migration version {version}")
        if name_type != "text" or name != expected_names[version]:
            raise RuntimeError(f"Schema migration {version} name mismatch")
        if timestamp_type != "text" or not applied_at:
            raise RuntimeError(
                f"Invalid schema migration timestamp for version {version}"
            )
        seen_versions[version] = name
        try:
            parsed_timestamp = datetime.fromisoformat(applied_at)
            if parsed_timestamp.tzinfo is None or parsed_timestamp.utcoffset() is None:
                raise ValueError("schema migration timestamp must include a UTC offset")
        except ValueError as exc:
            raise RuntimeError(
                f"Invalid schema migration timestamp for version {version}"
            ) from exc

    # Gaps are intentionally permitted: migration 3 can be deferred until all
    # domain stores exist while independent later migrations are applied.
    _validate_applied_migration_postconditions(
        connection, seen_versions, skip_versions=skip_postcondition_versions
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
    _validate_schema_migration_ledger(connection)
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
            applied_now = migration(connection)
            if applied_now is False:
                connection.rollback()
                continue
            connection.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, datetime.now(UTC).isoformat()),
            )
            # Validate the newly claimed migration inside the same transaction.
            # Otherwise a broken postcondition is committed and only rejected on
            # the next startup, after the migration's DDL is already durable.
            _validate_schema_migration_ledger(connection)
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise RuntimeError(
                    f"Schema migration {version} produced foreign-key violations"
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    # Report only the highest contiguous migration version. Independent later
    # migrations may be applied while an earlier domain-dependent migration waits.
    current_version = 0
    for version, name, _ in _MIGRATIONS:
        applied = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = ?", (version,)
        ).fetchone()
        if applied is None or applied["name"] != name:
            break
        current_version = version
    _migration_007_workspace_query_indexes(connection)
    return current_version
