"""Direct workspace isolation regressions for evidence assessments."""
import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.models import (
    EvidenceAssessment,
    EvidenceLink,
    KnowledgeRecord,
    KnowledgeSource,
)
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _add_workspace(database: str, workspace_id: str) -> None:
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, ?, 'Isolated', 'personal', 'private', ?,
                         '2026-12-06T00:00:00+00:00')""",
            (workspace_id, workspace_id.split(":", 1)[1], OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-06T00:00:00+00:00')""",
            (f"membership:owner:{workspace_id}", workspace_id, OWNER_PRINCIPAL_ID),
        )


def _record(title: str, content: str, source_id: str, evidence_id: str) -> KnowledgeRecord:
    return KnowledgeRecord(
        kind="claim",
        title=title,
        content=content,
        sources=[KnowledgeSource(id=source_id, uri=f"https://example.test/{source_id}")],
        evidence=[EvidenceLink(id=evidence_id, source_id=source_id, relation="supports")],
    )


def _assessment(record: KnowledgeRecord, source_id: str, evidence_id: str) -> EvidenceAssessment:
    return EvidenceAssessment(
        knowledge_id=record.id,
        source_id=source_id,
        evidence_id=evidence_id,
        stance="supports",
        status="assessed",
        method="manual",
        notes="Reviewed in the owning workspace.",
        actor="owner",
    )


def test_evidence_assessments_require_explicit_workspace_for_reads_and_writes(tmp_path):
    app = create_app(str(tmp_path / "evidence-explicit-scope.sqlite3"))
    store = app.state.evidence_assessment_store
    record = _record("Scoped", "Evidence is scoped.", "source:local", "evidence:local")
    app.state.knowledge_store.create(
        record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    assessment = _assessment(record, "source:local", "evidence:local")

    with pytest.raises(ValueError, match="explicit workspace_id"):
        store.create(assessment, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace_id"):
        store.list_for_knowledge(record.id)
    with pytest.raises(ValueError, match="explicit workspace_id"):
        store.latest_for_knowledge(record.id)

    store.create(
        assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    assert [item.id for item in store.list_for_knowledge(
        record.id, workspace_id=OWNER_WORKSPACE_ID
    )] == [assessment.id]


def test_evidence_assessments_cannot_attach_foreign_or_undeclared_sources(tmp_path):
    database = str(tmp_path / "evidence-parent-scope.sqlite3")
    app = create_app(database)
    store = app.state.evidence_assessment_store
    _add_workspace(database, "workspace:isolated")

    local = _record("Local", "Local evidence.", "source:local", "evidence:local")
    foreign = _record("Foreign", "Foreign evidence.", "source:foreign", "evidence:foreign")
    app.state.knowledge_store.create(
        local, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    app.state.knowledge_store.create(
        foreign, workspace_id="workspace:isolated", actor_id=OWNER_PRINCIPAL_ID
    )

    foreign_assessment = _assessment(foreign, "source:foreign", "evidence:foreign")
    with pytest.raises(LookupError, match="requested workspace"):
        store.create(
            foreign_assessment,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )

    undeclared_source = _assessment(local, "source:not-declared", "evidence:local")
    with pytest.raises(ValueError, match="source is not declared"):
        store.create(
            undeclared_source,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )

    undeclared_link = _assessment(local, "source:local", "evidence:not-declared")
    with pytest.raises(ValueError, match="link is not declared"):
        store.create(
            undeclared_link,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(database) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments"
        ).fetchone()[0]
    assert count == 0


def test_evidence_assessment_list_and_latest_never_mix_workspaces(tmp_path):
    database = str(tmp_path / "evidence-list-scope.sqlite3")
    app = create_app(database)
    store = app.state.evidence_assessment_store
    _add_workspace(database, "workspace:isolated")

    local = _record("Local", "Local evidence.", "source:shared", "evidence:local")
    foreign = _record("Foreign", "Foreign evidence.", "source:shared", "evidence:foreign")
    app.state.knowledge_store.create(
        local, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    app.state.knowledge_store.create(
        foreign, workspace_id="workspace:isolated", actor_id=OWNER_PRINCIPAL_ID
    )
    local_assessment = _assessment(local, "source:shared", "evidence:local")
    foreign_assessment = _assessment(foreign, "source:shared", "evidence:foreign")
    store.create(
        local_assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    store.create(
        foreign_assessment,
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert [item.id for item in store.list_for_knowledge(
        local.id, workspace_id=OWNER_WORKSPACE_ID
    )] == [local_assessment.id]
    assert [item.id for item in store.latest_for_knowledge(
        local.id, workspace_id=OWNER_WORKSPACE_ID
    )] == [local_assessment.id]
    assert store.list_for_knowledge(
        local.id, workspace_id="workspace:isolated"
    ) == []
    assert store.latest_for_knowledge(
        local.id, workspace_id="workspace:isolated"
    ) == []
