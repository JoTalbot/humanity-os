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

from humanity_os.agent_runtime import (
    AgentQuotaExceeded,
    AgentRunLeaseLost,
    AgentRuntimeStore,
)
from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def _recover_run_in_process(database_path, worker_id, recovery_at, barrier, results):
    store = AgentRuntimeStore(
        database_path, worker_id=worker_id, lease_duration_seconds=30
    )
    barrier.wait(timeout=10)
    results.put(store.recover_expired_runs(workspace_id=OWNER_WORKSPACE_ID, now=datetime.fromisoformat(recovery_at)))


def _start_run_with_inherited_store(store, results):
    run_id = store.start_run(
        "researcher", "documents.search", "c" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        now=datetime.now(UTC),
        principal_id=OWNER_PRINCIPAL_ID,
    )
    results.put((store.worker_id, run_id))


def _client(tmp_path, authenticated=False):
    token = None if authenticated else "test-owner-token-" + ("x" * 32)
    app = create_app(
        str(tmp_path / "workspace.sqlite3"),
        api_token=token,
        allow_unauthenticated_local=not authenticated,
    )
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return app, TestClient(
        app, client=("127.0.0.1", 50000), headers=headers
    )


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
    events = app.state.agent_runtime.store.list_events(run_id=run_id, workspace_id=OWNER_WORKSPACE_ID)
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
            "idempotency_key": "proposal-owner-review",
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
    assert [event["event_type"] for event in app.state.agent_runtime.store.list_events(run_id=run["id"], workspace_id=OWNER_WORKSPACE_ID)] == [
        "tool_invocation_started",
        "tool_invocation_completed",
    ]
    assert "memory.approve" not in {
        item["name"] for item in client.get(
            "/v1/agents/tools", params={"agent_id": "curator"}
        ).json()["items"]
    }


def test_curator_proposal_retry_returns_original_receipt_without_duplicate(tmp_path):
    app, client = _client(tmp_path)
    payload = {
        "tool_name": "memory.propose",
        "idempotency_key": "stable-proposal-key",
        "arguments": {
            "title": "Exactly once proposal",
            "content": "Retry must return the same proposal.",
            "rationale": "The client may lose the first response.",
        },
    }
    first = client.post("/v1/agents/curator/invoke", json=payload)
    second = client.post("/v1/agents/curator/invoke", json=payload)

    assert first.status_code == second.status_code == 201
    assert second.json() == first.json()
    assert len(app.state.memory_store.list_proposals()) == 1
    runs = app.state.agent_runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)
    assert len(runs) == 2
    assert all(run["status"] == "completed" for run in runs)


