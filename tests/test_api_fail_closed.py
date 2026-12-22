from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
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
