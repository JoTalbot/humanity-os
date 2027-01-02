import sqlite3

import pytest

import humanity_os.schema as schema_module
from humanity_os.app import create_app
from humanity_os.store import KnowledgeStore


@pytest.mark.parametrize(
    ("corruption", "message"),
    [
        ("unknown_version", "(?i)unknown schema migration version"),
        ("duplicate_version", "(?i)duplicate schema migration version"),
        ("non_integer_version", "(?i)non-integer schema migration version"),
        ("fractional_version", "(?i)non-integer schema migration version"),
        ("blob_version", "(?i)non-integer schema migration version"),
        ("name_mismatch", "(?i)schema migration 1 name mismatch"),
        ("non_text_name", "(?i)schema migration 1 name mismatch"),
        ("invalid_timestamp", "(?i)invalid schema migration timestamp"),
        ("missing_timestamp", "(?i)invalid schema migration timestamp"),
        ("non_text_timestamp", "(?i)invalid schema migration timestamp"),
        ("timezone_less_timestamp", "(?i)invalid schema migration timestamp"),
    ],
)
def test_migration_runner_rejects_corrupt_ledger_before_applying_pending_steps(
    tmp_path, corruption, message
):
    database = tmp_path / f"corrupt-migration-ledger-{corruption}.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT version, name, applied_at FROM schema_migrations "
            "WHERE version != 7 ORDER BY version"
        ).fetchall()
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")
        for index_name in (
            "idx_memory_proposals_workspace_status_created",
            "idx_memory_items_workspace_status_updated",
            "idx_memory_events_workspace_time",
        ):
            connection.execute(f'DROP INDEX IF EXISTS "{index_name}"')

        # Use a deliberately unconstrained ledger to model on-disk corruption.
        connection.execute("DROP TABLE schema_migrations")
        connection.execute(
            "CREATE TABLE schema_migrations(version, name, applied_at)"
        )
        corrupted = list(rows)
        if corruption == "unknown_version":
            corrupted.append((999, "future_schema", "2027-01-01T00:00:00+00:00"))
        elif corruption == "duplicate_version":
            corrupted.append(rows[0])
        elif corruption == "non_integer_version":
            corrupted[0] = ("not-an-integer", corrupted[0][1], corrupted[0][2])
        elif corruption == "fractional_version":
            corrupted[0] = (1.5, corrupted[0][1], corrupted[0][2])
        elif corruption == "blob_version":
            corrupted[0] = (sqlite3.Binary(b"1"), corrupted[0][1], corrupted[0][2])
        elif corruption == "name_mismatch":
            corrupted[0] = (corrupted[0][0], "unexpected_migration", corrupted[0][2])
        elif corruption == "non_text_name":
            corrupted[0] = (corrupted[0][0], b"workspace_identity", corrupted[0][2])
        elif corruption == "invalid_timestamp":
            corrupted[0] = (corrupted[0][0], corrupted[0][1], "not-a-timestamp")
        elif corruption == "missing_timestamp":
            corrupted[0] = (corrupted[0][0], corrupted[0][1], None)
        elif corruption == "non_text_timestamp":
            corrupted[0] = (corrupted[0][0], corrupted[0][1], b"2027-01-01T00:00:00+00:00")
        elif corruption == "timezone_less_timestamp":
            corrupted[0] = (corrupted[0][0], corrupted[0][1], "2027-01-01T00:00:00")
        connection.executemany(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            corrupted,
        )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(RuntimeError, match=message):
            schema_module.run_schema_migrations(connection)

    # The pending migration and its marker must remain untouched on ledger failure.
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 7"
        ).fetchone() is None
        remaining_indexes = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        assert not {
            "idx_memory_proposals_workspace_status_created",
            "idx_memory_items_workspace_status_updated",
            "idx_memory_events_workspace_time",
        } & remaining_indexes


