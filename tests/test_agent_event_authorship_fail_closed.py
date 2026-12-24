from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _drop_authorship_registry(database):
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")


def _snapshot(database):
    with sqlite3.connect(database) as connection:
        runs = connection.execute(
            "SELECT id, status, finished_at, result_digest, error_code "
            "FROM agent_runs ORDER BY id"
        ).fetchall()
        events = connection.execute(
            "SELECT id, run_id, event_type, occurred_at, details "
            "FROM agent_events ORDER BY id"
        ).fetchall()
    return runs, events


def test_start_run_fails_closed_without_current_schema_authorship_registry(tmp_path):
    database = tmp_path / "missing-agent-event-registry-start.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    _drop_authorship_registry(database)
    before = _snapshot(database)

    with pytest.raises(PermissionError, match="authorship registry"):
        store.start_run(
            "researcher",
            "documents.search",
            "a" * 64,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    assert _snapshot(database) == before


def test_finish_run_rolls_back_when_current_schema_authorship_registry_is_missing(tmp_path):
    database = tmp_path / "missing-agent-event-registry-finish.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "b" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    _drop_authorship_registry(database)
    before = _snapshot(database)

    with pytest.raises(PermissionError, match="authorship registry"):
        store.finish_run(run_id, result_digest="c" * 64)

    assert _snapshot(database) == before


def test_expired_run_recovery_rolls_back_when_current_schema_authorship_registry_is_missing(tmp_path):
    database = tmp_path / "missing-agent-event-registry-recovery.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    now = datetime.now(UTC)
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "d" * 64,
        now=now - timedelta(seconds=120),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    _drop_authorship_registry(database)
    before = _snapshot(database)

    with pytest.raises(PermissionError, match="authorship registry"):
        store.recover_expired_runs(now=now, workspace_id=OWNER_WORKSPACE_ID)

    assert _snapshot(database) == before
    assert _snapshot(database)[0][0][0] == run_id
