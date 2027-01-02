import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from humanity_os.app import create_app
from humanity_os.enrollment import EnrollmentError, EnrollmentStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _add_owner(database, principal_id, membership_id):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2026-12-29T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-29T00:00:00+00:00')""",
            (membership_id, OWNER_WORKSPACE_ID, principal_id),
        )


@pytest.mark.parametrize(
    "statement",
    (
        "DELETE FROM workspace_memberships WHERE id = ?",
        "UPDATE workspace_memberships SET role = 'admin' WHERE id = ?",
        "UPDATE workspace_memberships SET status = 'suspended' WHERE id = ?",
    ),
)
def test_last_active_owner_cannot_be_removed_demoted_or_suspended(
    tmp_path, statement
):
    database = tmp_path / "last-active-owner.sqlite3"
    create_app(str(database))

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(statement, ("membership:local-owner",))

    with sqlite3.connect(database) as connection:
        owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE id = 'membership:local-owner'"""
        ).fetchone()
    assert owner == ("owner", "active")


def test_concurrent_owner_removal_and_suspension_cannot_leave_workspace_ownerless(
    tmp_path,
):
    database = tmp_path / "concurrent-last-active-owner.sqlite3"
    create_app(str(database))
    _add_owner(database, "principal:second-owner", "membership:second-owner")

    barrier = Barrier(2)

    def mutate_membership(statement, membership_id):
        barrier.wait()
        with sqlite3.connect(database, timeout=10) as connection:
            connection.execute("PRAGMA busy_timeout = 10000")
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(statement, (membership_id,))
                connection.commit()
                return "updated"
            except sqlite3.IntegrityError:
                connection.rollback()
                return "rejected"

    mutations = (
        ("DELETE FROM workspace_memberships WHERE id = ?", "membership:local-owner"),
        (
            "UPDATE workspace_memberships SET status = 'suspended' WHERE id = ?",
            "membership:second-owner",
        ),
    )
    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(
            executor.map(
                lambda mutation: mutate_membership(*mutation),
                mutations,
            )
        )

    assert sorted(outcomes) == ["rejected", "updated"]
    with sqlite3.connect(database) as connection:
        active_owners = connection.execute(
            """SELECT COUNT(*) FROM workspace_memberships
               WHERE workspace_id = ? AND role = 'owner' AND status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]
        remaining_owner = connection.execute(
            """SELECT principal_id FROM workspace_memberships
               WHERE workspace_id = ? AND role = 'owner' AND status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()

    assert active_owners == 1
    assert remaining_owner is not None
    assert remaining_owner[0] in {OWNER_PRINCIPAL_ID, "principal:second-owner"}

def test_concurrent_enrollment_owner_self_suspension_preserves_one_active_owner(tmp_path):
    database = tmp_path / "concurrent-enrollment-owner-suspension.sqlite3"
    create_app(str(database))
    _add_owner(database, "principal:second-owner", "membership:second-owner")
    enrollment = EnrollmentStore(database)
    barrier = Barrier(2)

    def suspend_self(principal_id):
        barrier.wait()
        try:
            return (
                "updated"
                if enrollment.update_membership(
                    OWNER_WORKSPACE_ID,
                    principal_id,
                    principal_id,
                    role="owner",
                    status="suspended",
                )
                else "missing"
            )
        except (EnrollmentError, PermissionError):
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(
            executor.map(
                suspend_self,
                (OWNER_PRINCIPAL_ID, "principal:second-owner"),
            )
        )

    assert sorted(outcomes) == ["rejected", "updated"]
    with sqlite3.connect(database) as connection:
        active_owners = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]
    assert active_owners == 1


@pytest.mark.parametrize(
    ("role", "status"),
    (
        ("admin", "active"),
        ("owner", "suspended"),
        ("owner", "revoked"),
    ),
)
def test_http_owner_cannot_demote_suspend_or_revoke_last_active_owner(
    tmp_path, role, status
):
    from fastapi.testclient import TestClient

    database = tmp_path / "last-active-owner-http.sqlite3"
    app = create_app(str(database))
    app.state.auth_store.set_owner_password("owner password long enough")
    client = TestClient(app, client=("127.0.0.1", 50600))
    login = client.post(
        "/auth/login", json={"password": "owner password long enough"}
    )
    assert login.status_code == 200

    response = client.patch(
        f"/auth/members/{OWNER_PRINCIPAL_ID}",
        json={"role": role, "status": status},
        headers={"X-CSRF-Token": login.json()["csrf_token"]},
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Workspace must retain at least one active owner"
    }
    with sqlite3.connect(database) as connection:
        owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE id = 'membership:local-owner'"""
        ).fetchone()
        audit_events = connection.execute(
            """SELECT COUNT(*) FROM auth_audit_events
               WHERE event_type = 'workspace_membership_updated'"""
        ).fetchone()[0]

    assert owner == ("owner", "active")
    assert audit_events == 0


