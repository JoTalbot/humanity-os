from datetime import UTC, datetime, timedelta
import sqlite3

from humanity_os.agent_runtime import AgentRuntimeStore


def test_request_scoped_lease_recovery_does_not_mutate_other_workspaces(tmp_path):
    database = tmp_path / "scoped-agent-recovery.sqlite3"
    store = AgentRuntimeStore(database, worker_id="scope-worker", lease_duration_seconds=30)
    started_at = datetime.now(UTC)
    recovery_at = started_at + timedelta(seconds=31)
    owner_workspace = "workspace:local-owner"
    foreign_workspace = "workspace:lease-recovery-foreign"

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
