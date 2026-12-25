"""
Multi-Writer — KeystoneLock: Pure-Python Stdlib RFC 8439 ChaCha20-Poly1305 AEAD
==============================================================================
Module:       multi_writer.security.chacha20_poly1305
Layer:        Security — KeystoneLock Authenticated Encryption Primitives
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`hmac`, `struct`)

Purpose:
    Clean-room, zero-dependency Python standard-library implementation of
    IETF RFC 8439 ChaCha20, Poly1305, and AEAD_CHACHA20_POLY1305:
      - Section 2.1–2.2: ChaCha20 Quarter Round
      - Section 2.3:     ChaCha20 Block Function (64-byte keystream block)
      - Section 2.4:     ChaCha20 Stream Encryption / Decryption
      - Section 2.5:     Poly1305 One-Time Authenticator (mod 2^130 - 5)
      - Section 2.6:     Poly1305 One-Time Key Generation (block counter = 0)
      - Section 2.8:     AEAD_CHACHA20_POLY1305 seal / open with AAD padding

Security & Rootless Invariants:
    - Always verifies the 16-byte Poly1305 authentication tag in constant time
      via `hmac.compare_digest` BEFORE decrypting a single byte of ciphertext
      (fail-closed verify-before-decrypt).
    - Enforces strict 32-byte key length, 12-byte (96-bit) nonce length, and
      32-bit block-counter overflow protection (max (2^32 - 1) * 64 bytes).
    - Produces bit-for-bit wire-identical output to OpenSSL / `cryptography`
      `ChaCha20Poly1305`, ensuring 100% interoperability between zero-dependency
      and OpenSSL-accelerated Multi-Writer installations.

Key Exports:
    - `ChaCha20Poly1305Error`, `KEY_SIZE`, `NONCE_SIZE`, `TAG_SIZE`
    - `quarter_round`, `chacha20_block`, `chacha20_encrypt`, `chacha20_decrypt`
    - `poly1305_mac`, `poly1305_key_gen`
    - `aead_chacha20_poly1305_encrypt`, `aead_chacha20_poly1305_decrypt`
    - `ChaCha20Poly1305`
"""

from __future__ import annotations

import hmac
import struct
from typing import List, Optional, Tuple

KEY_SIZE: int = 32
NONCE_SIZE: int = 12
TAG_SIZE: int = 16
BLOCK_SIZE: int = 64

_MASK32: int = 0xFFFFFFFF
_CHACHA20_CONSTANTS: Tuple[int, int, int, int] = (
    0x61707865,  # "expa"
    0x3320646E,  # "nd 3"
    0x79622D32,  # "2-by"
    0x6B206574,  # "te k"
)
# RFC 8439 §2.5.1 little-endian r clamp mask:
# clears top 4 bits of bytes 3, 7, 11, 15 and bottom 2 bits of bytes 4, 8, 12.
_POLY1305_R_CLAMP: int = 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
_POLY1305_PRIME: int = (1 << 130) - 5
_MASK128: int = (1 << 128) - 1


class ChaCha20Poly1305Error(ValueError):
    """Fail-closed exception raised on invalid RFC 8439 parameters or tag mismatch."""


def _as_bytes(value: object, label: str) -> bytes:
    if not isinstance(value, (bytes, bytearray, memoryview)):
        raise ChaCha20Poly1305Error(f"{label} must be bytes-like.")
    return bytes(value)


def _validate_key_and_nonce(key: bytes, nonce: bytes) -> Tuple[bytes, bytes]:
    k = _as_bytes(key, "key")
    n = _as_bytes(nonce, "nonce")
    if len(k) != KEY_SIZE:
        raise ChaCha20Poly1305Error(f"ChaCha20 key must be exactly {KEY_SIZE} bytes (got {len(k)}).")
    if len(n) != NONCE_SIZE:
        raise ChaCha20Poly1305Error(f"ChaCha20 nonce must be exactly {NONCE_SIZE} bytes (got {len(n)}).")
    return k, n