def test_last_human_owner_cannot_be_suspended_even_if_service_owner_exists(tmp_path):
    database = tmp_path / "last-human-owner-suspension.sqlite3"
    create_app(str(database))

    # Service principals are not eligible to satisfy the human-owner invariant.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:service-owner', 'service', 'Service owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:service-owner', ?, 'principal:service-owner',
                   'owner', 'active', '2026-12-31T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )

    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM principals WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        ).fetchone()[0]
    assert status == "active"


def test_human_owner_can_be_suspended_when_another_active_human_owner_exists(
    tmp_path,
):
    database = tmp_path / "alternate-human-owner-suspension.sqlite3"
    create_app(str(database))
    _add_owner(database, "principal:second-human-owner", "membership:second-human-owner")

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )
        remaining = connection.execute(
            """SELECT principal.id
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.kind = 'human'
                 AND principal.status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchall()

    assert [row[0] for row in remaining] == ["principal:second-human-owner"]


@pytest.mark.parametrize(
    "statement",
    (
        "DELETE FROM workspace_memberships WHERE id = ?",
        "UPDATE workspace_memberships SET role = 'admin' WHERE id = ?",
        "UPDATE workspace_memberships SET status = 'suspended' WHERE id = ?",
    ),
)
def test_service_owner_does_not_allow_removing_last_human_owner_membership(
    tmp_path, statement
):
    database = tmp_path / "last-human-owner-membership.sqlite3"
    create_app(str(database))

    # A service owner is deliberately present: it must not satisfy the
    # invariant that every workspace retains an active human owner.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:service-owner', 'service', 'Service owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:service-owner', ?, 'principal:service-owner',
                   'owner', 'active', '2026-12-31T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(statement, ("membership:local-owner",))

    with sqlite3.connect(database) as connection:
        human_owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE id = 'membership:local-owner'"""
        ).fetchone()
        service_owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE id = 'membership:service-owner'"""
        ).fetchone()

    assert human_owner == ("owner", "active")
    assert service_owner == ("owner", "active")


def test_concurrent_human_owner_membership_removal_and_suspension_ignore_service_owner(
    tmp_path,
):
    database = tmp_path / "concurrent-last-human-owner.sqlite3"
    create_app(str(database))
    _add_owner(database, "principal:second-human-owner", "membership:second-human-owner")

    # A service owner must not count as a replacement human owner.
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:service-owner', 'service', 'Service owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:service-owner', ?, 'principal:service-owner',
                   'owner', 'active', '2026-12-31T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    barrier = Barrier(2)

    def mutate(statement, value):
        barrier.wait()
        with sqlite3.connect(database, timeout=10) as connection:
            connection.execute("PRAGMA busy_timeout = 10000")
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(statement, (value,))
                connection.commit()
                return "updated"
            except sqlite3.IntegrityError:
                connection.rollback()
                return "rejected"

    mutations = (
        (
            "DELETE FROM workspace_memberships WHERE id = ?",
            "membership:local-owner",
        ),
        (
            "UPDATE principals SET status = 'suspended' WHERE id = ?",
            "principal:second-human-owner",
        ),
    )
    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda item: mutate(*item), mutations))

    assert sorted(outcomes) == ["rejected", "updated"]
    with sqlite3.connect(database) as connection:
        active_human_owners = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.kind = 'human'
                 AND principal.status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]
        service_owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE id = 'membership:service-owner'"""
        ).fetchone()

    assert active_human_owners == 1
    assert service_owner == ("owner", "active")


