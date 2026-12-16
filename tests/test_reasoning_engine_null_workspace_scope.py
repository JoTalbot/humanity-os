import pytest

from humanity_os.app import create_app
from humanity_os.reasoning import ReasoningComparisonQuery, ReasoningQuery


def test_reasoning_run_rejects_explicit_null_workspace_without_database_access(
    tmp_path, monkeypatch
):
    app = create_app(str(tmp_path / "reasoning-run-null-workspace.sqlite3"))
    engine = app.state.reasoning_engine

    def unexpected_database_access():
        raise AssertionError("null workspace scope must not access SQLite")

    monkeypatch.setattr(
        app.state.claim_graph_store, "_connect", unexpected_database_access
    )

    with pytest.raises(LookupError, match="Root claim not found"):
        engine.run(
            ReasoningQuery(
                query="Reject an unscoped reasoning run",
                root_claim_id="claim:unscoped",
            ),
            actor="owner",
            workspace_id=None,
        )


def test_reasoning_comparison_rejects_explicit_null_workspace_without_database_access(
    tmp_path, monkeypatch
):
    app = create_app(str(tmp_path / "reasoning-compare-null-workspace.sqlite3"))
    engine = app.state.reasoning_engine

    def unexpected_database_access():
        raise AssertionError("null workspace scope must not access SQLite")

    monkeypatch.setattr(
        app.state.claim_graph_store, "_connect", unexpected_database_access
    )

    with pytest.raises(LookupError, match="Root claim not found: claim:first"):
        engine.compare(
            ReasoningComparisonQuery(
                query="Reject an unscoped reasoning comparison",
                root_claim_ids=["claim:first", "claim:second"],
            ),
            actor="owner",
            workspace_id=None,
        )
