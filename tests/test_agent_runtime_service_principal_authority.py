"""Direct AgentRuntime calls must reject service identities, even with owner membership."""

import sqlite3

import pytest

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _count_rows(database, table):
    with sqlite3.connect(database) as connection:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _insert_service_owner_membership(database):
    service_principal_id = "principal:agent-service-authority"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'service', 'Agent Service', 'active',
                         '2027-01-01T00:00:00+00:00')""",
            (service_principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2027-01-01T00:00:00+00:00')""",
            (
                "membership:agent-service-authority",
                OWNER_WORKSPACE_ID,
                service_principal_id,
            ),
        )
    return service_principal_id


def _insert_second_human_owner(database):
    principal_id = "principal:agent-history-backup-owner"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(
                   id, kind, display_name, status, created_at
               ) VALUES (?, 'human', 'Backup Owner', 'active',
                         '2027-01-01T00:00:00+00:00')""",
            (principal_id,),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'owner', 'active', '2027-01-01T00:00:00+00:00')""",
            (
                "membership:agent-history-backup-owner",
                OWNER_WORKSPACE_ID,
                principal_id,
            ),
        )
    return principal_id


@pytest.mark.parametrize(
    ("agent_id", "tool_name", "arguments"),
    [
        ("researcher", "knowledge.search", {"query": "private"}),
        ("researcher", "documents.search", {"query": "private"}),
        ("researcher", "documents.context", {"query": "private context"}),
        ("curator", "documents.search", {"query": "private"}),
        ("curator", "documents.context", {"query": "private context"}),
        (
            "curator",
            "memory.propose",
            {
                "title": "Must remain uncreated",
                "content": "A service identity cannot propose durable memory.",
                "rationale": "Exercise the internal service boundary directly.",
            },
        ),
    ],
)
def test_agent_runtime_rejects_service_principal_with_forged_owner_membership(
    tmp_path, agent_id, tool_name, arguments
):
    database = tmp_path / "service-principal-agent-authority.sqlite3"
    app = create_app(str(database))
    service_principal_id = _insert_service_owner_membership(database)

    protected_tables = (
        "agent_runs",
        "agent_events",
        "memory_proposals",
        "memory_events",
        "resource_authorship",
        "auth_audit_events",
    )
    before = {
        table: _count_rows(database, table) for table in protected_tables
    }

    with pytest.raises(PermissionError, match="active workspace membership"):
        app.state.agent_runtime.invoke(
            agent_id,
            tool_name,
            arguments,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=service_principal_id,
        )

    after = {
        table: _count_rows(database, table) for table in protected_tables
    }
    assert after == before


def test_agent_runtime_store_rejects_service_principal_before_creating_run(tmp_path):
    database = tmp_path / "service-principal-agent-store.sqlite3"
    app = create_app(str(database))
    service_principal_id = _insert_service_owner_membership(database)

    protected_tables = (
        "agent_runs",
        "agent_events",
        "resource_authorship",
    )
    before = {
        table: _count_rows(database, table) for table in protected_tables
    }

    with pytest.raises(PermissionError, match="active workspace membership"):
        app.state.agent_runtime.store.start_run(
            "researcher",
            "knowledge.search",
            "0" * 64,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=service_principal_id,
        )

    after = {
        table: _count_rows(database, table) for table in protected_tables
    }
    assert after == before



def test_agent_runtime_store_rejects_missing_principal_before_creating_run(tmp_path):
    database = tmp_path / "missing-agent-store-principal.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store

    protected_tables = ("agent_runs", "agent_events", "resource_authorship")
    before = {table: _count_rows(database, table) for table in protected_tables}

    with pytest.raises(PermissionError, match="authenticated human principal"):
        store.start_run(
            "researcher",
            "knowledge.search",
            "1" * 64,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=None,
        )

    after = {table: _count_rows(database, table) for table in protected_tables}
    assert after == before


@pytest.mark.parametrize("history_method", ["list_runs", "list_events"])
def test_agent_runtime_store_rejects_missing_principal_for_history_reads(
    tmp_path, history_method
):
    database = tmp_path / "missing-agent-history-principal.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    run_id = store.start_run(
        "researcher",
        "knowledge.search",
        "2" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    protected_tables = ("agent_runs", "agent_events", "resource_authorship")
    before = {table: _count_rows(database, table) for table in protected_tables}

    if history_method == "list_runs":
        assert store.list_runs(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=None,
        ) == []
    else:
        assert store.list_events(
            run_id=run_id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=None,
        ) == []

    after = {table: _count_rows(database, table) for table in protected_tables}
    assert after == before

@pytest.mark.parametrize("history_method", ["list_runs", "list_events"])
@pytest.mark.parametrize(
    ("principal_kind", "principal_status"),
    [("service", "active"), ("human", "suspended")],
)
def test_agent_runtime_store_rejects_service_or_suspended_principal_for_history_reads(
    tmp_path, history_method, principal_kind, principal_status
):
    database = tmp_path / "inactive-agent-history-principal.sqlite3"
    app = create_app(str(database))
    store = app.state.agent_runtime.store
    run_id = store.start_run(
        "researcher",
        "knowledge.search",
        "3" * 64,
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=OWNER_PRINCIPAL_ID,
    )

    if principal_kind == "service":
        principal_id = _insert_service_owner_membership(database)
    else:
        _insert_second_human_owner(database)
        principal_id = OWNER_PRINCIPAL_ID
        with sqlite3.connect(database) as connection:
            connection.execute(
                "UPDATE principals SET status = ? WHERE id = ?",
                (principal_status, principal_id),
            )

    if history_method == "list_runs":
        assert store.list_runs(
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=principal_id,
        ) == []
    else:
        assert store.list_events(
            run_id=run_id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=principal_id,
        ) == []

