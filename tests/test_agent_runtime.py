from __future__ import annotations

import json
import multiprocessing
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from humanity_os.agent_runtime import AgentRunLeaseLost, AgentRuntimeStore
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def _recover_run_in_process(database_path, worker_id, recovery_at, barrier, results):
    store = AgentRuntimeStore(
        database_path, worker_id=worker_id, lease_duration_seconds=30
    )
    barrier.wait(timeout=10)
    results.put(store.recover_expired_runs(now=datetime.fromisoformat(recovery_at), workspace_id=OWNER_WORKSPACE_ID))


def _start_run_with_inherited_store(store, results):
    run_id = store.start_run(
        "researcher", "documents.search", "c" * 64, now=datetime.now(UTC),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    results.put((store.worker_id, run_id))


def _start_run_until_process_kill(database_path, results):
    store = AgentRuntimeStore(database_path, lease_duration_seconds=0.25)
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "d" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    results.put(run_id)
    while True:
        time.sleep(1)


def _client(tmp_path, authenticated=False):
    app = create_app(
        str(tmp_path / "workspace.sqlite3"),
        allow_unauthenticated_local=not authenticated,
    )
    return app, TestClient(app, client=("127.0.0.1", 50000))


def test_profiles_expose_only_declared_local_capabilities(tmp_path):
    app, client = _client(tmp_path)
    profiles = {item["id"]: item for item in client.get("/v1/agents").json()["items"]}
    assert set(profiles) == {"researcher", "curator"}
    researcher_tools = {
        item["name"] for item in client.get(
            "/v1/agents/tools", params={"agent_id": "researcher"}
        ).json()["items"]
    }
    curator_tools = {
        item["name"] for item in client.get(
            "/v1/agents/tools", params={"agent_id": "curator"}
        ).json()["items"]
    }
    assert "memory.propose" not in researcher_tools
    assert "memory.propose" in curator_tools
    assert "memory.approve" not in curator_tools
    assert client.get("/v1/agents/tools", params={"agent_id": "missing"}).status_code == 404
    assert app.state.agent_runtime is not None


def test_researcher_invokes_bounded_local_search_and_records_minimal_audit(tmp_path):
    app, client = _client(tmp_path)
    created = client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Local fact",
            "content": "The owner keeps source data local.",
            "visibility": "private",
        },
    ).json()
    response = client.post(
        "/v1/agents/researcher/invoke",
        json={"tool_name": "knowledge.search", "arguments": {"query": "source data"}},
    )
    assert response.status_code == 201
    run_id = response.json()["run_id"]
    assert response.json()["result"][0]["id"] == created["id"]
    run = app.state.agent_runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["status"] == "completed"
    assert run["input_digest"]
    assert run["result_digest"]
    with sqlite3.connect(tmp_path / "workspace.sqlite3") as connection:
        authorship = connection.execute(
            """SELECT actor_kind, actor_id FROM resource_authorship
               WHERE resource_type = 'agent_runs' AND resource_id = ?""",
            (run_id,),
        ).fetchone()
    assert authorship == ("system", None)
    events = app.state.agent_runtime.store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID)
    assert [event["event_type"] for event in events] == [
        "tool_invocation_started",
        "tool_invocation_completed",
    ]
    serialized_audit = json.dumps({"run": run, "events": events})
    assert "The owner keeps source data local." not in serialized_audit
    assert "source data" not in serialized_audit


def test_agent_runtime_denies_ungranted_tools_and_unknown_agents(tmp_path):
    _, client = _client(tmp_path)
    denied = client.post(
        "/v1/agents/researcher/invoke",
        json={
            "tool_name": "memory.propose",
            "arguments": {
                "title": "Forbidden",
                "content": "No implicit writes.",
                "rationale": "Policy test.",
            },
        },
    )
    assert denied.status_code == 403
    assert client.post(
        "/v1/agents/unknown/invoke",
        json={"tool_name": "documents.search", "arguments": {"query": "private"}},
    ).status_code == 404


def test_curator_can_create_pending_memory_but_never_approve_it(tmp_path):
    app, client = _client(tmp_path)
    result = client.post(
        "/v1/agents/curator/invoke",
        json={
            "tool_name": "memory.propose",
            "arguments": {
                "title": "Owner review required",
                "content": "This proposal is not durable memory.",
                "rationale": "The curator can only propose.",
            },
        },
    )
    assert result.status_code == 201
    proposal_id = result.json()["result"]["proposal_id"]
    assert result.json()["result"]["status"] == "pending_review"
    assert result.json()["result"]["requires_owner_approval"] is True
    assert client.get("/v1/memories").json()["items"] == []
    assert client.get(f"/v1/memory/proposals/{proposal_id}").json()["status"] == "pending_review"
    run = app.state.agent_runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["status"] == "completed"
    assert [event["event_type"] for event in app.state.agent_runtime.store.list_events(run["id"], workspace_id=OWNER_WORKSPACE_ID)] == [
        "tool_invocation_started",
        "tool_invocation_completed",
    ]
    assert "memory.approve" not in {
        item["name"] for item in client.get(
            "/v1/agents/tools", params={"agent_id": "curator"}
        ).json()["items"]
    }


