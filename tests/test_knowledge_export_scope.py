import pytest

from humanity_os.app import create_app
from humanity_os.store import KnowledgeStore


def test_knowledge_export_requires_explicit_workspace_and_principal(tmp_path):
    database = tmp_path / "knowledge-export-scope.sqlite3"
    # The export contract requires the authorship registry installed by migrations.
    create_app(str(database), allow_unauthenticated_local=True)
    store = KnowledgeStore(database)

    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.export_all()

    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.export_all(workspace_id="workspace:local-owner")

    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.export_all(principal_id="principal:local-owner")

    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.export_all(workspace_id="", principal_id="principal:local-owner")

    assert store.export_all(
        workspace_id="workspace:local-owner",
        principal_id="principal:local-owner",
    ) == []


@pytest.mark.parametrize(
    ("workspace_id", "principal_id"),
    [
        (None, "principal:local-owner"),
        ("", "principal:local-owner"),
        ("workspace:local-owner", None),
        ("workspace:local-owner", ""),
    ],
)
def test_knowledge_export_rejects_empty_scopes_before_database_access(
    tmp_path, monkeypatch, workspace_id, principal_id
):
    store = KnowledgeStore(tmp_path / "knowledge-export-invalid-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("invalid export scope must fail before database access")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)

    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.export_all(workspace_id=workspace_id, principal_id=principal_id)


def test_workspace_export_requires_explicit_workspace_and_principal_before_database_access(
    tmp_path, monkeypatch
):
    store = KnowledgeStore(tmp_path / "workspace-export-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("invalid workspace export scope must fail before SQLite access")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(TypeError):
        store.export_workspace()
    with pytest.raises(TypeError):
        store.export_workspace(principal_id="principal:local-owner")
    with pytest.raises(TypeError):
        store.export_workspace(workspace_id="workspace:local-owner")
    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.export_workspace(
            workspace_id=None,
            principal_id="principal:local-owner",
        )
    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.export_workspace(
            workspace_id="workspace:local-owner",
            principal_id=None,
        )
    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.export_workspace(
            workspace_id="",
            principal_id="principal:local-owner",
        )



def test_knowledge_exports_of_unknown_workspace_are_empty(tmp_path):
    database = tmp_path / "knowledge-export-unknown-workspace.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = KnowledgeStore(database)

    assert store.export_all(
        workspace_id="workspace:does-not-exist",
        principal_id="principal:local-owner",
    ) == []
    exported = store.export_workspace(
        workspace_id="workspace:does-not-exist",
        principal_id="principal:local-owner",
    )
    assert exported["format"] == "humanity-os-workspace"
    assert all(rows == [] for rows in exported["tables"].values())
    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.export_workspace(
            workspace_id="workspace:local-owner",
            principal_id="",
        )
