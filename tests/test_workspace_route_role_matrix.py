"""Route-wide regression coverage for the temporary non-owner API deny gate."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app


@pytest.mark.parametrize(
    ("role", "status"),
    (
        # Every non-owner role must remain denied for every membership state.
        # The active owner is also blocked while the collaborative-data gate is closed.
        ("owner", "active"),
        ("admin", "active"),
        ("admin", "suspended"),
        ("admin", "revoked"),
        ("editor", "active"),
        ("editor", "suspended"),
        ("editor", "revoked"),
        ("reviewer", "active"),
        ("reviewer", "suspended"),
        ("reviewer", "revoked"),
        ("viewer", "active"),
        ("viewer", "suspended"),
        ("viewer", "revoked"),
        # An inactive Owner membership must also lose access immediately.
        ("owner", "suspended"),
        ("owner", "revoked"),
        # A valid principal with no membership must not reach any API handler.
        ("non_member", "none"),
        # A pre-existing session must stop working after principal suspension.
        ("suspended_principal", "active"),
    ),
)
def test_every_registered_v1_route_fails_closed_for_role_and_membership_status_matrix(
    tmp_path, role, status
):
    """No identity may reach any /v1 handler while the release gate is closed."""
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
        if role != "non_member":
            membership_role = "editor" if role == "suspended_principal" else role
            membership_status = "active" if role == "suspended_principal" else status
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (?, 'workspace:local-owner', ?, ?, ?,
                             '2026-12-29T00:00:00+00:00')""",
                (
                    f"membership:{principal_id}",
                    principal_id,
                    membership_role,
                    membership_status,
                ),
            )
        # Keep the authorization dimension explicit: membership is varied,
        # while the principal remains active until the session is established.
        principal_status = connection.execute(
            "SELECT status FROM principals WHERE id = ?", (principal_id,)
        ).fetchone()[0]
        assert principal_status == "active"

    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)
    if role == "suspended_principal":
        # Revoke identity after session creation to exercise next-request checks.
        with sqlite3.connect(database) as connection:
            connection.execute(
                "UPDATE principals SET status = 'suspended' WHERE id = ?",
                (principal_id,),
            )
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

    expected_status = 401 if role == "suspended_principal" else 403
    for path, method in sorted(route_methods):
        headers = (
            {"X-CSRF-Token": csrf}
            if method not in {"GET", "HEAD", "OPTIONS"}
            else {}
        )
        response = client.request(method, path, headers=headers)
        assert response.status_code == expected_status, (
            f"{role}/{status} escaped the fail-closed gate at "
            f"{method} {path}: {response.status_code} {response.text}"
        )

    assert handler_calls == [], (
        f"{role}/{status} reached the probe handler despite the fail-closed gate"
    )


def test_active_owner_remains_blocked_while_collaborative_data_gate_is_closed(tmp_path):
    """An active owner must not bypass the global collaborative-data release gate."""
    database = tmp_path / "route-role-matrix-owner-active.sqlite3"
    app = create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES ('principal:owner', 'human', 'Owner', 'active',
                         '2026-12-31T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:principal:owner',
                   'workspace:local-owner',
                   'principal:owner',
                   'owner',
                   'active',
                   '2026-12-31T00:00:00+00:00'
               )"""
        )

    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session("principal:owner")
    client.cookies.set("humanity_session", token)
    handler_calls = []

    async def probe_handler():
        handler_calls.append("called")
        return {"role": "owner"}

    app.add_api_route(
        "/v1/__active_owner_gate_probe",
        probe_handler,
        methods=["GET", "POST"],
    )

    expected_detail = (
        "Collaborative data access is not enabled until all resource "
        "stores enforce workspace and personal-private author scope"
    )
    read = client.get("/v1/__active_owner_gate_probe")
    assert read.status_code == 403, read.text
    assert read.json() == {"detail": expected_detail}

    write = client.post(
        "/v1/__active_owner_gate_probe",
        headers={"X-CSRF-Token": csrf},
    )
    assert write.status_code == 403, write.text
    assert write.json() == {"detail": expected_detail}
    assert handler_calls == []


@pytest.mark.parametrize("membership_status", ("suspended", "revoked"))
def test_preissued_session_loses_access_on_next_request_across_every_v1_route(
    tmp_path, membership_status
):
    """A live session must not preserve access after membership suspension/revocation."""
    database = tmp_path / f"preissued-route-session-{membership_status}.sqlite3"
    app = create_app(str(database))
    principal_id = f"principal:preissued-route-{membership_status}"
    membership_id = f"membership:preissued-route-{membership_status}"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2027-01-02T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:local-owner', ?, 'editor', 'active',
                         '2027-01-02T00:00:00+00:00')""",
            (membership_id, principal_id),
        )

    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)

    handler_calls = []

    async def probe_handler():
        handler_calls.append("called")
        return {"unexpected": "handler executed"}

    app.add_api_route(
        "/v1/__preissued_membership_revocation_probe",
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

    # Prove the pre-issued session is live before changing membership state.
    baseline = client.get("/v1/__preissued_membership_revocation_probe")
    assert baseline.status_code == 403
    assert baseline.json() == {
        "detail": (
            "Collaborative data access is not enabled until all resource "
            "stores enforce workspace and personal-private author scope"
        )
    }

    # The same unexpired cookie must lose workspace context immediately.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET status = ? WHERE id = ?",
            (membership_status, membership_id),
        )

    for path, method in sorted(route_methods):
        headers = {"X-CSRF-Token": csrf} if method not in {"GET", "HEAD", "OPTIONS"} else {}
        response = client.request(method, path, headers=headers)
        assert response.status_code == 403, (
            f"pre-issued session retained access after membership {membership_status}: "
            f"{method} {path} returned {response.status_code} {response.text}"
        )
        if method != "HEAD":
            assert response.json() == {
                "detail": "Principal has no active workspace membership"
            }, (
                f"membership {membership_status} was not revalidated before "
                f"{method} {path}: {response.text}"
            )

    assert handler_calls == [], (
        f"pre-issued session reached an API handler after membership {membership_status}"
    )
