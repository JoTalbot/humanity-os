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


## Telemetry interpretation: peak RSS is process-wide

The raw-input runners now emit `peak_rss_bytes` for cross-runtime comparison and preserve `peak_rss_raw` plus `peak_rss_raw_unit` for auditability. Python's `resource.getrusage(...).ru_maxrss` is reported in bytes on macOS and KiB on Linux/BSD; Node's `process.resourceUsage().maxRSS` is reported in KiB. The normalized field applies the corresponding conversion.

This value is the child process high-water mark, not parser-only allocation. It includes reading the temporary input file, UTF-8 decoding, parser/object-graph allocation, canonical serialization, and hashing, plus runtime/library baseline memory. Compare Python and Node only on the same host/runtime environment and retain the raw fields. Parent elapsed time in the telemetry harness additionally includes process startup and temporary-file I/O.
