"""Route-wide fail-closed coverage for authenticated principals without membership."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app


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
    handler_calls = []

    async def probe_handler():
        handler_calls.append("called")
        return {"unexpected": "handler executed"}

    app.add_api_route(
        "/v1/__nonmember_matrix_probe",
        probe_handler,
        methods=["GET", "POST"],
    )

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
            f"authenticated non-member escaped the fail-closed gate at "
            f"{method} {path}: {response.status_code} {response.text}"
        )

    assert handler_calls == [], (
        "an authenticated principal without workspace membership "
        "reached a /v1 handler"
    )
