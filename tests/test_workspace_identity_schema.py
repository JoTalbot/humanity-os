import sqlite3

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.auth import AuthStore
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def test_identity_workspace_migration_bootstraps_local_owner_and_is_idempotent(tmp_path):
    database = tmp_path / "identity.sqlite3"
    auth = AuthStore(database)

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        principal = connection.execute(
            "SELECT id, kind, display_name, status FROM principals WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        ).fetchone()
        workspace = connection.execute(
            "SELECT id, kind, privacy_mode FROM workspaces WHERE id = ?",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()
        membership = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = ?""",
            (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        ).fetchone()
        migrations = connection.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version"
        ).fetchall()

    assert dict(principal) == {
        "id": OWNER_PRINCIPAL_ID,
        "kind": "human",
        "display_name": "Local owner",
        "status": "active",
    }
    assert dict(workspace) == {
        "id": OWNER_WORKSPACE_ID,
        "kind": "personal",
        "privacy_mode": "private",
    }
    assert dict(membership) == {"role": "owner", "status": "active"}
    assert [(row["version"], row["name"]) for row in migrations] == [
        (1, "identity_and_workspace_primitives"),
        (2, "principal_scoped_credentials"),
    ]

    token, _ = auth.create_session()
    AuthStore(database)
    assert auth.validate_session(token) is True

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM schema_migrations"
        ).fetchone()[0] == 2


def test_migration_preserves_owner_credential_and_revokes_unbound_legacy_sessions(tmp_path):
    database = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE owner_identity (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                password_hash TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO owner_identity(id, password_hash, updated_at)
               VALUES (1, 'existing-argon2-hash', '2026-01-01T00:00:00+00:00')"""
        )
        connection.execute(
            """CREATE TABLE auth_sessions (
                token_hash TEXT PRIMARY KEY,
                csrf_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO auth_sessions(token_hash, csrf_hash, created_at, expires_at)
               VALUES ('legacy-token-hash', 'legacy-csrf-hash',
                       '2026-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00')"""
        )

    AuthStore(database)

    with sqlite3.connect(database) as connection:
        credential = connection.execute(
            "SELECT password_hash, updated_at FROM owner_identity WHERE id = 1"
        ).fetchone()
        session_count = connection.execute(
            "SELECT COUNT(*) FROM auth_sessions"
        ).fetchone()[0]
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(auth_sessions)")
        }

    assert credential == (
        "existing-argon2-hash",
        "2026-01-01T00:00:00+00:00",
    )
    assert session_count == 0
    assert "principal_id" in columns
    with sqlite3.connect(database) as connection:
        credential = connection.execute(
            """SELECT principal_id, credential_type, credential_hash
               FROM principal_credentials"""
        ).fetchone()
    assert credential == (
        OWNER_PRINCIPAL_ID,
        "password",
        "existing-argon2-hash",
    )


def test_browser_session_is_bound_to_an_active_principal(tmp_path):
    database = tmp_path / "sessions.sqlite3"
    auth = AuthStore(database)
    token, _ = auth.create_session()

    assert auth.resolve_session_principal(token) == OWNER_PRINCIPAL_ID
    assert auth.validate_session(token) is True

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )

    assert auth.resolve_session_principal(token) is None
    assert auth.validate_session(token) is False


