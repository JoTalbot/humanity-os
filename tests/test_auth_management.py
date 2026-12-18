import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.auth import AuthStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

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
    other_token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)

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
        for event in app.state.auth_store.list_audit_events(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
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
    assert any(
        event["event_type"] == "owner_password_changed"
        for event in app.state.auth_store.list_audit_events(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    )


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


def test_new_auth_audit_events_record_principal_authorship(tmp_path):
    database = tmp_path / "auth-management.sqlite3"
    _, client, _ = _signed_in(tmp_path)
    assert client.get("/auth/sessions").status_code == 200

    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            """SELECT event.event_type, authorship.actor_kind,
                      authorship.actor_id, authorship.visibility
               FROM auth_audit_events AS event
               JOIN resource_authorship AS authorship
                 ON authorship.resource_type = 'auth_audit_events'
                AND authorship.resource_id = CAST(event.id AS TEXT)
                AND authorship.workspace_id = event.workspace_id
               WHERE event.event_type IN (
                   'owner_password_changed', 'session_created'
               )
               ORDER BY event.id"""
        ).fetchall()

    assert len(rows) >= 2
    assert all(row[1] == "human" for row in rows)
    assert all(row[2] == "principal:local-owner" for row in rows)
    assert all(row[3] == "personal_private" for row in rows)


def test_auth_audit_writes_fail_closed_when_authorship_recording_fails(
    tmp_path, monkeypatch
):
    database = tmp_path / "auth-management.sqlite3"
    app, _, _ = _signed_in(tmp_path)
    store = app.state.auth_store
    with sqlite3.connect(database) as connection:
        before = connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events"
        ).fetchone()[0]

    def fail_authorship(*args, **kwargs):
        return False

    monkeypatch.setattr(
        "humanity_os.auth.record_resource_authorship", fail_authorship
    )
    with pytest.raises(RuntimeError, match="authorship registry is required"):
        store.record_audit_event(
        "registry_missing_test",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )

    with sqlite3.connect(database) as connection:
        after = connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events"
        ).fetchone()[0]
    assert after == before


def test_failed_login_audit_event_is_attributed_to_system(tmp_path):
    database = tmp_path / "auth-management.sqlite3"
    _, client, _ = _signed_in(tmp_path)
    denied = client.post("/auth/login", json={"password": "incorrect-password"})
    assert denied.status_code == 401

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """SELECT authorship.actor_kind, authorship.actor_id
               FROM auth_audit_events AS event
               JOIN resource_authorship AS authorship
                 ON authorship.resource_type = 'auth_audit_events'
                AND authorship.resource_id = CAST(event.id AS TEXT)
                AND authorship.workspace_id = event.workspace_id
               WHERE event.event_type = 'login_failed'
               ORDER BY event.id DESC LIMIT 1"""
        ).fetchone()

    assert row == ("system", None)



def test_auth_audit_reads_enforce_private_authorship_and_keep_system_events(tmp_path):
    database = tmp_path / "auth-audit-visibility.sqlite3"
    app = create_app(str(database))
    store = app.state.auth_store
    store.record_audit_event(
        "owner_private_event",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )
    store.record_audit_event(
        "system_event", workspace_id=OWNER_WORKSPACE_ID, actor_id=None, actor_kind="system"
    )

    owner_events = store.list_audit_events(workspace_id=OWNER_WORKSPACE_ID, principal_id="principal:local-owner")
    other_events = store.list_audit_events(workspace_id=OWNER_WORKSPACE_ID, principal_id="principal:other-human")
    anonymous_events = store.list_audit_events(workspace_id=OWNER_WORKSPACE_ID, principal_id=None)

    assert {event["event_type"] for event in owner_events} == {
        "owner_private_event",
        "system_event",
    }
    assert {event["event_type"] for event in other_events} == {"system_event"}
    assert {event["event_type"] for event in anonymous_events} == {"system_event"}

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'auth_audit_events'
                 AND resource_id = (
                     SELECT CAST(id AS TEXT) FROM auth_audit_events
                     WHERE event_type = 'owner_private_event'
                 )"""
        )

    assert "owner_private_event" not in {
        event["event_type"]
        for event in store.list_audit_events(workspace_id=OWNER_WORKSPACE_ID, principal_id="principal:local-owner")
    }


def test_auth_audit_reads_fail_closed_without_authorship_registry(tmp_path):
    database = tmp_path / "auth-management.sqlite3"
    app, _, _ = _signed_in(tmp_path)
    store = app.state.auth_store
    store.record_audit_event(
        "private_event",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        actor_kind="human",
    )

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.list_audit_events(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []


def test_csrf_validation_requires_unexpired_session_and_active_principal(tmp_path):
    database = tmp_path / "csrf-session-lifecycle.sqlite3"
    app = create_app(str(database))
    store = app.state.auth_store

    active_token, active_csrf = store.create_session(OWNER_PRINCIPAL_ID)
    other_token, other_csrf = store.create_session(OWNER_PRINCIPAL_ID)
    assert store.validate_csrf(active_token, active_csrf)

    # CSRF validation is a store-level security boundary too; it must not
    # trust a session merely because its token and CSRF hashes still match.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            ("principal:local-owner",),
        )
    assert not store.validate_csrf(active_token, active_csrf)
    assert not store.validate_csrf(other_token, other_csrf)
    with sqlite3.connect(database) as connection:
        remaining = connection.execute(
            "SELECT COUNT(*) FROM auth_sessions WHERE principal_id = ?",
            ("principal:local-owner",),
        ).fetchone()[0]
    assert remaining == 0

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'active' WHERE id = ?",
            ("principal:local-owner",),
        )
    assert store.resolve_session_principal(active_token) is None
    assert store.resolve_session_principal(other_token) is None
    expired_token, expired_csrf = store.create_session(OWNER_PRINCIPAL_ID)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE auth_sessions SET expires_at = ? WHERE token_hash = ?",
            ("2000-01-01T00:00:00+00:00", store._digest(expired_token)),
        )
    assert not store.validate_csrf(expired_token, expired_csrf)
    with sqlite3.connect(database) as connection:
        remaining = connection.execute(
            "SELECT COUNT(*) FROM auth_sessions WHERE token_hash = ?",
            (store._digest(expired_token),),
        ).fetchone()[0]
    assert remaining == 0
