import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.auth import AuthStore
from humanity_os.schema import OWNER_PRINCIPAL_ID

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
    assert any(
        event["event_type"] == "owner_password_changed"
        for event in app.state.auth_store.list_audit_events()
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



def test_bearer_authentication_ignores_browser_session_cookie(tmp_path):
    import sqlite3
    from datetime import UTC, datetime

    database = tmp_path / "bearer-cookie-precedence.sqlite3"
    AuthStore(database).set_owner_password(CURRENT_PASSWORD)
    bearer_token = "b" * 40
    app = create_app(str(database), api_token=bearer_token)
    auth = app.state.auth_store
    foreign_principal = "principal:bearer-cookie-precedence"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Foreign browser principal', 'active', ?)""",
            (foreign_principal, datetime.now(UTC).isoformat()),
        )
    foreign_session, _ = auth.create_session(foreign_principal)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.cookies.set("humanity_session", foreign_session)

    response = client.get(
        "/auth/sessions",
        headers={"Authorization": "Bearer " + bearer_token},
    )

    # Bearer authentication must not inherit the browser session's identity or
    # browser-session privileges, even when the cookie is independently valid.
    assert response.status_code == 403

    logout = client.post(
        "/auth/logout",
        headers={"Authorization": "Bearer " + bearer_token},
    )
    assert logout.status_code == 204
    # The raw cookie must not be used by a bearer-authenticated logout request.
    assert auth.validate_session(foreign_session) is True
    # Bearer logout must not even clear the browser cookie on the client.
    assert client.cookies.get("humanity_session") == foreign_session


def test_session_store_requires_explicit_principal_scope(tmp_path):
    auth = AuthStore(tmp_path / "explicit-session-scope.sqlite3")
    with pytest.raises(TypeError):
        auth.create_session()
    with pytest.raises(ValueError, match="non-empty string"):
        auth.create_session(None)
    with pytest.raises(TypeError):
        auth.list_sessions("opaque-token")
    with pytest.raises(ValueError, match="non-empty string"):
        auth.list_sessions("opaque-token", principal_id=None)
    with pytest.raises(TypeError):
        auth.revoke_other_sessions("opaque-token")
    with pytest.raises(ValueError, match="non-empty string"):
        auth.revoke_other_sessions("opaque-token", principal_id=None)


def test_session_listing_and_revocation_are_principal_scoped(tmp_path):
    import sqlite3

    database = tmp_path / "principal-session-scope.sqlite3"
    auth = AuthStore(database)
    owner_current, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    owner_other, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    second_principal = "principal:second-session-owner"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Second principal', 'active', '2026-12-19T00:00:00+00:00')""",
            (second_principal,),
        )
    second_token, _ = auth.create_session(second_principal)

    assert len(auth.list_sessions(owner_current, principal_id=OWNER_PRINCIPAL_ID)) == 2
    assert len(auth.list_sessions(second_token, principal_id=second_principal)) == 1
    with pytest.raises(PermissionError, match="does not belong"):
        auth.list_sessions(owner_current, principal_id=second_principal)
    with pytest.raises(PermissionError, match="does not belong"):
        auth.revoke_other_sessions(owner_current, principal_id=second_principal)
    assert auth.validate_session(owner_other) is True
    assert auth.validate_session(second_token) is True

    assert auth.revoke_other_sessions(
        owner_current, principal_id=OWNER_PRINCIPAL_ID
    ) == 1
    bulk_revoke_event = next(
        event for event in auth.list_audit_events()
        if event["event_type"] == "other_sessions_revoked"
    )
    assert bulk_revoke_event["subject"] == OWNER_PRINCIPAL_ID
    assert auth.validate_session(owner_other) is False
    assert auth.validate_session(owner_current) is True
    assert auth.validate_session(second_token) is True

    auth.revoke_session(second_token)
    assert auth.validate_session(second_token) is False
    assert auth.validate_session(owner_current) is True
    revoked_event = next(
        event for event in auth.list_audit_events()
        if event["event_type"] == "session_revoked"
    )
    assert revoked_event["subject"] == second_principal


