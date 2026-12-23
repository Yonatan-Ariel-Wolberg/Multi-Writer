"""
Multi-Writer — AES-256-GCM Project Vault & Pre-Export Privacy / PHI Gate
======================================================================
Module:       multi_writer.core.vault_privacy
Layer:        Core
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (hashlib, hmac, io, json, os, re, secrets, struct,
              zipfile, datetime); multi_writer.core.{logging_utils,recovery,security};
              optional `cryptography` for AES-256-GCM (automatic authenticated
              Encrypt-then-MAC SHA-256 CTR + HMAC-SHA256 fallback)

Purpose:
    Provides two 100% offline privacy & security engines for research, clinical,
    and literary manuscripts:
      1. `ProjectVault`: Portable `.mwvault` authenticated binary archive format
         (`MWVAULT1` header + version + cipher + iterations + salt + nonce +
         authenticated ciphertext) supporting single files and full project
         directories with PBKDF2-HMAC-SHA256 (600,000 iterations), AES-256-GCM
         (or Encrypt-then-MAC SHA-256 CTR + HMAC-SHA256 fallback), atomic
         writes (`atomic_write_bytes`), Zip-Slip / Zip-Bomb protection, and
         strict fail-closed rejection (`VaultError`, subclass of `ValueError`)
         on wrong passphrases or any 1-bit header/tag/ciphertext tamper.
      2. `PrivacyPreflightScanner`: Strictly read-only pre-export scanner that
         detects Luhn-valid South African 13-digit ID numbers (YYMMDD + Luhn),
         clinical/research participant & sample IDs (`PAT`, `SUBJ`, `MRN`,
         `SAMPLE`, `CASE`), personal filesystem paths (`/home/`, `/Users/`, `C:\\Users\\`,
         `/spaces/`), leaked secrets/API keys/private key blocks, and
         unredacted emails/phones — ALWAYS redacting every finding so raw
         secrets/IDs NEVER appear verbatim in logs or reports.

Key Invariants & Design Notes:
    - Zero external cloud calls, zero telemetry, zero silent `except ...: pass`.
    - `PrivacyPreflightScanner` never writes, creates, or mutates any target file.
    - Every finding returned by `PrivacyPreflightScanner` enforces redaction
      in both `redacted_match` and `message`.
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
import struct
import zipfile
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .logging_utils import get_logger, log_suppressed
from .recovery import atomic_write_bytes
from .security import PathSecurity, SecurityError

_logger = get_logger("core.vault_privacy")


class VaultError(ValueError):
    """Fail-closed exception raised for vault authentication, tamper, format, or Zip-Slip errors."""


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
    MAX_COMPRESSION_RATIO: float = 100.0           # ratio guard on > 1 MiB entries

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
        """Domain-separate independent 32-byte encryption and HMAC subkeys."""
        enc_key = hmac.new(master_key, b"MWVAULT1-ENC-KEY\x01", hashlib.sha256).digest()
        mac_key = hmac.new(master_key, b"MWVAULT1-MAC-KEY\x01", hashlib.sha256).digest()
        return enc_key, mac_key

    @staticmethod
    def _sha256_ctr_xor(enc_key: bytes, nonce: bytes, data: bytes) -> bytes:
        """Pure-stdlib SHA-256 CTR keystream XOR transform."""
        data_len = len(data)
        if data_len == 0:
            return b""
        out = bytearray(data_len)
        offset = 0
        counter = 0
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
        """Parse and validate a `.mwvault` binary header without decrypting its payload."""
        if not isinstance(blob, (bytes, bytearray, memoryview)):
            raise VaultError("Vault data must be bytes.")
        raw = bytes(blob)
        if len(raw) < cls.HEADER_SIZE:
            raise VaultError("Corrupt vault payload: truncated header.")

        magic, version, cipher_id, iterations, salt, nonce = cls.HEADER_STRUCT.unpack_from(raw, 0)
        if magic != cls.MAGIC:
            raise VaultError("Unrecognized vault header magic (expected MWVAULT1).")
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
        Verify authentication and decrypt an `MWVAULT1` payload.

        Fails closed with `VaultError` (a `ValueError` subclass) on wrong
        passphrase, truncated data, bad header, or any 1-bit tamper.
        """
        pw_bytes = cls._validate_passphrase(passphrase)
        if not isinstance(blob, (bytes, bytearray, memoryview)):
            raise VaultError("Encrypted vault payload must be bytes.")
        raw = bytes(blob)
        if len(raw) < cls.HEADER_SIZE:
            raise VaultError("Corrupt vault payload: truncated header.")

        magic, version, cipher_id, iterations, salt, nonce = cls.HEADER_STRUCT.unpack_from(raw, 0)
        if magic != cls.MAGIC:
            raise VaultError("Unrecognized vault header magic (expected MWVAULT1).")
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
    def decrypt_file(
        cls,
        vault_path: str,
        output_path: str,
        passphrase: str,
    ) -> Dict[str, Any]:
        """Decrypt a single-file `.mwvault` archive atomically and verify payload integrity."""
        with open(vault_path, "rb") as fh:
            enc_blob = fh.read()

        zip_bytes = cls.decrypt_bytes(enc_blob, passphrase)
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

            atomic_write_bytes(dest_path, payload)
            return {
                "ok": True,
                "mode": "file",
                "output_path": dest_path,
                "filename": safe_name,
                "size_bytes": len(payload),
                "sha256": actual_sha,
            }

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
        """Decrypt and safely unpack a `.mwvault` archive with strict Zip-Slip and Zip-Bomb guards."""
        limit_files = cls.MAX_FILES if max_files is None else int(max_files)
        limit_file_bytes = cls.MAX_FILE_BYTES if max_file_bytes is None else int(max_file_bytes)
        limit_total_bytes = cls.MAX_TOTAL_BYTES if max_total_bytes is None else int(max_total_bytes)
        limit_ratio = cls.MAX_COMPRESSION_RATIO if max_compression_ratio is None else float(max_compression_ratio)

        with open(vault_path, "rb") as fh:
            enc_blob = fh.read()

        zip_bytes = cls.decrypt_bytes(enc_blob, passphrase)
        try:
            zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
        except zipfile.BadZipFile as exc:
            raise VaultError(f"Decrypted vault payload is not a valid ZIP archive: {exc}") from exc

        os.makedirs(output_dir, exist_ok=True)
        real_out = os.path.realpath(output_dir)

        extracted_files: List[str] = []
        actual_total = 0

        with zf:
            infos = zf.infolist()
            if len(infos) > limit_files:
                raise VaultError(
                    f"Zip-Bomb protection: archive contains {len(infos)} entries (limit: {limit_files})."
                )

            declared_total = 0
            validated: List[Tuple[zipfile.ZipInfo, str]] = []
            for info in infos:
                cls._validate_zip_member_entry(info, limit_file_bytes, limit_ratio)
                try:
                    target_path = PathSecurity.safe_join(real_out, info.filename)
                except SecurityError as exc:
                    raise VaultError(f"Zip-Slip protection blocked {info.filename!r}: {exc}") from exc

                declared_total += info.file_size
                if declared_total > limit_total_bytes:
                    raise VaultError(
                        f"Zip-Bomb protection: total uncompressed size exceeds {limit_total_bytes} bytes."
                    )
                validated.append((info, target_path))

            for info, target_path in validated:
                if info.is_dir():
                    os.makedirs(target_path, exist_ok=True)
                    continue
                parent = os.path.dirname(target_path)
                os.makedirs(parent, exist_ok=True)
                try:
                    PathSecurity.safe_join(real_out, os.path.relpath(target_path, real_out))
                except SecurityError as exc:
                    raise VaultError(f"Zip-Slip protection post-mkdir check failed: {exc}") from exc

                payload = cls._read_zip_member_bounded(zf, info, limit_file_bytes)
                actual_total += len(payload)
                if actual_total > limit_total_bytes:
                    raise VaultError(
                        f"Zip-Bomb protection: streamed total exceeded {limit_total_bytes} bytes."
                    )
                atomic_write_bytes(target_path, payload)
                extracted_files.append(os.path.relpath(target_path, real_out).replace("\\", "/"))

        return {
            "ok": True,
            "mode": "directory",
            "output_dir": real_out,
            "file_count": len(extracted_files),
            "extracted_files": extracted_files,
            "total_bytes": actual_total,
        }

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
        """Auto-dispatch decryption based on vault metadata (`file` vs `directory`)."""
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
            return cls.decrypt_file(vault_path, output_path, passphrase)
        return cls.decrypt_directory(vault_path, output_path, passphrase)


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

    _SA_ID_RE = re.compile(r"(?<!\d)(\d{13})(?!\d)")
    _CLINICAL_ID_RE = re.compile(r"\b((?:PAT|SUBJ|MRN|SAMPLE|CASE)[_-]?\d{3,14})\b")
    _PERSONAL_PATH_RE = re.compile(
        r"(?:"
        r"(?<![A-Za-z0-9_])/(?:home|Users|spaces)/([A-Za-z0-9._-]+)(?:/[^\s\"'<>|`()\[\]]*)?"
        r"|"
        r"(?<![A-Za-z0-9_])[A-Za-z]:\\Users\\([A-Za-z0-9._-]+)(?:\\[^\s\"'<>|`()\[\]]*)?"
        r"|"
        r"(?<![A-Za-z0-9_])[A-Za-z]:/Users/([A-Za-z0-9._-]+)(?:/[^\s\"'<>|`()\[\]]*)?"
        r")"
    )
    _SECRET_PATTERNS: Tuple[Tuple[str, re.Pattern, str], ...] = (
        (
            "private_key_block",
            re.compile(r"-----BEGIN(?: [A-Z0-9]+)* PRIVATE KEY-----"),
            "Private cryptographic key block detected; remove before export.",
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
    _EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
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
        contain the raw secret, ID, or personal path verbatim.
        """
        val = str(raw or "")
        if not val:
            return "****"

        if category == "sa_id_number":
            redacted = f"{val[:2]}****...**{val[-2:]}" if len(val) >= 6 else "****...****"
        elif category == "clinical_id":
            m_pref = re.match(r"^[A-Za-z]+[_-]?(?=\d)", val)
            known_clinical_prefixes = ("SAMPLE", "SUBJ", "CASE", "PAT", "MRN")
            prefix = ""
            for p in known_clinical_prefixes:
                if val.startswith(p):
                    prefix = p
                    break
            if not prefix:
                prefix = m_pref.group(0) if m_pref else ""
            redacted = f"{prefix}****...****"
        elif category == "personal_path":
            if val.startswith("/home/"):
                redacted = "/home/<REDACTED>/..."
            elif val.startswith("/Users/"):
                redacted = "/Users/<REDACTED>/..."
            elif val.startswith("/spaces/"):
                redacted = "/spaces/<REDACTED>/..."
            elif "\\Users\\" in val:
                redacted = f"{val[0]}:\\Users\\<REDACTED>\\..."
            elif "/Users/" in val:
                redacted = f"{val[0]}:/Users/<REDACTED>/..."
            else:
                redacted = "<REDACTED_PATH>"
        elif category == "secret_key":
            if "PRIVATE KEY" in val:
                redacted = "-----BEGIN [REDACTED] PRIVATE KEY-----"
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

    def scan_text(self, text: str, source: str = "") -> Dict[str, Any]:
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
                "findings": findings,
            }

        lines = text.splitlines()
        for line_no, line in enumerate(lines, start=1):
            # 1. South African 13-digit Luhn-valid ID numbers
            for m in self._SA_ID_RE.finditer(line):
                cand = m.group(1)
                if self.is_valid_sa_id(cand):
                    findings.append({
                        "category": "sa_id_number",
                        "severity": "BLOCKED",
                        "source": src_label,
                        "line": line_no,
                        "redacted_match": self.redact_match(cand, "sa_id_number"),
                        "message": "Potential South African 13-digit national ID number (valid YYMMDD + Luhn).",
                    })

            # 2. Clinical/genomics sample & participant IDs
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

            # 3. Personal filesystem paths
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

            # 4. Leaked secrets / API keys / private key blocks
            seen_secret_spans: List[Tuple[int, int]] = []
            for _subcat, pat, msg in self._SECRET_PATTERNS:
                for m in pat.finditer(line):
                    span = (m.start(), m.end())
                    if any(s <= span[0] and span[1] <= e for s, e in seen_secret_spans):
                        continue
                    seen_secret_spans.append(span)
                    secret_tok = m.group(0)
                    findings.append({
                        "category": "secret_key",
                        "severity": "BLOCKED",
                        "source": src_label,
                        "line": line_no,
                        "redacted_match": self.redact_match(secret_tok, "secret_key"),
                        "message": msg,
                    })

            # 5a. Unredacted personal emails (WARN)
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

        return self._summarize_findings(findings, files_scanned=1)

    def scan_file(self, file_path: str, *, source: Optional[str] = None, max_file_bytes: int = 5 * 1024 * 1024) -> Dict[str, Any]:
        """Read-only scan of a single UTF-8 text file (skips binary/oversized files safely)."""
        real_path = os.path.realpath(file_path)
        src_label = source if source is not None else os.path.basename(real_path)
        if not os.path.isfile(real_path):
            return self._summarize_findings([], files_scanned=0)

        ext = os.path.splitext(real_path)[1].lower()
        if ext in self._BINARY_EXTS:
            return self._summarize_findings([], files_scanned=0)

        try:
            if os.path.getsize(real_path) > max_file_bytes:
                return self._summarize_findings([], files_scanned=0)
            with open(real_path, "rb") as fh:
                head = fh.read(4096)
                if b"\x00" in head:
                    return self._summarize_findings([], files_scanned=0)
                rest = fh.read()
            raw_text = (head + rest).decode("utf-8", errors="ignore")
        except OSError as exc:
            log_suppressed(_logger, f"Could not read {src_label!r} during privacy scan", exc)
            return self._summarize_findings([], files_scanned=0)

        return self.scan_text(raw_text, source=src_label)

    def scan_project(
        self,
        project_dir: str,
        *,
        max_file_bytes: int = 5 * 1024 * 1024,
        extra_skip_dirs: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        """Strictly read-only recursive scan of a project directory using relative paths only."""
        real_root = os.path.realpath(project_dir)
        if not os.path.isdir(real_root):
            raise FileNotFoundError(f"Project directory not found: {project_dir}")

        skip_dirs = set(self._SKIP_DIRS)
        if extra_skip_dirs:
            skip_dirs.update(str(d) for d in extra_skip_dirs)

        all_findings: List[Dict[str, Any]] = []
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
                res = self.scan_file(full_path, source=rel_path, max_file_bytes=max_file_bytes)
                files_scanned += res["files_scanned"]
                all_findings.extend(res["findings"])

        return self._summarize_findings(all_findings, files_scanned=files_scanned)

    @staticmethod
    def _summarize_findings(findings: List[Dict[str, Any]], *, files_scanned: int) -> Dict[str, Any]:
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
    "ProjectVault",
    "PrivacyPreflightScanner",
]
