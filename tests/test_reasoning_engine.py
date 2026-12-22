import sqlite3
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from threading import Barrier

import pytest
from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.models import ClaimNode, ClaimRelation
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def _record(
    client, title, scope="test-scope", temporal_scope="2026", visibility="private"
):
    created = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": title,
        "content": "A source-backed proposition.",
        "visibility": visibility,
        "sources": [{
            "id": "source-1",
            "uri": "https://example.org/" + title.lower().replace(" ", "-"),
            "title": "Primary source",
            "publisher": "Example publisher",
        }],
        "evidence": [{
            "id": "evidence-1",
            "source_id": "source-1",
            "relation": "supports",
            "excerpt": "A short supporting excerpt.",
            "locator": "page 2",
        }],
    })
    assert created.status_code == 201
    return created.json()


def _claim(client, record, statement, scope="test-scope", temporal_scope="2026"):
    response = client.post("/v1/claims", json={
        "knowledge_id": record["id"],
        "statement": statement,
        "scope": scope,
        "temporal_scope": temporal_scope,
        "evidence_ids": ["evidence-1"],
    })
    assert response.status_code == 201
    return response.json()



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

    def post(self, url, *args, **kwargs):
        # Reasoning creation now requires an authenticated, explicitly scoped
        # request. Keep the historical API behavior tests on that real boundary.
        path = str(url).split("?", 1)[0]
        if path in {"/v1/reasoning/runs", "/v1/reasoning/compare"}:
            token, csrf = self.app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
            self.cookies.set("humanity_session", token)
            headers = dict(kwargs.get("headers") or {})
            headers.setdefault("X-CSRF-Token", csrf)
            headers.setdefault("X-Humanity-Workspace", OWNER_WORKSPACE_ID)
            kwargs["headers"] = headers
        return super().post(url, *args, **kwargs)


def _authenticate_owner(client):
    token, _csrf = client.app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)


def test_reasoning_run_traverses_typed_edges_and_returns_evidence_paths(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning.sqlite3")))
    first_record = _record(client, "First")
    second_record = _record(client, "Second")
    first = _claim(client, first_record, "First proposition")
    second = _claim(client, second_record, "Second proposition")
    edge = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "supports",
        "rationale": "The first proposition supports the second.",
    })
    assert edge.status_code == 201

    result = client.post("/v1/reasoning/runs", json={
        "query": "Explain the proposition",
        "root_claim_id": first["id"],
        "max_depth": 2,
        "max_nodes": 10,
    })
    assert result.status_code == 201
    run = result.json()
    assert {item["id"] for item in run["claims"]} == {first["id"], second["id"]}
    assert run["paths"] == [[first["id"]], [first["id"], second["id"]]]
    assert run["relations"][0]["id"] == edge.json()["id"]
    assert {item["source_id"] for item in run["evidence"]} == {"source-1"}
    assert run["evidence"][0]["locator"] == "page 2"
    assert "This is a graph explanation, not a proof of truth." in run["limitations"]
    run_url = "/v1/reasoning/runs/" + run["id"]
    anonymous = _TestClient(client.app, client=("127.0.0.1", 50001))
    assert anonymous.get(run_url).status_code == 404
    assert client.get(run_url).json() == run




def test_reasoning_run_and_comparison_fail_closed_without_request_scope(tmp_path):
    database = tmp_path / "reasoning-explicit-scope.sqlite3"
    app = create_app(str(database))
    setup = TestClient(app)
    first_record = _record(setup, "Scoped first")
    second_record = _record(setup, "Scoped second")
    first = _claim(setup, first_record, "First scoped proposition")
    second = _claim(setup, second_record, "Second scoped proposition")

    anonymous = _TestClient(app, client=("127.0.0.1", 50002))
    run_payload = {
        "query": "Explain without implicit owner scope",
        "root_claim_id": first["id"],
    }
    compare_payload = {
        "query": "Compare without implicit owner scope",
        "root_claim_ids": [first["id"], second["id"]],
    }
    with sqlite3.connect(database) as connection:
        before = connection.execute("SELECT COUNT(*) FROM reasoning_runs").fetchone()[0]

    denied_run = anonymous.post("/v1/reasoning/runs", json=run_payload)
    denied_compare = anonymous.post("/v1/reasoning/compare", json=compare_payload)
    assert denied_run.status_code == 404
    assert denied_compare.status_code == 404

    with sqlite3.connect(database) as connection:
        after = connection.execute("SELECT COUNT(*) FROM reasoning_runs").fetchone()[0]
    assert after == before

    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    authenticated = _TestClient(app, client=("127.0.0.1", 50003))
    authenticated.cookies.set("humanity_session", token)
    headers = {
        "X-CSRF-Token": csrf,
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
    }
    assert authenticated.post(
        "/v1/reasoning/runs", json=run_payload, headers=headers
    ).status_code == 201
    assert authenticated.post(
        "/v1/reasoning/compare", json=compare_payload, headers=headers
    ).status_code == 201


