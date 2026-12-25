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
- rejects host-root membership as non-dedicated and returns no attribution when mapping fails.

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