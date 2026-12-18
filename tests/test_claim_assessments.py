import sqlite3

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def _claim(client):
    record = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Reviewed proposition",
        "content": "A proposition awaiting human review.",
    }).json()
    claim = client.post("/v1/claims", json={
        "knowledge_id": record["id"],
        "statement": "The reviewed proposition",
    })
    assert claim.status_code == 201
    return claim.json()



# Existing API behavior tests explicitly opt into the isolated, loopback-only
# anonymous mode. Production create_app() remains authenticated by default.
def create_app(*args, **kwargs):
    kwargs["allow_unauthenticated_local"] = True
    return _create_app(*args, **kwargs)


class TestClient(_TestClient):
    def __init__(self, app, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)


def test_claim_assessment_is_explicit_and_append_only(tmp_path):
    database = tmp_path / "claim-assessment.sqlite3"
    client = TestClient(create_app(str(database)))
    claim = _claim(client)

    first = client.post(
        f"/v1/claims/{claim['id']}/assessments",
        json={"classification": "hypothesis", "rationale": "Evidence is incomplete."},
    )
    assert first.status_code == 201
    assert first.json()["classification"] == "hypothesis"

    second = client.post(
        f"/v1/claims/{claim['id']}/assessments",
        json={"classification": "fact", "rationale": "Reviewed against primary records."},
    )
    assert second.status_code == 201
    history = client.get(f"/v1/claims/{claim['id']}/assessments").json()
    assert [item["classification"] for item in history] == ["fact", "hypothesis"]

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE claim_assessments SET payload = '{}' WHERE id = ?",
                (second.json()["id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM claim_assessments WHERE id = ?", (second.json()["id"],)
            )


def test_reasoning_includes_latest_human_assessment_without_inference(tmp_path):
    client = TestClient(create_app(str(tmp_path / "claim-assessment-reasoning.sqlite3")))
    claim = _claim(client)

    no_assessment = client.post("/v1/reasoning/runs", json={
        "query": "Explain without a classification",
        "root_claim_id": claim["id"],
    }).json()
    assert no_assessment["claim_assessments"] == []

    client.post(
        f"/v1/claims/{claim['id']}/assessments",
        json={"classification": "assumption", "rationale": "Used provisionally pending review."},
    )
    client.post(
        f"/v1/claims/{claim['id']}/assessments",
        json={"classification": "unknown", "rationale": "Available evidence does not settle it."},
    )

    run = client.post("/v1/reasoning/runs", json={
        "query": "Explain with reviewed epistemic status",
        "root_claim_id": claim["id"],
    }).json()
    assert len(run["claim_assessments"]) == 1
    assert run["claim_assessments"][0]["classification"] == "unknown"
    assert run["claim_assessments"][0]["rationale"] == "Available evidence does not settle it."
    assert any("human assessments" in item for item in run["limitations"])


def test_claim_assessments_are_verified_and_restored_with_backup(tmp_path):
    database = tmp_path / "claim-assessment-backup.sqlite3"
    backup = tmp_path / "claim-assessment-backup-copy.sqlite3"
    client = TestClient(create_app(str(database)))
    claim = _claim(client)
    assessment = client.post(
        f"/v1/claims/{claim['id']}/assessments",
        json={"classification": "fact", "rationale": "Owner reviewed the source."},
    ).json()

    store = KnowledgeStore(database)
    store.backup(backup)
    assert store.verify_backup(backup) == 1
    restored = TestClient(create_app(str(backup)))
    history = restored.get(f"/v1/claims/{claim['id']}/assessments").json()
    assert history[0]["id"] == assessment["id"]
    assert history[0]["classification"] == "fact"


def _source_backed_claim(client, title, uri):
    record = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": title,
        "content": "A proposition with declared evidence.",
        "sources": [{
            "id": "source-1",
            "uri": uri,
            "title": "Declared source",
            "publisher": "Publisher",
        }],
        "evidence": [{
            "id": "evidence-1",
            "source_id": "source-1",
            "relation": "supports",
            "excerpt": "A bounded excerpt.",
        }],
    }).json()
    return client.post("/v1/claims", json={
        "knowledge_id": record["id"],
        "statement": title,
        "evidence_ids": ["evidence-1"],
    }).json()


