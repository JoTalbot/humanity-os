from datetime import UTC, datetime, timedelta

import pytest

from humanity_os.agent_runtime import AgentRunLeaseLost, AgentRuntimeStore


@pytest.mark.parametrize(
    ("completion_offset", "completion_succeeds"),
    [
        (timedelta(microseconds=-1), True),
        (timedelta(0), False),
        (timedelta(microseconds=1), False),
    ],
    ids=["just-before-expiry", "at-expiry", "just-after-expiry"],
)
def test_run_completion_respects_exclusive_lease_expiry_across_workers(
    tmp_path, completion_offset, completion_succeeds
):
    database = tmp_path / "completion-expiry-boundary.sqlite3"
    started_at = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)
    owner = AgentRuntimeStore(
        database, worker_id="worker-owner", lease_duration_seconds=30
    )
    observer = AgentRuntimeStore(
        database, worker_id="worker-observer", lease_duration_seconds=30
    )
    run_id = owner.start_run(
        "researcher", "documents.search", "a" * 64, now=started_at
    )
    expires_at = started_at + timedelta(seconds=30)
    completion_at = expires_at + completion_offset

    if completion_succeeds:
        owner.finish_run(run_id, result_digest="b" * 64, now=completion_at)
        run = observer.list_runs(now=completion_at)[0]
        assert run["status"] == "completed"
        assert run["finished_at"] == completion_at.isoformat()
        assert [event["event_type"] for event in observer.list_events(run_id)] == [
            "tool_invocation_started",
            "tool_invocation_completed",
        ]
        assert observer.recover_expired_runs(now=expires_at) == 0
        return

    with pytest.raises(AgentRunLeaseLost, match="lease"):
        owner.finish_run(run_id, result_digest="b" * 64, now=completion_at)

    assert observer.recover_expired_runs(now=completion_at) == 1
    recovered = observer.list_runs(now=completion_at)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    assert recovered["finished_at"] == completion_at.isoformat()
    assert observer.recover_expired_runs(now=completion_at) == 0
    assert [
        event["event_type"] for event in observer.list_events(run_id)
    ] == ["tool_invocation_started", "tool_invocation_failed"]