@pytest.mark.parametrize(
    ("role", "status"),
    (
        ("admin", "active"),
        ("owner", "suspended"),
    ),
)
def test_http_service_owner_cannot_mask_last_human_owner_membership(
    tmp_path, role, status
):
    from fastapi.testclient import TestClient

    database = tmp_path / "http-last-human-owner-service-membership.sqlite3"
    app = create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:service-owner', 'service', 'Service owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:service-owner', ?, 'principal:service-owner',
                   'owner', 'active', '2026-12-31T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    app.state.auth_store.set_owner_password("owner password long enough")
    client = TestClient(app, client=("127.0.0.1", 50601))
    login = client.post(
        "/auth/login", json={"password": "owner password long enough"}
    )
    assert login.status_code == 200

    response = client.patch(
        f"/auth/members/{OWNER_PRINCIPAL_ID}",
        json={"role": role, "status": status},
        headers={"X-CSRF-Token": login.json()["csrf_token"]},
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Workspace must retain at least one active owner"
    }
    with sqlite3.connect(database) as connection:
        human_owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE id = 'membership:local-owner'"""
        ).fetchone()
        service_owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE id = 'membership:service-owner'"""
        ).fetchone()
        audit_events = connection.execute(
            """SELECT COUNT(*) FROM auth_audit_events
               WHERE event_type = 'workspace_membership_updated'"""
        ).fetchone()

    assert human_owner == ("owner", "active")
    assert service_owner == ("owner", "active")
    assert audit_events == (0,)


def test_concurrent_http_owner_self_demotion_preserves_one_active_human_owner(
    tmp_path,
):
    """Concurrent owner API requests must not both remove the final owner."""
    from fastapi.testclient import TestClient
    database = tmp_path / "concurrent-http-last-active-owner.sqlite3"
    app = create_app(str(database))
    _add_owner(database, "principal:second-http-owner", "membership:second-http-owner")

    first_session, first_csrf = app.state.auth_store.create_session(
        OWNER_PRINCIPAL_ID
    )
    second_session, second_csrf = app.state.auth_store.create_session(
        "principal:second-http-owner"
    )
    first_client = TestClient(app, client=("127.0.0.1", 50602))
    second_client = TestClient(app, client=("127.0.0.1", 50603))
    first_client.cookies.set("humanity_session", first_session)
    second_client.cookies.set("humanity_session", second_session)
    barrier = Barrier(2)

    def demote_self(client, principal_id, csrf_token):
        barrier.wait()
        return client.patch(
            f"/auth/members/{principal_id}",
            json={"role": "admin", "status": "active"},
            headers={"X-CSRF-Token": csrf_token},
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(
            executor.map(
                lambda args: demote_self(*args),
                (
                    (first_client, OWNER_PRINCIPAL_ID, first_csrf),
                    (
                        second_client,
                        "principal:second-http-owner",
                        second_csrf,
                    ),
                ),
            )
        )

    statuses = sorted(response.status_code for response in responses)
    assert statuses[0] == 200
    assert statuses[1] in {403, 409}
    rejected = next(response for response in responses if response.status_code != 200)
    if rejected.status_code == 409:
        assert rejected.json() == {
            "detail": "Workspace must retain at least one active owner"
        }

    with sqlite3.connect(database) as connection:
        active_human_owners = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships AS membership
               JOIN principals AS principal
                 ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.kind = 'human'
                 AND principal.status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]
        updates = connection.execute(
            """SELECT COUNT(*) FROM auth_audit_events
               WHERE event_type = 'workspace_membership_updated'"""
        ).fetchone()[0]

    assert active_human_owners == 1
    assert updates == 1

