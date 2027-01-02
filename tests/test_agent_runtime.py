from __future__ import annotations

import hashlib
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
    results.put(store.recover_expired_runs(now=datetime.fromisoformat(recovery_at)))


def _start_run_with_inherited_store(store, results):
    run_id = store.start_run(
        "researcher", "documents.search", "c" * 64, now=datetime.now(UTC)
    )
    results.put((store.worker_id, run_id))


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
    run = app.state.agent_runtime.store.list_runs()[0]
    assert run["status"] == "completed"
    assert run["input_digest"]
    assert run["result_digest"]
    events = app.state.agent_runtime.store.list_events(run_id)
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
    run = app.state.agent_runtime.store.list_runs()[0]
    assert run["status"] == "completed"
    assert [event["event_type"] for event in app.state.agent_runtime.store.list_events(run["id"])] == [
        "tool_invocation_started",
        "tool_invocation_completed",
    ]
    assert "memory.approve" not in {
        item["name"] for item in client.get(
            "/v1/agents/tools", params={"agent_id": "curator"}
        ).json()["items"]
    }



def test_curator_rechecks_membership_at_proposal_commit_after_revocation(
    tmp_path, monkeypatch
):
    """A membership revoked after preflight cannot authorize a proposal commit."""
    database = tmp_path / "workspace.sqlite3"
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime
    editor_principal_id = "principal:proposal-revocation-race"

    with sqlite3.connect(database) as connection:
        created_at = datetime.now(UTC).isoformat()
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Proposal revocation editor', 'active', ?)""",
            (editor_principal_id, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (
                "membership:proposal-revocation-race",
                OWNER_WORKSPACE_ID,
                editor_principal_id,
                created_at,
            ),
        )

    original_start_run = runtime.store.start_run

    def start_run_then_revoke(*args, **kwargs):
        run_id = original_start_run(*args, **kwargs)
        # Revoke only after the run has passed its own pre-write checks. The
        # proposal transaction must independently reject the stale authority.
        with sqlite3.connect(database) as revocation_connection:
            revocation_connection.execute(
                """UPDATE workspace_memberships SET status = 'suspended'
                   WHERE workspace_id = ? AND principal_id = ?""",
                (OWNER_WORKSPACE_ID, editor_principal_id),
            )
        return run_id

    monkeypatch.setattr(runtime.store, "start_run", start_run_then_revoke)
    with sqlite3.connect(database) as connection:
        proposals_before = connection.execute(
            "SELECT * FROM memory_proposals ORDER BY rowid"
        ).fetchall()

    with pytest.raises(PermissionError, match="active workspace membership"):
        runtime.invoke(
            "curator",
            "memory.propose",
            {
                "title": "Must not commit after revocation",
                "content": "Membership was suspended after preflight.",
                "rationale": "The proposal commit boundary must revalidate authority.",
            },
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=editor_principal_id,
        )

    with sqlite3.connect(database) as connection:
        proposals_after = connection.execute(
            "SELECT * FROM memory_proposals ORDER BY rowid"
        ).fetchall()
        membership = connection.execute(
            """SELECT status FROM workspace_memberships
               WHERE workspace_id = ? AND principal_id = ?""",
            (OWNER_WORKSPACE_ID, editor_principal_id),
        ).fetchone()

    assert membership == ("suspended",)
    assert proposals_after == proposals_before
    run = runtime.store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=editor_principal_id
    )[0]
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
    run = app.state.agent_runtime.store.list_runs()[0]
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
        "researcher", "documents.search", "a" * 64, now=started_at
    )
    with sqlite3.connect(database) as connection, pytest.raises(
        sqlite3.IntegrityError, match="append-only"
    ):
        connection.execute(
            "UPDATE agent_events SET event_type = 'forged' WHERE run_id = ?",
            (run_id,),
        )

    observer = AgentRuntimeStore(database, worker_id="worker-b", lease_duration_seconds=30)
    run = observer.list_runs()[0]
    assert run["status"] == "running"
    assert run["worker_id"] == "worker-a"
    assert run["lease_expires_at"] == (started_at + timedelta(seconds=30)).isoformat()
    assert observer.recover_expired_runs(now=started_at + timedelta(seconds=29)) == 0
    assert observer.list_runs(now=started_at + timedelta(seconds=31))[0]["status"] == "running"
    assert observer.recover_expired_runs(now=started_at + timedelta(seconds=31)) == 1
    assert observer.recover_expired_runs(now=started_at + timedelta(seconds=32)) == 0
    with pytest.raises(RuntimeError, match="lease"):
        owner.finish_run(run_id, result_digest="b" * 64, now=started_at + timedelta(seconds=32))

    recovered = observer.list_runs()[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    assert [event["event_type"] for event in observer.list_events(run_id)] == [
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
        "researcher", "documents.search", "a" * 64, now=datetime.now(UTC)
    )

    run = store.list_runs()[0]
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
        "researcher", "documents.search", "a" * 64, now=started_at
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
    assert owner.list_runs(now=recovery_at)[0]["status"] == "failed"
    assert len(owner.list_events(run_id)) == 2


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
    assert parent.list_runs()[0]["id"] == run_id
    assert parent.list_runs()[0]["worker_id"] == child_worker_id
    with pytest.raises(RuntimeError, match="lease"):
        parent.finish_run(run_id, result_digest="d" * 64)


@pytest.mark.parametrize(
    ("offset", "expected_recovered"),
    [
        (timedelta(microseconds=-1), 0),
        (timedelta(0), 1),
        (timedelta(microseconds=1), 1),
    ],
)
def test_lease_recovery_uses_inclusive_expiry_boundary(
    tmp_path, offset, expected_recovered
):
    started_at = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    store = AgentRuntimeStore(
        tmp_path / "lease-boundary.sqlite3",
        worker_id="worker-a",
        lease_duration_seconds=30,
    )
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=started_at,
    )

    expiry = started_at + timedelta(seconds=30)
    recovery_at = expiry + offset

    assert store.recover_expired_runs(now=recovery_at) == expected_recovered
    run = store.list_runs(now=recovery_at)[0]
    if expected_recovered:
        assert run["status"] == "failed"
        assert run["error_code"] == "interrupted"
        assert run["finished_at"] == recovery_at.isoformat()
        assert [event["event_type"] for event in store.list_events(run_id)] == [
            "tool_invocation_started",
            "tool_invocation_failed",
        ]
    else:
        assert run["status"] == "running"
        assert [event["event_type"] for event in store.list_events(run_id)] == [
            "tool_invocation_started"
        ]


