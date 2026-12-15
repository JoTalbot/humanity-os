from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_document_store_explicit_null_workspace_scope_fails_closed(tmp_path):
    app = create_app(str(tmp_path / "document-null-scope.sqlite3"))
    documents = app.state.document_store
    document = documents.create(
        "scoped-source.txt",
        "This source must never be returned without an explicit workspace.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    chunk = document["chunks"][0]
    source = documents.get_source_chunk(
        document["id"], chunk["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert source is not None
    assert documents.verify_source(
        source, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is True

    # An omitted argument retains the explicit owner-workspace default, while
    # an explicitly supplied None must never become an unscoped database query.
    assert documents.get(document["id"], workspace_id=None) is None
    assert documents.get_source_file(document["id"], workspace_id=None) is None
    assert documents.get_source_chunk(
        document["id"], chunk["id"], workspace_id=None,
    ) is None
    assert documents.verify_source(source, workspace_id=None) is False
    assert documents.list(workspace_id=None) == []
    assert documents.search("explicit workspace", workspace_id=None) == []

    # A rejected unscoped delete must not affect the correctly scoped record.
    assert documents.delete(document["id"], workspace_id=None) is False
    retained = documents.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert retained is not None
    assert retained["chunks"][0]["id"] == chunk["id"]
