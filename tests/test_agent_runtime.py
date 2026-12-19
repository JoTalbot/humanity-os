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


def _client(tmp_path, authenticated=False):
    app = create_app(
        str(tmp_path / "workspace.sqlite3"),
        allow_unauthenticated_local=not authenticated,
    )
    return app, TestClient(app, client=("127.0.0.1", 50000))


_DATABASES_WITH_CANONICAL_SCHEMA = set()


def _agent_store(database_path, **kwargs):
    # Direct-store tests must use the same canonical schema migrations as the app.
    # AgentRuntimeStore deliberately fails closed when resource_authorship is absent.
    database_key = str(database_path)
    if database_key not in _DATABASES_WITH_CANONICAL_SCHEMA:
        create_app(database_key, allow_unauthenticated_local=True)
        _DATABASES_WITH_CANONICAL_SCHEMA.add(database_key)
    return AgentRuntimeStore(database_path, **kwargs)


def _create_agent_workspace(store, workspace_id):
    now = datetime.now(UTC).isoformat()
    with store._connect() as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (workspace_id, workspace_id.replace(":", "-"), workspace_id,
             OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (f"membership:{workspace_id}", workspace_id, OWNER_PRINCIPAL_ID, now),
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
    run = app.state.agent_runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert run["status"] == "completed"
    assert run["input_digest"]
    assert run["result_digest"]
    events = app.state.agent_runtime.store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)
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
    run = app.state.agent_runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert run["status"] == "completed"
    assert [event["event_type"] for event in app.state.agent_runtime.store.list_events(run["id"], workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)] == [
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
    run = app.state.agent_runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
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
    owner = _agent_store(database, worker_id="worker-a", lease_duration_seconds=30)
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

    observer = _agent_store(database, worker_id="worker-b", lease_duration_seconds=30)
    run = observer.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert run["status"] == "running"
    assert run["worker_id"] == "worker-a"
    assert run["lease_expires_at"] == (started_at + timedelta(seconds=30)).isoformat()
    assert observer.recover_expired_runs(now=started_at + timedelta(seconds=29), workspace_id=OWNER_WORKSPACE_ID) == 0
    assert observer.list_runs(now=started_at + timedelta(seconds=31), workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]["status"] == "failed"
    assert observer.recover_expired_runs(now=started_at + timedelta(seconds=32), workspace_id=OWNER_WORKSPACE_ID) == 0
    with pytest.raises(RuntimeError, match="lease"):
        owner.finish_run(run_id, result_digest="b" * 64, now=started_at + timedelta(seconds=32), workspace_id=OWNER_WORKSPACE_ID)

    recovered = observer.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    assert [event["event_type"] for event in observer.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)] == [
        "tool_invocation_started",
        "tool_invocation_failed",
    ]


def test_worker_identity_is_regenerated_after_process_fork(tmp_path, monkeypatch):
    store = _agent_store(
        tmp_path / "workspace.sqlite3", worker_id="parent-worker", lease_duration_seconds=30
    )
    parent_pid = store._process_id

    monkeypatch.setattr("humanity_os.agent_runtime.os.getpid", lambda: parent_pid + 1)
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64, now=datetime.now(UTC),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    run = store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert store.worker_id != "parent-worker"
    assert run["worker_id"] == store.worker_id
    assert run["id"] == run_id


def test_expired_run_recovery_is_exactly_once_across_processes(tmp_path):
    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("fork-based SQLite concurrency test requires a POSIX process model")
    context = multiprocessing.get_context("fork")
    database = tmp_path / "workspace.sqlite3"
    owner = _agent_store(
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
    assert owner.list_runs(now=recovery_at, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]["status"] == "failed"
    assert len(owner.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)) == 2


def test_forked_process_does_not_reuse_parent_worker_identity(tmp_path):
    if "fork" not in multiprocessing.get_all_start_methods():
        pytest.skip("fork identity test requires a POSIX process model")
    context = multiprocessing.get_context("fork")
    database = tmp_path / "workspace.sqlite3"
    parent = _agent_store(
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
    assert parent.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]["id"] == run_id
    assert parent.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]["worker_id"] == child_worker_id
    with pytest.raises(RuntimeError, match="lease"):
        parent.finish_run(run_id, result_digest="d" * 64, workspace_id=OWNER_WORKSPACE_ID)


def test_agent_run_lease_can_be_renewed_before_expiry(tmp_path):
    started_at = datetime.now(UTC)
    store = _agent_store(
        tmp_path / "workspace.sqlite3", worker_id="worker-a", lease_duration_seconds=30
    )
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64, now=started_at,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    store.renew_run_lease(run_id, now=started_at + timedelta(seconds=20), workspace_id=OWNER_WORKSPACE_ID)

    run = store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert run["lease_expires_at"] == (started_at + timedelta(seconds=50)).isoformat()
    assert store.recover_expired_runs(now=started_at + timedelta(seconds=31), workspace_id=OWNER_WORKSPACE_ID) == 0


def test_agent_lease_mutations_fail_closed_without_run_authorship(tmp_path):
    database = tmp_path / "missing-run-authorship.sqlite3"
    store = _agent_store(database, worker_id="worker-a", lease_duration_seconds=30)
    started_at = datetime.now(UTC)
    renew_run_id = store.start_run(
        "researcher", "documents.search", "a" * 64, now=started_at,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    transaction_run_id = store.start_run(
        "researcher", "documents.search", "b" * 64, now=started_at,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            "DELETE FROM resource_authorship WHERE resource_type = 'agent_runs' AND resource_id IN (?, ?)",
            (renew_run_id, transaction_run_id),
        )

    with pytest.raises(AgentRunLeaseLost, match="authorship metadata"):
        store.renew_run_lease(
            renew_run_id, now=started_at + timedelta(seconds=5),
            workspace_id=OWNER_WORKSPACE_ID,
        )
    with (
        pytest.raises(AgentRunLeaseLost, match="authorship metadata"),
        store.owned_lease_transaction(transaction_run_id, workspace_id=OWNER_WORKSPACE_ID),
    ):
        pytest.fail("A run without authorship must not acquire a lease transaction")

    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT id, status, lease_expires_at FROM agent_runs WHERE id IN (?, ?) ORDER BY id",
            (renew_run_id, transaction_run_id),
        ).fetchall()
    assert len(rows) == 2
    assert all(row[1] == "running" for row in rows)
    assert all(row[2] == (started_at + timedelta(seconds=30)).isoformat() for row in rows)


