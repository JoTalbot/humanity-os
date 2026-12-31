import sqlite3

import pytest

from humanity_os.auth import AuthStore
from humanity_os.enrollment import EnrollmentError, EnrollmentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_suspended_principal_does_not_count_as_an_active_workspace_owner(tmp_path):
    database = tmp_path / "suspended-owner.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password("owner password long enough")
    enrollment = EnrollmentStore(database)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (
                   'principal:suspended-owner', 'human', 'Suspended Owner',
                   'suspended', '2026-12-31T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:suspended-owner', ?, 'principal:suspended-owner',
                   'owner', 'active', '2026-12-31T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    # An active membership alone is insufficient: its principal is suspended,
    # so the current human owner is still the last active owner.
    with pytest.raises(EnrollmentError, match="at least one active owner"):
        enrollment.update_membership(
            OWNER_WORKSPACE_ID,
            OWNER_PRINCIPAL_ID,
            OWNER_PRINCIPAL_ID,
            role="admin",
            status="active",
        )

    with sqlite3.connect(database) as connection:
        owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = ?""",
            (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        ).fetchone()
        connection.execute(
            "UPDATE principals SET status = 'active' WHERE id = ?",
            ("principal:suspended-owner",),
        )

    assert owner == ("owner", "active")

    # Once the second principal is active, demoting the original owner is safe.
    assert enrollment.update_membership(
        OWNER_WORKSPACE_ID,
        OWNER_PRINCIPAL_ID,
        OWNER_PRINCIPAL_ID,
        role="admin",
        status="active",
    ) is True
