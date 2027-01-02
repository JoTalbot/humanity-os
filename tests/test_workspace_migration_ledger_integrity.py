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
        ("non_utc_timestamp", "(?i)invalid schema migration timestamp"),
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

    # KnowledgeStore initializes domain tables only; coordinated schema
    # migrations are intentionally deferred to the application startup boundary.
    KnowledgeStore(database)
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'auth_sessions'"
        ).fetchone() is None
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
        ).fetchone() is None

    # AuthStore can install identity primitives independently, but migration 3
    # must wait until every domain store has initialized its ownership table.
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


@pytest.mark.parametrize(
    ("corruption", "message"),
    [
        ("blob_version", "(?i)non-integer schema migration version"),
        ("timezone_less_timestamp", "(?i)invalid schema migration timestamp"),
    ],
)
def test_restore_rejects_corrupt_migration_ledger_before_safety_backup(
    tmp_path, corruption, message
):
    from humanity_os.models import KnowledgeRecord

    source_path = tmp_path / "corrupt-ledger-source.sqlite3"
    source_app = create_app(str(source_path))
    backup_path = tmp_path / "corrupt-ledger-backup.sqlite3"
    source_app.state.knowledge_store.backup(backup_path)

    with sqlite3.connect(backup_path) as connection:
        if corruption == "blob_version":
            rows = connection.execute(
                "SELECT version, name, applied_at FROM schema_migrations"
            ).fetchall()
            connection.execute("DROP TABLE schema_migrations")
            # SQLite INTEGER PRIMARY KEY aliases rowid and cannot store a BLOB;
            # rebuild an unconstrained ledger to model damaged on-disk metadata.
            connection.execute(
                "CREATE TABLE schema_migrations(version, name, applied_at)"
            )
            connection.executemany(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                rows,
            )
            connection.execute(
                "UPDATE schema_migrations SET version = ? WHERE version = 1",
                (sqlite3.Binary(b"1"),),
            )
        elif corruption == "timezone_less_timestamp":
            connection.execute(
                "UPDATE schema_migrations SET applied_at = ? WHERE version = 1",
                ("2027-01-01T00:00:00",),
            )
        else:
            connection.execute(
                "UPDATE schema_migrations SET applied_at = ? WHERE version = 1",
                ("2027-01-01T05:00:00+05:00",),
            )
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    target_path = tmp_path / "restore-ledger-target.sqlite3"
    target_app = create_app(str(target_path))
    sentinel = KnowledgeRecord(
        kind="observation",
        title="Keep active database unchanged",
        content="A corrupt backup must be rejected before restore side effects.",
    )
    target_app.state.knowledge_store.create(sentinel)
    safety_path = tmp_path / "restore-ledger-safety.sqlite3"

    target = KnowledgeStore(target_path)
    with pytest.raises(RuntimeError, match=message):
        target.restore(backup_path, safety_path)

    # Verification must happen before the safety snapshot and restore staging.
    assert not safety_path.exists()
    assert list(tmp_path.glob(f".{target_path.name}.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        rows = connection.execute("SELECT payload FROM knowledge").fetchall()
        assert len(rows) == 1
        assert sentinel.title in rows[0][0]
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



def test_restore_rejects_non_table_migration_ledger_before_safety_backup(tmp_path):
    from humanity_os.models import KnowledgeRecord

    source_path = tmp_path / "view-ledger-source.sqlite3"
    source_app = create_app(str(source_path))
    backup_path = tmp_path / "view-ledger-backup.sqlite3"
    source_app.state.knowledge_store.backup(backup_path)

    with sqlite3.connect(backup_path) as connection:
        connection.execute("DROP TABLE schema_migrations")
        connection.execute(
            """CREATE VIEW schema_migrations AS
               SELECT 1 AS version, 'identity_and_workspace_primitives' AS name,
                      '2027-01-01T00:00:00+00:00' AS applied_at"""
        )
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    target_path = tmp_path / "view-ledger-target.sqlite3"
    target_app = create_app(str(target_path))
    sentinel = KnowledgeRecord(
        kind="observation",
        title="Preserve target when ledger object is a view",
        content="A view cannot stand in for the durable migration ledger.",
    )
    target_app.state.knowledge_store.create(sentinel)
    safety_path = tmp_path / "view-ledger-safety.sqlite3"

    target = KnowledgeStore(target_path)
    with pytest.raises(RuntimeError, match="(?i)malformed schema migration ledger object"):
        target.restore(backup_path, safety_path)

    assert not safety_path.exists()
    assert list(tmp_path.glob(f".{target_path.name}.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        rows = connection.execute("SELECT payload FROM knowledge").fetchall()
        assert len(rows) == 1
        assert sentinel.title in rows[0][0]
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

def test_restore_rejects_case_variant_corrupt_migration_ledger_before_safety_backup(tmp_path):
    from humanity_os.models import KnowledgeRecord

    source_path = tmp_path / "case-variant-ledger-source.sqlite3"
    source_app = create_app(str(source_path))
    backup_path = tmp_path / "case-variant-ledger-backup.sqlite3"
    source_app.state.knowledge_store.backup(backup_path)

    with sqlite3.connect(backup_path) as connection:
        # SQLite identifiers are case-insensitive, but sqlite_master's name
        # comparison is case-sensitive unless NOCASE is requested explicitly.
        connection.execute(
            "CREATE TABLE ledger_case_variant AS "
            "SELECT version, name, applied_at FROM schema_migrations"
        )
        connection.execute("DROP TABLE schema_migrations")
        connection.execute(
            "ALTER TABLE ledger_case_variant RENAME TO SCHEMA_MIGRATIONS"
        )
        connection.execute(
            "UPDATE SCHEMA_MIGRATIONS SET applied_at = ? WHERE version = 1",
            ("2027-01-01T00:00:00",),
        )
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    target_path = tmp_path / "case-variant-ledger-target.sqlite3"
    target_app = create_app(str(target_path))
    sentinel = KnowledgeRecord(
        kind="observation",
        title="Preserve target on case-variant ledger corruption",
        content="A case-variant migration ledger must receive the same preflight.",
    )
    target_app.state.knowledge_store.create(sentinel)
    safety_path = tmp_path / "case-variant-ledger-safety.sqlite3"

    with pytest.raises(RuntimeError, match="(?i)invalid schema migration timestamp"):
        KnowledgeStore(target_path).restore(backup_path, safety_path)

    assert not safety_path.exists()
    assert list(tmp_path.glob(f".{target_path.name}.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        rows = connection.execute("SELECT payload FROM knowledge").fetchall()
        assert len(rows) == 1
        assert sentinel.title in rows[0][0]
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

def test_restore_rejects_case_variant_non_table_migration_ledger_before_safety_backup(tmp_path):
    from humanity_os.models import KnowledgeRecord

    source_path = tmp_path / "case-variant-view-ledger-source.sqlite3"
    source_app = create_app(str(source_path))
    backup_path = tmp_path / "case-variant-view-ledger-backup.sqlite3"
    source_app.state.knowledge_store.backup(backup_path)

    with sqlite3.connect(backup_path) as connection:
        connection.execute("DROP TABLE schema_migrations")
        connection.execute(
            """CREATE VIEW SCHEMA_MIGRATIONS AS
               SELECT 1 AS version,
                      'identity_and_workspace_primitives' AS name,
                      '2027-01-01T00:00:00+00:00' AS applied_at"""
        )
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    target_path = tmp_path / "case-variant-view-ledger-target.sqlite3"
    target_app = create_app(str(target_path))
    sentinel = KnowledgeRecord(
        kind="observation",
        title="Preserve target on case-variant non-table ledger",
        content="A case-variant view must not bypass migration-ledger preflight.",
    )
    target_app.state.knowledge_store.create(sentinel)
    safety_path = tmp_path / "case-variant-view-ledger-safety.sqlite3"

    with pytest.raises(RuntimeError, match="Malformed schema migration ledger object"):
        KnowledgeStore(target_path).restore(backup_path, safety_path)

    assert not safety_path.exists()
    assert list(tmp_path.glob(f".{target_path.name}.restore-*.sqlite3")) == []
    with sqlite3.connect(target_path) as connection:
        rows = connection.execute("SELECT payload FROM knowledge").fetchall()
        assert len(rows) == 1
        assert sentinel.title in rows[0][0]
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



@pytest.mark.parametrize(
    ("schema_sql", "insert_valid_row"),
    [
        (
            "CREATE TABLE schema_migrations (version INTEGER, name TEXT NOT NULL, applied_at TEXT NOT NULL)",
            True,
        ),
        (
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT NOT NULL)",
            True,
        ),
        (
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT)",
            True,
        ),
        (
            "CREATE TABLE schema_migrations (version NUMERIC PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)",
            False,
        ),
        (
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL, metadata TEXT)",
            False,
        ),
    ],
    ids=[
        "missing-version-primary-key",
        "nullable-name",
        "nullable-applied-at",
        "wrong-version-affinity",
        "unexpected-column",
    ],
)
def test_migration_runner_rejects_weakened_ledger_schema_without_side_effects(
    tmp_path, monkeypatch, schema_sql, insert_valid_row
):
    database = tmp_path / "weakened-migration-ledger-schema.sqlite3"
    migration_calls = []

    def pending_migration(connection):
        migration_calls.append("ran")
        connection.execute("CREATE TABLE migration_side_effect (id INTEGER)")

    monkeypatch.setattr(
        schema_module, "_MIGRATIONS", ((1, "known_migration", pending_migration),)
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute(schema_sql)
        if insert_valid_row:
            connection.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                (1, "known_migration", "2027-01-01T00:00:00+00:00"),
            )
        original_schema = [
            tuple(row)
            for row in connection.execute("PRAGMA table_info(schema_migrations)")
        ]
        original_rows = [
            tuple(row)
            for row in connection.execute("SELECT * FROM schema_migrations")
        ]

        with pytest.raises(
            RuntimeError, match="Malformed schema migration ledger schema"
        ):
            schema_module.run_schema_migrations(connection)

        assert migration_calls == []
        assert [
            tuple(row)
            for row in connection.execute("PRAGMA table_info(schema_migrations)")
        ] == original_schema
        assert [
            tuple(row)
            for row in connection.execute("SELECT * FROM schema_migrations")
        ] == original_rows
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'migration_side_effect'"
        ).fetchone() is None


def test_migration_runner_rejects_case_variant_view_as_ledger_object(tmp_path, monkeypatch):
    database = tmp_path / "migration-ledger-view.sqlite3"
    migration_calls = []

    def pending_migration(connection):
        migration_calls.append("ran")

    monkeypatch.setattr(
        schema_module, "_MIGRATIONS", ((1, "known_migration", pending_migration),)
    )

    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE migration_fixture (version INTEGER)")
        connection.execute(
            "CREATE VIEW SCHEMA_MIGRATIONS AS SELECT version FROM migration_fixture"
        )

        with pytest.raises(RuntimeError, match="Malformed schema migration ledger object"):
            schema_module.run_schema_migrations(connection)

        assert migration_calls == []
        assert connection.execute(
            "SELECT type FROM sqlite_master WHERE name = 'SCHEMA_MIGRATIONS'"
        ).fetchone()[0] == "view"
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE name = 'schema_migrations'"
        ).fetchone() is None


def test_migration_runner_rejects_trigger_attached_to_ledger_before_migration(
    tmp_path, monkeypatch
):
    database = tmp_path / "migration-ledger-trigger.sqlite3"
    migration_calls = []

    def pending_migration(connection):
        migration_calls.append("ran")
        connection.execute("CREATE TABLE migration_side_effect (id INTEGER)")

    monkeypatch.setattr(
        schema_module, "_MIGRATIONS", ((1, "known_migration", pending_migration),)
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute(
            """CREATE TABLE schema_migrations (
                   version INTEGER PRIMARY KEY,
                   name TEXT NOT NULL,
                   applied_at TEXT NOT NULL
               )"""
        )
        connection.execute(
            """CREATE TRIGGER rewrite_migration_ledger
               AFTER INSERT ON schema_migrations
               BEGIN
                   DELETE FROM schema_migrations WHERE version = NEW.version;
               END"""
        )

        with pytest.raises(
            RuntimeError, match="Malformed schema migration ledger schema"
        ):
            schema_module.run_schema_migrations(connection)

        assert migration_calls == []
        assert connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'rewrite_migration_ledger'"
        ).fetchone() is not None
        assert connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'migration_side_effect'"
        ).fetchone() is None