def test_concurrent_http_owners_cannot_demote_each_other_and_remove_last_owner(
    tmp_path,
):
    """Cross-target owner requests must preserve one active human owner."""
    from fastapi.testclient import TestClient

    database = tmp_path / "concurrent-cross-demotion-last-owner.sqlite3"
    app = create_app(str(database))
    _add_owner(
        database,
        "principal:second-cross-owner",
        "membership:second-cross-owner",
    )

    first_session, first_csrf = app.state.auth_store.create_session(
        OWNER_PRINCIPAL_ID
    )
    second_session, second_csrf = app.state.auth_store.create_session(
        "principal:second-cross-owner"
    )
    first_client = TestClient(app, client=("127.0.0.1", 50604))
    second_client = TestClient(app, client=("127.0.0.1", 50605))
    first_client.cookies.set("humanity_session", first_session)
    second_client.cookies.set("humanity_session", second_session)
    barrier = Barrier(2)

    def demote_other(client, target_principal_id, csrf_token):
        barrier.wait()
        return client.patch(
            f"/auth/members/{target_principal_id}",
            json={"role": "admin", "status": "active"},
            headers={"X-CSRF-Token": csrf_token},
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(
            executor.map(
                lambda args: demote_other(*args),
                (
                    (first_client, "principal:second-cross-owner", first_csrf),
                    (second_client, OWNER_PRINCIPAL_ID, second_csrf),
                ),
            )
        )

    statuses = sorted(response.status_code for response in responses)
    assert statuses[0] == 200
    assert statuses[1] in {403, 409}
    rejected = next(response for response in responses if response.status_code != 200)
    if rejected.status_code == 409:
        assert rejected.json() == {
            "detail": "Workspace must retain at least one active owner"
        }

    with sqlite3.connect(database) as connection:
        active_human_owners = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships AS membership
               JOIN principals AS principal
                 ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.kind = 'human'
                 AND principal.status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]
        audit_updates = connection.execute(
            """SELECT COUNT(*) FROM auth_audit_events
               WHERE event_type = 'workspace_membership_updated'"""
        ).fetchone()[0]

    assert active_human_owners == 1
    assert audit_updates == 1




def test_last_active_human_owner_kind_cannot_change_to_service(tmp_path):
    database = tmp_path / "last-human-owner-kind.sqlite3"
    create_app(str(database))
    with (
        pytest.raises(sqlite3.IntegrityError, match="workspace must retain an active owner"),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "UPDATE principals SET kind = 'service' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )
    with sqlite3.connect(database) as connection:
        kind = connection.execute(
            "SELECT kind FROM principals WHERE id = ?", (OWNER_PRINCIPAL_ID,)
        ).fetchone()[0]
    assert kind == "human"


def test_human_owner_kind_can_change_when_another_active_human_owner_exists(tmp_path):
    database = tmp_path / "alternate-human-owner-kind.sqlite3"
    create_app(str(database))
    _add_owner(database, "principal:second-human-owner", "membership:second-human-owner")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE principals SET kind = 'service' WHERE id = ?", (OWNER_PRINCIPAL_ID,)
        )
        remaining = connection.execute(
            """SELECT principal.id
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ? AND membership.role = 'owner'
                 AND membership.status = 'active' AND principal.status = 'active'
                 AND principal.kind = 'human'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchall()
    assert [row[0] for row in remaining] == ["principal:second-human-owner"]


def test_last_active_human_owner_membership_cannot_be_reassigned_to_service(tmp_path):
    database = tmp_path / "last-human-owner-membership-identity.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES ('principal:service-owner', 'service', 'Service owner',
                         'active', '2027-01-02T00:00:00+00:00')"""
        )
    with (
        pytest.raises(sqlite3.IntegrityError, match="workspace must retain an active owner"),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "UPDATE workspace_memberships SET principal_id = ? WHERE id = ?",
            ("principal:service-owner", "membership:local-owner"),
        )
    with sqlite3.connect(database) as connection:
        principal_id = connection.execute(
            "SELECT principal_id FROM workspace_memberships WHERE id = ?",
            ("membership:local-owner",),
        ).fetchone()[0]
    assert principal_id == OWNER_PRINCIPAL_ID


