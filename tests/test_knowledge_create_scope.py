import pytest

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def test_knowledge_create_requires_explicit_workspace_and_principal(tmp_path):
    database = tmp_path / "knowledge-create-scope.sqlite3"
    create_app(str(database), allow_unauthenticated_local=True)
    store = KnowledgeStore(database)
    record = KnowledgeRecord(kind="concept", title="Scoped", content="Explicit scope")

    with pytest.raises(TypeError, match="workspace_id"):
        store.create(record)
    with pytest.raises(TypeError, match="actor_id"):
        store.create(record, workspace_id=OWNER_WORKSPACE_ID)

    assert store.create(
        record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    ) == record


@pytest.mark.parametrize(
    ("workspace_id", "actor_id"),
    [
        (None, OWNER_PRINCIPAL_ID),
        ("", OWNER_PRINCIPAL_ID),
        (OWNER_WORKSPACE_ID, None),
        (OWNER_WORKSPACE_ID, ""),
    ],
)
def test_knowledge_create_rejects_empty_scope_before_database_access(
    tmp_path, monkeypatch, workspace_id, actor_id
):
    store = KnowledgeStore(tmp_path / "knowledge-create-invalid-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("invalid knowledge creation scope must fail before database access")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    record = KnowledgeRecord(kind="concept", title="Invalid", content="No implicit scope")

    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.create(record, workspace_id=workspace_id, actor_id=actor_id)
