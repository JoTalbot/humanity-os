import sqlite3

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import _workspace_capability_for_route, create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.workspaces import (
    WorkspaceAccessDenied,
    WorkspaceAuthorizer,
    WorkspaceSelectionRequired,
)


def _add_member(database, principal_id, role):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-06T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, ?, 'active', '2026-12-06T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id, role),
        )


def test_workspace_resolution_requires_active_membership_and_explicit_selection(tmp_path):
    database = tmp_path / "workspace-resolution.sqlite3"
    create_app(str(database))
    authorizer = WorkspaceAuthorizer(database)

    owner = authorizer.resolve_workspace(OWNER_PRINCIPAL_ID)
    assert owner.workspace_id == OWNER_WORKSPACE_ID
    assert owner.role == "owner"
    assert owner.privacy_mode == "private"

    with pytest.raises(WorkspaceAccessDenied, match="missing or inactive"):
        authorizer.resolve_workspace("principal:missing")

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:orphan', 'human', 'Orphan', 'active',
                       '2026-12-06T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:second', 'second', 'Second', 'personal',
                   'private', ?, '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:owner:second', 'workspace:second', ?,
                   'owner', 'active', '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )

    with pytest.raises(WorkspaceAccessDenied, match="no active workspace membership"):
        authorizer.resolve_workspace("principal:orphan")

    with pytest.raises(WorkspaceSelectionRequired, match="Select a workspace"):
        authorizer.resolve_workspace(OWNER_PRINCIPAL_ID)
    selected = authorizer.resolve_workspace(OWNER_PRINCIPAL_ID, "workspace:second")
    assert selected.workspace_id == "workspace:second"


def test_reviewer_capability_requires_explicit_owner_grant_and_can_be_revoked(tmp_path):
    database = tmp_path / "reviewer-grants.sqlite3"
    create_app(str(database))
    _add_member(database, "principal:reviewer", "reviewer")
    _add_member(database, "principal:editor", "editor")
    authorizer = WorkspaceAuthorizer(database)

    reviewer = authorizer.resolve_workspace("principal:reviewer")
    assert reviewer.role == "reviewer"
    with pytest.raises(WorkspaceAccessDenied, match="does not have capability"):
        authorizer.require_capability(
            "principal:reviewer", OWNER_WORKSPACE_ID, "memory:approve"
        )

    grant_id = authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        "principal:reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )
    assert authorizer.require_capability(
        "principal:reviewer", OWNER_WORKSPACE_ID, "memory:approve"
    ).role == "reviewer"

    with pytest.raises(WorkspaceAccessDenied, match="active human workspace owner or admin"):
        authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            "principal:reviewer",
            "conflicts:resolve",
            "principal:editor",
        )

    with pytest.raises(sqlite3.IntegrityError, match="active owner or admin"):
        authorizer.revoke_capability(grant_id, "principal:editor")

    authorizer.revoke_capability(grant_id, OWNER_PRINCIPAL_ID)
    with pytest.raises(WorkspaceAccessDenied, match="does not have capability"):
        authorizer.require_capability(
            "principal:reviewer", OWNER_WORKSPACE_ID, "memory:approve"
        )

    replacement_grant = authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        "principal:reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )
    assert replacement_grant != grant_id
    authorizer.require_capability(
        "principal:reviewer", OWNER_WORKSPACE_ID, "memory:approve"
    )


def test_roles_have_only_their_declared_baseline_capabilities(tmp_path):
    database = tmp_path / "role-capabilities.sqlite3"
    create_app(str(database))
    _add_member(database, "principal:editor", "editor")
    _add_member(database, "principal:viewer", "viewer")
    authorizer = WorkspaceAuthorizer(database)

    assert authorizer.require_capability(
        "principal:editor", OWNER_WORKSPACE_ID, "resources:update"
    ).role == "editor"
    with pytest.raises(WorkspaceAccessDenied):
        authorizer.require_capability(
            "principal:editor", OWNER_WORKSPACE_ID, "memory:approve"
        )
    assert authorizer.require_capability(
        "principal:viewer", OWNER_WORKSPACE_ID, "resources:read"
    ).role == "viewer"
    with pytest.raises(WorkspaceAccessDenied):
        authorizer.require_capability(
            "principal:viewer", OWNER_WORKSPACE_ID, "resources:create"
        )
    assert authorizer.require_capability(
        OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID, "workspace:manage"
    ).role == "owner"



