# Async provider cancellation and gateway deadlines

## Question

Does `asyncio.wait_for(provider.generate(...), timeout=T)` guarantee that a
gateway returns a timeout at approximately T when the provider coroutine
suppresses `CancelledError`?

## Finding

No. In current Python asyncio semantics, `wait_for` cancels the awaited
operation at the deadline but waits for cancellation to settle. If the
coroutine catches `CancelledError` and returns a value, `wait_for` can return
that late value instead of raising `TimeoutError`. The gateway may therefore
accept a provider result after its configured timeout.

The standalone probe
`benchmarks/probe_async_cancellation_deadline.py` contrasts this behavior
with a caller that waits on an explicitly retained task using
`asyncio.wait`: the caller returns at its deadline while the provider task
remains strongly referenced until actual completion.

## Reproduction

```bash
python benchmarks/probe_async_cancellation_deadline.py
```

The default fixture uses an 80 ms provider operation and a 10 ms timeout.
It asserts that `wait_for` returns a late result after cancellation is
suppressed, while the retained-task caller returns within a small scheduler
tolerance and releases the task reference only after completion.

## Relevance to ModelGateway

The current `src/humanity_os/model_gateway.py` awaits
`asyncio.wait_for(self.provider.generate(request), timeout=self.timeout_seconds)`.
The existing `SlowProvider` regression in `tests/test_model_gateway.py`
uses `asyncio.sleep`, which cooperates with cancellation; it does not exercise
an adapter that suppresses cancellation or wraps a separately running SDK
operation.

This is a concrete edge case in the timeout contract, not evidence that a
currently configured production provider exhibits it. The repository currently
documents that no network provider is included by default.

## Design considerations

- A hard caller deadline and provider-operation lifetime are separate concerns.
- If the gateway must return by its deadline, it can stop waiting without
  assuming the provider operation has stopped.
- Any operation that outlives its caller needs a strong reference, bounded
  admission/capacity accounting, exception observation, shutdown cleanup, and
  transport-level cancellation/deadline support.
- A retained-task pattern is not by itself a complete provider adapter design;
  a task that never settles can consume capacity indefinitely.
- A follow-up production change should first define the contract for providers
  that suppress cancellation, then add a deterministic gateway regression and
  adapter-specific transport tests.

## Evidence boundary

This is a synthetic asyncio semantic probe and static comparison with the
current gateway/test code. It is not a production SDK benchmark, network test,
or proof of a deployed provider defect. No production runtime, API, schema,
auth/ACL, dependency, test suite, CI workflow, or provider configuration is
changed by this research batch.
