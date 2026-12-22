import sqlite3
from datetime import UTC, datetime, timedelta

from humanity_os.agent_runtime import AgentRuntimeStore
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _add_workspace_member(database, workspace_id, principal_id):
    # Ensure the coordinated workspace schema exists even when a test starts
    # from the lower-level AgentRuntimeStore constructor.
    create_app(str(database))
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-06T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT OR IGNORE INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, ?, ?, 'personal', 'private', ?, '2026-12-06T00:00:00+00:00')""",
            (workspace_id, workspace_id.replace("workspace:", ""), workspace_id,
             OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2026-12-06T00:00:00+00:00')""",
            (f"membership:{principal_id}", workspace_id, principal_id),
        )


def test_request_scoped_lease_recovery_does_not_mutate_other_workspaces(tmp_path):
    database = tmp_path / "scoped-agent-recovery.sqlite3"
    store = AgentRuntimeStore(database, worker_id="scope-worker", lease_duration_seconds=30)
    started_at = datetime.now(UTC)
    recovery_at = started_at + timedelta(seconds=31)
    owner_workspace = "workspace:local-owner"
    foreign_workspace = "workspace:lease-recovery-foreign"

    _add_workspace_member(database, foreign_workspace, "principal:foreign-owner")
    owner_run = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=started_at,
        workspace_id=owner_workspace,
    )
    foreign_run = store.start_run(
        "researcher",
        "documents.search",
        "b" * 64,
        now=started_at,
        workspace_id=foreign_workspace,
        principal_id="principal:foreign-owner",
    )

    assert store.list_runs(
        now=recovery_at,
        workspace_id=owner_workspace,
        principal_id="principal:local-owner",
    )[0]["id"] == owner_run

    # Starting another owner-workspace run also performs maintenance, but must
    # not recover an expired run belonging to a different workspace.
    store.start_run(
        "researcher",
        "documents.search",
        "c" * 64,
        now=recovery_at,
        workspace_id=owner_workspace,
        principal_id="principal:local-owner",
    )

    with sqlite3.connect(database) as connection:
        statuses = dict(
            connection.execute(
                "SELECT id, status FROM agent_runs WHERE id IN (?, ?)",
                (owner_run, foreign_run),
            ).fetchall()
        )

    assert statuses[owner_run] == "failed"
    assert statuses[foreign_run] == "running"



