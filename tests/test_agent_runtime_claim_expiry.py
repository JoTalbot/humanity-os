from datetime import UTC, datetime, timedelta

from humanity_os.agent_runtime import AgentRuntimeStore


def test_run_completion_accepts_lease_immediately_before_expiry(tmp_path):
    started_at = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    store = AgentRuntimeStore(
        tmp_path / "finish-before-expiry.sqlite3",
        worker_id="worker-owner",
        lease_duration_seconds=30,
    )
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64, now=started_at
    )
    expires_at = started_at + timedelta(seconds=30)
    completion_at = expires_at - timedelta(microseconds=1)

    store.finish_run(
        run_id,
        result_digest="b" * 64,
        now=completion_at,
    )

    run = store.list_runs(now=completion_at)[0]
    assert run["id"] == run_id
    assert run["status"] == "completed"
    assert run["finished_at"] == completion_at.isoformat()
    assert run["result_digest"] == "b" * 64
    assert [event["event_type"] for event in store.list_events(run_id)] == [
        "tool_invocation_started",
        "tool_invocation_completed",
    ]