def test_lease_renewal_and_finish_reject_exact_expiry(tmp_path):
    started_at = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    expiry = started_at + timedelta(seconds=30)
    store = AgentRuntimeStore(
        tmp_path / "lease-mutation-boundary.sqlite3",
        worker_id="worker-a",
        lease_duration_seconds=30,
    )
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=started_at,
    )

    with pytest.raises(AgentRunLeaseLost, match="lease"):
        store.renew_run_lease(run_id, now=expiry)
    with pytest.raises(AgentRunLeaseLost, match="lease"):
        store.finish_run(run_id, result_digest="b" * 64, now=expiry)

    run = store.list_runs(now=expiry - timedelta(microseconds=1))[0]
    assert run["status"] == "running"
    assert run["lease_expires_at"] == expiry.isoformat()
    assert [event["event_type"] for event in store.list_events(run_id)] == [
        "tool_invocation_started"
    ]


def test_agent_run_lease_can_be_renewed_before_expiry(tmp_path):
    started_at = datetime.now(UTC)
    store = AgentRuntimeStore(
        tmp_path / "workspace.sqlite3", worker_id="worker-a", lease_duration_seconds=30
    )
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64, now=started_at
    )

    store.renew_run_lease(run_id, now=started_at + timedelta(seconds=20))

    run = store.list_runs()[0]
    assert run["lease_expires_at"] == (started_at + timedelta(seconds=50)).isoformat()
    assert store.recover_expired_runs(now=started_at + timedelta(seconds=31)) == 0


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
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda store: store.recover_expired_runs(now=now),
                (worker_a, worker_b),
            )
        )

    assert sum(results) == 1
    assert worker_a.list_runs()[0]["status"] == "failed"
    assert len(worker_a.list_events(run_id)) == 2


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
    run = migrated.list_runs()[0]
    assert "worker_id" in run
    assert "lease_expires_at" in run
    assert "initiating_principal_id" not in run
    with sqlite3.connect(database) as connection:
        run_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(agent_runs)")
        }
        event_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(agent_events)")
        }
    assert "initiating_principal_id" in run_columns
    assert "initiating_principal_id" in event_columns
    assert run["status"] == "failed"
    assert run["error_code"] == "interrupted"


def test_agent_runtime_heartbeat_preserves_a_tool_call_longer_than_its_lease(tmp_path):
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime
    runtime.store.lease_duration_seconds = 1.0
    runtime.store.heartbeat_interval_seconds = 0.05
    entered = threading.Event()
    release = threading.Event()
    renewed = threading.Event()
    original_search = runtime.documents.search
    original_renew = runtime.store.renew_run_lease

    def blocked_search(query, limit=10, **kwargs):
        entered.set()
        if not release.wait(timeout=4):
            raise TimeoutError("test did not release the blocked tool")
        return original_search(query, limit=limit, **kwargs)

    def tracked_renew(run_id, **kwargs):
        original_renew(run_id, **kwargs)
        renewed.set()

    runtime.documents.search = blocked_search
    runtime.store.renew_run_lease = tracked_renew

    with ThreadPoolExecutor(max_workers=1) as executor:
        invocation = executor.submit(
            runtime.invoke, "researcher", "documents.search", {"query": "local"}
        )
        assert entered.wait(timeout=2)
        assert renewed.wait(timeout=2)
        time.sleep(1.1)

        observer = AgentRuntimeStore(
            tmp_path / "workspace.sqlite3", worker_id="observer", lease_duration_seconds=30
        )
        assert observer.list_runs()[0]["status"] == "running"
        release.set()
        result = invocation.result(timeout=3)

    assert result["run_id"] == observer.list_runs()[0]["id"]
    assert observer.list_runs()[0]["status"] == "completed"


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
    assert restored.list_runs()[0]["id"] == invocation.json()["run_id"]
    assert len(restored.list_events(invocation.json()["run_id"])) == 2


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
    )
    export_path = tmp_path / "running-agent.json"
    export_path.write_text(
        json.dumps(KnowledgeStore(source).export_workspace()), encoding="utf-8"
    )

    target = tmp_path / "target.sqlite3"
    app = create_app(str(target), allow_unauthenticated_local=True)
    client = TestClient(app, client=("127.0.0.1", 50000))
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "safety.sqlite3")
    # Imported in-flight runs have no live worker lease; maintenance recovery is explicit.
    assert app.state.agent_runtime.store.recover_expired_runs() == 1

    response = client.get("/v1/agents/runs")
    imported = next(item for item in response.json()["items"] if item["id"] == run_id)
    assert imported["status"] == "failed"
    assert imported["error_code"] == "interrupted"
    assert [
        event["event_type"]
        for event in app.state.agent_runtime.store.list_events(run_id)
    ] == ["tool_invocation_started", "tool_invocation_failed"]


