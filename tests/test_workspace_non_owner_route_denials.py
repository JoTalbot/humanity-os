"""Ensure the temporary non-owner API gate denies every registered route without writes."""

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
                       '2026-12-18T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-18T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id),
        )


def _database_dump(database: str) -> tuple[str, ...]:
    with sqlite3.connect(database) as connection:
        return tuple(connection.iterdump())


def _registered_routes(app, methods: set[str]) -> list[tuple[str, str]]:
    return sorted(
        {
            (route.path, method)
            for route in app.routes
            if getattr(route, "path", "").startswith("/v1/")
            for method in (getattr(route, "methods", None) or set())
            if method in methods
        }
    )


def _request_path(route_path: str) -> str:
    return re.sub(r"\{[^}]+\}", "non-owner-probe", route_path)


def test_every_registered_non_owner_read_route_is_denied_without_side_effects(tmp_path):
    database = str(tmp_path / "non-owner-read-route-denials.sqlite3")
    app = create_app(database)
    principal_id = "principal:read-route-denial-probe"
    _add_editor(database, principal_id)

    client = TestClient(app, client=("127.0.0.1", 51001))
    session_token, _ = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", session_token)

    reads = _registered_routes(app, {"GET", "HEAD"})
    assert len(reads) >= 20, "Read-route inventory unexpectedly shrank; review coverage."

    for route_path, method in reads:
        before = _database_dump(database)
        response = client.request(method, _request_path(route_path))
        assert response.status_code == 403, (
            f"{method} {route_path} was not denied: "
            f"{response.status_code} {response.text}"
        )
        assert _database_dump(database) == before, (
            f"{method} {route_path} changed persistent state before denial"
        )


def test_every_registered_non_owner_mutation_route_is_denied_without_side_effects(
    tmp_path,
):
    database = str(tmp_path / "non-owner-mutation-route-denials.sqlite3")
    app = create_app(database)
    principal_id = "principal:mutation-route-denial-probe"
    _add_editor(database, principal_id)

    client = TestClient(app, client=("127.0.0.1", 51002))
    session_token, csrf_token = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", session_token)

    mutations = _registered_routes(app, {"POST", "PUT", "PATCH", "DELETE"})
    assert len(mutations) >= 20, (
        "Mutation-route inventory unexpectedly shrank; review coverage."
    )

    for route_path, method in mutations:
        before = _database_dump(database)
        response = client.request(
            method,
            _request_path(route_path),
            headers={"X-CSRF-Token": csrf_token},
        )
        assert response.status_code == 403, (
            f"{method} {route_path} was not denied: "
            f"{response.status_code} {response.text}"
        )
        assert _database_dump(database) == before, (
            f"{method} {route_path} changed persistent state before denial"
        )
