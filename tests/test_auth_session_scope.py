"""Fail-closed principal scoping for authentication session revocation."""
import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID


def test_revoke_other_sessions_requires_explicit_principal_before_mutation(tmp_path):
    app = create_app(str(tmp_path / "session-scope.sqlite3"))
    store = app.state.auth_store
    current_token, _ = store.create_session()
    other_token, _ = store.create_session()

    with pytest.raises(TypeError):
        store.revoke_other_sessions(current_token)
    with pytest.raises(ValueError, match="explicit principal"):
        store.revoke_other_sessions(current_token, principal_id=None)
    with pytest.raises(ValueError, match="explicit principal"):
        store.revoke_other_sessions(current_token, principal_id="")

    assert store.validate_session(current_token)
    assert store.validate_session(other_token)


def test_revoke_other_sessions_is_limited_to_explicit_principal(tmp_path):
    app = create_app(str(tmp_path / "session-scope.sqlite3"))
    store = app.state.auth_store
    current_token, _ = store.create_session()
    other_token, _ = store.create_session()

    revoked = store.revoke_other_sessions(
        current_token, principal_id=OWNER_PRINCIPAL_ID
    )

    assert revoked == 1
    assert store.validate_session(current_token)
    assert not store.validate_session(other_token)