def test_curator_proposal_concurrent_retry_returns_original_receipt(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime
    payload = {
        "title": "Concurrent exactly once proposal",
        "content": "Two simultaneous retries must create one proposal.",
        "rationale": "A client can retry while the first request is still running.",
    }
    barrier = threading.Barrier(2)

    def invoke():
        barrier.wait(timeout=10)
        return runtime.invoke(
            "curator",
            "memory.propose",
            payload,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
            authorization_check=lambda: None,
            idempotency_key="concurrent-stable-key",
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = list(executor.map(lambda _: invoke(), range(2)))

    assert first == second
    assert len(app.state.memory_store.list_proposals()) == 1
    runs = runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)
    assert len(runs) == 2
    assert all(run["status"] == "completed" for run in runs)


def test_curator_proposal_idempotency_key_rejects_changed_arguments(tmp_path):
    _, client = _client(tmp_path)
    first_payload = {
        "tool_name": "memory.propose",
        "idempotency_key": "reused-key",
        "arguments": {
            "title": "Original",
            "content": "Original content.",
            "rationale": "Original request.",
        },
    }
    assert client.post("/v1/agents/curator/invoke", json=first_payload).status_code == 201
    changed_payload = {
        **first_payload,
        "arguments": {
            "title": "Changed",
            "content": "Different content.",
            "rationale": "Different request.",
        },
    }
    response = client.post("/v1/agents/curator/invoke", json=changed_payload)
    assert response.status_code == 422
    assert "different arguments" in response.json()["detail"]


def test_curator_proposal_requires_idempotency_key_at_api_boundary(tmp_path):
    _, client = _client(tmp_path)
    response = client.post(
        "/v1/agents/curator/invoke",
        json={
            "tool_name": "memory.propose",
            "arguments": {
                "title": "No key",
                "content": "Must not be created.",
                "rationale": "Missing retry identity.",
            },
        },
    )
    assert response.status_code == 422


def test_agent_runtime_requires_explicit_authorization_callback(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime

    with pytest.raises(TypeError, match="authorization_check"):
        runtime.invoke(
            "researcher",
            "documents.search",
            {"query": "private"},
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    assert runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID) == []


def test_curator_rechecks_workspace_access_inside_proposal_transaction(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime
    authorization_checks = 0
    proposal_calls = 0

    def authorization_check():
        nonlocal authorization_checks
        authorization_checks += 1
        if authorization_checks == 2:
            raise PermissionError("Agent invocation capability was revoked")

    def create_proposal(*args, **kwargs):
        nonlocal proposal_calls
        proposal_calls += 1
        raise AssertionError("Proposal must not be created after access revocation")

    runtime.memory.create_proposal = create_proposal

    with pytest.raises(PermissionError, match="capability was revoked"):
        runtime.invoke(
            "curator",
            "memory.propose",
            {
                "title": "Must not persist",
                "content": "Revoked before the write.",
                "rationale": "Access changed during invocation.",
            },
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
            idempotency_key="revoked-proposal",
            authorization_check=authorization_check,
        )

    assert authorization_checks == 2
    assert proposal_calls == 0
    run = runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["status"] == "failed"
    assert run["error_code"] == "PermissionError"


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
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        now=started_at,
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
    assert observer.recover_expired_runs(workspace_id=OWNER_WORKSPACE_ID, now=started_at + timedelta(seconds=29)) == 0
    assert observer.list_runs(workspace_id=OWNER_WORKSPACE_ID, now=started_at + timedelta(seconds=31))[0]["status"] == "failed"
    assert observer.recover_expired_runs(workspace_id=OWNER_WORKSPACE_ID, now=started_at + timedelta(seconds=32)) == 0
    with pytest.raises(RuntimeError, match="lease"):
        owner.finish_run(run_id, result_digest="b" * 64, now=started_at + timedelta(seconds=32), workspace_id=OWNER_WORKSPACE_ID)

    recovered = observer.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    assert [event["event_type"] for event in observer.list_events(run_id=run_id, workspace_id=OWNER_WORKSPACE_ID)] == [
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
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        now=datetime.now(UTC),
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
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        now=started_at,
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
    assert owner.list_runs(workspace_id=OWNER_WORKSPACE_ID, now=recovery_at)[0]["status"] == "failed"
    assert len(owner.list_events(run_id=run_id, workspace_id=OWNER_WORKSPACE_ID)) == 2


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
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        now=started_at,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    store.renew_run_lease(run_id, workspace_id=OWNER_WORKSPACE_ID, now=started_at + timedelta(seconds=20))

    run = store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["lease_expires_at"] == (started_at + timedelta(seconds=50)).isoformat()
    assert store.recover_expired_runs(workspace_id=OWNER_WORKSPACE_ID, now=started_at + timedelta(seconds=31)) == 0


def test_lease_clock_is_sampled_after_sqlite_write_lock(tmp_path, monkeypatch):
    database = tmp_path / "lease-clock-lock.sqlite3"
    store = AgentRuntimeStore(
        database, worker_id="worker-a", lease_duration_seconds=30
    )
    now = datetime.now(UTC)
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    finish_id = store.start_run(
        "researcher", "documents.search", "b" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    expired_id = store.start_run(
        "researcher", "documents.search", "c" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
        now=now - timedelta(minutes=2),
    )

    original_timestamp = store._timestamp
    observed_lock_states = []

    def timestamp_after_lock(value=None):
        with sqlite3.connect(database, timeout=0) as contender:
            try:
                contender.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                assert "locked" in str(exc).lower()
                observed_lock_states.append(True)
            else:
                observed_lock_states.append(False)
        return original_timestamp(value)

    monkeypatch.setattr(store, "_timestamp", timestamp_after_lock)

    # Recovery and creation each sample the clock only after their write lock.
    store.start_run(
        "researcher", "documents.search", "d" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert observed_lock_states[:2] == [True, True]

    store.renew_run_lease(run_id, workspace_id=OWNER_WORKSPACE_ID)
    with store.owned_lease_transaction(run_id, workspace_id=OWNER_WORKSPACE_ID):
        pass
    store.finish_run(
        finish_id, result_digest="e" * 64, workspace_id=OWNER_WORKSPACE_ID
    )
    store.recover_expired_runs(
        workspace_id=OWNER_WORKSPACE_ID, now=now + timedelta(minutes=1)
    )

    assert all(observed_lock_states[2:])
    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["id"] != expired_id


def test_expired_run_is_recovered_exactly_once_by_concurrent_workers(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    now = datetime.now(UTC)
    worker_a = AgentRuntimeStore(database, worker_id="worker-a", lease_duration_seconds=30)
    worker_b = AgentRuntimeStore(database, worker_id="worker-b", lease_duration_seconds=30)
    run_id = worker_a.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        now=now - timedelta(seconds=60),
        principal_id=OWNER_PRINCIPAL_ID,
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda store: store.recover_expired_runs(workspace_id=OWNER_WORKSPACE_ID, now=now),
                (worker_a, worker_b),
            )
        )

    assert sum(results) == 1
    assert worker_a.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]["status"] == "failed"
    assert len(worker_a.list_events(run_id=run_id, workspace_id=OWNER_WORKSPACE_ID)) == 2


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
            idempotency_key="cancelled-proposal",
            authorization_check=lambda: None,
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
            workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
            authorization_check=lambda: None,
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
    token = "test-owner-token-" + ("x" * 32)
    app = create_app(str(database), api_token=token)
    client = TestClient(
        app,
        client=("127.0.0.1", 50000),
        headers={"Authorization": f"Bearer {token}"},
    )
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
    assert len(restored.list_events(run_id=invocation.json()["run_id"], workspace_id=OWNER_WORKSPACE_ID)) == 2


def test_imported_running_agent_run_is_recovered_without_a_live_owner_lease(tmp_path):
    source = tmp_path / "source.sqlite3"
    source_store = AgentRuntimeStore(
        source, worker_id="source-worker", lease_duration_seconds=30
    )
    run_id = source_store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        now=datetime.now(UTC),
        principal_id=OWNER_PRINCIPAL_ID,
    )
    export_path = tmp_path / "running-agent.json"
    export_path.write_text(
        json.dumps(KnowledgeStore(source).export_workspace()), encoding="utf-8"
    )

    target = tmp_path / "target.sqlite3"
    owner_token = "owner-test-token-" + ("x" * 40)
    app = create_app(str(target), api_token=owner_token)
    client = TestClient(
        app,
        client=("127.0.0.1", 50000),
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "safety.sqlite3")

    response = client.get("/v1/agents/runs")
    imported = next(item for item in response.json()["items"] if item["id"] == run_id)
    assert imported["status"] == "failed"
    assert imported["error_code"] == "interrupted"
    assert [
        event["event_type"]
        for event in app.state.agent_runtime.store.list_events(run_id=run_id, workspace_id=OWNER_WORKSPACE_ID)
    ] == ["tool_invocation_started", "tool_invocation_failed"]




def test_agent_run_lease_mutations_require_and_enforce_workspace_scope(tmp_path):
    store = AgentRuntimeStore(
        tmp_path / "workspace-scoped-agent-leases.sqlite3",
        worker_id="shared-worker",
        lease_duration_seconds=60,
    )
    run_id = store.start_run(
        "researcher", "documents.search", "c" * 64,
        workspace_id="workspace:isolated", principal_id=None,
    )

    with pytest.raises(TypeError):
        store.renew_run_lease(run_id)
    with pytest.raises(TypeError):
        store.finish_run(run_id, result_digest="d" * 64)
    with pytest.raises(TypeError), store.owned_lease_transaction(run_id):
        pass

    with pytest.raises(AgentRunLeaseLost):
        store.renew_run_lease(run_id, workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(AgentRunLeaseLost), store.owned_lease_transaction(
        run_id, workspace_id=OWNER_WORKSPACE_ID
    ):
        pass
    with pytest.raises(ValueError, match="missing or already finished"):
        store.finish_run(
            run_id, result_digest="d" * 64, workspace_id=OWNER_WORKSPACE_ID
        )

    isolated = store.list_runs(workspace_id="workspace:isolated")
    assert len(isolated) == 1
    assert isolated[0]["status"] == "running"
    store.finish_run(
        run_id, result_digest="e" * 64, workspace_id="workspace:isolated"
    )
    assert store.list_runs(workspace_id="workspace:isolated")[0]["status"] == "completed"



def test_agent_history_reads_require_and_enforce_workspace_scope(tmp_path):
    database = tmp_path / "workspace-scoped-agent-history.sqlite3"
    store = AgentRuntimeStore(database, worker_id="worker-a", lease_duration_seconds=30)
    owner_run = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    isolated_run = store.start_run(
        "researcher", "documents.search", "b" * 64,
        workspace_id="workspace:isolated", principal_id=None,
    )
    expired_at = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    with store._connect() as connection:
        connection.execute(
            "UPDATE agent_runs SET lease_expires_at = ? WHERE id = ?",
            (expired_at, isolated_run),
        )

    owner_runs = store.list_runs(workspace_id=OWNER_WORKSPACE_ID)
    assert [item["id"] for item in owner_runs] == [owner_run]
    with store._connect() as connection:
        isolated_status = connection.execute(
            "SELECT status FROM agent_runs WHERE id = ?", (isolated_run,)
        ).fetchone()["status"]
    assert isolated_status == "running"

    isolated_runs = store.list_runs(workspace_id="workspace:isolated")
    assert [item["id"] for item in isolated_runs] == [isolated_run]
    assert isolated_runs[0]["status"] == "failed"
    assert store.list_events(run_id=isolated_run, workspace_id=OWNER_WORKSPACE_ID) == []
    assert [
        item["id"] for item in store.list_events(
            run_id=isolated_run, workspace_id="workspace:isolated"
        )
    ]


def test_agent_history_reads_reject_missing_or_blank_workspace_scope(tmp_path):
    store = AgentRuntimeStore(tmp_path / "workspace-scoped-agent-history.sqlite3")
    with pytest.raises(TypeError):
        store.list_runs()
    with pytest.raises(TypeError):
        store.list_events()
    for invalid_scope in (None, "", "   "):
        with pytest.raises(ValueError, match="workspace"):
            store.list_runs(workspace_id=invalid_scope)
        with pytest.raises(ValueError, match="workspace"):
            store.list_events(workspace_id=invalid_scope)




@pytest.mark.parametrize("path", ["/v1/agents/runs", "/v1/agents/events"])
def test_agent_history_routes_fail_closed_without_workspace_context(tmp_path, path):
    app = create_app(
        str(tmp_path / "agent-history-route-scope.sqlite3"),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    response = client.get(path)

    assert response.status_code == 403
    assert response.json()["detail"] == "Workspace context required"



def test_agent_invoke_route_fails_closed_without_workspace_context(tmp_path):
    app = create_app(
        str(tmp_path / "agent-invoke-route-scope.sqlite3"),
        allow_unauthenticated_local=True,
    )
    client = TestClient(app, client=("127.0.0.1", 50000))

    response = client.post(
        "/v1/agents/researcher/invoke",
        json={"tool_name": "documents.search", "arguments": {"query": "local"}},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Workspace context required"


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

    assert len(store.list_events(run_id=run_id, workspace_id=OWNER_WORKSPACE_ID, limit=1)) == 1
    assert len(store.list_events(run_id=run_id, workspace_id=OWNER_WORKSPACE_ID, limit=2)) == 2
    with pytest.raises(ValueError, match="event limit"):
        store.list_events(run_id=run_id, workspace_id=OWNER_WORKSPACE_ID, limit=101)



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
            "idempotency_key": "proposal-attributed",
            "arguments": {
                "title": "Attributed proposal",
                "content": "The actor must be the curator.",
                "rationale": "Audit provenance regression.",
            },
        },
    )
    assert response.status_code == 201
    proposal_id = response.json()["result"]["proposal_id"]
    events = app.state.agent_runtime.memory.list_events(proposal_id=proposal_id)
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
        agent_id, tool_name, input_digest, *, workspace_id, principal_id=None, now=None
    ):
        return original_start_run(
            agent_id,
            tool_name,
            input_digest,
            workspace_id=workspace_id,
            principal_id=principal_id,
            now=datetime.now(UTC) - timedelta(seconds=2),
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
            idempotency_key="expired-proposal",
            authorization_check=lambda: None,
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
            idempotency_key="lease-loss-proposal",
            authorization_check=lambda: None,
        )

    assert runtime.memory.list_proposals() == []
    run = runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert run["status"] == "running"
    assert [event["event_type"] for event in runtime.store.list_events(run_id=run["id"], workspace_id=OWNER_WORKSPACE_ID)] == [
        "tool_invocation_started"
    ]

    recovered_at = datetime.now(UTC) + timedelta(seconds=120)
    assert runtime.store.recover_expired_runs(workspace_id=OWNER_WORKSPACE_ID, now=recovered_at) == 1
    recovered = runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID, now=recovered_at)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    assert [event["event_type"] for event in runtime.store.list_events(run_id=run["id"], workspace_id=OWNER_WORKSPACE_ID)] == [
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
        workspace_id=OWNER_WORKSPACE_ID,
        now=started_at,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    expired_at = started_at + timedelta(seconds=31)

    with pytest.raises(AgentRunLeaseLost, match="lease"):
        owner.renew_run_lease(run_id, workspace_id=OWNER_WORKSPACE_ID, now=expired_at)

    assert observer.recover_expired_runs(workspace_id=OWNER_WORKSPACE_ID, now=expired_at) == 1
    recovered = observer.list_runs(workspace_id=OWNER_WORKSPACE_ID, now=expired_at)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    with pytest.raises(AgentRunLeaseLost, match="lease"):
        owner.renew_run_lease(run_id, workspace_id=OWNER_WORKSPACE_ID, now=expired_at + timedelta(seconds=1))
    assert len(observer.list_events(run_id=run_id, workspace_id=OWNER_WORKSPACE_ID)) == 2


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
        authorization_check=lambda: None,
    )
    runtime.invoke(
        "researcher",
        "documents.context",
        {"query": "workspace"},
        workspace_id="workspace:isolated",
        principal_id="principal:member",
            authorization_check=lambda: None,
    )

    assert observed == {
        "search": "workspace:isolated",
        "context": "workspace:isolated",
    }



def test_start_run_requires_explicit_workspace_scope(tmp_path):
    store = AgentRuntimeStore(tmp_path / "workspace.sqlite3")
    with pytest.raises(TypeError):
        store.start_run("researcher", "documents.search", "a" * 64,
            principal_id=OWNER_PRINCIPAL_ID,
        )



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



@pytest.mark.parametrize("workspace_id", ["", "   "])
def test_start_run_rejects_blank_workspace_before_side_effects(
    tmp_path, monkeypatch, workspace_id
):
    store = AgentRuntimeStore(tmp_path / "workspace.sqlite3")

    def unexpected_side_effect(*args, **kwargs):
        raise AssertionError("workspace validation must happen before recovery or SQLite")

    monkeypatch.setattr(store, "recover_expired_runs", unexpected_side_effect)
    monkeypatch.setattr(store, "_connect", unexpected_side_effect)

    with pytest.raises(ValueError, match="workspace"):
        store.start_run(
            "researcher",
            "documents.search",
            "b" * 64,
            workspace_id=workspace_id,
        
            principal_id=OWNER_PRINCIPAL_ID,
        )



def test_agent_history_api_isolates_runs_and_events_by_selected_workspace(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    app = create_app(str(database))
    session_token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    now = datetime.now(UTC).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:second', 'second', 'Second', 'personal',
                   'private', ?, ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:owner:second', 'workspace:second', ?,
                   'owner', 'active', ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )

    store = app.state.agent_runtime.store
    owner_run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    second_run_id = store.start_run(
        "researcher", "documents.search", "b" * 64,
        workspace_id="workspace:second",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    client = TestClient(
        app,
        client=("127.0.0.1", 50000),
        cookies={"humanity_session": session_token},
    )

    owner_headers = {"X-Humanity-Workspace": OWNER_WORKSPACE_ID}
    second_headers = {"X-Humanity-Workspace": "workspace:second"}

    owner_runs = client.get("/v1/agents/runs", headers=owner_headers)
    assert owner_runs.status_code == 200
    assert [item["id"] for item in owner_runs.json()["items"]] == [owner_run_id]

    foreign_events = client.get(
        "/v1/agents/events",
        params={"run_id": second_run_id},
        headers=owner_headers,
    )
    assert foreign_events.status_code == 200
    assert foreign_events.json()["items"] == []

    second_runs = client.get("/v1/agents/runs", headers=second_headers)
    assert second_runs.status_code == 200
    assert [item["id"] for item in second_runs.json()["items"]] == [second_run_id]

    second_events = client.get(
        "/v1/agents/events",
        params={"run_id": second_run_id},
        headers=second_headers,
    )
    assert second_events.status_code == 200
    assert len(second_events.json()["items"]) == 1
    assert second_events.json()["items"][0]["run_id"] == second_run_id



def test_expired_run_recovery_requires_explicit_workspace_before_side_effects(
    tmp_path, monkeypatch
):
    store = AgentRuntimeStore(tmp_path / "workspace.sqlite3")

    def unexpected_connection(*args, **kwargs):
        raise AssertionError("workspace validation must happen before SQLite access")

    monkeypatch.setattr(store, "_connect", unexpected_connection)

    with pytest.raises(TypeError):
        store.recover_expired_runs()
    for invalid_scope in (None, "", "   "):
        with pytest.raises(ValueError, match="workspace"):
            store.recover_expired_runs(workspace_id=invalid_scope)


def test_expired_run_recovery_only_mutates_selected_workspace(tmp_path):
    store = AgentRuntimeStore(
        tmp_path / "workspace.sqlite3", worker_id="shared-worker",
        lease_duration_seconds=30,
    )
    now = datetime.now(UTC)
    owner_run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, now=now - timedelta(minutes=2),
        principal_id=OWNER_PRINCIPAL_ID,
    )
    foreign_run_id = store.start_run(
        "researcher", "documents.search", "b" * 64,
        workspace_id="workspace:foreign", principal_id=None,
        now=now - timedelta(minutes=2),
    )

    assert store.recover_expired_runs(
        workspace_id=OWNER_WORKSPACE_ID, now=now
    ) == 1

    owner_run = store.list_runs(workspace_id=OWNER_WORKSPACE_ID)[0]
    assert owner_run["id"] == owner_run_id
    assert owner_run["status"] == "failed"
    with store._connect() as connection:
        foreign_run = connection.execute(
            "SELECT status FROM agent_runs WHERE id = ?", (foreign_run_id,)
        ).fetchone()
    assert foreign_run["status"] == "running"


def test_store_construction_does_not_recover_runs_across_workspaces(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    AgentRuntimeStore(database, worker_id="initializer")
    expired_at = (datetime.now(UTC) - timedelta(minutes=2)).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO agent_runs(
                   id, agent_id, tool_name, status, started_at, input_digest,
                   workspace_id, worker_id, lease_expires_at
               ) VALUES (
                   'foreign-expired-run', 'researcher', 'documents.search',
                   'running', ?, ?, 'workspace:foreign', 'foreign-worker', ?
               )""",
            (expired_at, "f" * 64, expired_at),
        )

    observer = AgentRuntimeStore(database, worker_id="observer")
    observer.list_runs(workspace_id=OWNER_WORKSPACE_ID)

    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM agent_runs WHERE id = 'foreign-expired-run'"
        ).fetchone()[0]
    assert status == "running"

def test_start_run_requires_explicit_principal_and_rejects_blank_principal_before_side_effects(
    tmp_path, monkeypatch
):
    store = AgentRuntimeStore(tmp_path / "principal-scope.sqlite3")

    def unexpected_side_effect(*args, **kwargs):
        raise AssertionError("principal validation must happen before recovery or SQLite")

    monkeypatch.setattr(store, "recover_expired_runs", unexpected_side_effect)
    monkeypatch.setattr(store, "_connect", unexpected_side_effect)

    with pytest.raises(TypeError):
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


def test_agent_run_authorship_preserves_explicit_human_and_system_actors(tmp_path):
    database = tmp_path / "agent-principal-authorship.sqlite3"
    app = create_app(str(database), api_token="owner-test-token-" + ("x" * 40))
    store = app.state.agent_runtime.store

    human_run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    system_run_id = store.start_run(
        "researcher",
        "documents.search",
        "b" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    )

    with sqlite3.connect(database) as connection:
        authorship = {
            resource_id: (actor_kind, actor_id)
            for resource_id, actor_kind, actor_id in connection.execute(
                """SELECT resource_id, actor_kind, actor_id
                   FROM resource_authorship
                   WHERE resource_type = 'agent_runs'
                     AND resource_id IN (?, ?)""",
                (human_run_id, system_run_id),
            )
        }

    assert authorship == {
        human_run_id: ("human", OWNER_PRINCIPAL_ID),
        system_run_id: ("system", None),
    }


def test_agent_start_event_authorship_matches_explicit_run_initiator(tmp_path):
    database = tmp_path / "agent-event-principal-authorship.sqlite3"
    app = create_app(str(database), api_token="owner-test-token-" + ("x" * 40))
    store = app.state.agent_runtime.store

    human_run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    system_run_id = store.start_run(
        "researcher",
        "documents.search",
        "b" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    )

    with sqlite3.connect(database) as connection:
        event_authorship = {
            run_id: (actor_kind, actor_id)
            for run_id, actor_kind, actor_id in connection.execute(
                """SELECT events.run_id, authorship.actor_kind, authorship.actor_id
                   FROM agent_events AS events
                   JOIN resource_authorship AS authorship
                     ON authorship.resource_type = 'agent_events'
                    AND authorship.resource_id = events.id
                   WHERE events.event_type = 'tool_invocation_started'
                     AND events.run_id IN (?, ?)""",
                (human_run_id, system_run_id),
            )
        }

    assert event_authorship == {
        human_run_id: ("human", OWNER_PRINCIPAL_ID),
        system_run_id: ("system", None),
    }


def test_agent_terminal_event_authorship_is_explicitly_system_attributed(tmp_path):
    database = tmp_path / "agent-terminal-event-authorship.sqlite3"
    app = create_app(str(database), api_token="owner-test-token-" + ("x" * 40))
    store = app.state.agent_runtime.store

    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    store.finish_run(
        run_id,
        result_digest="b" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
    )

    expired_at = datetime.now(UTC) - timedelta(minutes=2)
    recovered_run_id = store.start_run(
        "researcher",
        "documents.search",
        "c" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
        now=expired_at,
    )
    recovery_time = expired_at + timedelta(minutes=1)
    assert store.recover_expired_runs(
        workspace_id=OWNER_WORKSPACE_ID,
        now=recovery_time,
    ) == 1

    with sqlite3.connect(database) as connection:
        event_authorship = {
            (run_id, event_type): (actor_kind, actor_id)
            for run_id, event_type, actor_kind, actor_id in connection.execute(
                """SELECT events.run_id, events.event_type,
                          authorship.actor_kind, authorship.actor_id
                   FROM agent_events AS events
                   JOIN resource_authorship AS authorship
                     ON authorship.resource_type = 'agent_events'
                    AND authorship.resource_id = events.id
                   WHERE events.run_id IN (?, ?)""",
                (run_id, recovered_run_id),
            )
        }

    assert event_authorship == {
        (run_id, "tool_invocation_started"): ("human", OWNER_PRINCIPAL_ID),
        (run_id, "tool_invocation_completed"): ("system", None),
        (recovered_run_id, "tool_invocation_started"): ("human", OWNER_PRINCIPAL_ID),
        (recovered_run_id, "tool_invocation_failed"): ("system", None),
    }


def test_start_run_rejects_unknown_or_inactive_principal_before_recovery(tmp_path):
    database = tmp_path / "agent-principal-preflight.sqlite3"
    app = create_app(str(database), api_token="owner-test-token-" + ("x" * 40))
    store = app.state.agent_runtime.store
    now = datetime.now(UTC)
    expired_at = now - timedelta(seconds=1)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:suspended-preflight', 'human', 'Suspended', 'suspended', ?)""",
            (now.isoformat(),),
        )
        connection.execute(
            """INSERT INTO agent_runs(
                   id, agent_id, tool_name, status, started_at, input_digest,
                   workspace_id, worker_id, lease_expires_at
               ) VALUES (
                   'expired-before-principal-check', 'researcher', 'documents.search',
                   'running', ?, ?, ?, 'old-worker', ?
               )""",
            (
                expired_at.isoformat(),
                "f" * 64,
                OWNER_WORKSPACE_ID,
                expired_at.isoformat(),
            ),
        )

    for invalid_principal in ("principal:does-not-exist", "principal:suspended-preflight"):
        with pytest.raises(ValueError, match="principal"):
            store.start_run(
                "researcher",
                "documents.search",
                "a" * 64,
                workspace_id=OWNER_WORKSPACE_ID,
                principal_id=invalid_principal,
                now=now,
            )

    with sqlite3.connect(database) as connection:
        status = connection.execute(
            "SELECT status FROM agent_runs WHERE id = 'expired-before-principal-check'"
        ).fetchone()[0]
    assert status == "running"


def test_start_run_revalidates_principal_after_scoped_recovery(tmp_path, monkeypatch):
    database = tmp_path / "agent-principal-atomic-start.sqlite3"
    app = create_app(str(database), api_token="owner-test-token-" + ("x" * 40))
    store = app.state.agent_runtime.store
    now = datetime.now(UTC)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:revoked-during-recovery', 'human', 'Revoked', 'active', ?)""",
            (now.isoformat(),),
        )

    recover = store.recover_expired_runs

    def revoke_after_recovery(*, now=None, workspace_id):
        recovered = recover(now=now, workspace_id=workspace_id)
        with sqlite3.connect(database) as connection:
            connection.execute(
                "UPDATE principals SET status = 'suspended' "
                "WHERE id = 'principal:revoked-during-recovery'"
            )
        return recovered

    monkeypatch.setattr(store, "recover_expired_runs", revoke_after_recovery)

    with pytest.raises(ValueError, match="active human principal"):
        store.start_run(
            "researcher",
            "documents.search",
            "b" * 64,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id="principal:revoked-during-recovery",
            now=now,
        )

    with sqlite3.connect(database) as connection:
        created = connection.execute(
            "SELECT COUNT(*) FROM agent_runs WHERE input_digest = ?", ("b" * 64,)
        ).fetchone()[0]
    assert created == 0


def test_memory_proposal_idempotency_receipts_are_isolated_by_principal(tmp_path):
    app = create_app(
        str(tmp_path / "workspace.sqlite3"),
        api_token="test-owner-token-" + ("x" * 32),
        allow_unauthenticated_local=True,
    )
    runtime = app.state.agent_runtime
    arguments = {
        "title": "Principal-scoped proposal",
        "content": "An idempotency key must not cross principal boundaries.",
        "rationale": "Receipts are scoped to the initiating principal.",
    }

    owner_response = runtime.invoke(
        "curator",
        "memory.propose",
        arguments,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
        authorization_check=lambda: None,
        idempotency_key="shared-client-key",
    )
    system_response = runtime.invoke(
        "curator",
        "memory.propose",
        arguments,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
        authorization_check=lambda: None,
        idempotency_key="shared-client-key",
    )
    system_retry = runtime.invoke(
        "curator",
        "memory.propose",
        arguments,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
        authorization_check=lambda: None,
        idempotency_key="shared-client-key",
    )

    assert owner_response != system_response
    assert system_retry == system_response
    proposals = app.state.memory_store.list_proposals()
    assert len(proposals) == 2
    assert len({proposal["id"] for proposal in proposals}) == 2
    runs = runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)
    assert len(runs) == 3
    assert [run["status"] for run in runs] == ["completed", "completed", "completed"]


