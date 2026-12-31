import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from humanity_os.agent_runtime import AgentRunLeaseLost
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID


def test_agent_lease_renewal_and_side_effect_transaction_are_workspace_scoped(tmp_path):
    database = tmp_path / "workspace-scoped-agent-lease.sqlite3"
    now = datetime.now(UTC)
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    foreign_workspace = "workspace:lease-foreign"
    foreign_principal = "principal:lease-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Lease test principal', 'active', ?)""",
            (foreign_principal, now.isoformat()),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'lease-foreign', 'Lease foreign', 'shared', 'private', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, now.isoformat()),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (
                "membership:lease-foreign",
                foreign_workspace,
                foreign_principal,
                now.isoformat(),
            ),
        )
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=now,
        workspace_id=foreign_workspace,
        principal_id=foreign_principal,
    )

    # A known foreign run ID must not let the same worker renew its lease
    # through the owner workspace scope.
    with pytest.raises(AgentRunLeaseLost):
        store.renew_run_lease(run_id, workspace_id="workspace:local-owner", now=now + timedelta(seconds=5))
    with pytest.raises(AgentRunLeaseLost), store.owned_lease_transaction(
        run_id, workspace_id="workspace:local-owner"
    ):
        pytest.fail("foreign lease transaction unexpectedly opened")

    # The correct workspace retains its normal lease lifecycle.
    store.renew_run_lease(
        run_id, workspace_id=foreign_workspace, now=now + timedelta(seconds=10)
    )
    with store.owned_lease_transaction(
        run_id, workspace_id=foreign_workspace, principal_id=foreign_principal
    ):
        pass

def test_finish_run_rejects_foreign_workspace_without_mutating_run_or_events(tmp_path):
    import sqlite3

    from humanity_os.app import create_app
    from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

    database = tmp_path / "workspace-scoped-agent-finish.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    started_at = datetime.now(UTC)
    run_workspace = OWNER_WORKSPACE_ID
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "b" * 64,
        now=started_at,
        workspace_id=run_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    with sqlite3.connect(database) as connection:
        before_run = connection.execute(
            "SELECT status, finished_at, result_digest, error_code, workspace_id "
            "FROM agent_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        before_events = connection.execute(
            "SELECT COUNT(*) FROM agent_events WHERE run_id = ?",
            (run_id,),
        ).fetchone()[0]

    # A known run ID cannot be completed through another workspace scope.
    with pytest.raises(ValueError, match="missing or already finished"):
        store.finish_run(
            run_id,
            result_digest="c" * 64,
            workspace_id="workspace:finish-foreign",
        )

    with sqlite3.connect(database) as connection:
        after_run = connection.execute(
            "SELECT status, finished_at, result_digest, error_code, workspace_id "
            "FROM agent_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        after_events = connection.execute(
            "SELECT COUNT(*) FROM agent_events WHERE run_id = ?",
            (run_id,),
        ).fetchone()[0]

    assert after_run == before_run
    assert after_events == before_events

    # The correct workspace can still finish the run and append its event.
    store.finish_run(
        run_id,
        result_digest="d" * 64,
        workspace_id=run_workspace,
    )
    with sqlite3.connect(database) as connection:
        finished = connection.execute(
            "SELECT status, result_digest FROM agent_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        completed_event = connection.execute(
            "SELECT id FROM agent_events WHERE run_id = ? "
            "AND event_type = 'tool_invocation_completed'",
            (run_id,),
        ).fetchone()

    assert finished == ("completed", "d" * 64)
    assert completed_event is not None
    assert store.list_events(
        run_id,
        workspace_id=run_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )[-1]["event_type"] == "tool_invocation_completed"