def test_session_creation_expiry_cleanup_is_principal_scoped(tmp_path):
    import sqlite3
    from datetime import UTC, datetime, timedelta

    database = tmp_path / "session-create-cleanup.sqlite3"
    auth = AuthStore(database)
    owner_expired, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    second_principal = "principal:expiry-cleanup"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Expiry principal', 'active', ?)""",
            (second_principal, datetime.now(UTC).isoformat()),
        )
    second_expired, _ = auth.create_session(second_principal)
    expired_at = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE auth_sessions SET expires_at = ? WHERE token_hash IN (?, ?)",
            (expired_at, auth._digest(owner_expired), auth._digest(second_expired)),
        )

    auth.create_session(OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        remaining = {
            row[0] for row in connection.execute(
                "SELECT token_hash FROM auth_sessions"
            )
        }
    assert auth._digest(owner_expired) not in remaining
    assert auth._digest(second_expired) in remaining


def test_session_listing_expiry_cleanup_is_principal_scoped(tmp_path):
    import sqlite3
    from datetime import UTC, datetime, timedelta

    database = tmp_path / "session-list-cleanup.sqlite3"
    auth = AuthStore(database)
    owner_current, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    owner_expired, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    second_principal = "principal:listing-expiry-cleanup"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Listing expiry principal', 'active', ?)""",
            (second_principal, datetime.now(UTC).isoformat()),
        )
    second_expired, _ = auth.create_session(second_principal)
    expired_at = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE auth_sessions SET expires_at = ? WHERE token_hash IN (?, ?)",
            (expired_at, auth._digest(owner_expired), auth._digest(second_expired)),
        )

    listed = auth.list_sessions(owner_current, principal_id=OWNER_PRINCIPAL_ID)
    assert len(listed) == 1
    assert listed[0]["is_current"] is True
    with sqlite3.connect(database) as connection:
        remaining = {
            row[0] for row in connection.execute(
                "SELECT token_hash FROM auth_sessions"
            )
        }
    assert auth._digest(owner_expired) not in remaining
    assert auth._digest(second_expired) in remaining




def test_session_creation_rolls_back_when_audit_insert_fails(tmp_path):
    import sqlite3

    database = tmp_path / "session-create-audit-atomic.sqlite3"
    auth = AuthStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER reject_session_created_audit
               BEFORE INSERT ON auth_audit_events
               WHEN NEW.event_type = 'session_created'
               BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        auth.create_session(OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events WHERE event_type = 'session_created'"
        ).fetchone()[0] == 0


def test_session_revocation_rolls_back_when_audit_insert_fails(tmp_path):
    import sqlite3

    database = tmp_path / "session-revoke-audit-atomic.sqlite3"
    auth = AuthStore(database)
    token, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER reject_session_revoked_audit
               BEFORE INSERT ON auth_audit_events
               WHEN NEW.event_type = 'session_revoked'
               BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        auth.revoke_session(token)

    assert auth.validate_session(token) is True
    events = auth.list_audit_events()
    assert not any(event["event_type"] == "session_revoked" for event in events)


def test_bulk_session_revocation_rolls_back_when_audit_insert_fails(tmp_path):
    import sqlite3

    database = tmp_path / "session-bulk-revoke-audit-atomic.sqlite3"
    auth = AuthStore(database)
    current, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    other, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER reject_bulk_revoke_audit
               BEFORE INSERT ON auth_audit_events
               WHEN NEW.event_type = 'other_sessions_revoked'
               BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        auth.revoke_other_sessions(current, principal_id=OWNER_PRINCIPAL_ID)

    assert auth.validate_session(current) is True
    assert auth.validate_session(other) is True
    events = auth.list_audit_events()
    assert not any(event["event_type"] == "other_sessions_revoked" for event in events)


def test_password_change_rolls_back_when_audit_insert_fails(tmp_path):
    import sqlite3

    database = tmp_path / "password-change-audit-atomic.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password(CURRENT_PASSWORD)
    token, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER reject_owner_password_audit
               BEFORE INSERT ON auth_audit_events
               WHEN NEW.event_type = 'owner_password_changed'
               BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        auth.change_owner_password(CURRENT_PASSWORD, NEW_PASSWORD)

    assert auth.verify_owner_password(CURRENT_PASSWORD) is True
    assert auth.verify_owner_password(NEW_PASSWORD) is False
    assert auth.validate_session(token) is True
    assert sum(
        event["event_type"] == "owner_password_changed"
        for event in auth.list_audit_events()
    ) == 1  # The setup password write is retained; the failed rotation adds none.


