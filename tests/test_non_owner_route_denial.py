import re
import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def _add_editor(database):
    principal_id = "principal:route-denial-editor"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Route Denial Editor', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-15T00:00:00+00:00')""",
            ("membership:route-denial-editor", OWNER_WORKSPACE_ID, principal_id),
        )
    return principal_id


def _database_snapshot(database):
    with sqlite3.connect(database) as connection:
        tables = connection.execute(
            """SELECT name FROM sqlite_master
               WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
               ORDER BY name"""
        ).fetchall()
        return {
            name: tuple(
                sorted(
                    connection.execute(f'SELECT * FROM "{name}"').fetchall(),
                    key=repr,
                )
            )
            for (name,) in tables
        }


def test_every_v1_route_method_denies_non_owner_without_database_side_effects(tmp_path):
    database = tmp_path / "non-owner-route-denial.sqlite3"
    app = create_app(str(database))
    principal_id = _add_editor(database)
    token, csrf = app.state.auth_store.create_session(principal_id)
    client = TestClient(app, client=("127.0.0.1", 50901))
    client.cookies.set("humanity_session", token)

    headers = {
        "X-CSRF-Token": csrf,
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
    }
    api_methods = sorted({
        (method.upper(), route.path)
        for route in app.router.routes
        if isinstance(getattr(route, "path", None), str)
        and route.path.startswith("/v1/")
        for method in (getattr(route, "methods", None) or set())
    })
    assert api_methods, "expected registered /v1 routes"

    before = _database_snapshot(database)
    denied = []
    for method, route_path in api_methods:
        request_path = re.sub(r"\{[^{}]+(?::[^{}]+)?\}", "1", route_path)
        response = client.request(
            method,
            request_path,
            headers=headers,
            json={} if method in {"POST", "PUT", "PATCH"} else None,
        )
        denied.append((method, route_path, response.status_code))

    after = _database_snapshot(database)
    assert all(status == 403 for _, _, status in denied), (
        "Every non-owner /v1 route/method must remain denied; "
        f"unexpected responses: {[item for item in denied if item[2] != 403]}"
    )
    assert after == before, (
        "Denied non-owner /v1 requests must not mutate database contents; "
        "the before/after table snapshots differ"
    )
