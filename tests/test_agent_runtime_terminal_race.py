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


def _finish_at_expiry_boundary(database_path, worker_id, run_id, finished_at, barrier, sender):
    store = AgentRuntimeStore(
        database_path, worker_id=worker_id, lease_duration_seconds=30
    )
    barrier.wait(timeout=10)
    try:
        store.finish_run(
            run_id,
            result_digest="f" * 64,
            now=datetime.fromisoformat(finished_at),
            workspace_id=OWNER_WORKSPACE_ID,
        )
    except AgentRunLeaseLost:
        sender.send("lease_lost")
    else:
        sender.send("completed")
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
def test_terminal_completion_racing_expired_lease_recovery_is_single_winner(
    tmp_path, iteration
):
    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("terminal race test requires a POSIX process model")

    context = multiprocessing.get_context("fork")
    database = tmp_path / f"terminal-race-{iteration}.sqlite3"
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

    # The finisher's logical timestamp is just before lease expiry; recovery's
    # timestamp is just after it. The processes race for SQLite's write lock.
    finished_at = started_at + timedelta(seconds=29)
    recovery_at = started_at + timedelta(seconds=31)
    barrier = context.Barrier(2)
    finish_receiver, finish_sender = context.Pipe(duplex=False)
    recovery_receiver, recovery_sender = context.Pipe(duplex=False)
    finisher = context.Process(
        target=_finish_at_expiry_boundary,
        args=(
            str(database),
            "worker-owner",
            run_id,
            finished_at.isoformat(),
            barrier,
            finish_sender,
        ),
    )
    recoverer = context.Process(
        target=_recover_at_expiry_boundary,
        args=(str(database), recovery_at.isoformat(), barrier, recovery_sender),
    )

    finisher.start()
    recoverer.start()
    finish_sender.close()
    recovery_sender.close()
    try:
        assert finish_receiver.poll(15)
        assert recovery_receiver.poll(15)
        finish_outcome = finish_receiver.recv()
        recovered_count = recovery_receiver.recv()
        finisher.join(timeout=10)
        recoverer.join(timeout=10)
        assert finisher.exitcode == 0
        assert recoverer.exitcode == 0

        run = owner.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
        events = owner.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID)
        terminal_events = [
            event for event in events
            if event["event_type"] in {
                "tool_invocation_completed",
                "tool_invocation_failed",
            }
        ]

        assert len(terminal_events) == 1
        assert len(events) == 2
        if finish_outcome == "completed":
            assert recovered_count == 0
            assert run["status"] == "completed"
            assert run["error_code"] is None
            assert terminal_events[0]["event_type"] == "tool_invocation_completed"
        else:
            assert finish_outcome == "lease_lost"
            assert recovered_count == 1
            assert run["status"] == "failed"
            assert run["error_code"] == "interrupted"
            assert terminal_events[0]["event_type"] == "tool_invocation_failed"
    finally:
        _join_or_terminate_processes(finisher, recoverer)
        finish_receiver.close()
        recovery_receiver.close()
