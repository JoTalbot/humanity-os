import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.enrollment import EnrollmentError, EnrollmentStore
from humanity_os.memory import MemoryStore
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

    proposal = MemoryStore(database).create_proposal(
        title="Human approval remains available",
        content="An active human owner can finalize this decision.",
        rationale="Positive service-boundary control.",
        actor="agent:curator",
        actor_id=None,
        actor_kind="system",
        principal_id=None,
    )
    approved = MemoryStore(database).approve(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert approved["status"] == "active"

    reviewer_proposal = MemoryStore(database).create_proposal(
        title="Explicit reviewer approval remains available",
        content="An explicitly granted human reviewer can finalize this decision.",
        rationale="Positive reviewer capability control.",
        actor="agent:curator",
        actor_id=None,
        actor_kind="system",
        principal_id=None,
    )
    reviewer_approved = MemoryStore(database).approve(
        reviewer_proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id="principal:human-reviewer",
        principal_id="principal:human-reviewer",
    )
    assert reviewer_approved["status"] == "active"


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



def test_service_principal_cannot_approve_or_reject_memory_proposals(tmp_path):
    database = _database_with_service_owner(tmp_path)
    memory = MemoryStore(database)
    approved_candidate = memory.create_proposal(
        title="Agent approval must remain pending",
        content="A service principal cannot finalize a human-governed decision.",
        rationale="Direct store boundary regression.",
        actor="agent:curator",
        actor_id=None,
        actor_kind="system",
        principal_id=None,
    )
    rejected_candidate = memory.create_proposal(
        title="Agent rejection must remain pending",
        content="A service principal cannot reject a human-governed decision.",
        rationale="Direct store boundary regression.",
        actor="agent:curator",
        actor_id=None,
        actor_kind="system",
        principal_id=None,
    )

    with sqlite3.connect(database) as connection:
        before = {
            "proposals": connection.execute(
                "SELECT id, status, reviewed_at, approved_memory_id FROM memory_proposals ORDER BY id"
            ).fetchall(),
            "memories": connection.execute(
                "SELECT id, proposal_id FROM memory_items ORDER BY id"
            ).fetchall(),
            "events": connection.execute(
                "SELECT proposal_id, memory_id, event_type, actor FROM memory_events ORDER BY rowid"
            ).fetchall(),
            "authorship": connection.execute(
                """SELECT resource_type, resource_id, actor_kind, actor_id
                   FROM resource_authorship
                   WHERE resource_type IN ('memory_items', 'memory_events')
                   ORDER BY resource_type, resource_id"""
            ).fetchall(),
        }

    with pytest.raises(PermissionError):
        memory.approve(
            approved_candidate["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id="principal:service-agent",
            principal_id="principal:service-agent",
        )
    with pytest.raises(PermissionError):
        memory.reject(
            rejected_candidate["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id="principal:service-agent",
            principal_id="principal:service-agent",
        )

    with sqlite3.connect(database) as connection:
        after = {
            "proposals": connection.execute(
                "SELECT id, status, reviewed_at, approved_memory_id FROM memory_proposals ORDER BY id"
            ).fetchall(),
            "memories": connection.execute(
                "SELECT id, proposal_id FROM memory_items ORDER BY id"
            ).fetchall(),
            "events": connection.execute(
                "SELECT proposal_id, memory_id, event_type, actor FROM memory_events ORDER BY rowid"
            ).fetchall(),
            "authorship": connection.execute(
                """SELECT resource_type, resource_id, actor_kind, actor_id
                   FROM resource_authorship
                   WHERE resource_type IN ('memory_items', 'memory_events')
                   ORDER BY resource_type, resource_id"""
            ).fetchall(),
        }
    assert after == before
    assert memory.get_proposal(approved_candidate["id"], principal_id=None)["status"] == "pending_review"
    assert memory.get_proposal(rejected_candidate["id"], principal_id=None)["status"] == "pending_review"


def test_direct_capability_revocation_requires_active_human_owner_or_admin(tmp_path):
    database = _database_with_service_owner(tmp_path)
    authorizer = WorkspaceAuthorizer(database)
    grant_id = authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        "principal:human-reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )

    with sqlite3.connect(database) as connection:
        before = connection.execute(
            """SELECT id, workspace_id, principal_id, capability,
                      granted_by_principal_id, revoked_at, revoked_by_principal_id
               FROM workspace_capability_grants WHERE id = ?""",
            (grant_id,),
        ).fetchone()

    # A service identity with a forged Owner-shaped membership cannot revoke
    # a human reviewer's grant through the lower-level authorizer helper.
    with pytest.raises(sqlite3.IntegrityError, match="active owner or admin"):
        authorizer.revoke_capability(grant_id, "principal:service-agent")

    # A human reviewer is not an administrator and cannot revoke peer grants.
    with pytest.raises(sqlite3.IntegrityError, match="active owner or admin"):
        authorizer.revoke_capability(grant_id, "principal:human-reviewer")

    with sqlite3.connect(database) as connection:
        after_denials = connection.execute(
            """SELECT id, workspace_id, principal_id, capability,
                      granted_by_principal_id, revoked_at, revoked_by_principal_id
               FROM workspace_capability_grants WHERE id = ?""",
            (grant_id,),
        ).fetchone()
    assert after_denials == before
    assert authorizer.require_capability(
        "principal:human-reviewer", OWNER_WORKSPACE_ID, "memory:approve"
    ).role == "reviewer"

    # Positive control: the active human owner can revoke the exact grant.
    authorizer.revoke_capability(grant_id, OWNER_PRINCIPAL_ID)
    with sqlite3.connect(database) as connection:
        revoked = connection.execute(
            """SELECT revoked_at, revoked_by_principal_id
               FROM workspace_capability_grants WHERE id = ?""",
            (grant_id,),
        ).fetchone()
    assert revoked[0] is not None
    assert revoked[1] == OWNER_PRINCIPAL_ID
    with pytest.raises(WorkspaceAccessDenied, match="does not have capability"):
        authorizer.require_capability(
            "principal:human-reviewer", OWNER_WORKSPACE_ID, "memory:approve"
        )

def test_direct_capability_revocation_accepts_active_human_admin_and_rejects_inactive_admins(
    tmp_path,
):
    database = _database_with_service_owner(tmp_path)
    authorizer = WorkspaceAuthorizer(database)
    grant_id = authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        "principal:human-reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )

    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, ?, '2026-12-31T00:00:00+00:00')""",
            [
                ("principal:active-admin", "Active Admin", "active"),
                ("principal:suspended-principal-admin", "Suspended Principal", "suspended"),
                ("principal:suspended-membership-admin", "Suspended Membership", "active"),
            ],
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'admin', ?, '2026-12-31T00:00:00+00:00')""",
            [
                (
                    "membership:active-admin",
                    OWNER_WORKSPACE_ID,
                    "principal:active-admin",
                    "active",
                ),
                (
                    "membership:suspended-principal-admin",
                    OWNER_WORKSPACE_ID,
                    "principal:suspended-principal-admin",
                    "active",
                ),
                (
                    "membership:suspended-membership-admin",
                    OWNER_WORKSPACE_ID,
                    "principal:suspended-membership-admin",
                    "suspended",
                ),
            ],
        )
        before = connection.execute(
            """SELECT revoked_at, revoked_by_principal_id
               FROM workspace_capability_grants WHERE id = ?""",
            (grant_id,),
        ).fetchone()

    for principal_id in (
        "principal:suspended-principal-admin",
        "principal:suspended-membership-admin",
    ):
        with pytest.raises(sqlite3.IntegrityError, match="active owner or admin"):
            authorizer.revoke_capability(grant_id, principal_id)

    with sqlite3.connect(database) as connection:
        after_denials = connection.execute(
            """SELECT revoked_at, revoked_by_principal_id
               FROM workspace_capability_grants WHERE id = ?""",
            (grant_id,),
        ).fetchone()
    assert after_denials == before

    # Admin is an explicitly supported human administrator, not only Owner.
    authorizer.revoke_capability(grant_id, "principal:active-admin")
    with sqlite3.connect(database) as connection:
        revoked = connection.execute(
            """SELECT revoked_at, revoked_by_principal_id
               FROM workspace_capability_grants WHERE id = ?""",
            (grant_id,),
        ).fetchone()
    assert revoked[0] is not None
    assert revoked[1] == "principal:active-admin"

def test_direct_reviewer_capability_grant_and_revoke_are_audited_with_human_actor(
    tmp_path,
):
    database = _database_with_service_owner(tmp_path)
    authorizer = WorkspaceAuthorizer(database)

    grant_id = authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        "principal:human-reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )
    authorizer.revoke_capability(grant_id, OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        events = connection.execute(
            """SELECT event_type, subject, workspace_id
               FROM auth_audit_events
               ORDER BY id"""
        ).fetchall()
        authorship = connection.execute(
            """SELECT resource_type, resource_id, workspace_id, actor_kind, actor_id
               FROM resource_authorship
               WHERE resource_type = 'auth_audit_events'
               ORDER BY resource_id"""
        ).fetchall()

    assert events == [
        ("reviewer_capability_granted", OWNER_WORKSPACE_ID, OWNER_WORKSPACE_ID),
        ("reviewer_capability_revoked", OWNER_WORKSPACE_ID, OWNER_WORKSPACE_ID),
    ]
    assert len(authorship) == 2
    assert [row[2:] for row in authorship] == [
        (OWNER_WORKSPACE_ID, "human", OWNER_PRINCIPAL_ID),
        (OWNER_WORKSPACE_ID, "human", OWNER_PRINCIPAL_ID),
    ]

def test_direct_capability_helpers_fail_closed_without_authorship_audit_schema(tmp_path):
    database = _database_with_service_owner(tmp_path)
    authorizer = WorkspaceAuthorizer(database)
    existing_grant = authorizer.grant_reviewer_capability(
        OWNER_WORKSPACE_ID,
        "principal:human-reviewer",
        "memory:approve",
        OWNER_PRINCIPAL_ID,
    )

    with sqlite3.connect(database) as connection:
        before_events = connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events"
        ).fetchone()[0]
        connection.execute("DROP TABLE resource_authorship")

    with pytest.raises(WorkspaceAccessDenied, match="Resource authorship audit schema"):
        authorizer.grant_reviewer_capability(
            OWNER_WORKSPACE_ID,
            "principal:human-reviewer",
            "conflicts:resolve",
            OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(WorkspaceAccessDenied, match="Resource authorship audit schema"):
        authorizer.revoke_capability(existing_grant, OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM workspace_capability_grants"
        ).fetchone()[0] == 1
        revoked_at = connection.execute(
            "SELECT revoked_at FROM workspace_capability_grants WHERE id = ?",
            (existing_grant,),
        ).fetchone()[0]
        assert revoked_at is None
        assert connection.execute(
            "SELECT COUNT(*) FROM auth_audit_events"
        ).fetchone()[0] == before_events
