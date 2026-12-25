import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.models import ClaimAssessment, EvidenceAssessment
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


@pytest.mark.parametrize("store_kind", ["claim", "evidence"])
@pytest.mark.parametrize("damage", ["missing_registry", "invalid_v5_marker"])
def test_assessment_writes_fail_closed_without_intact_authorship_history(
    tmp_path, store_kind, damage
):
    database = tmp_path / f"{store_kind}-{damage}.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50900))
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    client.headers.update({
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    })

    source = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Assessment authorship fixture",
        "content": "A source used to exercise fail-closed assessment writes.",
        "sources": [{"id": "source", "uri": "https://example.org/assessment-authorship"}],
        "evidence": [{
            "id": "evidence",
            "source_id": "source",
            "relation": "supports",
            "excerpt": "A bounded excerpt.",
        }],
    })
    assert source.status_code == 201, source.text
    claim = client.post("/v1/claims", json={
        "knowledge_id": source.json()["id"],
        "statement": "Assessment authorship must remain intact.",
        "evidence_ids": ["evidence"],
    })
    assert claim.status_code == 201, claim.text

    claim_assessment = ClaimAssessment(
        claim_id=claim.json()["id"],
        classification="fact",
        rationale="A direct store write must retain authorship.",
        actor="owner",
    )
    evidence_assessment = EvidenceAssessment(
        knowledge_id=source.json()["id"],
        source_id="source",
        evidence_id="evidence",
        stance="supports",
        status="assessed",
        method="manual",
        notes="A direct store write must retain authorship.",
        actor="owner",
    )

    with sqlite3.connect(database) as connection:
        if damage == "missing_registry":
            connection.execute("DROP TABLE resource_authorship")
        else:
            connection.execute(
                "UPDATE schema_migrations SET name = ? WHERE version = 5",
                ("damaged_resource_authorship_registry",),
            )

        def snapshot(table):
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table,),
            ).fetchone()
            if exists is None:
                return None
            return connection.execute(
                f"SELECT * FROM {table} ORDER BY rowid"
            ).fetchall()

        before = {
            table: snapshot(table)
            for table in ("claim_assessments", "evidence_assessments", "resource_authorship")
        }

    store = (
        ClaimAssessmentStore(database)
        if store_kind == "claim"
        else EvidenceAssessmentStore(database)
    )
    assessment = claim_assessment if store_kind == "claim" else evidence_assessment

    with pytest.raises(PermissionError, match="authorship"):
        store.create(assessment)

    with sqlite3.connect(database) as connection:
        after = {
            table: (
                None
                if connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                    (table,),
                ).fetchone() is None
                else connection.execute(
                    f"SELECT * FROM {table} ORDER BY rowid"
                ).fetchall()
            )
            for table in ("claim_assessments", "evidence_assessments", "resource_authorship")
        }

    assert after == before
    target_table = "claim_assessments" if store_kind == "claim" else "evidence_assessments"
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            f"SELECT COUNT(*) FROM {target_table} WHERE id = ?",
            (assessment.id,),
        ).fetchone()[0] == 0
