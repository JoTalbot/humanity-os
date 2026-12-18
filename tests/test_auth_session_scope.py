"""Fail-closed principal scoping for authentication session revocation."""
import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_revoke_other_sessions_requires_explicit_principal_before_mutation(tmp_path):
    app = create_app(str(tmp_path / "session-scope.sqlite3"))
    store = app.state.auth_store
    current_token, _ = store.create_session(principal_id=OWNER_PRINCIPAL_ID)
    other_token, _ = store.create_session(principal_id=OWNER_PRINCIPAL_ID)

    with pytest.raises(TypeError):
        store.revoke_other_sessions(
            current_token, workspace_id=OWNER_WORKSPACE_ID
        )
    with pytest.raises(ValueError, match="explicit workspace"):
        store.revoke_other_sessions(
            current_token, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit principal"):
        store.revoke_other_sessions(
            current_token, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
        )
    with pytest.raises(ValueError, match="explicit principal"):
        store.revoke_other_sessions(
            current_token, workspace_id=OWNER_WORKSPACE_ID, principal_id=""
        )

    assert store.validate_session(current_token)
    assert store.validate_session(other_token)


def test_revoke_other_sessions_is_limited_to_explicit_principal(tmp_path):
    app = create_app(str(tmp_path / "session-scope.sqlite3"))
    store = app.state.auth_store
    current_token, _ = store.create_session(principal_id=OWNER_PRINCIPAL_ID)
    other_token, _ = store.create_session(principal_id=OWNER_PRINCIPAL_ID)

    revoked = store.revoke_other_sessions(
        current_token, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID
    )

    assert revoked == 1
    assert store.validate_session(current_token)
    assert not store.validate_session(other_token)


def test_list_sessions_requires_explicit_non_empty_principal(tmp_path):
    app = create_app(str(tmp_path / "session-list-scope.sqlite3"))
    store = app.state.auth_store
    current_token, _ = store.create_session(principal_id=OWNER_PRINCIPAL_ID)

    with pytest.raises(TypeError):
        store.list_sessions(current_token)
    with pytest.raises(ValueError, match="explicit workspace"):
        store.list_sessions(
            current_token, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit principal"):
        store.list_sessions(
            current_token, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
        )
    with pytest.raises(ValueError, match="explicit principal"):
        store.list_sessions(
            current_token, workspace_id=OWNER_WORKSPACE_ID, principal_id=""
        )


def test_list_sessions_returns_only_the_explicit_principals_sessions(tmp_path):
    app = create_app(str(tmp_path / "session-list-scope.sqlite3"))
    store = app.state.auth_store
    owner_token, _ = store.create_session(principal_id=OWNER_PRINCIPAL_ID)
    other_principal = "principal:session-list-isolation-test"
    with store._connect() as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Session listing test', 'active', '2026-12-18T00:00:00+00:00')""",
            (other_principal,),
        )
    other_token, _ = store.create_session(principal_id=other_principal)

    owner_sessions = store.list_sessions(
        owner_token, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID
    )
    other_sessions = store.list_sessions(
        other_token, workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_principal
    )

    assert len(owner_sessions) == 1
    assert owner_sessions[0]["is_current"] is True
    assert len(other_sessions) == 1
    assert other_sessions[0]["is_current"] is True