def test_human_owner_membership_can_transfer_when_another_active_human_owner_exists(
    tmp_path,
):
    database = tmp_path / "transfer-human-owner-membership-identity.sqlite3"
    create_app(str(database))
    _add_owner(database, "principal:second-human-owner", "membership:second-human-owner")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES ('principal:third-human-owner', 'human', 'Third owner',
                         'active', '2027-01-02T00:00:00+00:00')"""
        )
        connection.execute(
            "UPDATE workspace_memberships SET principal_id = ? WHERE id = ?",
            ("principal:third-human-owner", "membership:local-owner"),
        )
        remaining = connection.execute(
            """SELECT principal.id
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ? AND membership.role = 'owner'
                 AND membership.status = 'active' AND principal.kind = 'human'
                 AND principal.status = 'active'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchall()
    assert {row[0] for row in remaining} == {
        "principal:second-human-owner", "principal:third-human-owner"
    }


def test_deleting_last_active_human_owner_principal_is_rejected(tmp_path):
    """Principal deletion must not cascade away the final human owner."""
    database = tmp_path / "delete-last-human-owner-principal.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:delete-target', 'human', 'Delete target',
                   'active', '2027-01-02T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:delete-target', 'delete-target', 'Delete target',
                   'shared', 'private', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:delete-target', 'workspace:delete-target',
                   'principal:delete-target', 'owner', 'active',
                   '2027-01-02T00:00:00+00:00'
               )"""
        )

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "DELETE FROM principals WHERE id = 'principal:delete-target'"
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM principals WHERE id = 'principal:delete-target'"
        ).fetchone() == (1,)
        assert connection.execute(
            """SELECT 1 FROM workspace_memberships
               WHERE id = 'membership:delete-target'
                 AND role = 'owner' AND status = 'active'"""
        ).fetchone() == (1,)


def test_deleting_human_owner_principal_is_allowed_with_replacement_owner(tmp_path):
    """Deleting an owner principal is safe when another active human owner remains."""
    database = tmp_path / "delete-replaced-human-owner-principal.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES
                   ('principal:delete-target', 'human', 'Delete target',
                    'active', '2027-01-02T00:00:00+00:00'),
                   ('principal:replacement-owner', 'human', 'Replacement owner',
                    'active', '2027-01-02T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:delete-replaced', 'delete-replaced', 'Delete replaced',
                   'shared', 'private', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:delete-replaced', ?, 'owner', 'active',
                         '2027-01-02T00:00:00+00:00')""",
            (
                ("membership:delete-target", "principal:delete-target"),
                ("membership:replacement-owner", "principal:replacement-owner"),
            ),
        )
        connection.execute(
            "DELETE FROM principals WHERE id = 'principal:delete-target'"
        )
        remaining = connection.execute(
            """SELECT principal.id
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = 'workspace:delete-replaced'
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.kind = 'human'
                 AND principal.status = 'active'"""
        ).fetchall()

    assert remaining == [("principal:replacement-owner",)]



def test_deleting_owner_is_rejected_if_any_workspace_would_lose_its_last_human_owner(
    tmp_path,
):
    """The delete guard must check every workspace membership of a principal."""
    database = tmp_path / "delete-owner-across-workspaces.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2027-01-02T00:00:00+00:00')""",
            (
                ("principal:multi-workspace-delete", "Multi-workspace owner"),
                ("principal:first-workspace-replacement", "Replacement owner"),
            ),
        )
        connection.executemany(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'private', ?, '2027-01-02T00:00:00+00:00')""",
            (
                (
                    "workspace:multi-delete-first",
                    "multi-delete-first",
                    "Multi delete first",
                    OWNER_PRINCIPAL_ID,
                ),
                (
                    "workspace:multi-delete-second",
                    "multi-delete-second",
                    "Multi delete second",
                    OWNER_PRINCIPAL_ID,
                ),
            ),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2027-01-02T00:00:00+00:00')""",
            (
                (
                    "membership:multi-delete-first-target",
                    "workspace:multi-delete-first",
                    "principal:multi-workspace-delete",
                ),
                (
                    "membership:multi-delete-first-replacement",
                    "workspace:multi-delete-first",
                    "principal:first-workspace-replacement",
                ),
                (
                    "membership:multi-delete-second-target",
                    "workspace:multi-delete-second",
                    "principal:multi-workspace-delete",
                ),
            ),
        )

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "DELETE FROM principals WHERE id = 'principal:multi-workspace-delete'"
        )

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT 1 FROM principals WHERE id = 'principal:multi-workspace-delete'"
        ).fetchone() == (1,)
        memberships = connection.execute(
            """SELECT workspace_id, principal_id
               FROM workspace_memberships
               WHERE principal_id = 'principal:multi-workspace-delete'
               ORDER BY workspace_id"""
        ).fetchall()

    assert memberships == [
        ("workspace:multi-delete-first", "principal:multi-workspace-delete"),
        ("workspace:multi-delete-second", "principal:multi-workspace-delete"),
    ]



