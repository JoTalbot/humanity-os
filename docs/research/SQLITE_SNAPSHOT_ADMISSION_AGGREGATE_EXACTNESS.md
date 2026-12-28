# SQLite snapshot-admission aggregate exactness

## Finding

The quota ledger stores each reservation's `rows` and `id_bytes` as signed 64-bit SQLite INTEGER values. A collection of individually valid rows can nevertheless have a mathematical aggregate larger than the signed 64-bit range.

The earlier R435 guard translated SQLite's `OperationalError: integer overflow` from `SUM()` into `QuotaExceeded` during `reserve()`. That guard is not a complete cross-version contract:

- SQLite's published aggregate-function documentation describes integer overflow from `sum()` when integer inputs overflow during accumulation.
- The upstream SQLite draft documentation for 3.56.0 describes a change to 128-bit intermediate accumulation and conversion to floating point when the final value exceeds signed 64-bit range. A floating-point aggregate can lose integer precision instead of raising the exception caught by R435.
- `int(float_value)` cannot restore precision already lost by the SQL aggregate.

Sources:
- SQLite aggregate functions: https://www.sqlite.org/lang_aggfunc.html
- SQLite draft aggregate functions (3.56.0 behavior note): https://www.sqlite.org/draft/lang_aggfunc.html
- Upstream SQLite change discussion/commit: https://chromium.googlesource.com/external/github.com/sqlite/sqlite/+/13c5b8269aa8a3d9fde21dd52f36abd31e403ded

## Change in R436

The prototype no longer uses SQL `SUM()` for quota accounting. While the existing `BEGIN IMMEDIATE` transaction is held, it streams active reservation rows and accumulates counts, rows, and identifier bytes with Python integers. Python integer addition is exact and does not silently round an out-of-range aggregate.

- `reserve()` checks exact global and principal totals; if a row/byte aggregate exceeds the signed SQLite INTEGER maximum, it fails closed with `QuotaExceeded("aggregate_usage_overflow")` before inserting a reservation.
- `usage()` returns the exact Python integer totals, including values beyond the SQLite INTEGER range, rather than exposing a raw SQLite aggregate exception or a rounded float.
- The same helper serves both paths, keeping accounting semantics aligned across SQLite versions.
- No schema, production API, route, ACL, or runtime integration changed.

## Regression coverage

Parameterized tests seed two individually valid reservations whose combined `rows` or `id_bytes` exceed the signed 64-bit maximum. They assert that `usage()` reports the exact mathematical total and that a subsequent reservation is rejected without adding a row.

## Trade-off and production gate

This approach scans active reservation rows and performs O(N) work in Python while holding the serialized write transaction. It trades SQL aggregate speed for exact, SQLite-version-independent accounting. Before production adoption, benchmark realistic active-reservation cardinalities and contention; if scan cost is unacceptable, consider a transactionally maintained exact counter with reconciliation/integrity checks. Do not replace integer accounting with SQLite `total()` or a floating-point `SUM()`.

This remains a research prototype. No production capacity, multi-host, crash-recovery, or deployment claim is made. Exact-head CI and independent review are still required.
