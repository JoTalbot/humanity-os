import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.enrollment import EnrollmentError, EnrollmentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.workspaces import WorkspaceAccessDenied, WorkspaceAuthorizer


def _database_with_service_owner(tmp_path):
    database = tmp_path / "agent-human-authority.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:service-agent', 'service', 'Service Agent', 'active',
                       '2026-12-31T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:service-agent-owner', ?, 'principal:service-agent',
                         'owner', 'active', '2026-12-31T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:human-reviewer', 'human', 'Human Reviewer', 'active',
                       '2026-12-31T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:human-reviewer', ?, 'principal:human-reviewer',
                         'reviewer', 'active', '2026-12-31T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:service-reviewer', 'service', 'Service Reviewer', 'active',
                       '2026-12-31T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:service-reviewer', ?, 'principal:service-reviewer',
                         'reviewer', 'active', '2026-12-31T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )
    return database


def test_service_principal_cannot_create_invitation_or_grant_reviewer_authority(tmp_path):
    database = _database_with_service_owner(tmp_path)
    enrollment = EnrollmentStore(database)
    authorizer = WorkspaceAuthorizer(database)

    with sqlite3.connect(database) as connection:
        before_invitations = connection.execute(
            "SELECT COUNT(*) FROM workspace_invitations"
        ).fetchone()[0]
        before_grants = connection.execute(
            "SELECT COUNT(*) FROM workspace_capability_grants"
        ).fetchone()[0]
        before_audit = connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events"
        ).fetchone()[0]

    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.create_invitation(
            OWNER_WORKSPACE_ID, "principal:service-agent", "viewer"
        )
    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            "principal:service-agent",
            "principal:human-reviewer",
            "memory:approve",
        )
    with pytest.raises(WorkspaceAccessDenied, match="active human"):
        authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            "principal:human-reviewer",
            "memory:approve",
            "principal:service-agent",
        )
    with pytest.raises(EnrollmentError, match="active membership"):
        enrollment.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            OWNER_PRINCIPAL_ID,
            "principal:service-reviewer",
            "memory:approve",
        )
    with pytest.raises(WorkspaceAccessDenied, match="active human reviewer"):
        authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            "principal:service-reviewer",
            "memory:approve",
            OWNER_PRINCIPAL_ID,
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM workspace_invitations"
        ).fetchone()[0] == before_invitations
        assert connection.execute(
            "SELECT COUNT(*) FROM workspace_capability_grants"
        ).fetchone()[0] == before_grants
        assert connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events"
        ).fetchone()[0] == before_audit

    # Even a stale/forged persisted grant must not let a service principal
    # exercise a human-only approval capability.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspace_capability_grants(
                   id, workspace_id, principal_id, capability,
                   granted_by_principal_id, granted_at, revoked_at
               ) VALUES ('grant:service-reviewer', ?, 'principal:service-reviewer',
                         'memory:approve', ?, '2026-12-31T00:00:00+00:00', NULL)""",
            (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        )
    with pytest.raises(WorkspaceAccessDenied, match="Human principal"):
        authorizer.require_capability(
            "principal:service-reviewer", OWNER_WORKSPACE_ID, "memory:approve"
        )

def test_active_human_owner_retains_supported_invitation_and_reviewer_grant(tmp_path):
    database = _database_with_service_owner(tmp_path)
    enrollment = EnrollmentStore(database)
    authorizer = WorkspaceAuthorizer(database)

    invitation = enrollment.create_invitation(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "viewer"
    )
    assert invitation["token"]

    grant_id = authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        "principal:human-reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )
    assert grant_id.startswith("grant:")
    assert authorizer.require_capability(
        "principal:human-reviewer", OWNER_WORKSPACE_ID, "memory:approve"
    ).role == "reviewer"


def test_service_principal_cannot_revoke_invitations_grants_or_change_memberships(tmp_path):
    database = _database_with_service_owner(tmp_path)
    enrollment = EnrollmentStore(database)
    invitation = enrollment.create_invitation(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "viewer"
    )
    grant_id = enrollment.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        OWNER_PRINCIPAL_ID,
        "principal:human-reviewer",
        "memory:approve",
    )

    with sqlite3.connect(database) as connection:
        before_membership = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = 'principal:human-reviewer'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()
        before_grant = connection.execute(
            "SELECT revoked_at FROM workspace_capability_grants WHERE id = ?",
            (grant_id,),
        ).fetchone()
        before_invitation = connection.execute(
            "SELECT consumed_at FROM workspace_invitations WHERE id = ?",
            (invitation["id"],),
        ).fetchone()
        before_audit = connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events"
        ).fetchone()[0]

    # A service identity with a forged active Owner-shaped membership must
    # still fail at each direct EnrollmentStore mutation boundary.
    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.revoke_invitation(
            invitation["id"], OWNER_WORKSPACE_ID, "principal:service-agent"
        )
    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.revoke_reviewer_capability(
            OWNER_WORKSPACE_ID,
            "principal:service-agent",
            "principal:human-reviewer",
            grant_id,
        )
    with pytest.raises(PermissionError, match="active workspace owner"):
        enrollment.update_membership(
            OWNER_WORKSPACE_ID,
            "principal:service-agent",
            "principal:human-reviewer",
            role="viewer",
            status="suspended",
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = 'principal:human-reviewer'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone() == before_membership
        assert connection.execute(
            "SELECT revoked_at FROM workspace_capability_grants WHERE id = ?",
            (grant_id,),
        ).fetchone() == before_grant
        assert connection.execute(
            "SELECT consumed_at FROM workspace_invitations WHERE id = ?",
            (invitation["id"],),
        ).fetchone() == before_invitation
        assert connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events"
        ).fetchone()[0] == before_audit