def test_invalid_agent_tool_arguments_are_bounded_and_audited(tmp_path):
    app, client = _client(tmp_path)
    response = client.post(
        "/v1/agents/researcher/invoke",
        json={
            "tool_name": "documents.search",
            "arguments": {"query": "x", "unlisted": "must be rejected"},
        },
    )
    assert response.status_code == 422
    run = app.state.agent_runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["status"] == "failed"
    assert run["error_code"] == "ValidationError"
    too_large = client.post(
        "/v1/agents/researcher/invoke",
        json={"tool_name": "documents.search", "arguments": {"query": "x" * 21_000}},
    )
    assert too_large.status_code == 422


def test_agent_runtime_requires_authentication(tmp_path):
    _, client = _client(tmp_path, authenticated=True)
    assert client.get("/v1/agents").status_code == 401
    assert client.post(
        "/v1/agents/researcher/invoke",
        json={"tool_name": "documents.search", "arguments": {"query": "private"}},
    ).status_code == 401


def test_agent_events_are_append_only_and_live_runs_survive_second_worker_startup(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    started_at = datetime.now(UTC)
    owner = AgentRuntimeStore(database, worker_id="worker-a", lease_duration_seconds=30)
    run_id = owner.start_run(
        "researcher", "documents.search", "a" * 64, now=started_at,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    with sqlite3.connect(database) as connection, pytest.raises(
        sqlite3.IntegrityError, match="append-only"
    ):
        connection.execute(
            "UPDATE agent_events SET event_type = 'forged' WHERE run_id = ?",
            (run_id,),
        )

    observer = AgentRuntimeStore(database, worker_id="worker-b", lease_duration_seconds=30)
    run = observer.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["status"] == "running"
    assert run["worker_id"] == "worker-a"
    assert run["lease_expires_at"] == (started_at + timedelta(seconds=30)).isoformat()
    assert observer.recover_expired_runs(now=started_at + timedelta(seconds=29), workspace_id=OWNER_WORKSPACE_ID) == 0
    assert observer.list_runs(now=started_at + timedelta(seconds=31), workspace_id=OWNER_WORKSPACE_ID)[0]["status"] == "failed"
    assert observer.recover_expired_runs(now=started_at + timedelta(seconds=32), workspace_id=OWNER_WORKSPACE_ID) == 0
    with pytest.raises(RuntimeError, match="lease"):
        owner.finish_run(run_id, result_digest="b" * 64, now=started_at + timedelta(seconds=32), workspace_id=OWNER_WORKSPACE_ID)

    recovered = observer.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    assert [event["event_type"] for event in observer.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID)] == [
        "tool_invocation_started",
        "tool_invocation_failed",
    ]


def test_worker_identity_is_regenerated_after_process_fork(tmp_path, monkeypatch):
    store = AgentRuntimeStore(
        tmp_path / "workspace.sqlite3", worker_id="parent-worker", lease_duration_seconds=30
    )
    parent_pid = store._process_id

    monkeypatch.setattr("humanity_os.agent_runtime.os.getpid", lambda: parent_pid + 1)
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64, now=datetime.now(UTC),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    run = store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert store.worker_id != "parent-worker"
    assert run["worker_id"] == store.worker_id
    assert run["id"] == run_id


def test_expired_run_recovery_is_exactly_once_across_processes(tmp_path):
    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("fork-based SQLite concurrency test requires a POSIX process model")
    context = multiprocessing.get_context("fork")
    database = tmp_path / "workspace.sqlite3"
    owner = AgentRuntimeStore(
        database, worker_id="owner", lease_duration_seconds=30
    )
    started_at = datetime.now(UTC) + timedelta(seconds=60)
    run_id = owner.start_run(
        "researcher", "documents.search", "a" * 64, now=started_at,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    recovery_at = started_at + timedelta(seconds=31)
    barrier = context.Barrier(2)
    results = context.Queue()
    workers = [
        context.Process(
            target=_recover_run_in_process,
            args=(str(database), f"worker-{index}", recovery_at.isoformat(), barrier, results),
        )
        for index in range(2)
    ]

    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=15)
        assert worker.exitcode == 0

    recovered_counts = [results.get(timeout=2), results.get(timeout=2)]
    assert sum(recovered_counts) == 1
    assert owner.list_runs(now=recovery_at, workspace_id=OWNER_WORKSPACE_ID)[0]["status"] == "failed"
    assert len(owner.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID)) == 2


