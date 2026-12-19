import pytest

from humanity_os.agent_runtime import AgentRuntimeStore
from humanity_os.schema import OWNER_WORKSPACE_ID


@pytest.mark.parametrize(
    "invalid_principal",
    [" principal:owner", "principal:owner ", "\u00a0principal:owner"],
)
def test_agent_runtime_rejects_padded_principal_before_recovery_or_sqlite(
    tmp_path, monkeypatch, invalid_principal
):
    store = AgentRuntimeStore(tmp_path / "principal-identity.sqlite3")

    def unexpected_side_effect(*args, **kwargs):
        raise AssertionError("principal validation must precede recovery and SQLite")

    monkeypatch.setattr(store, "recover_expired_runs", unexpected_side_effect)
    monkeypatch.setattr(store, "_connect", unexpected_side_effect)

    with pytest.raises(ValueError, match="principal.*trimmed"):
        store.start_run(
            "researcher",
            "documents.search",
            "a" * 64,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=invalid_principal,
        )


def test_agent_runtime_accepts_canonical_principal_identity(tmp_path):
    store = AgentRuntimeStore(tmp_path / "canonical-principal.sqlite3")

    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:owner",
    )

    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["id"] == run_id