def test_expired_run_is_recovered_exactly_once_by_concurrent_workers(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    now = datetime.now(UTC)
    worker_a = _agent_store(database, worker_id="worker-a", lease_duration_seconds=30)
    worker_b = _agent_store(database, worker_id="worker-b", lease_duration_seconds=30)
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
    assert worker_a.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]["status"] == "failed"
    assert len(worker_a.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)) == 2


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

    migrated = _agent_store(database, worker_id="worker-new")
    run = migrated.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert "worker_id" in run
    assert "lease_expires_at" in run
    assert run["status"] == "failed"
    assert run["error_code"] == "interrupted"


def test_agent_runtime_heartbeat_preserves_a_tool_call_longer_than_its_lease(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime
    runtime.store.lease_duration_seconds = 1.0
    runtime.store.heartbeat_interval_seconds = 0.1
    entered = threading.Event()
    release = threading.Event()
    heartbeat_renewed = threading.Event()
    original_search = runtime.documents.search
    original_renew = runtime.store.renew_run_lease

    def observed_renew(run_id, *, workspace_id):
        original_renew(run_id, workspace_id=workspace_id)
        heartbeat_renewed.set()

    runtime.store.renew_run_lease = observed_renew

    def blocked_search(query, limit=10, **kwargs):
        entered.set()
        if not release.wait(timeout=10):
            raise TimeoutError("test did not release the blocked tool")
        return original_search(query, limit=limit, **kwargs)

    runtime.documents.search = blocked_search

    with ThreadPoolExecutor(max_workers=1) as executor:
        invocation = executor.submit(
            runtime.invoke,
            "researcher",
            "documents.search",
            {"query": "local"},
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
        assert entered.wait(timeout=10)
        assert heartbeat_renewed.wait(timeout=5)
        time.sleep(1.1)

        observer = _agent_store(
            tmp_path / "workspace.sqlite3", worker_id="observer", lease_duration_seconds=30
        )
        assert observer.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]["status"] == "running"
        release.set()
        result = invocation.result(timeout=12)

    assert result["run_id"] == observer.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]["id"]
    assert observer.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]["status"] == "completed"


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
    exported = KnowledgeStore(database).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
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
    restored = _agent_store(target)
    assert restored.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]["id"] == invocation.json()["run_id"]
    assert len(restored.list_events(invocation.json()["run_id"], workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)) == 2


def test_imported_running_agent_run_is_recovered_without_a_live_owner_lease(tmp_path):
    source = tmp_path / "source.sqlite3"
    source_store = _agent_store(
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
        json.dumps(KnowledgeStore(source).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)), encoding="utf-8"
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
        for event in app.state.agent_runtime.store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)
    ] == ["tool_invocation_started", "tool_invocation_failed"]