def test_memory_proposal_idempotency_receipts_are_isolated_by_workspace(tmp_path):
    database = tmp_path / "workspace-idempotency.sqlite3"
    app = create_app(
        str(database),
        api_token="test-owner-token-" + ("x" * 32),
        allow_unauthenticated_local=True,
    )
    runtime = app.state.agent_runtime
    second_workspace_id = "workspace:idempotency-second"
    now = datetime.now(UTC).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'idempotency-second', 'Idempotency Second', 'personal',
                         'private', ?, ?)""",
            (second_workspace_id, OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:idempotency-second', ?, ?, 'owner', 'active', ?)""",
            (second_workspace_id, OWNER_PRINCIPAL_ID, now),
        )

    arguments = {
        "title": "Workspace-scoped proposal",
        "content": "An idempotency key must not cross workspace boundaries.",
        "rationale": "Receipts are scoped to the selected workspace.",
    }
    owner_workspace_response = runtime.invoke(
        "curator",
        "memory.propose",
        arguments,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
        authorization_check=lambda: None,
        idempotency_key="same-workspace-client-key",
    )
    second_workspace_response = runtime.invoke(
        "curator",
        "memory.propose",
        arguments,
        workspace_id=second_workspace_id,
        principal_id=OWNER_PRINCIPAL_ID,
        authorization_check=lambda: None,
        idempotency_key="same-workspace-client-key",
    )
    second_workspace_retry = runtime.invoke(
        "curator",
        "memory.propose",
        arguments,
        workspace_id=second_workspace_id,
        principal_id=OWNER_PRINCIPAL_ID,
        authorization_check=lambda: None,
        idempotency_key="same-workspace-client-key",
    )

    assert owner_workspace_response != second_workspace_response
    assert second_workspace_retry == second_workspace_response
    with sqlite3.connect(database) as connection:
        proposals = connection.execute(
            "SELECT workspace_id, id FROM memory_proposals ORDER BY workspace_id, id"
        ).fetchall()
        receipts = connection.execute(
            """SELECT workspace_id, principal_scope, idempotency_key
               FROM agent_tool_idempotency
               ORDER BY workspace_id"""
        ).fetchall()

    assert len(proposals) == 2
    assert {row[0] for row in proposals} == {OWNER_WORKSPACE_ID, second_workspace_id}
    assert len(receipts) == 2
    assert {row[0] for row in receipts} == {OWNER_WORKSPACE_ID, second_workspace_id}
    assert all(row[1] == f"principal:{OWNER_PRINCIPAL_ID}" for row in receipts)
    assert all(row[2] == "same-workspace-client-key" for row in receipts)
    assert len(runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)) == 1
    second_workspace_runs = runtime.store.list_runs(workspace_id=second_workspace_id)
    assert len(second_workspace_runs) == 2
    assert all(run["status"] == "completed" for run in second_workspace_runs)

