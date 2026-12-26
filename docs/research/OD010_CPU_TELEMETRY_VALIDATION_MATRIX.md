# OD-010 concurrent CPU telemetry validation matrix (R343)

## Purpose

R339 preserves child-process CPU user/system counters in concurrent telemetry summaries. Its initial focused regression covered a valid pair, a missing measurement, and a boolean-as-integer counter. R343 makes the accepted/rejected input boundary explicit so later changes cannot silently coerce malformed measurements or drop legitimate zero values.

## Matrix

| Child result | Expected treatment |
|---|---|
| user=0, system=0, accepted=true | Valid measurement; retain both zeros |
| Non-zero counters, accepted=false | Valid measurement; rejection does not erase resource telemetry |
| Negative counter | Missing/invalid measurement |
| Float or string counter | Missing/invalid measurement; no coercion |
| Boolean counter | Missing/invalid measurement (bool is an int subclass in Python) |
| Only one CPU counter present | Missing/invalid measurement; pair is atomic |
| accepted is a string or null | Missing/invalid measurement; acceptance must be a literal boolean |

The regression also checks that cpu_measurement_count + cpu_measurement_missing_count equals the number of child results, and that totals include only complete valid pairs.

## Scope and limitations

- This is regression coverage for the research harness aggregation helper, not a change to production telemetry or resource limits.
- No CPU benchmark, RSS measurement, latency, throughput, or capacity claim is made.
- Repository pytest and Ruff were not run in the connector-backed batch; exact-final-head CI is required.
- No production Outbox, runtime, API, schema, workflow, provider, deployment, release, or main change.
