"""Repeatable multi-seed scenario matrix for the SQLite writer fairness probe.

Run: python benchmarks/run_sqlite_writer_fairness_matrix.py
Uses only the probe's disposable temporary databases.
"""
from __future__ import annotations

import argparse
import json
import statistics

from probe_sqlite_writer_fairness import run_probe


def summarize(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    if not ordered:
        return {"min": 0.0, "median": 0.0, "p95": 0.0, "max": 0.0}
    index = min(len(ordered) - 1, int((len(ordered) - 1) * 0.95))
    return {
        "min": round(ordered[0], 4),
        "median": round(statistics.median(ordered), 4),
        "p95": round(ordered[index], 4),
        "max": round(ordered[-1], 4),
    }


def run_matrix(
    *, workers: list[int], transactions: int, hold_ms: float, seeds: list[int]
) -> dict[str, object]:
    scenarios: list[dict[str, object]] = []
    for worker_count in workers:
        runs = [
            run_probe(
                workers=worker_count,
                transactions=transactions,
                hold_ms=hold_ms,
                seed=seed,
            )
            for seed in seeds
        ]
        expected = worker_count * transactions
        complete = all(
            not run["failures"]
            and run["completed_transactions"] == expected
            and run["final_counter"] == expected
            for run in runs
        )
        fairness = [float(run["jain_fairness_index"]) for run in runs]
        acquisition_p95 = [
            float(worker["acquisition_wait_ms_p95"])
            for run in runs
            for worker in run["workers"]
        ]
        per_run_skew = [
            max(int(worker["transactions"]) for worker in run["workers"])
            - min(int(worker["transactions"]) for worker in run["workers"])
            for run in runs
            if run["workers"]
        ]
        scenarios.append(
            {
                "workers": worker_count,
                "transactions_per_worker": transactions,
                "hold_ms": hold_ms,
                "seeds": seeds,
                "runs_completed": len(runs),
                "integrity_pass": complete,
                "fairness_index_by_seed": fairness,
                "fairness_index_summary": summarize(fairness),
                "worker_acquisition_wait_p95_ms_summary": summarize(acquisition_p95),
                "per_run_worker_completion_skew_summary": summarize(
                    [float(value) for value in per_run_skew]
                ),
                "failures": [
                    {"seed": seed, "errors": run["failures"]}
                    for seed, run in zip(seeds, runs, strict=True)
                    if run["failures"]
                ],
            }
        )
    return {
        "benchmark": "sqlite-writer-lock-fairness-matrix",
        "research_only": True,
        "interpretation": (
            "Descriptive repeated-run evidence only; not a FIFO, starvation, "
            "or production-performance guarantee."
        ),
        "scenarios": scenarios,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, nargs="+", default=[2, 6, 12])
    parser.add_argument("--transactions", type=int, default=100)
    parser.add_argument("--hold-ms", type=float, default=0.25)
    parser.add_argument("--seeds", type=int, nargs="+", default=[17, 23, 41])
    args = parser.parse_args()
    if any(count < 2 or count > 32 for count in args.workers):
        parser.error("each --workers value must be between 2 and 32")
    if args.transactions < 1 or args.transactions > 10000:
        parser.error("--transactions must be between 1 and 10000")
    if not 0 <= args.hold_ms <= 100:
        parser.error("--hold-ms must be between 0 and 100")
    if not args.seeds:
        parser.error("at least one --seeds value is required")

    report = run_matrix(
        workers=args.workers,
        transactions=args.transactions,
        hold_ms=args.hold_ms,
        seeds=args.seeds,
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    if not all(scenario["integrity_pass"] for scenario in report["scenarios"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
