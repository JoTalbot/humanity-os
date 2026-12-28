"""Cross-workspace and non-author negative coverage for the 0.3 acceptance items.

The 0.3c checklist requires three things of the resource layer: that every
store create path attributes its resource to an author, that a principal only
sees the resources it is allowed to see, and that no path crosses a workspace
boundary. The existing suites cover those properties family by family. This
module states them once, in one matrix, over the families that the checklist
names as still open: knowledge, documents and memory, plus the dependent
relationships, the exports and the event histories.

The negative case has two halves. A *non-author* principal shares the
workspace with the author but did not create the resource, so a
personal-private resource must stay hidden. A *foreign workspace* is a
different workspace altogether, so nothing of the owner workspace may appear
there either.

Every assertion is written against a secret marker that only the created
resource carries, so the check does not depend on the shape of the response.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from humanity_os.app import create_app
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID

COLLABORATOR = "principal:collaborator"
COLLABORATOR_WORKSPACE = "workspace:collaborator-space"
CREATED_AT = "2026-12-28T00:00:00+00:00"
SECRET = "secret-marker-of-the-owner-record"


def _add_collaborator(database: Path) -> None:
    """Add a principal that shares the owner workspace and owns another one."""
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Collaborator', 'active', ?)""",
            (COLLABORATOR, CREATED_AT),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'collaborator-space', 'Collaborator space',
                         'shared', 'workspace', ?, ?)""",
            (COLLABORATOR_WORKSPACE, COLLABORATOR, CREATED_AT),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', ?)""",
            (
                "membership:collaborator-space",
                COLLABORATOR_WORKSPACE,
                COLLABORATOR,
                CREATED_AT,
            ),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active', ?)""",
            (
                "membership:collaborator-owner-space",
                OWNER_WORKSPACE_ID,
                COLLABORATOR,
                CREATED_AT,
            ),
        )
        connection.commit()


def _mentions(payload: object, needle: str = SECRET) -> bool:
    """Does the payload disclose the marker anywhere?"""
    return needle in json.dumps(payload, default=str)


def _app(tmp_path: Path, name: str):
    database = tmp_path / f"{name}.sqlite3"
    app = create_app(str(database))
    _add_collaborator(database)
    return database, app


