"""Constructor input-coercion regressions for Agent Plan Execution leases."""

import pytest

from humanity_os.agent_plan_execution import AgentPlanExecutionStore


@pytest.mark.parametrize(
    "duration",
    [
        b"not-a-number",
        bytearray(b"not-a-number"),
        [],
        {},
        (),
        set(),
        object(),
        memoryview(b"not-a-number"),
    ],
)
def test_execution_store_rejects_uncoercible_lease_durations_before_database_access(
    tmp_path, monkeypatch, duration
):
    def unexpected_database_access(self):
        pytest.fail("invalid lease duration must be rejected before SQLite access")

    monkeypatch.setattr(AgentPlanExecutionStore, "_connect", unexpected_database_access)

    with pytest.raises(
        ValueError, match="Execution lease duration must be finite and positive"
    ):
        AgentPlanExecutionStore(
            tmp_path / "execution.sqlite3",
            lease_duration_seconds=duration,
        )
