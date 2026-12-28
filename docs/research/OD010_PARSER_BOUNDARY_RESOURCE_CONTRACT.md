# OD-010 research: parser boundary and resource-contract decision

**Status: research-only. No protocol limits or envelope validation are normative.**

## Finding: canonical JSON profile is not envelope validation

The two raw-byte runners enforce a restricted JSON value profile: UTF-8, duplicate-key rejection, scalar strings, ASCII object keys, and safe non-negative integers. They do not enforce the OD-010 envelope schema.

In particular, the parser accepts top-level `null`, booleans, integers, strings, arrays, and objects with unknown keys. Those are valid JSON-profile values but are not valid protocol envelopes. This is not a production vulnerability: the runners are standalone research tools and are not connected to runtime or dispatch. It is an important integration boundary. A future adapter must run a separate, explicit schema validator after parsing and before identity binding, authorization, persistence, or dispatch.

`benchmarks/probe_od010_envelope_boundary.py` builds six profile-valid, non-envelope roots and executes the checked-in Python and JavaScript runners against the same temporary corpus. It is intended to make this boundary reproducible rather than relying on a prose assumption.

## Resource contract: what the current evidence does and does not show

The existing resource sweep explores nesting depths 64, 256, 1,024, 2,048, and 4,096, plus string payload sizes 64 KiB, 256 KiB, 1 MiB, and 4 MiB. Prior source-equivalent observations reported successful parsing through depth 2,048, failure at 4,096, and acceptance of a 4 MiB string. The checked-in sweep has not yet been confirmed as executed from a full checkout on its current merged revision.

These observations do **not** establish safe production limits, peak memory, latency under concurrency, or denial-of-service resistance. A parser that accepts a 4 MiB payload in isolation may still amplify memory through decoded strings, object graphs, canonical serialization, and hashing. A depth limit alone does not bound wide arrays or object-member counts.

## Recommended staged contract for owner review

Before any runtime adapter is accepted, measure and then define independent limits for:

1. Raw wire bytes, checked before decoding or allocating a complete text string.
2. Nesting depth, checked during a bounded scan/parser rather than after recursive descent.
3. Total values/nodes and object-member count, to constrain wide inputs.
4. Individual string bytes and aggregate decoded string bytes.
5. Canonical output bytes, before allocating the final serialization buffer.
6. Per-request CPU/time budget and concurrency admission at the caller boundary.

The previously discussed 256 KiB raw-byte / depth-64 pair is a candidate for an initial test envelope only. It is not selected by this report: current evidence does not measure peak memory, concurrency, or application-specific envelope sizes. Do not turn these numbers into normative defaults without owner approval and representative workload measurements.

## Acceptance gates for a future adapter

- Reject non-object roots and unknown/missing envelope fields with a schema validator.
- Apply raw-byte and structural limits before expensive decoding, recursive parsing, or canonical serialization.
- Reject excessive width as well as excessive depth.
- Record peak RSS and elapsed time per runtime for the same corpus, including concurrent runs.
- Keep parser/profile validation, envelope-schema validation, authenticated principal/workspace binding, and authorization as separate explicit stages.
- Run the checked-in probes on the exact candidate commit; repository-wide CI alone is not evidence that the probes executed.

## Safety boundary

No production runtime, API/schema, dependency, test suite, authorization, identity binding, persistence, dispatch, CI workflow, or release behavior is changed by this research. OD-010 remains Open and research-only. No RFC 8785/JCS conformance is claimed.


## Reproducible RSS/CPU/concurrency telemetry — consolidated research

The raw-input runners report process-wide peak RSS in a portable normalized
field, `peak_rss_bytes`, while preserving `peak_rss_raw` and
`peak_rss_raw_unit`. Python's `resource.getrusage(RUSAGE_SELF).ru_maxrss`
is bytes on macOS and KiB on Linux/BSD; Node's
`process.resourceUsage().maxRSS` is KiB. The conversion is explicit and the
raw value remains available for audit. These are child-process high-water
marks, not parser-only allocation: they include file read, UTF-8 decode,
parsed object graph, canonical serialization, hashing, and runtime baseline.

The concurrency experiment runs five repetitions at worker counts 1, 4, and
16 for each runtime. Each worker writes its input before waiting at a shared
barrier immediately before subprocess launch. Each child RSS record is
preserved separately; per-process high-water marks are not summed and
misrepresented as simultaneous aggregate RSS. Python and Node CPU user/system values are emitted in microseconds.
For each concurrency sample, the parent now preserves the available
per-child counters in `process_cpu` and reports summed user/system CPU
microseconds plus measured/missing child counts. The sums represent total CPU
time consumed across measured child processes; they are not wall-clock time,
per-core utilization, or an aggregate memory/CPU-capacity guarantee. A child
that times out or exits before emitting telemetry remains visible in the
missing-measurement count.

Aggregate cgroup memory is attributable only when a dedicated disposable
cgroup is explicitly selected through `OD010_CGROUP_MEMORY_PEAK_PATH`.
Reset verification is fail-closed: both pre-reset `memory.current` and
`memory.peak` must be readable, and the post-write readback must be no
greater than pre-reset live usage and strictly below the prior high-water
mark. A write success alone, an unchanged peak, or a missing baseline does
not establish a reset. Without verified reset, the peak remains an
unattributed lifetime high-water mark.

This is a research harness, not a production capacity guarantee. It has not
been executed on a full checkout in this batch; no measurements or production
limits are claimed.