def _rotl32(val: int, shift: int) -> int:
    return ((val << shift) & _MASK32) | (val >> (32 - shift))


def quarter_round(state: List[int], a: int, b: int, c: int, d: int) -> None:
    """RFC 8439 Section 2.1/2.2 ChaCha20 quarter round operating in-place on 16 uint32 words."""
    sa, sb, sc, sd = state[a], state[b], state[c], state[d]

    sa = (sa + sb) & _MASK32
    sd ^= sa
    sd = ((sd << 16) & _MASK32) | (sd >> 16)

    sc = (sc + sd) & _MASK32
    sb ^= sc
    sb = ((sb << 12) & _MASK32) | (sb >> 20)

    sa = (sa + sb) & _MASK32
    sd ^= sa
    sd = ((sd << 8) & _MASK32) | (sd >> 24)

    sc = (sc + sd) & _MASK32
    sb ^= sc
    sb = ((sb << 7) & _MASK32) | (sb >> 25)

    state[a], state[b], state[c], state[d] = sa, sb, sc, sd


def chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    """
    RFC 8439 Section 2.3 ChaCha20 block function producing 64 keystream bytes.

    Args:
        key: 32-byte (256-bit) secret key.
        counter: 32-bit unsigned block counter (`0 <= counter <= 0xFFFFFFFF`).
        nonce: 12-byte (96-bit) nonce.
    """
    k, n = _validate_key_and_nonce(key, nonce)
    if isinstance(counter, bool) or not isinstance(counter, int) or not (0 <= counter <= _MASK32):
        raise ChaCha20Poly1305Error(f"ChaCha20 block counter must be a 32-bit unsigned integer (got {counter!r}).")

    k0, k1, k2, k3, k4, k5, k6, k7 = struct.unpack("<8I", k)
    n0, n1, n2 = struct.unpack("<3I", n)

    c0, c1, c2, c3 = _CHACHA20_CONSTANTS
    x0, x1, x2, x3 = c0, c1, c2, c3
    x4, x5, x6, x7 = k0, k1, k2, k3
    x8, x9, x10, x11 = k4, k5, k6, k7
    x12, x13, x14, x15 = counter, n0, n1, n2

    mask = _MASK32
    # 10 double-rounds = 20 ChaCha rounds (column rounds + diagonal rounds)
    for _ in range(10):
        # Column 0: (0, 4, 8, 12)
        x0 = (x0 + x4) & mask; x12 ^= x0; x12 = ((x12 << 16) & mask) | (x12 >> 16)
        x8 = (x8 + x12) & mask; x4 ^= x8; x4 = ((x4 << 12) & mask) | (x4 >> 20)
        x0 = (x0 + x4) & mask; x12 ^= x0; x12 = ((x12 << 8) & mask) | (x12 >> 24)
        x8 = (x8 + x12) & mask; x4 ^= x8; x4 = ((x4 << 7) & mask) | (x4 >> 25)
        # Column 1: (1, 5, 9, 13)
        x1 = (x1 + x5) & mask; x13 ^= x1; x13 = ((x13 << 16) & mask) | (x13 >> 16)
        x9 = (x9 + x13) & mask; x5 ^= x9; x5 = ((x5 << 12) & mask) | (x5 >> 20)
        x1 = (x1 + x5) & mask; x13 ^= x1; x13 = ((x13 << 8) & mask) | (x13 >> 24)
        x9 = (x9 + x13) & mask; x5 ^= x9; x5 = ((x5 << 7) & mask) | (x5 >> 25)
        # Column 2: (2, 6, 10, 14)
        x2 = (x2 + x6) & mask; x14 ^= x2; x14 = ((x14 << 16) & mask) | (x14 >> 16)
        x10 = (x10 + x14) & mask; x6 ^= x10; x6 = ((x6 << 12) & mask) | (x6 >> 20)
        x2 = (x2 + x6) & mask; x14 ^= x2; x14 = ((x14 << 8) & mask) | (x14 >> 24)
        x10 = (x10 + x14) & mask; x6 ^= x10; x6 = ((x6 << 7) & mask) | (x6 >> 25)
        # Column 3: (3, 7, 11, 15)
        x3 = (x3 + x7) & mask; x15 ^= x3; x15 = ((x15 << 16) & mask) | (x15 >> 16)
        x11 = (x11 + x15) & mask; x7 ^= x11; x7 = ((x7 << 12) & mask) | (x7 >> 20)
        x3 = (x3 + x7) & mask; x15 ^= x3; x15 = ((x15 << 8) & mask) | (x15 >> 24)
        x11 = (x11 + x15) & mask; x7 ^= x11; x7 = ((x7 << 7) & mask) | (x7 >> 25)
        # Diagonal 0: (0, 5, 10, 15)
        x0 = (x0 + x5) & mask; x15 ^= x0; x15 = ((x15 << 16) & mask) | (x15 >> 16)
        x10 = (x10 + x15) & mask; x5 ^= x10; x5 = ((x5 << 12) & mask) | (x5 >> 20)
        x0 = (x0 + x5) & mask; x15 ^= x0; x15 = ((x15 << 8) & mask) | (x15 >> 24)
        x10 = (x10 + x15) & mask; x5 ^= x10; x5 = ((x5 << 7) & mask) | (x5 >> 25)
        # Diagonal 1: (1, 6, 11, 12)
        x1 = (x1 + x6) & mask; x12 ^= x1; x12 = ((x12 << 16) & mask) | (x12 >> 16)
        x11 = (x11 + x12) & mask; x6 ^= x11; x6 = ((x6 << 12) & mask) | (x6 >> 20)
        x1 = (x1 + x6) & mask; x12 ^= x1; x12 = ((x12 << 8) & mask) | (x12 >> 24)
        x11 = (x11 + x12) & mask; x6 ^= x11; x6 = ((x6 << 7) & mask) | (x6 >> 25)
        # Diagonal 2: (2, 7, 8, 13)
        x2 = (x2 + x7) & mask; x13 ^= x2; x13 = ((x13 << 16) & mask) | (x13 >> 16)
        x8 = (x8 + x13) & mask; x7 ^= x8; x7 = ((x7 << 12) & mask) | (x7 >> 20)
        x2 = (x2 + x7) & mask; x13 ^= x2; x13 = ((x13 << 8) & mask) | (x13 >> 24)
        x8 = (x8 + x13) & mask; x7 ^= x8; x7 = ((x7 << 7) & mask) | (x7 >> 25)
        # Diagonal 3: (3, 4, 9, 14)
        x3 = (x3 + x4) & mask; x14 ^= x3; x14 = ((x14 << 16) & mask) | (x14 >> 16)
        x9 = (x9 + x14) & mask; x4 ^= x9; x4 = ((x4 << 12) & mask) | (x4 >> 20)
        x3 = (x3 + x4) & mask; x14 ^= x3; x14 = ((x14 << 8) & mask) | (x14 >> 24)
        x9 = (x9 + x14) & mask; x4 ^= x9; x4 = ((x4 << 7) & mask) | (x4 >> 25)

    return struct.pack(
        "<16I",
        (x0 + c0) & mask,
        (x1 + c1) & mask,
        (x2 + c2) & mask,
        (x3 + c3) & mask,
        (x4 + k0) & mask,
        (x5 + k1) & mask,
        (x6 + k2) & mask,
        (x7 + k3) & mask,
        (x8 + k4) & mask,
        (x9 + k5) & mask,
        (x10 + k6) & mask,
        (x11 + k7) & mask,
        (x12 + counter) & mask,
        (x13 + n0) & mask,
        (x14 + n1) & mask,
        (x15 + n2) & mask,
    )


