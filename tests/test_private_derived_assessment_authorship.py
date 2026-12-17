import sqlite3
from datetime import UTC, datetime

import pytest

from humanity_os.app import create_app
from humanity_os.models import (
    ClaimAssessment,
    ClaimNode,
    EvidenceAssessment,
    EvidenceLink,
    KnowledgeRecord,
    KnowledgeSource,
)
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _private_source_database(tmp_path):
    database = tmp_path / "private-derived-assessments.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    other_principal = "principal:second-author"
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', ?)""",
            (other_principal, other_principal, now),
        )

    record = KnowledgeRecord(
        kind="claim",
        title="Private source record",
        content="Only its author may create derived assessments.",
        visibility="private",
        sources=[KnowledgeSource(id="source:private", uri="https://example.org/private")],
        evidence=[
            EvidenceLink(
                id="evidence:private",
                source_id="source:private",
                relation="supports",
                excerpt="Private evidence excerpt.",
            )
        ],
    )
    app.state.knowledge_store.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    claim = ClaimNode(
        knowledge_id=record.id,
        statement="A claim grounded in private material.",
        actor="owner",
    )
    app.state.claim_graph_store.create_claim(
        claim,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    return app, record, claim, other_principal


def test_claim_assessment_creation_preserves_private_parent_authorship(tmp_path):
    app, _record, claim, other_principal = _private_source_database(tmp_path)
    store = app.state.claim_assessment_store

    assessment = ClaimAssessment(
        claim_id=claim.id,
        classification="hypothesis",
        rationale="Reviewed by the source author.",
        actor="owner",
    )
    with pytest.raises(ValueError, match="(?i)private"):
        store.create(
            assessment,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other_principal,
        )

    store.create(
        assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    with sqlite3.connect(app.state.knowledge_store.database_path) as connection:
        authorship = connection.execute(
            """SELECT actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'claim_assessments' AND resource_id = ?""",
            (assessment.id,),
        ).fetchone()

    assert authorship == ("human", OWNER_PRINCIPAL_ID, "personal_private")
    assert len(store.list_for_claim(
        claim.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 1
    assert store.list_for_claim(
        claim.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []


def test_evidence_assessment_creation_preserves_private_parent_authorship(tmp_path):
    app, record, _claim, other_principal = _private_source_database(tmp_path)
    store = app.state.evidence_assessment_store

    assessment = EvidenceAssessment(
        knowledge_id=record.id,
        source_id="source:private",
        evidence_id="evidence:private",
        stance="supports",
        status="assessed",
        method="manual",
        notes="Reviewed by the source author.",
        actor="owner",
    )
    with pytest.raises(ValueError, match="(?i)private"):
        store.create(
            assessment,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=other_principal,
        )

    store.create(
        assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    with sqlite3.connect(app.state.knowledge_store.database_path) as connection:
        authorship = connection.execute(
            """SELECT actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'evidence_assessments' AND resource_id = ?""",
            (assessment.id,),
        ).fetchone()

    assert authorship == ("human", OWNER_PRINCIPAL_ID, "personal_private")
    assert len(store.list_for_knowledge(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 1
    assert store.list_for_knowledge(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) == []


@pytest.mark.parametrize("visibility", ["shared", "public"])
def test_derived_assessments_remain_private_after_parent_visibility_changes(tmp_path, visibility):
    app, record, claim, other_principal = _private_source_database(tmp_path)
    claim_store = app.state.claim_assessment_store
    evidence_store = app.state.evidence_assessment_store

    claim_assessment = ClaimAssessment(
        claim_id=claim.id,
        classification="hypothesis",
        rationale="Private review by the source author.",
        actor="owner",
    )
    evidence_assessment = EvidenceAssessment(
        knowledge_id=record.id,
        source_id="source:private",
        evidence_id="evidence:private",
        stance="supports",
        status="assessed",
        method="manual",
        notes="Private evidence review by the source author.",
        actor="owner",
    )
    claim_store.create(claim_assessment, workspace_id=OWNER_WORKSPACE_ID,
                       actor_id=OWNER_PRINCIPAL_ID)
    evidence_store.create(evidence_assessment, workspace_id=OWNER_WORKSPACE_ID,
                          actor_id=OWNER_PRINCIPAL_ID)

    # Simulate the supported source-visibility transition while preserving the
    # independently recorded authorship of each derived assessment.
    with sqlite3.connect(app.state.knowledge_store.database_path) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = ? WHERE id = ?", (visibility, record.id)
        )

    assert claim_store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == [claim_assessment]
    assert claim_store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == [claim_assessment]
    assert claim_store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=other_principal
    ) == []
    assert claim_store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID, principal_id=other_principal
    ) == []

    assert evidence_store.list_for_knowledge(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == [evidence_assessment]
    assert evidence_store.latest_for_knowledge(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == [evidence_assessment]
    assert evidence_store.list_for_knowledge(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=other_principal
    ) == []
    assert evidence_store.latest_for_knowledge(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=other_principal
    ) == []
