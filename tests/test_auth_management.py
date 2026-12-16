import sqlite3

import pytest

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.auth import AuthStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.workspaces import WorkspaceAccessDenied, WorkspaceAuthorizer

CURRENT_PASSWORD = "correct horse battery staple"
NEW_PASSWORD = "another secure password"


def _signed_in(tmp_path):
    database = tmp_path / "auth-management.sqlite3"
    AuthStore(database).set_owner_password(CURRENT_PASSWORD)
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))
    login = client.post("/auth/login", json={"password": CURRENT_PASSWORD})
    assert login.status_code == 200
    return app, client, login.json()["csrf_token"]


def test_session_inventory_exposes_metadata_only_and_revokes_other_sessions(tmp_path):
    app, client, csrf = _signed_in(tmp_path)
    other_token, _ = app.state.auth_store.create_session()

    response = client.get("/auth/sessions")
    assert response.status_code == 200
    sessions = response.json()["items"]
    assert len(sessions) == 2
    assert sum(item["is_current"] for item in sessions) == 1
    assert all(set(item) == {"created_at", "expires_at", "is_current"} for item in sessions)
    assert other_token not in response.text
    assert "token_hash" not in response.text
    assert "csrf_hash" not in response.text

    denied = client.delete("/auth/sessions/others")
    assert denied.status_code == 403

    revoked = client.delete(
        "/auth/sessions/others", headers={"X-CSRF-Token": csrf}
    )
    assert revoked.status_code == 200
    assert revoked.json() == {"revoked": 1}
    assert app.state.auth_store.validate_session(other_token) is False
    current_token = client.cookies.get("humanity_session")
    assert app.state.auth_store.validate_session(current_token) is True
    assert len(client.get("/auth/sessions").json()["items"]) == 1
    assert any(
        event["event_type"] == "other_sessions_revoked"
        for event in app.state.auth_store.list_audit_events()
    )


def test_password_change_requires_csrf_and_current_password_then_revokes_all_sessions(tmp_path):
    app, client, csrf = _signed_in(tmp_path)
    current_token = client.cookies.get("humanity_session")
    payload = {"current_password": CURRENT_PASSWORD, "new_password": NEW_PASSWORD}

    missing_csrf = client.post("/auth/password", json=payload)
    assert missing_csrf.status_code == 403
    assert app.state.auth_store.validate_session(current_token) is True

    changed = client.post(
        "/auth/password", json=payload, headers={"X-CSRF-Token": csrf}
    )
    assert changed.status_code == 200
    assert changed.json() == {"changed": True}
    assert app.state.auth_store.validate_session(current_token) is False
    assert client.post("/auth/login", json={"password": CURRENT_PASSWORD}).status_code == 401

    new_login = client.post("/auth/login", json={"password": NEW_PASSWORD})
    assert new_login.status_code == 200
    assert client.get("/auth/sessions").status_code == 200
    password_events = [
        event for event in app.state.auth_store.list_audit_events()
        if event["event_type"] == "owner_password_changed"
    ]
    assert any(event["principal_id"] == OWNER_PRINCIPAL_ID for event in password_events)
    assert any(event["principal_id"] is None for event in password_events)


