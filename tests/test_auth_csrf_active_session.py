import sqlite3
from datetime import UTC, datetime, timedelta

from humanity_os.auth import AuthStore
from humanity_os.schema import OWNER_PRINCIPAL_ID


def test_csrf_validation_rejects_expired_or_inactive_principal_sessions(tmp_path):
    database = tmp_path / "csrf-session-state.sqlite3"
    auth = AuthStore(database)
    token, csrf = auth.create_session()

    assert auth.validate_csrf(token, csrf) is True

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )

    assert auth.validate_csrf(token, csrf) is False

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'active' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            "UPDATE auth_sessions SET expires_at = ? WHERE token_hash = ?",
            (
                (datetime.now(UTC) - timedelta(seconds=1)).isoformat(),
                auth._digest(token),
            ),
        )

    assert auth.validate_csrf(token, csrf) is False