def chacha20_encrypt(key: bytes, counter: int, nonce: bytes, plaintext: bytes) -> bytes:
    """
    RFC 8439 Section 2.4 ChaCha20 encryption/decryption stream transform.

    XORs `plaintext` with sequential 64-byte ChaCha20 blocks starting at `counter`,
    failing closed if the 32-bit block counter would wrap around.
    """
    k, n = _validate_key_and_nonce(key, nonce)
    pt = _as_bytes(plaintext, "plaintext")
    if isinstance(counter, bool) or not isinstance(counter, int) or not (0 <= counter <= _MASK32):
        raise ChaCha20Poly1305Error(f"ChaCha20 initial counter must be uint32 (got {counter!r}).")

    total_len = len(pt)
    if total_len == 0:
        return b""

    n_blocks = (total_len + BLOCK_SIZE - 1) // BLOCK_SIZE
    if counter + n_blocks - 1 > _MASK32:
        raise ChaCha20Poly1305Error(
            "ChaCha20 block counter overflow: message exceeds remaining 32-bit counter space."
        )

    out = bytearray(total_len)
    offset = 0
    block_counter = counter
    while offset < total_len:
        keystream = chacha20_block(k, block_counter, n)
        end = min(offset + BLOCK_SIZE, total_len)
        chunk_len = end - offset
        pt_int = int.from_bytes(pt[offset:end], "little")
        ks_int = int.from_bytes(keystream[:chunk_len], "little")
        out[offset:end] = (pt_int ^ ks_int).to_bytes(chunk_len, "little")
        offset = end
        block_counter += 1

    return bytes(out)


