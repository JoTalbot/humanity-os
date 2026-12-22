"""Session revocation must be scoped to the authenticated principal and workspace."""

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_session_revocation_requires_explicit_workspace_and_principal(tmp_path):
    app = create_app(str(tmp_path / "session-revocation-scope.sqlite3"))
    store = app.state.auth_store
    token, _ = store.create_session(OWNER_PRINCIPAL_ID)

    with pytest.raises(TypeError):
        store.revoke_session(token)
    with pytest.raises(ValueError, match="explicit workspace"):
        store.revoke_session(
            token, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit principal"):
        store.revoke_session(
            token, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
        )

    assert store.validate_session(token)


def test_session_revocation_cannot_revoke_or_misattributed_a_foreign_principal(
    tmp_path,
):
    database = tmp_path / "session-revocation-owner.sqlite3"
    app = create_app(str(database))
    store = app.state.auth_store
    token, _ = store.create_session(OWNER_PRINCIPAL_ID)

    store.revoke_session(
        token,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:someone-else",
    )

    assert store.validate_session(token)
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events WHERE event_type = 'session_revoked'"
        ).fetchone()[0] == 0

    store.revoke_session(
        token,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    assert not store.validate_session(token)
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """SELECT authorship.workspace_id, authorship.actor_kind,
                      authorship.actor_id
               FROM auth_audit_events AS event
               JOIN resource_authorship AS authorship
                 ON authorship.resource_type = 'auth_audit_events'
                AND authorship.resource_id = CAST(event.id AS TEXT)
                AND authorship.workspace_id = event.workspace_id
               WHERE event.event_type = 'session_revoked'"""
        ).fetchone()

    assert row == (OWNER_WORKSPACE_ID, "human", OWNER_PRINCIPAL_ID)


def test_logout_revokes_the_authenticated_session_and_records_its_principal(
    tmp_path,
):
    database = tmp_path / "session-revocation-logout.sqlite3"
    app = create_app(str(database))
    store = app.state.auth_store
    store.set_owner_password("a sufficiently long test password")
    from fastapi.testclient import TestClient

    client = TestClient(app, client=("127.0.0.1", 50000))
    login = client.post(
        "/auth/login", json={"password": "a sufficiently long test password"}
    )
    assert login.status_code == 200
    token = client.cookies.get("humanity_session")

    response = client.post(
        "/auth/logout", headers={"X-CSRF-Token": login.json()["csrf_token"]}
    )

    assert response.status_code == 204
    assert not store.validate_session(token)
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """SELECT authorship.actor_id
               FROM auth_audit_events AS event
               JOIN resource_authorship AS authorship
                 ON authorship.resource_type = 'auth_audit_events'
                AND authorship.resource_id = CAST(event.id AS TEXT)
                AND authorship.workspace_id = event.workspace_id
               WHERE event.event_type = 'session_revoked'
               ORDER BY event.id DESC LIMIT 1"""
        ).fetchone()

    assert row == (OWNER_PRINCIPAL_ID,)