def test_forked_process_does_not_reuse_parent_worker_identity(tmp_path):
    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("fork identity test requires a POSIX process model")
    context = multiprocessing.get_context("fork")
    database = tmp_path / "workspace.sqlite3"
    parent = AgentRuntimeStore(
        database, worker_id="parent-worker", lease_duration_seconds=30
    )
    results = context.Queue()
    worker = context.Process(
        target=_start_run_with_inherited_store, args=(parent, results)
    )

    worker.start()
    worker.join(timeout=15)
    assert worker.exitcode == 0
    child_worker_id, run_id = results.get(timeout=2)

    assert child_worker_id != "parent-worker"
    assert parent.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["id"] == run_id
    assert parent.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["worker_id"] == child_worker_id
    with pytest.raises(RuntimeError, match="lease"):
        parent.finish_run(run_id, result_digest="d" * 64, workspace_id=OWNER_WORKSPACE_ID)


def test_agent_run_lease_can_be_renewed_before_expiry(tmp_path):
    started_at = datetime.now(UTC)
    store = AgentRuntimeStore(
        tmp_path / "workspace.sqlite3", worker_id="worker-a", lease_duration_seconds=30
    )
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64, now=started_at,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    store.renew_run_lease(run_id, now=started_at + timedelta(seconds=20), workspace_id=OWNER_WORKSPACE_ID)

    run = store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["lease_expires_at"] == (started_at + timedelta(seconds=50)).isoformat()
    assert store.recover_expired_runs(now=started_at + timedelta(seconds=31), workspace_id=OWNER_WORKSPACE_ID) == 0


def test_expired_run_is_recovered_exactly_once_by_concurrent_workers(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    now = datetime.now(UTC)
    worker_a = AgentRuntimeStore(database, worker_id="worker-a", lease_duration_seconds=30)
    worker_b = AgentRuntimeStore(database, worker_id="worker-b", lease_duration_seconds=30)
    run_id = worker_a.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=now - timedelta(seconds=60),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda store: store.recover_expired_runs(now=now, workspace_id=OWNER_WORKSPACE_ID),
                (worker_a, worker_b),
            )
        )

    assert sum(results) == 1
    assert worker_a.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["status"] == "failed"
    assert len(worker_a.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID)) == 2