def test_curator_proposal_idempotency_receipt_survives_application_restart(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    token = "test-owner-token-" + ("x" * 32)
    arguments = {
        "title": "Durable retry receipt",
        "content": "A committed proposal must remain replayable after restart.",
        "rationale": "The client may retry after the server process restarts.",
    }
    payload = {
        "tool_name": "memory.propose",
        "idempotency_key": "restart-durable-receipt",
        "arguments": arguments,
    }

    first_app = create_app(
        str(database), api_token=token, allow_unauthenticated_local=True
    )
    first_client = TestClient(
        first_app, client=("127.0.0.1", 50000),
        headers={"Authorization": f"Bearer {token}"},
    )
    first = first_client.post("/v1/agents/curator/invoke", json=payload)
    assert first.status_code == 201
    first_response = first.json()
    assert len(first_app.state.memory_store.list_proposals()) == 1

    restarted_app = create_app(
        str(database), api_token=token, allow_unauthenticated_local=True
    )
    restarted_client = TestClient(
        restarted_app, client=("127.0.0.1", 50001),
        headers={"Authorization": f"Bearer {token}"},
    )
    retry = restarted_client.post("/v1/agents/curator/invoke", json=payload)

    assert retry.status_code == 201
    assert retry.json() == first_response
    assert len(restarted_app.state.memory_store.list_proposals()) == 1
    runs = restarted_app.state.agent_runtime.store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID
    )
    assert len(runs) == 2
    assert all(run["status"] == "completed" for run in runs)


