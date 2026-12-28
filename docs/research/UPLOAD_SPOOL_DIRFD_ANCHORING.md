# Upload spool cleanup with directory-descriptor anchoring

**Status:** research-only POSIX prototype; not wired into application startup.  
**Owner:** Agent 5  
**Date:** 2026-12-28

## Research question

The startup-only orphan sweep prototype checks the spool root with `lstat()`
and then performs child operations through pathnames. What happens if the root
pathname is renamed or replaced after validation but before cleanup completes?

A path-based sequence can resolve later operations through a different root
than the one initially inspected. This probe evaluates a narrow mitigation:
open the root once with `O_DIRECTORY | O_NOFOLLOW`, then list, stat, and unlink
children relative to that pinned directory descriptor.

## Prototype protocol

- Require `O_DIRECTORY` and `O_NOFOLLOW`, plus descriptor-relative
  `listdir`, `stat`, and `unlink` support. Unsupported platforms fail closed.
- Open the spool root once; reject missing, symlink, and non-directory roots.
- Enumerate direct child names through the open descriptor.
- Use `stat(..., dir_fd=fd, follow_symlinks=False)` and unlink relative to the
  same descriptor. Symlinks and directories are never eligible.
- Keep strict filename matching and the age grace period from the startup
  sweep; expose deterministic counters.

The test replaces the original root pathname with a symlink after the
directory descriptor has been opened. The sweep must continue to operate only
inside the originally opened directory; a matching file in the replacement
target must remain untouched.

## Evidence

Run:

    pytest -q tests/test_upload_spool_dirfd_sweep.py

The regression matrix covers old/recent/unrelated entries, symlink and
directory entries, missing/symlink roots, invalid age thresholds, and
root-path replacement after open. It is a local-filesystem correctness probe,
not a throughput benchmark or production security certification.

## Security and operational limits

Directory-descriptor anchoring pins the directory object and prevents later
child lookups from being redirected by replacing the root pathname. It does
**not** make the sweep safe against concurrent upload writers: a writer can
still replace a child entry between the metadata check and unlink. The required
exclusive-startup precondition remains mandatory.

This prototype is POSIX-oriented and depends on platform support for
`O_DIRECTORY`, `O_NOFOLLOW`, and descriptor-relative filesystem operations.
It does not establish behavior on Windows, network filesystems, container
mount changes, ACL edge cases, or hostile same-UID processes. It adds no
cross-process lock, lease, startup hook, production route, or runtime behavior.

A production implementation still needs a reviewed single-writer startup
protocol, controlled spool-directory ownership/permissions, explicit
multi-worker orchestration, aggregate quotas, free-space monitoring, and
operational recovery policy.


## Child-entry replacement race probe

The follow-up regression deliberately replaces an eligible child after
`stat(..., follow_symlinks=False)` returns but before the subsequent
`unlinkat`-style operation. The replacement contains newer, active-upload
content, yet the current name-based unlink removes it. This is a deterministic
demonstration of the remaining check/unlink time-of-check-to-time-of-use
(TOCTOU) window; it is **not** a desired safety property.

The directory descriptor prevents root-path substitution, but it does not pin
the identity of each child between inspection and unlink. Therefore the
exclusive-startup requirement is a correctness precondition, not merely an
operational preference. If the application cannot guarantee that no upload
writer or other directory mutator is active for the entire sweep, this
prototype must not be used. A production alternative would need a separately
reviewed coordination/ownership protocol; this probe does not claim that
adding another pathname operation closes the race.