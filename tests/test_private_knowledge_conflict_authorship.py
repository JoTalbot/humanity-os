import sqlite3

from humanity_os.app import create_app
from humanity_os.models import KnowledgeConflict, KnowledgeRecord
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
