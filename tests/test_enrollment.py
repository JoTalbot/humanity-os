import sqlite3
from datetime import timedelta

import pytest

from humanity_os.auth import AuthStore
from humanity_os.enrollment import EnrollmentError, EnrollmentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _stores(tmp_path):
    database = tmp_path / "enrollment.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password("owner password long enough")
    return database, EnrollmentStore(database)


def test_invitation_token_is_single_use_and_only_digest_is_stored(tmp_path):
    database, enrollment = _stores(tmp_path)
    invitation = enrollment.create_invitation(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "editor"
    )

    with sqlite3.connect(database) as connection:
        stored = connection.execute(
            "SELECT token_hash, consumed_at FROM workspace_invitations WHERE id = ?",
            (invitation["id"],),
        ).fetchone()
    assert stored[0] != invitation["token"]
    assert len(stored[0]) == 64
    assert stored[1] is None

    account = enrollment.accept_invitation(
        invitation["token"], "alice.editor", "Alice Editor",
        "a secure account password",
    )
    assert account["handle"] == "alice.editor"
    assert account["workspace_id"] == OWNER_WORKSPACE_ID
    assert account["role"] == "editor"
    assert enrollment.verify_handle_password(
        "ALICE.EDITOR", "a secure account password"
    ) == account["principal_id"]
    assert enrollment.verify_handle_password(
        "alice.editor", "incorrect password"
    ) is None

    with pytest.raises(EnrollmentError, match="already used"):
        enrollment.accept_invitation(
            invitation["token"], "another.user", "Another User",
            "another secure password",
        )


def test_only_active_workspace_owner_can_create_list_or_revoke_invitations(tmp_path):
    database, enrollment = _stores(tmp_path)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:member', 'human', 'Member', 'active', '2026-12-07T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:member', ?, 'principal:member', 'admin', 'active',
                         '2026-12-07T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )

    with pytest.raises(PermissionError, match="owner"):
        enrollment.create_invitation(
            OWNER_WORKSPACE_ID, "principal:member", "viewer"
        )
    invitation = enrollment.create_invitation(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "viewer"
    )
    with pytest.raises(PermissionError, match="owner"):
        enrollment.list_invitations(OWNER_WORKSPACE_ID, "principal:member")
    assert enrollment.revoke_invitation(
        invitation["id"], OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID
    ) is True
    assert enrollment.revoke_invitation(
        invitation["id"], OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID
    ) is False
    with pytest.raises(EnrollmentError, match="already used"):
        enrollment.accept_invitation(
            invitation["token"], "revoked.user", "Revoked User",
            "a secure account password",
        )


def test_invitation_expiry_and_role_validation_fail_closed(tmp_path):
    database, enrollment = _stores(tmp_path)
    with pytest.raises(EnrollmentError, match="lifetime"):
        enrollment.create_invitation(
            OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "viewer",
            lifetime=timedelta(days=31),
        )
    with pytest.raises(EnrollmentError, match="role"):
        enrollment.create_invitation(
            OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "superuser",
        )

    invitation = enrollment.create_invitation(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "reviewer"
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_invitations SET expires_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00+00:00", invitation["id"]),
        )
    with pytest.raises(EnrollmentError, match="invalid, expired"):
        enrollment.accept_invitation(
            invitation["token"], "expired.user", "Expired User",
            "a secure account password",
        )


def test_duplicate_handle_does_not_consume_second_invitation(tmp_path):
    _, enrollment = _stores(tmp_path)
    first = enrollment.create_invitation(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "viewer"
    )
    second = enrollment.create_invitation(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "editor"
    )
    enrollment.accept_invitation(
        first["token"], "same.handle", "First Account",
        "first secure account password",
    )
    with pytest.raises(EnrollmentError, match="already in use"):
        enrollment.accept_invitation(
            second["token"], "SAME.HANDLE", "Second Account",
            "second secure account password",
        )
    # The failed attempt rolls back as one transaction, leaving the invite usable.
    account = enrollment.accept_invitation(
        second["token"], "different.handle", "Second Account",
        "second secure account password",
    )
    assert account["role"] == "editor"


def test_non_owner_cannot_invite_even_if_admin_membership_is_active(tmp_path):
    database, enrollment = _stores(tmp_path)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:admin', 'human', 'Admin', 'active', '2026-12-07T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:admin', ?, 'principal:admin', 'admin', 'active',
                         '2026-12-07T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )
    with pytest.raises(PermissionError, match="owner"):
        enrollment.create_invitation(
            OWNER_WORKSPACE_ID, "principal:admin", "editor"
        )
