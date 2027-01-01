from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.documents import DocumentStore
from humanity_os.memory import MemoryStore
from humanity_os.store import KnowledgeStore


def test_proposal_is_not_memory_until_explicit_approval(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Preferred language",
        content="The workspace should preserve the owner's chosen language.",
        rationale="Explicitly captured preference.",
    )

    assert proposal["status"] == "pending_review"
    assert store.list_memories() == []
    assert store.get_memory(proposal["id"]) is None

    memory = store.approve(proposal["id"])
    assert memory["status"] == "active"
    assert memory["proposal_id"] == proposal["id"]
    assert store.get_proposal(proposal["id"])["approved_memory_id"] == memory["id"]
    assert [event["event_type"] for event in store.list_events(proposal_id=proposal["id"])] == [
        "proposal_created",
        "proposal_approved",
    ]
    with pytest.raises(ValueError, match="Only pending"):
        store.approve(proposal["id"])


def test_proposal_rejection_never_creates_memory(tmp_path):
    store = MemoryStore(tmp_path / "workspace.sqlite3")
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


def test_memory_archive_restore_is_explicit_and_audited(tmp_path):
    store = MemoryStore(tmp_path / "workspace.sqlite3")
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
    events = store.list_events(memory_id=item["id"])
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
    restored = MemoryStore(target).list_memories()
    assert len(restored) == 1
    assert restored[0]["content"] == "Export this selected memory."
    assert restored[0]["status"] == "archived"
    assert [
        event["event_type"]
        for event in MemoryStore(target).list_events(memory_id=restored[0]["id"])
    ] == ["proposal_approved", "memory_archived"]


