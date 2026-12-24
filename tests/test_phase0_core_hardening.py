"""
Phase 0 Core Hardening & Regression Verification Suite.
Covers security, HTMLParser sanitization, VaultEncryption (MWV1 AAD & MWFB key separation/full-header MAC),
Zip Slip/Zip Bomb guards, atomic_write parent-dir fsync, CrashRecoveryJournal durability,
MultiWriterProject persistence/integrity/snapshots/word counts, Scrivener widgets, Scrivenings,
Plottr persistence/isolation, yWriter 7 XML/RTF, BM25 indexer, Snowflake Wizard, EntityBible,
ChapterSceneManager, ReferenceManager, Offline Analytics, and OfflineAIEngine SSRF/chunking guards.
"""

import io
import os
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.qt_test_helpers import ensure_qapplication

from multi_writer.core.security import (
    HTMLSanitizer, PathSecurity, VaultEncryption, SecurityError
)
from multi_writer.core.recovery import atomic_write, CrashRecoveryJournal
from multi_writer.core.project import MultiWriterProject, BinderItem
from multi_writer.core.ywriter_io import YWriterIO
from multi_writer.core.rust_accelerator import HighPerformanceTextIndexer
from multi_writer.core.snowflake_wizard import SnowflakeWizard
from multi_writer.core.entity_bible import EntityBible, DialogueTracker, ManuscriptStructureEngine
from multi_writer.core.chapter_scene_manager import ChapterSceneManager

from multi_writer.scrivener.inspector import InspectorPanel
from multi_writer.scrivener.binder import BinderTreeWidget
from multi_writer.scrivener.scrivenings import ScriveningsEngine
from multi_writer.scrivener.corkboard import IndexCardWidget, CorkboardView
from multi_writer.scrivener.characters import CharacterDossierTab

from multi_writer.plottr.timeline import PlotTimelineData, SceneCard
from multi_writer.plottr.ui_tab import PlottrTimelineTab, QMessageBox as PlottrQMessageBox

from multi_writer.references.manager import ReferenceManager, ReferenceItem
from multi_writer.analysis.graphs import ManuscriptAnalytics
from multi_writer.analysis.grammar import OfflineGrammarChecker
from multi_writer.analysis.stats import compute_text_statistics, strip_markup_for_readability
from multi_writer.analysis.nlp_context import LocalEntityTracker
from multi_writer.ai.offline_ai import OfflineAIEngine, LocalAIConfig


_QT_APP = None


def _ensure_qt_app():
    """Initialize and retain a singleton offscreen QApplication via qt_compat (PySide6/PyQt6 safe)."""
    global _QT_APP
    _QT_APP = ensure_qapplication()
    return _QT_APP


