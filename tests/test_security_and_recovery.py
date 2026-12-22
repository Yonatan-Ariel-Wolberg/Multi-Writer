"""
Unit tests for Security Suite (Vault, Sanitizer, Path Shield) and Crash Recovery Journal.
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock
from multi_writer.core.security import (
    HTMLSanitizer, PathSecurity, VaultEncryption, SecurityError, IntegrityAuditor
)
from multi_writer.core.recovery import CrashRecoveryJournal, atomic_write


class TestSecurityAndRecovery(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_html_sanitizer_removes_threats(self):
        malicious = (
            "<p>Safe text</p>"
            "<script>alert('xss')</script>"
            "<img src='bad.jpg' onerror='steal_cookies()' />"
            "<iframe src='javascript:malicious()'></iframe>"
            "<a href='javascript:exploit()'>Click me</a>"
        )
        cleaned = HTMLSanitizer.sanitize(malicious)

        self.assertIn("<p>Safe text</p>", cleaned)
        self.assertNotIn("<script>", cleaned)
        self.assertNotIn("steal_cookies", cleaned)
        self.assertNotIn("<iframe", cleaned)
        self.assertNotIn("javascript:", cleaned)

    def test_path_security_blocks_traversal(self):
        base = os.path.join(self.test_dir, "project")
        os.makedirs(base, exist_ok=True)

        # Safe path (compare against realpath for macOS /var -> /private/var and Windows 8.3 paths)
        safe = PathSecurity.safe_join(base, "docs", "scene1.md")
        self.assertTrue(safe.startswith(os.path.realpath(base)))

        # Traversal attempt
        with self.assertRaises(SecurityError):
            PathSecurity.safe_join(base, "..", "..", "etc", "passwd")

        with self.assertRaises(SecurityError):
            PathSecurity.safe_join(base, "docs", "../../../secret.txt")

    def test_vault_encryption_roundtrip(self):
        secret_data = b"CONFIDENTIAL MANUSCRIPT CHAPTER 1: The secret formula."
        password = "UltraSecurePassword!2026"

        encrypted = VaultEncryption.encrypt_bytes(secret_data, password)
        self.assertNotEqual(encrypted, secret_data)

        # Decrypt with correct password
        decrypted = VaultEncryption.decrypt_bytes(encrypted, password)
        self.assertEqual(decrypted, secret_data)

        # Decrypt with incorrect password should fail
        with self.assertRaises(SecurityError):
            VaultEncryption.decrypt_bytes(encrypted, "WrongPassword")

    def test_vault_project_export_and_import(self):
        proj_dir = os.path.join(self.test_dir, "orig_proj")
        restore_dir = os.path.join(self.test_dir, "restored_proj")
        vault_file = os.path.join(self.test_dir, "project.mwvault")
        os.makedirs(proj_dir, exist_ok=True)

        with open(os.path.join(proj_dir, "story.txt"), "w", encoding="utf-8") as f:
            f.write("Important novel content")

        VaultEncryption.export_project_to_vault(proj_dir, "mypassword", vault_file)
        self.assertTrue(os.path.exists(vault_file))

        VaultEncryption.import_vault_to_project(vault_file, "mypassword", restore_dir)
        restored_file = os.path.join(restore_dir, "story.txt")
        self.assertTrue(os.path.exists(restored_file))
        with open(restored_file, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "Important novel content")

    def test_atomic_write(self):
        target = os.path.join(self.test_dir, "atomic_doc.txt")
        atomic_write(target, "First content")
        self.assertTrue(os.path.exists(target))
        with open(target, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "First content")

        atomic_write(target, "Second updated content")
        with open(target, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "Second updated content")

    def test_crash_recovery_journal(self):
        journal = CrashRecoveryJournal(self.test_dir)
        self.assertFalse(journal.has_pending_recovery())

        # Simulate unsaved edits
        journal.record_dirty_draft("doc-1", "Chapter 1", "Draft in progress...")
        self.assertTrue(journal.has_pending_recovery())

        drafts = journal.get_recoverable_drafts()
        self.assertIn("doc-1", drafts)
        self.assertEqual(drafts["doc-1"]["content"], "Draft in progress...")

        # Clear on clean save
        journal.clear_doc("doc-1")
        self.assertFalse(journal.has_pending_recovery())

    def test_vault_iterations_and_hmac_fallback(self):
        secret = b"Manuscript under trade secret protection."
        pwd = "SafeKey2026!Offline"

        # 1. Fallback pure-python HMAC roundtrip
        salt = os.urandom(16)
        nonce = os.urandom(12)
        fb_enc = VaultEncryption._fallback_encrypt(secret, pwd, salt, nonce)
        self.assertTrue(fb_enc.startswith(b"MWFB"))
        # Decrypt via public API
        fb_dec = VaultEncryption.decrypt_bytes(fb_enc, pwd)
        self.assertEqual(fb_dec, secret)

        # 2. Tampered fallback payload must raise SecurityError
        tampered = fb_enc[:-4] + b"XXXX"
        with self.assertRaises(SecurityError):
            VaultEncryption.decrypt_bytes(tampered, pwd)

    def test_vault_mwv1_missing_crypto_raises_clear_error(self):
        # Construct fake MWV1 payload
        fake_mwv1 = b"MWV1" + os.urandom(16) + os.urandom(12) + b"ciphertext_bytes"
        with mock.patch.object(VaultEncryption, "is_crypto_available", return_value=False):
            with self.assertRaises(SecurityError) as ctx:
                VaultEncryption.decrypt_bytes(fake_mwv1, "password")
            self.assertIn("The 'cryptography' library is required", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()

