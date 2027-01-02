"""HTTP non-oracle regression for evidence-assessment history parent IDs."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_evidence_assessment_history_hides_foreign_knowledge_ids(tmp_path):
    database = tmp_path / "evidence-assessment-history-http-non-oracle.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:evidence-history-foreign"
    created_at = "2027-01-02T00:00:00+00:00"

    # The same human is an active owner in both workspaces so the test reaches
    # resource scoping rather than failing at membership authorization.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'evidence-history-foreign', 'Evidence History Foreign',
                         'shared', 'workspace', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:evidence-history-foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50982))
    client.cookies.set("humanity_session", token)
    foreign_headers = {
        "X-Humanity-Workspace": foreign_workspace,
        "X-CSRF-Token": csrf,
    }
    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf,
    }

    created = client.post(
        "/v1/knowledge",
        headers=foreign_headers,
        json={
            "kind": "claim",
            "title": "FOREIGN-EVIDENCE-HISTORY-TITLE",
            "content": "FOREIGN-EVIDENCE-HISTORY-CONTENT-MUST-NOT-LEAK",
            "sources": [
                {"id": "evidence-history-source", "uri": "https://example.org/private-evidence"}
            ],
            "evidence": [
                {
                    "id": "evidence-history-item",
                    "source_id": "evidence-history-source",
                    "relation": "supports",
                    "excerpt": "FOREIGN-EVIDENCE-HISTORY-EXCERPT-MUST-NOT-LEAK",
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    knowledge_id = created.json()["id"]

    assessment = client.post(
        "/v1/evidence-assessments",
        headers=foreign_headers,
        json={
            "knowledge_id": knowledge_id,
            "source_id": "evidence-history-source",
            "evidence_id": "evidence-history-item",
            "stance": "supports",
            "status": "assessed",
            "method": "manual",
            "notes": "FOREIGN-EVIDENCE-ASSESSMENT-PRIVATE-NOTES",
        },
    )
    assert assessment.status_code == 201, assessment.text

    # The foreign parent ID must have the exact same response as an unknown ID.
    foreign_history = client.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": knowledge_id},
        headers=owner_headers,
    )
    missing_history = client.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": "knowledge:evidence-history-not-present"},
        headers=owner_headers,
    )
    assert foreign_history.status_code == missing_history.status_code == 404
    assert foreign_history.content == missing_history.content
    assert knowledge_id not in foreign_history.text
    assert assessment.json()["id"] not in foreign_history.text
    for marker in (
        "FOREIGN-EVIDENCE-HISTORY-",
        "FOREIGN-EVIDENCE-ASSESSMENT-PRIVATE-NOTES",
    ):
        assert marker not in foreign_history.text

    # The originating workspace still sees its complete assessment history.
    own_history = client.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": knowledge_id},
        headers=foreign_headers,
    )
    assert own_history.status_code == 200, own_history.text
    assert [item["id"] for item in own_history.json()] == [assessment.json()["id"]]
    assert own_history.json()[0]["notes"] == "FOREIGN-EVIDENCE-ASSESSMENT-PRIVATE-NOTES"
