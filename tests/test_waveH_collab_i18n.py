"""
Wave H Comprehensive Regression Suite — Local Visual Git Collaboration Panel,
Encrypted Zero-Cloud LAN Peer Sync, JSON i18n/RTL Engine, Qt Accessibility
Helper & SuiteTabsMixin Shell Wiring.

Covers every Wave H deliverable:
  1. `LocalGitService` end-to-end in an isolated `/tmp` repository:
     - `init`, `is_repo`, `status`, `diff`, `stage`, `unstage` (unborn & normal HEAD),
       `commit`, `log`, `branches`, `create_branch`, `checkout_branch`, `revert_file`
     - Strict flag-injection rejection for `-rf`, `--exec=...`, `sub/-rf`, and
       branch names starting with `-`
     - Strict repo-root containment (blocks `../` traversal, `.git/config`, symlinks)
     - Strictly local-only guard refusing network subcommands (`push`, `pull`, `fetch`, `clone`)
  2. `GitCollabPanel` Qt widget end-to-end + 3-theme parity (`light`, `dark`, `sepia`):
     - Branch bar, stage/unstage checkboxes, color-coded HTML unified diff preview,
       local commit flow, commit history table, and theme stylesheet propagation
  3. `LanSyncServer` <-> `LanSyncClient` over real loopback `127.0.0.1:0`:
     - Ephemeral `generate_pairing_code()` & RFC1918/loopback bind validation
       (rejects `0.0.0.0` and public IPs unless `allow_public=True`)
     - Authenticated encryption in BOTH default cipher and pure-stdlib
       HMAC-SHA256 + SHA-256 CTR fallback (zero cleartext document bytes on wire)
     - Encrypted handshake, document push/pull/list, SHA-256 verification,
       fast-forward update, and non-destructive conflict preservation
     - Rejection of wrong pairing token AND tampered ciphertext / tampered MAC
       with `PermissionError` and server-side `AUTH_FAILED` error frame
     - Clean `stop()` closing sockets & joining all threads with ZERO leaked threads
  4. `I18nManager` & module singleton `t()` across all 6 locales (`en`, `es`, `fr`,
     `de`, `ar` RTL, `he` RTL), custom JSON language-pack loading, `is_rtl()`, and
     `apply_qt_layout_direction()`
  5. `apply_accessibility_metadata()` + `audit_widget_accessibility()` reaching 100%
     coverage across interactive widget types while preserving explicit labels
  6. `SuiteTabsMixin` shell wiring (`MultiWriterApp`) preserving all Wave F/G entries
     and canonical Activity Rail workspace tab counts + AST check for ZERO silent
     `except ...: pass` across all 6 Wave H owned files.
"""

from __future__ import annotations

import ast
import base64
import json
import os
import pathlib
import socket
import sys
import tempfile
import threading
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.i18n import (
    BUILTIN_CATALOGS,
    I18nManager,
    apply_qt_layout_direction,
    get_locale,
    is_rtl,
    load_locale_json,
    set_locale,
    t,
)
from multi_writer.core.lan_sync import (
    LanBindSecurityError,
    LanSyncClient,
    LanSyncServer,
    decrypt_frame,
    encrypt_frame,
    generate_pairing_code,
    is_private_lan_host,
    make_document_envelope,
    recv_wire_frame,
    send_wire_frame,
    validate_bind_host,
    verify_document_envelope,
)
from multi_writer.core.security import SecurityError
from multi_writer.ui.accessibility import (
    apply_accessibility_metadata,
    audit_widget_accessibility,
    get_accessible_description,
    get_accessible_name,
    set_accessible_metadata,
)
from multi_writer.ui.git_collab_panel import (
    GitCollabPanel,
    GitCommandError,
    GitSecurityError,
    LocalGitService,
    QTableWidget,
    render_diff_html,
)
from multi_writer.ui.headless_qt import (
    QT_AVAILABLE,
    QCheckBox,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QWidget,
    Qt,
)
from tests.qt_test_helpers import cleanup_mainwindow, cleanup_widget, ensure_qapplication


