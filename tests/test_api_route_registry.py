"""Route-registry acceptance guard for the temporary non-owner API boundary."""

# ruff: noqa: I001

import sqlite3

from fastapi.testclient import TestClient
from fastapi.routing import APIRoute

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


# Every registered /v1 method must be classified here. Adding a route without
# making an explicit boundary decision fails the registry equality assertion.
ROUTE_CLASSIFICATIONS = {
    ("POST", "/v1/answers/validate"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/answers/context"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/answers"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/models/generate"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/decisions"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/decisions"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/decisions/{decision_id}"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/conflicts"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/conflicts"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/conflicts/{conflict_id}/decision"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/claims"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/claims"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/claims/{claim_id}"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/claims/{claim_id}/assessments"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/claims/{claim_id}/assessments"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/claim-relations"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/claim-relations"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/reasoning/runs"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/reasoning/compare"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/reasoning/runs/{run_id}"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/evidence-independence/analyze"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/evidence-assessments"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/evidence-assessments"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/memory/proposals"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/memory/proposals"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/memory/proposals/{proposal_id}"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/memory/proposals/{proposal_id}/approve"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/memory/proposals/{proposal_id}/reject"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/memories"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/memories/{memory_id}"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/memories/{memory_id}/archive"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/memories/{memory_id}/restore"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/memory/events"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/documents"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/documents/file"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/documents"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/documents/{document_id}"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/documents/{document_id}/source"): "owner_only_until_issue_42_acceptance",
    ("DELETE", "/v1/documents/{document_id}"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/documents/search"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/documents/context"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/agents"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/agents/tools"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/agents/{agent_id}/invoke"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/agents/runs"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/agents/events"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/models/capabilities"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/documents/answer"): "owner_only_until_issue_42_acceptance",
    ("POST", "/v1/knowledge"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/knowledge"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/workspace/export"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/knowledge/export"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/knowledge/{record_id}"): "owner_only_until_issue_42_acceptance",
    ("PUT", "/v1/knowledge/{record_id}"): "owner_only_until_issue_42_acceptance",
    ("GET", "/v1/knowledge/{record_id}/revisions"): "owner_only_until_issue_42_acceptance",
    ("DELETE", "/v1/knowledge/{record_id}"): "owner_only_until_issue_42_acceptance",
}


def _non_owner_client(app, database):
    principal_id = "principal:route-registry-viewer"
    created_at = "2026-12-16T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Route registry viewer', 'active', ?)""",
            (principal_id, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'viewer', 'active', ?)""",
            ("membership:route-registry-viewer", OWNER_WORKSPACE_ID, principal_id, created_at),
        )
    client = TestClient(app, client=("127.0.0.1", 50991))
    token, csrf = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)
    return client, csrf


def test_every_v1_route_method_has_an_explicit_boundary_classification(tmp_path):
    app = create_app(str(tmp_path / "route-registry.sqlite3"))
    registered = {
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path.startswith("/v1/")
        for method in route.methods or ()
    }

    assert registered == set(ROUTE_CLASSIFICATIONS), (
        f"unclassified routes: {sorted(registered - set(ROUTE_CLASSIFICATIONS))}; "
        f"stale classifications: {sorted(set(ROUTE_CLASSIFICATIONS) - registered)}"
    )
    assert set(ROUTE_CLASSIFICATIONS.values()) == {
        "owner_only_until_issue_42_acceptance"
    }


def test_every_classified_v1_route_denies_non_owner_before_handler_execution(tmp_path):
    database = tmp_path / "route-registry-denials.sqlite3"
    app = create_app(str(database))
    client, csrf = _non_owner_client(app, database)

    def database_snapshot():
        with sqlite3.connect(database) as connection:
            tables = connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                   ORDER BY name"""
            ).fetchall()
            return {
                table_name: tuple(
                    sorted(
                        connection.execute(
                            f'SELECT * FROM "{table_name.replace(chr(34), chr(34) * 2)}"'
                        ).fetchall(),
                        key=repr,
                    )
                )
                for (table_name,) in tables
            }

    before = database_snapshot()
    for method, route_path in ROUTE_CLASSIFICATIONS:
        path = route_path
        for parameter in (
            "decision_id", "conflict_id", "claim_id", "run_id",
            "proposal_id", "memory_id", "document_id", "agent_id", "record_id",
        ):
            path = path.replace("{" + parameter + "}", "route-registry-probe")
        headers = {
            "X-CSRF-Token": csrf,
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        }
        kwargs = {"headers": headers}
        if method in {"POST", "PUT", "PATCH"}:
            kwargs["json"] = {}
        response = client.request(method, path, **kwargs)
        assert response.status_code == 403, (
            f"{method} {route_path} was not denied for a non-owner: "
            f"{response.status_code} {response.text[:300]}"
        )
        assert database_snapshot() == before, (
            f"{method} {route_path} changed persistent database state despite denial"
        )
