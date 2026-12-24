"""
Comprehensive Unit & Integration Test Suite for Air-Gapped Thermal-Safe Local Ollama AI,
Trusted Model Provenance, Whole-Project Cross-Module Context Builder, and AntigravityDock UX.

Designed to run 100% cleanly both headless (without PyQt6) AND under real/simulated PyQt6
with QT_QPA_PLATFORM=offscreen (retained singleton _QT_APP).
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

from multi_writer.ai.offline_ai import (
    AIRGAP_DISCARD_PROXY,
    AIRGAP_NO_PROXY,
    DEFAULT_OFFLINE_MODEL,
    DEFAULT_OLLAMA_ENDPOINT,
    SAFE_OFFLINE_MODELS,
    AIAnalysisResult,
    LocalAIConfig,
    ManagedOllamaRuntime,
    OfflineAIEngine,
    ProjectContextBuilder,
    _lower_posix_priority,
    build_full_project_context,
)
from multi_writer.core.project import MultiWriterProject
from multi_writer.core.security import SecurityError
from multi_writer.data_studio.asset_shelf import ShelfAsset, ShelfAssetManager
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.plottr.timeline import PlotTimelineData, SceneCard
from multi_writer.references.manager import ReferenceItem, ReferenceManager


_QT_APP = None


def _ensure_qt_app():
    """Initialize and retain a singleton offscreen QApplication when PySide6 or PyQt6 is installed."""
    global _QT_APP
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        try:
            from PyQt6.QtWidgets import QApplication
        except ImportError:
            return None
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _QT_APP = app
    return app


def _make_mock_http_response(payload_dict, status=200):
    """Creates a context-manager HTTP response stub compatible with urllib.request.urlopen."""
    raw_bytes = json.dumps(payload_dict).encode("utf-8")

    class _FakeResponse:
        def __init__(self):
            self.status = status
            self._buf = io.BytesIO(raw_bytes)

        def read(self):
            return self._buf.read()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    return _FakeResponse()


class TestTrustedModelCatalogAndLocalAIConfig(unittest.TestCase):
    """Verifies trusted US/European model catalog, defaults, and thermal/RAM option clamping."""

    def test_trusted_model_catalog_and_zero_untrusted_models(self):
        self.assertEqual(DEFAULT_OFFLINE_MODEL, "smollm2:1.7b")
        names = [m["name"] for m in SAFE_OFFLINE_MODELS]
        self.assertEqual(names, ["smollm2:1.7b", "smollm2:360m", "granite3.1-dense:2b"])

        forbidden_tokens = ("qwen", "deepseek", "baichuan", "chatglm", "yi:")
        for entry in SAFE_OFFLINE_MODELS:
            for req_key in ("name", "label", "origin", "disk_mb", "ram_mb", "license", "commercial_safe"):
                self.assertIn(req_key, entry)
            self.assertEqual(entry["license"], "Apache-2.0")
            self.assertTrue(entry["commercial_safe"])
            joined = f"{entry['name']} {entry['label']} {entry['origin']}".lower()
            for bad in forbidden_tokens:
                self.assertNotIn(bad, joined)

        # Verify source code of offline_ai.py contains zero untrusted model families
        offline_ai_path = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..", "multi_writer", "ai", "offline_ai.py")
        )
        with open(offline_ai_path, "r", encoding="utf-8") as fh:
            src_lower = fh.read().lower()
        for bad in forbidden_tokens:
            self.assertNotIn(bad, src_lower)

    def test_local_ai_config_defaults_and_clamping(self):
        cfg = LocalAIConfig()
        self.assertEqual(cfg.backend, "ollama")
        self.assertEqual(cfg.endpoint, "http://127.0.0.1:11434")
        self.assertEqual(cfg.model, "smollm2:1.7b")
        self.assertAlmostEqual(cfg.temperature, 0.3)
        self.assertAlmostEqual(cfg.timeout_seconds, 180.0)
        self.assertFalse(cfg.allow_remote)
        self.assertEqual(cfg.max_chunk_chars, 2500)
        self.assertEqual(cfg.chunk_overlap_chars, 200)
        self.assertEqual(cfg.max_chunks, 20)
        self.assertEqual(cfg.max_threads, 2)
        self.assertEqual(cfg.num_ctx, 2048)
        self.assertEqual(cfg.num_predict, 512)
        self.assertTrue(cfg.cpu_eco_mode)
        self.assertEqual(cfg.keep_alive, "2m")

        opts = cfg.build_safe_ollama_options()
        self.assertEqual(
            opts,
            {
                "temperature": 0.3,
                "num_thread": 2,
                "num_ctx": 2048,
                "num_predict": 512,
                "num_gpu": 0,
            },
        )

        # Extreme low clamping
        low = LocalAIConfig(
            max_threads=0,
            num_ctx=100,
            num_predict=5,
            temperature=-1.0,
            cpu_eco_mode=True,
        )
        self.assertEqual(low.effective_num_threads(), 1)
        self.assertEqual(low.effective_num_ctx(), 512)
        self.assertEqual(low.effective_num_predict(), 64)
        self.assertEqual(low.effective_temperature(), 0.0)
        self.assertEqual(low.build_safe_ollama_options()["num_gpu"], 0)

        # Extreme high clamping & GPU opt-in
        high = LocalAIConfig(
            max_threads=99,
            num_ctx=65536,
            num_predict=99999,
            temperature=5.0,
            cpu_eco_mode=False,
        )
        self.assertEqual(high.effective_num_threads(), 4)
        self.assertEqual(high.effective_num_ctx(), 4096)
        self.assertEqual(high.effective_num_predict(), 2048)
        self.assertEqual(high.effective_temperature(), 2.0)
        self.assertEqual(high.build_safe_ollama_options()["num_gpu"], -1)


class TestManagedOllamaRuntimeAirGapAndLifecycle(unittest.TestCase):
    """Tests air-gapped env vars, rootless bundle discovery, low priority, unload, and pull."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="mw_ollama_test_")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_build_airgapped_serve_env_and_loopback_guard(self):
        models_dir = os.path.join(self.temp_dir.name, "models")
        env = ManagedOllamaRuntime.build_airgapped_serve_env(models_dir)

        self.assertEqual(env["OLLAMA_HOST"], "127.0.0.1:11434")
        self.assertEqual(env["OLLAMA_MODELS"], models_dir)
        self.assertEqual(env["OLLAMA_NUM_PARALLEL"], "1")
        self.assertEqual(env["OLLAMA_MAX_LOADED_MODELS"], "1")
        self.assertEqual(env["OLLAMA_KEEP_ALIVE"], "2m")
        self.assertEqual(env["OLLAMA_FLASH_ATTENTION"], "1")
        self.assertEqual(env["OLLAMA_NOHISTORY"], "1")
        self.assertEqual(env["OLLAMA_NUM_THREAD"], "2")
        self.assertEqual(env["OMP_NUM_THREADS"], "2")
        self.assertEqual(env["GGML_NUM_THREADS"], "2")
        self.assertEqual(env["OPENBLAS_NUM_THREADS"], "2")
        self.assertEqual(env["MKL_NUM_THREADS"], "2")
        self.assertEqual(env["DO_NOT_TRACK"], "1")

        # Custom max_threads override must propagate cleanly to all CPU thread caps
        env4 = ManagedOllamaRuntime.build_airgapped_serve_env(models_dir, max_threads=4)
        for tvar in (
            "OLLAMA_NUM_THREAD",
            "OMP_NUM_THREADS",
            "GGML_NUM_THREADS",
            "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS",
        ):
            self.assertEqual(env4[tvar], "4")
        self.assertEqual(env["OLLAMA_ORIGINS"], "http://127.0.0.1,http://localhost")
        self.assertEqual(env["HTTP_PROXY"], AIRGAP_DISCARD_PROXY)
        self.assertEqual(env["HTTPS_PROXY"], AIRGAP_DISCARD_PROXY)
        self.assertEqual(env["ALL_PROXY"], AIRGAP_DISCARD_PROXY)
        self.assertEqual(env["NO_PROXY"], AIRGAP_NO_PROXY)
        self.assertEqual(env["http_proxy"], AIRGAP_DISCARD_PROXY)
        self.assertEqual(env["https_proxy"], AIRGAP_DISCARD_PROXY)
        self.assertEqual(env["no_proxy"], AIRGAP_NO_PROXY)

        # Non-loopback host binding must be blocked
        with self.assertRaises(SecurityError):
            ManagedOllamaRuntime.build_airgapped_serve_env(models_dir, host="0.0.0.0:11434")
        with self.assertRaises(SecurityError):
            ManagedOllamaRuntime.build_airgapped_serve_env(models_dir, host="8.8.8.8:11434")

    def test_bundled_binary_and_model_auto_discovery_isolated(self):
        app_root = self.temp_dir.name
        bin_name = "ollama.exe" if (sys.platform == "win32" or os.name == "nt") else "ollama"
        bin_dir = os.path.join(app_root, "ollama_bundle", "bin")
        os.makedirs(bin_dir, exist_ok=True)
        fake_bin = os.path.join(bin_dir, bin_name)
        with open(fake_bin, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n")

        manifest_path = os.path.join(
            app_root,
            "ollama_bundle",
            "models",
            "manifests",
            "registry.ollama.ai",
            "library",
            "smollm2",
            "1.7b",
        )
        os.makedirs(os.path.dirname(manifest_path), exist_ok=True)
        with open(manifest_path, "w", encoding="utf-8") as fh:
            json.dump({"schemaVersion": 2}, fh)

        found_bin = ManagedOllamaRuntime.find_ollama_binary(app_root=app_root)
        self.assertEqual(found_bin, fake_bin)

        found_models = ManagedOllamaRuntime.find_models_dir(app_root=app_root)
        self.assertEqual(found_models, os.path.join(app_root, "ollama_bundle", "models"))

        self.assertTrue(ManagedOllamaRuntime.has_bundled_model("smollm2:1.7b", app_root=app_root))
        self.assertFalse(ManagedOllamaRuntime.has_bundled_model("granite3.1-dense:2b", app_root=app_root))
        self.assertFalse(ManagedOllamaRuntime.has_bundled_model("../../etc/passwd", app_root=app_root))

        # Empty app_root falls back to user-space models dir
        empty_root = os.path.join(app_root, "empty_app")
        os.makedirs(empty_root, exist_ok=True)
        self.assertEqual(
            ManagedOllamaRuntime.find_models_dir(app_root=empty_root),
            ManagedOllamaRuntime.get_user_models_dir(),
        )

        # Frozen find_app_root resolves executable directory
        with mock.patch.object(sys, "frozen", True, create=True), \
             mock.patch.object(sys, "executable", os.path.join(app_root, "Multi-Writer")):
            self.assertEqual(ManagedOllamaRuntime.find_app_root(), os.path.abspath(app_root))

    def test_low_priority_kwargs_posix_and_windows(self):
        with mock.patch("multi_writer.ai.offline_ai.os.nice", create=True) as mock_nice:
            _lower_posix_priority()
            mock_nice.assert_called_once_with(10)

        with mock.patch.object(sys, "platform", "win32"):
            kwargs = ManagedOllamaRuntime._build_low_priority_popen_kwargs()
            self.assertIn("creationflags", kwargs)
            expected_mask = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000) | getattr(
                subprocess, "CREATE_NO_WINDOW", 0x08000000
            )
            self.assertEqual(kwargs["creationflags"], expected_mask)

        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(os, "name", "posix"):
            kwargs_posix = ManagedOllamaRuntime._build_low_priority_popen_kwargs()
            self.assertIs(kwargs_posix.get("preexec_fn"), _lower_posix_priority)

    def test_start_and_stop_managed_daemon_lifecycle_and_external_protection(self):
        # 1. External daemon already running -> connects without spawning and NEVER kills it
        rt_ext = ManagedOllamaRuntime(endpoint=DEFAULT_OLLAMA_ENDPOINT, app_root=self.temp_dir.name)
        with mock.patch.object(rt_ext, "is_daemon_running", return_value=True), \
             mock.patch("subprocess.Popen") as mock_popen, \
             mock.patch.object(rt_ext, "unload_model", return_value=True):
            ok, msg = rt_ext.start_managed_daemon(wait_seconds=1.0)
            self.assertTrue(ok)
            self.assertIn("Connected to local Ollama", msg)
            mock_popen.assert_not_called()
            self.assertFalse(rt_ext.stop_managed_daemon())

        # 2. Managed launch -> spawns with air-gapped env, registers atexit, stops ONLY owned child
        bin_name = "ollama.exe" if (sys.platform == "win32" or os.name == "nt") else "ollama"
        fake_bin = os.path.join(self.temp_dir.name, "ollama_bundle", "bin", bin_name)
        os.makedirs(os.path.dirname(fake_bin), exist_ok=True)
        with open(fake_bin, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n")

        rt = ManagedOllamaRuntime(endpoint=DEFAULT_OLLAMA_ENDPOINT, app_root=self.temp_dir.name)
        fake_proc = mock.MagicMock()
        fake_proc.poll.return_value = None
        fake_proc.wait.return_value = 0

        with mock.patch.object(rt, "is_daemon_running", side_effect=[False, True]), \
             mock.patch("multi_writer.ai.offline_ai.detect_system_memory_gb", return_value=16.0), \
             mock.patch("subprocess.Popen", return_value=fake_proc) as mock_popen, \
             mock.patch("atexit.register") as mock_atexit_reg, \
             mock.patch("atexit.unregister") as mock_atexit_unreg, \
             mock.patch.object(rt, "unload_model", return_value=True) as mock_unload:
            ok, msg = rt.start_managed_daemon(wait_seconds=2.0)
            self.assertTrue(ok)
            self.assertIn("127.0.0.1:11434", msg)
            mock_popen.assert_called_once()
            spawn_args, spawn_kwargs = mock_popen.call_args
            self.assertEqual(spawn_args[0], [fake_bin, "serve"])
            self.assertEqual(spawn_kwargs["env"]["HTTP_PROXY"], AIRGAP_DISCARD_PROXY)
            self.assertEqual(spawn_kwargs["env"]["OLLAMA_NUM_PARALLEL"], "1")
            mock_atexit_reg.assert_called_once_with(rt.stop_managed_daemon)

            stopped = rt.stop_managed_daemon()
            self.assertTrue(stopped)
            mock_unload.assert_called_once_with("smollm2:1.7b", endpoint=DEFAULT_OLLAMA_ENDPOINT)
            fake_proc.terminate.assert_called_once()
            mock_atexit_unreg.assert_called_once_with(rt.stop_managed_daemon)

    def test_pull_model_once_strips_discard_proxy_and_returns_to_airgap(self):
        bin_name = "ollama.exe" if (sys.platform == "win32" or os.name == "nt") else "ollama"
        fake_bin = os.path.join(self.temp_dir.name, "ollama_bundle", "bin", bin_name)
        os.makedirs(os.path.dirname(fake_bin), exist_ok=True)
        with open(fake_bin, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n")

        user_models = os.path.join(self.temp_dir.name, "user_models")
        rt = ManagedOllamaRuntime(endpoint=DEFAULT_OLLAMA_ENDPOINT, app_root=self.temp_dir.name)

        # Reject unsafe model name
        bad_ok, _ = rt.pull_model_once("--evil-flag")
        self.assertFalse(bad_ok)

        temp_serve_proc = mock.MagicMock()
        temp_serve_proc.poll.return_value = None
        temp_serve_proc.wait.return_value = 0

        pull_proc = mock.MagicMock()
        pull_proc.stdout = io.StringIO("pulling manifest\nsuccess\n")
        pull_proc.wait.return_value = 0

        captured_envs = []

        def fake_popen(cmd, **kwargs):
            captured_envs.append((cmd, kwargs["env"]))
            if cmd[1] == "serve":
                return temp_serve_proc
            return pull_proc

        progress_msgs = []
        from multi_writer.core.security import AirGapBlockedError, StrictAirGapPolicy

        prev_airgap = StrictAirGapPolicy.is_enabled()
        try:
            # Default StrictAirGapPolicy=True MUST block model downloads even with allow_remote=True
            StrictAirGapPolicy.set_enabled(True)
            with self.assertRaises(AirGapBlockedError):
                rt.pull_model_once("smollm2:1.7b", allow_remote=True)

            # Unlocking StrictAirGapPolicy without allow_remote=True still blocks cleanly
            StrictAirGapPolicy.set_enabled(False)
            no_opt_ok, no_opt_msg = rt.pull_model_once("smollm2:1.7b")
            self.assertFalse(no_opt_ok)
            self.assertIn("allow_remote=True", no_opt_msg)

            with mock.patch.object(ManagedOllamaRuntime, "get_user_models_dir", return_value=user_models), \
                 mock.patch.object(rt, "is_daemon_running", return_value=True), \
                 mock.patch("multi_writer.ai.offline_ai.detect_system_memory_gb", return_value=16.0), \
                 mock.patch("subprocess.Popen", side_effect=fake_popen), \
                 mock.patch.object(rt, "start_managed_daemon", return_value=(True, "ok")) as mock_restart, \
                 mock.patch.dict(os.environ, {"HTTP_PROXY": AIRGAP_DISCARD_PROXY, "HTTPS_PROXY": AIRGAP_DISCARD_PROXY}):
                ok, msg = rt.pull_model_once(
                    "smollm2:1.7b",
                    progress_callback=progress_msgs.append,
                    allow_remote=True,
                )
        finally:
            StrictAirGapPolicy.set_enabled(prev_airgap)

        self.assertTrue(ok)
        self.assertIn("smollm2:1.7b", msg)
        self.assertTrue(any("success" in m for m in progress_msgs))
        self.assertEqual(len(captured_envs), 2)
        for _cmd, env in captured_envs:
            self.assertEqual(env["OLLAMA_MODELS"], user_models)
            self.assertNotEqual(env.get("HTTP_PROXY"), AIRGAP_DISCARD_PROXY)
            self.assertNotEqual(env.get("HTTPS_PROXY"), AIRGAP_DISCARD_PROXY)
        temp_serve_proc.terminate.assert_called_once()
        mock_restart.assert_called_once()

    def test_unload_model_sends_keep_alive_zero_and_blocks_remote_endpoints(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["body"] = json.loads(req.data.decode("utf-8"))
            captured["timeout"] = timeout
            return _make_mock_http_response({"done": True})

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            self.assertTrue(ManagedOllamaRuntime.unload_model("smollm2:1.7b"))

        self.assertEqual(captured["url"], "http://127.0.0.1:11434/api/generate")
        self.assertEqual(
            captured["body"],
            {"model": "smollm2:1.7b", "prompt": "", "keep_alive": 0, "stream": False},
        )

        # Engine helper delegates cleanly
        engine = OfflineAIEngine()
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            self.assertTrue(engine.unload_active_model())

        # Non-loopback and unsafe schemes MUST raise SecurityError
        for bad_url in (
            "https://api.openai.com",
            "http://8.8.8.8:11434",
            "file:///etc/passwd",
            "http://0.0.0.0:11434",
        ):
            with self.assertRaises(SecurityError):
                ManagedOllamaRuntime.unload_model("smollm2:1.7b", endpoint=bad_url)


class TestOfflineAIEngineEndpointsReviewAndPayload(unittest.TestCase):
    """Verifies SSRF guards, thermal JSON payloads, and review_manuscript (Ollama + heuristic)."""

    def test_validate_endpoint_url_blocks_external_and_allows_loopback(self):
        for bad in (
            "https://api.openai.com",
            "http://8.8.8.8:11434",
            "file:///etc/passwd",
            "ftp://127.0.0.1:11434",
            "http://localhost.attacker.example:11434",
            "http://0.0.0.0:11434",
            "",
        ):
            with self.assertRaises(SecurityError):
                OfflineAIEngine.validate_endpoint_url(bad)

        self.assertEqual(
            OfflineAIEngine.validate_endpoint_url("http://127.0.0.1:11434/"),
            "http://127.0.0.1:11434",
        )
        self.assertEqual(
            OfflineAIEngine.validate_endpoint_url("http://localhost:11434"),
            "http://localhost:11434",
        )
        self.assertEqual(
            OfflineAIEngine.validate_endpoint_url("http://[::1]:11434"),
            "http://[::1]:11434",
        )

    def test_query_local_llm_sends_eco_options_and_keep_alive(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["body"] = json.loads(req.data.decode("utf-8"))
            captured["timeout"] = timeout
            return _make_mock_http_response({"response": "Tighten the opening sentence."})

        engine = OfflineAIEngine()
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            reply = engine._query_local_llm("Critique this paragraph.", system_prompt="Be concise.")

        self.assertEqual(reply, "Tighten the opening sentence.")
        self.assertEqual(captured["url"], "http://127.0.0.1:11434/api/generate")
        self.assertEqual(captured["body"]["model"], "smollm2:1.7b")
        self.assertEqual(captured["body"]["keep_alive"], "2m")
        self.assertFalse(captured["body"]["stream"])
        self.assertEqual(
            captured["body"]["options"],
            {
                "temperature": 0.3,
                "num_thread": 2,
                "num_ctx": 2048,
                "num_predict": 512,
                "num_gpu": 0,
            },
        )

    def test_review_manuscript_ollama_and_heuristic_fallback(self):
        sample_prose = (
            "# Chapter 1: The Archive\n\n"
            "The ancient ledger was opened by Elena in the dimly lit vault where shadows stretched across "
            "every stone pillar and every forgotten shelf that had been left untouched for three centuries "
            "since the guild collapsed during the winter siege of the northern citadel.\n\n"
            "The the corridor fell silent. The ledger was studied carefully. The ledger was copied twice."
        )

        # 1. Mocked localhost Ollama path
        def fake_urlopen(req, timeout=None):
            body = json.loads(req.data.decode("utf-8"))
            self.assertEqual(body["options"]["num_gpu"], 0)
            self.assertEqual(body["options"]["num_thread"], 2)
            self.assertEqual(body["keep_alive"], "2m")
            return _make_mock_http_response({"response": "- Split the opening 43-word sentence.\n- Remove repeated 'the'."})

        engine = OfflineAIEngine()
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res_llm = engine.review_manuscript(sample_prose)

        self.assertTrue(res_llm.success)
        self.assertEqual(res_llm.source, "ollama")
        self.assertEqual(res_llm.data["model"], "smollm2:1.7b")
        self.assertTrue(res_llm.data["eco_mode"])
        self.assertEqual(res_llm.data["threads"], 2)
        self.assertIn("Split the opening", res_llm.data["feedback"])

        # 2. Offline heuristic fallback path (daemon refused connection)
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("Connection refused")):
            res_heur = engine.review_manuscript(sample_prose)

        self.assertTrue(res_heur.success)
        self.assertEqual(res_heur.source, "heuristic_engine")
        metrics = res_heur.data["metrics"]
        self.assertGreater(metrics["word_count"], 40)
        self.assertEqual(metrics["heading_count"], 1)
        self.assertGreaterEqual(metrics["long_sentence_count"], 1)
        self.assertGreaterEqual(metrics["passive_voice_count"], 2)
        self.assertGreaterEqual(metrics["immediate_repeat_count"], 1)
        self.assertIn("Offline Editorial Review", res_heur.data["feedback"])


class TestFullProjectContextAndCrossModuleAskProject(unittest.TestCase):
    """Verifies ProjectContextBuilder, build_full_project_context, and OfflineAIEngine.ask_project."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="mw_proj_ctx_")
        self.project = MultiWriterProject(self.temp_dir)
        self.project.initialize_new(title="Genomic CNV Thesis & Novel Hybrid", template="empty")
        self.project.author = "Dr. Elena Rostova"
        self.project.target_word_count = 20000

        # Binder chapters, research note, character & world bible, and Trash item
        ms = self.project.add_item("Manuscript", item_type="folder")
        self.ch1 = self.project.add_item(
            "Chapter 1: Signal Discovery",
            item_type="text",
            parent_id=ms.id,
            synopsis="Elena discovers anomalous deletion signals in the Archive Tower.",
        )
        self.ch1.status = "First Draft"
        self.ch1.notes = "Verify citation for Smith 2024 and Fig. 1."
        self.project.save_text(
            self.ch1.id,
            "# Chapter 1: Signal Discovery\n\n"
            "Elena Rostova entered the Archive Tower to inspect the deletion pipeline [@smith2024]. "
            "See Figure \\ref{fig:cnv_recall} for recall benchmarks, alongside an uncited note [@missing2025].",
        )

        self.ch2 = self.project.add_item(
            "Chapter 2: The Quantum Catalyst",
            item_type="text",
            parent_id=ms.id,
            synopsis="A dramatic confrontation over the benchmark cohort.",
        )
        self.ch2.status = "Revised"
        self.project.save_text(
            self.ch2.id,
            "# Chapter 2: The Quantum Catalyst\n\n"
            "Calibration drift threatened the ensemble classifier during the northern storm.",
        )

        res_folder = self.project.add_item("Research Notes", item_type="folder")
        self.res1 = self.project.add_item(
            "Exome Calibration Protocol",
            item_type="research",
            parent_id=res_folder.id,
            synopsis="Notes on Bayesian coverage normalization.",
        )
        self.project.save_text(
            self.res1.id,
            "# Exome Calibration Protocol\n\nUse GroupKFold patient isolation to prevent cohort leakage.",
        )

        bible_folder = self.project.add_item("Bible", item_type="folder")
        self.char1 = self.project.add_item(
            "Elena Rostova",
            item_type="character",
            parent_id=bible_folder.id,
            synopsis="Lead computational geneticist.",
        )
        self.project.save_text(self.char1.id, "# Elena Rostova\n\nMethodical scientist chasing calibration truth.")

        self.char2 = self.project.add_item(
            "Captain Thorne",
            item_type="character",
            parent_id=bible_folder.id,
            synopsis="Unmentioned supporting character for testing continuity alerts.",
        )
        self.project.save_text(self.char2.id, "# Captain Thorne\n\nHarbor commander not yet introduced in prose.")

        self.loc1 = self.project.add_item(
            "Archive Tower",
            item_type="location",
            parent_id=bible_folder.id,
            synopsis="Glass spire housing genomic records.",
        )
        self.project.save_text(self.loc1.id, "# Archive Tower\n\nHigh-altitude observatory and server vault.")

        # Trash folder + trashed scene MUST NEVER leak into project context!
        trash = self.project.add_item("Trash", item_type="trash")
        self.trashed = self.project.add_item("Deleted Secret Scene", item_type="text", parent_id=trash.id)
        self.project.save_text(self.trashed.id, "SECRET_TRASH_MARKER_SHOULD_NOT_APPEAR")
        self.project.save(force=True)

        # Plottr timeline persisted to plottr.json
        self.plottr = PlotTimelineData()
        pl_main = self.plottr.add_plotline("Main Investigation")
        col1 = self.plottr.add_column("Beat 1: Discovery")
        col2 = self.plottr.add_column("Beat 2: Confrontation")
        self.plottr.set_card(
            pl_main.id,
            col1.id,
            SceneCard(
                title="Vault Anomaly",
                description="Elena uncovers the hidden deletion cluster.",
                characters=["Elena Rostova"],
                places=["Archive Tower"],
                act="Act 1",
                completed=True,
            ),
        )
        self.plottr.set_card(
            pl_main.id,
            col2.id,
            SceneCard(
                title="Storm Calibration",
                description="Ensemble model tested under severe noise.",
                characters=["Elena Rostova"],
                act="Act 2",
                completed=False,
            ),
        )
        self.plottr.save_to_file(self.project.plottr_file)

        # References persisted to references.json
        self.ref_mgr = ReferenceManager(self.project.references_file)
        self.ref_mgr.add(
            ReferenceItem(
                citekey="smith2024",
                title="Exome CNV Ensemble Benchmarking",
                authors=["Smith, J.", "Patel, R."],
                year="2024",
                journal="Bioinformatics",
            )
        )
        self.ref_mgr.add(
            ReferenceItem(
                citekey="jones2023",
                title="Uncited Background Review on Structural Variants",
                authors=["Jones, A."],
                year="2023",
                journal="Genome Medicine",
            )
        )
        self.ref_mgr.save()

        # Data Studio persisted to data_studio/workspace.json
        ds_dir = os.path.join(self.temp_dir, "data_studio")
        os.makedirs(ds_dir, exist_ok=True)
        dataset = TabularDataset(
            name="cohort_benchmarks.csv",
            columns=["Caller", "Recall", "Precision"],
            rows=[
                ["ExomeDepth", 0.88, 0.91],
                ["GATK-gCNV", 0.92, 0.94],
                ["Ensemble", 0.96, 0.97],
            ],
        )
        self.data_studio_state = {
            "schema_version": 1,
            "dataset": dataset.to_dict(),
            "plot_config": {
                "chart_type": "Bar Chart",
                "x_col": "Caller",
                "y_col": "Recall",
                "title": "Caller Recall Comparison",
            },
            "last_math_report": "ANOVA F=14.2, p=0.0012; Ensemble achieves highest F1=0.965.",
        }
        with open(os.path.join(ds_dir, "workspace.json"), "w", encoding="utf-8") as fh:
            json.dump(self.data_studio_state, fh)

        # Asset Shelf persisted to figures/assets_shelf.json
        self.shelf_assets = [
            ShelfAsset(
                id="fig1",
                title="CNV Recall Curve",
                caption="Sensitivity comparison across exome callers.",
                label="fig:cnv_recall",
                asset_type="figure_svg",
                file_path="figures/cnv_recall.svg",
                content="<svg></svg>",
            ),
            ShelfAsset(
                id="tab1",
                title="Cohort Summary Table",
                caption="Demographics and coverage summary.",
                label="tab:cohort_summary",
                asset_type="table_latex",
                file_path="figures/cohort_summary.tex",
                content="\\begin{tabular}{ll}\\end{tabular}",
            ),
        ]
        ShelfAssetManager.save_assets(self.temp_dir, self.shelf_assets)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_build_full_project_context_aggregates_all_modules_and_excludes_trash(self):
        # Load purely from project disk files (plottr.json, references.json, workspace.json, assets_shelf.json)
        ctx = build_full_project_context(
            self.project,
            active_doc_id=self.ch1.id,
            query="calibration drift ensemble recall smith2024",
            max_chars=4500,
        )
        summary = ctx["summary"]
        text = ctx["context_text"]

        self.assertEqual(summary["chapters"], 2)
        self.assertEqual(summary["research_notes"], 1)
        self.assertEqual(summary["characters_world"], 3)
        self.assertEqual(summary["references"], 2)
        self.assertEqual(summary["plottr_cards"], 2)
        self.assertEqual(summary["datasets"], 1)
        self.assertEqual(summary["figures_tables"], 2)
        self.assertGreater(summary["total_words"], 20)

        # Bounded cleanly for num_ctx=2048
        self.assertLessEqual(len(text), 4500)

        # Must contain every module
        self.assertIn("Genomic CNV Thesis & Novel Hybrid", text)
        self.assertIn("Chapter 1: Signal Discovery", text)
        self.assertIn("Chapter 2: The Quantum Catalyst", text)
        self.assertIn("Exome Calibration Protocol", text)
        self.assertIn("Elena Rostova", text)
        self.assertIn("Archive Tower", text)
        self.assertIn("Vault Anomaly", text)
        self.assertIn("smith2024", text)
        self.assertIn("cohort_benchmarks.csv", text)
        self.assertIn("ANOVA F=14.2", text)
        self.assertIn("CNV Recall Curve", text)

        # Trashed scene must NEVER leak
        self.assertNotIn("SECRET_TRASH_MARKER_SHOULD_NOT_APPEAR", text)
        self.assertNotIn("Deleted Secret Scene", text)

    def test_build_full_project_context_caps_large_100k_word_project_within_budget(self):
        big_dir = tempfile.mkdtemp(prefix="mw_big_ctx_")
        try:
            proj = MultiWriterProject(big_dir)
            proj.initialize_new(title="Massive Novel", template="empty")
            filler = ("Standard narrative sentence with varied pacing and imagery. " * 400)
            for idx in range(1, 15):
                doc = proj.add_item(f"Chapter {idx}", item_type="text")
                body = filler
                if idx == 11:
                    body += "\n\nThe Sapphire Key unlocked the Observatory Vault at midnight."
                proj.save_text(doc.id, body)
            ctx = ProjectContextBuilder.build_full_project_context(
                proj,
                query="Sapphire Key Observatory Vault",
                max_chars=4500,
            )
            self.assertLessEqual(len(ctx["context_text"]), 4500)
            self.assertIn("Sapphire Key", ctx["context_text"])
            self.assertEqual(ctx["summary"]["chapters"], 14)
        finally:
            shutil.rmtree(big_dir, ignore_errors=True)

    def test_ask_project_passes_full_context_to_ollama_and_falls_back_heuristically(self):
        captured_prompts = []

        def fake_urlopen(req, timeout=None):
            body = json.loads(req.data.decode("utf-8"))
            captured_prompts.append(body)
            return _make_mock_http_response(
                {"response": "Whole-project audit: `missing2025` is undefined and `Captain Thorne` is unmentioned."}
            )

        engine = OfflineAIEngine()
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = engine.ask_project(
                self.project,
                "Audit citations, characters, data, and figures across the entire project.",
                active_doc_id=self.ch1.id,
                ref_manager=self.ref_mgr,
                data_studio_state=self.data_studio_state,
                plottr_data=self.plottr,
                asset_shelf_assets=self.shelf_assets,
                scope="entire_project",
            )

        self.assertTrue(res.success)
        self.assertEqual(res.source, "ollama")
        self.assertEqual(res.data["scope"], "entire_project")
        self.assertEqual(res.data["model"], "smollm2:1.7b")
        self.assertEqual(len(captured_prompts), 1)
        sent_prompt = captured_prompts[0]["prompt"]
        for expected_token in (
            "Chapter 1: Signal Discovery",
            "Elena Rostova",
            "Vault Anomaly",
            "smith2024",
            "cohort_benchmarks.csv",
            "CNV Recall Curve",
        ):
            self.assertIn(expected_token, sent_prompt)

        # Heuristic whole-project fallback when Ollama is offline
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("Connection refused")):
            res_offline = engine.ask_project(
                self.project,
                "Check citations, figures, and character continuity.",
                active_doc_id=self.ch1.id,
                ref_manager=self.ref_mgr,
                data_studio_state=self.data_studio_state,
                plottr_data=self.plottr,
                asset_shelf_assets=self.shelf_assets,
                scope="entire_project",
            )

        self.assertTrue(res_offline.success)
        self.assertEqual(res_offline.source, "heuristic_engine")
        self.assertEqual(res_offline.data["scope"], "entire_project")
        m = res_offline.data["metrics"]
        self.assertIn("missing2025", m["undefined_citations"])
        self.assertIn("jones2023", m["uncited_references"])
        self.assertIn("Captain Thorne", m["unmentioned_entities"])
        self.assertIn("Cohort Summary Table", m["unreferenced_assets"])
        self.assertEqual(m["plottr_completed_cards"], 1)
        self.assertEqual(m["plottr_total_cards"], 2)
        self.assertIn("Whole-Project Offline Analysis", res_offline.data["feedback"])

        # Active chapter scope fallback
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("Connection refused")):
            res_ch = engine.ask_project(
                self.project,
                "Check clarity.",
                active_doc_id=self.ch1.id,
                scope="active_chapter",
            )
        self.assertTrue(res_ch.success)
        self.assertEqual(res_ch.data["scope"], "active_chapter")
        self.assertEqual(res_ch.data["summary"]["chapters"], 2)


class TestAntigravityDockOfflineUXIntegration(unittest.TestCase):
    """Tests AntigravityDock offline-first air-gapped UX (headless & offscreen PyQt6 safe)."""

    def setUp(self):
        self.app = _ensure_qt_app()
        self.temp_dir = tempfile.mkdtemp(prefix="mw_dock_ai_")
        self.project = MultiWriterProject(self.temp_dir)
        self.project.initialize_new(title="Dock Integration Novel", template="novel")

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_dock_defaults_thermal_safety_cloud_disabled_and_project_context(self):
        from multi_writer.ui.assistant_pane import AntigravityDock, PYQT_AVAILABLE

        with mock.patch.object(ManagedOllamaRuntime, "is_daemon_running", return_value=False), \
             mock.patch.object(ManagedOllamaRuntime, "find_ollama_binary", return_value=None):
            dock = AntigravityDock()

        # Air-gapped defaults & pure Apache-2.0 US/EU models
        self.assertEqual(dock.selected_model(), "smollm2:1.7b")
        self.assertEqual(dock.selected_scope(), "entire_project")
        self.assertEqual(dock.spin_threads.value(), 2)
        self.assertTrue(dock.chk_eco_cpu.isChecked())
        self.assertFalse(dock.chk_allow_cloud.isChecked())
        self.assertIn("Heuristic", dock.lbl_ai_status.text())

        # Verify zero untrusted model names in combo box
        for idx in range(dock.cb_model.count()):
            data = str(dock.cb_model.itemData(idx) or "").lower()
            self.assertNotIn("qwen", data)
            self.assertNotIn("deepseek", data)

        # Register project provider and verify live Project Context badge
        dock.set_project_provider(lambda: {"project": self.project, "active_doc_id": None})
        self.assertIn("Project Context:", dock.lbl_project_index.text())
        self.assertIn("chapter", dock.lbl_project_index.text().lower())

        # Theme toggles cleanly
        dock.apply_theme(True)
        dock.apply_theme(False)

        # Offline run_review works with ZERO cloud API calls and populates chat_display
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")), \
             mock.patch.object(dock.ollama_runtime, "is_daemon_running", return_value=False), \
             mock.patch.object(dock.ollama_runtime, "find_ollama_binary", return_value=None):
            dock.run_review("The morning sun cut through the blinds.", prompt="Audit flow.")
            if PYQT_AVAILABLE and dock.worker is not None and hasattr(dock.worker, "wait"):
                dock.worker.wait(3000)
                if self.app is not None and hasattr(self.app, "processEvents"):
                    self.app.processEvents()
            display_txt = (
                dock.chat_display.toPlainText()
                if hasattr(dock.chat_display, "toPlainText")
                else dock.chat_display.text()
            )
            if not display_txt and dock.worker is not None and hasattr(dock.worker, "run"):
                dock.worker.run()
                display_txt = (
                    dock.chat_display.toPlainText()
                    if hasattr(dock.chat_display, "toPlainText")
                    else dock.chat_display.text()
                )
        self.assertIn("Offline", display_txt)

        # Cool down & clean shutdown delegate to ManagedOllamaRuntime
        with mock.patch.object(dock.ollama_runtime, "unload_model", return_value=True) as mock_unload, \
             mock.patch.object(dock.ollama_runtime, "stop_managed_daemon", return_value=True) as mock_stop, \
             mock.patch.object(dock.ollama_runtime, "is_daemon_running", return_value=False), \
             mock.patch.object(dock.ollama_runtime, "find_ollama_binary", return_value=None):
            dock.unload_and_cool_down()
            mock_unload.assert_called_once_with("smollm2:1.7b")
            mock_stop.assert_called_once()

            dock.shutdown_runtime()
            self.assertEqual(mock_stop.call_count, 2)


if __name__ == "__main__":
    unittest.main()
