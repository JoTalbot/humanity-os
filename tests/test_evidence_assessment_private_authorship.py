import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import EvidenceAssessment, KnowledgeRecord, KnowledgeSource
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


def test_evidence_assessments_inherit_private_knowledge_authorship(tmp_path):
    database = tmp_path / "evidence-assessment-private-authorship.sqlite3"
    # create_app initializes the coordinated schema migrations, including the
    # resource_authorship registry required by private-resource stores.
    app = create_app(str(database))
    knowledge_store = app.state.knowledge_store
    assessment_store = app.state.evidence_assessment_store
    author_id = "principal:private-evidence-author"
    _add_private_author(database, author_id)

    record = KnowledgeRecord(
        kind="claim",
        title="Private source-backed claim",
        content="A private proposition with a declared source.",
        visibility="private",
        sources=[
            KnowledgeSource(
                id="private-source",
                uri="https://example.org/private-source",
                title="Private source",
            )
        ],
    )
    knowledge_store.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
        actor_kind="human",
    )

    authored_assessment = EvidenceAssessment(
        knowledge_id=record.id,
        source_id="private-source",
        stance="supports",
        status="assessed",
        method="manual",
        notes="Reviewed by the private source author.",
        actor="owner",
    )
    assessment_store.create(
        authored_assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
    )

    # Workspace ownership must not reveal an assessment attached to another
    # principal's personal-private knowledge record.
    assert assessment_store.list_for_knowledge(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert assessment_store.latest_for_knowledge(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []

    # Nor may the owner append a new assessment to the author's private record.
    denied_assessment = EvidenceAssessment(
        knowledge_id=record.id,
        source_id="private-source",
        stance="refutes",
        status="assessed",
        method="manual",
        notes="Attempted cross-author assessment.",
        actor="owner",
    )
    with sqlite3.connect(database) as connection:
        before = connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments WHERE knowledge_id = ?",
            (record.id,),
        ).fetchone()[0]
    with pytest.raises(PermissionError, match="only to their author"):
        assessment_store.create(
            denied_assessment,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    with sqlite3.connect(database) as connection:
        after = connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments WHERE knowledge_id = ?",
            (record.id,),
        ).fetchone()[0]
    assert after == before

    # The author can retrieve both the complete assessment history and latest view.
    assert assessment_store.list_for_knowledge(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    ) == [authored_assessment]
    assert assessment_store.latest_for_knowledge(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    ) == [authored_assessment]

    # Explicitly mismatched workspace scope cannot be used to append an event.
    with pytest.raises(ValueError, match="same workspace"):
        assessment_store.create(
            EvidenceAssessment(
                knowledge_id=record.id,
                source_id="private-source",
                stance="neutral",
                status="review_required",
                method="manual",
                notes="Wrong workspace scope.",
                actor="owner",
            ),
            workspace_id="workspace:unauthorized",
            actor_id=author_id,
        )
