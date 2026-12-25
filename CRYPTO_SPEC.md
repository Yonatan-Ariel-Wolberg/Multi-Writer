# Multi-Writer Formal Cryptographic Specification & Threat Model

**Document ID:** `MW-CRYPTO-SPEC-2.0`  
**Vault Versions Covered:** Vault v2 (`MWVAULT2` — AEAD) & Legacy Vault v1 (`MWVAULT1`, `MWV1`, `MWFB`) + `ProjectPasswordGate`  
**Implementation Modules:**
- `multi_writer/security/chacha20_poly1305.py` (Pure-Python stdlib IETF RFC 8439 ChaCha20-Poly1305 AEAD)
- `multi_writer/security/vault_v2.py` (Vault v2 `MWVAULT2` AEAD + lossless v1/MWV1/MWFB reader)
- `multi_writer/security/__init__.py` (Unified `KeystoneLock` / `VaultV2` security namespace)
- `multi_writer/core/vault_privacy.py` (RFC 5869 HKDF-SHA256, `ProjectVault` v1 + v2 delegation, `ProjectPasswordGate`)
- `multi_writer/core/security.py` (`VaultEncryption` legacy reader + v2 delegation, `PathSecurity`, `StrictAirGapPolicy`)

**License:** MIT (Commercial-Safe, Rootless Open Source)

---

## 1. Security Goals & Threat Model

Multi-Writer is an offline-first, air-gapped writing and data-analysis studio. KeystoneLock provides authenticated confidentiality and integrity for manuscripts, datasets, and project archives stored at rest (`.mwvault`, `.mw_access.vault`) or transferred over untrusted removable media and cloud sync folders.

### 1.1 Adversary Capabilities In Scope
1. **Passive Storage / Transit Compromise:** An adversary who obtains a `.mwvault` file from a lost USB drive, stolen unencrypted backup, or cloud-synced directory cannot recover plaintext or filename metadata without the passphrase.
2. **Active Ciphertext / Metadata Tampering (IND-CCA2 / INT-CTXT):** Any single-bit modification to the magic bytes, format version, cipher identifier, KDF identifier, flags/reserved bytes, KDF work factor (`iterations` or Scrypt `N/r/p`), salt, nonce, external Associated Authenticated Data (AAD), ciphertext, or authentication tag is rejected fail-closed with `VaultError` before a single byte of plaintext is released or written to disk.
3. **Algorithm & Parameter Downgrade Attacks:** All header fields—including `version`, `cipher_id`, `kdf_id`, and KDF cost parameters—are cryptographically bound into BOTH the HKDF domain-separation context AND the AEAD Associated Authenticated Data (AAD), preventing silent downgrade from Vault v2 to v1, from AEAD to legacy formats, or from 600,000 PBKDF2 iterations to lower counts.
4. **Offline Dictionary & Brute-Force Resistance:** High-work-factor password stretching (`PBKDF2-HMAC-SHA256` at 600,000 iterations by default per OWASP 2023+, or memory-hard `Scrypt` at $N = 2^{15} = 32{,}768, r = 8, p = 1 \approx 32\text{ MiB}$) combined with a fresh 128-bit CSPRNG salt per archive defeats precomputed rainbow tables and multi-target attacks.
5. **Archive Extraction Exploits:** Decrypted ZIP payloads are pre-validated and extracted inside a private staging directory (`0o600`) with strict Zip-Slip (`..`, absolute paths, symlinks, NUL bytes, case-colliding duplicates) and Zip-Bomb (10,000 files, 100 MiB/file, 500 MiB total streaming ceilings) enforcement.
6. **Zero Plaintext Credential Persistence:** `ProjectPasswordGate` (`.mw_access.gate.json`) stores only salted stretched PBKDF2-HMAC-SHA256 + RFC 5869 HKDF-SHA256 verifiers and enforces exponential-backoff rate limiting (`2^(fails - 3)` seconds, capped at 300 s).

