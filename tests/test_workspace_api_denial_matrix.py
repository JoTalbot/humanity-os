import re
import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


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
            (
                "membership:route-denial-matrix",
                OWNER_WORKSPACE_ID,
                principal_id,
            ),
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
            snapshot[table] = connection.execute(
                f"SELECT * FROM {quoted} ORDER BY rowid"
            ).fetchall()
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
        path = re.sub(r"\\{[^{}]+\\}", "known-foreign-id", template)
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
