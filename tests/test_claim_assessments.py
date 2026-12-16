import sqlite3

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.claim_assessments import ClaimAssessmentStore
from humanity_os.models import ClaimAssessment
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


def test_claim_assessment_store_rejects_foreign_workspace_claims(tmp_path):
    database = tmp_path / "claim-assessment-store-scope.sqlite3"
    client = TestClient(create_app(str(database)))
    claim = _claim(client)
    store = ClaimAssessmentStore(database)
    assessment = ClaimAssessment(
        claim_id=claim["id"],
        classification="fact",
        rationale="Must not attach this assessment to another workspace.",
        actor="system",
    )

    with pytest.raises(ValueError, match="same workspace"):
        store.create(assessment, workspace_id="workspace:not-the-claim")

    with sqlite3.connect(database) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE id = ?",
            (assessment.id,),
        ).fetchone()[0]
    assert count == 0
    assert client.get(f"/v1/claims/{claim['id']}/assessments").json() == []


def test_private_claim_assessments_remain_author_scoped_across_history_and_latest(tmp_path):
    database = tmp_path / "private-claim-assessment-scope.sqlite3"
    client = TestClient(create_app(str(database)))
    claim = _claim(client)
    store = ClaimAssessmentStore(database)
    author_id = "principal:local-owner"
    admin_id = "principal:claim-assessment-admin"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Claim Assessment Admin', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (admin_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:claim-assessment-admin', 'workspace:local-owner',
                         ?, 'admin', 'active', '2026-12-15T00:00:00+00:00')""",
            (admin_id,),
        )

    assessment = ClaimAssessment(
        claim_id=claim["id"],
        classification="hypothesis",
        rationale="Private claim review belongs to its author.",
        actor="system",
    )
    store.create(assessment, actor_id=author_id)

    assert [item.id for item in store.list_for_claim(
        claim["id"], workspace_id="workspace:local-owner", principal_id=author_id
    )] == [assessment.id]
    assert store.list_for_claim(
        claim["id"], workspace_id="workspace:local-owner", principal_id=admin_id
    ) == []
    assert store.list_for_claim(
        claim["id"], workspace_id=None, principal_id=author_id
    ) == []
    assert store.list_for_claim(
        claim["id"], workspace_id="workspace:unknown", principal_id=author_id
    ) == []
    assert store.latest_for_claims(
        [claim["id"]], workspace_id="workspace:local-owner", principal_id=author_id
    ) == [assessment]
    assert store.latest_for_claims(
        [claim["id"]], workspace_id="workspace:local-owner", principal_id=admin_id
    ) == []
    assert store.latest_for_claims(
        [claim["id"]], workspace_id=None, principal_id=author_id
    ) == []
    assert store.latest_for_claims(
        [claim["id"]], workspace_id="workspace:unknown", principal_id=author_id
    ) == []

    denied = ClaimAssessment(
        claim_id=claim["id"],
        classification="fact",
        rationale="An admin must not add private assessments for another author.",
        actor="system",
    )
    with pytest.raises(PermissionError, match="visible only to their author"):
        store.create(denied, actor_id=admin_id)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE id = ?", (denied.id,)
        ).fetchone()[0] == 0



def test_claim_assessment_api_hides_private_child_from_workspace_admin(tmp_path):
    database = tmp_path / "private-claim-assessment-api.sqlite3"
    owner_app = create_app(str(database))
    owner_client = TestClient(owner_app)
    claim = _claim(owner_client)
    admin_id = "principal:private-assessment-api-admin"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Assessment API Admin', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (admin_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:local-owner', ?, 'admin', 'active',
                         '2026-12-15T00:00:00+00:00')""",
            ("membership:private-assessment-api-admin", admin_id),
        )

    private_assessment = ClaimAssessment(
        claim_id=claim["id"],
        classification="hypothesis",
        rationale="This private review must not be exposed to workspace administrators.",
        actor="system",
    )
    owner_app.state.claim_assessment_store.create(
        private_assessment, actor_id="principal:local-owner"
    )

    admin_app = _create_app(str(database))
    admin_token, _ = admin_app.state.auth_store.create_session(admin_id)
    admin_client = TestClient(admin_app)
    admin_client.cookies.set("humanity_session", admin_token)

    # The complete non-owner API remains fail-closed until Issue #42 is
    # accepted; neither the parent nor private child may be disclosed.
    visible_claim = admin_client.get(f"/v1/claims/{claim['id']}")
    hidden_history = admin_client.get(
        f"/v1/claims/{claim['id']}/assessments"
    )
    assert visible_claim.status_code == 403
    assert hidden_history.status_code == 403
    assert private_assessment.id not in visible_claim.text
    assert private_assessment.id not in hidden_history.text
    assert private_assessment.rationale not in visible_claim.text
    assert private_assessment.rationale not in hidden_history.text

    owner_token, _ = owner_app.state.auth_store.create_session("principal:local-owner")
    owner_client.cookies.set("humanity_session", owner_token)
    owner_history = owner_client.get(
        f"/v1/claims/{claim['id']}/assessments"
    )
    assert owner_history.status_code == 200
    assert [item["id"] for item in owner_history.json()] == [private_assessment.id]
