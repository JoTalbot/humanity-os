from __future__ import annotations

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.documents import DocumentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_document_store_rejects_unknown_workspace_creation_atomically(tmp_path):
    database = tmp_path / "unknown-workspace-create.sqlite3"

    # Initialize the complete workspace schema and its workspace-ID guards.
    create_app(str(database), allow_unauthenticated_local=True)
    store = DocumentStore(database)

    with pytest.raises(ValueError):
        store.create(
            "untrusted.md",
            "This content must not be persisted into an unknown workspace.",
            workspace_id="workspace:does-not-exist",
            actor_id=OWNER_PRINCIPAL_ID,
        )

    assert store.list(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0] == 0
