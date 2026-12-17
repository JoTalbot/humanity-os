"""Regression coverage for side-effect-free non-owner API denials."""
import re
import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def _add_editor(database: str, principal_id: str) -> None:
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Non-owner route probe', 'active',
                       '2026-12-17T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-17T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id),
        )


def _database_dump(database: str) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(connection.iterdump())


def test_every_registered_non_owner_mutation_route_is_denied_without_side_effects(
    tmp_path,
):
    database = str(tmp_path / "all-route-denials.sqlite3")
    app = create_app(database)
    principal_id = "principal:route-denial-probe"
    _add_editor(database, principal_id)

    client = TestClient(app, client=("127.0.0.1", 50000))
    session_token, csrf_token = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", session_token)

    mutations = sorted(
        {
            (route.path, method)
            for route in app.routes
            if getattr(route, "path", "").startswith("/v1/")
            for method in (getattr(route, "methods", None) or set())
            if method in {"POST", "PUT", "PATCH", "DELETE"}
        }
    )
    assert len(mutations) >= 20, "Route inventory unexpectedly shrank; review this test."

    for route_path, method in mutations:
        request_path = re.sub(r"\{[^}]+\}", "non-owner-probe", route_path)
        before = _database_dump(database)
        response = client.request(
            method,
            request_path,
            json={},
            headers={"X-CSRF-Token": csrf_token},
        )
        assert response.status_code == 403, (
            f"{method} {route_path} was not denied: "
            f"{response.status_code} {response.text}"
        )
        assert _database_dump(database) == before, (
            f"{method} {route_path} changed persistent state before denial"
        )



def test_every_registered_non_owner_read_route_is_denied_without_side_effects(
    tmp_path,
):
    database = str(tmp_path / "all-read-route-denials.sqlite3")
    app = create_app(database)
    principal_id = "principal:read-route-denial-probe"
    _add_editor(database, principal_id)

    client = TestClient(app, client=("127.0.0.1", 50001))
    session_token, _ = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", session_token)

    reads = sorted(
        {
            route.path
            for route in app.routes
            if getattr(route, "path", "").startswith("/v1/")
            and "GET" in (getattr(route, "methods", None) or set())
        }
    )
    assert len(reads) >= 20, "Read-route inventory unexpectedly shrank; review this test."

    for route_path in reads:
        request_path = re.sub(r"\\{[^}]+\\}", "non-owner-probe", route_path)
        before = _database_dump(database)
        response = client.get(request_path)
        assert response.status_code == 403, (
            f"GET {route_path} was not denied: "
            f"{response.status_code} {response.text}"
        )
        assert _database_dump(database) == before, (
            f"GET {route_path} changed persistent state before denial"
        )
