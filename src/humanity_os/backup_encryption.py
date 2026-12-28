"""Password-encrypted, authenticated SQLite backup envelopes.

The passphrase is never stored. Losing it makes the backup unrecoverable.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

_MAGIC = b"HUMANITY-OS-ENCRYPTED-BACKUP\x00\x01"
_SALT_BYTES = 16
_NONCE_BYTES = 12
_TAG_BYTES = 16
_CHUNK_BYTES = 1024 * 1024
# 16 MiB keeps the KDF below OpenSSL's default memory ceiling.
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    if len(passphrase) < 12:
        raise ValueError("Backup passphrase must contain at least 12 characters")
    return Scrypt(
        salt=salt, length=32, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P
    ).derive(passphrase.encode("utf-8"))


def _open_new(path: Path) -> BinaryIO:
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    return os.fdopen(descriptor, "wb")


def encrypt_backup_file(source: str | Path, destination: str | Path, passphrase: str) -> Path:
    """Encrypt a regular file to a new mode-0600 AES-256-GCM envelope."""
    source_path = Path(source).expanduser()
    target_path = Path(destination).expanduser()
    if source_path.is_symlink() or not source_path.is_file():
        raise ValueError("Backup source must be a regular file, not a symlink")
    if source_path.resolve() == target_path.resolve():
        raise ValueError("Encrypted backup destination must differ from its source")
    salt = secrets.token_bytes(_SALT_BYTES)
    nonce = secrets.token_bytes(_NONCE_BYTES)
    key = _derive_key(passphrase, salt)
    header = _MAGIC + salt + nonce
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(header)
    target_file = _open_new(target_path)
    try:
        with target_file, source_path.open("rb") as source_file:
            target_file.write(header)
            while chunk := source_file.read(_CHUNK_BYTES):
                target_file.write(encryptor.update(chunk))
            target_file.write(encryptor.finalize())
            target_file.write(encryptor.tag)
            target_file.flush()
            os.fsync(target_file.fileno())
        return target_path
    except Exception:
        target_path.unlink(missing_ok=True)
        raise


def decrypt_backup_file(source: str | Path, destination: str | Path, passphrase: str) -> Path:
    """Authenticate and decrypt an envelope into a new mode-0600 file."""
    source_path = Path(source).expanduser()
    target_path = Path(destination).expanduser()
    if source_path.is_symlink() or not source_path.is_file():
        raise ValueError("Encrypted backup source must be a regular file, not a symlink")
    if source_path.resolve() == target_path.resolve():
        raise ValueError("Decrypted backup destination must differ from its source")
    prefix_size = len(_MAGIC) + _SALT_BYTES + _NONCE_BYTES
    file_size = source_path.stat().st_size
    if file_size < prefix_size + _TAG_BYTES + 1:
        raise ValueError("Encrypted backup is truncated or has an invalid header")
    with source_path.open("rb") as source_file:
        header = source_file.read(prefix_size)
        if len(header) != prefix_size or not header.startswith(_MAGIC):
            raise ValueError("Encrypted backup format is not recognized")
        salt_start = len(_MAGIC)
        salt = header[salt_start : salt_start + _SALT_BYTES]
        nonce = header[salt_start + _SALT_BYTES :]
        source_file.seek(file_size - _TAG_BYTES)
        tag = source_file.read(_TAG_BYTES)
    ciphertext_size = file_size - prefix_size - _TAG_BYTES
    key = _derive_key(passphrase, salt)
    decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
    decryptor.authenticate_additional_data(header)
    target_file = _open_new(target_path)
    try:
        with target_file, source_path.open("rb") as source_file:
            source_file.seek(prefix_size)
            remaining = ciphertext_size
            while remaining:
                chunk = source_file.read(min(_CHUNK_BYTES, remaining))
                if not chunk:
                    raise ValueError("Encrypted backup is truncated")
                remaining -= len(chunk)
                target_file.write(decryptor.update(chunk))
            target_file.write(decryptor.finalize())
            target_file.flush()
            os.fsync(target_file.fileno())
        return target_path
    except InvalidTag as exc:
        target_path.unlink(missing_ok=True)
        raise ValueError("Backup authentication failed: wrong passphrase or damaged file") from exc
    except Exception:
        target_path.unlink(missing_ok=True)
        raise


def restore_encrypted_backup(
    database_path: str | Path,
    encrypted_source: str | Path,
    encrypted_safety_destination: str | Path,
    passphrase: str,
) -> int:
    """Restore an encrypted snapshot while preserving an encrypted pre-restore copy.

    The internal restore method still receives a private temporary safety snapshot;
    the operator-visible safety backup is encrypted before the active DB is replaced.
    """
    from tempfile import TemporaryDirectory

    from humanity_os.store import KnowledgeStore

    with TemporaryDirectory(prefix="humanity-os-encrypted-restore-") as directory:
        temporary = Path(directory)
        plaintext_source = temporary / "restore-source.sqlite3"
        plaintext_safety = temporary / "pre-restore.sqlite3"
        internal_safety = temporary / "internal-safety.sqlite3"
        decrypt_backup_file(encrypted_source, plaintext_source, passphrase)
        store = KnowledgeStore(database_path)
        store.backup(plaintext_safety)
        encrypt_backup_file(plaintext_safety, encrypted_safety_destination, passphrase)
        return store.restore(plaintext_source, internal_safety)