def test_workspace_must_retain_at_least_one_active_owner(tmp_path):
    database = tmp_path / "owner-guard.sqlite3"
    AuthStore(database)

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="retain an active owner"):
            connection.execute(
                """DELETE FROM workspace_memberships
                   WHERE workspace_id = ? AND principal_id = ?""",
                (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
            )
        with pytest.raises(sqlite3.IntegrityError, match="retain an active owner"):
            connection.execute(
                """UPDATE workspace_memberships SET role = 'admin'
                   WHERE workspace_id = ? AND principal_id = ?""",
                (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
            )


def test_session_creation_rejects_missing_or_suspended_principals(tmp_path):
    database = tmp_path / "principal-session.sqlite3"
    auth = AuthStore(database)

    with pytest.raises(PermissionError, match="active principal"):
        auth.create_session("principal:missing")



def test_authenticated_request_carries_resolved_principal_context(tmp_path):
    database = tmp_path / "request-context.sqlite3"
    app = create_app(str(database))
    app.state.auth_store.set_owner_password("a sufficiently long owner password")

    async def principal_context(request: Request):
        return {
            "principal_id": request.state.principal_id,
            "workspace_id": request.state.workspace_id,
            "workspace_role": request.state.workspace_role,
        }

    app.add_api_route("/test/principal-context", principal_context, methods=["GET"])
    client = TestClient(app, client=("127.0.0.1", 50000))
    login = client.post(
        "/auth/login", json={"password": "a sufficiently long owner password"}
    )
    assert login.status_code == 200

    response = client.get("/test/principal-context")
    assert response.status_code == 200
    assert response.json() == {
        "principal_id": OWNER_PRINCIPAL_ID,
        "workspace_id": OWNER_WORKSPACE_ID,
        "workspace_role": "owner",
    }



def test_owner_password_rotation_updates_principal_credential_atomically(tmp_path):
    database = tmp_path / "credential-rotation.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password("original sufficiently long password")
    token, _ = auth.create_session()

    with sqlite3.connect(database) as connection:
        before = connection.execute(
            """SELECT credential_hash FROM principal_credentials
               WHERE principal_id = ? AND credential_type = 'password'""",
            (OWNER_PRINCIPAL_ID,),
        ).fetchone()[0]
        mirrored = connection.execute(
            "SELECT password_hash FROM owner_identity WHERE id = 1"
        ).fetchone()[0]
    assert before == mirrored
    assert auth.verify_owner_password("original sufficiently long password") is True

    auth.change_owner_password(
        "original sufficiently long password",
        "replacement sufficiently long password",
    )

    with sqlite3.connect(database) as connection:
        after = connection.execute(
            """SELECT credential_hash FROM principal_credentials
               WHERE principal_id = ? AND credential_type = 'password'""",
            (OWNER_PRINCIPAL_ID,),
        ).fetchone()[0]
        mirrored = connection.execute(
            "SELECT password_hash FROM owner_identity WHERE id = 1"
        ).fetchone()[0]
    assert after == mirrored
    assert after != before
    assert auth.verify_owner_password("original sufficiently long password") is False
    assert auth.verify_owner_password("replacement sufficiently long password") is True
    assert auth.validate_session(token) is False



def test_revoked_principal_credential_cannot_fall_back_to_legacy_password_mirror(tmp_path):
    database = tmp_path / "revoked-credential.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password("active sufficiently long password")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE principal_credentials SET revoked_at = '2026-12-06T00:00:00+00:00'
               WHERE principal_id = ? AND credential_type = 'password'""",
            (OWNER_PRINCIPAL_ID,),
        )

    assert auth.verify_owner_password("active sufficiently long password") is False
    with pytest.raises(PermissionError, match="not configured"):
        auth.change_owner_password(
            "active sufficiently long password",
            "new sufficiently long password",
        )



def test_workspace_migration_backfills_all_domain_tables_and_preserves_legacy_rows(tmp_path):
    database = tmp_path / "workspace-backfill.sqlite3"
    legacy_store = KnowledgeStore(database)
    legacy_record = KnowledgeRecord(
        kind="claim",
        title="Legacy record",
        content="This record predates workspace ownership.",
        visibility="private",
    )
    legacy_store.create(legacy_record)

    app = create_app(str(database))
    assert app.state.auth_store is not None

    expected_tables = {
        "knowledge",
        "knowledge_revisions",
        "decisions",
        "knowledge_conflicts",
        "evidence_assessments",
        "documents",
        "document_chunks",
        "document_sources",
        "memory_proposals",
        "memory_items",
        "memory_events",
        "agent_runs",
        "agent_events",
        "claims",
        "claim_relations",
        "claim_assessments",
        "reasoning_runs",
        "auth_audit_events",
    }
    with sqlite3.connect(database) as connection:
        for table in expected_tables:
            columns = {
                row[1]: row for row in connection.execute(f'PRAGMA table_info("{table}")')
            }
            assert "workspace_id" in columns, table
            assert columns["workspace_id"][3] == 1, table
            assert columns["workspace_id"][4] == "'workspace:local-owner'", table

        migrated = connection.execute(
            "SELECT id, payload, workspace_id FROM knowledge WHERE id = ?",
            (legacy_record.id,),
        ).fetchone()
        revision = connection.execute(
            """SELECT record_id, revision, workspace_id
               FROM knowledge_revisions WHERE record_id = ?""",
            (legacy_record.id,),
        ).fetchone()
        versions = connection.execute(
            "SELECT MAX(version) FROM schema_migrations"
        ).fetchone()[0]

    assert migrated == (
        legacy_record.id,
        legacy_record.model_dump_json(),
        OWNER_WORKSPACE_ID,
    )
    assert revision == (legacy_record.id, 1, OWNER_WORKSPACE_ID)
    assert versions == 9


def test_domain_relationships_cannot_cross_workspace_boundaries(tmp_path):
    database = tmp_path / "workspace-boundaries.sqlite3"
    create_app(str(database))

    other_record = KnowledgeRecord(
        kind="claim",
        title="Other workspace record",
        content="This record belongs to another workspace.",
        visibility="private",
    )
    now = other_record.created_at.isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:other', 'other', 'Other workspace', 'shared',
                   'workspace', ?, ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO knowledge(id, visibility, created_at, payload, workspace_id)
               VALUES (?, ?, ?, ?, 'workspace:other')""",
            (
                other_record.id,
                other_record.visibility,
                now,
                other_record.model_dump_json(),
            ),
        )
        with pytest.raises(sqlite3.IntegrityError, match="cross-workspace relationship denied"):
            connection.execute(
                """INSERT INTO knowledge_revisions(
                       record_id, revision, actor, change_reason, created_at, payload
                   ) VALUES (?, 1, 'system', 'cross-workspace test', ?, '{}')""",
                (other_record.id, now),
            )
        with pytest.raises(sqlite3.IntegrityError, match="unknown workspace_id"):
            connection.execute(
                """INSERT INTO decisions(id, created_at, payload, workspace_id)
                   VALUES ('invalid-workspace-decision', ?, '{}', 'workspace:missing')""",
                (now,),
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="explicit archival workflow"
        ):
            connection.execute(
                "DELETE FROM workspaces WHERE id = ?",
                (OWNER_WORKSPACE_ID,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="IDs are immutable"):
            connection.execute(
                "UPDATE workspaces SET id = 'workspace:renamed' WHERE id = ?",
                (OWNER_WORKSPACE_ID,),
            )
        with pytest.raises(
            sqlite3.IntegrityError, match="controlled migration"
        ):
            connection.execute(
                "UPDATE knowledge SET workspace_id = ? WHERE id = ?",
                (OWNER_WORKSPACE_ID, other_record.id),
            )



def test_legacy_export_refuses_to_mix_other_workspaces(tmp_path):
    database = tmp_path / "workspace-export-scope.sqlite3"
    app = create_app(str(database))
    record = KnowledgeRecord(
        kind="claim",
        title="Isolated workspace record",
        content="This record must not leak into the legacy owner export.",
        visibility="private",
    )
    now = record.created_at.isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:isolated', 'isolated', 'Isolated', 'shared',
                   'workspace', ?, ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO knowledge(id, visibility, created_at, payload, workspace_id)
               VALUES (?, ?, ?, ?, 'workspace:isolated')""",
            (record.id, record.visibility, now, record.model_dump_json()),
        )

    with pytest.raises(ValueError, match="only the local owner workspace"):
        app.state.knowledge_store.export_workspace()


def test_inactive_principal_cannot_create_or_reuse_sessions_or_resolve_workspace(tmp_path):
    database = tmp_path / "inactive-principal.sqlite3"
    app = create_app(str(database))
    auth = app.state.auth_store
    principal_id = "principal:inactive"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Inactive member', 'active', '2026-12-17T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'viewer', 'active', '2026-12-17T00:00:00+00:00')""",
            ("membership:inactive", OWNER_WORKSPACE_ID, principal_id),
        )
    token, _ = auth.create_session(principal_id)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principal_deactivations(principal_id, deactivated_at, reason)
               VALUES (?, '2026-12-17T00:01:00+00:00', 'account closed')""",
            (principal_id,),
        )

    assert auth.resolve_session_principal(token) is None
    assert auth.validate_session(token) is False
    with pytest.raises(PermissionError, match="active principal"):
        auth.create_session(principal_id)
    from humanity_os.workspaces import WorkspaceAccessDenied, WorkspaceAuthorizer
    with pytest.raises(WorkspaceAccessDenied, match="missing or inactive"):
        WorkspaceAuthorizer(database).resolve_workspace(principal_id)

    # Re-running startup/migrations must preserve the terminal deactivation marker.
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM principal_deactivations WHERE principal_id = ?",
            (principal_id,),
        ).fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        with pytest.raises(
            sqlite3.IntegrityError, match="cannot delete a deactivated principal"
        ):
            connection.execute("DELETE FROM principals WHERE id = ?", (principal_id,))
        assert connection.execute(
            "SELECT COUNT(*) FROM principals WHERE id = ?", (principal_id,)
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM principal_deactivations WHERE principal_id = ?",
            (principal_id,),
        ).fetchone()[0] == 1


def test_inactive_marker_cannot_remove_the_last_active_workspace_owner(tmp_path):
    database = tmp_path / "inactive-owner.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection, pytest.raises(
        sqlite3.IntegrityError, match="last active workspace owner"
    ):
        connection.execute(
                """INSERT INTO principal_deactivations(principal_id, deactivated_at)
                   VALUES (?, '2026-12-17T00:01:00+00:00')""",
                (OWNER_PRINCIPAL_ID,),
            )


def test_inactive_principal_cannot_authenticate_or_reactivate_credentials(tmp_path):
    database = tmp_path / "inactive-credential.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password("initial secure owner password")
    create_app(str(database))
    second_owner = "principal:backup-owner"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Backup owner', 'active', '2026-12-17T00:00:00+00:00')""",
            (second_owner,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-17T00:00:00+00:00')""",
            ("membership:backup-owner", OWNER_WORKSPACE_ID, second_owner),
        )
        connection.execute(
            """INSERT INTO principal_deactivations(principal_id, deactivated_at, reason)
               VALUES (?, '2026-12-17T00:01:00+00:00', 'credential lifecycle test')""",
            (OWNER_PRINCIPAL_ID,),
        )

    assert auth.verify_owner_password("initial secure owner password") is False
    with pytest.raises(PermissionError, match="active principal"):
        auth.change_owner_password(
            "initial secure owner password", "replacement secure owner password"
        )
    with pytest.raises(sqlite3.IntegrityError, match="active principal required"):
        auth.set_owner_password("replacement secure owner password")

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="active principal required"):
            connection.execute(
                """UPDATE principal_credentials SET revoked_at = NULL
                   WHERE principal_id = ? AND credential_type = 'password'""",
                (OWNER_PRINCIPAL_ID,),
            )
        connection.execute(
            """UPDATE principal_credentials SET revoked_at = ?
               WHERE principal_id = ? AND credential_type = 'password'""",
            ("2026-12-17T00:02:00+00:00", OWNER_PRINCIPAL_ID),
        )