def test_agent_run_initiator_is_retained_on_completion_and_recovery_events(tmp_path):
    database = tmp_path / "agent-initiator.sqlite3"
    store = AgentRuntimeStore(database, worker_id="worker-a", lease_duration_seconds=30)

    completed_id = store.start_run("researcher", "documents.search", "a" * 64)
    store.finish_run(completed_id, result_digest="b" * 64)

    recovered_at = datetime.now(UTC)
    interrupted_id = store.start_run(
        "researcher",
        "documents.search",
        "c" * 64,
        now=recovered_at - timedelta(seconds=60),
    )
    assert store.recover_expired_runs(now=recovered_at) == 1

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        completed = connection.execute(
            """SELECT initiating_principal_id FROM agent_events
               WHERE run_id = ? ORDER BY occurred_at DESC LIMIT 1""",
            (completed_id,),
        ).fetchone()
        recovered = connection.execute(
            """SELECT initiating_principal_id FROM agent_events
               WHERE run_id = ? AND event_type = 'tool_invocation_failed'""",
            (interrupted_id,),
        ).fetchone()

    assert completed["initiating_principal_id"] == OWNER_PRINCIPAL_ID
    assert recovered["initiating_principal_id"] == OWNER_PRINCIPAL_ID

    assert "initiating_principal_id" not in store.list_runs()[0]
    assert all(
        "initiating_principal_id" not in event
        for event in store.list_events(run_id=completed_id)
    )


def test_agent_initiator_metadata_is_excluded_from_portable_workspace_export(tmp_path):
    database = tmp_path / "agent-portable-initiator.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    run_id = app.state.agent_runtime.store.start_run(
        "researcher", "documents.search", "a" * 64
    )
    exported = KnowledgeStore(database).export_workspace()

    assert exported["tables"]["agent_runs"][0]["id"] == run_id
    assert "initiating_principal_id" not in exported["tables"]["agent_runs"][0]
    assert all(
        "initiating_principal_id" not in event
        for event in exported["tables"]["agent_events"]
    )


def test_agent_events_are_bounded_and_run_completion_is_single_use(tmp_path):
    store = AgentRuntimeStore(tmp_path / "agent-audit.sqlite3")
    run_id = store.start_run("researcher", "knowledge.search", "a" * 64)
    store.finish_run(run_id, result_digest="b" * 64)

    with pytest.raises(ValueError, match="already finished"):
        store.finish_run(run_id, result_digest="c" * 64)

    assert len(store.list_events(run_id=run_id, limit=1)) == 1
    assert len(store.list_events(run_id=run_id, limit=2)) == 2
    with pytest.raises(ValueError, match="event limit"):
        store.list_events(run_id=run_id, limit=101)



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

    def start_expired_run(agent_id, tool_name, input_digest, *, now=None):
        return original_start_run(
            agent_id,
            tool_name,
            input_digest,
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
    assert all(store.list_runs() == [] for store in stores)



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
        )

    assert runtime.memory.list_proposals() == []
    run = runtime.store.list_runs()[0]
    assert run["status"] == "running"
    assert [event["event_type"] for event in runtime.store.list_events(run["id"])] == [
        "tool_invocation_started"
    ]

    recovered_at = datetime.now(UTC) + timedelta(seconds=120)
    assert runtime.store.recover_expired_runs(now=recovered_at) == 1
    recovered = runtime.store.list_runs(now=recovered_at)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    assert [event["event_type"] for event in runtime.store.list_events(run["id"])] == [
        "tool_invocation_started",
        "tool_invocation_failed",
    ]


def test_listing_expired_agent_runs_does_not_recover_or_write_events(tmp_path):
    database = tmp_path / "read-only-run-list.sqlite3"
    started_at = datetime.now(UTC)
    store = AgentRuntimeStore(
        database, worker_id="worker-read-only", lease_duration_seconds=30
    )
    run_id = store.start_run(
        "researcher",
        "documents.search",
        "1" * 64,
        now=started_at,
    )
    expired_at = started_at + timedelta(seconds=31)

    listed = store.list_runs(now=expired_at)

    assert len(listed) == 1
    assert listed[0]["id"] == run_id
    assert listed[0]["status"] == "running"
    assert [event["event_type"] for event in store.list_events(run_id)] == [
        "tool_invocation_started"
    ]

    # Recovery remains an explicit maintenance operation, not a GET/list side effect.
    assert store.recover_expired_runs(now=expired_at) == 1
    recovered = store.list_runs(now=expired_at)
    assert recovered[0]["status"] == "failed"
    assert [event["event_type"] for event in store.list_events(run_id)] == [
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
    )
    expired_at = started_at + timedelta(seconds=31)

    with pytest.raises(AgentRunLeaseLost, match="lease"):
        owner.renew_run_lease(run_id, now=expired_at)

    assert observer.recover_expired_runs(now=expired_at) == 1
    recovered = observer.list_runs(now=expired_at)[0]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "interrupted"
    with pytest.raises(AgentRunLeaseLost, match="lease"):
        owner.renew_run_lease(run_id, now=expired_at + timedelta(seconds=1))
    assert len(observer.list_events(run_id)) == 2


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


