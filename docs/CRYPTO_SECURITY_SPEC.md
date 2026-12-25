# Multi-Writer Cryptographic & Security Architecture Specification

**Version:** 1.4.0 (Wave N2)  
**Scope:** Offline Desktop Studio (`multi_writer/core/vault_privacy.py`, `multi_writer/core/security.py`) & Air-Gapped Web Studio (`web_studio/src/wave_n_wizards_security.js`)  
**License:** MIT (Clean-Room Open Source; Zero GPL Dependencies)

---

## 1. Security Goals & Threat Model

Multi-Writer is engineered as a 100% offline-first, air-gapped writing studio for academic, clinical, legal, and literary manuscripts. Its cryptographic primitives protect manuscript confidentiality and integrity **at rest** and during **offline archive transfer** (`.mwvault`).

### In-Scope Protections
- **Offline Confidentiality:** Protects `.mwvault` archives and KeystoneLock at-rest encrypted projects against casual inspection, lost USB drives, or untrusted cloud backup sync folders when locked with a high-entropy passphrase.
- **Tamper Detection (Fail-Closed Integrity):** Any 1-bit modification to header fields, KDF iteration counts, salt, nonce, ciphertext, or authentication tag triggers an immediate fail-closed `VaultError` before any plaintext is released or unpacked.
- **Archive Safety:** Defends against Zip-Slip (`..`, absolute paths, symlinks, NUL bytes, case-colliding duplicates) and Zip-Bomb resource exhaustion (per-entry 100 MiB and total 500 MiB streaming byte ceilings) prior to promoting files out of isolated staging directories.
- **Zero Plaintext Password Persistence:** `ProjectPasswordGate` (`.mw_access.gate.json`) and Web Studio `KeystoneLock` store only salted, stretched PBKDF2-HMAC-SHA256 / HKDF verifiers — never raw passphrases.

### Explicitly Out of Scope
- **Compromised Endpoint / Privileged Attacker:** No user-space software can defend against a compromised OS kernel, root/Administrator attacker, hardware keylogger, or live RAM extraction while a project is unlocked.
- **Weak Passphrases:** Password-based encryption cannot compensate for short, dictionary, or reused passwords against offline GPU/ASIC brute-force attacks.
- **Network Transport Security:** Multi-Writer operates air-gapped by default (`StrictAirGapPolicy` locked on); it does not implement custom network transport protocols.

---

## 2. Binary Vault Format & Cipher Suites (`MWVAULT1`)

`ProjectVault` writes portable authenticated `.mwvault` files with a fixed 42-byte big-endian binary header (`struct.Struct(">8sBBI16s12s")`):

| Byte Offset | Size | Field | Description |
|---:|---:|---|---|
| `0..7` | 8 B | `magic` | ASCII `MWVAULT1` (legacy read-only compatibility retained for `MWV1` / `MWFB`) |
| `8` | 1 B | `version` | Format version (`1`) |
| `9` | 1 B | `cipher_id` | `1` = AES-256-GCM (preferred); `2` = Pure-stdlib SHA-256-CTR + HMAC-SHA256 |
| `10..13` | 4 B | `iterations` | `uint32` PBKDF2-HMAC-SHA256 iteration count (default `600,000`; enforced range `10,000..5,000,000`) |
| `14..29` | 16 B | `salt` | 128-bit cryptographic random salt per encryption |
| `30..41` | 12 B | `nonce` | 96-bit cryptographic random nonce per encryption |

### Cipher Suite 1 — AES-256-GCM (Primary AEAD)
- **Implementation:** OpenSSL-backed `cryptography.hazmat.primitives.ciphers.aead.AESGCM` when `cryptography` is installed.
- **Key Size:** 256-bit master key derived via PBKDF2-HMAC-SHA256.
- **Associated Authenticated Data (AAD):** The entire 42-byte binary header (`magic || version || cipher_id || iterations || salt || nonce`) is authenticated as GCM AAD, binding cipher selection and KDF parameters against downgrade tampering.
- **Payload:** `ciphertext || 16-byte GCM authentication tag`.

### Cipher Suite 2 — Pure-Stdlib Authenticated CTR (Encrypt-then-MAC Fallback)
- **Implementation:** Zero-dependency Python stdlib fallback used when `cryptography` is unavailable or explicitly bypassed (`prefer_aesgcm=False`).
- **Key Separation:** Independent 256-bit encryption (`enc_key`) and authentication (`mac_key`) subkeys derived via **RFC 5869 HKDF-Expand** (`hkdf_expand`) using distinct domain labels (`MWVAULT1-ENC-KEY` and `MWVAULT1-MAC-KEY`).
- **Keystream:** Counter-mode SHA-256 stream `SHA-256(enc_key || nonce || uint64_be(counter))` XORed with plaintext.
- **Authentication (Verify-Before-Decrypt):** 32-byte `HMAC-SHA256(mac_key, header || ciphertext)` prepended to ciphertext and verified in constant time via `hmac.compare_digest` **before** decrypting a single byte.

---

## 3. Key Derivation & RFC 5869 HKDF Domain Separation

### Password Stretching (PBKDF2-HMAC-SHA256)
- **Desktop (`ProjectVault` & `ProjectPasswordGate`):** `hashlib.pbkdf2_hmac("sha256", passphrase_utf8, salt_16b, iterations=600_000, dklen=32)`, meeting OWASP 2023+ PBKDF2-HMAC-SHA256 guidance.
- **Web Studio (`KeystoneLock`):** Uses browser-native Web Crypto `crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: 600000 }, ...)` with a pure-JavaScript constant-time PBKDF2-HMAC-SHA256 fallback for non-HTTPS local file contexts.