class TestLocalGitService(unittest.TestCase):
    """End-to-end tests for strictly local Git subprocess engine and security guards."""

    def test_end_to_end_local_git_workflow_in_tmp_repo(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveH_git_") as tmp:
            svc = LocalGitService(tmp)
            self.assertFalse(svc.is_repo())
            self.assertEqual(svc.status(), [])
            self.assertEqual(svc.log(), [])

            # 1. init
            self.assertTrue(svc.init(initial_branch="main"))
            self.assertTrue(svc.is_repo())
            self.assertEqual(svc.current_branch(), "main")
            self.assertEqual(svc.branches(), ["main"])

            # 2. Create file -> status & untracked diff preview
            ch1_path = os.path.join(tmp, "chapter_01.md")
            with open(ch1_path, "w", encoding="utf-8") as fh:
                fh.write("# Chapter 1\n\nOpening line of the manuscript.\n")

            entries = svc.status()
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].path, "chapter_01.md")
            self.assertTrue(entries[0].untracked)
            self.assertFalse(entries[0].staged)

            untracked_diff = svc.diff("chapter_01.md")
            self.assertIn("+Opening line of the manuscript.", untracked_diff)

            # 3. stage -> unstage on unborn HEAD -> re-stage -> commit
            svc.stage("chapter_01.md")
            staged_entries = svc.status()
            self.assertTrue(staged_entries[0].staged)
            self.assertIn("+Opening line of the manuscript.", svc.diff("chapter_01.md", staged=True))

            svc.unstage("chapter_01.md")
            unstaged_entries = svc.status()
            self.assertTrue(unstaged_entries[0].untracked)
            self.assertFalse(unstaged_entries[0].staged)

            svc.stage("chapter_01.md")
            with self.assertRaises(ValueError):
                svc.commit("   ")

            commit1 = svc.commit("Initial manuscript draft")
            self.assertEqual(commit1.message, "Initial manuscript draft")
            self.assertGreaterEqual(len(commit1.commit_hash), 40)
            self.assertEqual(svc.status(), [])

            # 4. Modify tracked file -> unified diff -> revert_file restores original text
            with open(ch1_path, "w", encoding="utf-8") as fh:
                fh.write("# Chapter 1\n\nTemporary exploratory edit.\n")

            mod_diff = svc.diff("chapter_01.md")
            self.assertIn("-Opening line of the manuscript.", mod_diff)
            self.assertIn("+Temporary exploratory edit.", mod_diff)

            svc.revert_file("chapter_01.md")
            with open(ch1_path, "r", encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "# Chapter 1\n\nOpening line of the manuscript.\n")
            self.assertEqual(svc.status(), [])

            # 5. Branch creation, second commit, and branch switching
            created = svc.create_branch("revision-notes", checkout=True)
            self.assertEqual(created, "revision-notes")
            self.assertEqual(svc.current_branch(), "revision-notes")
            self.assertIn("main", svc.branches())
            self.assertIn("revision-notes", svc.branches())

            with open(ch1_path, "a", encoding="utf-8") as fh:
                fh.write("\nAdded revised paragraph on branch.\n")
            svc.stage("chapter_01.md")
            commit2 = svc.commit("Add revision paragraph")
            self.assertEqual(commit2.message, "Add revision paragraph")

            history = svc.log(limit=10)
            self.assertEqual(len(history), 2)
            self.assertEqual(history[0].message, "Add revision paragraph")
            self.assertEqual(history[1].message, "Initial manuscript draft")

            # Checkout back to main -> revision paragraph not present on main
            self.assertEqual(svc.checkout_branch("main"), "main")
            self.assertEqual(svc.current_branch(), "main")
            with open(ch1_path, "r", encoding="utf-8") as fh:
                self.assertNotIn("Added revised paragraph on branch.", fh.read())

    def test_flag_injection_containment_and_no_remote_guards(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveH_git_sec_") as tmp:
            svc = LocalGitService(tmp)
            svc.init()

            # Flag-injection filenames (`-rf`, `--force`, nested `sub/-rf`) must all be rejected
            for hostile_path in ("-rf", "--all", "-u", "subdir/-rf", "../escape.txt", ".git/config", "bad\x00name"):
                with self.assertRaises((GitSecurityError, SecurityError, ValueError)):
                    svc.stage(hostile_path)
                with self.assertRaises((GitSecurityError, SecurityError, ValueError)):
                    svc.unstage(hostile_path)
                with self.assertRaises((GitSecurityError, SecurityError, ValueError)):
                    svc.diff(hostile_path)
                with self.assertRaises((GitSecurityError, SecurityError, ValueError)):
                    svc.revert_file(hostile_path)

            # Flag-injection branch names must be rejected
            for bad_branch in ("-rf", "--track", "bad..branch", "has space", "bad@{0}"):
                with self.assertRaises((GitSecurityError, SecurityError, ValueError)):
                    svc.create_branch(bad_branch)
                with self.assertRaises((GitSecurityError, SecurityError, ValueError)):
                    svc.checkout_branch(bad_branch)

            # Symlink escaping repo root must be rejected
            outside = os.path.join(os.path.dirname(tmp), "outside_secret.txt")
            with open(outside, "w", encoding="utf-8") as fh:
                fh.write("outside")
            try:
                sym = os.path.join(tmp, "link_out.txt")
                os.symlink(outside, sym)
                with self.assertRaises((GitSecurityError, SecurityError)):
                    svc.stage("link_out.txt")
            finally:
                if os.path.exists(outside):
                    os.unlink(outside)

            # Remote / network Git subcommands are strictly forbidden
            for remote_cmd in ("push", "pull", "fetch", "clone", "ls-remote", "remote", "submodule"):
                with self.assertRaises(GitSecurityError):
                    svc._run_git(remote_cmd, [])


class TestGitCollabPanelAndThemes(unittest.TestCase):
    """Tests `GitCollabPanel` UI controls, commit workflow, and Light/Dark/Book Sepia parity."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_panel_workflow_and_three_themes(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveH_panel_") as tmp:
            panel = GitCollabPanel(repo_path=tmp)
            try:
                self.assertTrue(panel.init_repository("main"))
                notes_file = os.path.join(tmp, "scene_01.md")
                with open(notes_file, "w", encoding="utf-8") as fh:
                    fh.write("# Scene 1\n\nFirst draft sentence.\n")

                panel.refresh()
                self.assertIn("scene_01.md", panel.file_checkboxes)
                self.assertFalse(panel.file_checkboxes["scene_01.md"].isChecked())

                # Stage via panel helper & verify checkbox + diff preview HTML
                panel.toggle_stage_file("scene_01.md", True)
                self.assertTrue(panel.file_checkboxes["scene_01.md"].isChecked())
                diff_text = panel.select_file("scene_01.md")
                self.assertIn("+First draft sentence.", diff_text)
                self.assertIn("First draft sentence.", panel.diff_preview.toHtml())

                # Commit locally & verify history table populated
                panel.commit_message_edit.setText("Add scene 1 draft")
                commit_info = panel.commit_staged()
                self.assertIsNotNone(commit_info)
                self.assertEqual(panel.commit_message_edit.text(), "")
                self.assertEqual(panel.history_table.rowCount(), 1)
                self.assertEqual(panel.history_table.item(0, 1).text(), "Add scene 1 draft")

                # Create & switch branches via panel
                self.assertEqual(panel.create_branch("chapter-rewrite"), "chapter-rewrite")
                self.assertEqual(panel.branch_combo.currentText(), "chapter-rewrite")
                self.assertEqual(panel.checkout_branch("main"), "main")
                self.assertEqual(panel.branch_combo.currentText(), "main")

                # Verify all 3 editorial themes apply distinct canonical hex tokens
                expected_tokens = {
                    "light": ("#f3f2ee", "#fdfcf9"),
                    "dark": ("#14171d", "#191d25"),
                    "sepia": ("#eee6d4", "#faf4e6"),
                }
                for theme_name, tokens in expected_tokens.items():
                    applied = panel.apply_theme(theme_name)
                    self.assertEqual(applied, theme_name)
                    ss = panel.styleSheet().lower()
                    for tok in tokens:
                        self.assertIn(tok, ss, f"Theme '{theme_name}' missing token {tok} in GitCollabPanel QSS")
                    rendered = render_diff_html("@@ -1 +1 @@\n-old\n+new\n", mode=theme_name)
                    self.assertIn("+new", rendered)
                    self.assertIn("-old", rendered)
            finally:
                cleanup_widget(panel)


class TestEncryptedLanSync(unittest.TestCase):
    """Tests zero-cloud encrypted LAN peer sync, auth rejection, conflicts, and clean thread teardown."""

    def test_pairing_code_and_rfc1918_bind_validation(self):
        c1 = generate_pairing_code()
        c2 = generate_pairing_code()
        self.assertNotEqual(c1, c2)
        self.assertEqual(len(c1.split("-")), 4)

        for ok_host in ("127.0.0.1", "localhost", "::1", "10.1.2.3", "172.16.0.9", "192.168.1.42"):
            self.assertTrue(is_private_lan_host(ok_host), f"Expected private/loopback host allowed: {ok_host}")
            self.assertTrue(validate_bind_host(ok_host))

        for bad_host in ("0.0.0.0", "::", "8.8.8.8", "1.1.1.1", "203.0.113.5", "172.32.0.1", "evil.example.com"):
            self.assertFalse(is_private_lan_host(bad_host), f"Public/wildcard host must be rejected: {bad_host}")
            with self.assertRaises((LanBindSecurityError, PermissionError, SecurityError)):
                validate_bind_host(bad_host)

        # Explicit allow_public override permits valid public IP when user explicitly opts in
        self.assertEqual(validate_bind_host("203.0.113.5", allow_public=True), "203.0.113.5")

    def test_crypto_frame_auth_and_tamper_detection_both_ciphers(self):
        token = generate_pairing_code()
        secret_payload = {"action": "push", "secret_text": "Confidential manuscript chapter 7"}

        for prefer_aes in (True, False):
            raw_frame = encrypt_frame(secret_payload, token, prefer_aesgcm=prefer_aes)
            # Zero cleartext leakage on wire
            self.assertNotIn(b"Confidential manuscript chapter 7", raw_frame)
            self.assertNotIn(token.encode("utf-8"), raw_frame)

            # Valid decrypt succeeds
            decoded, alg = decrypt_frame(raw_frame, token)
            self.assertEqual(decoded, secret_payload)
            self.assertIn(alg, ("aes-256-gcm", "sha256-ctr-hmac"))

            # Wrong pairing token rejected with PermissionError
            with self.assertRaises(PermissionError):
                decrypt_frame(raw_frame, "WRONG-PAIR-CODE-9999")

            # Tampered ciphertext rejected with PermissionError
            env_ct = json.loads(raw_frame.decode("utf-8"))
            ct_bytes = bytearray(base64.b64decode(env_ct["ct"]))
            ct_bytes[0] ^= 0xFF
            env_ct["ct"] = base64.b64encode(bytes(ct_bytes)).decode("ascii")
            with self.assertRaises(PermissionError):
                decrypt_frame(json.dumps(env_ct).encode("utf-8"), token)

            # Tampered HMAC rejected with PermissionError
            env_mac = json.loads(raw_frame.decode("utf-8"))
            mac_bytes = bytearray(base64.b64decode(env_mac["mac"]))
            mac_bytes[-1] ^= 0x01
            env_mac["mac"] = base64.b64encode(bytes(mac_bytes)).decode("ascii")
            with self.assertRaises(PermissionError):
                decrypt_frame(json.dumps(env_mac).encode("utf-8"), token)

        # Document envelope integrity check catches altered content vs sha256
        env = make_document_envelope("doc-1", "Ch 1", "Original text")
        self.assertEqual(verify_document_envelope(env)["doc_id"], "doc-1")
        bad_env = dict(env)
        bad_env["content"] = "Tampered text"
        with self.assertRaises(ValueError):
            verify_document_envelope(bad_env)

    def test_loopback_handshake_sync_conflict_auth_rejection_and_zero_leaked_threads(self):
        baseline_sync_threads = {
            th.ident for th in threading.enumerate() if th.name.startswith("mw-lan-sync-")
        }
        self.assertEqual(baseline_sync_threads, set())

        token = generate_pairing_code()
        server = LanSyncServer(pairing_token=token, host="127.0.0.1", port=0, peer_name="Primary Desk")
        host, port = server.start()
        try:
            self.assertEqual(host, "127.0.0.1")
            self.assertGreater(port, 0)
            self.assertTrue(server.is_running)

            client = LanSyncClient(host, port, token)

            # 1. Encrypted handshake
            hs = client.handshake()
            self.assertTrue(hs["ok"])
            self.assertEqual(hs["peer_name"], "Primary Desk")
            self.assertIn(hs["cipher"], ("aes-256-gcm", "sha256-ctr-hmac"))

            # 2. Push document & pull back with SHA-256 verification
            push_res = client.push_document(
                doc_id="ch-01",
                title="Chapter 1",
                content="Draft v1 over encrypted LAN.",
                author="Alice",
            )
            self.assertEqual(push_res["status"], "accepted")
            pulled = client.pull_document("ch-01")
            self.assertIsNotNone(pulled)
            self.assertEqual(pulled["content"], "Draft v1 over encrypted LAN.")
            self.assertEqual(pulled["author"], "Alice")

            listing = client.list_documents()
            self.assertEqual(len(listing), 1)
            self.assertEqual(listing[0]["doc_id"], "ch-01")

            # 3. Clean fast-forward update when base_sha256 matches server's current digest
            ff_res = client.push_document(
                doc_id="ch-01",
                title="Chapter 1",
                content="Draft v2 fast-forward.",
                author="Alice",
                base_sha256=pulled["sha256"],
            )
            self.assertEqual(ff_res["status"], "updated")
            self.assertEqual(client.pull_document("ch-01")["content"], "Draft v2 fast-forward.")

            # 4. Conflict detection: divergent edit without matching base_sha256 preserves local copy
            conflict_res = client.push_document(
                doc_id="ch-01",
                title="Chapter 1",
                content="Divergent edit from Bob!",
                author="Bob",
                base_sha256="0" * 64,
            )
            self.assertEqual(conflict_res["status"], "conflict")
            self.assertTrue(conflict_res["preserved_local"])
            conflict_doc_id = conflict_res["conflict_doc_id"]

            # Local version MUST remain intact, and conflicting peer copy MUST also be stored
            self.assertEqual(client.pull_document("ch-01")["content"], "Draft v2 fast-forward.")
            self.assertEqual(client.pull_document(conflict_doc_id)["content"], "Divergent edit from Bob!")
            self.assertEqual(len(server.conflicts), 1)

            # 5. Wrong pairing token rejected cleanly with PermissionError
            wrong_client = LanSyncClient(host, port, "INVALID-TOKEN-0000")
            with self.assertRaises(PermissionError):
                wrong_client.handshake()
            with self.assertRaises(PermissionError):
                wrong_client.push_document("ch-evil", "Evil", "Should never land")
            self.assertIsNone(client.pull_document("ch-evil"))
            self.assertGreaterEqual(server.auth_failures, 2)

            # 6. Raw tampered ciphertext/MAC sent directly over TCP socket rejected cleanly
            for tamper_field in ("ct", "mac"):
                valid_frame = encrypt_frame(
                    {"action": "push", "envelope": make_document_envelope("tamper-doc", "T", "Bad")},
                    token,
                    prefer_aesgcm=False,
                )
                parsed = json.loads(valid_frame.decode("utf-8"))
                raw_bytes = bytearray(base64.b64decode(parsed[tamper_field]))
                raw_bytes[0] ^= 0xAA
                parsed[tamper_field] = base64.b64encode(bytes(raw_bytes)).decode("ascii")
                tampered_wire = json.dumps(parsed).encode("utf-8")

                with socket.create_connection((host, port), timeout=3.0) as sock:
                    send_wire_frame(sock, tampered_wire)
                    reply_raw = recv_wire_frame(sock)
                with self.assertRaises(PermissionError):
                    decrypt_frame(reply_raw, token)
            self.assertIsNone(client.pull_document("tamper-doc"))
        finally:
            server.stop()

        self.assertFalse(server.is_running)
        leaked_threads = [
            th.name for th in threading.enumerate() if th.name.startswith("mw-lan-sync-") and th.is_alive()
        ]
        self.assertEqual(leaked_threads, [], f"Leaked LAN sync threads after stop(): {leaked_threads}")


class TestI18nAndRtlEngine(unittest.TestCase):
    """Tests 6 built-in locales, custom JSON packs, RTL detection, and Qt layout direction."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def tearDown(self):
        set_locale("en")
        super().tearDown()

    def test_all_six_locales_key_parity_translations_and_rtl(self):
        mgr = I18nManager("en")
        expected_locales = ("en", "es", "fr", "de", "ar", "he")
        for loc in expected_locales:
            self.assertIn(loc, mgr.available_locales())

        en_keys = set(BUILTIN_CATALOGS["en"].keys())
        for loc in expected_locales:
            self.assertEqual(
                set(BUILTIN_CATALOGS[loc].keys()),
                en_keys,
                f"Locale {loc!r} key set diverges from canonical 'en' catalog",
            )

        expected_menu_file = {
            "en": "File",
            "es": "Archivo",
            "fr": "Fichier",
            "de": "Datei",
            "ar": "ملف",
            "he": "קובץ",
        }
        expected_rtl = {
            "en": False,
            "es": False,
            "fr": False,
            "de": False,
            "ar": True,
            "he": True,
        }

        for loc in expected_locales:
            self.assertEqual(mgr.set_locale(loc), loc)
            self.assertEqual(mgr.t("menu.file"), expected_menu_file[loc])
            self.assertEqual(mgr.is_rtl(), expected_rtl[loc])
            self.assertEqual(mgr.is_rtl(loc), expected_rtl[loc])
            formatted = mgr.t("status.words_count", count=123)
            self.assertIn("123", formatted)

        # Regional tags normalize cleanly
        self.assertTrue(mgr.is_rtl("ar-EG"))
        self.assertTrue(mgr.is_rtl("he_IL"))
        self.assertFalse(mgr.is_rtl("en-US"))

        # Singleton helper `t()` & fallback to explicit default / key
        set_locale("he")
        self.assertEqual(get_locale(), "he")
        self.assertTrue(is_rtl())
        self.assertEqual(t("menu.file"), "קובץ")
        self.assertEqual(t("nonexistent.key", default="Fallback Label"), "Fallback Label")

    def test_custom_json_locale_pack_and_qt_layout_direction(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveH_i18n_") as tmp:
            # 1. Flat JSON pack (Portuguese LTR)
            pt_path = os.path.join(tmp, "pt.json")
            with open(pt_path, "w", encoding="utf-8") as fh:
                json.dump({"menu.file": "Ficheiro", "git.commit_locally": "Confirmar localmente"}, fh)

            # 2. Structured JSON pack (Farsi RTL)
            fa_path = os.path.join(tmp, "farsi_pack.json")
            with open(fa_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "locale": "fa-custom",
                        "name": "فارسی (RTL)",
                        "rtl": True,
                        "strings": {"menu.file": "پرونده", "common.ok": "تأیید"},
                    },
                    fh,
                    ensure_ascii=False,
                )

            mgr = I18nManager("en")
            self.assertEqual(mgr.load_locale_json(pt_path), "pt")
            self.assertEqual(mgr.t("menu.file", locale="pt"), "Ficheiro")
            self.assertEqual(mgr.t("menu.tools", locale="pt"), "Tools")  # clean English fallback
            self.assertFalse(mgr.is_rtl("pt"))

            self.assertEqual(mgr.load_locale_json(fa_path), "fa-custom")
            self.assertEqual(mgr.t("menu.file", locale="fa-custom"), "پرونده")
            self.assertTrue(mgr.is_rtl("fa-custom"))

            # Also verify module singleton `load_locale_json`
            loaded_code = load_locale_json(pt_path, locale="pt_br")
            self.assertEqual(loaded_code, "pt-br")
            self.assertEqual(t("menu.file", locale="pt-br"), "Ficheiro")

            # Verify apply_qt_layout_direction on a widget across RTL & LTR
            w = QWidget()
            try:
                self.assertEqual(apply_qt_layout_direction(w, "ar"), "rtl")
                self.assertEqual(getattr(w, "_mw_layout_direction", None), "rtl")
                if QT_AVAILABLE and hasattr(w, "layoutDirection"):
                    self.assertEqual(w.layoutDirection(), Qt.LayoutDirection.RightToLeft)

                self.assertEqual(apply_qt_layout_direction(w, "he"), "rtl")
                if QT_AVAILABLE and hasattr(w, "layoutDirection"):
                    self.assertEqual(w.layoutDirection(), Qt.LayoutDirection.RightToLeft)

                self.assertEqual(apply_qt_layout_direction(w, "en"), "ltr")
                self.assertEqual(getattr(w, "_mw_layout_direction", None), "ltr")
                if QT_AVAILABLE and hasattr(w, "layoutDirection"):
                    self.assertEqual(w.layoutDirection(), Qt.LayoutDirection.LeftToRight)
            finally:
                cleanup_widget(w)


class TestQtAccessibilityHelper(unittest.TestCase):
    """Tests automated Qt accessibility labeling and coverage auditing."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_apply_and_audit_accessibility_metadata(self):
        container = QWidget()
        try:
            container.btn_save = QPushButton("&Save Locally", container)
            container.btn_save.setToolTip("Save active manuscript changes locally")
            container.edt_search = QLineEdit(container)
            container.edt_search.setPlaceholderText("Filter commits or files")
            container.cb_branch = QComboBox(container)
            container.cb_branch.setObjectName("branch_selector")
            container.cb_branch.addItem("main")
            container.tabs_main = QTabWidget(container)
            container.tabs_main.addTab(QWidget(container), "Draft")
            container.txt_notes = QPlainTextEdit(container)
            container.txt_notes.setObjectName("NotesEditor")
            container.tbl_hist = QTableWidget(0, 2, container)
            container.tbl_hist.setObjectName("CommitHistoryTable")
            container.chk_stage = QCheckBox("Stage File", container)
            container.btn_explicit = QPushButton("X", container)
            set_accessible_metadata(
                container.btn_explicit,
                name="Explicit Close Control",
                description="Closes the active preview pane",
            )

            before = audit_widget_accessibility(container)
            self.assertGreaterEqual(before["total_widgets"], 8)
            self.assertEqual(before["fully_accessible_widgets"], 1)
            self.assertLess(before["coverage_pct"], 100.0)
            self.assertGreaterEqual(len(before["missing_names"]), 7)

            summary = apply_accessibility_metadata(container)
            self.assertEqual(summary["visited"], before["total_widgets"])
            self.assertEqual(summary["already_labeled"], 1)
            self.assertEqual(summary["updated"], before["total_widgets"] - 1)
            self.assertEqual(summary["coverage_pct"], 100.0)

            after = audit_widget_accessibility(container)
            self.assertEqual(after["total_widgets"], before["total_widgets"])
            self.assertEqual(after["fully_accessible_widgets"], after["total_widgets"])
            self.assertEqual(after["coverage_pct"], 100.0)
            self.assertEqual(after["missing_names"], [])
            self.assertEqual(after["missing_descriptions"], [])

            # Verify derived labels are meaningful & existing explicit labels were preserved
            self.assertEqual(get_accessible_name(container.btn_save), "Save Locally")
            self.assertEqual(
                get_accessible_description(container.btn_save),
                "Save active manuscript changes locally",
            )
            self.assertEqual(get_accessible_name(container.edt_search), "Filter commits or files")
            self.assertEqual(get_accessible_name(container.cb_branch), "Branch Selector")
            self.assertEqual(get_accessible_name(container.txt_notes), "Notes Editor")
            self.assertEqual(get_accessible_name(container.tbl_hist), "Commit History Table")
            self.assertEqual(get_accessible_name(container.btn_explicit), "Explicit Close Control")
            self.assertEqual(
                get_accessible_description(container.btn_explicit),
                "Closes the active preview pane",
            )
        finally:
            cleanup_widget(container)


class TestWaveHShellWiringAndAstHygiene(unittest.TestCase):
    """Tests `SuiteTabsMixin` Wave H shell integration, Wave F/G preservation, and AST hygiene."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def tearDown(self):
        set_locale("en")
        super().tearDown()

    @staticmethod
    def _get_top_menus(menu_bar):
        if hasattr(menu_bar, "_menus"):
            return list(menu_bar._menus)
        return [a.menu() for a in menu_bar.actions() if hasattr(a, "menu") and a.menu() is not None]

    def test_mainwindow_waveH_shell_wiring_preserves_waveF_waveG_and_workspaces(self):
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_waveH_shell_") as tmp:
            win = MultiWriterApp(project_path=tmp)
            try:
                # 1. Command Palette contains all Wave H entries AND all Wave F + Wave G entries intact
                entries = win.build_command_palette_entries()
                by_id = {e["id"]: e for e in entries}
                for expected_id in (
                    "ws:slides",
                    "ws:notebook",
                    "ws:sql",
                    "export:pptx",
                    "export:xlsx",
                    "export:ipynb",
                    "import:scrivener",
                    "export:scrivener",
                    "ws:git",
                    "collab:lan_sync",
                    "ui:language",
                    "tool:a11y_audit",
                ):
                    self.assertIn(expected_id, by_id, f"Missing Command Palette entry: {expected_id}")

                # 2. Tools menu exposes Wave F + Wave H actions
                tools_menu = next(
                    (
                        m
                        for m in self._get_top_menus(win.menuBar())
                        if m.title().replace("&", "").strip().lower() == "tools"
                    ),
                    None,
                )
                self.assertIsNotNone(tools_menu, "Tools menu missing from menuBar()")
                tools_labels = [a.text() for a in tools_menu.actions()]
                for expected_lbl in (
                    "Slide Deck Studio (.pptx)...",
                    "Notebook Studio (.ipynb)...",
                    "Offline SQL Studio (SQLite)...",
                    "Open Git Panel",
                    "Start/Join Encrypted LAN Sync...",
                    "Switch UI Language / RTL...",
                    "Run Accessibility Audit...",
                ):
                    self.assertIn(expected_lbl, tools_labels)

                # 3. Canonical Activity Rail workspace tab counts remain strictly unchanged
                expected_counts = {"write": 4, "plan": 4, "cite": 1, "data": 1, "review": 1}
                for ws, exp_count in expected_counts.items():
                    win.set_workspace(ws)
                    visible_indices = [
                        i for i in range(win.tabs.count()) if win.tabs.isTabVisible(i)
                    ]
                    self.assertEqual(len(visible_indices), exp_count)

                # 4. Open Git Panel & verify 3-theme propagation
                panel = win.open_git_panel()
                self.assertIsNotNone(panel)
                self.assertIs(win.tabs.currentWidget(), panel)
                win.set_theme_mode("sepia", persist=False)
                self.assertIn("#faf4e6", panel.styleSheet().lower())
                win.set_theme_mode("light", persist=False)

                # 5. Encrypted LAN sync server lifecycle via SuiteTabsMixin (zero leaked threads)
                srv = win.start_lan_sync_server(host="127.0.0.1", port=0)
                self.assertTrue(srv.is_running)
                sync_res = win.sync_active_document_to_lan_peer(
                    srv.host, srv.port, srv.pairing_token
                )
                self.assertTrue(sync_res.get("ok"))
                lan_dlg = win.open_lan_sync_dialog(exec_dialog=False)
                self.assertIsNotNone(lan_dlg)
                cleanup_widget(lan_dlg)
                self.assertTrue(win.stop_lan_sync_server())
                self.assertFalse(srv.is_running)

                # 6. UI Language / RTL switch via SuiteTabsMixin
                self.assertEqual(win.switch_ui_language("ar"), "ar")
                self.assertEqual(getattr(win, "_mw_layout_direction", None), "rtl")
                self.assertEqual(win.switch_ui_language("en"), "en")
                self.assertEqual(getattr(win, "_mw_layout_direction", None), "ltr")

                # 7. Accessibility audit reaches 100% coverage on MultiWriterApp
                report = win.run_accessibility_audit(show_dialog=False)
                self.assertGreater(report["total_widgets"], 0)
                self.assertEqual(report["coverage_pct"], 100.0)
                self.assertEqual(report["missing_names"], [])
                self.assertEqual(report["missing_descriptions"], [])
            finally:
                cleanup_mainwindow(win)

        leaked = [
            th.name for th in threading.enumerate() if th.name.startswith("mw-lan-sync-") and th.is_alive()
        ]
        self.assertEqual(leaked, [])

    def test_zero_silent_except_pass_across_all_waveH_owned_files(self):
        owned_files = (
            "multi_writer/ui/git_collab_panel.py",
            "multi_writer/core/lan_sync.py",
            "multi_writer/core/i18n.py",
            "multi_writer/ui/accessibility.py",
            "multi_writer/ui/suite_tabs_mixin.py",
            "tests/test_waveH_collab_i18n.py",
        )
        offenders = []
        for rel_path in owned_files:
            full_path = REPO_ROOT / rel_path
            self.assertTrue(full_path.is_file(), f"Owned file missing: {full_path}")
            tree = ast.parse(full_path.read_text(encoding="utf-8"), filename=str(full_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    body = node.body
                    is_silent = (
                        len(body) == 1
                        and (
                            isinstance(body[0], ast.Pass)
                            or (
                                isinstance(body[0], ast.Expr)
                                and isinstance(body[0].value, ast.Constant)
                                and body[0].value.value is Ellipsis
                            )
                        )
                    )
                    if is_silent:
                        offenders.append(f"{rel_path}:{node.lineno}")
        self.assertEqual(offenders, [], f"Found silent except...pass handlers: {offenders}")


if __name__ == "__main__":
    unittest.main()
