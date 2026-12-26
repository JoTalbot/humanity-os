"""Fail-closed regressions for damaged DocumentStore authorship history."""
import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.mark.parametrize("damage", ["missing_v5_marker", "wrong_v5_marker"])
def test_document_reads_and_writes_reject_damaged_authorship_history(tmp_path, damage):
    database = tmp_path / f"document-authorship-{damage}.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    store = app.state.document_store
    document = store.create(
        "private.txt",
        "A private document used to exercise authorship marker validation.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    source = store.get_source_chunk(
        document["id"], document["chunks"][0]["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert source is not None

    with sqlite3.connect(database) as connection:
        if damage == "missing_v5_marker":
            cursor = connection.execute(
                "DELETE FROM schema_migrations WHERE version = 5"
            )
        else:
            cursor = connection.execute(
                "UPDATE schema_migrations SET name = ? WHERE version = 5",
                ("damaged_resource_authorship_marker",),
            )
        assert cursor.rowcount == 1

    def snapshot():
        with sqlite3.connect(database) as connection:
            return {
                "documents": connection.execute(
                    "SELECT * FROM documents ORDER BY id"
                ).fetchall(),
                "chunks": connection.execute(
                    "SELECT * FROM document_chunks ORDER BY id"
                ).fetchall(),
                "authorship": connection.execute(
                    "SELECT * FROM resource_authorship ORDER BY resource_type, resource_id"
                ).fetchall(),
            }

    before = snapshot()
    operations = (
        lambda: store.get(
            document["id"], workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        ),
        lambda: store.get_source_chunk(
            document["id"], document["chunks"][0]["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        ),
        lambda: store.get_source_file(
            document["id"], workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        ),
        lambda: store.list(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
        ),
        lambda: store.search(
            "private document", workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        ),
        lambda: store.verify_source(
            source, workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        ),
        lambda: store.create(
            "new.txt", "This write must not bypass the damaged migration ledger.",
            workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
        ),
        lambda: store.delete(
            document["id"], workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        ),
    )
    for operation in operations:
        with pytest.raises(PermissionError, match="resource authorship migration marker"):
            operation()
        assert snapshot() == before
