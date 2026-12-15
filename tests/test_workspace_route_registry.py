from fastapi.testclient import TestClient

from humanity_os.app import _workspace_capability_for_route, create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID


def test_every_registered_v1_route_method_has_an_explicit_workspace_policy(tmp_path):
    app = create_app(str(tmp_path / "workspace-route-registry.sqlite3"))

    api_methods = {
        (method.upper(), route.path)
        for route in app.router.routes
        if isinstance(getattr(route, "path", None), str)
        and route.path.startswith("/v1/")
        for method in (getattr(route, "methods", None) or set())
    }

    assert api_methods, "expected the application to register its /v1 API routes"

    unclassified = sorted(
        (method, path)
        for method, path in api_methods
        if _workspace_capability_for_route(path, method) is None
    )
    assert not unclassified, (
        "Every /v1 route/method must be explicitly classified in the workspace "
        f"authorization registry; unclassified: {unclassified}"
    )


def test_sensitive_routes_keep_their_dedicated_capabilities():
    assert _workspace_capability_for_route(
        "/v1/workspace/export", "GET"
    ) == "workspace:manage"
    assert _workspace_capability_for_route(
        "/v1/memory/proposals/{proposal_id}/approve", "POST"
    ) == "memory:approve"
    assert _workspace_capability_for_route(
        "/v1/claims/{claim_id}/assessments", "POST"
    ) == "claims:assess"
    assert _workspace_capability_for_route(
        "/v1/evidence-assessments", "POST"
    ) == "evidence:review"
    assert _workspace_capability_for_route(
        "/v1/conflicts/{conflict_id}/decision", "POST"
    ) == "conflicts:resolve"
    assert _workspace_capability_for_route(
        "/v1/agents/{agent_id}/invoke", "POST"
    ) == "agents:invoke"


def test_unknown_route_and_unreviewed_method_fail_closed(tmp_path):
    assert _workspace_capability_for_route(
        "/v1/unreviewed-resource", "GET"
    ) is None
    assert _workspace_capability_for_route("/v1/knowledge", "DELETE") is None

    app = create_app(str(tmp_path / "unknown-route.sqlite3"))
    app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    session, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)

    def unreviewed_route():
        return {"reachable": True}

    app.add_api_route("/v1/unreviewed-resource", unreviewed_route, methods=["GET"])
    client = TestClient(app, client=("127.0.0.1", 50710))
    client.cookies.set("humanity_session", session)

    response = client.get("/v1/unreviewed-resource")
    assert response.status_code == 403
    assert response.json() == {
        "detail": "No workspace authorization policy for this API route"
    }


def test_local_unauthenticated_mode_cannot_reach_workspace_api(tmp_path):
    app = create_app(
        str(tmp_path / "local-unauthenticated-api.sqlite3"),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50711))

    response = client.get("/v1/knowledge")

    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required"}
