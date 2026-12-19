from __future__ import annotations

import sqlite3

import pytest

from humanity_os.agent_plans import AgentPlanProposal, AgentPlanStore
from humanity_os.schema import OWNER_PRINCIPAL_ID


def proposal(**overrides):
    values = {
        "agent_id": "researcher",
        "title": "Summarize local source material",
        "steps": [
            {"tool_name": "knowledge.search", "arguments": {"query": "climate"}},
            {"tool_name": "documents.context", "arguments": {"query": "climate impacts"}},
        ],
    }
    values.update(overrides)
    return AgentPlanProposal.model_validate(values)


def test_plan_requires_owner_and_valid_profile_tool_allowlist(tmp_path):
    store = AgentPlanStore(tmp_path / "plans.sqlite3")
    with pytest.raises(PermissionError):
        store.create_plan(
            proposal(), workspace_id="workspace:local-owner", principal_id="principal:other"
        )
    with pytest.raises(PermissionError):
        store.create_plan(
            proposal(steps=[{"tool_name": "knowledge.search", "arguments": {"query": "x"}}],
                     agent_id="curator"),
            workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID,
        )


def test_plan_is_persisted_awaiting_owner_approval_without_execution(tmp_path):
    store = AgentPlanStore(tmp_path / "plans.sqlite3")
    plan = store.create_plan(
        proposal(), workspace_id="workspace:local-owner",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert plan["status"] == "awaiting_approval"
    assert len(plan["steps"]) == 2
    assert [event["event_type"] for event in plan["events"]] == ["plan_proposed"]
    assert plan["steps"][0]["tool_name"] == "knowledge.search"
    assert store.list_plans(
        workspace_id="workspace:local-owner", principal_id=OWNER_PRINCIPAL_ID
    )[0]["id"] == plan["id"]


def test_owner_approval_is_explicit_audited_and_single_transition(tmp_path):
    store = AgentPlanStore(tmp_path / "plans.sqlite3")
    plan = store.create_plan(
        proposal(), workspace_id="workspace:local-owner",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    approved = store.approve_plan(
        plan["id"], workspace_id="workspace:local-owner",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert approved["status"] == "approved"
    assert approved["decided_by"] == OWNER_PRINCIPAL_ID
    assert [event["event_type"] for event in approved["events"]] == [
        "plan_proposed", "plan_approved"
    ]
    with pytest.raises(ValueError):
        store.cancel_plan(
            plan["id"], workspace_id="workspace:local-owner",
            principal_id=OWNER_PRINCIPAL_ID,
        )


def test_plan_cancellation_is_audited_and_terminal(tmp_path):
    store = AgentPlanStore(tmp_path / "plans.sqlite3")
    plan = store.create_plan(
        proposal(), workspace_id="workspace:local-owner",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    cancelled = store.cancel_plan(
        plan["id"], workspace_id="workspace:local-owner",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    assert cancelled["status"] == "cancelled"
    assert [event["event_type"] for event in cancelled["events"]] == [
        "plan_proposed", "plan_cancelled"
    ]
    with pytest.raises(ValueError):
        store.approve_plan(
            plan["id"], workspace_id="workspace:local-owner",
            principal_id=OWNER_PRINCIPAL_ID,
        )


def test_plan_reads_are_workspace_scoped_and_events_are_append_only(tmp_path):
    database = tmp_path / "plans.sqlite3"
    store = AgentPlanStore(database)
    plan = store.create_plan(
        proposal(), workspace_id="workspace:local-owner",
        principal_id=OWNER_PRINCIPAL_ID,
    )
    with pytest.raises(LookupError):
        store.get_plan(
            plan["id"], workspace_id="workspace:other",
            principal_id=OWNER_PRINCIPAL_ID,
        )
    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE agent_plan_events SET event_type = 'tampered' WHERE plan_id = ?",
                (plan["id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM agent_plan_events WHERE plan_id = ?", (plan["id"],)
            )
