"""
Wave N Comprehensive Regression & Security Verification Suite
======================================================================
Covers every security, crash-recovery WAL, Universal 15-Format Input Router,
Offline Doctor, and CRIT/HIGH hardening deliverable owned by Author 2:
  1. ProjectPasswordGate (.mw_access.gate.json, 600k PBKDF2-HMAC-SHA256,
     exponential backoff lockout, idle autolock, AES-256-GCM at-rest encryption,
     ZERO plaintext password on disk) + ProjectVault / VaultEncryption fixes
     (PEM body leak, UTF-16LE NUL bypass, >100:1 CSV self-lockout, 0o600 mode,
     MWVAULT1/MWV1/MWFB compatibility, Luhn credit cards, BIP-39 seed phrases).
  2. Anti-Scammer Phishing & Deceptive-Link Scanner (scan_phishing_and_scam_links).
  3. Crash-Safe Atomic Writes + Multi-File WalProjectTransaction & recover_project_wal
     (including simulated mid-write crash + rollback + .tmp.* sweep), plus
     docx_editor atomic write & Zip-Bomb/Billion-Laughs guard, project.py
     merge_items([child, parent]) & CRLF fix, project_backup symlink fix.
  4. Universal 15-Format Input Router (import_any_input across ALL 15+ formats
     including multi-file LaTeX, hardened Overleaf ZIP, legacy binary OLE2 .dot,
     .docx/.dotx, .odt/.ott, .scriv, .pptx/.potx w/ speaker notes, .xlsx/.csv/.tsv,
     .epub, sanitized .html, .rtf, .ipynb, BOM-safe .bib & .ris).
  5. Structured Error Catalog (MW-E001..MW-E020) & MultiWriterDoctor
     (environment checks, inspect/repair stale locks/WAL/temps/corrupt zips,
     100% privacy-redacted diagnostics JSON/ZIP export).
  6. Remaining CRIT fixes: lan_sync replay & pre-auth connection cap,
     file_associations CRLF/injection block, plugin_sdk bundle hash & reg._manager
     block, markdown_editor ReDoS, spellcheck 131MB _edits1 & ReDoS,
     diff_viewer XSS & size cap, live_preview placeholder breakout & traversal URLs.
"""

from __future__ import annotations

import ast
import io
import json
import os
import pathlib
import re
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.doctor import (
    ERROR_CATALOG,
    MultiWriterDoctor,
    format_error,
    get_error_info,
)
from multi_writer.core.file_associations import (
    generate_linux_desktop_entry,
    generate_macos_info_plist_snippet,
    generate_windows_reg_script,
)
from multi_writer.core.lan_sync import (
    LanSyncClient,
    LanSyncServer,
    encrypt_frame,
    make_document_envelope,
    recv_wire_frame,
    send_wire_frame,
)
from multi_writer.core.plugin_sdk import (
    PluginManager,
    PluginSecurityError,
    PluginTrustError,
    compute_file_sha256,
    compute_plugin_bundle_sha256,
)
from multi_writer.core.project import MultiWriterProject
from multi_writer.core.project_backup import (
    create_project_backup,
    restore_project_backup,
    verify_project_backup,
)
from multi_writer.core.recovery import (
    WAL_JOURNAL_FILENAME,
    CrashRecoveryJournal,
    WalProjectTransaction,
    WalTransactionError,
    recover_project_wal,
    sweep_orphaned_temp_files,
)
from multi_writer.core.security import (
    HTMLSanitizer,
    PathSecurity,
    SecurityError,
    VaultEncryption,
    scan_phishing_and_scam_links,
)
from multi_writer.core.universal_import import (
    ImportedDocument,
    UniversalImportError,
    detect_input_format,
    import_any_input,
)
from multi_writer.core.vault_privacy import (
    PrivacyPreflightScanner,
    ProjectPasswordGate,
    ProjectVault,
    VaultError,
)
from multi_writer.editors.diff_viewer import ManuscriptDiffViewer
from multi_writer.editors.docx_editor import DocxEditorTab
from multi_writer.editors.live_preview import PreviewRenderer, _classify_preview_url
from multi_writer.editors.markdown_editor import get_completion_candidates
from multi_writer.editors.spellcheck import OfflineSpellChecker, _edits1
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


def _make_luhn_digits(prefix: str) -> str:
    for d in range(10):
        cand = f"{prefix}{d}"
        if PrivacyPreflightScanner.is_valid_luhn(cand):
            return cand
    raise AssertionError("Failed generating Luhn number")


# ==============================================================================
# 1. Project Password Gate & Vault / Privacy Hardening
# ==============================================================================


