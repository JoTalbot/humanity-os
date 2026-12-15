import sqlite3

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.models import (
    ClaimAssessment,
    ClaimNode,
    ClaimRelation,
    KnowledgeRecord,
    KnowledgeSource,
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


def test_nested_resource_routes_hide_foreign_workspace_parent_and_known_children(tmp_path):
    database = tmp_path / "nested-route-workspace.sqlite3"
    app = create_app(
        str(database),
        allow_unauthenticated_local=True,
    )
    _add_owner_workspace(database, "workspace:isolated")

    knowledge = KnowledgeRecord(
        kind="observation",
        title="Foreign parent",
        content="Private content in another workspace.",
    )
    app.state.knowledge_store.create(
        knowledge,
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    document = app.state.document_store.create(
        "foreign.md",
        "A document whose parent and chunk belong to another workspace.",
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    known_chunk_id = document["chunks"][0]["id"]

    client = TestClient(app, client=("127.0.0.1", 50000))

    # The resource IDs and child chunk ID are known, but the request is scoped
    # to the local owner workspace. Neither parent metadata nor nested history
    # or source access may reveal the foreign resource.
    assert client.get(f"/v1/knowledge/{knowledge.id}").status_code == 404
    assert client.get(
        f"/v1/knowledge/{knowledge.id}/revisions"
    ).status_code == 404
    assert client.get(f"/v1/documents/{document['id']}").status_code == 404
    assert client.get(
        f"/v1/documents/{document['id']}/source"
    ).status_code == 404

    # A child identifier must not become an alternate path around its parent.
    assert app.state.document_store.get_source_chunk(
        document["id"],
        known_chunk_id,
        workspace_id=OWNER_WORKSPACE_ID,
    ) is None



def test_nested_claim_routes_hide_foreign_parent_and_known_assessment_and_relation_ids(tmp_path):
    database = tmp_path / "nested-claim-route-workspace.sqlite3"
    app = create_app(
        str(database),
        allow_unauthenticated_local=True,
    )
    _add_owner_workspace(database, "workspace:isolated")

    knowledge = KnowledgeRecord(
        kind="claim",
        title="Foreign claim source",
        content="A claim source in another workspace.",
    )
    app.state.knowledge_store.create(
        knowledge,
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    source_claim = ClaimNode(
        knowledge_id=knowledge.id,
        statement="A foreign-workspace proposition.",
        actor="system",
    )
    target_claim = ClaimNode(
        knowledge_id=knowledge.id,
        statement="A second foreign-workspace proposition.",
        actor="system",
    )
    app.state.claim_graph_store.create_claim(
        source_claim,
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    app.state.claim_graph_store.create_claim(
        target_claim,
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assessment = ClaimAssessment(
        claim_id=source_claim.id,
        classification="hypothesis",
        rationale="A known assessment belonging to the foreign claim.",
        actor="system",
    )
    app.state.claim_assessment_store.create(
        assessment,
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    relation = ClaimRelation(
        source_claim_id=source_claim.id,
        target_claim_id=target_claim.id,
        relation="supports",
        rationale="A relation between foreign-workspace claims.",
        actor="system",
    )
    app.state.claim_graph_store.create_relation(
        relation,
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )

    client = TestClient(app, client=("127.0.0.1", 50000))

    # Known parent and child identifiers must not bypass workspace scoping.
    assert client.get(f"/v1/claims/{source_claim.id}").status_code == 404
    assert client.get(
        f"/v1/claims/{source_claim.id}/assessments"
    ).status_code == 404
    assert client.post(
        f"/v1/claims/{source_claim.id}/assessments",
        json={"classification": "fact", "rationale": "Must not be appended."},
    ).status_code == 404
    assert client.get(
        f"/v1/claim-relations?claim_id={source_claim.id}"
    ).status_code == 404

    # A denied assessment write must not mutate the foreign claim's history.
    assert [
        item.id
        for item in app.state.claim_assessment_store.list_for_claim(
            source_claim.id,
            workspace_id="workspace:isolated",
        )
    ] == [assessment.id]
    assert [
        item.id
        for item in app.state.claim_graph_store.list_relations(
            claim_id=source_claim.id,
            workspace_id="workspace:isolated",
            principal_id=OWNER_PRINCIPAL_ID,
        )
    ] == [relation.id]



def test_nested_memory_routes_hide_foreign_proposal_memory_and_event_ids(tmp_path):
    database = tmp_path / "nested-memory-route-workspace.sqlite3"
    app = create_app(
        str(database),
        allow_unauthenticated_local=True,
    )
    _add_owner_workspace(database, "workspace:isolated")
    store = app.state.memory_store

    proposal = store.create_proposal(
        title="Foreign workspace memory",
        content="This memory must remain private to its workspace.",
        rationale="A nested-route isolation regression fixture.",
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    memory = store.approve(
        proposal["id"],
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    initial_proposal_events = store.list_events(
        proposal_id=proposal["id"],
        workspace_id="workspace:isolated",
    )
    initial_memory_events = store.list_events(
        memory_id=memory["id"],
        workspace_id="workspace:isolated",
    )
    assert initial_proposal_events
    assert initial_memory_events

    client = TestClient(app, client=("127.0.0.1", 50000))

    # Known foreign parent and child IDs must not bypass workspace scoping.
    assert client.get(
        f"/v1/memory/proposals/{proposal['id']}"
    ).status_code == 404
    assert client.post(
        f"/v1/memory/proposals/{proposal['id']}/approve"
    ).status_code == 404
    assert client.post(
        f"/v1/memory/proposals/{proposal['id']}/reject"
    ).status_code == 404
    assert client.get(f"/v1/memories/{memory['id']}").status_code == 404
    assert client.post(
        f"/v1/memories/{memory['id']}/archive"
    ).status_code == 404
    assert client.post(
        f"/v1/memories/{memory['id']}/restore"
    ).status_code == 404

    assert client.get(
        f"/v1/memory/events?proposal_id={proposal['id']}"
    ).json()["items"] == []
    assert client.get(
        f"/v1/memory/events?memory_id={memory['id']}"
    ).json()["items"] == []

    # Denied mutations must leave the foreign proposal, memory and event log intact.
    assert store.get_proposal(
        proposal["id"], workspace_id="workspace:isolated"
    )["status"] == "approved"
    assert store.get_memory(
        memory["id"], workspace_id="workspace:isolated"
    )["status"] == "active"
    assert store.list_events(
        proposal_id=proposal["id"],
        workspace_id="workspace:isolated",
    ) == initial_proposal_events
    assert store.list_events(
        memory_id=memory["id"],
        workspace_id="workspace:isolated",
    ) == initial_memory_events



def test_agent_run_and_events_routes_hide_foreign_workspace_run_and_known_event_ids(tmp_path):
    database = tmp_path / "nested-agent-route-workspace.sqlite3"
    api_token = "a" * 43
    app = create_app(
        str(database),
        api_token=api_token,
        allow_unauthenticated_local=True,
    )
    _add_owner_workspace(database, "workspace:isolated")

    # Create a completed run and its event history in the foreign workspace.
    result = app.state.agent_runtime.invoke(
        "researcher",
        "documents.search",
        {"query": "foreign workspace agent fixture", "limit": 1},
        workspace_id="workspace:isolated",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert result["run_id"]
    foreign_run_id = result["run_id"]
    foreign_runs = app.state.agent_runtime.store.list_runs(
        workspace_id="workspace:isolated"
    )
    foreign_events = app.state.agent_runtime.store.list_events(
        run_id=foreign_run_id,
        workspace_id="workspace:isolated",
    )
    assert [run["id"] for run in foreign_runs] == [foreign_run_id]
    assert foreign_events
    known_event_ids = {event["id"] for event in foreign_events}

    client = TestClient(app, client=("127.0.0.1", 50000))
    headers = {"Authorization": f"Bearer {api_token}"}

    # The owner-scoped API must not reveal the foreign run or its event history.
    assert client.get("/v1/agents/runs", headers=headers).json()["items"] == []
    assert client.get(
        f"/v1/agents/events?run_id={foreign_run_id}", headers=headers
    ).json()["items"] == []
    visible_event_ids = {
        event["id"]
        for event in client.get("/v1/agents/events", headers=headers).json()["items"]
    }
    assert known_event_ids.isdisjoint(visible_event_ids)

    # The foreign run and append-only event history remain intact after denied reads.
    assert app.state.agent_runtime.store.list_runs(
        workspace_id="workspace:isolated"
    ) == foreign_runs
    assert app.state.agent_runtime.store.list_events(
        run_id=foreign_run_id,
        workspace_id="workspace:isolated",
    ) == foreign_events


def test_evidence_assessment_routes_hide_foreign_knowledge_and_assessment_ids(tmp_path):
    database = tmp_path / "nested-evidence-assessment-route-workspace.sqlite3"
    app = create_app(
        str(database),
        allow_unauthenticated_local=True,
    )
    _add_owner_workspace(database, "workspace:isolated")

    knowledge = KnowledgeRecord(
        kind="claim",
        title="Foreign evidence assessment parent",
        content="Evidence assessments must remain within their workspace.",
        sources=[
            KnowledgeSource(
                id="foreign-source",
                uri="https://foreign.example.org/evidence",
                source_type="primary",
            )
        ],
    )
    app.state.knowledge_store.create(
        knowledge,
        workspace_id="workspace:isolated",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    initial_assessments = app.state.evidence_assessment_store.list_for_knowledge(
        knowledge.id,
        workspace_id="workspace:isolated",
    )
    assert initial_assessments == []

    client = TestClient(app, client=("127.0.0.1", 50000))
    payload = {
        "knowledge_id": knowledge.id,
        "source_id": "foreign-source",
        "stance": "supports",
        "status": "assessed",
        "method": "manual",
        "notes": "This write must be denied outside the parent workspace.",
    }

    # A known foreign parent ID cannot be used to read its assessment history
    # or append a new assessment through the owner-scoped API.
    assert client.get(
        "/v1/evidence-assessments",
        params={"knowledge_id": knowledge.id},
    ).status_code == 404
    assert client.post("/v1/evidence-assessments", json=payload).status_code == 404

    # The denied routes must neither disclose nor append foreign assessment rows.
    assert app.state.evidence_assessment_store.list_for_knowledge(
        knowledge.id,
        workspace_id=OWNER_WORKSPACE_ID,
    ) == []
    assert app.state.evidence_assessment_store.list_for_knowledge(
        knowledge.id,
        workspace_id="workspace:isolated",
    ) == initial_assessments


def test_agent_audit_routes_reject_requests_without_principal_or_workspace(tmp_path):
    database = tmp_path / "agent-audit-missing-principal.sqlite3"
    app = create_app(
        str(database),
        allow_unauthenticated_local=True,
    )
    result = app.state.agent_runtime.invoke(
        "researcher",
        "documents.search",
        {"query": "owner workspace audit fixture", "limit": 1},
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert result["run_id"]
    assert app.state.agent_runtime.store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID
    )

    client = TestClient(app, client=("127.0.0.1", 50000))
    runs_response = client.get("/v1/agents/runs")
    events_response = client.get("/v1/agents/events")

    assert runs_response.status_code == 401
    assert events_response.status_code == 401
    assert runs_response.json() == {"detail": "Authentication required"}
    assert events_response.json() == {"detail": "Authentication required"}


def test_agent_invoke_rejects_missing_principal_before_tool_execution(tmp_path):
    database = tmp_path / "agent-invoke-missing-principal.sqlite3"
    app = create_app(
        str(database),
        allow_unauthenticated_local=True,
    )
    assert app.state.agent_runtime.store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID
    ) == []

    client = TestClient(app, client=("127.0.0.1", 50000))
    response = client.post(
        "/v1/agents/researcher/invoke",
        json={
            "tool_name": "documents.search",
            "arguments": {"query": "must not run without a principal", "limit": 1},
        },
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required"}
    assert app.state.agent_runtime.store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID
    ) == []
    assert app.state.agent_runtime.store.list_events(
        workspace_id=OWNER_WORKSPACE_ID
    ) == []



def test_decision_and_conflict_routes_reject_missing_principal_before_store_access(tmp_path):
    database = tmp_path / "decision-conflict-missing-principal.sqlite3"
    app = create_app(
        str(database),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    decision_payload = {
        "title": "Unscoped decision",
        "question": "May this request act as the owner?",
        "context": "No principal or workspace is installed.",
        "alternatives": ["deny", "allow"],
        "selected_option": "deny",
        "rationale": "Missing identity must fail closed.",
    }
    conflict_payload = {
        "record_a_id": "missing-record-a",
        "record_b_id": "missing-record-b",
        "reason": "This request must be rejected before record lookup.",
    }
    conflict_decision_payload = {
        "status": "dismissed",
        "resolution_note": "This request must not resolve a conflict.",
    }

    requests = [
        client.post("/v1/decisions", json=decision_payload),
        client.get("/v1/decisions"),
        client.get("/v1/decisions/not-a-real-decision"),
        client.post("/v1/conflicts", json=conflict_payload),
        client.get("/v1/conflicts"),
        client.post(
            "/v1/conflicts/not-a-real-conflict/decision",
            json=conflict_decision_payload,
        ),
    ]

    assert [response.status_code for response in requests] == [401] * 6
    assert all(
        response.json() == {"detail": "Authentication required"}
        for response in requests
    )
    assert app.state.knowledge_store.list_decisions(
        workspace_id=OWNER_WORKSPACE_ID
    ) == []
    assert app.state.knowledge_store.list_conflicts(
        workspace_id=OWNER_WORKSPACE_ID
    ) == []



def test_claim_routes_reject_missing_principal_before_store_access(tmp_path):
    database = tmp_path / "claim-routes-missing-principal.sqlite3"
    app = create_app(
        str(database),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    claim_payload = {
        "knowledge_id": "not-a-real-knowledge-record",
        "statement": "This claim must not be created without a principal.",
    }
    assessment_payload = {
        "classification": "hypothesis",
        "rationale": "This assessment must not be appended.",
    }
    relation_payload = {
        "source_claim_id": "missing-source-claim",
        "target_claim_id": "missing-target-claim",
        "relation": "supports",
        "rationale": "This relation must not be created.",
    }

    responses = [
        client.post("/v1/claims", json=claim_payload),
        client.get("/v1/claims"),
        client.get("/v1/claims/not-a-real-claim"),
        client.post(
            "/v1/claims/not-a-real-claim/assessments",
            json=assessment_payload,
        ),
        client.get("/v1/claims/not-a-real-claim/assessments"),
        client.post("/v1/claim-relations", json=relation_payload),
        client.get("/v1/claim-relations"),
    ]

    assert [response.status_code for response in responses] == [401] * 7
    assert all(
        response.json() == {"detail": "Authentication required"}
        for response in responses
    )
    assert app.state.claim_graph_store.list_claims(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert app.state.claim_graph_store.list_relations(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []



def test_evidence_independence_rejects_missing_principal_before_analysis(
    tmp_path, monkeypatch
):
    app = create_app(str(tmp_path / "evidence-independence-unscoped.sqlite3"))
    client = TestClient(app)

    def unexpected_analysis(*args, **kwargs):
        raise AssertionError("analysis must not run without a scoped principal")

    monkeypatch.setattr(
        app.state.evidence_independence_engine,
        "analyze",
        unexpected_analysis,
    )
    response = client.post(
        "/v1/evidence-independence/analyze",
        json={"knowledge_ids": ["record-a", "record-b"]},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required"}



def test_answer_routes_reject_missing_principal_before_service_access(tmp_path, monkeypatch):
    app = create_app(str(tmp_path / "answer-routes-unscoped.sqlite3"))
    client = TestClient(app)

    def unexpected_call(*args, **kwargs):
        raise AssertionError("answer service must not run without a scoped principal")

    monkeypatch.setattr(app.state.citation_validator, "validate", unexpected_call)
    monkeypatch.setattr(app.state.answer_context_builder, "build", unexpected_call)
    monkeypatch.setattr(app.state.document_answer_service, "answer", unexpected_call)

    responses = [
        client.post(
            "/v1/answers/validate",
            json={
                "answer": "No citations.",
                "manifest_sha256": "0" * 64,
                "sources": [],
            },
        ),
        client.post("/v1/answers/context", json={"query": "private source"}),
        client.post("/v1/answers", json={"query": "private source"}),
    ]

    assert [response.status_code for response in responses] == [401, 401, 401]
    assert all(
        response.json() == {"detail": "Authentication required"}
        for response in responses
    )



def test_document_routes_reject_missing_principal_before_store_access(tmp_path, monkeypatch):
    app = create_app(
        str(tmp_path / "document-routes-unscoped.sqlite3"),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    def unexpected_call(*args, **kwargs):
        raise AssertionError("document service must not run without a scoped principal")

    store = app.state.document_store
    for method in (
        "create",
        "create_binary",
        "list",
        "get",
        "get_source_file",
        "delete",
        "search",
        "prepare_context",
    ):
        monkeypatch.setattr(store, method, unexpected_call)
    monkeypatch.setattr(app.state.document_answer_service, "answer", unexpected_call)

    responses = [
        client.post(
            "/v1/documents",
            json={"filename": "unscoped.txt", "content": "Must not be stored."},
        ),
        client.post(
            "/v1/documents/file?filename=unscoped.txt",
            content=b"Must not be stored.",
            headers={"content-type": "text/plain"},
        ),
        client.get("/v1/documents"),
        client.get("/v1/documents/known-document-id"),
        client.get("/v1/documents/known-document-id/source"),
        client.delete("/v1/documents/known-document-id"),
        client.post("/v1/documents/search", json={"query": "private"}),
        client.post("/v1/documents/context", json={"query": "private"}),
        client.post("/v1/documents/answer", json={"query": "private source"}),
    ]

    assert [response.status_code for response in responses] == [401] * 9
    assert all(
        response.json() == {"detail": "Authentication required"}
        for response in responses
    )


def test_auth_audit_and_memory_proposal_routes_reject_missing_principal_before_store_access(
    tmp_path, monkeypatch
):
    app = create_app(
        str(tmp_path / "auth-memory-routes-unscoped.sqlite3"),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    def unexpected_call(*args, **kwargs):
        raise AssertionError("route storage must not run without a scoped principal")

    monkeypatch.setattr(app.state.auth_store, "list_audit_events", unexpected_call)
    monkeypatch.setattr(app.state.memory_store, "create_proposal", unexpected_call)

    audit_response = client.get("/auth/events")
    proposal_response = client.post(
        "/v1/memory/proposals",
        json={
            "title": "Unscoped proposal",
            "content": "Must not be stored.",
            "rationale": "Regression coverage for missing request identity.",
        },
    )

    assert audit_response.status_code == 401
    assert audit_response.json() == {"detail": "Authentication required"}
    assert proposal_response.status_code == 401
    assert proposal_response.json() == {"detail": "Authentication required"}


def test_memory_routes_reject_missing_principal_before_store_access(tmp_path, monkeypatch):
    app = create_app(
        str(tmp_path / "memory-routes-unscoped.sqlite3"),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    def unexpected_call(*args, **kwargs):
        raise AssertionError("memory storage must not run without a scoped principal")

    memory_store = app.state.memory_store
    for method_name in (
        "list_proposals_page", "get_proposal", "approve", "reject",
        "list_memories_page", "get_memory", "set_archived", "list_events",
    ):
        monkeypatch.setattr(memory_store, method_name, unexpected_call)

    responses = [
        client.get("/v1/memory/proposals"),
        client.get("/v1/memory/proposals/proposal:known"),
        client.post("/v1/memory/proposals/proposal:known/approve"),
        client.post("/v1/memory/proposals/proposal:known/reject"),
        client.get("/v1/memories"),
        client.get("/v1/memories/memory:known"),
        client.post("/v1/memories/memory:known/archive"),
        client.post("/v1/memories/memory:known/restore"),
        client.get("/v1/memory/events"),
    ]
    assert [response.status_code for response in responses] == [401] * 9
    assert [response.json() for response in responses] == [{"detail": "Authentication required"}] * 9


def test_auth_session_routes_do_not_fall_back_to_owner_principal(tmp_path, monkeypatch):
    app = create_app(
        str(tmp_path / "auth-session-routes-unscoped.sqlite3"),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", "unresolved-session")

    def unexpected_call(*args, **kwargs):
        raise AssertionError("session store must not run without a resolved principal")

    monkeypatch.setattr(app.state.auth_store, "list_sessions", unexpected_call)
    monkeypatch.setattr(app.state.auth_store, "revoke_other_sessions", unexpected_call)
    listed = client.get("/auth/sessions")
    revoked = client.delete("/auth/sessions/others")
    assert listed.status_code == 401
    assert listed.json() == {"detail": "Authentication required"}
    assert revoked.status_code == 401
    assert revoked.json() == {"detail": "Authentication required"}


def test_knowledge_routes_reject_missing_principal_before_store_access(tmp_path, monkeypatch):
    app = create_app(
        str(tmp_path / "knowledge-routes-unscoped.sqlite3"),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    def unexpected_call(*args, **kwargs):
        raise AssertionError("knowledge storage must not run without a scoped principal")

    for method_name in (
        "create", "list", "export_workspace", "export_all", "get",
        "update", "list_revisions", "delete",
    ):
        monkeypatch.setattr(app.state.knowledge_store, method_name, unexpected_call)

    payload = {"kind": "observation", "title": "Unscoped", "content": "Must not be stored."}
    responses = [
        client.post("/v1/knowledge", json=payload),
        client.get("/v1/knowledge"),
        client.get("/v1/workspace/export"),
        client.get("/v1/knowledge/export"),
        client.get("/v1/knowledge/knowledge:known"),
        client.put("/v1/knowledge/knowledge:known", json=payload),
        client.get("/v1/knowledge/knowledge:known/revisions"),
        client.delete("/v1/knowledge/knowledge:known"),
    ]
    assert [response.status_code for response in responses] == [401] * 8
    assert [response.json() for response in responses] == [
        {"detail": "Authentication required"}
    ] * 8
