from __future__ import annotations

from humanity_os.app import create_app
from humanity_os.documents import DocumentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_document_store_unknown_workspace_cannot_read_or_delete_owner_data(tmp_path):
    database = tmp_path / "unknown-workspace.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = DocumentStore(database)
    document = store.create(
        "private-source.md",
        "Private owner workspace source content for isolation testing.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    chunk_id = document["chunks"][0]["id"]
    owner_source = store.get_source_chunk(
        document["id"],
        chunk_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert owner_source is not None

    unknown_workspace = "workspace:does-not-exist"

    assert store.get(
        document["id"], workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.get_source_file(
        document["id"], workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.get_source_chunk(
        document["id"], chunk_id, workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.verify_source(
        owner_source, workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is False
    assert store.list(
        workspace_id=unknown_workspace, principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.search(
        "private source content", workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []

    context = store.prepare_context(
        "private source content", workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert context["passages"] == []
    assert context["context"] == ""
    assert context["processing"]["model_called"] is False

    assert store.delete(
        document["id"], workspace_id=unknown_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is False
    assert store.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    owner_documents = store.list(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert [item["id"] for item in owner_documents] == [document["id"]]
    owner_results = store.search(
        "private source content", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert [item["document_id"] for item in owner_results] == [document["id"]]