def test_document_agent_tools_preserve_initiating_principal_for_private_sources(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    app, _ = _client(tmp_path)
    store = app.state.document_store
    private_document = store.create(
        "owner-private-agent.txt",
        "Helium private agent context belongs only to the owner.",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    other_principal = "principal:agent-not-document-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Agent Reader', 'active', '2026-12-09T00:00:00+00:00')""",
            (other_principal,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:local-owner', ?, 'editor', 'active',
                   '2026-12-09T00:00:00+00:00')""",
            ("membership:" + other_principal, other_principal),
        )

    runtime = app.state.agent_runtime
    search = runtime.invoke(
        "researcher",
        "documents.search",
        {"query": "helium private"},
        workspace_id="workspace:local-owner",
        principal_id=other_principal,
    )
    context = runtime.invoke(
        "researcher",
        "documents.context",
        {"query": "helium private", "passage_limit": 5, "max_context_chars": 8_000},
        workspace_id="workspace:local-owner",
        principal_id=other_principal,
    )

    assert search["result"] == []
    assert context["result"]["passages"] == []
    owner_search = runtime.invoke(
        "researcher",
        "documents.search",
        {"query": "helium private"},
        workspace_id="workspace:local-owner",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert owner_search["result"][0]["document_id"] == private_document["id"]


def test_curator_cannot_reference_another_principals_private_source(tmp_path):
    app, _ = _client(tmp_path)
    database = tmp_path / "workspace.sqlite3"
    private_document = app.state.document_store.create(
        "private-proposal-source.txt",
        "A private source that another workspace member must not cite.",
        actor_id=OWNER_PRINCIPAL_ID,
    )
    other_principal = "principal:agent-proposal-reader"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Proposal Reader', 'active', ?)""",
            (other_principal, datetime.now(UTC).isoformat()),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:local-owner', ?, 'editor', 'active', ?)""",
            ("membership:" + other_principal, other_principal, datetime.now(UTC).isoformat()),
        )

    runtime = app.state.agent_runtime
    arguments = {
        "title": "Private source proposal",
        "content": "A summary supplied by the caller.",
        "rationale": "Verify source access is checked independently of workspace membership.",
        "source_document_id": private_document["id"],
        "source_chunk_id": private_document["chunks"][0]["id"],
    }

    with pytest.raises(LookupError, match="Source document chunk was not found"):
        runtime.invoke(
            "curator",
            "memory.propose",
            arguments,
            workspace_id="workspace:local-owner",
            principal_id=other_principal,
        )

    assert runtime.memory.list_proposals(
        workspace_id="workspace:local-owner", principal_id=other_principal
    ) == []
    failed_run = runtime.store.list_runs(
        workspace_id="workspace:local-owner", principal_id=other_principal
    )[0]
    assert failed_run["status"] == "failed"
    failed_events = runtime.store.list_events(
        failed_run["id"],
        workspace_id="workspace:local-owner",
        principal_id=other_principal,
    )
    with sqlite3.connect(database) as connection:
        event_author = connection.execute(
            """SELECT actor_id FROM resource_authorship
               WHERE resource_type = 'agent_events' AND resource_id = ?""",
            (failed_events[0]["id"],),
        ).fetchone()
    assert event_author == (other_principal,)

    owner_result = runtime.invoke(
        "curator",
        "memory.propose",
        arguments,
        workspace_id="workspace:local-owner",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert owner_result["result"]["status"] == "pending_review"

def test_agent_run_and_event_lists_enforce_personal_private_authorship(tmp_path):
    database = tmp_path / "private-agent-history.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    store = app.state.agent_runtime.store
    other_principal = "principal:agent-history-reader"
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'History Reader', 'active', ?)""",
            (other_principal, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, 'workspace:local-owner', ?, 'editor', 'active', ?)""",
            ("membership:" + other_principal, other_principal, now),
        )

    owner_run = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )
    member_run = store.start_run(
        "researcher", "documents.search", "b" * 64,
        workspace_id="workspace:local-owner", principal_id=other_principal,
    )
    store.finish_run(owner_run, result_digest="c" * 64)
    store.finish_run(member_run, result_digest="d" * 64)

    assert {row["id"] for row in store.list_runs(
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )} == {owner_run}
    assert {row["id"] for row in store.list_runs(
        workspace_id="workspace:local-owner", principal_id=other_principal,
    )} == {member_run}
    assert {row["run_id"] for row in store.list_events(
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )} == {owner_run}
    assert {row["run_id"] for row in store.list_events(
        workspace_id="workspace:local-owner", principal_id=other_principal,
    )} == {member_run}

    assert store.list_runs(
        workspace_id="workspace:local-owner", principal_id=None,
    ) == []
    assert store.list_runs(
        workspace_id="workspace:local-owner", principal_id="principal:other",
    ) == []
    # A legacy owner-local runtime database has no per-resource authorship
    # metadata; preserve owner access while denying anonymous/member reads.
    assert len(store.list_runs(
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )) == 1
    assert store.list_events(
        workspace_id="workspace:local-owner", principal_id=None,
    ) == []


def test_agent_history_fails_closed_for_all_principals_without_authorship_registry(tmp_path):
    database = tmp_path / "missing-agent-authorship.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    store = app.state.agent_runtime.store
    run_id = store.start_run(
        "researcher", "documents.search", "e" * 64,
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )
    store.finish_run(run_id, result_digest="f" * 64)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    for principal_id in ("principal:other", OWNER_PRINCIPAL_ID):
        with pytest.raises(PermissionError, match="resource authorship registry"):
            store.list_runs(
                workspace_id="workspace:local-owner", principal_id=principal_id,
            )
        with pytest.raises(PermissionError, match="resource authorship registry"):
            store.list_events(
                workspace_id="workspace:local-owner", principal_id=principal_id,
            )


def test_agent_history_preserves_true_pre_workspace_legacy_owner_reads(tmp_path):
    store = AgentRuntimeStore(tmp_path / "legacy-agent-history.sqlite3")
    run_id = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )
    store.finish_run(run_id, result_digest="b" * 64)

    assert len(store.list_runs(principal_id=OWNER_PRINCIPAL_ID)) == 1
    assert len(store.list_events(
        run_id=run_id, principal_id=OWNER_PRINCIPAL_ID,
    )) == 2
    assert store.list_runs(principal_id="principal:other") == []
    assert store.list_events(
        run_id=run_id, principal_id="principal:other",
    ) == []