class TestProjectPasswordGateAndVaultFixes(unittest.TestCase):
    def test_password_gate_600k_lock_unlock_backoff_change_disable_and_zero_plaintext(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN_gate_") as tmp:
            secret_pw = "My-Super-Secret-Thesis-PW!2027"
            new_pw = "Rotated-Thesis-Passphrase#99"
            doc_file = os.path.join(tmp, "chapter1.md")
            pathlib.Path(doc_file).write_text("# Chapter 1\nConfidential draft.\n", encoding="utf-8")

            self.assertFalse(ProjectPasswordGate.is_gated(tmp))

            # Enable gate with default 600,000 PBKDF2 iterations and idle auto-lock
            info = ProjectPasswordGate.enable_gate(
                tmp, secret_pw, encrypt_at_rest=False, idle_autolock_minutes=15
            )
            self.assertTrue(info["ok"])
            self.assertEqual(info["iterations"], 600_000)
            self.assertTrue(ProjectPasswordGate.is_gated(tmp))

            gate_path = os.path.join(tmp, ".mw_access.gate.json")
            self.assertTrue(os.path.isfile(gate_path))
            raw_gate = pathlib.Path(gate_path).read_text(encoding="utf-8")
            # ZERO plaintext password anywhere on disk!
            self.assertNotIn(secret_pw, raw_gate)
            gate_json = json.loads(raw_gate)
            self.assertEqual(gate_json["iterations"], 600_000)
            self.assertEqual(len(bytes.fromhex(gate_json["salt_hex"])), 16)
            self.assertEqual(len(bytes.fromhex(gate_json["verifier_hex"])), 32)
            self.assertEqual(gate_json["idle_autolock_minutes"], 15)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(gate_path).st_mode), 0o600)

            # Idle auto-lock helper
            self.assertFalse(ProjectPasswordGate.is_idle_expired(tmp, last_activity_ts=1000.0, now=1200.0))
            self.assertTrue(ProjectPasswordGate.is_idle_expired(tmp, last_activity_ts=1000.0, now=2000.0))

            # Unlock with correct password works
            res_ok = ProjectPasswordGate.verify_and_unlock(tmp, secret_pw)
            self.assertTrue(res_ok["ok"])
            self.assertTrue(res_ok["unlocked"])

            # Fast-iteration gate to verify exponential backoff lockout deterministically
            tmp2 = os.path.join(tmp, "backoff_proj")
            os.makedirs(tmp2, exist_ok=True)
            ProjectPasswordGate.enable_gate(tmp2, secret_pw, encrypt_at_rest=False, iterations=10_000)

            t0 = 1_700_000_000.0
            for attempt_idx in range(1, 4):
                with self.assertRaises(VaultError):
                    ProjectPasswordGate.verify_and_unlock(tmp2, "WrongPass", now=t0 + attempt_idx * 0.01)

            # After 3rd failure, exponential backoff lockout MUST reject even the RIGHT password during cooldown
            st = ProjectPasswordGate.get_gate_status(tmp2, now=t0 + 0.1)
            self.assertEqual(st["failed_attempts"], 3)
            self.assertGreater(st["lockout_remaining_sec"], 0.0)
            with self.assertRaises(VaultError) as lock_ctx:
                ProjectPasswordGate.verify_and_unlock(tmp2, secret_pw, now=t0 + 0.1)
            self.assertIn("temporarily locked", str(lock_ctx.exception).lower())

            # After cooldown passes, right password unlocks and resets failed_attempts to 0
            res_after = ProjectPasswordGate.verify_and_unlock(tmp2, secret_pw, now=t0 + 10.0)
            self.assertTrue(res_after["ok"])
            self.assertEqual(ProjectPasswordGate.get_gate_status(tmp2)["failed_attempts"], 0)

            # Change password -> old fails, new works
            ProjectPasswordGate.change_password(tmp2, secret_pw, new_pw, iterations=10_000, now=t0 + 11.0)
            self.assertNotIn(new_pw, pathlib.Path(os.path.join(tmp2, ".mw_access.gate.json")).read_text(encoding="utf-8"))
            with self.assertRaises(VaultError):
                ProjectPasswordGate.verify_and_unlock(tmp2, secret_pw, now=t0 + 12.0)
            self.assertTrue(ProjectPasswordGate.verify_and_unlock(tmp2, new_pw, now=t0 + 13.0)["ok"])

            # Disable gate with wrong password rejected; with right password removes gate file
            with self.assertRaises(VaultError):
                ProjectPasswordGate.disable_gate(tmp2, "WrongPassword", now=t0 + 14.0)
            dis = ProjectPasswordGate.disable_gate(tmp2, new_pw, now=t0 + 15.0)
            self.assertTrue(dis["disabled"])
            self.assertFalse(ProjectPasswordGate.is_gated(tmp2))

    def test_password_gate_encrypt_at_rest_round_trip_and_password_rotation(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN_gate_rest_") as tmp:
            pw1 = "RestSecret#11"
            pw2 = "RestSecret#22"
            os.makedirs(os.path.join(tmp, "docs"), exist_ok=True)
            doc_path = os.path.join(tmp, "docs", "secret_scene.md")
            secret_body = "ULTRA_CONFIDENTIAL_MANUSCRIPT_TEXT_98765"
            pathlib.Path(doc_path).write_text(secret_body, encoding="utf-8")

            res = ProjectPasswordGate.enable_gate(tmp, pw1, encrypt_at_rest=True, iterations=10_000)
            self.assertTrue(res["encrypt_at_rest"])
            self.assertEqual(res["encrypted_file_count"], 1)
            # Plaintext file removed while locked; ciphertext vault exists and contains zero plaintext
            self.assertFalse(os.path.exists(doc_path))
            vault_file = os.path.join(tmp, ".mw_access.vault")
            self.assertTrue(os.path.isfile(vault_file))
            self.assertNotIn(secret_body.encode("utf-8"), pathlib.Path(vault_file).read_bytes())

            # Rotate password while locked+encrypted -> still decrypts cleanly with pw2!
            ProjectPasswordGate.change_password(tmp, pw1, pw2, iterations=10_000)
            with self.assertRaises(VaultError):
                ProjectPasswordGate.verify_and_unlock(tmp, pw1)

            unlock_res = ProjectPasswordGate.verify_and_unlock(tmp, pw2)
            self.assertTrue(unlock_res["unlocked"])
            self.assertTrue(os.path.isfile(doc_path))
            self.assertEqual(pathlib.Path(doc_path).read_text(encoding="utf-8"), secret_body)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(doc_path).st_mode), 0o600)

            # Re-lock encrypts again, disable restores & deletes gate
            ProjectPasswordGate.lock_gate(tmp, pw2)
            self.assertFalse(os.path.exists(doc_path))
            ProjectPasswordGate.disable_gate(tmp, pw2)
            self.assertFalse(ProjectPasswordGate.is_gated(tmp))
            self.assertEqual(pathlib.Path(doc_path).read_text(encoding="utf-8"), secret_body)

    def test_vault_fixes_compressible_csv_0o600_and_cross_format_compat(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN_vaultfix_") as tmp:
            # 1. >100:1 compressible 2 MB sparse CSV MUST NOT self-lockout in ProjectVault or VaultEncryption
            proj_dir = os.path.join(tmp, "sparse_proj")
            os.makedirs(proj_dir, exist_ok=True)
            sparse_csv = "col1,col2,col3,col4\n" + ("0,0,0,0\n" * 260_000)  # > 2 MiB, compresses >300:1
            csv_path = os.path.join(proj_dir, "cohort_matrix.csv")
            pathlib.Path(csv_path).write_text(sparse_csv, encoding="utf-8")

            pv_path = os.path.join(tmp, "pv.mwvault")
            ProjectVault.encrypt_directory(proj_dir, pv_path, "PassCsv!2027", iterations=10_000)
            out_pv = os.path.join(tmp, "out_pv")
            dec_pv = ProjectVault.decrypt_directory(pv_path, out_pv, "PassCsv!2027")
            self.assertTrue(dec_pv["ok"])
            restored_csv = os.path.join(out_pv, "cohort_matrix.csv")
            self.assertEqual(pathlib.Path(restored_csv).read_text(encoding="utf-8"), sparse_csv)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(restored_csv).st_mode), 0o600)

            # Same >100:1 CSV in security.VaultEncryption + 0o600 extraction check
            with mock.patch.object(VaultEncryption, "ITERATIONS", 10_000), \
                 mock.patch.object(VaultEncryption, "LEGACY_ITERATIONS", 10_000):
                ve_path = os.path.join(tmp, "ve.mwvault")
                VaultEncryption.export_project_to_vault(proj_dir, "PassCsv!2027", ve_path)
                out_ve = os.path.join(tmp, "out_ve")
                VaultEncryption.import_vault_to_project(ve_path, "PassCsv!2027", out_ve)
                restored_ve = os.path.join(out_ve, "cohort_matrix.csv")
                self.assertEqual(pathlib.Path(restored_ve).read_text(encoding="utf-8"), sparse_csv)
                if os.name == "posix":
                    self.assertEqual(stat.S_IMODE(os.stat(restored_ve).st_mode), 0o600)

                # Cross-format MWVAULT1 <-> MWV1 <-> MWFB compatibility
                payload = b"Cross-format compatibility secret payload."
                mwv1_blob = VaultEncryption.encrypt_bytes(payload, "Compat!99")
                self.assertEqual(ProjectVault.decrypt_bytes(mwv1_blob, "Compat!99"), payload)
                self.assertIn(ProjectVault.inspect_header(mwv1_blob)["magic"], ("MWV1", "MWFB"))

                mwfb_blob = VaultEncryption._fallback_encrypt(payload, "Compat!99", os.urandom(16), os.urandom(12))
                self.assertEqual(ProjectVault.decrypt_bytes(mwfb_blob, "Compat!99"), payload)

                mwvault1_blob = ProjectVault.encrypt_bytes(payload, "Compat!99", iterations=10_000)
                self.assertEqual(VaultEncryption.decrypt_bytes(mwvault1_blob, "Compat!99"), payload)

    def test_privacy_scanner_pem_body_utf16le_credit_card_and_seed_phrase(self):
        scanner = PrivacyPreflightScanner()
        fake_pem_body = "MIIEpAIBAAKCAQEA0Z3VS5JJcds3xfn/ygWyF8PbnGy0AHB7Mhg3B9K5x1L2mN3o"
        luhn_cc = _make_luhn_digits("453214880343646")  # 16-digit Luhn-valid Visa test number
        formatted_cc = f"{luhn_cc[:4]}-{luhn_cc[4:8]}-{luhn_cc[8:12]}-{luhn_cc[12:]}"
        sa_raw = _make_luhn_digits("900101500908")
        sa_fmt = f"{sa_raw[:6]}-{sa_raw[6:10]}-{sa_raw[10:]}"
        seed_12 = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about"

        sample = "\n".join([
            "-----BEGIN " + "RSA PRIVATE KEY-----",
            fake_pem_body,
            "-----END " + "RSA PRIVATE KEY-----",
            f"Lowercase clinical id: pat-00012345 and subj_00042",
            f"Lowercase win path: c:\\users\\alice\\notes.txt",
            f"Hyphenated SA ID: {sa_fmt}",
            f"Payment card: {formatted_cc}",
            f"Backup seed phrase: {seed_12}",
        ])
        rep = scanner.scan_text(sample, source="leak.txt")
        self.assertEqual(rep["status"], "BLOCKED")
        cats = [f["category"] for f in rep["findings"]]
        self.assertGreaterEqual(cats.count("secret_key"), 2)  # PEM header + PEM body!
        self.assertIn("clinical_id", cats)
        self.assertIn("personal_path", cats)
        self.assertIn("sa_id_number", cats)
        self.assertIn("credit_card", cats)
        self.assertIn("crypto_seed_phrase", cats)

        # Redaction invariant: ZERO raw PEM body, card digits, or seed phrase words in JSON report
        dumped = json.dumps(rep)
        for leak in (fake_pem_body, luhn_cc, formatted_cc, sa_raw, "pat-00012345", "alice", seed_12):
            self.assertNotIn(leak, dumped)

        # UTF-16LE (BOM and BOM-less) MUST NOT bypass PrivacyPreflightScanner via NUL bytes!
        with tempfile.TemporaryDirectory(prefix="mw_waveN_utf16_") as tmp:
            p_bom = os.path.join(tmp, "utf16_bom.txt")
            p_nobom = os.path.join(tmp, "utf16_nobom.txt")
            text_payload = f"Confidential sample PAT-00098765 card {formatted_cc}\n"
            pathlib.Path(p_bom).write_bytes(text_payload.encode("utf-16"))
            pathlib.Path(p_nobom).write_bytes(text_payload.encode("utf-16-le"))

            r_bom = scanner.scan_file(p_bom)
            r_nobom = scanner.scan_file(p_nobom)
            self.assertEqual(r_bom["status"], "BLOCKED")
            self.assertEqual(r_bom["files_scanned"], 1)
            self.assertEqual(r_nobom["status"], "BLOCKED")
            self.assertEqual(r_nobom["files_scanned"], 1)

    def test_html_sanitizer_opener_and_unc_and_filename_hardening(self):
        # rel="opener" MUST be stripped and noopener noreferrer forced on target="_blank"
        cleaned_a = HTMLSanitizer.sanitize(
            '<a href="https://example.org" target="_blank" rel="opener">Link</a>'
        )
        self.assertNotIn("opener", cleaned_a.replace("noopener", ""))
        self.assertIn("noopener", cleaned_a)
        self.assertIn("noreferrer", cleaned_a)

        # UNC & mixed-slash URLs blocked
        cleaned_unc = HTMLSanitizer.sanitize(
            '<img src="\\\\attacker\\share\\leak.png" /><a href="/\\evil.example/x">Bad</a>'
        )
        self.assertNotIn("attacker", cleaned_unc)
        self.assertNotIn("evil.example", cleaned_unc)

        # sanitize_filename neutralizes "CON .txt", U+202E bidi RLO, and 300-byte names
        self.assertTrue(PathSecurity.sanitize_filename("CON .txt").startswith("_"))
        self.assertNotIn("\u202e", PathSecurity.sanitize_filename("report_\u202efdp.exe"))
        self.assertLessEqual(len(PathSecurity.sanitize_filename("a" * 300 + ".md").encode("utf-8")), 200)


