from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

from humanity_os.agent_runtime import AgentRunLeaseLost, AgentRuntimeStore
from humanity_os.app import create_app
from humanity_os.store import KnowledgeStore


def test_sqlite_restore_preserves_agent_lease_until_expiry_then_recovers(tmp_path):
    source_path = tmp_path / "source.sqlite3"
    source_app = create_app(str(source_path), allow_unauthenticated_local=True)
    source_runtime = source_app.state.agent_runtime.store
    # Keep the lease live relative to the real clock used by app startup recovery.
    # A fixed historical timestamp would be expired before the restore is exercised.
    started_at = datetime.now(UTC) + timedelta(minutes=5)
    run_id = source_runtime.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=started_at,
    )
    source_worker_id = source_runtime.worker_id
    backup_path = tmp_path / "source-backup.sqlite3"
    KnowledgeStore(source_path).backup(backup_path)

    target_path = tmp_path / "restored.sqlite3"
    create_app(str(target_path), allow_unauthenticated_local=True)
    safety_path = tmp_path / "pre-restore-safety.sqlite3"
    KnowledgeStore(target_path).restore(backup_path, safety_path)

    # A database backup preserves the operational lease, unlike portable import.
    # A newly started process must not steal the still-live source worker lease.
    restored_runtime = AgentRuntimeStore(
        target_path, worker_id="restored-worker", lease_duration_seconds=30
    )
    with sqlite3.connect(target_path) as connection:
        restored_row = connection.execute(
            "SELECT status, worker_id, lease_expires_at FROM agent_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
    assert restored_row == (
        "running",
        source_worker_id,
        (started_at + timedelta(seconds=30)).isoformat(),
    )
    assert restored_runtime.recover_expired_runs(
        now=started_at + timedelta(seconds=29)
    ) == 0
    try:
        restored_runtime.finish_run(
            run_id,
            result_digest="b" * 64,
            now=started_at + timedelta(seconds=29),
        )
    except AgentRunLeaseLost:
        pass
    else:
        raise AssertionError("A new worker must not take over an unexpired restored lease")

    assert restored_runtime.recover_expired_runs(
        now=started_at + timedelta(seconds=31)
    ) == 1
    recovered = next(
        run for run in restored_runtime.list_runs() if run["id"] == run_id
    )
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    assert [
        event["event_type"] for event in restored_runtime.list_events(run_id)
    ] == ["tool_invocation_started", "tool_invocation_failed"]
    assert KnowledgeStore.verify_backup(safety_path) == 0
