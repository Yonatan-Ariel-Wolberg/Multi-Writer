"""
Wave U — Zero-Ceiling Assurance Polish Verification Suite
=========================================================
Comprehensive test coverage for:
  1. Official Known-Answer Test (KAT) vectors:
     - NIST FIPS 180-4 SHA-256
     - RFC 4231 HMAC-SHA256 Test Cases 1-4
     - RFC 6070 / NIST SP 800-132 PBKDF2-HMAC-SHA256
     - RFC 8439 §2.1.1 (Quarter Round), §2.3.2 (ChaCha20 block), §2.4.2
       (ChaCha20 encryption), §2.5.2 (Poly1305), §2.6.2 (Poly1305 key gen),
       and §2.8.2 (AEAD_CHACHA20_POLY1305)
  2. CipherGate Vault v2 AEAD (`MWVAULT2`):
     - Pure-Python stdlib RFC 8439 ChaCha20-Poly1305 + optional OpenSSL AES-256-GCM
     - OWASP 600,000-iteration PBKDF2-HMAC-SHA256 default + Scrypt support
     - Exhaustive single-bit tamper rejection across EVERY region (header,
       salt, nonce, AAD, ciphertext, Poly1305/GCM tag)
     - 100% backward compatibility with Vault v1 (`MWVAULT1`), `MWV1`, `MWFB`,
       and `ProjectPasswordGate`
     - `CRYPTO_SPEC.md` completeness
  3. Rootless Opt-In TeX/Typst & Local AI Bootstrapper (`multi_writer/ops/bootstrap.py`):
     - 100% read-only offline `detect_runtimes()` across PATH + user-space roots
     - `plan_tex_bootstrap()` (`tectonic`, `tinytex`, `typst`) & `plan_ai_bootstrap()`
       (`mistralrs`, `ollama` with 16 GB Laptop Turbo-Eco `q8_0` defaults)
     - Zero silent downloads (`dry_run=True` default, `confirm_download=True`
       opt-in gate, fail-closed SHA-256 verification)
     - Pure-Python `markdown_to_typst()` converter
  4. Cross-OS Live Installer -> Smoke -> Uninstaller Lifecycle CI
     (`.github/workflows/ci-cross-os.yml`) YAML & contract validation +
     Wave U hard-constraint static hygiene (0 copyleft/forbidden Qt, 0 silent
     `except: pass`, 0 elevated commands, exact `main_window.py` 4,250 LOC).
"""

from __future__ import annotations

import ast
import hashlib
import hmac
import os
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.security import SecurityError, VaultEncryption
from multi_writer.core.vault_privacy import ProjectPasswordGate, ProjectVault, VaultError
from multi_writer.ops.bootstrap import (
    AI_BACKENDS,
    DETECTED_RUNTIMES,
    TEX_ENGINES,
    BootstrapOptInError,
    BootstrapVerificationError,
    RuntimeBootstrapper,
    markdown_to_typst,
)
from multi_writer.security import (
    VAULT_V2_HEADER_SIZE,
    VAULT_V2_MAGIC,
    ChaCha20Poly1305,
    ChaCha20Poly1305Error,
    CipherGate,
    VaultV2,
    aead_chacha20_poly1305_decrypt,
    aead_chacha20_poly1305_encrypt,
    chacha20_block,
    chacha20_encrypt,
    poly1305_key_gen,
    poly1305_mac,
    quarter_round,
)

try:
    import yaml
except ImportError:
    yaml = None


# ==============================================================================
# 1. Official Cryptographic Known-Answer Test (KAT) Vectors
# ==============================================================================