def test_expired_agent_run_recovery_is_scoped_to_selected_workspace(tmp_path):
    database = tmp_path / "workspace-scoped-agent-recovery.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    store = app.state.agent_runtime.store
    now = datetime.now(UTC).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (
                   'workspace:isolated', 'isolated', 'Isolated', 'shared',
                   'workspace', ?, ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (
                   'membership:owner-isolated-recovery', 'workspace:isolated', ?,
                   'owner', 'active', ?
               )""",
            (OWNER_PRINCIPAL_ID, now),
        )

    owner_run = store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )
    isolated_run = store.start_run(
        "researcher", "documents.search", "b" * 64,
        workspace_id="workspace:isolated", principal_id=OWNER_PRINCIPAL_ID,
    )
    expired_at = "2020-01-01T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE agent_runs SET lease_expires_at = ? WHERE id IN (?, ?)",
            (expired_at, owner_run, isolated_run),
        )

    assert store.recover_expired_runs(
        now=datetime(2026, 12, 14, tzinfo=UTC),
        workspace_id="workspace:isolated",
    ) == 1

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        statuses = {
            row["id"]: row["status"]
            for row in connection.execute(
                "SELECT id, status FROM agent_runs WHERE id IN (?, ?)",
                (owner_run, isolated_run),
            )
        }
        recovery_events = connection.execute(
            """SELECT run_id, workspace_id, details
               FROM agent_events
               WHERE event_type = 'tool_invocation_failed'
               ORDER BY run_id"""
        ).fetchall()

    assert statuses == {owner_run: "running", isolated_run: "failed"}
    assert len(recovery_events) == 1
    assert recovery_events[0]["run_id"] == isolated_run
    assert recovery_events[0]["workspace_id"] == "workspace:isolated"

def test_agent_history_combines_workspace_and_private_authorship_filters(tmp_path):
    app, _ = _client(tmp_path)
    database = tmp_path / "workspace.sqlite3"
    store = app.state.agent_runtime.store
    member = "principal:agent-private-second-workspace"
    second_workspace = "workspace:agent-private-second"
    now = datetime.now(UTC).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Second Workspace Agent Owner', 'active', ?)""",
            (member, now),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'agent-private-second', 'Agent Private Second',
                         'shared', 'workspace', ?, ?)""",
            (second_workspace, member, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:agent-private-second-owner', ?, ?,
                         'owner', 'active', ?)""",
            (second_workspace, member, now),
        )

    owner_run = store.start_run(
        "researcher", "documents.search", "1" * 64,
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )
    member_run = store.start_run(
        "researcher", "documents.search", "2" * 64,
        workspace_id=second_workspace, principal_id=member,
    )
    store.finish_run(
        owner_run, result_digest="3" * 64, workspace_id="workspace:local-owner"
    )
    store.finish_run(
        member_run, result_digest="4" * 64, workspace_id=second_workspace
    )

    assert [row["id"] for row in store.list_runs(
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )] == [owner_run]
    assert [row["id"] for row in store.list_runs(
        workspace_id=second_workspace, principal_id=member,
    )] == [member_run]

    # Neither workspace scope nor authorship can be substituted independently.
    assert store.list_runs(
        workspace_id="workspace:local-owner", principal_id=member,
    ) == []
    assert store.list_runs(
        workspace_id=second_workspace, principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert {
        row["run_id"] for row in store.list_events(
            workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
        )
    } == {owner_run}
    assert {
        row["run_id"] for row in store.list_events(
            workspace_id=second_workspace, principal_id=member,
        )
    } == {member_run}
    assert store.list_events(
        workspace_id="workspace:local-owner", principal_id=member,
    ) == []
    assert store.list_events(
        workspace_id=second_workspace, principal_id=OWNER_PRINCIPAL_ID,
    ) == []


def test_agent_event_route_does_not_resolve_known_foreign_workspace_run(tmp_path):
    database = tmp_path / "foreign-agent-event-route.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50910))
    second_workspace = "workspace:agent-event-route"
    now = datetime.now(UTC).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'agent-event-route', 'Agent Event Route', 'shared',
                         'workspace', ?, ?)""",
            (second_workspace, OWNER_PRINCIPAL_ID, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:agent-event-route', ?, ?, 'owner', 'active', ?)""",
            (second_workspace, OWNER_PRINCIPAL_ID, now),
        )

    run_id = app.state.agent_runtime.store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        workspace_id=second_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    app.state.agent_runtime.store.finish_run(
        run_id, result_digest="b" * 64, workspace_id=second_workspace
    )
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    client.headers.update({"X-CSRF-Token": csrf_token})

    # The same principal can see the run while the second workspace is selected.
    client.headers["X-Humanity-Workspace"] = second_workspace
    second_workspace_events = client.get(
        "/v1/agents/events", params={"run_id": run_id}
    )
    assert second_workspace_events.status_code == 200
    assert {item["run_id"] for item in second_workspace_events.json()["items"]} == {run_id}

    # Knowing the run ID must not bypass the selected workspace boundary.
    client.headers["X-Humanity-Workspace"] = "workspace:local-owner"
    foreign_events = client.get("/v1/agents/events", params={"run_id": run_id})
    assert foreign_events.status_code == 200
    assert foreign_events.json()["items"] == []
    assert client.get("/v1/agents/runs").json()["items"] == []


def test_agent_run_listing_rejects_explicitly_unscoped_workspace(tmp_path):
    store = AgentRuntimeStore(tmp_path / "unscoped-runs.sqlite3")
    store.start_run(
        "researcher", "documents.search", "d" * 64,
        workspace_id="workspace:second",
    )

    run = store.start_run("researcher", "documents.search", "d" * 64)

    assert store.list_runs(workspace_id=None) == []
    assert store.list_events(run_id=run, workspace_id=None) == []
    assert len(store.list_runs()) == 1
    assert len(store.list_events(run_id=run)) == 1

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
        )


