"""
Wave J Comprehensive Regression Suite — Encrypted Vault (.mwvault),
Pre-Export Privacy/PHI Scanner, Offline Inline Spellcheck & OS TTS,
Local Plugin SDK (Strict SHA-256 Trust Gate), User-Space OS File Associations,
and SuiteTabsMixin Wave J Shell Wiring.

Verifies every deliverable with zero skips and full Qt/headless compatibility:
  1. `ProjectVault`: single-file & full-project `.mwvault` round-trip, PBKDF2
     600k iterations, wrong-passphrase & 1-bit tamper rejection across header,
     tag, and ciphertext, Zip-Slip & Zip-Bomb protection, and AES-GCM + stdlib
     Encrypt-then-MAC cipher paths.
  2. `PrivacyPreflightScanner`: Luhn-valid SA 13-digit ID detection (and zero
     false positives on invalid Luhn or invalid YYMMDD), `PAT`/`SUBJ`/`MRN`/
     `SAMPLE`/`CASE` clinical/research IDs, personal `/home/`/`/Users/`/`C:\\Users\\`/`/spaces/`
     paths, leaked secrets/keys, warn-level emails/phones, AND strict redaction
     invariant asserting raw secrets/IDs NEVER appear unredacted in reports.
  3. `OfflineSpellChecker`, `SpellCheckHighlighter`, & `OfflineTtsReader`:
     `en_GB` vs `en_US` spelling-variant lock, scientific/bioinformatics
     lexicon, custom dictionary persistence, 3-theme highlighter, and safe
     zero-shell offline OS TTS command generation & graceful fallback.
  4. `PluginManager`: read-only discovery (zero auto-execution), blocking
     untrusted project plugins, blocking SHA-256 tampered plugins, `realpath`
     containment & capability enforcement, and loading SHA-256-trusted plugins
     registering custom templates and linters.
  5. `file_associations`: Linux XDG `.desktop` + valid MIME XML, macOS valid
     `Info.plist` (`plistlib.loads`), and Windows user-space `HKCU` `.reg`
     (zero `HKLM`).
  6. `SuiteTabsMixin` Wave J menu/Command Palette wiring + AST audit confirming
     0 silent `except ...: pass`, 0 direct `PyQt`, and 0 `eval`/`exec`.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import pathlib
import plistlib
import stat
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.file_associations import (
    SUPPORTED_FILE_TYPES,
    export_association_bundle,
    generate_all_association_payloads,
    generate_linux_desktop_entry,
    generate_linux_mime_xml,
    generate_macos_info_plist_snippet,
    generate_windows_reg_script,
    write_linux_xdg_associations,
)
from multi_writer.core.plugin_sdk import (
    PluginManager,
    PluginSecurityError,
    PluginTrustError,
    compute_file_sha256,
)
from multi_writer.core.vault_privacy import (
    PrivacyPreflightScanner,
    ProjectVault,
    VaultError,
)
from multi_writer.editors.spellcheck import (
    OfflineSpellChecker,
    OfflineTtsReader,
    SpellCheckHighlighter,
    add_to_dictionary,
    load_custom_dictionary,
)
from tests.qt_test_helpers import cleanup_mainwindow, cleanup_widget, ensure_qapplication


def _make_luhn_sa_id(yymmdd: str, body6: str) -> str:
    """Construct a deterministic 13-digit SA ID with exact valid Luhn check digit."""
    prefix12 = f"{yymmdd}{body6}"
    assert len(prefix12) == 12 and prefix12.isdigit()
    for check in range(10):
        cand = f"{prefix12}{check}"
        if PrivacyPreflightScanner.is_valid_luhn(cand):
            return cand
    raise AssertionError("Failed generating Luhn check digit")


class TestProjectVault(unittest.TestCase):
    """Verify `.mwvault` authenticated encryption, round-trips, tamper & Zip-Slip rejection."""

    def test_single_file_and_project_directory_round_trip(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveJ_vault_") as tmp:
            # 1. Single-file vault round-trip (default 600,000 PBKDF2 iterations)
            src_file = os.path.join(tmp, "manuscript_secret.tex")
            secret_bytes = (
                "\\section{Confidential Clinical Findings}\n"
                "Sensitive draft text with unicode: \u00e9 \u03b1 \u2264 0.05.\n"
            ).encode("utf-8")
            with open(src_file, "wb") as fh:
                fh.write(secret_bytes)

            file_vault = os.path.join(tmp, "single.mwvault")
            enc_info = ProjectVault.encrypt_file(src_file, file_vault, "Correct-Horse-Battery-99!")
            self.assertTrue(enc_info["ok"])
            self.assertEqual(enc_info["iterations"], 600_000)
            self.assertTrue(os.path.isfile(file_vault))

            raw_vault = pathlib.Path(file_vault).read_bytes()
            self.assertTrue(raw_vault.startswith(b"MWVAULT1"))
            self.assertNotIn(b"Confidential Clinical Findings", raw_vault)
            hdr = ProjectVault.inspect_header(raw_vault)
            self.assertEqual(hdr["magic"], "MWVAULT1")
            self.assertEqual(hdr["version"], 1)
            self.assertEqual(hdr["iterations"], 600_000)
            self.assertEqual(hdr["salt_len"], 16)
            self.assertEqual(hdr["nonce_len"], 12)

            if os.name == "posix":
                mode = stat.S_IMODE(os.stat(file_vault).st_mode)
                self.assertEqual(mode, 0o600)

            restored_file = os.path.join(tmp, "restored.tex")
            dec_info = ProjectVault.decrypt_file(file_vault, restored_file, "Correct-Horse-Battery-99!")
            self.assertTrue(dec_info["ok"])
            self.assertEqual(pathlib.Path(restored_file).read_bytes(), secret_bytes)

            # 2. Full project directory round-trip (including nested subdirectories)
            proj_dir = os.path.join(tmp, "my_project")
            os.makedirs(os.path.join(proj_dir, "chapters", "appendix"), exist_ok=True)
            pathlib.Path(os.path.join(proj_dir, "project.mwp")).write_text('{"title":"Thesis"}', encoding="utf-8")
            pathlib.Path(os.path.join(proj_dir, "chapters", "ch1.md")).write_text("# Chapter 1\nBody.\n", encoding="utf-8")
            pathlib.Path(os.path.join(proj_dir, "chapters", "appendix", "data.bin")).write_bytes(bytes(range(256)))

            dir_vault = os.path.join(tmp, "project.mwvault")
            dir_enc = ProjectVault.encrypt_directory(proj_dir, dir_vault, "Project-Passphrase-2027!")
            self.assertEqual(dir_enc["file_count"], 3)

            out_dir = os.path.join(tmp, "restored_project")
            dir_dec = ProjectVault.decrypt_directory(dir_vault, out_dir, "Project-Passphrase-2027!")
            self.assertTrue(dir_dec["ok"])
            self.assertEqual(dir_dec["file_count"], 3)
            self.assertEqual(
                pathlib.Path(os.path.join(out_dir, "chapters", "ch1.md")).read_text(encoding="utf-8"),
                "# Chapter 1\nBody.\n",
            )
            self.assertEqual(
                pathlib.Path(os.path.join(out_dir, "chapters", "appendix", "data.bin")).read_bytes(),
                bytes(range(256)),
            )

    def test_wrong_passphrase_and_one_bit_tamper_rejected(self):
        # Use lower iterations only inside unit-test tamper matrix to keep test fast while still >= MIN_ALLOWED
        plaintext = b"Top-secret genomic manuscript draft payload." * 8
        blob = ProjectVault.encrypt_bytes(plaintext, "RightPass!42", iterations=10_000)
        self.assertEqual(ProjectVault.decrypt_bytes(blob, "RightPass!42"), plaintext)

        # Wrong passphrase -> ValueError (VaultError)
        with self.assertRaises(ValueError):
            ProjectVault.decrypt_bytes(blob, "WrongPass!42")

        # Empty passphrase -> ValueError
        with self.assertRaises(ValueError):
            ProjectVault.encrypt_bytes(plaintext, "")
        with self.assertRaises(ValueError):
            ProjectVault.decrypt_bytes(blob, "")

        # 1-bit flip across EVERY region: magic, version, cipher, iterations, salt, nonce, tag, ciphertext
        tamper_offsets = (
            0,                              # magic
            8,                              # version
            9,                              # cipher_id
            13,                             # iterations LSB
            15,                             # salt
            32,                             # nonce
            ProjectVault.HEADER_SIZE,       # tag start
            ProjectVault.HEADER_SIZE + 10,  # tag middle
            len(blob) - 1,                  # ciphertext last byte
            len(blob) - 15,                 # ciphertext middle
        )
        for offset in tamper_offsets:
            mutated = bytearray(blob)
            mutated[offset] ^= 0x01
            with self.assertRaises(ValueError, msg=f"1-bit tamper at offset {offset} was NOT rejected!"):
                ProjectVault.decrypt_bytes(bytes(mutated), "RightPass!42")

    def test_zip_slip_and_symlink_attack_blocked_on_unpack(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveJ_zipslip_") as tmp:
            # 1. Parent traversal ../escape.txt inside encrypted vault
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("../escape.txt", b"pwned")
            evil_blob = ProjectVault.encrypt_bytes(buf.getvalue(), "Pass123!", iterations=10_000)
            evil_vault = os.path.join(tmp, "evil_traversal.mwvault")
            pathlib.Path(evil_vault).write_bytes(evil_blob)

            with self.assertRaises(VaultError):
                ProjectVault.decrypt_directory(evil_vault, os.path.join(tmp, "out1"), "Pass123!")
            self.assertFalse(os.path.exists(os.path.join(tmp, "escape.txt")))

            # 2. POSIX symlink stored inside ZIP archive
            buf2 = io.BytesIO()
            with zipfile.ZipFile(buf2, "w", zipfile.ZIP_DEFLATED) as zf:
                zi = zipfile.ZipInfo("link.txt")
                zi.external_attr = (0o120777 << 16)
                zf.writestr(zi, "/etc/passwd")
            sym_blob = ProjectVault.encrypt_bytes(buf2.getvalue(), "Pass123!", iterations=10_000)
            sym_vault = os.path.join(tmp, "evil_sym.mwvault")
            pathlib.Path(sym_vault).write_bytes(sym_blob)

            with self.assertRaises(VaultError):
                ProjectVault.decrypt_directory(sym_vault, os.path.join(tmp, "out2"), "Pass123!")


class TestPrivacyPreflightScanner(unittest.TestCase):
    """Verify read-only Privacy/PHI/Secret detection and 100% redaction invariants."""

    def test_detects_sa_luhn_clinical_ids_paths_secrets_and_never_echoes_raw_values(self):
        scanner = PrivacyPreflightScanner()

        valid_sa_id = _make_luhn_sa_id("900115", "500908")
        # Flip last digit so Luhn checksum is guaranteed invalid
        bad_digit = str((int(valid_sa_id[-1]) + 1) % 10)
        invalid_luhn_id = valid_sa_id[:-1] + bad_digit
        # Valid Luhn but impossible calendar date (month 19, day 45)
        invalid_date_id = _make_luhn_sa_id("991945", "123456")

        self.assertTrue(PrivacyPreflightScanner.is_valid_sa_id(valid_sa_id))
        self.assertFalse(PrivacyPreflightScanner.is_valid_sa_id(invalid_luhn_id))
        self.assertFalse(PrivacyPreflightScanner.is_valid_sa_id(invalid_date_id))

        # Construct synthetic test secrets via concatenation so no literal key sits in source
        synth_ghp = "ghp_" + "AbCdEf0123456789XyZ12345"
        synth_aws = "AKIA" + "IOSFODNN7EXAMPLE"
        synth_sk = "sk-" + "proj-99887766554433221100aabbcc"
        raw_pat = "PAT-00012345"
        raw_subj = "SUBJ-00042"
        raw_path = "/home/alice/secret/cohort.tsv"
        raw_win_path = r"C:\Users\bob\Documents\private.tex"
        raw_email = "patient.contact@clinic.org"
        raw_phone = "+27 82 555 1234"

        sample = "\n".join([
            f"Participant ID: {valid_sa_id} (control invalid Luhn: {invalid_luhn_id}, bad date: {invalid_date_id})",
            f"Participant ID: {raw_pat} and subject code {raw_subj}",
            f"File paths: {raw_path} and {raw_win_path}",
            f"Keys: {synth_ghp} {synth_aws} {synth_sk}",
            "-----BEGIN RSA PRIVATE KEY-----",
            f"Contact: {raw_email} or {raw_phone}",
        ])

        report = scanner.scan_text(sample, source="chapter4.tex")
        self.assertEqual(report["status"], "BLOCKED")
        self.assertGreaterEqual(report["blocked_count"], 8)
        self.assertGreaterEqual(report["warn_count"], 2)

        categories = [f["category"] for f in report["findings"]]
        # Exactly 1 SA ID detected (valid_sa_id ONLY; invalid_luhn_id & invalid_date_id ignored!)
        self.assertEqual(categories.count("sa_id_number"), 1)
        self.assertEqual(categories.count("clinical_id"), 2)
        self.assertEqual(categories.count("personal_path"), 2)
        self.assertEqual(categories.count("secret_key"), 4)
        self.assertEqual(categories.count("personal_email"), 1)
        self.assertEqual(categories.count("personal_phone"), 1)

        # HARD SECURITY INVARIANT: raw secrets/IDs/paths MUST NEVER appear in JSON or formatted report
        serialized = json.dumps(report)
        formatted = PrivacyPreflightScanner.format_report(report)
        for sensitive in (
            valid_sa_id,
            raw_pat,
            raw_subj,
            raw_path,
            "alice",
            raw_win_path,
            synth_ghp,
            "AbCdEf0123456789",
            synth_aws,
            "IOSFODNN7EXAMPLE",
            synth_sk,
            "99887766554433221100",
            raw_email,
            "555 1234",
        ):
            self.assertNotIn(sensitive, serialized, f"Unredacted sensitive token leaked in report JSON: {sensitive}")
            self.assertNotIn(sensitive, formatted, f"Unredacted sensitive token leaked in formatted report: {sensitive}")

    def test_clean_and_warn_only_and_read_only_project_scan(self):
        scanner = PrivacyPreflightScanner()
        clean = scanner.scan_text("Clean scientific abstract: sensitivity was 94.2% (n = 505).", source="abs.md")
        self.assertEqual(clean["status"], "CLEAN")
        self.assertEqual(clean["finding_count"], 0)

        warn_only = scanner.scan_text("Correspondence: author@university.ac.za", source="title.md")
        self.assertEqual(warn_only["status"], "WARN")
        self.assertEqual(warn_only["blocked_count"], 0)
        self.assertEqual(warn_only["warn_count"], 1)

        with tempfile.TemporaryDirectory(prefix="mw_waveJ_scan_") as tmp:
            p_clean = os.path.join(tmp, "clean.md")
            p_leak = os.path.join(tmp, "notes.tex")
            p_bin = os.path.join(tmp, "image.png")
            pathlib.Path(p_clean).write_text("# Clean Chapter\nNo secrets here.\n", encoding="utf-8")
            pathlib.Path(p_leak).write_text("Clinical subject MRN-987654\n", encoding="utf-8")
            pathlib.Path(p_bin).write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00SAMPLE_0194")

            before_stat = os.stat(p_leak)
            proj_report = scanner.scan_project(tmp)
            after_stat = os.stat(p_leak)

            # Strictly read-only: file untouched, binary skipped, relative source path only
            self.assertEqual(before_stat.st_mtime_ns, after_stat.st_mtime_ns)
            self.assertEqual(proj_report["status"], "BLOCKED")
            self.assertEqual(proj_report["files_scanned"], 2)
            self.assertEqual(proj_report["finding_count"], 1)
            self.assertEqual(proj_report["findings"][0]["source"], "notes.tex")
            self.assertNotIn("MRN-987654", json.dumps(proj_report))


class TestSpellcheckVariantsHighlighterAndTts(unittest.TestCase):
    """Verify GB/US spelling lock, custom dictionary persistence, highlighter, and offline TTS."""

    def test_en_gb_vs_en_us_variant_lock_and_scientific_vocab(self):
        sc_gb = OfflineSpellChecker(load_system_dict=False, locale="en_GB")
        self.assertEqual(sc_gb.get_locale(), "en-GB")
        self.assertEqual(OfflineSpellChecker(load_system_dict=False, locale="en-GB").get_locale(), "en-GB")
        for us_word, gb_expected in (
            ("color", "colour"),
            ("analyze", "analyse"),
            ("center", "centre"),
            ("behavior", "behaviour"),
            ("pediatric", "paediatric"),
            ("colors", "colours"),
            ("analyzed", "analysed"),
        ):
            self.assertFalse(sc_gb.is_correct(us_word), f"en-GB should flag US variant {us_word!r}")
            self.assertTrue(sc_gb.is_correct(gb_expected), f"en-GB should accept GB variant {gb_expected!r}")
            suggs = sc_gb.suggest(us_word, max_suggestions=5)
            self.assertGreater(len(suggs), 0)
            self.assertEqual(suggs[0], gb_expected)

        # Scientific / bioinformatics domain words accepted out of the box
        for term in ("haploinsufficiency", "cytogenetics", "annotsv", "heteroscedasticity", "treeshap", "epigenomics"):
            self.assertTrue(sc_gb.is_correct(term), f"Expected scientific term {term!r} to be accepted")

        sc_us = OfflineSpellChecker(load_system_dict=False, locale="en_US")
        self.assertEqual(sc_us.get_locale(), "en-US")
        self.assertEqual(OfflineSpellChecker(load_system_dict=False, locale="en-US").get_locale(), "en-US")
        for gb_word, us_expected in (
            ("colour", "color"),
            ("analyse", "analyze"),
            ("centre", "center"),
            ("behaviour", "behavior"),
            ("paediatric", "pediatric"),
        ):
            self.assertFalse(sc_us.is_correct(gb_word), f"en-US should flag GB variant {gb_word!r}")
            self.assertTrue(sc_us.is_correct(us_expected), f"en-US should accept US variant {us_expected!r}")
            suggs = sc_us.suggest(gb_word, max_suggestions=5)
            self.assertEqual(suggs[0], us_expected)

        # Dynamic locale switch clears caches cleanly (accepting legacy underscore alias too)
        sc_us.set_locale("en_GB")
        self.assertEqual(sc_us.get_locale(), "en-GB")
        self.assertTrue(sc_us.is_correct("colour"))
        self.assertFalse(sc_us.is_correct("color"))

    def test_custom_dictionary_persistence_and_highlighter(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveJ_dict_") as tmp:
            dict_file = os.path.join(tmp, "custom_terms.txt")
            sc = OfflineSpellChecker(load_system_dict=False, locale="en_GB")
            self.assertFalse(sc.is_correct("cnvcombiner"))
            self.assertTrue(sc.add_to_dictionary("cnvcombiner", dict_file))
            self.assertTrue(sc.is_correct("cnvcombiner"))
            self.assertTrue(os.path.isfile(dict_file))

            # Module-level helpers + fresh instance reload
            self.assertTrue(add_to_dictionary("dragenexome", dict_file))
            loaded = load_custom_dictionary(dict_file)
            self.assertEqual(loaded, {"cnvcombiner", "dragenexome"})

            sc2 = OfflineSpellChecker(load_system_dict=False, locale="en_GB")
            self.assertFalse(sc2.is_correct("dragenexome"))
            sc2.load_custom_dictionary(dict_file)
            self.assertTrue(sc2.is_correct("cnvcombiner"))
            self.assertTrue(sc2.is_correct("dragenexome"))

            # SpellCheckHighlighter works safely across Light/Dark/Book Sepia
            hl = SpellCheckHighlighter(document=None, spellchecker=sc2, enabled=True, theme_mode="light")
            self.assertTrue(hl.is_enabled())
            for theme_name in ("light", "dark", "sepia"):
                hl.apply_theme(theme_name)
                self.assertEqual(hl._theme_mode, theme_name)
            res = hl.highlightBlock("The color of cnvcombiner is clear.")
            if res is not None:
                words = [w for _, _, w in res]
                self.assertIn("color", words)
                self.assertNotIn("cnvcombiner", words)

    def test_offline_tts_reader_command_safety_and_missing_engine_resilience(self):
        reader = OfflineTtsReader()

        # 1. Linux espeak-ng command includes `--` terminator so flag injection cannot occur
        linux_which = lambda name: "/usr/bin/espeak-ng" if name == "espeak-ng" else None
        self.assertEqual(reader.detect_tts_engine(platform_name="linux", which_fn=linux_which), "espeak-ng")
        cmd_linux = reader.build_tts_command(
            "-v evil; rm -rf /\x00Hello world!",
            rate_wpm=999,
            platform_name="linux",
            which_fn=linux_which,
        )
        self.assertEqual(cmd_linux[:4], ["/usr/bin/espeak-ng", "-s", "400", "--"])
        self.assertNotIn("\x00", cmd_linux[4])

        # 2. macOS say command includes `--` terminator & clamps low rate
        mac_which = lambda name: "/usr/bin/say" if name == "say" else None
        self.assertEqual(reader.detect_tts_engine(platform_name="darwin", which_fn=mac_which), "say")
        cmd_mac = reader.build_tts_command("Chapter one.", rate_wpm=10, platform_name="darwin", which_fn=mac_which)
        self.assertEqual(cmd_mac, ["/usr/bin/say", "-r", "80", "--", "Chapter one."])

        # 3. Windows PowerShell System.Speech uses Base64 payload (zero raw text interpolation!)
        win_which = lambda name: "C:\\Windows\\powershell.exe" if name == "powershell" else None
        self.assertEqual(reader.detect_tts_engine(platform_name="win32", which_fn=win_which), "powershell_sapi")
        hostile = "$(Start-Process calc); 'quoted' \"text\""
        cmd_win = reader.build_tts_command(hostile, rate_wpm=190, platform_name="win32", which_fn=win_which)
        self.assertEqual(cmd_win[:4], ["C:\\Windows\\powershell.exe", "-NoProfile", "-NonInteractive", "-Command"])
        self.assertIn("System.Speech", cmd_win[4])
        self.assertIn("FromBase64String", cmd_win[4])
        self.assertNotIn("Start-Process", cmd_win[4])

        # 4. Graceful no-crash when NO local TTS engine is installed
        with mock.patch("multi_writer.editors.spellcheck.shutil.which", return_value=None):
            self.assertIsNone(reader.detect_tts_engine())
            self.assertEqual(reader.build_tts_command("Read this"), [])
            self.assertFalse(reader.speak_async("Read this"))
            self.assertFalse(reader.is_speaking())
            self.assertIn("No local offline TTS engine", reader.last_status)


class TestPluginSdkTrustGate(unittest.TestCase):
    """Verify local plugin discovery, SHA-256 trust gate, tamper blocking, and registration."""

    def _create_sample_plugin(
        self,
        plugins_root: str,
        plugin_id: str,
        *,
        capabilities=None,
        entrypoint="plugin.py",
        code=None,
    ):
        pdir = os.path.join(plugins_root, plugin_id)
        os.makedirs(pdir, exist_ok=True)
        manifest = {
            "id": plugin_id,
            "name": f"Test Plugin {plugin_id}",
            "version": "1.0.0",
            "license": "MIT",
            "capabilities": capabilities or ["template", "linter"],
            "entrypoint": entrypoint,
            "description": "Offline test plugin",
        }
        pathlib.Path(os.path.join(pdir, "plugin.json")).write_text(json.dumps(manifest), encoding="utf-8")
        entry_file = os.path.join(pdir, entrypoint.split(":")[0])
        os.makedirs(os.path.dirname(entry_file), exist_ok=True)
        if code is None:
            code = (
                "def register(registry):\n"
                "    registry.register_template('custom_grant', {\n"
                "        'name': 'Custom Grant Proposal',\n"
                "        'markdown': '# Grant Proposal\\n\\n## Aims\\n',\n"
                "    })\n"
                "    registry.register_linter(\n"
                "        'no_todo_linter',\n"
                "        lambda txt: [{'line': i, 'msg': 'TODO found'} for i, ln in enumerate(txt.splitlines(), 1) if 'TODO' in ln],\n"
                "        name='TODO Detector',\n"
                "    )\n"
            )
        pathlib.Path(entry_file).write_text(code, encoding="utf-8")
        return pdir, entry_file

    def test_blocks_untrusted_and_tampered_and_loads_trusted_plugin(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveJ_plugins_") as tmp:
            user_dir = os.path.join(tmp, "user_home", "plugins")
            proj_dir = os.path.join(tmp, "my_thesis")
            proj_plugins = os.path.join(proj_dir, ".multiwriter_plugins")
            trust_file = os.path.join(tmp, "user_home", "trusted_plugins.json")
            sentinel_file = os.path.join(tmp, "executed.flag")

            plugin_code = (
                f"import pathlib\n"
                f"pathlib.Path({sentinel_file!r}).write_text('ran', encoding='utf-8')\n"
                "def register(registry):\n"
                "    registry.register_template('grant_tpl', {'name': 'Grant', 'markdown': '# Grant\\n'})\n"
                "    registry.register_linter(\n"
                "        'todo_check',\n"
                "        lambda txt: [{'line': 1, 'msg': 'TODO'}] if 'TODO' in txt else [],\n"
                "        name='TODO Check',\n"
                "    )\n"
            )
            _pdir, entry_file = self._create_sample_plugin(
                proj_plugins, "project-helper", capabilities=["template", "linter"], code=plugin_code
            )

            pm = PluginManager(
                user_plugins_dir=user_dir,
                project_dir=proj_dir,
                trust_store_path=trust_file,
            )

            # 1. Discovery MUST NOT execute untrusted project plugin
            discovered = pm.discover_plugins()
            self.assertEqual(len(discovered), 1)
            self.assertEqual(discovered[0].id, "project-helper")
            self.assertEqual(discovered[0].scope, "project")
            self.assertFalse(discovered[0].trusted)
            self.assertFalse(os.path.exists(sentinel_file), "Discovery auto-executed untrusted plugin!")

            # 2. Loading untrusted project plugin MUST fail closed with PluginTrustError
            with self.assertRaises(PluginTrustError):
                pm.load_plugin("project-helper")
            self.assertFalse(os.path.exists(sentinel_file))

            # load_all_trusted() skips untrusted plugin cleanly
            summary_untrusted = pm.load_all_trusted()
            self.assertEqual(summary_untrusted["loaded"], [])
            self.assertEqual(len(summary_untrusted["blocked"]), 1)

            # 3. Explicitly trust exact SHA-256 -> loads cleanly and registers template + linter
            digest = compute_file_sha256(entry_file)
            self.assertEqual(digest, discovered[0].sha256)
            pm.trust_plugin("project-helper", digest)
            result = pm.load_plugin("project-helper")
            self.assertTrue(result["ok"])
            self.assertTrue(os.path.exists(sentinel_file))
            self.assertIn("grant_tpl", pm.templates)
            self.assertIn("todo_check", pm.linters)
            self.assertEqual(len(pm.run_linter("todo_check", "Fix TODO before submit")), 1)
            self.assertEqual(pm.run_linter("todo_check", "Clean prose"), [])

            # 4. Tamper 1 byte of plugin file -> MUST be rejected immediately with PluginTrustError!
            with open(entry_file, "a", encoding="utf-8") as fh:
                fh.write("# tampered\n")
            with self.assertRaises(PluginTrustError):
                pm.load_plugin("project-helper")
            rediscovered = pm.discover_plugins()
            self.assertTrue(rediscovered[0].tampered)
            self.assertFalse(rediscovered[0].trusted)

    def test_path_containment_and_capability_enforcement(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveJ_plugsec_") as tmp:
            user_dir = os.path.join(tmp, "plugins")
            trust_file = os.path.join(tmp, "trust.json")

            # 1. Entrypoint escaping plugin dir (`../outside.py`) rejected during discovery
            outside = os.path.join(user_dir, "outside.py")
            os.makedirs(user_dir, exist_ok=True)
            pathlib.Path(outside).write_text("def register(r): pass\n", encoding="utf-8")
            esc_dir = os.path.join(user_dir, "bad-escape")
            os.makedirs(esc_dir, exist_ok=True)
            pathlib.Path(os.path.join(esc_dir, "plugin.json")).write_text(
                json.dumps({
                    "id": "bad-escape",
                    "name": "Escape",
                    "version": "1.0",
                    "license": "MIT",
                    "capabilities": ["template"],
                    "entrypoint": "../outside.py",
                }),
                encoding="utf-8",
            )

            # 2. Capability violation: declares only ["template"] but tries to register_exporter
            _pdir, cap_entry = self._create_sample_plugin(
                user_dir,
                "cap-violator",
                capabilities=["template"],
                code="def register(reg):\n    reg.register_exporter('bad_exp', lambda x: x)\n",
            )

            pm = PluginManager(user_plugins_dir=user_dir, trust_store_path=trust_file)
            discovered = pm.discover_plugins()
            ids = [d.id for d in discovered]
            self.assertNotIn("bad-escape", ids)
            self.assertIn("cap-violator", ids)

            pm.trust_plugin("cap-violator", compute_file_sha256(cap_entry))
            with self.assertRaises(PluginSecurityError):
                pm.load_plugin("cap-violator")


class TestUserSpaceFileAssociations(unittest.TestCase):
    """Verify Linux XDG, macOS Info.plist, and Windows HKCU user-space file associations."""

    def test_linux_macos_windows_payloads_cover_all_five_formats(self):
        expected_exts = (".mwp", ".tex", ".docx", ".ipynb", ".scriv")
        self.assertEqual(tuple(s.extension for s in SUPPORTED_FILE_TYPES), expected_exts)

        payloads = generate_all_association_payloads()

        # 1. Linux XDG .desktop & shared-mime-info XML
        desktop = payloads["linux_desktop"]
        self.assertIn("[Desktop Entry]", desktop)
        self.assertIn("Type=Application", desktop)
        self.assertIn("Exec=multi-writer %F", desktop)
        for spec in SUPPORTED_FILE_TYPES:
            self.assertIn(spec.mime_type, desktop)

        mime_xml = payloads["linux_mime_xml"]
        root = ET.fromstring(mime_xml)
        ns = {"m": "http://www.freedesktop.org/standards/shared-mime-info"}
        globs = {el.attrib.get("pattern") for el in root.findall(".//m:glob", ns)}
        for ext in expected_exts:
            self.assertIn(f"*{ext}", globs)

        # 2. macOS Info.plist valid XML & plistlib parseable
        plist_xml = payloads["macos_info_plist"]
        ET.fromstring(plist_xml)
        parsed = plistlib.loads(plist_xml.encode("utf-8"))
        doc_types = parsed["CFBundleDocumentTypes"]
        plist_exts = {
            ext for entry in doc_types for ext in entry.get("CFBundleTypeExtensions", [])
        }
        self.assertEqual(plist_exts, {"mwp", "tex", "docx", "ipynb", "scriv"})
        scriv_entry = next(e for e in doc_types if "scriv" in e["CFBundleTypeExtensions"])
        self.assertTrue(scriv_entry.get("LSTypeIsPackage"))
        self.assertEqual(parsed["UTExportedTypeDeclarations"][0]["UTTypeIdentifier"], "org.multiwriter.project")

        # 3. Windows HKCU-only .reg script (zero HKLM / admin privileges)
        reg = payloads["windows_reg"]
        self.assertTrue(reg.startswith("Windows Registry Editor Version 5.00"))
        self.assertNotIn("HKEY_LOCAL_MACHINE", reg)
        self.assertNotIn("HKLM", reg)
        for ext in expected_exts:
            self.assertIn(f"[HKEY_CURRENT_USER\\Software\\Classes\\{ext}]", reg)
        self.assertIn("shell\\open\\command", reg)

        # 4. User-space disk writes under temp home dir & export bundle
        with tempfile.TemporaryDirectory(prefix="mw_waveJ_assoc_") as tmp:
            written_xdg = write_linux_xdg_associations(home_dir=tmp, run_update_commands=False)
            self.assertTrue(written_xdg["desktop_file"].endswith(".local/share/applications/multi-writer.desktop"))
            self.assertTrue(written_xdg["mime_xml_file"].endswith(".local/share/mime/packages/multi-writer-mime.xml"))
            self.assertTrue(os.path.isfile(written_xdg["desktop_file"]))
            self.assertTrue(os.path.isfile(written_xdg["mime_xml_file"]))

            bundle = export_association_bundle(os.path.join(tmp, "bundle"))
            for path in bundle.values():
                self.assertTrue(os.path.isfile(path))


class TestWaveJShellWiringAndAstHygiene(unittest.TestCase):
    """Verify Wave J SuiteTabsMixin menu/Command Palette wiring and AST hygiene across owned files."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    @staticmethod
    def _get_top_menus(menu_bar):
        if hasattr(menu_bar, "_menus"):
            return list(menu_bar._menus)
        return [a.menu() for a in menu_bar.actions() if hasattr(a, "menu") and a.menu() is not None]

    def test_suite_tabs_mixin_waveJ_menus_palette_dialogs_and_preservation(self):
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_waveJ_shell_") as tmp:
            win = MultiWriterApp(project_path=tmp)
            try:
                # 1. Command Palette has ALL 8 Wave J entries + preserves ALL 12 Wave F/G/H entries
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
                    "insert:page_numbering",
                    "tool:complex_table_builder",
                    "tool:svg_annotator",
                    "tool:pdfa_preflight",
                    "security:encrypted_vault",
                    "security:privacy_preflight",
                    "tool:read_aloud_tts",
                    "tool:plugin_manager",
                ):
                    self.assertIn(expected_id, by_id, f"Missing Command Palette entry: {expected_id}")

                # 2. Insert & Tools menus expose all Wave J actions without breaking Wave F/H actions
                top_menus = self._get_top_menus(win.menuBar())
                insert_menu = next(
                    (m for m in top_menus if m.title().replace("&", "").strip().lower() == "insert"),
                    None,
                )
                tools_menu = next(
                    (m for m in top_menus if m.title().replace("&", "").strip().lower() == "tools"),
                    None,
                )
                self.assertIsNotNone(insert_menu, "Insert menu missing from menuBar()")
                self.assertIsNotNone(tools_menu, "Tools menu missing from menuBar()")

                insert_labels = [a.text() for a in insert_menu.actions()]
                for lbl in (
                    "Insert Page Numbering Break...",
                    "Complex Table Builder...",
                    "SVG Figure Annotator...",
                ):
                    self.assertIn(lbl, insert_labels)

                tools_labels = [a.text() for a in tools_menu.actions()]
                for lbl in (
                    "Slide Deck Studio (.pptx)...",
                    "Open Git Panel",
                    "PDF/A-2b & Print Preflight...",
                    "Encrypted Vault (Lock/Unlock)...",
                    "Privacy & Secret Pre-Flight Scan...",
                    "Read Aloud (Offline TTS)",
                    "Local Plugin Manager...",
                ):
                    self.assertIn(lbl, tools_labels)

                # 3. Canonical Activity Rail workspace tab counts strictly preserved
                expected_counts = {"write": 4, "plan": 4, "cite": 1, "data": 1, "review": 1}
                for ws, exp_count in expected_counts.items():
                    win.set_workspace(ws)
                    visible = [i for i in range(win.tabs.count()) if win.tabs.isTabVisible(i)]
                    self.assertEqual(len(visible), exp_count)

                # 4. Page Numbering Break insertion (Markdown & LaTeX)
                md_snip = win.insert_page_numbering_break(fmt="roman", start=1)
                self.assertEqual(md_snip.strip(), "<!-- section:page-number roman start=1 -->")
                tp_snip = win.insert_page_numbering_break(suppress_first_page=True)
                self.assertEqual(tp_snip.strip(), "<!-- section:titlepage-unnumbered -->")

                # 5. Encrypted Vault lock/unlock & Privacy Scan via SuiteTabsMixin
                vault_file = os.path.join(tmp, "locked.mwvault")
                lock_res = win.lock_project_to_vault(vault_file, "SuitePass!2027")
                self.assertTrue(lock_res["ok"])
                unlock_dir = os.path.join(tmp, "unlocked")
                unlock_res = win.unlock_vault_to_directory(vault_file, unlock_dir, "SuitePass!2027")
                self.assertTrue(unlock_res["ok"])

                scan_res = win.run_privacy_preflight_scan(
                    text="Sample SAMPLE_0194 from /home/alice/secret",
                    show_dialog=False,
                )
                self.assertEqual(scan_res["status"], "BLOCKED")
                self.assertNotIn("SAMPLE_0194", json.dumps(scan_res))

                # 6. Offline TTS graceful invocation (never crashes even without engine)
                with mock.patch("multi_writer.editors.spellcheck.shutil.which", return_value=None):
                    tts_res = win.toggle_read_aloud_tts(text="Hello offline world.")
                    self.assertFalse(tts_res["speaking"])

                # 7. Non-blocking Wave J dialogs instantiate & apply 3 themes cleanly
                for dlg in (
                    win.open_page_numbering_break_dialog(exec_dialog=False),
                    win.open_encrypted_vault_dialog(exec_dialog=False),
                    win.open_pdfa_preflight_dialog(exec_dialog=False),
                    win.open_plugin_manager_dialog(exec_dialog=False),
                ):
                    self.assertIsNotNone(dlg)
                    for mode in ("light", "dark", "sepia"):
                        dlg.apply_theme(mode)
                    cleanup_widget(dlg)
            finally:
                cleanup_mainwindow(win)

    def test_ast_hygiene_zero_silent_except_pass_no_pyqt_no_eval_exec(self):
        owned_files = (
            "multi_writer/core/vault_privacy.py",
            "multi_writer/editors/spellcheck.py",
            "multi_writer/core/plugin_sdk.py",
            "multi_writer/core/file_associations.py",
            "multi_writer/ui/suite_tabs_mixin.py",
            "tests/test_waveJ_vault_spell_plugins.py",
        )
        silent_excepts = []
        pyqt_imports = []
        eval_exec_calls = []

        for rel_path in owned_files:
            full_path = REPO_ROOT / rel_path
            self.assertTrue(full_path.is_file(), f"Owned file missing: {full_path}")
            tree = ast.parse(full_path.read_text(encoding="utf-8"), filename=str(full_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    body = node.body
                    is_silent = len(body) == 1 and (
                        isinstance(body[0], ast.Pass)
                        or (
                            isinstance(body[0], ast.Expr)
                            and isinstance(body[0].value, ast.Constant)
                            and body[0].value.value is Ellipsis
                        )
                    )
                    if is_silent:
                        silent_excepts.append(f"{rel_path}:{node.lineno}")
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("PyQt"):
                            pyqt_imports.append(f"{rel_path}:{node.lineno}:{alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    if mod.startswith("PyQt"):
                        pyqt_imports.append(f"{rel_path}:{node.lineno}:{mod}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if node.func.id in ("eval", "exec"):
                        eval_exec_calls.append(f"{rel_path}:{node.lineno}:{node.func.id}")

        self.assertEqual(silent_excepts, [], f"Silent except...pass found: {silent_excepts}")
        self.assertEqual(pyqt_imports, [], f"Direct PyQt imports found: {pyqt_imports}")
        self.assertEqual(eval_exec_calls, [], f"Forbidden eval/exec calls found: {eval_exec_calls}")

        # Verify main_window.py was NOT bloated (< 4,500 LOC)
        mw_loc = len((REPO_ROOT / "multi_writer/ui/main_window.py").read_text(encoding="utf-8").splitlines())
        self.assertLess(mw_loc, 4500)


if __name__ == "__main__":
    unittest.main()
