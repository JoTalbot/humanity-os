import sqlite3

import pytest

import humanity_os.schema as schema_module
from humanity_os.app import create_app


@pytest.mark.parametrize(
    ("corruption", "message"),
    [
        ("unknown_version", "(?i)unknown schema migration version"),
        ("duplicate_version", "(?i)duplicate schema migration version"),
        ("non_integer_version", "(?i)non-integer schema migration version"),
        ("numeric_text_version", "(?i)non-integer schema migration version"),
        ("fractional_version", "(?i)non-integer schema migration version"),
        ("blob_version", "(?i)non-integer schema migration version"),
        ("name_mismatch", "(?i)schema migration 1 name mismatch"),
        ("non_text_name", "(?i)schema migration 1 name mismatch"),
        ("invalid_timestamp", "(?i)invalid schema migration timestamp"),
        ("missing_timestamp", "(?i)invalid schema migration timestamp"),
        ("non_text_timestamp", "(?i)invalid schema migration timestamp"),
        ("timezone_less_timestamp", "(?i)invalid schema migration timestamp"),
        ("ledger_view", "(?i)malformed schema migration ledger"),
        ("ledger_index", "(?i)malformed schema migration ledger"),
        ("ledger_missing_column", "(?i)malformed schema migration ledger"),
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
        if corruption == "ledger_missing_column":
            connection.execute("CREATE TABLE schema_migrations(version, name)")
        elif corruption == "ledger_view":
            connection.execute(
                "CREATE TABLE schema_migration_rows(version, name, applied_at)"
            )
            connection.execute(
                "CREATE VIEW schema_migrations AS "
                "SELECT version, name, applied_at FROM schema_migration_rows"
            )
        elif corruption == "ledger_index":
            connection.execute(
                "CREATE TABLE schema_migration_rows(version, name, applied_at)"
            )
            connection.execute(
                "CREATE INDEX schema_migrations ON schema_migration_rows(version)"
            )
        else:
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
        elif corruption == "numeric_text_version":
            corrupted[0] = (str(corrupted[0][0]), corrupted[0][1], corrupted[0][2])
        elif corruption == "fractional_version":
            corrupted[0] = (1.5, corrupted[0][1], corrupted[0][2])
        elif corruption == "blob_version":
            corrupted[0] = (sqlite3.Binary(b"1"), corrupted[0][1], corrupted[0][2])
        elif corruption == "name_mismatch":
            corrupted[0] = (corrupted[0][0], "unexpected_migration", corrupted[0][2])
        elif corruption == "non_text_name":
            corrupted[0] = (corrupted[0][0], sqlite3.Binary(b"workspace_identity"), corrupted[0][2])
        elif corruption == "invalid_timestamp":
            corrupted[0] = (corrupted[0][0], corrupted[0][1], "not-a-timestamp")
        elif corruption == "missing_timestamp":
            corrupted[0] = (corrupted[0][0], corrupted[0][1], None)
        elif corruption == "non_text_timestamp":
            corrupted[0] = (corrupted[0][0], corrupted[0][1], sqlite3.Binary(b"2027-01-01T00:00:00+00:00"))
        elif corruption == "timezone_less_timestamp":
            corrupted[0] = (corrupted[0][0], corrupted[0][1], "2027-01-01T00:00:00")
        target_ledger = (
            "schema_migration_rows"
            if corruption in {"ledger_view", "ledger_index"}
            else "schema_migrations"
        )
        if corruption == "ledger_missing_column":
            connection.executemany(
                f"INSERT INTO {target_ledger}(version, name) VALUES (?, ?)",
                [(version, name) for version, name, _ in corrupted],
            )
        else:
            connection.executemany(
                f"INSERT INTO {target_ledger}(version, name, applied_at) VALUES (?, ?, ?)",
                corrupted,
            )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        with pytest.raises(RuntimeError, match=message):
            schema_module.run_schema_migrations(connection)

    # The pending migration and its marker must remain untouched on ledger failure.
    with sqlite3.connect(database) as connection:
        ledger_table = (
            "schema_migration_rows"
            if corruption in {"ledger_view", "ledger_index"}
            else "schema_migrations"
        )
        assert connection.execute(
            f"SELECT 1 FROM {ledger_table} WHERE version = 7"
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
