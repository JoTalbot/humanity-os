from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import API_ROUTE_CAPABILITIES, create_app
from humanity_os.auth import AuthStore


def test_unclassified_v1_post_route_is_denied_before_handler(tmp_path):
    database = tmp_path / "unclassified-route.sqlite3"
    AuthStore(database).set_owner_password("correct horse battery staple")
    app = create_app(str(database))
    invoked = []

    def future_route(request: Request) -> dict[str, bool]:
        invoked.append(True)
        return {"created": True}

    # Simulate a newly introduced endpoint whose capability policy was omitted.
    app.add_api_route("/v1/future-sensitive-operation", future_route, methods=["POST"])
    client = TestClient(app, client=("127.0.0.1", 50000))
    login = client.post("/auth/login", json={"password": "correct horse battery staple"})
    assert login.status_code == 200

    response = client.post(
        "/v1/future-sensitive-operation",
        headers={"X-CSRF-Token": login.json()["csrf_token"]},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Unknown workspace capability"
    assert invoked == []



def test_unregistered_v1_paths_are_denied_before_method_capability_grant(tmp_path):
    database = tmp_path / "unknown-paths.sqlite3"
    AuthStore(database).set_owner_password("correct horse battery staple")
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))
    login = client.post("/auth/login", json={"password": "correct horse battery staple"})
    assert login.status_code == 200
    headers = {"X-CSRF-Token": login.json()["csrf_token"]}

    for method in ("GET", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"):
        response = client.request(
            method,
            "/v1/not-a-registered-route",
            headers=headers,
            json={} if method in {"PUT", "PATCH"} else None,
        )
        assert response.status_code == 403, method
        assert response.json()["detail"] == "Unknown API route", method



def test_registered_api_routes_have_explicit_method_capabilities(tmp_path):
    app = create_app(str(tmp_path / "route-registry.sqlite3"))
    registered = {
        (route.path, method)
        for route in app.router.routes
        if getattr(route, "path", "").startswith("/v1/")
        for method in (route.methods or set())
    }
    assert registered == set(API_ROUTE_CAPABILITIES)


def test_newly_registered_get_route_is_denied_without_registry_entry(tmp_path):
    database = tmp_path / "unclassified-get-route.sqlite3"
    AuthStore(database).set_owner_password("correct horse battery staple")
    app = create_app(str(database))
    invoked = []

    def future_route(request: Request) -> dict[str, bool]:
        invoked.append(True)
        return {"read": True}

    app.add_api_route("/v1/future-sensitive-read", future_route, methods=["GET"])
    client = TestClient(app, client=("127.0.0.1", 50000))
    login = client.post("/auth/login", json={"password": "correct horse battery staple"})
    assert login.status_code == 200

    response = client.get("/v1/future-sensitive-read")

    assert response.status_code == 403
    assert response.json()["detail"] == "Unknown workspace capability"
    assert invoked == []
    # A registered route with an explicit registry entry retains its grant.
    assert client.get("/v1/agents").status_code == 200


def test_known_v1_path_rejects_unsupported_method_before_handler(tmp_path):
    database = tmp_path / "unsupported-route-method.sqlite3"
    AuthStore(database).set_owner_password("correct horse battery staple")
    app = create_app(str(database))
    invoked = []

    def read_only_route(request: Request) -> dict[str, bool]:
        invoked.append(True)
        return {"read": True}

    app.add_api_route("/v1/future-read-only", read_only_route, methods=["GET"])
    client = TestClient(app, client=("127.0.0.1", 50000))
    login = client.post("/auth/login", json={"password": "correct horse battery staple"})
    assert login.status_code == 200
    headers = {"X-CSRF-Token": login.json()["csrf_token"]}

    for method in ("POST", "TRACE"):
        response = client.request(method, "/v1/future-read-only", headers=headers)
        assert response.status_code == 405
        assert response.headers["allow"] == "GET"
        assert response.json() == {
            "detail": "HTTP method is not allowed for the versioned API"
        }
    assert invoked == []