def test_password_change_rejects_wrong_current_password_without_revoking_session(tmp_path):
    app, client, csrf = _signed_in(tmp_path)
    current_token = client.cookies.get("humanity_session")
    response = client.post(
        "/auth/password",
        json={"current_password": "incorrect current password", "new_password": NEW_PASSWORD},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 403
    assert app.state.auth_store.validate_session(current_token) is True
    assert app.state.auth_store.verify_owner_password(CURRENT_PASSWORD) is True


def test_bearer_authentication_cannot_manage_browser_sessions(tmp_path):
    database = tmp_path / "bearer-auth.sqlite3"
    AuthStore(database).set_owner_password(CURRENT_PASSWORD)
    token = "b" * 40
    app = create_app(str(database), api_token=token)
    client = TestClient(app, client=("127.0.0.1", 50000))
    headers = {"Authorization": "Bearer " + token}
    assert client.get("/auth/sessions", headers=headers).status_code == 403
    assert client.delete("/auth/sessions/others", headers=headers).status_code == 403
    assert client.post(
        "/auth/password",
        json={"current_password": CURRENT_PASSWORD, "new_password": NEW_PASSWORD},
        headers=headers,
    ).status_code == 403


def test_audit_event_reads_distinguish_omitted_and_explicit_none_workspace(
    tmp_path, monkeypatch,
):
    import sqlite3

    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "audit-workspace-scope.sqlite3"
    auth = AuthStore(database)
    # The domain ownership migration waits until every domain store exists.
    # Initialize the full application before asserting the migrated audit schema.
    create_app(str(database))
    now = "2026-12-07T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:private', 'private', 'Private', 'shared',
                   'workspace', ?, ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO auth_audit_events(
                   occurred_at, event_type, subject, workspace_id
               ) VALUES (?, 'private_workspace_event', 'private', 'workspace:private')""",
            (now,),
        )
        connection.execute(
            """INSERT INTO auth_audit_events(
                   occurred_at, event_type, subject, workspace_id
               ) VALUES (?, 'owner_workspace_event', 'owner', ?)""",
            (now, OWNER_WORKSPACE_ID),
        )

    # Omitting the scope preserves the legacy local-owner behavior.
    owner_events = auth.list_audit_events()
    assert [event["event_type"] for event in owner_events] == ["owner_workspace_event"]
    assert [
        event["event_type"]
        for event in auth.list_audit_events(workspace_id="workspace:private")
    ] == ["private_workspace_event"]

    def unexpected_database_access():
        raise AssertionError("explicitly unscoped audit reads must not access SQLite")

    monkeypatch.setattr(auth, "_connect", unexpected_database_access)
    assert auth.list_audit_events(workspace_id=None) == []



def test_audit_event_writes_preserve_explicit_workspace_scope_and_reject_none(
    tmp_path, monkeypatch,
):
    auth = AuthStore(tmp_path / "audit-write-workspace-scope.sqlite3")

    # Omitting the argument retains the legacy local-owner default.
    auth.record_audit_event("owner_default_event", "owner")
    auth.record_audit_event(
        "private_workspace_event", "private", workspace_id="workspace:private"
    )

    assert [
        event["event_type"] for event in auth.list_audit_events()
    ] == ["owner_default_event"]
    assert [
        event["event_type"]
        for event in auth.list_audit_events(workspace_id="workspace:private")
    ] == ["private_workspace_event"]

    def unexpected_database_access():
        raise AssertionError("explicitly unscoped audit writes must not access SQLite")

    monkeypatch.setattr(auth, "_connect", unexpected_database_access)
    assert auth.record_audit_event(
        "unscoped_event", "nobody", workspace_id=None
    ) is None


def test_audit_event_writes_retain_initiating_principal(tmp_path):
    auth = AuthStore(tmp_path / "audit-principal.sqlite3")
    auth.record_audit_event(
        "workspace_action",
        "resource-123",
        workspace_id="workspace:private",
        principal_id="principal:initiator",
    )

    events = auth.list_audit_events(workspace_id="workspace:private")
    assert len(events) == 1
    assert events[0]["event_type"] == "workspace_action"
    assert events[0]["subject"] == "resource-123"
    assert events[0]["principal_id"] == "principal:initiator"


def test_audit_principal_column_is_added_to_existing_workspace_audit_table(tmp_path):
    database = tmp_path / "legacy-audit-schema.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE auth_audit_events (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   occurred_at TEXT NOT NULL,
                   event_type TEXT NOT NULL,
                   subject TEXT,
                   workspace_id TEXT NOT NULL DEFAULT 'workspace:local-owner'
               )"""
        )
        connection.execute(
            """INSERT INTO auth_audit_events(
                   occurred_at, event_type, subject, workspace_id
               ) VALUES (?, ?, ?, ?)""",
            ("2026-12-15T00:00:00+00:00", "legacy_event", "legacy", "workspace:private"),
        )

    auth = AuthStore(database)
    legacy = auth.list_audit_events(workspace_id="workspace:private")
    assert len(legacy) == 1
    assert legacy[0]["principal_id"] is None

    auth.record_audit_event(
        "new_event",
        "new",
        workspace_id="workspace:private",
        principal_id="principal:migrated",
    )
    events = auth.list_audit_events(workspace_id="workspace:private")
    assert [event["principal_id"] for event in events] == ["principal:migrated", None]


def test_session_creation_audit_event_records_principal_id(tmp_path):
    database = tmp_path / "session-audit-principal.sqlite3"
    auth = AuthStore(database)
    auth.create_session()

    events = auth.list_audit_events()
    session_events = [event for event in events if event["event_type"] == "session_created"]
    assert len(session_events) == 1
    assert session_events[0]["subject"] == OWNER_PRINCIPAL_ID
    assert session_events[0]["principal_id"] == OWNER_PRINCIPAL_ID


def test_session_revocation_audit_event_records_principal_id(tmp_path):
    database = tmp_path / "session-revoke-audit-principal.sqlite3"
    auth = AuthStore(database)
    current_token, _ = auth.create_session()
    auth.create_session()

    revoked = auth.revoke_other_sessions(current_token, principal_id=OWNER_PRINCIPAL_ID)
    assert revoked == 1
    events = auth.list_audit_events()
    revoke_events = [event for event in events if event["event_type"] == "other_sessions_revoked"]
    assert len(revoke_events) == 1
    assert revoke_events[0]["principal_id"] == OWNER_PRINCIPAL_ID