class TestSecuritySanitizerAndCryptoHardening(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="mw_p0_sec_")

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_html_sanitizer_strict_allowlist_and_bypass_defenses(self):
        payload = (
            '<p>Safe <strong>prose</strong> &amp; text</p>'
            '<svg onload="alert(1)"><script>evil_svg()</script><circle /></svg>'
            '<style>body { background: url(javascript:alert(1)); }</style>'
            '<script>alert("xss")</script >'
            '<math><mtext><img src=x onerror=alert(1)></mtext></math>'
            '<iframe src="https://evil.example">frame_body</iframe>'
            '<object data="evil.swf">obj</object>'
            '<embed src="evil.swf" />'
            '<base href="https://evil.example/">'
            '<form action="https://evil.example"><input type="text" onfocus="alert(1)" /></form>'
            '<meta http-equiv="refresh" content="0;url=javascript:alert(1)">'
            '<link rel="stylesheet" href="https://evil.example/x.css">'
            '<img/src="images/pic.png"/onerror="alert(1)">'
            '<a href="&#x6A;avascript:alert(1)" onclick="steal()">EntityJS</a>'
            '<a href="java&#x09;script:alert(2)">TabJS</a>'
            '<a href="vbscript:msgbox(1)">VBS</a>'
            '<a href="data:text/html,<script>alert(1)</script>">DataURI</a>'
            '<a href="https://example.org/doc?a=1&b=2" title=\'say "hi"\'>GoodLink</a>'
            '<a href="mailto:author@example.org">Email</a>'
            '<a href="#section-1">Anchor</a>'
            '<!--MERMAID_BLOCK_0-->'
            '<!-- user comment <script>bad()</script> -->'
        )
        cleaned = HTMLSanitizer.sanitize(payload)

        # Safe content & allowed links preserved with proper escaping
        self.assertIn("<p>Safe <strong>prose</strong> &amp; text</p>", cleaned)
        self.assertIn('src="images/pic.png"', cleaned)
        self.assertIn('href="https://example.org/doc?a=1&amp;b=2"', cleaned)
        self.assertIn('title="say &quot;hi&quot;"', cleaned)
        self.assertIn('href="mailto:author@example.org"', cleaned)
        self.assertIn('href="#section-1"', cleaned)
        self.assertIn("<!--MERMAID_BLOCK_0-->", cleaned)

        # Dangerous tags, bodies, attributes, schemes, and arbitrary comments strictly stripped
        for forbidden in (
            "<svg", "<style", "<script", "<math", "<iframe", "<object", "<embed",
            "<base", "<form", "<input", "<meta", "<link",
            "evil_svg", "alert(", "steal()", "onerror", "onclick", "onfocus", "onload",
            "javascript:", "vbscript:", "data:text/html", "frame_body", "user comment"
        ):
            self.assertNotIn(forbidden.lower(), cleaned.lower(), f"Forbidden token leaked: {forbidden}")

    def test_path_security_symlink_escape_and_sanitize_filename(self):
        base = os.path.join(self.test_dir, "base")
        outside = os.path.join(self.test_dir, "outside")
        os.makedirs(base, exist_ok=True)
        os.makedirs(outside, exist_ok=True)
        secret = os.path.join(outside, "secret.txt")
        with open(secret, "w", encoding="utf-8") as f:
            f.write("top secret")

        # Create symlink inside base pointing outside base
        # (Windows runners without SeCreateSymbolicLinkPrivilege raise OSError/WinError 1314)
        link_path = os.path.join(base, "escape_link")
        symlink_created = False
        try:
            os.symlink(outside, link_path)
            symlink_created = True
        except (OSError, NotImplementedError):
            symlink_created = False

        if symlink_created:
            with self.assertRaises(SecurityError):
                PathSecurity.safe_join(base, "escape_link", "secret.txt")

        # Valid inside path still succeeds
        ok_path = PathSecurity.safe_join(base, "docs", "chapter1.md")
        self.assertTrue(ok_path.startswith(os.path.realpath(base)))

        # sanitize_filename maps '.', '..', dot-only, and empty to 'untitled'
        self.assertEqual(PathSecurity.sanitize_filename("."), "untitled")
        self.assertEqual(PathSecurity.sanitize_filename(".."), "untitled")
        self.assertEqual(PathSecurity.sanitize_filename("..."), "untitled")
        self.assertEqual(PathSecurity.sanitize_filename(""), "untitled")
        self.assertEqual(PathSecurity.sanitize_filename("   "), "untitled")
        self.assertEqual(PathSecurity.sanitize_filename("a/b/.."), "untitled")
        self.assertTrue(PathSecurity.sanitize_filename("CON").startswith("_"))
        self.assertEqual(PathSecurity.sanitize_filename("scene_1.md"), "scene_1.md")

    def test_vault_mwfb_key_separation_and_full_header_tamper_detection(self):
        # Use reduced iterations strictly inside this test for fast deterministic verification
        with mock.patch.object(VaultEncryption, "ITERATIONS", 1000), \
             mock.patch.object(VaultEncryption, "LEGACY_ITERATIONS", 500):
            salt = os.urandom(16)
            nonce = os.urandom(12)
            enc_key, mac_key = VaultEncryption._derive_fallback_keys("StrongPass!2026", salt, 1000)
            self.assertEqual(len(enc_key), 32)
            self.assertEqual(len(mac_key), 32)
            self.assertNotEqual(enc_key, mac_key)

            plaintext = b"Sensitive academic thesis draft chapter 4."
            payload = VaultEncryption._fallback_encrypt(plaintext, "StrongPass!2026", salt, nonce)
            self.assertTrue(payload.startswith(b"MWFB"))
            self.assertEqual(VaultEncryption.decrypt_bytes(payload, "StrongPass!2026"), plaintext)

            # Tamper 1: flip a bit in NONCE (bytes 20..32) -> MUST raise SecurityError!
            bad_nonce = bytearray(payload)
            bad_nonce[25] ^= 0x01
            with self.assertRaises(SecurityError):
                VaultEncryption.decrypt_bytes(bytes(bad_nonce), "StrongPass!2026")

            # Tamper 2: flip a bit in SALT (bytes 4..20) -> MUST raise SecurityError!
            bad_salt = bytearray(payload)
            bad_salt[10] ^= 0x80
            with self.assertRaises(SecurityError):
                VaultEncryption.decrypt_bytes(bytes(bad_salt), "StrongPass!2026")

            # Tamper 3: flip a bit in CIPHERTEXT -> MUST raise SecurityError!
            bad_ct = bytearray(payload)
            bad_ct[-1] ^= 0xFF
            with self.assertRaises(SecurityError):
                VaultEncryption.decrypt_bytes(bytes(bad_ct), "StrongPass!2026")

    def test_vault_mwv1_binds_header_aad_and_supports_legacy_read(self):
        """Verifies MWV1 passes magic+salt+nonce as AAD on encrypt and falls back cleanly for legacy zero-AAD vaults."""
        recorded_aad = []

        class FakeAESGCM:
            def __init__(self, key):
                self.key = key

            def encrypt(self, nonce, data, aad):
                recorded_aad.append(aad)
                tag = b"AAD1" if aad is not None else b"AAD0"
                return tag + (aad or b"") + data

            def decrypt(self, nonce, ct, aad):
                if ct.startswith(b"AAD1"):
                    expected = ct[4:36]
                    if aad != expected:
                        raise ValueError("AAD mismatch")
                    return ct[36:]
                if ct.startswith(b"AAD0"):
                    if aad is not None:
                        raise ValueError("Legacy zero-AAD expected")
                    return ct[4:]
                raise ValueError("Bad tag")

        class FakePBKDF2HMAC:
            def __init__(self, algorithm, length, salt, iterations):
                self.salt = salt
                self.iterations = iterations
            def derive(self, pwd):
                return (pwd + self.salt)[:32].ljust(32, b"\x00")

        class FakeHashes:
            @staticmethod
            def SHA256():
                return "sha256"

        fake_modules = {
            "cryptography": mock.MagicMock(),
            "cryptography.hazmat": mock.MagicMock(),
            "cryptography.hazmat.primitives": mock.MagicMock(hashes=FakeHashes),
            "cryptography.hazmat.primitives.ciphers": mock.MagicMock(),
            "cryptography.hazmat.primitives.ciphers.aead": mock.MagicMock(AESGCM=FakeAESGCM),
            "cryptography.hazmat.primitives.kdf": mock.MagicMock(),
            "cryptography.hazmat.primitives.kdf.pbkdf2": mock.MagicMock(PBKDF2HMAC=FakePBKDF2HMAC),
        }

        with mock.patch.dict("sys.modules", fake_modules):
            enc = VaultEncryption.encrypt_bytes(b"secret", "pw")
            self.assertEqual(len(recorded_aad), 1)
            self.assertEqual(recorded_aad[0], enc[:32])  # magic + salt + nonce bound as AAD!
            self.assertEqual(VaultEncryption.decrypt_bytes(enc, "pw"), b"secret")

            # Legacy zero-AAD MWV1 payload still decrypts cleanly
            legacy_salt = os.urandom(16)
            legacy_nonce = os.urandom(12)
            legacy_payload = b"MWV1" + legacy_salt + legacy_nonce + b"AAD0legacy_secret"
            self.assertEqual(VaultEncryption.decrypt_bytes(legacy_payload, "pw"), b"legacy_secret")

    def test_vault_import_blocks_zip_slip_symlinks_and_zip_bombs(self):
        with mock.patch.object(VaultEncryption, "ITERATIONS", 1000), \
             mock.patch.object(VaultEncryption, "LEGACY_ITERATIONS", 500):
            # 1. Zip Slip archive
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("../../pwned.txt", "evil")
            slip_vault = os.path.join(self.test_dir, "slip.mwvault")
            with open(slip_vault, "wb") as f:
                f.write(VaultEncryption.encrypt_bytes(buf.getvalue(), "pw"))
            with self.assertRaises(SecurityError):
                VaultEncryption.import_vault_to_project(slip_vault, "pw", os.path.join(self.test_dir, "out1"))

            # 2. Zip Symlink member
            buf_sym = io.BytesIO()
            with zipfile.ZipFile(buf_sym, "w") as z:
                zi = zipfile.ZipInfo("evil_link")
                zi.external_attr = (0o120777 << 16)
                z.writestr(zi, "/etc/passwd")
            sym_vault = os.path.join(self.test_dir, "sym.mwvault")
            with open(sym_vault, "wb") as f:
                f.write(VaultEncryption.encrypt_bytes(buf_sym.getvalue(), "pw"))
            with self.assertRaises(SecurityError):
                VaultEncryption.import_vault_to_project(sym_vault, "pw", os.path.join(self.test_dir, "out2"))

            # 3. Zip Bomb limits (file size & file count limits)
            buf_bomb = io.BytesIO()
            with zipfile.ZipFile(buf_bomb, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("huge.txt", "A" * 50_000)
            bomb_vault = os.path.join(self.test_dir, "bomb.mwvault")
            with open(bomb_vault, "wb") as f:
                f.write(VaultEncryption.encrypt_bytes(buf_bomb.getvalue(), "pw"))
            with self.assertRaises(SecurityError):
                VaultEncryption.import_vault_to_project(
                    bomb_vault, "pw", os.path.join(self.test_dir, "out3"),
                    max_file_bytes=4096,
                )

    def test_atomic_write_fsyncs_parent_dir_and_journal_durability(self):
        target = os.path.join(self.test_dir, "durable.txt")
        fsync_calls = []
        real_fsync = os.fsync

        def spy_fsync(fd):
            fsync_calls.append(fd)
            return real_fsync(fd)

        with mock.patch("multi_writer.core.recovery.os.fsync", side_effect=spy_fsync):
            atomic_write(target, "hello durable world")
        # POSIX fsyncs both temp file FD and parent directory FD (>=2); Windows cannot fsync directory FDs (>=1)
        min_fsyncs = 2 if os.name == "posix" else 1
        self.assertGreaterEqual(len(fsync_calls), min_fsyncs)

        # CrashRecoveryJournal: never clears drafts unless explicitly committed=True
        journal = CrashRecoveryJournal(self.test_dir)
        journal.record_dirty_draft("d1", "Chapter 1", "Unsaved gold prose")
        self.assertTrue(journal.has_pending_recovery())

        # Uncommitted clear_all() must preserve drafts!
        cleared = journal.clear_all()
        self.assertFalse(cleared)
        self.assertTrue(journal.has_pending_recovery())
        self.assertEqual(journal.get_recoverable_drafts()["d1"]["content"], "Unsaved gold prose")

        # Corrupt journal is quarantined instead of silently clobbered
        with open(journal.journal_path, "w", encoding="utf-8") as f:
            f.write("{corrupt json")
        journal.record_dirty_draft("d2", "Chapter 2", "Fresh draft")
        corrupt_files = [fn for fn in os.listdir(self.test_dir) if ".recovery_journal.corrupt." in fn]
        self.assertEqual(len(corrupt_files), 1)

        # Disk write errors are NOT swallowed silently
        with mock.patch("multi_writer.core.recovery.atomic_write", side_effect=OSError("ENOSPC: disk full")):
            with self.assertRaises(OSError):
                journal.record_dirty_draft("d3", "Chapter 3", "Should raise")
            self.assertIsNotNone(journal.last_error)

        # Explicit committed=True clears journal cleanly
        self.assertTrue(journal.clear_all(committed=True))
        self.assertFalse(journal.has_pending_recovery())


class TestProjectScrivenerPlottrYWriterHardening(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="mw_p0_proj_")

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_project_dirty_tracking_orphan_repair_snapshots_and_word_counts(self):
        proj = MultiWriterProject(self.test_dir)
        proj.initialize_new(title="Hardening Novel", template="novel")
        self.assertFalse(proj._dirty)

        # 1. Adding a folder marks _dirty = True and persists across save + reload
        folder = proj.add_item("Part II", item_type="folder")
        self.assertTrue(proj._dirty)
        proj.save()
        reloaded = MultiWriterProject(self.test_dir)
        reloaded.load()
        self.assertIn(folder.id, reloaded.items)

        # 2. Permanent delete marks _dirty = True and cleans up snapshots/{item_id}
        doc = reloaded.add_item("Temp Scene", item_type="text", parent_id=folder.id)
        reloaded.save_text(doc.id, "Temporary prose to snapshot and delete.")
        snap_id = reloaded.take_snapshot(doc.id, note="Snap 1")
        snap_dir = os.path.join(reloaded.snapshots_dir, doc.id)
        self.assertTrue(os.path.isdir(snap_dir))
        reloaded.save()
        self.assertFalse(reloaded._dirty)

        reloaded.delete_item(doc.id, permanent=True)
        self.assertTrue(reloaded._dirty)
        self.assertFalse(os.path.exists(snap_dir))
        reloaded.save()
        reloaded2 = MultiWriterProject(self.test_dir)
        reloaded2.load()
        self.assertNotIn(doc.id, reloaded2.items)

        # 3. Missing or corrupt snapshot MUST return False WITHOUT overwriting live document
        live = reloaded2.add_item("Live Scene", item_type="text")
        reloaded2.save_text(live.id, "Precious live manuscript text.")
        good_snap = reloaded2.take_snapshot(live.id, note="Good")
        self.assertFalse(reloaded2.restore_snapshot(live.id, "snap_does_not_exist"))
        self.assertEqual(reloaded2.get_text(live.id), "Precious live manuscript text.")

        # Corrupt snapshot text -> hash mismatch -> returns False without overwriting live text!
        snap_txt_path = os.path.join(reloaded2.snapshots_dir, live.id, f"{good_snap}.txt")
        with open(snap_txt_path, "w", encoding="utf-8") as f:
            f.write("CORRUPTED SNAPSHOT BYTES")
        self.assertFalse(reloaded2.restore_snapshot(live.id, good_snap))
        self.assertEqual(reloaded2.get_text(live.id), "Precious live manuscript text.")

        # 4. Orphan repair registers real <doc_id> with real content & ZERO infinite ghost loop!
        orphan_id = "orphan-real-uuid-9999"
        orphan_path = os.path.join(reloaded2.docs_dir, f"{orphan_id}.md")
        with open(orphan_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("# Lost Chapter\n\nThis orphaned text must survive verbatim.")

        rep1 = reloaded2.verify_and_repair_integrity()
        self.assertFalse(rep1["healthy"])
        self.assertEqual(rep1["orphans_recovered"], 1)
        self.assertIn(orphan_id, reloaded2.items)
        self.assertEqual(reloaded2.items[orphan_id].title, "Lost Chapter")
        self.assertEqual(reloaded2.get_text(orphan_id), "# Lost Chapter\n\nThis orphaned text must survive verbatim.")

        # Second call finds 0 orphans and reports healthy=True (zero duplicate ghosts!)
        item_count_after_1 = len(reloaded2.items)
        rep2 = reloaded2.verify_and_repair_integrity()
        self.assertTrue(rep2["healthy"])
        self.assertEqual(rep2["orphans_recovered"], 0)
        self.assertEqual(len(reloaded2.items), item_count_after_1)

        # 5. Word counts exclude Trash descendants AND character/location/research docs
        clean_dir = os.path.join(self.test_dir, "wc_proj")
        wc_proj = MultiWriterProject(clean_dir)
        wc_proj.initialize_new(title="WC Test", template="empty")
        trash = wc_proj.add_item("Trash", item_type="trash")
        trash_sub = wc_proj.add_item("Deleted Folder", item_type="folder", parent_id=trash.id)
        trashed_doc = wc_proj.add_item("Deleted Scene", item_type="text", parent_id=trash_sub.id)
        wc_proj.save_text(trashed_doc.id, "one two three four five six seven")

        char_doc = wc_proj.add_item("Hero", item_type="character")
        wc_proj.save_text(char_doc.id, "character biography words excluded")
        loc_doc = wc_proj.add_item("Castle", item_type="location")
        wc_proj.save_text(loc_doc.id, "location description words excluded")
        res_doc = wc_proj.add_item("Research", item_type="research")
        wc_proj.save_text(res_doc.id, "research notes words excluded")

        real_scene = wc_proj.add_item("Real Scene", item_type="text")
        wc_proj.save_text(real_scene.id, "alpha beta gamma delta")

        self.assertEqual(wc_proj.get_total_word_count(), 4)
        self.assertEqual(wc_proj.get_manuscript_total_words(), 4)

        # 6. BinderItem.tension_rating coercion for floats, negatives, and extremes
        self.assertEqual(BinderItem("1", "T", tension_rating=9.0).tension_rating, 9)
        self.assertEqual(BinderItem("2", "T", tension_rating=-1).tension_rating, 1)
        self.assertEqual(BinderItem("3", "T", tension_rating=99).tension_rating, 10)
        self.assertEqual(BinderItem("4", "T", tension_rating="8.6").tension_rating, 9)
        self.assertEqual(BinderItem("5", "T", tension_rating="-5").tension_rating, 1)
        self.assertEqual(BinderItem("6", "T", tension_rating=float("nan")).tension_rating, 5)

    def test_scrivener_inspector_binder_scrivenings_corkboard_characters(self):
        _ensure_qt_app()
        proj = MultiWriterProject(self.test_dir)
        proj.initialize_new(title="Scrivener Test", template="novel")
        ch = proj.add_item("Chapter X", item_type="folder")
        s1 = proj.add_item("Scene A", item_type="text", parent_id=ch.id)
        s2 = proj.add_item("Scene B", item_type="text", parent_id=ch.id)
        s3 = proj.add_item("Scene C", item_type="text", parent_id=ch.id)
        s4 = proj.add_item("Scene D", item_type="text", parent_id=ch.id)
        proj.save()
        self.assertFalse(proj._dirty)

        # 1. InspectorPanel marks dirty & supports all yWriter dramatic fields
        insp = InspectorPanel()
        insp.load_item(proj, s1.id)
        self.assertFalse(proj._dirty)  # loading must not mark dirty

        insp.txt_synopsis.setPlainText("Opening intrigue")
        insp.txt_notes.setPlainText("Check timeline")
        insp.cb_status.setCurrentText("Revised")
        insp.cb_label.setCurrentText("Scene")
        insp.sp_target.setValue(1200)
        insp.txt_goal.setText("Steal map")
        insp.txt_conflict.setText("Guards awake")
        insp.txt_outcome.setText("Captured map")
        insp.txt_pov.setText("Alex")
        insp.txt_location.setText("Vault")
        insp.sp_tension.setValue(9)
        insp.chk_unused.setChecked(True)

        self.assertTrue(proj._dirty)
        proj.save()
        reloaded = MultiWriterProject(self.test_dir)
        reloaded.load()
        rs1 = reloaded.items[s1.id]
        self.assertEqual(rs1.synopsis, "Opening intrigue")
        self.assertEqual(rs1.goal, "Steal map")
        self.assertEqual(rs1.conflict, "Guards awake")
        self.assertEqual(rs1.outcome, "Captured map")
        self.assertEqual(rs1.pov_character, "Alex")
        self.assertEqual(rs1.location, "Vault")
        self.assertEqual(rs1.tension_rating, 9)
        self.assertTrue(rs1.is_unused)

        # 2. BinderTreeWidget rename marks dirty + drag-drop downward off-by-one + forbid nesting under 'text'
        binder = BinderTreeWidget()
        binder.load_project(proj)
        proj.save()
        self.assertFalse(proj._dirty)
        self.assertTrue(binder.rename_item(s1.id, "Scene A Renamed"))
        reloaded_r = MultiWriterProject(self.test_dir)
        reloaded_r.load()
        self.assertEqual(reloaded_r.items[s1.id].title, "Scene A Renamed")

        # Drag A (idx 0) onto C (idx 2) -> must land directly after C: [B, C, A, D]
        new_parent, target_idx = BinderTreeWidget.compute_drop_target(proj, s1.id, s3.id)
        self.assertEqual(new_parent, ch.id)
        proj.move_item(s1.id, new_parent, index=target_idx)
        self.assertEqual(proj.items[ch.id].children, [s2.id, s3.id, s1.id, s4.id])

        # Forbid nesting children under 'text' doc
        resolved_parent = BinderTreeWidget.resolve_parent_for_new_child(proj, s2.id)
        self.assertEqual(resolved_parent, ch.id)

        # 3. ScriveningsEngine: rescues inter-scene prose & escapes '-->' in titles
        composed = ScriveningsEngine.compose([
            ("id1", "Act I --> Turn", "Scene 1 prose."),
            ("id2", "Act II", "Scene 2 prose."),
        ])
        self.assertNotIn('title="Act I -->', composed)
        # Inject prose directly between END of id1 and START of id2
        injected = composed.replace(
            '<!-- MW_SCENE_END id="id1" -->\n\n\n<!-- MW_SCENE_START',
            '<!-- MW_SCENE_END id="id1" -->\n\nInter-scene bridge paragraph!\n\n<!-- MW_SCENE_START',
        )
        decomp = ScriveningsEngine.decompose(injected)
        self.assertEqual(decomp["scenes"]["id1"], "Scene 1 prose.")
        self.assertEqual(decomp["scenes"]["id2"], "Scene 2 prose.")
        self.assertIn("Inter-scene bridge paragraph!", decomp["unattributed"])

        # 4. Corkboard HTML escaping
        xss_item = BinderItem("xss1", "<script>alert(1)</script>", status="<b>Draft</b>")
        card = IndexCardWidget(xss_item, 10)
        self.assertIn("&lt;script&gt;", card.lbl_title.text())
        self.assertNotIn("<script>", card.lbl_title.text())
        self.assertIn("&lt;b&gt;Draft&lt;/b&gt;", card.lbl_status.text())

        # 5. CharacterDossierTab: regex parity across Novel/yWriter/Dossier & autosave on switch
        parsed_novel = CharacterDossierTab.parse_dossier_markdown(
            "# Protagonist\n\n- **Name**: Alex\n- **Goal**: Uncover truth\n- **Flaw**: Distrustful",
            item_type="character",
        )
        self.assertEqual(parsed_novel["goal"], "Uncover truth")
        self.assertEqual(parsed_novel["flaw"], "Distrustful")

        parsed_yw = CharacterDossierTab.parse_dossier_markdown(
            "# Chen\n\n**Role**: Major\n\n### Biography\nEngineer",
            item_type="character",
        )
        self.assertEqual(parsed_yw["role"], "Major")

        parsed_loc = CharacterDossierTab.parse_dossier_markdown("# Spire\n\nTall tower", item_type="location")
        self.assertEqual(parsed_loc["role"], "Location / Setting")

        char_tab = CharacterDossierTab(auto_save_on_switch=True)
        char_tab.load_project(proj)
        first_id = char_tab.current_char_id
        char_tab.goal_in.setText("Autosaved Goal On Switch")
        # Switch to second entity (location) -> must autosave first entity & reset role to Location
        char_tab.list_entities.setCurrentRow(1)
        char_tab._on_item_selected()
        self.assertIn("Autosaved Goal On Switch", proj.get_text(first_id))
        self.assertEqual(char_tab.role_in.currentText(), "Location / Setting")

    def test_plottr_persistence_cross_project_isolation_template_confirm_and_filter(self):
        _ensure_qt_app()
        dir_a = os.path.join(self.test_dir, "proj_a")
        dir_b = os.path.join(self.test_dir, "proj_b")
        proj_a = MultiWriterProject(dir_a)
        proj_a.initialize_new("Project A", template="blank")
        proj_b = MultiWriterProject(dir_b)
        proj_b.initialize_new("Project B", template="blank")

        # 1. Save Project A's timeline to plottr.json
        tab = PlottrTimelineTab()
        tab.set_project(proj_a)
        line = tab.data.add_plotline("Mystery Arc")
        col = tab.data.add_column("Beat 1")
        tab.data.set_card(line.id, col.id, SceneCard(
            title="The Cipher",
            description="Found in the vault.",
            characters=["Alex Vance"],
            places=["Archive Tower"],
            tags=["Clue"],
            act="Act 1",
        ))
        self.assertTrue(tab.save_to_project())
        self.assertTrue(os.path.isfile(proj_a.plottr_file))

        # 2. Switch to Project B (no plottr.json) -> MUST start fresh with ZERO leak from Project A!
        tab.set_project(proj_b)
        self.assertEqual(len(tab.data.cards), 0)
        self.assertEqual(len(tab.data.plotlines), 0)

        # 3. Switch back to Project A -> reloads exact saved timeline!
        tab.set_project(proj_a)
        self.assertEqual(len(tab.data.cards), 1)
        reloaded_card = next(iter(tab.data.cards.values()))
        self.assertEqual(reloaded_card.title, "The Cipher")

        # 4. Template application prompts before wiping existing cards
        with mock.patch.object(PlottrQMessageBox, "question", return_value=PlottrQMessageBox.StandardButton.No):
            tab._apply_template()
        self.assertEqual(len(tab.data.cards), 1)  # NOT wiped!

        with mock.patch.object(PlottrQMessageBox, "question", return_value=PlottrQMessageBox.StandardButton.Yes):
            tab._apply_template()
        self.assertGreater(len(tab.data.cards), 1)

        # 5. Case-insensitive filter_cards()
        tl = PlotTimelineData()
        p = tl.add_plotline("Main")
        c = tl.add_column("Ch1")
        tl.set_card(p.id, c.id, SceneCard(
            title="Clue Scene",
            characters=["Alex Vance"],
            places=["Archive Tower"],
            tags=["Mystery"],
            act="Act 1",
        ))
        self.assertEqual(len(tl.filter_cards(character="alex vance")), 1)
        self.assertEqual(len(tl.filter_cards(place="ARCHIVE TOWER")), 1)
        self.assertEqual(len(tl.filter_cards(tag="mystery")), 1)
        self.assertEqual(len(tl.filter_cards(act="act 1")), 1)

    def test_ywriter_nested_export_no_mutation_real_tags_items_bios_and_rtf(self):
        # 1. Nested 3-level Part -> Chapter -> Scene tree must export ALL scenes without mutating project
        proj = MultiWriterProject(self.test_dir)
        proj.initialize_new("Epic Trilogy", template="empty")
        ms = proj.add_item("Manuscript", item_type="folder")
        part1 = proj.add_item("Part I", item_type="folder", parent_id=ms.id)
        ch1 = proj.add_item("Chapter 1", item_type="folder", parent_id=part1.id)
        sc1 = proj.add_item(
            "Opening Scene", item_type="text", parent_id=ch1.id,
            goal="Escape", conflict="Locked", outcome="Vent",
            tension_rating=8, duration_minutes=35, is_unused=True,
            pov_character="Elena", location="Spire", items=["Cipher Key"],
        )
        proj.save_text(sc1.id, "She pried open the grate.")

        # Add character with bio, location with desc, and unreferenced item in Props & Items
        c_folder = proj.add_item("Characters", item_type="folder")
        elena = proj.add_item("Elena", item_type="character", parent_id=c_folder.id, synopsis="Lead spy")
        proj.save_text(elena.id, "# Elena\n\n- **Role**: Major\n\n### Biography\nTrained in Vienna.")
        l_folder = proj.add_item("Locations & World", item_type="folder")
        spire = proj.add_item("Spire", item_type="location", parent_id=l_folder.id, synopsis="Glass tower")
        i_folder = proj.add_item("Props & Items", item_type="folder")
        proj.add_item("Ancient Compass", item_type="research", parent_id=i_folder.id, synopsis="Points to danger")

        items_before = set(proj.items.keys())
        xml_out = YWriterIO.export_to_xml(proj, version="yw7")
        self.assertEqual(set(proj.items.keys()), items_before)  # ZERO mutation!

        root = ET.fromstring(xml_out)
        scenes = root.findall("SCENES/SCENE")
        self.assertEqual(len(scenes), 1)
        self.assertEqual(scenes[0].findtext("Tension"), "8")
        self.assertEqual(scenes[0].findtext("Unused"), "-1")
        self.assertEqual(scenes[0].findtext("LastsMinutes"), "35")

        # Items & character/location bios preserved
        item_titles = [n.findtext("Title") for n in root.findall("ITEMS/ITEM")]
        self.assertIn("Ancient Compass", item_titles)
        self.assertIn("Cipher Key", item_titles)
        char_bios = [n.findtext("Bio", "") for n in root.findall("CHARACTERS/CHARACTER")]
        self.assertTrue(any("Trained in Vienna" in b for b in char_bios))
        loc_descs = [n.findtext("Desc", "") for n in root.findall("LOCATIONS/LOCATION")]
        self.assertTrue(any("Glass tower" in d for d in loc_descs))

        # 2. Flat project (no folders) must NOT mutate project on export!
        flat_dir = os.path.join(self.test_dir, "flat")
        flat_proj = MultiWriterProject(flat_dir)
        flat_proj.initialize_new("Flat", template="empty")
        f_doc = flat_proj.add_item("Loose Scene", item_type="text")
        flat_proj.save_text(f_doc.id, "Flat text.")
        flat_keys = set(flat_proj.items.keys())
        flat_xml = YWriterIO.export_to_xml(flat_proj, version="yw7")
        self.assertEqual(set(flat_proj.items.keys()), flat_keys)
        self.assertEqual(len(ET.fromstring(flat_xml).findall("SCENES/SCENE")), 1)

        # 3. RTF cleaner strips \fonttbl and \colortbl and decodes hex smart quotes cleanly
        dirty_rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Times New Roman;}}"
            r"{\colortbl;\red0\green0\blue0;}"
            r"\pard Hello \'93world\'94!\par Second line.}"
        )
        clean_prose = YWriterIO._clean_rtf_to_plain_text(dirty_rtf)
        self.assertNotIn("Times New Roman", clean_prose)
        self.assertNotIn(";", clean_prose)
        self.assertNotIn("\\'93", clean_prose)
        self.assertIn("Hello \u201cworld\u201d!", clean_prose)
        self.assertIn("Second line.", clean_prose)


