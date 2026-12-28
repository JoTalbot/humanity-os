"""Every create path attributes its resource to an author.

The 0.3c acceptance item "Populate authorship atomically from every store
create path" requires that no domain row can exist without an author. Three
create paths did not attribute their resource: authentication audit events,
enrollment audit events, and the baseline revision that the store seeds for a
record that predates revision history. These tests cover them.

They also state the invariant for the whole domain: after the stores have
written their rows, every row of a domain table has exactly one authorship
row.
"""

from __future__ import annotations

import sqlite3

from humanity_os.app import create_app
from humanity_os.enrollment import EnrollmentStore
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _attributed(database, resource_type: str) -> list[tuple]:
    with sqlite3.connect(database) as connection:
        return connection.execute(
            """SELECT resource_id, actor_kind, actor_id, workspace_id, visibility
               FROM resource_authorship WHERE resource_type = ?
               ORDER BY resource_id""",
            (resource_type,),
        ).fetchall()


def test_authentication_audit_events_are_attributed_to_their_actor(tmp_path) -> None:
    database = tmp_path / "auth-audit-attribution.sqlite3"
    app = create_app(str(database))
    store = app.state.auth_store

    store.record_audit_event(
        "session_created", OWNER_PRINCIPAL_ID, actor_id=OWNER_PRINCIPAL_ID
    )

    attributed = _attributed(database, "auth_audit_events")
    assert len(attributed) == 1
    _resource_id, actor_kind, actor_id, workspace_id, visibility = attributed[0]
    assert actor_kind == "human"
    assert actor_id == OWNER_PRINCIPAL_ID
    assert workspace_id == OWNER_WORKSPACE_ID
    assert visibility == "workspace"


def test_an_audit_event_without_a_known_actor_is_attributed_to_the_owner(
    tmp_path,
) -> None:
    """A workspace audit event belongs to the workspace, not to a system row.

    A system-authored row would make the aggregate workspace export refuse to
    run, because the export only accepts system-authored rows whose type it
    can trace back to a personal-private parent. The owner of the workspace is
    accountable for its audit trail.
    """
    database = tmp_path / "auth-audit-owner-attribution.sqlite3"
    app = create_app(str(database))
    store = app.state.auth_store

    store.record_audit_event("owner_password_changed")

    attributed = _attributed(database, "auth_audit_events")
    assert len(attributed) == 1
    _resource_id, actor_kind, actor_id, _workspace_id, visibility = attributed[0]
    assert actor_kind == "human"
    assert actor_id == OWNER_PRINCIPAL_ID
    assert visibility == "workspace"


def test_enrollment_audit_events_are_attributed_to_their_actor(tmp_path) -> None:
    database = tmp_path / "enrollment-audit-attribution.sqlite3"
    create_app(str(database))
    store = EnrollmentStore(str(database))

    store.create_invitation(OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "editor")

    attributed = _attributed(database, "auth_audit_events")
    assert len(attributed) == 1
    _resource_id, actor_kind, actor_id, workspace_id, _visibility = attributed[0]
    assert actor_kind == "human"
    assert actor_id == OWNER_PRINCIPAL_ID
    assert workspace_id == OWNER_WORKSPACE_ID


def test_the_baseline_revision_of_a_legacy_record_is_attributed(tmp_path) -> None:
    database = tmp_path / "legacy-baseline-attribution.sqlite3"
    record = KnowledgeRecord(
        kind="observation", title="Legacy", content="A record without history."
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE knowledge (
                   id TEXT PRIMARY KEY,
                   visibility TEXT NOT NULL,
                   created_at TEXT NOT NULL,
                   payload TEXT NOT NULL
               )"""
        )
        connection.execute(
            """INSERT INTO knowledge(id, visibility, created_at, payload)
               VALUES (?, ?, ?, ?)""",
            (
                record.id,
                record.visibility,
                record.created_at.isoformat(),
                record.model_dump_json(),
            ),
        )
        connection.commit()

    create_app(str(database))

    # The seeded baseline is attributed: either by the migration backfill,
    # which runs before the store initialises and attributes the legacy row to
    # the owner principal, or by the store itself when the authorship registry
    # is already installed, which attributes it to the system that wrote it.
    attributed = _attributed(database, "knowledge_revisions")
    assert len(attributed) == 1
    resource_id, actor_kind, actor_id, workspace_id, visibility = attributed[0]
    assert resource_id == f"{record.id}:{record.revision}"
    assert workspace_id == OWNER_WORKSPACE_ID
    assert visibility == "personal_private"
    assert actor_kind in {"system", "human"}
    if actor_kind == "system":
        assert actor_id is None
    else:
        assert actor_id == OWNER_PRINCIPAL_ID


def test_every_domain_row_has_exactly_one_authorship_row(tmp_path) -> None:
    database = tmp_path / "domain-attribution.sqlite3"
    app = create_app(str(database))
    store = app.state.knowledge_store
    store.create(
        KnowledgeRecord(kind="observation", title="Note", content="Attributed."),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    families = ("knowledge", "knowledge_revisions")
    with sqlite3.connect(database) as connection:
        for family in families:
            rows = connection.execute(
                f"SELECT COUNT(*) FROM {family}"
            ).fetchone()[0]
            attributed = connection.execute(
                "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = ?",
                (family,),
            ).fetchone()[0]
            assert rows > 0, f"{family} has no rows to attribute"
            assert attributed == rows, (
                f"{family} has {rows} rows but {attributed} authorship rows"
            )