def test_store_startup_recovery_is_limited_to_legacy_owner_workspace(tmp_path):
    database = tmp_path / "startup-agent-recovery-scope.sqlite3"
    app = create_app(str(database))
    _add_workspace_member(database, "workspace:startup-foreign", "principal:startup-foreign-owner")
    store = app.state.agent_runtime.store
    started_at = datetime.now(UTC)
    owner_run = store.start_run(
        "researcher",
        "documents.search",
        "d" * 64,
        now=started_at,
        workspace_id="workspace:local-owner",
    )
    foreign_run = store.start_run(
        "researcher",
        "documents.search",
        "e" * 64,
        now=started_at,
        workspace_id="workspace:startup-foreign",
        principal_id="principal:startup-foreign-owner",
    )

    expired_at = (started_at - timedelta(seconds=1)).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE agent_runs SET lease_expires_at = ? WHERE id IN (?, ?)",
            (expired_at, owner_run, foreign_run),
        )

    # Constructing another store runs startup recovery. It may recover legacy
    # owner-local rows, but must not fail another workspace's active run or
    # append an event there as a side effect of application startup.
    AgentRuntimeStore(database, worker_id="restart-worker", lease_duration_seconds=30)

    with sqlite3.connect(database) as connection:
        statuses = dict(
            connection.execute(
                "SELECT id, status FROM agent_runs WHERE id IN (?, ?)",
                (owner_run, foreign_run),
            ).fetchall()
        )
        recovery_events = connection.execute(
            """SELECT id, workspace_id FROM agent_events
               WHERE event_type = 'tool_invocation_failed'
               AND run_id = ?""",
            (owner_run,),
        ).fetchall()
        recovery_authorship = connection.execute(
            """SELECT actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'agent_events' AND resource_id = ?""",
            (recovery_events[0][0],),
        ).fetchone()

    assert statuses[owner_run] == "failed"
    assert statuses[foreign_run] == "running"
    assert len(recovery_events) == 1
    assert recovery_events[0][1] == OWNER_WORKSPACE_ID
    # Recovery is a system operation, but its event inherits the initiating
    # principal's private visibility rather than becoming workspace-visible.
    assert recovery_authorship == ("human", OWNER_PRINCIPAL_ID, "personal_private")
    assert store.list_events(
        owner_run,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id="principal:unrelated-admin",
    ) == []
    assert len(store.list_events(
        owner_run,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 2



def test_explicit_none_recovery_scope_fails_closed_and_omitted_scope_defaults_to_owner(tmp_path):
    database = tmp_path / "none-agent-recovery-scope.sqlite3"
    app = create_app(str(database))
    _add_workspace_member(database, "workspace:none-foreign", "principal:none-foreign-owner")
    store = app.state.agent_runtime.store
    started_at = datetime.now(UTC)
    owner_run = store.start_run(
        "researcher", "documents.search", "f" * 64,
        now=started_at, workspace_id=OWNER_WORKSPACE_ID,
    )
    foreign_run = store.start_run(
        "researcher", "documents.search", "1" * 64,
        now=started_at, workspace_id="workspace:none-foreign",
        principal_id="principal:none-foreign-owner",
    )
    expired_at = (started_at - timedelta(seconds=1)).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE agent_runs SET lease_expires_at = ? WHERE id IN (?, ?)",
            (expired_at, owner_run, foreign_run),
        )

    # An explicit null scope must not be converted into owner-workspace access.
    assert store.recover_expired_runs(workspace_id=None) == 0
    with sqlite3.connect(database) as connection:
        statuses = dict(
            connection.execute(
                "SELECT id, status FROM agent_runs WHERE id IN (?, ?)",
                (owner_run, foreign_run),
            ).fetchall()
        )
    assert statuses[owner_run] == "running"
    assert statuses[foreign_run] == "running"

    # Omitting the scope keeps the documented owner-workspace default.
    recovered = store.recover_expired_runs()

    with sqlite3.connect(database) as connection:
        statuses = dict(
            connection.execute(
                "SELECT id, status FROM agent_runs WHERE id IN (?, ?)",
                (owner_run, foreign_run),
            ).fetchall()
        )
        foreign_events = connection.execute(
            "SELECT COUNT(*) FROM agent_events WHERE run_id = ? "
            "AND event_type = 'tool_invocation_failed'",
            (foreign_run,),
        ).fetchone()[0]

    assert recovered == 1
    assert statuses[owner_run] == "failed"
    assert statuses[foreign_run] == "running"
    assert foreign_events == 0

def test_workspace_scoped_recovery_preserves_private_run_authorship(tmp_path):
    database = tmp_path / "private-agent-recovery.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    started_at = datetime.now(UTC)
    recovery_at = started_at + timedelta(seconds=31)
    workspace_id = OWNER_WORKSPACE_ID
    author_id = "principal:private-recovery-author"
    _add_workspace_member(database, workspace_id, author_id)
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=started_at,
        workspace_id=workspace_id,
        principal_id=author_id,
    )

    # create_app uses the production 60-second lease; expire this run
    # explicitly so the recovery timestamp is deterministic in CI.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE agent_runs SET lease_expires_at = ? WHERE id = ?",
            ((started_at - timedelta(seconds=1)).isoformat(), run_id),
        )

    assert store.recover_expired_runs(
        now=recovery_at, workspace_id=workspace_id
    ) == 1

    with sqlite3.connect(database) as connection:
        event = connection.execute(
            """SELECT id FROM agent_events
               WHERE run_id = ? AND event_type = 'tool_invocation_failed'""",
            (run_id,),
        ).fetchone()
        authorship = connection.execute(
            """SELECT actor_kind, actor_id, visibility
               FROM resource_authorship
               WHERE resource_type = 'agent_events' AND resource_id = ?""",
            (event[0],),
        ).fetchone()

    assert authorship == ("human", author_id, "personal_private")
    assert store.list_events(
        run_id, workspace_id=workspace_id, principal_id=author_id
    )[-1]["event_type"] == "tool_invocation_failed"
    assert store.list_events(
        run_id,
        workspace_id=workspace_id,
        principal_id="principal:unrelated-member",
    ) == []

