import pytest

from humanity_os.store import KnowledgeStore


def test_knowledge_export_requires_explicit_workspace_and_principal(tmp_path):
    store = KnowledgeStore(tmp_path / "knowledge-export-scope.sqlite3")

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