@pytest.mark.parametrize(
    ("index_name", "table_name", "corruption", "actual_table"),
    [
        (
            "idx_memory_proposals_workspace_status_created",
            "memory_proposals",
            "missing",
            None,
        ),
        (
            "idx_memory_items_workspace_status_updated",
            "memory_items",
            "missing",
            None,
        ),
        (
            "idx_memory_events_workspace_time",
            "memory_events",
            "missing",
            None,
        ),
        (
            "idx_memory_proposals_workspace_status_created",
            "memory_proposals",
            "wrong_columns",
            "memory_proposals",
        ),
        (
            "idx_memory_items_workspace_status_updated",
            "memory_items",
            "wrong_columns",
            "memory_items",
        ),
        (
            "idx_memory_events_workspace_time",
            "memory_events",
            "wrong_columns",
            "memory_events",
        ),
        (
            "idx_memory_proposals_workspace_status_created",
            "memory_proposals",
            "wrong_table",
            "memory_items",
        ),
        (
            "idx_memory_items_workspace_status_updated",
            "memory_items",
            "wrong_table",
            "memory_proposals",
        ),
        (
            "idx_memory_events_workspace_time",
            "memory_events",
            "wrong_table",
            "memory_items",
        ),
        (
            "idx_memory_proposals_workspace_status_created",
            "memory_proposals",
            "wrong_direction",            "memory_proposals",
        ),
        (
            "idx_memory_items_workspace_status_updated",
            "memory_items",
            "wrong_direction",
            "memory_items",
        ),
        (
            "idx_memory_events_workspace_time",
            "memory_events",
            "wrong_direction",
            "memory_events",
        ),
        (
            "idx_memory_proposals_workspace_status_created",
            "memory_proposals",
            "partial",
            "memory_proposals",
        ),
        (
            "idx_memory_items_workspace_status_updated",
            "memory_items",
            "partial",
            "memory_items",
        ),
        (
            "idx_memory_events_workspace_time",
            "memory_events",
            "partial",
            "memory_events",
        ),
        (
            "idx_memory_proposals_workspace_status_created",
            "memory_proposals",
            "wrong_collation",
            "memory_proposals",
        ),
        (
            "idx_memory_items_workspace_status_updated",
            "memory_items",
            "wrong_collation",
            "memory_items",
        ),
        (
            "idx_memory_events_workspace_time",
            "memory_events",
            "wrong_collation",
            "memory_events",
        ),
        (
            "idx_memory_proposals_workspace_status_created",
            "memory_proposals",
            "unique",
            "memory_proposals",
        ),
        (
            "idx_memory_items_workspace_status_updated",
            "memory_items",
            "unique",
            "memory_items",
        ),
        (
            "idx_memory_events_workspace_time",
            "memory_events",
            "unique",
            "memory_events",
        ),
    ],
)
def test_migration_runner_rejects_invalid_applied_query_indexes(
    tmp_path, index_name, table_name, corruption, actual_table
):
    database = tmp_path / f"invalid-applied-index-{index_name}-{corruption}.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(f'DROP INDEX "{index_name}"')
        if corruption == "wrong_columns" or corruption == "wrong_table":
            connection.execute(
                f'CREATE INDEX "{index_name}" ON "{actual_table}" (id)'
            )
        elif corruption in {"wrong_direction", "partial", "wrong_collation", "unique"}:
            index_columns = {
                "idx_memory_proposals_workspace_status_created":
                    "workspace_id, status, created_at DESC, id DESC",
                "idx_memory_items_workspace_status_updated":
                    "workspace_id, status, updated_at DESC, id DESC",
                "idx_memory_events_workspace_time":
                    "workspace_id, occurred_at DESC, id DESC",
            }[index_name]
            if corruption == "wrong_direction":
                index_columns = index_columns.replace(" DESC", "")
            elif corruption == "wrong_collation":
                index_columns = index_columns.replace(
                    "status,", "status COLLATE NOCASE,"
                ).replace("occurred_at DESC", "occurred_at COLLATE NOCASE DESC")
            if corruption == "partial":
                connection.execute(
                    f'CREATE INDEX "{index_name}" ON "{actual_table}" '
                    f'({index_columns}) WHERE id != \'\''
                )
            elif corruption == "unique":
                connection.execute(
                    f'CREATE UNIQUE INDEX "{index_name}" ON "{actual_table}" '
                    f'({index_columns})'
                )
            else:
                connection.execute(
                    f'CREATE INDEX "{index_name}" ON "{actual_table}" ({index_columns})'
                )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(
            RuntimeError, match="(?i)schema migration 7 postcondition failed"
        ):
            schema_module.run_schema_migrations(connection)



def test_domain_store_can_initialize_before_auth_store(tmp_path):
    from humanity_os.auth import AuthStore
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "domain-before-auth.sqlite3"

    # KnowledgeStore creates the shared migration ledger after its domain
    # schema commits. Migration 3 must remain deferred until AuthStore creates
    # auth_audit_events, the final table in the workspace-ownership catalog.
    KnowledgeStore(database)
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'auth_sessions'"
        ).fetchone() is None
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 1"
        ).fetchone() is not None
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 3"
        ).fetchone() is None

    # AuthStore creates its authentication tables, but the other independent
    # domain stores have not initialized yet, so migration 3 must still be deferred.
    AuthStore(database)
    with sqlite3.connect(database) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(auth_sessions)")
        }
        assert "principal_id" in columns
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 1"
        ).fetchone() is not None
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 3"
        ).fetchone() is None

    # Application startup initializes the complete store catalog, then applies
    # the deferred ownership migration and validates the resulting foreign keys.
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 3"
        ).fetchone() is not None
        assert connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall() == []




def test_auth_store_can_initialize_before_domain_stores(tmp_path):
    from humanity_os.auth import AuthStore

    database = tmp_path / "auth-before-domain.sqlite3"

    # AuthStore can install identity and credential migrations on its own, but
    # ownership backfill must remain pending until every domain store exists.
    AuthStore(database)
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 1"
        ).fetchone() is not None
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 2"
        ).fetchone() is not None
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 3"
        ).fetchone() is None
        session_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(auth_sessions)")
        }
        assert "principal_id" in session_columns

    # Once application startup has initialized the complete catalog, migration
    # 3 must apply exactly once and leave all declared foreign keys valid.
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 3"
        ).fetchone() is not None
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



def test_backup_verification_rejects_damaged_applied_migration_postcondition(tmp_path):
    database = tmp_path / "damaged-migration-postcondition.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            "DROP INDEX idx_memory_proposals_workspace_status_created"
        )

    # A valid SQLite file is not a valid backup when its durable migration
    # ledger claims an index that is absent. Reject it before restore stages it.
    with pytest.raises(
        RuntimeError, match="(?i)schema migration 7 postcondition failed"
    ):
        KnowledgeStore.verify_backup(database)
