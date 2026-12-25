import sqlite3

from humanity_os.auth import AuthStore
from humanity_os.enrollment import EnrollmentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _second_workspace(tmp_path):
    database = tmp_path / "workspace-audit.sqlite3"
    auth = AuthStore(database)
    auth.set_owner_password("owner password long enough")
    workspace_id = "workspace:audit-target"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'audit-target', 'Audit Target', 'shared', 'workspace', ?, ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, "2026-12-15T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:audit-owner', ?, ?, 'owner', 'active', ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, "2026-12-15T00:00:00+00:00"),
        )
    return database, auth, EnrollmentStore(database), workspace_id


def test_enrollment_audit_events_are_scoped_to_the_workspace(tmp_path):
    database, auth, enrollment, workspace_id = _second_workspace(tmp_path)

    invitation = enrollment.create_invitation(
        workspace_id, OWNER_PRINCIPAL_ID, "reviewer"
    )
    accepted = enrollment.accept_invitation(
        invitation["token"], "audit.reviewer", "Audit Reviewer",
        "reviewer account password",
    )
    assert enrollment.revoke_invitation(
        enrollment.create_invitation(
            workspace_id, OWNER_PRINCIPAL_ID, "viewer"
        )["id"],
        workspace_id,
        OWNER_PRINCIPAL_ID,
    )

    grant_id = enrollment.grant_reviewer_capability(
        workspace_id, OWNER_PRINCIPAL_ID, accepted["principal_id"], "memory:approve"
    )
    assert enrollment.revoke_reviewer_capability(
        workspace_id, OWNER_PRINCIPAL_ID, accepted["principal_id"], grant_id
    )

    # Re-grant and suspend the reviewer to cover capability revocation caused
    # by a membership transition, as well as the membership audit event.
    enrollment.grant_reviewer_capability(
        workspace_id, OWNER_PRINCIPAL_ID, accepted["principal_id"], "memory:approve"
    )
    assert enrollment.update_membership(
        workspace_id, OWNER_PRINCIPAL_ID, accepted["principal_id"],
        role="reviewer", status="suspended",
    )

    expected = {
        "workspace_invitation_created",
        "workspace_invitation_accepted",
        "workspace_invitation_revoked",
        "reviewer_capability_granted",
        "reviewer_capability_revoked",
        "reviewer_capabilities_revoked_on_membership_change",
        "workspace_membership_updated",
    }
    with sqlite3.connect(database) as connection:
        target_rows = connection.execute(
            "SELECT event_type, workspace_id FROM auth_audit_events WHERE event_type LIKE 'workspace_%' "
            "OR event_type LIKE 'reviewer_%'"
        ).fetchall()
    target_events = {event_type for event_type, scope in target_rows if scope == workspace_id}
    assert expected <= target_events
    assert all(scope == workspace_id for event_type, scope in target_rows if event_type in expected)

    target_listing = auth.list_audit_events(workspace_id=workspace_id)
    owner_listing = auth.list_audit_events(workspace_id=OWNER_WORKSPACE_ID)
    assert expected <= {row["event_type"] for row in target_listing}
    assert not (expected & {row["event_type"] for row in owner_listing})


def test_enrollment_mutation_fails_closed_when_audit_scope_column_is_missing(tmp_path):
    import pytest

    database, _auth, enrollment, workspace_id = _second_workspace(tmp_path)
    with sqlite3.connect(database) as connection:
        connection.execute("ALTER TABLE auth_audit_events DROP COLUMN workspace_id")
        invitations_before = connection.execute(
            "SELECT id, token_hash, workspace_id, role, invited_by_principal_id, "
            "created_at, expires_at FROM workspace_invitations ORDER BY id"
        ).fetchall()
        audit_before = connection.execute(
            "SELECT id, occurred_at, event_type, subject FROM auth_audit_events ORDER BY id"
        ).fetchall()

    with pytest.raises(PermissionError, match="Authentication audit workspace scope is unavailable"):
        enrollment.create_invitation(workspace_id, OWNER_PRINCIPAL_ID, "reviewer")

    with sqlite3.connect(database) as connection:
        invitations_after = connection.execute(
            "SELECT id, token_hash, workspace_id, role, invited_by_principal_id, "
            "created_at, expires_at FROM workspace_invitations ORDER BY id"
        ).fetchall()
        audit_after = connection.execute(
            "SELECT id, occurred_at, event_type, subject FROM auth_audit_events ORDER BY id"
        ).fetchall()

    assert invitations_after == invitations_before
    assert audit_after == audit_before