def test_agent_workspace_concurrency_quota_is_atomic_and_scoped(tmp_path):
    store = AgentRuntimeStore(
        tmp_path / "quota.sqlite3",
        max_active_runs_per_workspace=1,
    )
    store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
    )
    with pytest.raises(AgentQuotaExceeded, match="concurrent agent invocation limit"):
        store.start_run(
            "researcher", "documents.search", "b" * 64,
            workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
        )

    # Quotas are workspace-local; an independent workspace retains its own capacity.
    other_run = store.start_run(
        "researcher", "documents.search", "c" * 64,
        workspace_id="workspace:quota-isolation", principal_id=None,
    )
    assert other_run


def test_agent_workspace_daily_quota_counts_all_terminal_runs(tmp_path):
    store = AgentRuntimeStore(
        tmp_path / "daily-quota.sqlite3",
        max_runs_per_workspace_per_utc_day=1,
    )
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
    )
    store.finish_run(
        run_id, result_digest="d" * 64, workspace_id=OWNER_WORKSPACE_ID,
    )
    with pytest.raises(AgentQuotaExceeded, match="daily agent invocation limit"):
        store.start_run(
            "researcher", "documents.search", "b" * 64,
            workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
        )


def test_agent_quota_configuration_rejects_unbounded_values(tmp_path):
    for invalid in (0, -1, True, 1.5, "4"):
        with pytest.raises(ValueError, match="positive integer"):
            AgentRuntimeStore(
                tmp_path / f"invalid-{str(invalid)}.sqlite3",
                max_active_runs_per_workspace=invalid,
            )


