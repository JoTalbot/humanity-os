from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.answering import (
    _MIN_REASONING_CONTEXT_CHARS,
    _REASONING_PROMPT_HEADER,
    _REASONING_PROMPT_INSTRUCTIONS,
    _bounded_reasoning_context,
    _reasoning_context_budget,
)
from humanity_os.app import create_app
from humanity_os.model_gateway import ModelUsage, ProviderGeneration


class CitedProvider:
    provider_id = "local-test"
    model_id = "cited-v1"

    async def generate(self, request):
        return ProviderGeneration(
            output="The source confirms the local-first design [S1].",
            usage=ModelUsage(input_tokens=10, output_tokens=9),
            finish_reason="stop",
        )


class UncitedProvider:
    provider_id = "local-test"
    model_id = "uncited-v1"

    async def generate(self, request):
        return ProviderGeneration(output="An unsupported answer without citations.")


def _client(tmp_path, provider=None, authenticated=False):
    app = create_app(
        str(tmp_path / "workspace.sqlite3"),
        allow_unauthenticated_local=not authenticated,
        model_provider=provider,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))
    if not authenticated:
        from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
        token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
        client.cookies.set("humanity_session", token)
        client.headers.update({
            "X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        })
    return client


def _add_source(client):
    response = client.post(
        "/v1/documents",
        json={
            "filename": "humanity.txt",
            "content": "HUMANITY OS follows a local-first design with owner-controlled data.",
        },
    )
    assert response.status_code == 201


@pytest.mark.parametrize("consent", ["true", "false", 1, 0])
def test_answer_route_rejects_non_boolean_provider_consent(tmp_path, consent):
    client = _client(tmp_path, CitedProvider())
    _add_source(client)

    response = client.post(
        "/v1/answers",
        json={"query": "local-first design", "allow_provider_processing": consent},
    )

    assert response.status_code == 422



def test_answer_route_requires_explicit_provider_processing_consent(tmp_path):
    client = _client(tmp_path, CitedProvider())
    _add_source(client)

    response = client.post("/v1/answers", json={"query": "local-first design"})

    assert response.status_code == 403
    assert response.json()["detail"] == "Explicit consent for configured provider processing is required"


def test_answer_route_returns_source_linked_answer_after_explicit_consent(tmp_path):
    client = _client(tmp_path, CitedProvider())
    _add_source(client)

    response = client.post(
        "/v1/answers",
        json={"query": "local-first design", "allow_provider_processing": True},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"].endswith("[S1].")
    assert body["provider"] == "local-test"
    assert body["citations"][0]["filename"] == "humanity.txt"
    assert body["processing"]["provider_processing_authorized"] is True
    assert body["processing"]["semantic_entailment_verified"] is False
    assert body["processing"]["prompt_persisted"] is False
    assert body["processing"]["completion_persisted"] is False


def test_answer_route_rejects_provider_output_without_citations(tmp_path):
    client = _client(tmp_path, UncitedProvider())
    _add_source(client)

    response = client.post(
        "/v1/answers",
        json={"query": "local-first design", "allow_provider_processing": True},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "Model response failed citation validation"


def test_answer_route_is_authenticated_by_default(tmp_path):
    client = _client(tmp_path, CitedProvider(), authenticated=True)

    response = client.post(
        "/v1/answers",
        json={"query": "local-first design", "allow_provider_processing": True},
    )

    assert response.status_code == 401


def test_answer_route_requires_a_configured_provider_even_after_consent(tmp_path):
    client = _client(tmp_path)
    _add_source(client)

    response = client.post(
        "/v1/answers",
        json={"query": "local-first design", "allow_provider_processing": True},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "No model provider is configured"


class MutatingProvider:
    provider_id = "local-test"
    model_id = "mutating-v1"

    def __init__(self, database):
        self.database = database

    async def generate(self, request):
        with sqlite3.connect(self.database) as connection:
            connection.execute(
                "UPDATE document_chunks SET content = ? WHERE ordinal = 0",
                ("tampered while generation was running",),
            )
        return ProviderGeneration(
            output="The source confirms the local-first design [S1]."
        )


def test_answer_route_rejects_source_changed_during_generation(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    app = create_app(
        str(database),
        allow_unauthenticated_local=True,
        model_provider=MutatingProvider(database),
    )
    client = TestClient(app, client=("127.0.0.1", 50000))
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)
    client.headers.update({
        "X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
    })
    _add_source(client)

    response = client.post(
        "/v1/answers",
        json={"query": "local-first design", "allow_provider_processing": True},
    )

    assert response.status_code == 409
    assert response.json()["detail"].startswith("A source changed during answer generation")


class ReasoningAwareProvider:
    provider_id = "local-test"
    model_id = "reasoning-aware-v1"

    def __init__(self):
        self.prompt = ""

    async def generate(self, request):
        self.prompt = request.prompt
        return ProviderGeneration(
            output="The source describes the local-first design [S1]."
        )


def test_answer_route_uses_claim_graph_and_latest_evidence_assessment(tmp_path):
    provider = ReasoningAwareProvider()
    client = _client(tmp_path, provider)
    _add_source(client)
    knowledge = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Local-first architecture",
        "content": "The project stores data locally and keeps owner control.",
        "sources": [{
            "id": "source-1",
            "uri": "https://example.org/local-first",
            "title": "Architecture note",
            "publisher": "Project documentation",
        }],
        "evidence": [{
            "id": "evidence-1",
            "source_id": "source-1",
            "relation": "supports",
            "excerpt": "Data remains local.",
            "locator": "section 1",
        }],
    })
    assert knowledge.status_code == 201
    claim = client.post("/v1/claims", json={
        "knowledge_id": knowledge.json()["id"],
        "statement": "The system follows a local-first architecture.",
        "evidence_ids": ["evidence-1"],
    })
    assert claim.status_code == 201
    assessment = client.post("/v1/evidence-assessments", json={
        "knowledge_id": knowledge.json()["id"],
        "source_id": "source-1",
        "evidence_id": "evidence-1",
        "stance": "refutes",
        "status": "assessed",
        "method": "manual",
        "notes": "Reviewer found this excerpt does not establish the full claim.",
    })
    assert assessment.status_code == 201

    response = client.post("/v1/answers", json={
        "query": "local-first design",
        "allow_provider_processing": True,
        "root_claim_id": claim.json()["id"],
    })

    assert response.status_code == 200
    body = response.json()
    assert body["reasoning"]["claim_ids"] == [claim.json()["id"]]
    assert body["reasoning"]["evidence_count"] == 1
    assert "The system follows a local-first architecture." in provider.prompt
    assert "Reviewer found this excerpt does not establish the full claim." in provider.prompt
    assert "refutes" in provider.prompt
    assert "evidence_independence" in provider.prompt
    assert "potential_contradictions" in provider.prompt
    assert "temporal_claim_differences" in provider.prompt
    assert "do not infer interval" in provider.prompt
    assert "declared_dependency_paths" in provider.prompt
    assert "not causation" in provider.prompt
    assert body["processing"]["semantic_entailment_verified"] is False


def test_answer_route_verifies_full_chunk_when_prompt_excerpt_is_truncated(tmp_path):
    client = _client(tmp_path, CitedProvider())
    content = "local-first design " + ("additional source material " * 80)
    created = client.post("/v1/documents", json={
        "filename": "long-source.txt",
        "content": content,
    })
    assert created.status_code == 201

    response = client.post("/v1/answers", json={
        "query": "local-first design",
        "allow_provider_processing": True,
        "max_context_chars": 512,
    })

    assert response.status_code == 200
    assert response.json()["citations"][0]["filename"] == "long-source.txt"


def test_reasoning_context_has_a_hard_serialized_character_ceiling():
    context = {
        "id": "run-" + ("x" * 100_000),
        "root_claim_id": "claim-" + ("y" * 100_000),
        "query": "query-" + ("z" * 100_000),
        "claims": [{"id": "claim", "statement": "statement"}],
        "relations": [],
        "claim_assessments": [],
        "evidence": [],
        "evidence_independence": None,
        "paths": [],
        "declared_dependency_paths": [],
        "contradiction_candidates": [],
        "potential_contradictions": [],
        "temporal_claim_differences": [],
        "limitations": [],
    }

    bounded, truncated = _bounded_reasoning_context(context, max_chars=24_000)

    assert truncated is True
    assert len(json.dumps(bounded, ensure_ascii=False, sort_keys=True)) <= 24_000
    assert bounded["claims"] == []
    assert bounded["limitations"]



def test_reasoning_context_budget_reserves_space_for_the_complete_model_prompt():
    base_prompt = "retrieved source context " + ("x" * 17_000)
    budget = _reasoning_context_budget(base_prompt)
    context = {
        "id": "run-1",
        "root_claim_id": "claim-1",
        "query": "question",
        "claims": [{"id": "claim-1", "statement": "A bounded claim"}],
        "relations": [],
        "claim_assessments": [],
        "evidence": [],
        "evidence_independence": None,
        "paths": [],
        "declared_dependency_paths": [],
        "contradiction_candidates": [],
        "potential_contradictions": [],
        "temporal_claim_differences": [],
        "limitations": [],
    }

    bounded, _ = _bounded_reasoning_context(context, max_chars=budget)
    complete_prompt = (
        base_prompt
        + _REASONING_PROMPT_HEADER
        + json.dumps(bounded, ensure_ascii=False, sort_keys=True)
        + _REASONING_PROMPT_INSTRUCTIONS
    )

    assert 0 < budget <= 24_000
    assert len(complete_prompt) <= 20_000



def test_reasoning_context_budget_omits_graph_when_minimum_fallback_cannot_fit():
    wrapper_chars = len(_REASONING_PROMPT_HEADER) + len(_REASONING_PROMPT_INSTRUCTIONS)
    almost_full_prompt = "x" * (
        20_000 - wrapper_chars - _MIN_REASONING_CONTEXT_CHARS + 1
    )
    exact_fit_prompt = "x" * (
        20_000 - wrapper_chars - _MIN_REASONING_CONTEXT_CHARS
    )

    assert _reasoning_context_budget(almost_full_prompt) == 0
    assert _reasoning_context_budget(exact_fit_prompt) == _MIN_REASONING_CONTEXT_CHARS


def test_answer_route_scopes_retrieval_and_citation_verification_to_selected_workspace(tmp_path):
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    client = _client(tmp_path, CitedProvider(), authenticated=True)
    session_token, csrf_token = client.app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    database = tmp_path / "workspace.sqlite3"
    second_workspace = "workspace:answer-route-second"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'answer-route-second', 'Answer Route Second',
                         'shared', 'workspace', ?, '2026-12-15T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-15T00:00:00+00:00')""",
            ("membership:answer-route-second", second_workspace, OWNER_PRINCIPAL_ID),
        )

    document = client.app.state.document_store.create(
        "workspace-private-answer.txt",
        "Violet workspace answer evidence must not cross workspace boundaries.",
        workspace_id=second_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    payload = {
        "query": "violet workspace answer evidence",
        "allow_provider_processing": True,
    }
    csrf_headers = {"X-CSRF-Token": csrf_token}
    default_workspace = client.post(
        "/v1/answers", json=payload,
        headers={**csrf_headers, "X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    selected_workspace = client.post(
        "/v1/answers", json=payload,
        headers={**csrf_headers, "X-Humanity-Workspace": second_workspace},
    )

    assert default_workspace.status_code == 404
    assert selected_workspace.status_code == 200
    body = selected_workspace.json()
    assert [citation["document_id"] for citation in body["citations"]] == [document["id"]]
    assert body["citations"][0]["filename"] == "workspace-private-answer.txt"
    assert body["processing"]["semantic_entailment_verified"] is False

    owner_workspace_replay = client.post(
        "/v1/answers", json=payload,
        headers={**csrf_headers, "X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_workspace_replay.status_code == 404


def test_answer_route_excludes_another_principals_personal_private_document(tmp_path):
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    client = _client(tmp_path, CitedProvider())
    database = tmp_path / "workspace.sqlite3"
    private_author = "principal:answer-private-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private Author', 'active', '2026-12-15T00:00:00+00:00')""",
            (private_author,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-15T00:00:00+00:00')""",
            ("membership:answer-private-author", OWNER_WORKSPACE_ID, private_author),
        )

    private_document = client.app.state.document_store.create(
        "private-answer-evidence.txt",
        "Quartz private answer evidence belongs only to its author.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=private_author,
    )

    assert client.app.state.document_store.get(
        private_document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=private_author,
    ) is not None
    assert client.app.state.document_store.get(
        private_document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None

    response = client.post(
        "/v1/answers",
        json={
            "query": "quartz private answer evidence",
            "allow_provider_processing": True,
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "No matching source passages were found"

    author_app = create_app(str(database), model_provider=CitedProvider())
    author_token, author_csrf = author_app.state.auth_store.create_session(private_author)
    author_client = TestClient(author_app, client=("127.0.0.1", 50001))
    author_client.cookies.set("humanity_session", author_token)

    author_response = author_client.post(
        "/v1/answers",
        json={
            "query": "quartz private answer evidence",
            "allow_provider_processing": True,
        },
        headers={"X-CSRF-Token": author_csrf},
    )

    # The author-scoped store can retrieve this source, but the HTTP
    # collaboration gate intentionally remains closed until Issue #42 passes.
    assert author_response.status_code == 403
    assert "Collaborative data access is not enabled" in author_response.json()["detail"]