def test_deleting_last_human_owner_principal_is_rejected_when_service_owner_exists(
    tmp_path,
):
    """A service owner cannot replace the final active human owner on deletion."""
    database = tmp_path / "delete-human-owner-with-service-replacement.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:service-delete-replacement', 'service',
                   'Service replacement', 'active', '2027-01-02T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (
                   'workspace:service-delete-replacement',
                   'service-delete-replacement', 'Service delete replacement',
                   'shared', 'private', ?, '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:service-delete-replacement', ?, 'owner',
                         'active', '2027-01-02T00:00:00+00:00')""",
            (
                (
                    "membership:human-delete-target",
                    OWNER_PRINCIPAL_ID,
                ),
                (
                    "membership:service-delete-replacement",
                    "principal:service-delete-replacement",
                ),
            ),
        )

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            f"DELETE FROM principals WHERE id = '{OWNER_PRINCIPAL_ID}'"
        )

    with sqlite3.connect(database) as connection:
        human_owner = connection.execute(
            "SELECT 1 FROM principals WHERE id = ?", (OWNER_PRINCIPAL_ID,)
        ).fetchone()
        service_owner = connection.execute(
            """SELECT role, status FROM workspace_memberships
               WHERE id = 'membership:service-delete-replacement'"""
        ).fetchone()

    assert human_owner == (1,)
    assert service_owner == ("owner", "active")


def test_deleting_multi_workspace_owner_is_allowed_when_every_workspace_has_replacement(
    tmp_path,
):
    """Deletion is safe only when each owned workspace retains a human owner."""
    database = tmp_path / "delete-multi-workspace-owner-with-replacements.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', ?, 'active', '2027-01-02T00:00:00+00:00')""",
            (
                ("principal:multi-delete-target", "Multi-workspace target"),
                ("principal:replacement-default", "Default replacement"),
                ("principal:replacement-second", "Second replacement"),
            ),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (
                   'workspace:multi-delete-safe', 'multi-delete-safe',
                   'Multi delete safe', 'shared', 'private', ?,
                   '2027-01-02T00:00:00+00:00'
               )""",
            (OWNER_PRINCIPAL_ID,),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2027-01-02T00:00:00+00:00')""",
            (
                (
                    "membership:multi-delete-default-target",
                    OWNER_WORKSPACE_ID,
                    "principal:multi-delete-target",
                ),
                (
                    "membership:multi-delete-default-replacement",
                    OWNER_WORKSPACE_ID,
                    "principal:replacement-default",
                ),
                (
                    "membership:multi-delete-second-target",
                    "workspace:multi-delete-safe",
                    "principal:multi-delete-target",
                ),
                (
                    "membership:multi-delete-second-replacement",
                    "workspace:multi-delete-safe",
                    "principal:replacement-second",
                ),
            ),
        )

        connection.execute(
            "DELETE FROM principals WHERE id = 'principal:multi-delete-target'"
        )

        assert connection.execute(
            "SELECT 1 FROM principals WHERE id = 'principal:multi-delete-target'"
        ).fetchone() is None
        remaining = connection.execute(
            """SELECT workspace_id, principal_id
               FROM workspace_memberships
               WHERE role = 'owner' AND status = 'active'
                 AND workspace_id IN (?, 'workspace:multi-delete-safe')
               ORDER BY workspace_id, principal_id""",
            (OWNER_WORKSPACE_ID,),
        ).fetchall()

    assert remaining == [
        (OWNER_WORKSPACE_ID, "principal:replacement-default"),
        ("workspace:multi-delete-safe", "principal:replacement-second"),
    ]
