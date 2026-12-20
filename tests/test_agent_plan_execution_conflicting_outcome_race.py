"""Concurrency regression for conflicting Agent Runtime Outbox outcomes."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

from humanity_os.agent_plan_execution import (
    AgentPlanExecutionLeaseLost,
    AgentPlanExecutionStore,
)
from humanity_os.agent_plans import AgentPlanProposal, AgentPlanStore
from humanity_os.schema import OWNER_PRINCIPAL_ID


WORKSPACE =WORKSPACE = "workspace:local-owner"


def _approved_plan(database):
    plans = AgentPlanStore(database)
    proposal = AgentPlanProposal.model_validate({
        "agent_id": "curator",
        "title": "Outbox conflicting outcome race",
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


def test_concurrent_conflicting_outbox_outcomes_commit_once(tmp_path):
    database = tmp_path / "conflicting-outbox-outcome.sqlite3"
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
        execution["id"], 0, idempotency_key="conflicting-outcome-race",
        payload={"kind": "single-delivery"},
        lease_token=step_token, worker_id="step-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=1),
    )
    claim = store.claim_outbox_operation(
        worker_id="dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
    )
    assert claim["id"] == operation["id"]

    barrier = Barrier(2)
    action_time = now + timedelta(seconds=3)

    def record_outcome(outcome):
        barrier.wait()
        try:
            return store.record_outbox_outcome(
                operation["id"], claim_token=claim["claim_token"],
                worker_id="dispatcher", outcome=outcome,
                error="adapter rejected delivery" if outcome == "failed" else None,
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=action_time,
            )
        except AgentPlanExecutionLeaseLost as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(record_outcome, "delivered"),
            pool.submit(record_outcome, "failed"),
        ]
        results = [future.result(timeout=10) for future in futures]

    successes = [result for result in results if isinstance(result, dict)]
    rejected = [
        result for result in results
        if isinstance(result, AgentPlanExecutionLeaseLost)
    ]
    assert len(successes) == 1
    assert len(rejected) == 1
    winning_status = successes[0]["status"]
    assert winning_status in {"delivered", "failed"}

    final = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    final_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert final_operation["status"] == winning_status
    assert final_operation["attempt_count"] == 1
    assert final_operation["claim_token"] is None
    assert final_operation["claim_worker_id"] is None
    assert final_operation["claim_expires_at"] is None
    if winning_status == "failed":
        assert final_operation["last_error"] == "adapter rejected delivery"
    else:
        assert final_operation["last_error"] is None

    event_types = [event["event_type"] for event in final["events"]]
    assert event_types.count("outbox_delivery_claimed") == 1
    assert event_types.count(f"outbox_delivery_{winning_status}") == 1
    losing_status = "failed" if winning_status == "delivered" else "delivered"
    assert event_types.count(f"outbox_delivery_{losing_status}") == 0
    assert store.claim_outbox_operation(
        worker_id="dispatcher-after-outcome", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=action_time + timedelta(seconds=1),
    ) is None
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