chacha20_decrypt = chacha20_encrypt


def poly1305_mac(one_time_key: bytes, message: bytes) -> bytes:
    """
    RFC 8439 Section 2.5 Poly1305 one-time authenticator returning a 16-byte tag.

    Computes `(((sum_i block_i * r^(q-i+1)) mod (2^130 - 5)) + s) mod 2^128`
    using clamped `r = one_time_key[0:16]` and `s = one_time_key[16:32]`.
    """
    otk = _as_bytes(one_time_key, "Poly1305 one-time key")
    if len(otk) != KEY_SIZE:
        raise ChaCha20Poly1305Error(
            f"Poly1305 one-time key must be exactly {KEY_SIZE} bytes (got {len(otk)})."
        )
    msg = _as_bytes(message, "Poly1305 message")

    r = int.from_bytes(otk[:16], "little") & _POLY1305_R_CLAMP
    s = int.from_bytes(otk[16:32], "little")
    prime = _POLY1305_PRIME

    acc = 0
    msg_len = len(msg)
    offset = 0
    while offset < msg_len:
        end = min(offset + 16, msg_len)
        chunk = msg[offset:end]
        # Append 0x01 byte above the chunk's MSB per RFC 8439 §2.5.1
        n = int.from_bytes(chunk, "little") + (1 << (8 * (end - offset)))
        acc = ((acc + n) * r) % prime
        offset = end

    acc = (acc + s) & _MASK128
    return acc.to_bytes(TAG_SIZE, "little")


def poly1305_key_gen(key: bytes, nonce: bytes) -> bytes:
    """RFC 8439 Section 2.6 Poly1305 one-time key derivation using ChaCha20 counter 0."""
    return chacha20_block(key, 0, nonce)[:KEY_SIZE]


def _pad16(data: bytes) -> bytes:
    rem = len(data) & 15
    return b"" if rem == 0 else b"\x00" * (16 - rem)


def _build_poly1305_mac_data(aad: bytes, ciphertext: bytes) -> bytes:
    """RFC 8439 Section 2.8 authenticated transcript: AAD || pad16 || CT || pad16 || len64(AAD) || len64(CT)."""
    return (
        aad
        + _pad16(aad)
        + ciphertext
        + _pad16(ciphertext)
        + struct.pack("<QQ", len(aad), len(ciphertext))
    )


