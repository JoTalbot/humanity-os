import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _private_record(tmp_path):
    database = tmp_path / "store-fail-closed.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    response = client.post(
        "/v1/knowledge",
        json={
            "kind": "claim",
            "title": "Private store fixture",
            "content": "This record must remain private without an author proof.",
        },
    )
    assert response.status_code == 201
    store = app.state.knowledge_store
    record = KnowledgeRecord.model_validate(response.json())
    if record.visibility != "private":
        record = record.model_copy(update={"visibility": "private"})
        updated = store.update(
            record,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
        assert updated is not None
        record = updated
    return database, store, record


def test_private_knowledge_store_operations_require_principal_identity(tmp_path):
    _, store, record = _private_record(tmp_path)

    assert store.get(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
    ) is None
    assert store.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=None) == []
    assert store.update(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    ) is None
    assert store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
    ) == []
    assert store.delete(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
    ) is False

    # A denied anonymous operation must not mutate or hide the owner's record.
    assert store.get(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None


def test_knowledge_store_fails_closed_when_authorship_registry_is_missing(tmp_path):
    database, store, record = _private_record(tmp_path)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.get(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.list(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.update(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.list_revisions(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.delete(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is False
    with pytest.raises(PermissionError, match="authorship registry"):
        store.export_workspace(
            OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
        )


@pytest.mark.parametrize("principal_id", [None, ""])
def test_workspace_export_does_not_infer_owner_for_missing_principal(
    tmp_path, principal_id
):
    _, store, _ = _private_record(tmp_path)
    with pytest.raises(PermissionError, match="authenticated principal"):
        store.export_workspace(OWNER_WORKSPACE_ID, principal_id=principal_id)
