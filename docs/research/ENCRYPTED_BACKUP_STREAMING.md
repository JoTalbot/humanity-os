# Research: encrypted backup streaming resource envelope

Date: 2026-12-24  
Status: research-only measurement; no production change or capacity guarantee.

## Question

Does the existing encrypted-backup helper keep process memory approximately independent of backup size, and what fixed overhead does the envelope add?

## Source audit

Inspected `src/humanity_os/backup_encryption.py` on main commit
`552b729db1e9d63159488980e642c321b2a3ecf9`.

- Encryption and decryption read/write in 1 MiB chunks using the streaming
  `Cipher(AES, GCM)` interface.
- Scrypt uses `N=2^14, r=8, p=1`, nominally about 16 MiB of KDF memory.
- The binary envelope adds a fixed 80 bytes in the measured format: magic/version,
  salt, nonce, and authentication tag.
- Encryption writes the authentication tag after finalization. Decryption streams
  plaintext to its destination and only authenticates the complete GCM tag at
  `finalize()`; on ordinary authentication failure, the helper removes the
  destination before raising.

## Probe

Run:

```sh
python benchmarks/probe_encrypted_backup_streaming.py
python benchmarks/probe_encrypted_backup_streaming.py --sizes-mib 4 16 64 --repeats 3
```

The probe invokes the repository's actual `encrypt_backup_file()` and
`decrypt_backup_file()` functions in a fresh subprocess for each repetition.
It generates deterministic synthetic byte files, measures encrypt/decrypt time
and Linux `VmHWM` delta, records envelope size, and verifies round-trip SHA-256.
The passphrase is a fixed research-only fixture, never a user credential.

## Observations

Equivalent local harness using the exact `backup_encryption.py` source fetched
from the inspected main commit, Python 3.13.5, Linux, and cryptography 46.0.4.
The repository declares `cryptography>=50.0.0`, so this local runtime is below
the declared minimum and does not substitute for exact-dependency CI:

| Input | Repeats | Envelope overhead | Encrypt p50 | Decrypt p50 | Max process HWM delta |
|---:|---:|---:|---:|---:|---:|
| 4 MiB | 2 | 80 B | 69.513 ms | 67.174 ms | 19.852 MiB |
| 16 MiB | 2 | 80 B | 172.263 ms | 141.569 ms | 19.820 MiB |
| 64 MiB | 1 | 80 B | 364.649 ms | 421.699 ms | 19.734 MiB |

All measured round trips matched the source SHA-256. These are local comparative
observations, not portable throughput expectations. The 64 MiB case has one
sample; timings vary with filesystem cache and host load.

## Interpretation

- Across 4–64 MiB inputs, measured peak high-water growth remained about
  19.7–19.9 MiB above the post-import baseline. This is consistent with a
  size-independent streaming path plus the fixed-cost Scrypt KDF and runtime
  overhead; it is not a hard memory bound or a production capacity claim.
- Envelope overhead was exactly 80 bytes for all three sizes.
- Encryption/decryption time grows with input size, as expected, but this small
  synthetic run does not establish an SLO or throughput guarantee.

## Important unmeasured risks

- This probe does not exercise SQLite's online backup, the full CLI workflow,
  `restore_encrypted_backup()`, temporary plaintext snapshot count, peak free
  disk requirements, concurrent backups, WAL contention, or process crashes.
- Decryption writes plaintext chunks before GCM tag verification completes.
  Normal failures remove the destination, and restore/verify callers use private
  temporary directories. An abrupt process kill can bypass Python cleanup; the
  exact plaintext-residue behavior and directory lifecycle deserve a separate
  fault-injection study. This is a source-derived risk question, not a reproduced
  production vulnerability.
- The helper's 1 MiB I/O chunk does not mean total restore memory or disk use is
  bounded to 1 MiB. SQLite backup/restore and temporary files have separate costs.

## Recommendation

Keep the current streaming implementation unchanged. Before setting backup-size
limits or claiming large-workspace readiness, run a separate file-backed SQLite
restore experiment that records peak RSS, peak temporary-disk use, active-database
atomicity, and cleanup after injected failures/SIGKILL. Preserve the authenticated
envelope format and private temporary-file boundary; do not expose partially
decrypted files as completed backups.

## Scope

Research-only benchmark and documentation. No production runtime, schema, API,
dependencies, tests, authentication/authorization, workspace policy, or CI
workflow changes.

## References

- The `cryptography` symmetric-encryption documentation describes the AEAD
  `update()` / `finalize()` lifecycle and shows that GCM tag validation occurs
  during finalization: https://cryptography.io/en/stable/hazmat/primitives/symmetric-encryption/
- The `cryptography` Scrypt documentation describes the tunable `n`, `r`,
  and `p` parameters and their memory/CPU trade-offs:
  https://cryptography.io/en/stable/hazmat/primitives/key-derivation-functions/#scrypt
