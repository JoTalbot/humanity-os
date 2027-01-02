import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.enrollment import EnrollmentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _create_agent_owner(database):
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:agent-owner', 'service', 'Agent service principal', 'active',
                   '2026-12-31T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:agent-owner', 'agent-owner', 'Agent owner workspace',
                   'shared', 'workspace', ?, '2026-12-31T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:agent-owner', 'workspace:agent-owner',
                   'principal:agent-owner', 'owner', 'active',
                   '2026-12-31T00:00:00+00:00'
               )"""
        )
    return EnrollmentStore(database)


def test_agent_principal_cannot_use_owner_only_enrollment_service_methods(tmp_path):
    database = tmp_path / "agent-owner-enrollment.sqlite3"
    enrollment = _create_agent_owner(database)

    # A membership row alone must not turn an agent identity into a human
    # authority, even if corrupt or manually provisioned state labels it owner.
    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.list_members("workspace:agent-owner", "principal:agent-owner")

    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.create_invitation(
            "workspace:agent-owner", "principal:agent-owner", "viewer"
        )

    with sqlite3.connect(database) as connection:
        invitation_count = connection.execute(
            "SELECT COUNT(*) FROM workspace_invitations"
        ).fetchone()[0]
    assert invitation_count == 0


def test_human_workspace_owner_retains_enrollment_authority(tmp_path):
    database = tmp_path / "human-owner-enrollment.sqlite3"
    create_app(str(database))
    enrollment = EnrollmentStore(database)

    members = enrollment.list_members(OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID)

    assert any(
        item["principal_id"] == OWNER_PRINCIPAL_ID
        and item["role"] == "owner"
        and item["membership_status"] == "active"
        for item in members
    )


def test_service_principal_cannot_read_owner_only_enrollment_data(tmp_path):
    database = tmp_path / "agent-owner-enrollment-read-denial.sqlite3"
    enrollment = _create_agent_owner(database)
    workspace_id = "workspace:agent-owner"
    reviewer_id = "principal:human-reviewer"

    # Give a real human owner and reviewer valid rows, then create sensitive
    # enrollment data through the supported human-owner service boundary.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:human-owner', ?, ?, 'owner', 'active',
                   '2027-01-01T00:00:00+00:00'
               )""",
            (workspace_id, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', 'Reviewer', 'active',
                         '2027-01-01T00:00:00+00:00')""",
            (reviewer_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:human-reviewer', ?, ?, 'reviewer', 'active',
                   '2027-01-01T00:00:00+00:00'
               )""",
            (workspace_id, reviewer_id),
        )

    invitation = enrollment.create_invitation(
        workspace_id, OWNER_PRINCIPAL_ID, "viewer"
    )
    grant_id = enrollment.grant_reviewer_capability(
        workspace_id, OWNER_PRINCIPAL_ID, reviewer_id, "memory:approve"
    )

    # Positive controls ensure the records exist and remain visible to their
    # legitimate human owner before checking the forged service-owner identity.
    invitations = enrollment.list_invitations(workspace_id, OWNER_PRINCIPAL_ID)
    grants = enrollment.list_reviewer_capabilities(
        workspace_id, OWNER_PRINCIPAL_ID, reviewer_id
    )
    assert [item["id"] for item in invitations] == [invitation["id"]]
    assert [item["id"] for item in grants] == [grant_id]

    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.list_invitations(workspace_id, "principal:agent-owner")
    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.list_reviewer_capabilities(
            workspace_id, "principal:agent-owner", reviewer_id
        )

@pytest.mark.parametrize("revocation", ["membership", "principal"])
def test_inactive_human_owner_cannot_read_owner_only_enrollment_data(
    tmp_path, revocation
):
    database = tmp_path / f"revoked-human-owner-{revocation}.sqlite3"
    enrollment = _create_agent_owner(database)
    workspace_id = "workspace:agent-owner"
    owner_id = "principal:human-owner"
    backup_owner_id = "principal:human-owner-backup"
    reviewer_id = "principal:human-reviewer"

    # Keep a second active human owner so the database's last-owner invariant
    # remains satisfied while the original owner's authority is withdrawn.
    with sqlite3.connect(database) as connection:
        for principal_id, name in (
            (owner_id, "Human Owner"),
            (backup_owner_id, "Backup Human Owner"),
            (reviewer_id, "Human Reviewer"),
        ):
            connection.execute(
                """INSERT INTO principals(id, kind, display_name, status, created_at)
                   VALUES (?, 'human', ?, 'active', '2027-01-02T00:00:00+00:00')""",
                (principal_id, name),
            )
        for principal_id, role in (
            (owner_id, "owner"),
            (backup_owner_id, "owner"),
            (reviewer_id, "reviewer"),
        ):
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (?, ?, ?, ?, 'active', '2027-01-02T00:00:00+00:00')""",
                (f"membership:{principal_id}", workspace_id, principal_id, role),
            )

    invitation = enrollment.create_invitation(workspace_id, owner_id, "viewer")
    grant_id = enrollment.grant_reviewer_capability(
        workspace_id, owner_id, reviewer_id, "memory:approve"
    )

    with sqlite3.connect(database) as connection:
        if revocation == "membership":
            connection.execute(
                """UPDATE workspace_memberships SET status = 'suspended'
                   WHERE workspace_id = ? AND principal_id = ?""",
                (workspace_id, owner_id),
            )
        else:
            connection.execute(
                "UPDATE principals SET status = 'suspended' WHERE id = ?",
                (owner_id,),
            )

    # An old owner ID must not retain read authority after either membership
    # revocation or principal suspension, even though its old owner row remains.
    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.list_members(workspace_id, owner_id)
    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.list_invitations(workspace_id, owner_id)
    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.list_reviewer_capabilities(workspace_id, owner_id, reviewer_id)

    # Revoking one owner's authority must not break the remaining active human
    # owner's access to the same records.
    assert any(
        item["id"] == invitation["id"]
        for item in enrollment.list_invitations(workspace_id, backup_owner_id)
    )
    assert [
        item["id"]
        for item in enrollment.list_reviewer_capabilities(
            workspace_id, backup_owner_id, reviewer_id
        )
    ] == [grant_id]
    assert any(
        item["principal_id"] == owner_id
        for item in enrollment.list_members(workspace_id, backup_owner_id)
    )