### 1.2 Threats Explicitly Out of Scope
1. **Compromised Endpoint / Privileged Host Attacker:** No user-space application can defend against a compromised OS kernel, privileged root/Administrator adversary, hardware keylogger, DMA attack, or live RAM capture while a project is unlocked.
2. **Low-Entropy / Reused Passphrases:** Key stretching slows brute-force search linearly (PBKDF2) or with memory-bandwidth bounds (Scrypt) but cannot rescue short dictionary passwords against well-resourced offline GPU/ASIC clusters.
3. **Side-Channel Attacks on Pure-Python Big-Integer Arithmetic:** While authentication tag verification strictly uses C-backed constant-time `hmac.compare_digest`, pure-Python ChaCha20/Poly1305 arithmetic executes over CPython heap-allocated integers (`PyLongObject`) and is NOT constant-time against local co-resident cache/timing attackers. For hostile multi-tenant hosts, install OpenSSL-backed `cryptography` (`AES-256-GCM` with AES-NI / ARMv8 Crypto extensions).
4. **Traffic Analysis & File-Size Leakage:** AEAD protects content confidentiality and integrity, not file length or filesystem timestamps.

---

## 2. Wire Format Specifications (Vault v2 & Vault v1 / Legacy)

All multi-byte header integers use network **big-endian** byte order (`struct` prefix `>`). All RFC 8439 internal ChaCha20/Poly1305 state words and length footers use **little-endian** byte order per IETF RFC 8439.

### 2.1 Vault v2 (`MWVAULT2`) — AEAD Binary Wire Format

Fixed **48-byte header** packed via `struct.Struct(">8sBBBBIHBB16s12s")`:

| Offset (bytes) | Size | Field | Type | Specification / Validation Invariant |
|---:|---:|---|---|---|
| `0..7` | 8 B | `magic` | ASCII | Exact bytes `b"MWVAULT2"` |
| `8` | 1 B | `version` | `uint8` | Exact value `2` |
| `9` | 1 B | `cipher_id` | `uint8` | `1` = `AES-256-GCM` (OpenSSL `cryptography`); `2` = `ChaCha20-Poly1305` (RFC 8439) |
| `10` | 1 B | `kdf_id` | `uint8` | `1` = `PBKDF2-HMAC-SHA256`; `2` = `Scrypt` |
| `11` | 1 B | `flags` | `uint8` | Reserved, MUST equal `0x00` (non-zero rejected fail-closed) |
| `12..15` | 4 B | `kdf_cost` | `uint32` | For `kdf_id=1`: PBKDF2 iterations (`600,000` default; valid `10,000..5,000,000`). For `kdf_id=2`: Scrypt $N$ (`32,768` default; power of 2 in `1,024..1,048,576`) |
| `16..17` | 2 B | `kdf_r` | `uint16` | For `kdf_id=1`: MUST be `0`. For `kdf_id=2`: Scrypt block size $r$ (`8` default; valid `1..32`) |
| `18` | 1 B | `kdf_p` | `uint8` | For `kdf_id=1`: MUST be `0`. For `kdf_id=2`: Scrypt parallelization $p$ (`1` default; valid `1..16`) |
| `19` | 1 B | `reserved` | `uint8` | Reserved, MUST equal `0x00` (non-zero rejected fail-closed) |
| `20..35` | 16 B | `salt` | raw bytes | 128-bit fresh CSPRNG salt (`secrets.token_bytes(16)`) |
| `36..47` | 12 B | `nonce` | raw bytes | 96-bit fresh CSPRNG nonce (`secrets.token_bytes(12)`) |
| `48..(48+L-1)` | $L$ B | `ciphertext` | raw bytes | AEAD ciphertext (exact length $L$ of plaintext) |
| `(48+L)..(63+L)` | 16 B | `tag` | raw bytes | 128-bit AEAD tag (GCM GHASH tag for `cipher_id=1`; Poly1305 tag for `cipher_id=2`) |

#### Vault v2 Associated Authenticated Data (AAD) Construction
To prevent canonicalization ambiguity between header bytes and optional caller-supplied external AAD (`associated_data`, defaulting to `b""`), both cipher suites authenticate:

$$\text{AAD}_{\text{full}} = \text{header}_{48\text{B}} \;\|\; \text{uint32\_be}(\lvert \text{associated\_data} \rvert) \;\|\; \text{associated\_data}$$

