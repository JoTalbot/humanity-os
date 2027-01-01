import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import humanity_os.schema as schema_module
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


def test_last_active_human_owner_cannot_change_principal_kind(tmp_path):
    database = tmp_path / "last-human-owner-kind.sqlite3"
    create_app(str(database))

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "UPDATE principals SET kind = 'service' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )

    with sqlite3.connect(database) as connection:
        principal_kind = connection.execute(
            "SELECT kind FROM principals WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        ).fetchone()[0]
        active_human_owners = connection.execute(
            """SELECT COUNT(*)
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'
                 AND principal.kind = 'human'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchone()[0]

    assert principal_kind == "human"
    assert active_human_owners == 1


def test_human_owner_kind_guard_migration_upgrades_existing_schema_v8(tmp_path):
    database = tmp_path / "human-owner-kind-migration.sqlite3"
    create_app(str(database))

    # Model a database that has applied v8 but not the new v9 guard.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "DROP TRIGGER IF EXISTS principals_keep_active_human_owner_kind"
        )
        connection.execute("DELETE FROM schema_migrations WHERE version = 9")

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 10
        migration = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 9"
        ).fetchone()
        assert migration["name"] == "active_human_owner_kind_guard"

    with (
        pytest.raises(
            sqlite3.IntegrityError,
            match="workspace must retain an active owner",
        ),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "UPDATE principals SET kind = 'service' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )


def test_human_owner_kind_can_change_when_another_active_human_owner_exists(tmp_path):
    database = tmp_path / "alternate-human-owner-kind.sqlite3"
    create_app(str(database))

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:second-human-owner', 'human', 'Second owner',
                   'active', '2026-12-31T00:00:00+00:00'
               )"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:second-human-owner', ?, 'principal:second-human-owner',
                   'owner', 'active', '2026-12-31T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )
        connection.execute(
            "UPDATE principals SET kind = 'service' WHERE id = ?",
            (OWNER_PRINCIPAL_ID,),
        )
        remaining_human_owners = connection.execute(
            """SELECT principal.id
               FROM workspace_memberships AS membership
               JOIN principals AS principal ON principal.id = membership.principal_id
               WHERE membership.workspace_id = ?
                 AND membership.role = 'owner'
                 AND membership.status = 'active'
                 AND principal.status = 'active'
                 AND principal.kind = 'human'""",
            (OWNER_WORKSPACE_ID,),
        ).fetchall()

    assert [row[0] for row in remaining_human_owners] == [
        "principal:second-human-owner"
    ]


def test_last_active_human_owner_membership_cannot_be_reassigned_to_service(tmp_path):
    database = tmp_path / "last-human-owner-membership-identity.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:service-owner', 'service', 'Service owner',
                   'active', '2027-01-01T00:00:00+00:00'
               )"""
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
        owner = connection.execute(
            "SELECT principal_id FROM workspace_memberships WHERE id = ?",
            ("membership:local-owner",),
        ).fetchone()[0]
    assert owner == OWNER_PRINCIPAL_ID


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
               ) VALUES (
                   'principal:third-human-owner', 'human', 'Third owner',
                   'active', '2027-01-01T00:00:00+00:00'
               )"""
        )

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE workspace_memberships SET principal_id = ? WHERE id = ?",
            ("principal:third-human-owner", "membership:local-owner"),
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

    assert {row[0] for row in remaining} == {
        "principal:second-human-owner",
        "principal:third-human-owner",
    }


def test_human_owner_membership_identity_migration_upgrades_schema_v9(tmp_path):
    database = tmp_path / "human-owner-membership-identity-migration.sqlite3"
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            "DROP TRIGGER IF EXISTS workspace_memberships_keep_human_owner_identity"
        )
        connection.execute("DELETE FROM schema_migrations WHERE version = 10")
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (
                   'principal:service-owner', 'service', 'Service owner',
                   'active', '2027-01-01T00:00:00+00:00'
               )"""
        )

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        assert schema_module.run_schema_migrations(connection) == 10
        migration = connection.execute(
            "SELECT name FROM schema_migrations WHERE version = 10"
        ).fetchone()
        assert migration["name"] == "active_human_owner_membership_identity_guard"

    with (
        pytest.raises(sqlite3.IntegrityError, match="workspace must retain an active owner"),
        sqlite3.connect(database) as connection,
    ):
        connection.execute(
            "UPDATE workspace_memberships SET principal_id = ? WHERE id = ?",
            ("principal:service-owner", "membership:local-owner"),
        )
