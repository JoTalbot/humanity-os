from datetime import UTC, datetime, timedelta

import pytest

from humanity_os.agent_runtime import AgentRunLeaseLost, AgentRuntimeStore


def test_agent_lease_renewal_and_side_effect_transaction_are_workspace_scoped(tmp_path):
    database = tmp_path / "workspace-scoped-agent-lease.sqlite3"
    now = datetime(2026, 12, 14, 20, 30, tzinfo=UTC)
    store = AgentRuntimeStore(
        database,
        worker_id="shared-worker",
        lease_duration_seconds=60,
    )
    foreign_workspace = "workspace:lease-foreign"
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=now,
        workspace_id=foreign_workspace,
        principal_id="principal:foreign-author",
    )

    # A known foreign run ID must not let the same worker renew its lease
    # through the owner workspace scope.
    with pytest.raises(AgentRunLeaseLost):
        store.renew_run_lease(run_id, workspace_id="workspace:local-owner", now=now + timedelta(seconds=5))
    with pytest.raises(AgentRunLeaseLost):
        with store.owned_lease_transaction(
            run_id, workspace_id="workspace:local-owner"
        ):
            pytest.fail("foreign lease transaction unexpectedly opened")

    # The correct workspace retains its normal lease lifecycle.
    store.renew_run_lease(
        run_id, workspace_id=foreign_workspace, now=now + timedelta(seconds=10)
    )
    with store.owned_lease_transaction(run_id, workspace_id=foreign_workspace):
        pass