#### Vault v2 Cipher Suites
- **Cipher ID `1` — `AES-256-GCM` (NIST SP 800-38D):** Selected automatically (`cipher="auto"`) when OpenSSL-backed `cryptography` is installed. Uses 256-bit HKDF-derived key, 96-bit nonce, and 128-bit authentication tag.
- **Cipher ID `2` — `ChaCha20-Poly1305` (IETF RFC 8439):** Selected automatically (`cipher="auto"`) when `cryptography` is absent (zero-dependency stdlib installation) or explicitly requested via `cipher="chacha20-poly1305"`. Implements RFC 8439 §§2.1–2.8 in pure Python stdlib:
  1. Poly1305 one-time key `otk = chacha20_block(key, counter=0, nonce)[:32]` (§2.6).
  2. Stream encryption `ciphertext = chacha20_encrypt(key, counter=1, nonce, plaintext)` (§2.4), enforcing 32-bit block-counter overflow bounds.
  3. MAC transcript `AAD_full || pad16(AAD_full) || ciphertext || pad16(ciphertext) || uint64_le(len(AAD_full)) || uint64_le(len(ciphertext))` (§2.8).
  4. 16-byte Poly1305 tag over $\mathbb{F}_{2^{130}-5}$ (§2.5) with clamped $r = \text{otk}[0..15] \mathbin{\&} \texttt{0x0ffffffc0ffffffc0ffffffc0fffffff}$.
  5. On decryption, tag verification executes **before** decryption via constant-time `hmac.compare_digest`.
  6. Output is bit-for-bit identical to OpenSSL RFC 8439 `ChaCha20Poly1305`.

### 2.2 Vault v1 (`MWVAULT1`) — Retained Read/Write Backward Compatibility

Fixed **42-byte header** packed via `struct.Struct(">8sBBI16s12s")`:

| Offset (bytes) | Size | Field | Description |
|---:|---:|---|---|
| `0..7` | 8 B | `magic` | ASCII `b"MWVAULT1"` |
| `8` | 1 B | `version` | `1` |
| `9` | 1 B | `cipher_id` | `1` = AES-256-GCM (`ct || tag_16B`, 42 B header as AAD); `2` = SHA-256-CTR + HMAC-SHA256 Encrypt-then-MAC (`tag_32B || ct`) |
| `10..13` | 4 B | `iterations` | `uint32` PBKDF2-HMAC-SHA256 iterations (default `600,000`; range `10,000..5,000,000`) |
| `14..29` | 16 B | `salt` | 16-byte CSPRNG salt |
| `30..41` | 12 B | `nonce` | 12-byte CSPRNG nonce |

### 2.3 Legacy Formats (`MWV1` and `MWFB`) — Read-Only Compatibility

Fixed **32-byte header** (`magic_4B || salt_16B || nonce_12B`):
- **`MWV1`:** AES-256-GCM with PBKDF2-HMAC-SHA256 (tries 600,000 then legacy 300,000 iterations; tries header AAD then legacy `None` AAD).
- **`MWFB`:** Pure-Python Encrypt-then-MAC (`32-byte HMAC-SHA256 || HMAC-SHA256-CTR ciphertext`) with domain-separated `enc_key` / `mac_key`.

Both `VaultV2.decrypt_bytes` / `VaultV2.inspect_header` AND `ProjectVault.decrypt_bytes` / `VaultEncryption.decrypt_bytes` dispatch transparently across `MWVAULT2`, `MWVAULT1`, `MWV1`, and `MWFB`.

---

## 3. Key Derivation Functions (KDF) & Domain Separation

### 3.1 Password-Based Stretching
1. **Default (`kdf_id = 1`) — PBKDF2-HMAC-SHA256 (RFC 8018 / NIST SP 800-132):**
   - Production default: **`600,000` iterations** (OWASP 2023+ recommendation for PBKDF2-HMAC-SHA256), output length `32` bytes (256 bits).
   - Validated bounds: `10,000 <= iterations <= 5,000,000` (configurable down to `10,000` for deterministic fast unit tests while rejecting weak/tampered headers below 10,000 or DoS headers above 5,000,000).
   - Executed via OpenSSL-backed `hashlib.pbkdf2_hmac("sha256", ...)`.
2. **Memory-Hard Option (`kdf_id = 2`) — Scrypt (RFC 7914):**
   - Production default: **`N = 32,768` ($2^{15}$), `r = 8`, `p = 1`** ($\approx 32\text{ MiB}$ RAM per derivation), output length `32` bytes.
   - Validated bounds: $N$ must be a power of 2 in `[1,024, 1,048,576]`, `1 <= r <= 32`, `1 <= p <= 16`, and total memory $128 \cdot r \cdot N \le 256\text{ MiB}$ (DoS OOM cap on untrusted headers).
   - Executed via OpenSSL-backed `cryptography.hazmat.primitives.kdf.scrypt.Scrypt` when installed, or Python stdlib OpenSSL-backed `hashlib.scrypt` when zero third-party packages are installed.

