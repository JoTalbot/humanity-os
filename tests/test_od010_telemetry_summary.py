from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "benchmarks" / "summarize_od010_resource_telemetry.py"
SPEC = importlib.util.spec_from_file_location("od010_summary", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def fixture_text(*, omit_one=False, attributable=False, invalid_reset=False):
    rows = [{"environment": {"python": "3.x", "node": "v22", "platform": "linux"}}]
    for runtime in MODULE.RUNTIMES:
        rows.append({
            "startup_baseline": {
                "runtime": runtime, "samples_ms": [1, 2, 3, 4, 5], "median_ms": 3
            }
        })
        for case in MODULE.CASES:
            for repeat in range(MODULE.REPEATS):
                if omit_one and runtime == "python" and case == MODULE.CASES[0] and repeat == 4:
                    continue
                rows.append({
                    "runtime": runtime, "case": case, "repeat": repeat,
                    "accepted": True, "elapsed_ms": 10 + repeat,
                    "peak_rss_bytes": 1000 + repeat,
                    "cpu_user_microseconds": 200 + repeat,
                    "cpu_system_microseconds": 300 + repeat,
                })
        for workers in MODULE.WORKERS:
            for repeat in range(MODULE.REPEATS):
                reset_value = 9000 if invalid_reset else 7000
                item = {
                    "runtime": runtime, "workers": workers, "repeat": repeat,
                    "elapsed_ms": 20 + repeat, "accepted": workers, "completed": workers,
                    "process_peak_rss": [{"peak_rss_bytes": 5000 + i} for i in range(workers)],
                    "cgroup_memory_peak_bytes": 9500,
                    "cgroup_memory_peak_before_bytes": 12000,
                    "cgroup_memory_current_before_bytes": "8000",
                    "cgroup_memory_current_after_bytes": "6000",
                    "cgroup_peak_reset_succeeded": attributable,
                    "cgroup_peak_scope": (
                        "dedicated-cgroup-experiment"
                        if attributable else "lifetime-high-water-mark-not-attributable"
                    ),
                    "cgroup_attribution_preflight": (
                        MODULE.VERIFIED_PREFLIGHT
                        if attributable else "ambient-cgroup-observation-not-attributable"
                    ),
                    "cgroup_peak_reset_value_bytes": reset_value,
                }
                rows.append({"concurrency": item})
    return "\n".join(json.dumps(row) for row in rows)


class TelemetrySummaryTests(unittest.TestCase):
    def test_complete_dataset_and_attribution_boundary(self):
        result = MODULE.summarize(fixture_text(attributable=True))
        self.assertTrue(result["dataset_complete"])
        self.assertEqual(len(result["isolated_cases"]), 36)
        self.assertEqual(len(result["concurrency"]), 6)
        self.assertEqual(
            result["concurrency"][0]["aggregate_cgroup_peak_bytes"]["attributable_samples"], 5
        )
        self.assertEqual(result["concurrency"][0]["per_child_peak_rss_bytes"]["count"], 5)

    def test_ambient_peak_is_never_attributed(self):
        result = MODULE.summarize(fixture_text(attributable=False))
        self.assertTrue(result["dataset_complete"])
        aggregate = result["concurrency"][0]["aggregate_cgroup_peak_bytes"]
        self.assertEqual(aggregate["attributable_samples"], 0)
        self.assertIsNone(aggregate["median"])

    def test_inconsistent_reset_readback_is_never_attributed(self):
        result = MODULE.summarize(fixture_text(attributable=True, invalid_reset=True))
        aggregate = result["concurrency"][0]["aggregate_cgroup_peak_bytes"]
        self.assertEqual(aggregate["attributable_samples"], 0)
        self.assertIsNone(aggregate["median"])

    def test_negative_measurements_are_excluded_and_invalidate_dataset(self):
        rows = [json.loads(line) for line in fixture_text(attributable=True).splitlines()]
        isolated = next(
            row for row in rows
            if row.get("runtime") == "python" and row.get("case") == MODULE.CASES[0]
        )
        isolated["elapsed_ms"] = -1.0
        isolated["peak_rss_bytes"] = -2
        isolated["cpu_user_microseconds"] = -3
        concurrency = next(
            row["concurrency"] for row in rows
            if isinstance(row.get("concurrency"), dict)
            and row["concurrency"].get("runtime") == "python"
            and row["concurrency"].get("workers") == 1
        )
        concurrency["elapsed_ms"] = -4.0
        concurrency["process_peak_rss"][0]["peak_rss_bytes"] = -5

        result = MODULE.summarize("\\n".join(json.dumps(row) for row in rows))
        self.assertFalse(result["dataset_complete"])
        self.assertGreaterEqual(result["invalid_metric_records"], 2)
        first_case = result["isolated_cases"][0]
        self.assertEqual(first_case["elapsed_ms"]["count"], 4)
        self.assertEqual(first_case["peak_rss_bytes"]["count"], 4)
        first_concurrency = result["concurrency"][0]
        self.assertEqual(first_concurrency["elapsed_ms"]["count"], 4)
        self.assertEqual(first_concurrency["per_child_peak_rss_bytes"]["count"], 4)

    def test_missing_sample_marks_dataset_incomplete(self):
        result = MODULE.summarize(fixture_text(omit_one=True))
        self.assertFalse(result["dataset_complete"])
        first = result["isolated_cases"][0]
        self.assertFalse(first["complete"])
        self.assertEqual(first["samples"], 4)

    def test_duplicate_sample_is_rejected(self):
        one = json.dumps({"runtime": "python", "case": MODULE.CASES[0], "repeat": 0})
        with self.assertRaisesRegex(ValueError, "duplicate isolated record"):
            MODULE.summarize(one + "\n" + one)

    def test_non_object_record_raises_type_error(self):
        with self.assertRaisesRegex(TypeError, "line 1"):
            MODULE.summarize("1")

    def test_malformed_jsonl_is_rejected_with_line_number(self):
        with self.assertRaisesRegex(ValueError, "line 2"):
            MODULE.summarize("{}\nnot-json")


if __name__ == "__main__":
    unittest.main()