def test_agent_invocation_quota_returns_http_429_without_creating_extra_run(tmp_path):
    app, client = _client(tmp_path)
    app.state.agent_runtime.store.max_runs_per_workspace_per_utc_day = 1
    payload = {
        "tool_name": "documents.search",
        "arguments": {"query": "quota"},
    }
    first = client.post("/v1/agents/researcher/invoke", json=payload)
    second = client.post("/v1/agents/researcher/invoke", json=payload)

    assert first.status_code == 201
    assert second.status_code == 429
    runs = app.state.agent_runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID)
    assert len(runs) == 1
    assert runs[0]["status"] == "completed"


def test_agent_workspace_concurrency_quota_serializes_competing_workers(tmp_path):
    store = AgentRuntimeStore(
        tmp_path / "concurrent-quota.sqlite3",
        max_active_runs_per_workspace=1,
    )
    barrier = threading.Barrier(2)

    def start(index):
        barrier.wait(timeout=10)
        try:
            return store.start_run(
                "researcher", "documents.search", str(index) * 64,
                workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
            )
        except AgentQuotaExceeded:
            return "limited"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(start, (1, 2)))

    assert sum(outcome != "limited" for outcome in outcomes) == 1
    assert outcomes.count("limited") == 1
    runs = store.list_runs(workspace_id=OWNER_WORKSPACE_ID)
    assert len(runs) == 1
    assert runs[0]["status"] == "running"
