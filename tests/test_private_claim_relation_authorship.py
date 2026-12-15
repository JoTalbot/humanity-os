import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.claim_graph import ClaimGraphStore
from humanity_os.models import ClaimNode, ClaimRelation, KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _add_private_author(database, principal_id):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-15T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-15T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id),
        )


def _private_claim(knowledge_store, graph, author_id, label):
    record = KnowledgeRecord(
        kind="claim",
        title=f"Private claim source {label}",
        content=f"Private claim source content {label}",
        visibility="private",
    )
    knowledge_store.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
        actor_kind="human",
    )
    claim = ClaimNode(
        knowledge_id=record.id,
        statement=f"Private proposition {label}",
        actor="system",
    )
    graph.create_claim(
        claim,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
    )
    return claim


def _relation(source_id, target_id):
    return ClaimRelation(
        source_claim_id=source_id,
        target_claim_id=target_id,
        relation="supports",
        rationale="A private author-reviewed relationship.",
        actor="system",
    )


def test_private_claim_relations_preserve_both_endpoint_authorship(tmp_path):
    database = tmp_path / "private-claim-relations.sqlite3"
    # Initialize the coordinated schema and resource_authorship migration.
    app = create_app(str(database))
    knowledge_store = app.state.knowledge_store
    graph = ClaimGraphStore(database)
    author_id = "principal:private-claim-author"
    other_author_id = "principal:other-private-claim-author"
    _add_private_author(database, author_id)
    _add_private_author(database, other_author_id)

    first = _private_claim(knowledge_store, graph, author_id, "first")
    second = _private_claim(knowledge_store, graph, author_id, "second")
    foreign = _private_claim(knowledge_store, graph, other_author_id, "foreign")

    # A workspace owner cannot retrieve claims whose parent knowledge is private.
    assert graph.get_claim(
        first.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert graph.list_claims(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert graph.list_claims(
        workspace_id=None,
        principal_id=author_id,
    ) == []
    assert graph.list_relations(
        workspace_id="workspace:unknown",
        principal_id=author_id,
    ) == []

    # The author may relate two private claims they own.
    own_relation = _relation(first.id, second.id)
    graph.create_relation(
        own_relation,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
    )
    assert graph.list_relations(
        claim_id=first.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    ) == [own_relation]

    # Neither the workspace owner nor a different author can see that edge.
    assert graph.list_relations(
        claim_id=first.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert graph.list_relations(
        claim_id=first.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_author_id,
    ) == []

    # A relation cannot bridge two authors' private knowledge, even when
    # the initiating principal owns one endpoint.
    cross_author_relation = _relation(first.id, foreign.id)
    with sqlite3.connect(database) as connection:
        before = connection.execute(
            "SELECT COUNT(*) FROM claim_relations"
        ).fetchone()[0]
    with pytest.raises(PermissionError, match="only by their author"):
        graph.create_relation(
            cross_author_relation,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=author_id,
        )
    # Workspace ownership does not override private authorship either.
    with pytest.raises(PermissionError, match="only by their author"):
        graph.create_relation(
            _relation(first.id, second.id),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    with sqlite3.connect(database) as connection:
        after = connection.execute(
            "SELECT COUNT(*) FROM claim_relations"
        ).fetchone()[0]
    assert after == before

    # The author of the second endpoint can only read that author's own graph.
    assert graph.get_claim(
        foreign.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_author_id,
    ) == foreign
    assert graph.get_claim(
        foreign.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    ) is None
