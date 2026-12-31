import sqlite3

from fastapi.testclient import TestClient

from humanity_os.answer_context import AnswerContextRequest
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_citation_validation_api_rejects_manifest_replay_from_another_workspace(tmp_path):
    database = tmp_path / "citation-validation-http-isolation.sqlite3"
    app = create_app(str(database))
    foreign_workspace_id = "workspace:citation-validation-http-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'citation-validation-http-foreign',
                         'Citation Validation HTTP Foreign', 'shared', 'workspace', ?,
                         '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-31T00:00:00+00:00')""",
            (
                "membership:citation-validation-http-foreign",
                foreign_workspace_id,
                OWNER_PRINCIPAL_ID,
            ),
        )

    foreign_document = app.state.document_store.create(
        "foreign-citation-source.txt",
        "FOREIGN-CITATION-HTTP-SECRET-MUST-NOT-VERIFY-OUTSIDE-SCOPE",
        workspace_id=foreign_workspace_id,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    context = app.state.answer_context_builder.build(
        AnswerContextRequest(query="foreign citation source"),
        workspace_id=foreign_workspace_id,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    source = context.sources[0]
    payload = {
        "answer": f"Workspace-scoped evidence [{source.citation_id}].",
        "manifest_sha256": context.manifest_sha256,
        "sources": [item.model_dump(mode="json") for item in context.sources],
    }

    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", token)
    headers = {"X-CSRF-Token": csrf}

    valid = client.post(
        "/v1/answers/validate",
        json=payload,
        headers={**headers, "X-Humanity-Workspace": foreign_workspace_id},
    )
    assert valid.status_code == 200, valid.text
    assert valid.json()["status"] == "verified"
    assert valid.json()["checks"][0]["status"] == "verified"

    replay = client.post(
        "/v1/answers/validate",
        json=payload,
        headers={**headers, "X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert replay.status_code == 200, replay.text
    replay_body = replay.json()
    assert replay_body["status"] == "unverified"
    assert replay_body["manifest_valid"] is True
    assert replay_body["checks"][0]["reason"] == "source_mismatch"
    assert foreign_document["id"] not in replay.text
    assert "FOREIGN-CITATION-HTTP-SECRET-MUST-NOT-VERIFY-OUTSIDE-SCOPE" not in replay.text
