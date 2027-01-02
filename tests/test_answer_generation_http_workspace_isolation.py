"""HTTP tenant-isolation regression for source-grounded answer generation."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.model_gateway import ProviderGeneration
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


class RecordingCitedProvider:
    provider_id = "workspace-scope-test"
    model_id = "workspace-scope-test-v1"

    def __init__(self):
        self.prompts: list[str] = []

    async def generate(self, request):
        self.prompts.append(request.prompt)
        return ProviderGeneration(
            output="The selected workspace source confirms this [S1]."
        )


def test_answer_generation_uses_only_the_selected_workspace_over_http(tmp_path):
    database = tmp_path / "answer-generation-http-workspace-isolation.sqlite3"
    provider = RecordingCitedProvider()
    app = create_app(str(database), model_provider=provider)
    foreign_workspace = "workspace:answer-generation-http-foreign"
    created_at = "2027-01-01T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'answer-generation-http-foreign',
                         'Answer Generation HTTP Foreign', 'shared', 'workspace', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:answer-generation-http-foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    owner_document = app.state.document_store.create(
        "owner-answer-source.txt",
        "Cobalt owner workspace source material must stay private.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = app.state.document_store.create(
        "foreign-answer-source.txt",
        "Saffron foreign workspace source material must stay isolated.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50964))
    client.cookies.set("humanity_session", session_token)
    headers = {"X-CSRF-Token": csrf_token}

    def generate(query: str, workspace_id: str):
        return client.post(
            "/v1/answers",
            json={"query": query, "allow_provider_processing": True},
            headers={
                **headers,
                "X-Humanity-Workspace": workspace_id,
            },
        )

    # A known foreign source must not be retrievable or sent to the provider
    # when the same authenticated principal selects the owner's other workspace.
    denied = generate("Saffron foreign workspace source material", OWNER_WORKSPACE_ID)
    assert denied.status_code == 404, denied.text
    assert provider.prompts == []
    assert foreign_document["id"] not in denied.text
    assert "foreign-answer-source.txt" not in denied.text
    assert "Saffron foreign workspace source material" not in denied.text

    foreign_answer = generate(
        "Saffron foreign workspace source material",
        foreign_workspace,
    )
    assert foreign_answer.status_code == 200, foreign_answer.text
    foreign_body = foreign_answer.json()
    assert [item["document_id"] for item in foreign_body["citations"]] == [
        foreign_document["id"]
    ]
    assert [item["filename"] for item in foreign_body["citations"]] == [
        "foreign-answer-source.txt"
    ]
    assert "Saffron foreign workspace source material" in provider.prompts[0]
    assert "Cobalt owner workspace source material" not in provider.prompts[0]
    assert owner_document["id"] not in foreign_answer.text

    owner_answer = generate(
        "Cobalt owner workspace source material",
        OWNER_WORKSPACE_ID,
    )
    assert owner_answer.status_code == 200, owner_answer.text
    owner_body = owner_answer.json()
    assert [item["document_id"] for item in owner_body["citations"]] == [
        owner_document["id"]
    ]
    assert [item["filename"] for item in owner_body["citations"]] == [
        "owner-answer-source.txt"
    ]
    assert "Cobalt owner workspace source material" in provider.prompts[1]
    assert "Saffron foreign workspace source material" not in provider.prompts[1]
    assert foreign_document["id"] not in owner_answer.text
