"""HTTP non-oracle regression for foreign citation IDs across workspaces."""

import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_foreign_citation_id_is_indistinguishable_from_unknown_id(tmp_path):
    database = tmp_path / "citation-id-http-non-oracle.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:citation-id-foreign"
    created_at = "2027-01-01T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'citation-id-foreign', 'Citation ID Foreign', 'shared',
                         'workspace', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:citation-id-foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    owner_document = app.state.document_store.create(
        "owner-citation.txt",
        "OWNER-CITATION-ID-ORACLE-CONTENT",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = app.state.document_store.create(
        "foreign-private-citation.txt",
        "FOREIGN-CITATION-ID-PRIVATE-CONTENT-MUST-NOT-LEAK",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client = TestClient(app, client=("127.0.0.1", 50963))
    client.cookies.set("humanity_session", session_token)
    headers = {"X-CSRF-Token": csrf_token}

    owner_context = client.post(
        "/v1/answers/context",
        json={"query": "OWNER-CITATION-ID-ORACLE-CONTENT"},
        headers={**headers, "X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_context.status_code == 200, owner_context.text
    owner_manifest = owner_context.json()
    assert owner_manifest["sources"]
    assert any(
        source["document_id"] == owner_document["id"]
        for source in owner_manifest["sources"]
    )

    foreign_context = client.post(
        "/v1/answers/context",
        json={"query": "FOREIGN-CITATION-ID-PRIVATE-CONTENT-MUST-NOT-LEAK"},
        headers={**headers, "X-Humanity-Workspace": foreign_workspace},
    )
    assert foreign_context.status_code == 200, foreign_context.text
    foreign_manifest = foreign_context.json()
    foreign_source = next(
        source for source in foreign_manifest["sources"]
        if source["document_id"] == foreign_document["id"]
    )
    foreign_citation_id = foreign_source["citation_id"]
    assert foreign_citation_id not in {
        source["citation_id"] for source in owner_manifest["sources"]
    }

    def validate(citation_id):
        return client.post(
            "/v1/answers/validate",
            json={
                "answer": f"Evidence [{citation_id}]",
                "manifest_sha256": owner_manifest["manifest_sha256"],
                "sources": owner_manifest["sources"],
            },
            headers={**headers, "X-Humanity-Workspace": OWNER_WORKSPACE_ID},
        )

    valid_owner_citation = validate(owner_manifest["sources"][0]["citation_id"])
    assert valid_owner_citation.status_code == 200, valid_owner_citation.text
    assert valid_owner_citation.json()["checks"][0]["status"] == "verified"

    known_foreign_id = validate(foreign_citation_id)
    unknown_id = validate("src-000000000000000000000000")
    assert known_foreign_id.status_code == unknown_id.status_code == 200

    known_check = known_foreign_id.json()["checks"][0]
    unknown_check = unknown_id.json()["checks"][0]
    assert (known_check["status"], known_check["reason"]) == (
        unknown_check["status"],
        unknown_check["reason"],
    ) == ("unverified", "not_in_manifest")
    assert known_foreign_id.json()["manifest_valid"] is True
    assert unknown_id.json()["manifest_valid"] is True

    for response in (known_foreign_id, unknown_id):
        assert foreign_document["id"] not in response.text
        assert "FOREIGN-CITATION-ID-PRIVATE-CONTENT-MUST-NOT-LEAK" not in response.text
        assert "foreign-private-citation.txt" not in response.text

    def validate_in_foreign_workspace(citation_id):
        return client.post(
            "/v1/answers/validate",
            json={
                "answer": f"Evidence [{citation_id}]",
                "manifest_sha256": foreign_manifest["manifest_sha256"],
                "sources": foreign_manifest["sources"],
            },
            headers={**headers, "X-Humanity-Workspace": foreign_workspace},
        )

    valid_foreign_citation = validate_in_foreign_workspace(foreign_citation_id)
    assert valid_foreign_citation.status_code == 200, valid_foreign_citation.text
    assert valid_foreign_citation.json()["checks"][0]["status"] == "verified"

    owner_citation_id = owner_manifest["sources"][0]["citation_id"]
    known_owner_id = validate_in_foreign_workspace(owner_citation_id)
    unknown_foreign_id = validate_in_foreign_workspace("src-111111111111111111111111")
    assert known_owner_id.status_code == unknown_foreign_id.status_code == 200
    known_owner_check = known_owner_id.json()["checks"][0]
    unknown_foreign_check = unknown_foreign_id.json()["checks"][0]
    assert (known_owner_check["status"], known_owner_check["reason"]) == (
        unknown_foreign_check["status"],
        unknown_foreign_check["reason"],
    ) == ("unverified", "not_in_manifest")
    for response in (known_owner_id, unknown_foreign_id):
        assert owner_document["id"] not in response.text
        assert "OWNER-CITATION-ID-ORACLE-CONTENT" not in response.text
        assert "owner-citation.txt" not in response.text
