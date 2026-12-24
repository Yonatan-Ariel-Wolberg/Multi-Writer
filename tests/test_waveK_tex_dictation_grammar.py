"""
Wave K Comprehensive Verification Suite — Air-Gap TeX Cache, Offline Dictation,
Pure-MIT Morphological/Syntactic Grammar Engine, and Data Studio LOF/LOT Captions.
===================================================================================
Runs cleanly in BOTH real PySide6 offscreen mode (`QT_QPA_PLATFORM=offscreen`)
and headless stub mode without external network calls or GPL dependencies.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import pathlib
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import wave
import xml.etree.ElementTree as ET
import zipfile
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.qt_test_helpers import cleanup_widget, ensure_qapplication
from multiwriter.tex_cache_manager import CRITICAL_CTAN_PACKAGES, TEX_ENGINES, TexCacheManager
from multi_writer.core.offline_dictation import DictationResult, OfflineDictationEngine
from multi_writer.analysis.grammar_engine import GrammarIssue, OfflineGrammarEngine
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.publication_plotter import (
    PanelSpec,
    PublicationPlotConfig,
    PublicationPlotterEngine,
    derive_short_caption,
    format_figure_caption_markup,
)
from multi_writer.data_studio.table_exporter import TableExporter, TableFormatSpec
from multi_writer.data_studio.data_viewer_widget import DataStudioWidget, DataViewerWidget
from multi_writer.ui.theme import get_theme_tokens


def _write_valid_pcm_wav(path: str, duration_frames: int = 800, sample_rate: int = 16000) -> str:
    """Create a minimal valid 16-bit mono PCM RIFF/WAVE file locally."""
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack("<h", 0) * duration_frames)
    return path


def _sample_benchmark_dataset() -> TabularDataset:
    return TabularDataset(
        name="CNV Cohort Benchmark",
        columns=["Caller", "Recall", "Precision", "F1"],
        rows=[
            ["GATK-gCNV", 0.912, 0.845, 0.877],
            ["ExomeDepth", 0.884, 0.810, 0.845],
            ["CatBoost Ensemble", 0.954, 0.902, 0.927],
        ],
    )


class TestTexCacheManagerAndCLI(unittest.TestCase):
    """Tests Air-Gap Offline TeX Cache Pack Manager and `multiwriter tex-cache` CLI."""

    def test_inspect_and_verify_airgap_readiness_with_local_cache(self):
        with tempfile.TemporaryDirectory(prefix="mw_tex_local_") as tmp_dir:
            # Seed a synthetic local CTAN package inside cache_dirs to verify offline cache detection
            sty_dir = os.path.join(tmp_dir, "texmf-local", "tex", "latex", "custom")
            os.makedirs(sty_dir, exist_ok=True)
            with open(os.path.join(sty_dir, "mw_synthetic_pkg.sty"), "w", encoding="utf-8") as fh:
                fh.write("\\ProvidesPackage{mw_synthetic_pkg}\n")

            mgr = TexCacheManager(cache_dirs=[tmp_dir])
            env = mgr.inspect_environment()
            self.assertTrue(env["airgap_safe"])
            for eng in TEX_ENGINES:
                self.assertIn(eng, env["engines"])
                self.assertIn("available", env["engines"][eng])
                self.assertIn("path", env["engines"][eng])
            for pkg in CRITICAL_CTAN_PACKAGES:
                self.assertIn(pkg, env["packages"])

            readiness = mgr.verify_airgap_readiness(
                required_packages=["mw_synthetic_pkg", "nonexistent_ctan_pkg_xyz_999"]
            )
            self.assertIn("ready", readiness)
            self.assertIn("engines", readiness)
            self.assertIn("present_packages", readiness)
            self.assertIn("missing_packages", readiness)
            self.assertIn("recommendations", readiness)
            self.assertFalse(readiness["ready"])
            self.assertIn("mw_synthetic_pkg", readiness["present_packages"])
            self.assertIn("nonexistent_ctan_pkg_xyz_999", readiness["missing_packages"])
            self.assertTrue(len(readiness["recommendations"]) >= 1)

    def test_export_and_import_bundle_roundtrip_and_symlink_blocking(self):
        with tempfile.TemporaryDirectory(prefix="mw_tex_bundle_") as tmp_dir:
            src_dir = os.path.join(tmp_dir, "texmf_cache")
            pkg_dir = os.path.join(src_dir, "tex", "latex", "booktabs")
            os.makedirs(pkg_dir, exist_ok=True)
            sty_path = os.path.join(pkg_dir, "booktabs.sty")
            sty_content = b"% Local booktabs cache payload\n\\ProvidesPackage{booktabs}\n"
            with open(sty_path, "wb") as fh:
                fh.write(sty_content)

            # Create an outside file and a symlink pointing outside root — export must skip it cleanly
            outside_secret = os.path.join(tmp_dir, "outside_secret.txt")
            with open(outside_secret, "w", encoding="utf-8") as fh:
                fh.write("DO_NOT_BUNDLE")
            symlink_path = os.path.join(src_dir, "escape_link.sty")
            os.symlink(outside_secret, symlink_path)

            bundle_path = os.path.join(tmp_dir, "airgap_tex_cache.tar.gz")
            mgr = TexCacheManager()
            exp = mgr.export_cache_bundle([src_dir], bundle_path)
            self.assertTrue(exp["ok"])
            self.assertEqual(exp["file_count"], 1)
            self.assertEqual(exp["skipped_symlinks"], 1)
            self.assertTrue(os.path.isfile(bundle_path))

            # Inspect MANIFEST.json directly inside the .tar.gz
            with tarfile.open(bundle_path, "r:gz") as tf:
                names = tf.getnames()
                self.assertIn("MANIFEST.json", names)
                self.assertNotIn("texmf_cache/escape_link.sty", names)
                manifest = json.loads(tf.extractfile("MANIFEST.json").read().decode("utf-8"))
                expected_arc = "texmf_cache/tex/latex/booktabs/booktabs.sty"
                self.assertIn(expected_arc, manifest["files"])
                self.assertEqual(
                    manifest["files"][expected_arc]["sha256"],
                    hashlib.sha256(sty_content).hexdigest(),
                )

            # Import cleanly into target_dir with strict SHA-256 verification
            target_dir = os.path.join(tmp_dir, "imported_cache")
            imp = mgr.import_cache_bundle(bundle_path, target_dir, verify_sha256=True)
            self.assertTrue(imp["ok"])
            self.assertEqual(imp["extracted_count"], 1)
            self.assertTrue(imp["verified_sha256"])
            imported_sty = os.path.join(target_dir, "texmf_cache", "tex", "latex", "booktabs", "booktabs.sty")
            self.assertTrue(os.path.isfile(imported_sty))
            with open(imported_sty, "rb") as fh:
                self.assertEqual(fh.read(), sty_content)

    def test_import_rejects_sha256_tampering_atomically(self):
        with tempfile.TemporaryDirectory(prefix="mw_tex_tamper_") as tmp_dir:
            src_dir = os.path.join(tmp_dir, "cache")
            os.makedirs(src_dir, exist_ok=True)
            with open(os.path.join(src_dir, "listings.sty"), "wb") as fh:
                fh.write(b"ORIGINAL_LISTINGS_CONTENT")

            clean_bundle = os.path.join(tmp_dir, "clean.tar.gz")
            mgr = TexCacheManager()
            mgr.export_cache_bundle([src_dir], clean_bundle)

            # Rewrite archive tampering 1 byte of listings.sty while keeping original MANIFEST.json
            tampered_bundle = os.path.join(tmp_dir, "tampered.tar.gz")
            with tarfile.open(clean_bundle, "r:gz") as tf_in, tarfile.open(tampered_bundle, "w:gz") as tf_out:
                for member in tf_in.getmembers():
                    data = tf_in.extractfile(member).read()
                    if member.name.endswith("listings.sty"):
                        data = b"TAMPERED_LISTINGS_CONTENT"
                    info = tarfile.TarInfo(name=member.name)
                    info.size = len(data)
                    tf_out.addfile(info, io.BytesIO(data))

            target_dir = os.path.join(tmp_dir, "extract_tampered")
            with self.assertRaises(ValueError) as ctx:
                mgr.import_cache_bundle(tampered_bundle, target_dir, verify_sha256=True)
            self.assertIn("SHA-256 mismatch", str(ctx.exception))
            # Fail-closed invariant: target_dir was never even populated
            self.assertFalse(os.path.exists(target_dir))

    def test_import_rejects_path_traversal_absolute_paths_and_symlinks(self):
        mgr = TexCacheManager()
        with tempfile.TemporaryDirectory(prefix="mw_tex_hostile_") as tmp_dir:
            hostile_cases = [
                ("traversal", "../evil.txt", tarfile.REGTYPE, b"pwned"),
                ("nested_traversal", "cache/../../evil.txt", tarfile.REGTYPE, b"pwned"),
                ("absolute", "/tmp/mw_abs_evil.txt", tarfile.REGTYPE, b"pwned"),
                ("symlink", "cache/evil_link", tarfile.SYMTYPE, b""),
            ]
            for label, member_name, mtype, payload in hostile_cases:
                tar_path = os.path.join(tmp_dir, f"{label}.tar.gz")
                with tarfile.open(tar_path, "w:gz") as tf:
                    info = tarfile.TarInfo(name=member_name)
                    info.type = mtype
                    if mtype == tarfile.SYMTYPE:
                        info.linkname = "/etc/passwd"
                        tf.addfile(info)
                    else:
                        info.size = len(payload)
                        tf.addfile(info, io.BytesIO(payload))
                out_dir = os.path.join(tmp_dir, f"target_{label}")
                with self.assertRaises(ValueError, msg=f"Expected rejection for hostile archive {label}"):
                    mgr.import_cache_bundle(tar_path, out_dir, verify_sha256=False)
                self.assertFalse(os.path.exists(out_dir))

    def test_cli_tex_cache_verify_inspect_export_import(self):
        def _run_mw_cli(args):
            if os.name == "nt":
                import contextlib
                from multi_writer.core import doctor as _doctor_mod
                from multiwriter.cli import main as _cli_main

                if _doctor_mod._is_windows_admin_default():
                    out_buf, err_buf = io.StringIO(), io.StringIO()
                    with mock.patch.object(_doctor_mod, "_is_windows_admin_default", return_value=False), \
                         contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                        rc = _cli_main(list(args))
                    return subprocess.CompletedProcess(args, rc, out_buf.getvalue(), err_buf.getvalue())
            return subprocess.run(
                [sys.executable, "-m", "multiwriter", *args],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )

        # 1. `python3 -m multiwriter tex-cache verify --json`
        proc = _run_mw_cli(["tex-cache", "verify", "--json"])
        self.assertEqual(proc.returncode, 0, msg=f"CLI verify stderr: {proc.stderr}")
        parsed = json.loads(proc.stdout)
        self.assertIn("ready", parsed)
        self.assertIn("engines", parsed)
        self.assertIn("present_packages", parsed)
        self.assertIn("missing_packages", parsed)
        self.assertIn("recommendations", parsed)

        # 2. `python3 -m multiwriter tex-cache export` + `import`
        with tempfile.TemporaryDirectory(prefix="mw_cli_tc_") as tmp_dir:
            src = os.path.join(tmp_dir, "src_cache")
            os.makedirs(src, exist_ok=True)
            with open(os.path.join(src, "sample.sty"), "w", encoding="utf-8") as fh:
                fh.write("% sample\n")
            bundle = os.path.join(tmp_dir, "pack.tar.gz")
            target = os.path.join(tmp_dir, "dest_cache")

            p_exp = _run_mw_cli(["tex-cache", "export", "--source", src, "--out", bundle, "--json"])
            self.assertEqual(p_exp.returncode, 0, msg=p_exp.stderr)
            self.assertTrue(json.loads(p_exp.stdout)["ok"])

            p_imp = _run_mw_cli(["tex-cache", "import", "--bundle", bundle, "--target", target, "--json"])
            self.assertEqual(p_imp.returncode, 0, msg=p_imp.stderr)
            imp_data = json.loads(p_imp.stdout)
            self.assertTrue(imp_data["ok"])
            self.assertEqual(imp_data["extracted_count"], 1)


class TestOfflineDictationEngine(unittest.TestCase):
    """Tests OfflineDictationEngine availability, SHA-256, WAV validation, postprocessing, and fallback."""

    def test_availability_probe_and_local_model_discovery(self):
        with tempfile.TemporaryDirectory(prefix="mw_dict_models_") as tmp_dir:
            model_file = os.path.join(tmp_dir, "ggml-base.en.bin")
            with open(model_file, "wb") as fh:
                fh.write(b"GGML_FAKE_MODEL_HEADER")

            engine = OfflineDictationEngine(model_dir=tmp_dir)
            info = engine.check_availability()
            self.assertTrue(info["offline_only"])
            self.assertIn("whisper.cpp", info["engines"])
            self.assertIn("faster-whisper", info["engines"])
            self.assertEqual(info["engines"]["whisper.cpp"]["license"], "MIT")
            self.assertEqual(info["engines"]["faster-whisper"]["license"], "MIT")
            self.assertIn("arecord", info["recorders"])
            self.assertIn("rec", info["recorders"])
            self.assertIn("ffmpeg", info["recorders"])
            self.assertEqual(info["local_models"], [model_file])

    def test_verify_model_sha256(self):
        with tempfile.TemporaryDirectory(prefix="mw_dict_sha_") as tmp_dir:
            model_file = os.path.join(tmp_dir, "ggml-tiny.bin")
            payload = b"offline-whisper-weights-v1"
            with open(model_file, "wb") as fh:
                fh.write(payload)
            digest = hashlib.sha256(payload).hexdigest()

            self.assertTrue(OfflineDictationEngine.verify_model_sha256(model_file, digest))
            self.assertTrue(OfflineDictationEngine.verify_model_sha256(model_file, f"sha256:{digest.upper()}"))
            self.assertFalse(OfflineDictationEngine.verify_model_sha256(model_file, "0" * 64))
            self.assertFalse(OfflineDictationEngine.verify_model_sha256(model_file, "not-hex"))
            self.assertFalse(OfflineDictationEngine.verify_model_sha256(os.path.join(tmp_dir, "missing.bin"), digest))

    def test_wav_validation_and_graceful_missing_binary_fallback(self):
        with tempfile.TemporaryDirectory(prefix="mw_dict_wav_") as tmp_dir:
            bad_wav = os.path.join(tmp_dir, "not_a_wav.wav")
            with open(bad_wav, "wb") as fh:
                fh.write(b"NOT_RIFF_DATA_1234567890")

            good_wav = _write_valid_pcm_wav(os.path.join(tmp_dir, "sample.wav"))

            engine = OfflineDictationEngine(model_dir=tmp_dir)
            bad_res = engine.transcribe_wav(bad_wav)
            self.assertIsInstance(bad_res, DictationResult)
            self.assertFalse(bad_res.ok)
            self.assertIn("RIFF/WAVE", bad_res.error)

            # Force both local engines absent to verify clean headless/offline fallback
            with mock.patch.object(engine, "_resolve_whisper_cpp_binary", return_value=None), mock.patch.object(
                engine, "_has_faster_whisper", return_value=False
            ):
                fallback_res = engine.transcribe_wav(good_wav)
                self.assertFalse(fallback_res.ok)
                self.assertEqual(fallback_res.engine, "none")
                self.assertGreaterEqual(fallback_res.duration_ms, 0)
                self.assertIn("unavailable", fallback_res.error.lower())

    def test_postprocess_transcript_spoken_punctuation_commands(self):
        raw = (
            "[BLANK_AUDIO] the consensus ensemble achieved high recall comma "
            "outperforming every single caller period new paragraph "
            "did precision improve question mark yes colon precision rose cleanly period"
        )
        processed = OfflineDictationEngine.postprocess_transcript(raw)
        self.assertEqual(
            processed,
            "The consensus ensemble achieved high recall, outperforming every single caller.\n\n"
            "Did precision improve? Yes: precision rose cleanly.",
        )

    def test_transcribe_wav_mocked_whisper_cpp_safe_argv_and_sha256_gate(self):
        with tempfile.TemporaryDirectory(prefix="mw_dict_run_") as tmp_dir:
            wav_path = _write_valid_pcm_wav(os.path.join(tmp_dir, "input.wav"))
            model_path = os.path.join(tmp_dir, "ggml-base.en.bin")
            with open(model_path, "wb") as fh:
                fh.write(b"fake-ggml-binary")
            model_sha = hashlib.sha256(b"fake-ggml-binary").hexdigest()

            engine = OfflineDictationEngine(model_dir=tmp_dir)
            fake_proc = subprocess.CompletedProcess(
                args=["whisper-cli"],
                returncode=0,
                stdout="results confirm high specificity comma new paragraph conclusions colon verified period",
                stderr="",
            )

            with mock.patch.object(engine, "_resolve_whisper_cpp_binary", return_value="/usr/local/bin/whisper-cli"), mock.patch(
                "multi_writer.core.offline_dictation.subprocess.run", return_value=fake_proc
            ) as mock_run:
                res = engine.transcribe_wav(
                    wav_path,
                    model_path=model_path,
                    language="en",
                    expected_model_sha256=model_sha,
                )
                self.assertTrue(res.ok, msg=res.error)
                self.assertEqual(res.engine, "whisper.cpp")
                self.assertEqual(res.text, "Results confirm high specificity,\n\nConclusions: verified.")
                # Verify shell=False and list argv
                call_args, call_kwargs = mock_run.call_args
                self.assertIsInstance(call_args[0], list)
                self.assertFalse(call_kwargs.get("shell", True))

                # Wrong SHA-256 blocks invocation BEFORE subprocess.run is called
                mock_run.reset_mock()
                bad_sha_res = engine.transcribe_wav(
                    wav_path,
                    model_path=model_path,
                    expected_model_sha256="f" * 64,
                )
                self.assertFalse(bad_sha_res.ok)
                self.assertIn("SHA-256", bad_sha_res.error)
                mock_run.assert_not_called()


class TestOfflineGrammarEngine(unittest.TestCase):
    """Tests all 6 pure-MIT rule families, loopback-only LT guard, and apply_safe_fixes."""

    def setUp(self):
        self.engine = OfflineGrammarEngine()

    def test_rule1_phonetic_a_an_exceptions(self):
        # Valid forms must produce ZERO PHONETIC_ARTICLE flags
        valid_text = (
            "We waited an hour for an honest assessment of an heir with an honour. "
            "She earned an MBA, profiled an RNA transcript, detected an SNP in an exon, "
            "visited a university with a user on a unique platform for a European cohort "
            "during a one-time audit in a uniform pipeline."
        )
        valid_issues = [i for i in self.engine.check_text(valid_text, dialect="en_GB") if i.rule_id == "PHONETIC_ARTICLE"]
        self.assertEqual(valid_issues, [], msg=f"Unexpected false positives: {valid_issues}")

        # Erroneous forms must ALL be caught with exact suggestions
        invalid_text = (
            "We waited a hour for a honest assessment of a heir with a honour. "
            "She earned a MBA, profiled a RNA transcript, detected a SNP in a exon, "
            "visited an university with an user on an unique platform for an European cohort "
            "during an one-time audit in an uniform pipeline."
        )
        issues = [i for i in self.engine.check_text(invalid_text, dialect="en_GB") if i.rule_id == "PHONETIC_ARTICLE"]
        self.assertEqual(len(issues), 14, msg=f"Got {len(issues)} issues: {[i.message for i in issues]}")
        fixed = self.engine.apply_safe_fixes(invalid_text, issues)
        self.assertEqual(fixed, valid_text)

    def test_rule2_subject_verb_agreement(self):
        text = (
            "They was ready and we is confident. The results shows strong recall. "
            "The data demonstrates calibration while each of the samples were verified. "
            "A number of variants is rare, whereas the number of samples are fixed. "
            "He don't agree and she have evidence."
        )
        issues = [i for i in self.engine.check_text(text) if i.rule_id == "SUBJECT_VERB_AGREEMENT"]
        self.assertGreaterEqual(len(issues), 9, msg=[i.message for i in issues])
        fixed = self.engine.apply_safe_fixes(text, issues)
        self.assertIn("They were ready", fixed)
        self.assertIn("we are confident", fixed)
        self.assertIn("The results show strong recall", fixed)
        self.assertIn("data demonstrate calibration", fixed)
        self.assertIn("each of the samples was verified", fixed)
        self.assertIn("A number of variants are rare", fixed)
        self.assertIn("the number of samples is fixed", fixed)
        self.assertIn("He doesn't agree", fixed)
        self.assertIn("she has evidence", fixed)

    def test_rule3_contextual_homophones(self):
        text = (
            "The affect of depth can effect the outcome. "
            "Their is evidence that they're results improved. "
            "Its a strong result and it's performance rose. "
            "The principle investigator agreed in principal. "
            "We analysed the reverse compliment better then before. "
            "Steps insure that we do not loose sensitivity when noise is to high."
        )
        issues = [i for i in self.engine.check_text(text) if i.rule_id == "HOMOPHONE"]
        self.assertGreaterEqual(len(issues), 11, msg=[i.message for i in issues])
        fixed = self.engine.apply_safe_fixes(text, issues)
        self.assertIn("The effect of depth", fixed)
        self.assertIn("can affect the outcome", fixed)
        self.assertIn("There is evidence", fixed)
        self.assertIn("their results improved", fixed)
        self.assertIn("It's a strong result", fixed)
        self.assertIn("its performance rose", fixed)
        self.assertIn("principal investigator", fixed)
        self.assertIn("in principle", fixed)
        self.assertIn("reverse complement", fixed)
        self.assertIn("better than before", fixed)
        self.assertIn("ensure that", fixed)
        self.assertIn("not lose sensitivity", fixed)
        self.assertIn("is too high", fixed)

    def test_rule4_balanced_delimiters_and_quotes(self):
        bad = 'Open (paren and [bracket and {brace with "unmatched quote and \u201cunclosed curly'
        issues = self.engine.check_text(bad)
        rule_ids = {i.rule_id for i in issues}
        self.assertIn("UNBALANCED_DELIMITER", rule_ids)
        self.assertIn("UNBALANCED_QUOTE", rule_ids)
        delim_issues = [i for i in issues if i.rule_id in ("UNBALANCED_DELIMITER", "UNBALANCED_QUOTE")]
        self.assertEqual(len(delim_issues), 5)

        good = 'Balanced (paren), [bracket], {brace}, "straight", and \u201ccurly\u201d.'
        good_delim = [
            i for i in self.engine.check_text(good) if i.rule_id in ("UNBALANCED_DELIMITER", "UNBALANCED_QUOTE")
        ]
        self.assertEqual(good_delim, [])

    def test_rule5_british_vs_us_dialect_lock(self):
        us_prose = (
            "We analyze color and optimize center behavior using modeling for the catalog program."
        )
        gb_issues = [i for i in self.engine.check_text(us_prose, dialect="en_GB") if i.rule_id == "DIALECT_SPELLING"]
        self.assertEqual(len(gb_issues), 8, msg=[i.matched_text for i in gb_issues])
        gb_fixed = self.engine.apply_safe_fixes(us_prose, gb_issues)
        self.assertEqual(
            gb_fixed,
            "We analyse colour and optimise centre behaviour using modelling for the catalogue programme.",
        )

        # Reverse check under en_US lock
        us_issues = [i for i in self.engine.check_text(gb_fixed, dialect="en_US") if i.rule_id == "DIALECT_SPELLING"]
        self.assertEqual(len(us_issues), 8, msg=[i.matched_text for i in us_issues])
        self.assertEqual(self.engine.apply_safe_fixes(gb_fixed, us_issues), us_prose)

    def test_rule6_mechanics_repeated_spacing_double_negative(self):
        text = "The the results arrived,clearly!We don't have no doubt. Value is 0.95 (e.g., fig:plot) that that works."
        issues = self.engine.check_text(text)
        ids = {i.rule_id for i in issues}
        self.assertIn("REPEATED_WORD", ids)
        self.assertIn("MISSING_SPACE_AFTER_PUNCT", ids)
        self.assertIn("DOUBLE_NEGATIVE", ids)
        fixed = self.engine.apply_safe_fixes(text, issues)
        self.assertIn("The results arrived, clearly! We don't have any doubt.", fixed)
        # Ensure technical tokens were NOT corrupted
        self.assertIn("0.95", fixed)
        self.assertIn("e.g.,", fixed)
        self.assertIn("fig:plot", fixed)
        self.assertIn("that that", fixed)

    def test_rule7_loopback_only_languagetool_airgap_guard(self):
        # Remote hosts MUST be rejected immediately with ValueError
        for remote in (
            "https://example.com/v2/check",
            "https://api.languagetool.org/v2/check",
            "http://192.168.1.25:8081/v2/check",
            "http://10.0.0.5:8081/v2/check",
        ):
            with self.assertRaises(ValueError, msg=f"Remote LT URL should be blocked: {remote}"):
                self.engine.check_text("A hour passed.", allow_local_lt=True, lt_url=remote)

        # Unreachable loopback URL must fail soft and still return pure-MIT issues
        issues = self.engine.check_text(
            "We waited a hour for color calibration.",
            dialect="en_GB",
            allow_local_lt=True,
            lt_url="http://127.0.0.1:59997/v2/check",
        )
        ids = {i.rule_id for i in issues}
        self.assertIn("PHONETIC_ARTICLE", ids)
        self.assertIn("DIALECT_SPELLING", ids)


class TestDataStudioLOFLOTCaptions(unittest.TestCase):
    """Tests LOF/LOT Short Heading + Full Detailed Caption across plotter, table exporter, and DataViewerWidget."""

    def test_publication_plotter_config_and_caption_markup(self):
        # Backwards-compatible defaults on PublicationPlotConfig
        cfg = PublicationPlotConfig(chart_type="bar", x_col="Caller", y_col="F1")
        self.assertEqual(cfg.short_caption, "")
        self.assertEqual(cfg.caption, "")

        # Explicit short + full captions across LaTeX, Markdown, and Word TC XML
        tex = format_figure_caption_markup(
            short_caption="Ensemble CNV F1 Comparison",
            full_caption="Per-caller F1 score across autosomal DDD-UK benchmarks (P = 5,927; 95% CI).",
            label="fig:cnv_f1",
            image_path="figures/cnv_f1.pdf",
            fmt="latex",
        )
        self.assertIn(r"\begin{figure}[htbp]", tex)
        self.assertIn(
            r"\caption[Ensemble CNV F1 Comparison]{Per-caller F1 score across autosomal DDD-UK benchmarks (P = 5,927; 95\% CI).}",
            tex,
        )
        self.assertIn(r"\label{fig:cnv_f1}", tex)
        self.assertIn(r"\end{figure}", tex)

        # Auto-derive clean first-sentence short heading when short_caption is blank
        auto_tex = format_figure_caption_markup(
            short_caption="",
            full_caption="Precision-recall calibration curve. Shaded ribbons indicate 95% bootstrap intervals.",
            label="fig:pr_cal",
            image_path="figures/pr_cal.pdf",
            fmt="latex",
        )
        self.assertIn(r"\caption[Precision-recall calibration curve]{Precision-recall calibration curve.", auto_tex)
        self.assertEqual(
            derive_short_caption("First sentence summary. Second detailed methodological sentence."),
            "First sentence summary",
        )

        # Markdown LOF marker + image + full caption
        md = format_figure_caption_markup(
            short_caption="Ensemble CNV F1 Comparison",
            full_caption="Per-caller F1 score across DDD-UK.",
            label="fig:cnv_f1",
            image_path="figures/cnv_f1.png",
            fmt="markdown",
        )
        self.assertEqual(
            md,
            "<!-- lof: Ensemble CNV F1 Comparison -->\n"
            "![Ensemble CNV F1 Comparison](figures/cnv_f1.png)\n"
            "*Figure: Per-caller F1 score across DDD-UK.*",
        )

        # Word docx_tc metadata & valid OOXML TC field
        docx_meta = format_figure_caption_markup(
            short_caption="Ensemble CNV F1 Comparison",
            full_caption="Per-caller F1 score across DDD-UK.",
            label="fig:cnv_f1",
            image_path="figures/cnv_f1.png",
            fmt="docx_tc",
        )
        self.assertIsInstance(docx_meta, dict)
        self.assertEqual(docx_meta["tc_instruction"], 'TC "Ensemble CNV F1 Comparison" \\f F \\l "1"')
        para_root = ET.fromstring(docx_meta["caption_paragraph_xml"])
        xml_str = ET.tostring(para_root, encoding="unicode")
        self.assertIn("vanish", xml_str)
        self.assertIn('TC "Ensemble CNV F1 Comparison" \\f F \\l "1"', xml_str)
        self.assertIn("Per-caller F1 score across DDD-UK.", xml_str)

    def test_table_exporter_short_and_full_captions_latex_markdown_docx(self):
        ds = _sample_benchmark_dataset()
        spec = TableFormatSpec(
            short_caption="Autosomal CNV Caller Benchmark",
            caption="Autosomal CNV caller recall, precision, and F1 on DDD-UK (P = 5,927 truth CNVs).",
            label="tab:cnv_bench",
            bold_best_cols={"F1": "max"},
        )
        self.assertEqual(spec.short_caption, "Autosomal CNV Caller Benchmark")
        self.assertIn("DDD-UK", spec.caption)

        # 1. LaTeX export_latex -> \caption[Short]{Full}
        tex = TableExporter.export_latex(ds, spec=spec)
        self.assertIn(
            r"\caption[Autosomal CNV Caller Benchmark]{Autosomal CNV caller recall, precision, and F1 on DDD-UK (P = 5,927 truth CNVs).}",
            tex,
        )
        self.assertIn(r"\label{tab:cnv_bench}", tex)

        # 2. Markdown export_markdown -> <!-- lot: Short --> + full caption + pipe table
        md = TableExporter.export_markdown(ds, spec=spec)
        self.assertIn("<!-- lot: Autosomal CNV Caller Benchmark -->", md)
        self.assertIn("*Table: Autosomal CNV caller recall, precision, and F1 on DDD-UK (P = 5,927 truth CNVs).*", md)
        self.assertIn("| Caller | Recall | Precision | F1 |", md)

        # 3. DOCX export_docx -> hidden Word TC "Short" \f T \l "1" + visible full caption
        docx_bytes = TableExporter.export_docx(ds, output_path=None, spec=spec)
        self.assertIsInstance(docx_bytes, bytes)
        with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
            doc_xml = zf.read("word/document.xml").decode("utf-8")
            settings_xml = zf.read("word/settings.xml").decode("utf-8")
        self.assertIn("w:vanish", doc_xml)
        self.assertIn('TC "Autosomal CNV Caller Benchmark" \\f T \\l "1"', doc_xml)
        self.assertIn("Autosomal CNV caller recall, precision, and F1 on DDD-UK", doc_xml)
        self.assertIn("w:updateFields", settings_xml)

    def test_data_viewer_widget_lof_lot_ui_controls_headless_and_qt(self):
        ensure_qapplication()
        self.assertIs(DataViewerWidget, DataStudioWidget)
        widget = DataViewerWidget()
        try:
            ds = _sample_benchmark_dataset()
            widget.load_dataset(ds)

            # Verify all 4 dedicated caption controls exist
            for attr in (
                "txt_fig_short_caption",
                "txt_fig_full_caption",
                "txt_table_short_caption",
                "txt_table_full_caption",
            ):
                self.assertTrue(hasattr(widget, attr), f"Missing DataViewerWidget caption input: {attr}")

            # Wire Table LOT Short Heading + Full Caption into export, copy-markup, and insert signals
            widget.txt_table_short_caption.setText("Cohort Benchmark Metrics")
            widget.txt_table_full_caption.setText("Detailed cohort benchmark metrics across all three callers.")

            emitted_tex = []
            emitted_md = []
            widget.insert_latex_requested.connect(lambda s: emitted_tex.append(s))
            widget.insert_markdown_requested.connect(lambda s: emitted_md.append(s))

            widget._on_insert_as_latex()
            widget._on_insert_as_markdown()
            self.assertEqual(len(emitted_tex), 1)
            self.assertIn(
                r"\caption[Cohort Benchmark Metrics]{Detailed cohort benchmark metrics across all three callers.}",
                emitted_tex[0],
            )
            self.assertEqual(len(emitted_md), 1)
            self.assertIn("<!-- lot: Cohort Benchmark Metrics -->", emitted_md[0])

            copied_tbl = widget.copy_table_markup("latex")
            self.assertIn(r"\caption[Cohort Benchmark Metrics]", copied_tbl)

            docx_bytes = widget.get_table_export_markup("docx")
            self.assertIsInstance(docx_bytes, bytes)
            with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
                doc_xml = zf.read("word/document.xml").decode("utf-8")
            self.assertIn('TC "Cohort Benchmark Metrics" \\f T \\l "1"', doc_xml)

            # Wire Figure LOF Short Heading + Full Caption into PublicationPlotConfig, copy-markup, and insert
            widget.txt_fig_short_caption.setText("Recall vs Precision Bar Chart")
            widget.txt_fig_full_caption.setText("Per-caller recall and precision comparison across autosomal truth targets.")
            cfg = widget._build_active_plot_config()
            self.assertEqual(cfg.short_caption, "Recall vs Precision Bar Chart")
            self.assertEqual(cfg.caption, "Per-caller recall and precision comparison across autosomal truth targets.")

            fig_tex = widget.copy_figure_markup("latex")
            self.assertIn(
                r"\caption[Recall vs Precision Bar Chart]{Per-caller recall and precision comparison across autosomal truth targets.}",
                fig_tex,
            )
            fig_md = widget.get_figure_caption_markup("markdown")
            self.assertIn("<!-- lof: Recall vs Precision Bar Chart -->", fig_md)
            fig_docx = widget.get_figure_caption_markup("docx_tc")
            self.assertEqual(fig_docx["tc_instruction"], 'TC "Recall vs Precision Bar Chart" \\f F \\l "1"')

            # Workspace state persistence round-trip preserves all 4 caption inputs
            state = widget.get_workspace_state()
            self.assertEqual(state["table_short_caption"], "Cohort Benchmark Metrics")
            self.assertEqual(state["table_full_caption"], "Detailed cohort benchmark metrics across all three callers.")
            self.assertEqual(state["plot_config"]["short_caption"], "Recall vs Precision Bar Chart")
            self.assertEqual(
                state["plot_config"]["caption"],
                "Per-caller recall and precision comparison across autosomal truth targets.",
            )

            w2 = DataViewerWidget()
            try:
                self.assertTrue(w2.restore_workspace_state(state))
                self.assertEqual(w2.txt_table_short_caption.text(), "Cohort Benchmark Metrics")
                self.assertEqual(w2.txt_table_full_caption.text(), "Detailed cohort benchmark metrics across all three callers.")
                self.assertEqual(w2.txt_fig_short_caption.text(), "Recall vs Precision Bar Chart")
                self.assertEqual(
                    w2.txt_fig_full_caption.text(),
                    "Per-caller recall and precision comparison across autosomal truth targets.",
                )
            finally:
                cleanup_widget(w2)

            # Verify 3-theme styling applies cleanly to all 4 new caption inputs
            for mode in ("light", "dark", "sepia"):
                tokens = get_theme_tokens(dark=(mode == "dark"), mode=mode)
                widget.apply_theme(dark=(mode == "dark"), mode=mode)
                for attr in (
                    "txt_fig_short_caption",
                    "txt_fig_full_caption",
                    "txt_table_short_caption",
                    "txt_table_full_caption",
                ):
                    self.assertIn(tokens["input_bg"], getattr(widget, attr).styleSheet())
        finally:
            cleanup_widget(widget)


class TestWaveKAstHygiene(unittest.TestCase):
    """Enforces zero silent `except ...: pass`, zero `eval`/`exec`, and zero direct `PyQt6` across owned files."""

    OWNED_FILES = (
        "multiwriter/tex_cache_manager.py",
        "multiwriter/cli.py",
        "multi_writer/core/offline_dictation.py",
        "multi_writer/analysis/grammar_engine.py",
        "multi_writer/data_studio/publication_plotter.py",
        "multi_writer/data_studio/table_exporter.py",
        "multi_writer/data_studio/data_viewer_widget.py",
        "tests/test_waveK_tex_dictation_grammar.py",
    )

    def test_zero_silent_except_pass_eval_exec_or_pyqt6(self):
        for rel in self.OWNED_FILES:
            src = (pathlib.Path(REPO_ROOT) / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            silent = [
                n.lineno
                for n in ast.walk(tree)
                if isinstance(n, ast.ExceptHandler)
                and len(n.body) == 1
                and isinstance(n.body[0], ast.Pass)
            ]
            self.assertEqual(silent, [], f"Silent except: pass found in {rel} at lines {silent}")
            if not rel.startswith("tests/"):
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                        self.assertNotIn(
                            node.func.id,
                            ("eval", "exec"),
                            f"Forbidden {node.func.id}() in {rel}:{node.lineno}",
                        )
                    if isinstance(node, ast.Import):
                        for al in node.names:
                            self.assertFalse(
                                al.name == "PyQt6" or al.name.startswith("PyQt6."),
                                f"Direct PyQt6 import in {rel}:{node.lineno}",
                            )
                    if isinstance(node, ast.ImportFrom):
                        mod = node.module or ""
                        self.assertFalse(
                            mod == "PyQt6" or mod.startswith("PyQt6."),
                            f"Direct PyQt6 import in {rel}:{node.lineno}",
                        )


if __name__ == "__main__":
    unittest.main()
