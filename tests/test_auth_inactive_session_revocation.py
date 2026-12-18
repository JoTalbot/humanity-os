import sqlite3

from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_suspending_principal_permanently_revokes_all_issued_sessions(tmp_path):
    database = tmp_path / "inactive-session-revocation.sqlite3"
    app = create_app(str(database))
    principal_id = "principal:session-suspension"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Session suspension', 'active',
                       '2026-12-18T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', '2026-12-18T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id),
        )

    auth = app.state.auth_store
    current, _ = auth.create_session(principal_id)
    another, _ = auth.create_session(principal_id)

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (principal_id,),
        )

    assert auth.resolve_session_principal(current) is None
    with sqlite3.connect(database) as connection:
        remaining = connection.execute(
            "SELECT COUNT(*) FROM auth_sessions WHERE principal_id = ?",
            (principal_id,),
        ).fetchone()[0]
    assert remaining == 0

    # Re-enabling the principal must not resurrect credentials issued earlier.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'active' WHERE id = ?",
            (principal_id,),
        )

    assert auth.resolve_session_principal(current) is None
    assert auth.resolve_session_principal(another) is None
