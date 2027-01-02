"""HTTP tenant-isolation regression for memory pagination cursors."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_memory_proposal_cursor_cannot_be_replayed_in_another_workspace(tmp_path):
    database = tmp_path / "memory-pagination-http-isolation.sqlite3"
    app = create_app(str(database))
    store = app.state.memory_store
    foreign_workspace = "workspace:memory-pagination-foreign"
    created_at = "2027-01-02T00:00:00+00:00"

    # The same authenticated principal is an active owner in both workspaces.
    # This isolates cursor binding from membership denial: workspace selection
    # is valid, but a cursor minted for one tenant must not cross that boundary.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'memory-pagination-foreign', 'Memory Pagination Foreign',
                         'shared', 'workspace', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:memory-pagination-foreign', ?, ?, 'owner', 'active', ?
               )""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )

    owner_records = [
        store.create_proposal(
            title=f"Owner pagination private title {index}",
            content=f"OWNER-PAGINATION-PRIVATE-CONTENT-{index}",
            rationale="HTTP cursor tenant-isolation regression.",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
        for index in range(2)
    ]
    foreign_records = [
        store.create_proposal(
            title=f"Foreign pagination private title {index}",
            content=f"FOREIGN-PAGINATION-PRIVATE-CONTENT-{index}-MUST-NOT-LEAK",
            rationale="HTTP cursor tenant-isolation regression.",
            workspace_id=foreign_workspace,
            actor_id=OWNER_PRINCIPAL_ID,
        )
        for index in range(2)
    ]

    session_token, _csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50971))
    client.cookies.set("humanity_session", session_token)

    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    foreign_headers = {"X-Humanity-Workspace": foreign_workspace}

    first_page = client.get(
        "/v1/memory/proposals", params={"limit": 1}, headers=owner_headers
    )
    assert first_page.status_code == 200, first_page.text
    first_items = first_page.json()["items"]
    cursor = first_page.json()["next_cursor"]
    assert len(first_items) == 1
    assert cursor

    owner_next_page = client.get(
        "/v1/memory/proposals",
        params={"limit": 1, "cursor": cursor},
        headers=owner_headers,
    )
    assert owner_next_page.status_code == 200, owner_next_page.text
    assert len(owner_next_page.json()["items"]) == 1
    assert owner_next_page.json()["next_cursor"] is None
    assert {
        item["id"] for item in first_items + owner_next_page.json()["items"]
    } == {record["id"] for record in owner_records}

    replayed_cursor = client.get(
        "/v1/memory/proposals",
        params={"limit": 1, "cursor": cursor},
        headers=foreign_headers,
    )
    assert replayed_cursor.status_code == 400
    assert replayed_cursor.json() == {"detail": "Invalid pagination cursor"}
    for record in owner_records + foreign_records:
        assert record["id"] not in replayed_cursor.text
    for marker in (
        "OWNER-PAGINATION-PRIVATE-CONTENT-",
        "FOREIGN-PAGINATION-PRIVATE-CONTENT-",
        "Owner pagination private title",
        "Foreign pagination private title",
    ):
        assert marker not in replayed_cursor.text

    # The foreign tenant can paginate independently with its own cursor.
    foreign_first_page = client.get(
        "/v1/memory/proposals", params={"limit": 1}, headers=foreign_headers
    )
    assert foreign_first_page.status_code == 200, foreign_first_page.text
    foreign_cursor = foreign_first_page.json()["next_cursor"]
    assert foreign_cursor
    foreign_next_page = client.get(
        "/v1/memory/proposals",
        params={"limit": 1, "cursor": foreign_cursor},
        headers=foreign_headers,
    )
    assert foreign_next_page.status_code == 200, foreign_next_page.text
    assert {
        item["id"]
        for item in foreign_first_page.json()["items"] + foreign_next_page.json()["items"]
    } == {record["id"] for record in foreign_records}
    assert all(
        item["id"] not in {record["id"] for record in owner_records}
        for item in foreign_first_page.json()["items"] + foreign_next_page.json()["items"]
    )



def test_approved_memory_library_cursor_cannot_be_replayed_in_another_workspace(tmp_path):
    database = tmp_path / "approved-memory-pagination-http-isolation.sqlite3"
    app = create_app(str(database))
    store = app.state.memory_store
    foreign_workspace = "workspace:approved-memory-pagination-foreign"
    created_at = "2027-01-02T00:00:00+00:00"

    # The same authenticated human is an active owner in both workspaces.
    # This isolates cursor binding from membership denial.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'approved-memory-pagination-foreign',
                         'Approved Memory Pagination Foreign',
                         'shared', 'workspace', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:approved-memory-pagination-foreign',
                   ?, ?, 'owner', 'active', ?
               )""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )

    def approved_records(workspace_id: str, prefix: str) -> list[dict]:
        records = []
        for index in range(2):
            proposal = store.create_proposal(
                title=f"{prefix} private title {index}",
                content=f"{prefix}-PRIVATE-CONTENT-{index}-MUST-NOT-LEAK",
                rationale="Approved-memory HTTP cursor tenant-isolation regression.",
                workspace_id=workspace_id,
                actor_id=OWNER_PRINCIPAL_ID,
                principal_id=OWNER_PRINCIPAL_ID,
            )
            records.append(
                store.approve(
                    proposal["id"],
                    workspace_id=workspace_id,
                    actor_id=OWNER_PRINCIPAL_ID,
                    principal_id=OWNER_PRINCIPAL_ID,
                )
            )
        return records

    owner_records = approved_records(OWNER_WORKSPACE_ID, "OWNER-APPROVED-MEMORY")
    foreign_records = approved_records(foreign_workspace, "FOREIGN-APPROVED-MEMORY")

    session_token, _csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50972))
    client.cookies.set("humanity_session", session_token)
    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    foreign_headers = {"X-Humanity-Workspace": foreign_workspace}

    owner_first_page = client.get(
        "/v1/memories", params={"limit": 1}, headers=owner_headers
    )
    assert owner_first_page.status_code == 200, owner_first_page.text
    owner_cursor = owner_first_page.json()["next_cursor"]
    assert owner_cursor
    assert len(owner_first_page.json()["items"]) == 1

    owner_next_page = client.get(
        "/v1/memories",
        params={"limit": 1, "cursor": owner_cursor},
        headers=owner_headers,
    )
    assert owner_next_page.status_code == 200, owner_next_page.text
    assert owner_next_page.json()["next_cursor"] is None
    assert {
        item["id"]
        for item in owner_first_page.json()["items"] + owner_next_page.json()["items"]
    } == {record["id"] for record in owner_records}

    replayed_cursor = client.get(
        "/v1/memories",
        params={"limit": 1, "cursor": owner_cursor},
        headers=foreign_headers,
    )
    assert replayed_cursor.status_code == 400
    assert replayed_cursor.json() == {"detail": "Invalid pagination cursor"}
    for record in owner_records + foreign_records:
        assert record["id"] not in replayed_cursor.text
    for marker in (
        "OWNER-APPROVED-MEMORY-PRIVATE-CONTENT-",
        "FOREIGN-APPROVED-MEMORY-PRIVATE-CONTENT-",
        "OWNER-APPROVED-MEMORY private title",
        "FOREIGN-APPROVED-MEMORY private title",
    ):
        assert marker not in replayed_cursor.text

    foreign_first_page = client.get(
        "/v1/memories", params={"limit": 1}, headers=foreign_headers
    )
    assert foreign_first_page.status_code == 200, foreign_first_page.text
    foreign_cursor = foreign_first_page.json()["next_cursor"]
    assert foreign_cursor
    foreign_next_page = client.get(
        "/v1/memories",
        params={"limit": 1, "cursor": foreign_cursor},
        headers=foreign_headers,
    )
    assert foreign_next_page.status_code == 200, foreign_next_page.text
    assert foreign_next_page.json()["next_cursor"] is None
    assert {
        item["id"]
        for item in foreign_first_page.json()["items"] + foreign_next_page.json()["items"]
    } == {record["id"] for record in foreign_records}
    assert all(
        item["id"] not in {record["id"] for record in owner_records}
        for item in foreign_first_page.json()["items"] + foreign_next_page.json()["items"]
    )
