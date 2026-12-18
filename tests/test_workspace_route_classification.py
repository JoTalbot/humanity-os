from humanity_os.app import create_app, workspace_capability_for_route


def test_every_registered_workspace_api_method_has_a_capability(tmp_path):
    app = create_app(str(tmp_path / "route-classification.sqlite3"))

    classified = []
    for route in app.routes:
        path = getattr(route, "path", "")
        if path != "/auth/events" and not path.startswith("/v1/"):
            continue
        for method in sorted(getattr(route, "methods", None) or ()):
            capability = workspace_capability_for_route(path, method)
            assert capability is not None, f"Unclassified workspace route: {method} {path}"
            classified.append((method, path, capability))

    assert classified
    assert ("GET", "/auth/events", "workspace:manage") in classified


def test_sensitive_workspace_routes_keep_dedicated_capabilities():
    expected = {
        ("POST", "/v1/claims/{claim_id}/assessments"): "claims:assess",
        ("GET", "/v1/claims/{claim_id}/assessments"): "resources:read",
        ("POST", "/v1/evidence-assessments"): "evidence:review",
        ("POST", "/v1/conflicts/{conflict_id}/decision"): "conflicts:resolve",
        ("POST", "/v1/agents/{agent_id}/invoke"): "agents:invoke",
        ("GET", "/v1/workspace/export"): "workspace:manage",
        ("GET", "/v1/knowledge/export"): "workspace:manage",
        ("POST", "/v1/memories/{memory_id}/archive"): "resources:update",
        ("POST", "/v1/memories/{memory_id}/restore"): "resources:update",
    }

    for (method, path), capability in expected.items():
        assert workspace_capability_for_route(path, method) == capability

    # Export privileges are attached to the actual GET endpoints only.
    assert workspace_capability_for_route("/v1/workspace/export", "POST") == "resources:create"
    assert workspace_capability_for_route("/v1/knowledge/export", "POST") == "resources:create"


def test_only_memory_proposal_decisions_receive_memory_approval_capability():
    assert workspace_capability_for_route(
        "/v1/memory/proposals/{proposal_id}/approve", "POST"
    ) == "memory:approve"
    assert workspace_capability_for_route(
        "/v1/memory/proposals/{proposal_id}/reject", "POST"
    ) == "memory:approve"

    # A future route with the same suffix must use its ordinary method policy,
    # not inherit a privileged memory capability by accident.
    assert workspace_capability_for_route(
        "/v1/workspace/members/{member_id}/approve", "POST"
    ) == "resources:create"
    assert workspace_capability_for_route(
        "/v1/claims/{claim_id}/reject", "POST"
    ) == "resources:create"


def test_sensitive_capabilities_require_exact_route_templates():
    # Similar-looking future routes must not inherit a capability reserved
    # for the currently registered resource operation.
    unrelated = {
        ("/v1/teams/{team_id}/archive", "POST"): "resources:create",
        ("/v1/claims/{claim_id}/notes/assessments", "POST"): "resources:create",
        ("/v1/conflicts/{conflict_id}/comments/decision", "POST"): "resources:create",
        ("/v1/workspace/agents/{agent_id}/invoke", "POST"): "resources:create",
    }

    for (path, method), capability in unrelated.items():
        assert workspace_capability_for_route(path, method) == capability

    # The archive/restore privilege is tied to the registered mutation method.
    assert workspace_capability_for_route(
        "/v1/memories/{memory_id}/archive", "POST"
    ) == "resources:update"
    assert workspace_capability_for_route(
        "/v1/memories/{memory_id}/archive", "GET"
    ) == "resources:read"
    assert workspace_capability_for_route(
        "/v1/agents/{agent_id}/invoke", "POST"
    ) == "agents:invoke"
    assert workspace_capability_for_route(
        "/v1/agents/{agent_id}/invoke", "GET"
    ) == "resources:read"
