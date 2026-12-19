from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from humanity_os.agent_runtime import AgentQuotaExceeded, AgentRuntimeStore
from humanity_os.app import create_app
from humanity_os.schema import OWNER_WORKSPACE_ID


def test_agent_daily_quota_counts_failed_invocations(tmp_path):
    store = AgentRuntimeStore(
        tmp_path / "failed-daily-quota.sqlite3",
        max_runs_per_workspace_per_utc_day=1,
    )
    started = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
        now=started,
    )
    store.finish_run(
        run_id,
        error_code="PermissionError",
        workspace_id=OWNER_WORKSPACE_ID,
        now=started + timedelta(seconds=1),
    )

    with pytest.raises(AgentQuotaExceeded, match="daily agent invocation limit"):
        store.start_run(
            "researcher",
            "documents.search",
            "b" * 64,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=None,
            now=started + timedelta(seconds=2),
        )


def test_agent_daily_quota_is_workspace_local(tmp_path):
    store = AgentRuntimeStore(
        tmp_path / "workspace-daily-quota.sqlite3",
        max_runs_per_workspace_per_utc_day=1,
    )
    started = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=None, now=started,
    )
    other_run = store.start_run(
        "researcher", "documents.search", "b" * 64,
        workspace_id="workspace:daily-quota-isolation",
        principal_id=None,
        now=started + timedelta(seconds=1),
    )
    assert other_run


def test_agent_daily_quota_resets_at_utc_midnight(tmp_path):
    store = AgentRuntimeStore(
        tmp_path / "utc-daily-quota.sqlite3",
        max_runs_per_workspace_per_utc_day=1,
    )
    before_midnight = datetime(2026, 12, 19, 23, 59, 59, tzinfo=UTC)
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
        now=before_midnight,
    )
    store.finish_run(
        run_id,
        result_digest="d" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        now=before_midnight + timedelta(milliseconds=500),
    )

    next_day_run = store.start_run(
        "researcher", "documents.search", "b" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
        now=datetime(2026, 12, 20, 0, 0, 1, tzinfo=UTC),
    )
    assert next_day_run


def test_expired_run_is_recovered_before_concurrency_quota_is_counted(tmp_path):
    store = AgentRuntimeStore(
        tmp_path / "expired-concurrency-quota.sqlite3",
        lease_duration_seconds=10,
        max_active_runs_per_workspace=1,
    )
    started = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    expired_run = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=None, now=started,
    )

    replacement_run = store.start_run(
        "researcher", "documents.search", "b" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
        now=started + timedelta(seconds=11),
    )

    runs = {
        run["id"]: run
        for run in store.list_runs(
            workspace_id=OWNER_WORKSPACE_ID,
            now=started + timedelta(seconds=12),
        )
    }
    assert runs[expired_run]["status"] == "failed"
    assert runs[expired_run]["error_code"] == "interrupted"
    assert runs[replacement_run]["status"] == "running"


@pytest.mark.parametrize("invalid", [0, -1, True, 1.5, "100", None])
def test_agent_daily_quota_rejects_invalid_configuration(tmp_path, invalid):
    with pytest.raises(ValueError, match="positive integer"):
        AgentRuntimeStore(
            tmp_path / f"invalid-daily-quota-{invalid!s}.sqlite3",
            max_runs_per_workspace_per_utc_day=invalid,
        )


def test_agent_daily_quota_serializes_competing_workers(tmp_path):
    store = AgentRuntimeStore(
        tmp_path / "concurrent-daily-quota.sqlite3",
        max_active_runs_per_workspace=4,
        max_runs_per_workspace_per_utc_day=1,
    )
    barrier = threading.Barrier(2)
    started = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)

    def start(index):
        barrier.wait(timeout=10)
        try:
            return store.start_run(
                "researcher",
                "documents.search",
                str(index) * 64,
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=None,
                now=started,
            )
        except AgentQuotaExceeded:
            return "limited"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(start, (1, 2)))

    assert sum(outcome != "limited" for outcome in outcomes) == 1
    assert outcomes.count("limited") == 1
    runs = store.list_runs(workspace_id=OWNER_WORKSPACE_ID, now=started)
    assert len(runs) == 1
    assert runs[0]["status"] == "running"



def test_agent_quota_configuration_flows_through_application_arguments(tmp_path, monkeypatch):
    monkeypatch.setenv("HUMANITY_OS_AGENT_MAX_ACTIVE_RUNS_PER_WORKSPACE", "9")
    monkeypatch.setenv("HUMANITY_OS_AGENT_MAX_RUNS_PER_WORKSPACE_PER_UTC_DAY", "900")
    app = create_app(
        str(tmp_path / "explicit-agent-quotas.sqlite3"),
        allow_unauthenticated_local=True,
        agent_max_active_runs_per_workspace=2,
        agent_max_runs_per_workspace_per_utc_day=20,
    )

    assert app.state.agent_runtime.store.max_active_runs_per_workspace == 2
    assert app.state.agent_runtime.store.max_runs_per_workspace_per_utc_day == 20


def test_agent_quota_configuration_reads_application_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("HUMANITY_OS_AGENT_MAX_ACTIVE_RUNS_PER_WORKSPACE", "3")
    monkeypatch.setenv("HUMANITY_OS_AGENT_MAX_RUNS_PER_WORKSPACE_PER_UTC_DAY", "75")
    app = create_app(
        str(tmp_path / "environment-agent-quotas.sqlite3"),
        allow_unauthenticated_local=True,
    )

    assert app.state.agent_runtime.store.max_active_runs_per_workspace == 3
    assert app.state.agent_runtime.store.max_runs_per_workspace_per_utc_day == 75


@pytest.mark.parametrize(
    "env_name",
    [
        "HUMANITY_OS_AGENT_MAX_ACTIVE_RUNS_PER_WORKSPACE",
        "HUMANITY_OS_AGENT_MAX_RUNS_PER_WORKSPACE_PER_UTC_DAY",
    ],
)
@pytest.mark.parametrize("invalid", ["0", "-1", "not-an-integer"])
def test_agent_quota_environment_rejects_invalid_values(
    tmp_path, monkeypatch, env_name, invalid
):
    monkeypatch.setenv(env_name, invalid)

    with pytest.raises(ValueError, match=env_name):
        create_app(
            str(tmp_path / f"invalid-agent-quota-{env_name}-{invalid}.sqlite3"),
            allow_unauthenticated_local=True,
        )



@pytest.mark.parametrize(
    "argument",
    [
        "agent_max_active_runs_per_workspace",
        "agent_max_runs_per_workspace_per_utc_day",
    ],
)
@pytest.mark.parametrize("invalid", [0, -1, True, 1.5, "10"])
def test_agent_quota_application_arguments_reject_invalid_values_before_database_init(
    tmp_path, argument, invalid
):
    database_path = tmp_path / f"invalid-explicit-quota-{argument}.sqlite3"

    with pytest.raises(ValueError, match="positive integer"):
        create_app(
            str(database_path),
            allow_unauthenticated_local=True,
            **{argument: invalid},
        )

    assert not database_path.exists()
