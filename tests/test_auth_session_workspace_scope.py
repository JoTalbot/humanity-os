"""Browser session management must require an explicit workspace context."""

import pytest

from humanity_os.auth import AuthStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_session_listing_requires_workspace_and_principal(tmp_path):
    store = AuthStore(tmp_path / "session-list-scope.sqlite3")
    token, _ = store.create_session(OWNER_PRINCIPAL_ID)

    with pytest.raises(TypeError):
        store.list_sessions(token, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace"):
        store.list_sessions(
            token, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit principal"):
        store.list_sessions(token, workspace_id=OWNER_WORKSPACE_ID, principal_id=None)

    assert store.list_sessions(
        token, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == [
        {
            "created_at": pytest.approx if False else store.list_sessions(
                token, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
            )[0]["created_at"],
            "expires_at": store.list_sessions(
                token, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
            )[0]["expires_at"],
            "is_current": True,
        }
    ]


def test_revoking_other_sessions_requires_workspace_and_audits_selected_workspace(tmp_path):
    store = AuthStore(tmp_path / "session-revoke-scope.sqlite3")
    current, _ = store.create_session(OWNER_PRINCIPAL_ID)
    other, _ = store.create_session(OWNER_PRINCIPAL_ID)

    with pytest.raises(TypeError):
        store.revoke_other_sessions(current, principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace"):
        store.revoke_other_sessions(
            current, workspace_id=None, principal_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit principal"):
        store.revoke_other_sessions(
            current, workspace_id=OWNER_WORKSPACE_ID, principal_id=None
        )

    assert store.revoke_other_sessions(
        current, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == 1
    assert store.validate_session(current)
    assert not store.validate_session(other)
    events = store.list_audit_events(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert any(event["event_type"] == "other_sessions_revoked" for event in events)
