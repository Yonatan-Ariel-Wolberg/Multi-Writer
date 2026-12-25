"""
Multi-Writer — KeystoneLock & SentinelScan Unified Security Package
==============================================================================
Module:       multi_writer.security
Layer:        Security — KeystoneLock Vault v2 AEAD, RFC 8439, & Legacy v1 API
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib; `multi_writer.core.{security,vault_privacy}`;
              optional `cryptography` for OpenSSL-backed AES-256-GCM / Scrypt

Purpose:
    Provides the unified public namespace for Multi-Writer's cryptographic
    assurance layer:
      - Pure-Python stdlib IETF RFC 8439 ChaCha20-Poly1305 AEAD
        (`ChaCha20Poly1305`, `chacha20_block`, `chacha20_encrypt`,
        `poly1305_mac`, `aead_chacha20_poly1305_encrypt`,
        `aead_chacha20_poly1305_decrypt`).
      - Vault v2 AEAD (`VaultV2` / `CipherGateV2`) supporting OpenSSL
        AES-256-GCM + Scrypt/PBKDF2-HMAC-SHA256 (600,000 iter) AND pure-stdlib
        RFC 8439 ChaCha20-Poly1305 AEAD, with 100% backward-compatible reading
        and decryption of Vault v1 (`MWVAULT1`), `MWV1`, `MWFB`, and
        `ProjectPasswordGate` archives.
      - Re-exports core SentinelScan & KeystoneLock primitives (`ProjectVault`,
        `ProjectPasswordGate`, `VaultEncryption`, `StrictAirGapPolicy`,
        `PathSecurity`, `HTMLSanitizer`, `IntegrityAuditor`,
        `PrivacyPreflightScanner`, `hkdf_extract`, `hkdf_expand`, `hkdf_sha256`,
        `derive_domain_subkeys`).

Security & Rootless Invariants:
    - 100% offline, zero telemetry, zero external runtime dependencies required
      for full RFC 8439 AEAD confidentiality & tamper protection.
"""

from __future__ import annotations

from ..core.security import (
    AirGapBlockedError,
    HTMLSanitizer,
    IntegrityAuditor,
    PathSecurity,
    SecurityError,
    StrictAirGapPolicy,
    VaultEncryption,
    scan_phishing_and_scam_links,
)
from ..core.vault_privacy import (
    HKDF_SHA256_HASH_LEN,
    HKDF_SHA256_MAX_LEN,
    PrivacyPreflightScanner,
    ProjectPasswordGate,
    ProjectVault,
    VaultError,
    derive_domain_subkeys,
    hkdf_expand,
    hkdf_extract,
    hkdf_sha256,
)
from .chacha20_poly1305 import (
    BLOCK_SIZE,
    KEY_SIZE,
    NONCE_SIZE,
    TAG_SIZE,
    ChaCha20Poly1305,
    ChaCha20Poly1305Error,
    aead_chacha20_poly1305_decrypt,
    aead_chacha20_poly1305_encrypt,
    chacha20_block,
    chacha20_decrypt,
    chacha20_encrypt,
    poly1305_key_gen,
    poly1305_mac,
    quarter_round,
)
from .vault_v2 import (
    VAULT_V2_HEADER_SIZE,
    VAULT_V2_HEADER_STRUCT,
    VAULT_V2_MAGIC,
    VAULT_V2_VERSION,
    CipherGateV2,
    VaultV2,
)

# Canonical KeystoneLock alias pointing to the v2 AEAD-capable vault engine
# (seamlessly reads and decrypts v2 MWVAULT2, v1 MWVAULT1, MWV1, and MWFB).
KeystoneLock = VaultV2
CipherGate = VaultV2
ProjectGate = ProjectPasswordGate

__all__ = [
    # RFC 8439 ChaCha20-Poly1305 AEAD
    "KEY_SIZE",
    "NONCE_SIZE",
    "TAG_SIZE",
    "BLOCK_SIZE",
    "ChaCha20Poly1305Error",
    "ChaCha20Poly1305",
    "quarter_round",
    "chacha20_block",
    "chacha20_encrypt",
    "chacha20_decrypt",
    "poly1305_mac",
    "poly1305_key_gen",
    "aead_chacha20_poly1305_encrypt",
    "aead_chacha20_poly1305_decrypt",
    # Vault v2 AEAD & aliases
    "VAULT_V2_MAGIC",
    "VAULT_V2_VERSION",
    "VAULT_V2_HEADER_STRUCT",
    "VAULT_V2_HEADER_SIZE",
    "VaultV2",
    "CipherGateV2",
    "KeystoneLock",
    "ProjectGate",
    # Re-exported v1 & SentinelScan primitives
    "HKDF_SHA256_HASH_LEN",
    "HKDF_SHA256_MAX_LEN",
    "hkdf_extract",
    "hkdf_expand",
    "hkdf_sha256",
    "derive_domain_subkeys",
    "ProjectVault",
    "ProjectPasswordGate",
    "VaultEncryption",
    "VaultError",
    "SecurityError",
    "AirGapBlockedError",
    "StrictAirGapPolicy",
    "PathSecurity",
    "HTMLSanitizer",
    "IntegrityAuditor",
    "PrivacyPreflightScanner",
    "scan_phishing_and_scam_links",
]
