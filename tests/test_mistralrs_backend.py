"""
Multi-Writer — Native Rust `mistral.rs` / Loopback OpenAI-Compatible Backend Tests
==================================================================================
Verifies:
  1. Strict loopback-only SSRF guards (rejects remote hosts, LAN IPs, non-HTTP schemes,
     embedded credentials, and ALL HTTP 30x redirects with `SecurityError`).
  2. `<= 16 MiB` response size cap & 16 GB laptop RAM budget protection
     (`SmolLM2-1.7B-Instruct` / `smollm2:1.7b` default; blocks 12B+/70B models on 16 GB).
  3. Live ephemeral in-process `http.server.HTTPServer` (`127.0.0.1:0`) round-trip for
     Rust `mistral.rs` (`GET /v1/models`, `POST /v1/chat/completions`) and Ollama
     (`GET /api/tags`, `POST /api/generate`).
  4. Auto-detection priority (`mistral_rs` -> `ollama` -> `zero_llm_offline`), explicit
     preference overrides, transparent `OfflineAIManager` / `generate_with_auto_backend`
     routing, and graceful fallback to `run_zero_llm_editorial_audit` when both ports are closed.
  5. HealthBeacon commercially-safe rootless (zero-sudo) runtime recommendations documenting
     `mistral.rs` (MIT/Apache-2.0) alongside Ollama and Zero-LLM mode.
  6. Strict AST & policy hygiene (stdlib only, 0 Qt GPL bindings, 0 eval/exec,
     0 silent `except: pass`, 0 clinical accession tokens).
"""

from __future__ import annotations

import ast
import http.server
import json
import os
import pathlib
import re
import socket
import sys
import threading
import unittest
from typing import Any, Dict, List, Optional, Tuple

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.ai.offline_ai import (
    CAREKIT_AI_RUNTIME_RECOMMENDATIONS,
    DEFAULT_MISTRALRS_ENDPOINT,
    DEFAULT_MISTRALRS_MODEL,
    DEFAULT_OFFLINE_MODEL,
    DEFAULT_OLLAMA_ENDPOINT,
    MAX_AI_RESPONSE_BYTES,
    TURBO_ECO_DEFAULT_KEEP_ALIVE,
    TURBO_ECO_STABLE_SYSTEM_PREFIX,
    LocalAIConfig,
    ManagedOllamaRuntime,
    OfflineAIEngine,
    OfflineAIManager,
    OllamaClient,
    OpenAICompatLoopbackClient,
    TurboEcoConfig,
    check_model_ram_safety,
    compute_turbo_eco_profile,
    detect_local_ai_backend,
    format_carekit_ai_runtime_recommendations,
    generate_with_auto_backend,
    get_carekit_ai_runtime_recommendations,
    get_turbo_eco_ollama_env,
)
from multi_writer.core.security import SecurityError


class _ReusableHTTPServer(http.server.HTTPServer):
    allow_reuse_address = True