def aead_chacha20_poly1305_encrypt(
    key: bytes,
    nonce: bytes,
    plaintext: bytes,
    aad: bytes = b"",
) -> Tuple[bytes, bytes]:
    """
    RFC 8439 Section 2.8 AEAD_CHACHA20_POLY1305 encryption.

    Returns:
        Tuple `(ciphertext, tag)` where `len(ciphertext) == len(plaintext)` and
        `len(tag) == 16`.
    """
    k, n = _validate_key_and_nonce(key, nonce)
    pt = _as_bytes(plaintext, "plaintext")
    ad = b"" if aad is None else _as_bytes(aad, "associated_data")

    otk = poly1305_key_gen(k, n)
    ciphertext = chacha20_encrypt(k, 1, n, pt)
    mac_data = _build_poly1305_mac_data(ad, ciphertext)
    tag = poly1305_mac(otk, mac_data)
    return ciphertext, tag


def aead_chacha20_poly1305_decrypt(
    key: bytes,
    nonce: bytes,
    ciphertext: bytes,
    tag: bytes,
    aad: bytes = b"",
) -> bytes:
    """
    RFC 8439 Section 2.8 AEAD_CHACHA20_POLY1305 decryption with constant-time tag verification.

    Verifies `tag` via `hmac.compare_digest` BEFORE decrypting any ciphertext byte;
    raises `ChaCha20Poly1305Error` on any authentication mismatch.
    """
    k, n = _validate_key_and_nonce(key, nonce)
    ct = _as_bytes(ciphertext, "ciphertext")
    tg = _as_bytes(tag, "tag")
    ad = b"" if aad is None else _as_bytes(aad, "associated_data")

    if len(tg) != TAG_SIZE:
        raise ChaCha20Poly1305Error(f"Poly1305 tag must be exactly {TAG_SIZE} bytes (got {len(tg)}).")

    otk = poly1305_key_gen(k, n)
    mac_data = _build_poly1305_mac_data(ad, ct)
    expected_tag = poly1305_mac(otk, mac_data)
    if not hmac.compare_digest(tg, expected_tag):
        raise ChaCha20Poly1305Error("AEAD_CHACHA20_POLY1305 authentication failed: invalid tag or tampered data.")

    return chacha20_decrypt(k, 1, n, ct)


class ChaCha20Poly1305:
    """
    High-level RFC 8439 ChaCha20-Poly1305 AEAD interface matching `cryptography`'s
    `ChaCha20Poly1305` API (`ciphertext || 16-byte tag`).
    """

    def __init__(self, key: bytes) -> None:
        k = _as_bytes(key, "key")
        if len(k) != KEY_SIZE:
            raise ChaCha20Poly1305Error(f"ChaCha20Poly1305 key must be {KEY_SIZE} bytes (got {len(k)}).")
        self._key = k

    def encrypt(
        self,
        nonce: bytes,
        data: bytes,
        associated_data: Optional[bytes] = None,
    ) -> bytes:
        ad = b"" if associated_data is None else _as_bytes(associated_data, "associated_data")
        ct, tag = aead_chacha20_poly1305_encrypt(self._key, nonce, data, ad)
        return ct + tag

    def decrypt(
        self,
        nonce: bytes,
        data: bytes,
        associated_data: Optional[bytes] = None,
    ) -> bytes:
        raw = _as_bytes(data, "ciphertext_and_tag")
        if len(raw) < TAG_SIZE:
            raise ChaCha20Poly1305Error("Ciphertext too short: missing 16-byte Poly1305 tag.")
        ad = b"" if associated_data is None else _as_bytes(associated_data, "associated_data")
        ct = raw[:-TAG_SIZE]
        tag = raw[-TAG_SIZE:]
        return aead_chacha20_poly1305_decrypt(self._key, nonce, ct, tag, ad)


__all__ = [
    "KEY_SIZE",
    "NONCE_SIZE",
    "TAG_SIZE",
    "BLOCK_SIZE",
    "ChaCha20Poly1305Error",
    "quarter_round",
    "chacha20_block",
    "chacha20_encrypt",
    "chacha20_decrypt",
    "poly1305_mac",
    "poly1305_key_gen",
    "aead_chacha20_poly1305_encrypt",
    "aead_chacha20_poly1305_decrypt",
    "ChaCha20Poly1305",
]