class TestCoreEnginesReferencesAnalyticsAndAIHardening(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="mw_p0_eng_")

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_bm25_indexer_stale_token_eviction_o1_tf_and_rust_dispatch(self):
        idx = HighPerformanceTextIndexer()
        idx.index_document("d1", "quantum entanglement photon")
        self.assertEqual(idx.search("entanglement")[0][0], "d1")
        # O(1) term frequency map stored
        self.assertEqual(idx._doc_term_freqs["d1"]["quantum"], 1)

        # Re-index d1 without 'entanglement' -> stale token MUST be evicted!
        idx.index_document("d1", "classical mechanics pendulum")
        self.assertEqual(idx.search("entanglement"), [])
        self.assertNotIn("entanglement", idx._inverted_index)
        self.assertEqual(idx.search("pendulum")[0][0], "d1")

        # Dispatch to _rust_module if loaded
        fake_rs = mock.MagicMock()
        fake_rs.search.return_value = [("rust_doc", 9.9)]
        idx._rust_module = fake_rs
        idx.use_rust = True
        idx.index_document("r1", "hello")
        fake_rs.index_document.assert_called_once_with("r1", "hello")
        self.assertEqual(idx.search("hello", top_k=5), [("rust_doc", 9.9)])
        idx.clear()
        fake_rs.clear.assert_called_once()

    def test_snowflake_entity_bible_and_chapter_scene_manager_fixes(self):
        # 1. SnowflakeWizard Steps 4 & 5 + serialization roundtrip
        wiz = SnowflakeWizard()
        wiz.logline = "A detective races time."
        wiz.full_synopsis = "Step 4 one-page synopsis describing the entire three-act arc."
        c = wiz.add_character("Nova", role="Protagonist", goal="Find truth")
        c.one_page_synopsis = "Step 5 Nova's internal transformation from skeptic to leader."
        wiz.add_scene("Chapter 1", "Opening", pov="Nova", tension=7)

        treatment = wiz.generate_full_treatment()
        self.assertIn("Step 4: One-Page Synopsis", treatment)
        self.assertIn("Step 4 one-page synopsis", treatment)
        self.assertIn("Step 5: Character Arcs", treatment)
        self.assertIn("Nova's internal transformation", treatment)

        reloaded_wiz = SnowflakeWizard.from_dict(wiz.to_dict())
        self.assertEqual(reloaded_wiz.full_synopsis, wiz.full_synopsis)
        self.assertEqual(reloaded_wiz.characters[0].one_page_synopsis, c.one_page_synopsis)
        self.assertEqual(len(reloaded_wiz.scenes), 1)

        # 2. EntityBible.scan_manuscript_occurrences: no double-count on overlapping alias & resets cleanly
        bible = EntityBible()
        ent = bible.add_entity("Alex Vance", "character", aliases=["Alex", "Vance"])
        sample = "Alex Vance walked into the room."
        counts1 = bible.scan_manuscript_occurrences(sample)
        self.assertEqual(counts1["Alex Vance"], 1)
        self.assertEqual(ent.occurrence_count, 1)
        counts2 = bible.scan_manuscript_occurrences(sample)
        self.assertEqual(counts2["Alex Vance"], 1)
        self.assertEqual(ent.occurrence_count, 1)  # Reset by default (NOT 2!)

        # 3. ChapterSceneManager: scene heading not shadowed, metadata ignores raw prose, subset merge no orphans
        raw = (
            "Chapter 1: The Dark Tower\n"
            "### Scene 1: Midnight Watch\n"
            "Her goal: survive. The tension: 100 men approached.\n"
            "### Scene 2: The Bell Tolls\n"
            "> POV: Elena | Goal: Ring alarm | Tension: 8\n"
            "She pulled the rope.\n"
        )
        chaps = ChapterSceneManager.detect_chapters_and_scenes(raw)
        self.assertEqual(len(chaps), 1)
        self.assertEqual(chaps[0].title, "Chapter 1: The Dark Tower")
        self.assertEqual(len(chaps[0].scenes), 2)
        self.assertEqual(chaps[0].scenes[0].title, "Scene 1: Midnight Watch")
        self.assertEqual(chaps[0].scenes[0].goal, "")       # Raw prose NOT misparsed!
        self.assertEqual(chaps[0].scenes[0].tension_rating, 5)
        self.assertEqual(chaps[0].scenes[1].title, "Scene 2: The Bell Tolls")
        self.assertEqual(chaps[0].scenes[1].pov_character, "Elena")
        self.assertEqual(chaps[0].scenes[1].tension_rating, 8)

        # Subset merge must keep chapter as folder & NOT orphan unselected scene s3
        proj = MultiWriterProject(self.test_dir)
        proj.initialize_new("Subset Merge", template="empty")
        ch = proj.add_item("Ch 1", item_type="folder")
        s1 = proj.add_item("S1", item_type="text", parent_id=ch.id)
        s2 = proj.add_item("S2", item_type="text", parent_id=ch.id)
        s3 = proj.add_item("S3", item_type="text", parent_id=ch.id)
        proj.save_text(s1.id, "First.")
        proj.save_text(s2.id, "Second.")
        proj.save_text(s3.id, "Third untouched.")

        ChapterSceneManager.merge_scenes_into_chapter(proj, ch.id, scene_ids=[s1.id, s2.id])
        self.assertEqual(proj.items[ch.id].type, "folder")
        self.assertIn(s3.id, proj.items[ch.id].children)
        self.assertIn(s1.id, proj.items[ch.id].children)
        self.assertNotIn(s2.id, proj.items)
        self.assertIn("First.", proj.get_text(s1.id))
        self.assertIn("Second.", proj.get_text(s1.id))

    def test_references_manager_hardening(self):
        ref_file = os.path.join(self.test_dir, "references.json")
        mgr = ReferenceManager(ref_file)
        mgr.add(ReferenceItem(
            citekey="zulu2020",
            title="Zebra Genetics",
            authors=["Zulu, Z.", "Alpha, A."],
            year="2020",
            journal="Nature",
            volume="12",
            number="3",
            pages="10-20",
            doi="https://doi.org/10.1000/test",
        ))
        mgr.save()

        # 1. load() rebuilds _token_index so load() + add() searches BOTH old & new refs
        mgr2 = ReferenceManager(ref_file)
        mgr2.add(ReferenceItem(
            citekey="alpha2021",
            title="Acoustic Signals",
            authors=["Adams, B."],
            year="2021",
            journal="Science",
            doi="10.1000/abc",
        ))
        self.assertEqual(len(mgr2.search("zebra")), 1)
        self.assertEqual(len(mgr2.search("acoustic")), 1)

        # 2. Citekey collision suffix beyond 26 -> a..z, aa, ab (NEVER '{' or '|')
        ris_blocks = "\n".join(
            f"TY  - JOUR\nTI  - Paper {i}\nAU  - Smith, J.\nPY  - 2020\nER  -\n"
            for i in range(30)
        )
        mgr2.import_ris(ris_blocks)
        smith_keys = [k for k in mgr2.references if k.startswith("smith2020")]
        self.assertEqual(len(smith_keys), 30)
        self.assertIn("smith2020z", smith_keys)
        self.assertIn("smith2020aa", smith_keys)
        self.assertIn("smith2020ab", smith_keys)
        for k in smith_keys:
            self.assertRegex(k, r'^[a-z0-9]+$')

        # 3. import_csl_json disambiguates duplicate IDs instead of overwriting
        csl_dups = json.dumps([
            {"id": "dup2024", "title": "First Copy", "author": [{"family": "Lee", "given": "A."}], "issued": {"date-parts": [[2024]]}},
            {"id": "dup2024", "title": "Second Copy", "author": [{"family": "Lee", "given": "A."}], "issued": {"date-parts": [[2024]]}},
        ])
        added = mgr2.import_csl_json(csl_dups)
        self.assertEqual(added, 2)
        self.assertEqual(mgr2.get("dup2024").title, "First Copy")
        self.assertEqual(mgr2.get("dup2024a").title, "Second Copy")

        # 4. APA/IEEE/Vancouver formatting: zero double DOI prefix, APA '&', IEEE 'no.'+doi, author sorting
        apa_entry = mgr2.format_bibliography_entry("zulu2020", style="apa")
        self.assertIn("&", apa_entry)
        self.assertNotIn("https://doi.org/https://doi.org/", apa_entry)
        self.assertIn("https://doi.org/10.1000/test", apa_entry)
        self.assertNotIn("*Zebra Genetics*", apa_entry)  # Article title NOT italicized in APA

        ieee_entry = mgr2.format_bibliography_entry("zulu2020", style="ieee")
        self.assertIn("no. 3,", ieee_entry)
        self.assertIn("doi: 10.1000/test.", ieee_entry)

        vanc_entry = mgr2.format_bibliography_entry("zulu2020", style="vancouver")
        self.assertNotIn("https://doi.org/https://doi.org/", vanc_entry)

        # Author sorting in APA bibliography: Adams (alpha2021) BEFORE Zulu (zulu2020)
        bib = mgr2.generate_bibliography(["zulu2020", "alpha2021"], style="apa")
        self.assertLess(bib.index("Adams"), bib.index("Zulu"))

        # 5. Zotero SQLite query filters deletedItems
        db_path = os.path.join(self.test_dir, "zotero.sqlite")
        conn = sqlite3.connect(db_path)
        c = conn.cursor()
        c.execute('CREATE TABLE itemTypes (itemTypeID INT, typeName TEXT)')
        c.execute('INSERT INTO itemTypes VALUES (1, "journalArticle")')
        c.execute('CREATE TABLE items (itemID INT, itemTypeID INT, key TEXT)')
        c.execute('INSERT INTO items VALUES (1, 1, "KEEP1"), (2, 1, "DEL2")')
        c.execute('CREATE TABLE deletedItems (itemID INT)')
        c.execute('INSERT INTO deletedItems VALUES (2)')
        c.execute('CREATE TABLE fields (fieldID INT, fieldName TEXT)')
        c.execute('INSERT INTO fields VALUES (1, "title")')
        c.execute('CREATE TABLE itemDataValues (valueID INT, value TEXT)')
        c.execute('INSERT INTO itemDataValues VALUES (1, "Active Paper"), (2, "Trashed Paper")')
        c.execute('CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT)')
        c.execute('INSERT INTO itemData VALUES (1, 1, 1), (2, 1, 2)')
        conn.commit()
        conn.close()

        zmgr = ReferenceManager()
        zcount = zmgr.import_zotero_sqlite(db_path)
        self.assertEqual(zcount, 1)
        titles = [r.title for r in zmgr.all_items()]
        self.assertEqual(titles, ["Active Paper"])

    def test_graphs_grammar_stats_nlp_and_offline_ai_hardening(self):
        # 1. graphs.py: no CDN, no fabricated empty bars, SVG <text> HTML-escaped
        empty_proj = MultiWriterProject(os.path.join(self.test_dir, "empty_g"))
        empty_proj.initialize_new("Empty", template="empty")
        empty_html = ManuscriptAnalytics.generate_chapter_chart_html(empty_proj)
        self.assertNotIn("cdn", empty_html.lower())
        self.assertNotIn("Intro", empty_html)
        self.assertNotIn("Sample", empty_html)

        xss_doc = empty_proj.add_item('<script>alert("x")</script>', item_type="text")
        empty_proj.save_text(xss_doc.id, "one two three")
        chart_html = ManuscriptAnalytics.generate_chapter_chart_html(empty_proj)
        self.assertNotIn("cdn.plot.ly", chart_html.lower())
        self.assertNotIn("<script>", chart_html)
        self.assertIn("&lt;script", chart_html)

        # 2. grammar.py defaults to offline_only=True (never spawns LanguageTool)
        checker = OfflineGrammarChecker()
        self.assertTrue(checker.offline_only)
        with mock.patch.dict("sys.modules", {"language_tool_python": mock.MagicMock()}) as _:
            self.assertIsNone(checker._get_language_tool())

        # 3. stats.py strips Markdown/LaTeX markup and protects academic abbreviations
        latex_sample = (
            r"\documentclass{article}\usepackage{amsmath}\begin{document}"
            r"\section{Results}" "\n\n"
            r"Dr. Smith et al. (e.g. Fig. 1) observed $\alpha = 3.14$ in their study \cite{smith2020}."
            r"\end{document}"
        )
        stats = compute_text_statistics(latex_sample)
        self.assertEqual(stats["sentences"], 2)  # "Results" heading + 1 prose sentence (NOT 6+!)
        self.assertEqual(
            compute_text_statistics("Dr. Smith et al. (e.g. Fig. 1) found 3.14 in the lab.")["sentences"],
            1,
        )
        self.assertNotIn("documentclass", strip_markup_for_readability(latex_sample))

        # 4. nlp_context.py sorts by descending frequency BEFORE [:15] truncation
        tracker = LocalEntityTracker()
        filler_names = [
            "Aaron", "Bram", "Cyrus", "Dorian", "Ezra", "Felix",
            "Gideon", "Hector", "Ivan", "Jasper", "Kieran", "Liam",
            "Marcus", "Nolan", "Oscar", "Pierce", "Quentin", "Rowan",
        ]
        prose = " ".join(f"We met {name} once." for name in filler_names)
        prose += " " + " ".join("Later Zara Quinn arrived." for _ in range(10))
        res = tracker._fallback_ner(prose)
        self.assertIn("Zara Quinn", res["characters"])
        self.assertEqual(len(res["characters"]), 15)

        # 5. offline_ai.py validates localhost-only URLs (blocks file:// and SSRF) and chunks >2500 chars
        with self.assertRaises(SecurityError):
            OfflineAIEngine.validate_endpoint_url("file:///etc/passwd")
        with self.assertRaises(SecurityError):
            OfflineAIEngine.validate_endpoint_url("http://169.254.169.254/latest/meta-data/")
        with self.assertRaises(SecurityError):
            OfflineAIEngine.validate_endpoint_url("https://evil.example/api")
        self.assertEqual(
            OfflineAIEngine.validate_endpoint_url("http://127.0.0.1:11434/"),
            "http://127.0.0.1:11434",
        )
        self.assertEqual(
            OfflineAIEngine.validate_endpoint_url("http://localhost:11434"),
            "http://localhost:11434",
        )

        # Long text > 2,500 chars must chunk and process entities appearing past char 3,000!
        long_text = ("This is ordinary narrative filler prose without names. " * 60) + "Later, Commander Valerius arrived."
        self.assertGreater(len(long_text), 3000)
        cfg = LocalAIConfig(backend="ollama", endpoint="http://127.0.0.1:11434", max_chunk_chars=1200)
        engine = OfflineAIEngine(cfg)
        bible = EntityBible()
        seen_prompts = []

        def fake_llm(prompt, system_prompt="", json_mode=False):
            seen_prompts.append(prompt)
            if "Valerius" in prompt:
                return json.dumps([{"name": "Commander Valerius", "type": "character", "short_description": "Late arrival"}])
            return json.dumps([])

        with mock.patch.object(engine, "_query_local_llm", side_effect=fake_llm):
            ai_res = engine.extract_entities_from_scene(long_text, bible)

        self.assertTrue(ai_res.success)
        self.assertGreaterEqual(ai_res.data["chunks_processed"], 3)
        self.assertFalse(ai_res.data["truncated"])
        self.assertIsNotNone(bible.get_by_name("Commander Valerius"))


if __name__ == "__main__":
    unittest.main()
