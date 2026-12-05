# Encrypted SQLite backups

HUMANITY OS can create a password-encrypted SQLite backup envelope using scrypt-derived key material and AES-256-GCM authenticated encryption.

## Commands

Create and immediately verify an encrypted backup:

```bash
humanity-os --encrypted-backup-to "$HOME/.humanity-os/backups/workspace.hosb"
```

Authenticate and validate an existing encrypted backup without retaining a plaintext copy:

```bash
humanity-os --verify-encrypted-backup "$HOME/.humanity-os/backups/workspace.hosb"
```

Restore an encrypted backup while the application is stopped:

```bash
humanity-os --restore-encrypted-backup "$HOME/.humanity-os/backups/workspace.hosb" \
  --safety-backup "$HOME/.humanity-os/backups/pre-restore.sqlite3" \
  --confirm-restore
```

The CLI prompts for the passphrase and never accepts it as a command-line argument. Creation asks twice to reduce typing mistakes. The encrypted envelope is authenticated before restore is allowed to proceed.

## Security and recovery properties

- AES-256-GCM provides confidentiality and integrity for the encrypted payload.
- scrypt derives a 256-bit key from the owner-supplied passphrase and a random per-backup salt.
- Each backup uses a fresh random nonce.
- The authenticated header binds the format marker, salt, and nonce.
- Existing destination files are never overwritten. Encrypted files and temporary decrypted files are created with owner-only permissions where supported.
- Wrong passphrases, tampering, truncation, and unsupported envelope versions fail closed.
- The intermediate plaintext SQLite snapshot used during backup creation is held in a private temporary directory and removed when the command exits.
- Verification decrypts to a private temporary file, runs the existing SQLite and record validation, then removes the temporary file.

## Critical limitations

The passphrase is never stored by HUMANITY OS. There is no recovery key, escrow service, password reset, or application-managed key recovery. If the passphrase is lost, the encrypted backup cannot be recovered. Store it separately in a trusted password manager and keep a tested recovery procedure.

Encrypted restore creates a plaintext pre-restore safety backup at the explicitly supplied `--safety-backup` path because the existing atomic restore path preserves the active state before replacement. Put that file on encrypted storage, restrict access, and remove it only after recovery is confirmed. Do not assume that choosing an encrypted source backup makes every recovery copy encrypted.

This feature encrypts backup files, not the live SQLite database, portable JSON exports, application logs, filesystem snapshots, or host storage. Device-level full-disk encryption remains recommended. No cryptographic erasure or secure deletion is claimed.

Test backup verification and restore with disposable data before relying on the archive for disaster recovery. See [Data Retention](DATA_RETENTION.md), [Privacy Model](PRIVACY_MODEL.md), and [Local Development](LOCAL_DEVELOPMENT.md).
