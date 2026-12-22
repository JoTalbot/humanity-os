import pytest

from humanity_os.memory import MemoryStore


@pytest.fixture
def store(tmp_path, monkeypatch):
    memory = MemoryStore(tmp_path / "memory-null-workspace.sqlite3")

    def unexpected_database_access():
        raise AssertionError("null workspace scope must not access SQLite")

    monkeypatch.setattr(memory, "_connect", unexpected_database_access)
    return memory


def test_create_proposal_rejects_null_workspace_before_database_access(store):
    with pytest.raises(LookupError, match="Workspace scope is required"):
        store.create_proposal(
            title="Unscoped proposal",
            content="Must not be persisted",
            rationale="A workspace is required",
            workspace_id=None,
        )


@pytest.mark.parametrize("operation", ["approve", "reject"])
def test_proposal_review_rejects_null_workspace_before_database_access(
    store, operation
):
    with pytest.raises(LookupError, match="Memory proposal was not found"):
        getattr(store, operation)("proposal:unscoped", workspace_id=None)


def test_set_archived_returns_none_for_null_workspace_without_database_access(store):
    assert store.set_archived(
        "memory:unscoped", True, workspace_id=None
    ) is None
