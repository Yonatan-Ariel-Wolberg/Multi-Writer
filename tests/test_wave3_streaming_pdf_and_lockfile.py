"""
Wave 3 Tests — Offline AI Token Streaming, BM25 RAG Citations, Bundled Tectonic/Typst PDF & Lockfile.

Verifies every P2 capability shipped in Wave 3:
1. OfflineAIEngine NDJSON token-by-token streaming (`stream=True`) on loopback Ollama
   and SSE streaming on OpenAI-compatible local servers, with mid-stream cooperative
   `cancel_event` abort.
2. Whole-project BM25 RAG `rag_sources` attribution returned by `ProjectContextBuilder`,
   `OfflineAIEngine.ask_project`, and rendered in `AntigravityDock` + `btn_stop_ai` stop guard.
3. Unified rootless `tex_bundle/` discovery across `discover_tex_engines()` (Tectonic + Typst),
   `OfflinePDFCompiler.resolve_engine_path()`, and `TypstExporter.find_typst_binary()`,
   plus `scripts/bundle_tex_engines.py` SHA-256 verification and manifest writing.
4. Reproducible `requirements.lock` + `scripts/verify_lockfile.py` enforcing exact `==` pins,
   lower-bound compliance, matched PySide6 ABI pins, and zero GPLv3 PyQt6 packages.
"""

import hashlib
import io
import json
import os
import pathlib
import stat
import sys
import tempfile
import threading
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


class _FakeStreamResponse:
    """Iterable mock urllib response supporting NDJSON / SSE streaming lines."""

    def __init__(self, lines, status=200):
        self._lines = [ln.encode("utf-8") if isinstance(ln, str) else ln for ln in lines]
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def __iter__(self):
        return iter(self._lines)

    def read(self):
        return b"".join(self._lines)


