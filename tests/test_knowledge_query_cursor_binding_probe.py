from datetime import UTC, datetime, timedelta

from humanity_os.auth import AuthStore
from humanity_os.models import KnowledgeRecord
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID
from humanity_os.store import KnowledgeStore


def test_knowledge_cursor_replay_across_search_queries_skips_matching_rows(tmp_path):
    database = tmp_path / "knowledge-query-cursor.sqlite3"
    AuthStore(database)
    store = KnowledgeStore(database)
    base = datetime(2026, 12, 28, tzinfo=UTC)

    records = [
        ("beta-newest", "beta", base + timedelta(seconds=3)),
        ("alpha-middle", "alpha", base + timedelta(seconds=2)),
        ("beta-oldest", "beta", base + timedelta(seconds=1)),
    ]
    for record_id, term, created_at in records:
        store.create(
            KnowledgeRecord(
                id=record_id,
                kind="observation",
                title=f"{term} knowledge",
                content=f"body for {term}",
                visibility="shared",
                created_at=created_at,
                updated_at=created_at,
            ),
            workspace_id=OWNER_WORKSPACE_ID,
            actor_id=OWNER_PRINCIPAL_ID,
        )

    alpha_first_page = store.list(
        limit=1, query="alpha",
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    assert [record.id for record in alpha_first_page] == ["alpha-middle"]
    cursor = store.encode_cursor(
        alpha_first_page[-1],
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    # The same cursor is accepted for a different query because v2 binds only
    # workspace/principal, not the query that defined the first page.
    beta_all = store.list(
        limit=10, query="beta",
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )
    beta_after_replayed_cursor = store.list(
        limit=10, cursor=cursor, query="beta",
        workspace_id=OWNER_WORKSPACE_ID, principal_id=OWNER_PRINCIPAL_ID,
    )

    assert {record.id for record in beta_all} == {"beta-newest", "beta-oldest"}
    assert [record.id for record in beta_after_replayed_cursor] == ["beta-oldest"]
    assert "beta-newest" not in {record.id for record in beta_after_replayed_cursor}