def test_inactive_principal_cannot_revoke_grants_or_mutate_deactivation_marker(tmp_path):
    database = tmp_path / "inactive-grant-revocation.sqlite3"
    create_app(str(database))
    admin_id = "principal:inactive-admin"
    reviewer_id = "principal:grantee-reviewer"
    now = "2026-12-17T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        for principal_id, display_name in (
            (admin_id, "Admin to deactivate"),
            (reviewer_id, "Reviewer"),
        ):
            connection.execute(
                """INSERT INTO principals(id, kind, display_name, status, created_at)
                   VALUES (?, 'human', ?, 'active', ?)""",
                (principal_id, display_name, now),
            )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES
                   ('membership:inactive-admin', ?, ?, 'admin', 'active', ?),
                   ('membership:reviewer-grantee', ?, ?, 'reviewer', 'active', ?)""",
            (OWNER_WORKSPACE_ID, admin_id, now, OWNER_WORKSPACE_ID, reviewer_id, now),
        )

    from humanity_os.workspaces import WorkspaceAuthorizer

    grant_id = WorkspaceAuthorizer(database).grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        reviewer_id,
        "memory:approve",
        admin_id,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principal_deactivations(principal_id, deactivated_at, reason)
               VALUES (?, ?, 'administrator account deactivated')""",
            (admin_id, "2026-12-17T00:01:00+00:00"),
        )

        with pytest.raises(sqlite3.IntegrityError, match="active principal required to revoke"):
            connection.execute(
                """UPDATE workspace_capability_grants
                   SET revoked_at = ?, revoked_by_principal_id = ?
                   WHERE id = ?""",
                ("2026-12-17T00:02:00+00:00", admin_id, grant_id),
            )

        grant = connection.execute(
            """SELECT revoked_at, revoked_by_principal_id
               FROM workspace_capability_grants WHERE id = ?""",
            (grant_id,),
        ).fetchone()
        assert grant == (None, None)

        with pytest.raises(sqlite3.IntegrityError, match="irreversible"):
            connection.execute(
                """UPDATE principal_deactivations SET reason = 'reactivated'
                   WHERE principal_id = ?""",
                (admin_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="irreversible"):
            connection.execute(
                "DELETE FROM principal_deactivations WHERE principal_id = ?",
                (admin_id,),
            )

        marker = connection.execute(
            """SELECT deactivated_at, reason FROM principal_deactivations
               WHERE principal_id = ?""",
            (admin_id,),
        ).fetchone()
        assert marker == ("2026-12-17T00:01:00+00:00", "administrator account deactivated")