def test_agent_events_are_bounded_and_run_completion_is_single_use(tmp_path):
    store = _agent_store(tmp_path / "agent-audit.sqlite3")
    run_id = store.start_run("researcher", "knowledge.search", "a" * 64, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)
    store.finish_run(run_id, result_digest="b" * 64, workspace_id=OWNER_WORKSPACE_ID)

    with pytest.raises(ValueError, match="already finished"):
        store.finish_run(run_id, result_digest="c" * 64, workspace_id=OWNER_WORKSPACE_ID)

    assert len(store.list_events(run_id=run_id, limit=1, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)) == 1
    assert len(store.list_events(run_id=run_id, limit=2, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)) == 2
    with pytest.raises(ValueError, match="event limit"):
        store.list_events(run_id=run_id, limit=101, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)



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
    events = app.state.agent_runtime.memory.list_events(
        proposal_id=proposal_id,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert len(events) == 1
    assert events[0]["event_type"] == "proposal_created"
    assert events[0]["actor"] == "curator"



def test_curator_cannot_create_proposal_from_another_principals_private_document(tmp_path):
    app, _ = _client(tmp_path)
    database = tmp_path / "workspace.sqlite3"
    author_id = "principal:private-proposal-source-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private source author', 'active', ?)""",
            (author_id, datetime.now(UTC).isoformat()),
        )
    document = app.state.document_store.create(
        "private-source.txt",
        "Only the author may use this as a source.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author_id,
    )

    with pytest.raises(LookupError, match="Source document chunk was not found"):
        app.state.agent_runtime.invoke(
            "curator",
            "memory.propose",
            {
                "title": "Unauthorized derived proposal",
                "content": "This must not be persisted.",
                "rationale": "The referenced source is private to another principal.",
                "source_document_id": document["id"],
                "source_chunk_id": document["chunks"][0]["id"],
            },
         workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )

    assert app.state.memory_store.list_proposals(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []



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

    assert runtime.memory.list_proposals(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []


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
    assert all(store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == [] for store in stores)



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

    assert runtime.memory.list_proposals(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    ) == []
    run = runtime.store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert run["status"] == "running"
    assert [event["event_type"] for event in runtime.store.list_events(run["id"], workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)] == [
        "tool_invocation_started"
    ]

    recovered_at = datetime.now(UTC) + timedelta(seconds=120)
    assert runtime.store.recover_expired_runs(now=recovered_at, workspace_id=OWNER_WORKSPACE_ID) == 1
    recovered = runtime.store.list_runs(now=recovered_at, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    assert [event["event_type"] for event in runtime.store.list_events(run["id"], workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)] == [
        "tool_invocation_started",
        "tool_invocation_failed",
    ]


def test_expired_run_recovery_fails_closed_when_run_authorship_is_missing(tmp_path):
    database = tmp_path / "missing-run-authorship.sqlite3"
    store = _agent_store(database, worker_id="worker-owner", lease_duration_seconds=30)
    started_at = datetime.now(UTC)
    run_id = store.start_run(
        "researcher", "documents.search", "d" * 64, now=started_at,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'agent_runs' AND resource_id = ?""",
            (run_id,),
        )

    with pytest.raises(RuntimeError, match="missing matching authorship"):
        store.recover_expired_runs(now=started_at + timedelta(seconds=31), workspace_id=OWNER_WORKSPACE_ID)

    # A recovery worker must not mutate a run when it cannot preserve the
    # initiating principal's provenance in the failure event.
    with sqlite3.connect(database) as connection:
        run = connection.execute(
            "SELECT status, error_code FROM agent_runs WHERE id = ?", (run_id,)
        ).fetchone()
        events = connection.execute(
            "SELECT event_type FROM agent_events WHERE run_id = ?", (run_id,)
        ).fetchall()
    assert run == ("running", None)
    assert events == [("tool_invocation_started",)]


def test_expired_worker_cannot_renew_lease_or_resurrect_run(tmp_path):
    database = tmp_path / "expired-lease.sqlite3"
    started_at = datetime.now(UTC)
    owner = _agent_store(
        database, worker_id="worker-owner", lease_duration_seconds=30
    )
    observer = _agent_store(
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
    recovered = observer.list_runs(now=expired_at, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    with pytest.raises(AgentRunLeaseLost, match="lease"):
        owner.renew_run_lease(run_id, now=expired_at + timedelta(seconds=1), workspace_id=OWNER_WORKSPACE_ID)
    assert len(observer.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)) == 2


@pytest.mark.parametrize("lease_duration", [0, -1, float("nan"), float("inf"), -float("inf"), True])
def test_agent_runtime_rejects_non_finite_or_non_positive_lease_duration(
    tmp_path, lease_duration
):
    with pytest.raises(ValueError, match="finite positive"):
        _agent_store(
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

    def search(query, limit=10, *, workspace_id=None, principal_id=None):
        observed["search"] = (workspace_id, principal_id)
        return []

    def prepare_context(
        query, *, passage_limit=5, max_context_chars=4_000,
        workspace_id=None, principal_id=None
    ):
        observed["context"] = (workspace_id, principal_id)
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
        "search": ("workspace:isolated", "principal:member"),
        "context": ("workspace:isolated", "principal:member"),
    }


def test_agent_run_and_lifecycle_events_preserve_initiating_workspace_provenance(tmp_path):
    app, _ = _client(tmp_path)
    database = tmp_path / "workspace.sqlite3"
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES ('principal:worker-requester', 'human', 'Worker requester', 'active', ?)""",
            (now,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES ('workspace:worker-isolated', 'worker-isolated', 'Worker isolated',
                         'shared', 'workspace', ?, ?)""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:worker-requester', 'workspace:worker-isolated',
                         'principal:worker-requester', 'editor', 'active', ?)""",
            (now,),
        )

    runtime = app.state.agent_runtime
    runtime.documents.search = lambda query, limit=10, **kwargs: []
    result = runtime.invoke(
        "researcher",
        "documents.search",
        {"query": "workspace"},
        workspace_id="workspace:worker-isolated",
        principal_id="principal:worker-requester",
    )
    run_id = result["run_id"]

    with sqlite3.connect(database) as connection:
        run_author = connection.execute(
            """SELECT workspace_id, actor_kind, actor_id
               FROM resource_authorship
               WHERE resource_type = 'agent_runs' AND resource_id = ?""",
            (run_id,),
        ).fetchone()
        event_rows = connection.execute(
            """SELECT e.event_type, e.workspace_id, a.actor_kind, a.actor_id
               FROM agent_events AS e
               JOIN resource_authorship AS a
                 ON a.resource_type = 'agent_events' AND a.resource_id = e.id
               WHERE e.run_id = ? ORDER BY e.occurred_at, e.id""",
            (run_id,),
        ).fetchall()

    assert run_author == (
        "workspace:worker-isolated",
        "human",
        "principal:worker-requester",
    )
    assert [row[0] for row in event_rows] == [
        "tool_invocation_started",
        "tool_invocation_completed",
    ]
    assert all(row[1] == "workspace:worker-isolated" for row in event_rows)
    assert event_rows[0][2:] == ("human", "principal:worker-requester")
    # Lifecycle events retain the initiating human author so private history
    # remains visible to its author and hidden from other workspace members.
    assert event_rows[1][2:] == ("human", "principal:worker-requester")


def test_agent_run_and_event_reads_are_workspace_scoped_and_reject_null(
    tmp_path, monkeypatch
):
    app, _ = _client(tmp_path)
    store = app.state.agent_runtime.store
    database = tmp_path / "workspace.sqlite3"
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES ('workspace:agent-isolated', 'agent-isolated', 'Agent isolated',
                         'shared', 'workspace', ?, ?)""",
            (OWNER_PRINCIPAL_ID, now),
        )

    owner_run = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    isolated_run = store.start_run(
        "researcher",
        "documents.search",
        "b" * 64,
        workspace_id="workspace:agent-isolated",
        principal_id=None,
    )

    assert [run["id"] for run in store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)] == [owner_run]
    assert [run["id"] for run in store.list_runs(
        workspace_id="workspace:agent-isolated",
        principal_id=OWNER_PRINCIPAL_ID,
    )] == [isolated_run]
    assert {event["run_id"] for event in store.list_events(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)} == {owner_run}
    assert store.list_events(run_id=isolated_run, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []
    assert {event["run_id"] for event in store.list_events(
        workspace_id="workspace:agent-isolated",
        principal_id=OWNER_PRINCIPAL_ID,
    )} == {isolated_run}

    def unexpected_database_access():
        raise AssertionError("Explicit-null agent reads must not access SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.list_runs(workspace_id=None , principal_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.list_events(workspace_id=None , principal_id=OWNER_PRINCIPAL_ID)


def test_agent_run_creation_rolls_back_when_event_authorship_is_missing(
    tmp_path, monkeypatch
):
    from humanity_os import agent_runtime

    store = _agent_store(tmp_path / "agent-audit.sqlite3")
    monkeypatch.setattr(
        agent_runtime, "record_resource_authorship", lambda *args, **kwargs: False
    )

    with pytest.raises(RuntimeError, match="event authorship registry"):
        store.start_run("researcher", "documents.search", "a" * 64, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)

    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []


def test_agent_run_creation_rolls_back_when_run_authorship_is_missing(
    tmp_path, monkeypatch
):
    from humanity_os import agent_runtime

    store = _agent_store(tmp_path / "agent-audit.sqlite3")
    original = agent_runtime.record_resource_authorship

    def reject_run_authorship(connection, *, resource_type, **kwargs):
        if resource_type == "agent_runs":
            return False
        return original(connection, resource_type=resource_type, **kwargs)

    monkeypatch.setattr(agent_runtime, "record_resource_authorship", reject_run_authorship)

    with pytest.raises(RuntimeError, match="run authorship registry"):
        store.start_run("researcher", "documents.search", "a" * 64, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)

    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.list_events(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []


def test_agent_run_completion_rolls_back_when_event_authorship_is_missing(
    tmp_path, monkeypatch
):
    from humanity_os import agent_runtime

    store = _agent_store(tmp_path / "agent-audit.sqlite3")
    run_id = store.start_run("researcher", "documents.search", "a" * 64, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)
    monkeypatch.setattr(agent_runtime, "record_resource_authorship", lambda *args, **kwargs: False)

    with pytest.raises(RuntimeError, match="event authorship registry"):
        store.finish_run(run_id, result_digest="b" * 64, workspace_id=OWNER_WORKSPACE_ID)

    run = store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert run["id"] == run_id
    assert run["status"] == "running"
    assert [event["event_type"] for event in store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)] == [
        "tool_invocation_started"
    ]


def test_agent_history_reads_fail_closed_without_authorship_registry(tmp_path):
    app, _ = _client(tmp_path)
    store = app.state.agent_runtime.store
    run_id = store.start_run("researcher", "documents.search", "a" * 64, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)
    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)
    assert store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(tmp_path / "workspace.sqlite3") as connection:
        connection.execute("DROP TABLE resource_authorship")

    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []


def test_agent_history_reads_require_matching_run_and_event_authorship(tmp_path):
    app, _ = _client(tmp_path)
    store = app.state.agent_runtime.store
    database = tmp_path / "workspace.sqlite3"
    run_id = store.start_run("researcher", "documents.search", "a" * 64, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'agent_events'
                 AND resource_id = (
                     SELECT id FROM agent_events WHERE run_id = ? LIMIT 1
                 )""",
            (run_id,),
        )

    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID)[0]["id"] == run_id
    assert store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []

    with sqlite3.connect(database) as connection:
        connection.execute(
            """DELETE FROM resource_authorship
               WHERE resource_type = 'agent_runs' AND resource_id = ?""",
            (run_id,),
        )

    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.list_events(run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []


def test_expired_run_recovery_keeps_system_event_in_initiating_workspace(tmp_path):
    app, _ = _client(tmp_path)
    database = tmp_path / "workspace.sqlite3"
    started_at = datetime.now(UTC)
    now = started_at.isoformat()
    workspace_id = "workspace:recovery-isolated"
    principal_id = "principal:recovery-requester"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Recovery requester', 'active', ?)""",
            (principal_id, now),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'recovery-isolated', 'Recovery isolated', 'shared',
                         'workspace', ?, ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:recovery-requester', ?, ?, 'editor', 'active', ?)""",
            (workspace_id, principal_id, now),
        )

    store = app.state.agent_runtime.store
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "c" * 64,
        now=started_at,
        workspace_id=workspace_id,
        principal_id=principal_id,
    )
    recovered_at = started_at + timedelta(seconds=store.lease_duration_seconds + 1)

    assert store.recover_expired_runs(now=recovered_at, workspace_id=workspace_id) == 1

    # Recovery must preserve the normal workspace-scoped read boundary too.
    assert store.list_runs(workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []
    isolated_runs = store.list_runs(
        workspace_id=workspace_id, now=recovered_at, principal_id=principal_id
    )
    assert [run["id"] for run in isolated_runs] == [run_id]
    assert isolated_runs[0]["status"] == "failed"
    assert store.list_events(run_id=run_id, workspace_id=OWNER_WORKSPACE_ID , principal_id=OWNER_PRINCIPAL_ID) == []
    isolated_events = store.list_events(
        run_id=run_id, workspace_id=workspace_id, principal_id=principal_id
    )
    assert [event["event_type"] for event in isolated_events] == [
        "tool_invocation_started",
        "tool_invocation_failed",
    ]

    with sqlite3.connect(database) as connection:
        run_author = connection.execute(
            """SELECT workspace_id, actor_kind, actor_id
               FROM resource_authorship
               WHERE resource_type = 'agent_runs' AND resource_id = ?""",
            (run_id,),
        ).fetchone()
        recovered_event = connection.execute(
            """SELECT events.workspace_id, authorship.workspace_id,
                      authorship.actor_kind, authorship.actor_id,
                      events.run_id, runs.workspace_id, runs.status
               FROM agent_events AS events
               JOIN resource_authorship AS authorship
                 ON authorship.resource_type = 'agent_events'
                AND authorship.resource_id = events.id
               JOIN agent_runs AS runs ON runs.id = events.run_id
               WHERE events.run_id = ? AND events.event_type = 'tool_invocation_failed'""",
            (run_id,),
        ).fetchone()

    assert run_author == (workspace_id, "human", principal_id)
    assert recovered_event == (
        workspace_id,
        workspace_id,
        "human",
        principal_id,
        run_id,
        workspace_id,
        "failed",
    )


def test_list_runs_recovers_expired_runs_only_in_selected_workspace(tmp_path):
    store = _agent_store(
        tmp_path / "workspace.sqlite3", lease_duration_seconds=1
    )
    _create_agent_workspace(store, "workspace:member")
    started = datetime(2026, 1, 1, tzinfo=UTC)
    owner_run = store.start_run(
        "researcher", "documents.search", "a" * 64,
        now=started, workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
    )
    member_run = store.start_run(
        "researcher", "documents.search", "b" * 64,
        now=started, workspace_id="workspace:member", principal_id=None,
    )

    store.list_runs(
        now=started + timedelta(seconds=2), workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    with store._connect() as connection:
        statuses = {
            row["id"]: row["status"]
            for row in connection.execute(
                "SELECT id, status FROM agent_runs"
            ).fetchall()
        }

    assert statuses[owner_run] == "failed"
    assert statuses[member_run] == "running"


def test_start_run_recovers_expired_runs_only_in_selected_workspace(tmp_path):
    store = _agent_store(
        tmp_path / "workspace.sqlite3", lease_duration_seconds=1
    )
    _create_agent_workspace(store, "workspace:member")
    started = datetime(2026, 1, 1, tzinfo=UTC)
    owner_run = store.start_run(
        "researcher", "documents.search", "a" * 64,
        now=started, workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
    )
    member_run = store.start_run(
        "researcher", "documents.search", "b" * 64,
        now=started, workspace_id="workspace:member", principal_id=None,
    )

    store.start_run(
        "researcher", "documents.search", "c" * 64,
        now=started + timedelta(seconds=2),
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=None,
    )

    with store._connect() as connection:
        statuses = {
            row["id"]: row["status"]
            for row in connection.execute(
                "SELECT id, status FROM agent_runs"
            ).fetchall()
        }

    assert statuses[owner_run] == "failed"
    assert statuses[member_run] == "running"


def test_agent_recovery_explicit_null_scope_is_rejected(tmp_path, monkeypatch):
    store = _agent_store(tmp_path / "agent-recovery-null-scope.sqlite3")

    def unexpected_database_access():
        raise AssertionError("explicit null workspace scope must not access SQLite")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(ValueError, match="explicit workspace scope"):
        store.recover_expired_runs(workspace_id=None)



def test_direct_recovery_is_limited_to_explicit_owner_workspace(tmp_path):
    store = _agent_store(
        tmp_path / "workspace.sqlite3", lease_duration_seconds=1
    )
    _create_agent_workspace(store, "workspace:member")
    started = datetime(2026, 1, 1, tzinfo=UTC)
    owner_run = store.start_run(
        "researcher", "documents.search", "a" * 64,
        now=started, workspace_id=OWNER_WORKSPACE_ID, principal_id=None,
    )
    member_run = store.start_run(
        "researcher", "documents.search", "b" * 64,
        now=started, workspace_id="workspace:member", principal_id=None,
    )

    # Recovery touches only the explicitly selected owner workspace.
    assert store.recover_expired_runs(
        now=started + timedelta(seconds=2),
        workspace_id=OWNER_WORKSPACE_ID,
    ) == 1

    with store._connect() as connection:
        statuses = {
            row["id"]: row["status"]
            for row in connection.execute(
                "SELECT id, status FROM agent_runs"
            ).fetchall()
        }

    assert statuses[owner_run] == "failed"
    assert statuses[member_run] == "running"



def test_finish_run_cannot_complete_run_outside_selected_workspace(tmp_path):
    store = _agent_store(
        tmp_path / "workspace.sqlite3",
        worker_id="shared-worker",
        lease_duration_seconds=30,
    )
    _create_agent_workspace(store, "workspace:member")
    started = datetime.now(UTC)
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=started,
        workspace_id="workspace:member",
        principal_id=None,
    )

    with pytest.raises(AgentRunLeaseLost, match="lease"):
        store.finish_run(
            run_id,
            result_digest="b" * 64,
            now=started + timedelta(seconds=1),
            workspace_id=OWNER_WORKSPACE_ID,
        )

    with store._connect() as connection:
        run = connection.execute(
            "SELECT status, workspace_id FROM agent_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        events = connection.execute(
            "SELECT event_type, workspace_id FROM agent_events WHERE run_id = ?",
            (run_id,),
        ).fetchall()

    assert tuple(run) == ("running", "workspace:member")
    assert [tuple(event) for event in events] == [
        ("tool_invocation_started", "workspace:member")
    ]

    store.finish_run(
        run_id,
        result_digest="c" * 64,
        now=started + timedelta(seconds=2),
        workspace_id="workspace:member",
    )
    assert store.list_runs(workspace_id="workspace:member" , principal_id=OWNER_PRINCIPAL_ID)[0]["status"] == "completed"
    assert [
        event["workspace_id"]
        for event in store.list_events(run_id, workspace_id="workspace:member" , principal_id=OWNER_PRINCIPAL_ID)
    ] == ["workspace:member", "workspace:member"]


def test_agent_lease_renewal_requires_matching_workspace(tmp_path):
    store = _agent_store(
        tmp_path / "workspace.sqlite3",
        worker_id="shared-worker",
        lease_duration_seconds=30,
    )
    _create_agent_workspace(store, "workspace:member")
    started = datetime.now(UTC)
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=started,
        workspace_id="workspace:member",
        principal_id=None,
    )

    with pytest.raises(AgentRunLeaseLost, match="lease"):
        store.renew_run_lease(
            run_id,
            now=started + timedelta(seconds=1),
            workspace_id=OWNER_WORKSPACE_ID,
        )

    store.renew_run_lease(
        run_id,
        now=started + timedelta(seconds=2),
        workspace_id="workspace:member",
    )
    run = store.list_runs(workspace_id="workspace:member" , principal_id=OWNER_PRINCIPAL_ID)[0]
    assert run["lease_expires_at"] == (
        started + timedelta(seconds=32)
    ).isoformat()


def test_owned_lease_transaction_requires_matching_workspace(tmp_path):
    store = _agent_store(
        tmp_path / "workspace.sqlite3",
        worker_id="shared-worker",
        lease_duration_seconds=30,
    )
    _create_agent_workspace(store, "workspace:member")
    run_id = store.start_run(
        "researcher",
        "memory.propose",
        "b" * 64,
        workspace_id="workspace:member",
        principal_id=None,
    )

    with pytest.raises(AgentRunLeaseLost, match="lease"), store.owned_lease_transaction(
        run_id, workspace_id=OWNER_WORKSPACE_ID
    ):
        pytest.fail("A mismatched workspace must not acquire the lease transaction")

    with store.owned_lease_transaction(
        run_id, workspace_id="workspace:member"
    ) as connection:
        row = connection.execute(
            "SELECT workspace_id, status FROM agent_runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        assert tuple(row) == ("workspace:member", "running")


def test_agent_run_completion_requires_matching_workspace_without_side_effects(tmp_path):
    store = _agent_store(
        tmp_path / "workspace.sqlite3",
        worker_id="shared-worker",
        lease_duration_seconds=30,
    )
    _create_agent_workspace(store, "workspace:member")
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "c" * 64,
        workspace_id="workspace:member",
        principal_id=None,
    )

    def snapshot():
        with store._connect() as connection:
            return {
                "run": tuple(
                    connection.execute(
                        "SELECT status, finished_at, result_digest, error_code "
                        "FROM agent_runs WHERE id = ?",
                        (run_id,),
                    ).fetchone()
                ),
                "events": connection.execute(
                    "SELECT event_type, workspace_id FROM agent_events "
                    "WHERE run_id = ? ORDER BY occurred_at, id",
                    (run_id,),
                ).fetchall(),
            }

    before = snapshot()
    with pytest.raises(AgentRunLeaseLost, match="another workspace"):
        store.finish_run(
            run_id,
            result_digest="d" * 64,
            workspace_id=OWNER_WORKSPACE_ID,
        )
    after = snapshot()
    assert after["run"] == before["run"]
    assert [tuple(row) for row in after["events"]] == [
        tuple(row) for row in before["events"]
    ]

    store.finish_run(
        run_id,
        result_digest="e" * 64,
        workspace_id="workspace:member",
    )
    completed = store.list_runs(
        workspace_id="workspace:member",
        principal_id=None,
    )[0]
    assert completed["status"] == "completed"



def test_agent_history_hides_personal_private_runs_from_other_workspace_members(tmp_path):
    app, _ = _client(tmp_path)
    store = app.state.agent_runtime.store
    database = tmp_path / "workspace.sqlite3"
    workspace_id = "workspace:agent-history-private"
    author_id = "principal:agent-history-author"
    admin_id = "principal:agent-history-admin"
    _create_agent_workspace(store, workspace_id)
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(database) as connection:
        connection.executemany(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', ?)""",
            [
                (author_id, "Agent history author", now),
                (admin_id, "Agent history admin", now),
            ],
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, ?, 'active', ?)""",
            [
                ("membership:agent-history-author", workspace_id, author_id, "editor", now),
                ("membership:agent-history-admin", workspace_id, admin_id, "admin", now),
            ],
        )
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=workspace_id, principal_id=author_id,
    )

    assert store.list_runs(
        workspace_id=workspace_id, principal_id=author_id
    )[0]["id"] == run_id
    assert store.list_events(
        run_id, workspace_id=workspace_id, principal_id=author_id
    )
    # Neither the workspace Owner nor its Admin can override personal-private authorship.
    assert store.list_runs(workspace_id=workspace_id , principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.list_events(run_id, workspace_id=workspace_id , principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.list_runs(
        workspace_id=workspace_id, principal_id=admin_id
    ) == []
    assert store.list_events(
        run_id, workspace_id=workspace_id, principal_id=admin_id
    ) == []
    assert store.list_runs(
        workspace_id=workspace_id, principal_id=None
    ) == []
    assert store.list_events(
        run_id, workspace_id=workspace_id, principal_id=None
    ) == []


def test_agent_lifecycle_events_retain_private_run_author_on_completion(tmp_path):
    app, _ = _client(tmp_path)
    store = app.state.agent_runtime.store
    author_id = "principal:agent-lifecycle-author"
    database = tmp_path / "workspace.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Agent lifecycle author', 'active', ?)""",
            (author_id, datetime.now(UTC).isoformat()),
        )
    started = datetime.now(UTC) - timedelta(seconds=5)
    run_id = store.start_run(
        "researcher", "documents.search", "b" * 64,
        now=started, principal_id=author_id,
     workspace_id=OWNER_WORKSPACE_ID
    )
    store.finish_run(
        run_id, result_digest="c" * 64,
        now=started + timedelta(seconds=1), workspace_id=OWNER_WORKSPACE_ID,
    )

    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            """SELECT events.event_type, authorship.actor_kind, authorship.actor_id
               FROM agent_events AS events
               JOIN resource_authorship AS authorship
                 ON authorship.resource_type = 'agent_events'
                AND authorship.resource_id = events.id
               WHERE events.run_id = ? ORDER BY events.occurred_at, events.id""",
            (run_id,),
        ).fetchall()

    assert [row[0] for row in rows] == [
        "tool_invocation_started", "tool_invocation_completed"
    ]
    assert all(row[1:] == ("human", author_id) for row in rows)
    assert store.list_events(run_id, principal_id=author_id, workspace_id=OWNER_WORKSPACE_ID)
    assert store.list_events(run_id, principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) == []


