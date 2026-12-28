from __future__ import annotations

import sqlite3

from humanity_os.app import create_app
from humanity_os.models import ClaimNode, ClaimRelation, KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID


def test_claim_relation_read_fails_closed_when_its_authorship_row_is_missing(tmp_path):
    database = tmp_path / "claim-relation-authorship-read.sqlite3"
    app = create_app(str(database))
    knowledge = app.state.knowledge_store
    graph = app.state.claim_graph_store

    first = KnowledgeRecord(
        kind="claim", title="First source", content="First visible source"
    )
    second = KnowledgeRecord(
        kind="claim", title="Second source", content="Second visible source"
    )
    knowledge.create(first)
    knowledge.create(second)
    first_claim = graph.create_claim(
        ClaimNode(knowledge_id=first.id, statement="First claim", actor="owner")
    )
    second_claim = graph.create_claim(
        ClaimNode(knowledge_id=second.id, statement="Second claim", actor="owner")
    )
    relation = graph.create_relation(
        ClaimRelation(
            source_claim_id=first_claim.id,
            target_claim_id=second_claim.id,
            relation="supports",
            rationale="Visible endpoints with attributed relation",
            actor="owner",
        )
    )

    with sqlite3.connect(database) as connection:
        original_payload = connection.execute(
            "SELECT payload FROM claim_relations WHERE id = ?", (relation.id,)
        ).fetchone()[0]
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'claim_relations' AND resource_id = ?""",
            (relation.id,),
        )

    assert graph.list_relations(principal_id=OWNER_PRINCIPAL_ID) == []

    with sqlite3.connect(database) as connection:
        persisted = connection.execute(
            "SELECT payload FROM claim_relations WHERE id = ?", (relation.id,)
        ).fetchone()[0]
    assert persisted == original_payload
