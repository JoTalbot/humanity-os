import pytest

from humanity_os.memory import MemoryStore


@pytest.fixture
def store(tmp_path, monkeypatch):
    memory = MemoryStore(tmp_path / "memory-null-workspace-reads.sqlite3")

    def unexpected_database_access():
        raise AssertionError("null workspace scope must not access SQLite")

    monkeypatch.setattr(memory, "_connect", unexpected_database_access)
    return memory


@pytest.mark.parametrize(
    ("method", "args", "expected"),
    [
        ("get_proposal", ("proposal:unscoped",), None),
        ("get_memory", ("memory:unscoped",), None),
        (
            "list_proposals_page",
            (),
            {"items": [], "next_cursor": None, "pending_count": 0},
        ),
        ("list_memories_page", (), {"items": [], "next_cursor": None}),
        ("list_events", (), []),
    ],
)
def test_memory_reads_fail_closed_for_null_workspace_without_database_access(
    store, method, args, expected
):
    assert getattr(store, method)(*args, workspace_id=None) == expected
