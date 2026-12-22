import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import DecisionRecord, KnowledgeConflict, KnowledgeRecord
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


def _private_record(store, record_id, author_id, title):
    record = KnowledgeRecord(
        id=record_id,
        kind="claim",
        title=title,
        content=f"Private content for {title}",
        visibility="private",
    )
    store.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
        actor_kind="human",
    )
    return record


def test_private_knowledge_conflicts_preserve_endpoint_authorship(tmp_path):
    database = tmp_path / "private-knowledge-conflicts.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store

    author_id = "principal:private-conflict-author"
    other_author_id = "principal:other-private-conflict-author"
    _add_private_author(database, author_id)
    _add_private_author(database, other_author_id)

    first = _private_record(
        store, "knowledge:private-conflict-a", author_id, "Private conflict A"
    )
    second = _private_record(
        store, "knowledge:private-conflict-b", author_id, "Private conflict B"
    )
    conflict = KnowledgeConflict(
        record_a_id=first.id,
        record_b_id=second.id,
        reason="The two private propositions appear inconsistent.",
    )
    store.create_conflict(
        conflict, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id
    )

    # Workspace ownership does not reveal a conflict whose endpoints are private.
    assert store.get_conflict(
        conflict.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.list_conflicts(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []

    # A different member also cannot infer the existence of the private conflict.
    assert store.get_conflict(
        conflict.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_author_id,
    ) is None
    assert store.list_conflicts(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_author_id,
    ) == []

    # Denied conflict resolution must not mutate the stored record.
    assert store.decide_conflict(
        conflict.id,
        "dismissed",
        "Attempted by workspace owner",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM knowledge_conflicts WHERE id = ?",
            (conflict.id,),
        ).fetchone()[0]
    assert status == "pending_review"

    # Unknown workspace scope is fail-closed as well.
    assert store.get_conflict(
        conflict.id,
        workspace_id="workspace:unknown",
        principal_id=author_id,
    ) is None
    assert store.list_conflicts(
        workspace_id="workspace:unknown",
        principal_id=author_id,
    ) == []

    # Portable export must preserve the same private authorship boundary.
    for principal_id in (OWNER_PRINCIPAL_ID, other_author_id):
        with pytest.raises(PermissionError, match="personal-private"):
            store.export_workspace(
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=principal_id,
            )
    exported_conflicts = store.export_workspace(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )["tables"]["knowledge_conflicts"]
    assert [row["id"] for row in exported_conflicts] == [conflict.id]

    # The human author retains access and may resolve their own private conflict.
    assert store.get_conflict(
        conflict.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    ) == conflict
    assert store.list_conflicts(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    ) == [conflict]
    resolved = store.decide_conflict(
        conflict.id,
        "resolved",
        "Reviewed by the private source author",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    assert resolved is not None
    assert resolved.status == "resolved"



def test_private_knowledge_decisions_preserve_source_authorship(tmp_path):
    database = tmp_path / "private-knowledge-decisions.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store

    author_id = "principal:private-decision-author"
    other_author_id = "principal:other-private-decision-author"
    _add_private_author(database, author_id)
    _add_private_author(database, other_author_id)

    private_source = _private_record(
        store, "knowledge:private-decision-source", author_id, "Private decision source"
    )
    decision = DecisionRecord(
        title="Private source decision",
        question="What should be done with this private proposition?",
        context="The decision context must not disclose its private source.",
        alternatives=["retain", "defer"],
        selected_option="retain",
        rationale="The author reviewed the private source.",
        related_knowledge_ids=[private_source.id],
        actor="owner",
    )
    store.create_decision(
        decision, workspace_id=OWNER_WORKSPACE_ID, actor_id=author_id
    )

    # The decision inherits the visibility boundary of every related source.
    for principal_id in (OWNER_PRINCIPAL_ID, other_author_id):
        assert store.get_decision(
            decision.id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=principal_id,
        ) is None
        assert store.list_decisions(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=principal_id,
        ) == []

    assert store.get_decision(
        decision.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    ) == decision
    assert store.list_decisions(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    ) == [decision]

    # A different principal cannot create a derived decision from this source.
    unauthorized = DecisionRecord(
        title="Unauthorized derived decision",
        question="Can another member use the source?",
        context="This must be rejected.",
        alternatives=["yes", "no"],
        selected_option="no",
        rationale="The source is not visible to this principal.",
        related_knowledge_ids=[private_source.id],
        actor="owner",
    )
    try:
        store.create_decision(
            unauthorized, workspace_id=OWNER_WORKSPACE_ID, actor_id=other_author_id
        )
    except PermissionError as exc:
        assert "visible" in str(exc)
    else:
        raise AssertionError("A non-author created a decision from private knowledge")

    with sqlite3.connect(database) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM decisions WHERE id = ?",
            (unauthorized.id,),
        ).fetchone()[0]
    assert count == 0

    # Portable export must not reveal the derived decision to workspace peers.
    for principal_id in (OWNER_PRINCIPAL_ID, other_author_id):
        with pytest.raises(PermissionError, match="personal-private"):
            store.export_workspace(
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=principal_id,
            )
    exported_decisions = store.export_workspace(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )["tables"]["decisions"]
    assert [row["id"] for row in exported_decisions] == [decision.id]

    # Unknown workspace scope cannot retrieve or list the derived decision.
    assert store.get_decision(
        decision.id,
        workspace_id="workspace:unknown",
        principal_id=author_id,
    ) is None
    assert store.list_decisions(
        workspace_id="workspace:unknown",
        principal_id=author_id,
    ) == []



def test_non_owner_http_boundary_blocks_private_decisions_and_conflicts(tmp_path):
    from fastapi.testclient import TestClient

    database = tmp_path / "private-derived-http-boundary.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    author_id = "principal:http-private-author"
    other_id = "principal:http-other-member"
    _add_private_author(database, author_id)
    _add_private_author(database, other_id)

    first = _private_record(
        store, "knowledge:http-private-a", author_id, "HTTP private source A"
    )
    second = _private_record(
        store, "knowledge:http-private-b", author_id, "HTTP private source B"
    )
    decision = store.create_decision(
        DecisionRecord(
            title="HTTP private decision",
            question="Should the private source be retained?",
            context="Private source context.",
            alternatives=["retain", "defer"],
            selected_option="retain",
            rationale="Reviewed by its author.",
            related_knowledge_ids=[first.id],
            actor="owner",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
    )
    conflict = store.create_conflict(
        KnowledgeConflict(
            record_a_id=first.id,
            record_b_id=second.id,
            reason="Private HTTP conflict.",
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
    )

    session_token, csrf_token = app.state.auth_store.create_session(other_id)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", session_token)

    # The transitional non-owner /v1 gate must reject both collection and
    # item reads before route handlers can disclose private-derived records.
    assert client.get("/v1/decisions").status_code == 403
    assert client.get(f"/v1/decisions/{decision.id}").status_code == 403
    assert client.get("/v1/conflicts").status_code == 403
    assert client.get("/v1/knowledge/export").status_code == 403
    assert client.get("/v1/workspace/export").status_code == 403

    # It must also reject a mutation before a private conflict can be changed.
    response = client.post(
        f"/v1/conflicts/{conflict.id}/decision",
        json={"status": "dismissed", "resolution_note": "Unauthorized attempt"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert response.status_code == 403

    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM knowledge_conflicts WHERE id = ?",
            (conflict.id,),
        ).fetchone()[0]
    assert status == "pending_review"