def test_reasoning_comparison_reports_shared_and_unique_claims_and_source_uris(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-comparison.sqlite3")))
    first = _source_backed_claim(client, "Alternative A", "https://example.org/a")
    second = _source_backed_claim(client, "Alternative B", "https://example.org/b")
    common = _source_backed_claim(client, "Shared evidence", "https://example.org/shared")

    for root in (first, second):
        response = client.post("/v1/claim-relations", json={
            "source_claim_id": root["id"],
            "target_claim_id": common["id"],
            "relation": "supports",
            "rationale": "Both alternatives connect to this proposition.",
        })
        assert response.status_code == 201

    compared = client.post("/v1/reasoning/compare", json={
        "query": "Compare two alternative explanations",
        "root_claim_ids": [first["id"], second["id"]],
        "max_depth": 1,
    })
    assert compared.status_code == 201
    result = compared.json()
    assert result["shared_claim_ids"] == [common["id"]]
    assert result["unique_claim_ids"][first["id"]] == [first["id"]]
    assert result["unique_claim_ids"][second["id"]] == [second["id"]]
    assert result["shared_source_uris"] == ["https://example.org/shared"]
    assert result["unique_source_uris"][first["id"]] == ["https://example.org/a"]
    assert result["unique_source_uris"][second["id"]] == ["https://example.org/b"]
    assert len(result["runs"]) == 2
    assert any("not a ranking" in item for item in result["limitations"])


def test_reasoning_comparison_rejects_duplicate_or_missing_roots_without_partial_runs(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-comparison-validation.sqlite3")))
    claim = _claim(client)
    duplicate = client.post("/v1/reasoning/compare", json={
        "query": "Invalid duplicate roots",
        "root_claim_ids": [claim["id"], claim["id"]],
    })
    assert duplicate.status_code == 422
    missing = client.post("/v1/reasoning/compare", json={
        "query": "Invalid missing root",
        "root_claim_ids": [claim["id"], "missing"],
    })
    assert missing.status_code == 404
    runs = client.get("/v1/reasoning/runs/" + "missing")
    assert runs.status_code == 404


def test_assessment_store_creation_requires_explicit_workspace_before_database_access(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.evidence import EvidenceAssessmentStore
    from humanity_os.models import ClaimAssessment, EvidenceAssessment

    claim_store = ClaimAssessmentStore(tmp_path / "claim-assessment-null-scope.sqlite3")
    evidence_store = EvidenceAssessmentStore(tmp_path / "evidence-assessment-null-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("Unscoped assessment creation must not open SQLite")

    monkeypatch.setattr(claim_store, "_connect", unexpected_database_access)
    monkeypatch.setattr(evidence_store, "_connect", unexpected_database_access)
    now = datetime.now(UTC)
    claim_assessment = ClaimAssessment.model_construct(
        id="assessment-test", claim_id="claim-test", assessed_at=now
    )
    evidence_assessment = EvidenceAssessment.model_construct(
        id="evidence-assessment-test", knowledge_id="knowledge-test",
        source_id="source-test", assessed_at=now,
    )

    with pytest.raises(ValueError, match="explicit workspace scope"):
        claim_store.create(claim_assessment, workspace_id=None, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace and actor identity"):
        evidence_store.create(evidence_assessment, workspace_id=None, actor_id=OWNER_PRINCIPAL_ID)


@pytest.mark.parametrize("method_name, args", [
    ("list_for_claim", ("claim-test",)),
    ("latest_for_claims", (["claim-test"],)),
])
def test_claim_assessment_reads_reject_explicit_null_scope_before_database_access(
    tmp_path, monkeypatch, method_name, args
):
    from humanity_os.claim_assessments import ClaimAssessmentStore

    store = ClaimAssessmentStore(tmp_path / "claim-assessment-null-read.sqlite3")

    def unexpected_database_access():
        raise AssertionError("Unscoped assessment reads must not open SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    method = getattr(store, method_name)

    with pytest.raises(ValueError, match="explicit workspace scope"):
        method(*args, workspace_id=None, principal_id=None)


def test_claim_assessment_route_does_not_resolve_foreign_workspace_parent_id(tmp_path):
    database = tmp_path / "claim-assessment-route-workspaces.sqlite3"
    app = create_app(str(database))
    client = TestClient(app)
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    workspace_id = "workspace:claim-assessment-route-isolated"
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
        json={
            "kind": "claim",
            "title": "Foreign workspace assessment parent",
            "content": "A claim stored in the selected workspace.",
        },
    )
    assert record_response.status_code == 201
    claim_response = client.post(
        "/v1/claims",
        headers=selected_headers,
        json={
            "knowledge_id": record_response.json()["id"],
            "statement": "A claim in the selected workspace",
        },
    )
    assert claim_response.status_code == 201
    claim_id = claim_response.json()["id"]

    assessment_response = client.post(
        f"/v1/claims/{claim_id}/assessments",
        headers=selected_headers,
        json={
            "classification": "hypothesis",
            "rationale": "Created in the selected workspace.",
        },
    )
    assert assessment_response.status_code == 201
    expected_assessment = assessment_response.json()

    owner_scope = client.get(
        f"/v1/claims/{claim_id}/assessments",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_scope.status_code == 404

    selected_scope = client.get(
        f"/v1/claims/{claim_id}/assessments",
        headers=selected_headers,
    )
    assert selected_scope.status_code == 200
    assert [item["id"] for item in selected_scope.json()] == [expected_assessment["id"]]


def test_claim_assessments_inherit_private_claim_authorship(tmp_path):
    from datetime import UTC, datetime

    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.models import ClaimAssessment

    database = tmp_path / "private-claim-assessments.sqlite3"
    client = TestClient(create_app(str(database)))
    claim = _claim(client)
    assessment = ClaimAssessment(
        id="assessment-private-claim",
        claim_id=claim["id"],
        actor="owner",
        assessed_at=datetime.now(UTC),
        classification="hypothesis",
        rationale="Must inherit the claim's private authorship.",
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'shared' WHERE id = ?",
            (claim["knowledge_id"],),
        )
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (claim["knowledge_id"],),
        )
        connection.execute(
            """UPDATE resource_authorship
               SET visibility = 'personal_private', actor_kind = 'human', actor_id = ?
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (OWNER_PRINCIPAL_ID, claim["id"]),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:claim-assessment-outsider', 'human',
                       'Assessment outsider', 'active', 'now')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:claim-assessment-outsider', ?,
                   'principal:claim-assessment-outsider', 'admin', 'active', 'now'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    store = ClaimAssessmentStore(database)
    store.create(assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    outsider = "principal:claim-assessment-outsider"

    assert store.list_for_claim(claim["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=outsider) == []
    assert store.latest_for_claims([claim["id"]], workspace_id=OWNER_WORKSPACE_ID, principal_id=outsider) == []
    assert [item.id for item in store.list_for_claim(
        claim["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )] == [assessment.id]

    rejected = assessment.model_copy(update={"id": "assessment-outsider-attempt"})
    with pytest.raises(ValueError, match="parent is unavailable"):
        store.create(rejected, workspace_id=OWNER_WORKSPACE_ID, actor_id=outsider)
    with sqlite3.connect(database) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE claim_id = ?",
            (claim["id"],),
        ).fetchone()[0]
    assert count == 1


def test_claim_assessment_reads_hide_missing_claim_authorship(tmp_path):
    from datetime import UTC, datetime

    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.models import ClaimAssessment

    database = tmp_path / "missing-claim-assessment-authorship.sqlite3"
    client = TestClient(create_app(str(database)))
    claim = _claim(client)
    assessment = ClaimAssessment(
        id="assessment-missing-claim-author",
        claim_id=claim["id"],
        actor="owner",
        assessed_at=datetime.now(UTC),
        classification="hypothesis",
        rationale="Must not be visible without claim authorship.",
    )
    store = ClaimAssessmentStore(database)
    store.create(assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (claim["id"],),
        )

    assert store.list_for_claim(claim["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.latest_for_claims([claim["id"]], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []


def test_claim_assessments_inherit_personal_private_knowledge_authorship(tmp_path):
    from datetime import UTC, datetime

    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.models import ClaimAssessment

    database = tmp_path / "private-knowledge-claim-assessments.sqlite3"
    client = TestClient(create_app(str(database)))
    claim = _claim(client)
    assessment = ClaimAssessment(
        id="assessment-private-knowledge",
        claim_id=claim["id"],
        actor="owner",
        assessed_at=datetime.now(UTC),
        classification="hypothesis",
        rationale="Must inherit private authorship even if legacy visibility says shared.",
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE knowledge SET visibility = 'shared' WHERE id = ?",
            (claim["knowledge_id"],),
        )
        connection.execute(
            """UPDATE resource_authorship
               SET visibility = 'personal_private', actor_kind = 'human', actor_id = ?
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (OWNER_PRINCIPAL_ID, claim["knowledge_id"]),
        )
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (claim["id"],),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:knowledge-assessment-outsider', 'human',
                       'Knowledge assessment outsider', 'active', 'now')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:knowledge-assessment-outsider', ?,
                   'principal:knowledge-assessment-outsider', 'admin', 'active', 'now'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    store = ClaimAssessmentStore(database)
    store.create(assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    outsider = "principal:knowledge-assessment-outsider"
    assert store.list_for_claim(claim["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=outsider) == []
    assert store.latest_for_claims([claim["id"]], workspace_id=OWNER_WORKSPACE_ID, principal_id=outsider) == []
    assert [item.id for item in store.list_for_claim(
        claim["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )] == [assessment.id]



def test_claim_assessment_creation_fails_closed_when_claim_authorship_is_missing(tmp_path):
    from datetime import UTC, datetime

    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.models import ClaimAssessment

    database = tmp_path / "missing-claim-assessment-parent-authorship.sqlite3"
    client = TestClient(create_app(str(database)))
    claim = _claim(client)
    assessment = ClaimAssessment(
        id="assessment-missing-parent-authorship",
        claim_id=claim["id"],
        actor="owner",
        assessed_at=datetime.now(UTC),
        classification="hypothesis",
        rationale="Creation must fail closed when the parent claim has no authorship record.",
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'claims' AND resource_id = ?""",
            (claim["id"],),
        )

    store = ClaimAssessmentStore(database)
    with pytest.raises(ValueError, match="parent is unavailable"):
        store.create(assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE id = ?",
            (assessment.id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type = 'claim_assessments' AND resource_id = ?""",
            (assessment.id,),
        ).fetchone()[0] == 0


@pytest.mark.parametrize("source_id", ["missing-source", "source-from-another-record"])
def test_evidence_assessment_creation_rejects_source_outside_knowledge_record(
    tmp_path, source_id
):
    from datetime import UTC, datetime

    from humanity_os.evidence import EvidenceAssessmentStore
    from humanity_os.models import EvidenceAssessment

    database = tmp_path / "evidence-assessment-source-parent.sqlite3"
    client = TestClient(create_app(str(database)))

    def create_source_backed_knowledge(title, source_id, uri):
        response = client.post("/v1/knowledge", json={
            "kind": "claim",
            "title": title,
            "content": "A source-backed knowledge record.",
            "sources": [{"id": source_id, "uri": uri}],
        })
        assert response.status_code == 201
        return response.json()

    parent = create_source_backed_knowledge(
        "Assessment parent", "declared-source", "https://example.org/declared"
    )
    foreign = create_source_backed_knowledge(
        "Different parent", "source-from-another-record", "https://example.org/foreign"
    )
    assert foreign["id"] != parent["id"]

    assessment = EvidenceAssessment(
        id="invalid-source-assessment",
        knowledge_id=parent["id"],
        source_id=source_id,
        actor="owner",
        assessed_at=datetime.now(UTC),
        stance="supports",
        status="assessed",
        method="manual",
        notes="Must reject a source not declared by the selected knowledge record.",
    )
    store = EvidenceAssessmentStore(database)

    with pytest.raises(ValueError, match="source is unavailable"):
        store.create(assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments WHERE id = ?",
            (assessment.id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type = 'evidence_assessments' AND resource_id = ?""",
            (assessment.id,),
        ).fetchone()[0] == 0


def test_evidence_assessment_creation_accepts_declared_source_and_evidence_pair(tmp_path):
    from datetime import UTC, datetime

    from humanity_os.evidence import EvidenceAssessmentStore
    from humanity_os.models import EvidenceAssessment

    database = tmp_path / "evidence-assessment-valid-source-parent.sqlite3"
    client = TestClient(create_app(str(database)))
    response = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Valid assessment parent",
        "content": "A source-backed knowledge record.",
        "sources": [{"id": "declared-source", "uri": "https://example.org/declared"}],
        "evidence": [{
            "id": "declared-evidence",
            "source_id": "declared-source",
            "relation": "supports",
            "excerpt": "A supporting excerpt.",
        }],
    })
    assert response.status_code == 201
    record = response.json()
    assessment = EvidenceAssessment(
        id="valid-source-assessment",
        knowledge_id=record["id"],
        source_id="declared-source",
        evidence_id="declared-evidence",
        actor="owner",
        assessed_at=datetime.now(UTC),
        stance="supports",
        status="assessed",
        method="manual",
        notes="The source and evidence are declared by this knowledge record.",
    )

    created = EvidenceAssessmentStore(database).create(
        assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    assert created.id == assessment.id
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments WHERE id = ?",
            (assessment.id,),
        ).fetchone()[0] == 1
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type = 'evidence_assessments' AND resource_id = ?""",
            (assessment.id,),
        ).fetchone()[0] == 1


def test_evidence_assessment_creation_fails_closed_when_knowledge_authorship_is_missing(tmp_path):
    from datetime import UTC, datetime

    from humanity_os.evidence import EvidenceAssessmentStore
    from humanity_os.models import EvidenceAssessment

    database = tmp_path / "missing-evidence-assessment-parent-authorship.sqlite3"
    client = TestClient(create_app(str(database)))
    response = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Evidence assessment parent",
        "content": "A source-backed knowledge record.",
        "sources": [{"id": "declared-source", "uri": "https://example.org/source"}],
    })
    assert response.status_code == 201
    knowledge = response.json()
    assessment = EvidenceAssessment(
        id="assessment-missing-knowledge-author",
        knowledge_id=knowledge["id"],
        source_id="declared-source",
        actor="owner",
        assessed_at=datetime.now(UTC),
        stance="supports",
        status="assessed",
        method="manual",
        notes="Creation must fail closed when parent authorship is missing.",
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'knowledge' AND resource_id = ?""",
            (knowledge["id"],),
        )

    store = EvidenceAssessmentStore(database)
    with pytest.raises(ValueError, match="parent is unavailable"):
        store.create(assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments WHERE id = ?",
            (assessment.id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type = 'evidence_assessments' AND resource_id = ?""",
            (assessment.id,),
        ).fetchone()[0] == 0


@pytest.mark.parametrize("method_name, args", [
    ("list_for_claim", ("claim:missing",)),
    ("latest_for_claims", (["claim:missing"],)),
])
def test_claim_assessment_reads_require_explicit_workspace_and_principal(tmp_path, monkeypatch, method_name, args):
    from humanity_os.claim_assessments import ClaimAssessmentStore

    store = ClaimAssessmentStore(tmp_path / "claim-assessment-omitted-read-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("Omitted scope must be rejected before opening SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    method = getattr(store, method_name)
    with pytest.raises(TypeError):
        method(*args)
    with pytest.raises(TypeError):
        method(*args, workspace_id=OWNER_WORKSPACE_ID)


def test_claim_assessment_create_requires_explicit_workspace_and_actor(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.models import ClaimAssessment

    store = ClaimAssessmentStore(tmp_path / "claim-assessment-omitted-create-scope.sqlite3")
    assessment = ClaimAssessment.model_construct(
        id="assessment-omitted-scope", claim_id="claim:missing", assessed_at=datetime.now(UTC)
    )

    def unexpected_database_access():
        raise AssertionError("Omitted scope must be rejected before opening SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(TypeError):
        store.create(assessment)
    with pytest.raises(TypeError):
        store.create(assessment, workspace_id=OWNER_WORKSPACE_ID)


@pytest.mark.parametrize("actor_id", [None, ""])
def test_claim_assessment_creation_rejects_missing_actor_before_database_access(
    tmp_path, monkeypatch, actor_id
):
    from datetime import UTC, datetime

    from humanity_os.claim_assessments import ClaimAssessmentStore
    from humanity_os.models import ClaimAssessment

    store = ClaimAssessmentStore(tmp_path / "claim-assessment-missing-actor.sqlite3")
    assessment = ClaimAssessment.model_construct(
        id="assessment-missing-actor",
        claim_id="claim:missing",
        assessed_at=datetime.now(UTC),
    )

    def unexpected_database_access():
        raise AssertionError("Missing actor identity must be rejected before opening SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(ValueError, match="explicit actor identity"):
        store.create(
            assessment,
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=actor_id,
        )