def test_recovered_agent_lifecycle_event_retains_private_run_author(tmp_path):
    app, _ = _client(tmp_path)
    store = app.state.agent_runtime.store
    author_id = "principal:agent-recovery-author"
    database = tmp_path / "workspace.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Agent recovery author', 'active', ?)""",
            (author_id, datetime.now(UTC).isoformat()),
        )
    started = datetime.now(UTC) - timedelta(seconds=120)
    run_id = store.start_run(
        "researcher", "documents.search", "d" * 64,
        now=started, principal_id=author_id,
     workspace_id=OWNER_WORKSPACE_ID
    )

    assert store.recover_expired_runs(
        now=datetime.now(UTC), workspace_id=OWNER_WORKSPACE_ID
    ) == 1
    events = store.list_events(run_id, principal_id=author_id, workspace_id=OWNER_WORKSPACE_ID)
    assert [event["event_type"] for event in events] == [
        "tool_invocation_started", "tool_invocation_failed"
    ]
    assert store.list_events(run_id, principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) == []



def test_system_authored_private_agent_history_does_not_bypass_visibility(tmp_path):
    app, _ = _client(tmp_path)
    store = app.state.agent_runtime.store
    database = tmp_path / "workspace.sqlite3"
    run_id = store.start_run(
        "researcher", "documents.search", "e" * 64, principal_id=None,
        workspace_id=OWNER_WORKSPACE_ID,
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'personal_private'
               WHERE (resource_type = 'agent_runs' AND resource_id = ?)
                  OR (resource_type = 'agent_events' AND resource_id IN (
                      SELECT id FROM agent_events WHERE run_id = ?
                  ))""",
            (run_id, run_id),
        )

    # System authorship is not an access-control bypass for private resources.
    assert store.list_runs(principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) == []
    assert store.list_events(run_id, principal_id=OWNER_PRINCIPAL_ID, workspace_id=OWNER_WORKSPACE_ID) == []



def test_agent_tool_result_is_discarded_when_membership_is_revoked_mid_run(tmp_path):
    from humanity_os.workspaces import WorkspaceAccessDenied

    app, _ = _client(tmp_path)
    database = tmp_path / "workspace.sqlite3"
    now = datetime.now(UTC).isoformat()
    principal_id = "principal:agent-revocation-race"
    workspace_id = "workspace:agent-revocation-race"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Agent race requester', 'active', ?)""",
            (principal_id, now),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'agent-revocation-race', 'Agent revocation race',
                         'shared', 'workspace', ?, ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:agent-revocation-race', ?, ?,
                         'editor', 'active', ?)""",
            (workspace_id, principal_id, now),
        )

    runtime = app.state.agent_runtime
    entered = threading.Event()
    release = threading.Event()

    def blocked_search(query, limit=10, **kwargs):
        entered.set()
        if not release.wait(timeout=3):
            raise TimeoutError("test did not release the blocked agent tool")
        return [{"id": "private-result", "title": "Must not be returned"}]

    runtime.documents.search = blocked_search
    with ThreadPoolExecutor(max_workers=1) as executor:
        invocation = executor.submit(
            runtime.invoke,
            "researcher",
            "documents.search",
            {"query": "private"},
            workspace_id=workspace_id,
            principal_id=principal_id,
        )
        assert entered.wait(timeout=2)
        with sqlite3.connect(database) as connection:
            connection.execute(
                """UPDATE workspace_memberships SET status = 'revoked'
                   WHERE workspace_id = ? AND principal_id = ?""",
                (workspace_id, principal_id),
            )
        release.set()
        with pytest.raises(WorkspaceAccessDenied, match="active membership"):
            invocation.result(timeout=3)

    with sqlite3.connect(database) as connection:
        run = connection.execute(
            """SELECT id, status, error_code FROM agent_runs
               WHERE workspace_id = ? ORDER BY started_at DESC LIMIT 1""",
            (workspace_id,),
        ).fetchone()
    assert run is not None
    run_id, status, error_code = run
    assert (status, error_code) == ("failed", "WorkspaceAccessDenied")

    # The failed private run and its events must not become visible to the
    # workspace owner merely because the initiating member was revoked.
    assert runtime.store.list_runs(workspace_id=workspace_id , principal_id=OWNER_PRINCIPAL_ID) == []
    assert runtime.store.list_events(
        run_id=run_id, workspace_id=workspace_id,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []

def test_agent_event_route_does_not_resolve_foreign_workspace_run_id(tmp_path):
    app, client = _client(tmp_path, authenticated=True)
    session_token, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    store = app.state.agent_runtime.store
    workspace_id = "workspace:agent-event-route-isolated"
    _create_agent_workspace(store, workspace_id)

    run_id = store.start_run(
        "researcher",
        "documents.search",
        "f" * 64,
        workspace_id=workspace_id,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    expected_events = store.list_events(
        run_id=run_id,
        workspace_id=workspace_id,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert expected_events

    # A known run ID must not let the owner-default workspace query retrieve
    # events whose parent run belongs to a different workspace.
    owner_scope = client.get(
        "/v1/agents/events",
        params={"run_id": run_id},
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_scope.status_code == 200
    assert owner_scope.json() == {"items": []}

    selected_scope = client.get(
        "/v1/agents/events",
        params={"run_id": run_id},
        headers={"X-Humanity-Workspace": workspace_id},
    )
    assert selected_scope.status_code == 200
    assert selected_scope.json()["items"] == expected_events




def test_agent_document_tools_keep_context_and_citations_within_private_authorship(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime
    database = tmp_path / "workspace.sqlite3"
    workspace_id = "workspace:agent-context-authorship"
    principal_id = "principal:agent-context-requester"
    other_author_id = "principal:agent-context-other-author"
    now = datetime.now(UTC).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Agent context requester', 'active', ?)""",
            (principal_id, now),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Other source author', 'active', ?)""",
            (other_author_id, now),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, 'agent-context-authorship', 'Agent context authorship',
                         'shared', 'workspace', ?, ?)""",
            (workspace_id, OWNER_PRINCIPAL_ID, now),
        )
        connection.executemany(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            [
                ("membership:agent-context-requester", workspace_id, principal_id, now),
                ("membership:agent-context-other-author", workspace_id, other_author_id, now),
            ],
        )

    own_document = runtime.documents.create(
        "own-source.txt",
        "ORBITAL CEDAR reference belongs to the requesting agent member.",
        workspace_id=workspace_id,
        actor_id=principal_id,
    )
    private_document = runtime.documents.create(
        "private-source.txt",
        "ORBITAL CEDAR confidential source belongs to another workspace member.",
        workspace_id=workspace_id,
        actor_id=other_author_id,
    )

    search = runtime.invoke(
        "researcher",
        "documents.search",
        {"query": "ORBITAL CEDAR"},
        workspace_id=workspace_id,
        principal_id=principal_id,
    )
    context = runtime.invoke(
        "researcher",
        "documents.context",
        {"query": "ORBITAL CEDAR", "passage_limit": 5, "max_context_chars": 2_000},
        workspace_id=workspace_id,
        principal_id=principal_id,
    )

    search_results = search["result"]
    assert [item["document_id"] for item in search_results] == [own_document["id"]]
    assert all(item["document_id"] != private_document["id"] for item in search_results)

    passages = context["result"]["passages"]
    assert [item["document_id"] for item in passages] == [own_document["id"]]
    assert all(item["document_id"] != private_document["id"] for item in passages)
    assert all(
        item["chunk_id"] in {chunk["id"] for chunk in own_document["chunks"]}
        for item in passages
    )
    assert context["result"]["processing"] == {
        "model_called": False,
        "external_processing": False,
        "retrieval": "local_lexical",
    }

    with sqlite3.connect(database) as connection:
        authors = connection.execute(
            """SELECT resource_id, actor_id FROM resource_authorship
               WHERE resource_type = 'agent_runs'
                 AND resource_id IN (?, ?)""",
            (search["run_id"], context["run_id"]),
        ).fetchall()
    assert len(authors) == 2
    assert {row[1] for row in authors} == {principal_id}



def test_agent_store_operations_reject_omitted_workspace_before_database_access(
    tmp_path, monkeypatch
):
    store = _agent_store(tmp_path / "agent-required-workspace.sqlite3")

    def unexpected_database_access():
        raise AssertionError("omitted workspace scope must fail before SQLite access")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    omitted_scope_calls = [
        lambda: store.start_run(
            "researcher",
            "documents.search",
            "a" * 64,
            principal_id=OWNER_PRINCIPAL_ID,
        ),
        lambda: store.renew_run_lease("missing"),
        lambda: store.owned_lease_transaction("missing"),
        lambda: store.recover_expired_runs(),
        lambda: store.finish_run("missing"),
        lambda: store.list_runs(principal_id=OWNER_PRINCIPAL_ID),
        lambda: store.list_events(principal_id=OWNER_PRINCIPAL_ID),
    ]
    for call in omitted_scope_calls:
        with pytest.raises(TypeError):
            call()


def test_agent_store_operations_reject_explicit_null_workspace_before_database_access(
    tmp_path, monkeypatch
):
    store = _agent_store(tmp_path / "agent-null-workspace.sqlite3")

    def unexpected_database_access():
        raise AssertionError("null workspace scope must fail before SQLite access")

    monkeypatch.setattr(store, "_connect", unexpected_database_access)
    with pytest.raises(ValueError, match="workspace scope"):
        store.start_run(
            "researcher",
            "documents.search",
            "a" * 64,
            workspace_id=None,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(ValueError, match="workspace scope"):
        store.renew_run_lease("missing", workspace_id=None)
    with pytest.raises(ValueError, match="workspace scope"), store.owned_lease_transaction(
        "missing", workspace_id=None
    ):
        pass
    with pytest.raises(ValueError, match="workspace scope"):
        store.recover_expired_runs(workspace_id=None)
    with pytest.raises(ValueError, match="workspace scope"):
        store.finish_run("missing", workspace_id=None)
    with pytest.raises(ValueError, match="workspace scope"):
        store.list_runs(
            workspace_id=None,
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(ValueError, match="workspace scope"):
        store.list_events(
            workspace_id=None,
            principal_id=OWNER_PRINCIPAL_ID,
        )


def test_agent_invocation_requires_explicit_workspace_and_principal(tmp_path, monkeypatch):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime

    def unexpected_authorization(*args, **kwargs):
        raise AssertionError("invalid agent identity must be rejected before authorization")

    monkeypatch.setattr(runtime, "_assert_workspace_access", unexpected_authorization)
    with pytest.raises(TypeError):
        runtime.invoke(
            "researcher",
            "documents.search",
            {"query": "workspace"},
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(TypeError):
        runtime.invoke(
            "researcher",
            "documents.search",
            {"query": "workspace"},
            workspace_id=OWNER_WORKSPACE_ID,
        )
    with pytest.raises(ValueError, match="explicit workspace scope"):
        runtime.invoke(
            "researcher",
            "documents.search",
            {"query": "workspace"},
            workspace_id=None,
            principal_id=OWNER_PRINCIPAL_ID,
        )