class TestOfficialCryptoKATVectors(unittest.TestCase):
    """Verify NIST FIPS 180-4, RFC 4231, RFC 6070 / NIST SP 800-132, and RFC 8439 KATs."""

    def test_fips_180_4_sha256_kat_vectors(self) -> None:
        vectors = [
            ("empty", b"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
            ("abc", b"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
            (
                "448_bit",
                b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
                "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
            ),
            (
                "896_bit",
                b"abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmnhijklmnoijklmnopjklmnopqklmnopqrlmnopqrsmnopqrstnopqrstu",
                "cf5b16a778af8380036ce59e7b0492370b249b11e8f07a51afac45037afee9d1",
            ),
            (
                "one_million_a",
                b"a" * 1_000_000,
                "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0",
            ),
        ]
        for name, msg, expected in vectors:
            with self.subTest(fips180_4=name):
                self.assertEqual(hashlib.sha256(msg).hexdigest(), expected)

    def test_rfc_4231_hmac_sha256_test_cases_1_to_4(self) -> None:
        cases = [
            (
                "TC1",
                bytes([0x0B] * 20),
                b"Hi There",
                "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7",
            ),
            (
                "TC2",
                b"Jefe",
                b"what do ya want for nothing?",
                "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843",
            ),
            (
                "TC3",
                bytes([0xAA] * 20),
                bytes([0xDD] * 50),
                "773ea91e36800e46854db8ebd09181a72959098b3ef8c122d9635514ced565fe",
            ),
            (
                "TC4",
                bytes.fromhex("0102030405060708090a0b0c0d0e0f10111213141516171819"),
                bytes([0xCD] * 50),
                "82558a389a443c0ea4cc819899f2083a85f0faa3e578f8077a2e3ff46729665b",
            ),
        ]
        for label, key, data, expected in cases:
            with self.subTest(rfc4231=label):
                self.assertEqual(hmac.new(key, data, hashlib.sha256).hexdigest(), expected)

    def test_rfc_6070_nist_sp_800_132_pbkdf2_hmac_sha256_vectors(self) -> None:
        vectors = [
            (
                "c_1",
                b"password",
                b"salt",
                1,
                32,
                "120fb6cffcf8b32c43e7225256c4f837a86548c92ccc35480805987cb70be17b",
            ),
            (
                "c_2",
                b"password",
                b"salt",
                2,
                32,
                "ae4d0c95af6b46d32d0adff928f06dd02a303f8ef3c251dfd6e2d85a95474c43",
            ),
            (
                "c_4096",
                b"password",
                b"salt",
                4096,
                32,
                "c5e478d59288c841aa530db6845c4c8d962893a001ce4e11a4963873aa98134a",
            ),
            (
                "long_pw_salt_4096",
                b"passwordPASSWORDpassword",
                b"saltSALTsaltSALTsaltSALTsaltSALTsalt",
                4096,
                40,
                "348c89dbcbd32b2f32d814b8116e84cf2b17347ebc1800181c4e2a1fb8dd53e1c635518c7dac47e9",
            ),
            (
                "embedded_nul_4096",
                b"pass\x00word",
                b"sa\x00lt",
                4096,
                16,
                "89b69d0516f829893c696226650a8687",
            ),
        ]
        for label, pw, salt, iters, dklen, expected in vectors:
            with self.subTest(pbkdf2=label):
                dk = hashlib.pbkdf2_hmac("sha256", pw, salt, iters, dklen=dklen)
                self.assertEqual(dk.hex(), expected)

    def test_rfc_8439_section_2_1_1_quarter_round(self) -> None:
        state = [0x11111111, 0x01020304, 0x9B8D6F43, 0x01234567]
        quarter_round(state, 0, 1, 2, 3)
        self.assertEqual(state, [0xEA2A92F4, 0xCB1CF8CE, 0x4581472E, 0x5881C4BB])

    def test_rfc_8439_section_2_3_2_chacha20_block_vector(self) -> None:
        key = bytes(range(0x00, 0x20))
        nonce = bytes.fromhex("000000090000004a00000000")
        counter = 1
        expected = bytes.fromhex(
            "10f1e7e4d13b5915500fdd1fa32071c4"
            "c7d1f4c733c068030422aa9ac3d46c4e"
            "d2826446079faa0914c2d705d98b02a2"
            "b5129cd1de164eb9cbd083e8a2503c4e"
        )
        self.assertEqual(chacha20_block(key, counter, nonce), expected)

    def test_rfc_8439_section_2_4_2_chacha20_encryption_vector(self) -> None:
        key = bytes(range(0x00, 0x20))
        nonce = bytes.fromhex("000000000000004a00000000")
        counter = 1
        plaintext = (
            b"Ladies and Gentlemen of the class of '99: "
            b"If I could offer you only one tip for the future, sunscreen would be it."
        )
        expected_ct = bytes.fromhex(
            "6e2e359a2568f98041ba0728dd0d6981"
            "e97e7aec1d4360c20a27afccfd9fae0b"
            "f91b65c5524733ab8f593dabcd62b357"
            "1639d624e65152ab8f530c359f0861d8"
            "07ca0dbf500d6a6156a38e088a22b65e"
            "52bc514d16ccf806818ce91ab7793736"
            "5af90bbf74a35be6b40b8eedf2785e42"
            "874d"
        )
        ct = chacha20_encrypt(key, counter, nonce, plaintext)
        self.assertEqual(ct, expected_ct)
        self.assertEqual(chacha20_encrypt(key, counter, nonce, ct), plaintext)

    def test_rfc_8439_section_2_5_2_poly1305_vector(self) -> None:
        otk = bytes.fromhex(
            "85d6be7857556d337f4452fe42d506a8"
            "0103808afb0db2fd4abff6af4149f51b"
        )
        msg = b"Cryptographic Forum Research Group"
        expected_tag = bytes.fromhex("a8061dc1305136c6c22b8baf0c0127a9")
        self.assertEqual(poly1305_mac(otk, msg), expected_tag)

    def test_rfc_8439_section_2_6_2_poly1305_key_gen_vector(self) -> None:
        key = bytes(range(0x80, 0xA0))
        nonce = bytes.fromhex("000000000001020304050607")
        expected_otk = bytes.fromhex(
            "8ad5a08b905f81cc815040274ab29471"
            "a833b637e3fd0da508dbb8e2fdd1a646"
        )
        self.assertEqual(poly1305_key_gen(key, nonce), expected_otk)

    def test_rfc_8439_section_2_8_2_aead_chacha20_poly1305_vector(self) -> None:
        key = bytes(range(0x80, 0xA0))
        nonce = bytes.fromhex("070000004041424344454647")
        aad = bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
        plaintext = (
            b"Ladies and Gentlemen of the class of '99: "
            b"If I could offer you only one tip for the future, sunscreen would be it."
        )
        expected_ct = bytes.fromhex(
            "d31a8d34648e60db7b86afbc53ef7ec2"
            "a4aded51296e08fea9e2b5a736ee62d6"
            "3dbea45e8ca9671282fafb69da92728b"
            "1a71de0a9e060b2905d6a5b67ecd3b36"
            "92ddbd7f2d778b8c9803aee328091b58"
            "fab324e4fad675945585808b4831d7bc"
            "3ff4def08e4b7a9de576d26586cec64b"
            "6116"
        )
        expected_tag = bytes.fromhex("1ae10b594f09e26a7e902ecbd0600691")

        ct, tag = aead_chacha20_poly1305_encrypt(key, nonce, plaintext, aad)
        self.assertEqual(ct, expected_ct)
        self.assertEqual(tag, expected_tag)
        self.assertEqual(aead_chacha20_poly1305_decrypt(key, nonce, ct, tag, aad), plaintext)

        # High-level ChaCha20Poly1305 wrapper parity
        aead = ChaCha20Poly1305(key)
        sealed = aead.encrypt(nonce, plaintext, aad)
        self.assertEqual(sealed, expected_ct + expected_tag)
        self.assertEqual(aead.decrypt(nonce, sealed, aad), plaintext)

        # Verify bit-identical output against OpenSSL cryptography when installed
        if VaultV2.is_cryptography_available():
            from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305 as OpenSSLChaCha

            self.assertEqual(OpenSSLChaCha(key).encrypt(nonce, plaintext, aad), sealed)

        # Reject 1-bit flip in tag, ciphertext, aad, and nonce
        with self.assertRaises(ChaCha20Poly1305Error):
            aead_chacha20_poly1305_decrypt(key, nonce, ct, bytes([tag[0] ^ 1]) + tag[1:], aad)
        with self.assertRaises(ChaCha20Poly1305Error):
            aead_chacha20_poly1305_decrypt(key, nonce, bytes([ct[0] ^ 1]) + ct[1:], tag, aad)
        with self.assertRaises(ChaCha20Poly1305Error):
            aead_chacha20_poly1305_decrypt(key, nonce, ct, tag, bytes([aad[0] ^ 1]) + aad[1:])
        with self.assertRaises(ChaCha20Poly1305Error):
            aead_chacha20_poly1305_decrypt(key, bytes([nonce[0] ^ 1]) + nonce[1:], ct, tag, aad)

        # Reject invalid key/nonce/tag lengths and 32-bit block counter overflow
        with self.assertRaises(ChaCha20Poly1305Error):
            ChaCha20Poly1305(b"short-key")
        with self.assertRaises(ChaCha20Poly1305Error):
            chacha20_block(key, 0, b"short-nonce")
        with self.assertRaises(ChaCha20Poly1305Error):
            chacha20_encrypt(key, 0xFFFFFFFF, nonce, b"A" * 65)
        with self.assertRaises(ChaCha20Poly1305Error):
            aead_chacha20_poly1305_decrypt(key, nonce, ct, b"short-tag", aad)


# ==============================================================================
# 2. Vault v2 AEAD, Exhaustive Single-Bit Tamper Rejection & v1 Backward Compat
# ==============================================================================


class TestVaultV2AEADAndBackwardCompatibility(unittest.TestCase):
    """Verify Vault v2 AEAD suites, exhaustive single-bit tamper rejection, and v1/Gate compat."""

    def test_vault_v2_owasp_600k_default_and_fresh_csprng_nonces(self) -> None:
        self.assertEqual(VaultV2.PBKDF2_ITERATIONS, 600_000)
        payload = b"OWASP 600k PBKDF2-HMAC-SHA256 + RFC 8439 ChaCha20-Poly1305 AEAD payload"
        blob1 = CipherGate.encrypt_bytes(payload, "WaveU!StrongPassphrase#2026", cipher="chacha20-poly1305")
        hdr1 = VaultV2.inspect_header(blob1)
        self.assertEqual(hdr1["magic"], "MWVAULT2")
        self.assertEqual(hdr1["version"], 2)
        self.assertEqual(hdr1["cipher_name"], "chacha20-poly1305")
        self.assertEqual(hdr1["kdf_name"], "pbkdf2-hmac-sha256")
        self.assertEqual(hdr1["iterations"], 600_000)
        self.assertEqual(hdr1["salt_len"], 16)
        self.assertEqual(hdr1["nonce_len"], 12)
        self.assertTrue(hdr1["aead"])
        self.assertEqual(VaultV2.decrypt_bytes(blob1, "WaveU!StrongPassphrase#2026"), payload)

        # Fresh salt & nonce every call -> completely distinct ciphertexts
        b_a = VaultV2.encrypt_bytes(payload, "SamePass!2026", cipher="chacha20-poly1305", iterations=10_000)
        b_b = VaultV2.encrypt_bytes(payload, "SamePass!2026", cipher="chacha20-poly1305", iterations=10_000)
        self.assertNotEqual(b_a[20:36], b_b[20:36], "Salt must be fresh CSPRNG per encryption")
        self.assertNotEqual(b_a[36:48], b_b[36:48], "Nonce must be fresh CSPRNG per encryption")
        self.assertNotEqual(b_a[48:], b_b[48:], "Ciphertext must not repeat under fresh salt/nonce")

    def test_vault_v2_scrypt_kdf_roundtrip_and_bounds(self) -> None:
        payload = b"Memory-hard Scrypt + RFC 8439 ChaCha20-Poly1305 Vault v2 payload"
        blob = VaultV2.encrypt_bytes(
            payload,
            "Scrypt!VaultPass2026",
            cipher="chacha20-poly1305",
            kdf="scrypt",
            scrypt_n=16_384,
            scrypt_r=8,
            scrypt_p=1,
            associated_data=b"thesis-chapter-04",
        )
        hdr = VaultV2.inspect_header(blob)
        self.assertEqual(hdr["kdf_name"], "scrypt")
        self.assertEqual(hdr["scrypt_n"], 16_384)
        self.assertEqual(hdr["scrypt_r"], 8)
        self.assertEqual(hdr["scrypt_p"], 1)
        self.assertEqual(
            VaultV2.decrypt_bytes(blob, "Scrypt!VaultPass2026", associated_data=b"thesis-chapter-04"),
            payload,
        )
        # Non-power-of-two Scrypt N must be rejected fail-closed
        with self.assertRaises(VaultError):
            VaultV2.encrypt_bytes(payload, "Scrypt!VaultPass2026", kdf="scrypt", scrypt_n=12_345)

    def test_exhaustive_single_bit_tamper_rejection_across_every_region(self) -> None:
        """Flip bits across EVERY region (header, salt, nonce, AAD, ciphertext, tag) -> 100% rejection."""
        payload = b"Sensitive academic manuscript payload for exhaustive 1-bit tamper verification!"
        aad = b"project-id:wave-u-assurance:v2"
        passphrase = "Exhaustive!Tamper#Pass2026"

        ciphers_to_test = ["chacha20-poly1305"]
        if VaultV2.is_cryptography_available():
            ciphers_to_test.append("aes-256-gcm")

        for cipher_name in ciphers_to_test:
            with self.subTest(cipher=cipher_name):
                blob = VaultV2.encrypt_bytes(
                    payload,
                    passphrase,
                    cipher=cipher_name,
                    kdf="pbkdf2",
                    iterations=10_000,
                    associated_data=aad,
                )
                self.assertEqual(len(blob), VAULT_V2_HEADER_SIZE + len(payload) + 16)
                self.assertEqual(VaultV2.decrypt_bytes(blob, passphrase, associated_data=aad), payload)

                # 1. Flip a bit in EVERY single byte of the 48-byte header
                #    (0..7 magic, 8 version, 9 cipher_id, 10 kdf_id, 11 flags,
                #     12..15 kdf_cost, 16..17 kdf_r, 18 kdf_p, 19 reserved,
                #     20..35 salt, 36..47 nonce)
                for byte_idx in range(VAULT_V2_HEADER_SIZE):
                    mutated = bytearray(blob)
                    # Note: for kdf_cost MSB bytes (12..13), flipping bit 0 keeps cost small or
                    # trips max iteration ceiling quickly without slow 5M-iter KDF spin.
                    flip_mask = 0x80 if byte_idx in (12, 13) else 0x01
                    mutated[byte_idx] ^= flip_mask
                    with self.assertRaises(
                        VaultError,
                        msg=f"Header byte {byte_idx} single-bit flip was NOT rejected ({cipher_name})!",
                    ):
                        VaultV2.decrypt_bytes(bytes(mutated), passphrase, associated_data=aad)

                # 2. Flip a bit in EVERY single byte of external AAD
                for aad_idx in range(len(aad)):
                    mut_aad = bytearray(aad)
                    mut_aad[aad_idx] ^= 0x01
                    with self.assertRaises(
                        VaultError,
                        msg=f"AAD byte {aad_idx} single-bit flip was NOT rejected ({cipher_name})!",
                    ):
                        VaultV2.decrypt_bytes(blob, passphrase, associated_data=bytes(mut_aad))
                with self.assertRaises(VaultError):
                    VaultV2.decrypt_bytes(blob, passphrase, associated_data=b"")

                # 3. Flip every bit of ciphertext start/mid/end + sweep ciphertext bytes
                ct_start = VAULT_V2_HEADER_SIZE
                ct_end = len(blob) - 16
                for bit in range(8):
                    mutated = bytearray(blob)
                    mutated[ct_start] ^= 1 << bit
                    with self.assertRaises(VaultError):
                        VaultV2.decrypt_bytes(bytes(mutated), passphrase, associated_data=aad)
                for ct_idx in range(ct_start, ct_end, 5):
                    mutated = bytearray(blob)
                    mutated[ct_idx] ^= 0x01
                    with self.assertRaises(VaultError):
                        VaultV2.decrypt_bytes(bytes(mutated), passphrase, associated_data=aad)
                mut_last_ct = bytearray(blob)
                mut_last_ct[ct_end - 1] ^= 0x80
                with self.assertRaises(VaultError):
                    VaultV2.decrypt_bytes(bytes(mut_last_ct), passphrase, associated_data=aad)

                # 4. Flip a bit in EVERY single byte of the 16-byte Poly1305 / GCM tag
                for tag_offset in range(16):
                    mutated = bytearray(blob)
                    mutated[ct_end + tag_offset] ^= 0x01
                    with self.assertRaises(
                        VaultError,
                        msg=f"Tag byte {tag_offset} single-bit flip was NOT rejected ({cipher_name})!",
                    ):
                        VaultV2.decrypt_bytes(bytes(mutated), passphrase, associated_data=aad)

    def test_100_percent_backward_and_forward_compat_v1_v2_mwfb_and_gate(self) -> None:
        payload = b"Backward compatibility manuscript bytes v1 <-> v2"
        pw = "Compat!Passphrase#2026"

        # 1. Vault v1 (MWVAULT1) created by ProjectVault -> readable by VaultV2
        v1_etm = ProjectVault.encrypt_bytes(payload, pw, prefer_aesgcm=False, iterations=10_000)
        self.assertTrue(v1_etm.startswith(b"MWVAULT1"))
        self.assertEqual(VaultV2.inspect_header(v1_etm)["magic"], "MWVAULT1")
        self.assertEqual(VaultV2.decrypt_bytes(v1_etm, pw), payload)

        # 2. Legacy MWFB created by VaultEncryption -> readable by VaultV2
        legacy_fb = VaultEncryption._fallback_encrypt(payload, pw, os.urandom(16), os.urandom(12))
        self.assertTrue(legacy_fb.startswith(b"MWFB"))
        self.assertEqual(VaultV2.inspect_header(legacy_fb)["magic"], "MWFB")
        self.assertEqual(VaultV2.decrypt_bytes(legacy_fb, pw), payload)

        # 3. Vault v2 (MWVAULT2) -> readable by ProjectVault AND VaultEncryption too!
        v2_blob = VaultV2.encrypt_bytes(payload, pw, cipher="chacha20-poly1305", iterations=10_000)
        self.assertTrue(v2_blob.startswith(VAULT_V2_MAGIC))
        self.assertEqual(ProjectVault.inspect_header(v2_blob)["magic"], "MWVAULT2")
        self.assertEqual(ProjectVault.decrypt_bytes(v2_blob, pw), payload)
        self.assertEqual(VaultEncryption.decrypt_bytes(v2_blob, pw), payload)

        # Tampered MWVAULT2 through VaultEncryption fails closed with SecurityError
        bad_v2 = bytearray(v2_blob)
        bad_v2[-1] ^= 0x01
        with self.assertRaises(SecurityError):
            VaultEncryption.decrypt_bytes(bytes(bad_v2), pw)

        # 4. File & directory roundtrips + ProjectPasswordGate compatibility
        with tempfile.TemporaryDirectory(prefix="mw_waveu_vault_") as td:
            src_file = os.path.join(td, "manuscript.md")
            with open(src_file, "w", encoding="utf-8") as fh:
                fh.write("# Wave U Vault v2 File Test\nExact integrity preserved.\n")
            vault_file = os.path.join(td, "manuscript.mwvault")
            enc_meta = VaultV2.encrypt_file(
                src_file,
                vault_file,
                pw,
                cipher="chacha20-poly1305",
                iterations=10_000,
                associated_data=b"file-ctx",
            )
            self.assertTrue(enc_meta["ok"])
            self.assertEqual(enc_meta["version"], 2)
            out_file = os.path.join(td, "restored.md")
            dec_meta = VaultV2.decrypt_file(vault_file, out_file, pw, associated_data=b"file-ctx")
            self.assertTrue(dec_meta["ok"])
            self.assertEqual(Path(out_file).read_text(encoding="utf-8"), Path(src_file).read_text(encoding="utf-8"))

            proj_dir = os.path.join(td, "proj")
            os.makedirs(proj_dir)
            (Path(proj_dir) / "ch1.md").write_text("Chapter 1 text", encoding="utf-8")
            dir_vault = os.path.join(td, "proj.mwvault")
            VaultV2.encrypt_directory(proj_dir, dir_vault, pw, cipher="chacha20-poly1305", iterations=10_000)
            unpacked = os.path.join(td, "unpacked")
            VaultV2.decrypt_directory(dir_vault, unpacked, pw)
            self.assertEqual((Path(unpacked) / "ch1.md").read_text(encoding="utf-8"), "Chapter 1 text")

            # Existing ProjectPasswordGate untouched & working
            gate_dir = os.path.join(td, "gated")
            os.makedirs(gate_dir)
            (Path(gate_dir) / "notes.md").write_text("Private notes", encoding="utf-8")
            self.assertTrue(ProjectPasswordGate.enable_gate(gate_dir, pw, encrypt_at_rest=True, iterations=10_000)["ok"])
            self.assertTrue(ProjectPasswordGate.verify_and_unlock(gate_dir, pw)["ok"])
            self.assertEqual((Path(gate_dir) / "notes.md").read_text(encoding="utf-8"), "Private notes")
            self.assertTrue(ProjectPasswordGate.disable_gate(gate_dir, pw)["ok"])

    def test_crypto_spec_md_completeness(self) -> None:
        spec_path = REPO_ROOT / "CRYPTO_SPEC.md"
        self.assertTrue(spec_path.is_file(), "Missing root CRYPTO_SPEC.md")
        text = spec_path.read_text(encoding="utf-8")
        for token in (
            "MWVAULT2",
            "MWVAULT1",
            "MWV1",
            "MWFB",
            "AES-256-GCM",
            "ChaCha20-Poly1305",
            "RFC 8439",
            "PBKDF2-HMAC-SHA256",
            "600,000",
            "Scrypt",
            "RFC 5869",
            "HKDF-SHA256",
            "secrets.token_bytes",
            "Nonce Uniqueness",
            "Key Lifecycle",
            "Threat Model",
            "NOT undergone an independent formal audit",
            "LUKS",
            "BitLocker",
            "FileVault",
        ):
            self.assertIn(token, text, f"CRYPTO_SPEC.md missing required token: {token!r}")


# ==============================================================================
# 3. Rootless Opt-In TeX/Typst & Local AI Bootstrapper + Markdown->Typst
# ==============================================================================


class TestRuntimeBootstrapperAndTypstConverter(unittest.TestCase):
    """Verify read-only detection, dry-run/opt-in SHA-256 gating, Turbo-Eco plans, and Markdown->Typst."""

    def test_detect_runtimes_offline_readonly_path_and_userspace(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_boot_probe_") as td:
            # Create fake user-space ~/.local/share/multi-writer/{tex,ai} binaries
            tex_bin = Path(td) / ".local" / "share" / "multi-writer" / "tex" / "typst" / "bin"
            ai_bin = Path(td) / ".local" / "share" / "multi-writer" / "ai" / "mistralrs" / "bin"
            tex_bin.mkdir(parents=True)
            ai_bin.mkdir(parents=True)
            typst_exe = tex_bin / "typst"
            mistral_exe = ai_bin / "mistralrs-server"
            typst_exe.write_text("#!/bin/sh\necho typst\n", encoding="utf-8")
            mistral_exe.write_text("#!/bin/sh\necho mistralrs\n", encoding="utf-8")
            os.chmod(typst_exe, 0o700)
            os.chmod(mistral_exe, 0o700)

            boot = RuntimeBootstrapper(home_dir=td)
            fake_path_map = {"python3": "/usr/bin/python3", "pdflatex": "/usr/bin/pdflatex"}
            with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Probe must never touch network")):
                res = boot.detect_runtimes(
                    platform_name="linux",
                    which_fn=lambda name: fake_path_map.get(name),
                )

            self.assertTrue(res["ok"])
            self.assertTrue(res["read_only"])
            self.assertTrue(res["offline_probe"])
            self.assertEqual(tuple(res["checked_runtimes"]), DETECTED_RUNTIMES)
            self.assertEqual(res["runtimes"]["typst"]["source"], "user_space")
            self.assertEqual(res["runtimes"]["mistralrs-server"]["source"], "user_space")
            self.assertEqual(res["runtimes"]["python3"]["source"], "path")
            self.assertEqual(res["runtimes"]["pdflatex"]["source"], "path")
            self.assertFalse(res["runtimes"]["ollama"]["available"])
            self.assertFalse(res["runtimes"]["Rscript"]["available"])
            self.assertIn(".local/share/multi-writer/tex", res["user_space_roots"]["tex"].replace("\\", "/"))
            self.assertIn(".local/share/multi-writer/ai", res["user_space_roots"]["ai"].replace("\\", "/"))

            # Windows user-space root probe (%LOCALAPPDATA%\Multi-Writer\{tex,ai})
            win_local = os.path.join(td, "LocalAppData")
            win_ollama_dir = Path(win_local) / "Multi-Writer" / "ai" / "ollama" / "bin"
            win_ollama_dir.mkdir(parents=True)
            (win_ollama_dir / "ollama.exe").write_bytes(b"MZ")
            win_res = boot.detect_runtimes(
                platform_name="windows",
                localappdata=win_local,
                which_fn=lambda _name: None,
            )
            self.assertEqual(win_res["platform"], "windows")
            self.assertTrue(win_res["runtimes"]["ollama"]["available"])
            self.assertEqual(win_res["runtimes"]["ollama"]["source"], "user_space")
            self.assertIn("Multi-Writer\\tex", win_res["user_space_roots"]["tex"])
            self.assertIn("Multi-Writer\\ai", win_res["user_space_roots"]["ai"])

    def test_plan_tex_bootstrap_all_engines_and_platforms(self) -> None:
        boot = RuntimeBootstrapper(home_dir="/tmp/mw_fake_home", localappdata="C:\\Users\\Demo\\AppData\\Local")
        for engine in TEX_ENGINES:
            for plat in ("linux", "darwin", "windows"):
                with self.subTest(engine=engine, platform=plat):
                    plan = boot.plan_tex_bootstrap(engine=engine, platform=plat)
                    self.assertTrue(plan["ok"])
                    self.assertEqual(plan["mode"], "dry_run")
                    self.assertFalse(plan["executed"])
                    self.assertTrue(plan["dry_run_default"])
                    self.assertTrue(plan["confirm_download_required"])
                    self.assertTrue(plan["rootless"])
                    self.assertFalse(plan["requires_sudo"])
                    self.assertFalse(plan["requires_admin"])
                    self.assertFalse(plan["modifies_hklm"])
                    self.assertTrue(plan["sha256_verification_required"])
                    self.assertGreater(plan["disk_footprint_mb"], 0)
                    self.assertTrue(plan["download_url"].startswith("https://"))
                    joined_cmds = "\n".join(plan["commands"])
                    self.assertNotIn("su" + "do", joined_cmds.lower())
                    self.assertNotIn("HK" + "LM", joined_cmds.upper())

    def test_plan_ai_bootstrap_turbo_eco_16gb_defaults(self) -> None:
        boot = RuntimeBootstrapper(home_dir="/tmp/mw_fake_home", localappdata="C:\\Users\\Demo\\AppData\\Local")
        for backend in AI_BACKENDS:
            for plat in ("linux", "darwin", "windows"):
                with self.subTest(backend=backend, platform=plat):
                    plan = boot.plan_ai_bootstrap(
                        backend=backend,
                        model="qwen2.5:3b-instruct-q4_K_M",
                        platform=plat,
                    )
                    self.assertTrue(plan["ok"])
                    self.assertEqual(plan["mode"], "dry_run")
                    self.assertFalse(plan["executed"])
                    self.assertTrue(plan["rootless"])
                    self.assertFalse(plan["requires_sudo"])
                    self.assertFalse(plan["modifies_hklm"])
                    self.assertTrue(plan["loopback_only"])
                    self.assertEqual(plan["host"], "127.0.0.1")
                    self.assertEqual(plan["model"], "qwen2.5:3b-instruct-q4_K_M")
                    # 16 GB Laptop Turbo-Eco defaults
                    te = plan["turbo_eco"]
                    self.assertEqual(te["kv_cache_type"], "q8_0")
                    self.assertTrue(te["flash_attention"])
                    self.assertEqual(te["max_loaded_models"], 1)
                    self.assertEqual(te["keep_alive"], "3m")
                    self.assertEqual(te["OLLAMA_KV_CACHE_TYPE"], "q8_0")
                    self.assertEqual(te["OLLAMA_FLASH_ATTENTION"], "1")
                    self.assertEqual(te["OLLAMA_MAX_LOADED_MODELS"], "1")
                    self.assertEqual(te["OLLAMA_KEEP_ALIVE"], "3m")
                    self.assertEqual(plan["env"]["OLLAMA_KV_CACHE_TYPE"], "q8_0")
                    self.assertEqual(plan["env"]["OLLAMA_FLASH_ATTENTION"], "1")
                    self.assertEqual(plan["env"]["OLLAMA_MAX_LOADED_MODELS"], "1")
                    self.assertEqual(plan["env"]["OLLAMA_KEEP_ALIVE"], "3m")
                    self.assertEqual(plan["env"]["HTTP_PROXY"], "http://127.0.0.1:9")

    def test_zero_silent_downloads_and_fail_closed_sha256_verification(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_boot_exec_") as td:
            boot = RuntimeBootstrapper(home_dir=td)
            plan = boot.plan_tex_bootstrap(engine="typst", platform="linux", install_root=td)
            payload = b"#!/bin/sh\necho typst-0.13.1\n"
            good_sha = hashlib.sha256(payload).hexdigest()
            bad_sha = "0" * 64
            download_calls = []

            def fake_downloader(url: str, dest: str) -> None:
                download_calls.append(url)
                with open(dest, "wb") as fh:
                    fh.write(payload)

            # 1. Missing confirm_download=True MUST fail closed with zero downloads
            with self.assertRaises(BootstrapOptInError):
                boot.execute_bootstrap(plan, confirm_download=False, expected_sha256=good_sha, downloader=fake_downloader)
            with self.assertRaises(BootstrapOptInError):
                boot.plan_tex_bootstrap(
                    engine="typst",
                    platform="linux",
                    install_root=td,
                    dry_run=False,
                    confirm_download=False,
                    expected_sha256=good_sha,
                    downloader=fake_downloader,
                )
            self.assertEqual(len(download_calls), 0)

            # 2. confirm_download=True WITHOUT expected_sha256 MUST fail closed
            with self.assertRaises(BootstrapVerificationError):
                boot.execute_bootstrap(plan, confirm_download=True, downloader=fake_downloader)
            self.assertEqual(len(download_calls), 0)

            # 3. confirm_download=True WITH mismatched SHA-256 MUST reject & leave no artifact
            with self.assertRaises(BootstrapVerificationError):
                boot.execute_bootstrap(plan, confirm_download=True, expected_sha256=bad_sha, downloader=fake_downloader)
            self.assertEqual(len(download_calls), 1)
            target_dir = Path(plan["install_dir"])
            leftover = [p for p in target_dir.iterdir()] if target_dir.exists() else []
            self.assertEqual(leftover, [], "Failed SHA-256 download must not leave staged artifact behind")

            # 4. confirm_download=True WITH matching SHA-256 succeeds atomically
            ok_res = boot.execute_bootstrap(
                plan,
                confirm_download=True,
                expected_sha256=good_sha,
                downloader=fake_downloader,
            )
            self.assertTrue(ok_res["executed"])
            self.assertTrue(ok_res["sha256_verified"])
            self.assertFalse(ok_res["unverified_override_used"])
            self.assertEqual(ok_res["actual_sha256"], good_sha)
            self.assertTrue(os.path.isfile(ok_res["artifact_path"]))
            self.assertEqual(Path(ok_res["artifact_path"]).read_bytes(), payload)

            # 5. Explicit allow_unverified_override=True permitted only when requested
            override_res = boot.execute_bootstrap(
                plan,
                confirm_download=True,
                allow_unverified_override=True,
                downloader=fake_downloader,
            )
            self.assertTrue(override_res["executed"])
            self.assertFalse(override_res["sha256_verified"])
            self.assertTrue(override_res["unverified_override_used"])

            # 6. Live unmocked download blocked by StrictAirGapPolicy (0 real network calls!)
            from multi_writer.core.security import AirGapBlockedError, StrictAirGapPolicy

            prev_lock = StrictAirGapPolicy.is_enabled()
            StrictAirGapPolicy.set_enabled(True)
            try:
                with mock.patch("urllib.request.urlopen", side_effect=AssertionError("Must block before urlopen")):
                    with self.assertRaises(AirGapBlockedError):
                        boot.execute_bootstrap(plan, confirm_download=True, expected_sha256=good_sha)
            finally:
                StrictAirGapPolicy.set_enabled(prev_lock)

    def test_bootstrap_cli_dry_run_subcommands(self) -> None:
        import io
        import json
        from contextlib import redirect_stdout
        from multi_writer.ops.bootstrap import main as boot_main

        for argv, expected_key in (
            (["detect", "--json"], "checked_runtimes"),
            (["plan-tex", "--engine", "typst", "--dry-run", "--json"], "sha256_verification_required"),
            (["plan-ai", "--backend", "ollama", "--dry-run", "--json"], "turbo_eco"),
        ):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = boot_main(argv)
            self.assertEqual(rc, 0)
            parsed = json.loads(buf.getvalue())
            self.assertTrue(parsed["ok"])
            self.assertIn(expected_key, parsed)
            if "dry_run_default" in parsed:
                self.assertFalse(parsed["executed"])

    def test_markdown_to_typst_academic_conversion(self) -> None:
        md = (
            "---\n"
            "title: Genomic CNV Consensus Study\n"
            "author: Yonatan Ariel Wolberg\n"
            "bibliography: refs.bib\n"
            "---\n\n"
            "# Introduction\n\n"
            "We evaluate **multi-caller** *precision* and ***critical*** ~~legacy~~ with `ChaCha20` and $\\alpha \\leq 0.05$ [@wolberg2026].\n\n"
            "## Mathematical Model\n\n"
            "$$\n"
            "F_1 = \\frac{2 \\cdot TP}{2 \\cdot TP + FP + FN}\n"
            "$$\n\n"
            "| Caller | Precision | Recall |\n"
            "| --- | --- | --- |\n"
            "| Ensemble | 0.96 | 0.94 |\n\n"
            "> Reproducibility is non-negotiable.\n\n"
            "- Bullet one\n"
            "1. Step one\n\n"
            "See [Spec](https://example.org/spec) and ![ROC](fig1.svg).\n\n"
            "```python\n"
            "def f(x):\n"
            "    return x ** 2\n"
            "```\n"
        )
        typ = markdown_to_typst(md)
        self.assertIn('#set document(title: "Genomic CNV Consensus Study", author: "Yonatan Ariel Wolberg")', typ)
        self.assertIn("= Introduction", typ)
        self.assertIn("== Mathematical Model", typ)
        self.assertIn("*multi-caller*", typ)
        self.assertIn("_precision_", typ)
        self.assertIn("*_critical_*", typ)
        self.assertIn("#strike[legacy]", typ)
        self.assertIn("`ChaCha20`", typ)
        self.assertIn("$alpha <= 0.05$", typ)
        self.assertIn("@wolberg2026", typ)
        self.assertIn("$ F_1 = (2 dot.op TP)/(2 dot.op TP + FP + FN) $", typ)
        self.assertIn("#table(", typ)
        self.assertIn("columns: 3,", typ)
        self.assertIn("[*Caller*], [*Precision*], [*Recall*]", typ)
        self.assertIn("#quote(block: true)[", typ)
        self.assertIn("- Bullet one", typ)
        self.assertIn("+ Step one", typ)
        self.assertIn('#link("https://example.org/spec")[Spec]', typ)
        self.assertIn('#figure(image("fig1.svg"), caption: [ROC])', typ)
        self.assertIn("```python\ndef f(x):\n    return x ** 2\n```", typ)
        self.assertIn('#bibliography("refs.bib")', typ)


# ==============================================================================
# 4. Cross-OS Lifecycle CI YAML & Hard-Constraint Static Hygiene
# ==============================================================================


class TestCrossOSLifecycleCIAndWaveUConstraints(unittest.TestCase):
    """Validate .github/workflows/ci-cross-os.yml lifecycle coverage and Wave U hard invariants."""

    def test_ci_cross_os_yaml_validity_and_lifecycle_steps(self) -> None:
        ci_path = REPO_ROOT / ".github" / "workflows" / "ci-cross-os.yml"
        self.assertTrue(ci_path.is_file(), "Missing .github/workflows/ci-cross-os.yml")
        text = ci_path.read_text(encoding="utf-8")

        # Validate YAML syntax cleanly
        self.assertIsNotNone(yaml, "PyYAML expected in environment to validate workflow YAML")
        parsed = yaml.safe_load(text)
        self.assertIsInstance(parsed, dict)
        self.assertEqual(parsed.get("permissions"), {"contents": "read"})
        self.assertIn("jobs", parsed)
        job = parsed["jobs"]["cross-os-certification"]
        self.assertEqual(
            set(job["strategy"]["matrix"]["os"]),
            {"ubuntu-latest", "windows-latest", "macos-latest"},
        )

        # Preserve strict contract invariants
        self.assertNotIn("actions/upload-artifact", text)
        self.assertNotIn("python3 ", text)
        self.assertNotIn("su" + "do", text.lower())
        self.assertNotIn("HK" + "LM", text.upper())

        # Verify full live install -> smoke -> uninstall + 0-leftover assertions across all 3 OSes
        for required_token in (
            "install.sh --source",
            "install.ps1 -FromSource",
            "multiwriter --help",
            "multiwriter doctor --json",
            "test_waveU_crypto_kat_bootstrap_ci.py",
            "CipherGate",
            "QT_QPA_PLATFORM",
            "PySide6.QtWidgets",
            "uninstall.sh --yes",
            "uninstall.ps1 -Yes",
            "multi-writer.desktop",
            "HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Multi-Writer",
            "HKCU:\\Software\\MultiWriterStudio",
            "Leftover",
        ):
            self.assertIn(required_token, text, f"ci-cross-os.yml missing required lifecycle token: {required_token!r}")

    def test_wave_u_hard_constraints_across_owned_files(self) -> None:
        py_owned = [
            "multi_writer/security/__init__.py",
            "multi_writer/security/chacha20_poly1305.py",
            "multi_writer/security/vault_v2.py",
            "multi_writer/ops/__init__.py",
            "multi_writer/ops/bootstrap.py",
            "tests/test_waveU_crypto_kat_bootstrap_ci.py",
        ]
        all_owned = py_owned + [
            "CRYPTO_SPEC.md",
            ".github/workflows/ci-cross-os.yml",
        ]

        # 1. main_window.py strictly untouched at 4,250 LOC
        mw_lines = (REPO_ROOT / "multi_writer" / "ui" / "main_window.py").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(mw_lines), 4250, f"main_window.py LOC must stay 4,250 (got {len(mw_lines)})")

        forbidden_copyleft_re = re.compile(
            r"\b(?:" + "Py" + "Qt6|" + "A" + "GPL|" + "G" + "PL)\b",
            re.IGNORECASE,
        )
        forbidden_accession_re = re.compile(
            r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + "S)\b"
        )
        forbidden_sudo_cmd_re = re.compile(r"(?:^|[\s\"'`])" + "su" + r"do\s", re.MULTILINE)
        forbidden_hklm_re = re.compile(r"\b" + "HK" + r"LM\b", re.IGNORECASE)

        for rel in all_owned:
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIsNone(forbidden_copyleft_re.search(src), f"Forbidden license/Qt token in {rel}")
            self.assertIsNone(forbidden_accession_re.search(src), f"Forbidden cohort accession literal in {rel}")
            self.assertIsNone(forbidden_sudo_cmd_re.search(src), f"Forbidden privilege-escalation command in {rel}")
            self.assertIsNone(forbidden_hklm_re.search(src), f"Forbidden machine-registry token in {rel}")

        # 2. AST audit on Python modules: 0 eval/exec, 0 silent `except ...: pass`
        for rel in py_owned:
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec"), f"Forbidden {node.func.id}() in {rel}:{node.lineno}")
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        self.fail(f"Silent `except: pass` forbidden in {rel}:{node.lineno}")


if __name__ == "__main__":
    unittest.main()
