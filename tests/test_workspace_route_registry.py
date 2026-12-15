from humanity_os.app import _workspace_capability_for_route, create_app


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


def test_unknown_v1_route_and_method_fail_closed():
    assert _workspace_capability_for_route("/v1/unreviewed-resource", "GET") is None
    assert _workspace_capability_for_route("/v1/knowledge", "DELETE") is None
