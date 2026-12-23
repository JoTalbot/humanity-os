# Agent Runtime heartbeat configuration coupling

## Question

Can a test shorten `AgentRuntimeStore.lease_duration_seconds` after construction without also changing the heartbeat interval, and what does that do to lease recovery?

## Source inspection

In `src/humanity_os/agent_runtime.py`, `AgentRuntimeStore.__init__` derives:

```python
self.heartbeat_interval_seconds = max(0.01, self.lease_duration_seconds / 3)
```

The value is computed once. The runtime heartbeat thread later waits on `heartbeat_interval_seconds` and renews the lease. Mutating `lease_duration_seconds` after construction does not recompute that interval.

The current regression test `test_agent_runtime_heartbeat_preserves_a_tool_call_longer_than_its_lease` constructs the normal client/store, then assigns `runtime.store.lease_duration_seconds = 0.3`, but does not assign `heartbeat_interval_seconds`. The test therefore shortens the expiry while leaving the heartbeat cadence at its original value. An observer store calls expired-run recovery when it is constructed/listed, so the run can be marked `failed/interrupted` before the blocked tool is released.

## Interpretation

This is a concrete test-fixture configuration inconsistency and a strong candidate explanation for the observed CI failure. It does **not** establish a production defect: normal construction derives both values from the same configured duration. Confirming the exact CI failure cause still requires checking the failing run's tested HEAD and traceback.

## Recommended narrow correction

Prefer constructing the store with the intended short `lease_duration_seconds` before the heartbeat interval is derived. If the test must mutate an already-created store, update both values consistently:

```python
runtime.store.lease_duration_seconds = 0.3
runtime.store.heartbeat_interval_seconds = 0.1
```

The constructor-based option is less brittle because it exercises the public configuration path rather than manually maintaining a derived field. No production code change is recommended from this finding alone.

## Reproduction probe

`benchmarks/probe_agent_runtime_heartbeat_configuration.py` compares:
- a post-construction duration mutation, which leaves the old heartbeat interval in place and allows recovery after expiry;
- constructor-time configuration, which derives a matching heartbeat interval and keeps the run alive through repeated renewals.

The probe is a local synthetic demonstration of configuration coupling. It is not a full `AgentRuntime.invoke` integration test and does not establish CI causality by itself.

## Adoption gate

Before changing the test, confirm the failing CI run corresponds to the same test body and inspect the traceback. Then apply the smallest fixture-only correction and require exact-head CI. Keep production runtime behavior unchanged unless a separate production-path reproduction demonstrates a defect.


## CI evidence update

The failing main push workflow run `51275529692` on main HEAD `a6cee21feeb5ad5c2ac9b4c3331d3a1853e019f3` confirms the exact test failure: `tests/test_agent_runtime.py:475` asserted `running` but observed `failed`; summary was `1 failed, 336 passed`. Ruff and JavaScript syntax steps passed. The log confirms the symptom, not the proposed causal explanation: it does not report heartbeat scheduling or renewal internals. The fixture/source mismatch remains the leading hypothesis and should be confirmed by the synthetic probe or a narrow fixture correction followed by exact-head CI.
