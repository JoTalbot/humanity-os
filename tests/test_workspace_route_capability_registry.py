"""Regression coverage for the complete workspace-protected HTTP route registry."""

import sqlite3

from fastapi.routing import APIRoute

_EXPECTED_ROUTES = {
    ("/v1/answers/validate", "POST"): "resources:read",
    ("/v1/answers/context", "POST"): "resources:read",
    ("/v1/answers", "POST"): "resources:read",
    ("/v1/models/generate", "POST"): "resources:read",
    ("/v1/decisions", "POST"): "resources:create",
    ("/v1/decisions", "GET"): "resources:read",
    ("/v1/decisions/{decision_id}", "GET"): "resources:read",
    ("/v1/conflicts", "POST"): "resources:create",
    ("/v1/conflicts", "GET"): "resources:read",
    ("/v1/conflicts/{conflict_id}/decision", "POST"): "conflicts:resolve",
    ("/v1/claims", "POST"): "resources:create",
    ("/v1/claims", "GET"): "resources:read",
    ("/v1/claims/{claim_id}", "GET"): "resources:read",
    ("/v1/claims/{claim_id}/assessments", "POST"): "claims:assess",
    ("/v1/claims/{claim_id}/assessments", "GET"): "resources:read",
    ("/v1/claim-relations", "POST"): "resources:create",
    ("/v1/claim-relations", "GET"): "resources:read",
    ("/v1/reasoning/runs", "POST"): "resources:create",
    ("/v1/reasoning/compare", "POST"): "resources:create",
    ("/v1/reasoning/runs/{run_id}", "GET"): "resources:read",
    ("/v1/evidence-independence/analyze", "POST"): "resources:read",
    ("/v1/evidence-assessments", "POST"): "evidence:review",
    ("/v1/evidence-assessments", "GET"): "resources:read",
    ("/v1/memory/proposals", "POST"): "resources:create",
    ("/v1/memory/proposals", "GET"): "resources:read",
    ("/v1/memory/proposals/{proposal_id}", "GET"): "resources:read",
    ("/v1/memory/proposals/{proposal_id}/approve", "POST"): "memory:approve",
    ("/v1/memory/proposals/{proposal_id}/reject", "POST"): "memory:approve",
    ("/v1/memory/proposals/{proposal_id}/archive", "POST"): "resources:update",
    ("/v1/memory/proposals/{proposal_id}/restore", "POST"): "resources:update",
    ("/v1/memories", "GET"): "resources:read",
    ("/v1/memories/{memory_id}", "GET"): "resources:read",
    ("/v1/memories/{memory_id}/archive", "POST"): "resources:update",
    ("/v1/memories/{memory_id}/restore", "POST"): "resources:update",
    ("/v1/memory/events", "GET"): "resources:read",
    ("/v1/documents", "POST"): "resources:create",
    ("/v1/documents/file", "POST"): "resources:create",
    ("/v1/documents", "GET"): "resources:read",
    ("/v1/documents/{document_id}", "GET"): "resources:read",
    ("/v1/documents/{document_id}/source", "GET"): "resources:read",
    ("/v1/documents/{document_id}", "DELETE"): "resources:delete",
    ("/v1/documents/search", "POST"): "resources:read",
    ("/v1/documents/context", "POST"): "resources:read",
    ("/v1/agents", "GET"): "resources:read",
    ("/v1/agents/tools", "GET"): "resources:read",
    ("/v1/agents/{agent_id}/invoke", "POST"): "agents:invoke",
    ("/v1/agents/runs", "GET"): "resources:read",
    ("/v1/agents/events", "GET"): "resources:read",
    ("/v1/models/capabilities", "GET"): "resources:read",
    ("/v1/documents/answer", "POST"): "resources:read",
    ("/v1/knowledge", "POST"): "resources:create",
    ("/v1/knowledge", "GET"): "resources:read",
    ("/v1/workspace/export", "GET"): "workspace:manage",
    ("/v1/knowledge/export", "GET"): "workspace:manage",
    ("/v1/knowledge/{record_id}", "GET"): "resources:read",
    ("/v1/knowledge/{record_id}", "PUT"): "resources:update",
    ("/v1/knowledge/{record_id}/revisions", "GET"): "resources:read",
    ("/v1/knowledge/{record_id}", "DELETE"): "resources:delete",
}


def _registered_workspace_routes(app):
    return {
        (route.path, method)
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/v1/")
        for method in route.methods or set()
    }


