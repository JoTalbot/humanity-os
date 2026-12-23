"""Synthetic probe for AgentRuntimeStore lease/heartbeat configuration coupling.

Run with: python benchmarks/probe_agent_runtime_heartbeat_configuration.py
Requires the project package to be importable (for example, from a source checkout).
"""

from __future__ import annotations

import json
import tempfile
import threading
import time
from pathlib import Path

from humanity_os.agent_runtime import AgentRuntimeStore


def run_case(*, mutate_after_construction: bool) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="humanity-heartbeat-probe-") as directory:
        database = Path(directory) / "runtime.sqlite3"
        if mutate_after_construction:
            store = AgentRuntimeStore(database, worker_id="probe-worker")
            store.lease_duration_seconds = 0.3
        else:
            store = AgentRuntimeStore(
                database,
                worker_id="probe-worker",
                lease_duration_seconds=0.3,
            )

        run_id = store.start_run("researcher", "documents.search", "a" * 64)
        stop = threading.Event()
        renewal_errors: list[str] = []

        def heartbeat() -> None:
            while not stop.wait(store.heartbeat_interval_seconds):
                try:
                    store.renew_run_lease(run_id)
                except Exception as exc:  # Probe records the observed failure.
                    renewal_errors.append(type(exc).__name__)
                    return

        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()
        time.sleep(0.55)

        observer = AgentRuntimeStore(
            database,
            worker_id="observer",
            lease_duration_seconds=30,
        )
        observed_status = observer.list_runs()[0]["status"]
        stop.set()
        thread.join(timeout=2)

        return {
            "mode": "post-construction mutation"
            if mutate_after_construction
            else "constructor configuration",
            "lease_duration_seconds": store.lease_duration_seconds,
            "heartbeat_interval_seconds": store.heartbeat_interval_seconds,
            "observed_status_after_550ms": observed_status,
            "renewal_errors": renewal_errors,
        }


def main() -> None:
    results = [
        run_case(mutate_after_construction=True),
        run_case(mutate_after_construction=False),
    ]
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
