"""Fault-injection coverage for failures after the migration ledger write."""

from __future__ import annotations

import sqlite3

_INDEXES = (
    "idx_memory_proposals_workspace_status_created",
    "idx_memory_items_workspace_status_updated",
    "idx_memory_events_workspace_time",
)


def _domain_table_snapshot(connection):
    tables = connection.execute(
        """SELECT name FROM sqlite_master
           WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
             AND name != 'schema_migrations'
           ORDER BY name"""
    ).fetchall()
    snapshot = {}
    for (table_name,) in tables:
        quoted_name = '"' + table_name.replace('"', '""') + '"'
        rows = connection.execute(f"SELECT * FROM {quoted_name}").fetchall()
        snapshot[table_name] = tuple(
            sorted((tuple(row) for row in rows), key=repr)
        )
    return snapshot


def _workspace_query_indexes(connection):
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        )
        if row[0] in _INDEXES
    }


def test_migration_rolls_back_ledger_and_ddl_when_post_write_validation_fails(
    tmp_path,
):
    import humanity_os.app as app_module
    import humanity_os.schema as schema_module

    database = tmp_path / "workspace-migration-post-validation.sqlite3"
    app_module.create_app(str(database))

    # Recreate a pending migration while preserving the populated domain state.
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")
        for index_name in _INDEXES:
            connection.execute(f'DROP INDEX IF EXISTS "{index_name}"')
        domain_before = _domain_table_snapshot(connection)

    # The migration creates its indexes and writes its ledger marker before
    # running PRAGMA foreign_key_check. Denying that validation step simulates
    # a failure at the final pre-commit boundary.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        denied_pragmas = []

        def deny_post_write_validation(
            action, first_argument, second_argument, database_name, source
        ):
            if (
                action == sqlite3.SQLITE_PRAGMA
                and (first_argument or "").lower() == "foreign_key_check"
            ):
                denied_pragmas.append(first_argument)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(deny_post_write_validation)
        try:
            try:
                schema_module.run_schema_migrations(connection)
            except sqlite3.DatabaseError as exc:
                assert "not authorized" in str(exc).lower()
            else:
                raise AssertionError(
                    "the injected post-write validation fault was not triggered"
                )
        finally:
            connection.set_authorizer(None)

        assert denied_pragmas == ["foreign_key_check"]

    # A fresh connection must observe the complete pre-migration state: neither
    # DDL nor the already-inserted ledger marker may have escaped the rollback.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 7"
        ).fetchone() is None
        assert _workspace_query_indexes(connection) == set()
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        # Restart/retry on a clean connection must complete and remain idempotent.
        latest_version = schema_module._MIGRATIONS[-1][0]
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert _workspace_query_indexes(connection) == set(_INDEXES)
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 7"
        ).fetchone()[0] == "workspace_query_indexes"
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_migration_rolls_back_when_post_write_foreign_key_check_finds_violation(
    tmp_path, monkeypatch
):
    import humanity_os.app as app_module
    import humanity_os.schema as schema_module

    database = tmp_path / "workspace-migration-post-validation-violation.sqlite3"
    app_module.create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")
        for index_name in _INDEXES:
            connection.execute(f'DROP INDEX IF EXISTS "{index_name}"')
        domain_before = _domain_table_snapshot(connection)

    original_migrations = schema_module._MIGRATIONS

    def migration_with_deferred_foreign_key_violation(connection):
        original_migration = next(
            migration
            for version, _name, migration in original_migrations
            if version == 7
        )
        original_migration(connection)
        # A deferred violation survives DML and is discovered by the explicit
        # post-write foreign_key_check before the migration transaction commits.
        connection.execute("PRAGMA defer_foreign_keys = ON")
        connection.execute(
            "CREATE TABLE migration_fault_parent (id INTEGER PRIMARY KEY)"
        )
        connection.execute(
            "CREATE TABLE migration_fault_child "
            "(parent_id INTEGER REFERENCES migration_fault_parent(id))"
        )
        connection.execute("INSERT INTO migration_fault_child VALUES (999)")

    monkeypatch.setattr(
        schema_module,
        "_MIGRATIONS",
        tuple(
            (
                version,
                name,
                migration_with_deferred_foreign_key_violation
                if version == 7
                else migration,
            )
            for version, name, migration in original_migrations
        ),
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        try:
            schema_module.run_schema_migrations(connection)
        except RuntimeError as exc:
            assert "foreign-key violations" in str(exc)
        else:
            raise AssertionError(
                "the injected deferred foreign-key violation was not detected"
            )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 7"
        ).fetchone() is None
        assert _workspace_query_indexes(connection) == set()
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE name LIKE 'migration_fault_%'"
        ).fetchall() == []
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    # Restore the real migration callback, then prove restart/retry is safe.
    monkeypatch.setattr(schema_module, "_MIGRATIONS", original_migrations)
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        latest_version = schema_module._MIGRATIONS[-1][0]
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert _workspace_query_indexes(connection) == set(_INDEXES)
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 7"
        ).fetchone()[0] == "workspace_query_indexes"
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_migration_rolls_back_partial_index_ddl_when_later_index_creation_fails(
    tmp_path,
):
    import humanity_os.app as app_module
    import humanity_os.schema as schema_module

    database = tmp_path / "workspace-migration-partial-index-ddl.sqlite3"
    app_module.create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version = 7")
        for index_name in _INDEXES:
            connection.execute(f'DROP INDEX IF EXISTS "{index_name}"')
        domain_before = _domain_table_snapshot(connection)

    # Fail after the first index has been created but before the remaining
    # migration DDL can complete. This exercises rollback of partially-applied
    # DDL rather than a failure at the final validation boundary.
    denied_index = _INDEXES[1]
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        denied_creates = []

        def deny_second_index(
            action, first_argument, second_argument, database_name, source
        ):
            if (
                action == sqlite3.SQLITE_CREATE_INDEX
                and first_argument == denied_index
            ):
                denied_creates.append((first_argument, second_argument))
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(deny_second_index)
        try:
            try:
                schema_module.run_schema_migrations(connection)
            except sqlite3.DatabaseError as exc:
                assert "not authorized" in str(exc).lower()
            else:
                raise AssertionError(
                    "the injected mid-migration index failure was not triggered"
                )
        finally:
            connection.set_authorizer(None)

        assert denied_creates == [(denied_index, "memory_items")]

    # A new connection must see neither the first index nor the migration
    # marker; all pre-existing domain rows must remain byte-for-byte equivalent.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 7"
        ).fetchone() is None
        assert _workspace_query_indexes(connection) == set()
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        latest_version = schema_module._MIGRATIONS[-1][0]
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert _workspace_query_indexes(connection) == set(_INDEXES)
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 7"
        ).fetchone()[0] == "workspace_query_indexes"
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