def test_logout_audit_event_records_session_principal(tmp_path):
    database = tmp_path / "logout-audit-principal.sqlite3"
    auth = AuthStore(database)
    token, _ = auth.create_session()
    auth.revoke_session(token, principal_id=OWNER_PRINCIPAL_ID)

    events = auth.list_audit_events()
    logout_events = [
        event for event in events if event["event_type"] == "session_revoked"
    ]
    assert len(logout_events) == 1
    assert logout_events[0]["principal_id"] == OWNER_PRINCIPAL_ID


def test_session_management_fails_closed_without_matching_principal(tmp_path):
    database = tmp_path / "session-principal-scope.sqlite3"
    AuthStore(database).set_owner_password(CURRENT_PASSWORD)
    app = create_app(str(database))
    auth = app.state.auth_store
    now = "2026-12-15T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:other', 'human', 'Other', 'active', ?)""",
            (now,),
        )

    owner_token, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    other_token, _ = auth.create_session("principal:other")

    assert auth.list_sessions(owner_token, principal_id=None) == []
    assert auth.revoke_other_sessions(owner_token, principal_id=None) == 0
    auth.revoke_session(other_token, principal_id=None)
    auth.revoke_session(other_token, principal_id=OWNER_PRINCIPAL_ID)

    assert auth.validate_session(owner_token) is True
    assert auth.validate_session(other_token) is True
    assert auth.list_sessions(owner_token, principal_id=OWNER_PRINCIPAL_ID)
    assert auth.list_sessions(other_token, principal_id="principal:other")

    auth.revoke_session(other_token, principal_id="principal:other")
    assert auth.validate_session(other_token) is False
    assert auth.validate_session(owner_token) is True


def test_session_revocation_audit_subject_matches_non_owner_principal(tmp_path):
    database = tmp_path / "non-owner-session-revocation-audit.sqlite3"
    auth = AuthStore(database)
    now = "2026-12-15T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:auditor', 'human', 'Auditor', 'active', ?)""",
            (now,),
        )

    token, _ = auth.create_session("principal:auditor")
    auth.revoke_session(token, principal_id="principal:auditor")

    events = [
        event for event in auth.list_audit_events()
        if event["event_type"] == "session_revoked"
    ]
    assert len(events) == 1
    assert events[0]["subject"] == "principal:auditor"
    assert events[0]["principal_id"] == "principal:auditor"


def test_listing_sessions_does_not_clean_up_another_principals_expired_session(tmp_path):
    database = tmp_path / "session-list-expiry-principal-scope.sqlite3"
    AuthStore(database).set_owner_password(CURRENT_PASSWORD)
    app = create_app(str(database))
    auth = app.state.auth_store
    now = "2026-12-15T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:other-expired', 'human', 'Other', 'active', ?)""",
            (now,),
        )

    owner_token, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    other_token, _ = auth.create_session("principal:other-expired")
    expired_at = "2000-01-01T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE auth_sessions SET expires_at = ? WHERE token_hash = ?",
            (expired_at, auth._digest(other_token)),
        )

    auth.list_sessions(owner_token, principal_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        remaining = connection.execute(
            "SELECT principal_id, expires_at FROM auth_sessions WHERE token_hash = ?",
            (auth._digest(other_token),),
        ).fetchone()
    assert remaining == ("principal:other-expired", expired_at)



def test_creating_session_does_not_clean_up_another_principals_expired_session(tmp_path):
    database = tmp_path / "session-create-expiry-principal-scope.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password(CURRENT_PASSWORD)
    now = "2026-12-15T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:session-creator', 'human', 'Creator', 'active', ?)""",
            (now,),
        )

    owner_token, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    expired_at = "2000-01-01T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE auth_sessions SET expires_at = ? WHERE token_hash = ?",
            (expired_at, auth._digest(owner_token)),
        )

    auth.create_session("principal:session-creator")

    with sqlite3.connect(database) as connection:
        remaining = connection.execute(
            "SELECT principal_id, expires_at FROM auth_sessions WHERE token_hash = ?",
            (auth._digest(owner_token),),
        ).fetchone()
    assert remaining == (OWNER_PRINCIPAL_ID, expired_at)


def test_owner_password_change_does_not_revoke_another_principals_session(tmp_path):
    database = tmp_path / "owner-password-other-session.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password(CURRENT_PASSWORD)
    now = "2026-12-15T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:password-peer', 'human', 'Peer', 'active', ?)""",
            (now,),
        )

    owner_token, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    peer_token, _ = auth.create_session("principal:password-peer")

    auth.change_owner_password(CURRENT_PASSWORD, NEW_PASSWORD)

    assert auth.validate_session(owner_token) is False
    assert auth.validate_session(peer_token) is True