def test_http_middleware_rejects_nonmembers_and_requires_workspace_selection(tmp_path):
    database = tmp_path / "workspace-http-context.sqlite3"
    app = create_app(str(database))
    async def workspace_context(request: Request):
        return {
            "workspace_id": request.state.workspace_id,
            "role": request.state.workspace_role,
        }

    app.add_api_route(
        "/test/workspace-context", workspace_context, methods=["GET"]
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:no-membership', 'human', 'No membership',
                       'active', '2026-12-06T00:00:00+00:00')"""
        )
    token, _ = app.state.auth_store.create_session("principal:no-membership")
    client.cookies.set("humanity_session", token)
    denied = client.get("/test/workspace-context")
    assert denied.status_code == 403

    token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:second', 'second', 'Second', 'personal',
                   'private', ?, '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:owner:second', 'workspace:second', ?,
                   'owner', 'active', '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )

    selection_required = client.get("/test/workspace-context")
    assert selection_required.status_code == 400
    selected = client.get(
        "/test/workspace-context",
        headers={"X-Humanity-Workspace": "workspace:second"},
    )
    assert selected.status_code == 200
    assert selected.json() == {"workspace_id": "workspace:second", "role": "owner"}



def _session_client(app, principal_id):
    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(principal_id)
    client.cookies.set("humanity_session", token)
    return client, csrf


def test_mixed_session_and_bearer_credentials_still_require_csrf(tmp_path):
    database = tmp_path / "mixed-auth-csrf.sqlite3"
    bearer_token = "b" * 32
    app = create_app(str(database), api_token=bearer_token)

    async def csrf_probe():
        return {"ok": True}

    app.add_api_route("/test/csrf-probe", csrf_probe, methods=["POST"])
    session_client, csrf = _session_client(app, OWNER_PRINCIPAL_ID)

    denied = session_client.post(
        "/test/csrf-probe",
        headers={"Authorization": f"Bearer {bearer_token}"},
    )
    assert denied.status_code == 403
    assert denied.json()["detail"] == "Valid X-CSRF-Token header required"

    allowed = session_client.post(
        "/test/csrf-probe",
        headers={
            "Authorization": f"Bearer {bearer_token}",
            "X-CSRF-Token": csrf,
        },
    )
    assert allowed.status_code == 200
    assert allowed.json() == {"ok": True}

    bearer_only = TestClient(app, client=("127.0.0.1", 50001))
    bearer_allowed = bearer_only.post(
        "/test/csrf-probe",
        headers={"Authorization": f"Bearer {bearer_token}"},
    )
    assert bearer_allowed.status_code == 200


def test_api_boundary_fails_closed_for_non_owner_until_store_scoping_is_complete(tmp_path):
    database = tmp_path / "api-capabilities.sqlite3"
    app = create_app(str(database))
    _add_member(database, "principal:viewer-api", "viewer")
    _add_member(database, "principal:editor-api", "editor")
    _add_member(database, "principal:reviewer-api", "reviewer")

    viewer, _ = _session_client(app, "principal:viewer-api")
    assert viewer.get("/v1/knowledge").status_code == 403

    editor, editor_csrf = _session_client(app, "principal:editor-api")
    denied_write = editor.post(
        "/v1/documents",
        json={"filename": "blocked.txt", "content": "must not be stored"},
        headers={"X-CSRF-Token": editor_csrf},
    )
    assert denied_write.status_code == 403
    assert app.state.document_store.list() == []

    reviewer, reviewer_csrf = _session_client(app, "principal:reviewer-api")
    approve_url = "/v1/memory/proposals/not-a-real-proposal/approve"
    assert reviewer.post(
        approve_url, headers={"X-CSRF-Token": reviewer_csrf}
    ).status_code == 403

    # Even a valid review grant cannot bypass the temporary non-owner data gate.
    app.state.workspace_authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        "principal:reviewer-api",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )
    assert reviewer.post(
        approve_url, headers={"X-CSRF-Token": reviewer_csrf}
    ).status_code == 403

    owner, _ = _session_client(app, OWNER_PRINCIPAL_ID)
    assert owner.get("/v1/knowledge").status_code == 200


def test_owner_can_manage_reviewer_capability_grants_over_http(tmp_path):
    database = tmp_path / "reviewer-grants-http.sqlite3"
    app = create_app(str(database))
    _add_member(database, "principal:reviewer-http", "reviewer")
    _add_member(database, "principal:editor-http", "editor")
    owner, csrf = _session_client(app, OWNER_PRINCIPAL_ID)

    denied_without_csrf = owner.post(
        "/auth/members/principal:reviewer-http/capabilities",
        json={"capability": "memory:approve"},
    )
    assert denied_without_csrf.status_code == 403

    granted = owner.post(
        "/auth/members/principal:reviewer-http/capabilities",
        json={"capability": "memory:approve"},
        headers={"X-CSRF-Token": csrf},
    )
    assert granted.status_code == 201
    grant_id = granted.json()["id"]
    assert granted.json()["capability"] == "memory:approve"
    listed = owner.get(
        "/auth/members/principal:reviewer-http/capabilities"
    ).json()["items"]
    assert len(listed) == 1
    assert listed[0]["id"] == grant_id
    assert listed[0]["capability"] == "memory:approve"
    assert listed[0]["granted_at"]
    assert app.state.workspace_authorizer.require_capability(
        "principal:reviewer-http", OWNER_WORKSPACE_ID, "memory:approve"
    ).role == "reviewer"

    editor, editor_csrf = _session_client(app, "principal:editor-http")
    forbidden = editor.post(
        "/auth/members/principal:reviewer-http/capabilities",
        json={"capability": "claims:assess"},
        headers={"X-CSRF-Token": editor_csrf},
    )
    assert forbidden.status_code == 403

    revoked = owner.delete(
        f"/auth/members/principal:reviewer-http/capabilities/{grant_id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert revoked.status_code == 200
    assert revoked.json() == {"revoked": True}
    assert owner.get(
        "/auth/members/principal:reviewer-http/capabilities"
    ).json()["items"] == []
    with pytest.raises(WorkspaceAccessDenied):
        app.state.workspace_authorizer.require_capability(
            "principal:reviewer-http", OWNER_WORKSPACE_ID, "memory:approve"
        )


def test_reviewer_capability_grants_reject_non_reviewers_and_unknown_capabilities(tmp_path):
    database = tmp_path / "reviewer-grants-validation.sqlite3"
    app = create_app(str(database))
    _add_member(database, "principal:viewer-grants", "viewer")
    owner, csrf = _session_client(app, OWNER_PRINCIPAL_ID)

    not_reviewer = owner.post(
        "/auth/members/principal:viewer-grants/capabilities",
        json={"capability": "memory:approve"},
        headers={"X-CSRF-Token": csrf},
    )
    assert not_reviewer.status_code == 409
    unknown = owner.post(
        "/auth/members/principal:viewer-grants/capabilities",
        json={"capability": "resources:delete"},
        headers={"X-CSRF-Token": csrf},
    )
    assert unknown.status_code == 422


def test_reviewer_grants_are_revoked_when_membership_role_changes(tmp_path):
    database = tmp_path / "reviewer-grants-role-change.sqlite3"
    app = create_app(str(database))
    _add_member(database, "principal:reviewer-role-change", "reviewer")
    owner, csrf = _session_client(app, OWNER_PRINCIPAL_ID)
    headers = {"X-CSRF-Token": csrf}

    granted = owner.post(
        "/auth/members/principal:reviewer-role-change/capabilities",
        json={"capability": "memory:approve"},
        headers=headers,
    )
    assert granted.status_code == 201
    assert app.state.workspace_authorizer.require_capability(
        "principal:reviewer-role-change", OWNER_WORKSPACE_ID, "memory:approve"
    ).role == "reviewer"

    changed = owner.patch(
        "/auth/members/principal:reviewer-role-change",
        json={"role": "editor", "status": "active"},
        headers=headers,
    )
    assert changed.status_code == 200
    restored = owner.patch(
        "/auth/members/principal:reviewer-role-change",
        json={"role": "reviewer", "status": "active"},
        headers=headers,
    )
    assert restored.status_code == 200
    assert owner.get(
        "/auth/members/principal:reviewer-role-change/capabilities"
    ).json()["items"] == []
    with pytest.raises(WorkspaceAccessDenied):
        app.state.workspace_authorizer.require_capability(
            "principal:reviewer-role-change", OWNER_WORKSPACE_ID, "memory:approve"
        )


def test_non_owner_cannot_change_local_owner_password(tmp_path):
    database = tmp_path / "owner-password-authorization.sqlite3"
    app = create_app(str(database))
    app.state.auth_store.set_owner_password("owner-password-before")
    _add_member(database, "principal:password-editor", "editor")
    editor, csrf = _session_client(app, "principal:password-editor")

    response = editor.post(
        "/auth/password",
        json={
            "current_password": "owner-password-before",
            "new_password": "owner-password-after",
        },
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 403
    assert app.state.auth_store.verify_owner_password("owner-password-before")
    assert not app.state.auth_store.verify_owner_password("owner-password-after")


def test_auth_audit_events_are_owner_or_admin_only(tmp_path):
    database = tmp_path / "audit-capabilities.sqlite3"
    app = create_app(str(database))
    _add_member(database, "principal:viewer-audit", "viewer")
    viewer, _ = _session_client(app, "principal:viewer-audit")
    assert viewer.get("/auth/events").status_code == 403

    owner, _ = _session_client(app, OWNER_PRINCIPAL_ID)
    assert owner.get("/auth/events").status_code == 200


def test_legacy_bearer_token_resolves_only_to_owner_workspace_context(tmp_path):
    database = tmp_path / "bearer-owner-context.sqlite3"
    app = create_app(str(database), api_token="t" * 32)

    async def principal_context(request: Request):
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
            "role": request.state.workspace_role,
        }

    app.add_api_route("/test/bearer-context", principal_context, methods=["GET"])
    client = TestClient(app, client=("127.0.0.1", 50000))
    response = client.get(
        "/test/bearer-context", headers={"Authorization": f"Bearer {'t' * 32}"}
    )
    assert response.status_code == 200
    assert response.json() == {
        "principal_id": OWNER_PRINCIPAL_ID,
        "workspace_id": OWNER_WORKSPACE_ID,
        "role": "owner",
    }



def test_resource_authorship_migration_backfills_without_mutating_domain_rows(tmp_path):
    from humanity_os.schema import _migration_005_resource_authorship

    database = tmp_path / "resource-authorship.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute(
            """INSERT INTO knowledge(id, visibility, created_at, payload, workspace_id)
               VALUES ('legacy-note', 'private', '2026-12-06T00:00:00+00:00', '{}', ?)""",
            (OWNER_WORKSPACE_ID,),
        )
        connection.execute(
            """INSERT INTO knowledge_revisions(
                   record_id, revision, actor, change_reason, created_at, payload, workspace_id
               ) VALUES (
                   'legacy-note', 1, 'system', 'legacy snapshot',
                   '2026-12-06T00:00:00+00:00', '{}', ?
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        assert _migration_005_resource_authorship(connection) is True
        rows = connection.execute(
            """SELECT resource_type, resource_id, workspace_id, actor_kind,
                      actor_id, visibility
               FROM resource_authorship
               WHERE resource_id IN ('legacy-note', 'legacy-note:1')
               ORDER BY resource_type"""
        ).fetchall()
        rows = [tuple(row) for row in rows]
        assert rows == [
            ("knowledge", "legacy-note", OWNER_WORKSPACE_ID, "human",
             OWNER_PRINCIPAL_ID, "personal_private"),
            ("knowledge_revisions", "legacy-note:1", OWNER_WORKSPACE_ID, "human",
             OWNER_PRINCIPAL_ID, "personal_private"),
        ]
        # A second run is idempotent and immutable revision payloads remain untouched.
        assert _migration_005_resource_authorship(connection) is True
        revision = connection.execute(
            "SELECT actor, change_reason, payload FROM knowledge_revisions "
            "WHERE record_id = 'legacy-note' AND revision = 1"
        ).fetchone()
        assert tuple(revision) == ("system", "legacy snapshot", "{}")
        count = connection.execute(
            "SELECT COUNT(*) FROM resource_authorship "
            "WHERE resource_type = 'knowledge_revisions' AND resource_id = 'legacy-note:1'"
        ).fetchone()[0]
        assert count == 1



def test_new_knowledge_document_and_memory_resources_record_actual_authors(tmp_path):
    database = tmp_path / "authorship-create.sqlite3"
    app = create_app(str(database))
    knowledge = app.state.knowledge_store
    documents = app.state.document_store
    memory = app.state.memory_store

    record = KnowledgeRecord(kind="claim", title="Authorship", content="A private fact.")
    knowledge.create(record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    updated = record.model_copy(update={"content": "An updated private fact."})
    knowledge.update(
        updated, actor="owner", workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    document = documents.create(
        "authorship.md", "A short source document.",
        workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID,
    )
    proposal = memory.create_proposal(
        title="Keep this fact",
        content="A durable fact from the source.",
        rationale="It is useful later.",
        source_document_id=document["id"],
        source_chunk_id=document["chunks"][0]["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )
    approved = memory.approve(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            """SELECT resource_type, resource_id, workspace_id, actor_kind, actor_id
               FROM resource_authorship
               WHERE (resource_type = 'knowledge' AND resource_id = ?)
                  OR (resource_type = 'knowledge_revisions' AND resource_id IN (?, ?))
                  OR (resource_type = 'documents' AND resource_id = ?)
                  OR (resource_type = 'document_chunks' AND resource_id = ?)
                  OR (resource_type = 'memory_proposals' AND resource_id = ?)
                  OR (resource_type = 'memory_items' AND resource_id = ?)
               ORDER BY resource_type, resource_id""",
            (
                record.id, f"{record.id}:1", f"{record.id}:2",
                document["id"], document["chunks"][0]["id"], proposal["id"], approved["id"],
            ),
        ).fetchall()
        assert rows == [
            ("document_chunks", document["chunks"][0]["id"], OWNER_WORKSPACE_ID,
             "human", OWNER_PRINCIPAL_ID),
            ("documents", document["id"], OWNER_WORKSPACE_ID,
             "human", OWNER_PRINCIPAL_ID),
            ("knowledge", record.id, OWNER_WORKSPACE_ID,
             "human", OWNER_PRINCIPAL_ID),
            ("knowledge_revisions", f"{record.id}:1", OWNER_WORKSPACE_ID,
             "system", None),
            ("knowledge_revisions", f"{record.id}:2", OWNER_WORKSPACE_ID,
             "human", OWNER_PRINCIPAL_ID),
            ("memory_items", approved["id"], OWNER_WORKSPACE_ID,
             "human", OWNER_PRINCIPAL_ID),
            ("memory_proposals", proposal["id"], OWNER_WORKSPACE_ID,
             "human", OWNER_PRINCIPAL_ID),
        ]
        event_count = connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_type = 'memory_events'"""
        ).fetchone()[0]
        assert event_count == 2



def test_revision_history_fails_closed_when_authorship_registry_is_missing(tmp_path):
    database = tmp_path / "revision-missing-authorship-registry.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    record = KnowledgeRecord(
        kind="claim", title="Private revision", content="Private revision payload."
    )
    store.create(record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    visible = store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert visible
    with sqlite3.connect(database) as connection:
        before = connection.execute(
            "SELECT revision, payload FROM knowledge_revisions WHERE record_id = ?",
            (record.id,),
        ).fetchall()
        connection.execute("DROP TABLE resource_authorship")

    assert store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id="principal:unknown"
    ) == []
    with sqlite3.connect(database) as connection:
        after = connection.execute(
            "SELECT revision, payload FROM knowledge_revisions WHERE record_id = ?",
            (record.id,),
        ).fetchall()
    assert after == before


def test_private_revision_history_fails_closed_without_authorship_rows(tmp_path):
    database = tmp_path / "revision-missing-authorship-rows.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    record = KnowledgeRecord(
        kind="claim", title="Unattributed revision", content="Must remain private."
    )
    store.create(record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE (resource_type = 'knowledge' AND resource_id = ?)
                  OR (resource_type = 'knowledge_revisions'
                      AND resource_id LIKE ? )""",
            (record.id, f"{record.id}:%"),
        )
        before = connection.execute(
            "SELECT revision, payload FROM knowledge_revisions WHERE record_id = ?",
            (record.id,),
        ).fetchall()

    assert store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id="principal:unknown"
    ) == []
    with sqlite3.connect(database) as connection:
        after = connection.execute(
            "SELECT revision, payload FROM knowledge_revisions WHERE record_id = ?",
            (record.id,),
        ).fetchall()
    assert after == before


def test_knowledge_store_scopes_reads_updates_deletes_and_private_visibility(tmp_path):
    database = tmp_path / "knowledge-store-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    _add_member(database, "principal:other-member", "editor")

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:isolated', 'isolated', 'Isolated', 'personal',
                   'private', ?, '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:owner:isolated', 'workspace:isolated', ?,
                   'owner', 'active', '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )

    local_record = KnowledgeRecord(kind="claim", title="Local", content="Local-only")
    isolated_record = KnowledgeRecord(kind="claim", title="Isolated", content="Other workspace")
    store.create(local_record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    store.create(isolated_record, workspace_id="workspace:isolated", actor_id=OWNER_PRINCIPAL_ID)

    assert [item.id for item in store.list(workspace_id=OWNER_WORKSPACE_ID)] == [local_record.id]
    assert [item.id for item in store.list(workspace_id="workspace:isolated")] == [isolated_record.id]
    assert store.get(isolated_record.id, workspace_id=OWNER_WORKSPACE_ID) is None
    assert store.get(local_record.id, workspace_id="workspace:isolated") is None

    # Personal-private records are visible only to their recorded human author.
    assert store.get(
        local_record.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:other-member",
    ) is None
    assert store.get(
        local_record.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None

    changed = isolated_record.model_copy(update={"content": "Must not be changed"})
    assert store.update(
        changed, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert store.get(isolated_record.id, workspace_id="workspace:isolated").content == "Other workspace"
    assert store.delete(local_record.id, workspace_id="workspace:isolated") is False
    assert store.get(local_record.id, workspace_id=OWNER_WORKSPACE_ID) is not None


def test_deleted_private_revision_history_keeps_author_scope(tmp_path):
    database = tmp_path / "deleted-private-history-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    _add_member(database, "principal:history-observer", "editor")
    record = KnowledgeRecord(
        kind="observation", title="Private history", content="Do not disclose"
    )
    store.create(record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    assert store.list_revisions(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:history-observer",
    ) == []
    assert store.delete(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is True
    assert store.list_revisions(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:history-observer",
    ) == []
    assert [item.revision for item in store.list_revisions(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )] == [1]


def _add_owner_workspace(database, workspace_id="workspace:isolated"):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, ?, 'Isolated', 'personal', 'private', ?, 
                         '2026-12-06T00:00:00+00:00')""",
            (workspace_id, workspace_id.split(":", 1)[1], OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-06T00:00:00+00:00')""",
            (f"membership:owner:{workspace_id}", workspace_id, OWNER_PRINCIPAL_ID),
        )


def test_document_reads_search_context_and_source_verification_are_workspace_scoped(tmp_path):
    database = tmp_path / "document-workspace-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    _add_owner_workspace(database)

    local = store.create(
        "local.md",
        "Local orchid evidence belongs only to the local workspace.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    isolated = store.create(
        "isolated.md",
        "Isolated telescope evidence belongs only to another workspace.",
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert [item["id"] for item in store.list(workspace_id=OWNER_WORKSPACE_ID)] == [
        local["id"]
    ]
    assert [item["id"] for item in store.list(workspace_id="workspace:isolated")] == [
        isolated["id"]
    ]
    assert store.get(isolated["id"], workspace_id=OWNER_WORKSPACE_ID) is None
    assert store.get(local["id"], workspace_id="workspace:isolated") is None
    assert store.search(
        "orchid evidence", workspace_id=OWNER_WORKSPACE_ID
    )[0]["document_id"] == local["id"]
    assert store.search(
        "telescope evidence", workspace_id=OWNER_WORKSPACE_ID
    ) == []
    assert store.prepare_context(
        "telescope evidence", workspace_id=OWNER_WORKSPACE_ID
    )["passages"] == []

    local_source = store.get_source_chunk(
        local["id"], local["chunks"][0]["id"], workspace_id=OWNER_WORKSPACE_ID
    )
    assert local_source is not None
    assert store.verify_source(local_source, workspace_id=OWNER_WORKSPACE_ID)
    assert store.get_source_chunk(
        isolated["id"], isolated["chunks"][0]["id"], workspace_id=OWNER_WORKSPACE_ID
    ) is None
    assert not store.verify_source(local_source, workspace_id="workspace:isolated")
    assert store.delete(isolated["id"], workspace_id=OWNER_WORKSPACE_ID) is False
    assert store.get(isolated["id"], workspace_id="workspace:isolated") is not None



def test_private_document_search_and_chunks_remain_author_scoped(tmp_path):
    database = tmp_path / "private-document-search.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    author = "principal:private-document-author"
    admin = "principal:private-document-admin"
    _add_member(database, author, "editor")
    _add_member(database, admin, "admin")

    private_document = store.create(
        "private-orbit.txt",
        "Nebula evidence belongs only to the private document author.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author,
    )
    chunk_id = private_document["chunks"][0]["id"]

    for principal_id in (OWNER_PRINCIPAL_ID, admin):
        assert store.get(
            private_document["id"], workspace_id=OWNER_WORKSPACE_ID,
            principal_id=principal_id,
        ) is None
        assert store.list(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=principal_id,
        ) == []
        assert store.search(
            "nebula evidence", workspace_id=OWNER_WORKSPACE_ID,
            principal_id=principal_id,
        ) == []
        assert store.get_source_chunk(
            private_document["id"], chunk_id,
            workspace_id=OWNER_WORKSPACE_ID, principal_id=principal_id,
        ) is None
        assert store.prepare_context(
            "nebula evidence", workspace_id=OWNER_WORKSPACE_ID,
            principal_id=principal_id,
        )["passages"] == []

    assert store.get(
        private_document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author,
    ) is not None
    assert [item["id"] for item in store.list(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=author,
    )] == [private_document["id"]]
    assert store.search(
        "nebula evidence", workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author,
    )[0]["document_id"] == private_document["id"]
    assert store.get_source_chunk(
        private_document["id"], chunk_id,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=author,
    ) is not None



def test_workspace_export_rejects_other_principals_private_resources(tmp_path):
    database = tmp_path / "private-export.sqlite3"
    app = create_app(str(database))
    author = "principal:private-export-author"
    admin = "principal:private-export-admin"
    _add_member(database, author, "editor")
    _add_member(database, admin, "admin")
    private_document = app.state.document_store.create(
        "private-export-source.txt",
        "Private content must not be exported by another principal.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author,
    )

    author_export = app.state.knowledge_store.export_workspace(
        OWNER_WORKSPACE_ID, principal_id=author,
    )
    assert any(
        row["id"] == private_document["id"]
        for row in author_export["tables"]["documents"]
    )

    for principal_id in (OWNER_PRINCIPAL_ID, admin):
        with pytest.raises(
            PermissionError,
            match="personal-private resources not visible to the requester",
        ):
            app.state.knowledge_store.export_workspace(
                OWNER_WORKSPACE_ID, principal_id=principal_id,
            )


def test_memory_proposals_items_and_events_are_workspace_scoped(tmp_path):
    database = tmp_path / "memory-workspace-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.memory_store
    _add_owner_workspace(database)

    local = store.create_proposal(
        title="Local memory",
        content="A local durable fact.",
        rationale="Useful in the local workspace.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    isolated = store.create_proposal(
        title="Isolated memory",
        content="A separate durable fact.",
        rationale="Useful only in another workspace.",
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert [item["id"] for item in store.list_proposals(
        workspace_id=OWNER_WORKSPACE_ID
    )] == [local["id"]]
    assert [item["id"] for item in store.list_proposals(
        workspace_id="workspace:isolated"
    )] == [isolated["id"]]
    assert store.get_proposal(
        isolated["id"], workspace_id=OWNER_WORKSPACE_ID
    ) is None
    with pytest.raises(LookupError, match="not found"):
        store.approve(isolated["id"], workspace_id=OWNER_WORKSPACE_ID)

    local_memory = store.approve(
        local["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    isolated_memory = store.approve(
        isolated["id"], workspace_id="workspace:isolated", actor_id=OWNER_PRINCIPAL_ID
    )
    assert store.get_memory(
        isolated_memory["id"], workspace_id=OWNER_WORKSPACE_ID
    ) is None
    assert [item["id"] for item in store.list_memories(
        workspace_id=OWNER_WORKSPACE_ID
    )] == [local_memory["id"]]
    assert [item["id"] for item in store.list_memories(
        workspace_id="workspace:isolated"
    )] == [isolated_memory["id"]]
    assert all(
        event["workspace_id"] == OWNER_WORKSPACE_ID
        for event in store.list_events(workspace_id=OWNER_WORKSPACE_ID)
    )
    assert all(
        event["workspace_id"] == "workspace:isolated"
        for event in store.list_events(workspace_id="workspace:isolated")
    )
    assert store.set_archived(
        isolated_memory["id"], True, workspace_id=OWNER_WORKSPACE_ID
    ) is None
    assert store.get_memory(
        isolated_memory["id"], workspace_id="workspace:isolated"
    )["status"] == "active"


def test_private_knowledge_hides_all_historical_revisions_even_after_deletion(tmp_path):
    database = tmp_path / "private-revision-history.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    reader_id = "principal:revision-reader"
    _add_member(database, reader_id, "viewer")

    record = KnowledgeRecord(
        kind="observation",
        title="Shared observation",
        content="This revision history must become private.",
        visibility="shared",
    )
    store.create(record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)

    revised = store.update(
        record.model_copy(update={"title": "Updated shared observation"}),
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert revised is not None
    assert len(store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=reader_id
    )) == 2

    privatized = store.update(
        revised.model_copy(update={"visibility": "private"}),
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert privatized is not None
    assert store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=reader_id
    ) == []
    assert len(store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )) == 3

    assert store.delete(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=reader_id
    ) == []
    assert len(store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )) == 3


def test_unregistered_v1_route_has_no_implicit_create_permission(tmp_path):
    database = tmp_path / "unknown-route-policy.sqlite3"
    app = create_app(str(database))
    owner, csrf = _session_client(app, OWNER_PRINCIPAL_ID)

    # A real registered read route continues through the policy matcher.
    assert owner.get("/v1/knowledge").status_code == 200

    # A future or misspelled route must not inherit resources:create merely
    # because it uses POST. Supply CSRF so the assertion reaches route policy.
    response = owner.post(
        "/v1/future-unreviewed-action",
        json={"value": "blocked"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == (
        "No workspace authorization policy for this API route"
    )



def test_route_policy_registry_explicitly_covers_every_v1_endpoint(tmp_path):
    app = create_app(str(tmp_path / "route-policy-coverage.sqlite3"))
    registered = {
        (method, route.path)
        for route in app.router.routes
        if getattr(route, "path", "").startswith("/v1/")
        for method in (getattr(route, "methods", None) or set())
    }

    assert registered
    unclassified = sorted(
        (method, path)
        for method, path in registered
        if _workspace_capability_for_route(path, method) is None
    )
    assert unclassified == []

    # Unknown future endpoints and unreviewed verbs do not inherit permissions.
    assert _workspace_capability_for_route("/v1/future-resource", "POST") is None
    assert _workspace_capability_for_route("/v1/knowledge", "PATCH") is None
    assert _workspace_capability_for_route("/v1/knowledge", "TRACE") is None


def test_route_policy_assigns_narrow_capabilities_to_sensitive_actions():
    assert _workspace_capability_for_route(
        "/v1/conflicts/{conflict_id}/decision", "POST"
    ) == "conflicts:resolve"
    assert _workspace_capability_for_route(
        "/v1/claims/{claim_id}/assessments", "POST"
    ) == "claims:assess"
    assert _workspace_capability_for_route(
        "/v1/evidence-assessments", "POST"
    ) == "evidence:review"
    assert _workspace_capability_for_route(
        "/v1/agents/{agent_id}/invoke", "POST"
    ) == "agents:invoke"
    assert _workspace_capability_for_route(
        "/v1/workspace/export", "GET"
    ) == "workspace:manage"
    assert _workspace_capability_for_route(
        "/v1/knowledge", "GET"
    ) == "resources:read"
    assert _workspace_capability_for_route(
        "/v1/knowledge", "POST"
    ) == "resources:create"
    assert _workspace_capability_for_route(
        "/v1/knowledge/{record_id}", "DELETE"
    ) == "resources:delete"

@pytest.mark.parametrize("role", ["admin", "editor", "reviewer", "viewer"])
def test_every_non_owner_role_is_denied_at_v1_boundary(tmp_path, role):
    database = tmp_path / f"non-owner-boundary-{role}.sqlite3"
    app = create_app(str(database))
    principal_id = f"principal:{role}-boundary"
    _add_member(database, principal_id, role)
    client, csrf = _session_client(app, principal_id)

    # Even roles with broad workspace capabilities cannot cross the transitional
    # non-owner data boundary before the complete collaborative matrix is enabled.
    assert client.get("/v1/knowledge").status_code == 403
    assert client.get("/v1/workspace/export").status_code == 403

    if role == "reviewer":
        app.state.workspace_authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            principal_id,
            "memory:approve",
            OWNER_PRINCIPAL_ID,
        )
        assert client.post(
            "/v1/memory/proposals/not-a-real-proposal/approve",
            headers={"X-CSRF-Token": csrf},
        ).status_code == 403

    denied_write = client.post(
        "/v1/documents",
        json={"filename": f"{role}.txt", "content": "must remain inaccessible"},
        headers={"X-CSRF-Token": csrf},
    )
    assert denied_write.status_code == 403
    assert app.state.document_store.list() == []


def test_every_registered_v1_route_is_blocked_for_all_non_owner_roles(tmp_path):
    """The temporary data-isolation gate must precede every API handler."""
    database = tmp_path / "all-routes-non-owner-gate.sqlite3"
    app = create_app(str(database))

    route_methods = sorted(
        {
            (route.path, method)
            for route in app.router.routes
            if getattr(route, "path", "").startswith("/v1/")
            for method in (getattr(route, "methods", None) or set())
        }
    )
    assert route_methods, "the test must cover the registered versioned API"

    for role in ("admin", "editor", "reviewer", "viewer"):
        principal_id = f"principal:route-gate-{role}"
        _add_member(database, principal_id, role)
        client, csrf = _session_client(app, principal_id)
        if role == "reviewer":
            app.state.workspace_authorizer.grant_reviewer_capability(
                OWNER_WORKSPACE_ID,
                principal_id,
                "memory:approve",
                OWNER_PRINCIPAL_ID,
            )

        # Capture every persisted table after session/grant setup. Requests below
        # must be rejected by the middleware boundary before handlers can mutate
        # domain data, audit records, sessions, cursors, or job state.
        def database_snapshot():
            with sqlite3.connect(database) as connection:
                tables = [
                    row[0]
                    for row in connection.execute(
                        """SELECT name FROM sqlite_master
                           WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                           ORDER BY name"""
                    )
                ]
                return {
                    table: tuple(
                        connection.execute(
                            f'SELECT * FROM "{table}" ORDER BY rowid'
                        ).fetchall()
                    )
                    for table in tables
                }

        def filesystem_snapshot():
            ignored = {
                database.name,
                f"{database.name}-wal",
                f"{database.name}-shm",
            }
            return {
                item.relative_to(tmp_path).as_posix(): (
                    "directory" if item.is_dir() else item.read_bytes()
                )
                for item in sorted(tmp_path.rglob("*"))
                if item.name not in ignored
            }

        before = database_snapshot()
        files_before = filesystem_snapshot()
        for route_path, method in route_methods:
            concrete_path = route_path
            while "{" in concrete_path and "}" in concrete_path:
                start = concrete_path.index("{")
                end = concrete_path.index("}", start)
                concrete_path = concrete_path[:start] + "probe-id" + concrete_path[end + 1 :]
            headers = {}
            if method not in {"GET", "HEAD", "OPTIONS"}:
                headers["X-CSRF-Token"] = csrf
            response = client.request(
                method,
                concrete_path,
                headers=headers,
                json={} if method not in {"GET", "HEAD", "OPTIONS"} else None,
            )
            assert response.status_code == 403, (
                f"{role} unexpectedly reached {method} {route_path}: "
                f"{response.status_code} {response.text}"
            )

        after = database_snapshot()
        assert after == before, (
            f"{role} denied-route sweep changed persisted state: "
            f"{sorted(table for table in before if before[table] != after.get(table))}"
        )
        files_after = filesystem_snapshot()
        changed_paths = sorted(
            path
            for path in set(files_before) | set(files_after)
            if files_before.get(path) != files_after.get(path)
        )
        assert not changed_paths, (
            f"{role} denied-route sweep changed filesystem state: {changed_paths}"
        )



def test_existing_session_loses_workspace_access_when_membership_is_suspended_or_revoked(tmp_path):
    database = tmp_path / "membership-session-revocation.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:membership-session"
    _add_member(database, principal_id, "editor")

    async def workspace_context(request: Request):
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
            "workspace_role": request.state.workspace_role,
        }

    app.add_api_route("/test/membership-session", workspace_context, methods=["GET"])
    client, _ = _session_client(app, principal_id)
    assert client.get("/test/membership-session").status_code == 200

    # Membership is resolved on every request, not cached in the browser session.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = 'suspended'
               WHERE principal_id = ? AND workspace_id = ?""",
            (principal_id, OWNER_WORKSPACE_ID),
        )
    suspended = client.get("/test/membership-session")
    assert suspended.status_code == 403

    # Revocation is terminal and the already-issued session remains unusable.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = 'revoked'
               WHERE principal_id = ? AND workspace_id = ?""",
            (principal_id, OWNER_WORKSPACE_ID),
        )
    revoked = client.get("/test/membership-session")
    assert revoked.status_code == 403


@pytest.mark.parametrize("membership_status", ["suspended", "revoked"])
def test_inactive_membership_cannot_resolve_workspace_even_with_valid_session(
    tmp_path, membership_status
):
    database = tmp_path / f"membership-{membership_status}.sqlite3"
    create_app(str(database))
    principal_id = f"principal:{membership_status}"
    _add_member(database, principal_id, "admin")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET status = ? WHERE principal_id = ?",
            (membership_status, principal_id),
        )

    authorizer = WorkspaceAuthorizer(database)
    with pytest.raises(WorkspaceAccessDenied, match="No active membership"):
        authorizer.resolve_workspace(principal_id, OWNER_WORKSPACE_ID)
    with pytest.raises(WorkspaceAccessDenied):
        authorizer.require_capability(
            principal_id, OWNER_WORKSPACE_ID, "workspace:manage"
        )


def test_suspended_principal_cannot_use_membership_or_admin_capabilities(tmp_path):
    database = tmp_path / "inactive-principal.sqlite3"
    create_app(str(database))
    principal_id = "principal:inactive-admin"
    _add_member(database, principal_id, "admin")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (principal_id,),
        )

    authorizer = WorkspaceAuthorizer(database)
    with pytest.raises(WorkspaceAccessDenied, match="missing or inactive"):
        authorizer.resolve_workspace(principal_id, OWNER_WORKSPACE_ID)
    with pytest.raises(WorkspaceAccessDenied):
        authorizer.require_capability(
            principal_id, OWNER_WORKSPACE_ID, "workspace:manage"
        )


def test_existing_session_for_suspended_principal_cannot_read_or_mutate_v1(tmp_path):
    database = tmp_path / "suspended-principal-api.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:suspended-api"
    _add_member(database, principal_id, "admin")
    client, csrf = _session_client(app, principal_id)

    # Suspend after issuing the session to verify request-time principal status.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (principal_id,),
        )

    # Authentication rejects the now-inactive principal before authorization.
    # Both 401 (invalidated session) and 403 (forbidden principal) are denials,
    # but the current session middleware deliberately returns 401 here.
    assert client.get("/v1/knowledge").status_code == 401
    denied = client.post(
        "/v1/documents",
        json={"filename": "suspended.txt", "content": "must not be persisted"},
        headers={"X-CSRF-Token": csrf},
    )
    assert denied.status_code == 401
    assert app.state.document_store.list() == []


def test_admin_baseline_capabilities_are_explicitly_covered(tmp_path):
    database = tmp_path / "admin-capabilities.sqlite3"
    create_app(str(database))
    _add_member(database, "principal:admin-capabilities", "admin")
    authorizer = WorkspaceAuthorizer(database)

    for capability in (
        "workspace:read", "workspace:manage", "members:manage",
        "resources:read", "resources:create", "resources:update",
        "resources:delete", "agents:invoke", "memory:approve",
        "conflicts:resolve", "claims:assess", "evidence:review",
    ):
        assert authorizer.require_capability(
            "principal:admin-capabilities", OWNER_WORKSPACE_ID, capability
        ).role == "admin"


def test_owner_api_routes_do_not_resolve_known_foreign_workspace_parent_or_children(tmp_path):
    database = tmp_path / "foreign-nested-route-scope.sqlite3"
    app = create_app(str(database))
    second_workspace = "workspace:route-isolated"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'route-isolated', 'Route Isolated', 'personal',
                   'private', ?, '2026-12-08T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:route-isolated', ?, ?, 'owner', 'active',
                   '2026-12-08T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )

    foreign_record = KnowledgeRecord(
        kind="claim", title="Foreign route record", content="Must not be resolved in owner scope"
    )
    app.state.knowledge_store.create(
        foreign_record, workspace_id=second_workspace, actor_id=OWNER_PRINCIPAL_ID
    )
    foreign_document = app.state.document_store.create(
        "foreign-route.txt", "Foreign document source body.",
        workspace_id=second_workspace, actor_id=OWNER_PRINCIPAL_ID,
    )
    client, csrf = _session_client(app, OWNER_PRINCIPAL_ID)
    # The fixture now has two memberships, so select the owner workspace explicitly.
    client.headers.update({"X-Humanity-Workspace": OWNER_WORKSPACE_ID})

    assert client.get(f"/v1/knowledge/{foreign_record.id}").status_code == 404
    assert client.get(
        f"/v1/knowledge/{foreign_record.id}/revisions"
    ).status_code == 404
    assert client.delete(
        f"/v1/knowledge/{foreign_record.id}", headers={"X-CSRF-Token": csrf}
    ).status_code == 404
    assert client.get(f"/v1/documents/{foreign_document['id']}").status_code == 404
    assert client.get(
        f"/v1/documents/{foreign_document['id']}/source"
    ).status_code == 404
    assert app.state.knowledge_store.get(
        foreign_record.id, workspace_id=second_workspace
    ) is not None
    assert app.state.document_store.get(
        foreign_document["id"], workspace_id=second_workspace
    ) is not None

    foreign_proposal = app.state.memory_store.create_proposal(
        title="Foreign workspace proposal",
        content="Foreign workspace memory body.",
        rationale="Exercise nested memory route isolation.",
        workspace_id=second_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_memory = app.state.memory_store.approve(
        foreign_proposal["id"], workspace_id=second_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assert client.get(
        f"/v1/memory/proposals/{foreign_proposal['id']}"
    ).status_code == 404
    assert client.get(f"/v1/memories/{foreign_memory['id']}").status_code == 404
    assert client.get(
        "/v1/memory/events", params={"proposal_id": foreign_proposal["id"]}
    ).json() == {"items": []}
    assert client.get(
        "/v1/memory/events", params={"memory_id": foreign_memory["id"]}
    ).json() == {"items": []}
    assert client.post(
        f"/v1/memories/{foreign_memory['id']}/archive",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 404
    assert app.state.memory_store.get_memory(
        foreign_memory["id"], workspace_id=second_workspace
    )["status"] == "active"

    owner_record = KnowledgeRecord(
        kind="claim", title="Owner export record", content="Owner export marker"
    )
    app.state.knowledge_store.create(
        owner_record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    owner_export = client.get("/v1/knowledge/export")
    assert owner_export.status_code == 200
    assert [item["id"] for item in owner_export.json()["items"]] == [owner_record.id]
    second_export = client.get(
        "/v1/knowledge/export", headers={"X-Humanity-Workspace": second_workspace}
    )
    assert second_export.status_code == 200
    assert [item["id"] for item in second_export.json()["items"]] == [foreign_record.id]

def test_owner_claim_routes_do_not_resolve_foreign_workspace_claims_or_assessments(tmp_path):
    database = tmp_path / "foreign-claim-route-scope.sqlite3"
    app = create_app(str(database))
    second_workspace = "workspace:claim-route-isolated"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'claim-route-isolated', 'Claim Route Isolated', 'personal',
                   'private', ?, '2026-12-08T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:claim-route-isolated', ?, ?, 'owner', 'active',
                   '2026-12-08T00:00:00+00:00')""",
            (second_workspace, OWNER_PRINCIPAL_ID),
        )

    client, csrf = _session_client(app, OWNER_PRINCIPAL_ID)
    client.headers.update({
        "X-Humanity-Workspace": second_workspace,
        "X-CSRF-Token": csrf,
    })
    source = client.post("/v1/knowledge", json={
        "kind": "claim",
        "title": "Foreign workspace claim source",
        "content": "A claim source isolated from the owner workspace.",
        "sources": [{"id": "foreign-source", "uri": "https://example.org/foreign"}],
        "evidence": [{
            "id": "foreign-evidence",
            "source_id": "foreign-source",
            "relation": "supports",
            "excerpt": "Foreign workspace evidence.",
        }],
    })
    assert source.status_code == 201
    created = client.post("/v1/claims", json={
        "knowledge_id": source.json()["id"],
        "statement": "A proposition in the isolated workspace.",
        "subject": "Isolated subject",
        "predicate": "has property",
        "object": "isolated value",
        "scope": "foreign workspace only",
        "polarity": "affirmed",
        "modality": "asserted",
        "temporal_scope": "2026",
        "evidence_ids": ["foreign-evidence"],
    })
    assert created.status_code == 201
    foreign_claim_id = created.json()["id"]
    second_claim_response = client.post("/v1/claims", json={
        "knowledge_id": source.json()["id"],
        "statement": "A second proposition in the isolated workspace.",
        "subject": "Another isolated subject",
        "predicate": "has property",
        "object": "another isolated value",
        "scope": "foreign workspace only",
        "polarity": "affirmed",
        "modality": "asserted",
        "temporal_scope": "2026",
        "evidence_ids": ["foreign-evidence"],
    })
    assert second_claim_response.status_code == 201
    second_claim_id = second_claim_response.json()["id"]
    foreign_relation = client.post("/v1/claim-relations", json={
        "source_claim_id": foreign_claim_id,
        "target_claim_id": second_claim_id,
        "relation": "supports",
        "rationale": "A relation scoped to the isolated workspace.",
    })
    assert foreign_relation.status_code == 201
    foreign_assessment = client.post(
        f"/v1/claims/{foreign_claim_id}/assessments",
        json={
            "classification": "hypothesis",
            "rationale": "Assessment retained only in the isolated workspace.",
        },
    )
    assert foreign_assessment.status_code == 201

    client.headers["X-Humanity-Workspace"] = OWNER_WORKSPACE_ID
    assert client.get(f"/v1/claims/{foreign_claim_id}").status_code == 404
    assert client.get(
        f"/v1/claims/{foreign_claim_id}/assessments"
    ).status_code == 404
    assessment = client.post(
        f"/v1/claims/{foreign_claim_id}/assessments",
        json={
            "classification": "fact",
            "rationale": "Must not assess a claim owned by another workspace.",
        },
    )
    assert assessment.status_code == 404

    client.headers["X-Humanity-Workspace"] = OWNER_WORKSPACE_ID
    assert client.get("/v1/claim-relations").json() == []

    client.headers["X-Humanity-Workspace"] = second_workspace
    assert client.get(f"/v1/claims/{foreign_claim_id}").status_code == 200
    assert client.get(
        f"/v1/claims/{foreign_claim_id}/assessments"
    ).status_code == 200
    assert client.get("/v1/claim-relations").json()[0]["id"] == foreign_relation.json()["id"]

    client.headers["X-Humanity-Workspace"] = OWNER_WORKSPACE_ID
    foreign_relation_attempt = client.post("/v1/claim-relations", json={
        "source_claim_id": foreign_claim_id,
        "target_claim_id": second_claim_id,
        "relation": "supports",
        "rationale": "Cross-workspace relation must be rejected.",
    })
    assert foreign_relation_attempt.status_code == 404

    client.headers["X-Humanity-Workspace"] = second_workspace
    restored_assessments = client.get(
        f"/v1/claims/{foreign_claim_id}/assessments"
    ).json()
    assert [item["id"] for item in restored_assessments] == [foreign_assessment.json()["id"]]



def test_knowledge_private_authorship_is_not_overridden_by_workspace_owner(tmp_path):
    database = tmp_path / "owner-private-authorship.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    _add_member(database, "principal:private-author", "editor")
    private_record = KnowledgeRecord(
        kind="observation",
        title="Member private note",
        content="Only its author may read or change this.",
        visibility="private",
    )
    store.create(
        private_record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id="principal:private-author",
    )

    # Workspace ownership and administrative authority do not override authorship.
    assert store.get(
        private_record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert private_record.id not in {
        item.id for item in store.list(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    }
    assert store.update(
        private_record.model_copy(update={"content": "Owner must not change this"}),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.delete(
        private_record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is False

    authored = store.get(
        private_record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:private-author",
    )
    assert authored is not None
    assert authored.content == "Only its author may read or change this."

    # Revision history inherits the same personal-private authorship boundary.
    assert store.list_revisions(
        private_record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    author_revisions = store.list_revisions(
        private_record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:private-author",
    )
    assert [item.revision for item in author_revisions] == [1]


def test_knowledge_search_and_cursor_pages_never_cross_workspace(tmp_path):
    database = tmp_path / "knowledge-cursor-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    _add_owner_workspace(database)

    local_records = [
        KnowledgeRecord(
            kind="observation",
            title=f"Local cursor marker {index}",
            content="shared-pagination-sentinel",
        )
        for index in range(2)
    ]
    foreign_records = [
        KnowledgeRecord(
            kind="observation",
            title=f"Foreign cursor marker {index}",
            content="shared-pagination-sentinel",
        )
        for index in range(2)
    ]
    for record in local_records:
        store.create(record, workspace_id=OWNER_WORKSPACE_ID)
    for record in foreign_records:
        store.create(record, workspace_id="workspace:isolated")

    local_matches = store.list(
        limit=10,
        query="shared-pagination-sentinel",
        workspace_id=OWNER_WORKSPACE_ID,
    )
    assert {item.id for item in local_matches} == {
        item.id for item in local_records
    }
    first_page = store.list(limit=1, workspace_id=OWNER_WORKSPACE_ID)
    assert len(first_page) == 1
    next_page = store.list(
        limit=10,
        cursor=store.encode_cursor(first_page[0], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID),
        workspace_id=OWNER_WORKSPACE_ID,
    )
    assert {item.id for item in first_page + next_page} == {
        item.id for item in local_records
    }
    assert not ({item.id for item in first_page + next_page} & {
        item.id for item in foreign_records
    })

    # Even a cursor anchored to a foreign row cannot return foreign payloads.
    foreign_cursor = store.encode_cursor(
        foreign_records[0],
        workspace_id="workspace:isolated",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    with pytest.raises(ValueError, match="Invalid pagination cursor"):
        store.list(
            limit=10,
            cursor=foreign_cursor,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

def test_non_owner_denials_leave_domain_and_audit_state_unchanged(tmp_path):
    database = tmp_path / "non-owner-denial-side-effects.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:side-effect-editor"
    _add_member(database, principal_id, "editor")

    document = app.state.document_store.create(
        "protected.txt",
        "This document must survive denied mutations.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    record = KnowledgeRecord(
        kind="observation",
        title="Protected knowledge",
        content="This knowledge must survive denied mutations.",
    )
    app.state.knowledge_store.create(
        record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    proposal = app.state.memory_store.create_proposal(
        title="Protected memory proposal",
        content="This proposal must remain pending.",
        rationale="It is a side-effect sentinel.",
        source_document_id=document["id"],
        source_chunk_id=document["chunks"][0]["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )

    def snapshot():
        return {
            "documents": [
                item["id"] for item in app.state.document_store.list(
                    workspace_id=OWNER_WORKSPACE_ID,
                    principal_id=OWNER_PRINCIPAL_ID,
                )
            ],
            "document": app.state.document_store.get(
                document["id"],
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=OWNER_PRINCIPAL_ID,
            ),
            "knowledge": [
                item.id for item in app.state.knowledge_store.list(
                    workspace_id=OWNER_WORKSPACE_ID,
                    principal_id=OWNER_PRINCIPAL_ID,
                )
            ],
            "record": app.state.knowledge_store.get(
                record.id,
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=OWNER_PRINCIPAL_ID,
            ),
            "proposals": [
                item["id"] for item in app.state.memory_store.list_proposals(
                    workspace_id=OWNER_WORKSPACE_ID,
                    principal_id=OWNER_PRINCIPAL_ID,
                )
            ],
            "proposal": app.state.memory_store.get_proposal(
                proposal["id"],
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=OWNER_PRINCIPAL_ID,
            ),
            "audit": app.state.auth_store.list_audit_events(
                workspace_id=OWNER_WORKSPACE_ID,
            ),
        }

    # Session creation is an expected authentication audit event. Establish the
    # baseline after it so this assertion isolates denied domain mutations.
    client, csrf = _session_client(app, principal_id)
    headers = {"X-CSRF-Token": csrf}
    before = snapshot()

    denied_requests = [
        ("POST", "/v1/documents", {"filename": "blocked.txt", "content": "must not exist"}),
        ("DELETE", f"/v1/documents/{document['id']}", {}),
        ("PUT", f"/v1/knowledge/{record.id}", {
            "kind": record.kind,
            "title": record.title,
            "content": "must not replace protected content",
        }),
        ("DELETE", f"/v1/knowledge/{record.id}", {}),
        ("POST", "/v1/memory/proposals", {
            "title": "Blocked proposal",
            "content": "must not be stored",
            "rationale": "denial side-effect test",
        }),
        ("POST", f"/v1/memory/proposals/{proposal['id']}/approve", {}),
    ]
    for method, path, payload in denied_requests:
        response = client.request(
            method,
            path,
            json=payload,
            headers=headers,
        )
        assert response.status_code == 403, (
            f"{method} {path} unexpectedly reached a handler: "
            f"{response.status_code} {response.text}"
        )

    after = snapshot()
    assert after == before
    assert app.state.document_store.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )["chunks"][0]["content"] == "This document must survive denied mutations."
    assert app.state.knowledge_store.get(
        record.id, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ).content == "This knowledge must survive denied mutations."
    assert app.state.memory_store.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )["status"] == "pending_review"


def test_complete_role_capability_matrix_includes_admin_reviewer_and_viewer(tmp_path):
    from humanity_os.workspaces import ALL_CAPABILITIES

    database = tmp_path / "complete-role-capability-matrix.sqlite3"
    create_app(str(database))
    roles = {
        "owner": set(ALL_CAPABILITIES),
        "admin": set(ALL_CAPABILITIES),
        "editor": {
            "workspace:read", "resources:read", "resources:create",
            "resources:update", "agents:invoke",
        },
        "reviewer": {"workspace:read", "resources:read"},
        "viewer": {"workspace:read", "resources:read"},
    }
    authorizer = WorkspaceAuthorizer(database)

    for role, expected in roles.items():
        principal_id = f"principal:matrix-{role}"
        _add_member(database, principal_id, role)
        granted = set()
        denied = set()
        for capability in ALL_CAPABILITIES:
            try:
                authorizer.require_capability(
                    principal_id, OWNER_WORKSPACE_ID, capability
                )
            except WorkspaceAccessDenied:
                denied.add(capability)
            else:
                granted.add(capability)

        assert granted == expected, role
        assert denied == set(ALL_CAPABILITIES) - expected, role


def test_existing_session_workspace_switch_rechecks_membership_after_revocation(tmp_path):
    database = tmp_path / "workspace-switch-revocation.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:workspace-switch"
    second_workspace = "workspace:workspace-switch-second"
    _add_member(database, principal_id, "editor")

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'workspace-switch-second', 'Second workspace', 'shared',
                         'workspace', ?, '2026-12-15T00:00:00+00:00')""",
            (second_workspace, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-15T00:00:00+00:00')""",
            (f"membership:{principal_id}:second", second_workspace, principal_id),
        )

    async def workspace_context(request: Request):
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
            "workspace_role": request.state.workspace_role,
        }

    app.add_api_route("/test/workspace-switch", workspace_context, methods=["GET"])
    client, _ = _session_client(app, principal_id)
    owner_scope = client.get(
        "/test/workspace-switch",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    second_scope = client.get(
        "/test/workspace-switch",
        headers={"X-Humanity-Workspace": second_workspace},
    )
    assert owner_scope.status_code == 200
    assert owner_scope.json()["workspace_id"] == OWNER_WORKSPACE_ID
    assert second_scope.status_code == 200
    assert second_scope.json()["workspace_id"] == second_workspace
    unknown_scope = client.get(
        "/test/workspace-switch",
        headers={"X-Humanity-Workspace": "workspace:unknown"},
    )
    assert unknown_scope.status_code == 403

    # The browser session remains valid, but revoking one membership must
    # immediately block switching into that workspace without affecting the
    # principal's still-active membership in the other workspace.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET status = 'revoked' "
            "WHERE principal_id = ? AND workspace_id = ?",
            (principal_id, second_workspace),
        )

    denied_switch = client.get(
        "/test/workspace-switch",
        headers={"X-Humanity-Workspace": second_workspace},
    )
    retained_scope = client.get(
        "/test/workspace-switch",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert denied_switch.status_code == 403
    assert retained_scope.status_code == 200
    assert retained_scope.json()["workspace_id"] == OWNER_WORKSPACE_ID


def test_api_boundary_denies_requests_without_resolved_workspace_context(tmp_path, monkeypatch):
    app = create_app(str(tmp_path / "missing-workspace-context.sqlite3"))
    client, _ = _session_client(app, OWNER_PRINCIPAL_ID)
    monkeypatch.setattr(
        app.state.workspace_authorizer,
        "resolve_workspace",
        lambda principal_id, workspace_id=None: None,
    )

    response = client.get("/v1/knowledge")

    assert response.status_code == 403
    assert response.json()["detail"] == "An active workspace context is required"

def test_explicit_unauthenticated_local_mode_resolves_owner_workspace(tmp_path):
    database = tmp_path / "unauthenticated-local-workspace.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))

    response = client.get("/v1/knowledge")

    assert response.status_code == 200, response.text
    assert response.json()["items"] == []

def test_every_registered_v1_route_method_has_explicit_workspace_capability(tmp_path):
    """New data routes must remain denied until an explicit policy is added."""
    app = create_app(str(tmp_path / "workspace-route-policy.sqlite3"))
    unclassified = []

    for route in app.router.routes:
        route_path = getattr(route, "path", "")
        if not route_path.startswith("/v1/"):
            continue
        for method in sorted(getattr(route, "methods", None) or set()):
            if _workspace_capability_for_route(route_path, method) is None:
                unclassified.append((method, route_path))

    assert unclassified == [], (
        "Every registered /v1 route/method must be explicitly classified; "
        "unclassified routes are denied by middleware: "
        f"{unclassified}"
    )
def test_every_registered_v1_route_fails_closed_before_handler_execution(tmp_path):
    database = tmp_path / "all-v1-routes-denied.sqlite3"
    app = create_app(str(database))
    _add_member(database, "principal:route-matrix-viewer", "viewer")
    client, csrf = _session_client(app, "principal:route-matrix-viewer")
    handler_calls = []

    async def probe_handler():
        handler_calls.append("called")
        return {"unexpected": "handler executed"}

    app.add_api_route("/v1/__fail_closed_probe", probe_handler, methods=["GET", "POST"])

    route_methods = {
        (route.path, method)
        for route in app.routes
        if getattr(route, "path", "").startswith("/v1/")
        for method in (getattr(route, "methods", None) or set())
    }
    assert route_methods, "the route matrix must cover the registered /v1 API"

    for path, method in sorted(route_methods):
        headers = {"X-CSRF-Token": csrf} if method not in {"GET", "HEAD", "OPTIONS"} else {}
        response = client.request(method, path, headers=headers)
        assert response.status_code == 403, f"{method} {path} escaped the non-owner gate"

    assert handler_calls == [], "the fail-closed gate must run before route handlers"


def test_private_knowledge_fails_closed_when_authorship_registry_is_missing(tmp_path):
    from humanity_os.store import KnowledgeStore

    database = tmp_path / "missing-authorship-registry.sqlite3"
    create_app(str(database))
    store = KnowledgeStore(database)
    private_record = KnowledgeRecord(
        kind="observation",
        title="Private record",
        content="Must remain inaccessible without authorship metadata.",
        visibility="private",
    )
    store.create(private_record)

    # Simulate a partially damaged/current-schema database. The migration
    # marker remains, so absence of the registry must not trigger legacy-owner
    # compatibility behavior for private resources.
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.get(private_record.id, principal_id=OWNER_PRINCIPAL_ID) is None
    assert store.get(private_record.id, principal_id="principal:unknown") is None
    assert store.list(principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.list(principal_id="principal:unknown") == []
    assert store.update(
        private_record.model_copy(update={"content": "Unauthorized update"}),
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.delete(private_record.id, principal_id=OWNER_PRINCIPAL_ID) is False

    # The underlying row is untouched: denied reads/writes do not mutate it.
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT payload FROM knowledge WHERE id = ?", (private_record.id,)
        ).fetchone()
    assert row is not None
    assert KnowledgeRecord.model_validate_json(row[0]).content == private_record.content


def test_existing_session_loses_workspace_access_after_membership_revocation(tmp_path):
    database = tmp_path / "workspace-membership-revocation.sqlite3"
    app = create_app(str(database))
    _add_member(database, "principal:revoked-session", "viewer")

    async def workspace_context(request: Request):
        return {"workspace_id": request.state.workspace_id}

    app.add_api_route("/test/revocation-context", workspace_context, methods=["GET"])
    client, _ = _session_client(app, "principal:revoked-session")

    first = client.get("/test/revocation-context")
    assert first.status_code == 200
    assert first.json() == {"workspace_id": OWNER_WORKSPACE_ID}

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET status = 'revoked' "
            "WHERE principal_id = ? AND workspace_id = ?",
            ("principal:revoked-session", OWNER_WORKSPACE_ID),
        )

    denied = client.get("/test/revocation-context")
    assert denied.status_code == 403
    assert denied.json()["detail"] == "Principal has no active workspace membership"


def test_existing_session_is_rejected_after_principal_suspension(tmp_path):
    database = tmp_path / "workspace-principal-suspension.sqlite3"
    app = create_app(str(database))
    _add_member(database, "principal:suspended-session", "viewer")

    async def workspace_context(request: Request):
        return {"workspace_id": request.state.workspace_id}

    app.add_api_route("/test/suspension-context", workspace_context, methods=["GET"])
    client, _ = _session_client(app, "principal:suspended-session")

    first = client.get("/test/suspension-context")
    assert first.status_code == 200
    assert first.json() == {"workspace_id": OWNER_WORKSPACE_ID}

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            ("principal:suspended-session",),
        )

    denied = client.get("/test/suspension-context")
    assert denied.status_code == 401
    assert denied.json()["detail"] == "Authentication required"


@pytest.mark.parametrize(
    ("authorization_change", "expected_status"),
    [("membership_revoked", 403), ("principal_suspended", 401)],
)
def test_existing_owner_session_cannot_read_or_write_after_authorization_change(
    tmp_path, authorization_change, expected_status
):
    database = tmp_path / f"workspace-{authorization_change}.sqlite3"
    app = create_app(str(database))
    client, csrf = _session_client(app, OWNER_PRINCIPAL_ID)

    created = client.post(
        "/v1/documents",
        json={
            "filename": "protected-before-revocation.txt",
            "content": "Existing content must survive denied requests.",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201, created.text
    document_id = created.json()["id"]
    assert client.get(f"/v1/documents/{document_id}").status_code == 200
    before = app.state.document_store.list()

    with sqlite3.connect(database) as connection:
        # Preserve the workspace invariant in both cases: the workspace must
        # retain an active owner when the original owner is revoked or
        # suspended by this existing-session regression.
        replacement_owner = "principal:replacement-owner"
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', 'Replacement owner', 'active',
                         '2026-12-29T00:00:00+00:00')""",
            (replacement_owner,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active',
                         '2026-12-29T00:00:00+00:00')""",
            (
                "membership:replacement-owner",
                OWNER_WORKSPACE_ID,
                replacement_owner,
            ),
        )
        if authorization_change == "membership_revoked":
            connection.execute(
                "UPDATE workspace_memberships SET status = 'revoked' "
                "WHERE principal_id = ? AND workspace_id = ?",
                (OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID),
            )
        else:
            connection.execute(
                "UPDATE principals SET status = 'suspended' WHERE id = ?",
                (OWNER_PRINCIPAL_ID,),
            )

        active_owner_count = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]
        assert active_owner_count >= 1

    denied_read = client.get(f"/v1/documents/{document_id}")
    assert denied_read.status_code == expected_status

    denied_write = client.post(
        "/v1/documents",
        json={
            "filename": "must-not-be-created.txt",
            "content": "Denied writes must not reach the document store.",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert denied_write.status_code == expected_status
    assert app.state.document_store.list() == before



def test_existing_session_cannot_write_after_role_downgrade(tmp_path):
    database = tmp_path / "workspace-role-downgrade.sqlite3"
    app = create_app(str(database))
    client, csrf = _session_client(app, OWNER_PRINCIPAL_ID)

    created = client.post(
        "/v1/documents",
        json={
            "filename": "before-role-downgrade.txt",
            "content": "Existing owner content remains protected.",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201, created.text
    before = app.state.document_store.list()

    with sqlite3.connect(database) as connection:
        # Keep the workspace's last-active-owner invariant intact while the
        # original owner's existing session is downgraded to viewer.
        replacement_owner = "principal:replacement-owner-role-downgrade"
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', 'Replacement owner', 'active',
                         '2026-12-29T00:00:00+00:00')""",
            (replacement_owner,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active',
                         '2026-12-29T00:00:00+00:00')""",
            (
                "membership:replacement-owner-role-downgrade",
                OWNER_WORKSPACE_ID,
                replacement_owner,
            ),
        )
        connection.execute(
            """UPDATE workspace_memberships
               SET role = 'viewer'
               WHERE principal_id = ? AND workspace_id = ?""",
            (OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID),
        )

    denied_write = client.post(
        "/v1/documents",
        json={
            "filename": "after-role-downgrade.txt",
            "content": "A stale owner session must not create this.",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert denied_write.status_code == 403
    assert app.state.document_store.list() == before


def test_suspended_existing_session_is_denied_on_every_v1_route_before_handler(
    tmp_path,
):
    database = tmp_path / "workspace-suspension-route-matrix.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:suspended-route-matrix"
    _add_member(database, principal_id, "viewer")
    client, csrf = _session_client(app, principal_id)
    handler_calls = []

    async def probe_handler():
        handler_calls.append("called")
        return {"unexpected": "handler executed"}

    app.add_api_route("/v1/__suspension_probe", probe_handler, methods=["GET", "POST"])

    # The cookie-backed session is established while the principal is active.
    # Suspension must be re-evaluated for each request, not only at login.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (principal_id,),
        )

    route_methods = {
        (route.path, method)
        for route in app.routes
        if getattr(route, "path", "").startswith("/v1/")
        for method in (getattr(route, "methods", None) or set())
    }
    assert route_methods, "the route matrix must cover the registered /v1 API"

    for path, method in sorted(route_methods):
        headers = (
            {"X-CSRF-Token": csrf}
            if method not in {"GET", "HEAD", "OPTIONS"}
            else {}
        )
        response = client.request(method, path, headers=headers)
        assert response.status_code == 401, (
            f"{method} {path} escaped the suspended-principal gate: "
            f"{response.status_code} {response.text}"
        )

    assert handler_calls == [], (
        "suspended-principal denial must happen before every route handler"
    )

def test_revoked_membership_denies_existing_session_on_every_v1_route_before_handler(
    tmp_path,
):
    database = tmp_path / "workspace-revocation-route-matrix.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:revoked-route-matrix"
    _add_member(database, principal_id, "viewer")
    client, csrf = _session_client(app, principal_id)
    handler_calls = []

    async def probe_handler():
        handler_calls.append("called")
        return {"unexpected": "handler executed"}

    app.add_api_route("/v1/__revocation_probe", probe_handler, methods=["GET", "POST"])

    # Keep the principal and cookie-backed session active; revoke only this
    # workspace membership so authorization must be resolved on every request.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET status = 'revoked' "
            "WHERE principal_id = ? AND workspace_id = ?",
            (principal_id, OWNER_WORKSPACE_ID),
        )

    route_methods = {
        (route.path, method)
        for route in app.routes
        if getattr(route, "path", "").startswith("/v1/")
        for method in (getattr(route, "methods", None) or set())
    }
    assert route_methods, "the route matrix must cover the registered /v1 API"

    for path, method in sorted(route_methods):
        headers = (
            {"X-CSRF-Token": csrf}
            if method not in {"GET", "HEAD", "OPTIONS"}
            else {}
        )
        response = client.request(method, path, headers=headers)
        assert response.status_code == 403, (
            f"{method} {path} escaped the revoked-membership gate: "
            f"{response.status_code} {response.text}"
        )

    assert handler_calls == [], (
        "revoked-membership denial must happen before every route handler"
    )



def test_suspended_membership_denies_existing_session_on_every_v1_route_before_handler(
    tmp_path,
):
    database = tmp_path / "workspace-membership-suspension-route-matrix.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:suspended-membership-route-matrix"
    _add_member(database, principal_id, "viewer")
    client, csrf = _session_client(app, principal_id)
    handler_calls = []

    async def probe_handler():
        handler_calls.append("called")
        return {"unexpected": "handler executed"}

    app.add_api_route(
        "/v1/__membership_suspension_probe",
        probe_handler,
        methods=["GET", "POST"],
    )

    # Preserve the active principal and cookie-backed session. Only suspend
    # workspace membership, which must be re-evaluated on every API request.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET status = 'suspended' "
            "WHERE principal_id = ? AND workspace_id = ?",
            (principal_id, OWNER_WORKSPACE_ID),
        )
        principal_status = connection.execute(
            "SELECT status FROM principals WHERE id = ?", (principal_id,)
        ).fetchone()[0]
    assert principal_status == "active"

    route_methods = {
        (route.path, method)
        for route in app.routes
        if getattr(route, "path", "").startswith("/v1/")
        for method in (getattr(route, "methods", None) or set())
    }
    assert route_methods, "the route matrix must cover the registered /v1 API"

    for path, method in sorted(route_methods):
        headers = (
            {"X-CSRF-Token": csrf}
            if method not in {"GET", "HEAD", "OPTIONS"}
            else {}
        )
        response = client.request(method, path, headers=headers)
        assert response.status_code == 403, (
            f"{method} {path} escaped the suspended-membership gate: "
            f"{response.status_code} {response.text}"
        )

    assert handler_calls == [], (
        "suspended-membership denial must happen before every route handler"
    )


def test_http_knowledge_revision_history_does_not_cross_workspace_boundary(tmp_path):
    database = tmp_path / "knowledge-history-workspace-oracle.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    foreign_workspace = "workspace:history-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'history-foreign', 'History Foreign', 'shared',
                         'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:history-foreign', ?, ?, 'owner',
                         'active', '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    record = KnowledgeRecord(
        kind="observation",
        title="Foreign revision history marker",
        content="HISTORY-FOREIGN-PRIVATE-MARKER-ONE",
        visibility="shared",
    )
    store.create(
        record,
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    updated = store.update(
        record.model_copy(update={"content": "HISTORY-FOREIGN-PRIVATE-MARKER-TWO"}),
        change_reason="history isolation regression",
        actor="owner",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert updated is not None

    client, _csrf = _session_client(app, OWNER_PRINCIPAL_ID)

    valid_history = client.get(
        f"/v1/knowledge/{record.id}/revisions",
        headers={"X-Humanity-Workspace": foreign_workspace},
    )
    assert valid_history.status_code == 200, valid_history.text
    valid_payload = valid_history.json()
    assert [item["revision"] for item in valid_payload] == [2, 1]
    assert "HISTORY-FOREIGN-PRIVATE-MARKER-TWO" in str(valid_payload)
    assert "HISTORY-FOREIGN-PRIVATE-MARKER-ONE" in str(valid_payload)

    # The same owner has a valid membership in both workspaces. A known
    # foreign record ID must still be indistinguishable from a missing record
    # when its revision history is requested under the other workspace.
    foreign_replay = client.get(
        f"/v1/knowledge/{record.id}/revisions",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert foreign_replay.status_code == 404
    assert foreign_replay.json()["detail"] == (
        "Knowledge record or revision history not found"
    )
    assert "HISTORY-FOREIGN-PRIVATE-MARKER" not in foreign_replay.text
    assert "Foreign revision history marker" not in foreign_replay.text

    unknown_workspace = client.get(
        f"/v1/knowledge/{record.id}/revisions",
        headers={"X-Humanity-Workspace": "workspace:history-unknown"},
    )
    assert unknown_workspace.status_code == 403
    assert "HISTORY-FOREIGN-PRIVATE-MARKER" not in unknown_workspace.text
    assert "Foreign revision history marker" not in unknown_workspace.text



def test_http_citation_manifest_cannot_be_replayed_across_workspaces(tmp_path):
    database = tmp_path / "citation-http-workspace-oracle.sqlite3"
    app = create_app(str(database))
    foreign_workspace = "workspace:citation-http-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'citation-http-foreign', 'Citation HTTP Foreign', 'shared',
                         'workspace', ?, '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:citation-http-foreign', ?, ?, 'owner',
                         'active', '2026-12-31T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    document = app.state.document_store.create(
        "citation-private.txt",
        "CITATION-HTTP-FOREIGN-PRIVATE-MARKER",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    client, csrf = _session_client(app, OWNER_PRINCIPAL_ID)
    workspace_headers = {"X-Humanity-Workspace": foreign_workspace}

    context = client.post(
        "/v1/answers/context",
        json={"query": "CITATION-HTTP-FOREIGN-PRIVATE-MARKER"},
        headers={**workspace_headers, "X-CSRF-Token": csrf},
    )
    assert context.status_code == 200, context.text
    manifest = context.json()
    assert manifest["sources"]
    assert manifest["sources"][0]["document_id"] == document["id"]

    payload = {
        "answer": f"Evidence [{manifest['sources'][0]['citation_id']}].",
        "manifest_sha256": manifest["manifest_sha256"],
        "sources": manifest["sources"],
    }
    valid = client.post(
        "/v1/answers/validate",
        json=payload,
        headers={**workspace_headers, "X-CSRF-Token": csrf},
    )
    assert valid.status_code == 200, valid.text
    assert valid.json()["status"] == "verified"

    # The same owner is a member of both workspaces. A citation manifest
    # obtained from the foreign workspace must not validate in the owner
    # workspace, even though the source IDs and manifest digest are known.
    replay = client.post(
        "/v1/answers/validate",
        json=payload,
        headers={
            "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
            "X-CSRF-Token": csrf,
        },
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["status"] == "unverified"
    assert replay.json()["checks"][0]["reason"] == "source_mismatch"

    unknown = client.post(
        "/v1/answers/validate",
        json=payload,
        headers={
            "X-Humanity-Workspace": "workspace:citation-http-unknown",
            "X-CSRF-Token": csrf,
        },
    )
    assert unknown.status_code == 403
    assert "CITATION-HTTP-FOREIGN-PRIVATE-MARKER" not in unknown.text
