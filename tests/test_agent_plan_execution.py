import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event

import pytest

from humanity_os.agent_plan_execution import (
    AgentPlanExecutionLeaseLost,
    AgentPlanExecutionStore,
)
from humanity_os.agent_plans import AgentPlanProposal, AgentPlanStore
from humanity_os.schema import OWNER_PRINCIPAL_ID

WORKSPACE = "workspace:local-owner"


def _approved_plan(database, *, agent_id="curator", workspace_id=WORKSPACE):
    plans = AgentPlanStore(database)
    proposal = AgentPlanProposal.model_validate({
        "agent_id": agent_id,
        "title": "Review and propose a memory update",
        "steps": [
            {"tool_name": "documents.context", "arguments": {"query": "source material"}},
            {"tool_name": "memory.propose", "arguments": {
                "title": "Candidate", "content": "Evidence-backed note",
                "rationale": "Relevant source context",
            }},
        ],
    })
    plan = plans.create_plan(
        proposal, workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID
    )
    return plans.approve_plan(
        plan["id"], workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID
    )


@pytest.mark.parametrize(
    "workspace_id",
    ["", " ", " workspace:local-owner", "workspace:local-owner ", "\u00a0workspace:local-owner"],
)
def test_execution_scope_rejects_noncanonical_workspace_identity(
    tmp_path, workspace_id
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    with pytest.raises(ValueError, match="workspace scope"):
        store.get_execution(
            "missing", workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID
        )


def test_execution_scope_accepts_canonical_workspace_identity(tmp_path):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    with pytest.raises(LookupError, match="not found"):
        store.get_execution(
            "missing", workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
        )


def test_execution_requires_owner_and_approved_plan(tmp_path):
    database = tmp_path / "execution.sqlite3"
    approved = _approved_plan(database)
    executions = AgentPlanExecutionStore(database)

    with pytest.raises(PermissionError):
        executions.create_execution(
            approved["id"], workspace_id=WORKSPACE, principal_id="principal:other"
        )

    pending = AgentPlanStore(database).create_plan(
        AgentPlanProposal.model_validate({
            "agent_id": "researcher", "title": "Pending",
            "steps": [{"tool_name": "knowledge.search", "arguments": {"query": "x"}}],
        }),
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
    )
    with pytest.raises(ValueError, match="approved"):
        executions.create_execution(
            pending["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
        )


def test_execution_enforces_sequential_leases_and_human_checkpoint(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database, lease_duration_seconds=10)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    assert execution["status"] == "ready"
    assert [step["status"] for step in execution["steps"]] == [
        "pending", "awaiting_confirmation"
    ]

    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    with pytest.raises(ValueError, match="order"):
        executions.claim_step(
            execution["id"], 1, worker_id="worker-a", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
    with pytest.raises(AgentPlanExecutionLeaseLost):
        executions.complete_step(
            execution["id"], 0, lease_token=token, worker_id="worker-b",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=1),
        )

    after_first = executions.complete_step(
        execution["id"], 0, lease_token=token, worker_id="worker-a",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=1),
    )
    assert after_first["status"] == "awaiting_confirmation"
    with pytest.raises(ValueError, match="not ready"):
        executions.claim_step(
            execution["id"], 1, worker_id="worker-a", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
        )

    confirmed = executions.confirm_step(
        execution["id"], 1, workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
    )
    assert confirmed["steps"][1]["status"] == "pending"
    second_token = executions.claim_step(
        execution["id"], 1, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=3),
    )
    completed = executions.complete_step(
        execution["id"], 1, lease_token=second_token, worker_id="worker-a",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=4),
    )
    assert completed["status"] == "completed"
    with pytest.raises(ValueError, match="already has an execution"):
        executions.create_execution(
            plan["id"], workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=5),
        )
    assert [event["event_type"] for event in completed["events"]] == [
        "execution_prepared", "step_leased", "step_completed",
        "step_confirmed", "step_leased", "step_completed",
    ]