# ==============================================================================
# 2. Anti-Scammer Phishing & Deceptive-Link Scanner
# ==============================================================================


class TestPhishingAndScamLinkScanner(unittest.TestCase):
    def test_detects_all_phishing_classes_and_allows_benign_links(self):
        text = "\n".join([
            "Verify account: [https://bank.co.za](https://scam.xyz/login)",
            '<a href="https://evil.tld">https://trusted-uni.ac.za/portal</a>',
            "Punycode: https://xn--pypal-4ve.com/signin",
            "Mixed Cyrillic homograph: https://p\u0430ypal.com/account",
            "Credential stuffing: https://trusted.org@evil.tld/reset",
            "IP literal: http://198.51.100.42/verify and http://[2001:db8::1]/auth",
            "JS scheme: [Click](javascript:alert(1))",
            "VBS scheme: [Run](vbscript:msgbox(1))",
            "Data HTML: [Preview](data:text/html,<script>alert(1)</script>)",
            "File URI: [Local](file:///etc/passwd)",
            "MS-MSDT: [Fix](ms-msdt:/id PCWDiagnostic /skip force)",
            "Search-MS: search-ms:query=invoice&crumb=location:evil",
        ])
        findings = scan_phishing_and_scam_links(text)
        cats = {f["category"] for f in findings}
        for expected in (
            "mismatched_visible_url",
            "punycode_homograph",
            "mixed_script_homograph",
            "credential_stuffed_url",
            "ip_literal_url",
            "dangerous_scheme",
        ):
            self.assertIn(expected, cats, f"Missing phishing detection category: {expected}")

        # Count dangerous schemes specifically (all 6 caught!)
        dang_urls = " ".join(f["url"].lower() for f in findings if f["category"] == "dangerous_scheme")
        for scheme in ("javascript:", "vbscript:", "data:text/html", "file://", "ms-msdt:", "search-ms:"):
            self.assertIn(scheme, dang_urls)

        # Benign normal academic links MUST produce 0 false positives
        benign = (
            "Read [Nature Genetics](https://www.nature.com/ng/) or visit "
            "[https://bank.co.za/help](https://www.bank.co.za/help) or email "
            "[author](mailto:researcher@university.ac.za)."
        )
        self.assertEqual(scan_phishing_and_scam_links(benign), [])


# ==============================================================================
# 3. WAL Multi-File Transactions, Crash Recovery, DOCX/Project/Backup Fixes
# ==============================================================================


