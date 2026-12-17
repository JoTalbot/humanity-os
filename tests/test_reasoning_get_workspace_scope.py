import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_reasoning_run_get_rejects_explicit_null_workspace_before_database_access(
    tmp_path, monkeypatch
):
    app = create_app(str(tmp_path / "reasoning-null-scope.sqlite3"))
    engine = app.state.reasoning_engine

    def unexpected_database_access():
        raise AssertionError("database access must not occur for an unscoped read")

    monkeypatch.setattr(engine, "_connect", unexpected_database_access)

    with pytest.raises(ValueError, match="explicit workspace scope"):
        engine.get("missing-run", workspace_id=None)


def test_reasoning_run_get_defaults_to_owner_workspace(tmp_path):
    app = create_app(str(tmp_path / "reasoning-owner-default.sqlite3"))
    engine = app.state.reasoning_engine

    assert engine.get("missing-run") is None
    assert OWNER_WORKSPACE_ID == "workspace:local-owner"
