"""
Multi-Writer — KeystoneLock & SentinelScan: Project Vault, Password Gate & PHI Scan
==============================================================================
Module:       multi_writer.core.vault_privacy
Layer:        Core — KeystoneLock / SentinelScan
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (hashlib, hmac, io, json, os, re, secrets, struct,
              zipfile, datetime); `multi_writer.core.{logging_utils,recovery,security}`;
              optional `cryptography` for AES-256-GCM (stdlib EtM fallback)

Purpose:
    Provides KeystoneLock and SentinelScan's offline cryptographic & privacy engines:
      1. RFC 5869 HKDF-SHA256 (`hkdf_extract`, `hkdf_expand`, `hkdf_sha256`,
         `derive_domain_subkeys`) for domain-separated encryption, MAC, and
         verifier keys.
      2. `ProjectVault` (`.mwvault` / `MWVAULT1`): 600k PBKDF2-HMAC-SHA256 +
         AES-256-GCM (or pure-stdlib SHA-256-CTR + HMAC-SHA256 Encrypt-then-MAC)
         file and directory encryption with atomic `0o600` writes and fail-
         closed 1-bit tamper rejection.
      3. `ProjectPasswordGate`: per-project salted 600k PBKDF2 lock with
         exponential lockout backoff and zero plaintext password storage.
      4. `PrivacyPreflightScanner` & `scan_phishing_and_scam_links`: read-only
         pre-export PII/PHI, path, credential, and deceptive-link scanner that
         always redacts matched secrets in reports.

Security & Rootless Invariants:
    - Zero external cloud calls, zero telemetry, constant-time `hmac.compare_digest`
      for all tags/verifiers, Zip-Slip/Zip-Bomb guards, and explicit error logging.
    - `PrivacyPreflightScanner` never mutates target files and redacts every
      finding in both `redacted_match` and `message`.

Key Exports:
    - `VaultError`, `HKDF_SHA256_HASH_LEN`, `HKDF_SHA256_MAX_LEN`
    - `hkdf_extract`, `hkdf_expand`, `hkdf_sha256`, `derive_domain_subkeys`
    - `ProjectVault`, `ProjectPasswordGate`, `PrivacyPreflightScanner`,
      `scan_phishing_and_scam_links`
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import struct
import tempfile
import time
import zipfile
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .logging_utils import get_logger, log_suppressed
from .recovery import _fsync_directory, atomic_write_bytes
from .security import PathSecurity, SecurityError, VaultEncryption, scan_phishing_and_scam_links

_logger = get_logger("core.vault_privacy")


class VaultError(ValueError):
    """Fail-closed exception raised for vault authentication, tamper, format, or Zip-Slip errors."""


# ==============================================================================
# 0. Pure-Stdlib RFC 5869 HKDF-SHA256 Domain-Separated Key Derivation
# ==============================================================================

HKDF_SHA256_HASH_LEN: int = 32
HKDF_SHA256_MAX_LEN: int = 255 * HKDF_SHA256_HASH_LEN  # 8,160 octets per RFC 5869 §2.3


def _ensure_bytes(value: Any, label: str) -> bytes:
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise VaultError(f"{label} must be bytes-like.")
    return bytes(value)


def hkdf_extract(salt: Optional[bytes], ikm: bytes) -> bytes:
    """
    RFC 5869 Section 2.2 HKDF-Extract using HMAC-SHA256.

    If `salt` is `None` or zero-length (`b""`), defaults to `HashLen` (32) zero octets.
    Returns a 32-byte pseudorandom key (PRK).
    """
    ikm_bytes = _ensure_bytes(ikm, "HKDF input keying material (ikm)")
    if salt is None or len(salt) == 0:
        salt_bytes = b"\x00" * HKDF_SHA256_HASH_LEN
    else:
        salt_bytes = _ensure_bytes(salt, "HKDF salt")
    return hmac.new(salt_bytes, ikm_bytes, hashlib.sha256).digest()


def hkdf_expand(prk: bytes, info: bytes = b"", length: int = 32) -> bytes:
    """
    RFC 5869 Section 2.3 HKDF-Expand using HMAC-SHA256.

    Derives `length` octets (`0 <= length <= 255 * 32`) of output keying material
    (OKM) from pseudorandom key `prk` (>= 32 bytes) bound to application context `info`.
    """
    prk_bytes = _ensure_bytes(prk, "HKDF pseudorandom key (prk)")
    if len(prk_bytes) < HKDF_SHA256_HASH_LEN:
        raise VaultError(
            f"HKDF PRK length must be at least {HKDF_SHA256_HASH_LEN} bytes (got {len(prk_bytes)})."
        )
    info_bytes = b"" if info is None else _ensure_bytes(info, "HKDF info")
    if isinstance(length, bool) or not isinstance(length, int):
        raise VaultError("HKDF output length must be an integer.")
    if length < 0 or length > HKDF_SHA256_MAX_LEN:
        raise VaultError(
            f"HKDF output length {length} out of RFC 5869 range 0..{HKDF_SHA256_MAX_LEN}."
        )
    if length == 0:
        return b""

    # RFC 5869 §2.3 iterative HMAC-SHA256 feedback chain: T(i) = HMAC(PRK, T(i-1) || info || i),
    # where single-byte counter `i` in 1..255 caps OKM at 255 * 32 = 8,160 bytes.
    n_blocks = (length + HKDF_SHA256_HASH_LEN - 1) // HKDF_SHA256_HASH_LEN
    okm = bytearray()
    prev = b""
    for counter in range(1, n_blocks + 1):
        prev = hmac.new(
            prk_bytes,
            prev + info_bytes + bytes([counter]),
            hashlib.sha256,
        ).digest()
        okm.extend(prev)
    return bytes(okm[:length])


def hkdf_sha256(
    ikm: bytes,
    length: int = 32,
    *,
    salt: Optional[bytes] = None,
    info: bytes = b"",
) -> bytes:
    """
    One-shot RFC 5869 HKDF-SHA256 (HKDF-Extract followed by HKDF-Expand).

    Provides cryptographic domain separation via distinct `info` context strings.
    """
    prk = hkdf_extract(salt, ikm)
    return hkdf_expand(prk, info, length)


def derive_domain_subkeys(
    master_key: bytes,
    salt: Optional[bytes] = None,
    *,
    context: bytes = b"MWVAULT1",
    key_len: int = 32,
) -> Dict[str, bytes]:
    """
    Derive cryptographically independent domain-separated subkeys via RFC 5869 HKDF-SHA256:
      - `encryption_key`: bound to `context + b":enc"`
      - `mac_key`:        bound to `context + b":mac"`
      - `verifier_key`:   bound to `context + b":verifier"`
    """
    ctx_bytes = _ensure_bytes(context, "HKDF context")
    prk = hkdf_extract(salt, master_key)
    return {
        "encryption_key": hkdf_expand(prk, ctx_bytes + b":enc", key_len),
        "mac_key": hkdf_expand(prk, ctx_bytes + b":mac", key_len),
        "verifier_key": hkdf_expand(prk, ctx_bytes + b":verifier", key_len),
    }


# ==============================================================================
# 1. Portable AES-256-GCM / Encrypt-then-MAC Encrypted Project Vault (.mwvault)
# ==============================================================================


class ProjectVault:
    """
    Offline authenticated binary vault (`.mwvault`) for single files or full projects.

    Binary Header Layout (42 bytes, network big-endian `>8sBBI16s12s`):
      - Bytes  0..7  : Magic `b"MWVAULT1"`
      - Byte   8     : Format version (`1`)
      - Byte   9     : Cipher suite (`1` = AES-256-GCM, `2` = SHA-256-CTR + HMAC-SHA256)
      - Bytes 10..13 : PBKDF2-HMAC-SHA256 iteration count (`uint32`, default `600_000`)
      - Bytes 14..29 : 16-byte cryptographic random salt (`secrets.token_bytes(16)`)
      - Bytes 30..41 : 12-byte cryptographic random nonce (`secrets.token_bytes(12)`)

    Payload Layout:
      - Cipher 1 (AES-256-GCM): `ciphertext || 16-byte GCM tag` with full 42-byte header as AAD.
      - Cipher 2 (Pure-stdlib Encrypt-then-MAC): `32-byte HMAC-SHA256(mac_key, header || ciphertext) || ciphertext`,
        verified via constant-time `hmac.compare_digest` prior to decryption.
    """

    MAGIC: bytes = b"MWVAULT1"
    VERSION: int = 1
    CIPHER_AES_256_GCM: int = 1
    CIPHER_STDLIB_CTR_HMAC: int = 2

    HEADER_STRUCT = struct.Struct(">8sBBI16s12s")
    HEADER_SIZE: int = HEADER_STRUCT.size  # 42 bytes
    SALT_LEN: int = 16
    NONCE_LEN: int = 12
    GCM_TAG_LEN: int = 16
    HMAC_TAG_LEN: int = 32

    PBKDF2_ITERATIONS: int = 600_000
    MIN_ALLOWED_ITERATIONS: int = 10_000
    MAX_ALLOWED_ITERATIONS: int = 5_000_000

    # Defensive Zip-Bomb / archive extraction ceilings
    MAX_FILES: int = 10_000
    MAX_FILE_BYTES: int = 100 * 1024 * 1024        # 100 MiB per file
    MAX_TOTAL_BYTES: int = 500 * 1024 * 1024       # 500 MiB total uncompressed
    # Exempt AEAD-authenticated vaults from false >100:1 compressible CSV self-lockout by default
    # (hard byte limits MAX_FILE_BYTES / MAX_TOTAL_BYTES are always strictly enforced)
    MAX_COMPRESSION_RATIO: float = 0.0

    _CIPHER_NAMES: Dict[int, str] = {
        CIPHER_AES_256_GCM: "aes-256-gcm",
        CIPHER_STDLIB_CTR_HMAC: "sha256-ctr-hmac-sha256",
    }

    @classmethod
    def is_aesgcm_available(cls) -> bool:
        """Return True when `cryptography`'s AES-256-GCM AEAD implementation is installed."""
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
            return True
        except ImportError:
            return False

    @classmethod
    def _validate_passphrase(cls, passphrase: str) -> bytes:
        if not isinstance(passphrase, str) or not passphrase:
            raise VaultError("Vault passphrase must be a non-empty string.")
        return passphrase.encode("utf-8")

    @classmethod
    def _derive_master_key(cls, passphrase_bytes: bytes, salt: bytes, iterations: int) -> bytes:
        if not (cls.MIN_ALLOWED_ITERATIONS <= iterations <= cls.MAX_ALLOWED_ITERATIONS):
            raise VaultError(
                f"Invalid PBKDF2 iteration count {iterations}; expected "
                f"{cls.MIN_ALLOWED_ITERATIONS}..{cls.MAX_ALLOWED_ITERATIONS}."
            )
        return hashlib.pbkdf2_hmac("sha256", passphrase_bytes, salt, iterations, dklen=32)

    @staticmethod
    def _derive_etm_subkeys(master_key: bytes) -> Tuple[bytes, bytes]:
        """Domain-separate independent 32-byte encryption and HMAC subkeys via RFC 5869 HKDF-Expand."""
        # Distinct info labels prevent cross-primitive key reuse between SHA-256-CTR
        # confidentiality encryption and HMAC-SHA256 Encrypt-then-MAC authentication.
        enc_key = hkdf_expand(master_key, b"MWVAULT1-ENC-KEY", 32)
        mac_key = hkdf_expand(master_key, b"MWVAULT1-MAC-KEY", 32)
        return enc_key, mac_key

    @staticmethod
    def derive_hkdf_subkeys(
        master_key: bytes,
        salt: Optional[bytes] = None,
        *,
        context: bytes = b"MWVAULT1",
    ) -> Dict[str, bytes]:
        """Derive domain-separated encryption, MAC, and verifier subkeys via RFC 5869 HKDF-SHA256."""
        return derive_domain_subkeys(master_key, salt=salt, context=context, key_len=32)

    @staticmethod
    def _sha256_ctr_xor(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
        """Pure-stdlib SHA-256 CTR keystream XOR transform."""
        data_len = len(data)
        if data_len == 0:
            return b""
        out = bytearray(data_len)
        offset = 0
        counter = 0
        # Big-endian 64-bit counter block avoids counter reuse within a 12-byte random nonce.
        while offset < data_len:
            keystream = hashlib.sha256(enc_key + nonce + counter.to_bytes(8, "big")).digest()
            end = min(offset + 32, data_len)
            chunk = data[offset:end]
            for idx in range(end - offset):
                out[offset + idx] = chunk[idx] ^ keystream[idx]
            offset = end
            counter += 1
        return bytes(out)

    @classmethod
    def inspect_header(cls, blob: bytes) -> Dict[str, Any]:
        """Parse and validate a `.mwvault` binary header (`MWVAULT1`, or legacy `MWV1`/`MWFB`) without decrypting."""
        if not isinstance(blob, (bytes, bytearray, memoryview)):
            raise VaultError("Vault data must be bytes.")
        raw = bytes(blob)
        if len(raw) >= 8 and raw[:8] == b"MWVAULT2":
            from ..security.vault_v2 import VaultV2

            return VaultV2.inspect_header(raw)
        if len(raw) >= 32 and raw[:4] in (b"MWV1", b"MWFB"):
            legacy_magic = raw[:4].decode("ascii")
            return {
                "magic": legacy_magic,
                "version": 0,
                "cipher_id": 1 if legacy_magic == "MWV1" else 2,
                "cipher_name": "aes-256-gcm-legacy" if legacy_magic == "MWV1" else "hmac-ctr-legacy",
                "iterations": VaultEncryption.ITERATIONS,
                "salt_len": 16,
                "nonce_len": 12,
                "payload_len": len(raw) - 32,
            }
        if len(raw) < cls.HEADER_SIZE:
            raise VaultError("Corrupt vault payload: truncated header.")

        magic, version, cipher_id, iterations, salt, nonce = cls.HEADER_STRUCT.unpack_from(raw, 0)
        if magic != cls.MAGIC:
            raise VaultError("Unrecognized vault header magic (expected MWVAULT1, MWV1, or MWFB).")
        if version != cls.VERSION:
            raise VaultError(f"Unsupported vault format version: {version}.")
        if cipher_id not in cls._CIPHER_NAMES:
            raise VaultError(f"Unsupported vault cipher identifier: {cipher_id}.")
        if not (cls.MIN_ALLOWED_ITERATIONS <= iterations <= cls.MAX_ALLOWED_ITERATIONS):
            raise VaultError(f"Tampered or unsupported KDF iteration count: {iterations}.")

        return {
            "magic": magic.decode("ascii"),
            "version": version,
            "cipher_id": cipher_id,
            "cipher_name": cls._CIPHER_NAMES[cipher_id],
            "iterations": iterations,
            "salt_len": len(salt),
            "nonce_len": len(nonce),
            "payload_len": len(raw) - cls.HEADER_SIZE,
        }

    @classmethod
    def encrypt_bytes(
        cls,
        data: bytes,
        passphrase: str,
        *,
        prefer_aesgcm: bool = True,
        iterations: int = PBKDF2_ITERATIONS,
    ) -> bytes:
        """Encrypt and authenticate raw bytes into an `MWVAULT1` binary payload."""
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise VaultError("Plaintext payload must be bytes.")
        pw_bytes = cls._validate_passphrase(passphrase)
        plaintext = bytes(data)

        salt = secrets.token_bytes(cls.SALT_LEN)
        nonce = secrets.token_bytes(cls.NONCE_LEN)
        use_aesgcm = bool(prefer_aesgcm and cls.is_aesgcm_available())
        cipher_id = cls.CIPHER_AES_256_GCM if use_aesgcm else cls.CIPHER_STDLIB_CTR_HMAC

        master_key = cls._derive_master_key(pw_bytes, salt, int(iterations))
        header = cls.HEADER_STRUCT.pack(
            cls.MAGIC, cls.VERSION, cipher_id, int(iterations), salt, nonce
        )

        if use_aesgcm:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            ct_with_tag = AESGCM(master_key).encrypt(nonce, plaintext, header)
            return header + ct_with_tag

        enc_key, mac_key = cls._derive_etm_subkeys(master_key)
        ciphertext = cls._sha256_ctr_xor(enc_key, nonce, plaintext)
        tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
        return header + tag + ciphertext

    @classmethod
    def decrypt_bytes(cls, blob: bytes, passphrase: str) -> bytes:
        """
        Verify authentication and decrypt an `MWVAULT1` (or legacy `MWV1`/`MWFB`) payload.

        Fails closed with `VaultError` (a `ValueError` subclass) on wrong
        passphrase, truncated data, bad header, or any 1-bit tamper.
        """
        pw_bytes = cls._validate_passphrase(passphrase)
        if not isinstance(blob, (bytes, bytearray, memoryview)):
            raise VaultError("Encrypted vault payload must be bytes.")
        raw = bytes(blob)

        # Seamless forward compatibility with Vault v2 (MWVAULT2) AEAD archives
        if len(raw) >= 8 and raw[:8] == b"MWVAULT2":
            from ..security.vault_v2 import VaultV2

            return VaultV2.decrypt_bytes(raw, passphrase)

        # Seamless backward compatibility with legacy MWV1 / MWFB vaults from security.VaultEncryption
        if len(raw) >= 32 and raw[:4] in (b"MWV1", b"MWFB"):
            try:
                return VaultEncryption.decrypt_bytes(raw, passphrase)
            except SecurityError as exc:
                raise VaultError(str(exc)) from exc

        if len(raw) < cls.HEADER_SIZE:
            raise VaultError("Corrupt vault payload: truncated header.")

        magic, version, cipher_id, iterations, salt, nonce = cls.HEADER_STRUCT.unpack_from(raw, 0)
        if magic != cls.MAGIC:
            raise VaultError("Unrecognized vault header magic (expected MWVAULT1, MWV1, or MWFB).")
        if version != cls.VERSION:
            raise VaultError(f"Unsupported vault format version: {version}.")
        if cipher_id not in cls._CIPHER_NAMES:
            raise VaultError(f"Unsupported vault cipher identifier: {cipher_id}.")

        header = raw[: cls.HEADER_SIZE]
        body = raw[cls.HEADER_SIZE :]
        master_key = cls._derive_master_key(pw_bytes, salt, int(iterations))

        if cipher_id == cls.CIPHER_AES_256_GCM:
            if len(body) < cls.GCM_TAG_LEN:
                raise VaultError("Corrupt AES-256-GCM vault payload: missing authentication tag.")
            if not cls.is_aesgcm_available():
                raise VaultError(
                    "The 'cryptography' package is required to decrypt AES-256-GCM vaults."
                )
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            try:
                return AESGCM(master_key).decrypt(nonce, body, header)
            except Exception as exc:
                log_suppressed(_logger, "AES-256-GCM vault authentication failed", exc)
                raise VaultError("Vault authentication failed: wrong passphrase or tampered data.") from exc

        # Cipher 2: Pure-stdlib Encrypt-then-MAC (SHA-256 CTR + HMAC-SHA256)
        if len(body) < cls.HMAC_TAG_LEN:
            raise VaultError("Corrupt vault payload: missing HMAC-SHA256 authentication tag.")

        tag = body[: cls.HMAC_TAG_LEN]
        ciphertext = body[cls.HMAC_TAG_LEN :]
        enc_key, mac_key = cls._derive_etm_subkeys(master_key)
        expected_tag = hmac.new(mac_key, header + ciphertext, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected_tag):
            raise VaultError("Vault authentication failed: wrong passphrase or tampered data.")

        return cls._sha256_ctr_xor(enc_key, nonce, ciphertext)

    @classmethod
    def encrypt_file(
        cls,
        input_path: str,
        output_vault_path: str,
        passphrase: str,
        *,
        prefer_aesgcm: bool = True,
        iterations: int = PBKDF2_ITERATIONS,
    ) -> Dict[str, Any]:
        """Encrypt a single file into a portable `.mwvault` binary archive atomically."""
        real_src = os.path.realpath(input_path)
        if not os.path.isfile(real_src):
            raise FileNotFoundError(f"Source file not found: {input_path}")

        with open(real_src, "rb") as fh:
            raw_bytes = fh.read()

        filename = PathSecurity.sanitize_filename(os.path.basename(real_src))
        sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
        meta = {
            "mode": "file",
            "filename": filename,
            "size_bytes": len(raw_bytes),
            "sha256": sha256_hex,
            "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.comment = json.dumps(meta, separators=(",", ":"), sort_keys=True).encode("utf-8")
            zf.writestr(filename, raw_bytes)

        encrypted = cls.encrypt_bytes(
            buf.getvalue(),
            passphrase,
            prefer_aesgcm=prefer_aesgcm,
            iterations=iterations,
        )
        atomic_write_bytes(output_vault_path, encrypted, mode=0o600)
        hdr = cls.inspect_header(encrypted)
        return {
            "ok": True,
            "mode": "file",
            "output_vault": os.path.abspath(output_vault_path),
            "filename": filename,
            "sha256": sha256_hex,
            "vault_bytes": len(encrypted),
            "cipher": hdr["cipher_name"],
            "iterations": hdr["iterations"],
        }

    @classmethod
    def _decrypt_file_from_zip_bytes(cls, zip_bytes: bytes, output_path: str) -> Dict[str, Any]:
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
        except zipfile.BadZipFile as exc:
            raise VaultError(f"Decrypted vault payload is not a valid archive: {exc}") from exc

        with zf:
            meta: Dict[str, Any] = {}
            if zf.comment:
                try:
                    parsed = json.loads(zf.comment.decode("utf-8"))
                    if isinstance(parsed, dict):
                        meta = parsed
                except Exception as exc:
                    log_suppressed(_logger, "Failed parsing single-file vault comment metadata", exc)

            if meta.get("mode") == "directory":
                raise VaultError(
                    "Vault contains a project directory; use decrypt_directory() instead of decrypt_file()."
                )

            infos = [info for info in zf.infolist() if not info.is_dir()]
            if len(infos) != 1:
                raise VaultError(f"Single-file vault expected 1 entry, found {len(infos)}.")

            info = infos[0]
            cls._validate_zip_member_entry(info, cls.MAX_FILE_BYTES, cls.MAX_COMPRESSION_RATIO)
            payload = cls._read_zip_member_bounded(zf, info, cls.MAX_FILE_BYTES)

            expected_sha = meta.get("sha256")
            actual_sha = hashlib.sha256(payload).hexdigest()
            if expected_sha and not hmac.compare_digest(str(expected_sha), actual_sha):
                raise VaultError("Decrypted file SHA-256 does not match vault manifest.")

            safe_name = PathSecurity.sanitize_filename(meta.get("filename") or info.filename)
            if os.path.isdir(output_path):
                dest_path = PathSecurity.safe_join(output_path, safe_name)
            else:
                dest_path = os.path.abspath(output_path)

            atomic_write_bytes(dest_path, payload, mode=0o600)
            return {
                "ok": True,
                "mode": "file",
                "output_path": dest_path,
                "filename": safe_name,
                "size_bytes": len(payload),
                "sha256": actual_sha,
            }

    @classmethod
    def decrypt_file(
        cls,
        vault_path: str,
        output_path: str,
        passphrase: str,
    ) -> Dict[str, Any]:
        """Decrypt a single-file `.mwvault` archive atomically with `0o600` permissions and verify integrity."""
        with open(vault_path, "rb") as fh:
            enc_blob = fh.read()

        zip_bytes = cls.decrypt_bytes(enc_blob, passphrase)
        return cls._decrypt_file_from_zip_bytes(zip_bytes, output_path)

    @classmethod
    def encrypt_directory(
        cls,
        project_dir: str,
        output_vault_path: str,
        passphrase: str,
        *,
        prefer_aesgcm: bool = True,
        iterations: int = PBKDF2_ITERATIONS,
    ) -> Dict[str, Any]:
        """Archive and encrypt a project directory (skipping symlinks) into `.mwvault` atomically."""
        real_root = os.path.realpath(project_dir)
        if not os.path.isdir(real_root):
            raise FileNotFoundError(f"Project directory not found: {project_dir}")

        buf = io.BytesIO()
        file_count = 0
        total_raw_bytes = 0
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for root, dirs, files in os.walk(real_root, followlinks=False):
                # Prune symlinks & sort deterministically
                dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(root, d)))
                for fname in sorted(files):
                    full_path = os.path.join(root, fname)
                    if os.path.islink(full_path):
                        continue
                    rel_path = os.path.relpath(full_path, real_root).replace("\\", "/")
                    zf.write(full_path, rel_path)
                    file_count += 1
                    try:
                        total_raw_bytes += os.path.getsize(full_path)
                    except OSError as exc:
                        log_suppressed(_logger, f"Could not stat archived file {full_path!r}", exc)

            meta = {
                "mode": "directory",
                "file_count": file_count,
                "total_raw_bytes": total_raw_bytes,
                "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            }
            zf.comment = json.dumps(meta, separators=(",", ":"), sort_keys=True).encode("utf-8")

        encrypted = cls.encrypt_bytes(
            buf.getvalue(),
            passphrase,
            prefer_aesgcm=prefer_aesgcm,
            iterations=iterations,
        )
        atomic_write_bytes(output_vault_path, encrypted, mode=0o600)
        hdr = cls.inspect_header(encrypted)
        return {
            "ok": True,
            "mode": "directory",
            "output_vault": os.path.abspath(output_vault_path),
            "file_count": file_count,
            "total_raw_bytes": total_raw_bytes,
            "vault_bytes": len(encrypted),
            "cipher": hdr["cipher_name"],
            "iterations": hdr["iterations"],
        }

    @classmethod
    def _validate_zip_member_entry(
        cls,
        info: zipfile.ZipInfo,
        max_file_bytes: int,
        max_ratio: float,
    ) -> None:
        name = info.filename
        if "\x00" in name:
            raise VaultError("Zip-Slip protection: NUL byte in vault archive member name.")
        unix_mode = (info.external_attr >> 16) & 0o170000
        if unix_mode == 0o120000:
            raise VaultError(f"Zip-Slip protection: symlink entry {name!r} rejected.")
        normalized = name.replace("\\", "/")
        if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
            raise VaultError(f"Zip-Slip protection: absolute path {name!r} rejected.")
        parts = [p for p in normalized.split("/") if p]
        if any(p == ".." for p in parts):
            raise VaultError(f"Zip-Slip protection: parent traversal in {name!r} rejected.")
        if info.file_size > max_file_bytes:
            raise VaultError(
                f"Zip-Bomb protection: entry {name!r} exceeds limit ({max_file_bytes} bytes)."
            )
        if (
            max_ratio > 0
            and info.file_size > 1024 * 1024
            and info.compress_size > 0
            and (info.file_size / info.compress_size) > max_ratio
        ):
            raise VaultError(
                f"Zip-Bomb protection: suspicious compression ratio on {name!r}."
            )

    @staticmethod
    def _read_zip_member_bounded(
        zf: zipfile.ZipFile,
        info: zipfile.ZipInfo,
        max_file_bytes: int,
    ) -> bytes:
        chunks: List[bytes] = []
        read_total = 0
        with zf.open(info, "r") as src:
            while True:
                chunk = src.read(65536)
                if not chunk:
                    break
                read_total += len(chunk)
                if read_total > max_file_bytes:
                    raise VaultError(
                        f"Zip-Bomb protection: streamed entry {info.filename!r} exceeded {max_file_bytes} bytes."
                    )
                chunks.append(chunk)
        return b"".join(chunks)

    @classmethod
    def _decrypt_directory_from_zip_bytes(
        cls,
        zip_bytes: bytes,
        output_dir: str,
        *,
        max_files: Optional[int] = None,
        max_file_bytes: Optional[int] = None,
        max_total_bytes: Optional[int] = None,
        max_compression_ratio: Optional[float] = None,
    ) -> Dict[str, Any]:
        limit_files = cls.MAX_FILES if max_files is None else int(max_files)
        limit_file_bytes = cls.MAX_FILE_BYTES if max_file_bytes is None else int(max_file_bytes)
        limit_total_bytes = cls.MAX_TOTAL_BYTES if max_total_bytes is None else int(max_total_bytes)
        limit_ratio = cls.MAX_COMPRESSION_RATIO if max_compression_ratio is None else float(max_compression_ratio)

        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
        except zipfile.BadZipFile as exc:
            raise VaultError(f"Decrypted vault payload is not a valid ZIP archive: {exc}") from exc

        os.makedirs(output_dir, exist_ok=True)
        real_out = os.path.realpath(output_dir)

        extracted_files: List[str] = []
        actual_total = 0
        staging_dir = tempfile.mkdtemp(prefix=".mw_pv_stage_", dir=real_out)

        try:
            with zf:
                infos = zf.infolist()
                if len(infos) > limit_files:
                    raise VaultError(
                        f"Zip-Bomb protection: archive contains {len(infos)} entries (limit: {limit_files})."
                    )

                declared_total = 0
                seen_lower: set = set()
                validated: List[Tuple[zipfile.ZipInfo, str, str]] = []
                for info in infos:
                    cls._validate_zip_member_entry(info, limit_file_bytes, limit_ratio)
                    norm_name = info.filename.replace("\\", "/")
                    if not info.is_dir():
                        low_key = norm_name.rstrip("/").lower()
                        if low_key in seen_lower:
                            raise VaultError(
                                f"Zip-Slip protection: duplicate/colliding archive member {info.filename!r}."
                            )
                        seen_lower.add(low_key)
                    try:
                        stage_path = PathSecurity.safe_join(staging_dir, norm_name)
                        target_path = PathSecurity.safe_join(real_out, norm_name)
                    except SecurityError as exc:
                        raise VaultError(f"Zip-Slip protection blocked {info.filename!r}: {exc}") from exc

                    raw_check = real_out
                    for part in [p for p in norm_name.split("/") if p]:
                        raw_check = os.path.join(raw_check, part)
                        if os.path.islink(raw_check):
                            raise VaultError(
                                f"Zip-Slip protection: refusing to overwrite symlink target {info.filename!r}."
                            )

                    declared_total += info.file_size
                    if declared_total > limit_total_bytes:
                        raise VaultError(
                            f"Zip-Bomb protection: total uncompressed size exceeds {limit_total_bytes} bytes."
                        )
                    validated.append((info, stage_path, target_path))

                staged_pairs: List[Tuple[str, str]] = []
                for info, stage_path, target_path in validated:
                    if info.is_dir():
                        os.makedirs(stage_path, exist_ok=True)
                        continue
                    os.makedirs(os.path.dirname(stage_path), exist_ok=True)
                    payload = cls._read_zip_member_bounded(zf, info, limit_file_bytes)
                    actual_total += len(payload)
                    if actual_total > limit_total_bytes:
                        raise VaultError(
                            f"Zip-Bomb protection: streamed total exceeded {limit_total_bytes} bytes."
                        )
                    atomic_write_bytes(stage_path, payload, mode=0o600)
                    staged_pairs.append((stage_path, target_path))

                # Promote verified staged files atomically with owner-only 0o600 permissions
                for stage_path, target_path in staged_pairs:
                    os.makedirs(os.path.dirname(target_path), exist_ok=True)
                    try:
                        PathSecurity.safe_join(real_out, os.path.relpath(target_path, real_out))
                    except SecurityError as exc:
                        raise VaultError(f"Zip-Slip protection post-mkdir check failed: {exc}") from exc
                    with open(stage_path, "rb") as sfh:
                        atomic_write_bytes(target_path, sfh.read(), mode=0o600)
                    extracted_files.append(os.path.relpath(target_path, real_out).replace("\\", "/"))
        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)

        return {
            "ok": True,
            "mode": "directory",
            "output_dir": real_out,
            "file_count": len(extracted_files),
            "extracted_files": extracted_files,
            "total_bytes": actual_total,
        }

    @classmethod
    def decrypt_directory(
        cls,
        vault_path: str,
        output_dir: str,
        passphrase: str,
        *,
        max_files: Optional[int] = None,
        max_file_bytes: Optional[int] = None,
        max_total_bytes: Optional[int] = None,
        max_compression_ratio: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Decrypt and safely unpack a `.mwvault` archive with `0o600` permissions, Zip-Slip & Zip-Bomb guards."""
        with open(vault_path, "rb") as fh:
            enc_blob = fh.read()

        zip_bytes = cls.decrypt_bytes(enc_blob, passphrase)
        return cls._decrypt_directory_from_zip_bytes(
            zip_bytes,
            output_dir,
            max_files=max_files,
            max_file_bytes=max_file_bytes,
            max_total_bytes=max_total_bytes,
            max_compression_ratio=max_compression_ratio,
        )

    # Convenient aliases
    encrypt_project = encrypt_directory
    decrypt_project = decrypt_directory
    lock_project = encrypt_directory
    unlock_project = decrypt_directory

    @classmethod
    def encrypt_path(
        cls,
        source_path: str,
        output_vault_path: str,
        passphrase: str,
        *,
        prefer_aesgcm: bool = True,
        iterations: int = PBKDF2_ITERATIONS,
    ) -> Dict[str, Any]:
        """Auto-dispatch encryption for either a single file or a project directory."""
        if os.path.isdir(source_path):
            return cls.encrypt_directory(
                source_path,
                output_vault_path,
                passphrase,
                prefer_aesgcm=prefer_aesgcm,
                iterations=iterations,
            )
        return cls.encrypt_file(
            source_path,
            output_vault_path,
            passphrase,
            prefer_aesgcm=prefer_aesgcm,
            iterations=iterations,
        )

    @classmethod
    def decrypt_path(
        cls,
        vault_path: str,
        output_path: str,
        passphrase: str,
    ) -> Dict[str, Any]:
        """Auto-dispatch decryption based on vault metadata (`file` vs `directory`) with single-pass KDF."""
        with open(vault_path, "rb") as fh:
            enc_blob = fh.read()
        zip_bytes = cls.decrypt_bytes(enc_blob, passphrase)
        mode = "directory"
        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                if zf.comment:
                    meta = json.loads(zf.comment.decode("utf-8"))
                    if isinstance(meta, dict) and meta.get("mode") in ("file", "directory"):
                        mode = str(meta["mode"])
        except Exception as exc:
            log_suppressed(_logger, "Could not inspect vault comment mode; defaulting to directory", exc)

        if mode == "file":
            return cls._decrypt_file_from_zip_bytes(zip_bytes, output_path)
        return cls._decrypt_directory_from_zip_bytes(zip_bytes, output_path)


# ==============================================================================
# 1b. Project Password Gate (.mw_access.gate.json + Optional AES-256-GCM Rest)
# ==============================================================================


class ProjectPasswordGate:
    """
    Offline per-project password gate stored in `.mw_access.gate.json`.

    Security Properties:
      - ZERO plaintext password is ever written to disk.
      - Uses 600,000-iteration PBKDF2-HMAC-SHA256 with a 16-byte `secrets.token_bytes`
        salt and constant-time `hmac.compare_digest` verifier check.
      - Exponential backoff lockout counter persisted on disk after repeated failures.
      - Optional idle auto-lock minutes (`idle_autolock_minutes`).
      - Optional full AES-256-GCM at-rest encryption (`encrypt_at_rest=True`) storing
        encrypted project files in `.mw_access.vault` while locked and restoring with
        `0o600` permissions upon unlock.
    """

    GATE_FILENAME: str = ".mw_access.gate.json"
    AT_REST_VAULT_FILENAME: str = ".mw_access.vault"
    VERSION: int = 1
    PBKDF2_ITERATIONS: int = 600_000
    MIN_ALLOWED_ITERATIONS: int = 10_000
    MAX_ALLOWED_ITERATIONS: int = 5_000_000
    SALT_LEN: int = 16
    FREE_ATTEMPTS_BEFORE_BACKOFF: int = 3
    MAX_BACKOFF_SECONDS: int = 300
    _VERIFIER_INFO: bytes = b"MW-ACCESS-GATE-VERIFIER-v1"
    _VERIFIER_DOMAIN: bytes = b"MW-ACCESS-GATE-VERIFIER-v1\x01"
    _PRESERVED_GATE_FILES = frozenset({
        GATE_FILENAME,
        AT_REST_VAULT_FILENAME,
        ".multiwriter.lock",
        ".multiwriter.lock.reclaim",
        ".mw_journal.wal.json",
    })

    @classmethod
    def _gate_path(cls, project_dir: str) -> str:
        real_root = os.path.realpath(project_dir)
        return os.path.join(real_root, cls.GATE_FILENAME)

    @classmethod
    def _vault_path(cls, project_dir: str) -> str:
        real_root = os.path.realpath(project_dir)
        return os.path.join(real_root, cls.AT_REST_VAULT_FILENAME)

    @classmethod
    def _compute_verifier(cls, password: str, salt: bytes, iterations: int) -> bytes:
        if not isinstance(password, str) or not password:
            raise VaultError("Project password must be a non-empty string.")
        if not (cls.MIN_ALLOWED_ITERATIONS <= iterations <= cls.MAX_ALLOWED_ITERATIONS):
            raise VaultError(f"Unsupported PBKDF2 iteration count: {iterations}.")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations), dklen=32)
        return hkdf_expand(dk, cls._VERIFIER_INFO, 32)

    @classmethod
    def _read_gate_record(cls, project_dir: str) -> Dict[str, Any]:
        gate_file = cls._gate_path(project_dir)
        if not os.path.isfile(gate_file):
            raise VaultError(f"Project is not password-gated (missing {cls.GATE_FILENAME}).")
        try:
            with open(gate_file, "r", encoding="utf-8-sig") as fh:
                rec = json.load(fh)
        except Exception as exc:
            raise VaultError(f"Corrupt or unreadable password gate file: {exc}") from exc
        if not isinstance(rec, dict) or rec.get("version") != cls.VERSION:
            raise VaultError("Unsupported or malformed password gate schema.")
        return rec

    @classmethod
    def _write_gate_record(cls, project_dir: str, record: Dict[str, Any]) -> str:
        gate_file = cls._gate_path(project_dir)
        payload = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")
        atomic_write_bytes(gate_file, payload, mode=0o600)
        return gate_file

    @classmethod
    def _encrypt_project_at_rest(
        cls,
        project_dir: str,
        password: str,
        *,
        iterations: int = PBKDF2_ITERATIONS,
    ) -> int:
        real_root = os.path.realpath(project_dir)
        vault_path = cls._vault_path(real_root)
        buf = io.BytesIO()
        archived_paths: List[str] = []
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for root, dirs, files in os.walk(real_root, followlinks=False):
                dirs[:] = sorted(
                    d for d in dirs
                    if d not in (".git", ".mw_wal_backups") and not os.path.islink(os.path.join(root, d))
                )
                for fname in sorted(files):
                    if root == real_root and fname in cls._PRESERVED_GATE_FILES:
                        continue
                    full_p = os.path.join(root, fname)
                    if os.path.islink(full_p):
                        continue
                    rel_p = os.path.relpath(full_p, real_root).replace("\\", "/")
                    zf.write(full_p, rel_p)
                    archived_paths.append(full_p)
            meta = {
                "mode": "directory",
                "file_count": len(archived_paths),
                "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            }
            zf.comment = json.dumps(meta, separators=(",", ":"), sort_keys=True).encode("utf-8")

        encrypted = ProjectVault.encrypt_bytes(
            buf.getvalue(),
            password,
            prefer_aesgcm=True,
            iterations=int(iterations),
        )
        atomic_write_bytes(vault_path, encrypted, mode=0o600)

        # Verify decryption integrity BEFORE removing plaintext files
        verified_zip = ProjectVault.decrypt_bytes(encrypted, password)
        if not verified_zip:
            raise VaultError("At-rest vault verification failed; plaintext preserved untouched.")

        for fp in archived_paths:
            try:
                os.unlink(fp)
            except OSError as exc:
                log_suppressed(_logger, f"Could not remove plaintext file {fp!r} after at-rest lock", exc)

        # Prune now-empty subdirectories (except .git / .mw_wal_backups)
        for root, dirs, files in os.walk(real_root, topdown=False, followlinks=False):
            if root == real_root:
                continue
            base_name = os.path.basename(root)
            if base_name in (".git", ".mw_wal_backups"):
                continue
            try:
                if not os.listdir(root):
                    os.rmdir(root)
            except OSError as exc:
                log_suppressed(_logger, f"Could not prune empty dir {root!r} after at-rest lock", exc)
        _fsync_directory(real_root)
        return len(archived_paths)

    @classmethod
    def _decrypt_project_at_rest(cls, project_dir: str, password: str) -> int:
        real_root = os.path.realpath(project_dir)
        vault_path = cls._vault_path(real_root)
        if not os.path.isfile(vault_path):
            return 0
        dec_res = ProjectVault.decrypt_directory(vault_path, real_root, password)
        try:
            os.unlink(vault_path)
            _fsync_directory(real_root)
        except OSError as exc:
            log_suppressed(_logger, f"Could not remove decrypted at-rest vault {vault_path!r}", exc)
        return int(dec_res.get("file_count", 0))

    @classmethod
    def is_gated(cls, project_dir: str) -> bool:
        """Return True iff `project_dir` has an active `.mw_access.gate.json` file."""
        if not project_dir:
            return False
        return os.path.isfile(cls._gate_path(project_dir))

    @classmethod
    def get_gate_status(cls, project_dir: str, *, now: Optional[float] = None) -> Dict[str, Any]:
        """Inspect gate state read-only without unlocking or mutating disk."""
        if not cls.is_gated(project_dir):
            return {
                "gated": False,
                "locked": False,
                "encrypt_at_rest": False,
                "failed_attempts": 0,
                "lockout_remaining_sec": 0.0,
                "idle_autolock_minutes": 0,
            }
        rec = cls._read_gate_record(project_dir)
        cur_ts = time.time() if now is None else float(now)
        lockout_until = float(rec.get("lockout_until") or 0.0)
        remaining = max(0.0, lockout_until - cur_ts)
        return {
            "gated": True,
            "locked": bool(rec.get("locked", True)),
            "encrypt_at_rest": bool(rec.get("encrypt_at_rest", False)),
            "failed_attempts": int(rec.get("failed_attempts", 0)),
            "lockout_remaining_sec": round(remaining, 3),
            "idle_autolock_minutes": int(rec.get("idle_autolock_minutes", 0)),
            "iterations": int(rec.get("iterations", cls.PBKDF2_ITERATIONS)),
            "has_at_rest_vault": os.path.isfile(cls._vault_path(project_dir)),
        }

    @classmethod
    def is_idle_expired(
        cls,
        project_dir: str,
        last_activity_ts: float,
        *,
        now: Optional[float] = None,
    ) -> bool:
        """Return True when `idle_autolock_minutes > 0` and idle elapsed time exceeds threshold."""
        if not cls.is_gated(project_dir):
            return False
        rec = cls._read_gate_record(project_dir)
        idle_mins = int(rec.get("idle_autolock_minutes") or 0)
        if idle_mins <= 0:
            return False
        cur_ts = time.time() if now is None else float(now)
        return (cur_ts - float(last_activity_ts)) >= (idle_mins * 60.0)

    @classmethod
    def enable_gate(
        cls,
        project_dir: str,
        password: str,
        encrypt_at_rest: bool = False,
        *,
        idle_autolock_minutes: int = 0,
        iterations: int = PBKDF2_ITERATIONS,
    ) -> Dict[str, Any]:
        """
        Enable password gating for `project_dir`, creating `.mw_access.gate.json` with
        PBKDF2-HMAC-SHA256 (600,000 iterations default) and a 16-byte cryptographic salt.
        When `encrypt_at_rest=True`, immediately encrypts project files into AES-256-GCM
        `.mw_access.vault` and removes plaintext copies until unlocked.
        """
        real_root = os.path.realpath(project_dir)
        if not os.path.isdir(real_root):
            raise FileNotFoundError(f"Project directory not found: {project_dir}")

        iters = int(iterations)
        salt = secrets.token_bytes(cls.SALT_LEN)
        verifier = cls._compute_verifier(password, salt, iters)
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        idle_mins = max(0, int(idle_autolock_minutes))

        encrypted_count = 0
        if encrypt_at_rest:
            encrypted_count = cls._encrypt_project_at_rest(real_root, password, iterations=iters)

        record = {
            "version": cls.VERSION,
            "kdf": "pbkdf2-hmac-sha256",
            "iterations": iters,
            "salt_hex": salt.hex(),
            "verifier_hex": verifier.hex(),
            "encrypt_at_rest": bool(encrypt_at_rest),
            "locked": True,
            "idle_autolock_minutes": idle_mins,
            "failed_attempts": 0,
            "lockout_until": 0.0,
            "created_utc": now_iso,
            "updated_utc": now_iso,
        }
        gate_file = cls._write_gate_record(real_root, record)
        return {
            "ok": True,
            "gate_path": gate_file,
            "encrypt_at_rest": bool(encrypt_at_rest),
            "encrypted_file_count": encrypted_count,
            "iterations": iters,
            "idle_autolock_minutes": idle_mins,
            "locked": True,
        }

    @classmethod
    def _verify_password_with_lockout(
        cls,
        project_dir: str,
        password: str,
        *,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        real_root = os.path.realpath(project_dir)
        rec = cls._read_gate_record(real_root)
        cur_ts = time.time() if now is None else float(now)
        lockout_until = float(rec.get("lockout_until") or 0.0)
        if cur_ts < lockout_until:
            wait_s = max(0.1, lockout_until - cur_ts)
            raise VaultError(
                f"Project password gate temporarily locked due to repeated failed attempts. "
                f"Retry after {wait_s:.1f}s."
            )

        try:
            salt = bytes.fromhex(str(rec.get("salt_hex") or ""))
            expected_verifier = bytes.fromhex(str(rec.get("verifier_hex") or ""))
            iters = int(rec.get("iterations") or cls.PBKDF2_ITERATIONS)
        except Exception as exc:
            raise VaultError(f"Corrupt password gate cryptographic fields: {exc}") from exc

        if len(salt) != cls.SALT_LEN or len(expected_verifier) != 32:
            raise VaultError("Corrupt password gate salt or verifier length.")

        try:
            got_verifier = cls._compute_verifier(password, salt, iters)
            matched = hmac.compare_digest(expected_verifier, got_verifier)
        except VaultError:
            matched = False

        if not matched:
            fails = int(rec.get("failed_attempts") or 0) + 1
            rec["failed_attempts"] = fails
            if fails >= cls.FREE_ATTEMPTS_BEFORE_BACKOFF:
                backoff = min(
                    cls.MAX_BACKOFF_SECONDS,
                    2 ** (fails - cls.FREE_ATTEMPTS_BEFORE_BACKOFF),
                )
                rec["lockout_until"] = cur_ts + float(backoff)
            rec["updated_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
            cls._write_gate_record(real_root, rec)
            raise VaultError(
                f"Incorrect project password (failed attempts: {fails})."
            )

        rec["failed_attempts"] = 0
        rec["lockout_until"] = 0.0
        rec["updated_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        return rec

    @classmethod
    def verify_and_unlock(
        cls,
        project_dir: str,
        password: str,
        *,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Verify `password` in constant time against `.mw_access.gate.json`, enforcing
        exponential-backoff lockout on repeated failures. When `encrypt_at_rest=True`
        and `.mw_access.vault` is present, decrypts all project files back to disk
        with `0o600` permissions.
        """
        real_root = os.path.realpath(project_dir)
        rec = cls._verify_password_with_lockout(real_root, password, now=now)
        restored_files = 0
        if rec.get("encrypt_at_rest") and os.path.isfile(cls._vault_path(real_root)):
            restored_files = cls._decrypt_project_at_rest(real_root, password)
        rec["locked"] = False
        cls._write_gate_record(real_root, rec)
        return {
            "ok": True,
            "unlocked": True,
            "encrypt_at_rest": bool(rec.get("encrypt_at_rest", False)),
            "restored_file_count": restored_files,
        }

    @classmethod
    def lock_gate(
        cls,
        project_dir: str,
        password: Optional[str] = None,
        *,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Lock a gated project (re-encrypting project files at rest if `encrypt_at_rest=True`)."""
        real_root = os.path.realpath(project_dir)
        rec = cls._read_gate_record(real_root)
        encrypted_count = 0
        if rec.get("encrypt_at_rest"):
            if not password:
                raise VaultError("Password is required to re-encrypt and lock an encrypt-at-rest project.")
            rec = cls._verify_password_with_lockout(real_root, password, now=now)
            iters = int(rec.get("iterations") or cls.PBKDF2_ITERATIONS)
            encrypted_count = cls._encrypt_project_at_rest(real_root, password, iterations=iters)
        rec["locked"] = True
        rec["updated_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        cls._write_gate_record(real_root, rec)
        return {
            "ok": True,
            "locked": True,
            "encrypt_at_rest": bool(rec.get("encrypt_at_rest", False)),
            "encrypted_file_count": encrypted_count,
        }

    @classmethod
    def change_password(
        cls,
        project_dir: str,
        old_pw: str,
        new_pw: str,
        *,
        iterations: Optional[int] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Verify `old_pw`, rotate salt + verifier to `new_pw`, and re-encrypt at-rest vault if present."""
        real_root = os.path.realpath(project_dir)
        if not isinstance(new_pw, str) or not new_pw:
            raise VaultError("New project password must be a non-empty string.")
        rec = cls._verify_password_with_lockout(real_root, old_pw, now=now)
        iters = int(iterations if iterations is not None else rec.get("iterations", cls.PBKDF2_ITERATIONS))

        vault_path = cls._vault_path(real_root)
        if rec.get("encrypt_at_rest") and os.path.isfile(vault_path):
            with open(vault_path, "rb") as vfh:
                raw_vault = vfh.read()
            zip_bytes = ProjectVault.decrypt_bytes(raw_vault, old_pw)
            re_encrypted = ProjectVault.encrypt_bytes(
                zip_bytes, new_pw, prefer_aesgcm=True, iterations=iters
            )
            atomic_write_bytes(vault_path, re_encrypted, mode=0o600)

        new_salt = secrets.token_bytes(cls.SALT_LEN)
        new_verifier = cls._compute_verifier(new_pw, new_salt, iters)
        rec["iterations"] = iters
        rec["salt_hex"] = new_salt.hex()
        rec["verifier_hex"] = new_verifier.hex()
        rec["failed_attempts"] = 0
        rec["lockout_until"] = 0.0
        rec["updated_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        cls._write_gate_record(real_root, rec)
        return {"ok": True, "changed": True, "iterations": iters}

    @classmethod
    def disable_gate(
        cls,
        project_dir: str,
        password: str,
        *,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Verify `password`, decrypt any at-rest vault, and remove `.mw_access.gate.json` cleanly."""
        real_root = os.path.realpath(project_dir)
        rec = cls._verify_password_with_lockout(real_root, password, now=now)
        restored = 0
        if rec.get("encrypt_at_rest") and os.path.isfile(cls._vault_path(real_root)):
            restored = cls._decrypt_project_at_rest(real_root, password)
        gate_file = cls._gate_path(real_root)
        if os.path.exists(gate_file):
            os.unlink(gate_file)
            _fsync_directory(real_root)
        return {"ok": True, "disabled": True, "restored_file_count": restored}


# ==============================================================================
# 2. Strictly Read-Only Pre-Export Privacy / PHI / Secret Scanner
# ==============================================================================


class PrivacyPreflightScanner:
    """
    Strictly read-only pre-export Privacy, PHI, and Secret Scanner.

    Detects:
      1. Luhn-valid South African 13-digit ID numbers (YYMMDD + Luhn checksum)
      2. Clinical/research participant & sample IDs (`PAT`, `SUBJ`, `MRN`, `SAMPLE`, `CASE`)
      3. Personal filesystem paths (`/home/<user>/`, `/Users/<user>/`, `C:\\Users\\<user>\\`, `/spaces/<user>/`)
      4. Leaked secrets, API tokens, and private key blocks
         (`-----BEGIN ... PRIVATE KEY-----`, `ghp_`, `github_pat_`, `AKIA`, `AIza`, `sk-`, `xox[baprs]-`)
      5. Unredacted personal emails & phone numbers (WARN-level)

    Security Invariant:
      Every finding strictly redacts the matched token (`redacted_match`) and
      NEVER echoes raw secrets, IDs, or personal paths verbatim in reports.
    """

    _SA_ID_RE = re.compile(r"(?<!\d)(\d{6}[\s-]?\d{4}[\s-]?\d{3})(?!\d)")
    _CLINICAL_ID_RE = re.compile(r"\b((?:PAT|SUBJ|MRN|SAMPLE|CASE)[_-]?\d{3,14})\b", re.IGNORECASE)
    _PERSONAL_PATH_RE = re.compile(
        r"(?:"
        r"(?<![A-Za-z0-9_])/(?:home|Users|spaces)/([A-Za-z0-9._-]+)(?:/[^\s\"'<>|`()\[\]]*)?"
        r"|"
        r"(?<![A-Za-z0-9_])[A-Za-z]:\\Users\\([A-Za-z0-9._-]+)(?:\\[^\s\"'<>|`()\[\]]*)?"
        r"|"
        r"(?<![A-Za-z0-9_])[A-Za-z]:/Users/([A-Za-z0-9._-]+)(?:/[^\s\"'<>|`()\[\]]*)?"
        r"|"
        r"(?<![A-Za-z0-9_])\\\\[A-Za-z0-9._-]+\\[A-Za-z0-9._$-]+(?:\\[^\s\"'<>|`()\[\]]*)?"
        r")",
        re.IGNORECASE,
    )
    _PEM_BEGIN_RE = re.compile(r"-----BEGIN(?: [A-Z0-9]+)* PRIVATE KEY-----")
    _PEM_END_RE = re.compile(r"-----END(?: [A-Z0-9]+)* PRIVATE KEY-----")
    _PEM_RAW_BODY_RE = re.compile(
        r"\b(?:MII[BCDEFGHIJKL][A-Za-z0-9+/]{36,}={0,2}|MHcCAQEE[A-Za-z0-9+/]{32,}={0,2})\b"
    )
    _CREDIT_CARD_RE = re.compile(
        r"(?<!\d)(?:(?:4\d{3}|5[1-5]\d{2}|2(?:22[1-9]|2[3-9]\d|[3-6]\d{2}|7[01]\d|720)|6011|65\d{2}|3[47]\d{2})(?:[\s-]?\d{3,4}){2,4})(?!\d)"
    )
    # High-signal BIP-39 English seed-phrase vocabulary (standard 12/24-word crypto mnemonics)
    _BIP39_CORE_WORDS = frozenset("""
        abandon ability able about above absent absorb abstract absurd abuse access accident
        account accuse achieve acid acoustic acquire across act action actor actress actual
        adapt add addict address adjust admit adult advance advice aerobic affair afford
        afraid again age agent agree ahead aim air airport aisle alarm album alcohol alert
        alien all alley allow almost alone alpha already also alter always amateur amazing
        among amount amused analyst anchor ancient anger angle angry animal ankle announce
        annual another answer antenna antique anxiety any apart apology appear apple approve
        april arch arctic area arena argue arm armed armor army around arrange arrest arrive
        arrow art artefact artist artwork ask aspect assault asset assist assume asthma athlete
        atom attack attend attitude attract auction audit august aunt author auto autumn average
        avocado avoid awake aware away awesome awful awkward axis baby bachelor bacon badge
        bag balance balcony ball bamboo banana banner bar barely bargain barrel base basic
        basket battle beach bean beauty because become beef before begin behave behind believe
        below belt bench benefit best betray better between beyond bicycle bid bike bind biology
        bird birth bitter black blade blame blanket blast bleak bless blind blood blossom blouse
        blue blur blush board boat body boil bomb bone bonus book boost border boring borrow
        boss bottom bounce box boy bracket brain brand brass brave bread breeze brick bridge
        brief bright bring brisk broccoli broken bronze broom brother brown brush bubble buddy
        budget buffalo build bulb bulk bullet bundle bunker burden burger burst bus business
        busy butter buyer buzz cabbage cabin cable cactus cage cake call calm camera camp can
        canal cancel candy cannon canoe canvas canyon capable capital captain car carbon card
        cargo carpet carry cart case cash casino castle casual cat catalog catch category cattle
        caught cause caution cave ceiling celery cement census century cereal certain chair chalk
        champion change chaos chapter charge chase chat cheap check cheese chef cherry chest
        chicken chief child chimney choice choose chronic chuckle chunk churn cigar cinnamon
        circle citizen city civil claim clap clarify claw clay clean clerk clever click client
        cliff climb clinic clip clock clog close cloth cloud clown club clump cluster clutch
        coach coast coconut code coffee coil coin collect color column combine come comfort comic
        common company concert conduct confirm congress connect consider control convince cook
        cool copper copy coral core corn correct cost cotton couch country couple course cousin
        cover coyote crack cradle craft cram crane crash crater crawl crazy cream credit creek
        crew cricket crime crisp critic crop cross crouch crowd crucial cruel cruise crumble
        crunch crush cry crystal cube culture cup cupboard curious current curtain curve cushion
        custom cute cycle dad damage damp dance danger daring dash daughter dawn day deal debate
        debris decade december decide decline decorate decrease deer defense define defy degree
        delay deliver demand demise denial dentist deny depart depend deposit depth deputy derive
        describe desert design desk despair destroy detail detect develop device devote diagram
        dial diamond diary dice diesel diet differ digital dignity dilemma dinner dinosaur direct
        dirt disagree discover disease dish dismiss disorder display distance divert divide
        divorce dizzy doctor document dog doll dolphin domain donate donkey donor door dose
        double dove draft dragon drama drastic draw dream dress drift drill drink drip drive
        drop drum dry duck dumb dune during dust dutch duty dwarf dynamic eager eagle early earn
        earth easily east easy echo ecology economy edge edit educate effort egg eight either
        elbow elder electric elegant element elephant elevator elite else embark embody embrace
        emerge emotion employ empower empty enable enact end endless endorse enemy energy enforce
        engage engine enhance enjoy enlist enough enrich enroll ensure enter entire entry envelope
        episode equal equip era erase erode erosion error erupt escape essay essence estate eternal
        ethics evidence evil evoke evolve exact example excess exchange excite exclude excuse
        execute exercise exhaust exhibit exile exist exit exotic expand expect expire explain
        expose express extend extra eye eyebrow fabric face faculty fade faint faith fall false
        fame family famous fan fancy fantasy farm fashion fat fatal father fatigue fault favorite
        feature february federal fee feed feel female fence festival fetch fever few fiber fiction
        field figure file film filter final find fine finger finish fire firm first fiscal fish
        fit fitness fix flag flame flash flat flavor flee flight flip float flock floor flower
        fluid flush fly foam focus fog foil fold follow food foot force forest forget fork fortune
        forum forward fossil foster found fox fragile frame frequent fresh friend fringe frog
        front frost frown frozen fruit fuel fun funny furnace fury future gadget gain galaxy
        gallery game gap garage garbage garden garlic garment gas gasp gate gather gauge gaze
        general genius genre gentle genuine gesture ghost giant gift giggle ginger giraffe girl
        give glad glance glare glass glide glimpse globe gloom glory glove glow glue goat goddess
        gold good goose gorilla gospel gossip govern gown grab grace grain grant grape grass
        gravity great green grid grief grit grocery group grow grunt guard guess guide guilt
        guitar gun gym habit hair half hammer hamster hand happy harbor hard harsh harvest hat
        have hawk hazard head health heart heavy hedgehog height hello helmet help hen hero
        hidden high hill hint hip hire history hobby hockey hold hole holiday hollow home honey
        hood hope horn horror horse hospital host hotel hour hover hub huge human humble humor
        hundred hungry hunt hurdle hurry hurt husband hybrid ice icon idea identify idle ignore
        ill illegal illness image imitate immense immune impact impose improve impulse inch
        include income increase index indicate indoor industry infant inflict inform inhale
        inherit initial inject injury inmate inner innocent input inquiry insane insect inside
        inspire install intact interest into invest invite involve iron island isolate issue
        item ivory jacket jaguar jar jazz jealous jeans jelly jewel job join joke journey joy
        judge juice jump jungle junior junk just kangaroo keen keep ketchup key kick kid kidney
        kind kingdom kiss kit kitchen kite kitten kiwi knee knife knock know lab label labor
        ladder lady lake lamp language laptop large later latin laugh laundry lava law lawn
        lawsuit layer lazy leader leaf learn leave lecture left leg legal legend leisure lemon
        lend length lens leopard lesson letter level liar liberty library license life lift light
        like limb limit link lion liquid list little live lizard load loan lobster local lock
        logic lonely long loop lottery loud lounge love loyal lucky luggage lumber lunar lunch
        luxury lyrics machine mad magic magnet maid mail main major make mammal man manage
        mandate mango mansion manual maple marble march margin marine market marriage mask mass
        master match material math matrix matter maximum maze meadow mean measure meat mechanic
        medal media melody melt member memory mention menu mercy merge merit merry mesh message
        metal method middle midnight milk million mimic mind minimum minor minute miracle mirror
        misery miss mistake mix mixed mixture mobile model modify mom moment monitor monkey
        monster month moon moral more morning mosquito mother motion motor mountain mouse move
        movie much muffin mule multiply muscle museum mushroom music must mutual myself mystery
        myth naive name napkin narrow nasty nation nature near neck need negative neglect neither
        nephew nerve nest net network neutral never news next nice night noble noise nominee
        noodle normal north nose notable note nothing notice novel now nuclear number nurse nut
        oak obey object oblige obscure observe obtain obvious occur ocean october odor off offer
        office often oil okay old olive olympic omit once one onion online only open opera
        opinion oppose option orange orbit orchard order ordinary organ orient original orphan
        ostrich other outdoor outer output outside oval oven over own owner oxygen oyster ozone
        pact paddle page pair palace palm panda panel panic panther paper parade parent park
        parrot party pass patch path patient patrol pattern pause pave payment peace peanut pear
        peasant pelican pen penalty pencil people pepper perfect permit person pet phone photo
        phrase physical piano picnic picture piece pig pigeon pill pilot pink pioneer pipe pistol
        pitch pizza place planet plastic plate play please pledge pluck plug plunge poem poet
        point polar pole police pond pony pool popular portion position possible post potato
        pottery poverty powder power practice praise predict prefer prepare present pretty
        prevent price pride primary print priority prison private prize problem process produce
        profit program project promote proof property prosper protect proud provide public
        pudding pull pulp pulse pumpkin punch pupil puppy purchase purity purpose purse push put
        puzzle pyramid quality quantum quarter question quick quit quiz quote rabbit raccoon
        race rack radar radio rail rain raise rally ramp ranch random range rapid rare rate rather
        raven raw razor ready real reason rebel rebuild recall receive recipe record recycle
        reduce reflect reform refuse region regret regular reject relax release relief rely
        remain remember remind remove render renew rent reopen repair repeat replace report
        require rescue resemble resist resource response result retire retreat return reunion
        reveal review reward rhythm rib ribbon rice rich ride ridge rifle right rigid ring riot
        ripple risk ritual rival river road roast robot robust rocket romance roof rookie room
        rose rotate rough round route royal rubber rude rug rule run runway rural sad saddle
        sadness safe sail salad salmon salon salt salute same sample sand satisfy satoshi sauce
        sausage save say scale scan scare scatter scene scheme school science scissors scorpion
        scout scrap screen script scrub sea search season seat second secret section security
        seed seek segment select sell seminar senior sense sentence series service session
        settle setup seven shadow shaft shallow share shed shell sheriff shield shift shine ship
        shiver shock shoe shoot shop short shoulder shove shrimp shrug shuffle shy sibling sick
        side siege sight sign silent silk silly silver similar simple since sing siren sister
        situate six size skate sketch ski skill skin skirt skull slab slam sleep slender slice
        slide slight slim slogan slot slow slush small smart smile smoke smooth snack snake snap
        sniff snow soap soccer social sock soda soft solar soldier solid solution solve someone
        song soon sorry sort soul sound soup source south space spare spark spawn speak special
        speed spell spend sphere spice spider spike spin spirit split spoil sponsor spoon sport
        spot spray spread spring spy square squeeze squirrel stable stadium staff stage stairs
        stamp stand start state stay steak steel stem step stereo stick still sting stock
        stomach stone stool story stove strategy street strike strong struggle student stuff
        stumble style subject submit subway success such sudden suffer sugar suggest suit summer
        sun sunny sunset super supply supreme sure surface surge surprise surround survey suspect
        sustain swallow swamp swap swarm swear sweet swift swim swing switch sword symbol symptom
        syrup system table tackle tag tail talent talk tank tape target task taste tattoo taxi
        teach team tell ten tenant tennis tent term test text thank that theme then theory there
        they thing this thought three thrive throw thumb thunder ticket tide tiger tilt timber
        time tiny tip tired tissue title toast tobacco today toddler toe together toilet token
        tomato tomorrow tone tongue tonight tool tooth top topic topple torch tornado tortoise
        toss total tourist toward tower town toy track trade traffic tragic train transfer trap
        trash travel tray treat tree trend trial tribe trick trigger trim trip trophy trouble
        truck true truly trumpet trust truth try tube tuition tumble tuna tunnel turkey turn
        turtle twelve twenty twice twin twist two type typical ugly umbrella unable unaware
        uncle uncover under undo unfair unfold unhappy uniform unique unit universe unknown
        unlock until unusual unveil update upgrade uphold upon upper upset urban urge usage use
        used useful useless usual utility vacant vacuum vague valid valley valve van vanish
        vapor various vast vault vehicle velvet vendor venture venue verb verify version very
        vessel veteran viable vibrant vicious victory video view village vintage violin virtual
        virus visa visit visual vital vivid vocal voice void volcano volume vote voyage wage
        wagon wait walk wall walnut want warfare warm warrior wash wasp waste water wave way
        wealth weapon wear weasel weather web wedding weekend weird welcome west wet whale what
        wheat wheel when where whip whisper wide width wife wild will win window wine wing wink
        winner winter wire wisdom wise wish witness wolf woman wonder wood wool word work world
        worry worth wrap wreck wrestle wrist write wrong yard year yellow you young youth zebra
        zero zone zoo
    """.split())
    _SEED_CONTEXT_RE = re.compile(
        r"\b(?:seed\s*phrase|recovery\s*phrase|mnemonic|bip[\s-]?39|wallet\s*(?:backup|seed|words))\b",
        re.IGNORECASE,
    )
    _LOWER_WORD_SEQ_RE = re.compile(r"\b[a-z]{3,8}(?:[\s,]+[a-z]{3,8}){11,23}\b")
    _LOWER_WORD_TOK_RE = re.compile(r"[a-z]+")
    _HAS_DIGIT_RE = re.compile(r"\d")
    _SECRET_PATTERNS: Tuple[Tuple[str, re.Pattern, str], ...] = (
        (
            "private_key_block",
            _PEM_BEGIN_RE,
            "Private cryptographic key block detected; remove before export.",
        ),
        (
            "private_key_body",
            _PEM_RAW_BODY_RE,
            "Raw ASN.1/PEM private key material detected; remove full key body before export.",
        ),
        (
            "github_pat",
            re.compile(r"\bgithub_pat_[A-Za-z0-9_]{12,}\b"),
            "GitHub fine-grained personal access token detected; rotate and remove before export.",
        ),
        (
            "github_token",
            re.compile(r"\bgh[pousr]_[A-Za-z0-9]{8,}\b"),
            "GitHub personal access token detected; rotate and remove before export.",
        ),
        (
            "aws_access_key",
            re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
            "AWS access key ID detected; rotate and remove before export.",
        ),
        (
            "google_api_key",
            re.compile(r"\bAIza[0-9A-Za-z\-_]{16,}\b"),
            "Google API key detected; rotate and remove before export.",
        ),
        (
            "api_secret_key",
            re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9\-_]{16,}\b"),
            "Secret API key (`sk-...`) detected; rotate and remove before export.",
        ),
        (
            "slack_token",
            re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
            "Slack workspace token detected; rotate and remove before export.",
        ),
    )
    _EMAIL_RE = re.compile(
        r"(?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,253}\.[A-Za-z]{2,24}\b"
    )
    _PHONE_RE = re.compile(
        r"(?<![A-Za-z0-9_+\-])"
        r"(?:\+\d{1,3}[\s.\-]+(?:\(0?\d{1,3}\)|0?\d{1,3})|\(0\d{2,3}\)|0\d{2})"
        r"[\s.\-]+\d{3}[\s.\-]+\d{4}"
        r"(?!\d)"
    )

    _SKIP_DIRS = frozenset({".git", "__pycache__", ".venv", "venv", "node_modules", ".mypy_cache"})
    _BINARY_EXTS = frozenset({
        ".mwvault", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".ico", ".tiff",
        ".pdf", ".docx", ".pptx", ".xlsx", ".odt", ".epub", ".zip", ".gz", ".tar",
        ".xz", ".zst", ".7z", ".sqlite", ".sqlite3", ".db", ".pyc", ".pyo", ".so",
        ".dll", ".dylib", ".exe", ".bin", ".ttf", ".otf", ".woff", ".woff2", ".mp3",
        ".mp4", ".wav", ".ogg",
    })

    @staticmethod
    def is_valid_luhn(digits: str) -> bool:
        """Return True iff `digits` is all ASCII digits and passes the standard Luhn mod-10 check."""
        if not digits or not digits.isdigit():
            return False
        total = 0
        parity = len(digits) % 2
        for idx, ch in enumerate(digits):
            d = ord(ch) - 48
            if idx % 2 == parity:
                d *= 2
                if d > 9:
                    d -= 9
            total += d
        return (total % 10) == 0

    @classmethod
    def is_valid_sa_id(cls, candidate: str) -> bool:
        """
        Validate a 13-digit South African ID number:
          - Exactly 13 ASCII digits
          - Valid YYMMDD calendar date (month 01..12, valid day for month incl. leap-year Feb 29)
          - Valid Luhn mod-10 checksum
        """
        if not isinstance(candidate, str) or len(candidate) != 13 or not candidate.isdigit():
            return False
        yy = int(candidate[0:2])
        mm = int(candidate[2:4])
        dd = int(candidate[4:6])
        if mm < 1 or mm > 12:
            return False
        if mm in (1, 3, 5, 7, 8, 10, 12):
            max_day = 31
        elif mm in (4, 6, 9, 11):
            max_day = 30
        else:
            max_day = 29 if (yy % 4 == 0) else 28
        if dd < 1 or dd > max_day:
            return False
        return cls.is_valid_luhn(candidate)

    @classmethod
    def redact_match(cls, raw: str, category: str) -> str:
        """
        Produce a non-reversible redacted preview of `raw` guaranteed NEVER to
        contain the raw secret, ID, credit card, seed phrase, or personal path verbatim.
        """
        val = str(raw or "")
        if not val:
            return "****"

        if category == "sa_id_number":
            digits = re.sub(r"\D", "", val)
            redacted = f"{digits[:2]}****...**{digits[-2:]}" if len(digits) >= 6 else "****...****"
        elif category == "credit_card":
            digits = re.sub(r"\D", "", val)
            tail = digits[-4:] if len(digits) >= 4 else "****"
            redacted = f"****-****-****-{tail}"
        elif category == "crypto_seed_phrase":
            word_count = len(re.findall(r"[A-Za-z]+", val))
            redacted = f"[REDACTED {word_count}-WORD SEED PHRASE]"
        elif category == "clinical_id":
            m_pref = re.match(r"^[A-Za-z]+[_-]?(?=\d)", val)
            known_clinical_prefixes = ("SAMPLE", "SUBJ", "CASE", "PAT", "MRN")
            val_upper = val.upper()
            prefix = ""
            for p in known_clinical_prefixes:
                if val_upper.startswith(p):
                    prefix = p
                    break
            if not prefix:
                prefix = m_pref.group(0).upper() if m_pref else ""
            redacted = f"{prefix}****...****"
        elif category == "personal_path":
            low = val.lower()
            if low.startswith("/home/"):
                redacted = "/home/<REDACTED>/..."
            elif low.startswith("/users/"):
                redacted = "/Users/<REDACTED>/..."
            elif low.startswith("/spaces/"):
                redacted = "/spaces/<REDACTED>/..."
            elif "\\users\\" in low:
                redacted = f"{val[0].upper()}:\\Users\\<REDACTED>\\..."
            elif "/users/" in low:
                redacted = f"{val[0].upper()}:/Users/<REDACTED>/..."
            elif val.startswith("\\\\"):
                redacted = "\\\\<REDACTED_HOST>\\<REDACTED_SHARE>\\..."
            else:
                redacted = "<REDACTED_PATH>"
        elif category == "secret_key":
            if "PRIVATE KEY" in val.upper():
                redacted = "-----BEGIN [REDACTED] PRIVATE KEY-----"
            elif cls._PEM_RAW_BODY_RE.fullmatch(val.strip()):
                redacted = "[REDACTED PRIVATE KEY MATERIAL]"
            else:
                known_prefixes = (
                    "github_pat_", "ghp_", "gho_", "ghu_", "ghs_", "ghr_",
                    "AKIA", "AIza", "sk-proj-", "sk-live-", "sk-test-", "sk-",
                    "xoxb-", "xoxa-", "xoxp-", "xoxr-", "xoxs-",
                )
                prefix = ""
                for p in known_prefixes:
                    if val.startswith(p):
                        prefix = p
                        break
                redacted = f"{prefix}****...****" if prefix else "****...****"
        elif category == "personal_email":
            parts = val.split("@", 1)
            local = parts[0]
            first = local[:1] if local else "*"
            redacted = f"{first}***@***.***"
        elif category == "personal_phone":
            digits = re.sub(r"\D", "", val)
            tail = digits[-2:] if len(digits) >= 2 else "**"
            redacted = f"***-***-**{tail}"
        else:
            redacted = "****...****"

        # Hard security invariant: raw matched string MUST NEVER appear inside redacted output
        if val in redacted or (len(val) >= 6 and val[2:-1] in redacted):
            return "****REDACTED****"
        return redacted

    @classmethod
    def _is_valid_credit_card(cls, raw: str) -> bool:
        digits = re.sub(r"\D", "", raw or "")
        if not (13 <= len(digits) <= 19):
            return False
        if len(set(digits)) == 1:
            return False
        return cls.is_valid_luhn(digits)

    @classmethod
    def _find_seed_phrase_matches(cls, line: str) -> List[str]:
        """Detect 12/15/18/21/24-word BIP-39 cryptographic recovery seed phrases in O(N) time."""
        matches: List[str] = []
        has_seed_context: Optional[bool] = None
        bip_words = cls._BIP39_CORE_WORDS
        tok_findall = cls._LOWER_WORD_TOK_RE.findall
        for m in cls._LOWER_WORD_SEQ_RE.finditer(line):
            phrase = m.group(0)
            words = tok_findall(phrase)
            n_words = len(words)
            if n_words not in (12, 15, 18, 21, 24):
                continue
            bip_hits = sum(1 for w in words if w in bip_words)
            if bip_hits == n_words:
                matches.append(phrase)
            elif (bip_hits / n_words) >= 0.8:
                if has_seed_context is None:
                    has_seed_context = bool(cls._SEED_CONTEXT_RE.search(line))
                if has_seed_context:
                    matches.append(phrase)
        return matches

    @staticmethod
    def scan_phishing_and_scam_links(text: str) -> List[Dict[str, Any]]:
        """Delegate to `security.scan_phishing_and_scam_links` for deceptive/phishing URL detection."""
        return scan_phishing_and_scam_links(text)

    def scan_text(self, text: str, source: str = "", *, include_phishing: bool = False) -> Dict[str, Any]:
        """Strictly read-only scan of `text` returning redacted findings and CLEAN/WARN/BLOCKED status."""
        findings: List[Dict[str, Any]] = []
        src_label = str(source or "")
        if not text:
            return {
                "status": "CLEAN",
                "finding_count": 0,
                "blocked_count": 0,
                "warn_count": 0,
                "files_scanned": 1,
                "skipped_files": [],
                "findings": findings,
            }

        lines = text.splitlines()
        in_pem_block = False
        pem_body_flagged = False

        for line_no, line in enumerate(lines, start=1):
            stripped = line.strip()

            # Track multi-line PEM private key blocks so raw base64 bodies are never missed
            if in_pem_block:
                if self._PEM_END_RE.search(line):
                    in_pem_block = False
                    pem_body_flagged = False
                    continue
                if stripped and re.fullmatch(r"[A-Za-z0-9+/=]{16,}", stripped):
                    if not pem_body_flagged:
                        pem_body_flagged = True
                        findings.append({
                            "category": "secret_key",
                            "severity": "BLOCKED",
                            "source": src_label,
                            "line": line_no,
                            "redacted_match": "[REDACTED PRIVATE KEY BODY]",
                            "message": "Private key base64 body material detected inside PEM block; remove full block before export.",
                        })
                    continue
                # Non-base64 prose line ends an unterminated PEM header preview safely
                in_pem_block = False
                pem_body_flagged = False

            sa_id_spans: List[Tuple[int, int]] = []
            has_digit = bool(self._HAS_DIGIT_RE.search(line))
            # 1. South African 13-digit Luhn-valid ID numbers (raw or space/hyphen formatted)
            if has_digit:
                for m in self._SA_ID_RE.finditer(line):
                    cand_raw = m.group(1)
                    cand_digits = re.sub(r"\D", "", cand_raw)
                    if self.is_valid_sa_id(cand_digits):
                        sa_id_spans.append((m.start(), m.end()))
                        findings.append({
                            "category": "sa_id_number",
                            "severity": "BLOCKED",
                            "source": src_label,
                            "line": line_no,
                            "redacted_match": self.redact_match(cand_digits, "sa_id_number"),
                            "message": "Potential South African 13-digit national ID number (valid YYMMDD + Luhn).",
                        })

                # 1b. Luhn-valid payment / credit card numbers
                for m in self._CREDIT_CARD_RE.finditer(line):
                    span = (m.start(), m.end())
                    if any(s <= span[0] and span[1] <= e for s, e in sa_id_spans):
                        continue
                    cc_raw = m.group(0)
                    if self._is_valid_credit_card(cc_raw):
                        findings.append({
                            "category": "credit_card",
                            "severity": "BLOCKED",
                            "source": src_label,
                            "line": line_no,
                            "redacted_match": self.redact_match(cc_raw, "credit_card"),
                            "message": "Luhn-valid payment/credit card number detected; remove before export.",
                        })

            # 1c. Cryptocurrency BIP-39 seed phrases (12/15/18/21/24 words)
            for phrase in self._find_seed_phrase_matches(line):
                findings.append({
                    "category": "crypto_seed_phrase",
                    "severity": "BLOCKED",
                    "source": src_label,
                    "line": line_no,
                    "redacted_match": self.redact_match(phrase, "crypto_seed_phrase"),
                    "message": "Potential cryptocurrency mnemonic seed phrase detected; remove immediately.",
                })

            # 2. Clinical/research sample & participant IDs (case-insensitive)
            if has_digit:
                for m in self._CLINICAL_ID_RE.finditer(line):
                    tok = m.group(1)
                    findings.append({
                        "category": "clinical_id",
                        "severity": "BLOCKED",
                        "source": src_label,
                        "line": line_no,
                        "redacted_match": self.redact_match(tok, "clinical_id"),
                        "message": "Clinical/research participant or sample identifier detected; pseudonymise before export.",
                    })

            # 3. Personal filesystem paths (case-insensitive POSIX, Windows, UNC)
            if "/" in line or "\\" in line:
                for m in self._PERSONAL_PATH_RE.finditer(line):
                    path_tok = m.group(0)
                    findings.append({
                        "category": "personal_path",
                        "severity": "BLOCKED",
                        "source": src_label,
                        "line": line_no,
                        "redacted_match": self.redact_match(path_tok, "personal_path"),
                        "message": "Personal local filesystem path detected; replace with relative or placeholder path.",
                    })

            # 4. Leaked secrets / API keys / private key blocks & bodies
            seen_secret_spans: List[Tuple[int, int]] = []
            for subcat, pat, msg in self._SECRET_PATTERNS:
                for m in pat.finditer(line):
                    span = (m.start(), m.end())
                    if any(s <= span[0] and span[1] <= e for s, e in seen_secret_spans):
                        continue
                    seen_secret_spans.append(span)
                    secret_tok = m.group(0)
                    if subcat == "private_key_block":
                        in_pem_block = True
                        pem_body_flagged = False
                    findings.append({
                        "category": "secret_key",
                        "severity": "BLOCKED",
                        "source": src_label,
                        "line": line_no,
                        "redacted_match": self.redact_match(secret_tok, "secret_key"),
                        "message": msg,
                    })

            # 5a. Unredacted personal emails (WARN) — short-circuit when '@' is absent
            if "@" in line:
                for m in self._EMAIL_RE.finditer(line):
                    email_tok = m.group(0)
                    findings.append({
                        "category": "personal_email",
                        "severity": "WARN",
                        "source": src_label,
                        "line": line_no,
                        "redacted_match": self.redact_match(email_tok, "personal_email"),
                        "message": "Unredacted email address detected; confirm publication/consent before export.",
                    })

            # 5b. Unredacted personal phone patterns (WARN)
            if has_digit:
                for m in self._PHONE_RE.finditer(line):
                    phone_tok = m.group(0)
                    findings.append({
                        "category": "personal_phone",
                        "severity": "WARN",
                        "source": src_label,
                        "line": line_no,
                        "redacted_match": self.redact_match(phone_tok, "personal_phone"),
                        "message": "Potential unredacted telephone number detected; confirm redaction before export.",
                    })

        if include_phishing:
            for ph in scan_phishing_and_scam_links(text):
                findings.append({
                    "category": f"phishing_{ph['category']}",
                    "severity": "BLOCKED" if ph["severity"] in ("CRITICAL", "HIGH") else "WARN",
                    "source": src_label,
                    "line": ph["line"],
                    "redacted_match": "[REDACTED SUSPICIOUS LINK]",
                    "message": ph["reason"],
                })

        return self._summarize_findings(findings, files_scanned=1)

    @staticmethod
    def _decode_text_bytes_safely(raw_bytes: bytes) -> Optional[str]:
        """
        Decode UTF-8, UTF-16LE/BE (BOM or BOM-less), or UTF-32 text bytes safely.
        Returns `None` for genuinely binary payloads so UTF-16LE files NEVER bypass privacy scans.
        """
        if not raw_bytes:
            return ""
        head = raw_bytes[:4096]
        # 1. Explicit BOM checks (UTF-32 before UTF-16LE because UTF-32LE starts with \xff\xfe\x00\x00)
        if head.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
            try:
                return raw_bytes.decode("utf-32", errors="ignore")
            except UnicodeError:
                return None
        if head.startswith((b"\xff\xfe", b"\xfe\xff")):
            try:
                return raw_bytes.decode("utf-16", errors="ignore")
            except UnicodeError:
                return None
        if head.startswith(b"\xef\xbb\xbf"):
            if b"\x00" in head:
                return None
            return raw_bytes.decode("utf-8-sig", errors="ignore")

        # 2. BOM-less UTF-16LE / UTF-16BE heuristic (alternating NUL bytes with printable ASCII)
        if b"\x00" in head:
            sample = head[: min(len(head), 512)]
            if len(sample) >= 8 and (len(sample) % 2 == 0 or len(sample) > 8):
                even_bytes = sample[0::2]
                odd_bytes = sample[1::2]
                even_nuls = even_bytes.count(0) / max(1, len(even_bytes))
                odd_nuls = odd_bytes.count(0) / max(1, len(odd_bytes))
                even_print = sum(1 for b in even_bytes if b in (9, 10, 13) or 32 <= b <= 126) / max(1, len(even_bytes))
                odd_print = sum(1 for b in odd_bytes if b in (9, 10, 13) or 32 <= b <= 126) / max(1, len(odd_bytes))
                if odd_nuls >= 0.6 and even_print >= 0.7:
                    return raw_bytes.decode("utf-16-le", errors="ignore")
                if even_nuls >= 0.6 and odd_print >= 0.7:
                    return raw_bytes.decode("utf-16-be", errors="ignore")
            return None

        return raw_bytes.decode("utf-8", errors="ignore")

    def scan_file(
        self,
        file_path: str,
        *,
        source: Optional[str] = None,
        max_file_bytes: int = 5 * 1024 * 1024,
        include_phishing: bool = False,
    ) -> Dict[str, Any]:
        """Read-only scan of a UTF-8 or UTF-16/UTF-32 text file (logs skipped binary/oversized files)."""
        real_path = os.path.realpath(file_path)
        src_label = source if source is not None else os.path.basename(real_path)
        if not os.path.isfile(real_path):
            return self._summarize_findings([], files_scanned=0)

        ext = os.path.splitext(real_path)[1].lower()
        if ext in self._BINARY_EXTS:
            return self._summarize_findings([], files_scanned=0, skipped_files=[src_label])

        try:
            if os.path.getsize(real_path) > max_file_bytes:
                return self._summarize_findings([], files_scanned=0, skipped_files=[src_label])
            with open(real_path, "rb") as fh:
                raw_bytes = fh.read()
            raw_text = self._decode_text_bytes_safely(raw_bytes)
            if raw_text is None:
                return self._summarize_findings([], files_scanned=0, skipped_files=[src_label])
        except OSError as exc:
            log_suppressed(_logger, f"Could not read {src_label!r} during privacy scan", exc)
            return self._summarize_findings([], files_scanned=0, skipped_files=[src_label])

        return self.scan_text(raw_text, source=src_label, include_phishing=include_phishing)

    def scan_project(
        self,
        project_dir: str,
        *,
        max_file_bytes: int = 5 * 1024 * 1024,
        extra_skip_dirs: Optional[Iterable[str]] = None,
        include_phishing: bool = False,
    ) -> Dict[str, Any]:
        """Strictly read-only recursive scan of a project directory using relative paths only."""
        real_root = os.path.realpath(project_dir)
        if not os.path.isdir(real_root):
            raise FileNotFoundError(f"Project directory not found: {project_dir}")

        skip_dirs = set(self._SKIP_DIRS)
        if extra_skip_dirs:
            skip_dirs.update(str(d) for d in extra_skip_dirs)

        all_findings: List[Dict[str, Any]] = []
        skipped_files: List[str] = []
        files_scanned = 0

        for root, dirs, files in os.walk(real_root, followlinks=False):
            dirs[:] = sorted(
                d for d in dirs
                if d not in skip_dirs and not os.path.islink(os.path.join(root, d))
            )
            for fname in sorted(files):
                full_path = os.path.join(root, fname)
                if os.path.islink(full_path):
                    continue
                rel_path = os.path.relpath(full_path, real_root).replace("\\", "/")
                res = self.scan_file(
                    full_path,
                    source=rel_path,
                    max_file_bytes=max_file_bytes,
                    include_phishing=include_phishing,
                )
                files_scanned += res["files_scanned"]
                all_findings.extend(res["findings"])
                skipped_files.extend(res.get("skipped_files", []))

        return self._summarize_findings(
            all_findings,
            files_scanned=files_scanned,
            skipped_files=skipped_files,
        )

    @staticmethod
    def _summarize_findings(
        findings: List[Dict[str, Any]],
        *,
        files_scanned: int,
        skipped_files: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        blocked = sum(1 for f in findings if f.get("severity") == "BLOCKED")
        warn = sum(1 for f in findings if f.get("severity") == "WARN")
        if blocked > 0:
            status = "BLOCKED"
        elif warn > 0:
            status = "WARN"
        else:
            status = "CLEAN"
        return {
            "status": status,
            "finding_count": len(findings),
            "blocked_count": blocked,
            "warn_count": warn,
            "files_scanned": files_scanned,
            "skipped_files": list(skipped_files or []),
            "findings": findings,
        }

    @staticmethod
    def format_report(report: Dict[str, Any]) -> str:
        """Render a concise human-readable redacted privacy pre-flight report."""
        status = report.get("status", "CLEAN")
        total = int(report.get("finding_count", 0))
        blocked = int(report.get("blocked_count", 0))
        warn = int(report.get("warn_count", 0))
        scanned = int(report.get("files_scanned", 0))
        lines = [
            f"Privacy & Secret Pre-Flight Status: {status}",
            f"Files scanned: {scanned} | Total findings: {total} (BLOCKED: {blocked}, WARN: {warn})",
        ]
        for idx, item in enumerate(report.get("findings", [])[:50], start=1):
            src = item.get("source") or "<active document>"
            lines.append(
                f"  {idx}. [{item.get('severity')}] {item.get('category')} @ {src}:{item.get('line')} "
                f"({item.get('redacted_match')}) — {item.get('message')}"
            )
        if total > 50:
            lines.append(f"  ... and {total - 50} additional redacted findings.")
        return "\n".join(lines)


__all__ = [
    "VaultError",
    "HKDF_SHA256_HASH_LEN",
    "HKDF_SHA256_MAX_LEN",
    "hkdf_extract",
    "hkdf_expand",
    "hkdf_sha256",
    "derive_domain_subkeys",
    "ProjectVault",
    "ProjectPasswordGate",
    "PrivacyPreflightScanner",
    "scan_phishing_and_scam_links",
]