### RFC 5869 HKDF-SHA256 Domain Separation
`multi_writer/core/vault_privacy.py` implements pure-stdlib **RFC 5869 HKDF-SHA256**:
- `hkdf_extract(salt, ikm) -> PRK (32 B)` (RFC 5869 §2.2; defaults empty/`None` salt to 32 zero octets).
- `hkdf_expand(prk, info, length) -> OKM` (RFC 5869 §2.3; enforces `len(prk) >= 32` and `0 <= length <= 8,160`).
- `hkdf_sha256(ikm, length=32, *, salt=None, info=b"")` one-shot extract-and-expand wrapper.
- `derive_domain_subkeys(master_key, salt=None, *, context=b"MWVAULT1")` derives three cryptographically independent 256-bit subkeys with disjoint context labels:
  - `encryption_key`: `info = context + b":enc"`
  - `mac_key`: `info = context + b":mac"`
  - `verifier_key`: `info = context + b":verifier"`

`ProjectVault._derive_etm_subkeys` uses `hkdf_expand(master_key, b"MWVAULT1-ENC-KEY", 32)` and `hkdf_expand(master_key, b"MWVAULT1-MAC-KEY", 32)`, while `ProjectPasswordGate._compute_verifier` derives its stored verifier via `hkdf_expand(dk, b"MW-ACCESS-GATE-VERIFIER-v1", 32)`. Subkeys are never reused across encryption, MAC, or password verification domains.

---

## 4. CSPRNG Sources & Nonce Uniqueness

- **Desktop CSPRNG:** All salts (128-bit) and nonces (96-bit) are generated exclusively via Python's `secrets.token_bytes()`, backed by the operating system CSPRNG (`getrandom(2)` / `/dev/urandom` on Linux, `SecRandomCopyBytes` / `getentropy` on macOS, `BCryptGenRandom` on Windows). `random` is never used for cryptographic material.
- **Web Studio CSPRNG:** Uses `crypto.getRandomValues(new Uint8Array(16))` whenever Web Crypto is present.
- **Nonce Uniqueness Invariant:** Every call to `ProjectVault.encrypt_bytes()` generates BOTH a fresh 128-bit random `salt` AND a fresh 96-bit random `nonce`. Because a unique 256-bit master key is derived per salt, every vault encryption uses an effectively single-use `(key, nonce)` pair, eliminating AES-GCM 96-bit random-nonce birthday collision hazards across arbitrarily many saves or exports.

---

## 5. Official Cryptographic Standard Test Vectors

All primitives are continuously verified against official published test vectors in `tests/test_crypto_vectors.py`:

| Standard | Primitive | Verified Vectors |
|---|---|---|
| **FIPS 180-4 / NIST CAVP** | SHA-256 | Empty (`""`), `"abc"`, 448-bit message, 896-bit message, 1,000,000 × `'a'` |
| **RFC 4231** | HMAC-SHA256 | Official Test Cases 1–7 (including truncation and >block-size 131-byte keys) |
| **RFC 6070 / RFC 7914** | PBKDF2-HMAC-SHA256 | Official 1, 2, and 4,096 iteration vectors + NUL-byte password/salt vector |
| **RFC 5869** | HKDF-SHA256 | Official Test Cases 1–3 (basic, 80-byte inputs / 82-byte OKM, zero-length/`None` salt & info) |
| **Differential Cross-Check** | SHA-256 & HMAC-SHA256 | 1,000 randomized inputs verifying independent pure-Python implementation against OpenSSL-backed `hashlib`/`hmac` (plus external CLI verification when installed) |

---

## 6. Memory Hygiene & Runtime Limitations

- **Atomic `0o600` File I/O:** Encrypted vaults, password gate records, decrypted files, and WAL backups are written via `atomic_write_bytes(..., mode=0o600)` using temp-file `fsync`, atomic `os.replace`, and parent-directory `fsync`.
- **Honest Python/JS Runtime Limitation:** Both CPython (`bytes`, `str`) and JavaScript (`string`) allocate immutable managed objects that may persist in process memory, garbage-collector arenas, or OS swap/hibernation files until reclaimed by the runtime or OS. Multi-Writer mitigates exposure by keeping passphrases and derived keys strictly scoped to local function frames and never writing passphrases to logs, crash journals, or diagnostics exports, **but cannot guarantee deterministic in-place RAM zeroization**.

---

## 7. Honest External-Audit Caveat

> **Important Disclosure:** Multi-Writer's cryptographic code has been verified internally against official NIST/RFC test vectors, cross-implementation differential testing, automated unit/fuzz suites, and Bandit SAST static analysis. **It has NOT undergone an independent formal audit by an external third-party cryptography firm.**  
>
> For regulated clinical cohorts, institutional compliance, or high-adversary threat models, treat `.mwvault` and `KeystoneLock` as defense-in-depth application encryption and always pair them with audited operating-system full-disk encryption and institutional key management.

---

## 8. OS Full-Disk Encryption (FDE) & Operational Pairing Guidance

Pair Multi-Writer vaults with native OS full-disk encryption to protect swap space, OS temporary directories, search indexes, and unlocked working trees:

- **Windows 10 / 11:** Enable **BitLocker Drive Encryption** (AES-XTS-256 with TPM 2.0 + PIN) and disable unencrypted hibernation files on shared workstations.
- **macOS 13+:** Enable **FileVault 2** (XTS-AES-128/256 with Secure Enclave) in *System Settings → Privacy & Security → FileVault*.
- **Linux:** Use **LUKS2 / dm-crypt** (`aes-xts-plain64`, 512-bit key) with encrypted swap (`crypttab`).
- **Passphrase Guidance:** Use a randomly generated passphrase of at least **5–6 Diceware words** or **>= 16 random mixed characters** (~65–85+ bits of entropy) stored in an audited offline password manager (e.g. KeePassXC).
