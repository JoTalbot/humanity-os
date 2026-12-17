import sqlite3

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.evidence import EvidenceAssessmentStore
from humanity_os.models import EvidenceAssessment, KnowledgeSource
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def _knowledge_payload():
    return {
        "kind": "claim",
        "title": "A testable claim",
        "content": "A claim with declared evidence.",
        "sources": [
            {
                "id": "primary",
                "uri": "HTTPS://Example.ORG:443/report#section",
                "source_type": "primary",
                "independence_group_id": "origin-a",
            },
            {
                "id": "syndicated",
                "uri": "https://mirror.example.org/report",
                "source_type": "secondary",
                "independence_group_id": "origin-a",
                "derived_from_source_ids": ["primary"],
            },
        ],
        "evidence": [
            {
                "id": "evidence-1",
                "source_id": "primary",
                "relation": "supports",
                "excerpt": "A bounded excerpt.",
            }
        ],
    }



# Existing API behavior tests explicitly opt into the isolated, loopback-only
# anonymous mode. Production create_app() remains authenticated by default.
def create_app(*args, **kwargs):
    kwargs["allow_unauthenticated_local"] = True
    return _create_app(*args, **kwargs)


class TestClient(_TestClient):
    def __init__(self, app, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)
        token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
        self.cookies.set("humanity_session", token)
        self.headers.update({
            "X-CSRF-Token": csrf,
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        })


def test_source_canonical_uri_normalizes_scheme_host_port_and_fragment(tmp_path):
    source = KnowledgeSource(uri="HTTPS://Example.ORG:443/report#section")
    assert source.canonical_uri == "https://example.org/report"
    client = TestClient(create_app(str(tmp_path / "canonical-uri.sqlite3")))
    response = client.post("/v1/knowledge", json=_knowledge_payload())
    assert response.status_code == 201
    assert response.json()["sources"][0]["canonical_uri"] == "https://example.org/report"


def test_source_canonical_uri_preserves_ipv6_authority():
    source = KnowledgeSource(uri="https://[2001:db8::1]:443/path/")
    assert source.canonical_uri == "https://[2001:db8::1]/path"


def test_duplicate_canonical_source_uri_is_rejected(tmp_path):
    client = TestClient(create_app(str(tmp_path / "duplicate-uri.sqlite3")))
    payload = _knowledge_payload()
    payload["sources"][1]["uri"] = "https://example.org/report"
    payload["sources"][1]["derived_from_source_ids"] = []
    payload["sources"][1]["independence_group_id"] = "origin-b"
    assert client.post("/v1/knowledge", json=payload).status_code == 422


def test_source_lineage_rejects_missing_references_and_cycles(tmp_path):
    client = TestClient(create_app(str(tmp_path / "lineage.sqlite3")))
    payload = _knowledge_payload()
    payload["sources"][1]["derived_from_source_ids"] = ["missing"]
    assert client.post("/v1/knowledge", json=payload).status_code == 422

    payload = _knowledge_payload()
    payload["sources"][0]["derived_from_source_ids"] = ["syndicated"]
    assert client.post("/v1/knowledge", json=payload).status_code == 422


def test_evidence_assessment_requires_declared_source_and_matching_evidence(tmp_path):
    client = TestClient(create_app(str(tmp_path / "assessment-validation.sqlite3")))
    record = client.post("/v1/knowledge", json=_knowledge_payload()).json()
    missing_source = client.post("/v1/evidence-assessments", json={
        "knowledge_id": record["id"],
        "source_id": "unknown",
        "stance": "supports",
        "status": "assessed",
        "method": "manual",
        "notes": "Not a declared source.",
    })
    assert missing_source.status_code == 404

    mismatched_evidence = client.post("/v1/evidence-assessments", json={
        "knowledge_id": record["id"],
        "source_id": "syndicated",
        "evidence_id": "evidence-1",
        "stance": "supports",
        "status": "assessed",
        "method": "manual",
        "notes": "Evidence belongs to a different source.",
    })
    assert mismatched_evidence.status_code == 422


def test_evidence_assessments_are_append_only_and_survive_backup(tmp_path):
    database = tmp_path / "assessment.sqlite3"
    backup = tmp_path / "assessment-backup.sqlite3"
    client = TestClient(create_app(str(database)))
    record = client.post("/v1/knowledge", json=_knowledge_payload()).json()
    response = client.post("/v1/evidence-assessments", json={
        "knowledge_id": record["id"],
        "source_id": "primary",
        "evidence_id": "evidence-1",
        "stance": "supports",
        "status": "review_required",
        "method": "cross_check",
        "notes": "Independent verification is still required.",
    })
    assert response.status_code == 201
    assessment = response.json()
    assert assessment["actor"] == "owner"
    assert assessment["status"] == "review_required"

    listed = client.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": record["id"]},
    )
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [assessment["id"]]

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE evidence_assessments SET payload = '{}' WHERE id = ?",
                (assessment["id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM evidence_assessments WHERE id = ?",
                (assessment["id"],),
            )

    store = KnowledgeStore(database)
    store.backup(backup)
    assert store.verify_backup(backup) == 1
    restored = TestClient(create_app(str(backup)))
    assert restored.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": record["id"]},
    ).json()[0]["id"] == assessment["id"]


