# OD-010 child-output protocol hardening (R343)

## Finding

The telemetry harness treated child stdout as trusted JSON after a successful process exit. A valid JSON scalar/array, an object without `accepted`, or a non-boolean acceptance value could raise an uncaught `TypeError`/downstream error or silently violate the result contract. In a concurrent sweep, an uncaught future exception could abort the entire run rather than preserving one failed sample. Empty or invalid JSON was already caught, but was not distinguished from parser rejection.

## Change

`run_one()` now accepts a successful child response only when the final stdout line decodes to a JSON object whose `accepted` field is a literal boolean. Invalid protocol shapes become a rejected harness sample with a diagnostic. The existing `finally` cleanup remains responsible for removing the raw input file.

The regression exercises five malformed outputs: JSON array, missing `accepted`, string-valued `accepted`, empty stdout, and invalid JSON. Every case must be rejected and its temporary raw-input file removed.

## Scope and evidence limits

- Research telemetry harness and focused tests only; no production parser/runtime/API/schema changes.
- GitHub Contents operations only in this batch.
- pytest, Ruff, full OD-010 serial/concurrency sweep, and benchmark were not run.
- No RSS, CPU, latency, throughput, capacity, or production-readiness claim is made.
- Exact-final-head CI and independent review remain required.
- Agent 5 does not merge; T2 production Outbox acceptance remains BLOCKED.