@pytest.mark.parametrize("agent_id", ["researcher", "curator"])
@pytest.mark.parametrize(
    "tool_name",
    [
        "workspace.invite",
        "workspace.membership.grant",
        "workspace.role.change",
        "workspace.capability.grant",
        "workspace.switch",
        "memory.approve",
    ],
)
def test_agents_cannot_invoke_workspace_administration_or_approval_tools(
    tmp_path, agent_id, tool_name
):
    app, client = _client(tmp_path)
    database = tmp_path / "workspace.sqlite3"
    runtime = app.state.agent_runtime

    exposed_tools = {
        item["name"]
        for item in client.get(
            "/v1/agents/tools", params={"agent_id": agent_id}
        ).json()["items"]
    }
    assert tool_name not in exposed_tools

    protected_tables = (
        "workspace_memberships",
        "workspace_invitations",
        "workspace_capability_grants",
        "auth_audit_events",
        "memory_proposals",
        "memory_items",
        "memory_events",
    )

    def protected_state():
        with sqlite3.connect(database) as connection:
            return {
                table: connection.execute(
                    f"SELECT * FROM {table} ORDER BY rowid"
                ).fetchall()
                for table in protected_tables
            }

    protected_before = protected_state()
    runs_before = runtime.store.list_runs()
    events_before = runtime.store.list_events()

    # Exercise the public HTTP entry point as well as the runtime service
    # directly: route authorization alone must not be the only barrier.
    response = client.post(
        f"/v1/agents/{agent_id}/invoke",
        json={"tool_name": tool_name, "arguments": {}},
    )
    assert response.status_code == 403
    assert runtime.store.list_runs() == runs_before
    assert runtime.store.list_events() == events_before
    assert protected_state() == protected_before

    with pytest.raises(PermissionError, match="not granted"):
        runtime.invoke(agent_id, tool_name, {})

    assert runtime.store.list_runs() == runs_before
    assert runtime.store.list_events() == events_before
    assert protected_state() == protected_before

@pytest.mark.parametrize(
    ("version_value", "expected_storage_class"),
    [
        pytest.param(5.5, "real", id="fractional-real"),
        pytest.param(sqlite3.Binary(b"5"), "blob", id="numeric-blob"),
    ],
)
def test_agent_history_fails_closed_on_non_integer_migration_version_storage_class(
    tmp_path, version_value, expected_storage_class
):
    database = tmp_path / "non-integer-agent-authorship-marker.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    store = app.state.agent_runtime.store
    run_id = store.start_run(
        "researcher", "documents.search", "e" * 64,
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )
    store.finish_run(run_id, result_digest="f" * 64)

    with sqlite3.connect(database) as connection:
        # Rebuild the migration ledger without its INTEGER PRIMARY KEY
        # constraint to model a structurally damaged/corrupt ledger. The
        # production schema's rowid alias correctly rejects these values.
        rows = connection.execute(
            "SELECT version, name, applied_at FROM schema_migrations"
        ).fetchall()
        connection.execute("DROP TABLE schema_migrations")
        connection.execute(
            "CREATE TABLE schema_migrations(version, name, applied_at)"
        )
        connection.executemany(
            "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            [
                (
                    version_value if version == 5 else version,
                    name,
                    applied_at,
                )
                for version, name, applied_at in rows
            ],
        )
        storage_class = connection.execute(
            "SELECT typeof(version) FROM schema_migrations WHERE name = ?",
            ("resource_authorship_registry",),
        ).fetchone()[0]
        assert storage_class == expected_storage_class

    for principal_id in ("principal:other", OWNER_PRINCIPAL_ID):
        with pytest.raises(
            PermissionError, match="integer resource authorship migration versions"
        ):
            store.list_runs(
                workspace_id="workspace:local-owner", principal_id=principal_id,
            )
        with pytest.raises(
            PermissionError, match="integer resource authorship migration versions"
        ):
            store.list_events(
                workspace_id="workspace:local-owner", principal_id=principal_id,
            )


@pytest.mark.parametrize("marker_damage", ["missing", "renamed"])
def test_agent_history_fails_closed_when_authorship_migration_marker_is_damaged(
    tmp_path, marker_damage
):
    database = tmp_path / f"damaged-agent-authorship-marker-{marker_damage}.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    store = app.state.agent_runtime.store
    run_id = store.start_run(
        "researcher", "documents.search", "c" * 64,
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
    )
    store.finish_run(run_id, result_digest="d" * 64)

    with sqlite3.connect(database) as connection:
        if marker_damage == "missing":
            cursor = connection.execute(
                "DELETE FROM schema_migrations WHERE version = 5"
            )
        else:
            cursor = connection.execute(
                "UPDATE schema_migrations SET name = ? WHERE version = 5",
                ("unexpected_migration_name",),
            )
        assert cursor.rowcount == 1
        assert connection.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'resource_authorship'"
        ).fetchone() is not None

    for principal_id in ("principal:other", OWNER_PRINCIPAL_ID):
        with pytest.raises(PermissionError, match="migration marker"):
            store.list_runs(
                workspace_id="workspace:local-owner", principal_id=principal_id,
            )
        with pytest.raises(PermissionError, match="migration marker"):
            store.list_events(
                workspace_id="workspace:local-owner", principal_id=principal_id,
            )



