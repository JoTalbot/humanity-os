from __future__ import annotations

import sqlite3

from humanity_os.app import create_app
from humanity_os.models import ClaimNode, KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID


def test_claim_reads_fail_closed_when_claim_authorship_row_is_missing(tmp_path):
    database = tmp_path / "claim-authorship-read.sqlite3"
    app = create_app(str(database))
    knowledge = KnowledgeRecord(
        kind="claim", title="Visible source", content="Workspace-visible source"
    )
    app.state.knowledge_store.create(knowledge)
    claim = app.state.claim_graph_store.create_claim(
        ClaimNode(
            knowledge_id=knowledge.id,
            statement="A workspace-visible claim",
            actor="owner",
        )
    )

    with sqlite3.connect(database) as connection:
        original_payload = connection.execute(
            "SELECT payload FROM claims WHERE id = ?", (claim.id,)
        ).fetchone()[0]
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (claim.id,),
        )

    graph = app.state.claim_graph_store
    assert graph.get_claim(claim.id, principal_id=OWNER_PRINCIPAL_ID) is None
    assert graph.list_claims(knowledge.id, principal_id=OWNER_PRINCIPAL_ID) == []

    with sqlite3.connect(database) as connection:
        persisted = connection.execute(
            "SELECT payload FROM claims WHERE id = ?", (claim.id,)
        ).fetchone()[0]
    assert persisted == original_payload
