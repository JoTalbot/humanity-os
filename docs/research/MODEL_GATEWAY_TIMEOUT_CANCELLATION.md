# Model Gateway timeout and provider cancellation

## Finding

The current `ModelGateway.generate()` in `src/humanity_os/model_gateway.py` wraps the injected provider coroutine with `asyncio.wait_for(..., timeout=...)`. This is a cancellation deadline, not an unconditional wall-clock kill boundary.

When the timeout expires, `wait_for` cancels the awaited task and waits for that cancellation to finish. A coroutine that catches `asyncio.CancelledError` and continues can keep the gateway call pending beyond the configured timeout. If it later returns normally, `wait_for` can return that late result rather than raising `TimeoutError`.

This is not fixed by replacing `wait_for` with `asyncio.timeout()`. The latter cancels the current task rather than wrapping a child task, but a provider coroutine running in that task can still suppress `CancelledError`. The timeout context then observes a normal return and does not raise `TimeoutError`.

This matters because the gateway's sanitized `ModelProviderTimeout` mapping only applies when the awaited provider actually propagates cancellation / timeout. A misbehaving in-process adapter can defeat the expected latency bound. The source contract currently says adapters must enforce their own limits, but does not explicitly state a cancellation-cooperation requirement.

## Reproduction

Run:

```sh
python benchmarks/probe_model_gateway_timeout_cancellation.py
```

The probe compares both `asyncio.wait_for()` and `asyncio.timeout()` with:
- a cooperative coroutine that propagates cancellation and times out normally;
- a deliberately non-cooperative coroutine that catches cancellation, waits on a release event, and returns a late result.

Assertions verify that both wrappers remain pending after their deadlines and only complete after the provider is released. The probe uses only the Python standard library.

This is a deterministic event-loop experiment. It does not call a provider, exercise FastAPI, or prove that any existing adapter suppresses cancellation. The repository requires Python 3.11+, where `asyncio.timeout()` is available.

## Architecture implications

1. Document a provider adapter contract: cancellation must be propagated promptly; adapters must close response streams and release sockets/resources in `finally` blocks.
2. Keep the configured gateway timeout described as a cooperative deadline, not a hard execution limit.
3. Add adapter-level contract tests for cancellation propagation, cleanup, and no late result.
4. If a hard wall-clock bound is required for untrusted or cancellation-resistant provider code, move execution behind a killable process/worker boundary with explicit IPC and termination/reap semantics. A second in-process timeout wrapper cannot forcibly stop a coroutine that suppresses cancellation.
5. Do not detach timed-out provider tasks as a workaround: that can leave network requests running, consume quota, and outlive request-scoped ownership.

## Evidence boundary

- Synthetic Python asyncio event-loop behavior only; both timeout wrappers were exercised in Python 3.13.
- No real provider adapter was found/configured or exercised in this probe.
- No production defect is asserted; current adapters may already cooperate with cancellation.
- No production timeout, API, provider contract, dependencies, tests, schema, auth/ACL, or CI workflow is changed.
- No latency/SLO, resource-leak, or multi-worker claim is made.

## Recommendation

Treat cancellation cooperation as an explicit adapter acceptance criterion. Reserve process isolation for adapters that cannot guarantee it or where a hard kill deadline is a product requirement. Do not change the current gateway timeout semantics based on this synthetic probe alone.