@pytest.mark.parametrize(
    (
        "workspace_id",
        "principal_id",
        "membership_status",
        "principal_status",
        "principal_kind",
    ),
    [
        ("workspace:foreign-agent", OWNER_PRINCIPAL_ID, "active", "active", "human"),
        ("workspace:foreign-agent", "principal:foreign-agent", "suspended", "active", "human"),
        ("workspace:foreign-agent", "principal:foreign-agent", "active", "suspended", "human"),
        ("workspace:missing-agent", "principal:foreign-agent", "active", "active", "human"),
        ("workspace:foreign-agent", "principal:foreign-agent", "active", "active", "service"),
    ],
)
def test_agent_runtime_direct_service_requires_active_membership_before_side_effects(
    tmp_path,
    workspace_id,
    principal_id,
    membership_status,
    principal_status,
    principal_kind,
):
    database = tmp_path / "agent-service-membership-boundary.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    runtime = app.state.agent_runtime
    now = datetime.now(UTC).isoformat()
    foreign_workspace = "workspace:foreign-agent"
    foreign_principal = "principal:foreign-agent"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, ?, 'Foreign Owner', ?, ?)""",
            (foreign_principal, principal_kind, principal_status, now),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'foreign-agent', 'Foreign Agent', 'shared', 'workspace', ?, ?)""",
            (foreign_workspace, foreign_principal, now),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:foreign-agent', ?, ?, 'editor', ?, ?)""",
            (foreign_workspace, foreign_principal, membership_status, now),
        )

    protected_tables = (
        "agent_runs",
        "agent_events",
        "workspace_memberships",
        "workspace_invitations",
        "workspace_capability_grants",
        "auth_audit_events",
        "memory_proposals",
        "memory_items",
        "memory_events",
    )
    protected_before = {
        table: _table_rows(database, table) for table in protected_tables
    }
    with pytest.raises(PermissionError, match="active workspace membership"):
        runtime.invoke(
            "researcher",
            "knowledge.search",
            {"query": "private"},
            workspace_id=workspace_id,
            principal_id=principal_id,
        )

    assert {
        table: _table_rows(database, table) for table in protected_tables
    } == protected_before


@pytest.mark.parametrize(
    ("workspace_id", "principal_id", "error_match"),
    [
        (None, OWNER_PRINCIPAL_ID, "active workspace membership"),
        ("", OWNER_PRINCIPAL_ID, "active workspace membership"),
        ("workspace:local-owner", None, "authenticated human principal"),
        ("workspace:local-owner", "", "authenticated human principal"),
    ],
)
def test_agent_runtime_missing_identity_context_denied_before_run_creation(
    tmp_path, workspace_id, principal_id, error_match
):
    """Internal callers cannot omit either half of the invocation identity."""
    database = tmp_path / "agent-missing-identity-context.sqlite3"
    app = create_app(str(database), allow_unauthenticated_local=True)
    runtime = app.state.agent_runtime
    protected_tables = (
        "agent_runs",
        "agent_events",
        "memory_proposals",
        "memory_items",
        "memory_events",
    )
    protected_before = {
        table: _table_rows(database, table) for table in protected_tables
    }

    with pytest.raises(PermissionError, match=error_match):
        runtime.invoke(
            "researcher",
            "knowledge.search",
            {"query": "private"},
            workspace_id=workspace_id,
            principal_id=principal_id,
        )

    assert {
        table: _table_rows(database, table) for table in protected_tables
    } == protected_before


def _table_rows(database, table):
    with sqlite3.connect(database) as connection:
        return connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()


@pytest.mark.parametrize(
    "tool_name",
    [
        "workspace.invite",
        "workspace.membership.grant",
        "workspace.role.change",
        "workspace.capability.grant",
        "workspace.switch",
        "memory.approve",
    ],
)
def test_agent_dispatcher_rejects_admin_tools_even_if_profile_allowlist_is_misconfigured(
    tmp_path, monkeypatch, tool_name
):
    """The dispatch implementation is a second boundary, not just the profile list."""
    from humanity_os.agent_runtime import AGENT_PROFILES

    database = tmp_path / "workspace.sqlite3"
    app, _ = _client(tmp_path)
    runtime = app.state.agent_runtime

    protected_tables = (
        "workspace_memberships",
        "workspace_invitations",
        "workspace_capability_grants",
        "auth_audit_events",
        "memory_proposals",
        "memory_items",
        "memory_events",
    )

    def protected_state():
        with sqlite3.connect(database) as connection:
            return {
                table: connection.execute(
                    f"SELECT * FROM {table} ORDER BY rowid"
                ).fetchall()
                for table in protected_tables
            }

    before = protected_state()
    # Simulate a future profile/configuration regression. The dispatcher must
    # still refuse the operation because no administrative handler is registered.
    monkeypatch.setitem(
        AGENT_PROFILES["researcher"],
        "tools",
        [*AGENT_PROFILES["researcher"]["tools"], tool_name],
    )

    with pytest.raises(PermissionError, match="not registered"):
        runtime.invoke("researcher", tool_name, {})

    assert protected_state() == before
    runs = runtime.store.list_runs()
    assert len(runs) == 1
    assert runs[0]["status"] == "failed"
    assert runs[0]["error_code"] == "PermissionError"

@pytest.mark.parametrize(
    ("agent_id", "tool_name"),
    [
        (agent_id, tool_name)
        for agent_id in ("researcher", "curator")
        for tool_name in (
            "workspace.invite",
            "workspace.membership.update",
            "workspace.membership.role",
            "workspace.capability.grant",
            "workspace.switch",
            "memory.approve",
        )
    ],
)
def test_agents_cannot_grant_membership_roles_or_approval_authority(
    tmp_path, agent_id, tool_name
):
    app, client = _client(tmp_path)

    response = client.post(
        f"/v1/agents/{agent_id}/invoke",
        json={"tool_name": tool_name, "arguments": {}},
    )

    assert response.status_code == 403
    assert app.state.agent_runtime.store.list_runs() == []
    assert app.state.agent_runtime.store.list_events() == []



