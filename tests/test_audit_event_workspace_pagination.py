import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_auth_audit_pagination_keeps_workspace_filter_on_every_page(tmp_path):
    database = tmp_path / "audit-pagination-workspace-isolation.sqlite3"
    app = create_app(str(database))
    second_workspace = "workspace:audit-pagination-second"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'audit-second', 'Audit Second', 'personal', 'private', ?,
                         '2026-12-16T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-16T00:00:00+00:00')""",
            ("membership:owner:audit-second", second_workspace, OWNER_PRINCIPAL_ID),
        )

    auth = app.state.auth_store
    token, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", token)

    auth.record_audit_event(
        "owner_audit_page_1", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    auth.record_audit_event(
        "second_workspace_between_pages", workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    auth.record_audit_event(
        "owner_audit_page_2", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    auth.record_audit_event(
        "second_workspace_newest", workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    first_page = client.get(
        "/auth/events",
        params={"limit": 1},
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert first_page.status_code == 200, first_page.text
    first_items = first_page.json()["items"]
    assert [item["event_type"] for item in first_items] == ["owner_audit_page_2"]
    cursor = first_items[0]["id"]

    second_page = client.get(
        "/auth/events",
        params={"limit": 1, "before_id": cursor},
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert second_page.status_code == 200, second_page.text
    second_items = second_page.json()["items"]
    assert [item["event_type"] for item in second_items] == ["owner_audit_page_1"]
    assert second_items[0]["id"] < cursor

    assert auth.list_audit_events(workspace_id=None) == []
    assert auth.list_audit_events(workspace_id="workspace:unknown") == []
