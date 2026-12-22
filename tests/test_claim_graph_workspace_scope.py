import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import (
    ClaimAssessment,
    EvidenceAssessment,
    EvidenceLink,
    KnowledgeSource,
    ClaimNode,
    ClaimRelation,
    DecisionRecord,
    KnowledgeConflict,
    KnowledgeRecord,
)
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _workspace(database, workspace_id):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, ?, ?, 'personal', 'private', ?, '2026-12-22T00:00:00+00:00')""",
            (workspace_id, workspace_id.rsplit(":", 1)[1], workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-22T00:00:00+00:00')""",
            (f"membership:{workspace_id}", workspace_id, OWNER_PRINCIPAL_ID),
        )


def _knowledge(app, workspace_id, title):
    record = KnowledgeRecord(kind="claim", title=title, content="Workspace-bound source.")
    app.state.knowledge_store.create(
        record, workspace_id=workspace_id, actor_id=OWNER_PRINCIPAL_ID
    )
    return record


def _claim(knowledge_id, statement):
    return ClaimNode(
        knowledge_id=knowledge_id,
        statement=statement,
        actor="owner",
    )


def test_claim_creation_rejects_knowledge_from_another_workspace_without_partial_write(tmp_path):
    database = tmp_path / "claim-scope.sqlite3"
    app = create_app(str(database))
    _workspace(database, "workspace:other")
    foreign = _knowledge(app, "workspace:other", "Foreign source")

    claim = _claim(foreign.id, "A claim attached to a foreign source.")
    with pytest.raises(ValueError, match="outside the requested workspace"):
        app.state.claim_graph_store.create_claim(
            claim, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claims WHERE id = ?", (claim.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = 'claims' AND resource_id = ?",
            (claim.id,),
        ).fetchone()[0] == 0


def test_claim_relation_rejects_cross_workspace_endpoint_without_partial_write(tmp_path):
    database = tmp_path / "claim-relation-scope.sqlite3"
    app = create_app(str(database))
    _workspace(database, "workspace:other")
    local_source = _knowledge(app, OWNER_WORKSPACE_ID, "Local source")
    foreign_source = _knowledge(app, "workspace:other", "Foreign source")
    local_claim = app.state.claim_graph_store.create_claim(
        _claim(local_source.id, "Local claim."), workspace_id=OWNER_WORKSPACE_ID
    )
    foreign_claim = app.state.claim_graph_store.create_claim(
        _claim(foreign_source.id, "Foreign claim."), workspace_id="workspace:other"
    )
    relation = ClaimRelation(
        source_claim_id=local_claim.id,
        target_claim_id=foreign_claim.id,
        relation="supports",
        rationale="Must not bridge workspaces.",
        actor="owner",
    )

    with pytest.raises(ValueError, match="endpoints must belong"):
        app.state.claim_graph_store.create_relation(
            relation, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_relations WHERE id = ?", (relation.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = 'claim_relations' AND resource_id = ?",
            (relation.id,),
        ).fetchone()[0] == 0



def test_claim_assessment_rejects_claim_from_another_workspace_without_partial_write(tmp_path):
    database = tmp_path / "claim-assessment-scope.sqlite3"
    app = create_app(str(database))
    _workspace(database, "workspace:other")
    foreign_source = _knowledge(app, "workspace:other", "Foreign assessment source")
    foreign_claim = app.state.claim_graph_store.create_claim(
        _claim(foreign_source.id, "Foreign claim."),
        workspace_id="workspace:other",
    )
    assessment = ClaimAssessment(
        claim_id=foreign_claim.id,
        classification="fact",
        rationale="Must remain in the claim's workspace.",
        actor="owner",
    )

    with pytest.raises(ValueError, match="outside the requested workspace"):
        app.state.claim_assessment_store.create(
            assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE id = ?", (assessment.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = 'claim_assessments' AND resource_id = ?",
            (assessment.id,),
        ).fetchone()[0] == 0