def test_session_inventory_revalidates_current_session_after_lock_wait(tmp_path, monkeypatch):
    import sqlite3
    import threading

    database = tmp_path / "session-inventory-lock.sqlite3"
    auth = AuthStore(database)
    token, _ = auth.create_session(OWNER_PRINCIPAL_ID)
    selected_current = threading.Event()
    worker_started = threading.Event()
    original_connect = auth._connect

    def traced_connect():
        connection = original_connect()
        connection.set_trace_callback(
            lambda statement: selected_current.set()
            if statement.lstrip().upper().startswith("SELECT 1 FROM AUTH_SESSIONS")
            else None
        )
        return connection

    monkeypatch.setattr(auth, "_connect", traced_connect)
    blocker = sqlite3.connect(database, timeout=5)
    outcome = []

    try:
        blocker.execute("BEGIN IMMEDIATE")

        def list_sessions():
            worker_started.set()
            try:
                auth.list_sessions(token, principal_id=OWNER_PRINCIPAL_ID)
            except PermissionError as exc:  # captured for assertion in the test thread
                outcome.append(exc)

        worker = threading.Thread(target=list_sessions)
        worker.start()
        assert worker_started.wait(5)
        # A read-before-lock implementation reaches its SELECT while the writer
        # holds the lock, then waits at expiry cleanup with stale authorization.
        assert not selected_current.wait(0.2)

        blocker.execute(
            "DELETE FROM auth_sessions WHERE token_hash = ?",
            (auth._digest(token),),
        )
        blocker.commit()
        worker.join(timeout=5)

        assert not worker.is_alive()
        assert len(outcome) == 1
        assert isinstance(outcome[0], PermissionError)
        assert "does not belong" in str(outcome[0])
    finally:
        if blocker.in_transaction:
            blocker.rollback()
        blocker.close()



def test_login_cannot_issue_session_with_password_rotated_after_verification_wait(tmp_path, monkeypatch):
    import sqlite3
    import threading

    from argon2 import PasswordHasher

    database = tmp_path / "login-password-rotation-race.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password(CURRENT_PASSWORD)
    worker_started = threading.Event()
    original_connect = auth._connect

    def traced_connect():
        connection = original_connect()
        connection.set_trace_callback(
            lambda statement: worker_started.set()
            if statement.lstrip().upper().startswith("BEGIN IMMEDIATE")
            else None
        )
        return connection

    monkeypatch.setattr(auth, "_connect", traced_connect)
    blocker = sqlite3.connect(database, timeout=5)
    outcome = []

    try:
        blocker.execute("BEGIN IMMEDIATE")

        def login_with_old_password():
            outcome.append(auth.authenticate_owner_and_create_session(CURRENT_PASSWORD))

        worker = threading.Thread(target=login_with_old_password)
        worker.start()
        assert worker_started.wait(5)
        new_hash = PasswordHasher().hash(NEW_PASSWORD)
        blocker.execute(
            "UPDATE principal_credentials SET credential_hash = ?, updated_at = ? "
            "WHERE principal_id = ? AND credential_type = 'password'",
            (new_hash, "2026-12-19T00:00:01+00:00", OWNER_PRINCIPAL_ID),
        )
        blocker.execute(
            "UPDATE owner_identity SET password_hash = ? WHERE id = 1", (new_hash,)
        )
        blocker.execute("DELETE FROM auth_sessions")
        blocker.commit()
        worker.join(timeout=5)

        assert not worker.is_alive()
        assert outcome == [None]
        with sqlite3.connect(database) as connection:
            assert connection.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0] == 0
    finally:
        if blocker.in_transaction:
            blocker.rollback()
        blocker.close()



