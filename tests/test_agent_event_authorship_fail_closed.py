import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from humanity_os.app import create_app


def _agent_history(database):
    with sqlite3.connect(database) as connection:
        runs = connection.execute(
            "SELECT * FROM agent_runs ORDER BY id"
        ).fetchall()
        events = connection.execute(
            "SELECT * FROM agent_events ORDER BY id"
        ).fetchall()
    return runs, events


def test_agent_run_and_event_writes_fail_closed_without_authorship_registry(tmp_path):
    database = tmp_path / "agent-event-authorship.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    live_run_id = store.start_run("researcher", "documents.search", "a" * 64)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    # start_run inserts a run before appending its start event. A rejected
    # event append must roll back that newly inserted run as well.
    before_start = _agent_history(database)
    with pytest.raises(PermissionError, match="authorship registry is unavailable"):
        store.start_run("researcher", "documents.search", "b" * 64)
    assert _agent_history(database) == before_start

    # finish_run updates the run before appending its terminal event. The
    # failed append must roll back status, timestamps, digests, and event rows.
    before_finish = _agent_history(database)
    with pytest.raises(PermissionError, match="authorship registry is unavailable"):
        store.finish_run(live_run_id, result_digest="c" * 64)
    assert _agent_history(database) == before_finish

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE agent_runs SET lease_expires_at = ? WHERE id = ?",
            ((datetime.now(UTC) - timedelta(minutes=1)).isoformat(), live_run_id),
        )

    # Recovery updates the expired run before appending its failure event.
    before_recovery = _agent_history(database)
    with pytest.raises(PermissionError, match="authorship registry is unavailable"):
        store.recover_expired_runs(now=datetime.now(UTC))
    assert _agent_history(database) == before_recovery
    assert before_recovery[0][0][0] == live_run_id
    assert before_recovery[0][0][3] == "running"
