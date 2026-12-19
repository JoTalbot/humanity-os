import re
import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def _non_owner_client(database):
    app = create_app(str(database))
    principal_id = "principal:route-denial-matrix"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Route denial matrix', 'active',
                       '2026-12-18T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-18T00:00:00+00:00')""",
            ("membership:route-denial-matrix", OWNER_WORKSPACE_ID, principal_id),
        )
    token, csrf = app.state.auth_store.create_session(principal_id)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", token)
    return app, client, csrf


def _persistent_rows(database):
    with sqlite3.connect(database) as connection:
        tables = connection.execute(
            """SELECT name FROM sqlite_master
               WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
               ORDER BY name"""
        ).fetchall()
        snapshot = {}
        for (table,) in tables:
            if table == "auth_sessions":
                continue
            quoted = '"' + table.replace('"', '""') + '"'
            rows = connection.execute(f"SELECT * FROM {quoted}").fetchall()
            snapshot[table] = sorted(rows, key=repr)
        return snapshot


def test_every_registered_non_owner_api_method_is_denied_without_persistent_side_effects(
    tmp_path,
):
    database = tmp_path / "non-owner-api-denial-matrix.sqlite3"
    app, client, csrf = _non_owner_client(database)

    route_methods = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/v1/"):
            continue
        for method in getattr(route, "methods", None) or ():
            route_methods.add((method, path))

    assert route_methods, "Expected registered workspace API routes"
    before = _persistent_rows(database)
    denied = []

    for method, template in sorted(route_methods):
        path = re.sub(r"\{[^{}]+\}", "known-foreign-id", template)
        headers = {}
        if method not in {"GET", "HEAD", "OPTIONS"}:
            headers["X-CSRF-Token"] = csrf
        response = client.request(method, path, headers=headers, json={})
        assert response.status_code == 403, (
            f"Non-owner request unexpectedly reached {method} {template}: "
            f"{response.status_code} {response.text}"
        )
        denied.append((method, template))

    assert len(denied) == len(route_methods)
    assert _persistent_rows(database) == before


def test_nonmember_cannot_select_foreign_workspace_without_side_effects(tmp_path):
    database = tmp_path / "foreign-workspace-selection-denial.sqlite3"
    _app, client, csrf = _non_owner_client(database)
    foreign_principal = "principal:foreign-workspace-owner"
    foreign_workspace = "workspace:unjoined-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Foreign workspace owner', 'active',
                       '2026-12-19T00:00:00+00:00')""",
            (foreign_principal,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'unjoined-foreign', 'Unjoined foreign', 'shared',
                         'workspace', ?, '2026-12-19T00:00:00+00:00')""",
            (foreign_workspace, foreign_principal),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-19T00:00:00+00:00')""",
            ("membership:foreign-workspace-owner", foreign_workspace, foreign_principal),
        )

    before = _persistent_rows(database)
    selected_headers = {"X-Humanity-Workspace": foreign_workspace}
    read_response = client.get("/v1/knowledge", headers=selected_headers)
    write_response = client.post(
        "/v1/documents",
        json={"filename": "blocked.txt", "content": "must not be persisted"},
        headers={**selected_headers, "X-CSRF-Token": csrf},
    )

    assert read_response.status_code == 403
    assert write_response.status_code == 403
    assert _persistent_rows(database) == before



def test_every_api_method_denies_unjoined_workspace_selection_without_side_effects(
    tmp_path,
):
    database = tmp_path / "all-routes-unjoined-workspace-denial.sqlite3"
    app, client, csrf = _non_owner_client(database)
    foreign_principal = "principal:all-routes-foreign-owner"
    foreign_workspace = "workspace:all-routes-unjoined"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Foreign workspace owner', 'active',
                       '2026-12-19T00:00:00+00:00')""",
            (foreign_principal,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'all-routes-unjoined', 'All routes unjoined', 'shared',
                         'workspace', ?, '2026-12-19T00:00:00+00:00')""",
            (foreign_workspace, foreign_principal),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-19T00:00:00+00:00')""",
            (
                "membership:all-routes-foreign-owner",
                foreign_workspace,
                foreign_principal,
            ),
        )

    route_methods = set()
    for route in app.routes:
        template = getattr(route, "path", "")
        if not template.startswith("/v1/"):
            continue
        for method in getattr(route, "methods", None) or ():
            route_methods.add((method, template))

    assert route_methods, "Expected registered workspace API routes"
    before = _persistent_rows(database)
    denied = []
    for method, template in sorted(route_methods):
        path = re.sub(r"\{[^{}]+\}", "known-foreign-id", template)
        headers = {"X-Humanity-Workspace": foreign_workspace}
        if method not in {"GET", "HEAD", "OPTIONS"}:
            headers["X-CSRF-Token"] = csrf
        response = client.request(method, path, headers=headers, json={})
        assert response.status_code == 403, (
            f"Unjoined workspace reached {method} {template}: "
            f"{response.status_code} {response.text}"
        )
        denied.append((method, template))

    assert len(denied) == len(route_methods)
    assert _persistent_rows(database) == before


def test_every_api_method_denies_unknown_workspace_selection_without_side_effects(
    tmp_path,
):
    database = tmp_path / "all-routes-unknown-workspace-denial.sqlite3"
    app, client, csrf = _non_owner_client(database)
    unknown_workspace = "workspace:does-not-exist"

    route_methods = set()
    for route in app.routes:
        template = getattr(route, "path", "")
        if not template.startswith("/v1/"):
            continue
        for method in getattr(route, "methods", None) or ():
            route_methods.add((method, template))

    assert route_methods, "Expected registered workspace API routes"
    before = _persistent_rows(database)
    denied = []
    for method, template in sorted(route_methods):
        path = re.sub(r"\{[^{}]+\}", "known-foreign-id", template)
        headers = {"X-Humanity-Workspace": unknown_workspace}
        if method not in {"GET", "HEAD", "OPTIONS"}:
            headers["X-CSRF-Token"] = csrf
        response = client.request(method, path, headers=headers, json={})
        assert response.status_code == 403, (
            f"Unknown workspace reached {method} {template}: "
            f"{response.status_code} {response.text}"
        )
        denied.append((method, template))

    assert len(denied) == len(route_methods)
    assert _persistent_rows(database) == before
