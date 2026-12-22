from fastapi.testclient import TestClient as _TestClient

from humanity_os.app import create_app as _create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


# Existing API behavior tests explicitly opt into the isolated, loopback-only
# anonymous mode. Production create_app() remains authenticated by default.
def create_app(*args, **kwargs):
    kwargs["allow_unauthenticated_local"] = True
    return _create_app(*args, **kwargs)


class TestClient(_TestClient):
    def __init__(self, app, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)
        token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
        self.cookies.set("humanity_session", token)
        self.headers.update({
            "X-CSRF-Token": csrf,
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        })

    def post(self, url, *args, **kwargs):
        path = str(url).split("?", 1)[0]
        if path in {"/v1/reasoning/runs", "/v1/reasoning/compare"}:
            token, csrf = self.app.state.auth_store.create_session(
                "principal:local-owner"
            )
            self.cookies.set("humanity_session", token)
            headers = dict(kwargs.get("headers") or {})
            headers.setdefault("X-CSRF-Token", csrf)
            headers.setdefault("X-Humanity-Workspace", "workspace:local-owner")
            kwargs["headers"] = headers
        return super().post(url, *args, **kwargs)


def test_reasoning_comparison_includes_independence_metadata(tmp_path):
    client = TestClient(create_app(str(tmp_path / "reasoning-independence.sqlite3")))
    record = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Two views of one source family",
        "content": "Two propositions use publications with declared common origin.",
        "sources": [
            {
                "id": "origin",
                "uri": "https://example.org/original",
                "independence_group_id": "same-origin",
            },
            {
                "id": "reprint",
                "uri": "https://example.net/reprint",
                "independence_group_id": "same-origin",
                "derived_from_source_ids": ["origin"],
            },
        ],
        "evidence": [
            {"id": "e-origin", "source_id": "origin", "relation": "supports"},
            {"id": "e-reprint", "source_id": "reprint", "relation": "supports"},
        ],
    }).json()
    first = client.post("/v1/claims", json={
        "knowledge_id": record["id"],
        "statement": "The original publication says X.",
        "evidence_ids": ["e-origin"],
    }).json()
    second = client.post("/v1/claims", json={
        "knowledge_id": record["id"],
        "statement": "A reprint repeats X.",
        "evidence_ids": ["e-reprint"],
    }).json()

    response = client.post("/v1/reasoning/compare", json={
        "query": "Compare source independence",
        "root_claim_ids": [first["id"], second["id"]],
        "max_depth": 0,
    })
    assert response.status_code == 201
    comparison = response.json()
    assert comparison["shared_independence_groups"] == [
        f'{record["id"]}:same-origin'
    ]
    assert comparison["dependent_source_edges"] == [
        f'{record["id"]}:reprint<-origin'
    ]
    assert comparison["unknown_lineage_sources"] == []
    assert any("unknown lineage remains unknown" in item for item in comparison["limitations"])
