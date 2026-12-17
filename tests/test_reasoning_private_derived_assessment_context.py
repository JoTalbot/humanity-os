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
from humanity_os.reasoning import ReasoningComparisonQuery, ReasoningQuery
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.mark.parametrize("visibility", ["shared", "public"])
def test_reasoning_context_keeps_private_derived_assessments_private(tmp_path, visibility):
    database = tmp_path / f"reasoning-private-derived-{visibility}.sqlite3"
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
        content="The derived assessments remain private after publication.",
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
        record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    claim = ClaimNode(
        knowledge_id=record.id,
        statement="A claim grounded in private material.",
        evidence_ids=["evidence:private"],
        actor="owner",
    )
    app.state.claim_graph_store.create_claim(
        claim, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )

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
    app.state.claim_assessment_store.create(
        claim_assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    app.state.evidence_assessment_store.create(
        evidence_assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )

    # Change only the parent visibility. The derived resource authorship rows
    # remain personal_private, which is the security property under test.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = ? WHERE id = ?", (visibility, record.id)
        )

    request = ReasoningQuery(
        query="Explain the source-backed claim",
        root_claim_id=claim.id,
        max_depth=0,
    )
    author_result = app.state.reasoning_engine.run(
        request,
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    other_result = app.state.reasoning_engine.run(
        request,
        actor="system",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    )

    assert author_result.claim_assessments == [claim_assessment]
    assert len(author_result.evidence) == 1
    assert author_result.evidence[0].assessments == [evidence_assessment]

    # The saved run embeds private derived assessments and must therefore
    # retain personal-private authorship even though its parent is now public
    # or shared. A different principal must not retrieve the serialized copy.
    assert app.state.reasoning_engine.get(
        author_result.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == author_result
    assert app.state.reasoning_engine.get(
        author_result.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    ) is None

    assert other_result.claim_assessments == []
    assert len(other_result.evidence) == 1
    assert other_result.evidence[0].assessments == []

    # Comparison persists one immutable reasoning run per alternative. Each
    # persisted alternative must inherit the private assessment visibility.
    alternate_claim = ClaimNode(
        knowledge_id=record.id,
        statement="An alternative claim grounded in the same private material.",
        evidence_ids=["evidence:private"],
        actor="owner",
    )
    app.state.claim_graph_store.create_claim(
        alternate_claim,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    comparison = app.state.reasoning_engine.compare(
        ReasoningComparisonQuery(
            query="Compare source-backed alternatives",
            root_claim_ids=[claim.id, alternate_claim.id],
            max_depth=0,
        ),
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    assert {run.root_claim_id for run in comparison.runs} == {
        claim.id,
        alternate_claim.id,
    }
    for saved_run in comparison.runs:
        assert any(
            item.assessments == [evidence_assessment]
            for item in saved_run.evidence
        )
        assert app.state.reasoning_engine.get(
            saved_run.id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        ) == saved_run
        assert app.state.reasoning_engine.get(
            saved_run.id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=other_principal,
        ) is None


    # Portable export must apply the same private-authorship boundary as
    # direct retrieval. The author can export the saved private runs, while a
    # different principal cannot export those serialized copies.
    private_run_ids = {
        author_result.id,
        *(saved_run.id for saved_run in comparison.runs),
    }
    author_export = app.state.knowledge_store.export_workspace(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    other_export = app.state.knowledge_store.export_workspace(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal,
    )
    author_exported_run_ids = {
        row["id"] for row in author_export["tables"]["reasoning_runs"]
    }
    other_exported_run_ids = {
        row["id"] for row in other_export["tables"]["reasoning_runs"]
    }

    assert private_run_ids <= author_exported_run_ids
    assert private_run_ids.isdisjoint(other_exported_run_ids)
    assert other_result.id in other_exported_run_ids


    # Import must re-establish the exported private run under the destination
    # owner's identity, rather than preserving a source-installation principal
    # or widening visibility to another destination principal.
    import json
    from humanity_os.store import KnowledgeStore

    export_path = tmp_path / "private-reasoning-export.json"
    export_path.write_text(json.dumps(author_export), encoding="utf-8")
    target_database = tmp_path / "private-reasoning-import.sqlite3"
    target_app = create_app(str(target_database), allow_unauthenticated_local=True)
    KnowledgeStore(target_database).import_workspace(
        export_path, tmp_path / "private-reasoning-import-safety.sqlite3"
    )

    for run_id in private_run_ids:
        assert target_app.state.reasoning_engine.get(
            run_id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        ) is not None
        assert target_app.state.reasoning_engine.get(
            run_id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=other_principal,
        ) is None

    with sqlite3.connect(target_database) as connection:
        imported_authorship = connection.execute(
            """SELECT actor_kind, actor_id, visibility FROM resource_authorship
               WHERE resource_type = 'reasoning_runs' AND resource_id = ?""",
            (author_result.id,),
        ).fetchone()
    assert imported_authorship == ("human", OWNER_PRINCIPAL_ID, "personal_private")
