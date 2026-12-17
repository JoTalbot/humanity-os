import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_foreign_workspace_knowledge_parent_cannot_read_or_create_evidence_assessments(tmp_path):
    database = tmp_path / "foreign-evidence-parent.sqlite3"
    app = create_app(str(database))
    second_workspace = "workspace:second-evidence-private"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'second-evidence-private', 'Second evidence private', 'personal',
                         'private', ?, '2026-12-17T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-17T00:00:00+00:00')""",
            ("membership:owner:second-evidence-private", second_workspace, OWNER_PRINCIPAL_ID),
        )

    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", token)
    headers = {"X-CSRF-Token": csrf, "X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    record_response = client.post(
        "/v1/knowledge",
        headers=headers,
        json={
            "kind": "claim",
            "title": "Private evidence parent",
            "content": "A private record containing declared source material.",
            "sources": [{"id": "source-1", "uri": "https://example.org/private-source"}],
            "evidence": [{
                "id": "evidence-1",
                "source_id": "source-1",
                "relation": "supports",
                "excerpt": "A private bounded excerpt.",
            }],
        },
    )
    assert record_response.status_code == 201
    record_id = record_response.json()["id"]
    assessment_payload = {
        "knowledge_id": record_id,
        "source_id": "source-1",
        "evidence_id": "evidence-1",
        "stance": "supports",
        "status": "review_required",
        "method": "manual",
        "notes": "Private evidence review.",
    }
    created = client.post(
        "/v1/evidence-assessments", headers=headers, json=assessment_payload
    )
    assert created.status_code == 201

    with sqlite3.connect(database) as connection:
        before = connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments"
        ).fetchone()[0]

    foreign_headers = {"X-Humanity-Workspace": second_workspace}
    assert client.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": record_id},
        headers=foreign_headers,
    ).status_code == 404
    denied_create = client.post(
        "/v1/evidence-assessments",
        headers={**foreign_headers, "X-CSRF-Token": csrf},
        json=assessment_payload,
    )
    assert denied_create.status_code == 404

    with sqlite3.connect(database) as connection:
        after = connection.execute(
            "SELECT COUNT(*) FROM evidence_assessments"
        ).fetchone()[0]
    assert after == before

    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    history = client.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": record_id},
        headers=owner_headers,
    )
    assert history.status_code == 200
    assert [item["id"] for item in history.json()] == [created.json()["id"]]
