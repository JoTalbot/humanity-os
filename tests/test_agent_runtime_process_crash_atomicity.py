from __future__ import annotations

import multiprocessing
import sqlite3
import time

import pytest

from humanity_os.agent_runtime import AgentRuntimeStore
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _invoke_proposal_and_pause_inside_transaction(database_path, inserted):
    app = create_app(database_path, allow_unauthenticated_local=True)
    runtime = app.state.agent_runtime
    runtime.store.lease_duration_seconds = 0.3
    runtime.store.heartbeat_interval_seconds = 0.1
    create_proposal = runtime.memory.create_proposal

    def insert_then_pause(*args, **kwargs):
        proposal = create_proposal(*args, **kwargs)
        inserted.put(proposal["id"])
        while True:
            time.sleep(1)

    runtime.memory.create_proposal = insert_then_pause
    runtime.invoke(
        "curator",
        "memory.propose",
        {
            "title": "Crash must roll back",
            "content": "An uncommitted proposal must not survive worker termination.",
            "rationale": "The process is killed while the lease transaction is open.",
        },
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )


def test_os_process_kill_rolls_back_agent_side_effect_transaction(tmp_path):
    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("process-kill transaction test requires a POSIX process model")

    database = tmp_path / "crashed-transaction.sqlite3"
    context = multiprocessing.get_context("fork")
    inserted = context.Queue()
    worker = context.Process(
        target=_invoke_proposal_and_pause_inside_transaction,
        args=(str(database), inserted),
    )
    worker.start()
    try:
        proposal_id = inserted.get(timeout=15)
        worker.kill()
        worker.join(timeout=10)
        assert worker.exitcode is not None
        assert worker.exitcode < 0

        # The worker was killed after inserting the proposal but before the
        # lease-fenced transaction could commit. A fresh store performs restart
        # recovery after the abandoned run's lease expires.
        time.sleep(0.4)
        observer = AgentRuntimeStore(database, lease_duration_seconds=0.3)
        run = observer.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
        assert run["status"] == "failed"
        assert run["error_code"] == "interrupted"

        with sqlite3.connect(database) as connection:
            proposal_count = connection.execute(
                "SELECT COUNT(*) FROM memory_proposals WHERE id = ?",
                (proposal_id,),
            ).fetchone()[0]
            memory_event_count = connection.execute(
                "SELECT COUNT(*) FROM memory_events WHERE proposal_id = ?",
                (proposal_id,),
            ).fetchone()[0]

        assert proposal_count == 0
        assert memory_event_count == 0
        assert [
            event["event_type"]
            for event in observer.list_events(
                run["id"], workspace_id=OWNER_WORKSPACE_ID
            )
        ] == ["tool_invocation_started", "tool_invocation_failed"]
    finally:
        if worker.is_alive():
            worker.kill()
        worker.join(timeout=10)
        inserted.close()
        inserted.join_thread()
