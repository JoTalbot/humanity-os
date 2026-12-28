# OD-010 CPU telemetry missingness breakdown (R344)

## Finding

The existing aggregate reported one total for missing child CPU measurements. That total could not distinguish an ordinary rejected child (for example, a timeout with no child JSON) from an accepted child whose counters were absent/malformed, or a malformed acceptance outcome. Those populations have different implications for benchmark interpretation.

## Change

The research harness now emits `cpu_measurement_missing_by_acceptance` with three mutually exclusive categories:

- `accepted_true`: literal boolean true, but no complete valid CPU counter pair.
- `accepted_false`: literal boolean false, but no complete valid CPU counter pair.
- `acceptance_invalid`: missing or non-boolean acceptance outcome, regardless of any counter-like fields.

The categories sum to `cpu_measurement_missing_count`. Valid CPU measurements still require both counters to be non-negative integers (excluding booleans) and acceptance to be a literal boolean. Complete measurements for rejected children remain valid telemetry and are not counted as missing.

## Interpretation limits

- This breakdown classifies missingness by acceptance outcome; it does not identify the underlying cause (timeout, spawn error, malformed child output, or omitted counters).
- Current Python/Node raw-input runners emit CPU counters on successful parse output. Rejected child executions that exit before emitting a result will normally appear in `accepted_false`; the new field makes that coverage gap visible rather than claiming CPU data exists for those paths.
- No CPU benchmark, RSS, latency, throughput, or capacity result is claimed.
- Research harness, tests, research note, and BOARD only. No production behavior or API contract is changed.
- pytest/Ruff were not run in the connector-backed batch; exact-final-head CI is required.
