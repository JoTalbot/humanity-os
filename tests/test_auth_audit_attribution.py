import sqlite3

import pytest

from humanity_os.app import create_app\nfrom humanity_os.auth import AuthStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def test_auth_audit_writes_require_workspace_and_typed_actor(tmp_path):
    database = tmp_path / "audit-attribution.sqlite3"
    store = AuthStore(database)
    store.set_owner_password("correct horse battery staple")

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            """SELECT workspace_id, actor_kind, actor_id
               FROM auth_audit_events
               WHERE event_type = 'owner_password_changed'"""
        ).fetchone()

    assert row == (OWNER_WORKSPACE_ID, "human", OWNER_PRINCIPAL_ID)
    events = store.list_audit_events(workspace_id=OWNER_WORKSPACE_ID)
    assert events[0]["actor_kind"] == "human"
    assert events[0]["actor_id"] == OWNER_PRINCIPAL_ID
    assert "correct horse battery staple" not in repr(events)
    with pytest.raises(TypeError):
        store.record_audit_event("missing_scope")
    with pytest.raises(ValueError, match="Unknown audit actor"):
        store.record_audit_event(
            "unknown_actor",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_kind="human",
            actor_id="principal:missing",
        )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:orphan', 'human', 'Orphan', 'active',
                       '2026-12-23T00:00:00+00:00')"""
        )
    with pytest.raises(ValueError, match="Unknown audit actor"):
        store.record_audit_event(
            "unjoined_actor",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_kind="human",
            actor_id="principal:orphan",
        )
    with pytest.raises(ValueError, match="System audit actors"):
        store.record_audit_event(
            "invalid_system_actor",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_kind="system",
            actor_id=OWNER_PRINCIPAL_ID,
        )


def test_auth_audit_writes_reject_unknown_workspace(tmp_path):
    store = AuthStore(tmp_path / "audit-workspace.sqlite3")
    with pytest.raises(ValueError, match="Unknown audit workspace"):
        store.record_audit_event(
            "unknown_workspace",
            workspace_id="workspace:missing",
            actor_kind="system",
            actor_id=None,
        )



def test_auth_audit_writes_reject_suspended_human_actors(tmp_path):
    database = tmp_path / "suspended-human-audit.sqlite3"
    app = create_app(str(database))
    store = app.state.auth_store
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:suspended-audit', 'human', 'Suspended', 'suspended',
                       '2026-12-23T00:00:00+00:00')"""
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:suspended-audit', ?, 'principal:suspended-audit',
                   'editor', 'active', '2026-12-23T00:00:00+00:00'
               )""",
            (OWNER_WORKSPACE_ID,),
        )

    with pytest.raises(ValueError, match="Unknown audit actor"):
        store.record_audit_event(
            "suspended_human_actor",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_kind="human",
            actor_id="principal:suspended-audit",
        )
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="invalid audit actor attribution"):
            connection.execute(
                """INSERT INTO auth_audit_events(
                       occurred_at, event_type, subject, workspace_id, actor_kind, actor_id
                   ) VALUES (
                       '2026-12-23T00:00:00+00:00', 'suspended_human_actor',
                       'test', ?, 'human', 'principal:suspended-audit'
                   )""",
                (OWNER_WORKSPACE_ID,),
            )


def test_auth_audit_writes_reject_suspended_and_revoked_service_actors(tmp_path):
    database = tmp_path / "inactive-service-audit.sqlite3"
    app = create_app(str(database))
    store = app.state.auth_store
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO service_identities(id, name, status, created_at)
               VALUES (?, ?, ?, '2026-12-23T00:00:00+00:00')""",
            [
                ("service:suspended", "Suspended service", "suspended"),
                ("service:revoked", "Revoked service", "revoked"),
            ],
        )

    for service_id in ("service:suspended", "service:revoked"):
        with pytest.raises(ValueError, match="Unknown audit actor"):
            store.record_audit_event(
                "inactive_service_actor",
                workspace_id=OWNER_WORKSPACE_ID,
                actor_kind="service",
                actor_id=service_id,
            )
        with sqlite3.connect(database) as connection:
            with pytest.raises(sqlite3.IntegrityError, match="invalid audit actor attribution"):
                connection.execute(
                    """INSERT INTO auth_audit_events(
                           occurred_at, event_type, subject, workspace_id, actor_kind, actor_id
                       ) VALUES (
                           '2026-12-23T00:00:00+00:00', 'inactive_service_actor',
                           'test', ?, 'service', ?
                       )""",
                    (OWNER_WORKSPACE_ID, service_id),
                )
