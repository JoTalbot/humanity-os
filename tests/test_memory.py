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


def test_proposal_is_not_memory_until_explicit_approval(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Preferred language",
        content="The workspace should preserve the owner's chosen language.",
        rationale="Explicitly captured preference.",
    )

    assert proposal["status"] == "pending_review"
    assert store.list_memories(workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) == []
    assert store.get_memory(proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID) is None

    memory = store.approve(proposal["id"])
    assert memory["status"] == "active"
    assert memory["proposal_id"] == proposal["id"]
    assert store.get_proposal(proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)["approved_memory_id"] == memory["id"]
    assert [event["event_type"] for event in store.list_events(proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)] == [
        "proposal_created",
        "proposal_approved",
    ]
    with pytest.raises(ValueError, match="Only pending"):
        store.approve(proposal["id"])


def test_proposal_rejection_never_creates_memory(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Maybe",
        content="A proposed memory.",
        rationale="Needs owner review.",
    )
    rejected = store.reject(proposal["id"])
    assert rejected["status"] == "rejected"
    assert store.list_memories() == []
    with pytest.raises(ValueError, match="Only pending"):
        store.approve(proposal["id"])


def test_memory_source_must_resolve_to_exact_document_chunk(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    create_app(str(database))
    documents = DocumentStore(database)
    document = documents.create("source.md", "A source paragraph.")
    chunk = document["chunks"][0]
    memory = MemoryStore(database)

    proposal = memory.create_proposal(
        title="Sourced note",
        content="A retained note grounded in a document.",
        rationale="Owner-selected source context.",
        source_document_id=document["id"],
        source_chunk_id=chunk["id"],
    )
    approved = memory.approve(proposal["id"])
    assert approved["source_document_id"] == document["id"]
    assert approved["source_chunk_id"] == chunk["id"]

    with pytest.raises(LookupError, match="not found"):
        memory.create_proposal(
            title="Bad source",
            content="Unlinked.",
            rationale="Invalid provenance.",
            source_document_id=document["id"],
            source_chunk_id="missing-chunk",
        )
    with pytest.raises(ValueError, match="supplied together"):
        memory.create_proposal(
            title="Incomplete source",
            content="Unlinked.",
            rationale="Incomplete provenance.",
            source_document_id=document["id"],
        )


def test_memory_reads_fail_closed_and_filter_private_authorship(tmp_path):
    database = tmp_path / "memory-scope.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Private memory",
        content="Only its author may retrieve this item.",
        rationale="Principal isolation regression.",
    )
    memory = store.approve(proposal["id"])

    assert store.get_proposal(proposal["id"]) is None
    assert store.get_memory(memory["id"]) is None
    assert store.list_proposals() == []
    assert store.list_proposals_page()["items"] == []
    assert store.list_memories() == []
    assert store.list_memories_page()["items"] == []
    assert store.list_events(proposal_id=proposal["id"]) == []

    foreign = "principal:unrelated-reviewer"
    assert store.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=foreign
    ) is None
    assert store.get_memory(
        memory["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=foreign
    ) is None
    assert store.list_proposals_page(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=foreign
    )["items"] == []
    assert store.list_memories_page(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=foreign
    )["items"] == []
    assert store.list_events(
        proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=foreign,
    ) == []

    assert store.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )["id"] == proposal["id"]
    assert store.get_memory(
        memory["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )["id"] == memory["id"]
    assert len(store.list_proposals_page(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )["items"]) == 1
    assert len(store.list_memories_page(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )["items"]) == 1
    assert len(store.list_events(
        proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 2

    # Database-level relationship guards reject a child relabelled into
    # another workspace even if the payload and identifiers are otherwise valid.
    with sqlite3.connect(database) as connection, pytest.raises(
        sqlite3.IntegrityError, match="cross-workspace relationship denied"
    ):
        connection.execute(
            """INSERT INTO memory_items(
                   id, proposal_id, title, content, content_hash, rationale,
                   source_document_id, source_chunk_id, status, created_at,
                   updated_at, workspace_id
               ) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, 'active', ?, ?, ?)""",
            (
                "memory:foreign-child", proposal["id"], "Foreign", "Payload",
                "a" * 64, "Corruption attempt", memory["created_at"],
                memory["updated_at"], "workspace:foreign",
            ),
        )


def test_memory_archive_restore_is_explicit_and_audited(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Archive lifecycle",
        content="This memory can be archived and restored.",
        rationale="Lifecycle test.",
    )
    item = store.approve(proposal["id"])
    archived = store.set_archived(item["id"], True)
    assert archived["status"] == "archived"
    restored = store.set_archived(item["id"], False)
    assert restored["status"] == "active"
    events = store.list_events(memory_id=item["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID)
    assert [event["event_type"] for event in events] == [
        "proposal_approved",
        "memory_archived",
        "memory_restored",
    ]
    with pytest.raises(ValueError, match="already active"):
        store.set_archived(item["id"], False)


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
    exported = KnowledgeStore(source).export_workspace()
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
    restored = MemoryStore(target).list_memories(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert len(restored) == 1
    assert restored[0]["content"] == "Export this selected memory."
    assert restored[0]["status"] == "archived"
    assert [
        event["event_type"]
        for event in MemoryStore(target).list_events(
            memory_id=restored[0]["id"], workspace_id=OWNER_WORKSPACE_ID,
            principal_id=OWNER_PRINCIPAL_ID,
        )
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
    exported = KnowledgeStore(source).export_workspace()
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
        json={"kind": "concept", "title": "Legacy data", "content": "Keep this record."},
    )
    exported = KnowledgeStore(source).export_workspace()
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
    assert KnowledgeStore(target).list()[0].content == "Keep this record."
    assert MemoryStore(target).list_memories() == []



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


def test_memory_pagination_rejects_invalid_cursor(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3"), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    assert client.get("/v1/memory/proposals", params={"cursor": "invalid"}).status_code == 400
    assert client.get("/v1/memories", params={"cursor": "invalid"}).status_code == 400


def test_memory_private_writes_require_the_recorded_author(tmp_path):
    database = tmp_path / "memory-private-write-authorship.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    author_id = "principal:memory-private-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Memory private author', 'active', ?)""",
            (author_id, "2026-12-17T00:00:00+00:00"),
        )

    proposal = store.create_proposal(
        title="Author-only proposal",
        content="Only its author may approve or reject this private proposal.",
        rationale="Private write authorization regression.",
        actor="author",
        actor_id=author_id,
    )

    # Workspace ownership alone must not let the owner approve another
    # principal's personal-private proposal.
    with pytest.raises(LookupError, match="not found"):
        store.approve(proposal["id"], actor_id=OWNER_PRINCIPAL_ID)
    assert store.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    )["status"] == "pending_review"

    memory = store.approve(proposal["id"], actor_id=author_id)
    assert memory["status"] == "active"

    # Nor may the owner mutate the resulting private memory by guessing its ID.
    assert store.set_archived(
        memory["id"], True, actor_id=OWNER_PRINCIPAL_ID
    ) is None
    assert store.get_memory(
        memory["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    )["status"] == "active"

    archived = store.set_archived(memory["id"], True, actor_id=author_id)
    assert archived["status"] == "archived"

    rejected_proposal = store.create_proposal(
        title="Author-only rejection",
        content="Only its author may reject this private proposal.",
        rationale="Private reject authorization regression.",
        actor="author",
        actor_id=author_id,
    )
    with pytest.raises(LookupError, match="not found"):
        store.reject(rejected_proposal["id"], actor_id=OWNER_PRINCIPAL_ID)
    assert store.get_proposal(
        rejected_proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    )["status"] == "pending_review"
    rejected = store.reject(rejected_proposal["id"], actor_id=author_id)
    assert rejected["status"] == "rejected"



def test_memory_nested_api_routes_reject_known_foreign_workspace_parent_ids(tmp_path):
    database = tmp_path / "memory-nested-api-foreign-parent.sqlite3"
    client = TestClient(
        create_app(str(database), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    foreign_workspace = "workspace:memory-nested-api-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode,
                   created_by_principal_id, created_at
               ) VALUES (?, 'memory-nested-api-foreign', 'Foreign memory workspace',
                         'shared', 'private', ?, '2026-12-17T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )

    memory_store = MemoryStore(database)
    foreign_proposal = memory_store.create_proposal(
        title="Foreign workspace proposal",
        content="This proposal must remain outside the owner API scope.",
        rationale="Nested memory route isolation regression.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_memory = memory_store.approve(
        foreign_proposal["id"],
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    with sqlite3.connect(database) as connection:
        before = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("memory_proposals", "memory_items", "memory_events")
        }

    assert client.get(
        f"/v1/memory/proposals/{foreign_proposal['id']}"
    ).status_code == 404
    assert client.post(
        f"/v1/memory/proposals/{foreign_proposal['id']}/approve"
    ).status_code == 404
    assert client.post(
        f"/v1/memory/proposals/{foreign_proposal['id']}/reject"
    ).status_code == 404
    assert client.get(
        f"/v1/memories/{foreign_memory['id']}"
    ).status_code == 404
    assert client.post(
        f"/v1/memories/{foreign_memory['id']}/archive"
    ).status_code == 404
    assert client.post(
        f"/v1/memories/{foreign_memory['id']}/restore"
    ).status_code == 404
    assert client.get(
        "/v1/memory/events", params={"proposal_id": foreign_proposal["id"]}
    ).json() == {"items": []}
    assert client.get(
        "/v1/memory/events", params={"memory_id": foreign_memory["id"]}
    ).json() == {"items": []}

    with sqlite3.connect(database) as connection:
        after = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("memory_proposals", "memory_items", "memory_events")
        }
    assert after == before