def test_evidence_assessment_store_enforces_parent_workspace_and_principal(tmp_path):
    database = tmp_path / "assessment-store-scope.sqlite3"
    client = TestClient(create_app(str(database)))
    record = client.post("/v1/knowledge", json=_knowledge_payload()).json()
    response = client.post("/v1/evidence-assessments", json={
        "knowledge_id": record["id"],
        "source_id": "primary",
        "evidence_id": "evidence-1",
        "stance": "supports",
        "status": "assessed",
        "method": "manual",
        "notes": "Owner-authored assessment.",
    })
    assert response.status_code == 201
    assessment = EvidenceAssessment.model_validate(response.json())
    store = EvidenceAssessmentStore(database)
    foreign_workspace = "workspace:foreign-reviewer"

    with pytest.raises(ValueError, match="must belong to the selected workspace"):
        store.create(
            assessment,
            workspace_id=foreign_workspace,
            actor_id="principal:foreign-reviewer",
        )

    assert store.list_for_knowledge(record["id"]) == []
    assert store.list_for_knowledge(
        record["id"], workspace_id=OWNER_WORKSPACE_ID
    ) == []
    assert store.latest_for_knowledge(
        record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:foreign-reviewer",
    ) == []
    assert len(store.list_for_knowledge(
        record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 1
    assert store.list_for_knowledge(
        record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:foreign-reviewer",
    ) == []
    assert len(store.latest_for_knowledge(
        record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 1

    # A corrupt/imported child row cannot claim a workspace different from
    # its authoritative parent knowledge record.
    with (
        pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            """INSERT INTO evidence_assessments(
                   id, knowledge_id, source_id, assessed_at, payload, workspace_id
               ) VALUES (?, ?, ?, ?, ?, ?)""",
            (
                "assessment:corrupt-workspace",
                record["id"],
                assessment.source_id,
                assessment.assessed_at.isoformat(),
                assessment.model_dump_json(),
                foreign_workspace,
            ),
        )
    assert store.list_for_knowledge(
        record["id"], workspace_id=foreign_workspace,
        principal_id="principal:foreign-reviewer",
    ) == []
    assert len(store.list_for_knowledge(
        record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 1



def test_private_evidence_assessments_remain_author_only_within_workspace(tmp_path):
    database = tmp_path / "private-evidence-assessment.sqlite3"
    client = TestClient(create_app(str(database)))
    record = client.post("/v1/knowledge", json=_knowledge_payload()).json()
    response = client.post("/v1/evidence-assessments", json={
        "knowledge_id": record["id"],
        "source_id": "primary",
        "evidence_id": "evidence-1",
        "stance": "supports",
        "status": "assessed",
        "method": "manual",
        "notes": "Owner-authored evidence assessment.",
    })
    assert response.status_code == 201
    assessment = EvidenceAssessment.model_validate(response.json())

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'private' WHERE id = ?",
            (record["id"],),
        )

    store = EvidenceAssessmentStore(database)
    foreign_assessment = assessment.model_copy(
        update={"id": "assessment:foreign-private-attempt"}
    )
    with pytest.raises(ValueError, match="Private knowledge is not authored"):
        store.create(
            foreign_assessment,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id="principal:foreign-reviewer",
        )

    private_assessment = assessment.model_copy(
        update={"id": "assessment:owner-private"}
    )
    store.create(
        private_assessment,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert store.list_for_knowledge(
        record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:foreign-reviewer",
    ) == []
    assert store.latest_for_knowledge(
        record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:foreign-reviewer",
    ) == []
    owner_history = store.list_for_knowledge(
        record["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert {item.id for item in owner_history} == {
        assessment.id, private_assessment.id
    }
    with sqlite3.connect(database) as connection:
        visibility = connection.execute(
            "SELECT visibility FROM resource_authorship "
            "WHERE resource_type = 'evidence_assessments' AND resource_id = ?",
            (private_assessment.id,),
        ).fetchone()
    assert visibility == ("personal_private",)

def test_restore_initializes_evidence_schema_from_legacy_backup(tmp_path):
    database = tmp_path / "active.sqlite3"
    backup = tmp_path / "legacy.sqlite3"
    safety = tmp_path / "safety.sqlite3"
    client = TestClient(create_app(str(database)))
    client.post("/v1/knowledge", json=_knowledge_payload())

    store = KnowledgeStore(database)
    store.backup(backup)
    with sqlite3.connect(backup) as connection:
        connection.execute("DROP TRIGGER evidence_assessments_no_update")
        connection.execute("DROP TRIGGER evidence_assessments_no_delete")
        connection.execute("DROP TABLE evidence_assessments")

    assert store.restore(backup, safety) == 1
    with sqlite3.connect(database) as connection:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'evidence_assessments'"
        ).fetchone()
    assert table is not None


def test_evidence_assessment_api_requires_explicit_authenticated_scope(tmp_path):
    app = create_app(str(tmp_path / "evidence-assessment-scope.sqlite3"))
    owner = TestClient(app)
    record = owner.post("/v1/knowledge", json=_knowledge_payload()).json()
    payload = {
        "knowledge_id": record["id"], "source_id": "primary",
        "evidence_id": "evidence-1", "stance": "supports",
        "status": "assessed", "method": "manual",
        "notes": "Owner-authenticated assessment.",
    }
    created = owner.post("/v1/evidence-assessments", json=payload)
    assert created.status_code == 201
    anonymous = _TestClient(app, client=("127.0.0.1", 50001))
    for method, path, body in [
        ("GET", "/v1/evidence-assessments?knowledge_id=" + record["id"], None),
        ("POST", "/v1/evidence-assessments", payload),
    ]:
        response = anonymous.request(method, path, json=body)
        assert response.status_code == 404, (method, path, response.text)
        assert response.json()["detail"] == "Request context not found"
    listed = owner.get("/v1/evidence-assessments", params={"knowledge_id": record["id"]})
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [created.json()["id"]]
