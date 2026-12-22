# Pillow advisory: upstream patch not yet installable

**Status: tracked / release-blocked (2026-12-22).**

The GitHub advisory [GHSA-rr9w-vmjp-9cg9](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)
lists Pillow 13.1.0 as patched for CVE-2026-137940. The upstream fix is present in
[python-pillow/Pillow commit f1d7ae17507a9131ee5f7599dd045a6ef4d40e08](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08).
As of 2026-12-22, the public [PyPI release history](https://pypi.org/project/pillow/) also
shows 13.0.0 as the latest published release, and the [OSV record](https://osv.dev/vulnerability/GHSA-rr9w-vmjp-9cg9)
marks 13.0.0 as the last affected version without a fixed-version event. The configured
package index used by CI likewise offers Pillow only through 13.0.0. A strict `Pillow>=13.1.0` constraint therefore makes both `.[documents]`
and `.[dev]` impossible to install. Do not claim the advisory is remediated by that
constraint until a patched distribution is actually available and CI can install it.

## Current exposure assessment

The advisory concerns SIGFPE from ImageMath integer division/modulo of
`INT32_MIN` by `-1`. Repository code search at this review found no use of
`PIL.ImageMath` or ImageMath division/modulo. The OCR path uses PDFium to render
PDF pages, then calls `bitmap.to_pil().save(..., format="PNG")`; it does not
invoke ImageMath. A test uses Pillow's Image/ImageDraw/ImageFont APIs to create
a scanned-PDF fixture. This narrows the currently identified call path, but does
not make the installed vulnerable Pillow distribution patched or remove the
dependency-level finding.

## Required follow-up

1. Keep the existing installable `Pillow>=13,<14` constraints until an upstream
   patched release is available through the configured index. Do not pin to an
   unpublished version.
2. Keep the dependency vulnerability audit enabled and failing on the advisory;
   do not add a global or permanent ignore for this finding.
3. Recheck the official advisory and package index when Pillow 13.1.0 (or a later
   patched release) is published. Raise both `documents` and `dev` lower bounds
   together, then verify a clean install and full exact-head CI.
4. If a release remains unavailable and the application needs a green security
   gate, evaluate a separately reviewed upstream-patch backport or removal of
   Pillow from the runtime/test path. Do not silently suppress the audit.

This is a tracked upstream-release blocker, not a claim of remediation or a
certification that the dependency is safe.