def test_legacy_running_rows_without_lease_columns_are_migrated_and_recovered(tmp_path):
    database = tmp_path / "legacy.sqlite3"
    started_at = datetime.now(UTC).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE agent_runs (
                id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, tool_name TEXT NOT NULL,
                status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
                input_digest TEXT NOT NULL, result_digest TEXT, error_code TEXT
            )"""
        )
        connection.execute(
            """CREATE TABLE agent_events (
                id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
                event_type TEXT NOT NULL, occurred_at TEXT NOT NULL, details TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO agent_runs(
                id, agent_id, tool_name, status, started_at, input_digest
            ) VALUES ('legacy-run', 'researcher', 'documents.search', 'running', ?, ?)""",
            (started_at, "a" * 64),
        )
        connection.execute(
            """INSERT INTO agent_events(id, run_id, event_type, occurred_at, details)
            VALUES ('legacy-event', 'legacy-run', 'tool_invocation_started', ?, ?)""",
            (started_at, json.dumps({"agent_id": "researcher", "tool_name": "documents.search"})),
        )

    migrated = AgentRuntimeStore(database, worker_id="worker-new")
    run = migrated.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert "worker_id" in run
    assert "lease_expires_at" in run
    assert run["status"] == "failed"
    assert run["error_code"] == "interrupted"


def test_agent_runtime_cancellation_rolls_back_proposal_and_recovers_run(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime
    runtime.store.lease_duration_seconds = 0.3
    runtime.store.heartbeat_interval_seconds = 0.05
    original_create_proposal = runtime.memory.create_proposal
    proposal_ids = []

    def interrupt_after_proposal_insert(*args, **kwargs):
        proposal = original_create_proposal(*args, **kwargs)
        proposal_ids.append(proposal["id"])
        raise KeyboardInterrupt("simulated request cancellation")

    runtime.memory.create_proposal = interrupt_after_proposal_insert

    with pytest.raises(KeyboardInterrupt, match="simulated request cancellation"):
        runtime.invoke(
            "curator",
            "memory.propose",
            {
                "title": "Must roll back on cancellation",
                "content": "A cancellation must not leave a partial side effect.",
                "rationale": "The run is interrupted before its transaction commits.",
            },
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    assert len(proposal_ids) == 1
    with sqlite3.connect(database) as connection:
        persisted = connection.execute(
            "SELECT COUNT(*) FROM memory_proposals WHERE id = ?",
            (proposal_ids[0],),
        ).fetchone()[0]
    assert persisted == 0

    run = runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["status"] == "running"
    assert [event["event_type"] for event in runtime.store.list_events(
        run_id=run["id"], workspace_id=OWNER_WORKSPACE_ID
    )] == ["tool_invocation_started"]

    recovered = runtime.store.recover_expired_runs(
        workspace_id=OWNER_WORKSPACE_ID,
        now=datetime.now(UTC) + timedelta(minutes=1),
    )
    assert recovered == 1
    run = runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["status"] == "failed"
    assert run["error_code"] == "interrupted"
    assert [event["event_type"] for event in runtime.store.list_events(
        run_id=run["id"], workspace_id=OWNER_WORKSPACE_ID
    )] == ["tool_invocation_started", "tool_invocation_failed"]


def test_agent_runtime_recovers_after_os_process_is_killed(tmp_path):
    database = tmp_path / "killed-worker.sqlite3"
    context = multiprocessing.get_context("fork")
    results = context.Queue()
    worker = context.Process(
        target=_start_run_until_process_kill,
        args=(str(database), results),
    )
    worker.start()
    try:
        run_id = results.get(timeout=10)
        worker.kill()
        worker.join(timeout=10)
        assert worker.exitcode is not None
        assert worker.exitcode < 0

        # Let the lease expire, then use a fresh store to perform the same
        # scoped recovery that happens after an application restart.
        time.sleep(0.4)
        observer = AgentRuntimeStore(database, lease_duration_seconds=0.25)
        recovered = observer.list_runs(workspace_id=OWNER_WORKSPACE_ID)
        run = next(item for item in recovered if item["id"] == run_id)

        assert run["status"] == "failed"
        assert run["error_code"] == "interrupted"
        assert [
            event["event_type"]
            for event in observer.list_events(
                run_id=run_id, workspace_id=OWNER_WORKSPACE_ID
            )
        ] == ["tool_invocation_started", "tool_invocation_failed"]
    finally:
        if worker.is_alive():
            worker.kill()
        worker.join(timeout=10)
        results.close()
        results.join_thread()


def test_agent_runtime_heartbeat_preserves_a_tool_call_longer_than_its_lease(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime
    runtime.store.lease_duration_seconds = 0.3
    runtime.store.heartbeat_interval_seconds = 0.05
    entered = threading.Event()
    release = threading.Event()
    original_search = runtime.documents.search
    def blocked_search(query, limit=10, **kwargs):
        entered.set()
        if not release.wait(timeout=3):
            raise TimeoutError("test did not release the blocked tool")
        return original_search(query, limit=limit, **kwargs)

    runtime.documents.search = blocked_search

    with ThreadPoolExecutor(max_workers=1) as executor:
        invocation = executor.submit(
            runtime.invoke, "researcher", "documents.search", {"query": "local"},
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
        assert entered.wait(timeout=2)
        time.sleep(0.45)

        observer = AgentRuntimeStore(
            tmp_path / "workspace.sqlite3", worker_id="observer", lease_duration_seconds=30
        )
        assert observer.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["status"] == "running"
        release.set()
        result = invocation.result(timeout=3)

    assert result["run_id"] == observer.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["id"]
    assert observer.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["status"] == "completed"


def test_agent_run_events_are_included_in_portable_export(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    client.post(
        "/v1/knowledge",
        json={"kind": "observation", "title": "Portable", "content": "Agent history is portable."},
    )
    invocation = client.post(
        "/v1/agents/researcher/invoke",
        json={"tool_name": "knowledge.search", "arguments": {"query": "portable"}},
    )
    assert invocation.status_code == 201
    exported = KnowledgeStore(database).export_workspace()
    assert exported["schema_version"] == "1.5.0"
    assert len(exported["tables"]["agent_runs"]) == 1
    assert len(exported["tables"]["agent_events"]) == 2
    assert "worker_id" not in exported["tables"]["agent_runs"][0]
    assert "lease_expires_at" not in exported["tables"]["agent_runs"][0]

    export_path = tmp_path / "agents.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")
    target = tmp_path / "target.sqlite3"
    TestClient(
        create_app(str(target), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "safety.sqlite3")
    restored = AgentRuntimeStore(target)
    assert restored.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["id"] == invocation.json()["run_id"]
    assert len(restored.list_events(invocation.json()["run_id"], workspace_id=OWNER_WORKSPACE_ID)) == 2


def test_imported_running_agent_run_is_recovered_without_a_live_owner_lease(tmp_path):
    source = tmp_path / "source.sqlite3"
    source_store = AgentRuntimeStore(
        source, worker_id="source-worker", lease_duration_seconds=30
    )
    run_id = source_store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=datetime.now(UTC),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    export_path = tmp_path / "running-agent.json"
    export_path.write_text(
        json.dumps(KnowledgeStore(source).export_workspace()), encoding="utf-8"
    )

    target = tmp_path / "target.sqlite3"
    app = create_app(str(target), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "safety.sqlite3")

    response = client.get("/v1/agents/runs")
    imported = next(item for item in response.json()["items"] if item["id"] == run_id)
    assert imported["status"] == "failed"
    assert imported["error_code"] == "interrupted"
    assert [
        event["event_type"]
        for event in app.state.agent_runtime.store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID)
    ] == ["tool_invocation_started", "tool_invocation_failed"]


def test_agent_events_are_bounded_and_run_completion_is_single_use(tmp_path):
    store = AgentRuntimeStore(tmp_path / "agent-audit.sqlite3")
    run_id = store.start_run(
        "researcher", "knowledge.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    store.finish_run(run_id, result_digest="b" * 64, workspace_id=OWNER_WORKSPACE_ID)

    with pytest.raises(ValueError, match="already finished"):
        store.finish_run(run_id, result_digest="c" * 64, workspace_id=OWNER_WORKSPACE_ID)

    assert len(store.list_events(run_id=run_id, limit=1, workspace_id=OWNER_WORKSPACE_ID)) == 1
    assert len(store.list_events(run_id=run_id, limit=2, workspace_id=OWNER_WORKSPACE_ID)) == 2
    with pytest.raises(ValueError, match="event limit"):
        store.list_events(run_id=run_id, limit=101, workspace_id=OWNER_WORKSPACE_ID)



def test_agent_api_returns_conflict_when_run_lease_is_lost(tmp_path):
    app, client = _client(tmp_path)
    runtime = app.state.agent_runtime

    def lose_lease(*args, **kwargs):
        raise AgentRunLeaseLost("lease expired")

    runtime.store.finish_run = lose_lease
    response = client.post(
        "/v1/agents/researcher/invoke",
        json={"tool_name": "documents.search", "arguments": {"query": "local"}},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Agent run lease was lost; the result was not accepted"



def test_curator_memory_proposal_event_identifies_agent_actor(tmp_path):
    app, client = _client(tmp_path)
    response = client.post(
        "/v1/agents/curator/invoke",
        json={
            "tool_name": "memory.propose",
            "arguments": {
                "title": "Attributed proposal",
                "content": "The actor must be the curator.",
                "rationale": "Audit provenance regression.",
            },
        },
    )
    assert response.status_code == 201
    proposal_id = response.json()["result"]["proposal_id"]
    events = app.state.agent_runtime.memory.list_events(proposal_id=proposal_id, workspace_id=OWNER_WORKSPACE_ID)
    assert len(events) == 1
    assert events[0]["event_type"] == "proposal_created"
    assert events[0]["actor"] == "curator"


def test_curator_does_not_create_proposal_after_lease_expiry(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime
    runtime.store.lease_duration_seconds = 0.01
    runtime.store.heartbeat_interval_seconds = 60
    original_start_run = runtime.store.start_run

    def start_expired_run(
        agent_id, tool_name, input_digest, *, now=None, workspace_id, principal_id
    ):
        return original_start_run(
            agent_id,
            tool_name,
            input_digest,
            now=datetime.now(UTC) - timedelta(seconds=2),
            workspace_id=workspace_id,
            principal_id=principal_id,
        )

    runtime.store.start_run = start_expired_run

    with pytest.raises(AgentRunLeaseLost, match="lease"):
        runtime.invoke(
            "curator",
            "memory.propose",
            {
                "title": "Must not persist",
                "content": "Lease already expired.",
                "rationale": "Side-effect fencing regression.",
            },
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    assert runtime.memory.list_proposals() == []


def test_concurrent_worker_startup_serializes_legacy_lease_migration(tmp_path):
    database = tmp_path / "legacy-concurrent.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """CREATE TABLE agent_runs (
                id TEXT PRIMARY KEY, agent_id TEXT NOT NULL, tool_name TEXT NOT NULL,
                status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
                input_digest TEXT NOT NULL, result_digest TEXT, error_code TEXT
            )"""
        )
        connection.execute(
            """CREATE TABLE agent_events (
                id TEXT PRIMARY KEY, run_id TEXT NOT NULL,
                event_type TEXT NOT NULL, occurred_at TEXT NOT NULL, details TEXT NOT NULL
            )"""
        )

    barrier = threading.Barrier(2)

    def initialize(worker_id):
        barrier.wait(timeout=5)
        return AgentRuntimeStore(database, worker_id=worker_id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        stores = list(executor.map(initialize, ("worker-a", "worker-b")))

    with sqlite3.connect(database) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(agent_runs)")
        }
    assert {"worker_id", "lease_expires_at"} <= columns
    assert all(store.list_runs(workspace_id=OWNER_WORKSPACE_ID) == [] for store in stores)



def test_curator_proposal_and_run_completion_roll_back_together_on_lease_loss(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime

    def lose_lease_before_terminal_commit(*args, **kwargs):
        raise AgentRunLeaseLost("lease expired before terminal commit")

    runtime.store.finish_run = lose_lease_before_terminal_commit

    with pytest.raises(AgentRunLeaseLost, match="lease"):
        runtime.invoke(
            "curator",
            "memory.propose",
            {
                "title": "Atomic proposal",
                "content": "This must roll back with the run.",
                "rationale": "Verify one-transaction side-effect fencing.",
            },
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    assert runtime.memory.list_proposals() == []
    run = runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["status"] == "running"
    assert [event["event_type"] for event in runtime.store.list_events(run["id"], workspace_id=OWNER_WORKSPACE_ID)] == [
        "tool_invocation_started"
    ]

    recovered_at = datetime.now(UTC) + timedelta(seconds=120)
    assert runtime.store.recover_expired_runs(now=recovered_at, workspace_id=OWNER_WORKSPACE_ID) == 1
    recovered = runtime.store.list_runs(now=recovered_at, workspace_id=OWNER_WORKSPACE_ID)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    assert [event["event_type"] for event in runtime.store.list_events(run["id"], workspace_id=OWNER_WORKSPACE_ID)] == [
        "tool_invocation_started",
        "tool_invocation_failed",
    ]


def test_expired_worker_cannot_renew_lease_or_resurrect_run(tmp_path):
    database = tmp_path / "expired-lease.sqlite3"
    started_at = datetime.now(UTC)
    owner = AgentRuntimeStore(
        database, worker_id="worker-owner", lease_duration_seconds=30
    )
    observer = AgentRuntimeStore(
        database, worker_id="worker-observer", lease_duration_seconds=30
    )
    run_id = owner.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=started_at,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    expired_at = started_at + timedelta(seconds=31)

    with pytest.raises(AgentRunLeaseLost, match="lease"):
        owner.renew_run_lease(run_id, now=expired_at, workspace_id=OWNER_WORKSPACE_ID)

    assert observer.recover_expired_runs(now=expired_at, workspace_id=OWNER_WORKSPACE_ID) == 1
    recovered = observer.list_runs(now=expired_at, workspace_id=OWNER_WORKSPACE_ID)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    with pytest.raises(AgentRunLeaseLost, match="lease"):
        owner.renew_run_lease(run_id, now=expired_at + timedelta(seconds=1), workspace_id=OWNER_WORKSPACE_ID)
    assert len(observer.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID)) == 2


@pytest.mark.parametrize("lease_duration", [0, -1, float("nan"), float("inf"), -float("inf"), True])
def test_agent_runtime_rejects_non_finite_or_non_positive_lease_duration(
    tmp_path, lease_duration
):
    with pytest.raises(ValueError, match="finite positive"):
        AgentRuntimeStore(
            tmp_path / "invalid-lease.sqlite3",
            lease_duration_seconds=lease_duration,
        )



def test_agent_document_tools_always_pass_selected_workspace(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(tmp_path / "workspace.sqlite3") as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:member', 'human', 'Test member', 'active', ?)""",
            (now,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES ('workspace:isolated', 'isolated', 'Isolated', 'shared',
                         'workspace', ?, ?)""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:member', 'workspace:isolated',
                         'principal:member', 'editor', 'active', ?)""",
            (now,),
        )
    observed = {}

    def search(query, limit=10, *, workspace_id=None):
        observed["search"] = workspace_id
        return []

    def prepare_context(
        query, *, passage_limit=5, max_context_chars=4_000, workspace_id=None
    ):
        observed["context"] = workspace_id
        return {"passages": []}

    runtime.documents.search = search
    runtime.documents.prepare_context = prepare_context

    runtime.invoke(
        "researcher",
        "documents.search",
        {"query": "workspace"},
        workspace_id="workspace:isolated",
        principal_id="principal:member",
    )
    runtime.invoke(
        "researcher",
        "documents.context",
        {"query": "workspace"},
        workspace_id="workspace:isolated",
        principal_id="principal:member",
    )

    assert observed == {
        "search": "workspace:isolated",
        "context": "workspace:isolated",
    }



def test_agent_runtime_workspace_scope_guards_and_recovery(tmp_path):
    store = AgentRuntimeStore(tmp_path / "workspace.sqlite3", lease_duration_seconds=1)
    started = datetime(2026, 1, 1, tzinfo=UTC)
    owner = store.start_run("researcher", "documents.search", "a" * 64,
        now=started, workspace_id="workspace:owner", principal_id=None)
    member = store.start_run("researcher", "documents.search", "b" * 64,
        now=started, workspace_id="workspace:member", principal_id=None)
    store.list_runs(now=started + timedelta(seconds=2), workspace_id="workspace:owner")
    with store._connect() as connection:
        statuses = {row["id"]: row["status"] for row in connection.execute(
            "SELECT id, status FROM agent_runs").fetchall()}
    assert statuses[owner] == "failed"
    assert statuses[member] == "running"


def test_agent_recovery_explicit_null_scope_is_noop(tmp_path, monkeypatch):
    store = AgentRuntimeStore(tmp_path / "null-scope.sqlite3")
    def unexpected():
        raise AssertionError("null scope must not touch SQLite")
    monkeypatch.setattr(store, "_connect", unexpected)
    assert store.recover_expired_runs(workspace_id=None) == 0


def test_agent_run_lease_operations_require_matching_workspace(tmp_path):
    store = AgentRuntimeStore(tmp_path / "lease-scope.sqlite3")
    run_id = store.start_run("researcher", "documents.search", "a" * 64,
        workspace_id="workspace:actual", principal_id=None)
    with pytest.raises(AgentRunLeaseLost):
        store.renew_run_lease(run_id, workspace_id="workspace:other")
    with pytest.raises(AgentRunLeaseLost):
        store.finish_run(run_id, workspace_id="workspace:other")
    with (
        pytest.raises(AgentRunLeaseLost),
        store.owned_lease_transaction(run_id, workspace_id="workspace:other"),
    ):
        pytest.fail("mismatched workspace must not acquire lease")
    store.finish_run(run_id, workspace_id="workspace:actual")


def test_agent_run_and_event_listing_reject_null_workspace_before_database_access(
    tmp_path, monkeypatch
):
    store = AgentRuntimeStore(tmp_path / "listing-scope.sqlite3")

    def unexpected(*args, **kwargs):
        raise AssertionError("null workspace must be rejected before database access")

    monkeypatch.setattr(store, "_connect", unexpected)
    with pytest.raises(ValueError, match="workspace"):
        store.list_runs(workspace_id=None)
    with pytest.raises(ValueError, match="workspace"):
        store.list_events(workspace_id=None)



def test_agent_runtime_invoke_requires_explicit_workspace_before_starting_run(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime

    with pytest.raises(TypeError, match="workspace_id"):
        runtime.invoke("researcher", "documents.search", {"query": "local"})

    assert runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID) == []



def test_agent_runtime_store_requires_explicit_workspace_for_scoped_operations(tmp_path):
    store = AgentRuntimeStore(tmp_path / "explicit-scope.sqlite3")
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    with pytest.raises(TypeError, match="workspace_id"):
        store.start_run("researcher", "documents.search", "b" * 64)
    with pytest.raises(TypeError, match="workspace_id"):
        store.renew_run_lease(run_id)
    with pytest.raises(TypeError, match="workspace_id"):
        store.finish_run(run_id)
    with pytest.raises(TypeError, match="workspace_id"):
        store.recover_expired_runs()
    with pytest.raises(TypeError, match="workspace_id"):
        store.list_runs()
    with pytest.raises(TypeError, match="workspace_id"):
        store.list_events(run_id)
    with (
        pytest.raises(TypeError, match="workspace_id"),
        store.owned_lease_transaction(run_id),
    ):
        pass


def test_agent_runtime_invoke_requires_explicit_principal_before_starting_run(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime

    with pytest.raises(TypeError, match="principal_id"):
        runtime.invoke(
            "researcher",
            "documents.search",
            {"query": "local"},
            workspace_id=OWNER_WORKSPACE_ID,
        )

    assert runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID) == []


def test_agent_runtime_store_requires_explicit_principal_and_rejects_blank_values(
    tmp_path, monkeypatch
):
    store = AgentRuntimeStore(tmp_path / "explicit-principal.sqlite3")

    def unexpected_recovery(*args, **kwargs):
        raise AssertionError("principal validation must happen before recovery")

    monkeypatch.setattr(store, "recover_expired_runs", unexpected_recovery)
    with pytest.raises(TypeError, match="principal_id"):
        store.start_run(
            "researcher",
            "documents.search",
            "a" * 64,
            workspace_id=OWNER_WORKSPACE_ID,
        )

    for invalid_principal in ("", "   ", 123):
        with pytest.raises(ValueError, match="principal"):
            store.start_run(
                "researcher",
                "documents.search",
                "b" * 64,
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=invalid_principal,
            )


def test_agent_run_and_event_api_reads_are_isolated_by_workspace(tmp_path):
    app, client = _client(tmp_path)
    store = app.state.agent_runtime.store
    owner_run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(tmp_path / "workspace.sqlite3") as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES ('workspace:foreign', 'foreign', 'Foreign workspace', 'shared',
                         'workspace', ?, ?)""",
            (OWNER_PRINCIPAL_ID, now),
        )

    foreign_run_id = store.start_run(
        "researcher",
        "documents.search",
        "b" * 64,
        workspace_id="workspace:foreign",
        principal_id=OWNER_PRINCIPAL_ID,
    )

    owner_runs_response = client.get("/v1/agents/runs")
    assert owner_runs_response.status_code == 200
    owner_runs = owner_runs_response.json()["items"]
    assert [run["id"] for run in owner_runs] == [owner_run_id]
    assert foreign_run_id not in {run["id"] for run in owner_runs}

    foreign_events = store.list_events(
        foreign_run_id, workspace_id="workspace:foreign"
    )
    assert foreign_events
    response = client.get(
        "/v1/agents/events", params={"run_id": foreign_run_id}
    )
    assert response.status_code == 200
    assert response.json()["items"] == []

    owner_events = client.get(
        "/v1/agents/events", params={"run_id": owner_run_id}
    )
    assert owner_events.status_code == 200
    assert [event["run_id"] for event in owner_events.json()["items"]] == [
        owner_run_id
    ]