def _database_snapshot(database):
    """Capture complete domain-table contents, not just row counts."""
    with sqlite3.connect(database) as connection:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        return {
            name: sorted(
                connection.execute(f'SELECT * FROM "{name}"').fetchall(),
                key=repr,
            )
            for name in names
        }


def test_every_registered_workspace_route_has_an_explicit_capability(tmp_path):
    import humanity_os.app as app_module

    app = app_module.create_app(
        str(tmp_path / "workspace-route-registry.sqlite3")
    )
    registered = _registered_workspace_routes(app)

    assert registered == set(_EXPECTED_ROUTES)
    assert {
        route: app_module._workspace_capability_for_request(*route)
        for route in registered
    } == _EXPECTED_ROUTES


def test_non_owner_is_denied_before_every_workspace_route_handler_or_write(tmp_path):
    import humanity_os.app as app_module
    import humanity_os.schema as schema_module

    database = tmp_path / "workspace-route-denial.sqlite3"
    app = app_module.create_app(str(database))
    principal_id = "principal:route-registry-viewer"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Route registry viewer', 'active',
                       '2026-12-16T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'viewer', 'active', '2026-12-16T00:00:00+00:00')""",
            ("membership:route-registry-viewer", schema_module.OWNER_WORKSPACE_ID, principal_id),
        )

    from fastapi.testclient import TestClient

    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)
    before = _database_snapshot(database)

    for route_path, method in sorted(_registered_workspace_routes(app)):
        request_path = "/".join(
            "route-registry-test-id"
            if segment.startswith("{") and segment.endswith("}")
            else segment
            for segment in route_path.split("/")
        )
        response = client.request(
            method,
            request_path,
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 403, (method, route_path, response.text)

    assert _database_snapshot(database) == before


def test_every_workspace_route_fails_closed_for_each_role_and_membership_status(
    tmp_path,
):
    """The transitional API gate denies every non-owner role/status uniformly."""
    from fastapi.testclient import TestClient

    import humanity_os.app as app_module
    import humanity_os.schema as schema_module

    database = tmp_path / "workspace-role-status-denial.sqlite3"
    app = app_module.create_app(str(database))

    cases = (
        ("admin", "active"),
        ("editor", "active"),
        ("reviewer", "active"),
        ("viewer", "active"),
        ("viewer", "suspended"),
        ("viewer", "revoked"),
        ("non-member", None),
    )
    principals = []
    with sqlite3.connect(database) as connection:
        for index, (role, status) in enumerate(cases):
            principal_id = f"principal:route-matrix-{index}"
            connection.execute(
                """INSERT INTO principals(
                       id, kind, display_name, status, created_at
                   ) VALUES (?, 'human', ?, 'active', '2026-12-29T00:00:00+00:00')""",
                (principal_id, principal_id),
            )
            if status is not None:
                connection.execute(
                    """INSERT INTO workspace_memberships(
                           id, workspace_id, principal_id, role, status, created_at
                       ) VALUES (?, ?, ?, ?, ?, '2026-12-29T00:00:00+00:00')""",
                    (
                        f"membership:route-matrix-{index}",
                        schema_module.OWNER_WORKSPACE_ID,
                        principal_id,
                        role,
                        status,
                    ),
                )
            principals.append((role, status, principal_id))

    sessions = []
    for role, status, principal_id in principals:
        token, csrf = app.state.auth_store.create_session(principal_id)
        sessions.append((role, status, token, csrf))

    client = TestClient(app, client=("127.0.0.1", 50000))
    owner_token, _ = app.state.auth_store.create_session(
        schema_module.OWNER_PRINCIPAL_ID
    )
    before = _database_snapshot(database)
    registered_routes = sorted(_registered_workspace_routes(app))

    for role, status, token, csrf in sessions:
        client.cookies.set("humanity_session", token)
        for route_path, method in registered_routes:
            request_path = "/".join(
                "route-matrix-test-id"
                if segment.startswith("{") and segment.endswith("}")
                else segment
                for segment in route_path.split("/")
            )
            response = client.request(
                method,
                request_path,
                headers={"X-CSRF-Token": csrf},
            )
            assert response.status_code == 403, (
                role, status, method, route_path, response.status_code, response.text
            )

    # A legitimate owner remains able to reach the owner-scoped API.
    client.cookies.set("humanity_session", owner_token)
    assert client.get("/v1/knowledge").status_code == 200

    # Rejected requests must not create, mutate, or delete domain rows.
    assert _database_snapshot(database) == before