def test_reasoning_respects_exact_scope_and_temporal_filters(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-filters.sqlite3")))
    record = _record(client, "Filter root")
    other_record = _record(client, "Other scope")
    root = _claim(client, record, "Root proposition")
    wrong_scope = _claim(client, other_record, "Other proposition", scope="different")
    client.post("/v1/claim-relations", json={
        "source_claim_id": root["id"],
        "target_claim_id": wrong_scope["id"],
        "relation": "supports",
        "rationale": "A relation crossing scopes.",
    })

    result = client.post("/v1/reasoning/runs", json={
        "query": "Only the requested scope",
        "root_claim_id": root["id"],
        "scope": "test-scope",
        "temporal_scope": "2026",
    })
    assert result.status_code == 201
    assert [item["id"] for item in result.json()["claims"]] == [root["id"]]

    invalid_root = client.post("/v1/reasoning/runs", json={
        "query": "Mismatched root",
        "root_claim_id": root["id"],
        "temporal_scope": "2025",
    })
    assert invalid_root.status_code == 422


def test_reasoning_depth_and_node_limits_are_enforced(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-bounds.sqlite3")))
    record = _record(client, "Bounded")
    claims = [_claim(client, record, f"Claim {index}") for index in range(4)]
    for source, target in pairwise(claims):
        response = client.post("/v1/claim-relations", json={
            "source_claim_id": source["id"],
            "target_claim_id": target["id"],
            "relation": "depends_on",
            "rationale": "A bounded dependency edge.",
        })
        assert response.status_code == 201

    result = client.post("/v1/reasoning/runs", json={
        "query": "Bound traversal",
        "root_claim_id": claims[0]["id"],
        "max_depth": 1,
        "max_nodes": 2,
    })
    assert result.status_code == 201
    assert len(result.json()["claims"]) == 2
    assert len(result.json()["paths"]) == 2
    assert any("node limit was reached" in item for item in result.json()["limitations"])


def test_only_explicit_contradiction_edges_are_reported_as_candidates(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-conflicts.sqlite3")))
    record = _record(client, "Conflict")
    first = _claim(client, record, "A proposition")
    second = _claim(client, record, "An opposing proposition")
    edge = client.post("/v1/claim-relations", json={
        "source_claim_id": first["id"],
        "target_claim_id": second["id"],
        "relation": "contradicts",
        "rationale": "A reviewer marked these as potentially inconsistent.",
    }).json()

    result = client.post("/v1/reasoning/runs", json={
        "query": "Inspect contradiction",
        "root_claim_id": first["id"],
    })
    assert result.status_code == 201
    assert result.json()["contradiction_candidates"] == [edge["id"]]


def test_reasoning_runs_are_append_only_and_backup_verified(tmp_path):
    database = tmp_path / "reasoning.sqlite3"
    backup = tmp_path / "reasoning-backup.sqlite3"
    client = TestClient(create_app(str(database)))
    record = _record(client, "Immutable run")
    claim = _claim(client, record, "A proposition")
    run = client.post("/v1/reasoning/runs", json={
        "query": "Record an explanation",
        "root_claim_id": claim["id"],
    }).json()

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE reasoning_runs SET payload = '{}' WHERE id = ?", (run["id"],)
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM reasoning_runs WHERE id = ?", (run["id"],))

    store = KnowledgeStore(database)
    store.backup(backup)
    assert store.verify_backup(backup) == 1
    restored = TestClient(create_app(str(backup)))
    run_url = "/v1/reasoning/runs/" + run["id"]
    restored.cookies.delete("humanity_session")
    assert restored.get(run_url).status_code == 404
    _authenticate_owner(restored)
    assert restored.get(run_url).status_code == 200


def test_reasoning_rejects_missing_root_and_oversized_limits(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-validation.sqlite3")))
    missing = client.post("/v1/reasoning/runs", json={
        "query": "Missing root",
        "root_claim_id": "absent",
    })
    assert missing.status_code == 404
    oversized = client.post("/v1/reasoning/runs", json={
        "query": "Too deep",
        "root_claim_id": "absent",
        "max_depth": 99,
    })
    assert oversized.status_code == 422


def test_reasoning_run_carries_latest_human_evidence_assessment(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-assessments.sqlite3")))
    record = _record(client, "Assessed evidence")
    claim = _claim(client, record, "A proposition with reviewed evidence")

    first = client.post("/v1/evidence-assessments", json={
        "knowledge_id": record["id"],
        "source_id": "source-1",
        "evidence_id": "evidence-1",
        "stance": "supports",
        "status": "review_required",
        "method": "automated_triage",
        "notes": "Automated triage found a possible supporting passage; human review remains required.",
    })
    assert first.status_code == 201
    second = client.post("/v1/evidence-assessments", json={
        "knowledge_id": record["id"],
        "source_id": "source-1",
        "evidence_id": "evidence-1",
        "stance": "refutes",
        "status": "assessed",
        "method": "manual",
        "notes": "Manual review found the excerpt does not support the proposition.",
    })
    assert second.status_code == 201

    result = client.post("/v1/reasoning/runs", json={
        "query": "Explain the assessed proposition",
        "root_claim_id": claim["id"],
    })
    assert result.status_code == 201
    evidence = result.json()["evidence"]
    assert len(evidence) == 1
    assert evidence[0]["assessments"] == [second.json()]
    assert evidence[0]["assessments"][0]["stance"] == "refutes"
    assert evidence[0]["assessments"][0]["status"] == "assessed"


def test_reasoning_run_includes_bounded_source_independence_report(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-independence.sqlite3")))
    record = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Dependent publications",
        "content": "Two publications repeat the same upstream source.",
        "sources": [
            {"id": "primary", "uri": "https://example.org/original", "source_type": "primary"},
            {"id": "copy-a", "uri": "https://example.net/reprint-a", "derived_from_source_ids": ["primary"]},
            {"id": "copy-b", "uri": "https://example.com/reprint-b", "derived_from_source_ids": ["primary"]},
        ],
        "evidence": [
            {"id": "evidence-a", "source_id": "copy-a", "relation": "supports", "excerpt": "Repeated text A"},
            {"id": "evidence-b", "source_id": "copy-b", "relation": "supports", "excerpt": "Repeated text B"},
        ],
    })
    assert record.status_code == 201
    claim = client.post("/v1/claims", json={
        "knowledge_id": record.json()["id"],
        "statement": "The publications share an upstream source.",
        "evidence_ids": ["evidence-a", "evidence-b"],
    })
    assert claim.status_code == 201

    result = client.post("/v1/reasoning/runs", json={
        "query": "Inspect evidence dependence",
        "root_claim_id": claim.json()["id"],
    })

    assert result.status_code == 201
    report = result.json()["evidence_independence"]
    assert report["knowledge_ids"] == [record.json()["id"]]
    assert len(report["dependent_clusters"]) == 1
    assert report["dependent_clusters"][0]["root_source_ids"] == ["primary"]
    assert set(report["dependent_clusters"][0]["member_source_ids"]) == {
        "primary", "copy-a", "copy-b"
    }
    statuses = {item["source_id"]: item["independence_status"] for item in report["sources"]}
    assert statuses["copy-a"] == "derived_dependency"
    assert statuses["copy-b"] == "derived_dependency"
    assert statuses["primary"] == "unknown"


def test_reasoning_comparison_profiles_evidence_without_truth_ranking(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-comparison-profiles.sqlite3")))
    record = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Competing hypotheses evidence",
        "content": "Two hypotheses reference overlapping evidence.",
        "sources": [
            {"id": "source-1", "uri": "https://example.org/shared", "title": "Shared source"},
            {"id": "source-2", "uri": "https://example.net/unique", "title": "Additional source"},
        ],
        "evidence": [
            {"id": "evidence-1", "source_id": "source-1", "relation": "supports", "excerpt": "Shared evidence"},
            {"id": "evidence-2", "source_id": "source-2", "relation": "supports", "excerpt": "Additional evidence"},
        ],
    })
    assert record.status_code == 201
    first = client.post("/v1/claims", json={
        "knowledge_id": record.json()["id"],
        "statement": "Hypothesis A",
        "evidence_ids": ["evidence-1"],
    })
    second = client.post("/v1/claims", json={
        "knowledge_id": record.json()["id"],
        "statement": "Hypothesis B",
        "evidence_ids": ["evidence-1", "evidence-2"],
    })
    assert first.status_code == second.status_code == 201
    for claim, classification in [
        (first.json(), "assumption"),
        (second.json(), "hypothesis"),
    ]:
        assessment = client.post(
            "/v1/claims/" + claim["id"] + "/assessments",
            json={"classification": classification,
                "rationale": "Owner classification for the comparison fixture.",
            },
        )
        assert assessment.status_code == 201
    for evidence_id, source_id, stance, status in [
        ("evidence-1", "source-1", "supports", "assessed"),
        ("evidence-2", "source-2", "refutes", "review_required"),
    ]:
        response = client.post("/v1/evidence-assessments", json={
            "knowledge_id": record.json()["id"],
            "source_id": source_id,
            "evidence_id": evidence_id,
            "stance": stance,
            "status": status,
            "method": "manual" if status == "assessed" else "automated_triage",
            "notes": "Recorded evidence review state for comparison.",
        })
        assert response.status_code == 201

    comparison = client.post("/v1/reasoning/compare", json={
        "query": "Compare the competing hypotheses",
        "root_claim_ids": [first.json()["id"], second.json()["id"]],
    })

    assert comparison.status_code == 201
    body = comparison.json()
    shared = record.json()["id"] + ":evidence-1"
    unique = record.json()["id"] + ":evidence-2"
    assert body["shared_evidence_ids"] == [shared]
    assert body["unique_evidence_ids"][first.json()["id"]] == []
    assert body["unique_evidence_ids"][second.json()["id"]] == [unique]
    profile_a = body["evidence_profiles"][first.json()["id"]]
    profile_b = body["evidence_profiles"][second.json()["id"]]
    assert profile_a["claim_classifications"] == {"assumption": 1}
    assert profile_b["claim_classifications"] == {"hypothesis": 1}
    assert profile_a["assessed_evidence_link_count"] == 1
    assert profile_a["review_required_evidence_link_count"] == 0
    assert profile_b["assessed_evidence_link_count"] == 1
    assert profile_b["review_required_evidence_link_count"] == 1
    assert profile_b["evidence_stance_counts"] == {"refutes": 1, "supports": 1}
    assert "ranking" in body["limitations"][0]
    assert "correctness" in body["limitations"][1]


def test_reasoning_detects_structured_opposite_polarity_candidates(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-structured-contradictions.sqlite3")))
    record_a = _record(client, "Affirmed structured claim")
    record_b = _record(client, "Negated structured claim")
    first = client.post("/v1/claims", json={
        "knowledge_id": record_a["id"],
        "statement": "The service is available.",
        "subject": "Service",
        "predicate": "available",
        "object": "region A",
        "polarity": "affirmed",
        "scope": "region A",
        "temporal_scope": "2026-Q4",
        "evidence_ids": ["evidence-1"],
    })
    second = client.post("/v1/claims", json={
        "knowledge_id": record_b["id"],
        "statement": "The service is not available.",
        "subject": " service ",
        "predicate": "AVAILABLE",
        "object": "REGION A",
        "polarity": "negated",
        "scope": "region A",
        "temporal_scope": "2026-Q4",
        "evidence_ids": ["evidence-1"],
    })
    assert first.status_code == second.status_code == 201
    edge = client.post("/v1/claim-relations", json={
        "source_claim_id": first.json()["id"],
        "target_claim_id": second.json()["id"],
        "relation": "supports",
        "rationale": "Connect both propositions for comparison.",
    })
    assert edge.status_code == 201

    result = client.post("/v1/reasoning/runs", json={
        "query": "Inspect structured polarity",
        "root_claim_id": first.json()["id"],
        "max_depth": 1,
    })

    assert result.status_code == 201
    candidates = result.json()["potential_contradictions"]
    assert len(candidates) == 1
    assert candidates[0]["left_claim_id"] == first.json()["id"]
    assert candidates[0]["right_claim_id"] == second.json()["id"]
    assert candidates[0]["basis"] == "exact_structured_match_opposite_polarity"
    assert result.json()["contradiction_candidates"] == []


def test_reasoning_separates_temporal_variants_from_contradictions(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-temporal-variants.sqlite3")))
    record_a = _record(client, "Earlier-period service claim")
    record_b = _record(client, "Later-period service claim")
    first = client.post("/v1/claims", json={
        "knowledge_id": record_a["id"],
        "statement": "The service is available in the earlier period.",
        "subject": "Service",
        "predicate": "available",
        "object": "region A",
        "polarity": "affirmed",
        "scope": "region A",
        "modality": "asserted",
        "temporal_scope": "2025",
    })
    second = client.post("/v1/claims", json={
        "knowledge_id": record_b["id"],
        "statement": "The service is unavailable in the later period.",
        "subject": " service ",
        "predicate": "AVAILABLE",
        "object": "REGION A",
        "polarity": "negated",
        "scope": "region A",
        "modality": "asserted",
        "temporal_scope": "2026",
    })
    assert first.status_code == second.status_code == 201
    relation = client.post("/v1/claim-relations", json={
        "source_claim_id": first.json()["id"],
        "target_claim_id": second.json()["id"],
        "relation": "supports",
        "rationale": "Link the claims for temporal comparison only.",
    })
    assert relation.status_code == 201

    result = client.post("/v1/reasoning/runs", json={
        "query": "Compare service availability over time",
        "root_claim_id": first.json()["id"],
        "max_depth": 1,
    })

    assert result.status_code == 201
    body = result.json()
    assert body["potential_contradictions"] == []
    assert len(body["temporal_claim_differences"]) == 1
    difference = body["temporal_claim_differences"][0]
    assert difference["left_temporal_scope"] == "2025"
    assert difference["right_temporal_scope"] == "2026"
    assert difference["polarity_relation"] == "opposite"
    assert difference["basis"] == "same_structured_proposition_distinct_time_labels"


def test_reasoning_exposes_only_explicit_dependency_paths(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-dependency-paths.sqlite3")))
    record = _record(client, "Dependency chain fixture")
    claims = []
    for statement in ["Outcome exists", "Process completes", "Input is available"]:
        response = client.post("/v1/claims", json={
            "knowledge_id": record["id"],
            "statement": statement,
        })
        assert response.status_code == 201
        claims.append(response.json())
    relations = []
    for source, target in pairwise(claims):
        response = client.post("/v1/claim-relations", json={
            "source_claim_id": source["id"],
            "target_claim_id": target["id"],
            "relation": "depends_on",
            "rationale": "Explicitly recorded dependency for the fixture.",
        })
        assert response.status_code == 201
        relations.append(response.json())

    result = client.post("/v1/reasoning/runs", json={
        "query": "Explain declared dependencies",
        "root_claim_id": claims[0]["id"],
        "max_depth": 2,
    })

    assert result.status_code == 201
    paths = result.json()["declared_dependency_paths"]
    assert [item["claim_ids"] for item in paths] == [
        [claims[0]["id"], claims[1]["id"]],
        [claims[0]["id"], claims[1]["id"], claims[2]["id"]],
    ]
    assert [item["relation_ids"] for item in paths] == [
        [relations[0]["id"]],
        [relations[0]["id"], relations[1]["id"]],
    ]
    assert all(item["basis"] == "explicit_depends_on_edges" for item in paths)



def test_hypothesis_comparison_reports_observed_structured_claim_coverage_gaps(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-coverage-gaps.sqlite3")))
    record_a = _record(client, "Coverage hypothesis A")
    record_b = _record(client, "Coverage hypothesis B")

    hypothesis_a = client.post("/v1/claims", json={
        "knowledge_id": record_a["id"],
        "statement": "The battery is healthy.",
        "subject": "Battery",
        "predicate": "health",
        "object": "healthy",
        "polarity": "affirmed",
        "scope": "vehicle",
        "modality": "asserted",
        "temporal_scope": "2026",
    }).json()
    hypothesis_b = client.post("/v1/claims", json={
        "knowledge_id": record_b["id"],
        "statement": "The battery is not healthy.",
        "subject": " battery ",
        "predicate": "HEALTH",
        "object": "healthy",
        "polarity": "negated",
        "scope": "vehicle",
        "modality": "asserted",
        "temporal_scope": "2026",
    }).json()
    additional = client.post("/v1/claims", json={
        "knowledge_id": record_b["id"],
        "statement": "The starter circuit is intact.",
        "subject": "Starter circuit",
        "predicate": "integrity",
        "object": "intact",
        "polarity": "affirmed",
        "scope": "vehicle",
        "modality": "asserted",
        "temporal_scope": "2026",
    }).json()
    relation = client.post("/v1/claim-relations", json={
        "source_claim_id": hypothesis_b["id"],
        "target_claim_id": additional["id"],
        "relation": "supports",
        "rationale": "Include the additional structured proposition in this bounded hypothesis view.",
    })
    assert relation.status_code == 201

    comparison = client.post("/v1/reasoning/compare", json={
        "query": "Compare observed proposition coverage",
        "root_claim_ids": [hypothesis_a["id"], hypothesis_b["id"]],
        "max_depth": 1,
    })

    assert comparison.status_code == 201
    gaps = comparison.json()["claim_coverage_gaps"]
    assert len(gaps) == 1
    gap = gaps[0]
    assert gap["target_root_claim_id"] == hypothesis_a["id"]
    assert (gap["subject"], gap["predicate"], gap["object"]) == (
        "starter circuit", "integrity", "intact"
    )
    assert gap["represented_in"] == [{
        "root_claim_id": hypothesis_b["id"],
        "claim_ids": [additional["id"]],
    }]
    assert gap["basis"] == (
        "peer_hypothesis_structured_claim_not_present_in_target_bounded_traversal"
    )
    assert any("do not establish missing evidence" in item for item in comparison.json()["limitations"])



def test_reasoning_traverses_old_root_edges_outside_global_latest_100(tmp_path):
    application = create_app(str(tmp_path / "reasoning-old-root.sqlite3"))
    client = TestClient(application)
    record = _record(client, "Old root neighborhood")
    root = _claim(client, record, "Old root claim")
    target = _claim(client, record, "Old target claim")
    graph = application.state.claim_graph_store
    graph.create_relation(ClaimRelation(
        source_claim_id=root["id"],
        target_claim_id=target["id"],
        relation="supports",
        rationale="The older root edge must remain discoverable.",
        actor="owner",
    ))

    previous = None
    for index in range(101):
        claim = ClaimNode(
            knowledge_id=record["id"],
            statement=f"Newer unrelated claim {index}",
            actor="owner",
        )
        graph.create_claim(claim)
        if previous is not None:
            graph.create_relation(ClaimRelation(
                source_claim_id=previous.id,
                target_claim_id=claim.id,
                relation="supports",
                rationale="Populate newer unrelated graph edges.",
                actor="owner",
            ))
        previous = claim

    result = client.post("/v1/reasoning/runs", json={
        "query": "Traverse an older claim neighborhood",
        "root_claim_id": root["id"],
        "max_depth": 1,
        "max_nodes": 2,
    })

    assert result.status_code == 201
    body = result.json()
    assert [claim["id"] for claim in body["claims"]] == [root["id"], target["id"]]
    assert [relation["source_claim_id"] for relation in body["relations"]] == [root["id"]]



def test_concurrent_dependency_insertions_cannot_create_a_cycle(tmp_path):
    application = create_app(str(tmp_path / "reasoning-dependency-race.sqlite3"))
    client = TestClient(application)
    record = _record(client, "Concurrent dependency cycle")
    graph = application.state.claim_graph_store
    first = ClaimNode(
        knowledge_id=record["id"], statement="First dependency node", actor="owner"
    )
    second = ClaimNode(
        knowledge_id=record["id"], statement="Second dependency node", actor="owner"
    )
    graph.create_claim(first)
    graph.create_claim(second)
    barrier = Barrier(2)

    def insert(source_id, target_id):
        barrier.wait(timeout=5)
        try:
            graph.create_relation(ClaimRelation(
                source_claim_id=source_id,
                target_claim_id=target_id,
                relation="depends_on",
                rationale="Concurrent cycle regression fixture.",
                actor="owner",
            ))
            return "created"
        except ValueError as error:
            return str(error)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(
            lambda pair: insert(*pair),
            [(first.id, second.id), (second.id, first.id)],
        ))

    assert results.count("created") == 1
    assert results.count("Claim dependency relations cannot contain cycles") == 1
    edges = graph.list_relations(
        limit=100, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert len([edge for edge in edges if edge.relation == "depends_on"]) == 1



def test_reasoning_omits_incoming_directed_relations_without_their_source_claim(tmp_path):
    application = create_app(str(tmp_path / "reasoning-incoming-edge.sqlite3"))
    client = TestClient(application)
    record = _record(client, "Incoming directed relation")
    source = _claim(client, record, "Source proposition")
    root = _claim(client, record, "Root proposition")
    relation = client.post("/v1/claim-relations", json={
        "source_claim_id": source["id"],
        "target_claim_id": root["id"],
        "relation": "supports",
        "rationale": "The source proposition supports the root proposition.",
    })
    assert relation.status_code == 201

    result = client.post("/v1/reasoning/runs", json={
        "query": "Inspect only outgoing directed graph context",
        "root_claim_id": root["id"],
        "max_depth": 1,
    })

    assert result.status_code == 201
    body = result.json()
    assert [claim["id"] for claim in body["claims"]] == [root["id"]]
    assert body["relations"] == []
    included_claim_ids = {claim["id"] for claim in body["claims"]}
    assert all(
        edge["source_claim_id"] in included_claim_ids
        and edge["target_claim_id"] in included_claim_ids
        for edge in body["relations"]
    )



def test_reasoning_runs_inherit_private_source_authorship_and_fail_closed(tmp_path):
    database = tmp_path / "reasoning-private-authorship.sqlite3"
    application = create_app(str(database))
    client = TestClient(application)
    record = _record(client, "Private reasoning source")
    claim = _claim(client, record, "Private proposition")
    shared_record = _record(
        client, "Shared reasoning source", visibility="shared"
    )
    shared_claim = _claim(client, shared_record, "Shared proposition")
    relation = client.post("/v1/claim-relations", json={
        "source_claim_id": claim["id"],
        "target_claim_id": shared_claim["id"],
        "relation": "supports",
        "rationale": "The private root connects to workspace-visible supporting material.",
    })
    assert relation.status_code == 201

    response = client.post("/v1/reasoning/runs", json={
        "query": "Reason over private source material",
        "root_claim_id": claim["id"],
        "max_depth": 1,
    })
    assert response.status_code == 201
    run_body = response.json()
    run_id = run_body["id"]
    assert {item["id"] for item in run_body["claims"]} == {
        claim["id"], shared_claim["id"]
    }
    engine = application.state.reasoning_engine

    with sqlite3.connect(database) as connection:
        authorship = connection.execute(
            """SELECT visibility, actor_kind, actor_id
               FROM resource_authorship
               WHERE resource_type = 'reasoning_runs' AND resource_id = ?""",
            (run_id,),
        ).fetchone()

    assert authorship == ("personal_private", "human", OWNER_PRINCIPAL_ID)
    assert engine.get(
        run_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is not None
    assert engine.get(
        run_id, workspace_id=OWNER_WORKSPACE_ID, principal_id="principal:second-human"
    ) is None
    assert engine.get(run_id, workspace_id=OWNER_WORKSPACE_ID) is None
    assert engine.get(run_id, principal_id=OWNER_PRINCIPAL_ID) is None


def test_workspace_visible_reasoning_run_remains_visible_to_workspace_principals(tmp_path):
    database = tmp_path / "reasoning-shared-authorship.sqlite3"
    application = create_app(str(database))
    client = TestClient(application)
    record = _record(
        client, "Workspace-visible reasoning source", visibility="shared"
    )
    claim = _claim(client, record, "Workspace-visible proposition")

    response = client.post("/v1/reasoning/runs", json={
        "query": "Reason over workspace-visible source material",
        "root_claim_id": claim["id"],
        "max_depth": 1,
    })
    assert response.status_code == 201
    run_id = response.json()["id"]
    engine = application.state.reasoning_engine

    with sqlite3.connect(database) as connection:
        visibility = connection.execute(
            """SELECT visibility FROM resource_authorship
               WHERE resource_type = 'reasoning_runs' AND resource_id = ?""",
            (run_id,),
        ).fetchone()[0]

    assert visibility == "workspace"
    assert engine.get(
        run_id, workspace_id=OWNER_WORKSPACE_ID, principal_id="principal:second-human"
    ) is not None



def test_reasoning_api_isolates_known_foreign_workspace_claims_and_runs(tmp_path):
    database = tmp_path / "reasoning-cross-workspace.sqlite3"
    application = create_app(str(database))
    owner = TestClient(application)

    owner_record = _record(owner, "Owner workspace reasoning source")
    owner_claim = _claim(owner, owner_record, "Owner workspace proposition")
    owner_run_response = owner.post("/v1/reasoning/runs", json={
        "query": "Create an owner-scoped reasoning run",
        "root_claim_id": owner_claim["id"],
    })
    assert owner_run_response.status_code == 201
    owner_run_id = owner_run_response.json()["id"]

    second_principal = "principal:reasoning-second-workspace-owner"
    second_workspace = "workspace:reasoning-second"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-17T00:00:00+00:00')""",
            (second_principal, second_principal),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'reasoning-second', 'Reasoning second', 'shared',
                         'private', ?, '2026-12-17T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )
        for principal_id, membership_id in (
            (OWNER_PRINCIPAL_ID, "membership:reasoning-second-owner"),
            (second_principal, "membership:reasoning-second-second-principal"),
        ):
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-17T00:00:00+00:00')""",
                (membership_id, second_workspace, principal_id),
            )

    # Non-owner principals remain blocked from every /v1/ data route until
    # the complete acceptance matrix is approved, even in their own workspace.
    token, csrf = application.state.auth_store.create_session(second_principal)
    second = _TestClient(application, client=("127.0.0.1", 50004))
    second.cookies.set("humanity_session", token)
    second.headers.update({
        "X-CSRF-Token": csrf,
        "X-Humanity-Workspace": second_workspace,
    })
    denied = second.post("/v1/reasoning/runs", json={
        "query": "Non-owner access must remain fail-closed",
        "root_claim_id": owner_claim["id"],
    })
    assert denied.status_code == 403

    # The TestClient helper rotates the owner session for reasoning POSTs.
    # Refresh both cookie and CSRF header before subsequent write requests.
    owner_token, owner_csrf = application.state.auth_store.create_session(
        OWNER_PRINCIPAL_ID
    )
    owner.cookies.set("humanity_session", owner_token)
    owner.headers.update({"X-CSRF-Token": owner_csrf})

    # The local owner can select either owned workspace while testing the
    # workspace filter independently of the temporary non-owner API gate.
    owner.headers.update({"X-Humanity-Workspace": second_workspace})
    second_record = _record(owner, "Second workspace reasoning source")
    second_claim = _claim(owner, second_record, "Second workspace proposition")
    second_run_response = owner.post(
        "/v1/reasoning/runs",
        json={
            "query": "Create a second-workspace reasoning run",
            "root_claim_id": second_claim["id"],
        },
        headers={"X-Humanity-Workspace": second_workspace},
    )
    assert second_run_response.status_code == 201
    second_run_id = second_run_response.json()["id"]

    owner.headers.update({"X-Humanity-Workspace": OWNER_WORKSPACE_ID})
    with sqlite3.connect(database) as connection:
        before = connection.execute(
            "SELECT COUNT(*) FROM reasoning_runs"
        ).fetchone()[0]

    foreign_parent = owner.post(
        "/v1/reasoning/runs",
        json={
            "query": "Attempt to reason over a known foreign claim",
            "root_claim_id": second_claim["id"],
        },
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert foreign_parent.status_code == 404
    assert owner.get("/v1/reasoning/runs/" + second_run_id).status_code == 404

    with sqlite3.connect(database) as connection:
        after = connection.execute(
            "SELECT COUNT(*) FROM reasoning_runs"
        ).fetchone()[0]
    assert after == before

    assert owner.get("/v1/reasoning/runs/" + owner_run_id).status_code == 200
