"""Authenticated HTTP tenant-isolation regression for the knowledge export route."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_knowledge_export_is_scoped_to_selected_workspace(tmp_path):
    database = tmp_path / "knowledge-export-http-tenant-isolation.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:knowledge-export-http-foreign"
    created_at = "2027-01-02T00:00:00+00:00"

    # Keep the principal constant so this exercises tenant scoping, not
    # membership denial: the same human owns both workspaces.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode,
                   created_by_principal_id, created_at
               ) VALUES (?, 'knowledge-export-http-foreign',
                         'Knowledge Export HTTP Foreign', 'shared', 'workspace', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:knowledge-export-http-foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50983))
    client.cookies.set("humanity_session", token)
    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf,
    }
    foreign_headers = {
        "X-Humanity-Workspace": foreign_workspace,
        "X-CSRF-Token": csrf,
    }

    owner_record = client.post(
        "/v1/knowledge",
        headers=owner_headers,
        json={
            "kind": "observation",
            "title": "OWNER-KNOWLEDGE-EXPORT-HTTP-TITLE",
            "content": "OWNER-KNOWLEDGE-EXPORT-HTTP-CONTENT",
            "visibility": "shared",
        },
    )
    foreign_record = client.post(
        "/v1/knowledge",
        headers=foreign_headers,
        json={
            "kind": "observation",
            "title": "FOREIGN-KNOWLEDGE-EXPORT-HTTP-TITLE",
            "content": "FOREIGN-KNOWLEDGE-EXPORT-HTTP-PRIVATE-CONTENT",
            "visibility": "shared",
        },
    )
    assert owner_record.status_code == foreign_record.status_code == 201
    owner_id = owner_record.json()["id"]
    foreign_id = foreign_record.json()["id"]

    owner_export = client.get("/v1/knowledge/export", headers=owner_headers)
    foreign_export = client.get("/v1/knowledge/export", headers=foreign_headers)
    assert owner_export.status_code == foreign_export.status_code == 200

    owner_items = {item["id"] for item in owner_export.json()["items"]}
    foreign_items = {item["id"] for item in foreign_export.json()["items"]}
    assert owner_id in owner_items
    assert foreign_id not in owner_items
    assert foreign_id in foreign_items
    assert owner_id not in foreign_items

    assert "OWNER-KNOWLEDGE-EXPORT-HTTP-CONTENT" in owner_export.text
    assert "FOREIGN-KNOWLEDGE-EXPORT-HTTP-" not in owner_export.text
    assert "FOREIGN-KNOWLEDGE-EXPORT-HTTP-PRIVATE-CONTENT" in foreign_export.text
    assert "OWNER-KNOWLEDGE-EXPORT-HTTP-" not in foreign_export.text