def _get_closed_loopback_port() -> int:
    """Allocates and immediately closes an ephemeral loopback port so connections fail closed."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _start_mock_server(handler_cls: type) -> Tuple[_ReusableHTTPServer, threading.Thread, str]:
    srv = _ReusableHTTPServer(("127.0.0.1", 0), handler_cls)
    port = int(srv.server_address[1])
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, thread, f"http://127.0.0.1:{port}"


def _stop_mock_server(srv: _ReusableHTTPServer, thread: threading.Thread) -> None:
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=3.0)


def _make_mistralrs_handler(
    *,
    models: Optional[List[str]] = None,
    recorded_requests: Optional[List[Dict[str, Any]]] = None,
    reply_prefix: str = "mistral.rs reply:",
):
    advertised = list(models) if models is not None else ["SmolLM2-1.7B-Instruct", "granite3.1-dense:2b"]
    log_sink = recorded_requests if recorded_requests is not None else []

    class _MockMistralRsHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            log_sink.append({"method": "GET", "path": self.path})
            if self.path == "/v1/models":
                body = json.dumps({
                    "object": "list",
                    "data": [
                        {"id": mid, "object": "model", "owned_by": "mistral.rs"}
                        for mid in advertised
                    ],
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            raw_len = int(self.headers.get("Content-Length", "0") or 0)
            raw_body = self.rfile.read(raw_len) if raw_len > 0 else b"{}"
            payload = json.loads(raw_body.decode("utf-8"))
            log_sink.append({"method": "POST", "path": self.path, "payload": payload})
            if self.path == "/v1/chat/completions":
                msgs = payload.get("messages") or []
                user_msg = next((m.get("content", "") for m in msgs if m.get("role") == "user"), "")
                sys_msg = next((m.get("content", "") for m in msgs if m.get("role") == "system"), "")
                model_id = str(payload.get("model", advertised[0] if advertised else DEFAULT_MISTRALRS_MODEL))
                content = f"{reply_prefix} [{model_id}] sys={bool(sys_msg)} -> {user_msg}"
                resp_obj = {
                    "id": "chatcmpl-mistralrs-test",
                    "object": "chat.completion",
                    "model": model_id,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 18, "total_tokens": 30},
                }
                body = json.dumps(resp_obj).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, fmt, *args):
            return None

    return _MockMistralRsHandler


def _make_ollama_handler(
    *,
    models: Optional[List[str]] = None,
    recorded_requests: Optional[List[Dict[str, Any]]] = None,
):
    advertised = list(models) if models is not None else ["smollm2:1.7b", "smollm2:360m"]
    log_sink = recorded_requests if recorded_requests is not None else []

    class _MockOllamaHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            log_sink.append({"method": "GET", "path": self.path})
            if self.path == "/api/tags":
                body = json.dumps({
                    "models": [{"name": m, "size": 1024} for m in advertised],
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            raw_len = int(self.headers.get("Content-Length", "0") or 0)
            raw_body = self.rfile.read(raw_len) if raw_len > 0 else b"{}"
            payload = json.loads(raw_body.decode("utf-8"))
            log_sink.append({"method": "POST", "path": self.path, "payload": payload})
            if self.path == "/api/generate":
                body = json.dumps({
                    "model": payload.get("model", DEFAULT_OFFLINE_MODEL),
                    "response": f"ollama reply: [{payload.get('model')}] -> {payload.get('prompt', '')}",
                    "done": True,
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, fmt, *args):
            return None

    return _MockOllamaHandler


class TestMistralRsStrictLoopbackSSRFAndRedirectGuards(unittest.TestCase):
    """Enforces strict loopback-only validation and zero HTTP 30x redirect following."""

    def test_rejects_remote_lan_wildcard_and_non_http_urls(self):
        hostile_urls = [
            "https://example.com",
            "https://api.openai.com",
            "https://api.openai.com/v1",
            "http://8.8.8.8:1234",
            "http://192.168.1.5:1234",
            "http://10.0.0.15:1234",
            "http://172.16.0.4:1234",
            "http://169.254.169.254:1234",
            "http://0.0.0.0:1234",
            "http://[::]:1234",
            "http://localhost.attacker.example:1234",
            "file:///etc/passwd",
            "ftp://127.0.0.1:1234",
            "gopher://127.0.0.1:1234",
            "javascript:alert(1)",
            "http://user:pass@127.0.0.1:1234",
            "http://127.0.0.1:1234?token=leak",
            "http://127.0.0.1:1234#frag",
            "http://127.0.0.1:1234\r\nX-Injected: 1",
            "",
        ]
        for bad_url in hostile_urls:
            with self.subTest(bad_url=bad_url):
                with self.assertRaises(SecurityError):
                    OpenAICompatLoopbackClient(endpoint=bad_url)
                with self.assertRaises(SecurityError):
                    detect_local_ai_backend(mistralrs_url=bad_url)
                with self.assertRaises(SecurityError):
                    detect_local_ai_backend(ollama_url=bad_url)
                with self.assertRaises(SecurityError):
                    generate_with_auto_backend("Test prompt.", mistralrs_url=bad_url)

    def test_accepts_strict_loopback_hosts_and_normalizes_v1_suffix(self):
        self.assertEqual(
            OpenAICompatLoopbackClient("http://127.0.0.1:1234").endpoint,
            "http://127.0.0.1:1234",
        )
        self.assertEqual(
            OpenAICompatLoopbackClient("http://127.0.0.1:1234/v1/").endpoint,
            "http://127.0.0.1:1234",
        )
        self.assertEqual(
            OpenAICompatLoopbackClient("http://localhost:1234").endpoint,
            "http://localhost:1234",
        )
        self.assertEqual(
            OpenAICompatLoopbackClient("http://[::1]:1234").endpoint,
            "http://[::1]:1234",
        )

    def test_refuses_all_http_30x_redirects_remote_and_same_origin(self):
        for redirect_loc in ("https://example.com/steal", "/v1/models"):
            with self.subTest(redirect_loc=redirect_loc):
                class _RedirectHandler(http.server.BaseHTTPRequestHandler):
                    def do_GET(self):
                        self.send_response(302)
                        self.send_header("Location", redirect_loc)
                        self.end_headers()

                    def do_POST(self):
                        length = int(self.headers.get("Content-Length", "0") or 0)
                        if length > 0:
                            self.rfile.read(length)
                        self.send_response(307)
                        self.send_header("Location", redirect_loc)
                        self.end_headers()

                    def log_message(self, fmt, *args):
                        return None

                srv, thread, url = _start_mock_server(_RedirectHandler)
                closed_port = _get_closed_loopback_port()
                try:
                    client = OpenAICompatLoopbackClient(endpoint=url, probe_timeout_seconds=2.0)
                    with self.assertRaises(SecurityError):
                        client.is_running()
                    with self.assertRaises(SecurityError):
                        client.list_models()
                    with self.assertRaises(SecurityError):
                        client.generate("Check redirect blocking.")
                    with self.assertRaises(SecurityError):
                        detect_local_ai_backend(
                            mistralrs_url=url,
                            ollama_url=f"http://127.0.0.1:{closed_port}",
                        )
                finally:
                    _stop_mock_server(srv, thread)


class TestMistralRsResponseCapAndRamBudget(unittest.TestCase):
    """Verifies <= 16 MiB response cap and 16 GB RAM budget protection."""

    def test_response_size_cap_rejects_oversized_declared_and_streamed_bodies(self):
        self.assertEqual(MAX_AI_RESPONSE_BYTES, 16 * 1024 * 1024)
        for bad_cap in (0, -10, MAX_AI_RESPONSE_BYTES + 1, True, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                OpenAICompatLoopbackClient(max_response_bytes=bad_cap)  # type: ignore[arg-type]

        oversized_payload = json.dumps({
            "object": "list",
            "data": [{"id": "SmolLM2-1.7B-Instruct", "pad": "A" * 4096}],
        }).encode("utf-8")

        class _OversizedHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                # Omit Content-Length on /v1/models?stream test vs include on default
                if "no_cl" not in self.path:
                    self.send_header("Content-Length", str(len(oversized_payload)))
                self.end_headers()
                self.wfile.write(oversized_payload)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length > 0:
                    self.rfile.read(length)
                # Send body without Content-Length to exercise streaming byte counter
                big = json.dumps({
                    "choices": [{"message": {"role": "assistant", "content": "B" * 4096}}],
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(big)

            def log_message(self, fmt, *args):
                return None

        srv, thread, url = _start_mock_server(_OversizedHandler)
        try:
            capped_client = OpenAICompatLoopbackClient(
                endpoint=url,
                max_response_bytes=512,
                probe_timeout_seconds=2.0,
            )
            with self.assertRaises(ValueError):
                capped_client.list_models()
            with self.assertRaises(ValueError):
                capped_client.generate("Trigger oversized completion response.")
        finally:
            _stop_mock_server(srv, thread)

    def test_16gb_ram_budget_protection_defaults_and_heavy_model_blocks(self):
        client = OpenAICompatLoopbackClient(total_ram_gb=16.0)
        self.assertEqual(client.endpoint, DEFAULT_MISTRALRS_ENDPOINT)
        self.assertEqual(client.default_model, DEFAULT_MISTRALRS_MODEL)
        self.assertEqual(DEFAULT_MISTRALRS_MODEL, "SmolLM2-1.7B-Instruct")
        self.assertEqual(DEFAULT_OFFLINE_MODEL, "smollm2:1.7b")

        # Eco/Balanced/Deep models allowed on 16 GB laptop
        for safe_model in ("SmolLM2-1.7B-Instruct", "smollm2:1.7b", "granite3.1-dense:2b", "phi4-mini", "mistral:7b-instruct"):
            chk = check_model_ram_safety(safe_model, total_ram_gb=16.0)
            self.assertTrue(chk["allowed"], f"{safe_model} should be safe on 16 GB: {chk}")

        # 12B+ / 70B workstation models hard-blocked on 16 GB laptop
        for heavy_model in ("mistral-nemo:12b", "Mistral-Nemo-Instruct-12B", "llama-3.1-70b-instruct"):
            chk = check_model_ram_safety(heavy_model, total_ram_gb=16.0)
            self.assertFalse(chk["allowed"], f"{heavy_model} must be blocked on 16 GB")
            with self.assertRaises(ValueError):
                client.generate("Should block before hitting network.", model=heavy_model)

        # Workstation tier constructor blocked on 16 GB
        with self.assertRaises(ValueError):
            OpenAICompatLoopbackClient(tier_id="workstation_32gb", total_ram_gb=16.0)

        # LocalAIConfig.from_tier supports backend="mistral_rs" with RAM guard intact
        cfg_eco = LocalAIConfig.from_tier("eco", backend="mistral_rs", total_ram_gb=16.0)
        self.assertEqual(cfg_eco.backend, "mistral_rs")
        self.assertEqual(cfg_eco.endpoint, DEFAULT_MISTRALRS_ENDPOINT)
        self.assertEqual(cfg_eco.model, DEFAULT_MISTRALRS_MODEL)
        with self.assertRaises(ValueError):
            LocalAIConfig.from_tier("workstation_32gb", backend="mistral_rs", total_ram_gb=16.0)


class TestMistralRsLiveLoopbackRoundTripAndAutoDetect(unittest.TestCase):
    """Live in-process loopback HTTP round-trip, priority detection, and zero-LLM fallback."""

    def test_live_mistralrs_models_and_chat_completions_roundtrip(self):
        recorded: List[Dict[str, Any]] = []
        srv, thread, mistral_url = _start_mock_server(
            _make_mistralrs_handler(
                models=["SmolLM2-1.7B-Instruct", "granite3.1-dense:2b"],
                recorded_requests=recorded,
            )
        )
        try:
            client = OpenAICompatLoopbackClient(
                endpoint=mistral_url,
                probe_timeout_seconds=2.0,
                timeout_seconds=5.0,
                total_ram_gb=16.0,
            )
            self.assertTrue(client.is_running())
            models = client.list_models()
            self.assertEqual(models, ["SmolLM2-1.7B-Instruct", "granite3.1-dense:2b"])

            reply = client.generate(
                prompt="Tighten the methodology paragraph.",
                model="SmolLM2-1.7B-Instruct",
                system_prompt="You are a concise academic editor.",
                temperature=0.2,
                max_tokens=256,
            )
            self.assertIn("mistral.rs reply:", reply)
            self.assertIn("SmolLM2-1.7B-Instruct", reply)
            self.assertIn("sys=True", reply)
            self.assertIn("Tighten the methodology paragraph.", reply)

            post_reqs = [r for r in recorded if r["method"] == "POST"]
            self.assertEqual(len(post_reqs), 1)
            self.assertEqual(post_reqs[0]["path"], "/v1/chat/completions")
            body = post_reqs[0]["payload"]
            self.assertEqual(body["model"], "SmolLM2-1.7B-Instruct")
            self.assertAlmostEqual(body["temperature"], 0.2)
            self.assertEqual(body["max_tokens"], 256)
            self.assertFalse(body["stream"])
            self.assertEqual(body["messages"][0]["role"], "system")
            self.assertEqual(body["messages"][1]["role"], "user")

            # Also verify OfflineAIEngine native backend="mistral_rs" integration
            eng = OfflineAIEngine(
                LocalAIConfig(
                    backend="mistral_rs",
                    endpoint=mistral_url,
                    model="SmolLM2-1.7B-Instruct",
                    timeout_seconds=5.0,
                )
            )
            status = eng.check_local_model_status()
            self.assertTrue(status["available"])
            self.assertIn("mistral.rs", status["backend"])
            self.assertEqual(status["installed_models"], ["SmolLM2-1.7B-Instruct", "granite3.1-dense:2b"])

            review = eng.review_manuscript("Our cohort evaluated 505 exomes with strong precision.")
            self.assertTrue(review.success)
            self.assertEqual(review.source, "mistral_rs")
            self.assertIn("mistral.rs reply:", review.data["feedback"])
        finally:
            _stop_mock_server(srv, thread)

    def test_auto_detection_priority_mistralrs_then_ollama_then_zero_llm_offline(self):
        mistral_reqs: List[Dict[str, Any]] = []
        ollama_reqs: List[Dict[str, Any]] = []
        srv_m, thr_m, mistral_url = _start_mock_server(_make_mistralrs_handler(recorded_requests=mistral_reqs))
        srv_o, thr_o, ollama_url = _start_mock_server(_make_ollama_handler(recorded_requests=ollama_reqs))
        closed_mistral_url = f"http://127.0.0.1:{_get_closed_loopback_port()}"
        closed_ollama_url = f"http://127.0.0.1:{_get_closed_loopback_port()}"

        try:
            # 1. Both running + preferred="auto" -> Rust mistral.rs wins first!
            det_both = detect_local_ai_backend(
                preferred="auto",
                mistralrs_url=mistral_url,
                ollama_url=ollama_url,
                timeout=2.0,
                total_ram_gb=16.0,
            )
            self.assertEqual(det_both["backend"], "mistral_rs")
            self.assertEqual(det_both["endpoint"], mistral_url)
            self.assertIn("SmolLM2-1.7B-Instruct", det_both["models"])
            self.assertTrue(det_both["rootless"])
            self.assertTrue(det_both["loopback_only"])

            gen_m = generate_with_auto_backend(
                "Check clarity.",
                preferred="auto",
                mistralrs_url=mistral_url,
                ollama_url=ollama_url,
                total_ram_gb=16.0,
            )
            self.assertTrue(gen_m["ok"])
            self.assertEqual(gen_m["backend"], "mistral_rs")
            self.assertFalse(gen_m["fallback_used"])
            self.assertIn("mistral.rs reply:", gen_m["text"])

            # 2. Both running + preferred="ollama" -> Ollama selected explicitly
            det_pref_ollama = detect_local_ai_backend(
                preferred="ollama",
                mistralrs_url=mistral_url,
                ollama_url=ollama_url,
                timeout=2.0,
                total_ram_gb=16.0,
            )
            self.assertEqual(det_pref_ollama["backend"], "ollama")
            self.assertEqual(det_pref_ollama["endpoint"], ollama_url)
            self.assertIn("smollm2:1.7b", det_pref_ollama["models"])
            self.assertTrue(det_pref_ollama["rootless"])

            # 3. Only Ollama running (mistral.rs port closed) + preferred="auto" -> Ollama fallback
            det_ollama_only = detect_local_ai_backend(
                preferred="auto",
                mistralrs_url=closed_mistral_url,
                ollama_url=ollama_url,
                timeout=1.0,
                total_ram_gb=16.0,
            )
            self.assertEqual(det_ollama_only["backend"], "ollama")
            self.assertEqual(det_ollama_only["endpoint"], ollama_url)
            self.assertTrue(det_ollama_only["rootless"])

            gen_o = generate_with_auto_backend(
                "Summarize methods.",
                preferred="auto",
                mistralrs_url=closed_mistral_url,
                ollama_url=ollama_url,
                total_ram_gb=16.0,
            )
            self.assertTrue(gen_o["ok"])
            self.assertEqual(gen_o["backend"], "ollama")
            self.assertFalse(gen_o["fallback_used"])
            self.assertIn("ollama reply:", gen_o["text"])

            # 4. preferred="zero_llm_offline" skips HTTP servers completely
            before_m, before_o = len(mistral_reqs), len(ollama_reqs)
            det_zero_pref = detect_local_ai_backend(
                preferred="zero_llm_offline",
                mistralrs_url=mistral_url,
                ollama_url=ollama_url,
            )
            self.assertEqual(det_zero_pref["backend"], "zero_llm_offline")
            self.assertIsNone(det_zero_pref["endpoint"])
            self.assertTrue(det_zero_pref["rootless"])
            self.assertEqual(len(mistral_reqs), before_m)
            self.assertEqual(len(ollama_reqs), before_o)

            # 5. OfflineAIManager transparent wiring & select_auto_backend
            self.assertIs(OfflineAIManager, OfflineAIEngine)
            self.assertIsInstance(OllamaClient(endpoint=ollama_url), OllamaClient)

            mgr = OfflineAIManager(mistralrs_url=mistral_url, ollama_url=ollama_url)
            selected = mgr.select_auto_backend(preferred="auto", total_ram_gb=16.0)
            self.assertEqual(selected["backend"], "mistral_rs")
            self.assertEqual(mgr.config.backend, "mistral_rs")
            self.assertEqual(mgr.config.endpoint, mistral_url)
            mgr_gen = mgr.generate_with_auto_backend("Audit flow.", total_ram_gb=16.0)
            self.assertEqual(mgr_gen["backend"], "mistral_rs")
            self.assertIn("mistral.rs reply:", mgr_gen["text"])
        finally:
            _stop_mock_server(srv_m, thr_m)
            _stop_mock_server(srv_o, thr_o)

    def test_graceful_fallback_to_zero_llm_editorial_audit_when_both_ports_closed(self):
        closed_mistral_url = f"http://127.0.0.1:{_get_closed_loopback_port()}"
        closed_ollama_url = f"http://127.0.0.1:{_get_closed_loopback_port()}"

        det = detect_local_ai_backend(
            preferred="auto",
            mistralrs_url=closed_mistral_url,
            ollama_url=closed_ollama_url,
            timeout=0.5,
            total_ram_gb=16.0,
        )
        self.assertEqual(det["backend"], "zero_llm_offline")
        self.assertIsNone(det["endpoint"])
        self.assertEqual(det["models"], ["heuristic-v1"])
        self.assertTrue(det["rootless"])
        self.assertFalse(det["llm_available"])

        # Graceful fallback runs deterministic run_zero_llm_editorial_audit with numeric grounding!
        manuscript = (
            "In today's fast-paced world, we delve into our cohort results. "
            "Studies show 99.5% sensitivity across 500 samples."
        )
        mgr = OfflineAIManager(mistralrs_url=closed_mistral_url, ollama_url=closed_ollama_url)
        res = mgr.generate_with_auto_backend(
            manuscript,
            preferred="auto",
            verified_facts={"sensitivity": "94.2%", "samples": 500},
            probe_timeout=0.5,
            total_ram_gb=16.0,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["backend"], "zero_llm_offline")
        self.assertIsNone(res["endpoint"])
        self.assertTrue(res["rootless"])
        self.assertTrue(res["fallback_used"])
        self.assertIn("audit", res)
        audit = res["audit"]
        self.assertEqual(audit["mode"], "zero_llm_deterministic")
        self.assertFalse(audit["ollama_required"])
        self.assertFalse(audit["numeric_grounding"]["passed"])
        self.assertIn("99.5%", audit["numeric_grounding"]["ungrounded_numbers"])
        self.assertGreaterEqual(audit["readability_and_style"]["cliche_count"], 2)
        self.assertGreaterEqual(audit["uncited_claim_count"], 1)
        self.assertIn("ScribeMind Zero-LLM Editorial Audit", res["text"])


class TestCareKitMistralRsRecommendationsAndHygiene(unittest.TestCase):
    """Verifies HealthBeacon rootless runtime recommendations and strict code/policy guardrails."""

    def test_carekit_recommendations_document_mistralrs_and_ollama_zero_sudo(self):
        self.assertIn("mistral_rs", CAREKIT_AI_RUNTIME_RECOMMENDATIONS)
        self.assertIn("ollama", CAREKIT_AI_RUNTIME_RECOMMENDATIONS)
        self.assertIn("zero_llm_offline", CAREKIT_AI_RUNTIME_RECOMMENDATIONS)

        for os_name in ("Linux", "Darwin", "Windows"):
            recs = get_carekit_ai_runtime_recommendations(system_name=os_name, total_ram_gb=16.0)
            self.assertTrue(recs["ok"])
            self.assertTrue(recs["rootless_only"])
            self.assertTrue(recs["loopback_only"])
            self.assertEqual(recs["priority_order"], ["mistral_rs", "ollama", "zero_llm_offline"])

            mr = recs["runtimes"]["mistral_rs"]
            self.assertEqual(mr["license"], "MIT / Apache-2.0")
            self.assertTrue(mr["commercial_safe"])
            self.assertTrue(mr["rootless"])
            self.assertFalse(mr["requires_sudo"])
            self.assertEqual(mr["default_endpoint"], DEFAULT_MISTRALRS_ENDPOINT)
            self.assertEqual(mr["default_model"], DEFAULT_MISTRALRS_MODEL)

            for rt_id, rt in recs["runtimes"].items():
                self.assertTrue(rt["rootless"], f"{rt_id} must be rootless")
                self.assertFalse(rt["requires_sudo"], f"{rt_id} must require zero sudo")
                for cmd in rt["commands"]:
                    self.assertNotIn("sudo ", cmd.lower(), f"Forbidden sudo command for {rt_id} on {os_name}")

            md = format_carekit_ai_runtime_recommendations(recs)
            self.assertIn("mistral.rs", md)
            self.assertIn("MIT / Apache-2.0", md)
            self.assertIn("Ollama", md)
            self.assertIn("127.0.0.1:1234", md)

        # Convenience static method on OfflineAIManager
        via_mgr = OfflineAIManager.get_runtime_recommendations(system_name="Linux", total_ram_gb=16.0)
        self.assertEqual(via_mgr["runtimes"]["mistral_rs"]["default_endpoint"], DEFAULT_MISTRALRS_ENDPOINT)
        self.assertEqual(via_mgr["runtimes"]["ollama"]["default_endpoint"], DEFAULT_OLLAMA_ENDPOINT)

    def test_turbo_eco_profile_fields_thread_bounds_adaptive_ctx_and_q8_accuracy_guard(self):
        # 1. Default chapter profile on 16 GB laptop
        prof = compute_turbo_eco_profile(task_scope="chapter", available_ram_gb=16.0, cpu_count=8)
        self.assertIsInstance(prof, TurboEcoConfig)
        self.assertEqual(prof.flash_attention, "1")
        self.assertEqual(prof.kv_cache_type, "q8_0")
        self.assertEqual(prof.max_loaded_models, 1)
        self.assertEqual(prof.num_parallel, 1)
        self.assertEqual(prof.keep_alive, "3m")
        self.assertEqual(TURBO_ECO_DEFAULT_KEEP_ALIVE, "3m")
        self.assertEqual(prof.num_thread, 4)
        self.assertEqual(prof.num_ctx, 8192)
        self.assertFalse(prof.use_mapreduce)
        self.assertTrue(prof.stable_system_prefix)
        self.assertTrue(prof.rootless)
        self.assertGreaterEqual(prof.temperature, 0.15)
        self.assertLessEqual(prof.temperature, 0.25)

        # 2. Strict q8_0 accuracy guard: q4_0 and other lossy KV cache quantizations MUST raise ValueError!
        for bad_kv in ("q4_0", "q4_1", "q2_k", "fp4", "invalid"):
            with self.assertRaises(ValueError):
                TurboEcoConfig(kv_cache_type=bad_kv)

        # 3. Physical-core-safe thread bounds: max(2, min(6, (cpu_count or 4) // 2))
        expected_threads = {
            1: 2,
            2: 2,
            4: 2,
            6: 3,
            8: 4,
            10: 5,
            12: 6,
            16: 6,
            32: 6,
            64: 6,
        }
        for cpus, exp in expected_threads.items():
            p = compute_turbo_eco_profile(task_scope="chapter", available_ram_gb=16.0, cpu_count=cpus)
            self.assertEqual(p.num_thread, exp, f"cpu_count={cpus} should map to num_thread={exp}")
            self.assertGreaterEqual(p.num_thread, 2)
            self.assertLessEqual(p.num_thread, 6)

        # 4. Adaptive num_ctx across task scopes and RAM ceilings
        p_sel = compute_turbo_eco_profile(task_scope="selection", available_ram_gb=16.0, cpu_count=8)
        self.assertEqual(p_sel.num_ctx, 4096)
        self.assertFalse(p_sel.use_mapreduce)

        p_para = compute_turbo_eco_profile(task_scope="paragraph", available_ram_gb=16.0, cpu_count=8)
        self.assertEqual(p_para.num_ctx, 4096)

        p_chap = compute_turbo_eco_profile(task_scope="chapter", available_ram_gb=16.0, cpu_count=8)
        self.assertEqual(p_chap.num_ctx, 8192)

        # multi_chapter uses 16384 ONLY when RAM headroom permits (>=12 GB); tight RAM caps down to 8192/4096!
        p_multi_16 = compute_turbo_eco_profile(task_scope="multi_chapter", available_ram_gb=16.0, cpu_count=8)
        self.assertEqual(p_multi_16.num_ctx, 16384)
        self.assertFalse(p_multi_16.use_mapreduce)

        p_multi_8 = compute_turbo_eco_profile(task_scope="multi_chapter", available_ram_gb=8.0, cpu_count=8)
        self.assertEqual(p_multi_8.num_ctx, 8192)

        p_multi_4 = compute_turbo_eco_profile(task_scope="multi_chapter", available_ram_gb=4.0, cpu_count=8)
        self.assertEqual(p_multi_4.num_ctx, 4096)

        # whole_thesis engages Map-Reduce with bounded chunk context
        p_thesis = compute_turbo_eco_profile(task_scope="whole_thesis", available_ram_gb=16.0, cpu_count=8)
        self.assertTrue(p_thesis.use_mapreduce)
        self.assertEqual(p_thesis.num_ctx, 8192)

        # 5. Low analytical temperature strictly clamped to [0.15, 0.25] & stable system prefix
        self.assertAlmostEqual(
            compute_turbo_eco_profile(available_ram_gb=16.0, temperature=0.95).temperature,
            0.25,
        )
        self.assertAlmostEqual(
            compute_turbo_eco_profile(available_ram_gb=16.0, temperature=0.0).temperature,
            0.15,
        )
        sys_prompt = prof.build_system_prompt("Audit precision numbers.")
        self.assertTrue(sys_prompt.startswith(TURBO_ECO_STABLE_SYSTEM_PREFIX))
        self.assertIn("Audit precision numbers.", sys_prompt)

        # 6. LocalAIConfig.from_turbo_eco preserves safe caps without affecting default LocalAIConfig()
        cfg_te = LocalAIConfig.from_turbo_eco(task_scope="chapter", available_ram_gb=16.0, cpu_count=12)
        self.assertEqual(cfg_te.effective_num_ctx(), 8192)
        self.assertEqual(cfg_te.effective_num_threads(), 6)
        self.assertEqual(cfg_te.keep_alive, "3m")
        self.assertFalse(cfg_te.allow_remote)

        # Invalid RAM / scope values fail closed
        for bad_ram in (float("nan"), float("inf"), -4.0, 0.0, True):
            with self.assertRaises(ValueError):
                compute_turbo_eco_profile(available_ram_gb=bad_ram)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            compute_turbo_eco_profile(task_scope="invalid_scope", available_ram_gb=16.0)

    def test_turbo_eco_ollama_env_managed_runtime_and_ollama_client_live_requests(self):
        # 1. get_turbo_eco_ollama_env() is strictly rootless (never mutates os.environ!)
        os_env_before = dict(os.environ)
        te_env = get_turbo_eco_ollama_env(task_scope="chapter", available_ram_gb=16.0, cpu_count=8)
        self.assertEqual(dict(os.environ), os_env_before)
        self.assertEqual(te_env["OLLAMA_FLASH_ATTENTION"], "1")
        self.assertEqual(te_env["OLLAMA_KV_CACHE_TYPE"], "q8_0")
        self.assertEqual(te_env["OLLAMA_MAX_LOADED_MODELS"], "1")
        self.assertEqual(te_env["OLLAMA_NUM_PARALLEL"], "1")
        self.assertEqual(te_env["OLLAMA_KEEP_ALIVE"], "3m")
        self.assertEqual(te_env["OLLAMA_NUM_THREAD"], "4")
        self.assertEqual(te_env["OMP_NUM_THREADS"], "4")

        # 2. ManagedOllamaRuntime startup env always carries q8_0 + flash attention, and turbo_eco=True enables 3m + safe threads
        serve_compat = ManagedOllamaRuntime.build_airgapped_serve_env("/tmp/mw_models")
        self.assertEqual(serve_compat["OLLAMA_FLASH_ATTENTION"], "1")
        self.assertEqual(serve_compat["OLLAMA_KV_CACHE_TYPE"], "q8_0")
        self.assertEqual(serve_compat["OLLAMA_MAX_LOADED_MODELS"], "1")
        self.assertEqual(serve_compat["OLLAMA_NUM_PARALLEL"], "1")
        self.assertEqual(serve_compat["OLLAMA_KEEP_ALIVE"], "2m")  # Backwards compatibility preserved!

        serve_turbo = ManagedOllamaRuntime.build_airgapped_serve_env(
            "/tmp/mw_models",
            turbo_eco=True,
            task_scope="chapter",
            available_ram_gb=16.0,
            cpu_count=8,
        )
        self.assertEqual(serve_turbo["OLLAMA_FLASH_ATTENTION"], "1")
        self.assertEqual(serve_turbo["OLLAMA_KV_CACHE_TYPE"], "q8_0")
        self.assertEqual(serve_turbo["OLLAMA_MAX_LOADED_MODELS"], "1")
        self.assertEqual(serve_turbo["OLLAMA_NUM_PARALLEL"], "1")
        self.assertEqual(serve_turbo["OLLAMA_KEEP_ALIVE"], "3m")
        self.assertEqual(serve_turbo["OLLAMA_NUM_THREAD"], "4")

        # 3. OllamaClient live loopback request carries Turbo-Eco options (num_ctx, num_thread) + keep_alive="3m"
        ollama_reqs: List[Dict[str, Any]] = []
        srv_o, thr_o, ollama_url = _start_mock_server(_make_ollama_handler(recorded_requests=ollama_reqs))
        try:
            oc = OllamaClient(
                endpoint=ollama_url,
                task_scope="chapter",
                available_ram_gb=16.0,
                cpu_count=8,
                probe_timeout_seconds=2.0,
                timeout_seconds=5.0,
            )
            self.assertTrue(oc.is_running())
            self.assertEqual(oc.list_models(), ["smollm2:1.7b", "smollm2:360m"])

            reply = oc.generate("Verify chapter precision figures.", system_prompt="Check stats only.")
            self.assertIn("ollama reply:", reply)
            post_reqs = [r for r in ollama_reqs if r["method"] == "POST"]
            self.assertEqual(len(post_reqs), 1)
            body = post_reqs[0]["payload"]
            self.assertEqual(body["keep_alive"], "3m")
            self.assertEqual(body["options"]["num_ctx"], 8192)
            self.assertEqual(body["options"]["num_thread"], 4)
            self.assertGreaterEqual(body["options"]["temperature"], 0.15)
            self.assertLessEqual(body["options"]["temperature"], 0.25)
            self.assertTrue(body["system"].startswith(TURBO_ECO_STABLE_SYSTEM_PREFIX))

            # Adaptive selection scope sends num_ctx=4096
            oc.generate("Polish this paragraph.", task_scope="selection")
            sel_body = [r for r in ollama_reqs if r["method"] == "POST"][-1]["payload"]
            self.assertEqual(sel_body["options"]["num_ctx"], 4096)
            self.assertEqual(sel_body["keep_alive"], "3m")

            # Strict loopback SSRF guard also protects OllamaClient
            with self.assertRaises(SecurityError):
                OllamaClient(endpoint="https://api.openai.com")
            with self.assertRaises(SecurityError):
                OllamaClient(endpoint="http://192.168.1.5:11434")
            # 16 GB RAM budget guard blocks 12B model on OllamaClient
            with self.assertRaises(ValueError):
                oc.generate("Too heavy for 16 GB laptop.", model="mistral-nemo:12b")
        finally:
            _stop_mock_server(srv_o, thr_o)

    def test_owned_files_strict_ast_stdlib_and_policy_hygiene(self):
        owned = [
            "multi_writer/ai/offline_ai.py",
            "tests/test_mistralrs_backend.py",
        ]
        forbidden_qt_re = re.compile(r"\b" + "Py" + r"Qt\w*", re.IGNORECASE)
        forbidden_phi_re = re.compile(r"\b(?:" + "EG" + "AF|" + "EG" + "AN|" + "D3" + r"S)\w*", re.IGNORECASE)
        forbidden_models = (
            "".join(["q", "w", "e", "n"]),
            "".join(["d", "e", "e", "p", "s", "e", "e", "k"]),
            "".join(["b", "a", "i", "c", "h", "u", "a", "n"]),
            "".join(["c", "h", "a", "t", "g", "l", "m"]),
            "".join(["y", "i", ":"]),
        )

        for rel in owned:
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIsNone(forbidden_qt_re.search(src), f"Forbidden Qt binding token found in {rel}")
            self.assertIsNone(forbidden_phi_re.search(src), f"Forbidden clinical accession token in {rel}")
            low = src.lower()
            for tok in forbidden_models:
                self.assertNotIn(tok, low, f"Forbidden model token {tok!r} in {rel}")

            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec"), f"Forbidden {node.func.id}() in {rel}:{node.lineno}")
                if isinstance(node, ast.ExceptHandler):
                    self.assertFalse(
                        len(node.body) == 1 and isinstance(node.body[0], ast.Pass),
                        f"Silent except: pass found in {rel}:{node.lineno}",
                    )


if __name__ == "__main__":
    unittest.main()
