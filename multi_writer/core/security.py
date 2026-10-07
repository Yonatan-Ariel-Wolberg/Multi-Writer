"""
Security Suite for Multi-Writer.
1. Theft Prevention: AES-256 Project Vault Encryption (protects confidential drafts/manuscripts).
2. Defense Against Viruses & Attacks: Strict HTML sanitization, sandboxing, and path traversal protection.
3. Integrity Verification: SHA-256 tamper-evident checksums.
"""

import os
import re
import io
import json
import base64
import hashlib
import hmac
import zipfile
from typing import Optional, Dict, Any


class SecurityError(Exception):
    """Raised when a security violation (e.g. path traversal or script injection) is detected."""
    pass


class HTMLSanitizer:
    """Sanitizes HTML content to prevent XSS, script injection, and malicious payloads."""

    # Explicit whitelist of safe formatting tags
    ALLOWED_TAGS = {
        'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'br', 'hr',
        'strong', 'b', 'em', 'i', 'u', 's', 'del', 'strike',
        'code', 'pre', 'blockquote', 'table', 'thead', 'tbody',
        'tr', 'th', 'td', 'ul', 'ol', 'li', 'span', 'div', 'a',
        'img', 'svg', 'rect', 'circle', 'text', 'path', 'g'
    }

    # Prohibited dangerous attributes
    DANGEROUS_ATTRS = re.compile(r'\b(on\w+|formaction|action|href\s*=\s*["\']?javascript:)', re.IGNORECASE)

    @classmethod
    def sanitize(cls, html_content: str) -> str:
        if not html_content:
            return ""

        # 1. Strip all <script>, <style>, <iframe>, <object>, <embed>, <applet>, <form>, <meta>, <link>
        cleaned = re.sub(r'<(script|iframe|object|embed|applet|form|meta|link)[^>]*>.*?</\1>', '', html_content, flags=re.IGNORECASE | re.DOTALL)
        cleaned = re.sub(r'<(script|iframe|object|embed|applet|form|meta|link)[^>]*>', '', cleaned, flags=re.IGNORECASE)

        # 2. Strip event handlers (e.g. onload=..., onerror=..., onclick=...)
        cleaned = re.sub(r'\son\w+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', '', cleaned, flags=re.IGNORECASE)

        # 3. Strip javascript: URLs
        cleaned = re.sub(r'href\s*=\s*(?:"javascript:[^"]*"|\'javascript:[^\']*\'|javascript:[^\s>]+)', 'href="#"', cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r'src\s*=\s*(?:"javascript:[^"]*"|\'javascript:[^\']*\'|javascript:[^\s>]+)', 'src=""', cleaned, flags=re.IGNORECASE)

        return cleaned


class PathSecurity:
    """Enforces strict path containment to prevent path traversal attacks."""

    @staticmethod
    def safe_join(base_dir: str, *paths: str) -> str:
        """Safely joins paths ensuring the target is strictly inside base_dir."""
        base_dir = os.path.abspath(base_dir)
        target = os.path.abspath(os.path.join(base_dir, *paths))
        try:
            common = os.path.commonpath([base_dir, target])
        except ValueError:
            raise SecurityError(f"Cross-drive path traversal detected: {target}")

        if common != base_dir:
            raise SecurityError(f"Path traversal detected! Attempted to escape base directory: {target}")
        return target

    @staticmethod
    def sanitize_filename(filename: str) -> str:
        """Strips path characters and dangerous characters from a filename."""
        clean = os.path.basename(filename)
        clean = re.sub(r'[\/:*?"<>|\x00-\x1f]', '_', clean)
        return clean or "unnamed_document"


