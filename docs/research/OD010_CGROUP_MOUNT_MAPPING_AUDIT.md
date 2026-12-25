# OD-010 cgroup membership-to-mount mapping audit

**Status: research harness hardening; exact-head CI pending. No host cgroup experiment or memory measurement is claimed.**

## Motivation

OD-010 aggregate-memory observations are meaningful only when the configured cgroup-v2 leaf is the leaf containing the harness and its child processes. R37 added a fail-closed preflight and R38 corrected Linux mountinfo octal decoding, including the backslash escape `\134`. The mapping logic was still embedded in a function that read the host's `/proc/self/cgroup` and `/proc/self/mountinfo`, making the path relationship difficult to test deterministically.

## Change under review

The research-only helper `_resolve_cgroup_v2_leaf(membership, mountinfo)` now separates path mapping from host file access. It:

- requires an absolute membership path and rejects parent-traversal components;
- parses only cgroup2 mount records and decodes mountinfo path escapes;
- requires an absolute mount root and mount point;
- maps membership relative to the mount root, including non-root bind-mounted subtree roots;
- resolves the mount point and candidate leaf, then verifies the resolved leaf remains beneath the resolved mount point;
- rejects membership equal to any visible mount root, including delegated subtree roots, and returns no attribution when mapping fails.

The host-facing `_current_cgroup_v2_leaf()` remains responsible for reading procfs and delegates to the pure resolver.

## Deterministic regression matrix

The added tests cover successful mapping through a non-root mount root, membership outside the visible mount root, parent traversal, mount-point names containing a literal backslash and whitespace encoded with mountinfo octal escapes, and symlink redirection from inside the mount point to a directory outside it.

The tests use temporary directories and synthetic mountinfo records. They do not mutate host cgroups.

## Evidence limits and next gate

- Exact-head CI, pytest, and Ruff have not yet been run for this branch.
- No full-checkout OD-010 JSONL telemetry sweep has been executed.
- No dedicated disposable cgroup was created or reset.
- Per-process RSS, aggregate cgroup memory, CPU, throughput, latency, and production capacity have not been measured.
- No OD-010 production limits or protocol acceptance are proposed.

The next independent gate is exact-head CI and review of this narrow path-mapping helper. The separate R37 full-checkout/dedicated-cgroup measurement gate remains open.

## Additional finding: cgroup memory.peak is file-descriptor scoped

The Linux cgroup-v2 documentation specifies that writing a non-empty string to memory.peak resets the peak for subsequent reads through the same file descriptor. The earlier harness implementation wrote through one open and read back through a newly opened path, so it could not establish the reset window it intended to verify. See the kernel documentation: https://docs.kernel.org/next/admin-guide/cgroup-v2.html.

The R39 follow-up now opens an explicitly configured memory.peak once in read/write mode, reads the old peak, resets and verifies through that same handle, retains the handle throughout the concurrent workload, and reads the final peak through the same handle before closing it. The reset readback must remain no greater than the pre-reset memory.current sample and strictly below the old peak. A no-op reset remains fail-closed.

Two deterministic fake-handle tests cover a successful same-descriptor reset and a no-op write. These test the harness's file-descriptor protocol, not a live kernel cgroup implementation. A dedicated disposable-cgroup experiment is still required.


## Multiple visible cgroup2 mount views

The resolver evaluates every visible cgroup2 mount record before accepting attribution. A membership that equals any visible mount root is rejected even if another mount view appears to map it to a child leaf. Likewise, two distinct resolved leaf paths are treated as ambiguous; the resolver does not select whichever mountinfo entry happens to appear first. Repeated views that resolve to the same physical leaf remain one candidate. Absolute-path, parent-traversal, symlink-containment, and non-root membership checks remain fail-closed.

Two deterministic regressions exercise the order-independent cases: distinct mount views resolving to different leaves, and a delegated-root view coexisting with another apparently valid child mapping. These tests are synthetic path-mapping checks only, not evidence of live cgroup delegation or memory attribution.
