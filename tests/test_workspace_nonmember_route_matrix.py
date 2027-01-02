"""Route-wide fail-closed coverage for authenticated principals without membership."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app


def _registered_v1_route_methods(app):
    return {
        (route.path, method)
        for route in app.routes
        if getattr(route, "path", "").startswith("/v1/")
        for method in (getattr(route, "methods", None) or set())
    }


def _assert_no_v1_handler_runs_for_session(client, app, csrf, expected_status, label):
    handler_calls = []

    async def probe_handler():
        handler_calls.append("called")
        return {"unexpected": "handler executed"}

    app.add_api_route(
        f"/v1/__{label}_matrix_probe",
        probe_handler,
        methods=["GET", "POST"],
    )

    route_methods = _registered_v1_route_methods(app)
    assert route_methods, "the route matrix must cover the registered /v1 API"

    for path, method in sorted(route_methods):
        headers = (
            {"X-CSRF-Token": csrf}
            if method not in {"GET", "HEAD", "OPTIONS"}
            else {}
        )
        response = client.request(method, path, headers=headers)
        assert response.status_code == expected_status, (
            f"{label} principal escaped the fail-closed gate at "
            f"{method} {path}: {response.status_code} {response.text}"
        )

    assert handler_calls == [], (
        f"{label} principal reached a /v1 handler despite the fail-closed gate"
    )


def test_every_registered_v1_route_fails_closed_for_authenticated_nonmember(tmp_path):
    """A valid session without membership must never reach a /v1 handler."""
    database = tmp_path / "nonmember-route-matrix.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:route-matrix-nonmember"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2026-12-30T00:00:00+00:00')""",
            (principal_id, principal_id),
        )

    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)
    _assert_no_v1_handler_runs_for_session(
        client, app, csrf, 403, "nonmember"
    )


def test_every_registered_v1_route_rejects_existing_session_after_principal_suspension(
    tmp_path,
):
    """Suspension must invalidate an existing session before any /v1 handler runs."""
    database = tmp_path / "suspended-principal-route-matrix.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:route-matrix-suspended"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2026-12-30T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:route-matrix-suspended',
                   'workspace:local-owner', ?, 'editor', 'active',
                   '2026-12-30T00:00:00+00:00'
               )""",
            (principal_id,),
        )

    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)

    # Revoke the principal only after its session exists: this exercises
    # next-request authorization rather than session-creation rejection.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (principal_id,),
        )

    _assert_no_v1_handler_runs_for_session(
        client, app, csrf, 401, "suspended"
    )
