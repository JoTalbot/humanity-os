from datetime import UTC, datetime, timedelta

import pytest

from humanity_os.agent_plan_execution import (
    AgentPlanExecutionLeaseLost,
    AgentPlanExecutionStore,
)
from humanity_os.schema import OWNER_PRINCIPAL_ID
from tests.test_agent_plan_execution import WORKSPACE, _approved_plan


def _execution_with_outbox_operation(tmp_path, *, idempotency_key, claim_outbox):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    now = datetime(2026, 12, 22, tzinfo=UTC)
    store = AgentPlanExecutionStore(database, lease_duration_seconds=5)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    step_token = store.claim_step(
        execution["id"], 0, worker_id="step-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    operation = store.enqueue_external_operation(
        execution["id"], 0, idempotency_key=idempotency_key,
        payload={"kind": "notification"}, lease_token=step_token,
        worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    claim = None
    if claim_outbox:
        claim = store.claim_outbox_operation(
            worker_id="dispatcher", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, lease_duration_seconds=30,
            now=now + timedelta(seconds=2),
        )
        assert claim["id"] == operation["id"]
    return store, execution, operation, claim, now


def test_expired_step_recovery_cancels_pending_outbox_operations(tmp_path):
    store, execution, operation, _, now = _execution_with_outbox_operation(
        tmp_path, idempotency_key="pending-after-step-failure",
        claim_outbox=False,
    )

    assert store.recover_expired_steps(
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=6),
    ) == 1

    failed_execution = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    recovered_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert failed_execution["status"] == "failed"
    assert recovered_operation["status"] == "cancelled"
    assert store.claim_outbox_operation(
        worker_id="late-dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=7),
    ) is None
    assert any(
        event["event_type"] == "outbox_delivery_cancelled"
        for event in failed_execution["events"]
    )


def test_expired_step_recovery_invalidates_inflight_outbox_claim(tmp_path):
    store, execution, operation, claim, now = _execution_with_outbox_operation(
        tmp_path, idempotency_key="claimed-before-step-failure",
        claim_outbox=True,
    )

    assert store.recover_expired_steps(
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=6),
    ) == 1

    failed_execution = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    recovered_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert failed_execution["status"] == "failed"
    assert recovered_operation["status"] == "unknown"
    assert recovered_operation["claim_token"] is None
    assert recovered_operation["claim_worker_id"] is None
    assert recovered_operation["claim_expires_at"] is None
    assert any(
        event["event_type"] == "outbox_delivery_unknown"
        for event in failed_execution["events"]
    )
    with pytest.raises(AgentPlanExecutionLeaseLost):
        store.record_outbox_outcome(
            operation["id"], claim_token=claim["claim_token"],
            worker_id="dispatcher", outcome="delivered",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=7),
        )
