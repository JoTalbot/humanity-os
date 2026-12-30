import sqlite3

from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_workspace_selection_cannot_cross_another_membership_boundary(tmp_path):
    database = tmp_path / "workspace-selection-isolation.sqlite3"
    app = create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2026-12-30T00:00:00+00:00')""",
            ("principal:workspace-alpha", "Workspace alpha"),
        )
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2026-12-30T00:00:00+00:00')""",
            ("principal:workspace-beta", "Workspace beta"),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:beta', 'beta', 'Workspace beta', 'personal',
                   'private', ?, '2026-12-30T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-30T00:00:00+00:00')""",
            (
                (
                    "membership:alpha",
                    OWNER_WORKSPACE_ID,
                    "principal:workspace-alpha",
                ),
                (
                    "membership:beta",
                    "workspace:beta",
                    "principal:workspace-beta",
                ),
            ),
        )

    reached_handlers = []

    async def workspace_context(request: Request):
        reached_handlers.append(request.state.principal_id)
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
        }

    app.add_api_route(
        "/test/workspace-selection-context", workspace_context, methods=["GET"]
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    alpha_token, _ = app.state.auth_store.create_session("principal:workspace-alpha")
    beta_token, _ = app.state.auth_store.create_session("principal:workspace-beta")

    client.cookies.set("humanity_session", alpha_token)
    alpha_context = client.get(
        "/test/workspace-selection-context",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert alpha_context.status_code == 200
    assert alpha_context.json() == {
        "principal_id": "principal:workspace-alpha",
        "workspace_id": OWNER_WORKSPACE_ID,
    }

    reached_before_denial = list(reached_handlers)
    cross_workspace = client.get(
        "/test/workspace-selection-context",
        headers={"X-Humanity-Workspace": "workspace:beta"},
    )
    assert cross_workspace.status_code == 403
    assert reached_handlers == reached_before_denial
    assert "workspace:beta" not in cross_workspace.text

    client.cookies.set("humanity_session", beta_token)
    beta_context = client.get(
        "/test/workspace-selection-context",
        headers={"X-Humanity-Workspace": "workspace:beta"},
    )
    assert beta_context.status_code == 200
    assert beta_context.json() == {
        "principal_id": "principal:workspace-beta",
        "workspace_id": "workspace:beta",
    }

    reached_before_reverse_denial = list(reached_handlers)
    reverse_cross_workspace = client.get(
        "/test/workspace-selection-context",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert reverse_cross_workspace.status_code == 403
    assert reached_handlers == reached_before_reverse_denial
    assert OWNER_WORKSPACE_ID not in reverse_cross_workspace.text
