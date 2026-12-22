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


def _owner_client(app):
    client = TestClient(app, client=("127.0.0.1", 50000))
    token, csrf = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    client.cookies.set("humanity_session", token)
    client.headers.update({
        "X-CSRF-Token": csrf,
        "X-Humanity-Workspace": OWNER_WORKSPACE_ID,
    })
    return client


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


def test_memory_mutations_preserve_private_authorship(tmp_path):
    database = tmp_path / "private-memory-mutations.sqlite3"
    app = create_app(str(database))
    owner = _owner_client(app)
    store = MemoryStore(database)
    private_author = "principal:private-memory-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private memory author', 'active', ?)""",
            (private_author, "2026-12-17T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (
                "membership:private-memory-author",
                OWNER_WORKSPACE_ID,
                private_author,
                "2026-12-17T00:00:00+00:00",
            ),
        )

    private_proposal = store.create_proposal(
        title="Private active memory",
        content="Approval must preserve the proposal author's privacy.",
        rationale="Private authorship mutation regression.",
        actor="workspace-member",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=private_author,
        actor_kind="human",
    )
    # The owner may perform the review action, but approval must not transfer
    # ownership of the resulting memory item to the reviewer.
    private_memory = store.approve(
        private_proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assert private_memory is not None
    assert store.get_memory(
        private_memory["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    assert store.get_memory(
        private_memory["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=private_author,
    ) is not None

    archive = owner.post(f"/v1/memories/{private_memory['id']}/archive")
    restore = owner.post(f"/v1/memories/{private_memory['id']}/restore")
    assert archive.status_code == 404
    assert restore.status_code == 404
    assert store.get_memory(
        private_memory["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=private_author,
    )["status"] == "active"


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

    client = _owner_client(create_app(str(tmp_path / "local.sqlite3")))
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
    client = _owner_client(create_app(str(tmp_path / "workspace.sqlite3")))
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
    client = _owner_client(create_app(str(source)))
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
    client = _owner_client(create_app(str(source)))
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
    client = _owner_client(create_app(str(source)))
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
    client = _owner_client(create_app(str(tmp_path / "workspace.sqlite3")))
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
    client = _owner_client(create_app(str(tmp_path / "workspace.sqlite3")))
    assert client.get("/v1/memory/proposals", params={"cursor": "invalid"}).status_code == 400
    assert client.get("/v1/memories", params={"cursor": "invalid"}).status_code == 400


def test_memory_api_requires_explicit_scope_for_all_operations(tmp_path):
    app = create_app(str(tmp_path / "memory-api-scope.sqlite3"))
    owner = _owner_client(app)
    payload = {
        "title": "Owner memory proposal",
        "content": "This content belongs to the authenticated owner.",
        "rationale": "Explicit owner-authenticated test fixture.",
    }
    pending_response = owner.post("/v1/memory/proposals", json=payload)
    assert pending_response.status_code == 201
    pending_id = pending_response.json()["id"]
    approved_response = owner.post(f"/v1/memory/proposals/{pending_id}/approve")
    assert approved_response.status_code == 201
    memory_id = approved_response.json()["id"]
    second_pending = owner.post("/v1/memory/proposals", json={
        **payload, "title": "Pending proposal for rejection test",
    })
    assert second_pending.status_code == 201
    second_pending_id = second_pending.json()["id"]

    anonymous = TestClient(app, client=("127.0.0.1", 50001))
    requests = [
        ("POST", "/v1/memory/proposals", payload),
        ("GET", "/v1/memory/proposals", None),
        ("GET", f"/v1/memory/proposals/{pending_id}", None),
        ("POST", f"/v1/memory/proposals/{second_pending_id}/approve", None),
        ("POST", f"/v1/memory/proposals/{second_pending_id}/reject", None),
        ("GET", "/v1/memories", None),
        ("GET", f"/v1/memories/{memory_id}", None),
        ("POST", f"/v1/memories/{memory_id}/archive", None),
        ("POST", f"/v1/memories/{memory_id}/restore", None),
        ("GET", "/v1/memory/events", None),
    ]
    for method, path, body in requests:
        response = anonymous.request(method, path, json=body)
        assert response.status_code in {401, 404}, (method, path, response.text)
        assert response.json()["detail"] in {"Authentication required", "Request context not found"}

    assert owner.get(f"/v1/memory/proposals/{pending_id}").status_code == 200
    assert owner.get(f"/v1/memory/proposals/{second_pending_id}").json()["status"] == "pending_review"
    assert owner.get(f"/v1/memories/{memory_id}").json()["status"] == "active"
    events = owner.get("/v1/memory/events").json()["items"]
    assert [event["event_type"] for event in events].count("proposal_created") == 2
    assert [event["event_type"] for event in events].count("proposal_approved") == 1

def test_rejecting_private_proposal_preserves_authorship_and_hides_payload(tmp_path):
    database = tmp_path / "private-memory-rejection.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    private_author = "principal:private-rejection-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private rejection author', 'active', ?)""",
            (private_author, "2026-12-17T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (
                "membership:private-rejection-author",
                OWNER_WORKSPACE_ID,
                private_author,
                "2026-12-17T00:00:00+00:00",
            ),
        )

    proposal = store.create_proposal(
        title="Private proposal to reject",
        content="The reviewer must not gain access by rejecting this proposal.",
        rationale="Regression for private proposal review provenance.",
        actor="workspace-member",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=private_author,
        actor_kind="human",
    )

    # Owner review may change the workflow state, but must not transfer
    # authorship or make the private payload visible to the reviewer.
    rejected = store.reject(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assert rejected is None
    assert store.get_proposal(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) is None
    author_view = store.get_proposal(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=private_author,
    )
    assert author_view is not None
    assert author_view["status"] == "rejected"
    assert author_view["content"] == proposal["content"]
    assert store.list_memories(
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=private_author,
    ) == []


def test_private_approved_memory_remains_author_only_across_reads_and_events(tmp_path):
    database = tmp_path / "private-approved-memory.sqlite3"
    create_app(str(database))
    author = "principal:private-approved-memory-author"
    other_member = "principal:private-approved-memory-reader"
    with sqlite3.connect(database) as connection:
        for principal_id, display_name in (
            (author, "Private memory author"),
            (other_member, "Other workspace member"),
        ):
            connection.execute(
                """INSERT INTO principals(id, kind, display_name, status, created_at)
                   VALUES (?, 'human', ?, 'active', ?)""",
                (principal_id, display_name, "2026-12-17T00:00:00+00:00"),
            )
            connection.execute(
                """INSERT INTO workspace_memberships(
                       id, workspace_id, principal_id, role, status, created_at
                   ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
                (
                    f"membership:{principal_id}",
                    OWNER_WORKSPACE_ID,
                    principal_id,
                    "2026-12-17T00:00:00+00:00",
                ),
            )

    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Private approved memory",
        content="Only the author should read this durable memory.",
        rationale="Regression for private memory read isolation.",
        actor="workspace-member",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author,
        actor_kind="human",
    )
    memory = store.approve(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=author,
    )

    assert store.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_member,
    ) is None
    assert store.list_proposals(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=other_member,
    ) == []
    assert store.get_memory(
        memory["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_member,
    ) is None
    assert store.list_memories(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=other_member,
    ) == []
    assert store.list_events(
        proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_member,
    ) == []
    assert store.list_events(
        memory_id=memory["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=other_member,
    ) == []

    assert store.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author,
    )["content"] == proposal["content"]
    assert store.get_memory(
        memory["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author,
    )["content"] == memory["content"]
    assert len(store.list_proposals(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=author,
    )) == 1
    assert len(store.list_memories(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=author,
    )) == 1
    assert len(store.list_events(
        proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author,
    )) == 2

def test_memory_sources_and_lifecycle_events_cannot_cross_workspace_parents(tmp_path):
    database = tmp_path / "memory-foreign-source-boundary.sqlite3"
    create_app(str(database))
    foreign_workspace = "workspace:memory-source-foreign"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode,
                   created_by_principal_id, created_at
               ) VALUES (?, 'memory-source-foreign', 'Foreign memory source',
                         'personal', 'private', ?, ?)""",
            (foreign_workspace, OWNER_PRINCIPAL_ID, "2026-12-17T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:owner:memory-source-foreign",
                foreign_workspace,
                OWNER_PRINCIPAL_ID,
                "2026-12-17T00:00:00+00:00",
            ),
        )

    documents = DocumentStore(database)
    owner_document = documents.create(
        "owner-source.txt",
        "Source material belongs to the owner workspace.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_document = documents.create(
        "foreign-source.txt",
        "Source material belongs to the foreign workspace.",
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    store = MemoryStore(database)

    def counts():
        with sqlite3.connect(database) as connection:
            return {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("memory_proposals", "memory_items", "memory_events")
            }

    before = counts()
    with pytest.raises(LookupError, match="Source document chunk was not found"):
        store.create_proposal(
            title="Cross-workspace source into owner",
            content="Must not attach a foreign source.",
            rationale="The source belongs to another workspace.",
            source_document_id=foreign_document["id"],
            source_chunk_id=foreign_document["chunks"][0]["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    with pytest.raises(LookupError, match="Source document chunk was not found"):
        store.create_proposal(
            title="Cross-workspace source into foreign",
            content="Must not attach an owner source.",
            rationale="The source belongs to another workspace.",
            source_document_id=owner_document["id"],
            source_chunk_id=owner_document["chunks"][0]["id"],
            workspace_id=foreign_workspace,
            actor_id=OWNER_PRINCIPAL_ID,
        )
    assert counts() == before

    owner_proposal = store.create_proposal(
        title="Owner-scoped source",
        content="Owner source remains local.",
        rationale="Valid owner workspace source.",
        source_document_id=owner_document["id"],
        source_chunk_id=owner_document["chunks"][0]["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_proposal = store.create_proposal(
        title="Foreign-scoped source",
        content="Foreign source remains local.",
        rationale="Valid foreign workspace source.",
        source_document_id=foreign_document["id"],
        source_chunk_id=foreign_document["chunks"][0]["id"],
        workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    owner_memory = store.approve(
        owner_proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    foreign_memory = store.approve(
        foreign_proposal["id"], workspace_id=foreign_workspace,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert store.list_events(
        proposal_id=foreign_proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.list_events(
        memory_id=foreign_memory["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.list_events(
        proposal_id=owner_proposal["id"],
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []
    assert store.list_events(
        memory_id=owner_memory["id"],
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    ) == []

    assert len(store.list_events(
        proposal_id=owner_proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 2
    assert len(store.list_events(
        proposal_id=foreign_proposal["id"],
        workspace_id=foreign_workspace,
        principal_id=OWNER_PRINCIPAL_ID,
    )) == 2

def test_memory_proposal_cannot_reference_another_authors_private_document_source(
    tmp_path,
):
    database = tmp_path / "memory-private-source-authorship.sqlite3"
    create_app(str(database))
    private_author = "principal:memory-source-author"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Private source author', 'active', ?)""",
            (private_author, "2026-12-17T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (
                "membership:memory-source-author",
                OWNER_WORKSPACE_ID,
                private_author,
                "2026-12-17T00:00:00+00:00",
            ),
        )

    documents = DocumentStore(database)
    private_document = documents.create(
        "private-source.txt",
        "This source belongs only to its author.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=private_author,
    )
    store = MemoryStore(database)

    def counts():
        with sqlite3.connect(database) as connection:
            return {
                table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in ("memory_proposals", "memory_events")
            }

    before = counts()

    with pytest.raises(LookupError, match="Source document chunk was not found"):
        store.create_proposal(
            title="Unauthorized private source",
            content="A different principal must not attach this source.",
            rationale="Private source authorship must be respected.",
            source_document_id=private_document["id"],
            source_chunk_id=private_document["chunks"][0]["id"],
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )

    assert counts() == before

    owner_document = documents.create(
        "owner-source.txt",
        "The owner may attach their own private source.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    proposal = store.create_proposal(
        title="Authorized owner source",
        content="The owner can attach their own source.",
        rationale="The source author matches the proposal author.",
        source_document_id=owner_document["id"],
        source_chunk_id=owner_document["chunks"][0]["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    assert proposal["source_document_id"] == owner_document["id"]


def test_workspace_visible_memory_records_are_readable_by_other_member(tmp_path):
    database = tmp_path / "workspace-visible-memory-reads.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    second_principal = "principal:workspace-memory-reader"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Workspace memory reader', 'active', ?)""",
            (second_principal, "2026-12-17T00:00:00+00:00"),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'viewer', 'active', ?)""",
            (
                "membership:workspace-memory-reader",
                OWNER_WORKSPACE_ID,
                second_principal,
                "2026-12-17T00:00:00+00:00",
            ),
        )

    proposal = store.create_proposal(
        title="Workspace-visible proposal",
        content="Members can read workspace-visible memory.",
        rationale="Visibility must be honored by every memory read path.",
    )
    memory = store.approve(proposal["id"])
    with sqlite3.connect(database) as connection:
        connection.execute(
            """UPDATE resource_authorship SET visibility = 'workspace'
               WHERE workspace_id = ? AND (
                   (resource_type = 'memory_proposals' AND resource_id = ?)
                   OR (resource_type = 'memory_items' AND resource_id = ?)
                   OR (resource_type = 'memory_events' AND resource_id IN (
                       SELECT id FROM memory_events WHERE proposal_id = ?
                   ))
               )""",
            (OWNER_WORKSPACE_ID, proposal["id"], memory["id"], proposal["id"]),
        )

    assert store.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=second_principal,
    )["id"] == proposal["id"]
    assert [item["id"] for item in store.list_proposals_page(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=second_principal
    )["items"]] == [proposal["id"]]
    assert store.get_memory(
        memory["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=second_principal,
    )["id"] == memory["id"]
    assert [item["id"] for item in store.list_memories_page(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=second_principal
    )["items"]] == [memory["id"]]
    assert len(store.list_events(
        proposal_id=proposal["id"], workspace_id=OWNER_WORKSPACE_ID,
        principal_id=second_principal,
    )) == 2