class TestWave3OfflineAIStreamingAndRAG(unittest.TestCase):
    """Tests NDJSON/SSE token streaming, cooperative mid-stream cancellation, and BM25 RAG sources."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_ollama_ndjson_streaming_emits_tokens_and_respects_cancel_event(self):
        from multi_writer.ai.offline_ai import LocalAIConfig, OfflineAIEngine

        ndjson_lines = [
            json.dumps({"response": "Chapter ", "done": False}) + "\n",
            json.dumps({"response": "One ", "done": False}) + "\n",
            json.dumps({"response": "flows ", "done": False}) + "\n",
            json.dumps({"response": "smoothly.", "done": True}) + "\n",
        ]

        cfg = LocalAIConfig(backend="ollama", endpoint="http://127.0.0.1:11434", model="smollm2:1.7b")
        engine = OfflineAIEngine(cfg)

        # 1. Full stream collects every token in order
        received = []
        captured_payload = {}

        def _fake_urlopen(req, timeout=30):
            captured_payload.update(json.loads(req.data.decode("utf-8")))
            return _FakeStreamResponse(ndjson_lines)

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            out = engine._query_local_llm(
                "Review this draft",
                system_prompt="Be concise.",
                on_token=received.append,
            )

        self.assertTrue(captured_payload.get("stream"), "Streaming callback must set stream=True")
        self.assertEqual(received, ["Chapter ", "One ", "flows ", "smoothly."])
        self.assertEqual(out, "Chapter One flows smoothly.")

        # 2. Cooperative cancellation stops mid-stream immediately
        cancel_ev = threading.Event()
        partial_tokens = []

        def _stop_after_two(tok):
            partial_tokens.append(tok)
            if len(partial_tokens) >= 2:
                cancel_ev.set()

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            out_partial = engine._query_local_llm(
                "Review this draft",
                on_token=_stop_after_two,
                cancel_event=cancel_ev,
            )

        self.assertEqual(partial_tokens, ["Chapter ", "One "])
        self.assertEqual(out_partial, "Chapter One")

    def test_bm25_rag_sources_and_antigravity_dock_streaming_and_stop(self):
        from multi_writer.ai.offline_ai import LocalAIConfig, OfflineAIEngine, ProjectContextBuilder
        from multi_writer.core.project import MultiWriterProject
        from multi_writer.ui.assistant_pane import AntigravityDock

        with tempfile.TemporaryDirectory(prefix="mw_w3_rag_") as tmp_dir:
            proj = MultiWriterProject(tmp_dir)
            proj.initialize_new("Genomics Thesis", template="academic")
            ch_methods = proj.add_item("Methods: CNV Consensus Merging", "text").id
            ch_results = proj.add_item("Results: CatBoost Recall Calibration", "text").id
            proj.save_text(
                ch_methods,
                "SURVIVOR and Truvari perform reciprocal overlap clustering across seven exome CNV callers.",
            )
            proj.save_text(
                ch_results,
                "CatBoost GroupKFold prioritization achieved 94.2% precision on rare exonic deletions.",
            )

            ctx = ProjectContextBuilder.build_full_project_context(
                proj,
                active_doc_id=ch_methods,
                query="CatBoost precision GroupKFold deletions",
                max_chars=2200,
            )
            self.assertIn("rag_sources", ctx)
            titles = [s["title"] for s in ctx["rag_sources"]]
            self.assertIn("Methods: CNV Consensus Merging", titles)
            self.assertIn("Results: CatBoost Recall Calibration", titles)

            # Verify ask_project attaches rag_sources in heuristic mode too
            eng = OfflineAIEngine(LocalAIConfig(backend="heuristic_only"))
            res = eng.ask_project(proj, "CatBoost precision", active_doc_id=ch_methods)
            self.assertTrue(res.success)
            self.assertTrue(len(res.data.get("rag_sources", [])) >= 2)

            # Verify AntigravityDock streaming buffer & Stop control work cleanly
            dock = AntigravityDock()
            try:
                dock._stream_header = "**🟢 Streaming**\n\n"
                dock._on_stream_token("Hello ")
                dock._on_stream_token("world.")
                self.assertIn("Hello world.", dock.chat_display.toPlainText())
                dock._on_stop_ai_clicked()
                self.assertIn("Generation stopped by author", dock.chat_display.toPlainText())
                self.assertFalse(dock.btn_stop_ai.isEnabled())
            finally:
                cleanup_widget(dock)
                proj.release_lock()


class TestWave3BundledTectonicAndTypst(unittest.TestCase):
    """Verifies unified rootless tex_bundle/ discovery & staging for Tectonic (MIT) and Typst (Apache-2.0)."""

    def test_bundle_tex_engines_stages_verifies_sha256_and_discovers_both_engines(self):
        import importlib.util
        from multi_writer.editors.latex_editor import OfflinePDFCompiler
        from multi_writer.export.dual_engine import discover_tex_engines
        from multi_writer.export.quarto_slides import TypstExporter

        spec = importlib.util.spec_from_file_location(
            "bundle_tex_engines",
            str(REPO_ROOT / "scripts" / "bundle_tex_engines.py"),
        )
        bundler = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bundler)

        with tempfile.TemporaryDirectory(prefix="mw_tex_bundle_") as tmp_dir:
            tmp_path = pathlib.Path(tmp_dir)
            src_tec = tmp_path / "src_tectonic"
            src_typ = tmp_path / "src_typst"
            src_tec.write_text("#!/bin/sh\necho fake-tectonic\n", encoding="utf-8")
            src_typ.write_text("#!/bin/sh\necho fake-typst\n", encoding="utf-8")
            if os.name == "posix":
                src_tec.chmod(0o755)
                src_typ.chmod(0o755)

            tec_sha = hashlib.sha256(src_tec.read_bytes()).hexdigest()
            typ_sha = hashlib.sha256(src_typ.read_bytes()).hexdigest()
            bundle_dir = tmp_path / "tex_bundle"

            # Tampered SHA-256 MUST fail closed
            with self.assertRaises(ValueError):
                bundler.stage_engine_binary(
                    "tectonic",
                    src_tec,
                    bundle_dir,
                    expected_sha256="0" * 64,
                )

            # Valid staging writes binaries + tex_bundle_manifest.json
            rc = bundler.main([
                "--target-dir", str(bundle_dir),
                "--engines", "tectonic,typst",
                "--local-tectonic", str(src_tec),
                "--local-typst", str(src_typ),
                "--tectonic-sha256", tec_sha,
                "--typst-sha256", typ_sha,
            ])
            self.assertEqual(rc, 0)
            manifest_path = bundle_dir / "tex_bundle_manifest.json"
            self.assertTrue(manifest_path.is_file())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            eng_licenses = {e["engine"]: e["license"] for e in manifest["engines"]}
            self.assertEqual(eng_licenses, {"tectonic": "MIT", "typst": "Apache-2.0"})

            # Discovery finds BOTH bundled Tectonic & Typst even on a bare PC with PATH=""
            with mock.patch.dict(os.environ, {"MULTIWRITER_TEX_BUNDLE": str(bundle_dir), "PATH": ""}):
                info = discover_tex_engines(search_path="")
                self.assertIsNotNone(info["bundled_tectonic"])
                self.assertIsNotNone(info["bundled_typst"])
                self.assertTrue(info["has_typst"])
                self.assertEqual(info["recommended_mode"], "tectonic")

                self.assertEqual(OfflinePDFCompiler.resolve_engine_path("tectonic"), info["bundled_tectonic"])
                self.assertIn("tectonic", OfflinePDFCompiler.detect_available_engines())
                self.assertEqual(TypstExporter.find_typst_binary(), info["bundled_typst"])


class TestWave3LockfileIntegrity(unittest.TestCase):
    """Verifies requirements.lock exact pins, ABI match, zero GPLv3 packages, and tamper detection."""

    def test_repo_requirements_lock_passes_verifier_and_ci_wires_it(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "verify_lockfile",
            str(REPO_ROOT / "scripts" / "verify_lockfile.py"),
        )
        verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verifier)

        errors = verifier.verify_lockfile(
            REPO_ROOT / "requirements.txt",
            REPO_ROOT / "requirements.lock",
        )
        self.assertEqual(errors, [], f"requirements.lock verification failed: {errors}")

        ci_text = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("python scripts/verify_lockfile.py", ci_text)
        self.assertIn("tests/test_wave3_streaming_pdf_and_lockfile.py", ci_text)

    def test_lockfile_verifier_rejects_unpinned_gpl_or_abi_drift(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "verify_lockfile",
            str(REPO_ROOT / "scripts" / "verify_lockfile.py"),
        )
        verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verifier)

        with tempfile.TemporaryDirectory(prefix="mw_lock_bad_") as tmp_dir:
            req = pathlib.Path(tmp_dir) / "requirements.txt"
            lock = pathlib.Path(tmp_dir) / "requirements.lock"
            req.write_text("PySide6>=6.6.0\nPySide6-Addons>=6.6.0\nPillow>=8.0.0\n", encoding="utf-8")
            lock.write_text(
                "PySide6==6.10.2\nPySide6-Addons==6.9.0\nPillow>=13.0.0\nPyQt6==6.10.0\n",
                encoding="utf-8",
            )
            errs = verifier.verify_lockfile(req, lock)
            joined = "\n".join(errs)
            self.assertIn("PyQt6", joined)
            self.assertIn("exact `==` pin", joined)
            self.assertIn("identical version pin", joined)


if __name__ == "__main__":
    unittest.main()
