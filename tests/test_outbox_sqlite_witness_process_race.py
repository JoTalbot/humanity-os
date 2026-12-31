"""Cross-process CAS regression for the SQLite fake witness.

This exercises separate OS processes and SQLite connections, not just threads.
It remains a local research fixture and makes no multi-host/provider claim.
"""
from __future__ import annotations

import multiprocessing
from pathlib import Path

from research_prototypes.outbox_sqlite_witness import (
    SQLiteFakeWitness,
    WitnessConflict,
    WitnessTuple,
)


def _competing_advance(
    path: str,
    barrier: object,
    queue: object,
    label: str,
) -> None:
    with SQLiteFakeWitness(path) as witness:
        expected = witness.read("op-process")
        next_value = WitnessTuple(
            incarnation_id=expected.incarnation_id,
            epoch=expected.epoch,
            generation=expected.generation + 1,
            attempt_count=expected.attempt_count + 1,
            chain_head=label * 64,
        )
        barrier.wait(timeout=10)
        try:
            result = witness.advance(
                operation_id="op-process",
                expected=expected,
                next_value=next_value,
                request_id=f"request-{label}",
                payload_digest=f"payload-{label}",
            )
        except WitnessConflict:
            queue.put(("conflict", label))
        else:
            queue.put(("committed", result.current.chain_head))


def test_separate_processes_cannot_commit_competing_successors(
    tmp_path: Path,
) -> None:
    context = multiprocessing.get_context("spawn")
    path = str(tmp_path / "witness-process.sqlite")
    with SQLiteFakeWitness(path) as witness:
        witness.create_operation(
            operation_id="op-process", incarnation_id="primary-process"
        )

    barrier = context.Barrier(2)
    queue = context.Queue()
    processes = [
        context.Process(
            target=_competing_advance,
            args=(path, barrier, queue, label),
        )
        for label in ("a", "b")
    ]
    for process in processes:
        process.start()

    outcomes = [queue.get(timeout=20) for _ in processes]
    for process in processes:
        process.join(timeout=20)
        assert process.exitcode == 0
        assert not process.is_alive()

    assert sum(kind == "committed" for kind, _ in outcomes) == 1
    assert sum(kind == "conflict" for kind, _ in outcomes) == 1
    with SQLiteFakeWitness(path) as witness:
        current = witness.read("op-process")
        assert current.generation == 1
        assert current.attempt_count == 1
        assert current.chain_head in {"a" * 64, "b" * 64}
