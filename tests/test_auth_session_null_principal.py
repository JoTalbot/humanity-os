from humanity_os.auth import AuthStore


def test_session_operations_fail_closed_without_principal_identity(tmp_path, monkeypatch):
    store = AuthStore(tmp_path / "session-null-principal.sqlite3")
    store.set_owner_password("correct horse battery staple")
    first_token, _ = store.create_session()
    second_token, _ = store.create_session()

    original_connect = store._connect

    def unexpected_database_access():
        raise AssertionError("session operation without principal must not access the database")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)

    assert store.list_sessions(first_token, principal_id=None) == []
    assert store.revoke_other_sessions(first_token, principal_id=None) == 0

    monkeypatch.setattr(store, "_connect", original_connect)
    assert store.validate_session(first_token) is True
    assert store.validate_session(second_token) is True