def test_cancel_revokes_active_step_lease(tmp_path):
    database = tmp_path / "execution.sqlite3"
    # Use a read-only one-step plan to exercise cancellation of an active lease.
    plans = AgentPlanStore(database)
    read_only = plans.create_plan(
        AgentPlanProposal.model_validate({
            "agent_id": "researcher", "title": "Read-only",
            "steps": [{"tool_name": "knowledge.search", "arguments": {"query": "x"}}],
        }),
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
    )
    read_only = plans.approve_plan(
        read_only["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    executions = AgentPlanExecutionStore(database)
    execution = executions.create_execution(
        read_only["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    cancelled = executions.cancel_execution(
        execution["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    assert cancelled["status"] == "cancelled"
    assert cancelled["steps"][0]["status"] == "cancelled"
    with pytest.raises(AgentPlanExecutionLeaseLost):
        executions.complete_step(
            execution["id"], 0, lease_token=token, worker_id="worker-a",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )


def test_expired_step_lease_fails_closed_without_automatic_retry(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database, lease_duration_seconds=2)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    expired = now + timedelta(seconds=3)
    assert executions.recover_expired_steps(
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=expired
    ) == 1
    recovered = executions.get_execution(
        execution["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    assert recovered["status"] == "failed"
    assert recovered["steps"][0]["status"] == "failed"
    with pytest.raises(AgentPlanExecutionLeaseLost):
        executions.complete_step(
            execution["id"], 0, lease_token=token, worker_id="worker-a",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=expired,
        )
    assert executions.recover_expired_steps(
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=expired
    ) == 0


def test_expired_step_recovery_fences_pending_and_claimed_outbox_operations(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database, lease_duration_seconds=2)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    step_token = executions.claim_step(
        execution["id"], 0, worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    outbox_args = {
        "execution_id": execution["id"],
        "step_index": 0,
        "lease_token": step_token,
        "worker_id": "step-worker",
        "workspace_id": WORKSPACE,
        "principal_id": OWNER_PRINCIPAL_ID,
        "now": now + timedelta(seconds=1),
    }
    first = executions.enqueue_external_operation(
        idempotency_key="recovery-claimed",
        payload={"sequence": 1},
        **outbox_args,
    )
    pending = executions.enqueue_external_operation(
        idempotency_key="recovery-pending",
        payload={"sequence": 2},
        **outbox_args,
    )
    claim = executions.claim_outbox_operation(
        worker_id="dispatcher",
        workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=2),
    )
    assert claim["id"] in {first["id"], pending["id"]}
    claimed_id = claim["id"]
    pending_id = pending["id"] if claimed_id == first["id"] else first["id"]

    expired = now + timedelta(seconds=3)
    assert executions.recover_expired_steps(
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=expired
    ) == 1
    assert executions.get_outbox_operation(
        claimed_id, workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )["status"] == "unknown"
    assert executions.get_outbox_operation(
        pending_id, workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )["status"] == "cancelled"
    assert executions.claim_outbox_operation(
        worker_id="dispatcher-next",
        workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
        now=expired + timedelta(seconds=1),
    ) is None
    with pytest.raises(AgentPlanExecutionLeaseLost):
        executions.record_outbox_outcome(
            claimed_id,
            claim_token=claim["claim_token"],
            worker_id="dispatcher",
            outcome="delivered",
            workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
            now=expired + timedelta(seconds=1),
        )
    assert executions.recover_expired_steps(
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=expired
    ) == 0
    events = executions.get_execution(
        execution["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )["events"]
    recovery_events = [
        event for event in events
        if event["event_type"] in {
            "outbox_delivery_cancelled", "outbox_delivery_unknown"
        }
    ]
    assert {event["event_type"] for event in recovery_events} == {
        "outbox_delivery_cancelled", "outbox_delivery_unknown"
    }
    assert all(
        event["details"]["reason"] == "step_lease_expired"
        for event in recovery_events
    )


def test_execution_audit_events_are_append_only_and_workspace_scoped(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    with pytest.raises(LookupError):
        executions.get_execution(
            execution["id"], workspace_id="workspace:other",
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE agent_plan_execution_events SET event_type = 'tampered' "
                "WHERE execution_id = ?", (execution["id"],)
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM agent_plan_execution_events WHERE execution_id = ?",
                (execution["id"],),
            )



def test_step_lease_renewal_is_worker_bound_and_extends_live_lease(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database, lease_duration_seconds=2)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    with pytest.raises(AgentPlanExecutionLeaseLost):
        executions.renew_step_lease(
            execution["id"], 0, lease_token=token, worker_id="worker-b",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=1),
        )
    executions.renew_step_lease(
        execution["id"], 0, lease_token=token, worker_id="worker-a",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=1),
    )
    completed = executions.complete_step(
        execution["id"], 0, lease_token=token, worker_id="worker-a",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=2, milliseconds=500),
    )
    assert completed["steps"][0]["status"] == "completed"
def test_execution_rejects_tampered_approved_plan_steps(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE agent_plans SET steps_json = '[]' WHERE id = ?", (plan["id"],)
        )
    executions = AgentPlanExecutionStore(database)
    with pytest.raises(ValueError, match="integrity"):
        executions.create_execution(
            plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
        )



def test_completion_racing_cancellation_has_one_serialized_terminal_outcome(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plans = AgentPlanStore(database)
    proposal = plans.create_plan(
        AgentPlanProposal.model_validate({
            "agent_id": "researcher",
            "title": "Read-only race fixture",
            "steps": [{"tool_name": "knowledge.search", "arguments": {"query": "x"}}],
        }),
        workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    plan = plans.approve_plan(
        proposal["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    executions = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    barrier = Barrier(2)

    def race(action):
        barrier.wait()
        try:
            return action()
        except (AgentPlanExecutionLeaseLost, ValueError) as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        completion = pool.submit(
            race,
            lambda: executions.complete_step(
                execution["id"], 0, lease_token=token, worker_id="worker-a",
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=now + timedelta(seconds=1),
            ),
        )
        cancellation = pool.submit(
            race,
            lambda: executions.cancel_execution(
                execution["id"], workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
            ),
        )
        completion_result = completion.result(timeout=10)
        cancellation_result = cancellation.result(timeout=10)

    final = executions.get_execution(
        execution["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    event_types = [event["event_type"] for event in final["events"]]
    assert final["steps"][0]["status"] == final["status"]
    if final["status"] == "completed":
        assert isinstance(completion_result, dict)
        assert isinstance(cancellation_result, ValueError)
        assert event_types == ["execution_prepared", "step_leased", "step_completed"]
    else:
        assert final["status"] == "cancelled"
        assert isinstance(completion_result, AgentPlanExecutionLeaseLost)
        assert isinstance(cancellation_result, dict)
        assert event_types == ["execution_prepared", "step_leased", "execution_cancelled"]



def test_simultaneous_workers_cannot_claim_the_same_execution_step(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    barrier = Barrier(2)

    def claim(worker_id):
        barrier.wait()
        try:
            token = executions.claim_step(
                execution["id"], 0, worker_id=worker_id, workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID, now=now,
            )
            return worker_id, token
        except ValueError as exc:
            return worker_id, exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [
            pool.submit(claim, "worker-a"),
            pool.submit(claim, "worker-b"),
        ]
        outcomes = [result.result(timeout=10) for result in results]

    winners = [(worker, result) for worker, result in outcomes if isinstance(result, str)]
    losers = [(worker, result) for worker, result in outcomes if isinstance(result, ValueError)]
    assert len(winners) == 1
    assert len(losers) == 1
    worker_id, token = winners[0]
    completed = executions.complete_step(
        execution["id"], 0, lease_token=token, worker_id=worker_id,
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=1),
    )
    assert completed["status"] == "awaiting_confirmation"
    assert [event["event_type"] for event in completed["events"]] == [
        "execution_prepared", "step_leased", "step_completed"
    ]



def test_execution_materialization_rolls_back_when_audit_append_fails(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER reject_execution_prepared_event
               BEFORE INSERT ON agent_plan_execution_events
               WHEN NEW.event_type = 'execution_prepared'
               BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        executions.create_execution(
            plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
        )

    with sqlite3.connect(database) as connection:
        execution_count = connection.execute(
            "SELECT COUNT(*) FROM agent_plan_executions"
        ).fetchone()[0]
        step_count = connection.execute(
            "SELECT COUNT(*) FROM agent_plan_execution_steps"
        ).fetchone()[0]
        event_count = connection.execute(
            "SELECT COUNT(*) FROM agent_plan_execution_events"
        ).fetchone()[0]
    assert (execution_count, step_count, event_count) == (0, 0, 0)


def test_owned_step_effect_transaction_commits_effect_and_audit_together(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database)
    now = datetime.now(UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE local_step_effects (execution_id TEXT NOT NULL, value TEXT NOT NULL)"
        )

    with executions.owned_step_effect_transaction(
        execution["id"], 0, lease_token=token, worker_id="worker-a",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
    ) as connection:
        connection.execute(
            "INSERT INTO local_step_effects VALUES (?, ?)",
            (execution["id"], "committed"),
        )

    result = executions.get_execution(
        execution["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    with sqlite3.connect(database) as connection:
        effect = connection.execute(
            "SELECT value FROM local_step_effects WHERE execution_id = ?",
            (execution["id"],),
        ).fetchone()
    assert effect == ("committed",)
    assert result["events"][-1]["event_type"] == "step_effect_committed"


def test_owned_step_effect_transaction_rolls_back_if_lease_expires_mid_transaction(
    tmp_path, monkeypatch,
):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database, lease_duration_seconds=1)
    now = datetime.now(UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE local_step_effects (execution_id TEXT NOT NULL, value TEXT NOT NULL)"
        )
    monkeypatch.setattr(executions, "_now", lambda value=None: value or now + timedelta(seconds=2))

    with pytest.raises(AgentPlanExecutionLeaseLost, match="expired"), executions.owned_step_effect_transaction(
        execution["id"], 0, lease_token=token, worker_id="worker-a",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    ) as connection:
            connection.execute(
                "INSERT INTO local_step_effects VALUES (?, ?)",
                (execution["id"], "must-rollback"),
            )

    result = executions.get_execution(
        execution["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    with sqlite3.connect(database) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM local_step_effects WHERE execution_id = ?",
            (execution["id"],),
        ).fetchone()[0]
    assert count == 0
    assert result["events"][-1]["event_type"] == "step_leased"


def test_owned_step_effect_transaction_rejects_wrong_worker_and_expired_lease(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database, lease_duration_seconds=1)
    now = datetime.now(UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,    )
    with pytest.raises(AgentPlanExecutionLeaseLost), executions.owned_step_effect_transaction(
        execution["id"], 0, lease_token=token, worker_id="worker-b",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    ):
        pytest.fail("A non-owner worker must not enter the effect transaction")

    with pytest.raises(AgentPlanExecutionLeaseLost), executions.owned_step_effect_transaction(
        execution["id"], 0, lease_token=token, worker_id="worker-a",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=2),
    ):
        pytest.fail("An expired lease must not enter the effect transaction")


def test_cancellation_serializes_after_in_flight_local_effect_transaction(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database)
    now = datetime.now(UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE local_step_effects (execution_id TEXT NOT NULL, value TEXT NOT NULL)"
        )
    effect_entered = Event()
    allow_effect_commit = Event()
    cancellation_started = Event()

    def perform_effect():
        with executions.owned_step_effect_transaction(
            execution["id"], 0, lease_token=token, worker_id="worker-a",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        ) as connection:
            connection.execute(
                "INSERT INTO local_step_effects VALUES (?, ?)",
                (execution["id"], "committed-before-cancel"),
            )
            effect_entered.set()
            if not allow_effect_commit.wait(timeout=10):
                raise TimeoutError("test did not release the effect transaction")

    def cancel():
        if not effect_entered.wait(timeout=10):
            raise TimeoutError("effect transaction did not start")
        cancellation_started.set()
        return executions.cancel_execution(
            execution["id"], workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        effect_future = pool.submit(perform_effect)
        assert effect_entered.wait(timeout=10)
        cancellation_future = pool.submit(cancel)
        assert cancellation_started.wait(timeout=10)
        assert not cancellation_future.done()
        allow_effect_commit.set()
        effect_future.result(timeout=10)
        cancelled = cancellation_future.result(timeout=10)

    with sqlite3.connect(database) as connection:
        effect = connection.execute(
            "SELECT value FROM local_step_effects WHERE execution_id = ?",
            (execution["id"],),
        ).fetchone()
    assert effect == ("committed-before-cancel",)
    assert cancelled["status"] == "cancelled"
    assert [event["event_type"] for event in cancelled["events"]][-2:] == [
        "step_effect_committed", "execution_cancelled"
    ]


def test_outbox_enqueue_is_durable_and_idempotent_for_same_payload(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    first = executions.enqueue_external_operation(
        execution["id"], 0, idempotency_key="operation-1",
        payload={"z": 2, "a": ["value"]}, lease_token=token,
        worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    second = executions.enqueue_external_operation(
        execution["id"], 0, idempotency_key="operation-1",
        payload={"a": ["value"], "z": 2}, lease_token=token,
        worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    assert first["id"] == second["id"]
    assert first["status"] == "pending"
    assert first["duplicate"] is False
    assert second["duplicate"] is True
    reopened = AgentPlanExecutionStore(database).get_outbox_operation(
        first["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    assert reopened["payload"] == {"a": ["value"], "z": 2}
    assert reopened["status"] == "pending"
    execution_after = executions.get_execution(
        execution["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    assert [
        event["event_type"] for event in execution_after["events"]
    ].count("outbox_operation_enqueued") == 1


def test_outbox_rejects_idempotency_key_reuse_with_changed_payload_or_scope(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    args = {
        "execution_id": execution["id"], "step_index": 0, "idempotency_key": "stable-key",
        "lease_token": token, "worker_id": "worker-a", "workspace_id": WORKSPACE,
        "principal_id": OWNER_PRINCIPAL_ID, "now": now + timedelta(seconds=1),
    }
    executions.enqueue_external_operation(payload={"amount": 10}, **args)
    with pytest.raises(ValueError, match="different operation"):
        executions.enqueue_external_operation(payload={"amount": 11}, **args)
    # Reusing the key from a different execution is a scope conflict. Give
    # that execution its own live lease so the assertion reaches idempotency.
    other_plan = _approved_plan(database)
    other_execution = executions.create_execution(
        other_plan["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    other_token = executions.claim_step(
        other_execution["id"], 0, worker_id="worker-a",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    with pytest.raises(ValueError, match="different operation"):
        executions.enqueue_external_operation(
            **{
                **args,
                "execution_id": other_execution["id"],
                "lease_token": other_token,
            },
            payload={"amount": 10},
        )


def test_outbox_enqueue_requires_live_worker_lease_and_owner(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database, lease_duration_seconds=1)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    args = {
        "execution_id": execution["id"], "step_index": 0, "idempotency_key": "lease-key",
        "payload": {"action": "notify"}, "lease_token": token, "worker_id": "worker-b",
        "workspace_id": WORKSPACE, "principal_id": OWNER_PRINCIPAL_ID, "now": now,
    }
    with pytest.raises(AgentPlanExecutionLeaseLost):
        executions.enqueue_external_operation(**args)
    with pytest.raises(PermissionError):
        executions.enqueue_external_operation(
            **{**args, "worker_id": "worker-a", "principal_id": "principal:other"}
        )
    with pytest.raises(AgentPlanExecutionLeaseLost):
        executions.enqueue_external_operation(
            **{**args, "worker_id": "worker-a", "now": now + timedelta(seconds=2)}
        )
    result = executions.get_execution(
        execution["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    assert [event["event_type"] for event in result["events"]] == [
        "execution_prepared", "step_leased"
    ]


def test_outbox_payload_must_be_finite_json_and_key_is_bounded(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    args = {
        "execution_id": execution["id"], "step_index": 0, "lease_token": token,
        "worker_id": "worker-a", "workspace_id": WORKSPACE,
        "principal_id": OWNER_PRINCIPAL_ID, "now": now,
    }
    with pytest.raises(ValueError, match="finite JSON"):
        executions.enqueue_external_operation(
            idempotency_key="nan", payload={"value": float("nan")}, **args
        )
    with pytest.raises(ValueError, match="200 characters"):
        executions.enqueue_external_operation(
            idempotency_key="x" * 201, payload={}, **args
        )


def test_outbox_row_rolls_back_when_audit_append_fails(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    executions = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = executions.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    token = executions.claim_step(
        execution["id"], 0, worker_id="worker-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TRIGGER reject_outbox_audit
               BEFORE INSERT ON agent_plan_execution_events
               WHEN NEW.event_type = 'outbox_operation_enqueued'
               BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"""
        )
    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        executions.enqueue_external_operation(
            execution["id"], 0, idempotency_key="atomic-key",
            payload={"action": "notify"}, lease_token=token,
            worker_id="worker-a", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),        )
    with sqlite3.connect(database) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM agent_plan_execution_outbox"
        ).fetchone()[0]
    assert count == 0


def test_outbox_claim_and_ack_are_worker_fenced_and_audited(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    step_token = store.claim_step(
        execution["id"], 0, worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    operation = store.enqueue_external_operation(
        execution["id"], 0, idempotency_key="dispatch-once",
        payload={"kind": "notification"}, lease_token=step_token,
        worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    claimed = store.claim_outbox_operation(
        worker_id="dispatcher-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
    )
    assert claimed["id"] == operation["id"]
    assert claimed["status"] == "claimed"
    assert claimed["attempt_count"] == 1
    with pytest.raises(AgentPlanExecutionLeaseLost):
        store.record_outbox_outcome(
            operation["id"], claim_token=claimed["claim_token"],
            worker_id="dispatcher-b", outcome="delivered",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=3),
        )
    delivered = store.record_outbox_outcome(
        operation["id"], claim_token=claimed["claim_token"],
        worker_id="dispatcher-a", outcome="delivered",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=3),
    )
    assert delivered["status"] == "delivered"
    assert store.claim_outbox_operation(
        worker_id="dispatcher-b", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=4),
    ) is None


def test_expired_outbox_claim_becomes_unknown_and_is_never_auto_retried(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    step_token = store.claim_step(
        execution["id"], 0, worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    operation = store.enqueue_external_operation(
        execution["id"], 0, idempotency_key="ambiguous",
        payload={"kind": "payment-like"}, lease_token=step_token,
        worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    claimed = store.claim_outbox_operation(
        worker_id="dispatcher-a", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, lease_duration_seconds=2,
        now=now + timedelta(seconds=2),
    )
    assert claimed["id"] == operation["id"]
    assert store.claim_outbox_operation(
        worker_id="dispatcher-b", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=5),
    ) is None
    current = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    assert current["status"] == "unknown"
    assert current["attempt_count"] == 1
    with pytest.raises(AgentPlanExecutionLeaseLost):
        store.record_outbox_outcome(
            operation["id"], claim_token=claimed["claim_token"],
            worker_id="dispatcher-a", outcome="delivered",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=6),
        )


def test_outbox_claim_requires_owner_and_rejects_invalid_outcomes(tmp_path):
    database = tmp_path / "execution.sqlite3"
    store = AgentPlanExecutionStore(database)
    with pytest.raises(PermissionError):
        store.claim_outbox_operation(
            worker_id="dispatcher", workspace_id=WORKSPACE,
            principal_id="principal:other",
        )
    with pytest.raises(ValueError, match="outcome"):
        store.record_outbox_outcome(
            "missing", claim_token="token", worker_id="dispatcher",
            outcome="retry", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )


def test_owner_can_reconcile_unknown_outbox_without_requeueing(tmp_path):
    database = tmp_path / "execution.sqlite3"
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    plan = _approved_plan(database)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    step_token = store.claim_step(
        execution["id"], 0, worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    operation = store.enqueue_external_operation(
        execution["id"], 0, idempotency_key="reconcile-key",
        payload={"kind": "notification"}, lease_token=step_token,
        worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    claim = store.claim_outbox_operation(
        worker_id="dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, lease_duration_seconds=1,
        now=now + timedelta(seconds=2),
    )
    assert claim["id"] == operation["id"]
    assert store.claim_outbox_operation(
        worker_id="sweeper", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=4),
    ) is None
    reconciled = store.resolve_outbox_unknown(
        operation["id"], resolution="confirmed_not_delivered",
        note="Receiver logs confirm no acceptance",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=5),
    )
    assert reconciled["status"] == "failed"
    assert reconciled["attempt_count"] == 1
    assert store.claim_outbox_operation(
        worker_id="dispatcher-2", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=6),
    ) is None
    audit = store.get_execution(
        execution["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )["events"][-1]
    assert audit["event_type"] == "outbox_delivery_reconciled"
    assert audit["details"]["resolution"] == "confirmed_not_delivered"
    assert audit["details"]["note"] == "Receiver logs confirm no acceptance"


@pytest.mark.parametrize("token", [None, 0, [], {}, "", " token "])
def test_outbox_enqueue_rejects_invalid_step_lease_tokens_before_database_access(
    tmp_path, monkeypatch, token
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="Execution lease token"):
        store.enqueue_external_operation(
            "missing", 0, idempotency_key="operation", payload={},
            lease_token=token, worker_id="worker", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize("token", [None, 0, [], {}, "", " token "])
def test_outbox_outcome_rejects_invalid_claim_tokens_before_database_access(
    tmp_path, monkeypatch, token
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="Outbox claim token"):
        store.record_outbox_outcome(
            "missing", claim_token=token, worker_id="worker", outcome="unknown",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize("outcome", [None, 0, [], {}])
def test_outbox_outcome_rejects_non_string_values(tmp_path, outcome):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    with pytest.raises(ValueError, match="outcome"):
        store.record_outbox_outcome(
            "missing", claim_token="token", worker_id="dispatcher",
            outcome=outcome, workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize("resolution", [None, 0, [], {}])
def test_outbox_resolution_rejects_non_string_values(tmp_path, resolution):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    with pytest.raises(ValueError, match="resolution"):
        store.resolve_outbox_unknown(
            "missing", resolution=resolution, note="reviewed",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )


def test_unknown_outbox_reconciliation_is_owner_only_and_requires_review_note(tmp_path):
    database = tmp_path / "execution.sqlite3"
    store = AgentPlanExecutionStore(database)
    with pytest.raises(PermissionError):
        store.resolve_outbox_unknown(
            "missing", resolution="confirmed_delivered", note="checked",
            workspace_id=WORKSPACE, principal_id="principal:other",
        )
    with pytest.raises(ValueError, match="requires a note"):
        store.resolve_outbox_unknown(
            "missing", resolution="confirmed_delivered", note=" ",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(ValueError, match="resolution"):
        store.resolve_outbox_unknown(
            "missing", resolution="retry", note="checked",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )


def test_cancel_execution_fences_pending_and_in_flight_outbox_operations(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plans = AgentPlanStore(database)
    proposal = AgentPlanProposal.model_validate({
        "agent_id": "researcher", "title": "Queue external work",
        "steps": [{"tool_name": "knowledge.search", "arguments": {"query": "x"}}],
    })
    plan = plans.create_plan(
        proposal, workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    plan = plans.approve_plan(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)

    pending_execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    pending_step_token = store.claim_step(
        pending_execution["id"], 0, worker_id="step-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    pending = store.enqueue_external_operation(
        pending_execution["id"], 0, idempotency_key="cancel-pending",
        payload={"kind": "notification"}, lease_token=pending_step_token,
        worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    store.cancel_execution(
        pending_execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
    )
    assert store.get_outbox_operation(
        pending["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )["status"] == "cancelled"
    assert store.claim_outbox_operation(
        worker_id="dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=3),
    ) is None

    # A claim may already be in flight when cancellation wins the DB lock.
    second_plan = plans.create_plan(
        AgentPlanProposal.model_validate({
            "agent_id": "researcher", "title": "Queue in-flight work",
            "steps": [{"tool_name": "knowledge.search", "arguments": {"query": "y"}}],
        }),
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
    )
    second_plan = plans.approve_plan(
        second_plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    inflight_execution = store.create_execution(
        second_plan["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    inflight_step_token = store.claim_step(
        inflight_execution["id"], 0, worker_id="step-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    inflight = store.enqueue_external_operation(
        inflight_execution["id"], 0, idempotency_key="cancel-inflight",
        payload={"kind": "notification"}, lease_token=inflight_step_token,
        worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    claim = store.claim_outbox_operation(
        worker_id="dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
    )
    assert claim["id"] == inflight["id"]
    store.cancel_execution(
        inflight_execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=3),
    )
    unknown = store.get_outbox_operation(
        inflight["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
    )
    assert unknown["status"] == "unknown"
    with pytest.raises(AgentPlanExecutionLeaseLost):
        store.record_outbox_outcome(
            inflight["id"], claim_token=claim["claim_token"],
            worker_id="dispatcher", outcome="delivered",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=4),
        )

def test_concurrent_outbox_claims_reserve_distinct_pending_operations(tmp_path):
    database = tmp_path / "execution.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now
    )
    step_token = store.claim_step(
        execution["id"], 0, worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    operations = [
        store.enqueue_external_operation(
            execution["id"], 0, idempotency_key=f"concurrent-{index}",
            payload={"sequence": index}, lease_token=step_token,
            worker_id="step-worker", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
        )
        for index in range(2)
    ]
    # SQLite write reservations serialize claims without assigning one row twice.
    barrier = Barrier(2)

    def claim(worker_id):
        barrier.wait()
        return store.claim_outbox_operation(
            worker_id=worker_id, workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(claim, "dispatcher-a"), pool.submit(claim, "dispatcher-b")]
        claimed = [future.result(timeout=10) for future in futures]

    assert {item["id"] for item in claimed} == {item["id"] for item in operations}
    assert {item["claim_worker_id"] for item in claimed} == {
        "dispatcher-a", "dispatcher-b"
    }
    assert all(item["status"] == "claimed" for item in claimed)
    assert len({item["claim_token"] for item in claimed}) == 2
    assert store.claim_outbox_operation(
        worker_id="dispatcher-c", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=3),
    ) is None



@pytest.mark.parametrize("worker_id", ["", " ", " dispatcher-a", "dispatcher-a "])
@pytest.mark.parametrize("operation", ["complete", "enqueue", "record_outcome"])
def test_execution_worker_mutations_reject_noncanonical_identity_before_database_access(
    tmp_path, monkeypatch, worker_id, operation
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")

    def unexpected_database_access(*args, **kwargs):
        raise AssertionError("worker identity validation must precede SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    common = {
        "execution_id": "missing",
        "step_index": 0,
        "worker_id": worker_id,
        "workspace_id": WORKSPACE,
        "principal_id": OWNER_PRINCIPAL_ID,
    }
    with pytest.raises(ValueError, match="worker ID"):
        if operation == "complete":
            store.complete_step(**common, lease_token="lease-token")
        elif operation == "enqueue":
            store.enqueue_external_operation(
                **common, idempotency_key="operation-1", payload={"kind": "test"},
                lease_token="lease-token",
            )
        else:
            store.record_outbox_outcome(
                "operation-1", worker_id=worker_id, claim_token="claim-token",
                outcome="delivered", workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID,
            )


@pytest.mark.parametrize("worker_id", ["", " ", " worker-a", "worker-a ", None, 0])
def test_owned_step_effect_transaction_rejects_noncanonical_worker_identity_before_database_access(
    tmp_path, monkeypatch, worker_id
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")

    def unexpected_database_access(*args, **kwargs):
        raise AssertionError("worker identity validation must precede SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(ValueError, match="worker ID"), store.owned_step_effect_transaction(
        "missing-execution", 0, lease_token="lease-token",
        worker_id=worker_id, workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    ):
        pass


@pytest.mark.parametrize("worker_id", [" dispatcher-a", "dispatcher-a "])
def test_claim_outbox_operation_rejects_noncanonical_worker_identity(
    tmp_path, worker_id
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    with pytest.raises(ValueError, match="must be trimmed"):
        store.claim_outbox_operation(
            worker_id=worker_id, workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize("worker_id", [" worker-a", "worker-a "])
def test_claim_step_rejects_noncanonical_worker_identity(tmp_path, worker_id):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    with pytest.raises(ValueError, match="must be trimmed"):
        store.claim_step(
            "missing-execution", 0, worker_id=worker_id,
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )

@pytest.mark.parametrize("value", [False, 0, "", "2026-12-19T00:00:00Z", object()])
def test_execution_timestamp_rejects_non_datetime_values(tmp_path, value):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    with pytest.raises(TypeError, match="must be a datetime"):
        store.recover_expired_steps(
            workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
            now=value,
        )


def test_execution_timestamp_rejects_naive_datetime(tmp_path):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    with pytest.raises(ValueError, match="timezone"):
        store.recover_expired_steps(
            workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
            now=datetime(2026, 12, 19),
        )

@pytest.mark.parametrize("token", [None, 0, [], {}, "", " token "])
def test_step_lease_renewal_rejects_invalid_tokens_before_database_access(
    tmp_path, monkeypatch, token
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="Execution lease token"):
        store.renew_step_lease(
            "missing", 0, lease_token=token, worker_id="worker",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize("token", [None, 0, [], {}, "", " token "])
def test_step_effect_transaction_rejects_invalid_tokens_before_database_access(
    tmp_path, monkeypatch, token
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with (
        pytest.raises(ValueError, match="Execution lease token"),
        store.owned_step_effect_transaction(
            "missing", 0, lease_token=token, worker_id="worker",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        ),
    ):
        pytest.fail("invalid token must not enter the effect transaction")


@pytest.mark.parametrize("token", [None, 0, [], {}, "", " token "])
def test_step_completion_rejects_invalid_tokens_before_database_access(
    tmp_path, monkeypatch, token
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="Execution lease token"):
        store.complete_step(
            "missing", 0, lease_token=token, worker_id="worker",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize("step_index", [None, True, False, -1, 1.5, "0", [], {}])
@pytest.mark.parametrize(
    "operation",
    ["confirm", "claim", "renew", "effect", "complete"],
)
def test_step_mutations_reject_invalid_indexes_before_database_access(
    tmp_path, monkeypatch, step_index, operation
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    common = {
        "execution_id": "missing",
        "step_index": step_index,
        "workspace_id": WORKSPACE,
        "principal_id": OWNER_PRINCIPAL_ID,
    }
    with pytest.raises((TypeError, ValueError), match="step index"):
        if operation == "confirm":
            store.confirm_step(**common)
        elif operation == "claim":
            store.claim_step(**common, worker_id="worker")
        elif operation == "renew":
            store.renew_step_lease(
                **common, lease_token="lease-token", worker_id="worker"
            )
        elif operation == "effect":
            with store.owned_step_effect_transaction(
                **common, lease_token="lease-token", worker_id="worker"
            ):
                pytest.fail("invalid step index must not enter the transaction")
        else:
            store.complete_step(
                **common, lease_token="lease-token", worker_id="worker"
            )


@pytest.mark.parametrize("step_index", [None, True, False, -1, 1.5, "0", [], {}])
def test_outbox_enqueue_rejects_invalid_step_indexes_before_database_access(
    tmp_path, monkeypatch, step_index
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises((TypeError, ValueError), match="step index"):
        store.enqueue_external_operation(
            "missing",
            step_index,
            idempotency_key="request-1",
            payload={"action": "safe"},
            lease_token="lease-token",
            worker_id="worker",
            workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize(
    "duration, error",
    [
        (True, TypeError),
        (False, TypeError),
        (None, TypeError),
        ("30", TypeError),
        ([], TypeError),
        ({}, TypeError),
        (10**1000, ValueError),
        (float("inf"), ValueError),
        (float("-inf"), ValueError),
        (float("nan"), ValueError),
        (0, ValueError),
        (-1, ValueError),
        (3600.1, ValueError),
    ],
)
def test_claim_outbox_rejects_invalid_lease_durations_before_database_access(
    tmp_path, monkeypatch, duration, error
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(error, match="Outbox lease duration"):
        store.claim_outbox_operation(
            worker_id="dispatcher",
            workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
            lease_duration_seconds=duration,
        )


@pytest.mark.parametrize("operation_id", [None, 0, [], {}, ""])
@pytest.mark.parametrize("operation", ["get", "record", "resolve"])
def test_outbox_operations_reject_invalid_ids_before_database_access(
    tmp_path, monkeypatch, operation_id, operation
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="Outbox operation ID"):
        if operation == "get":
            store.get_outbox_operation(
                operation_id, workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID,
            )
        elif operation == "record":
            store.record_outbox_outcome(
                operation_id, claim_token="claim-token", worker_id="worker",
                outcome="unknown", workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID,
            )
        else:
            store.resolve_outbox_unknown(
                operation_id, resolution="confirmed_delivered", note="reviewed",
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            )


@pytest.mark.parametrize("operation_id", [" operation-1", "operation-1 "])
@pytest.mark.parametrize("operation", ["get", "record", "resolve"])
def test_outbox_operations_reject_noncanonical_ids_before_database_access(
    tmp_path, monkeypatch, operation_id, operation
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="Outbox operation ID must be trimmed"):
        if operation == "get":
            store.get_outbox_operation(
                operation_id, workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID,
            )
        elif operation == "record":
            store.record_outbox_outcome(
                operation_id, claim_token="claim-token", worker_id="worker",
                outcome="unknown", workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID,
            )
        else:
            store.resolve_outbox_unknown(
                operation_id, resolution="confirmed_delivered", note="reviewed",
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            )


@pytest.mark.parametrize(
    "record_id",
    [
        None, True, 0, 1.5, [], {}, b"execution-1", "", "   ",
        " execution-1", "execution-1 ", "\texecution-1", "execution-1\n",
    ],
)
@pytest.mark.parametrize(
    "operation",
    ["get", "confirm", "claim", "renew", "effect", "complete", "cancel", "enqueue"],
)
def test_execution_mutations_reject_invalid_ids_before_database_access(
    tmp_path, monkeypatch, record_id, operation
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    common = {
        "execution_id": record_id,
        "workspace_id": WORKSPACE,
        "principal_id": OWNER_PRINCIPAL_ID,
    }
    with pytest.raises(ValueError, match="Execution ID"):
        if operation == "get":
            store.get_execution(**common)
        elif operation == "confirm":
            store.confirm_step(**common, step_index=0)
        elif operation == "claim":
            store.claim_step(**common, step_index=0, worker_id="worker")
        elif operation == "renew":
            store.renew_step_lease(
                **common, step_index=0, lease_token="lease-token", worker_id="worker"
            )
        elif operation == "effect":
            with store.owned_step_effect_transaction(
                **common, step_index=0, lease_token="lease-token", worker_id="worker"
            ):
                pytest.fail("invalid execution ID must not enter the transaction")
        elif operation == "complete":
            store.complete_step(
                **common, step_index=0, lease_token="lease-token", worker_id="worker"
            )
        elif operation == "cancel":
            store.cancel_execution(**common)
        else:
            store.enqueue_external_operation(
                **common, step_index=0, idempotency_key="request-1",
                payload={"kind": "test"}, lease_token="lease-token", worker_id="worker",
            )


@pytest.mark.parametrize(
    "plan_id",
    [
        None, True, 0, 1.5, [], {}, b"plan-1", "", "   ",
        " plan-1", "plan-1 ", "\tplan-1", "plan-1\n",
    ],
)
def test_execution_creation_rejects_invalid_plan_ids_before_database_access(
    tmp_path, monkeypatch, plan_id
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="Plan ID"):
        store.create_execution(
            plan_id, workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID
        )


@pytest.mark.parametrize(
    "step_index, error",
    [
        (True, TypeError),
        (1.5, TypeError),
        ("0", TypeError),
        (-1, ValueError),
    ],
)
@pytest.mark.parametrize("operation", ["confirm", "claim", "renew", "complete"])
def test_execution_step_operations_reject_invalid_indexes_before_database_access(
    tmp_path, monkeypatch, step_index, error, operation
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    common = {
        "execution_id": "execution-1",
        "workspace_id": WORKSPACE,
        "principal_id": OWNER_PRINCIPAL_ID,
    }
    with pytest.raises(error, match="Execution step index"):
        if operation == "confirm":
            store.confirm_step(**common, step_index=step_index)
        elif operation == "claim":
            store.claim_step(
                **common, step_index=step_index, worker_id="worker"
            )
        elif operation == "renew":
            store.renew_step_lease(
                **common, step_index=step_index,
                lease_token="lease-token", worker_id="worker",
            )
        else:
            store.complete_step(
                **common, step_index=step_index,
                lease_token="lease-token", worker_id="worker",
            )


@pytest.mark.parametrize(
    "timestamp, error, message",
    [
        ("not-a-datetime", TypeError, "Execution timestamp must be a datetime"),
        (datetime(2026, 12, 19), ValueError, "Execution timestamps must include a timezone"),
    ],
)
@pytest.mark.parametrize("operation", ["create", "confirm"])
def test_execution_mutations_reject_invalid_timestamps_before_database_access(
    tmp_path, monkeypatch, timestamp, error, message, operation
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(error, match=message):
        if operation == "create":
            store.create_execution(
                "plan-1", workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID, now=timestamp,
            )
        else:
            store.confirm_step(
                "execution-1", 0, workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID, now=timestamp,
            )


@pytest.mark.parametrize(
    "timestamp, error, message",
    [
        ("not-a-datetime", TypeError, "Execution timestamp must be a datetime"),
        (datetime(2026, 12, 19), ValueError, "Execution timestamps must include a timezone"),
    ],
)
@pytest.mark.parametrize(
    "operation",
    [
        "claim", "renew", "complete", "cancel", "recover",
        "enqueue", "claim_outbox", "record_outcome", "resolve_unknown",
    ],
)
def test_remaining_execution_mutations_reject_invalid_timestamps_before_database_access(
    tmp_path, monkeypatch, timestamp, error, message, operation
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    common = {
        "workspace_id": WORKSPACE,
        "principal_id": OWNER_PRINCIPAL_ID,
        "now": timestamp,
    }
    with pytest.raises(error, match=message):
        if operation == "claim":
            store.claim_step(
                "execution-1", 0, worker_id="worker", **common
            )
        elif operation == "renew":
            store.renew_step_lease(
                "execution-1", 0, lease_token="lease-token",
                worker_id="worker", **common,
            )
        elif operation == "complete":
            store.complete_step(
                "execution-1", 0, lease_token="lease-token",
                worker_id="worker", **common,
            )
        elif operation == "cancel":
            store.cancel_execution("execution-1", **common)
        elif operation == "recover":
            store.recover_expired_steps(**common)
        elif operation == "enqueue":
            store.enqueue_external_operation(
                "execution-1", 0, idempotency_key="request-1",
                payload={"kind": "test"}, lease_token="lease-token",
                worker_id="worker", **common,
            )
        elif operation == "claim_outbox":
            store.claim_outbox_operation(
                worker_id="dispatcher", **common,
            )
        elif operation == "record_outcome":
            store.record_outbox_outcome(
                "operation-1", claim_token="claim-token",
                worker_id="dispatcher", outcome="unknown", **common,
            )
        else:
            store.resolve_outbox_unknown(
                "operation-1", resolution="confirmed_not_delivered",
                note="reviewed", **common,
            )


@pytest.mark.parametrize(
    "worker_id",
    [None, True, 1, 1.5, b"worker", [], {}, ""],
)
@pytest.mark.parametrize(
    "operation",
    [
        "claim_step", "renew_step", "complete_step", "effect_transaction",
        "enqueue_outbox", "record_outcome", "claim_outbox",
    ],
)
def test_execution_worker_identity_rejects_non_string_values_before_database_access(
    tmp_path, monkeypatch, worker_id, operation
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    common = {
        "workspace_id": WORKSPACE,
        "principal_id": OWNER_PRINCIPAL_ID,
        "worker_id": worker_id,
    }
    with pytest.raises(ValueError, match="worker ID"):
        if operation == "claim_step":
            store.claim_step("execution-1", 0, **common)
        elif operation == "renew_step":
            store.renew_step_lease(
                "execution-1", 0, lease_token="lease-token", **common
            )
        elif operation == "complete_step":
            store.complete_step(
                "execution-1", 0, lease_token="lease-token", **common
            )
        elif operation == "effect_transaction":
            with store.owned_step_effect_transaction(
                "execution-1", 0, lease_token="lease-token", **common
            ):
                pytest.fail("invalid worker ID must not enter the transaction")
        elif operation == "enqueue_outbox":
            store.enqueue_external_operation(
                "execution-1", 0, idempotency_key="request-1",
                payload={"kind": "test"}, lease_token="lease-token", **common,
            )
        elif operation == "record_outcome":
            store.record_outbox_outcome(
                "operation-1", claim_token="claim-token",
                outcome="unknown", **common,
            )
        else:
            store.claim_outbox_operation(**common)


@pytest.mark.parametrize(
    "idempotency_key",
    [
        None, True, 0, 1.5, b"request-1", [], {}, "", "   ",
        " request-1", "request-1 ", "x" * 201,
    ],
)
def test_outbox_enqueue_rejects_invalid_idempotency_keys_before_database_access(
    tmp_path, monkeypatch, idempotency_key
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="idempotency key|Idempotency key"):
        store.enqueue_external_operation(
            "execution-1", 0, idempotency_key=idempotency_key,
            payload={"kind": "test"}, lease_token="lease-token",
            worker_id="worker", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize(
    "payload",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        {"nested": [float("nan")]},
        {"unsupported": object()},
        {"unsupported": {1, 2}},
    ],
)
def test_outbox_enqueue_rejects_non_finite_or_non_json_payloads_before_database_access(
    tmp_path, monkeypatch, payload
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="finite JSON data"):
        store.enqueue_external_operation(
            "execution-1", 0, idempotency_key="request-1",
            payload=payload, lease_token="lease-token", worker_id="worker",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize("error", [True, 0, 1.5, [], {}, b"failure", "x" * 2001])
def test_outbox_outcome_rejects_invalid_error_text_before_database_access(
    tmp_path, monkeypatch, error
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="Outbox error"):
        store.record_outbox_outcome(
            "operation-1", claim_token="claim-token", worker_id="worker",
            outcome="unknown", error=error, workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize("note", [None, True, 0, [], {}, "", "   ", "x" * 2001])
def test_outbox_reconciliation_rejects_invalid_notes_before_database_access(
    tmp_path, monkeypatch, note
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="requires a note"):
        store.resolve_outbox_unknown(
            "operation-1", resolution="confirmed_delivered", note=note,
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )



@pytest.mark.parametrize(
    "outcome",
    [None, True, 1, [], {}, "DELIVERED", "pending", " delivered "],
)
def test_outbox_outcome_rejects_invalid_statuses_before_database_access(
    tmp_path, monkeypatch, outcome
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="Outbox outcome"):
        store.record_outbox_outcome(
            "operation-1", claim_token="claim-token", worker_id="worker",
            outcome=outcome, workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize(
    "resolution",
    [
        None, True, 1, [], {}, "CONFIRMED_DELIVERED",
        "pending", " confirmed_delivered ",
    ],
)
def test_outbox_reconciliation_rejects_invalid_resolutions_before_database_access(
    tmp_path, monkeypatch, resolution
):
    store = AgentPlanExecutionStore(tmp_path / "execution.sqlite3")
    monkeypatch.setattr(
        store, "_connect", lambda: pytest.fail("database must not be accessed")
    )
    with pytest.raises(ValueError, match="Outbox resolution"):
        store.resolve_outbox_unknown(
            "operation-1", resolution=resolution, note="reviewed",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize(
    "duration, error",
    [
        (True, TypeError),
        (False, TypeError),
        (None, ValueError),
        ("not-a-number", ValueError),
        (0, ValueError),
        (-1, ValueError),
        (3600.1, ValueError),
        (float("inf"), ValueError),
        (float("-inf"), ValueError),
        (float("nan"), ValueError),
        (10**1000, ValueError),
    ],
)
def test_execution_store_rejects_invalid_lease_durations_before_database_access(
    tmp_path, monkeypatch, duration, error
):
    monkeypatch.setattr(
        AgentPlanExecutionStore,
        "_connect",
        lambda self: pytest.fail("database must not be accessed"),
    )
    with pytest.raises(error, match="Execution lease duration"):
        AgentPlanExecutionStore(
            tmp_path / "execution.sqlite3",
            lease_duration_seconds=duration,
        )



def test_outbox_idempotency_keys_are_isolated_between_workspaces(tmp_path):
    database = tmp_path / "workspace-idempotency.sqlite3"
    first_workspace = "workspace:first"
    second_workspace = "workspace:second"
    first_plan = _approved_plan(database, workspace_id=first_workspace)
    second_plan = _approved_plan(database, workspace_id=second_workspace)
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)

    first_execution = store.create_execution(
        first_plan["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    second_execution = store.create_execution(
        second_plan["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    first_token = store.claim_step(
        first_execution["id"], 0, worker_id="worker-first",
        workspace_id=first_workspace, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    second_token = store.claim_step(
        second_execution["id"], 0, worker_id="worker-second",
        workspace_id=second_workspace, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )

    first_operation = store.enqueue_external_operation(
        first_execution["id"], 0, idempotency_key="same-client-key",
        payload={"workspace": "first"}, lease_token=first_token,
        worker_id="worker-first", workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    second_operation = store.enqueue_external_operation(
        second_execution["id"], 0, idempotency_key="same-client-key",
        payload={"workspace": "second"}, lease_token=second_token,
        worker_id="worker-second", workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )

    assert first_operation["id"] != second_operation["id"]
    assert store.get_outbox_operation(
        first_operation["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["payload"] == {"workspace": "first"}
    assert store.get_outbox_operation(
        second_operation["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["payload"] == {"workspace": "second"}
    with pytest.raises(LookupError, match="not found"):
        store.get_outbox_operation(
            first_operation["id"], workspace_id=second_workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(LookupError, match="not found"):
        store.get_outbox_operation(
            second_operation["id"], workspace_id=first_workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        )



def test_outbox_claims_are_isolated_between_workspaces(tmp_path):
    database = tmp_path / "workspace-claims.sqlite3"
    first_workspace = "workspace:first"
    second_workspace = "workspace:second"
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    operations = {}

    for workspace_id, label in (
        (first_workspace, "first"),
        (second_workspace, "second"),
    ):
        plan = _approved_plan(database, workspace_id=workspace_id)
        execution = store.create_execution(
            plan["id"], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        token = store.claim_step(
            execution["id"], 0, worker_id=f"step-{label}",
            workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        operations[workspace_id] = store.enqueue_external_operation(
            execution["id"], 0, idempotency_key="claim-isolation",
            payload={"workspace": label}, lease_token=token,
            worker_id=f"step-{label}", workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
        )

    first_claim = store.claim_outbox_operation(
        worker_id="dispatcher-first", workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
    )
    second_claim = store.claim_outbox_operation(
        worker_id="dispatcher-second", workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
    )

    assert first_claim["id"] == operations[first_workspace]["id"]
    assert first_claim["payload"] == {"workspace": "first"}
    assert first_claim["claim_worker_id"] == "dispatcher-first"
    assert second_claim["id"] == operations[second_workspace]["id"]
    assert second_claim["payload"] == {"workspace": "second"}
    assert second_claim["claim_worker_id"] == "dispatcher-second"



def test_expired_step_recovery_does_not_mutate_other_workspace_outbox(tmp_path):
    database = tmp_path / "workspace-recovery-isolation.sqlite3"
    first_workspace = "workspace:first"
    second_workspace = "workspace:second"
    store = AgentPlanExecutionStore(database, lease_duration_seconds=2)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    operations = {}
    claims = {}
    executions = {}

    for workspace_id, label in (
        (first_workspace, "first"),
        (second_workspace, "second"),
    ):
        plan = _approved_plan(database, workspace_id=workspace_id)
        execution = store.create_execution(
            plan["id"], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        executions[workspace_id] = execution
        step_token = store.claim_step(
            execution["id"], 0, worker_id=f"step-{label}",
            workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        operations[workspace_id] = store.enqueue_external_operation(
            execution["id"], 0, idempotency_key="recovery-isolation",
            payload={"workspace": label}, lease_token=step_token,
            worker_id=f"step-{label}", workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
        )
        claims[workspace_id] = store.claim_outbox_operation(
            worker_id=f"dispatcher-{label}", workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, lease_duration_seconds=30,
            now=now + timedelta(seconds=1),
        )

    second_claim_before = store.get_outbox_operation(
        operations[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    expired = now + timedelta(seconds=3)
    assert store.recover_expired_steps(
        workspace_id=first_workspace, principal_id=OWNER_PRINCIPAL_ID,
        now=expired,
    ) == 1

    first_after = store.get_outbox_operation(
        operations[first_workspace]["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    second_after = store.get_outbox_operation(
        operations[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert first_after["status"] == "unknown"
    assert first_after["claim_token"] is None
    assert second_after["status"] == "claimed"
    assert second_after["claim_token"] == second_claim_before["claim_token"]
    assert second_after["claim_worker_id"] == "dispatcher-second"
    assert second_after["claim_expires_at"] == second_claim_before["claim_expires_at"]

    first_events = store.get_execution(
        executions[first_workspace]["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["events"]
    second_events = store.get_execution(
        executions[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["events"]
    assert "outbox_delivery_unknown" in [event["event_type"] for event in first_events]
    assert "outbox_delivery_unknown" not in [
        event["event_type"] for event in second_events
    ]



def test_outbox_claim_expiry_recovery_is_workspace_scoped(tmp_path):
    database = tmp_path / "workspace-claim-expiry-isolation.sqlite3"
    first_workspace = "workspace:first"
    second_workspace = "workspace:second"
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    operations = {}
    executions = {}

    for workspace_id, label in (
        (first_workspace, "first"),
        (second_workspace, "second"),
    ):
        plan = _approved_plan(database, workspace_id=workspace_id)
        execution = store.create_execution(
            plan["id"], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        executions[workspace_id] = execution
        step_token = store.claim_step(
            execution["id"], 0, worker_id=f"step-{label}",
            workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        operations[workspace_id] = store.enqueue_external_operation(
            execution["id"], 0, idempotency_key="claim-expiry-isolation",
            payload={"workspace": label}, lease_token=step_token,
            worker_id=f"step-{label}", workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
        )

    first_claim = store.claim_outbox_operation(
        worker_id="dispatcher-first", workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID, lease_duration_seconds=1,
        now=now + timedelta(seconds=1),
    )
    second_claim = store.claim_outbox_operation(
        worker_id="dispatcher-second", workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID, lease_duration_seconds=30,
        now=now + timedelta(seconds=1),
    )
    assert first_claim["id"] == operations[first_workspace]["id"]
    assert second_claim["id"] == operations[second_workspace]["id"]

    before = store.get_outbox_operation(
        operations[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert store.claim_outbox_operation(
        worker_id="dispatcher-first-retry", workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=3),
    ) is None

    first_after = store.get_outbox_operation(
        operations[first_workspace]["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    second_after = store.get_outbox_operation(
        operations[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert first_after["status"] == "unknown"
    assert first_after["claim_token"] is None
    assert second_after["status"] == "claimed"
    assert second_after["claim_token"] == before["claim_token"]
    assert second_after["claim_worker_id"] == "dispatcher-second"
    assert second_after["claim_expires_at"] == before["claim_expires_at"]

    first_events = store.get_execution(
        executions[first_workspace]["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["events"]
    second_events = store.get_execution(
        executions[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["events"]
    assert "outbox_delivery_unknown" in [
        event["event_type"] for event in first_events
    ]
    assert "outbox_delivery_unknown" not in [
        event["event_type"] for event in second_events
    ]



def test_unknown_outbox_reconciliation_isolated_between_workspaces(tmp_path):
    database = tmp_path / "workspace-reconciliation-isolation.sqlite3"
    first_workspace = "workspace:first"
    second_workspace = "workspace:second"
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    operations = {}
    executions = {}

    for workspace_id, label in (
        (first_workspace, "first"),
        (second_workspace, "second"),
    ):
        plan = _approved_plan(database, workspace_id=workspace_id)
        execution = store.create_execution(
            plan["id"], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        executions[workspace_id] = execution
        step_token = store.claim_step(
            execution["id"], 0, worker_id=f"step-{label}",
            workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        operation = store.enqueue_external_operation(
            execution["id"], 0, idempotency_key="reconciliation-isolation",
            payload={"workspace": label}, lease_token=step_token,
            worker_id=f"step-{label}", workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
        )
        claim = store.claim_outbox_operation(
            worker_id=f"dispatcher-{label}", workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
        )
        assert claim["id"] == operation["id"]
        operations[workspace_id] = store.record_outbox_outcome(
            operation["id"], claim_token=claim["claim_token"],
            worker_id=f"dispatcher-{label}", outcome="unknown",
            error=f"{label} outcome needs review",
            workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=3),
        )

    second_before = store.get_outbox_operation(
        operations[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    with pytest.raises(LookupError, match="not found"):
        store.resolve_outbox_unknown(
            operations[first_workspace]["id"],
            resolution="confirmed_not_delivered", note="wrong workspace attempt",
            workspace_id=second_workspace, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=4),
        )

    second_after_wrong_scope = store.get_outbox_operation(
        operations[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert second_after_wrong_scope["status"] == "unknown"
    assert second_after_wrong_scope["last_error"] == second_before["last_error"]
    assert second_after_wrong_scope["updated_at"] == second_before["updated_at"]

    reconciled = store.resolve_outbox_unknown(
        operations[first_workspace]["id"],
        resolution="confirmed_delivered", note="Receiver evidence confirms delivery",
        workspace_id=first_workspace, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=5),
    )
    assert reconciled["status"] == "delivered"
    assert reconciled["last_error"] is None
    second_after = store.get_outbox_operation(
        operations[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert second_after["status"] == "unknown"
    assert second_after["last_error"] == second_before["last_error"]
    assert second_after["updated_at"] == second_before["updated_at"]

    first_events = store.get_execution(
        executions[first_workspace]["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["events"]
    second_events = store.get_execution(
        executions[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["events"]
    first_reconciliations = [
        event for event in first_events
        if event["event_type"] == "outbox_delivery_reconciled"
    ]
    second_reconciliations = [
        event for event in second_events
        if event["event_type"] == "outbox_delivery_reconciled"
    ]
    assert len(first_reconciliations) == 1
    assert first_reconciliations[0]["details"]["operation_id"] == (
        operations[first_workspace]["id"]
    )
    assert first_reconciliations[0]["details"]["status"] == "delivered"
    assert second_reconciliations == []



def test_outbox_reconciliation_is_terminal_and_workspace_scoped(tmp_path):
    database = tmp_path / "workspace-reconciliation-terminal.sqlite3"
    first_workspace = "workspace:first"
    second_workspace = "workspace:second"
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    operations = {}
    executions = {}

    for workspace_id, label in (
        (first_workspace, "first"),
        (second_workspace, "second"),
    ):
        plan = _approved_plan(database, workspace_id=workspace_id)
        execution = store.create_execution(
            plan["id"], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        executions[workspace_id] = execution
        step_token = store.claim_step(
            execution["id"], 0, worker_id=f"step-{label}",
            workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        operation = store.enqueue_external_operation(
            execution["id"], 0, idempotency_key="terminal-reconciliation",
            payload={"workspace": label}, lease_token=step_token,
            worker_id=f"step-{label}", workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
        )
        claim = store.claim_outbox_operation(
            worker_id=f"dispatcher-{label}", workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
        )
        operations[workspace_id] = store.record_outbox_outcome(
            operation["id"], claim_token=claim["claim_token"],
            worker_id=f"dispatcher-{label}", outcome="unknown",
            error=f"{label} outcome needs review",
            workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=3),
        )

    resolved = store.resolve_outbox_unknown(
        operations[first_workspace]["id"],
        resolution="confirmed_not_delivered", note="Receiver audit confirms rejection",
        workspace_id=first_workspace, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=4),
    )
    assert resolved["status"] == "failed"
    assert resolved["last_error"] == "Receiver audit confirms rejection"

    with pytest.raises(LookupError, match="Unknown outbox operation"):
        store.resolve_outbox_unknown(
            operations[first_workspace]["id"],
            resolution="confirmed_delivered", note="Conflicting later resolution",
            workspace_id=first_workspace, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=5),
        )
    with pytest.raises(LookupError, match="Unknown outbox operation"):
        store.resolve_outbox_unknown(
            operations[first_workspace]["id"],
            resolution="confirmed_delivered", note="Cross-workspace retry",
            workspace_id=second_workspace, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=6),
        )

    first_after = store.get_outbox_operation(
        operations[first_workspace]["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    second_after = store.get_outbox_operation(
        operations[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert first_after["status"] == "failed"
    assert first_after["last_error"] == "Receiver audit confirms rejection"
    assert first_after["updated_at"] == resolved["updated_at"]
    assert second_after["status"] == "unknown"
    assert second_after["last_error"] == operations[second_workspace]["last_error"]
    assert second_after["updated_at"] == operations[second_workspace]["updated_at"]

    first_events = store.get_execution(
        executions[first_workspace]["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["events"]
    second_events = store.get_execution(
        executions[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )["events"]
    first_reconciliations = [
        event for event in first_events
        if event["event_type"] == "outbox_delivery_reconciled"
    ]
    second_reconciliations = [
        event for event in second_events
        if event["event_type"] == "outbox_delivery_reconciled"
    ]
    assert len(first_reconciliations) == 1
    assert first_reconciliations[0]["details"]["status"] == "failed"
    assert second_reconciliations == []


def test_outbox_and_execution_history_reads_are_workspace_scoped(tmp_path):
    database = tmp_path / "workspace-outbox-history-read-isolation.sqlite3"
    first_workspace = "workspace:first"
    second_workspace = "workspace:second"
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    operations = {}
    executions = {}

    for workspace_id, label in (
        (first_workspace, "first"),
        (second_workspace, "second"),
    ):
        plan = _approved_plan(database, workspace_id=workspace_id)
        execution = store.create_execution(
            plan["id"], workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        executions[workspace_id] = execution
        step_token = store.claim_step(
            execution["id"], 0, worker_id=f"step-{label}",
            workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID, now=now,
        )
        operation = store.enqueue_external_operation(
            execution["id"], 0, idempotency_key="history-read-isolation",
            payload={"private_workspace_marker": label}, lease_token=step_token,
            worker_id=f"step-{label}", workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
        )
        claim = store.claim_outbox_operation(
            worker_id=f"dispatcher-{label}", workspace_id=workspace_id,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
        )
        operations[workspace_id] = store.record_outbox_outcome(
            operation["id"], claim_token=claim["claim_token"],
            worker_id=f"dispatcher-{label}", outcome="unknown",
            error=f"{label} history marker",
            workspace_id=workspace_id, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=3),
        )

    first_operation = store.get_outbox_operation(
        operations[first_workspace]["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    second_operation = store.get_outbox_operation(
        operations[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert first_operation["payload"] == {"private_workspace_marker": "first"}
    assert second_operation["payload"] == {"private_workspace_marker": "second"}
    with pytest.raises(LookupError, match="Outbox operation was not found"):
        store.get_outbox_operation(
            operations[first_workspace]["id"], workspace_id=second_workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(LookupError, match="Outbox operation was not found"):
        store.get_outbox_operation(
            operations[second_workspace]["id"], workspace_id=first_workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    first_history = store.get_execution(
        executions[first_workspace]["id"], workspace_id=first_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    second_history = store.get_execution(
        executions[second_workspace]["id"], workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert first_history["events"]
    assert second_history["events"]
    assert all(event["actor_id"] == OWNER_PRINCIPAL_ID for event in first_history["events"])
    assert all(event["actor_id"] == OWNER_PRINCIPAL_ID for event in second_history["events"])
    assert any(
        event["event_type"] == "outbox_delivery_unknown"
        and operations[first_workspace]["id"] in str(event["details"])
        for event in first_history["events"]
    )
    assert any(
        event["event_type"] == "outbox_delivery_unknown"
        and operations[second_workspace]["id"] in str(event["details"])
        for event in second_history["events"]
    )
    with pytest.raises(LookupError, match="Agent Runtime execution was not found"):
        store.get_execution(
            executions[first_workspace]["id"], workspace_id=second_workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(LookupError, match="Agent Runtime execution was not found"):
        store.get_execution(
            executions[second_workspace]["id"], workspace_id=first_workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        )


def test_execution_history_ignores_events_outside_workspace_scope(tmp_path):
    database = tmp_path / "execution-event-workspace-filter.sqlite3"
    workspace_id = "workspace:owner"
    store = AgentPlanExecutionStore(database)
    plan = _approved_plan(database, workspace_id=workspace_id)
    execution = store.create_execution(
        plan["id"], workspace_id=workspace_id,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO agent_plan_execution_events(
                id, execution_id, workspace_id, event_type, actor_id,
                occurred_at, details
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                "event:foreign-workspace", execution["id"],
                "workspace:foreign", "private_foreign_event",
                OWNER_PRINCIPAL_ID, datetime(2026, 12, 19, tzinfo=UTC).isoformat(),
                '{"secret":"must not be exposed"}',
            ),
        )

    history = store.get_execution(
        execution["id"], workspace_id=workspace_id,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert all(event["event_type"] != "private_foreign_event" for event in history["events"])
    assert all("must not be exposed" not in str(event["details"]) for event in history["events"])


def test_execution_and_outbox_reads_return_detached_snapshots(tmp_path):
    database = tmp_path / "detached-read-snapshots.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    step_token = store.claim_step(
        execution["id"], 0, worker_id="snapshot-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    operation = store.enqueue_external_operation(
        execution["id"], 0, idempotency_key="detached-snapshot",
        payload={"nested": {"labels": ["original"]}},
        lease_token=step_token, worker_id="snapshot-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=1),
    )

    execution_snapshot = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    execution_snapshot["events"][0]["details"]["mutated"] = True
    execution_snapshot["steps"].clear()

    outbox_snapshot = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    outbox_snapshot["payload"]["nested"]["labels"].append("mutated")
    outbox_snapshot["payload"]["extra"] = "caller-owned"

    fresh_execution = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    fresh_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert fresh_execution["steps"]
    assert "mutated" not in fresh_execution["events"][0]["details"]
    assert fresh_operation["payload"] == {"nested": {"labels": ["original"]}}



def test_concurrent_workers_cannot_claim_the_same_execution_step(tmp_path):
    database = tmp_path / "concurrent-step-claim.sqlite3"
    store = AgentPlanExecutionStore(database)
    plan = _approved_plan(database)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    barrier = Barrier(2)

    def claim(worker_id):
        barrier.wait()
        try:
            token = store.claim_step(
                execution["id"], 0, worker_id=worker_id,
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=now + timedelta(seconds=1),
            )
            return ("claimed", worker_id, token)
        except ValueError as exc:
            return ("rejected", worker_id, str(exc))

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(claim, ("worker-a", "worker-b")))

    winners = [result for result in results if result[0] == "claimed"]
    rejected = [result for result in results if result[0] == "rejected"]
    assert len(winners) == 1
    assert len(rejected) == 1
    assert rejected[0][2] == "Step is not pending or is awaiting confirmation"

    history = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    leased = [step for step in history["steps"] if step["step_index"] == 0]
    assert len(leased) == 1
    assert leased[0]["status"] == "leased"
    with sqlite3.connect(database) as connection:
        persisted_worker = connection.execute(
            """SELECT lease_worker_id FROM agent_plan_execution_steps
               WHERE execution_id = ? AND step_index = 0""",
            (execution["id"],),
        ).fetchone()[0]
    assert persisted_worker == winners[0][1]
    claim_events = [
        event for event in history["events"]
        if event["event_type"] == "step_leased"
    ]
    assert len(claim_events) == 1



def test_concurrent_outbox_claims_compete_for_single_pending_operation(tmp_path):
    database = tmp_path / "single-pending-outbox-claim.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database)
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
        execution["id"], 0, idempotency_key="single-pending-race",
        payload={"kind": "single-pending"}, lease_token=step_token,
        worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    barrier = Barrier(2)

    def claim(worker_id):
        barrier.wait()
        return store.claim_outbox_operation(
            worker_id=worker_id, workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(claim, "dispatcher-a"),
            pool.submit(claim, "dispatcher-b"),
        ]
        results = [future.result(timeout=10) for future in futures]

    winners = [result for result in results if result is not None]
    losers = [result for result in results if result is None]
    assert len(winners) == 1
    assert len(losers) == 1
    claimed = winners[0]
    assert claimed["id"] == operation["id"]
    assert claimed["status"] == "claimed"
    assert claimed["attempt_count"] == 1
    assert claimed["claim_worker_id"] in {"dispatcher-a", "dispatcher-b"}
    assert claimed["claim_token"]

    persisted = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert persisted["status"] == "claimed"
    assert persisted["attempt_count"] == 1
    assert persisted["claim_token"] == claimed["claim_token"]
    assert persisted["claim_worker_id"] == claimed["claim_worker_id"]

    history = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    claim_events = [
        event for event in history["events"]
        if event["event_type"] == "outbox_delivery_claimed"
    ]
    assert len(claim_events) == 1
    assert claim_events[0]["details"]["operation_id"] == operation["id"]


def test_outbox_outcome_racing_expired_step_recovery_has_one_terminal_result(tmp_path):
    database = tmp_path / "outbox-outcome-recovery-race.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database, lease_duration_seconds=2)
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
        execution["id"], 0, idempotency_key="outcome-recovery-race",
        payload={"kind": "race"}, lease_token=step_token,
        worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=0.5),
    )
    claim = store.claim_outbox_operation(
        worker_id="dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, lease_duration_seconds=30,
        now=now + timedelta(seconds=1),
    )
    assert claim["id"] == operation["id"]
    expired = now + timedelta(seconds=3)
    barrier = Barrier(2)

    def race(action):
        barrier.wait()
        try:
            return action()
        except AgentPlanExecutionLeaseLost as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcome_future = pool.submit(
            race,
            lambda: store.record_outbox_outcome(
                operation["id"], claim_token=claim["claim_token"],
                worker_id="dispatcher", outcome="delivered",
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=expired,
            ),
        )
        recovery_future = pool.submit(
            race,
            lambda: store.recover_expired_steps(
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=expired,
            ),
        )
        outcome_result = outcome_future.result(timeout=10)
        recovery_result = recovery_future.result(timeout=10)

    final_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    final_execution = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    terminal_events = [
        event for event in final_execution["events"]
        if event["event_type"] in {
            "outbox_delivery_delivered", "outbox_delivery_unknown",
        }
    ]
    assert recovery_result == 1
    assert final_execution["status"] == "failed"
    assert final_execution["steps"][0]["status"] == "failed"
    assert len(terminal_events) == 1
    if final_operation["status"] == "delivered":
        assert isinstance(outcome_result, dict)
        assert isinstance(recovery_result, int)
        assert terminal_events[0]["event_type"] == "outbox_delivery_delivered"
    else:
        assert final_operation["status"] == "unknown"
        assert isinstance(outcome_result, AgentPlanExecutionLeaseLost)
        assert terminal_events[0]["event_type"] == "outbox_delivery_unknown"
        assert terminal_events[0]["details"]["reason"] == "step_lease_expired"

def test_concurrent_outbox_unknown_resolutions_commit_one_owner_decision(tmp_path):
    database = tmp_path / "outbox-unknown-resolution-race.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database)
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
        execution["id"], 0, idempotency_key="unknown-resolution-race",
        payload={"kind": "ambiguous"}, lease_token=step_token,
        worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    claim = store.claim_outbox_operation(
        worker_id="dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
    )
    store.record_outbox_outcome(
        operation["id"], claim_token=claim["claim_token"],
        worker_id="dispatcher", outcome="unknown",
        error="Receiver result was ambiguous",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=3),
    )

    barrier = Barrier(2)

    def resolve(resolution, note):
        barrier.wait()
        try:
            return store.resolve_outbox_unknown(
                operation["id"], resolution=resolution, note=note,
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=now + timedelta(seconds=4),
            )
        except LookupError as exc:
            return exc

    decisions = (
        ("confirmed_delivered", "Receiver audit confirms delivery"),
        ("confirmed_not_delivered", "Receiver audit confirms rejection"),
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(resolve, resolution, note) for resolution, note in decisions]
        results = [future.result(timeout=10) for future in futures]

    winners = [result for result in results if isinstance(result, dict)]
    rejected = [result for result in results if isinstance(result, LookupError)]
    assert len(winners) == 1
    assert len(rejected) == 1

    final_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    final_execution = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    reconciliations = [
        event for event in final_execution["events"]
        if event["event_type"] == "outbox_delivery_reconciled"
    ]
    assert len(reconciliations) == 1
    winning_event = reconciliations[0]
    assert winning_event["details"]["resolution"] in {
        "confirmed_delivered", "confirmed_not_delivered"
    }
    assert winning_event["details"]["status"] == final_operation["status"]
    assert winning_event["details"]["note"] in {note for _, note in decisions}
    assert final_operation["status"] in {"delivered", "failed"}
    assert final_operation["attempt_count"] == 1
    assert final_operation["claim_token"] is None
    assert final_operation["claim_worker_id"] is None
    assert final_operation["claim_expires_at"] is None
    if final_operation["status"] == "delivered":
        assert winning_event["details"]["resolution"] == "confirmed_delivered"
        assert final_operation["last_error"] is None
    else:
        assert winning_event["details"]["resolution"] == "confirmed_not_delivered"
        assert final_operation["last_error"] == winning_event["details"]["note"]


def test_concurrent_expiry_recovery_records_one_unknown_outbox_transition(tmp_path):
    database = tmp_path / "concurrent-outbox-expiry-recovery.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database, lease_duration_seconds=2)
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
        execution["id"], 0, idempotency_key="concurrent-expiry-recovery",
        payload={"kind": "ambiguous"}, lease_token=step_token,
        worker_id="step-worker", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=1),
    )
    claim = store.claim_outbox_operation(
        worker_id="dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, lease_duration_seconds=30,
        now=now + timedelta(seconds=1, milliseconds=500),
    )
    assert claim["id"] == operation["id"]

    expired = now + timedelta(seconds=3)
    barrier = Barrier(2)

    def recover():
        barrier.wait()
        return store.recover_expired_steps(
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=expired,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(recover), pool.submit(recover)]
        results = [future.result(timeout=10) for future in futures]

    assert sorted(results) == [0, 1]
    final_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    final_execution = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert final_operation["status"] == "unknown"
    assert final_operation["claim_token"] is None
    assert final_operation["claim_worker_id"] is None
    assert final_operation["claim_expires_at"] is None
    assert final_execution["status"] == "failed"
    assert final_execution["steps"][0]["status"] == "failed"
    recovery_events = [
        event for event in final_execution["events"]
        if event["event_type"] == "outbox_delivery_unknown"
    ]
    assert len(recovery_events) == 1
    assert recovery_events[0]["details"]["reason"] == "step_lease_expired"
    assert recovery_events[0]["details"]["operation_id"] == operation["id"]


def test_step_lease_renewal_racing_expiry_recovery_has_one_winner(tmp_path):
    database = tmp_path / "step-renewal-expiry-race.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database, lease_duration_seconds=2)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    token = store.claim_step(
        execution["id"], 0, worker_id="lease-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    barrier = Barrier(2)
    renewal_time = now + timedelta(seconds=2, milliseconds=-1)
    expiry_time = now + timedelta(seconds=2)

    def renew():
        barrier.wait()
        try:
            store.renew_step_lease(
                execution["id"], 0, lease_token=token,
                worker_id="lease-worker", workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID, now=renewal_time,
            )
            return "renewed"
        except AgentPlanExecutionLeaseLost:
            return "lease_lost"

    def recover():
        barrier.wait()
        return store.recover_expired_steps(
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=expiry_time,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        renewal_future = pool.submit(renew)
        recovery_future = pool.submit(recover)
        renewal_result = renewal_future.result(timeout=10)
        recovery_result = recovery_future.result(timeout=10)

    final = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert (renewal_result, recovery_result) in {
        ("renewed", 0),
        ("lease_lost", 1),
    }
    if renewal_result == "renewed":
        assert final["status"] == "running"
        assert final["steps"][0]["status"] == "leased"
        with sqlite3.connect(database) as connection:
            lease_expiry = connection.execute(
                """SELECT lease_expires_at FROM agent_plan_execution_steps
                   WHERE execution_id = ? AND step_index = 0""",
                (execution["id"],),
            ).fetchone()[0]
        assert datetime.fromisoformat(lease_expiry) == (
            renewal_time + timedelta(seconds=2)
        )
        assert [event["event_type"] for event in final["events"]] == [
            "execution_prepared", "step_leased",
        ]
    else:
        assert final["status"] == "failed"
        assert final["steps"][0]["status"] == "failed"
        with pytest.raises(AgentPlanExecutionLeaseLost):
            store.complete_step(
                execution["id"], 0, lease_token=token,
                worker_id="lease-worker", workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID, now=expiry_time,
            )
        assert [event["event_type"] for event in final["events"]] == [
            "execution_prepared", "step_leased", "step_lease_expired",
        ]


def test_step_lease_renewal_racing_cancellation_is_fenced(tmp_path):
    database = tmp_path / "step-renewal-cancel-race.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database, lease_duration_seconds=10)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    token = store.claim_step(
        execution["id"], 0, worker_id="lease-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    barrier = Barrier(2)
    action_time = now + timedelta(seconds=1)

    def renew():
        barrier.wait()
        try:
            store.renew_step_lease(
                execution["id"], 0, lease_token=token,
                worker_id="lease-worker", workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID, now=action_time,
            )
            return "renewed"
        except AgentPlanExecutionLeaseLost:
            return "lease_lost"

    def cancel():
        barrier.wait()
        return store.cancel_execution(
            execution["id"], workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=action_time,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        renewal_future = pool.submit(renew)
        cancellation_future = pool.submit(cancel)
        renewal_result = renewal_future.result(timeout=10)
        cancelled = cancellation_future.result(timeout=10)

    final = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert renewal_result in {"renewed", "lease_lost"}
    assert cancelled["status"] == "cancelled"
    assert final["status"] == "cancelled"
    assert final["steps"][0]["status"] == "cancelled"
    with sqlite3.connect(database) as connection:
        lease_state = connection.execute(
            """SELECT status, lease_token, lease_worker_id, lease_expires_at
               FROM agent_plan_execution_steps
               WHERE execution_id = ? AND step_index = 0""",
            (execution["id"],),
        ).fetchone()
    assert lease_state == ("cancelled", None, None, None)
    event_types = [event["event_type"] for event in final["events"]]
    assert event_types == [
        "execution_prepared", "step_leased", "execution_cancelled",
    ]
    with pytest.raises(AgentPlanExecutionLeaseLost):
        store.complete_step(
            execution["id"], 0, lease_token=token,
            worker_id="lease-worker", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=action_time,
        )



def test_outbox_enqueue_racing_execution_cancellation_is_fenced(tmp_path):
    database = tmp_path / "cancel-outbox-enqueue-race.sqlite3"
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
    barrier = Barrier(2)
    action_time = now + timedelta(seconds=1)

    def enqueue():
        barrier.wait()
        try:
            return store.enqueue_external_operation(
                execution["id"], 0, idempotency_key="cancel-enqueue-race",
                payload={"kind": "must-not-dispatch-after-cancel"},
                lease_token=step_token, worker_id="step-worker",
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=action_time,
            )
        except AgentPlanExecutionLeaseLost as exc:
            return exc

    def cancel():
        barrier.wait()
        return store.cancel_execution(
            execution["id"], workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=action_time,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        enqueue_future = pool.submit(enqueue)
        cancel_future = pool.submit(cancel)
        enqueue_result = enqueue_future.result(timeout=10)
        cancelled = cancel_future.result(timeout=10)

    final = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert cancelled["status"] == "cancelled"
    assert final["status"] == "cancelled"
    assert final["steps"][0]["status"] == "cancelled"
    assert [event["event_type"] for event in final["events"]].count(
        "execution_cancelled"
    ) == 1

    if isinstance(enqueue_result, dict):
        operation = store.get_outbox_operation(
            enqueue_result["id"], workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )
        assert operation["status"] == "cancelled"
        assert operation["claim_token"] is None
        assert operation["claim_worker_id"] is None
        assert operation["claim_expires_at"] is None
        assert [
            event["event_type"] for event in final["events"]
        ] == [
            "execution_prepared", "step_leased", "outbox_operation_enqueued",
            "outbox_delivery_cancelled", "execution_cancelled",
        ]
        cancellation_event = next(
            event for event in final["events"]
            if event["event_type"] == "outbox_delivery_cancelled"
        )
        assert cancellation_event["details"]["operation_id"] == operation["id"]
        assert cancellation_event["details"]["reason"] == "execution_cancelled"
    else:
        assert isinstance(enqueue_result, AgentPlanExecutionLeaseLost)
        assert [
            event["event_type"] for event in final["events"]
        ] == [
            "execution_prepared", "step_leased", "execution_cancelled",
        ]
        with sqlite3.connect(database) as connection:
            outbox_count = connection.execute(
                "SELECT COUNT(*) FROM agent_plan_execution_outbox "
                "WHERE execution_id = ?", (execution["id"],),
            ).fetchone()[0]
        assert outbox_count == 0

    assert not any(
        event["event_type"] == "outbox_delivery_claimed"
        for event in final["events"]
    )



def test_outbox_claim_racing_execution_cancellation_is_fenced(tmp_path):
    database = tmp_path / "outbox-claim-cancel-race.sqlite3"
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
        execution["id"], 0, idempotency_key="claim-cancel-race",
        payload={"kind": "must-not-be-dispatched"},
        lease_token=step_token, worker_id="step-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=1),
    )
    barrier = Barrier(2)
    action_time = now + timedelta(seconds=2)

    def claim():
        barrier.wait()
        return store.claim_outbox_operation(
            worker_id="dispatcher", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=action_time,
        )

    def cancel():
        barrier.wait()
        return store.cancel_execution(
            execution["id"], workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=action_time,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        claim_future = pool.submit(claim)
        cancel_future = pool.submit(cancel)
        claim_result = claim_future.result(timeout=10)
        cancelled = cancel_future.result(timeout=10)

    final_execution = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    final_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert cancelled["status"] == "cancelled"
    assert final_execution["status"] == "cancelled"
    assert final_execution["steps"][0]["status"] == "cancelled"
    assert final_operation["claim_token"] is None
    assert final_operation["claim_worker_id"] is None
    assert final_operation["claim_expires_at"] is None
    assert store.claim_outbox_operation(
        worker_id="dispatcher-next", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=action_time + timedelta(seconds=1),
    ) is None

    event_types = [event["event_type"] for event in final_execution["events"]]
    assert event_types.count("execution_cancelled") == 1
    assert event_types.count("outbox_delivery_claimed") == (
        1 if claim_result is not None else 0
    )
    if claim_result is None:
        assert final_operation["status"] == "cancelled"
        assert final_operation["attempt_count"] == 0
        assert event_types == [
            "execution_prepared", "step_leased", "outbox_operation_enqueued",
            "outbox_delivery_cancelled", "execution_cancelled",
        ]
        cancellation_event = next(
            event for event in final_execution["events"]
            if event["event_type"] == "outbox_delivery_cancelled"
        )
        assert cancellation_event["details"]["reason"] == "execution_cancelled"
    else:
        assert claim_result["id"] == operation["id"]
        assert final_operation["status"] == "unknown"
        assert final_operation["attempt_count"] == 1
        assert event_types == [
            "execution_prepared", "step_leased", "outbox_operation_enqueued",
            "outbox_delivery_claimed", "outbox_delivery_unknown",
            "execution_cancelled",
        ]
        unknown_event = next(
            event for event in final_execution["events"]
            if event["event_type"] == "outbox_delivery_unknown"
        )
        assert unknown_event["details"]["reason"] == "execution_cancelled"
        assert unknown_event["details"]["operation_id"] == operation["id"]
        with pytest.raises(AgentPlanExecutionLeaseLost):
            store.record_outbox_outcome(
                operation["id"], claim_token=claim_result["claim_token"],
                worker_id="dispatcher", outcome="delivered",
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=action_time + timedelta(milliseconds=1),
            )



def test_outbox_outcome_racing_execution_cancellation_is_fenced(tmp_path):
    database = tmp_path / "outbox-outcome-cancel-race.sqlite3"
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
        execution["id"], 0, idempotency_key="outcome-cancel-race",
        payload={"kind": "claimed-before-cancel"},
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

    def record():
        barrier.wait()
        try:
            return store.record_outbox_outcome(
                operation["id"], claim_token=claim["claim_token"],
                worker_id="dispatcher", outcome="delivered",
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=action_time,
            )
        except AgentPlanExecutionLeaseLost as exc:
            return exc

    def cancel():
        barrier.wait()
        return store.cancel_execution(
            execution["id"], workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=action_time,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcome_future = pool.submit(record)
        cancel_future = pool.submit(cancel)
        outcome_result = outcome_future.result(timeout=10)
        cancelled = cancel_future.result(timeout=10)

    final_execution = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    final_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert cancelled["status"] == "cancelled"
    assert final_execution["status"] == "cancelled"
    assert final_execution["steps"][0]["status"] == "cancelled"
    assert final_operation["claim_token"] is None
    assert final_operation["claim_worker_id"] is None
    assert final_operation["claim_expires_at"] is None

    event_types = [event["event_type"] for event in final_execution["events"]]
    assert event_types.count("execution_cancelled") == 1
    if isinstance(outcome_result, dict):
        assert outcome_result["status"] == "delivered"
        assert final_operation["status"] == "delivered"
        assert event_types == [
            "execution_prepared", "step_leased", "outbox_operation_enqueued",
            "outbox_delivery_claimed", "outbox_delivery_delivered",
            "execution_cancelled",
        ]
    else:
        assert isinstance(outcome_result, AgentPlanExecutionLeaseLost)
        assert final_operation["status"] == "unknown"
        assert event_types == [
            "execution_prepared", "step_leased", "outbox_operation_enqueued",
            "outbox_delivery_claimed", "outbox_delivery_unknown",
            "execution_cancelled",
        ]
        unknown_event = next(
            event for event in final_execution["events"]
            if event["event_type"] == "outbox_delivery_unknown"
        )
        assert unknown_event["details"]["reason"] == "execution_cancelled"
        with pytest.raises(AgentPlanExecutionLeaseLost):
            store.record_outbox_outcome(
                operation["id"], claim_token=claim["claim_token"],
                worker_id="dispatcher", outcome="delivered",
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=action_time + timedelta(milliseconds=1),
            )



def test_outbox_unknown_reconciliation_racing_execution_cancellation_is_audited(tmp_path):
    database = tmp_path / "outbox-reconcile-cancel-race.sqlite3"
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
        execution["id"], 0, idempotency_key="reconcile-cancel-race",
        payload={"kind": "ambiguous-before-reconciliation"},
        lease_token=step_token, worker_id="step-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=1),
    )
    claim = store.claim_outbox_operation(
        worker_id="dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
    )
    store.record_outbox_outcome(
        operation["id"], claim_token=claim["claim_token"],
        worker_id="dispatcher", outcome="unknown",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=3),
    )

    barrier = Barrier(2)
    action_time = now + timedelta(seconds=4)

    def reconcile():
        barrier.wait()
        return store.resolve_outbox_unknown(
            operation["id"], resolution="confirmed_delivered",
            note="Owner verified delivery from the provider's audit record",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=action_time,
        )

    def cancel():
        barrier.wait()
        return store.cancel_execution(
            execution["id"], workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=action_time,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        reconcile_future = pool.submit(reconcile)
        cancel_future = pool.submit(cancel)
        reconciled = reconcile_future.result(timeout=10)
        cancelled = cancel_future.result(timeout=10)

    final_execution = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    final_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert cancelled["status"] == "cancelled"
    assert final_execution["status"] == "cancelled"
    assert final_operation["status"] == "delivered"
    assert reconciled["status"] == "delivered"
    assert final_operation["claim_token"] is None
    assert final_operation["claim_worker_id"] is None
    assert final_operation["claim_expires_at"] is None

    events = final_execution["events"]
    event_types = [event["event_type"] for event in events]
    assert event_types.count("outbox_delivery_reconciled") == 1
    assert event_types.count("execution_cancelled") == 1
    assert event_types.index("outbox_delivery_unknown") < event_types.index(
        "outbox_delivery_reconciled"
    )
    reconciliation_event = next(
        event for event in events
        if event["event_type"] == "outbox_delivery_reconciled"
    )
    assert reconciliation_event["details"] == {
        "operation_id": operation["id"],
        "resolution": "confirmed_delivered",
        "status": "delivered",
        "note": "Owner verified delivery from the provider's audit record",
    }
    assert store.claim_outbox_operation(
        worker_id="dispatcher-after-reconcile", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=action_time + timedelta(seconds=1),
    ) is None



def test_cancellation_fences_multiple_pending_and_claimed_outbox_items(tmp_path):
    database = tmp_path / "cancel-multiple-outbox-items.sqlite3"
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
    operations = []
    for index in range(4):
        operations.append(store.enqueue_external_operation(
            execution["id"], 0,
            idempotency_key=f"cancel-multiple-{index}",
            payload={"sequence": index},
            lease_token=step_token, worker_id="step-worker",
            workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
            now=now + timedelta(seconds=1),
        ))

    claims = [
        store.claim_outbox_operation(
            worker_id=f"dispatcher-{index}", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
        )
        for index in range(2)
    ]
    claimed_ids = {claim["id"] for claim in claims}
    assert len(claimed_ids) == 2
    pending_ids = {operation["id"] for operation in operations} - claimed_ids
    assert len(pending_ids) == 2

    cancelled = store.cancel_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=3),
    )
    final = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert cancelled["status"] == final["status"] == "cancelled"
    assert final["steps"][0]["status"] == "cancelled"

    states = {
        operation_id: store.get_outbox_operation(
            operation_id, workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID,
        )
        for operation_id in claimed_ids | pending_ids
    }
    assert {states[item]["status"] for item in pending_ids} == {"cancelled"}
    assert {states[item]["status"] for item in claimed_ids} == {"unknown"}
    assert all(
        states[item]["claim_token"] is None
        and states[item]["claim_worker_id"] is None
        and states[item]["claim_expires_at"] is None
        for item in states
    )
    assert store.claim_outbox_operation(
        worker_id="dispatcher-after-cancel", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=4),
    ) is None

    events = final["events"]
    cancelled_events = [
        event for event in events
        if event["event_type"] == "outbox_delivery_cancelled"
    ]
    unknown_events = [
        event for event in events
        if event["event_type"] == "outbox_delivery_unknown"
    ]
    assert {event["details"]["operation_id"] for event in cancelled_events} == pending_ids
    assert {event["details"]["operation_id"] for event in unknown_events} == claimed_ids
    assert all(event["details"]["reason"] == "execution_cancelled"
               for event in cancelled_events + unknown_events)
    assert [event["event_type"] for event in events].count("execution_cancelled") == 1
    assert max(events.index(event) for event in cancelled_events + unknown_events) < (
        events.index(next(event for event in events
                          if event["event_type"] == "execution_cancelled"))
    )


def test_concurrent_execution_cancellation_commits_one_terminal_audit(tmp_path):
    database = tmp_path / "concurrent-double-cancel.sqlite3"
    plan = _approved_plan(database)
    store = AgentPlanExecutionStore(database, lease_duration_seconds=10)
    now = datetime(2026, 12, 19, tzinfo=UTC)
    execution = store.create_execution(
        plan["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    token = store.claim_step(
        execution["id"], 0, worker_id="cancel-race-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID, now=now,
    )
    barrier = Barrier(2)
    action_time = now + timedelta(seconds=1)

    def cancel():
        barrier.wait()
        try:
            return store.cancel_execution(
                execution["id"], workspace_id=WORKSPACE,
                principal_id=OWNER_PRINCIPAL_ID, now=action_time,
            )
        except ValueError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(cancel) for _ in range(2)]
        results = [future.result(timeout=10) for future in futures]

    successes = [result for result in results if isinstance(result, dict)]
    rejected = [result for result in results if isinstance(result, ValueError)]
    assert len(successes) == 1
    assert len(rejected) == 1
    assert "already terminal" in str(rejected[0])

    final = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert final["status"] == "cancelled"
    assert final["steps"][0]["status"] == "cancelled"
    event_types = [event["event_type"] for event in final["events"]]
    assert event_types == [
        "execution_prepared", "step_leased", "execution_cancelled",
    ]
    with pytest.raises(AgentPlanExecutionLeaseLost):
        store.complete_step(
            execution["id"], 0, lease_token=token,
            worker_id="cancel-race-worker", workspace_id=WORKSPACE,
            principal_id=OWNER_PRINCIPAL_ID, now=action_time,
        )


def test_concurrent_outbox_unknown_reconciliation_commits_one_audit_decision(tmp_path):
    database = tmp_path / "concurrent-outbox-reconcile.sqlite3"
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
        execution["id"], 0, idempotency_key="concurrent-reconcile",
        payload={"kind": "ambiguous-delivery"},
        lease_token=step_token, worker_id="step-worker",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=1),
    )
    claim = store.claim_outbox_operation(
        worker_id="dispatcher", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=now + timedelta(seconds=2),
    )
    store.record_outbox_outcome(
        operation["id"], claim_token=claim["claim_token"],
        worker_id="dispatcher", outcome="unknown",
        workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
        now=now + timedelta(seconds=3),
    )

    barrier = Barrier(2)
    action_time = now + timedelta(seconds=4)

    def reconcile():
        barrier.wait()
        try:
            return store.resolve_outbox_unknown(
                operation["id"], resolution="confirmed_delivered",
                note="Owner confirmed the provider receipt",
                workspace_id=WORKSPACE, principal_id=OWNER_PRINCIPAL_ID,
                now=action_time,
            )
        except (LookupError, ValueError) as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(reconcile) for _ in range(2)]
        results = [future.result(timeout=10) for future in futures]

    successes = [result for result in results if isinstance(result, dict)]
    rejected = [
        result for result in results
        if isinstance(result, (LookupError, ValueError))
    ]
    assert len(successes) == 1
    assert len(rejected) == 1

    final = store.get_execution(
        execution["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    final_operation = store.get_outbox_operation(
        operation["id"], workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert final_operation["status"] == "delivered"
    assert final_operation["claim_token"] is None
    assert final_operation["claim_worker_id"] is None
    assert final_operation["claim_expires_at"] is None
    events = final["events"]
    reconciliation_events = [
        event for event in events
        if event["event_type"] == "outbox_delivery_reconciled"
    ]
    assert len(reconciliation_events) == 1
    assert reconciliation_events[0]["details"] == {
        "operation_id": operation["id"],
        "resolution": "confirmed_delivered",
        "status": "delivered",
        "note": "Owner confirmed the provider receipt",
    }
    assert [event["event_type"] for event in events].count(
        "outbox_delivery_unknown"
    ) == 1
    assert store.claim_outbox_operation(
        worker_id="dispatcher-after-reconcile", workspace_id=WORKSPACE,
        principal_id=OWNER_PRINCIPAL_ID, now=action_time + timedelta(seconds=1),
    ) is None
