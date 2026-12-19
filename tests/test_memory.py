from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.documents import DocumentStore
from humanity_os.memory import MemoryStore
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def test_memory_proposal_creation_requires_explicit_workspace_and_actor_before_storage(
    tmp_path, monkeypatch
):
    store = MemoryStore(tmp_path / "explicit-memory-scope.sqlite3")

    def unexpected_connect():
        raise AssertionError("invalid identity must be rejected before SQLite access")

    monkeypatch.setattr(store, "_connect", unexpected_connect)
    proposal = {
        "title": "Explicit scope",
        "content": "A scoped memory proposal.",
        "rationale": "Identity boundary regression.",
    }
    with pytest.raises(TypeError, match="workspace_id"):
        store.create_proposal(**proposal, actor_id=OWNER_PRINCIPAL_ID)
    with pytest.raises(TypeError, match="actor_id"):
        store.create_proposal(**proposal, workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(ValueError, match="non-empty workspace scope"):
        store.create_proposal(
            **proposal, workspace_id="", actor_id=OWNER_PRINCIPAL_ID
        )
    with pytest.raises(ValueError, match="explicit actor identity"):
        store.create_proposal(
            **proposal, workspace_id=OWNER_WORKSPACE_ID, actor_id=""
        )


def test_proposal_is_not_memory_until_explicit_approval(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Preferred language",
        content="The workspace should preserve the owner's chosen language.",
        rationale="Explicitly captured preference.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert proposal["status"] == "pending_review"
    assert store.list_memories(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.get_memory(proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) is None

    memory = store.approve(proposal["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    assert memory["status"] == "active"
    assert memory["proposal_id"] == proposal["id"]
    assert store.get_proposal(proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)["approved_memory_id"] == memory["id"]
    assert [event["event_type"] for event in store.list_events(proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == [
        "proposal_created",
        "proposal_approved",
    ]
    with pytest.raises(ValueError, match="Only pending"):
        store.approve(proposal["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)


def test_proposal_rejection_never_creates_memory(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Maybe",
        content="A proposed memory.",
        rationale="Needs owner review.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    rejected = store.reject(proposal["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    assert rejected["status"] == "rejected"
    assert store.list_memories(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    with pytest.raises(ValueError, match="Only pending"):
        store.approve(proposal["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)


def test_memory_source_must_resolve_to_exact_document_chunk(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    create_app(str(database))
    documents = DocumentStore(database)
    document = documents.create("source.md", "A source paragraph.", workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    chunk = document["chunks"][0]
    memory = MemoryStore(database)

    proposal = memory.create_proposal(
        title="Sourced note",
        content="A retained note grounded in a document.",
        rationale="Owner-selected source context.",
        source_document_id=document["id"],
        source_chunk_id=chunk["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    approved = memory.approve(proposal["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    assert approved["source_document_id"] == document["id"]
    assert approved["source_chunk_id"] == chunk["id"]

    with pytest.raises(LookupError, match="not found"):
        memory.create_proposal(
            title="Bad source",
            content="Unlinked.",
            rationale="Invalid provenance.",
            source_document_id=document["id"],
            source_chunk_id="missing-chunk",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(ValueError, match="supplied together"):
        memory.create_proposal(
            title="Incomplete source",
            content="Unlinked.",
            rationale="Incomplete provenance.",
            source_document_id=document["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )


def test_memory_archive_restore_is_explicit_and_audited(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Archive lifecycle",
        content="This memory can be archived and restored.",
        rationale="Lifecycle test.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    item = store.approve(proposal["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    archived = store.set_archived(item["id"], True, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    assert archived["status"] == "archived"
    restored = store.set_archived(item["id"], False, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)
    assert restored["status"] == "active"
    events = store.list_events(memory_id=item["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    assert [event["event_type"] for event in events] == [
        "proposal_approved",
        "memory_archived",
        "memory_restored",
    ]
    with pytest.raises(ValueError, match="already active"):
        store.set_archived(item["id"], False, workspace_id=OWNER_WORKSPACE_ID, actor_id=OWNER_PRINCIPAL_ID)


def test_memory_api_requires_authentication_and_separate_approval(tmp_path):
    strict = TestClient(
        create_app(str(tmp_path / "strict.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    assert strict.post(
        "/v1/memory/proposals",
        json={"title": "x", "content": "y", "rationale": "z"},
    ).status_code == 401

    client = TestClient(
        create_app(str(tmp_path / "local.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    response = client.post(
        "/v1/memory/proposals",
        json={
            "title": "Human review",
            "content": "Only owner approval makes this durable.",
            "rationale": "A test proposal.",
        },
    )
    assert response.status_code == 201
    proposal = response.json()
    assert proposal["status"] == "pending_review"
    assert client.get("/v1/memories").json()["items"] == []
    approved = client.post(f"/v1/memory/proposals/{proposal['id']}/approve")
    assert approved.status_code == 201
    assert approved.json()["status"] == "active"
    assert client.get("/v1/memories").json()["items"][0]["id"] == approved.json()["id"]
    assert client.post(f"/v1/memory/proposals/{proposal['id']}/approve").status_code == 409


def test_memory_api_validates_document_source_and_archives(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    document = client.post(
        "/v1/documents",
        json={"filename": "source.txt", "content": "Source for a saved memory."},
    ).json()
    chunk = document["chunks"][0]
    response = client.post(
        "/v1/memory/proposals",
        json={
            "title": "Sourced",
            "content": "Remember this source fact.",
            "rationale": "Owner approved source context.",
            "source_document_id": document["id"],
            "source_chunk_id": chunk["id"],
        },
    )
    assert response.status_code == 201
    approved = client.post(f"/v1/memory/proposals/{response.json()['id']}/approve")
    memory_id = approved.json()["id"]
    assert client.post(f"/v1/memories/{memory_id}/archive").json()["status"] == "archived"
    assert client.post(f"/v1/memories/{memory_id}/restore").json()["status"] == "active"
    assert client.get("/v1/memory/events", params={"proposal_id": response.json()["id"]}).status_code == 200


def test_memory_export_import_round_trip_and_secret_exclusion(tmp_path):
    source = tmp_path / "source.sqlite3"
    client = TestClient(
        create_app(str(source), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    proposal = client.post(
        "/v1/memory/proposals",
        json={"title": "Portable memory", "content": "Export this selected memory.", "rationale": "Owner choice."},
    ).json()
    approved = client.post(f"/v1/memory/proposals/{proposal['id']}/approve").json()
    client.post(f"/v1/memories/{approved['id']}/archive")
    exported = KnowledgeStore(source).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    assert exported["schema_version"] == "1.5.0"
    assert len(exported["tables"]["memory_proposals"]) == 1
    assert len(exported["tables"]["memory_items"]) == 1
    assert len(exported["tables"]["memory_events"]) == 3
    assert all("password_hash" not in row for rows in exported["tables"].values() for row in rows)

    export_path = tmp_path / "workspace.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")
    target = tmp_path / "target.sqlite3"
    TestClient(
        create_app(str(target), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    KnowledgeStore(target).import_workspace(export_path, tmp_path / "safety.sqlite3")
    restored = MemoryStore(target).list_memories(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    assert len(restored) == 1
    assert restored[0]["content"] == "Export this selected memory."
    assert restored[0]["status"] == "archived"
    assert [
        event["event_type"]
        for event in MemoryStore(target).list_events(memory_id=restored[0]["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    ] == ["proposal_approved", "memory_archived"]


def test_memory_import_rejects_domain_tampering_even_with_recomputed_digest(tmp_path):
    source = tmp_path / "source.sqlite3"
    client = TestClient(
        create_app(str(source), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    proposal = client.post(
        "/v1/memory/proposals",
        json={"title": "Tamper", "content": "Original memory content.", "rationale": "Test."},
    ).json()
    client.post(f"/v1/memory/proposals/{proposal['id']}/approve")
    exported = KnowledgeStore(source).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    exported["tables"]["memory_items"][0]["content_hash"] = hashlib.sha256(
        b"forged content"
    ).hexdigest()
    unsigned = {key: value for key, value in exported.items() if key != "integrity"}
    canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    exported["integrity"]["canonical_document_sha256"] = hashlib.sha256(canonical).hexdigest()
    export_path = tmp_path / "forged.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")

    target = tmp_path / "target.sqlite3"
    TestClient(
        create_app(str(target), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    with pytest.raises(ValueError, match="explicitly approved proposal"):
        KnowledgeStore(target).import_workspace(export_path, tmp_path / "safety.sqlite3")
    assert not (tmp_path / "safety.sqlite3").exists()


def test_memory_events_are_append_only(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Immutable event",
        content="The event must not be rewritten.",
        rationale="Audit test.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    event = store.list_events(proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)[0]
    with sqlite3.connect(database) as connection, pytest.raises(
        sqlite3.IntegrityError, match="append-only"
    ):
        connection.execute(
            "UPDATE memory_events SET event_type = 'rewritten' WHERE id = ?",
            (event["id"],),
        )
    with sqlite3.connect(database) as connection, pytest.raises(
        sqlite3.IntegrityError, match="append-only"
    ):
        connection.execute("DELETE FROM memory_events WHERE id = ?", (event["id"],))


@pytest.mark.parametrize("legacy_version", ["1.0.0", "1.1.0", "1.2.0"])
def test_legacy_workspace_exports_remain_importable_after_memory_schema_upgrade(
    tmp_path, legacy_version
):
    source = tmp_path / "source.sqlite3"
    client = TestClient(
        create_app(str(source), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    client.post(
        "/v1/knowledge",
        json={
            "kind": "concept",
            "title": "Legacy data",
            "content": "Keep this record.",
            "visibility": "shared",
        },
    )
    exported = KnowledgeStore(source).export_workspace(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    tables = dict(exported["tables"])
    if legacy_version in {"1.0.0", "1.1.0"}:
        tables.pop("memory_proposals")
        tables.pop("memory_items")
        tables.pop("memory_events")
    tables.pop("agent_runs")
    tables.pop("agent_events")
    tables.pop("document_sources")
    if legacy_version == "1.0.0":
        tables.pop("documents")
        tables.pop("document_chunks")
    exported["schema_version"] = legacy_version
    exported["tables"] = tables
    unsigned = {key: value for key, value in exported.items() if key != "integrity"}
    canonical = json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    exported["integrity"]["canonical_document_sha256"] = hashlib.sha256(canonical).hexdigest()

    export_path = tmp_path / f"legacy-{legacy_version}.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")
    target = tmp_path / f"target-{legacy_version}.sqlite3"
    TestClient(
        create_app(str(target), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    KnowledgeStore(target).import_workspace(
        export_path, tmp_path / f"safety-{legacy_version}.sqlite3"
    )
    assert KnowledgeStore(target).list(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)[0].content == "Keep this record."
    assert MemoryStore(target).list_memories(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []



def test_memory_proposal_and_library_cursor_pagination(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    proposal_ids = []
    for index in range(3):
        response = client.post(
            "/v1/memory/proposals",
            json={
                "title": f"Memory {index}",
                "content": f"Distinct memory content {index}",
                "rationale": "Pagination test.",
            },
        )
        assert response.status_code == 201
        proposal_ids.append(response.json()["id"])

    first = client.get("/v1/memory/proposals", params={"status": "pending_review", "limit": 2})
    assert first.status_code == 200
    assert len(first.json()["items"]) == 2
    assert first.json()["next_cursor"]
    second = client.get(
        "/v1/memory/proposals",
        params={"status": "pending_review", "limit": 2, "cursor": first.json()["next_cursor"]},
    )
    assert second.status_code == 200
    assert len(second.json()["items"]) == 1
    assert second.json()["next_cursor"] is None
    assert {item["id"] for item in first.json()["items"] + second.json()["items"]} == set(proposal_ids)

    approved = []
    for proposal_id in proposal_ids:
        result = client.post(f"/v1/memory/proposals/{proposal_id}/approve")
        assert result.status_code == 201
        approved.append(result.json()["id"])
    library_first = client.get("/v1/memories", params={"status": "active", "limit": 2})
    assert len(library_first.json()["items"]) == 2
    assert library_first.json()["next_cursor"]
    library_second = client.get(
        "/v1/memories",
        params={"status": "active", "limit": 2, "cursor": library_first.json()["next_cursor"]},
    )
    assert len(library_second.json()["items"]) == 1
    assert {item["id"] for item in library_first.json()["items"] + library_second.json()["items"]} == set(approved)

    pending = client.post(
        "/v1/memory/proposals",
        json={
            "title": "Still pending",
            "content": "This proposal remains in the review queue.",
            "rationale": "Pending count must not depend on the selected status tab.",
        },
    )
    assert pending.status_code == 201
    approved_tab = client.get(
        "/v1/memory/proposals", params={"status": "approved", "limit": 10}
    )
    assert len(approved_tab.json()["items"]) == 3
    assert approved_tab.json()["pending_count"] == 1


def test_memory_pagination_rejects_invalid_cursor(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    assert client.get("/v1/memory/proposals", params={"cursor": "invalid"}).status_code == 400
    assert client.get("/v1/memories", params={"cursor": "invalid"}).status_code == 400

def test_memory_resources_and_events_enforce_private_authorship(tmp_path):
    database = tmp_path / "private-memory.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    alice = "principal:memory-alice"
    bob = "principal:memory-bob"
    with store._connect() as connection:
        for principal_id, display_name in ((alice, "Alice"), (bob, "Bob")):
            connection.execute(
                """INSERT INTO principals(id, kind, display_name, status, created_at)
                   VALUES (?, 'human', ?, 'active', '2026-12-17T00:00:00+00:00')""",
                (principal_id, display_name),
            )

    alice_proposal = store.create_proposal(
        title="Alice private",
        content="Alice's private memory content.",
        rationale="Private to Alice.",
        actor="alice",
        actor_id=alice,
        workspace_id=OWNER_WORKSPACE_ID,
    )
    bob_proposal = store.create_proposal(
        title="Bob private",
        content="Bob's private memory content.",
        rationale="Private to Bob.",
        actor="bob",
        actor_id=bob,
        workspace_id=OWNER_WORKSPACE_ID,
    )
    alice_memory = store.approve(alice_proposal["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=alice)
    bob_memory = store.approve(bob_proposal["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=bob)

    assert store.get_proposal(alice_proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=alice) is not None
    assert store.get_proposal(alice_proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=bob) is None
    assert store.get_memory(alice_memory["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=alice) is not None
    assert store.get_memory(alice_memory["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=bob) is None
    assert [item["id"] for item in store.list_proposals(workspace_id=OWNER_WORKSPACE_ID, principal_id=alice)] == [alice_proposal["id"]]
    assert [item["id"] for item in store.list_memories(workspace_id=OWNER_WORKSPACE_ID, principal_id=bob)] == [bob_memory["id"]]
    assert store.list_events(proposal_id=alice_proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=bob) == []
    assert store.list_events(memory_id=alice_memory["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=alice)
    assert store.list_events(memory_id=alice_memory["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=bob) == []

    with pytest.raises(LookupError, match="not found"):
        store.approve(alice_proposal["id"], workspace_id=OWNER_WORKSPACE_ID, actor_id=bob)
    assert store.set_archived(alice_memory["id"], True, workspace_id=OWNER_WORKSPACE_ID, actor_id=bob) is None

def test_memory_writes_fail_closed_without_authorship_registry(tmp_path):
    database = tmp_path / "uninitialized-memory.sqlite3"
    store = MemoryStore(database)
    with pytest.raises(RuntimeError, match="authorship registry is required"):
        store.create_proposal(
            title="Unattributed",
            content="This must not be persisted.",
            rationale="Missing canonical authorship schema.",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT COUNT(*) FROM memory_proposals").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM memory_events").fetchone()[0] == 0



def test_memory_events_route_does_not_resolve_foreign_workspace_memory_id(tmp_path):
    database = tmp_path / "memory-events-route-workspaces.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)
    workspace_id = "workspace:memory-events-route-isolated"
    now = "2026-12-18T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                workspace_id,
                workspace_id.replace(":", "-"),
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{workspace_id}",
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )

    selected_headers = {
        "X-Humanity-Workspace": workspace_id,
        "X-CSRF-Token": csrf_token,
    }
    proposal_response = client.post(
        "/v1/memory/proposals",
        headers=selected_headers,
        json={
            "title": "Workspace-scoped memory",
            "content": "This memory belongs only to the selected workspace.",
            "rationale": "Exercise event history isolation through HTTP.",
        },
    )
    assert proposal_response.status_code == 201
    proposal_id = proposal_response.json()["id"]

    approval_response = client.post(
        f"/v1/memory/proposals/{proposal_id}/approve",
        headers=selected_headers,
    )
    assert approval_response.status_code == 201
    memory_id = approval_response.json()["id"]

    owner_scope = client.get(
        "/v1/memory/events",
        params={"memory_id": memory_id},
        headers={"X-Humanity-Workspace": OWNER_WORKSPACE_ID},
    )
    assert owner_scope.status_code == 200
    assert owner_scope.json() == {"items": []}

    selected_scope = client.get(
        "/v1/memory/events",
        params={"memory_id": memory_id},
        headers=selected_headers,
    )
    assert selected_scope.status_code == 200
    assert [event["event_type"] for event in selected_scope.json()["items"]] == [
        "proposal_approved"
    ]
    assert all(event["memory_id"] == memory_id for event in selected_scope.json()["items"])



def test_memory_item_and_lifecycle_routes_are_scoped_to_selected_workspace(tmp_path):
    database = tmp_path / "memory-item-route-workspaces.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    workspace_id = "workspace:memory-item-route-isolated"
    now = "2026-12-18T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                workspace_id,
                workspace_id.replace(":", "-"),
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{workspace_id}",
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )

    selected_headers = {
        "X-Humanity-Workspace": workspace_id,
        "X-CSRF-Token": csrf_token,
    }
    proposal = client.post(
        "/v1/memory/proposals",
        headers=selected_headers,
        json={
            "title": "Workspace-scoped memory item",
            "content": "This memory must remain in its selected workspace.",
            "rationale": "Exercise item and lifecycle routes over HTTP.",
        },
    )
    assert proposal.status_code == 201, proposal.text
    approved = client.post(
        f"/v1/memory/proposals/{proposal.json()['id']}/approve",
        headers=selected_headers,
    )
    assert approved.status_code == 201, approved.text
    memory_id = approved.json()["id"]

    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    }
    foreign_get = client.get(f"/v1/memories/{memory_id}", headers=owner_headers)
    assert foreign_get.status_code == 404

    foreign_archive = client.post(
        f"/v1/memories/{memory_id}/archive",
        headers=owner_headers,
    )
    assert foreign_archive.status_code == 404
    foreign_restore = client.post(
        f"/v1/memories/{memory_id}/restore",
        headers=owner_headers,
    )
    assert foreign_restore.status_code == 404

    selected_get = client.get(
        f"/v1/memories/{memory_id}",
        headers=selected_headers,
    )
    assert selected_get.status_code == 200
    assert selected_get.json()["status"] == "active"

    archived = client.post(
        f"/v1/memories/{memory_id}/archive",
        headers=selected_headers,
    )
    assert archived.status_code == 200, archived.text
    assert archived.json()["status"] == "archived"
    restored = client.post(
        f"/v1/memories/{memory_id}/restore",
        headers=selected_headers,
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["status"] == "active"



def test_memory_proposal_routes_do_not_resolve_foreign_workspace_ids(tmp_path):
    database = tmp_path / "memory-proposal-route-workspaces.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    workspace_id = "workspace:memory-proposal-route-isolated"
    now = "2026-12-18T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                workspace_id,
                workspace_id.replace(":", "-"),
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{workspace_id}",
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )

    selected_headers = {
        "X-Humanity-Workspace": workspace_id,
        "X-CSRF-Token": csrf_token,
    }
    proposal_ids = []
    for title in ("Foreign proposal for get", "Foreign proposal for approve", "Foreign proposal for reject"):
        response = client.post(
            "/v1/memory/proposals",
            headers=selected_headers,
            json={
                "title": title,
                "content": "This proposal belongs only to the selected workspace.",
                "rationale": "Exercise proposal routes with a known foreign identifier.",
            },
        )
        assert response.status_code == 201, response.text
        proposal_ids.append(response.json()["id"])

    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    }
    owner_list = client.get(
        "/v1/memory/proposals",
        params={"status": "pending_review"},
        headers=owner_headers,
    )
    assert owner_list.status_code == 200
    assert not ({item["id"] for item in owner_list.json()["items"]} & set(proposal_ids))

    foreign_get = client.get(
        f"/v1/memory/proposals/{proposal_ids[0]}",
        headers=owner_headers,
    )
    assert foreign_get.status_code == 404

    foreign_approve = client.post(
        f"/v1/memory/proposals/{proposal_ids[1]}/approve",
        headers=owner_headers,
    )
    assert foreign_approve.status_code == 404

    foreign_reject = client.post(
        f"/v1/memory/proposals/{proposal_ids[2]}/reject",
        headers=owner_headers,
    )
    assert foreign_reject.status_code == 404

    selected_list = client.get(
        "/v1/memory/proposals",
        params={"status": "pending_review"},
        headers=selected_headers,
    )
    assert selected_list.status_code == 200
    assert {item["id"] for item in selected_list.json()["items"]} == set(proposal_ids)
    assert all(item["status"] == "pending_review" for item in selected_list.json()["items"])



def test_memory_proposal_rejects_source_document_from_another_workspace(tmp_path):
    database = tmp_path / "memory-source-reference-workspaces.sqlite3"
    app = create_app(str(database))
    client = TestClient(app, client=("127.0.0.1", 50000))
    session_token, csrf_token = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", session_token)

    workspace_id = "workspace:memory-source-reference-isolated"
    now = "2026-12-18T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                workspace_id,
                workspace_id.replace(":", "-"),
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                f"membership:{workspace_id}",
                workspace_id,
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )

    selected_headers = {
        "X-Humanity-Workspace": workspace_id,
        "X-CSRF-Token": csrf_token,
    }
    owner_headers = {
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
        "X-CSRF-Token": csrf_token,
    }

    foreign_document = client.post(
        "/v1/documents",
        headers=selected_headers,
        json={
            "filename": "private-source.txt",
            "content": "This source belongs only to the second workspace.",
        },
    )
    assert foreign_document.status_code == 201, foreign_document.text
    foreign_source = foreign_document.json()
    foreign_chunk_id = foreign_source["chunks"][0]["id"]

    rejected_proposal = client.post(
        "/v1/memory/proposals",
        headers=owner_headers,
        json={
            "title": "Cross-workspace source reference",
            "content": "This proposal must not attach a foreign source.",
            "rationale": "A known document and chunk ID must remain workspace-scoped.",
            "source_document_id": foreign_source["id"],
            "source_chunk_id": foreign_chunk_id,
        },
    )
    assert rejected_proposal.status_code == 404

    owner_proposals = client.get("/v1/memory/proposals", headers=owner_headers)
    assert owner_proposals.status_code == 200
    assert owner_proposals.json()["items"] == []

    selected_document = client.get(
        f"/v1/documents/{foreign_source['id']}",
        headers=selected_headers,
    )
    assert selected_document.status_code == 200
    assert selected_document.json()["id"] == foreign_source["id"]




def test_memory_api_keeps_non_owner_members_fail_closed_until_acceptance(tmp_path):
    database = tmp_path / "private-memory-api.sqlite3"
    app = create_app(str(database))
    alice = "principal:memory-api-alice"
    bob = "principal:memory-api-bob"
    workspace_id = "workspace:private-memory-api"
    now = "2026-12-18T00:00:00+00:00"

    with sqlite3.connect(database) as connection:
        for principal_id, display_name in ((alice, "Alice"), (bob, "Bob")):
            connection.execute(
                """INSERT INTO principals(id, kind, display_name, status, created_at)
                   VALUES (?, 'human', ?, 'active', ?)""",
                (principal_id, display_name, now),
            )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id,
                   created_at
               ) VALUES (?, ?, ?, 'shared', 'workspace', ?, ?)""",
            (
                workspace_id,
                "private-memory-api",
                "Private memory API test",
                OWNER_PRINCIPAL_ID,
                now,
            ),
        )
        for principal_id, role in ((alice, "editor"), (bob, "viewer")):
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (?, ?, ?, ?, 'active', ?)""",
                (
                    f"membership:{workspace_id}:{principal_id}",
                    workspace_id,
                    principal_id,
                    role,
                    now,
                ),
            )

    alice_client = TestClient(app, client=("127.0.0.1", 50000))
    alice_session, alice_csrf = app.state.auth_store.create_session(alice)
    alice_client.cookies.set("humanity_session", alice_session)
    alice_headers = {
        "X-Humanity-Workspace": workspace_id,
        "X-CSRF-Token": alice_csrf,
    }

    bob_client = TestClient(app, client=("127.0.0.1", 50001))
    bob_session, bob_csrf = app.state.auth_store.create_session(bob)
    bob_client.cookies.set("humanity_session", bob_session)
    bob_headers = {
        "X-Humanity-Workspace": workspace_id,
        "X-CSRF-Token": bob_csrf,
    }

    created = alice_client.post(
        "/v1/memory/proposals",
        headers=alice_headers,
        json={
            "title": "Alice private API memory",
            "content": "This proposal must not be created before collaboration is enabled.",
            "rationale": "The current release gate intentionally denies non-owner data access.",
        },
    )
    expected_detail = (
        "Collaborative data access is not enabled until all resource stores "
        "enforce workspace and personal-private author scope"
    )
    assert created.status_code == 403
    assert created.json()["detail"] == expected_detail

    for response in (
        bob_client.get("/v1/memory/proposals", headers=bob_headers),
        bob_client.get(
            "/v1/memory/proposals/known-private-proposal",
            headers=bob_headers,
        ),
        bob_client.get(
            "/v1/memory/events",
            params={"proposal_id": "known-private-proposal"},
            headers=bob_headers,
        ),
    ):
        assert response.status_code == 403
        assert response.json()["detail"] == expected_detail

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM memory_proposals"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM memory_events"
        ).fetchone()[0] == 0


def test_memory_store_operations_require_explicit_scope_and_actor(tmp_path):
    store = MemoryStore(tmp_path / "explicit-memory-scope.sqlite3")

    with pytest.raises(TypeError):
        store.get_proposal("proposal")
    with pytest.raises(TypeError):
        store.list_proposals_page()
    with pytest.raises(TypeError):
        store.list_proposals()
    with pytest.raises(TypeError):
        store.approve("proposal", workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(TypeError):
        store.reject("proposal", workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(TypeError):
        store.get_memory("memory")
    with pytest.raises(TypeError):
        store.list_memories_page()
    with pytest.raises(TypeError):
        store.list_memories()
    with pytest.raises(TypeError):
        store.set_archived("memory", True, workspace_id=OWNER_WORKSPACE_ID)
    with pytest.raises(TypeError):
        store.list_events(workspace_id=OWNER_WORKSPACE_ID)


def test_memory_cursors_are_bound_to_workspace_principal_and_status(tmp_path):
    database = tmp_path / "memory-cursor-scope.sqlite3"
    app = create_app(str(database))
    memory = app.state.memory_store
    second_workspace = "workspace:memory-cursor-second"
    other_principal = "principal:memory-cursor-other"
    created_at = "2026-12-19T00:00:00+00:00"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'memory-cursor-second', 'Memory cursor second',
                         'shared', 'workspace', ?, ?)""",
            (second_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            ("membership:memory-cursor-second", second_workspace, OWNER_PRINCIPAL_ID, created_at),
        )
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Memory cursor other', 'active', ?)""",
            (other_principal, created_at),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            ("membership:memory-cursor-other", OWNER_WORKSPACE_ID, other_principal, created_at),
        )
    for index in range(2):
        proposal = memory.create_proposal(
            title=f"Cursor proposal {index}",
            content=f"Memory cursor fixture {index}.",
            rationale="Verify pagination cursor scope binding.",
            actor="owner",
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
        memory.approve(
            proposal["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )

    proposal_page = memory.list_proposals_page(
        limit=1,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert len(proposal_page["items"]) == 1
    proposal_cursor = proposal_page["next_cursor"]
    assert proposal_cursor
    assert len(
        memory.list_proposals_page(
            limit=1,
            cursor=proposal_cursor,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )["items"]
    ) == 1

    memory_page = memory.list_memories_page(
        limit=1,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert len(memory_page["items"]) == 1
    memory_cursor = memory_page["next_cursor"]
    assert memory_cursor
    assert len(
        memory.list_memories_page(
            limit=1,
            cursor=memory_cursor,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )["items"]
    ) == 1

    for workspace_id, principal_id, status in (
        (second_workspace, OWNER_PRINCIPAL_ID, None),
        (OWNER_WORKSPACE_ID, other_principal, None),
        (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "pending_review"),
    ):
        with pytest.raises(ValueError, match="Invalid memory pagination cursor or scope"):
            memory.list_proposals_page(
                limit=1,
                cursor=proposal_cursor,
                workspace_id=workspace_id,
                principal_id=principal_id,
                status=status,
            )

    for workspace_id, principal_id, status in (
        ("workspace:memory-cursor-foreign", OWNER_PRINCIPAL_ID, None),
        (OWNER_WORKSPACE_ID, "principal:memory-cursor-foreign", None),
        (OWNER_WORKSPACE_ID, OWNER_PRINCIPAL_ID, "archived"),
    ):
        with pytest.raises(ValueError, match="Invalid memory pagination cursor or scope"):
            memory.list_memories_page(
                limit=1,
                cursor=memory_cursor,
                workspace_id=workspace_id,
                principal_id=principal_id,
                status=status,
            )