### 3.2 RFC 5869 HKDF-SHA256 Domain Separation
- **Vault v2 (`MWVAULT2`):** The 32-byte KDF output `master_key` is never passed raw to the AEAD cipher. Instead, a 32-byte domain-separated AEAD key is derived via RFC 5869 `hkdf_sha256`:
  $$K_{\text{AEAD}} = \text{HKDF-SHA256}\!\left(\text{IKM}=\text{master\_key},\; \text{salt}=\text{salt}_{16\text{B}},\; \text{info}=\texttt{"MWVAULT2-AEAD-KEY-v2|"} \,\|\, \text{bytes}([\text{version}, \text{cipher\_id}, \text{kdf\_id}])\right)$$
  Consequently, the same passphrase and salt produce cryptographically independent keys across cipher suites and KDF choices.
- **Vault v1 (`MWVAULT1`) & `ProjectPasswordGate`:** Uses `hkdf_expand` with disjoint labels (`MWVAULT1-ENC-KEY`, `MWVAULT1-MAC-KEY`, `MW-ACCESS-GATE-VERIFIER-v1`), ensuring zero cross-primitive key reuse.

---

## 4. CSPRNG & Nonce Uniqueness Proof

### 4.1 Entropy Source
All salts (128-bit) and nonces (96-bit) are generated strictly via `secrets.token_bytes()`, backed by the operating-system CSPRNG (`getrandom(2)` on Linux, `getentropy(2)` / `SecRandomCopyBytes` on macOS, `BCryptGenRandom` on Windows). Python's non-cryptographic Mersenne Twister (`random`) is never used for any cryptographic material.

### 4.2 Nonce Uniqueness Argument
Standard AES-256-GCM and RFC 8439 ChaCha20-Poly1305 suffer catastrophic confidentiality and authenticity loss if a single `(key, nonce)` pair is ever reused across two distinct messages. Under a fixed key with random 96-bit nonces, NIST SP 800-38D §8.3 bounds usage to $q \le 2^{32}$ encryptions so collision probability remains $\le 2^{-32}$.

In Multi-Writer Vault v2 (and Vault v1):
1. **Per-Encryption Fresh Salt & Nonce:** Every call to `encrypt_bytes()` draws an independent 128-bit random `salt` ($S \xleftarrow{\$} \{0,1\}^{128}$) AND an independent 96-bit random `nonce` ($N \xleftarrow{\$} \{0,1\}^{96}$).
2. **Single-Use Derived Key:** Because `salt` is mixed into PBKDF2/Scrypt and HKDF-Extract, each encryption derives a fresh 256-bit key $K_i$ bound to $S_i$. Two encryptions under the same passphrase collide on `(key, nonce)` ONLY if BOTH the 128-bit salt AND the 96-bit nonce collide simultaneously (or a 256-bit KDF output collides alongside the 96-bit nonce).
3. **Combined Collision Bound:** After $q$ independent encryptions under the same passphrase, the probability that any two invocations reuse $(S_i, N_i)$ is bounded by the birthday inequality over $128 + 96 = 224$ independent random bits:
   $$\Pr[\exists\, i < j : (S_i, N_i) = (S_j, N_j)] \le \frac{q(q - 1)}{2 \cdot 2^{224}} < \frac{q^2}{2^{225}}$$
   Even at $q = 2^{64}$ encryptions ($\approx 1.8 \times 10^{19}$ vault writes), the collision probability remains $< 2^{-97}$, overwhelmingly satisfying NIST SP 800-38D and RFC 8439 single-use nonce invariants without requiring mutable cross-machine counter state.
4. **Counter-Space Safety:** Within each ChaCha20-Poly1305 encryption, block counter `0` is reserved exclusively for Poly1305 one-time key generation (§2.6) and encryption begins at counter `1` (§2.8), with an explicit overflow check refusing messages exceeding $(2^{32}-1)\times 64$ bytes ($\approx 256\text{ GiB}$).

---

## 5. Key Lifecycle & Memory Hygiene

