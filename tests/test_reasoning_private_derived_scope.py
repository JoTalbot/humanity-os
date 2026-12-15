import sqlite3

from humanity_os.app import create_app
from humanity_os.models import ClaimNode, KnowledgeRecord
from humanity_os.reasoning import ReasoningQuery
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_reasoning_run_derived_from_private_knowledge_is_author_only(tmp_path):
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

def test_reasoning_run_explicit_null_workspace_fails_closed(tmp_path):
    database = tmp_path / "reasoning-null-workspace.sqlite3"
    app = create_app(str(database))
    record = app.state.knowledge_store.create(
        KnowledgeRecord(
            kind="claim",
            title="Owner reasoning source",
            content="A source used to create an owner reasoning run.",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    claim = app.state.claim_graph_store.create_claim(
        ClaimNode(
            knowledge_id=record.id,
            statement="An owner-scoped reasoning claim",
            actor="owner",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
    )
    run = app.state.reasoning_engine.run(
        ReasoningQuery(query="Inspect owner reasoning", root_claim_id=claim.id),
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    assert app.state.reasoning_engine.get(run.id).id == run.id
    assert app.state.reasoning_engine.get(
        run.id, workspace_id=OWNER_WORKSPACE_ID
    ).id == run.id
    assert app.state.reasoning_engine.get(
        run.id, workspace_id=None
    ) is None
    assert app.state.reasoning_engine.get(
        run.id, workspace_id="workspace:unknown"
    ) is None
