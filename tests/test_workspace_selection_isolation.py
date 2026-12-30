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

def test_existing_session_cannot_select_workspace_after_membership_revocation(tmp_path):
    database = tmp_path / "revoked-workspace-selection.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:revoked-workspace-selection"
    second_workspace = "workspace:revoked-selection-second"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', 'Revoked workspace member', 'active',
                         '2026-12-30T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode,
                   created_by_principal_id, created_at
               ) VALUES (?, 'revoked-selection-second', 'Second workspace', 'shared',
                         'workspace', ?, '2026-12-30T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-30T00:00:00+00:00')""",
            (
                (
                    "membership:revoked-selection-owner",
                    OWNER_WORKSPACE_ID,
                    principal_id,
                ),
                ("membership:revoked-selection-second", second_workspace, principal_id),
            ),
        )

    reached_handlers = []

    async def workspace_context(request: Request):
        reached_handlers.append(request.state.workspace_id)
        return {"workspace_id": request.state.workspace_id}

    app.add_api_route(
        "/test/revoked-workspace-selection-context",
        workspace_context,
        methods=["GET"],
    )
    client = TestClient(app, client=("127.0.0.1", 50000))
    token, _ = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)

    before_revocation = client.get(
        "/test/revoked-workspace-selection-context",
        headers={"X-Humanity-Workspace": second_workspace},
    )
    assert before_revocation.status_code == 200
    assert before_revocation.json() == {"workspace_id": second_workspace}

    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships
               SET status = 'revoked'
               WHERE principal_id = ? AND workspace_id = ?""",
            (principal_id, second_workspace),
        )

    reached_before_denial = list(reached_handlers)
    denied = client.get(
        "/test/revoked-workspace-selection-context",
        headers={"X-Humanity-Workspace": second_workspace},
    )
    assert denied.status_code == 403
    assert reached_handlers == reached_before_denial
    assert second_workspace not in denied.text

    retained_membership = client.get(
        "/test/revoked-workspace-selection-context",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert retained_membership.status_code == 200
    assert retained_membership.json() == {"workspace_id": OWNER_WORKSPACE_ID}