@pytest.mark.parametrize(
    "invalid_actor",
    ["", "   ", "x" * 129, "system"],
    ids=["empty", "whitespace", "too-long", "system-on-human-event"],
)
def test_memory_import_rejects_invalid_event_actor_with_recomputed_digest(
    tmp_path, invalid_actor
):
    source = tmp_path / "source.sqlite3"
    client = TestClient(
        create_app(str(source), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    client.post(
        "/v1/memory/proposals",
        json={
            "title": "Actor validation",
            "content": "Preserve event actor validation.",
            "rationale": "Reject malformed portable audit metadata.",
        },
    )
    exported = KnowledgeStore(source).export_workspace()
    created_event = next(
        event
        for event in exported["tables"]["memory_events"]
        if event["event_type"] == "proposal_created"
    )
    created_event["actor"] = invalid_actor
    unsigned = {key: value for key, value in exported.items() if key != "integrity"}
    canonical = json.dumps(
        unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    exported["integrity"]["canonical_document_sha256"] = hashlib.sha256(
        canonical
    ).hexdigest()
    export_path = tmp_path / "invalid-actor.json"
    export_path.write_text(json.dumps(exported), encoding="utf-8")

    target = tmp_path / "target.sqlite3"
    TestClient(
        create_app(str(target), allow_unauthenticated_local=True),
        client=("127.0.0.1", 50000),
    )
    safety_path = tmp_path / "safety.sqlite3"
    with pytest.raises(ValueError, match="unsupported type or actor"):
        KnowledgeStore(target).import_workspace(export_path, safety_path)
    assert not safety_path.exists()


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
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Immutable event",
        content="The event must not be rewritten.",
        rationale="Audit test.",
    )
    event = store.list_events(proposal_id=proposal["id"])[0]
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


def test_memory_proposal_items_and_events_keep_private_authorship_scope(tmp_path):
    from humanity_os.schema import OWNER_PRINCIPAL_ID

    database = tmp_path / "private-memory-authorship.sqlite3"
    app = create_app(str(database))
    store = app.state.memory_store
    other_principal = "principal:memory-private-reader"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Other Memory Reader', 'active',
                       '2026-12-15T00:00:00+00:00')""",
            (other_principal,),
        )

    private_proposal = store.create_proposal(
        title="Private preference",
        content="A private memory must remain visible only to its author.",
        rationale="Authorship boundary regression.",
    )
    private_memory = store.approve(private_proposal["id"])
    second_private_proposal = store.create_proposal(
        title="Second private preference",
        content="A second approved memory exercises collection pagination.",
        rationale="Pagination needs more than one visible memory.",
    )
    store.approve(second_private_proposal["id"])

    # System/agent-originated work can propose, but missing human actor
    # metadata must never be interpreted as approval authority.
    shared_proposal = store.create_proposal(
        title="Shared operational note",
        content="A system note still requires human review.",
        rationale="Workspace-scoped service observation.",
        actor="agent:memory-review",
        actor_id=None,
        actor_kind="system",
    )
    with pytest.raises(PermissionError, match="active human principal"):
        store.approve(shared_proposal["id"], actor_id=None, principal_id=None)

    assert store.get_proposal(
        private_proposal["id"], principal_id=OWNER_PRINCIPAL_ID
    ) is not None
    assert store.get_memory(
        private_memory["id"], principal_id=OWNER_PRINCIPAL_ID
    ) is not None
    assert [event["event_type"] for event in store.list_events(
        proposal_id=private_proposal["id"], principal_id=OWNER_PRINCIPAL_ID
    )] == ["proposal_created", "proposal_approved"]

    assert store.get_proposal(
        private_proposal["id"], principal_id=other_principal
    ) is None
    assert store.get_memory(
        private_memory["id"], principal_id=other_principal
    ) is None
    assert store.list_events(
        proposal_id=private_proposal["id"], principal_id=other_principal
    ) == []
    assert store.list_events(
        memory_id=private_memory["id"], principal_id=other_principal
    ) == []

    assert store.get_proposal(
        shared_proposal["id"], principal_id=other_principal
    )["status"] == "pending_review"
    assert store.get_memory(
        shared_proposal["id"], principal_id=other_principal
    ) is None
    assert [event["event_type"] for event in store.list_events(
        proposal_id=shared_proposal["id"], principal_id=other_principal
    )] == ["proposal_created"]

    # Collection and pagination paths must apply the same author filter as direct reads.
    owner_proposals = store.list_proposals_page(limit=1, principal_id=OWNER_PRINCIPAL_ID)
    owner_memories = store.list_memories_page(limit=1, principal_id=OWNER_PRINCIPAL_ID)
    assert owner_proposals["next_cursor"] is not None
    assert owner_memories["next_cursor"] is not None
    assert {item["id"] for item in store.list_proposals(principal_id=other_principal)} == {
        shared_proposal["id"]
    }
    assert store.list_memories(principal_id=other_principal) == []
    assert {
        event["proposal_id"] for event in store.list_events(principal_id=other_principal)
    } == {shared_proposal["id"]}
    with pytest.raises(ValueError, match="Invalid pagination cursor"):
        store.list_proposals_page(
            cursor=owner_proposals["next_cursor"], principal_id=other_principal
        )
    with pytest.raises(ValueError, match="Invalid pagination cursor"):
        store.list_memories_page(
            cursor=owner_memories["next_cursor"], principal_id=other_principal
        )

def test_memory_workspace_pagination_keeps_rows_counts_and_events_scoped(tmp_path):
    store = MemoryStore(tmp_path / "memory-pagination-workspaces.sqlite3")
    local_workspace = "workspace:memory-pagination-local"
    foreign_workspace = "workspace:memory-pagination-foreign"

    local_proposals = [
        store.create_proposal(
            title=f"Local proposal {index}",
            content=f"Local proposal content {index}.",
            rationale="Workspace pagination regression.",
            workspace_id=local_workspace,
        )
        for index in range(3)
    ]
    foreign_proposals = [
        store.create_proposal(
            title=f"Foreign proposal {index}",
            content=f"Foreign proposal content {index}.",
            rationale="Workspace pagination regression.",
            workspace_id=foreign_workspace,
        )
        for index in range(3)
    ]

    first_proposals = store.list_proposals_page(
        limit=2, workspace_id=local_workspace
    )
    assert len(first_proposals["items"]) == 2
    assert first_proposals["next_cursor"]
    assert first_proposals["pending_count"] == 3
    second_proposals = store.list_proposals_page(
        limit=2,
        cursor=first_proposals["next_cursor"],
        workspace_id=local_workspace,
    )
    assert len(second_proposals["items"]) == 1
    assert second_proposals["next_cursor"] is None
    assert second_proposals["pending_count"] == 3
    assert {
        item["id"]
        for item in first_proposals["items"] + second_proposals["items"]
    } == {item["id"] for item in local_proposals}
    assert not (
        {item["id"] for item in first_proposals["items"] + second_proposals["items"]}
        & {item["id"] for item in foreign_proposals}
    )
    unknown_proposals = store.list_proposals_page(
        limit=2, workspace_id="workspace:memory-pagination-unknown"
    )
    assert unknown_proposals == {
        "items": [],
        "next_cursor": None,
        "pending_count": 0,
    }

    local_memories = [
        store.approve(item["id"], workspace_id=local_workspace)
        for item in local_proposals
    ]
    foreign_memories = [
        store.approve(item["id"], workspace_id=foreign_workspace)
        for item in foreign_proposals
    ]
    first_memories = store.list_memories_page(
        limit=2, workspace_id=local_workspace
    )
    assert len(first_memories["items"]) == 2
    assert first_memories["next_cursor"]
    second_memories = store.list_memories_page(
        limit=2,
        cursor=first_memories["next_cursor"],
        workspace_id=local_workspace,
    )
    assert len(second_memories["items"]) == 1
    assert second_memories["next_cursor"] is None
    assert {
        item["id"]
        for item in first_memories["items"] + second_memories["items"]
    } == {item["id"] for item in local_memories}
    assert not (
        {item["id"] for item in first_memories["items"] + second_memories["items"]}
        & {item["id"] for item in foreign_memories}
    )
    assert store.list_memories_page(
        limit=2, workspace_id="workspace:memory-pagination-unknown"
    ) == {"items": [], "next_cursor": None}

    local_events = store.list_events(workspace_id=local_workspace)
    foreign_events = store.list_events(workspace_id=foreign_workspace)
    assert local_events
    assert foreign_events
    assert all(event["workspace_id"] == local_workspace for event in local_events)
    assert all(event["workspace_id"] == foreign_workspace for event in foreign_events)
    assert store.list_events(
        workspace_id="workspace:memory-pagination-unknown"
    ) == []



def test_memory_event_writes_fail_closed_when_workspace_authorship_registry_is_missing(tmp_path):
    database = tmp_path / "damaged-memory-events.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    pending_approval = store.create_proposal(
        title="Approval rollback",
        content="Approval must remain pending when event authorship is unavailable.",
        rationale="Fail-closed regression.",
    )
    pending_rejection = store.create_proposal(
        title="Rejection rollback",
        content="Rejection must remain pending when event authorship is unavailable.",
        rationale="Fail-closed regression.",
    )
    active_proposal = store.create_proposal(
        title="Archive rollback",
        content="Archive must remain active when event authorship is unavailable.",
        rationale="Fail-closed regression.",
    )
    active_memory = store.approve(active_proposal["id"])

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE resource_authorship")

    tables = ("memory_proposals", "memory_items", "memory_events")

    def snapshot():
        with sqlite3.connect(database) as connection:
            return {
                table: connection.execute(
                    f"SELECT * FROM {table} ORDER BY rowid"
                ).fetchall()
                for table in tables
            }

    before = snapshot()
    denied_operations = (
        lambda: store.create_proposal(
            title="Unattributed proposal",
            content="This write must be rejected.",
            rationale="The authorship registry is missing.",
        ),
        lambda: store.approve(pending_approval["id"]),
        lambda: store.reject(pending_rejection["id"]),
        lambda: store.set_archived(active_memory["id"], True),
    )
    for operation in denied_operations:
        with pytest.raises(PermissionError, match="Memory events require"):
            operation()
        assert snapshot() == before


@pytest.mark.parametrize(
    "damage",
    [
        "missing_v5_marker",
        "renamed_v5_marker",
        "missing_schema_migrations",
        "missing_name_column",
        "coerced_version",
        "non_finite_version",
        "duplicate_version",
    ],
)
def test_memory_event_reads_fail_closed_on_damaged_authorship_history(tmp_path, damage):
    database = tmp_path / f"damaged-memory-read-{damage}.sqlite3"
    create_app(str(database))
    store = MemoryStore(database)
    proposal = store.create_proposal(
        title="Private event history",
        content="A damaged migration ledger must not authorize event reads.",
        rationale="Fail-closed event-read regression.",
    )
    assert store.list_events(proposal_id=proposal["id"])

    with sqlite3.connect(database) as connection:
        if damage == "missing_v5_marker":
            cursor = connection.execute(
                "DELETE FROM schema_migrations WHERE version = 5"
            )
            assert cursor.rowcount == 1
        elif damage == "renamed_v5_marker":
            cursor = connection.execute(
                "UPDATE schema_migrations SET name = ? WHERE version = 5",
                ("damaged_resource_authorship_registry",),
            )
            assert cursor.rowcount == 1
        elif damage == "missing_schema_migrations":
            connection.execute("DROP TABLE schema_migrations")
        elif damage == "missing_name_column":
            connection.execute("DROP TABLE schema_migrations")
            connection.execute(
                "CREATE TABLE schema_migrations(version TEXT PRIMARY KEY)"
            )
            connection.execute(
                "INSERT INTO schema_migrations(version) VALUES ('5')"
            )
        elif damage == "duplicate_version":
            connection.execute("DROP TABLE schema_migrations")
            connection.execute(
                "CREATE TABLE schema_migrations(version INTEGER, name TEXT)"
            )
            connection.executemany(
                "INSERT INTO schema_migrations(version, name) VALUES (?, ?)",
                [
                    (5, "resource_authorship_registry"),
                    (5, "resource_authorship_registry_shadow"),
                ],
            )
        else:
            connection.execute("DROP TABLE schema_migrations")
            connection.execute(
                "CREATE TABLE schema_migrations(version REAL, name TEXT)"
            )
            value = float("inf") if damage == "non_finite_version" else 5.5
            connection.execute(
                "INSERT INTO schema_migrations(version, name) VALUES (?, ?)",
                (value, "resource_authorship_registry"),
            )

    with pytest.raises(PermissionError, match="Memory events require"):
        store.list_events(proposal_id=proposal["id"])