def test_revoked_member_history_is_limited_to_their_own_agent_records(tmp_path):
    """Revocation hides other workspace history but preserves authored history."""
    database = tmp_path / "agent-history-membership-scope.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    member_id = "principal:agent-history-member"
    created_at = datetime.now(UTC).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'History Member', 'active', ?)""",
            (member_id, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'viewer', 'active', ?)""",
            ("membership:agent-history-member", OWNER_WORKSPACE_ID, member_id, created_at),
        )

    owner_run_id = store.start_run(
        "researcher", "knowledge.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE resource_type IN ('agent_runs', 'agent_events')
                 AND resource_id IN (
                     SELECT id FROM agent_runs WHERE id = ?
                     UNION
                     SELECT id FROM agent_events WHERE run_id = ?
                 )""",
            (owner_run_id, owner_run_id),
        )

    # While membership is active, workspace-visible history is available.
    assert any(
        item["id"] == owner_run_id
        for item in store.list_runs(workspace_id=OWNER_WORKSPACE_ID, principal_id=member_id)
    )
    assert store.list_events(
        owner_run_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=member_id
    )

    member_run_id = store.start_run(
        "researcher", "knowledge.search", "b" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=member_id,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE workspace_memberships SET status = 'suspended'
               WHERE workspace_id = ? AND principal_id = ?""",
            (OWNER_WORKSPACE_ID, member_id),
        )

    runs = store.list_runs(workspace_id=OWNER_WORKSPACE_ID, principal_id=member_id)
    assert [item["id"] for item in runs] == [member_run_id]
    assert store.list_events(
        owner_run_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=member_id
    ) == []
    own_events = store.list_events(
        member_run_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=member_id
    )
    assert len(own_events) == 1
    assert own_events[0]["run_id"] == member_run_id


def test_active_non_member_cannot_read_workspace_visible_agent_history(tmp_path):
    """An active human without membership sees no other member's workspace history."""
    database = tmp_path / "agent-history-active-nonmember.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    nonmember_id = "principal:agent-history-active-nonmember"
    created_at = datetime.now(UTC).isoformat()

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Active Non-member', 'active', ?)""",
            (nonmember_id, created_at),
        )

    owner_run_id = store.start_run(
        "researcher", "knowledge.search", "c" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE resource_type IN ('agent_runs', 'agent_events')
                 AND resource_id IN (
                     SELECT id FROM agent_runs WHERE id = ?
                     UNION
                     SELECT id FROM agent_events WHERE run_id = ?
                 )""",
            (owner_run_id, owner_run_id),
        )

    # The owner retains access; an active principal with no membership does not.
    assert any(
        item["id"] == owner_run_id
        for item in store.list_runs(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
        )
    )
    assert store.list_events(
        owner_run_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=nonmember_id
    ) == []
    assert store.list_events(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=nonmember_id
    ) == []


def test_portable_import_rejects_forged_agent_audit_metadata_before_replacement(tmp_path):
    source = tmp_path / "agent-import-source.sqlite3"
    source_app = create_app(str(source), allow_unauthenticated_local=True)
    source_store = source_app.state.agent_runtime.store
    run_id = source_store.start_run(
        "researcher", "documents.search", "a" * 64,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    source_store.finish_run(run_id, result_digest="b" * 64)
    exported = KnowledgeStore(source).export_workspace()
    start_event = next(
        event for event in exported["tables"]["agent_events"]
        if event["run_id"] == run_id and event["event_type"] == "tool_invocation_started"
    )
    start_details = json.loads(start_event["details"])
    start_details["principal_id"] = OWNER_PRINCIPAL_ID
    start_event["details"] = json.dumps(start_details, sort_keys=True)

    unsigned = {key: value for key, value in exported.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    exported["integrity"]["canonical_document_sha256"] = hashlib.sha256(
        canonical
    ).hexdigest()
    export_path = tmp_path / "forged-agent-export.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")

    target = tmp_path / "agent-import-target.sqlite3"
    target_app = create_app(str(target), allow_unauthenticated_local=True)
    target_client = TestClient(target_app, client=("127.0.0.1", 50000))
    sentinel = target_client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Import preflight sentinel",
            "content": "TARGET-DATABASE-MUST-REMAIN-UNCHANGED",
        },
    )
    assert sentinel.status_code == 201, sentinel.text
    safety = tmp_path / "agent-import-safety.sqlite3"

    with pytest.raises(ValueError, match="unsupported or raw detail fields"):
        KnowledgeStore(target).import_workspace(export_path, safety)

    assert not safety.exists()
    assert list(tmp_path.glob(".agent-import-target.sqlite3.import-*")) == []
    with sqlite3.connect(target) as connection:
        assert connection.execute("SELECT id FROM knowledge").fetchall() == [
            (sentinel.json()["id"],)
        ]
        assert connection.execute("SELECT id FROM agent_runs").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []



def test_portable_import_rejects_forged_agent_worker_lease_metadata(tmp_path):
    source = tmp_path / "source.sqlite3"
    source_store = AgentRuntimeStore(
        source, worker_id="legitimate-source-worker", lease_duration_seconds=30
    )
    source_store.start_run(
        "researcher",
        "documents.search",
        "a" * 64,
        now=datetime.now(UTC),
    )
    exported = KnowledgeStore(source).export_workspace()
    run_row = exported["tables"]["agent_runs"][0]
    run_row["worker_id"] = "attacker-controlled-worker"
    run_row["lease_expires_at"] = (datetime.now(UTC) + timedelta(days=365)).isoformat()

    unsigned = {key: value for key, value in exported.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    exported["integrity"]["canonical_document_sha256"] = hashlib.sha256(
        canonical
    ).hexdigest()

    export_path = tmp_path / "forged-agent-export.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")
    target = tmp_path / "target.sqlite3"
    app, client = _client(tmp_path / "target")
    client.post(
        "/v1/knowledge",
        json={
            "kind": "observation",
            "title": "Keep existing target",
            "content": "This record must survive rejected import.",
        },
    )
    target = app.state.database_path if hasattr(app.state, "database_path") else target
    safety = tmp_path / "safety.sqlite3"

    with pytest.raises(
        ValueError, match="Invalid row shape in workspace table: agent_runs"
    ):
        KnowledgeStore(str(tmp_path / "target" / "workspace.sqlite3")).import_workspace(
            export_path, safety
        )

    assert not safety.exists()
    assert client.get("/v1/knowledge").status_code == 200
    assert client.get("/v1/knowledge").json()["items"][0]["title"] == "Keep existing target"
