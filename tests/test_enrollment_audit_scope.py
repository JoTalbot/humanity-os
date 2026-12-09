import sqlite3

from humanity_os.app import create_app
from humanity_os.enrollment import EnrollmentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_enrollment_audit_events_are_scoped_to_their_workspace(tmp_path):
    database = tmp_path / "enrollment-audit-scope.sqlite3"
    app = create_app(str(database))
    auth = app.state.auth_store
    auth.set_owner_password("owner password long enough")
    enrollment = EnrollmentStore(database)
    workspace_id = "workspace:collaboration-audit"
    now = "2026-12-08T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, created_by_principal_id, created_at
               ) VALUES (?, 'collaboration-audit', 'Collaboration Audit', 'shared', ?, ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:audit-owner', ?, ?, 'owner', 'active', ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, now),
        )

    accepted_editor_invitation = enrollment.create_invitation(
        workspace_id, OWNER_PRINCIPAL_ID, "editor"
    )
    editor = enrollment.accept_invitation(
        accepted_editor_invitation["token"], "audit.editor", "Audit Editor",
        "audit editor secure password",
    )
    revoked_invitation = enrollment.create_invitation(
        workspace_id, OWNER_PRINCIPAL_ID, "viewer"
    )
    assert enrollment.revoke_invitation(
        revoked_invitation["id"], workspace_id, OWNER_PRINCIPAL_ID
    )

    reviewer_invitation = enrollment.create_invitation(
        workspace_id, OWNER_PRINCIPAL_ID, "reviewer"
    )
    reviewer = enrollment.accept_invitation(
        reviewer_invitation["token"], "audit.reviewer", "Audit Reviewer",
        "audit reviewer secure password",
    )
    grant_to_revoke = enrollment.grant_reviewer_capability(
        workspace_id, OWNER_PRINCIPAL_ID, reviewer["principal_id"], "claims:assess"
    )
    enrollment.grant_reviewer_capability(
        workspace_id, OWNER_PRINCIPAL_ID, reviewer["principal_id"], "evidence:review"
    )
    assert enrollment.revoke_reviewer_capability(
        workspace_id, OWNER_PRINCIPAL_ID, reviewer["principal_id"], grant_to_revoke
    )
    assert enrollment.update_membership(
        workspace_id, OWNER_PRINCIPAL_ID, reviewer["principal_id"],
        role="editor", status="active",
    )

    expected_events = {
        "workspace_invitation_created",
        "workspace_invitation_accepted",
        "workspace_invitation_revoked",
        "reviewer_capability_granted",
        "reviewer_capability_revoked",
        "reviewer_capabilities_revoked_on_membership_change",
        "workspace_membership_updated",
    }
    workspace_events = auth.list_audit_events(limit=100, workspace_id=workspace_id)
    owner_events = auth.list_audit_events(limit=100, workspace_id=OWNER_WORKSPACE_ID)
    assert expected_events <= {event["event_type"] for event in workspace_events}
    assert not (expected_events & {event["event_type"] for event in owner_events})

    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            """SELECT event_type, subject, workspace_id
               FROM auth_audit_events
               WHERE event_type IN (
                   'workspace_invitation_created',
                   'workspace_invitation_accepted',
                   'workspace_invitation_revoked',
                   'reviewer_capability_granted',
                   'reviewer_capability_revoked',
                   'reviewer_capabilities_revoked_on_membership_change',
                   'workspace_membership_updated'
               )"""
        ).fetchall()
    assert rows
    assert all(row[1] == workspace_id and row[2] == workspace_id for row in rows)
    assert editor["workspace_id"] == reviewer["workspace_id"] == workspace_id
