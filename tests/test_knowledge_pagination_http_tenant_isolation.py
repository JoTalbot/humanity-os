"""HTTP regression for knowledge pagination cursor tenant isolation."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_knowledge_cursor_cannot_be_replayed_in_another_workspace(tmp_path):
    database = tmp_path / "knowledge-pagination-http-tenant-isolation.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    foreign_workspace = "workspace:knowledge-pagination-http-foreign"
    created_at = "2027-01-02T00:00:00+00:00"

    # The same authenticated human owns both workspaces. This isolates cursor
    # binding from membership denial and exercises the HTTP workspace selector.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'knowledge-pagination-http-foreign',
                         'Knowledge Pagination HTTP Foreign',
                         'shared', 'workspace', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:knowledge-pagination-http-foreign',
                   ?, ?, 'owner', 'active', ?
               )""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )

    owner_records = [
        store.create(
            KnowledgeRecord(
                kind="observation",
                title=f"Owner knowledge cursor HTTP {index}",
                content=f"OWNER-KNOWLEDGE-CURSOR-HTTP-{index}-PRIVATE",
                visibility="shared",
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
        for index in range(2)
    ]
    foreign_records = [
        store.create(
            KnowledgeRecord(
                kind="observation",
                title=f"Foreign knowledge cursor HTTP {index}",
                content=f"FOREIGN-KNOWLEDGE-CURSOR-HTTP-{index}-PRIVATE",
                visibility="shared",
            ),
            workspace_id=foreign_workspace,
            actor_id=OWNER_PRINCIPAL_ID,
        )
        for index in range(2)
    ]

    session_token, _csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50973))
    client.cookies.set("humanity_session", session_token)
    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    foreign_headers = {"X-Humanity-Workspace": foreign_workspace}

    owner_first_page = client.get(
        "/v1/knowledge", params={"limit": 1}, headers=owner_headers
    )
    assert owner_first_page.status_code == 200, owner_first_page.text
    owner_cursor = owner_first_page.json()["next_cursor"]
    assert owner_cursor
    assert len(owner_first_page.json()["items"]) == 1

    owner_next_page = client.get(
        "/v1/knowledge",
        params={"limit": 1, "cursor": owner_cursor},
        headers=owner_headers,
    )
    assert owner_next_page.status_code == 200, owner_next_page.text
    assert owner_next_page.json()["next_cursor"] is None
    assert {
        item["id"]
        for item in owner_first_page.json()["items"] + owner_next_page.json()["items"]
    } == {record.id for record in owner_records}

    # A valid membership in another tenant must not make a foreign cursor
    # usable. The rejection must not reveal either tenant's records.
    replayed_cursor = client.get(
        "/v1/knowledge",
        params={"limit": 1, "cursor": owner_cursor},
        headers=foreign_headers,
    )
    assert replayed_cursor.status_code == 400
    assert replayed_cursor.json() == {"detail": "Invalid pagination cursor"}
    for record in owner_records + foreign_records:
        assert record.id not in replayed_cursor.text
        assert record.title not in replayed_cursor.text
        assert record.content not in replayed_cursor.text

    # The foreign workspace can still paginate with a cursor minted there.
    foreign_first_page = client.get(
        "/v1/knowledge", params={"limit": 1}, headers=foreign_headers
    )
    assert foreign_first_page.status_code == 200, foreign_first_page.text
    foreign_cursor = foreign_first_page.json()["next_cursor"]
    assert foreign_cursor
    foreign_next_page = client.get(
        "/v1/knowledge",
        params={"limit": 1, "cursor": foreign_cursor},
        headers=foreign_headers,
    )
    assert foreign_next_page.status_code == 200, foreign_next_page.text
    assert foreign_next_page.json()["next_cursor"] is None
    foreign_page_ids = {
        item["id"]
        for item in foreign_first_page.json()["items"]
        + foreign_next_page.json()["items"]
    }
    assert foreign_page_ids == {record.id for record in foreign_records}
    assert foreign_page_ids.isdisjoint({record.id for record in owner_records})
