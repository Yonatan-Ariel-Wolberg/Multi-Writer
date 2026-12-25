"""
Multi-Writer — KeystoneLock Vault v2 AEAD Engine (`MWVAULT2`) & v1 Compatibility
==============================================================================
Module:       multi_writer.security.vault_v2
Layer:        Security — KeystoneLock Vault v2 AEAD & Legacy v1/MWV1/MWFB Reader
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`datetime`, `hashlib`, `hmac`, `io`, `json`, `os`,
              `secrets`, `struct`, `zipfile`); `multi_writer.core.{logging_utils,
              recovery,security,vault_privacy}`; `multi_writer.security.chacha20_poly1305`;
              optional OpenSSL-backed `cryptography` for AES-256-GCM / Scrypt

Purpose:
    Upgrades Multi-Writer's offline authenticated project/file vault to Vault v2
    (`MWVAULT2`) while maintaining 100% lossless read/decrypt compatibility with
    every existing Vault v1 (`MWVAULT1`), legacy `MWV1`/`MWFB`, and
    `ProjectPasswordGate` archive:
      - OpenSSL-backed `cryptography` `AES-256-GCM` AEAD when installed.
      - Pure-Python stdlib IETF **RFC 8439 ChaCha20-Poly1305 AEAD** (always
        available with zero third-party packages; bit-identical to OpenSSL
        RFC 8439 ChaCha20-Poly1305).
      - Password-based key derivation via **OWASP 600,000-iteration
        PBKDF2-HMAC-SHA256** (default; configurable within safe floor for fast
        unit tests) OR memory-hard **Scrypt** (`N=32768, r=8, p=1` default),
        followed by RFC 5869 **HKDF-SHA256** domain separation binding key
        material to `(version, cipher_id, kdf_id)`.
      - Fresh CSPRNG 16-byte salt and 12-byte nonce per encryption exclusively
        via `secrets.token_bytes()`.
      - Full 48-byte header + optional length-prefixed caller AAD authenticated
        in every AEAD tag with constant-time verification before decryption.

Security & Rootless Invariants:
    - 100% offline, zero telemetry, zero silent exceptions, atomic `0o600` I/O,
      Zip-Slip / Zip-Bomb ceilings, and fail-closed 1-bit tamper rejection across
      header, KDF parameters, salt, nonce, external AAD, ciphertext, and tag.

Key Exports:
    - `VaultV2`, `CipherGateV2` (alias), `VAULT_V2_MAGIC`, `VAULT_V2_HEADER_SIZE`
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import io
import json
import os
import secrets
import struct
import zipfile
from typing import Any, Dict, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write_bytes
from ..core.security import PathSecurity, SecurityError, VaultEncryption
from ..core.vault_privacy import (
    ProjectPasswordGate,
    ProjectVault,
    VaultError,
    hkdf_sha256,
)
from .chacha20_poly1305 import (
    ChaCha20Poly1305,
    ChaCha20Poly1305Error,
    TAG_SIZE as CHACHA_TAG_SIZE,
)

_logger = get_logger("security.vault_v2")

VAULT_V2_MAGIC: bytes = b"MWVAULT2"
VAULT_V2_VERSION: int = 2

# 48-byte big-endian header:
#   magic (8s) | version (B) | cipher_id (B) | kdf_id (B) | flags (B) |
#   kdf_cost (I) | kdf_r (H) | kdf_p (B) | reserved (B) | salt (16s) | nonce (12s)
VAULT_V2_HEADER_STRUCT = struct.Struct(">8sBBBBIHBB16s12s")
VAULT_V2_HEADER_SIZE: int = VAULT_V2_HEADER_STRUCT.size  # 48 bytes


class VaultV2:
    """
    KeystoneLock Vault v2 (`MWVAULT2`) AEAD Engine with 100% v1/MWV1/MWFB Backward Compatibility.

    Binary Header Layout (48 bytes, network big-endian `>8sBBBBIHBB16s12s`):
      - Bytes  0..7  : Magic `b"MWVAULT2"`
      - Byte   8     : Format version (`2`)
      - Byte   9     : Cipher ID (`1` = AES-256-GCM, `2` = RFC 8439 ChaCha20-Poly1305)
      - Byte  10     : KDF ID (`1` = PBKDF2-HMAC-SHA256, `2` = Scrypt)
      - Byte  11     : Flags (`0x00`; non-zero rejected fail-closed)
      - Bytes 12..15 : KDF cost (`uint32`: PBKDF2 iterations or Scrypt N work factor)
      - Bytes 16..17 : KDF `r` (`uint16`: Scrypt block size `r`, `0` for PBKDF2)
      - Byte  18     : KDF `p` (`uint8`: Scrypt parallelization `p`, `0` for PBKDF2)
      - Byte  19     : Reserved (`0x00`; non-zero rejected fail-closed)
      - Bytes 20..35 : 16-byte cryptographic random salt (`secrets.token_bytes(16)`)
      - Bytes 36..47 : 12-byte cryptographic random nonce (`secrets.token_bytes(12)`)

    Associated Authenticated Data (AAD):
      `header_48B || uint32_be(len(associated_data)) || associated_data`

    Payload Layout (both AEAD suites):
      `ciphertext || 16-byte authentication tag` (GCM tag or Poly1305 tag).
    """

    MAGIC: bytes = VAULT_V2_MAGIC
    VERSION: int = VAULT_V2_VERSION
    HEADER_STRUCT: struct.Struct = VAULT_V2_HEADER_STRUCT
    HEADER_SIZE: int = VAULT_V2_HEADER_SIZE

    CIPHER_AES_256_GCM: int = 1
    CIPHER_CHACHA20_POLY1305: int = 2

    KDF_PBKDF2_SHA256: int = 1
    KDF_SCRYPT: int = 2

    SALT_LEN: int = 16
    NONCE_LEN: int = 12
    AEAD_TAG_LEN: int = 16

    # OWASP 2023+ PBKDF2-HMAC-SHA256 default & validation envelope
    PBKDF2_ITERATIONS: int = 600_000
    MIN_PBKDF2_ITERATIONS: int = 10_000
    MAX_PBKDF2_ITERATIONS: int = 5_000_000

    # Memory-hard Scrypt defaults (N=2^15 = 32768, r=8, p=1 -> ~32 MiB) & validation envelope
    SCRYPT_DEFAULT_N: int = 32_768
    SCRYPT_DEFAULT_R: int = 8
    SCRYPT_DEFAULT_P: int = 1
    SCRYPT_MIN_N: int = 1_024
    SCRYPT_MAX_N: int = 1_048_576  # 2^20 ceiling to prevent DoS OOM on malicious headers
    SCRYPT_MAX_MEM_BYTES: int = 256 * 1024 * 1024  # 256 MiB cap

    _CIPHER_NAMES: Dict[int, str] = {
        CIPHER_AES_256_GCM: "aes-256-gcm",
        CIPHER_CHACHA20_POLY1305: "chacha20-poly1305",
    }
    _KDF_NAMES: Dict[int, str] = {
        KDF_PBKDF2_SHA256: "pbkdf2-hmac-sha256",
        KDF_SCRYPT: "scrypt",
    }

    @classmethod
    def is_cryptography_available(cls) -> bool:
        """Return True when OpenSSL-backed `cryptography` AES-256-GCM is installed."""
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
            return True
        except ImportError:
            return False

    @classmethod
    def is_scrypt_available(cls) -> bool:
        """Return True when OpenSSL-backed Scrypt is available via `cryptography` or `hashlib.scrypt`."""
        try:
            from cryptography.hazmat.primitives.kdf.scrypt import Scrypt  # noqa: F401
            return True
        except ImportError:
            return hasattr(hashlib, "scrypt")

    @classmethod
    def _validate_passphrase(cls, passphrase: str) -> bytes:
        if not isinstance(passphrase, str) or not passphrase:
            raise VaultError("Vault passphrase must be a non-empty string.")
        return passphrase.encode("utf-8")

    @staticmethod
    def _validate_bytes(value: Any, label: str) -> bytes:
        if not isinstance(value, (bytes, bytearray, memoryview)):
            raise VaultError(f"{label} must be bytes-like.")
        return bytes(value)

    @classmethod
    def _validate_scrypt_params(cls, n: int, r: int, p: int) -> Tuple[int, int, int]:
        for name, val in (("n", n), ("r", r), ("p", p)):
            if isinstance(val, bool) or not isinstance(val, int):
                raise VaultError(f"Scrypt parameter {name} must be an integer.")
        if n < cls.SCRYPT_MIN_N or n > cls.SCRYPT_MAX_N or (n & (n - 1)) != 0:
            raise VaultError(
                f"Invalid Scrypt N={n}; must be a power of 2 in {cls.SCRYPT_MIN_N}..{cls.SCRYPT_MAX_N}."
            )
        if not (1 <= r <= 32):
            raise VaultError(f"Invalid Scrypt r={r}; expected 1..32.")
        if not (1 <= p <= 16):
            raise VaultError(f"Invalid Scrypt p={p}; expected 1..16.")
        est_mem = 128 * r * n
        if est_mem > cls.SCRYPT_MAX_MEM_BYTES:
            raise VaultError(
                f"Scrypt memory requirement ({est_mem} bytes) exceeds safe cap ({cls.SCRYPT_MAX_MEM_BYTES} bytes)."
            )
        return n, r, p

    @classmethod
    def _derive_aead_key(
        cls,
        passphrase_bytes: bytes,
        salt: bytes,
        *,
        cipher_id: int,
        kdf_id: int,
        kdf_cost: int,
        kdf_r: int = 0,
        kdf_p: int = 0,
    ) -> bytes:
        """
        Derive a 32-byte domain-separated AEAD key via PBKDF2-HMAC-SHA256 or Scrypt,
        followed by RFC 5869 HKDF-SHA256 bound to `(version, cipher_id, kdf_id)`.
        """
        if kdf_id == cls.KDF_PBKDF2_SHA256:
            if kdf_r != 0 or kdf_p != 0:
                raise VaultError("Malformed PBKDF2 vault header: non-zero Scrypt parameters.")
            if not (cls.MIN_PBKDF2_ITERATIONS <= kdf_cost <= cls.MAX_PBKDF2_ITERATIONS):
                raise VaultError(
                    f"Invalid PBKDF2 iteration count {kdf_cost}; expected "
                    f"{cls.MIN_PBKDF2_ITERATIONS}..{cls.MAX_PBKDF2_ITERATIONS}."
                )
            master_key = hashlib.pbkdf2_hmac("sha256", passphrase_bytes, salt, int(kdf_cost), dklen=32)
        elif kdf_id == cls.KDF_SCRYPT:
            n_val, r_val, p_val = cls._validate_scrypt_params(int(kdf_cost), int(kdf_r), int(kdf_p))
            master_key = cls._run_scrypt(passphrase_bytes, salt, n_val, r_val, p_val)
        else:
            raise VaultError(f"Unsupported Vault v2 KDF identifier: {kdf_id}.")

        # RFC 5869 HKDF-SHA256 domain separation binds the AEAD key to version, cipher, and KDF.
        domain_info = b"MWVAULT2-AEAD-KEY-v2|" + bytes([cls.VERSION, cipher_id, kdf_id])
        return hkdf_sha256(master_key, 32, salt=salt, info=domain_info)

    @classmethod
    def _run_scrypt(cls, passphrase_bytes: bytes, salt: bytes, n: int, r: int, p: int) -> bytes:
        try:
            from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

            return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(passphrase_bytes)
        except ImportError:
            if not hasattr(hashlib, "scrypt"):
                raise VaultError(
                    "Scrypt KDF is unavailable in this Python build; install 'cryptography' or use PBKDF2."
                )
            maxmem = max(64 * 1024 * 1024, 128 * r * n + 4 * 1024 * 1024)
            return hashlib.scrypt(passphrase_bytes, salt=salt, n=n, r=r, p=p, maxmem=maxmem, dklen=32)

    @staticmethod
    def _compose_aead_aad(header: bytes, associated_data: bytes) -> bytes:
        """Unambiguously bind the 48-byte binary header and optional caller AAD via length prefix."""
        return header + struct.pack(">I", len(associated_data)) + associated_data

    @classmethod
    def _resolve_cipher_id(cls, cipher: str) -> int:
        norm = str(cipher or "auto").strip().lower()
        if norm == "auto":
            return cls.CIPHER_AES_256_GCM if cls.is_cryptography_available() else cls.CIPHER_CHACHA20_POLY1305
        if norm in ("aes-256-gcm", "aesgcm", "aes_256_gcm", "gcm"):
            if not cls.is_cryptography_available():
                raise VaultError(
                    "Cipher 'aes-256-gcm' requires the 'cryptography' package; "
                    "use cipher='chacha20-poly1305' or cipher='auto' for pure-stdlib RFC 8439 AEAD."
                )
            return cls.CIPHER_AES_256_GCM
        if norm in ("chacha20-poly1305", "chacha20_poly1305", "chacha20", "rfc8439"):
            return cls.CIPHER_CHACHA20_POLY1305
        raise VaultError(f"Unsupported Vault v2 cipher: {cipher!r} (expected 'auto', 'aes-256-gcm', or 'chacha20-poly1305').")

    @classmethod
    def _resolve_kdf(
        cls,
        kdf: str,
        iterations: int,
        scrypt_n: int,
        scrypt_r: int,
        scrypt_p: int,
    ) -> Tuple[int, int, int, int]:
        norm = str(kdf or "pbkdf2").strip().lower()
        if norm in ("pbkdf2", "pbkdf2-hmac-sha256", "pbkdf2_hmac_sha256"):
            iters = int(iterations)
            if not (cls.MIN_PBKDF2_ITERATIONS <= iters <= cls.MAX_PBKDF2_ITERATIONS):
                raise VaultError(
                    f"Invalid PBKDF2 iteration count {iters}; expected "
                    f"{cls.MIN_PBKDF2_ITERATIONS}..{cls.MAX_PBKDF2_ITERATIONS}."
                )
            return cls.KDF_PBKDF2_SHA256, iters, 0, 0
        if norm == "scrypt":
            if not cls.is_scrypt_available():
                raise VaultError("Scrypt KDF is unavailable in this Python environment.")
            n_val, r_val, p_val = cls._validate_scrypt_params(int(scrypt_n), int(scrypt_r), int(scrypt_p))
            return cls.KDF_SCRYPT, n_val, r_val, p_val
        raise VaultError(f"Unsupported Vault v2 KDF: {kdf!r} (expected 'pbkdf2' or 'scrypt').")

    @classmethod
    def inspect_header(cls, blob: bytes) -> Dict[str, Any]:
        """
        Inspect a `.mwvault` binary header read-only without decrypting.

        Supports Vault v2 (`MWVAULT2`) AND preserves full backward-compatible
        header inspection for Vault v1 (`MWVAULT1`) and legacy `MWV1`/`MWFB`.
        """
        raw = cls._validate_bytes(blob, "Vault data")
        if len(raw) >= 8 and raw[:8] == cls.MAGIC:
            if len(raw) < cls.HEADER_SIZE:
                raise VaultError("Corrupt Vault v2 payload: truncated 48-byte header.")
            magic, version, cipher_id, kdf_id, flags, kdf_cost, kdf_r, kdf_p, reserved, salt, nonce = (
                cls.HEADER_STRUCT.unpack_from(raw, 0)
            )
            if version != cls.VERSION:
                raise VaultError(f"Unsupported Vault v2 format version: {version}.")
            if cipher_id not in cls._CIPHER_NAMES:
                raise VaultError(f"Unsupported Vault v2 cipher identifier: {cipher_id}.")
            if kdf_id not in cls._KDF_NAMES:
                raise VaultError(f"Unsupported Vault v2 KDF identifier: {kdf_id}.")
            if flags != 0 or reserved != 0:
                raise VaultError(
                    f"Tampered or unsupported Vault v2 reserved header fields (flags={flags}, reserved={reserved})."
                )
            if kdf_id == cls.KDF_PBKDF2_SHA256:
                if kdf_r != 0 or kdf_p != 0:
                    raise VaultError("Malformed PBKDF2 Vault v2 header: non-zero r/p fields.")
                if not (cls.MIN_PBKDF2_ITERATIONS <= kdf_cost <= cls.MAX_PBKDF2_ITERATIONS):
                    raise VaultError(f"Tampered or unsupported Vault v2 PBKDF2 iterations: {kdf_cost}.")
            else:
                cls._validate_scrypt_params(kdf_cost, kdf_r, kdf_p)

            return {
                "magic": magic.decode("ascii"),
                "version": version,
                "cipher_id": cipher_id,
                "cipher_name": cls._CIPHER_NAMES[cipher_id],
                "kdf_id": kdf_id,
                "kdf_name": cls._KDF_NAMES[kdf_id],
                "kdf_cost": kdf_cost,
                "iterations": kdf_cost if kdf_id == cls.KDF_PBKDF2_SHA256 else None,
                "scrypt_n": kdf_cost if kdf_id == cls.KDF_SCRYPT else None,
                "scrypt_r": kdf_r if kdf_id == cls.KDF_SCRYPT else None,
                "scrypt_p": kdf_p if kdf_id == cls.KDF_SCRYPT else None,
                "salt_len": len(salt),
                "nonce_len": len(nonce),
                "header_len": cls.HEADER_SIZE,
                "payload_len": len(raw) - cls.HEADER_SIZE,
                "aead": True,
            }

        # Seamless backward-compatible inspection for Vault v1 (MWVAULT1) & legacy MWV1/MWFB
        return ProjectVault.inspect_header(raw)

    @classmethod
    def encrypt_bytes(
        cls,
        data: bytes,
        passphrase: str,
        *,
        cipher: str = "auto",
        kdf: str = "pbkdf2",
        iterations: int = PBKDF2_ITERATIONS,
        scrypt_n: int = SCRYPT_DEFAULT_N,
        scrypt_r: int = SCRYPT_DEFAULT_R,
        scrypt_p: int = SCRYPT_DEFAULT_P,
        associated_data: bytes = b"",
        prefer_openssl_chacha: bool = False,
    ) -> bytes:
        """
        Encrypt and authenticate raw bytes into an `MWVAULT2` AEAD payload.

        - `cipher="auto"` selects OpenSSL-backed `AES-256-GCM` when `cryptography`
          is installed, and pure-Python stdlib RFC 8439 `ChaCha20-Poly1305` AEAD
          when zero external cryptographic packages are present.
        - `kdf="pbkdf2"` uses OWASP 600,000-iteration PBKDF2-HMAC-SHA256 by default
          (configurable via `iterations` down to 10,000 for fast unit tests).
        - `kdf="scrypt"` uses memory-hard Scrypt (`N=32768, r=8, p=1` default).
        - Always draws fresh 16-byte salt and 12-byte nonce from `secrets.token_bytes`.
        """
        plaintext = cls._validate_bytes(data, "Plaintext payload")
        pw_bytes = cls._validate_passphrase(passphrase)
        ext_aad = b"" if associated_data is None else cls._validate_bytes(associated_data, "associated_data")

        cipher_id = cls._resolve_cipher_id(cipher)
        kdf_id, kdf_cost, kdf_r, kdf_p = cls._resolve_kdf(kdf, iterations, scrypt_n, scrypt_r, scrypt_p)

        salt = secrets.token_bytes(cls.SALT_LEN)
        nonce = secrets.token_bytes(cls.NONCE_LEN)
        header = cls.HEADER_STRUCT.pack(
            cls.MAGIC,
            cls.VERSION,
            cipher_id,
            kdf_id,
            0,  # flags
            kdf_cost,
            kdf_r,
            kdf_p,
            0,  # reserved
            salt,
            nonce,
        )
        aead_key = cls._derive_aead_key(
            pw_bytes,
            salt,
            cipher_id=cipher_id,
            kdf_id=kdf_id,
            kdf_cost=kdf_cost,
            kdf_r=kdf_r,
            kdf_p=kdf_p,
        )
        full_aad = cls._compose_aead_aad(header, ext_aad)

        if cipher_id == cls.CIPHER_AES_256_GCM:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            ct_and_tag = AESGCM(aead_key).encrypt(nonce, plaintext, full_aad)
            return header + ct_and_tag

        # RFC 8439 ChaCha20-Poly1305 AEAD (pure-stdlib by default; optional OpenSSL acceleration)
        if prefer_openssl_chacha and cls.is_cryptography_available():
            from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305 as OpenSSLChaCha

            ct_and_tag = OpenSSLChaCha(aead_key).encrypt(nonce, plaintext, full_aad)
            return header + ct_and_tag

        ct_and_tag = ChaCha20Poly1305(aead_key).encrypt(nonce, plaintext, full_aad)
        return header + ct_and_tag

    @classmethod
    def decrypt_bytes(
        cls,
        blob: bytes,
        passphrase: str,
        *,
        associated_data: bytes = b"",
    ) -> bytes:
        """
        Verify authentication and decrypt an `MWVAULT2` AEAD payload, OR seamlessly
        decrypt legacy Vault v1 (`MWVAULT1`), `MWV1`, and `MWFB` payloads.

        Fails closed with `VaultError` on wrong passphrase, bad header, AAD mismatch,
        truncation, or any single-bit tamper in any region.
        """
        pw_bytes = cls._validate_passphrase(passphrase)
        raw = cls._validate_bytes(blob, "Encrypted vault payload")
        ext_aad = b"" if associated_data is None else cls._validate_bytes(associated_data, "associated_data")

        # 100% backward-compatible decryption of Vault v1 (MWVAULT1) & legacy MWV1/MWFB
        if (len(raw) >= 8 and raw[:8] == ProjectVault.MAGIC) or (len(raw) >= 32 and raw[:4] in (b"MWV1", b"MWFB")):
            if ext_aad:
                raise VaultError(
                    "Legacy Vault v1/MWV1/MWFB archives do not bind external associated_data; "
                    "re-encrypt as Vault v2 (MWVAULT2) to authenticate external AAD."
                )
            return ProjectVault.decrypt_bytes(raw, passphrase)

        if len(raw) < cls.HEADER_SIZE + cls.AEAD_TAG_LEN:
            raise VaultError("Corrupt Vault v2 payload: truncated header or missing AEAD tag.")

        magic, version, cipher_id, kdf_id, flags, kdf_cost, kdf_r, kdf_p, reserved, salt, nonce = (
            cls.HEADER_STRUCT.unpack_from(raw, 0)
        )
        if magic != cls.MAGIC:
            raise VaultError("Unrecognized vault header magic (expected MWVAULT2, MWVAULT1, MWV1, or MWFB).")
        if version != cls.VERSION:
            raise VaultError(f"Unsupported Vault v2 format version: {version}.")
        if cipher_id not in cls._CIPHER_NAMES:
            raise VaultError(f"Unsupported Vault v2 cipher identifier: {cipher_id}.")
        if kdf_id not in cls._KDF_NAMES:
            raise VaultError(f"Unsupported Vault v2 KDF identifier: {kdf_id}.")
        if flags != 0 or reserved != 0:
            raise VaultError("Vault v2 header tampered: non-zero reserved/flags byte.")

        header = raw[: cls.HEADER_SIZE]
        body = raw[cls.HEADER_SIZE :]
        if len(body) < cls.AEAD_TAG_LEN:
            raise VaultError("Corrupt Vault v2 payload: missing 16-byte authentication tag.")

        aead_key = cls._derive_aead_key(
            pw_bytes,
            salt,
            cipher_id=cipher_id,
            kdf_id=kdf_id,
            kdf_cost=kdf_cost,
            kdf_r=kdf_r,
            kdf_p=kdf_p,
        )
        full_aad = cls._compose_aead_aad(header, ext_aad)

        if cipher_id == cls.CIPHER_AES_256_GCM:
            if not cls.is_cryptography_available():
                raise VaultError(
                    "The 'cryptography' package is required to decrypt AES-256-GCM Vault v2 archives."
                )
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            try:
                return AESGCM(aead_key).decrypt(nonce, body, full_aad)
            except Exception as exc:
                log_suppressed(_logger, "Vault v2 AES-256-GCM authentication failed", exc)
                raise VaultError(
                    "Vault v2 authentication failed: wrong passphrase, AAD mismatch, or tampered data."
                ) from exc

        # Cipher 2: RFC 8439 ChaCha20-Poly1305 AEAD (constant-time hmac.compare_digest verify-before-decrypt)
        if len(body) < CHACHA_TAG_SIZE:
            raise VaultError("Corrupt Vault v2 payload: missing 16-byte Poly1305 authentication tag.")
        try:
            return ChaCha20Poly1305(aead_key).decrypt(nonce, body, full_aad)
        except ChaCha20Poly1305Error as exc:
            log_suppressed(_logger, "Vault v2 ChaCha20-Poly1305 authentication failed", exc)
            raise VaultError(
                "Vault v2 authentication failed: wrong passphrase, AAD mismatch, or tampered data."
            ) from exc

    @classmethod
    def encrypt_file(
        cls,
        input_path: str,
        output_vault_path: str,
        passphrase: str,
        *,
        cipher: str = "auto",
        kdf: str = "pbkdf2",
        iterations: int = PBKDF2_ITERATIONS,
        associated_data: bytes = b"",
    ) -> Dict[str, Any]:
        """Encrypt a single file into a portable Vault v2 (`.mwvault`) binary archive atomically (`0o600`)."""
        real_src = os.path.realpath(input_path)
        if not os.path.isfile(real_src):
            raise FileNotFoundError(f"Source file not found: {input_path}")

        with open(real_src, "rb") as fh:
            raw_bytes = fh.read()

        filename = PathSecurity.sanitize_filename(os.path.basename(real_src))
        sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
        meta = {
            "mode": "file",
            "vault_version": cls.VERSION,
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
            cipher=cipher,
            kdf=kdf,
            iterations=iterations,
            associated_data=associated_data,
        )
        atomic_write_bytes(output_vault_path, encrypted, mode=0o600)
        hdr = cls.inspect_header(encrypted)
        return {
            "ok": True,
            "mode": "file",
            "version": hdr["version"],
            "output_vault": os.path.abspath(output_vault_path),
            "filename": filename,
            "sha256": sha256_hex,
            "vault_bytes": len(encrypted),
            "cipher": hdr["cipher_name"],
            "kdf": hdr["kdf_name"],
            "kdf_cost": hdr["kdf_cost"],
        }

    @classmethod
    def decrypt_file(
        cls,
        vault_path: str,
        output_path: str,
        passphrase: str,
        *,
        associated_data: bytes = b"",
    ) -> Dict[str, Any]:
        """Decrypt a Vault v2 OR Vault v1/MWV1/MWFB single-file `.mwvault` archive atomically (`0o600`)."""
        with open(vault_path, "rb") as fh:
            enc_blob = fh.read()
        zip_bytes = cls.decrypt_bytes(enc_blob, passphrase, associated_data=associated_data)
        return ProjectVault._decrypt_file_from_zip_bytes(zip_bytes, output_path)

    @classmethod
    def encrypt_directory(
        cls,
        project_dir: str,
        output_vault_path: str,
        passphrase: str,
        *,
        cipher: str = "auto",
        kdf: str = "pbkdf2",
        iterations: int = PBKDF2_ITERATIONS,
        associated_data: bytes = b"",
    ) -> Dict[str, Any]:
        """Archive and encrypt a project directory (skipping symlinks) into Vault v2 `.mwvault` atomically (`0o600`)."""
        real_root = os.path.realpath(project_dir)
        if not os.path.isdir(real_root):
            raise FileNotFoundError(f"Project directory not found: {project_dir}")

        buf = io.BytesIO()
        file_count = 0
        total_raw_bytes = 0
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for root, dirs, files in os.walk(real_root, followlinks=False):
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
                "vault_version": cls.VERSION,
                "file_count": file_count,
                "total_raw_bytes": total_raw_bytes,
                "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            }
            zf.comment = json.dumps(meta, separators=(",", ":"), sort_keys=True).encode("utf-8")

        encrypted = cls.encrypt_bytes(
            buf.getvalue(),
            passphrase,
            cipher=cipher,
            kdf=kdf,
            iterations=iterations,
            associated_data=associated_data,
        )
        atomic_write_bytes(output_vault_path, encrypted, mode=0o600)
        hdr = cls.inspect_header(encrypted)
        return {
            "ok": True,
            "mode": "directory",
            "version": hdr["version"],
            "output_vault": os.path.abspath(output_vault_path),
            "file_count": file_count,
            "total_raw_bytes": total_raw_bytes,
            "vault_bytes": len(encrypted),
            "cipher": hdr["cipher_name"],
            "kdf": hdr["kdf_name"],
            "kdf_cost": hdr["kdf_cost"],
        }

    @classmethod
    def decrypt_directory(
        cls,
        vault_path: str,
        output_dir: str,
        passphrase: str,
        *,
        associated_data: bytes = b"",
        max_files: Optional[int] = None,
        max_file_bytes: Optional[int] = None,
        max_total_bytes: Optional[int] = None,
        max_compression_ratio: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Decrypt and safely unpack a Vault v2 OR Vault v1/MWV1/MWFB directory archive (`0o600`, Zip-Slip/Bomb guarded)."""
        with open(vault_path, "rb") as fh:
            enc_blob = fh.read()
        zip_bytes = cls.decrypt_bytes(enc_blob, passphrase, associated_data=associated_data)
        return ProjectVault._decrypt_directory_from_zip_bytes(
            zip_bytes,
            output_dir,
            max_files=max_files,
            max_file_bytes=max_file_bytes,
            max_total_bytes=max_total_bytes,
            max_compression_ratio=max_compression_ratio,
        )

    @classmethod
    def encrypt_path(
        cls,
        source_path: str,
        output_vault_path: str,
        passphrase: str,
        *,
        cipher: str = "auto",
        kdf: str = "pbkdf2",
        iterations: int = PBKDF2_ITERATIONS,
        associated_data: bytes = b"",
    ) -> Dict[str, Any]:
        """Auto-dispatch Vault v2 encryption for a single file or project directory."""
        if os.path.isdir(source_path):
            return cls.encrypt_directory(
                source_path,
                output_vault_path,
                passphrase,
                cipher=cipher,
                kdf=kdf,
                iterations=iterations,
                associated_data=associated_data,
            )
        return cls.encrypt_file(
            source_path,
            output_vault_path,
            passphrase,
            cipher=cipher,
            kdf=kdf,
            iterations=iterations,
            associated_data=associated_data,
        )

    @classmethod
    def decrypt_path(
        cls,
        vault_path: str,
        output_path: str,
        passphrase: str,
        *,
        associated_data: bytes = b"",
    ) -> Dict[str, Any]:
        """Auto-dispatch Vault v2 / v1 decryption based on embedded archive metadata."""
        with open(vault_path, "rb") as fh:
            enc_blob = fh.read()
        zip_bytes = cls.decrypt_bytes(enc_blob, passphrase, associated_data=associated_data)
        mode = "directory"
        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                if zf.comment:
                    meta = json.loads(zf.comment.decode("utf-8"))
                    if isinstance(meta, dict) and meta.get("mode") in ("file", "directory"):
                        mode = str(meta["mode"])
        except Exception as exc:
            log_suppressed(_logger, "Could not inspect Vault v2 archive mode; defaulting to directory", exc)

        if mode == "file":
            return ProjectVault._decrypt_file_from_zip_bytes(zip_bytes, output_path)
        return ProjectVault._decrypt_directory_from_zip_bytes(zip_bytes, output_path)

    encrypt_project = encrypt_directory
    decrypt_project = decrypt_directory
    lock_project = encrypt_directory
    unlock_project = decrypt_directory


CipherGateV2 = VaultV2

__all__ = [
    "VAULT_V2_MAGIC",
    "VAULT_V2_VERSION",
    "VAULT_V2_HEADER_STRUCT",
    "VAULT_V2_HEADER_SIZE",
    "VaultV2",
    "CipherGateV2",
    "ProjectVault",
    "ProjectPasswordGate",
    "VaultEncryption",
    "VaultError",
    "SecurityError",
]
