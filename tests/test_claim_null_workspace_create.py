import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import ClaimNode, KnowledgeRecord


def test_claim_creation_rejects_explicit_null_workspace_without_side_effects(tmp_path):
    database = tmp_path / "claim-null-workspace.sqlite3"
    app = create_app(str(database))
    knowledge = KnowledgeRecord(
        kind="claim",
        title="Scoped parent",
        content="Claim creation must require a workspace scope.",
    )
    app.state.knowledge_store.create(knowledge)

    claim = ClaimNode(
        knowledge_id=knowledge.id,
        statement="A claim cannot be created without explicit workspace scope.",
        actor="owner",
    )
    with pytest.raises(PermissionError, match="explicit workspace"):
        app.state.claim_graph_store.create_claim(claim, workspace_id=None)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claims WHERE id = ?", (claim.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = 'claims' AND resource_id = ?",
            (claim.id,),
        ).fetchone()[0] == 0

    # Omitting the scope keeps the legacy owner-workspace default.
    assert app.state.claim_graph_store.create_claim(claim).id == claim.id
