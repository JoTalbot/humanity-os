"""Boundary regressions for Agent Runtime Outbox claim expiry."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

import pytest

from humanity_os.agent_plan_execution import (
    AgentPlanExecutionLeaseLost,
    AgentPlanExecutionStore,
)
from humanity_os.agent_plans import AgentPlanProposal, AgentPlanStore
from humanity_os.schema import OWNER_PRINCIPAL_ID


WORKSPACE = "workspace:local-owner"


def _approved_plan(database):
    plans = AgentPlanStore(database)
    proposal = AgentPlanProposal.model_validate({
        "agent_id": "curator",
        "title": "Outbox claim expiry boundary",
        "steps": [
            {"tool_name": "documents.context", "arguments": {"query": "source"}},
            {"tool_name": "memory.propose", "arguments": {
                "title": "Candidate",
                "content": "Evidence-backed note",
                "rationale": "Relevant source context",
            }},
        ],
    })
    plan = plans.create_plan(
        proposal, workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    return plans.approve_plan(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )


@pytest.mark.parametrize("at_expiry", [False, True])
def test_outbox_claim_outcome_is_valid_only_before_exact_expiry(tmp_path, at_expiry):
    database = tmp_path / f"outbox-claim-expiry-{at_expiry}.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database, lease_duration_seconds=10)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    step_token = store.claim_step(
        execution["id"], 0, worker_id="step-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    operation = store.enqueue_external_operation(
        execution["id"], 0, idempotency_key=f"claim-expiry-{at_expiry}",
        payload={"kind": "boundary-check"},
        lease_token=step_token, worker_id="step-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=1),
    )
    claim_time = now + timedelta(seconds=2)
    claim = store.claim_outbox_operation(
        worker_id="dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, lease_duration_seconds=5,
        now=claim_time,
    )
    assert claim["id"] == operation["id"]
    expiry = claim_time + timedelta(seconds=5)
    outcome_time = expiry if at_expiry else expiry - timedelta(microseconds=1)

    if at_expiry:
        with pytest.raises(AgentPlanExecutionLeaseLost, match="expired"):
            store.record_outbox_outcome(
                operation["id"], claim_token=claim["claim_token"],
                worker_id="dispatcher", outcome="delivered",
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=outcome_time,
            )
        # Expiry recovery is performed by the next claim attempt. It must
        # fence the ambiguous attempt rather than silently retry delivery.
        assert store.claim_outbox_operation(
            worker_id="dispatcher-next", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=expiry,
        ) is None
        expected_status = "unknown"
    else:
        result = store.record_outbox_outcome(
            operation["id"], claim_token=claim["claim_token"],
            worker_id="dispatcher", outcome="delivered",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=outcome_time,
        )
        assert result["status"] == "delivered"
        expected_status = "delivered"

    final_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert final_operation["status"] == expected_status
    assert final_operation["attempt_count"] == 1
    assert final_operation["claim_token"] is None
    assert final_operation["claim_worker_id"] is None
    assert final_operation["claim_expires_at"] is None
    assert store.claim_outbox_operation(
        worker_id="dispatcher-after-boundary", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=expiry + timedelta(seconds=1),
    ) is None

    events = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )["events"]
    outcome_events = [
        event for event in events
        if event["event_type"] in {
            "outbox_delivery_delivered", "outbox_delivery_unknown",
        }
    ]
    assert len(outcome_events) == 1
    assert outcome_events[0]["event_type"] == (
        "outbox_delivery_unknown" if at_expiry else "outbox_delivery_delivered"
    )
    if at_expiry:
        assert outcome_events[0]["details"] == {
            "operation_id": operation["id"],
            "reason": "claim_expired",
        }
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
