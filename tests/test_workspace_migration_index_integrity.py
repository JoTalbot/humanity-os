"""Migration 3 must verify pre-existing workspace index definitions."""

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import run_schema_migrations


@pytest.mark.parametrize(
    ("malformed_name", "malformed_sql"),
    [
        (
            "idx_memory_events_workspace_id",
            (
                "CREATE INDEX idx_memory_events_workspace_id "
                "ON memory_events(id)"
            ),
        ),
        (
            "idx_memory_events_workspace_id",
            "CREATE INDEX idx_memory_events_workspace_id ON agent_events(id)",
        ),
        (
            "idx_document_chunks_workspace_document",
            (
                "CREATE INDEX idx_document_chunks_workspace_document "
                "ON document_chunks(document_id, workspace_id, ordinal)"
            ),
        ),
        (
            "idx_memory_events_workspace_id",
            (
                "CREATE UNIQUE INDEX idx_memory_events_workspace_id "
                "ON memory_events(workspace_id)"
            ),
        ),
        (
            "idx_memory_events_workspace_id",
            (
                "CREATE INDEX idx_memory_events_workspace_id "
                "ON memory_events(workspace_id) WHERE workspace_id IS NOT NULL"
            ),
        ),
        (
            "idx_memory_events_workspace_id",
            (
                "CREATE INDEX idx_memory_events_workspace_id "
                "ON memory_events(workspace_id DESC)"
            ),
        ),
        (
            "idx_memory_events_workspace_id",
            (
                "CREATE INDEX idx_memory_events_workspace_id "
                "ON memory_events(workspace_id COLLATE NOCASE)"
            ),
        ),
    ],
)
def test_workspace_ownership_migration_rejects_misdefined_existing_indexes_atomically(
    tmp_path, malformed_name, malformed_sql
):
    database = tmp_path / f"malformed-{malformed_name}.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("DELETE FROM schema_migrations WHERE version = 3")
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
        ).fetchall():
            name = row["name"]
            if name.startswith("idx_") and (
                name.endswith("_workspace_id")
                or name == "idx_document_chunks_workspace_document"
            ):
                quoted = '"' + name.replace('"', '""') + '"'
                connection.execute(f"DROP INDEX IF EXISTS {quoted}")
        connection.execute(malformed_sql)
        connection.commit()

        with pytest.raises(
            RuntimeError,
            match=f"Cannot verify workspace index {malformed_name}",
        ):
            run_schema_migrations(connection)

        assert connection.execute(
            "SELECT 1 FROM schema_migrations WHERE version = 3"
        ).fetchone() is None
        workspace_indexes = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
            if row["name"].startswith("idx_")
            and (
                row["name"].endswith("_workspace_id")
                or row["name"] == "idx_document_chunks_workspace_document"
            )
        }
        assert workspace_indexes == {malformed_name}
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        connection.execute(f'DROP INDEX "{malformed_name}"')
        assert run_schema_migrations(connection) == 11
        assert run_schema_migrations(connection) == 11
        assert connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 3"
        ).fetchone()[0] == "domain_workspace_ownership"
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