def test_private_knowledge_is_invisible_to_a_non_author_of_the_same_workspace(
    tmp_path,
) -> None:
    database, app = _app(tmp_path, "knowledge-non-author")
    store = app.state.knowledge_store

    record = store.create(
        KnowledgeRecord(
            kind="observation", title="Owner note", content=SECRET,
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    # The collaborator shares the workspace but did not author the record.
    assert store.get(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    ) is None
    assert store.list(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    ) == []
    assert store.list_revisions(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    ) == []
    assert store.update(
        KnowledgeRecord(
            kind="observation", title="Rewritten", content=SECRET, id=record.id,
        ),
        "collaborator rewrite",
        "system",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=COLLABORATOR,
        principal_id=COLLABORATOR,
    ) is None
    assert store.delete(
        record.id, workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    ) is False

    # The export refuses to run rather than disclosing another principal's
    # personal-private resource.
    with pytest.raises(PermissionError):
        store.export_workspace(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
        )

    # The author still exports their own workspace.
    exported = store.export_workspace(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert _mentions(exported)

    # The record itself is untouched.
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT payload FROM knowledge WHERE id = ?", (record.id,)
        ).fetchone()
    assert row is not None
    assert "Owner note" in row[0]


def test_private_documents_are_invisible_to_a_non_author_of_the_same_workspace(
    tmp_path,
) -> None:
    database, app = _app(tmp_path, "documents-non-author")
    documents = app.state.document_store

    document = documents.create(
        "owner-notes.txt", f"Document body {SECRET}",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    assert documents.get(
        document["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    ) is None
    page = documents.list_page(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    )
    assert not _mentions(page)
    assert documents.search(
        "owner-notes", workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    ) == []
    context = documents.prepare_context(
        "owner-notes", workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    )
    assert not _mentions(context)
    assert documents.delete(
        document["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=COLLABORATOR,
        actor_kind="human",
    ) is False

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM documents WHERE id = ?", (document["id"],)
        ).fetchone()[0] == 1


def test_private_memory_and_its_events_are_invisible_to_a_non_author(
    tmp_path,
) -> None:
    database, app = _app(tmp_path, "memory-non-author")
    memory = app.state.memory_store

    proposal = memory.create_proposal(
        title="Owner proposal",
        content=f"Proposal body {SECRET}",
        rationale="Keep it private.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    approved = memory.approve(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    assert memory.get_proposal(
        proposal["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    ) is None
    assert memory.list_proposals(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    ) == []
    assert memory.get_memory(
        approved["id"], workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    ) is None
    assert memory.list_memories(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=COLLABORATOR
    ) == []
    assert memory.list_events(
        proposal_id=proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=COLLABORATOR,
    ) == []
    assert memory.list_events(
        memory_id=approved["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=COLLABORATOR,
    ) == []
    assert memory.set_archived(
        approved["id"], True,
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=COLLABORATOR,
        principal_id=COLLABORATOR,
    ) is None

    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT status FROM memory_items WHERE id = ?", (approved["id"],)
        ).fetchone()[0] == "active"


def test_no_workspace_can_reach_another_workspaces_records(tmp_path) -> None:
    """Every family stays inside the workspace that produced it."""
    _database, app = _app(tmp_path, "cross-workspace")
    store = app.state.knowledge_store
    documents = app.state.document_store
    memory = app.state.memory_store

    record = store.create(
        KnowledgeRecord(
            kind="observation", title="Owner note", content=SECRET,
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    document = documents.create(
        "owner-notes.txt", f"Document body {SECRET}",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    proposal = memory.create_proposal(
        title="Owner proposal",
        content=f"Proposal body {SECRET}",
        rationale="Keep it private.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )

    for workspace in (COLLABORATOR_WORKSPACE, "workspace:unknown"):
        assert store.get(
            record.id, workspace_id=workspace, principal_id=OWNER_PRINCIPAL_ID
        ) is None
        assert store.list(
            workspace_id=workspace, principal_id=OWNER_PRINCIPAL_ID
        ) == []
        assert documents.get(
            document["id"], workspace_id=workspace, principal_id=OWNER_PRINCIPAL_ID
        ) is None
        assert not _mentions(
            documents.list_page(
                workspace_id=workspace, principal_id=OWNER_PRINCIPAL_ID
            )
        )
        assert memory.get_proposal(
            proposal["id"], workspace_id=workspace, principal_id=OWNER_PRINCIPAL_ID
        ) is None
        assert memory.list_events(
            proposal_id=proposal["id"],
            workspace_id=workspace,
            principal_id=OWNER_PRINCIPAL_ID,
        ) == []


def test_every_created_domain_row_is_attributed_to_an_author(tmp_path) -> None:
    """The authorship registry covers every row the stores create."""
    database, app = _app(tmp_path, "attribution")
    store = app.state.knowledge_store
    documents = app.state.document_store
    memory = app.state.memory_store

    store.create(
        KnowledgeRecord(
            kind="observation", title="Owner note", content=SECRET,
        ),
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    documents.create(
        "owner-notes.txt", f"Document body {SECRET}",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    proposal = memory.create_proposal(
        title="Owner proposal",
        content=f"Proposal body {SECRET}",
        rationale="Keep it private.",
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
    )
    memory.approve(
        proposal["id"],
        workspace_id=OWNER_WORKSPACE_ID,
        actor_id=OWNER_PRINCIPAL_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    # `document_sources` only carries rows for an original binary source, which
    # this fixture does not create, so it is checked for parity without the
    # non-empty requirement.
    populated = (
        "knowledge", "knowledge_revisions", "documents", "document_chunks",
        "memory_proposals", "memory_items", "memory_events",
    )
    families = populated + ("document_sources",)
    with sqlite3.connect(database) as connection:
        for family in families:
            rows = connection.execute(
                f"SELECT COUNT(*) FROM {family}"
            ).fetchone()[0]
            attributed = connection.execute(
                "SELECT COUNT(*) FROM resource_authorship WHERE resource_type = ?",
                (family,),
            ).fetchone()[0]
            assert attributed == rows, (
                f"{family} has {rows} rows but {attributed} authorship rows"
            )
            if family in populated:
                assert rows > 0, f"{family} has no rows to attribute"