def test_password_rotation_waiting_for_login_revokes_just_created_session(
    tmp_path, monkeypatch
):
    import sqlite3
    import threading

    database = tmp_path / "login-rotation-serialization.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password(CURRENT_PASSWORD)
    login_holds_lock = threading.Event()
    rotation_waiting = threading.Event()
    release_login = threading.Event()
    original_connect = auth._connect

    def traced_connect():
        connection = original_connect()

        def trace(statement):
            normalized = statement.lstrip().upper()
            if (
                threading.current_thread().name == "login-worker"
                and normalized.startswith("INSERT INTO AUTH_SESSIONS")
            ):
                login_holds_lock.set()
                assert release_login.wait(5)
            elif (
                threading.current_thread().name == "rotation-worker"
                and normalized == "BEGIN IMMEDIATE"
            ):
                rotation_waiting.set()

        connection.set_trace_callback(trace)
        return connection

    monkeypatch.setattr(auth, "_connect", traced_connect)
    login_outcome = []
    rotation_errors = []

    def login():
        login_outcome.append(
            auth.authenticate_owner_and_create_session(CURRENT_PASSWORD)
        )

    def rotate_password():
        try:
            auth.set_owner_password(NEW_PASSWORD)
        except (AssertionError, RuntimeError, sqlite3.Error) as exc:
            rotation_errors.append(exc)

    login_worker = threading.Thread(target=login, name="login-worker")
    rotation_worker = threading.Thread(target=rotate_password, name="rotation-worker")
    login_worker.start()

    try:
        assert login_holds_lock.wait(5)
        rotation_worker.start()
        assert rotation_waiting.wait(5)
        # Login owns the SQLite write transaction; rotation must serialize behind it.
        release_login.set()
        login_worker.join(timeout=5)
        rotation_worker.join(timeout=5)

        assert not login_worker.is_alive()
        assert not rotation_worker.is_alive()
        assert rotation_errors == []
        assert len(login_outcome) == 1
        assert login_outcome[0] is not None
        session_token, _ = login_outcome[0]
        assert auth.resolve_session_principal(session_token) is None
        assert auth.verify_owner_password(NEW_PASSWORD)
        assert not auth.verify_owner_password(CURRENT_PASSWORD)
        with sqlite3.connect(database) as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM auth_sessions"
            ).fetchone()[0] == 0
    finally:
        release_login.set()
        login_worker.join(timeout=5)
        if rotation_worker.ident is not None:
            rotation_worker.join(timeout=5)

def test_login_rate_limit_uses_timestamp_after_lock_wait(tmp_path, monkeypatch):
    import sqlite3
    import threading
    from datetime import UTC, datetime, timedelta

    import humanity_os.auth as auth_module

    database = tmp_path / "rate-limit-lock.sqlite3"
    auth = AuthStore(database)
    before_wait = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    after_wait = before_wait + timedelta(minutes=16)

    class TestDateTime(datetime):
        current = before_wait

        @classmethod
        def now(cls, tz=None):
            return cls.current

    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO auth_login_limits VALUES (?, ?, ?, NULL)",
            ("ip:test", before_wait.isoformat(), 5),
        )

    monkeypatch.setattr(auth_module, "datetime", TestDateTime)
    waiting = threading.Event()
    original_connect = auth._connect

    def traced_connect():
        connection = original_connect()
        connection.set_trace_callback(
            lambda statement: waiting.set()
            if statement.strip().upper() == "BEGIN IMMEDIATE"
            else None
        )
        return connection

    monkeypatch.setattr(auth, "_connect", traced_connect)
    blocker = sqlite3.connect(database, timeout=5)
    result = []
    try:
        blocker.execute("BEGIN IMMEDIATE")
        worker = threading.Thread(
            target=lambda: result.append(auth.consume_login_attempts(("ip:test",)))
        )
        worker.start()
        assert waiting.wait(5)
        TestDateTime.current = after_wait
        blocker.commit()
        worker.join(timeout=5)
        assert not worker.is_alive()
        assert result == [0]
        with sqlite3.connect(database) as connection:
            row = connection.execute(
                "SELECT window_started_at, attempts FROM auth_login_limits WHERE bucket_key = ?",
                ("ip:test",),
            ).fetchone()
        assert row == (after_wait.isoformat(), 1)
    finally:
        if blocker.in_transaction:
            blocker.rollback()
        blocker.close()