1. **Creation:** Passphrase bytes exist transiently in local function frames during `encrypt_bytes` / `decrypt_bytes`; no passphrase or derived symmetric key is ever written to disk, environment variables, logs, crash journals, or HealthBeacon diagnostics.
2. **Storage:** On-disk `.mwvault` files, `.mw_access.gate.json`, `.mw_access.vault`, and unpacked files are written atomically via `atomic_write_bytes(..., mode=0o600)` (temp-file write + `fsync` + `os.replace` + parent-directory `fsync`), preventing partial writes and restricting POSIX permissions to owner read/write.
3. **Passphrase Rotation:** Changing a project passphrase re-generates a fresh 128-bit salt, fresh 96-bit nonce, and re-encrypts the vault payload atomically, invalidating prior key material.
4. **Honest Python Runtime Limitation:** CPython `str` and `bytes` objects are immutable heap allocations managed by the garbage collector; user-space Python code cannot guarantee immediate deterministic RAM zeroization or prevent OS swap/hibernation paging. Mitigation requires pairing with OS full-disk encryption and encrypted swap (§7).

---

## 6. Official Known-Answer Test (KAT) & Tamper Verification Matrix

All primitives are continuously tested in `tests/test_waveU_crypto_kat_bootstrap_ci.py` and `tests/test_crypto_vectors.py`:

| Standard / RFC | Primitive | Verified Test Vectors |
|---|---|---|
| **NIST FIPS 180-4 / CAVP** | SHA-256 | Empty, `"abc"`, 448-bit, 896-bit, 1,000,000 × `'a'` |
| **IETF RFC 4231** | HMAC-SHA256 | Official Test Cases 1–4 (plus 5–7 in `test_crypto_vectors.py`) |
| **IETF RFC 6070 / NIST SP 800-132** | PBKDF2-HMAC-SHA256 | Official `c=1`, `c=2`, `c=4096`, long password/salt, and NUL-byte vectors |
| **IETF RFC 5869** | HKDF-SHA256 | Official Test Cases 1–3 + domain-separated key isolation |
| **IETF RFC 8439 §2.3.2** | ChaCha20 Block Function | Official 64-byte serialized state vector (`counter=1`) |
| **IETF RFC 8439 §2.4.2** | ChaCha20 Stream Cipher | Official 114-byte *"Ladies and Gentlemen of the class of '99..."* sunscreen vector |
| **IETF RFC 8439 §2.5.2** | Poly1305 One-Time MAC | Official *"Cryptographic Forum Research Group"* tag `a8061dc1305136c6c22b8baf0c0127a9` |
| **IETF RFC 8439 §2.8.2** | AEAD_CHACHA20_POLY1305 | Official sunscreen AEAD vector (`aad=50515253c0c1c2c3c4c5c6c7`, tag `1ae10b594f09e26a7e902ecbd0600691`) |
| **Exhaustive 1-Bit Tamper Suite** | Vault v2 AEAD | Flips bits across **every** region: header (magic/version/cipher/kdf/flags/cost/reserved), salt, nonce, external AAD, ciphertext, and 16-byte Poly1305/GCM tag — asserting **100% fail-closed rejection** |

---

## 7. Honest External-Audit Statement & OS Full-Disk Encryption Pairing

> **External Audit Disclosure:** Multi-Writer's cryptographic implementation is built on standardized algorithms (NIST FIPS 180-4, RFC 4231, RFC 5869, RFC 6070, RFC 7914, RFC 8439, NIST SP 800-38D) and verified internally against official Known-Answer Test (KAT) vectors, exhaustive single-bit tamper tests, cross-implementation differential checks, and static analysis. **It has NOT undergone an independent formal audit by a third-party cryptography consultancy.**
>
> KeystoneLock Vault v2 (`.mwvault`) and `ProjectPasswordGate` are designed as **defense-in-depth application-layer encryption** and MUST be paired with audited operating-system **Full-Disk Encryption (FDE)** for sensitive academic, clinical, legal, or regulated workloads.

### Recommended OS Full-Disk Encryption Pairing
- **Linux:** Enable **LUKS2 / `dm-crypt`** (`aes-xts-plain64`, 512-bit key, Argon2id PBKDF) with encrypted swap (`crypttab`) so unlocked working copies, temporary directories (`/tmp`), and swapped memory pages remain protected at rest.
- **Windows 10 / 11:** Enable **BitLocker Drive Encryption** (`XTS-AES-256` with TPM 2.0 + pre-boot PIN) and ensure unencrypted crash dumps / hibernation files are protected or disabled on shared hardware.
- **macOS (Apple Silicon / Intel):** Enable **FileVault** (`XTS-AES-128/256` backed by Secure Enclave hardware keys) in *System Settings → Privacy & Security → FileVault*.
- **Passphrase Entropy:** Use a high-entropy passphrase of at least **5–6 randomly drawn Diceware words** or **$\ge 16$ random mixed characters** stored in an audited offline password manager (e.g., KeePassXC).
