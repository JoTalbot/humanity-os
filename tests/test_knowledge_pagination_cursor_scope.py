import sqlite3

import pytest

from humanity_os.auth import AuthStore
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def test_knowledge_pagination_cursor_is_bound_to_workspace_and_principal(tmp_path):
    database = tmp_path / "knowledge-pagination-scope.sqlite3"
    AuthStore(database)
    store = KnowledgeStore(database)
    foreign_principal = "principal:knowledge-cursor-foreign"
    foreign_workspace = "workspace:knowledge-cursor-foreign"

    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', 'Knowledge Cursor Foreign', 'active',
                       '2026-12-14T00:00:00+00:00')""",
            (foreign_principal,),
        )
        connection.execute(
            """INSERT INTO workspaces(
                   id, slug, name, kind, privacy_mode, created_by_principal_id, created_at
               ) VALUES (?, 'knowledge-cursor-foreign', 'Knowledge Cursor Foreign',
                         'shared', 'workspace', ?, '2026-12-14T00:00:00+00:00')""",
            (foreign_workspace, OWNER_PRINCIPAL_ID),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES ('membership:knowledge-cursor-foreign', ?, ?, 'owner', 'active',
                         '2026-12-14T00:00:00+00:00')""",
            (foreign_workspace, foreign_principal),
        )

    owner_records = []
    foreign_records = []
    for index in range(2):
        owner_records.append(
            store.create(
                KnowledgeRecord(
                    kind="observation",
                    title=f"Owner knowledge cursor {index}",
                    content=f"Owner workspace knowledge {index}",
                    visibility="workspace",
                ),
                workspace_id=OWNER_WORKSPACE_ID,
                actor_id=OWNER_PRINCIPAL_ID,
            )
        )
        foreign_records.append(
            store.create(
                KnowledgeRecord(
                    kind="observation",
                    title=f"Foreign knowledge cursor {index}",
                    content=f"Foreign workspace knowledge {index}",
                    visibility="workspace",
                ),
                workspace_id=foreign_workspace,
                actor_id=foreign_principal,
            )
        )

    owner_page = store.list(
        limit=1, workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID
    )
    assert len(owner_page) == 1
    cursor = store.encode_cursor(
        owner_page[-1],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    with pytest.raises(ValueError, match="Invalid pagination cursor"):
        store.list(
            limit=1, cursor=cursor,
            workspace_id=foreign_workspace, principal_id=foreign_principal,
        )
    with pytest.raises(ValueError, match="Invalid pagination cursor"):
        store.list(
            limit=1, cursor=cursor,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id="principal:other-knowledge-reader",
        )

    owner_next = store.list(
        limit=1, cursor=cursor,
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert len(owner_next) == 1
    assert {record.id for record in owner_page + owner_next} == {
        record.id for record in owner_records
    }