def test_start_run_rejects_explicit_null_workspace_before_side_effects(tmp_path, monkeypatch):
    store = AgentRuntimeStore(tmp_path / "workspace.sqlite3")

    def unexpected_side_effect(*args, **kwargs):
        raise AssertionError("workspace validation must happen before recovery or SQLite")

    monkeypatch.setattr(store, "recover_expired_runs", unexpected_side_effect)
    monkeypatch.setattr(store, "_connect", unexpected_side_effect)

    with pytest.raises(ValueError, match="workspace"):
        store.start_run(
            "researcher",
            "documents.search",
            "a" * 64,
            workspace_id=None,
            principal_id=OWNER_PRINCIPAL_ID,
        )



@pytest.mark.parametrize("invalid_workspace", ["", "   ", "\t", 123])
def test_agent_runtime_rejects_blank_or_non_string_workspace_before_side_effects(
    tmp_path, monkeypatch, invalid_workspace
):
    store = AgentRuntimeStore(tmp_path / "invalid-workspace.sqlite3")

    def unexpected_side_effect(*args, **kwargs):
        raise AssertionError("invalid workspace must be rejected before recovery or SQLite")

    monkeypatch.setattr(store, "recover_expired_runs", unexpected_side_effect)
    monkeypatch.setattr(store, "_connect", unexpected_side_effect)

    with pytest.raises(ValueError, match="workspace"):
        store.start_run(
            "researcher",
            "documents.search",
            "a" * 64,
            workspace_id=invalid_workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        )


