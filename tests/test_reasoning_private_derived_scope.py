import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import ClaimNode, KnowledgeRecord
from humanity_os.reasoning import ReasoningComparisonQuery, ReasoningQuery
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_reasoning_run_derived_from_private_knowledge_is_author_only(tmp_path, monkeypatch):
    database = tmp_path / "private-derived-reasoning.sqlite3"
    app = create_app(str(database))
    admin_principal = "principal:reasoning-private-admin"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Workspace Admin', 'active',
                       '2026-12-14T00:00:00+00:00')""",
            (admin_principal,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', '2026-12-14T00:00:00+00:00')""",
            (
                "membership:reasoning-private-admin",
                OWNER_WORKSPACE_ID,
                admin_principal,
            ),
        )

    record = KnowledgeRecord(
        kind="claim",
        title="Private reasoning source",
        content="A private fact that must not be exposed through derived reasoning.",
    )
    stored = app.state.knowledge_store.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    claim = app.state.claim_graph_store.create_claim(
        ClaimNode(
            knowledge_id=stored.id,
            statement="A claim derived from private knowledge",
            actor="owner",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
    )
    second_claim = app.state.claim_graph_store.create_claim(
        ClaimNode(
            knowledge_id=stored.id,
            statement="A second claim for null-scope comparison",
            actor="owner",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
    )
    run = app.state.reasoning_engine.run(
        ReasoningQuery(
            query="Explain the private derived claim",
            root_claim_id=claim.id,
        ),
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    assert app.state.reasoning_engine.get(
        run.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ).id == run.id
    assert app.state.reasoning_engine.get(
        run.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=admin_principal,
    ) is None
    assert app.state.reasoning_engine.get(
        run.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    ) is None
    # Unknown workspaces and omitted scope retain their established behavior.
    assert app.state.reasoning_engine.get(
        run.id,
        workspace_id="workspace:unknown",
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert app.state.reasoning_engine.get(run.id, principal_id=OWNER_PRINCIPAL_ID).id == run.id

    # An explicit null workspace must be rejected before opening a database connection.
    def unexpected_database_access():
        raise AssertionError("null workspace scope must be rejected before database access")

    monkeypatch.setattr(app.state.reasoning_engine, "_connect", unexpected_database_access)
    assert app.state.reasoning_engine.get(
        run.id,
        workspace_id=None,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None

    # Higher-level reasoning operations must also stop at the unscoped graph
    # lookup, before either graph or reasoning-run storage is accessed.
    def unexpected_graph_database_access():
        raise AssertionError("null reasoning scope must not access claim graph storage")

    monkeypatch.setattr(app.state.claim_graph_store, "_connect", unexpected_graph_database_access)
    with pytest.raises(LookupError, match="Root claim not found"):
        app.state.reasoning_engine.run(
            ReasoningQuery(query="unscoped", root_claim_id=claim.id),
            actor="owner",
            workspace_id=None,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(LookupError, match=f"Root claim not found: {claim.id}"):
        app.state.reasoning_engine.compare(
            ReasoningComparisonQuery(
                query="unscoped comparison",
                root_claim_ids=[claim.id, second_claim.id],
            ),
            actor="owner",
            workspace_id=None,
            principal_id=OWNER_PRINCIPAL_ID,
        )
