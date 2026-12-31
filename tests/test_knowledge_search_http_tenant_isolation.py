import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_knowledge_search_and_cursor_are_isolated_over_authenticated_http(tmp_path):
    database = tmp_path / "knowledge-search-http-isolation.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    foreign_workspace = "workspace:knowledge-search-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'knowledge-search-foreign', 'Knowledge Search Foreign',
                         'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:knowledge-search-foreign', ?, ?, 'owner', 'active',
                         '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    local_records = [
        store.create(
            KnowledgeRecord(
                kind="observation",
                title=f"Local search sentinel {index}",
                content=f"shared-tenant-search-sentinel local-only-{index}",
                visibility="workspace",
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
                title=f"Foreign search sentinel {index}",
                content=f"shared-tenant-search-sentinel foreign-only-{index}",
                visibility="workspace",
            ),
            workspace_id=foreign_workspace,
            actor_id=OWNER_PRINCIPAL_ID,
        )
        for index in range(2)
    ]

    token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", token)

    local_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    foreign_headers = {"X-Humanity-Workspace": foreign_workspace}

    local_search = client.get(
        "/v1/knowledge",
        params={"q": "shared-tenant-search-sentinel", "limit": 10},
        headers=local_headers,
    )
    assert local_search.status_code == 200
    assert {item["id"] for item in local_search.json()["items"]} == {
        item.id for item in local_records
    }
    assert all(
        "foreign-only-" not in item["content"]
        for item in local_search.json()["items"]
    )

    foreign_search = client.get(
        "/v1/knowledge",
        params={"q": "shared-tenant-search-sentinel", "limit": 10},
        headers=foreign_headers,
    )
    assert foreign_search.status_code == 200
    assert {item["id"] for item in foreign_search.json()["items"]} == {
        item.id for item in foreign_records
    }
    assert all(
        "local-only-" not in item["content"]
        for item in foreign_search.json()["items"]
    )

    foreign_only_search = client.get(
        "/v1/knowledge",
        params={"q": "foreign-only-0", "limit": 10},
        headers=local_headers,
    )
    assert foreign_only_search.status_code == 200
    assert foreign_only_search.json()["items"] == []
    assert "foreign-only-0" not in foreign_only_search.text
    assert foreign_records[0].id not in foreign_only_search.text

    first_page = client.get(
        "/v1/knowledge",
        params={"q": "shared-tenant-search-sentinel", "limit": 1},
        headers=local_headers,
    )
    assert first_page.status_code == 200
    cursor = first_page.json()["next_cursor"]
    assert cursor

    replayed_cursor = client.get(
        "/v1/knowledge",
        params={
            "q": "shared-tenant-search-sentinel",
            "limit": 1,
            "cursor": cursor,
        },
        headers=foreign_headers,
    )
    assert replayed_cursor.status_code == 400
    assert replayed_cursor.json()["detail"] == "Invalid pagination cursor"
    leaked_markers = [
        "foreign-only-",
        "local-only-",
        *(item.id for item in local_records + foreign_records),
    ]
    assert all(marker not in replayed_cursor.text for marker in leaked_markers)
