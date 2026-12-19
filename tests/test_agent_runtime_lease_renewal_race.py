from __future__ import annotations

import multiprocessing
from datetime import UTC, datetime, timedelta

import pytest

from humanity_os.agent_runtime import AgentRunLeaseLost, AgentRuntimeStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _join_or_terminate_processes(*processes):
    """Ensure race-test workers cannot leak when a child hangs or misses its signal."""
    for process in processes:
        if process.pid is None:
            continue
        process.join(timeout=10)
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
        if process.is_alive():
            process.kill()
            process.join(timeout=5)


def _renew_at_expiry_boundary(database_path, run_id, renewed_at, barrier, sender):
    store = AgentRuntimeStore(
        database_path, worker_id="worker-owner", lease_duration_seconds=30
    )
    barrier.wait(timeout=10)
    try:
        store.renew_run_lease(
            run_id,
            now=datetime.fromisoformat(renewed_at),
            workspace_id=OWNER_WORKSPACE_ID,
        )
    except AgentRunLeaseLost:
        sender.send("lease_lost")
    else:
        sender.send("renewed")
    finally:
        sender.close()


def _recover_at_expiry_boundary(database_path, recovery_at, barrier, sender):
    store = AgentRuntimeStore(
        database_path, worker_id="worker-recovery", lease_duration_seconds=30
    )
    barrier.wait(timeout=10)
    recovered = store.recover_expired_runs(
        now=datetime.fromisoformat(recovery_at),
        workspace_id=OWNER_WORKSPACE_ID,
    )
    sender.send(recovered)
    sender.close()


@pytest.mark.parametrize("iteration", range(5))
def test_lease_renewal_racing_expiry_recovery_has_single_winner(tmp_path, iteration):
    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("lease renewal race test requires a POSIX process model")

    context = multiprocessing.get_context("fork")
    database = tmp_path / f"lease-renewal-race-{iteration}.sqlite3"
    owner = AgentRuntimeStore(
        database, worker_id="worker-owner", lease_duration_seconds=30
    )
    started_at = datetime.now(UTC)
    run_id = owner.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=started_at,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    renewed_at = started_at + timedelta(seconds=29)
    recovery_at = started_at + timedelta(seconds=31)
    barrier = context.Barrier(2)
    renew_receiver, renew_sender = context.Pipe(duplex=False)
    recovery_receiver, recovery_sender = context.Pipe(duplex=False)
    renewer = context.Process(
        target=_renew_at_expiry_boundary,
        args=(
            str(database),
            run_id,
            renewed_at.isoformat(),
            barrier,
            renew_sender,
        ),
    )
    recoverer = context.Process(
        target=_recover_at_expiry_boundary,
        args=(str(database), recovery_at.isoformat(), barrier, recovery_sender),
    )

    renewer.start()
    recoverer.start()
    renew_sender.close()
    recovery_sender.close()
    try:
        assert renew_receiver.poll(15)
        assert recovery_receiver.poll(15)
        renewal_outcome = renew_receiver.recv()
        recovered_count = recovery_receiver.recv()
        renewer.join(timeout=10)
        recoverer.join(timeout=10)
        assert renewer.exitcode == 0
        assert recoverer.exitcode == 0

        run = owner.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
        events = owner.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID)
        if renewal_outcome == "renewed":
            assert recovered_count == 0
            assert run["status"] == "running"
            assert run["lease_expires_at"] == (
                renewed_at + timedelta(seconds=30)
            ).isoformat()
            assert run["error_code"] is None
            assert len(events) == 1
            assert events[0]["event_type"] == "tool_invocation_started"
        else:
            assert renewal_outcome == "lease_lost"
            assert recovered_count == 1
            assert run["status"] == "failed"
            assert run["error_code"] == "interrupted"
            assert len(events) == 2
            assert events[-1]["event_type"] == "tool_invocation_failed"
    finally:
        _join_or_terminate_processes(renewer, recoverer)
        renew_receiver.close()
        recovery_receiver.close()
