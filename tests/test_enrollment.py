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
    for forbidden_role in ("admin", "owner"):
        with pytest.raises(EnrollmentError, match="editor, reviewer, or viewer"):
            enrollment.create_invitation(
                OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, forbidden_role,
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


def test_http_invitation_acceptance_and_multi_principal_login_keep_data_gate(tmp_path):
    from fastapi.testclient import TestClient

    from humanity_os.app import create_app

    database = tmp_path / "enrollment-http.sqlite3"
    app = create_app(str(database))
    app.state.auth_store.set_owner_password("owner password long enough")
    client = TestClient(app, client=("127.0.0.1", 50000))
    owner_login = client.post(
        "/auth/login", json={"password": "owner password long enough"}
    )
    assert owner_login.status_code == 200
    csrf = owner_login.json()["csrf_token"]

    created = client.post(
        "/auth/invitations",
        json={"role": "editor", "lifetime_days": 7},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    invitation = created.json()
    assert set(invitation) == {"id", "token", "expires_at"}

    accepted = client.post(
        "/auth/invitations/accept",
        json={
            "token": invitation["token"],
            "handle": "new.member",
            "display_name": "New Member",
            "password": "new member secure password",
        },
    )
    assert accepted.status_code == 201
    principal_id = accepted.json()["principal_id"]

    member_client = TestClient(app, client=("127.0.0.1", 50001))
    member_login = member_client.post(
        "/auth/login/account",
        json={"handle": "NEW.MEMBER", "password": "new member secure password"},
    )
    assert member_login.status_code == 200
    assert member_client.get("/v1/knowledge").status_code == 403
    assert app.state.auth_store.resolve_session_principal(
        member_client.cookies.get("humanity_session")
    ) == principal_id

    # The invite token is consumed exactly once, including through the HTTP adapter.
    reused = member_client.post(
        "/auth/invitations/accept",
        json={
            "token": invitation["token"],
            "handle": "second.member",
            "display_name": "Second Member",
            "password": "second member secure password",
        },
    )
    assert reused.status_code == 400

    # An authenticated non-owner cannot create or enumerate invitations.
    denied = member_client.post(
        "/auth/invitations",
        json={"role": "viewer", "lifetime_days": 7},
        headers={"X-CSRF-Token": member_login.json()["csrf_token"]},
    )
    assert denied.status_code == 403
    assert member_client.get("/auth/invitations").status_code == 403


def test_full_application_applies_versioned_enrollment_migration(tmp_path):
    from humanity_os.app import create_app

    database = tmp_path / "versioned-enrollment.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        version = connection.execute(
            "SELECT version, name FROM schema_migrations ORDER BY version DESC LIMIT 1"
        ).fetchone()
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert version == (10, "active_human_owner_membership_identity_guard")
    assert {"principal_handles", "workspace_invitations"} <= tables


def test_membership_admin_is_owner_only_and_preserves_last_active_owner(tmp_path):
    database, enrollment = _stores(tmp_path)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:member', 'human', 'Member', 'active', '2026-12-07T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:member', ?, 'principal:member', 'editor', 'active',
                         '2026-12-07T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )

    with pytest.raises(EnrollmentError, match="dedicated workflow"):
        enrollment.update_membership(
            OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "principal:member",
            role="owner", status="active",
        )

    with pytest.raises(PermissionError, match="owner"):
        enrollment.list_members(OWNER_WORKSPACE_ID, "principal:member")
    with pytest.raises(PermissionError, match="owner"):
        enrollment.update_membership(
            OWNER_WORKSPACE_ID, "principal:member", "principal:member",
            role="admin", status="active",
        )
    assert enrollment.list_members(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID
    )[1]["principal_id"] == "principal:member"
    assert enrollment.update_membership(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "principal:member",
        role="reviewer", status="suspended",
    ) is True
    member = enrollment.list_members(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID
    )[1]
    assert member["role"] == "reviewer"
    assert member["membership_status"] == "suspended"

    with pytest.raises(EnrollmentError, match="at least one active owner"):
        enrollment.update_membership(
            OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, OWNER_PRINCIPAL_ID,
            role="admin", status="suspended",
        )

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:second-owner', 'human', 'Second Owner', 'active',
                       '2026-12-07T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:second-owner', ?, 'principal:second-owner',
                         'owner', 'active', '2026-12-07T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )
    assert enrollment.update_membership(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, OWNER_PRINCIPAL_ID,
        role="admin", status="active",
    ) is True


def test_http_owner_can_manage_members_but_non_owner_cannot(tmp_path):
    from fastapi.testclient import TestClient

    from humanity_os.app import create_app

    database = tmp_path / "membership-http.sqlite3"
    app = create_app(str(database))
    app.state.auth_store.set_owner_password("owner password long enough")
    owner = TestClient(app, client=("127.0.0.1", 50010))
    owner_login = owner.post(
        "/auth/login", json={"password": "owner password long enough"}
    )
    assert owner_login.status_code == 200
    csrf = owner_login.json()["csrf_token"]
    invite = owner.post(
        "/auth/invitations", json={"role": "editor"},
        headers={"X-CSRF-Token": csrf},
    )
    assert invite.status_code == 201
    for forbidden_role in ("admin", "owner"):
        forbidden_invite = owner.post(
            "/auth/invitations", json={"role": forbidden_role},
            headers={"X-CSRF-Token": csrf},
        )
        assert forbidden_invite.status_code == 422
    accepted = owner.post(
        "/auth/invitations/accept",
        json={
            "token": invite.json()["token"], "handle": "managed.member",
            "display_name": "Managed Member", "password": "managed member password",
        },
    )
    assert accepted.status_code == 201
    principal_id = accepted.json()["principal_id"]
    ownership_transfer = owner.patch(
        f"/auth/members/{principal_id}",
        json={"role": "owner", "status": "active"},
        headers={"X-CSRF-Token": csrf},
    )
    assert ownership_transfer.status_code == 409

    listing = owner.get("/auth/members")
    assert listing.status_code == 200
    assert any(item["principal_id"] == principal_id for item in listing.json()["items"])
    updated = owner.patch(
        f"/auth/members/{principal_id}",
        json={"role": "reviewer", "status": "suspended"},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200
    assert updated.json() == {"updated": True}
    last_owner = owner.patch(
        f"/auth/members/{OWNER_PRINCIPAL_ID}",
        json={"role": "admin", "status": "active"},
        headers={"X-CSRF-Token": csrf},
    )
    assert last_owner.status_code == 409

    member = TestClient(app, client=("127.0.0.1", 50011))
    member_login = member.post(
        "/auth/login/account",
        json={"handle": "managed.member", "password": "managed member password"},
    )
    assert member_login.status_code == 200
    assert member.get("/auth/members").status_code == 403
    assert member.get("/auth/invitations").status_code == 403



def test_suspending_member_denies_existing_browser_session_on_next_request(tmp_path):
    from fastapi.testclient import TestClient

    from humanity_os.app import create_app

    app = create_app(str(tmp_path / "suspended-session.sqlite3"))
    app.state.auth_store.set_owner_password("owner password long enough")
    owner = TestClient(app, client=("127.0.0.1", 50100))
    owner_login = owner.post(
        "/auth/login", json={"password": "owner password long enough"}
    )
    assert owner_login.status_code == 200
    csrf = owner_login.json()["csrf_token"]
    invitation = owner.post(
        "/auth/invitations",
        json={"role": "editor"},
        headers={"X-CSRF-Token": csrf},
    )
    assert invitation.status_code == 201
    accepted = owner.post(
        "/auth/invitations/accept",
        json={
            "token": invitation.json()["token"],
            "handle": "session.member",
            "display_name": "Session Member",
            "password": "session member secure password",
        },
    )
    assert accepted.status_code == 201
    principal_id = accepted.json()["principal_id"]

    member = TestClient(app, client=("127.0.0.1", 50101))
    login = member.post(
        "/auth/login/account",
        json={"handle": "session.member", "password": "session member secure password"},
    )
    assert login.status_code == 200
    assert member.get("/auth/sessions").status_code == 200

    suspended = owner.patch(
        f"/auth/members/{principal_id}",
        json={"role": "editor", "status": "suspended"},
        headers={"X-CSRF-Token": csrf},
    )
    assert suspended.status_code == 200

    # The cookie still exists, but workspace authorization must reject it
    # immediately rather than waiting for expiry or a fresh login.
    assert member.get("/auth/sessions").status_code == 403


def test_workspace_ui_exposes_owner_people_controls_and_invitation_acceptance(tmp_path):
    from html.parser import HTMLParser

    from fastapi.testclient import TestClient

    from humanity_os.app import create_app

    class FormStructure(HTMLParser):
        def __init__(self):
            super().__init__()
            self.open_forms = 0
            self.nested_forms = False

        def handle_starttag(self, tag, attrs):
            if tag == "form":
                self.nested_forms = self.nested_forms or self.open_forms > 0
                self.open_forms += 1

        def handle_endtag(self, tag):
            if tag == "form":
                self.open_forms -= 1

    client = TestClient(
        create_app(str(tmp_path / "workspace-ui.sqlite3")),
        client=("127.0.0.1", 50200),
    )
    page = client.get("/")
    script = client.get("/static/app.js")
    assert page.status_code == 200
    assert script.status_code == 200
    parser = FormStructure()
    parser.feed(page.text)
    assert parser.open_forms == 0
    assert parser.nested_forms is False
    assert 'data-tab="members"' in page.text
    assert 'id="invite-accept-form"' in page.text
    assert 'id="invitation-form"' in page.text
    assert '<option value="admin">Admin</option>' not in page.text
    assert '<option value="owner">Owner</option>' not in page.text
    assert 'Only Editor, Reviewer, and Viewer can be invited.' in page.text
    assert 'id="members-list"' in page.text
    assert '/auth/login/account' in script.text
    assert '/auth/invitations/accept' in script.text
    assert '/auth/members/' in script.text


def test_authenticated_workspace_session_reports_only_current_membership(tmp_path):
    from fastapi.testclient import TestClient

    from humanity_os.app import create_app

    app = create_app(str(tmp_path / "session-role.sqlite3"))
    app.state.auth_store.set_owner_password("owner password long enough")
    owner = TestClient(app, client=("127.0.0.1", 50300))
    owner_login = owner.post(
        "/auth/login", json={"password": "owner password long enough"}
    )
    assert owner_login.status_code == 200
    owner_session = owner.get("/auth/session")
    assert owner_session.status_code == 200
    assert owner_session.json()["role"] == "owner"

    csrf = owner_login.json()["csrf_token"]
    invitation = owner.post(
        "/auth/invitations",
        json={"role": "viewer"},
        headers={"X-CSRF-Token": csrf},
    )
    assert invitation.status_code == 201
    accepted = owner.post(
        "/auth/invitations/accept",
        json={
            "token": invitation.json()["token"],
            "handle": "session.viewer",
            "display_name": "Session Viewer",
            "password": "session viewer secure password",
        },
    )
    assert accepted.status_code == 201

    member = TestClient(app, client=("127.0.0.1", 50301))
    login = member.post(
        "/auth/login/account",
        json={"handle": "session.viewer", "password": "session viewer secure password"},
    )
    assert login.status_code == 200
    session = member.get("/auth/session")
    assert session.status_code == 200
    assert session.json()["role"] == "viewer"
    assert set(session.json()) == {"principal_id", "workspace_id", "role"}
    assert member.get("/v1/knowledge").status_code == 403


def test_principal_can_list_active_workspaces_before_selecting_one(tmp_path):
    from fastapi.testclient import TestClient

    from humanity_os.app import create_app

    app = create_app(str(tmp_path / "workspace-selection.sqlite3"))
    app.state.auth_store.set_owner_password("owner password long enough")
    client = TestClient(app, client=("127.0.0.1", 50400))
    login = client.post("/auth/login", json={"password": "owner password long enough"})
    assert login.status_code == 200
    listed = client.get("/auth/workspaces")
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 1
    workspace = listed.json()["items"][0]
    assert workspace["role"] == "owner"
    assert set(workspace) == {"workspace_id", "name", "kind", "role"}

def test_revoked_membership_cannot_be_reactivated_or_reassigned(tmp_path):
    database, enrollment = _stores(tmp_path)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:revoked', 'human', 'Revoked', 'active',
                       '2026-12-07T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:revoked', ?, 'principal:revoked',
                         'editor', 'active', '2026-12-07T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )

    assert enrollment.update_membership(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "principal:revoked",
        role="editor", status="revoked",
    ) is True
    for role, status in (("editor", "active"), ("admin", "revoked")):
        with pytest.raises(EnrollmentError, match="new invitation"):
            enrollment.update_membership(
                OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "principal:revoked",
                role=role, status=status,
            )
    assert enrollment.list_members(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID
    )[1]["membership_status"] == "revoked"


def test_suspended_or_demoted_inviter_cannot_redeem_outstanding_invitation(tmp_path):
    database, enrollment = _stores(tmp_path)
    invitation = enrollment.create_invitation(
        OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "viewer"
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:second-owner', 'human', 'Second Owner', 'active',
                       '2026-12-07T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:second-owner', ?, 'principal:second-owner',
                         'owner', 'active', '2026-12-07T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )
    with pytest.raises(EnrollmentError, match="no longer valid"):
        enrollment.accept_invitation(
            invitation["token"], "late.invitee", "Late Invitee",
            "late invitee secure password",
        )
    with pytest.raises(PermissionError, match="owner"):
        enrollment.create_invitation(
            OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "editor"
        )

def test_http_invitation_failures_do_not_disclose_token_state(tmp_path):
    from fastapi.testclient import TestClient

    from humanity_os.app import create_app

    database = tmp_path / "invitation-error-disclosure.sqlite3"
    app = create_app(str(database))
    app.state.auth_store.set_owner_password("owner password long enough")
    owner = TestClient(app, client=("127.0.0.1", 50500))
    login = owner.post(
        "/auth/login", json={"password": "owner password long enough"}
    )
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]

    consumed = owner.post(
        "/auth/invitations",
        json={"role": "viewer"},
        headers={"X-CSRF-Token": csrf},
    ).json()
    accepted_payload = {
        "token": consumed["token"],
        "handle": "consumed.member",
        "display_name": "Consumed Member",
        "password": "consumed member secure password",
    }
    assert owner.post("/auth/invitations/accept", json=accepted_payload).status_code == 201

    revoked = owner.post(
        "/auth/invitations",
        json={"role": "editor"},
        headers={"X-CSRF-Token": csrf},
    ).json()
    assert owner.delete(
        f"/auth/invitations/{revoked['id']}",
        headers={"X-CSRF-Token": csrf},
    ).json() == {"revoked": True}

    expired = owner.post(
        "/auth/invitations",
        json={"role": "reviewer"},
        headers={"X-CSRF-Token": csrf},
    ).json()
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_invitations SET expires_at = ? WHERE id = ?",
            ("2000-01-01T00:00:00+00:00", expired["id"]),
        )

    attempts = [
        {"token": "x" * 32, "handle": "unknown.member"},
        {"token": consumed["token"], "handle": "consumed.retry"},
        {"token": revoked["token"], "handle": "revoked.member"},
        {"token": expired["token"], "handle": "expired.member"},
    ]
    details = []
    for item in attempts:
        response = owner.post(
            "/auth/invitations/accept",
            json={
                **item,
                "display_name": "Test Member",
                "password": "test member secure password",
            },
        )
        assert response.status_code == 400
        details.append(response.json()["detail"])

    assert details == ["Invitation cannot be accepted"] * len(attempts)



def test_enrollment_audit_events_are_scoped_to_their_workspace(tmp_path):
    from fastapi.testclient import TestClient

    from humanity_os.app import create_app

    database = tmp_path / "enrollment-audit.sqlite3"
    with TestClient(create_app(str(database)), client=("127.0.0.1", 50300)):
        pass
    enrollment = EnrollmentStore(database)
    second_workspace = "workspace:enrollment-audit"
    second_owner = "principal:enrollment-audit-owner"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Second Workspace Owner', 'active',
                       '2026-12-09T00:00:00+00:00')""",
            (second_owner,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'enrollment-audit', 'Enrollment Audit', 'personal',
                         'private', ?, '2026-12-09T00:00:00+00:00')""",
            (second_workspace, second_owner),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-09T00:00:00+00:00')""",
            ("membership:enrollment-audit-owner", second_workspace, second_owner),
        )

    revoked_invitation = enrollment.create_invitation(
        second_workspace, second_owner, "viewer"
    )
    assert enrollment.revoke_invitation(
        revoked_invitation["id"], second_workspace, second_owner
    ) is True

    reviewer_invitation = enrollment.create_invitation(
        second_workspace, second_owner, "reviewer"
    )
    reviewer = enrollment.accept_invitation(
        reviewer_invitation["token"],
        "audit.reviewer",
        "Audit Reviewer",
        "audit reviewer secure password",
    )
    grant_id = enrollment.grant_reviewer_capability(
        second_workspace, second_owner, reviewer["principal_id"], "claims:assess"
    )
    assert enrollment.revoke_reviewer_capability(
        second_workspace, second_owner, reviewer["principal_id"], grant_id
    ) is True

    enrollment.grant_reviewer_capability(
        second_workspace, second_owner, reviewer["principal_id"], "claims:assess"
    )
    assert enrollment.update_membership(
        second_workspace,
        second_owner,
        reviewer["principal_id"],
        role="editor",
        status="active",
    ) is True

    auth = AuthStore(database)
    second_workspace_events = auth.list_audit_events(workspace_id=second_workspace)
    owner_workspace_events = auth.list_audit_events(workspace_id=OWNER_WORKSPACE_ID)
    second_types = [event["event_type"] for event in second_workspace_events]
    owner_types = [event["event_type"] for event in owner_workspace_events]

    assert second_types.count("workspace_invitation_created") == 2
    assert "workspace_invitation_revoked" in second_types
    assert "workspace_invitation_accepted" in second_types
    assert "reviewer_capability_granted" in second_types
    assert "reviewer_capability_revoked" in second_types
    assert "reviewer_capabilities_revoked_on_membership_change" in second_types
    assert "workspace_membership_updated" in second_types

    scoped_event_types = {
        "workspace_invitation_created",
        "workspace_invitation_accepted",
        "workspace_invitation_revoked",
        "reviewer_capability_granted",
        "reviewer_capability_revoked",
        "reviewer_capabilities_revoked_on_membership_change",
        "workspace_membership_updated",
    }
    assert not scoped_event_types.intersection(owner_types)
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            """SELECT event_type, workspace_id FROM auth_audit_events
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
    assert {row[1] for row in rows} == {second_workspace}


def test_enrollment_store_bootstraps_schema_migrations_on_empty_database(tmp_path):
    database = tmp_path / "enrollment-bootstrap.sqlite3"
    AuthStore(database)
    EnrollmentStore(database)

    with sqlite3.connect(database) as connection:
        versions = connection.execute(
            "SELECT version FROM schema_migrations ORDER BY version"
        ).fetchall()
        assert connection.execute(
            "SELECT COUNT(*) FROM workspace_capability_grants"
        ).fetchone()[0] == 0

    assert [row[0] for row in versions] == [1, 2, 4, 6, 7, 8, 9, 10]


@pytest.mark.parametrize(
    ("role", "status"),
    [("viewer", "active"), ("owner", "suspended")],
)
def test_http_membership_update_preserves_last_active_owner_when_other_owner_is_suspended(
    tmp_path, role, status
):
    from fastapi.testclient import TestClient

    from humanity_os.app import create_app

    database = tmp_path / f"last-active-owner-{role}-{status}.sqlite3"
    app = create_app(str(database))
    app.state.auth_store.set_owner_password("owner password long enough")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:suspended-owner', 'human', 'Suspended Owner',
                       'suspended', '2026-12-31T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:suspended-owner', ?, 'principal:suspended-owner',
                         'owner', 'active', '2026-12-31T00:00:00+00:00')""",
            (OWNER_WORKSPACE_ID,),
        )

    client = TestClient(app, client=("127.0.0.1", 50501))
    login = client.post(
        "/auth/login", json={"password": "owner password long enough"}
    )
    assert login.status_code == 200
    csrf = login.json()["csrf_token"]

    before = ("owner", "active")
    response = client.patch(
        f"/auth/members/{OWNER_PRINCIPAL_ID}",
        json={"role": role, "status": status},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Workspace must retain at least one active owner"
    with sqlite3.connect(database) as connection:
        current = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = ?""",
            (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID),
        ).fetchone()
        active_owners = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships AS membership
               JOIN principals AS principal
                 ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]
    assert current == before
    assert active_owners == 1

def test_concurrent_owner_downgrades_preserve_last_active_owner(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    database, enrollment = _stores(tmp_path)
    second_owner = "principal:concurrent-owner"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Concurrent Owner', 'active',
                       '2026-12-31T00:00:00+00:00')""",
            (second_owner,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active',
                         '2026-12-31T00:00:00+00:00')""",
            ("membership:concurrent-owner", OWNER_WORKSPACE_ID, second_owner),
        )

    start = Barrier(2)

    def downgrade(actor_id, target_id):
        start.wait(timeout=5)
        try:
            return enrollment.update_membership(
                OWNER_WORKSPACE_ID,
                actor_id,
                target_id,
                role="viewer",
                status="active",
            )
        except (PermissionError, EnrollmentError) as exc:
            return exc

    # Each owner attempts to demote the other at the same time. BEGIN
    # IMMEDIATE must serialize these writes: after the first demotion commits,
    # the second actor is no longer an owner and cannot remove the final one.
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda pair: downgrade(*pair),
                (
                    (OWNER_PRINCIPAL_ID, second_owner),
                    (second_owner, OWNER_PRINCIPAL_ID),
                ),
            )
        )

    assert sum(result is True for result in results) == 1
    assert sum(isinstance(result, PermissionError) for result in results) == 1

    with sqlite3.connect(database) as connection:
        active_owners = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships AS membership
               JOIN principals AS principal
                 ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]
        membership_updates = connection.execute(
            """SELECT COUNT(*) FROM auth_audit_events
               WHERE workspace_id = ? AND event_type = 'workspace_membership_updated'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]

    assert active_owners == 1
    assert membership_updates == 1
