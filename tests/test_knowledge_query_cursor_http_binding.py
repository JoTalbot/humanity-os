"""HTTP regression for query-bound knowledge pagination cursors."""

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_knowledge_http_cursor_cannot_be_replayed_with_another_search_term(tmp_path):
    app = create_app(str(tmp_path / "knowledge-query-cursor-http.sqlite3"))
    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50984))
    client.cookies.set("humanity_session", token)
    headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf,
    }

    for title in ("alpha newest", "alpha oldest", "beta newest", "beta oldest"):
        response = client.post(
            "/v1/knowledge",
            headers=headers,
            json={
                "kind": "observation",
                "title": title,
                "content": f"content for {title}",
                "visibility": "shared",
            },
        )
        assert response.status_code == 201, response.text

    alpha_page = client.get(
        "/v1/knowledge", params={"limit": 1, "q": "alpha"}, headers=headers
    )
    assert alpha_page.status_code == 200, alpha_page.text
    cursor = alpha_page.json()["next_cursor"]
    assert cursor

    beta_page = client.get(
        "/v1/knowledge",
        params={"limit": 10, "q": "beta", "cursor": cursor},
        headers=headers,
    )
    assert beta_page.status_code == 400
    assert beta_page.json()["detail"] == "Invalid pagination cursor"

    # The original cursor remains valid for the filter that issued it.
    alpha_continuation = client.get(
        "/v1/knowledge",
        params={"limit": 10, "q": "alpha", "cursor": cursor},
        headers=headers,
    )
    assert alpha_continuation.status_code == 200, alpha_continuation.text
    assert all("alpha" in item["title"] for item in alpha_continuation.json()["items"])
