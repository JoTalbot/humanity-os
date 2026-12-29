"""Route-wide regression coverage for the temporary non-owner API deny gate."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app


@pytest.mark.parametrize(
    ("role", "status"),
    (
        ("admin", "active"),
        ("editor", "active"),
        ("reviewer", "active"),
        ("viewer", "suspended"),
        ("viewer", "revoked"),
    ),
)
def test_every_registered_v1_route_fails_closed_for_non_owner_roles_and_inactive_memberships(
    tmp_path, role, status
):
    """No non-owner role or inactive membership may reach any /v1 handler."""
    database = tmp_path / f"route-role-matrix-{role}-{status}.sqlite3"
    app = create_app(str(database))
    principal_id = f"principal:route-matrix-{role}-{status}"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2026-12-29T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:local-owner', ?, ?, 'active',
                         '2026-12-29T00:00:00+00:00')""",
            (f"membership:{principal_id}", principal_id, role),
        )
        if status != "active":
            connection.execute(
                "UPDATE workspace_memberships SET status = ? WHERE principal_id = ?",
                (status, principal_id),
            )

    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)
    handler_calls = []

    async def probe_handler():
        handler_calls.append("called")
        return {"unexpected": "handler executed"}

    app.add_api_route("/v1/__role_matrix_probe", probe_handler, methods=["GET", "POST"])

    route_methods = {
        (route.path, method)
        for route in app.routes
        if getattr(route, "path", "").startswith("/v1/")
        for method in (getattr(route, "methods", None) or set())
    }
    assert route_methods, "the route matrix must cover the registered /v1 API"

    for path, method in sorted(route_methods):
        headers = (
            {"X-CSRF-Token": csrf}
            if method not in {"GET", "HEAD", "OPTIONS"}
            else {}
        )
        response = client.request(method, path, headers=headers)
        assert response.status_code == 403, (
            f"{role}/{status} escaped the non-owner gate at "
            f"{method} {path}: {response.status_code} {response.text}"
        )

    assert handler_calls == [], (
        f"{role}/{status} reached the probe handler despite the fail-closed gate"
    )