def test_claim_assessment_reads_respect_private_source_author(tmp_path):
    database = tmp_path / "claim-assessment-private-read.sqlite3"
    app = create_app(str(database))
    source = _knowledge(app, OWNER_WORKSPACE_ID, "Private claim source")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'private' WHERE id = ?", (source.id,)
        )
    claim = app.state.claim_graph_store.create_claim(
        _claim(source.id, "A private-source claim."),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assessment = ClaimAssessment(
        claim_id=claim.id,
        classification="fact",
        rationale="Assessment attached to a private source.",
        actor="owner",
    )
    app.state.claim_assessment_store.create(
        assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )

    store = app.state.claim_assessment_store
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == [assessment]
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:other",
    ) == []
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == [assessment]
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:other",
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
    ) == []

    # A legacy/partially migrated database may not have the authorship table.
    # Missing metadata must not disable private-source visibility enforcement.
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
    ) == []

def test_claim_assessment_reads_fail_closed_on_unknown_source_visibility(tmp_path):
    database = tmp_path / "claim-assessment-unknown-visibility.sqlite3"
    app = create_app(str(database))
    source = _knowledge(app, OWNER_WORKSPACE_ID, "Unknown-visibility claim source")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'unrecognized' WHERE id = ?",
            (source.id,),
        )
    claim = app.state.claim_graph_store.create_claim(
        _claim(source.id, "A claim with unknown source visibility."),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assessment = ClaimAssessment(
        claim_id=claim.id,
        classification="fact",
        rationale="Unknown source visibility must not expose this assessment.",
        actor="owner",
    )
    app.state.claim_assessment_store.create(
        assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )

    store = app.state.claim_assessment_store
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    # Omitting the principal must not turn an unknown visibility into public data.
    assert store.list_for_claim(
        claim.id, workspace_id=OWNER_WORKSPACE_ID,
    ) == []
    assert store.latest_for_claims(
        [claim.id], workspace_id=OWNER_WORKSPACE_ID,
    ) == []




def test_knowledge_conflict_rejects_cross_workspace_records_without_partial_write(tmp_path):
    database = tmp_path / "knowledge-conflict-cross-workspace.sqlite3"
    app = create_app(str(database))
    _workspace(database, "workspace:other")
    local = _knowledge(app, OWNER_WORKSPACE_ID, "Local conflict record")
    foreign = _knowledge(app, "workspace:other", "Foreign conflict record")
    record_a_id, record_b_id = sorted((local.id, foreign.id))
    conflict = KnowledgeConflict(
        record_a_id=record_a_id,
        record_b_id=record_b_id,
        reason="A conflict must not connect workspaces.",
    )

    with pytest.raises(ValueError, match="Conflict records must belong"):
        app.state.knowledge_store.create_conflict(
            conflict, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM knowledge_conflicts WHERE id = ?", (conflict.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship "
            "WHERE resource_type = 'knowledge_conflicts' AND resource_id = ?",
            (conflict.id,),
        ).fetchone()[0] == 0


def test_decision_rejects_foreign_related_knowledge_without_partial_write(tmp_path):
    database = tmp_path / "decision-cross-workspace.sqlite3"
    app = create_app(str(database))
    _workspace(database, "workspace:other")
    local = _knowledge(app, OWNER_WORKSPACE_ID, "Local decision context")
    foreign = _knowledge(app, "workspace:other", "Foreign decision context")
    decision = DecisionRecord(
        title="Workspace-scoped decision",
        question="Which context may this decision reference?",
        context="The decision belongs to the owner workspace.",
        alternatives=["Local only", "Cross-workspace"],
        selected_option="Local only",
        rationale="Foreign references must be rejected.",
        related_knowledge_ids=[local.id, foreign.id],
        actor="owner",
    )

    with pytest.raises(ValueError, match="Decision references must belong"):
        app.state.knowledge_store.create_decision(
            decision, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM decisions WHERE id = ?", (decision.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship "
            "WHERE resource_type = 'decisions' AND resource_id = ?",
            (decision.id,),
        ).fetchone()[0] == 0

    local_only = decision.model_copy(update={"related_knowledge_ids": [local.id]})
    created = app.state.knowledge_store.create_decision(
        local_only, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    assert app.state.knowledge_store.get_decision(
        created.id, workspace_id=OWNER_WORKSPACE_ID
    ) == local_only



@pytest.mark.parametrize(
    ("reference_case", "error"),
    [
        ("missing_knowledge", "Assessment knowledge must belong"),
        ("foreign_knowledge", "Assessment knowledge must belong"),
        ("foreign_source", "Assessment source must belong"),
        ("mismatched_evidence", "Assessment evidence must belong"),
    ],
)
def test_evidence_assessment_create_rejects_foreign_references_without_partial_write(
    tmp_path, reference_case, error
):
    database = tmp_path / f"evidence-assessment-{reference_case}.sqlite3"
    app = create_app(str(database))
    _workspace(database, "workspace:other")

    local_source = KnowledgeSource(uri="https://local.example/source")
    local_evidence = EvidenceLink(source_id=local_source.id, relation="supports")
    local_record = KnowledgeRecord(
        kind="claim",
        title="Local evidence source",
        content="Local workspace record.",
        sources=[local_source],
        evidence=[local_evidence],
    )
    app.state.knowledge_store.create(
        local_record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )

    foreign_source = KnowledgeSource(uri="https://foreign.example/source")
    foreign_evidence = EvidenceLink(source_id=foreign_source.id, relation="supports")
    foreign_record = KnowledgeRecord(
        kind="claim",
        title="Foreign evidence source",
        content="Foreign workspace record.",
        sources=[foreign_source],
        evidence=[foreign_evidence],
    )
    app.state.knowledge_store.create(
        foreign_record, workspace_id="workspace:other", actor_id=OWNER_PRINCIPAL_ID
    )

    knowledge_id = local_record.id
    source_id = local_source.id
    evidence_id = local_evidence.id
    if reference_case == "missing_knowledge":
        knowledge_id = "knowledge:missing"
    elif reference_case == "foreign_knowledge":
        knowledge_id = foreign_record.id
    elif reference_case == "foreign_source":
        source_id = foreign_source.id
    elif reference_case == "mismatched_evidence":
        evidence_id = foreign_evidence.id

    assessment = EvidenceAssessment(
        knowledge_id=knowledge_id,
        source_id=source_id,
        evidence_id=evidence_id,
        stance="supports",
        status="assessed",
        method="manual",
        notes="Direct store boundary validation.",
        actor="owner",
    )
    with pytest.raises(ValueError, match=error):
        app.state.evidence_assessment_store.create(
            assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments WHERE id = ?", (assessment.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship "
            "WHERE resource_type = 'evidence_assessments' AND resource_id = ?",
            (assessment.id,),
        ).fetchone()[0] == 0


def test_evidence_assessment_create_accepts_matching_workspace_references(tmp_path):
    database = tmp_path / "evidence-assessment-valid.sqlite3"
    app = create_app(str(database))
    source = KnowledgeSource(uri="https://valid.example/source")
    evidence = EvidenceLink(source_id=source.id, relation="supports")
    knowledge = KnowledgeRecord(
        kind="claim",
        title="Valid evidence source",
        content="All references belong to this workspace record.",
        sources=[source],
        evidence=[evidence],
    )
    app.state.knowledge_store.create(
        knowledge, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    assessment = EvidenceAssessment(
        knowledge_id=knowledge.id,
        source_id=source.id,
        evidence_id=evidence.id,
        stance="supports",
        status="assessed",
        method="manual",
        notes="Valid same-workspace assessment.",
        actor="owner",
    )

    created = app.state.evidence_assessment_store.create(
        assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    assert created == assessment
    assert app.state.evidence_assessment_store.list_for_knowledge(
        knowledge.id, workspace_id=OWNER_WORKSPACE_ID
    ) == [assessment]
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM resource_authorship "
            "WHERE resource_type = 'evidence_assessments' AND resource_id = ?",
            (assessment.id,),
        ).fetchone()[0] == 1