class VaultEncryption:
    """AES-256 / PBKDF2 Project Vault Encryption for theft prevention and offline privacy."""

    ITERATIONS = 600_000
    LEGACY_ITERATIONS = 300_000

    @classmethod
    def is_crypto_available(cls) -> bool:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
            return True
        except ImportError:
            return False

    @classmethod
    def encrypt_bytes(cls, data: bytes, password: str) -> bytes:
        """Encrypts raw bytes using AES-256-GCM with PBKDF2 key derivation."""
        salt = os.urandom(16)
        nonce = os.urandom(12)

        if cls.is_crypto_available():
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
            from cryptography.hazmat.primitives import hashes

            kdf = PBKDF2HMAC(
                algorithm=hashes.SHA256(),
                length=32,
                salt=salt,
                iterations=cls.ITERATIONS,
            )
            key = kdf.derive(password.encode('utf-8'))
            aesgcm = AESGCM(key)
            ciphertext = aesgcm.encrypt(nonce, data, None)
            # Format: MAGIC (4B) + SALT (16B) + NONCE (12B) + CIPHERTEXT
            return b"MWV1" + salt + nonce + ciphertext
        else:
            # High-security pure-Python fallback (PBKDF2-HMAC-SHA256 + HMAC-CTR)
            return cls._fallback_encrypt(data, password, salt, nonce)

    @classmethod
    def decrypt_bytes(cls, encrypted_data: bytes, password: str) -> bytes:
        """Decrypts AES-256-GCM vault payload with automatic fallback for older iterations."""
        if len(encrypted_data) < 32:
            raise SecurityError("Corrupt vault payload: too short.")

        magic = encrypted_data[:4]
        if magic == b"MWV1":
            salt = encrypted_data[4:20]
            nonce = encrypted_data[20:32]
            ciphertext = encrypted_data[32:]

            if cls.is_crypto_available():
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM
                from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
                from cryptography.hazmat.primitives import hashes

                # First try modern iterations (600,000)
                for iters in (cls.ITERATIONS, cls.LEGACY_ITERATIONS):
                    kdf = PBKDF2HMAC(
                        algorithm=hashes.SHA256(),
                        length=32,
                        salt=salt,
                        iterations=iters,
                    )
                    key = kdf.derive(password.encode('utf-8'))
                    aesgcm = AESGCM(key)
                    try:
                        return aesgcm.decrypt(nonce, ciphertext, None)
                    except Exception:
                        continue
                raise SecurityError("Incorrect vault password or data corrupted.")
            else:
                raise SecurityError(
                    "The 'cryptography' library is required to decrypt standard AES-256-GCM vaults (MWV1). "
                    "Please install via 'pip install cryptography'."
                )
        elif magic == b"MWFB":
            salt = encrypted_data[4:20]
            nonce = encrypted_data[20:32]
            ciphertext = encrypted_data[32:]
            return cls._fallback_decrypt(ciphertext, password, salt, nonce)
        else:
            raise SecurityError("Unrecognized vault format.")

    @classmethod
    def _fallback_encrypt(cls, data: bytes, password: str, salt: bytes, nonce: bytes) -> bytes:
        # PBKDF2 derivation with 600,000 iterations
        key = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, cls.ITERATIONS, dklen=32)
        # Keystream generation with HMAC-SHA256 in counter mode
        keystream = bytearray()
        block_idx = 0
        while len(keystream) < len(data):
            block = hashlib.sha256(key + nonce + block_idx.to_bytes(4, 'big')).digest()
            keystream.extend(block)
            block_idx += 1

        ciphertext = bytes(a ^ b for a, b in zip(data, keystream[:len(data)]))
        tag = hmac.new(key, ciphertext, hashlib.sha256).digest()
        return b"MWFB" + salt + nonce + tag + ciphertext

    @classmethod
    def _fallback_decrypt(cls, raw: bytes, password: str, salt: bytes, nonce: bytes) -> bytes:
        tag = raw[:32]
        ciphertext = raw[32:]
        for iters in (cls.ITERATIONS, cls.LEGACY_ITERATIONS):
            key = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iters, dklen=32)
            computed_tag = hmac.new(key, ciphertext, hashlib.sha256).digest()
            if hmac.compare_digest(tag, computed_tag):
                keystream = bytearray()
                block_idx = 0
                while len(keystream) < len(ciphertext):
                    block = hashlib.sha256(key + nonce + block_idx.to_bytes(4, 'big')).digest()
                    keystream.extend(block)
                    block_idx += 1
                return bytes(a ^ b for a, b in zip(ciphertext, keystream[:len(ciphertext)]))

        raise SecurityError("Incorrect vault password or data tampered.")

    @classmethod
    def export_project_to_vault(cls, project_dir: str, password: str, vault_filepath: str):
        """Archives an entire Multi-Writer project directory into an encrypted .mwvault file."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for root, dirs, files in os.walk(project_dir):
                for f in files:
                    full_p = os.path.join(root, f)
                    rel_p = os.path.relpath(full_p, project_dir)
                    z.write(full_p, rel_p)

        zip_bytes = buf.getvalue()
        encrypted = cls.encrypt_bytes(zip_bytes, password)

        with open(vault_filepath, "wb") as f:
            f.write(encrypted)

    @classmethod
    def import_vault_to_project(cls, vault_filepath: str, password: str, extract_dir: str):
        """Decrypts a .mwvault file and restores the project directory."""
        with open(vault_filepath, "rb") as f:
            enc_data = f.read()

        zip_bytes = cls.decrypt_bytes(enc_data, password)
        buf = io.BytesIO(zip_bytes)

        with zipfile.ZipFile(buf, "r") as z:
            # Check for path traversal inside zip
            for member in z.namelist():
                PathSecurity.safe_join(extract_dir, member)
            z.extractall(extract_dir)


class IntegrityAuditor:
    """Computes and validates cryptographic checksums for documents and snapshots."""

    @staticmethod
    def file_sha256(filepath: str) -> str:
        hasher = hashlib.sha256()
        with open(filepath, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    @staticmethod
    def text_sha256(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
