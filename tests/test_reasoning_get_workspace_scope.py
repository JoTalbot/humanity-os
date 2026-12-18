import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.reasoning import ReasoningComparisonQuery, ReasoningQuery
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_reasoning_run_get_rejects_explicit_null_workspace_before_database_access(
    tmp_path, monkeypatch
):
    app = create_app(str(tmp_path / "reasoning-null-scope.sqlite3"))
    engine = app.state.reasoning_engine

    def unexpected_database_access():
        raise AssertionError("database access must not occur for an unscoped read")

    monkeypatch.setattr(engine, "_connect", unexpected_database_access)

    with pytest.raises(ValueError, match="explicit workspace scope"):
        engine.get("missing-run", workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)


def test_reasoning_run_get_requires_explicit_owner_workspace_and_excludes_other_workspaces(
    tmp_path,
):
    database = str(tmp_path / "reasoning-owner-default.sqlite3")
    app = create_app(database)
    engine = app.state.reasoning_engine
    other_workspace_id = "workspace:reasoning-scope-probe"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'reasoning-scope-probe', 'Reasoning scope probe',
                         'shared', 'workspace', ?, '2026-12-17T00:00:00+00:00')""",
            (other_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-17T00:00:00+00:00')""",
            ("membership:reasoning-scope-probe", other_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO reasoning_runs(id, created_at, payload, workspace_id)
               VALUES (?, '2026-12-17T00:00:00+00:00', '{}', ?)""",
            ("run:other-workspace", other_workspace_id),
        )
        connection.execute(
            """INSERT INTO resource_authorship(
                   resource_type, resource_id, workspace_id, actor_kind, actor_id,
                   visibility, created_at
               ) VALUES ('reasoning_runs', ?, ?, 'human', ?, 'workspace',
                         '2026-12-17T00:00:00+00:00')""",
            ("run:other-workspace", other_workspace_id, OWNER_PRINCIPAL_ID),
        )

    assert engine.get(
        "run:other-workspace",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert engine.get(
        "missing-run",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None


def test_reasoning_run_rejects_explicit_null_workspace_before_graph_access(
    tmp_path, monkeypatch
):
    app = create_app(str(tmp_path / "reasoning-run-null-scope.sqlite3"))
    engine = app.state.reasoning_engine

    def unexpected_graph_access(*args, **kwargs):
        raise AssertionError("graph access must not occur for an unscoped run")

    monkeypatch.setattr(engine.graph, "get_claim", unexpected_graph_access)

    with pytest.raises(ValueError, match="explicit workspace scope"):
        engine.run(
            ReasoningQuery(query="unscoped", root_claim_id="missing"),
            actor="owner",
            workspace_id=None,
            principal_id=OWNER_PRINCIPAL_ID,
        )


def test_reasoning_compare_rejects_explicit_null_workspace_before_graph_access(
    tmp_path, monkeypatch
):
    app = create_app(str(tmp_path / "reasoning-compare-null-scope.sqlite3"))
    engine = app.state.reasoning_engine

    def unexpected_graph_access(*args, **kwargs):
        raise AssertionError("graph access must not occur for an unscoped comparison")

    monkeypatch.setattr(engine.graph, "get_claim", unexpected_graph_access)

    with pytest.raises(ValueError, match="explicit workspace scope"):
        engine.compare(
            ReasoningComparisonQuery(
                query="unscoped comparison",
                root_claim_ids=["first", "second"],
            ),
            actor="owner",
            workspace_id=None,
            principal_id=OWNER_PRINCIPAL_ID,
        )
