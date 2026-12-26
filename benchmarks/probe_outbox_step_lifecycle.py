"""Research-only SQLite model for plan-step / transactional-outbox lifecycle gates.

This is a deterministic design probe. It performs no network I/O, starts no
worker, and does not modify HUMANITY OS runtime code.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

SCHEMA = """
CREATE TABLE executions (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK(status IN ('running','completed','cancelled'))
);
CREATE TABLE steps (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL REFERENCES executions(id),
    status TEXT NOT NULL CHECK(status IN ('leased','completed','cancelled','failed'))
);
CREATE TABLE operations (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL REFERENCES executions(id),
    step_id TEXT NOT NULL REFERENCES steps(id),
    status TEXT NOT NULL CHECK(status IN
        ('pending','claimed','unknown','delivered','dead','cancelled')),
    claim_token TEXT
);
CREATE TABLE lifecycle_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    execution_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    operation_id TEXT,
    event_type TEXT NOT NULL
);
"""


def connect(path: Path) -> sqlite3.Connection:
    c = sqlite3.connect(path, timeout=10, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c


def setup(path: Path) -> None:
    with connect(path) as c:
        c.executescript(SCHEMA)
        c.execute("INSERT INTO executions VALUES('exec-1','running')")
        c.execute("INSERT INTO steps VALUES('step-1','exec-1','leased')")


def enqueue(path: Path, op_id: str) -> None:
    with connect(path) as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute(
            "INSERT INTO operations(id,execution_id,step_id,status) "
            "VALUES(?, 'exec-1', 'step-1', 'pending')", (op_id,)
        )
        c.execute(
            "INSERT INTO lifecycle_events(execution_id,step_id,operation_id,event_type) "
            "VALUES('exec-1','step-1',?,'operation_enqueued')", (op_id,)
        )
        c.commit()


def complete_step(path: Path) -> bool:
    """Complete only when every associated operation is reconciled terminal."""
    with connect(path) as c:
        c.execute("BEGIN IMMEDIATE")
        unresolved = c.execute(
            "SELECT 1 FROM operations WHERE step_id='step-1' "
            "AND status NOT IN ('delivered','cancelled') LIMIT 1"
        ).fetchone()
        if unresolved:
            c.rollback()
            return False
        changed = c.execute(
            "UPDATE steps SET status='completed' "
            "WHERE id='step-1' AND status='leased' "
            "AND EXISTS (SELECT 1 FROM executions e "
            "WHERE e.id=steps.execution_id AND e.status='running')"
        ).rowcount
        if changed != 1:
            c.rollback()
            return False
        c.execute(
            "INSERT INTO lifecycle_events(execution_id,step_id,event_type) "
            "VALUES('exec-1','step-1','step_completed')"
        )
        c.commit()
        return True


def claim_operation(path: Path, op_id: str, token: str) -> bool:
    """Claim only while the parent execution is running and step is leased."""
    with connect(path) as c:
        c.execute("BEGIN IMMEDIATE")
        changed = c.execute(
            "UPDATE operations SET status='claimed',claim_token=? "
            "WHERE id=? AND status='pending' "
            "AND EXISTS (SELECT 1 FROM steps s JOIN executions e "
            "ON e.id=s.execution_id WHERE s.id=operations.step_id "
            "AND s.status='leased' AND e.status='running')",
            (token, op_id),
        ).rowcount
        if changed != 1:
            c.rollback()
            return False
        c.execute(
            "INSERT INTO lifecycle_events(execution_id,step_id,operation_id,event_type) "
            "SELECT execution_id,step_id,id,'operation_claimed' "
            "FROM operations WHERE id=?", (op_id,)
        )
        c.commit()
        return True


def reconcile(path: Path, op_id: str, outcome: str) -> None:
    if outcome not in {"delivered", "cancelled"}:
        raise ValueError("only explicit delivered/cancelled reconciliation is terminal")
    with connect(path) as c:
        c.execute("BEGIN IMMEDIATE")
        changed = c.execute(
            "UPDATE operations SET status=?,claim_token=NULL "
            "WHERE id=? AND status IN ('claimed','unknown','pending')",
            (outcome, op_id),
        ).rowcount
        if changed != 1:
            c.rollback()
            raise RuntimeError("operation is not reconcilable")
        c.execute(
            "INSERT INTO lifecycle_events(execution_id,step_id,operation_id,event_type) "
            "SELECT execution_id,step_id,id,? FROM operations WHERE id=?",
            ("operation_" + outcome, op_id),
        )
        c.commit()


def snapshot(path: Path) -> dict:
    with connect(path) as c:
        return {
            "execution": dict(c.execute("SELECT * FROM executions").fetchone()),
            "step": dict(c.execute("SELECT * FROM steps").fetchone()),
            "operations": [dict(r) for r in c.execute(
                "SELECT id,status,claim_token FROM operations ORDER BY id"
            )],
            "events": [dict(r) for r in c.execute(
                "SELECT step_id,operation_id,event_type FROM lifecycle_events ORDER BY id"
            )],
            "integrity": c.execute("PRAGMA integrity_check").fetchone()[0],
        }


def run_probe() -> dict:
    assertions = {}
    with tempfile.TemporaryDirectory(prefix="humanity-outbox-lifecycle-") as tmp:
        path = Path(tmp) / "lifecycle.sqlite"
        setup(path)

        enqueue(path, "op-premature")
        before = snapshot(path)
        assertions["premature_step_completion_blocked"] = (
            not complete_step(path) and snapshot(path) == before
        )
        assertions["eligible_pending_operation_claimed"] = claim_operation(
            path, "op-premature", "token-1"
        )
        claimed_snapshot = snapshot(path)
        assertions["claimed_operation_blocks_step_completion"] = (
            not complete_step(path) and snapshot(path) == claimed_snapshot
        )
        reconcile(path, "op-premature", "delivered")
        assertions["step_completes_after_explicit_delivery_reconciliation"] = (
            complete_step(path)
        )

        # A terminal parent must not produce new dispatch claims.
        with connect(path) as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("INSERT INTO steps VALUES('step-2','exec-1','completed')")
            c.execute("INSERT INTO operations VALUES('op-terminal-parent','exec-1',"
                      "'step-2','pending',NULL)")
            c.commit()
        assertions["completed_parent_step_cannot_be_claimed"] = (
            not claim_operation(path, "op-terminal-parent", "token-2")
        )

        # Unknown outcome represents a possibly completed remote effect; it is
        # not silently treated as success or cancellation.
        with connect(path) as c:
            c.execute("INSERT INTO steps VALUES('step-3','exec-1','leased')")
            c.execute("INSERT INTO operations VALUES('op-unknown','exec-1',"
                      "'step-3','unknown',NULL)")
        with connect(path) as c:
            c.execute("BEGIN IMMEDIATE")
            changed = c.execute(
                "UPDATE steps SET status='completed' WHERE id='step-3' "
                "AND NOT EXISTS (SELECT 1 FROM operations o WHERE o.step_id=steps.id "
                "AND o.status NOT IN ('delivered','cancelled'))"
            ).rowcount
            c.rollback()
        assertions["unknown_outcome_blocks_completion"] = changed == 0

        # A cancelled execution must not dispatch even if a step still appears leased.
        with connect(path) as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("INSERT INTO steps VALUES('step-4','exec-1','leased')")
            c.execute("INSERT INTO operations VALUES('op-cancelled-parent','exec-1',"
                      "'step-4','pending',NULL)")
            c.execute("UPDATE executions SET status='cancelled' WHERE id='exec-1'")
            c.commit()
        assertions["cancelled_execution_cannot_be_claimed"] = (
            not claim_operation(path, "op-cancelled-parent", "token-3")
        )

        # A terminal dead-letter is not equivalent to successful reconciliation.
        with connect(path) as c:
            c.execute("UPDATE executions SET status='running' WHERE id='exec-1'")
            c.execute("INSERT INTO steps VALUES('step-5','exec-1','leased')")
            c.execute("INSERT INTO operations VALUES('op-dead','exec-1','step-5','dead',NULL)")
            c.execute("UPDATE executions SET status='running' WHERE id='exec-1'")
        assertions["dead_letter_requires_explicit_reconciliation"] = (
            not complete_step_for(path, "step-5")
        )

        # Explicit cancellation before dispatch is a reconciled terminal state.
        with connect(path) as c:
            c.execute("INSERT INTO steps VALUES('step-6','exec-1','leased')")
            c.execute("INSERT INTO operations VALUES('op-cancel-before-claim','exec-1',"
                      "'step-6','pending',NULL)")
        reconcile(path, "op-cancel-before-claim", "cancelled")
        assertions["pre_dispatch_cancellation_allows_completion"] = (
            complete_step_for(path, "step-6")
        )

        # Cancellation after claim cannot prove that the remote effect did not happen.
        with connect(path) as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("INSERT INTO steps VALUES('step-7','exec-1','leased')")
            c.execute("INSERT INTO operations VALUES('op-cancel-after-claim','exec-1',"
                      "'step-7','claimed','token-in-flight')")
            c.execute("UPDATE operations SET status='unknown',claim_token=NULL "
                      "WHERE id='op-cancel-after-claim'")
            c.execute(
                "INSERT INTO lifecycle_events(execution_id,step_id,operation_id,event_type) "
                "VALUES('exec-1','step-7','op-cancel-after-claim','operation_outcome_unknown')"
            )
            c.commit()
        assertions["post_claim_cancellation_remains_unknown_and_blocks_completion"] = (
            not complete_step_for(path, "step-7")
        )

        result = snapshot(path)
        assert all(assertions.values()), assertions
        assert result["integrity"] == "ok"
        return {
            "assertions": assertions,
            "assertions_passed": sum(assertions.values()),
            "assertions_total": len(assertions),
            "final_snapshot": result,
            "evidence_scope": "synthetic SQLite lifecycle model; no production runtime or network delivery",
        }


def complete_step_for(path: Path, step_id: str) -> bool:
    with connect(path) as c:
        c.execute("BEGIN IMMEDIATE")
        unresolved = c.execute(
            "SELECT 1 FROM operations WHERE step_id=? "
            "AND status NOT IN ('delivered','cancelled') LIMIT 1", (step_id,)
        ).fetchone()
        if unresolved:
            c.rollback()
            return False
        changed = c.execute(
            "UPDATE steps SET status='completed' WHERE id=? AND status='leased' "
            "AND EXISTS (SELECT 1 FROM executions e "
            "WHERE e.id=steps.execution_id AND e.status='running')", (step_id,)
        ).rowcount
        if changed != 1:
            c.rollback()
            return False
        c.commit()
        return True


if __name__ == "__main__":
    print(json.dumps(run_probe(), indent=2, sort_keys=True))
