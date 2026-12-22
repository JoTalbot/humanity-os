import sqlite3

from fastapi.testclient import TestClient

from humanity_os.app import create_app
from humanity_os.schema import OWNER_PRINCIPAL_ID, OWNER_WORKSPACE_ID


def _add_editor(database, principal_id):
    with sqlite3.connect(database) as connection:
        connection.execute(
            """INSERT INTO principals(id, kind, display_name, status, created_at)
               VALUES (?, 'human', ?, 'active', '2026-12-15T00:00:00+00:00')""",
            (principal_id, principal_id),
        )
        connection.execute(
            """INSERT INTO workspace_memberships(
                   id, workspace_id, principal_id, role, status, created_at
               ) VALUES (?, ?, ?, 'editor', 'active',
                         '2026-12-15T00:00:00+00:00')""",
            (f"membership:{principal_id}", OWNER_WORKSPACE_ID, principal_id),
        )


def test_private_agent_runs_and_events_are_visible_only_to_their_author(tmp_path):
    database = tmp_path / "private-agent-authorship.sqlite3"
    app = create_app(str(database))
    author_id = "principal:private-agent-author"
    other_editor_id = "principal:private-agent-other-editor"
    _add_editor(database, author_id)
    _add_editor(database, other_editor_id)

    runtime_store = app.state.agent_runtime.store
    run_id = runtime_store.start_run(
        "researcher",
        "documents.search",
        "private-agent-run-input-digest",
        workspace_id=OWNER_WORKSPACE_ID,
        principal_id=author_id,
    )
    runtime_store.finish_run(run_id, result_digest="private-agent-result-digest",
                             workspace_id=OWNER_WORKSPACE_ID)

    author_runs = runtime_store.list_runs(
        workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    )
    author_event_records = runtime_store.list_events(
        run_id=run_id, workspace_id=OWNER_WORKSPACE_ID, principal_id=author_id
    )
    assert [run["id"] for run in author_runs] == [run_id]
    assert {event["event_type"] for event in author_event_records} == {
        "tool_invocation_started", "tool_invocation_completed"
    }

    # Neither the workspace owner nor another active Editor inherits private
    # agent history merely by having membership or administrative authority.
    for principal_id in (OWNER_PRINCIPAL_ID, other_editor_id):
        assert runtime_store.list_runs(
            workspace_id=OWNER_WORKSPACE_ID, principal_id=principal_id
        ) == []
        assert runtime_store.list_events(
            run_id=run_id,
            workspace_id=OWNER_WORKSPACE_ID,
            principal_id=principal_id,
        ) == []
        assert all(
            event["id"] not in {
                item["id"] for item in runtime_store.list_events(
                    workspace_id=OWNER_WORKSPACE_ID, principal_id=principal_id
                )
            }
            for event in author_event_records
        )

    # The owner-facing HTTP collections must apply the same private-author filter,
    # including the unfiltered event feed.
    owner_client = TestClient(app, client=("127.0.0.1", 50000))
    owner_session, _ = app.state.auth_store.create_session(OWNER_PRINCIPAL_ID)
    owner_client.cookies.set("humanity_session", owner_session)
    assert owner_client.get("/v1/agents/runs").json()["items"] == []
    assert owner_client.get(
        f"/v1/agents/events?run_id={run_id}"
    ).json()["items"] == []
    assert owner_client.get("/v1/agents/events").json()["items"] == []

    # Non-owner HTTP access remains fail-closed until the full acceptance
    # matrix in Issue #42 is complete. Store-level author filtering is tested above.
    author_client = TestClient(app, client=("127.0.0.1", 50001))
    author_session, _ = app.state.auth_store.create_session(author_id)
    author_client.cookies.set("humanity_session", author_session)
    author_runs = author_client.get("/v1/agents/runs")
    author_events_response = author_client.get(f"/v1/agents/events?run_id={run_id}")
    assert author_runs.status_code == 403
    assert author_events_response.status_code == 403
    assert run_id not in author_runs.text
    assert run_id not in author_events_response.text
    assert "private-agent-result-digest" not in author_events_response.text

    other_client = TestClient(app, client=("127.0.0.1", 50002))
    other_session, _ = app.state.auth_store.create_session(other_editor_id)
    other_client.cookies.set("humanity_session", other_session)
    other_runs = other_client.get("/v1/agents/runs")
    other_events = other_client.get(f"/v1/agents/events?run_id={run_id}")
    assert other_runs.status_code == 403
    assert other_events.status_code == 403
    assert run_id not in other_runs.text
    assert run_id not in other_events.text
    other_event_feed = other_client.get("/v1/agents/events")
    assert other_event_feed.status_code == 403
    assert run_id not in other_event_feed.text
    assert "private-agent-result-digest" not in other_event_feed.text

    with sqlite3.connect(database) as connection:
        authorship = {
            (row[0], row[1], row[2], row[3])
            for row in connection.execute(
                """SELECT resource_type, resource_id, actor_kind, actor_id
                   FROM resource_authorship
                   WHERE resource_type IN ('agent_runs', 'agent_events')
                     AND workspace_id = ?""",
                (OWNER_WORKSPACE_ID,),
            )
        }
    expected = {
        ("agent_runs", run_id, "human", author_id),
        *(("agent_events", event["id"], "human", author_id)
          for event in author_event_records),
    }
    assert expected <= authorship
