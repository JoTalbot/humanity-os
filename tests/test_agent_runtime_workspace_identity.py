import pytest

from humanity_os.agent_runtime import AgentRuntimeStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.mark.parametrize(
    "invalid_workspace",
    [" workspace:local-owner", "workspace:local-owner ", "\u00a0workspace:local-owner"],
)
def test_agent_runtime_rejects_padded_workspace_before_recovery_or_sqlite(
    tmp_path, monkeypatch, invalid_workspace
):
    store = AgentRuntimeStore(tmp_path / "padded-workspace.sqlite3")

    def unexpected_side_effect(*args, **kwargs):
        raise AssertionError("workspace validation must precede recovery and SQLite")

    monkeypatch.setattr(store, "recover_expired_runs", unexpected_side_effect)
    monkeypatch.setattr(store, "_connect", unexpected_side_effect)

    with pytest.raises(ValueError, match="workspace.*trimmed"):
        store.start_run(
            "researcher",
            "documents.search",
            "a" * 64,
            workspace_id=invalid_workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize(
    "invalid_workspace",
    [" workspace:local-owner", "workspace:local-owner ", "\u00a0workspace:local-owner"],
)
def test_agent_recovery_rejects_padded_workspace_before_sqlite(
    tmp_path, monkeypatch, invalid_workspace
):
    store = AgentRuntimeStore(tmp_path / "padded-recovery-workspace.sqlite3")

    def unexpected_database_access(*args, **kwargs):
        raise AssertionError("workspace validation must precede SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)

    with pytest.raises(ValueError, match="workspace.*trimmed"):
        store.recover_expired_runs(workspace_id=invalid_workspace)


def test_agent_runtime_accepts_canonical_workspace_identity(tmp_path):
    store = AgentRuntimeStore(tmp_path / "canonical-workspace.sqlite3")

    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["id"] == run_id