@pytest.mark.parametrize("invalid_workspace", ["", "   ", "\t", 123])
def test_agent_recovery_rejects_blank_or_non_string_workspace_before_sqlite(
    tmp_path, monkeypatch, invalid_workspace
):
    store = AgentRuntimeStore(tmp_path / "invalid-recovery-workspace.sqlite3")

    def unexpected_database_access(*args, **kwargs):
        raise AssertionError("invalid workspace must be rejected before SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)

    with pytest.raises(ValueError, match="workspace"):
        store.recover_expired_runs(workspace_id=invalid_workspace)


@pytest.mark.parametrize(
    "invalid_worker_id",
    ["", "   ", "\\t", " worker-a", "worker-a ", 123, True],
)
def test_agent_runtime_rejects_noncanonical_worker_identity_before_sqlite(
    tmp_path, invalid_worker_id
):
    database = tmp_path / "invalid-worker.sqlite3"

    with pytest.raises(ValueError, match="worker identity"):
        AgentRuntimeStore(database, worker_id=invalid_worker_id)

    assert not database.exists()


def test_agent_runtime_generates_worker_identity_when_not_supplied(tmp_path):
    store = AgentRuntimeStore(tmp_path / "generated-worker.sqlite3")

    assert isinstance(store.worker_id, str)
    assert store.worker_id
    assert store.worker_id == store.worker_id.strip()