def test_setting_owner_password_does_not_revoke_another_principals_session(tmp_path):
    database = tmp_path / "owner-password-setup-other-session.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password(CURRENT_PASSWORD)
    now = "2026-12-15T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:setup-peer', 'human', 'Peer', 'active', ?)""",
            (now,),
        )

    peer_token, _ = auth.create_session("principal:setup-peer")
    auth.set_owner_password(NEW_PASSWORD)

    assert auth.validate_session(peer_token) is True
    assert auth.verify_owner_password(NEW_PASSWORD) is True


def test_revoking_other_sessions_does_not_revoke_another_principals_sessions(tmp_path):
    database = tmp_path / "revoke-other-principal-sessions.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password(CURRENT_PASSWORD)
    now = "2026-12-15T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:session-peer', 'human', 'Peer', 'active', ?)""",
            (now,),
        )

    owner_current, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    owner_other, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    peer_token, _ = auth.create_session("principal:session-peer")

    revoked = auth.revoke_other_sessions(
        owner_current, principal_id=OWNER_PRINCIPAL_ID
    )

    assert revoked == 1
    assert auth.validate_session(owner_current) is True
    assert auth.validate_session(owner_other) is False
    assert auth.validate_session(peer_token) is True

def test_sessions_reject_suspended_principals_and_revoked_memberships(tmp_path):
    database = tmp_path / "session-principal-status.sqlite3"
    auth = AuthStore(database)
    now = "2026-12-15T00:00:00+00:00"
    principals = ("principal:suspended-session", "principal:revoked-membership-session")
    with sqlite3.connect(database) as connection:
        for index, principal_id in enumerate(principals):
            connection.execute(
                """INSERT INTO principals(id, kind, display_name, status, created_at)
                   VALUES (?, 'human', ?, 'active', ?)""",
                (principal_id, principal_id, now),
            )
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
                (f"membership:session-status:{index}", OWNER_WORKSPACE_ID, principal_id, now),
            )

    sessions = {
        principal_id: auth.create_session(principal_id)[0]
        for principal_id in principals
    }

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (principals[0],),
        )
        connection.execute(
            """UPDATE workspace_memberships SET status = 'revoked'
               WHERE principal_id = ? AND workspace_id = ?""",
            (principals[1], OWNER_WORKSPACE_ID),
        )

    suspended_token = sessions[principals[0]]
    assert auth.resolve_session_principal(suspended_token) is None
    assert auth.validate_session(suspended_token) is False

    # Membership revocation is distinct from principal suspension: the
    # credential remains valid, but no workspace can be resolved for it.
    revoked_membership_token = sessions[principals[1]]
    assert auth.resolve_session_principal(revoked_membership_token) == principals[1]
    assert auth.validate_session(revoked_membership_token) is True
    with pytest.raises(WorkspaceAccessDenied):
        WorkspaceAuthorizer(database).resolve_workspace(principals[1])


def test_issued_session_rechecks_membership_when_switching_workspaces(tmp_path):
    from fastapi import Request

    from humanity_os.schema import OWNER_WORKSPACE_ID

    database = tmp_path / "session-workspace-membership.sqlite3"
    AuthStore(database).set_owner_password(CURRENT_PASSWORD)
    app = create_app(str(database))

    def workspace_context(request: Request) -> dict[str, str | None]:
        return {"workspace_id": request.state.workspace_id}

    app.add_api_route(
        "/test/workspace-context", workspace_context, methods=["GET"]
    )
    principal_id = "principal:workspace-switcher"
    workspace_id = "workspace:second-session"
    now = "2026-12-15T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Workspace switcher', 'active', ?)""",
            (principal_id, now),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'second-session', 'Second session', 'shared', 'workspace', ?, ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, now),
        )
        for membership_id, member_workspace_id in (
            ("membership:session-owner", OWNER_WORKSPACE_ID),
            ("membership:session-second", workspace_id),
        ):
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
                (membership_id, member_workspace_id, principal_id, now),
            )

    token, _ = app.state.auth_store.create_session(principal_id)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", token)
    selected = client.get(
        "/test/workspace-context", headers={"X-Humanity-Workspace": workspace_id}
    )
    assert selected.status_code == 200
    assert selected.json() == {"workspace_id": workspace_id}

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET status = 'revoked' WHERE id = ?",
            ("membership:session-second",),
        )

    revoked_workspace = client.get(
        "/test/workspace-context", headers={"X-Humanity-Workspace": workspace_id}
    )
    assert revoked_workspace.status_code == 403
    switched_workspace = client.get(
        "/test/workspace-context",
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert switched_workspace.status_code == 200
    assert switched_workspace.json() == {"workspace_id": OWNER_WORKSPACE_ID}
    assert app.state.auth_store.validate_session(token) is True
