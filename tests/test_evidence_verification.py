import sqlite3

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.models import KnowledgeSource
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
    assert assessment["actor"] == "system"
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


def test_evidence_assessment_route_does_not_resolve_foreign_workspace_parent_id(tmp_path):
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "evidence-assessment-route-workspaces.sqlite3"
    app = _create_app(str(database))
    client = TestClient(app)
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    client.headers.update({
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    })
    workspace_id = "workspace:evidence-assessment-route-isolated"
    now = "2026-12-18T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                workspace_id,
                workspace_id.replace(":", "-"),
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{workspace_id}",
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )

    selected_headers = {
        "X-Humanity-Workspace": workspace_id,
        "X-CSRF-Token": csrf_token,
    }
    record_response = client.post(
        "/v1/knowledge",
        headers=selected_headers,
        json=_knowledge_payload(),
    )
    assert record_response.status_code == 201
    knowledge_id = record_response.json()["id"]

    assessment_response = client.post(
        "/v1/evidence-assessments",
        headers=selected_headers,
        json={
            "knowledge_id": knowledge_id,
            "source_id": "primary",
            "evidence_id": "evidence-1",
            "stance": "supports",
            "status": "review_required",
            "method": "cross_check",
            "notes": "Created in the selected workspace.",
        },
    )
    assert assessment_response.status_code == 201
    expected_assessment = assessment_response.json()

    owner_scope = client.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": knowledge_id},
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_scope.status_code == 404

    selected_scope = client.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": knowledge_id},
        headers=selected_headers,
    )
    assert selected_scope.status_code == 200
    assert [item["id"] for item in selected_scope.json()] == [expected_assessment["id"]]



def test_evidence_assessment_reads_enforce_current_knowledge_authorship(tmp_path):
    from humanity_os.evidence import EvidenceAssessmentStore
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "evidence-assessment-private-authorship.sqlite3"
    client = TestClient(create_app(str(database)))
    record = client.post("/v1/knowledge", json=_knowledge_payload()).json()
    response = client.post("/v1/evidence-assessments", json={
        "knowledge_id": record["id"],
        "source_id": "primary",
        "evidence_id": "evidence-1",
        "stance": "supports",
        "status": "review_required",
        "method": "cross_check",
        "notes": "Assessment created before the source became private.",
    })
    assert response.status_code == 201

    outsider = "principal:evidence-assessment-outsider"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'shared' WHERE id = ?",
            (record["id"],),
        )
        connection.execute(
            """UPDATE resource_authorship
               SET visibility = 'personal_private', actor_kind = 'human', actor_id = ?
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (OWNER_PRINCIPAL_ID, record["id"]),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Evidence outsider', 'active', 'now')""",
            (outsider,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', 'now')""",
            ("membership:evidence-outsider", "workspace:local-owner", outsider),
        )

    store = EvidenceAssessmentStore(database)
    assert store.list_for_knowledge(record["id"], workspace_id="workspace:local-owner", principal_id=outsider) == []
    assert store.latest_for_knowledge(record["id"], workspace_id="workspace:local-owner", principal_id=outsider) == []
    assert len(store.list_for_knowledge(
        record["id"], workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID
    )) == 1
    assert len(store.latest_for_knowledge(
        record["id"], workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID
    )) == 1


def test_evidence_assessment_reads_hide_missing_knowledge_authorship(tmp_path):
    from humanity_os.evidence import EvidenceAssessmentStore

    database = tmp_path / "evidence-assessment-missing-authorship.sqlite3"
    client = TestClient(create_app(str(database)))
    record = client.post("/v1/knowledge", json=_knowledge_payload()).json()
    response = client.post("/v1/evidence-assessments", json={
        "knowledge_id": record["id"],
        "source_id": "primary",
        "evidence_id": "evidence-1",
        "stance": "supports",
        "status": "review_required",
        "method": "cross_check",
        "notes": "Assessment must fail closed without parent authorship.",
    })
    assert response.status_code == 201

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (record["id"],),
        )

    store = EvidenceAssessmentStore(database)
    assert store.list_for_knowledge(record["id"], workspace_id="workspace:local-owner", principal_id="principal:owner") == []
    assert store.latest_for_knowledge(record["id"], workspace_id="workspace:local-owner", principal_id="principal:owner") == []



def test_evidence_assessment_creation_enforces_private_parent_authorship(tmp_path):
    from humanity_os.evidence import EvidenceAssessmentStore
    from humanity_os.models import EvidenceAssessment
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "evidence-assessment-private-create.sqlite3"
    client = TestClient(create_app(str(database)))
    record = client.post("/v1/knowledge", json=_knowledge_payload()).json()
    outsider = "principal:evidence-create-outsider"

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'shared' WHERE id = ?",
            (record["id"],),
        )
        connection.execute(
            """UPDATE resource_authorship
               SET visibility = 'personal_private', actor_kind = 'human', actor_id = ?
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (OWNER_PRINCIPAL_ID, record["id"]),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Evidence create outsider', 'active', 'now')""",
            (outsider,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', 'active', 'now')""",
            ("membership:evidence-create-outsider", "workspace:local-owner", outsider),
        )

    store = EvidenceAssessmentStore(database)
    assessment_data = {
        "knowledge_id": record["id"],
        "source_id": "primary",
        "evidence_id": "evidence-1",
        "stance": "supports",
        "status": "review_required",
        "method": "cross_check",
        "notes": "An outsider must not derive an assessment from private knowledge.",
    }
    outsider_assessment = EvidenceAssessment(**assessment_data, actor="system")

    with pytest.raises(ValueError, match="parent is unavailable"):
        store.create(outsider_assessment, workspace_id="workspace:local-owner", actor_id=outsider)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments"
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type = 'evidence_assessments'"""
        ).fetchone()[0] == 0

    owner_assessment = EvidenceAssessment(**assessment_data, actor="owner")
    store.create(owner_assessment, workspace_id="workspace:local-owner", actor_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        authorship = connection.execute(
            """SELECT actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'evidence_assessments' AND resource_id = ?""",
            (owner_assessment.id,),
        ).fetchone()
    assert authorship == ("human", OWNER_PRINCIPAL_ID, "personal_private")

def test_evidence_assessment_routes_reject_known_foreign_workspace_knowledge_id(tmp_path):
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "evidence-assessment-foreign-parent.sqlite3"
    app = _create_app(str(database))
    client = TestClient(app)
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    client.headers.update({
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    })

    owner_record_response = client.post(
        "/v1/knowledge",
        json=_knowledge_payload(),
    )
    assert owner_record_response.status_code == 201
    foreign_knowledge_id = owner_record_response.json()["id"]

    selected_workspace = "workspace:evidence-assessment-selected"
    created_at = "2026-12-19T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                selected_workspace,
                selected_workspace.replace(":", "-"),
                selected_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{selected_workspace}",
                selected_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    selected_headers = {
        "X-Humanity-Workspace": selected_workspace,
        "X-CSRF-Token": csrf_token,
    }
    payload = {
        "knowledge_id": foreign_knowledge_id,
        "source_id": "primary",
        "evidence_id": "evidence-1",
        "stance": "supports",
        "status": "review_required",
        "method": "cross_check",
        "notes": "A foreign-workspace knowledge record must not receive this assessment.",
    }

    create_response = client.post(
        "/v1/evidence-assessments",
        headers=selected_headers,
        json=payload,
    )
    assert create_response.status_code == 404
    list_response = client.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": foreign_knowledge_id},
        headers=selected_headers,
    )
    assert list_response.status_code == 404

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments"
        ).fetchone()[0] == 0
