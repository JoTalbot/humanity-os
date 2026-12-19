import base64
import hashlib
import inspect
import re
import sqlite3

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app, workspace_capability_for_route
from humanity_os.models import (
    ClaimAssessment,
    ClaimNode,
    ClaimRelation,
    KnowledgeRecord,
)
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

    with pytest.raises(sqlite3.IntegrityError, match="active owner or admin"):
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


def test_issued_session_revalidates_membership_on_workspace_switch_and_revocation(tmp_path):
    database = tmp_path / "issued-session-membership-revalidation.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:session-revalidation"
    _add_member(database, principal_id, "editor")

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:session-second', 'session-second', 'Session second',
                   'personal', 'private', ?, '2026-12-18T00:00:00+00:00'
               )""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:session-second', 'workspace:session-second', ?,
                   'editor', 'active', '2026-12-18T00:00:00+00:00'
               )""",
            (principal_id,),
        )

    async def workspace_context(request: Request):
        return {"workspace_id": request.state.workspace_id}

    app.add_api_route("/test/session-workspace", workspace_context, methods=["GET"])
    client, _ = _session_client(app, principal_id)

    owner_workspace = client.get(
        "/test/session-workspace",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_workspace.status_code == 200
    assert owner_workspace.json() == {"workspace_id": OWNER_WORKSPACE_ID}

    second_workspace = client.get(
        "/test/session-workspace",
        headers={"X-Humanity-Workspace": "workspace:session-second"},
    )
    assert second_workspace.status_code == 200
    assert second_workspace.json() == {"workspace_id": "workspace:session-second"}

    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = 'revoked'
               WHERE id = 'membership:session-second'"""
        )
    revoked_workspace = client.get(
        "/test/session-workspace",
        headers={"X-Humanity-Workspace": "workspace:session-second"},
    )
    assert revoked_workspace.status_code == 403

    # Revoking one workspace membership must not strand the issued session
    # or prevent it from selecting a different workspace where it remains active.
    owner_after_revocation = client.get(
        "/test/session-workspace",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_after_revocation.status_code == 200
    assert owner_after_revocation.json() == {"workspace_id": OWNER_WORKSPACE_ID}

    # A previously issued session must also lose access immediately when a
    # still-existing membership is suspended, not only when it is revoked.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = 'active'
               WHERE id = 'membership:session-second'"""
        )
    restored_workspace = client.get(
        "/test/session-workspace",        headers={"X-Humanity-Workspace": "workspace:session-second"},
    )
    assert restored_workspace.status_code == 200

    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = 'suspended'
               WHERE id = 'membership:session-second'"""
        )
    suspended_membership = client.get(
        "/test/session-workspace",
        headers={"X-Humanity-Workspace": "workspace:session-second"},
    )
    assert suspended_membership.status_code == 403

    owner_after_membership_suspension = client.get(
        "/test/session-workspace",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_after_membership_suspension.status_code == 200
    assert owner_after_membership_suspension.json() == {
        "workspace_id": OWNER_WORKSPACE_ID
    }

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (principal_id,),
        )
    suspended_principal = client.get(
        "/test/session-workspace",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert suspended_principal.status_code in {401, 403}


def test_registered_api_routes_do_not_fallback_to_owner_identity(tmp_path):
    app = create_app(str(tmp_path / "route-source-inspection.sqlite3"))
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith(("/v1/", "/auth/")):
            continue
        source = inspect.getsource(route.endpoint)
        assert "request.state.workspace_id or OWNER_WORKSPACE_ID" not in source, path
        assert "request.state.principal_id or OWNER_PRINCIPAL_ID" not in source, path


def test_api_boundary_fails_closed_for_non_owner_until_store_scoping_is_complete(tmp_path):
    database = tmp_path / "api-capabilities.sqlite3"
    app = create_app(str(database))
    _add_member(database, "principal:viewer-api", "viewer")
    _add_member(database, "principal:editor-api", "editor")
    _add_member(database, "principal:reviewer-api", "reviewer")
    _add_member(database, "principal:admin-api", "admin")

    viewer, _ = _session_client(app, "principal:viewer-api")
    assert viewer.get("/v1/knowledge").status_code == 403

    editor, editor_csrf = _session_client(app, "principal:editor-api")
    denied_write = editor.post(
        "/v1/documents",
        json={"filename": "blocked.txt", "content": "must not be stored"},
        headers={"X-CSRF-Token": editor_csrf},
    )
    assert denied_write.status_code == 403
    assert app.state.document_store.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []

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

    # Admin has broad workspace capabilities, but must not bypass the
    # temporary fail-closed personal-private data boundary.
    admin, _ = _session_client(app, "principal:admin-api")
    assert admin.get("/v1/knowledge").status_code == 403
    assert admin.get("/v1/documents").status_code == 403

    owner, _ = _session_client(app, OWNER_PRINCIPAL_ID)
    assert owner.get("/v1/knowledge").status_code == 200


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
        principal_id=OWNER_PRINCIPAL_ID,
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

    assert [item.id for item in store.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == [local_record.id]
    assert [item.id for item in store.list(workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID)] == [isolated_record.id]
    assert store.get(isolated_record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) is None
    assert store.get(local_record.id, workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID) is None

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
        changed, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert store.get(isolated_record.id, workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID).content == "Other workspace"
    assert store.delete(local_record.id, workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID) is False
    assert store.get(local_record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) is not None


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

    assert [item["id"] for item in store.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == [
        local["id"]
    ]
    assert [item["id"] for item in store.list(workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID)] == [
        isolated["id"]
    ]
    assert store.get(
        isolated["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert store.get(
        local["id"], workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert store.search(
        "orchid evidence", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )[0]["document_id"] == local["id"]
    assert store.search(
        "telescope evidence", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    assert store.prepare_context(
        "telescope evidence", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )["passages"] == []

    local_source = store.get_source_chunk(
        local["id"], local["chunks"][0]["id"],
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert local_source is not None
    assert store.verify_source(
        local_source, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert store.get_source_chunk(
        isolated["id"], isolated["chunks"][0]["id"],
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert not store.verify_source(
        local_source, workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID
    )
    assert store.delete(isolated["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID) is False
    assert store.get(
        isolated["id"], workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID
    ) is not None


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
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )] == [local["id"]]
    assert [item["id"] for item in store.list_proposals(
        workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID
    )] == [isolated["id"]]
    assert store.get_proposal(
        isolated["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    with pytest.raises(LookupError, match="not found"):
        store.approve(
            isolated["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    local_memory = store.approve(
        local["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    isolated_memory = store.approve(
        isolated["id"],
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assert store.get_memory(
        isolated_memory["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert [item["id"] for item in store.list_memories(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )] == [local_memory["id"]]
    assert [item["id"] for item in store.list_memories(
        workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID
    )] == [isolated_memory["id"]]
    assert all(
        event["workspace_id"] == OWNER_WORKSPACE_ID
        for event in store.list_events(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    )
    assert all(
        event["workspace_id"] == "workspace:isolated"
        for event in store.list_events(workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID)
    )
    assert store.set_archived(
        isolated_memory["id"], True, workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID
    ) is None
    assert store.get_memory(
        isolated_memory["id"], workspace_id="workspace:isolated",
        principal_id=OWNER_PRINCIPAL_ID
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



def test_document_store_creation_requires_explicit_workspace_scope(tmp_path, monkeypatch):
    from humanity_os.documents import DocumentStore

    store = DocumentStore(tmp_path / "document-create-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("Unscoped document creation must not open SQLite")

    def unexpected_binary_parse(*args, **kwargs):
        raise AssertionError("Unscoped binary creation must be rejected before parsing")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    monkeypatch.setattr("humanity_os.documents.parse_document_isolated", unexpected_binary_parse)

    with pytest.raises(ValueError, match="non-empty workspace scope and actor identity"):
        store.create("unscoped.md", "This content must not be persisted.", workspace_id=None, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="non-empty workspace scope and actor identity"):
        store.create_binary(
            "unscoped.pdf", b"not parsed", "application/pdf", workspace_id=None,
            actor_id=OWNER_PRINCIPAL_ID
        )


def test_memory_proposal_creation_requires_explicit_workspace_before_database_access(tmp_path, monkeypatch):
    from humanity_os.memory import MemoryStore

    store = MemoryStore(tmp_path / "unscoped-memory-proposal.sqlite3")

    def unexpected_database_access():
        raise AssertionError("Unscoped proposal creation must not open SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)

    with pytest.raises(ValueError, match="non-empty workspace scope"):
        store.create_proposal(
            title="Unscoped proposal",
            content="This must not be persisted.",
            rationale="Regression test for explicit-null workspace scope.",
            workspace_id=None,
            actor_id=OWNER_PRINCIPAL_ID,
        )


def test_knowledge_store_creates_require_explicit_workspace_before_database_access(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from humanity_os.models import DecisionRecord, KnowledgeConflict
    from humanity_os.store import KnowledgeStore

    store = KnowledgeStore(tmp_path / "knowledge-store-null-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("Unscoped knowledge writes must not open SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    now = datetime.now(UTC)
    record = KnowledgeRecord.model_construct(
        id="knowledge-test", created_at=now, visibility="workspace"
    )
    conflict = KnowledgeConflict.model_construct(
        id="conflict-test", record_a_id="a", record_b_id="b",
        created_at=now, status="pending_review",
    )
    decision = DecisionRecord.model_construct(id="decision-test", created_at=now)

    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.create(
            record, workspace_id=None, actor_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.create_conflict(
            conflict, workspace_id=None, actor_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.create_decision(
            decision, workspace_id=None, actor_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(TypeError, match="actor_id"):
        store.create_conflict(conflict, workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(TypeError, match="actor_id"):
        store.create_decision(decision, workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.create_conflict(conflict, workspace_id="", actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace and principal scopes"):
        store.create_decision(decision, workspace_id=OWNER_WORKSPACE_ID, actor_id="")


def test_knowledge_store_mutations_require_workspace_before_database_access(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from humanity_os.models import KnowledgeRecord
    from humanity_os.store import KnowledgeStore

    store = KnowledgeStore(tmp_path / "knowledge-store-mutation-null-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("Unscoped knowledge mutations must not open SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    now = datetime.now(UTC)
    record = KnowledgeRecord.model_construct(
        id="knowledge-mutation-test", created_at=now, visibility="workspace"
    )
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.update(
            record,
            workspace_id=None,
            actor_id=OWNER_PRINCIPAL_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.delete("knowledge-mutation-test", workspace_id=None)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.decide_conflict("conflict-mutation-test", "resolved", "reviewed", workspace_id=None)


def test_memory_reads_require_explicit_workspace_and_principal_scope(
    tmp_path, monkeypatch
):
    database = tmp_path / "memory-read-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.memory_store
    _add_owner_workspace(database)

    local = store.create_proposal(
        title="Local memory",
        content="Owner workspace only.",
        rationale="Default read scope regression.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    isolated = store.create_proposal(
        title="Isolated memory",
        content="A different workspace.",
        rationale="Cross-workspace read regression.",
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    local_memory = store.approve(
        local["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    isolated_memory = store.approve(
        isolated["id"], workspace_id="workspace:isolated", actor_id=OWNER_PRINCIPAL_ID
    )

    assert store.get_proposal(
        local["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )["id"] == local["id"]
    assert store.get_proposal(
        isolated["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert [
        item["id"] for item in store.list_proposals(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
        )
    ] == [local["id"]]
    assert [
        item["id"] for item in store.list_proposals_page(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
        )["items"]
    ] == [local["id"]]
    assert store.get_memory(
        local_memory["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )["id"] == local_memory["id"]
    assert store.get_memory(
        isolated_memory["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert [
        item["id"] for item in store.list_memories(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
        )
    ] == [local_memory["id"]]
    assert [
        item["id"] for item in store.list_memories_page(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
        )["items"]
    ] == [local_memory["id"]]
    assert {event["workspace_id"] for event in store.list_events(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )} == {
        OWNER_WORKSPACE_ID
    }
    isolated_events = store.list_events(
        proposal_id=isolated["id"], workspace_id="workspace:isolated",
        principal_id=OWNER_PRINCIPAL_ID
    )
    assert {event["workspace_id"] for event in isolated_events} == {
        "workspace:isolated"
    }

    def unexpected_database_access():
        raise AssertionError("Explicit-null memory reads must not open SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(ValueError, match="non-empty workspace scope"):
        store.get_proposal(local["id"], workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="non-empty workspace scope"):
        store.list_proposals_page(workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="non-empty workspace scope"):
        store.list_proposals(workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="non-empty workspace scope"):
        store.get_memory(local_memory["id"], workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="non-empty workspace scope"):
        store.list_memories_page(workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="non-empty workspace scope"):
        store.list_memories(workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="non-empty workspace scope"):
        store.list_events(workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)


def test_document_store_reads_default_to_owner_workspace_and_reject_null(
    tmp_path, monkeypatch
):
    database = tmp_path / "document-read-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.document_store
    _add_owner_workspace(database)

    local = store.create(
        "local.md",
        "Local orchid evidence belongs to the owner workspace.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    isolated = store.create(
        "isolated.md",
        "Isolated telescope evidence belongs to another workspace.",
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    source_bytes = b"private original file from isolated workspace"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO document_sources(
                   document_id, source_sha256, media_type, parser, parser_version,
                   page_count, source_bytes_base64, source_locators_json, workspace_id
               ) VALUES (?, ?, 'application/pdf', 'test', '1', 1, ?, '[]', ?)""",
            (
                isolated["id"],
                hashlib.sha256(source_bytes).hexdigest(),
                base64.b64encode(source_bytes).decode("ascii"),
                "workspace:isolated",
            ),
        )

    assert [item["id"] for item in store.list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == [local["id"]]
    assert store.get(
        local["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )["id"] == local["id"]
    assert store.get(
        isolated["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert store.search("orchid evidence", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)[0]["document_id"] == local["id"]
    assert store.search("telescope evidence", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.prepare_context("telescope evidence", workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)["passages"] == []
    with pytest.raises(TypeError):
        store.search("orchid evidence")
    with pytest.raises(TypeError):
        store.search("orchid evidence", workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(TypeError):
        store.search("orchid evidence", principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(TypeError):
        store.prepare_context("orchid evidence")
    with pytest.raises(TypeError):
        store.prepare_context("orchid evidence", workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(TypeError):
        store.prepare_context("orchid evidence", principal_id=OWNER_PRINCIPAL_ID)
    local_chunk = local["chunks"][0]
    with pytest.raises(TypeError):
        store.get_source_chunk(local["id"], local_chunk["id"])
    with pytest.raises(TypeError):
        store.get_source_chunk(
            local["id"], local_chunk["id"], workspace_id=OWNER_WORKSPACE_ID
        )
    with pytest.raises(TypeError):
        store.get_source_chunk(
            local["id"], local_chunk["id"], principal_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(TypeError):
        store.verify_source({"document_id": local["id"], "chunk_id": local_chunk["id"]})
    with pytest.raises(TypeError):
        store.verify_source(
            {"document_id": local["id"], "chunk_id": local_chunk["id"]},
            workspace_id=OWNER_WORKSPACE_ID,
        )
    with pytest.raises(TypeError):
        store.verify_source(
            {"document_id": local["id"], "chunk_id": local_chunk["id"]},
            principal_id=OWNER_PRINCIPAL_ID,
        )
    source = store.get_source_chunk(
        local["id"], local_chunk["id"],
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert source is not None
    assert store.verify_source(
        source, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert store.get_source_file(
        isolated["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) is None
    assert store.delete(isolated["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID) is False

    def unexpected_database_access():
        raise AssertionError("Explicit-null document reads must not open SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.get(
            local["id"], workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.get_source_file(local["id"], workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.prepare_context("orchid evidence", workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.get_source_chunk(
            local["id"], local_chunk["id"], workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.verify_source(
            source, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.list(workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.search("orchid evidence", workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.delete(local["id"], workspace_id=None, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(TypeError):
        store.delete(local["id"])
    with pytest.raises(TypeError):
        store.delete(local["id"], workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(TypeError):
        store.delete(local["id"], actor_id=OWNER_PRINCIPAL_ID)


def test_auth_audit_events_are_workspace_scoped_and_reject_null(
    tmp_path, monkeypatch
):
    app = create_app(str(tmp_path / "audit-read-scope.sqlite3"))
    store = app.state.auth_store
    with sqlite3.connect(store.database_path) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:audit-isolated', 'audit-isolated', 'Audit isolated',
                   'personal', 'private', ?, '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:audit-isolated', 'workspace:audit-isolated', ?,
                   'owner', 'active', '2026-12-06T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
    store.record_audit_event(
        "owner_only",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )
    store.record_audit_event(
        "other_workspace_only",
        workspace_id="workspace:audit-isolated",
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human"
    )

    assert [event["event_type"] for event in store.list_audit_events(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == [
        "owner_only"
    ]
    assert [
        event["event_type"]
        for event in store.list_audit_events(
            workspace_id="workspace:audit-isolated", principal_id=OWNER_PRINCIPAL_ID
        )
    ] == ["other_workspace_only"]

    def unexpected_database_access():
        raise AssertionError("Explicit-null audit reads must not access SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.list_audit_events(workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.record_audit_event(
            "invalid_scope",
            workspace_id=None,
            actor_id=OWNER_PRINCIPAL_ID,
            actor_kind="human",
        )


def test_legacy_auth_audit_rows_are_migrated_into_owner_workspace(tmp_path):
    database = tmp_path / "legacy-audit.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE auth_audit_events (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   occurred_at TEXT NOT NULL,
                   event_type TEXT NOT NULL,
                   subject TEXT
               )"""
        )
        connection.execute(
            """INSERT INTO auth_audit_events(occurred_at, event_type, subject)
               VALUES ('2026-12-01T00:00:00+00:00', 'legacy_event', 'owner')"""
        )

    store = create_app(str(database)).state.auth_store
    events = store.list_audit_events(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert [event["event_type"] for event in events] == ["legacy_event"]
    assert events[0]["subject"] == "owner"


def test_workspace_role_and_status_acceptance_matrix(tmp_path):
    database = tmp_path / "workspace-role-status-matrix.sqlite3"
    create_app(str(database))
    roles = ("owner", "admin", "editor", "reviewer", "viewer")
    expected = {
        "owner": {
            "workspace:read", "workspace:manage", "members:manage",
            "resources:read", "resources:create", "resources:update",
            "resources:delete", "agents:invoke", "memory:approve",
            "conflicts:resolve", "claims:assess", "evidence:review",
        },
        "admin": {
            "workspace:read", "workspace:manage", "members:manage",
            "resources:read", "resources:create", "resources:update",
            "resources:delete", "agents:invoke", "memory:approve",
            "conflicts:resolve", "claims:assess", "evidence:review",
        },
        "editor": {
            "workspace:read", "resources:read", "resources:create",
            "resources:update", "agents:invoke",
        },
        "reviewer": {"workspace:read", "resources:read"},
        "viewer": {"workspace:read", "resources:read"},
    }
    capabilities = (
        "workspace:read", "workspace:manage", "members:manage",
        "resources:read", "resources:create", "resources:update",
        "resources:delete", "agents:invoke", "memory:approve",
        "conflicts:resolve", "claims:assess", "evidence:review",
    )

    with sqlite3.connect(database) as connection:
        for role in roles:
            principal_id = f"principal:matrix:{role}"
            connection.execute(
                """INSERT INTO principals(id, kind, display_name, status, created_at)
                   VALUES (?, 'human', ?, 'active', '2026-12-17T00:00:00+00:00')""",
                (principal_id, principal_id),
            )
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (?, ?, ?, ?, 'active', '2026-12-17T00:00:00+00:00')""",
                (f"membership:matrix:{role}", OWNER_WORKSPACE_ID, principal_id, role),
            )
        invalid_status_principals = []
        for role in roles:
            for suffix, principal_status, membership_status in (
                ("suspended-principal", "suspended", "active"),
                ("suspended-membership", "active", "suspended"),
                ("revoked-membership", "active", "revoked"),
            ):
                principal_id = f"principal:matrix:{role}:{suffix}"
                invalid_status_principals.append(principal_id)
                connection.execute(
                    """INSERT INTO principals(id, kind, display_name, status, created_at)
                       VALUES (?, 'human', ?, ?, '2026-12-17T00:00:00+00:00')""",
                    (principal_id, principal_id, principal_status),
                )
                connection.execute(
                    """INSERT INTO workspace_memberships(
                           id, workspace_id, principal_id, role, status, created_at
                       ) VALUES (?, ?, ?, ?, ?, '2026-12-17T00:00:00+00:00')""",
                    (
                        f"membership:{principal_id}",
                        OWNER_WORKSPACE_ID,
                        principal_id,
                        role,
                        membership_status,
                    ),
                )
        for unsupported_status in ("inactive", "revoked"):
            with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
                connection.execute(
                    """INSERT INTO principals(id, kind, display_name, status, created_at)
                       VALUES (?, 'human', ?, ?, '2026-12-17T00:00:00+00:00')""",
                    (
                        f"principal:matrix:unsupported:{unsupported_status}",
                        unsupported_status,
                        unsupported_status,
                    ),
                )

    authorizer = WorkspaceAuthorizer(database)
    for role in roles:
        principal_id = f"principal:matrix:{role}"
        for capability in capabilities:
            if capability in expected[role]:
                assert authorizer.require_capability(
                    principal_id, OWNER_WORKSPACE_ID, capability
                ).role == role
            else:
                with pytest.raises(WorkspaceAccessDenied):
                    authorizer.require_capability(
                        principal_id, OWNER_WORKSPACE_ID, capability
                    )

    reviewer_id = "principal:matrix:reviewer"
    grant_id = authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        reviewer_id,
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )
    assert authorizer.require_capability(
        reviewer_id, OWNER_WORKSPACE_ID, "memory:approve"
    ).role == "reviewer"
    with pytest.raises(WorkspaceAccessDenied):
        authorizer.require_capability(
            reviewer_id, OWNER_WORKSPACE_ID, "conflicts:resolve"
        )
    authorizer.revoke_capability(grant_id, OWNER_PRINCIPAL_ID)
    with pytest.raises(WorkspaceAccessDenied):
        authorizer.require_capability(
            reviewer_id, OWNER_WORKSPACE_ID, "memory:approve"
        )

    for principal_id in invalid_status_principals:
        with pytest.raises(WorkspaceAccessDenied):
            authorizer.resolve_workspace(principal_id, OWNER_WORKSPACE_ID)
        with pytest.raises(WorkspaceAccessDenied):
            authorizer.require_capability(
                principal_id, OWNER_WORKSPACE_ID, "workspace:read"
            )

def test_every_registered_workspace_api_method_has_an_explicit_capability(tmp_path):
    app = create_app(str(tmp_path / "route-capabilities.sqlite3"))
    allowed = {
        "workspace:manage",
        "memory:approve",
        "resources:update",
        "conflicts:resolve",
        "claims:assess",
        "evidence:review",
        "agents:invoke",
        "resources:read",
        "resources:create",
        "resources:delete",
    }
    registered = {
        (route.path, method)
        for route in app.routes
        if getattr(route, "path", "").startswith("/v1/")
        for method in (getattr(route, "methods", None) or set())
    }
    assert registered
    for path, method in sorted(registered):
        capability = workspace_capability_for_route(path, method)
        assert capability in allowed, f"Unclassified workspace route: {method} {path}"

    assert workspace_capability_for_route(
        "/v1/memory/proposals/{proposal_id}/approve", "POST"
    ) == "memory:approve"
    assert workspace_capability_for_route(
        "/v1/claims/{claim_id}/assessments", "POST"
    ) == "claims:assess"
    assert workspace_capability_for_route(
        "/v1/evidence-assessments", "POST"
    ) == "evidence:review"
    assert workspace_capability_for_route("/v1/knowledge/{record_id}", "DELETE") == (
        "resources:delete"
    )


def test_every_registered_workspace_route_fails_closed_for_non_owner_without_side_effects(
    tmp_path,
):
    database = tmp_path / "all-route-denials.sqlite3"
    app = create_app(str(database))
    _add_member(database, "principal:route-matrix-viewer", "viewer")
    client, csrf = _session_client(app, "principal:route-matrix-viewer")

    routes = sorted(
        {
            (route.path, method)
            for route in app.routes
            if getattr(route, "path", "").startswith("/v1/")
            for method in (getattr(route, "methods", None) or set())
        }
    )
    assert routes

    def business_state():
        with sqlite3.connect(database) as connection:
            tables = connection.execute(
                """SELECT name FROM sqlite_master
                   WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                     AND lower(name) NOT LIKE '%session%'"""
            ).fetchall()
            return {
                name: connection.execute(
                    f'SELECT * FROM "{name}" ORDER BY rowid'
                ).fetchall()
                for (name,) in tables
            }

    before = business_state()
    for route_path, method in routes:
        concrete_path = re.sub(r"\{[^{}]+\}", "route-matrix-id", route_path)
        response = client.request(
            method,
            concrete_path,
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 403, (
            f"Non-owner must be denied before endpoint execution: {method} {route_path}; "
            f"received {response.status_code}"
        )
    assert business_state() == before


def test_reviewer_grant_matrix_requires_each_explicit_grant_and_honors_revocation(
    tmp_path,
):
    database = tmp_path / "reviewer-grant-matrix.sqlite3"
    create_app(str(database))
    _add_member(database, "principal:matrix-reviewer", "reviewer")
    authorizer = WorkspaceAuthorizer(database)
    review_capabilities = (
        "memory:approve",
        "conflicts:resolve",
        "claims:assess",
        "evidence:review",
    )

    for capability in review_capabilities:
        with pytest.raises(WorkspaceAccessDenied):
            authorizer.require_capability(
                "principal:matrix-reviewer", OWNER_WORKSPACE_ID, capability
            )

        grant_id = authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            "principal:matrix-reviewer",
            capability,
            OWNER_PRINCIPAL_ID,
        )
        assert authorizer.require_capability(
            "principal:matrix-reviewer", OWNER_WORKSPACE_ID, capability
        ).role == "reviewer"

        authorizer.revoke_capability(grant_id, OWNER_PRINCIPAL_ID)
        with pytest.raises(WorkspaceAccessDenied):
            authorizer.require_capability(
                "principal:matrix-reviewer", OWNER_WORKSPACE_ID, capability
            )



def test_claim_graph_rejects_cross_workspace_parent_ids_without_side_effects(tmp_path):
    database = tmp_path / "claim-edge-workspace-scope.sqlite3"
    app = create_app(str(database))
    _add_owner_workspace(database)

    local_record = KnowledgeRecord(
        kind="claim", title="Local source", content="Belongs to the local workspace."
    )
    foreign_record = KnowledgeRecord(
        kind="claim", title="Foreign source", content="Belongs to another workspace."
    )
    app.state.knowledge_store.create(
        local_record, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    app.state.knowledge_store.create(
        foreign_record, workspace_id="workspace:isolated", actor_id=OWNER_PRINCIPAL_ID
    )

    local_claim = ClaimNode(
        knowledge_id=local_record.id,
        statement="A local claim.",
        actor="owner",
    )
    foreign_claim = ClaimNode(
        knowledge_id=foreign_record.id,
        statement="A claim in another workspace.",
        actor="owner",
    )
    graph = app.state.claim_graph_store
    graph.create_claim(
        local_claim, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
    )
    graph.create_claim(
        foreign_claim, workspace_id="workspace:isolated", actor_id=OWNER_PRINCIPAL_ID
    )

    rejected_claim = ClaimNode(
        knowledge_id=foreign_record.id,
        statement="Must not attach a foreign parent.",
        actor="owner",
    )
    # The store's explicit scope check should reject this before issuing SQL.
    with pytest.raises(ValueError, match="Claim source must belong"):
        graph.create_claim(
            rejected_claim, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    # Exercise the database trigger independently as defense in depth. This
    # simulates a future or legacy writer that bypasses the store-level guard.
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        with pytest.raises(
            sqlite3.IntegrityError, match="cross-workspace relationship denied"
        ):
            connection.execute(
                """INSERT INTO claims(id, knowledge_id, created_at, payload, workspace_id)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    rejected_claim.id,
                    rejected_claim.knowledge_id,
                    rejected_claim.created_at.isoformat(),
                    rejected_claim.model_dump_json(),
                    OWNER_WORKSPACE_ID,
                ),
            )

    rejected_relation = ClaimRelation(
        source_claim_id=local_claim.id,
        target_claim_id=foreign_claim.id,
        relation="supports",
        rationale="Must not connect claims across workspaces.",
        actor="owner",
    )
    with pytest.raises(
        ValueError,
        match="Claim relation endpoints must belong to the selected workspace",
    ):
        graph.create_relation(
            rejected_relation, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    rejected_assessment = ClaimAssessment(
        claim_id=foreign_claim.id,
        classification="hypothesis",
        rationale="Must not assess a claim from another workspace.",
        actor="owner",
    )
    with pytest.raises(
        ValueError, match="Claim assessment parent is unavailable in the selected workspace"
    ):
        app.state.claim_assessment_store.create(
            rejected_assessment, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM claims WHERE id = ?", (rejected_claim.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_relations WHERE id = ?", (rejected_relation.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM claim_assessments WHERE id = ?", (rejected_assessment.id,)
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT COUNT(*) FROM resource_authorship
               WHERE resource_id IN (?, ?, ?)""",
            (rejected_claim.id, rejected_relation.id, rejected_assessment.id),
        ).fetchone()[0] == 0

    assert graph.get_claim(
        local_claim.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == local_claim
    assert graph.get_claim(
        foreign_claim.id,
        workspace_id="workspace:isolated",
        principal_id=OWNER_PRINCIPAL_ID,
    ) == foreign_claim


def test_privileged_route_capabilities_are_method_specific():
    from humanity_os.app import workspace_capability_for_route

    assert workspace_capability_for_route(
        "/v1/memory/proposals/{proposal_id}/approve", "POST"
    ) == "memory:approve"
    assert workspace_capability_for_route(
        "/v1/memory/proposals/{proposal_id}/approve", "GET"
    ) is None
    assert workspace_capability_for_route(
        "/v1/workspace/export", "GET"
    ) == "workspace:manage"
    assert workspace_capability_for_route(
        "/v1/workspace/export", "POST"
    ) is None
    assert workspace_capability_for_route("/auth/events", "GET") == "workspace:manage"
    assert workspace_capability_for_route("/auth/events", "POST") is None


def test_memory_routes_hide_foreign_workspace_items_and_lifecycle_events(tmp_path):
    database = tmp_path / "foreign-memory-parent.sqlite3"
    app = create_app(str(database))
    memory = app.state.memory_store
    proposal = memory.create_proposal(
        title="Workspace-isolated memory",
        content="This memory belongs only to the owner workspace.",
        rationale="Regression fixture for foreign-workspace lifecycle access.",
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    item = memory.approve(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    client, csrf = _session_client(app, OWNER_PRINCIPAL_ID)

    selected_workspace = "workspace:memory-isolation-second"
    created_at = "2026-12-19T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                selected_workspace,
                "memory-isolation-second",
                "Memory isolation second",
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{selected_workspace}",
                selected_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    headers = {
        "X-Humanity-Workspace": selected_workspace,
        "X-CSRF-Token": csrf,
    }
    assert client.get(
        f"/v1/memories/{item['id']}", headers=headers
    ).status_code == 404

    assert client.post(
        f"/v1/memories/{item['id']}/archive", headers=headers
    ).status_code == 404
    assert client.post(
        f"/v1/memories/{item['id']}/restore", headers=headers
    ).status_code == 404

    foreign_proposal_events = client.get(
        "/v1/memory/events",
        params={"proposal_id": proposal["id"]},
        headers=headers,
    )
    foreign_memory_events = client.get(
        "/v1/memory/events",
        params={"memory_id": item["id"]},
        headers=headers,
    )
    assert foreign_proposal_events.status_code == 200
    assert foreign_proposal_events.json() == {"items": []}
    assert foreign_memory_events.status_code == 200
    assert foreign_memory_events.json() == {"items": []}

    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM memory_items WHERE id = ?",
            (item["id"],),
        ).fetchone()
        assert status == ("active",)
        assert connection.execute(
            "SELECT COUNT(*) FROM memory_events WHERE proposal_id = ? OR memory_id = ?",
            (proposal["id"], item["id"]),
        ).fetchone()[0] == 2



def test_agent_run_routes_hide_foreign_workspace_runs_and_events(tmp_path):
    database = tmp_path / "foreign-agent-run-parent.sqlite3"
    app = create_app(str(database))
    runtime_store = app.state.agent_runtime.store
    run_id = runtime_store.start_run(
        "researcher",
        "documents.search",
        "f" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    runtime_store.finish_run(
        run_id,
        result_digest="e" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
    )

    client, _ = _session_client(app, OWNER_PRINCIPAL_ID)
    selected_workspace = "workspace:agent-isolation-second"
    created_at = "2026-12-19T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                selected_workspace,
                "agent-isolation-second",
                "Agent isolation second",
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{selected_workspace}",
                selected_workspace,
                OWNER_PRINCIPAL_ID,
                created_at,
            ),
        )

    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    owner_runs = client.get("/v1/agents/runs", headers=owner_headers)
    owner_events = client.get(
        "/v1/agents/events",
        params={"run_id": run_id},
        headers=owner_headers,
    )
    assert owner_runs.status_code == 200
    assert [item["id"] for item in owner_runs.json()["items"]] == [run_id]
    assert owner_events.status_code == 200
    assert [item["event_type"] for item in owner_events.json()["items"]] == [
        "tool_invocation_started",
        "tool_invocation_completed",
    ]

    foreign_headers = {"X-Humanity-Workspace": selected_workspace}
    foreign_runs = client.get("/v1/agents/runs", headers=foreign_headers)
    foreign_run_events = client.get(
        "/v1/agents/events",
        params={"run_id": run_id},
        headers=foreign_headers,
    )
    foreign_workspace_events = client.get(
        "/v1/agents/events",
        headers=foreign_headers,
    )
    assert foreign_runs.status_code == 200
    assert foreign_runs.json() == {"items": []}
    assert foreign_run_events.status_code == 200
    assert foreign_run_events.json() == {"items": []}
    assert foreign_workspace_events.status_code == 200
    assert foreign_workspace_events.json() == {"items": []}

    with sqlite3.connect(database) as connection:
        run = connection.execute(
            "SELECT status, result_digest FROM agent_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        assert run == ("completed", "e" * 64)
        assert connection.execute(
            "SELECT COUNT(*) FROM agent_events WHERE run_id = ?",
            (run_id,),
        ).fetchone()[0] == 2


def test_knowledge_private_access_fails_closed_without_principal(tmp_path):
    database = tmp_path / "knowledge-private-null-principal.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    record = KnowledgeRecord(
        kind="observation",
        title="Private author-only record",
        content="A missing principal must not become an owner bypass.",
    )
    store.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert store.get(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    ) is None
    assert store.list(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    ) == []
    assert store.list_revisions(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    ) == []
    assert store.update(
        record.model_copy(update={"content": "Must not be changed"}),
        actor="owner",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=None,
    ) is None
    assert store.delete(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    ) is False

    assert store.get(
        record.id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is not None
    assert [
        item.revision
        for item in store.list_revisions(
            record.id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    ] == [1]


def test_knowledge_pagination_cursor_is_bound_to_workspace_principal_and_query(tmp_path):
    app = create_app(str(tmp_path / "knowledge-cursor-scope.sqlite3"))
    store = app.state.knowledge_store
    record = KnowledgeRecord(
        kind="observation",
        title="Cursor scope record",
        content="Needle content for cursor scope validation.",
        visibility="shared",
    )
    store.create(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    cursor = store.encode_cursor(
        record,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
        query="needle",
    )

    assert store.decode_cursor(
        cursor,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
        query="needle",
    ) == (record.created_at.isoformat(), record.id)

    mismatched_contexts = (
        {
            "workspace_id": "workspace:another-tenant",
            "principal_id": OWNER_PRINCIPAL_ID,
            "query": "needle",
        },
        {
            "workspace_id": OWNER_WORKSPACE_ID,
            "principal_id": "principal:another-human",
            "query": "needle",
        },
        {
            "workspace_id": OWNER_WORKSPACE_ID,
            "principal_id": OWNER_PRINCIPAL_ID,
            "query": "different query",
        },
    )
    for context in mismatched_contexts:
        with pytest.raises(ValueError, match="Invalid pagination cursor or scope"):
            store.list(limit=1, cursor=cursor, **context)

    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.encode_cursor(
            record,
            workspace_id=None,
            principal_id=OWNER_PRINCIPAL_ID,
            query="needle",
        )




def test_inactive_principal_is_distinct_and_cannot_resolve_workspace(tmp_path):
    database = tmp_path / "inactive-principal.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:inactive"
    _add_member(database, principal_id, "editor")
    authorizer = WorkspaceAuthorizer(database)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE principal_lifecycle
               SET status = 'inactive', updated_at = '2026-12-19T00:00:00+00:00'
               WHERE principal_id = ?""",
            (principal_id,),
        )

    with pytest.raises(WorkspaceAccessDenied, match="missing or inactive"):
        authorizer.resolve_workspace(principal_id, OWNER_WORKSPACE_ID)
    with pytest.raises(PermissionError, match="active principal"):
        app.state.auth_store.create_session(principal_id)


def test_inactive_transition_revokes_all_existing_sessions_permanently(tmp_path):
    database = tmp_path / "inactive-session-revocation.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:inactive-session"
    _add_member(database, principal_id, "editor")
    token, _ = app.state.auth_store.create_session(principal_id)
    assert app.state.auth_store.validate_session(token)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE principal_lifecycle
               SET status = 'inactive', updated_at = '2026-12-19T00:00:00+00:00'
               WHERE principal_id = ?""",
            (principal_id,),
        )
        remaining = connection.execute(
            "SELECT COUNT(*) FROM auth_sessions WHERE principal_id = ?",
            (principal_id,),
        ).fetchone()[0]
        assert remaining == 0
        connection.execute(
            """UPDATE principal_lifecycle SET status = 'active',
               updated_at = '2026-12-19T00:01:00+00:00' WHERE principal_id = ?""",
            (principal_id,),
        )

    assert not app.state.auth_store.validate_session(token)
    authorizer = WorkspaceAuthorizer(database)
    assert authorizer.resolve_workspace(principal_id, OWNER_WORKSPACE_ID).role == "editor"