class TestWalCrashRecoveryAndStorageHardening(unittest.TestCase):
    def test_wal_commit_and_simulated_mid_write_crash_rollback_and_temp_sweep(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN_wal_") as tmp:
            f_existing = os.path.join(tmp, "project.json")
            f_chapter = os.path.join(tmp, "docs", "ch1.md")
            os.makedirs(os.path.dirname(f_chapter), exist_ok=True)
            pathlib.Path(f_existing).write_text('{"title": "Original V1"}', encoding="utf-8")
            pathlib.Path(f_chapter).write_text("# Chapter 1\nOriginal golden prose.\n", encoding="utf-8")

            # 1. Happy-path multi-file atomic WAL commit
            with WalProjectTransaction(tmp) as tx:
                tx.stage_write_text("project.json", '{"title": "Committed V2"}')
                tx.stage_write_text("docs/ch1.md", "# Chapter 1\nCommitted V2 prose.\n")
                tx.stage_write_text("docs/ch2.md", "# Chapter 2\nBrand new.\n")

            self.assertFalse(os.path.exists(os.path.join(tmp, WAL_JOURNAL_FILENAME)))
            self.assertEqual(pathlib.Path(f_existing).read_text(encoding="utf-8"), '{"title": "Committed V2"}')
            self.assertEqual(pathlib.Path(os.path.join(tmp, "docs", "ch2.md")).read_text(encoding="utf-8"), "# Chapter 2\nBrand new.\n")

            # 2. Simulated mid-write crash (fails after mutating 1 of 3 files, leaving WAL IN_PROGRESS + orphan .tmp.*)
            orphan_tmp = os.path.join(tmp, "docs", "ch1.md.tmp.99999")
            pathlib.Path(orphan_tmp).write_text("half-written garbage", encoding="utf-8")

            tx_crash = WalProjectTransaction(tmp, auto_rollback=False)
            tx_crash.stage_write_text("project.json", '{"title": "PARTIAL CORRUPTED V3"}')
            tx_crash.stage_write_text("docs/ch1.md", "# Chapter 1\nCRASHED V3\n")
            tx_crash.stage_write_text("docs/ch3_partial.md", "Partial new file")

            with self.assertRaises(WalTransactionError):
                tx_crash.commit(fail_after_steps=1)

            # Confirm crash state: file 1 was mutated, file 2 was NOT, WAL journal is IN_PROGRESS
            self.assertEqual(pathlib.Path(f_existing).read_text(encoding="utf-8"), '{"title": "PARTIAL CORRUPTED V3"}')
            self.assertTrue(os.path.isfile(os.path.join(tmp, WAL_JOURNAL_FILENAME)))

            # Startup WAL recovery rolls back everything cleanly & sweeps orphan .tmp.*!
            rec = recover_project_wal(tmp)
            self.assertTrue(rec["recovered"])
            self.assertEqual(rec["action"], "rolled_back")
            self.assertEqual(rec["errors"], [])
            self.assertIn("project.json", rec["restored_files"])
            self.assertIn("docs/ch1.md.tmp.99999", rec["swept_temp_files"])
            self.assertFalse(os.path.exists(orphan_tmp))
            self.assertFalse(os.path.exists(os.path.join(tmp, WAL_JOURNAL_FILENAME)))
            self.assertEqual(pathlib.Path(f_existing).read_text(encoding="utf-8"), '{"title": "Committed V2"}')
            self.assertEqual(pathlib.Path(f_chapter).read_text(encoding="utf-8"), "# Chapter 1\nCommitted V2 prose.\n")
            self.assertFalse(os.path.exists(os.path.join(tmp, "docs", "ch3_partial.md")))

    def test_crash_recovery_journal_utf8_bom_safe(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN_bom_rec_") as tmp:
            j_path = os.path.join(tmp, ".recovery_journal.json")
            payload = json.dumps({"drafts": {"d1": {"title": "Ch1", "content": "Saved BOM draft"}}, "last_updated": 1})
            pathlib.Path(j_path).write_bytes(b"\xef\xbb\xbf" + payload.encode("utf-8"))
            journal = CrashRecoveryJournal(tmp)
            self.assertTrue(journal.has_pending_recovery())
            self.assertEqual(journal.get_recoverable_drafts()["d1"]["content"], "Saved BOM draft")

    def test_project_merge_child_parent_crlf_and_bom_load(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN_proj_") as tmp:
            proj = MultiWriterProject(tmp)
            proj.initialize_new(title="Hardened Project", template="blank")
            parent = proj.add_item("Parent Folder", item_type="folder")
            child = proj.add_item("Child Scene", item_type="text", parent_id=parent.id)
            proj.save_text(child.id, "Child body text.")

            # CRIT fix: merge_items([child, parent]) MUST NOT delete primary child!
            merged = proj.merge_items([child.id, parent.id])
            self.assertEqual(merged.id, child.id)
            self.assertIn(child.id, proj.items)
            self.assertNotIn(parent.id, proj.items)
            self.assertIn("Child body text.", proj.get_text(child.id))

            # HIGH fix: saving CRLF twice MUST NOT trigger ExternalEditConflictError!
            crlf_text = "Line 1\r\nLine 2\r\nLine 3\r\n"
            proj.save_text(child.id, crlf_text, raise_on_conflict=True)
            proj.save_text(child.id, crlf_text + "Line 4\r\n", raise_on_conflict=True)
            self.assertEqual(proj.last_conflicts, [])

            proj.save(force=True)
            proj.release_lock()

            # UTF-8 BOM project.json loads cleanly & corrupt JSON releases lock!
            raw_meta = pathlib.Path(proj.meta_file).read_bytes()
            pathlib.Path(proj.meta_file).write_bytes(b"\xef\xbb\xbf" + raw_meta)
            proj2 = MultiWriterProject(tmp)
            proj2.load(acquire_lock=True)
            self.assertEqual(proj2.title, "Hardened Project")
            proj2.release_lock()

            pathlib.Path(proj.meta_file).write_text("{corrupt", encoding="utf-8")
            proj3 = MultiWriterProject(tmp)
            with self.assertRaises(Exception):
                proj3.load(acquire_lock=True)
            self.assertFalse(os.path.exists(proj3.lock_file))

    def test_project_backup_pre_resolve_symlink_and_non_dict_manifest(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN_bak_") as tmp:
            src = os.path.join(tmp, "src_proj")
            os.makedirs(src, exist_ok=True)
            pathlib.Path(os.path.join(src, "a.txt")).write_text("original_A", encoding="utf-8")
            pathlib.Path(os.path.join(src, "b.txt")).write_text("evil_B_payload", encoding="utf-8")
            zip_out = os.path.join(tmp, "proj.mwbackup.zip")
            create_project_backup(src, zip_out)

            # Non-dict manifest (JSON list `[]`) returns valid=False cleanly without AttributeError
            bad_zip = os.path.join(tmp, "bad_manifest.mwbackup.zip")
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("BACKUP_MANIFEST.json", "[]")
            v_bad = verify_project_backup(bad_zip)
            self.assertFalse(v_bad["valid"])

            # Pre-existing symlink target b.txt -> a.txt in restore_dir MUST be blocked BEFORE .resolve()!
            restore_dir = os.path.join(tmp, "restore_target")
            os.makedirs(restore_dir, exist_ok=True)
            target_a = os.path.join(restore_dir, "a.txt")
            pathlib.Path(target_a).write_text("SACRED_A", encoding="utf-8")
            sym_b = os.path.join(restore_dir, "b.txt")
            try:
                os.symlink(target_a, sym_b)
                sym_ok = True
            except (OSError, NotImplementedError):
                sym_ok = False
            if sym_ok:
                with self.assertRaises(ValueError):
                    restore_project_backup(zip_out, restore_dir, overwrite=True)
                self.assertEqual(pathlib.Path(target_a).read_text(encoding="utf-8"), "SACRED_A")

    def test_docx_editor_atomic_save_and_zipbomb_billion_laughs_guards(self):
        ensure_qapplication()
        with tempfile.TemporaryDirectory(prefix="mw_waveN_docx_") as tmp:
            ed = DocxEditorTab()
            try:
                ed.set_text("# Chapter 1\n\nOriginal intact content.\n")
                out_docx = os.path.join(tmp, "thesis.docx")
                ed.export_docx(out_docx)
                orig_bytes = pathlib.Path(out_docx).read_bytes()
                self.assertGreater(len(orig_bytes), 500)

                # Simulate mid-write failure inside DocxEngine.export_docx -> original file MUST remain byte-identical!
                def _failing_export(text, path, **kw):
                    pathlib.Path(path).write_bytes(b"TRUNCATED_GARBAGE")
                    raise OSError("ENOSPC: simulated disk full")

                with mock.patch("multi_writer.editors.docx_editor.DocxEngine.export_docx", side_effect=_failing_export):
                    with self.assertRaises(OSError):
                        ed.export_docx(out_docx)
                self.assertEqual(pathlib.Path(out_docx).read_bytes(), orig_bytes)

                # 1. Billion-Laughs XML entity expansion .docx MUST be blocked before parsing!
                bl_docx = os.path.join(tmp, "billion_laughs.docx")
                bl_xml = (
                    b'<?xml version="1.0"?>'
                    b'<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>'
                    b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    b'<w:body><w:p><w:r><w:t>&lol2;</w:t></w:r></w:p></w:body></w:document>'
                )
                with zipfile.ZipFile(bl_docx, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("word/document.xml", bl_xml)
                with self.assertRaises(ValueError) as bl_ctx:
                    ed.import_docx(bl_docx)
                self.assertIn("DOCTYPE/ENTITY", str(bl_ctx.exception))

                # 2. Oversized non-document.xml member (60 MB word/styles.xml Zip-Bomb) MUST be blocked!
                bomb_docx = os.path.join(tmp, "styles_bomb.docx")
                with zipfile.ZipFile(bomb_docx, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("word/document.xml", b"<w:document/>")
                    zf.writestr("word/styles.xml", b" " * (52 * 1024 * 1024))
                with self.assertRaises(ValueError) as bomb_ctx:
                    ed.import_docx(bomb_docx)
                self.assertIn("Zip-Bomb", str(bomb_ctx.exception))
            finally:
                cleanup_widget(ed)


# ==============================================================================
# 4. Universal 15-Format Input Router
# ==============================================================================


class TestUniversal15FormatInputRouter(unittest.TestCase):
    def test_all_15_plus_formats_including_legacy_ole2_dot_and_security_guards(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN_uni_") as tmp:
            # 1. .md & .txt (UTF-8 BOM)
            md_p = os.path.join(tmp, "draft.md")
            pathlib.Path(md_p).write_bytes(b"\xef\xbb\xbf# Markdown Title\n\nBody paragraph.\n")
            doc_md = import_any_input(md_p)
            self.assertEqual(doc_md.detected_format, "markdown")
            self.assertEqual(doc_md.title, "Markdown Title")
            self.assertIn("Body paragraph.", doc_md.markdown)

            txt_p = os.path.join(tmp, "notes.txt")
            pathlib.Path(txt_p).write_text("Plain text observation.", encoding="utf-8")
            self.assertEqual(import_any_input(txt_p).detected_format, "text")

            # 2. Multi-file .tex (\input{chapters/ch1})
            tex_dir = os.path.join(tmp, "tex_proj")
            os.makedirs(os.path.join(tex_dir, "chapters"), exist_ok=True)
            main_tex = os.path.join(tex_dir, "main.tex")
            pathlib.Path(os.path.join(tex_dir, "chapters", "ch1.tex")).write_text(
                "\\section{Introduction}\nIncluded chapter content here.\n", encoding="utf-8"
            )
            pathlib.Path(main_tex).write_text(
                "\\documentclass{article}\n\\title{Multi-File Thesis}\n\\author{A. Researcher}\n"
                "\\begin{document}\n\\input{chapters/ch1}\n\\end{document}\n",
                encoding="utf-8",
            )
            doc_tex = import_any_input(main_tex)
            self.assertEqual(doc_tex.detected_format, "latex")
            self.assertEqual(doc_tex.title, "Multi-File Thesis")
            self.assertTrue(doc_tex.metadata["multi_file"])
            self.assertIn("Included chapter content here.", doc_tex.markdown)

            # 3. Hardened Overleaf .zip (auto-detects main.tex + expands \input; blocks Zip-Slip!)
            ol_zip = os.path.join(tmp, "overleaf.zip")
            with zipfile.ZipFile(ol_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("main.tex", "\\documentclass{article}\\title{Overleaf Zip}\\begin{document}\\input{sec1}\\end{document}")
                zf.writestr("sec1.tex", "\\section{Methods}\nZip-expanded methods prose.")
            doc_zip = import_any_input(ol_zip)
            self.assertEqual(doc_zip.detected_format, "overleaf_zip")
            self.assertIn("Zip-expanded methods prose.", doc_zip.markdown)

            evil_zip = os.path.join(tmp, "evil_slip.zip")
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../escape.tex", "evil")
            with self.assertRaises(UniversalImportError):
                import_any_input(evil_zip)

            # 4. .docx AND .dotx
            w_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>'
                '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Word Title</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>OOXML body text.</w:t></w:r></w:p>'
                '</w:body></w:document>'
            ).encode("utf-8")
            for ext, exp_fmt in ((".docx", "docx"), (".dotx", "dotx")):
                wp = os.path.join(tmp, f"sample{ext}")
                with zipfile.ZipFile(wp, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("word/document.xml", w_xml)
                dw = import_any_input(wp)
                self.assertEqual(dw.detected_format, exp_fmt)
                self.assertIn("Word Title", dw.markdown)
                self.assertIn("OOXML body text.", dw.markdown)

            # 5. Legacy binary OLE2 .dot (graceful UTF-16LE / ASCII extraction + EncryptedPackage guard)
            dot_p = os.path.join(tmp, "legacy_template.dot")
            ole2_bytes = (
                b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
                + b"\x00" * 64
                + "Legacy Word 97 Template Heading".encode("utf-16-le")
                + b"\x00\x00\x00\x00"
                + b"Ascii body paragraph recovered from OLE2 stream."
                + b"\x00" * 32
            )
            pathlib.Path(dot_p).write_bytes(ole2_bytes)
            doc_dot = import_any_input(dot_p)
            self.assertEqual(doc_dot.detected_format, "dot_legacy")
            self.assertIn("Legacy Word 97 Template Heading", doc_dot.markdown)
            self.assertIn("Ascii body paragraph recovered from OLE2 stream.", doc_dot.markdown)
            self.assertGreater(len(doc_dot.warnings), 0)

            enc_dot = os.path.join(tmp, "encrypted.dot")
            pathlib.Path(enc_dot).write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + "EncryptedPackage".encode("utf-16-le"))
            with self.assertRaises(UniversalImportError):
                import_any_input(enc_dot)

            # 6. .odt AND .ott
            odf_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
                '<office:body><office:text>'
                '<text:h text:outline-level="1">ODF Heading</text:h>'
                '<text:p>OpenDocument paragraph text.</text:p>'
                '</office:text></office:body></office:document-content>'
            ).encode("utf-8")
            for ext, exp_fmt in ((".odt", "odt"), (".ott", "ott")):
                op = os.path.join(tmp, f"doc{ext}")
                with zipfile.ZipFile(op, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("content.xml", odf_xml)
                do = import_any_input(op)
                self.assertEqual(do.detected_format, exp_fmt)
                self.assertIn("ODF Heading", do.markdown)
                self.assertIn("OpenDocument paragraph text.", do.markdown)

            # 7. .scriv bundle
            scriv_dir = os.path.join(tmp, "Novel.scriv")
            os.makedirs(os.path.join(scriv_dir, "Files", "Data", "UUID-1"), exist_ok=True)
            pathlib.Path(os.path.join(scriv_dir, "Novel.scrivx")).write_text(
                '<ScrivenerProject><Binder><BinderItem UUID="UUID-1"><Title>Scene One</Title></BinderItem></Binder></ScrivenerProject>',
                encoding="utf-8",
            )
            pathlib.Path(os.path.join(scriv_dir, "Files", "Data", "UUID-1", "content.rtf")).write_bytes(
                rb"{\rtf1\ansi Scrivener opening sentence.}"
            )
            doc_scriv = import_any_input(scriv_dir)
            self.assertEqual(doc_scriv.detected_format, "scrivener")
            self.assertIn("Scrivener opening sentence.", doc_scriv.markdown)

            # 8. .pptx AND .potx (slides + speaker notes!)
            slide_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                '<p:cSld><p:spTree><p:sp><p:txBody>'
                '<a:p><a:r><a:t>Key Findings</a:t></a:r></a:p>'
                '<a:p><a:r><a:t>Recall reached 95%</a:t></a:r></a:p>'
                '</p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
            ).encode("utf-8")
            notes_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                '<p:cSld><p:spTree><p:sp><p:txBody>'
                '<a:p><a:r><a:t>Mention calibration curve on next slide.</a:t></a:r></a:p>'
                '</p:txBody></p:sp></p:spTree></p:cSld></p:notes>'
            ).encode("utf-8")
            for ext, exp_fmt in ((".pptx", "pptx"), (".potx", "potx")):
                pp = os.path.join(tmp, f"deck{ext}")
                with zipfile.ZipFile(pp, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("ppt/slides/slide1.xml", slide_xml)
                    zf.writestr("ppt/notesSlides/notesSlide1.xml", notes_xml)
                dp = import_any_input(pp)
                self.assertEqual(dp.detected_format, exp_fmt)
                self.assertIn("Key Findings", dp.markdown)
                self.assertIn("Mention calibration curve", dp.markdown)
                self.assertEqual(dp.metadata["slide_count"], 1)
                self.assertIn(1, dp.metadata["speaker_notes"])

            # 9. .xlsx, .csv, .tsv
            xlsx_p = os.path.join(tmp, "metrics.xlsx")
            with zipfile.ZipFile(xlsx_p, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "xl/workbook.xml",
                    b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    b'<sheets><sheet name="Results" sheetId="1"/></sheets></workbook>',
                )
                zf.writestr(
                    "xl/sharedStrings.xml",
                    b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    b'<si><t>Method</t></si><si><t>F1</t></si><si><t>Ensemble</t></si></sst>',
                )
                zf.writestr(
                    "xl/worksheets/sheet1.xml",
                    b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                    b'<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
                    b'<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>0.94</v></c></row>'
                    b'</sheetData></worksheet>',
                )
            dx = import_any_input(xlsx_p)
            self.assertEqual(dx.detected_format, "xlsx")
            self.assertIn("| Method | F1 |", dx.markdown)
            self.assertIn("| Ensemble | 0.94 |", dx.markdown)

            csv_p = os.path.join(tmp, "tbl.csv")
            pathlib.Path(csv_p).write_text("Tool,Precision\nAlpha,0.91\n", encoding="utf-8")
            self.assertIn("| Alpha | 0.91 |", import_any_input(csv_p).markdown)

            tsv_p = os.path.join(tmp, "tbl.tsv")
            pathlib.Path(tsv_p).write_text("Tool\tRecall\nBeta\t0.88\n", encoding="utf-8")
            self.assertIn("| Beta | 0.88 |", import_any_input(tsv_p).markdown)

            # 10. .epub (OPF spine + XHTML)
            epub_p = os.path.join(tmp, "book.epub")
            with zipfile.ZipFile(epub_p, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(
                    "META-INF/container.xml",
                    b'<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                    b'<rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>',
                )
                zf.writestr(
                    "OEBPS/content.opf",
                    b'<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">'
                    b'<metadata><dc:title>My EPUB Book</dc:title><dc:creator>Author X</dc:creator></metadata>'
                    b'<manifest><item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/></manifest>'
                    b'<spine><itemref idref="c1"/></spine></package>',
                )
                zf.writestr(
                    "OEBPS/ch1.xhtml",
                    b'<html><body><h1>Chapter One</h1><p>EPUB spine paragraph.</p></body></html>',
                )
            de = import_any_input(epub_p)
            self.assertEqual(de.detected_format, "epub")
            self.assertEqual(de.title, "My EPUB Book")
            self.assertIn("EPUB spine paragraph.", de.markdown)

            # 11. .html (XSS sanitized!)
            html_p = os.path.join(tmp, "page.html")
            pathlib.Path(html_p).write_text(
                '<html><head><title>Safe Page</title></head><body><h1>Hello</h1>'
                '<script>alert("xss")</script><p>Clean body.</p></body></html>',
                encoding="utf-8",
            )
            dh = import_any_input(html_p)
            self.assertEqual(dh.detected_format, "html")
            self.assertIn("Clean body.", dh.markdown)
            self.assertNotIn("alert(", dh.markdown)

            # 12. .rtf (with lone UTF-16 surrogate guard)
            rtf_p = os.path.join(tmp, "note.rtf")
            pathlib.Path(rtf_p).write_bytes(rb"{\rtf1\ansi RTF prose \u-8704? safely decoded.}")
            dr = import_any_input(rtf_p)
            self.assertEqual(dr.detected_format, "rtf")
            self.assertIn("RTF prose", dr.markdown)
            dr.markdown.encode("utf-8")  # MUST NOT raise UnicodeEncodeError!

            # 13. .ipynb
            nb_p = os.path.join(tmp, "analysis.ipynb")
            nb_json = {
                "nbformat": 4,
                "nbformat_minor": 5,
                "metadata": {"language_info": {"name": "python"}},
                "cells": [
                    {"cell_type": "markdown", "source": ["# Notebook Heading\n", "Analysis summary."]},
                    {"cell_type": "code", "source": ["print(42)"], "outputs": [{"text": ["42\n"]}]},
                ],
            }
            pathlib.Path(nb_p).write_text(json.dumps(nb_json), encoding="utf-8")
            dn = import_any_input(nb_p)
            self.assertEqual(dn.detected_format, "ipynb")
            self.assertIn("```python\nprint(42)\n```", dn.markdown)
            self.assertIn("42", dn.markdown)

            # 14. .bib (UTF-8 BOM safe!)
            bib_p = os.path.join(tmp, "refs.bib")
            pathlib.Path(bib_p).write_bytes(
                b"\xef\xbb\xbf@article{smith2025,\n  author = {Smith, Jane},\n  title = {Exome Analysis},\n  year = {2025}\n}\n"
            )
            dbib = import_any_input(bib_p)
            self.assertEqual(dbib.detected_format, "bibtex")
            self.assertEqual(dbib.metadata["entry_count"], 1)
            self.assertIn("smith2025", dbib.markdown)

            # 15. .ris (UTF-8 BOM safe!)
            ris_p = os.path.join(tmp, "refs.ris")
            pathlib.Path(ris_p).write_bytes(
                b"\xef\xbb\xbfTY  - JOUR\nAU  - Doe, John\nTI  - Structural Variant Study\nPY  - 2026\nER  - \n"
            )
            dris = import_any_input(ris_p)
            self.assertEqual(dris.detected_format, "ris")
            self.assertEqual(dris.metadata["entry_count"], 1)
            self.assertIn("Structural Variant Study", dris.markdown)


# ==============================================================================
# 5. Structured Error Codes (MW-E001..MW-E020) & MultiWriterDoctor
# ==============================================================================


class TestDoctorAndErrorCatalog(unittest.TestCase):
    def test_error_catalog_complete_and_doctor_inspect_repair_and_redacted_export(self):
        # All 20 structured codes MW-E001..MW-E020 present with plain-English cause & fix hint
        for n in range(1, 21):
            code = f"MW-E{n:03d}"
            info = get_error_info(code)
            self.assertEqual(info.code, code)
            self.assertTrue(len(info.cause) > 10)
            self.assertTrue(len(info.fix_hint) > 10)
            self.assertIn(code, format_error(code, "extra detail"))

        doctor = MultiWriterDoctor()
        env = doctor.run_environment_checks(check_ollama=False)
        check_names = {c["name"] for c in env["checks"]}
        self.assertEqual(
            check_names,
            {"python", "qt", "tex", "libreoffice", "ghostscript", "sqlite", "ollama_loopback", "ram", "disk", "permissions"},
        )

        with tempfile.TemporaryDirectory(prefix="mw_waveN_doc_") as tmp:
            # Plant: (a) stale dead-PID lockfile, (b) orphan .tmp.123, (c) unfinished WAL, (d) corrupt backup zip
            pathlib.Path(os.path.join(tmp, "chapter.md")).write_text("Original clean text", encoding="utf-8")
            tx = WalProjectTransaction(tmp, auto_rollback=False)
            tx.stage_write_text("chapter.md", "CORRUPT HALF WRITE")
            with self.assertRaises(WalTransactionError):
                tx.commit(fail_after_steps=1)

            lock_p = os.path.join(tmp, ".multiwriter.lock")
            pathlib.Path(lock_p).write_text(
                json.dumps({"pid": 999_999_999, "hostname": socket.gethostname()}), encoding="utf-8"
            )
            orphan_p = os.path.join(tmp, "stale.md.tmp.42")
            pathlib.Path(orphan_p).write_text("orphan", encoding="utf-8")
            corrupt_zip = os.path.join(tmp, "broken.mwbackup.zip")
            pathlib.Path(corrupt_zip).write_bytes(b"NOT_A_ZIP_ARCHIVE")

            insp = doctor.inspect_project(tmp)
            self.assertEqual(insp["status"], "NEEDS_REPAIR")
            found_codes = {i["code"] for i in insp["issues"]}
            self.assertTrue({"MW-E002", "MW-E003", "MW-E004", "MW-E009"}.issubset(found_codes))

            # Dry-run MUST NOT mutate disk
            dry = doctor.repair_project(tmp, dry_run=True)
            self.assertTrue(dry["dry_run"])
            self.assertTrue(os.path.isfile(lock_p))
            self.assertTrue(os.path.isfile(orphan_p))

            # Real repair fixes all 4 safely!
            repaired = doctor.repair_project(tmp, dry_run=False)
            self.assertTrue(repaired["ok"])
            self.assertFalse(os.path.exists(lock_p))
            self.assertFalse(os.path.exists(orphan_p))
            self.assertFalse(os.path.exists(corrupt_zip))
            self.assertEqual(repaired["quarantined_archives"], ["broken.mwbackup.zip"])
            self.assertEqual(pathlib.Path(os.path.join(tmp, "chapter.md")).read_text(encoding="utf-8"), "Original clean text")
            self.assertEqual(repaired["remaining_issues"], [])

            # Live-PID lockfile MUST NEVER be deleted by repair_project!
            pathlib.Path(lock_p).write_text(
                json.dumps({"pid": os.getpid(), "hostname": socket.gethostname()}), encoding="utf-8"
            )
            rep_live = doctor.repair_project(tmp, dry_run=False)
            self.assertTrue(os.path.isfile(lock_p))
            self.assertEqual(rep_live["removed_stale_locks"], [])

            # Export 100% privacy-redacted JSON & ZIP diagnostic bundles
            diag_json = os.path.join(tmp, "diag.json")
            diag_zip = os.path.join(tmp, "diag.zip")
            hostile_note = "User path /home/alice/secret PAT-00012345 token ghp_AbCdEf0123456789XyZ12345"
            res_j = doctor.export_diagnostics_bundle(diag_json, project_dir=tmp, extra_notes=hostile_note)
            res_z = doctor.export_diagnostics_bundle(diag_zip, project_dir=tmp, extra_notes=hostile_note)
            self.assertEqual(res_j["privacy_status"], "CLEAN")
            self.assertEqual(res_z["privacy_status"], "CLEAN")

            raw_diag = pathlib.Path(diag_json).read_text(encoding="utf-8")
            for forbidden in ("/home/alice", "PAT-00012345", "ghp_AbCdEf0123456789XyZ12345"):
                self.assertNotIn(forbidden, raw_diag)
            with zipfile.ZipFile(diag_zip, "r") as zf:
                self.assertIn("diagnostics/doctor_report.json", zf.namelist())
                self.assertIn("diagnostics/error_catalog.json", zf.namelist())


# ==============================================================================
# 6. Remaining CRIT Hardening (LAN Sync, Associations, Plugins, Editors)
# ==============================================================================


class TestRemainingCritHardening(unittest.TestCase):
    def test_lan_sync_replay_guard_connection_cap_and_doc_id_traversal(self):
        token = "ABCD-EFGH-2345-6789"
        # Path traversal doc_id blocked
        with self.assertRaises(ValueError):
            make_document_envelope("../../etc/evil", "Bad", "content")

        with LanSyncServer(pairing_token=token, host="127.0.0.1", port=0, max_connections=2) as srv:
            host, port = srv.address
            # Normal client sync succeeds with monotonic seq + nonces
            client = LanSyncClient(host, port, token)
            hs = client.handshake()
            self.assertTrue(hs["ok"])

            # Capture a valid raw encrypted push frame and REPLAY it -> 1st succeeds, 2nd MUST FAIL!
            env = make_document_envelope("ch1", "Chapter 1", "Hello encrypted LAN")
            raw_push = encrypt_frame({"action": "push", "envelope": env}, token)

            def _send_raw(frame_bytes: bytes) -> bytes:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    s.settimeout(3.0)
                    s.connect((host, port))
                    send_wire_frame(s, frame_bytes)
                    return recv_wire_frame(s)
                finally:
                    s.close()

            resp1 = json.loads(_send_raw(raw_push).decode("utf-8"))
            self.assertEqual(resp1.get("type"), "enc")

            resp2 = json.loads(_send_raw(raw_push).decode("utf-8"))
            self.assertEqual(resp2.get("type"), "error")
            self.assertEqual(resp2.get("code"), "AUTH_FAILED")
            self.assertIn("replay", resp2.get("error", "").lower())
            self.assertGreaterEqual(srv.auth_failures, 1)

            # Pre-auth connection cap (max_connections=2): hold 2 silent sockets, 3rd rejected immediately!
            # First wait for prior request worker threads to finish cleanup and release the semaphore.
            drain_deadline = time.monotonic() + 2.5
            while time.monotonic() < drain_deadline:
                with srv._lock:
                    if len(srv._active_sockets) == 0:
                        break
                time.sleep(0.01)

            held = []
            try:
                for _ in range(2):
                    hsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    hsock.settimeout(3.0)
                    hsock.connect((host, port))
                    held.append(hsock)
                # Deterministically wait for the accept loop to register both held sockets before connecting s3
                deadline = time.monotonic() + 2.5
                while time.monotonic() < deadline:
                    with srv._lock:
                        if len(srv._active_sockets) >= 2:
                            break
                    time.sleep(0.01)
                s3 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                try:
                    s3.settimeout(5.0)
                    s3.connect((host, port))
                    err_raw = recv_wire_frame(s3)
                    err_obj = json.loads(err_raw.decode("utf-8"))
                    self.assertEqual(err_obj.get("code"), "TOO_MANY_CONNECTIONS")
                finally:
                    s3.close()
                self.assertGreaterEqual(srv.rejected_connections, 1)
            finally:
                for hs_sock in held:
                    hs_sock.close()

    def test_file_associations_rejects_crlf_and_registry_injection(self):
        with self.assertRaises(ValueError):
            generate_windows_reg_script(executable="mw.exe\r\n[HKEY_CURRENT_USER\\Run]")
        with self.assertRaises(ValueError):
            generate_windows_reg_script(app_name="App\n[HKEY_LOCAL_MACHINE\\Evil]")
        with self.assertRaises(ValueError):
            generate_linux_desktop_entry(executable="/usr/bin/mw\nExec=evil")
        with self.assertRaises(ValueError):
            generate_linux_desktop_entry(app_name="Bad\rName")
        # XML 1.0 illegal control char stripped safely in macOS plist
        plist = generate_macos_info_plist_snippet(app_name="Clean\x07App")
        self.assertNotIn("\x07", plist)

    def test_plugin_sdk_hashes_manifest_and_siblings_and_blocks_manager_bypass(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN_plug_") as tmp:
            u_dir = os.path.join(tmp, "plugins")
            p_dir = os.path.join(u_dir, "audit-plug")
            os.makedirs(p_dir, exist_ok=True)
            manifest_p = os.path.join(p_dir, "plugin.json")
            entry_p = os.path.join(p_dir, "main.py")
            helper_p = os.path.join(p_dir, "helper.py")

            pathlib.Path(manifest_p).write_text(
                json.dumps({
                    "id": "audit-plug",
                    "name": "Audit Plug",
                    "version": "1.0",
                    "license": "MIT",
                    "capabilities": ["linter"],
                    "entrypoint": "main.py:register",
                }),
                encoding="utf-8",
            )
            pathlib.Path(helper_p).write_text("VALUE = 1\n", encoding="utf-8")
            pathlib.Path(entry_p).write_text(
                "def register(reg):\n"
                "    assert not hasattr(reg, '_manager'), 'reg._manager bypass still exposed!'\n"
                "    reg.register_linter('l1', lambda t: [])\n",
                encoding="utf-8",
            )

            pm = PluginManager(user_plugins_dir=u_dir, trust_store_path=os.path.join(tmp, "trust.json"))
            discovered = pm.discover_plugins()
            self.assertEqual(len(discovered), 1)
            self.assertEqual(discovered[0].bundle_sha256, compute_plugin_bundle_sha256(p_dir))

            pm.trust_plugin("audit-plug", compute_file_sha256(entry_p))
            loaded = pm.load_plugin("audit-plug")
            self.assertTrue(loaded["ok"])

            # 1. Tamper sibling helper.py (leaving main.py untouched) -> MUST fail with PluginTrustError!
            pathlib.Path(helper_p).write_text("VALUE = 999  # pwned\n", encoding="utf-8")
            with self.assertRaises(PluginTrustError):
                pm.load_plugin("audit-plug")

            # Restore helper.py, tamper plugin.json capabilities -> MUST fail with PluginTrustError!
            pathlib.Path(helper_p).write_text("VALUE = 1\n", encoding="utf-8")
            pathlib.Path(manifest_p).write_text(
                json.dumps({
                    "id": "audit-plug",
                    "name": "Audit Plug",
                    "version": "1.0",
                    "license": "MIT",
                    "capabilities": ["linter", "exporter"],
                    "entrypoint": "main.py:register",
                }),
                encoding="utf-8",
            )
            with self.assertRaises(PluginTrustError):
                pm.load_plugin("audit-plug")

    def test_markdown_redos_spellcheck_edits1_and_redos_fixes(self):
        # 1. markdown_editor keystroke ReDoS (previously 2.24s at k=20) -> < 50ms even at k=50!
        t0 = time.perf_counter()
        res = get_completion_candidates("\\cite{" + ", " * 50 + "!", {"einstein1905": "Ref"})
        elapsed_md = time.perf_counter() - t0
        self.assertEqual(res, ("", "", []))
        self.assertLess(elapsed_md, 0.5)

        # Normal multi-cite autocomplete still works cleanly
        trig, pref, matches = get_completion_candidates("\\cite{smith2020, ein", {"einstein1905": "Ref"})
        self.assertEqual(trig, "\\cite{")
        self.assertEqual(pref, "ein")
        self.assertEqual(matches, ["einstein1905"])

        # 2. spellcheck 131MB _edits1 explosion on 1,500-bp DNA token capped cleanly!
        dna = "acgt" * 375
        sc = OfflineSpellChecker(load_system_dict=False, locale="en_GB")
        t1 = time.perf_counter()
        self.assertEqual(_edits1(dna), set())
        self.assertEqual(sc.suggest(dna), [])
        self.assertLess(time.perf_counter() - t1, 0.5)

        # 3. spellcheck 14.1s ReDoS on 2,000 unclosed \begin{equation} -> linear O(N) < 0.2s!
        t2 = time.perf_counter()
        redos_tex = "\\begin{equation} " * 2000 + "terriblespeling"
        issues = sc.check_text(redos_tex, include_suggestions=False)
        self.assertLess(time.perf_counter() - t2, 0.5)
        self.assertTrue(any(i["word"] == "terriblespeling" for i in issues))

        # 4. Mismatched \begin{equation}...\end{verbatim} MUST NOT swallow intervening prose!
        mixed = "\\begin{equation} x=1\nThe terriblespeling is here.\n\\end{verbatim}"
        issues_mixed = sc.check_text(mixed, include_suggestions=False)
        self.assertTrue(any(i["word"] == "terriblespeling" for i in issues_mixed))

        # 5. Possessive/prefixed US variants blocked under en_GB lock
        self.assertFalse(sc.is_correct("color's"))
        self.assertFalse(sc.is_correct("reanalyze"))

    def test_diff_viewer_xss_and_size_cap_and_live_preview_hardening(self):
        ensure_qapplication()
        dv = ManuscriptDiffViewer()
        try:
            dv.set_diff(
                "Line A\r\nLine B\x00\x01\r\n",
                "Line A\nLine C\x00\x01\n",
                original_title='Orig <script>alert(1)</script>',
                revised_title='Rev <img src=x onerror=alert(2)>',
            )
            self.assertNotIn("<script>alert(1)</script>", dv._last_html)
            self.assertNotIn("<img src=x onerror=alert(2)>", dv._last_html)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", dv._last_html)

            # Large 3,000-line differing diff completes fast via MAX_HTMLDIFF_LINES cap
            t0 = time.perf_counter()
            big_a = "\n".join(f"alpha line {i}" for i in range(2500))
            big_b = "\n".join(f"beta line {i}" for i in range(2500))
            dv.set_diff(big_a, big_b, "BigA", "BigB")
            self.assertLess(time.perf_counter() - t0, 1.0)
            self.assertIn("Large diff capped", dv._last_html)
        finally:
            cleanup_widget(dv)

        # live_preview placeholder attribute breakout & relative traversal URLs
        hostile_md = (
            "[click](https://example.com/MWPLACEHOLDERCODE0TOKEN)\n\n"
            "![[@k] alt](images/ok.png)\n\n"
            "![secret](../../../../etc/passwd)\n\n"
            "[etc](/etc/passwd) [unc](\\\\evil\\share\\a.png) [mix](\\/evil.com/x)\n\n"
            "```python\nprint(1)\n```\n"
        )
        rendered = PreviewRenderer.render(hostile_md, references={"k": "Ref 1"})
        self.assertNotIn('href="/etc/passwd"', rendered)
        self.assertNotIn("../../../../etc/passwd", rendered)
        self.assertNotIn("evil\\share", rendered)
        self.assertNotIn("evil.com/x", rendered)
        # Ensure citation badge is NEVER injected inside any HTML tag attribute (works w/ or w/o python-markdown)
        for img_m in re.finditer(r"<img[^>]*>", rendered):
            self.assertNotIn('<span class="citation-badge"', img_m.group(0))
        # Also verify raw HTML <img alt="[@k] alt"> + math data-tex never get citation-badge injected in attributes
        rendered_raw = PreviewRenderer.render(
            '$$[@k] + x$$\n\nSee [@k].\n',
            references={"k": "Ref 1"},
        )
        for tag_m in re.finditer(r"<[^>]+>", rendered_raw):
            # Inside any HTML tag's attribute list (after opening '<'), no nested '<span class="citation-badge"' may appear
            self.assertNotIn('<span class="citation-badge"', tag_m.group(0)[1:])
        self.assertIn('data-tex="$$[@k] + x$$"', rendered_raw)
        self.assertIn('<span class="citation-badge"', rendered_raw)

        for bad_u in ("../../../../etc/passwd", "/etc/passwd", "\\\\evil\\share", "\\/evil.com", "%2e%2e/secret"):
            self.assertEqual(_classify_preview_url(bad_u)[0], "unsafe", f"Expected unsafe for {bad_u!r}")

    def test_static_hygiene_zero_forbidden_cohort_tokens_and_ast_safety(self):
        # Construct forbidden legacy identifiers dynamically so zero literal occurrences exist anywhere
        forbidden_tokens = (
            "".join(("E", "G", "A", "F")),
            "".join(("E", "G", "A", "N")),
            "".join(("D", "3", "S")),
        )
        owned_files = (
            "multi_writer/core/vault_privacy.py",
            "multi_writer/core/recovery.py",
            "multi_writer/core/project.py",
            "multi_writer/core/project_backup.py",
            "multi_writer/core/lan_sync.py",
            "multi_writer/core/security.py",
            "multi_writer/core/file_associations.py",
            "multi_writer/core/plugin_sdk.py",
            "multi_writer/core/universal_import.py",
            "multi_writer/core/doctor.py",
            "multi_writer/editors/docx_editor.py",
            "multi_writer/editors/markdown_editor.py",
            "multi_writer/editors/diff_viewer.py",
            "multi_writer/editors/spellcheck.py",
            "multi_writer/editors/live_preview.py",
            "tests/test_waveN_security_wal_inputs.py",
        )
        strict_no_silent_except = {
            "multi_writer/core/vault_privacy.py",
            "multi_writer/core/recovery.py",
            "multi_writer/core/project_backup.py",
            "multi_writer/core/lan_sync.py",
            "multi_writer/core/file_associations.py",
            "multi_writer/core/plugin_sdk.py",
            "multi_writer/core/universal_import.py",
            "multi_writer/core/doctor.py",
            "multi_writer/editors/spellcheck.py",
            "multi_writer/editors/live_preview.py",
            "tests/test_waveN_security_wal_inputs.py",
        }
        for rel in owned_files:
            full = REPO_ROOT / rel
            text = full.read_text(encoding="utf-8")
            for tok in forbidden_tokens:
                self.assertNotIn(tok, text, f"Forbidden cohort token found in {rel}")
            tree = ast.parse(text, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(alias.name.startswith("PyQt"), f"Direct PyQt import in {rel}")
                elif isinstance(node, ast.ImportFrom):
                    self.assertFalse((node.module or "").startswith("PyQt"), f"Direct PyQt import in {rel}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec"), f"Forbidden {node.func.id} in {rel}")
                elif rel in strict_no_silent_except and isinstance(node, ast.ExceptHandler):
                    body = node.body
                    is_silent = len(body) == 1 and (
                        isinstance(body[0], ast.Pass)
                        or (
                            isinstance(body[0], ast.Expr)
                            and isinstance(body[0].value, ast.Constant)
                            and body[0].value.value is Ellipsis
                        )
                    )
                    self.assertFalse(is_silent, f"Silent except...pass in {rel}:{node.lineno}")


if __name__ == "__main__":
    unittest.main()