def test_owner_guard_migration_rolls_back_partial_trigger_ddl_and_retries(tmp_path):
    import humanity_os.app as app_module
    import humanity_os.schema as schema_module

    database = tmp_path / "workspace-owner-guard-partial-trigger.sqlite3"
    app_module.create_app(str(database))

    owner_guard_triggers = (
        "workspace_memberships_keep_owner_on_delete",
        "workspace_memberships_keep_owner_on_update",
        "principals_keep_active_workspace_owner",
    )
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.executemany(
            "DELETE FROM schema_migrations WHERE version = ?",
            ((8,), (9,), (10,), (11,), (12,)),
        )
        for trigger_name in owner_guard_triggers:
            connection.execute(f'DROP TRIGGER IF EXISTS "{trigger_name}"')
        domain_before = _domain_table_snapshot(connection)

    # Fail on the final trigger after migration 8 has replaced the first two.
    # The migration transaction must roll back all partial DDL and its ledger row.
    denied_trigger = owner_guard_triggers[-1]
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        denied_creates = []

        def deny_final_owner_trigger(
            action, first_argument, second_argument, database_name, source
        ):
            del second_argument, database_name, source
            if (
                action == sqlite3.SQLITE_CREATE_TRIGGER
                and first_argument == denied_trigger
            ):
                denied_creates.append(first_argument)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(deny_final_owner_trigger)
        try:
            try:
                schema_module.run_schema_migrations(connection)
            except sqlite3.DatabaseError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_AUTH
            else:
                raise AssertionError(
                    "the injected final owner-trigger failure was not triggered"
                )
        finally:
            connection.set_authorizer(None)

        assert denied_creates == [denied_trigger]

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 8"
        ).fetchone() is None
        assert connection.execute(
            """SELECT name FROM sqlite_master
               WHERE type = 'trigger' AND name IN (?, ?, ?)""",
            owner_guard_triggers,
        ).fetchall() == []
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        latest_version = schema_module._MIGRATIONS[-1][0]
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert {
            row[0]
            for row in connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'trigger' AND name IN (?, ?, ?)""",
                owner_guard_triggers,
            )
        } == set(owner_guard_triggers)
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 8"
        ).fetchone()[0] == "active_human_owner_guard"
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_owner_guard_migration_rolls_back_ledger_after_post_write_validation_failure(
    tmp_path,
):
    import humanity_os.app as app_module
    import humanity_os.schema as schema_module

    database = tmp_path / "workspace-owner-guard-post-validation.sqlite3"
    app_module.create_app(str(database))
    owner_guard_triggers = (
        "workspace_memberships_keep_owner_on_delete",
        "workspace_memberships_keep_owner_on_update",
        "principals_keep_active_workspace_owner",
    )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.executemany(
            "DELETE FROM schema_migrations WHERE version = ?",
            ((8,), (9,), (10,), (11,), (12,)),
        )
        for trigger_name in owner_guard_triggers:
            connection.execute(f'DROP TRIGGER IF EXISTS "{trigger_name}"')
        domain_before = _domain_table_snapshot(connection)

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        denied_pragmas = []

        def deny_post_write_validation(
            action, first_argument, second_argument, database_name, source
        ):
            if (
                action == sqlite3.SQLITE_PRAGMA
                and (first_argument or "").lower() == "foreign_key_check"
            ):
                denied_pragmas.append(first_argument)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(deny_post_write_validation)
        try:
            try:
                schema_module.run_schema_migrations(connection)
            except sqlite3.DatabaseError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_AUTH
            else:
                raise AssertionError(
                    "the injected post-write validation fault was not triggered"
                )
        finally:
            connection.set_authorizer(None)

        assert denied_pragmas == ["foreign_key_check"]

    # Reopen the database: the version-8 ledger write and every trigger created
    # by that migration must have rolled back together.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 8"
        ).fetchone() is None
        assert connection.execute(
            """SELECT name FROM sqlite_master
               WHERE type = 'trigger' AND name IN (?, ?, ?)""",
            owner_guard_triggers,
        ).fetchall() == []
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    # A separate restart/retry must install the full owner guard and stay
    # idempotent without changing any pre-existing domain rows.
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        latest_version = schema_module._MIGRATIONS[-1][0]
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert schema_module.run_schema_migrations(connection) == latest_version
        assert {
            row[0]
            for row in connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'trigger' AND name IN (?, ?, ?)""",
                owner_guard_triggers,
            )
        } == set(owner_guard_triggers)
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 8"
        ).fetchone()[0] == "active_human_owner_guard"
        assert _domain_table_snapshot(connection) == domain_before
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
