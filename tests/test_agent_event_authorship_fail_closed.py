import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from humanity_os.app import create_app


def test_agent_run_and_event_writes_fail_closed_without_authorship_registry(tmp_path):
    database = tmp_path / "agent-event-authorship.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    live_run_id = store.start_run("researcher", "documents.search", "a" * 64)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    with pytest.raises(PermissionError, match="authorship registry is unavailable"):
        store.start_run("researcher", "documents.search", "b" * 64)

    with pytest.raises(PermissionError, match="authorship registry is unavailable"):
        store.finish_run(live_run_id, result_digest="c" * 64)

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE agent_runs SET lease_expires_at = ? WHERE id = ?",
            ((datetime.now(UTC) - timedelta(minutes=1)).isoformat(), live_run_id),
        )
        before_runs = connection.execute(
            "SELECT id, status, finished_at, error_code FROM agent_runs ORDER BY id"
        ).fetchall()
        before_events = connection.execute(
            "SELECT id, run_id, event_type, occurred_at, details, workspace_id "
            "FROM agent_events ORDER BY id"
        ).fetchall()

    with pytest.raises(PermissionError, match="authorship registry is unavailable"):
        store.recover_expired_runs(now=datetime.now(UTC))

    with sqlite3.connect(database) as connection:
        after_runs = connection.execute(
            "SELECT id, status, finished_at, error_code FROM agent_runs ORDER BY id"
        ).fetchall()
        after_events = connection.execute(
            "SELECT id, run_id, event_type, occurred_at, details, workspace_id "
            "FROM agent_events ORDER BY id"
        ).fetchall()

    assert after_runs == before_runs
    assert after_events == before_events
    assert after_runs == [(live_run_id, "running", None, None)]
