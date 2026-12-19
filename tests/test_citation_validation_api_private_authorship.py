from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.answer_context import AnswerContextBuilder, AnswerContextRequest
from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_citation_validation_api_does_not_verify_another_principals_private_source(tmp_path):
    database = tmp_path / "private-citation-api.sqlite3"
    token = "local-owner-api-token-" + ("x" * 32)
    app = create_app(str(database), api_token=token)
    author_id = "principal:private-citation-api-author"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private citation author', 'active', 'now')""",
            (author_id,),
        )

    app.state.document_store.create(
        "private-citation-api.txt",
        "privatecitationapineedle belongs only to its author",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
    )
    context = AnswerContextBuilder(app.state.document_store).build(
        AnswerContextRequest(query="privatecitationapineedle"),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    assert len(context.sources) == 1
    source = context.sources[0]
    client = TestClient(app, client=("127.0.0.1", 50000))

    response = client.post(
        "/v1/answers/validate",
        json={
            "answer": f"Private source claim [{source.citation_id}].",
            "manifest_sha256": context.manifest_sha256,
            "sources": [item.model_dump(mode="json") for item in context.sources],
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "unverified"
    assert body["manifest_valid"] is True
    assert body["citation_count"] == 1
    assert body["checks"] == [
        {
            "citation_id": source.citation_id,
            "status": "unverified",
            "reason": "source_mismatch",
        }
    ]
    assert body["semantic_support_verified"] is False
