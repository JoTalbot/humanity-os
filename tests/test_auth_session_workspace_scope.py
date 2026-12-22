"""Browser session management must require an explicit workspace context."""

import pytest

from humanity_os.app import create_app
from humanity_os.auth import AuthStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_session_listing_requires_workspace_and_principal(tmp_path):
    store = AuthStore(tmp_path / "session-list-scope.sqlite3")
    token, _ = store.create_session(OWNER_PRINCIPAL_ID)

    with pytest.raises(TypeError):
        store.list_sessions(token, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace"):
        store.list_sessions(token, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit principal"):
        store.list_sessions(token, workspace_id=OWNER_WORKSPACE_ID, principal_id=None)

    sessions = store.list_sessions(
        token, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert len(sessions) == 1
    assert sessions[0]["is_current"] is True
    assert sessions[0]["created_at"]
    assert sessions[0]["expires_at"]


def test_revoking_other_sessions_audits_the_selected_workspace_not_owner(tmp_path):
    app = create_app(str(tmp_path / "session-revoke-scope.sqlite3"))
    store = app.state.auth_store
    current, _ = store.create_session(OWNER_PRINCIPAL_ID)
    other, _ = store.create_session(OWNER_PRINCIPAL_ID)
    selected_workspace = "workspace:session-audit-regression"

    with store._connect() as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'session-audit-regression', 'Session audit regression',
                         'shared', 'workspace', ?, '2026-12-18T00:00:00+00:00')""",
            (selected_workspace, OWNER_PRINCIPAL_ID),
        )

    with pytest.raises(TypeError):
        store.revoke_other_sessions(current, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace"):
        store.revoke_other_sessions(current, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit principal"):
        store.revoke_other_sessions(current, workspace_id=selected_workspace, principal_id=None)

    assert store.revoke_other_sessions(
        current, workspace_id=selected_workspace, principal_id=OWNER_PRINCIPAL_ID
    ) == 1
    assert store.validate_session(current)
    assert not store.validate_session(other)

    selected_events = store.list_audit_events(
        workspace_id=selected_workspace, principal_id=OWNER_PRINCIPAL_ID
    )
    owner_events = store.list_audit_events(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert any(event["event_type"] == "other_sessions_revoked" for event in selected_events)
    assert not any(event["event_type"] == "other_sessions_revoked" for event in owner_events)