def test_set_owner_password_timestamps_update_after_lock_wait(tmp_path, monkeypatch):
    import sqlite3
    import threading
    from datetime import UTC, datetime, timedelta

    import humanity_os.auth as auth_module

    database = tmp_path / "owner-password-lock.sqlite3"
    auth = AuthStore(database)
    before_wait = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    after_wait = before_wait + timedelta(minutes=3)

    class TestDateTime(datetime):
        current = before_wait

        @classmethod
        def now(cls, tz=None):
            return cls.current

    monkeypatch.setattr(auth_module, "datetime", TestDateTime)
    waiting = threading.Event()
    original_connect = auth._connect

    def traced_connect():
        connection = original_connect()

        def trace(statement):
            normalized = statement.strip().upper()
            if normalized == "BEGIN IMMEDIATE" or normalized.startswith(
                "INSERT INTO OWNER_IDENTITY"
            ):
                waiting.set()

        connection.set_trace_callback(trace)
        return connection

    monkeypatch.setattr(auth, "_connect", traced_connect)
    blocker = sqlite3.connect(database, timeout=5)
    errors = []

    def set_password():
        try:
            auth.set_owner_password(NEW_PASSWORD)
        except (AssertionError, RuntimeError, sqlite3.Error, ValueError) as exc:
            errors.append(exc)

    worker = threading.Thread(target=set_password)
    try:
        blocker.execute("BEGIN IMMEDIATE")
        worker.start()
        assert waiting.wait(5)
        TestDateTime.current = after_wait
        blocker.commit()
        worker.join(timeout=5)
        assert not worker.is_alive()
        assert errors == []
        with sqlite3.connect(database) as connection:
            owner_updated = connection.execute(
                "SELECT updated_at FROM owner_identity WHERE id = 1"
            ).fetchone()[0]
            credential_updated = connection.execute(
                """SELECT updated_at FROM principal_credentials
                   WHERE principal_id = ? AND credential_type = 'password'""",
                (OWNER_PRINCIPAL_ID,),
            ).fetchone()[0]
        assert owner_updated == after_wait.isoformat()
        assert credential_updated == after_wait.isoformat()
    finally:
        if blocker.in_transaction:
            blocker.rollback()
        blocker.close()
        worker.join(timeout=5)


def test_session_request_resolves_expiry_principal_and_csrf_together(tmp_path, monkeypatch):
    import sqlite3
    from datetime import UTC, datetime, timedelta

    import humanity_os.auth as auth_module

    database = tmp_path / "atomic-session-request.sqlite3"
    auth = AuthStore(database)
    token, csrf = auth.create_session(OWNER_PRINCIPAL_ID)
    fixed_now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)

    class TestDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_now

    monkeypatch.setattr(auth_module, "datetime", TestDateTime)

    assert auth.resolve_session_request(token, csrf) == (OWNER_PRINCIPAL_ID, True)
    assert auth.resolve_session_request(token, "wrong-csrf") == (OWNER_PRINCIPAL_ID, False)
    assert auth.resolve_session_request(token) == (OWNER_PRINCIPAL_ID, False)

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE auth_sessions SET expires_at = ? WHERE token_hash = ?",
            ((fixed_now - timedelta(microseconds=1)).isoformat(), auth._digest(token)),
        )
    assert auth.resolve_session_request(token, csrf) is None

    # A valid CSRF hash cannot authenticate a session for a disabled principal.
    second_principal = "principal:atomic-session-disabled"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Disabled principal', 'active', ?)""",
            (second_principal, fixed_now.isoformat()),
        )
    second_token, second_csrf = auth.create_session(second_principal)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?", (second_principal,)
        )
    assert auth.resolve_session_request(second_token, second_csrf) is None


def test_unsafe_session_request_uses_atomic_csrf_resolution(tmp_path, monkeypatch):
    app, client, csrf = _signed_in(tmp_path)
    auth = app.state.auth_store
    calls = []
    original = auth.resolve_session_request

    def traced(token, supplied_csrf=None):
        calls.append((token, supplied_csrf))
        return original(token, supplied_csrf)

    monkeypatch.setattr(auth, "resolve_session_request", traced)
    denied = client.post("/auth/sessions/others")
    assert denied.status_code in {403, 405}
    assert len(calls) == 1
    assert calls[0][1] is None

    calls.clear()
    response = client.delete(
        "/auth/sessions/others", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0][1] == csrf
