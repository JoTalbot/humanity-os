"""Boundary regressions for Agent Runtime Outbox claim expiry."""

from datetime import UTC, datetime, timedelta
import sqlite3

import pytest

from humanity_os.agent_plan_execution import (
    AgentPlanExecutionLeaseLost,
    AgentPlanExecutionStore,
)
from humanity_os.agent_plans import AgentPlanProposal, AgentPlanStore
from humanity_os.schema import OWNER_PRINCIPAL_ID

