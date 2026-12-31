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
