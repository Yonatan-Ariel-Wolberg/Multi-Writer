"""
Multi-Writer — Offline Local Voice Dictation Engine
======================================================================
Module:       multi_writer.core.offline_dictation
Layer:        Core / Accessibility & Speech-to-Text
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib only (dataclasses, hashlib, hmac, importlib.util,
              os, re, shutil, subprocess, time, wave); optional local MIT
              whisper.cpp binary or MIT faster-whisper Python runtime

Purpose:
    Provides ``OfflineDictationEngine`` and ``DictationResult`` for 100%
    offline local speech-to-text transcription using MIT-licensed
    ``whisper.cpp`` (``whisper-cli``) or ``faster-whisper`` with zero cloud
    APIs, zero telemetry, zero automatic network downloads, cryptographic
    SHA-256 model verification, WAV header validation, and spoken punctuation
    post-processing.

Key Invariants & Design Notes:
    - Air-gap enforcement: strips proxy environment variables for subprocess
      execution and passes ``local_files_only=True`` to ``faster-whisper`` so
      model downloads can NEVER occur silently over the network.
    - Process safety: invokes ``whisper.cpp`` strictly via explicit argv list
      (``shell=False``) with validated language codes and bounded timeout.
    - Graceful degradation: returns structured ``DictationResult(ok=False, ...)``
      when microphone, audio recorders, models, or transcription runtimes are
      absent — never crashes in headless or air-gapped environments.
    - Zero silent ``except ...: pass`` blocks.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib
import importlib.util
import os
import re
import shutil
import subprocess
import time
import wave
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple, Union

from .logging_utils import get_logger, log_suppressed

_logger = get_logger("core.offline_dictation")

_VALID_LANG_RE = re.compile(r"^[a-zA-Z]{2,5}(?:-[a-zA-Z]{2,4})?$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")

_SPOKEN_COMMANDS: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\bnew\s+paragraph\b", re.IGNORECASE), "\n\n"),
    (re.compile(r"\bnew\s+line\b|\bnewline\b", re.IGNORECASE), "\n"),
    (re.compile(r"\bquestion\s+mark\b", re.IGNORECASE), "?"),
    (re.compile(r"\bexclamation\s+(?:mark|point)\b", re.IGNORECASE), "!"),
    (re.compile(r"\bfull\s+stop\b|\bperiod\b", re.IGNORECASE), "."),
    (re.compile(r"\bsemi[\s-]?colon\b", re.IGNORECASE), ";"),
    (re.compile(r"\bcolon\b", re.IGNORECASE), ":"),
    (re.compile(r"\bcomma\b", re.IGNORECASE), ","),
    (re.compile(r"\bopen\s+parenthes(?:is|es)\b", re.IGNORECASE), "("),
    (re.compile(r"\bclose\s+parenthes(?:is|es)\b", re.IGNORECASE), ")"),
    (re.compile(r"\bem\s+dash\b", re.IGNORECASE), " — "),
)


@dataclass
class DictationResult:
    """Structured result returned by ``OfflineDictationEngine.transcribe_wav``."""

    ok: bool
    text: str
    engine: str
    duration_ms: int
    error: str = ""
    raw_text: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _default_model_dir() -> str:
    env_dir = os.environ.get("MULTIWRITER_WHISPER_MODELS_DIR", "").strip()
    if env_dir:
        return os.path.abspath(os.path.expanduser(env_dir))
    home = os.path.expanduser("~")
    return os.path.join(home, ".local", "share", "multi-writer", "whisper-models")


def _airgap_subprocess_env() -> Dict[str, str]:
    env = os.environ.copy()
    env["NO_PROXY"] = "*"
    env["no_proxy"] = "*"
    for proxy_var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        env[proxy_var] = ""
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    return env


class OfflineDictationEngine:
    """
    Strictly offline local voice dictation adapter supporting MIT-licensed
    ``whisper.cpp`` (``whisper-cli`` / configured ``main`` binary) and
    ``faster-whisper`` local runtimes with zero cloud APIs or downloads.
    """

    def __init__(
        self,
        model_dir: Optional[Union[str, os.PathLike]] = None,
        whisper_cpp_bin: Optional[Union[str, os.PathLike]] = None,
    ) -> None:
        self.model_dir: str = (
            os.path.abspath(os.path.expanduser(os.fspath(model_dir)))
            if model_dir
            else _default_model_dir()
        )
        self._explicit_whisper_cpp_bin: Optional[str] = (
            os.path.abspath(os.path.expanduser(os.fspath(whisper_cpp_bin)))
            if whisper_cpp_bin
            else None
        )

    def _resolve_whisper_cpp_binary(self) -> Optional[str]:
        candidates: List[Optional[str]] = [
            self._explicit_whisper_cpp_bin,
            os.environ.get("MULTIWRITER_WHISPER_CPP_BIN") or os.environ.get("WHISPER_CPP_BIN"),
        ]
        for cand in candidates:
            if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
                return os.path.abspath(cand)

        for name in ("whisper-cli", "whisper-cpp"):
            found = shutil.which(name)
            if found:
                return found

        # Check whisper.cpp `main` binary only inside dedicated whisper model/install dir
        local_main = os.path.join(self.model_dir, "main")
        if os.path.isfile(local_main) and os.access(local_main, os.X_OK):
            return local_main
        return None

    @staticmethod
    def _has_faster_whisper() -> bool:
        try:
            return importlib.util.find_spec("faster_whisper") is not None
        except (ImportError, ValueError) as exc:
            log_suppressed(_logger, "faster_whisper spec probe failed", exc)
            return False

    def _discover_local_models(self) -> List[str]:
        models: List[str] = []
        if not os.path.isdir(self.model_dir):
            return models
        try:
            for entry in sorted(os.listdir(self.model_dir)):
                full = os.path.join(self.model_dir, entry)
                low = entry.lower()
                if os.path.isfile(full) and low.endswith((".bin", ".gguf")):
                    models.append(full)
                elif os.path.isdir(full) and os.path.isfile(os.path.join(full, "model.bin")):
                    models.append(full)
        except OSError as exc:
            log_suppressed(_logger, f"Failed scanning whisper model_dir {self.model_dir!r}", exc)
        return models

    def check_availability(self) -> Dict[str, Any]:
        """
        Probe local offline speech-to-text binaries, local GGML/CTranslate2 models,
        and optional local audio capture utilities. Never triggers network traffic.
        """
        whisper_cpp_path = self._resolve_whisper_cpp_binary()
        faster_whisper_avail = self._has_faster_whisper()
        local_models = self._discover_local_models()
        recorders = {
            "arecord": shutil.which("arecord"),
            "rec": shutil.which("rec"),
            "ffmpeg": shutil.which("ffmpeg"),
        }

        has_engine = bool(whisper_cpp_path or faster_whisper_avail)
        has_recorder = any(recorders.values())
        guidance: List[str] = []

        if not has_engine:
            guidance.append(
                "No offline speech-to-text engine found. Build MIT-licensed whisper.cpp "
                "('whisper-cli') and add it to PATH, or install MIT-licensed 'faster-whisper' "
                "offline in your local Python environment."
            )
        if not local_models:
            guidance.append(
                f"No local GGML/CTranslate2 model files found in {self.model_dir}. "
                "Place a verified local model file (e.g. ggml-base.en.bin) in that directory "
                "and verify its SHA-256 digest before transcribing."
            )
        if not has_recorder:
            guidance.append(
                "No local audio recorder binary (arecord, rec, ffmpeg) detected on PATH; "
                "you can still transcribe pre-recorded local .wav files directly."
            )

        return {
            "available": has_engine,
            "ready": bool(has_engine and local_models),
            "offline_only": True,
            "engines": {
                "whisper.cpp": {
                    "available": bool(whisper_cpp_path),
                    "path": whisper_cpp_path,
                    "license": "MIT",
                },
                "faster-whisper": {
                    "available": faster_whisper_avail,
                    "license": "MIT",
                },
            },
            "recorders": recorders,
            "model_dir": self.model_dir,
            "local_models": local_models,
            "guidance": guidance,
        }

    @staticmethod
    def verify_model_sha256(
        model_path: Union[str, os.PathLike],
        expected_sha256: str,
    ) -> bool:
        """
        Cryptographically verify a local model file's SHA-256 digest before loading.
        Uses constant-time digest comparison and streaming reads.
        """
        if not model_path or not expected_sha256:
            return False
        norm_expected = str(expected_sha256).strip().lower()
        if norm_expected.startswith("sha256:"):
            norm_expected = norm_expected[7:].strip()
        if not _SHA256_HEX_RE.match(norm_expected):
            return False

        path_str = os.fspath(model_path)
        if not os.path.isfile(path_str):
            return False

        h = hashlib.sha256()
        try:
            with open(path_str, "rb") as fh:
                while True:
                    chunk = fh.read(65536)
                    if not chunk:
                        break
                    h.update(chunk)
        except OSError as exc:
            log_suppressed(_logger, f"Failed reading model file for SHA-256 check: {path_str}", exc)
            return False

        return hmac.compare_digest(h.hexdigest(), norm_expected)

    @staticmethod
    def validate_wav_header(wav_path: Union[str, os.PathLike]) -> Tuple[bool, str]:
        """Validate that ``wav_path`` is an existing, readable RIFF/WAVE audio file."""
        if not wav_path:
            return False, "WAV file path is empty."
        path_str = os.fspath(wav_path)
        if not os.path.isfile(path_str):
            return False, f"WAV file not found: {path_str}"

        try:
            with open(path_str, "rb") as fh:
                header = fh.read(12)
        except OSError as exc:
            return False, f"Cannot read WAV file header: {exc}"

        if len(header) < 12 or header[0:4] != b"RIFF" or header[8:12] != b"WAVE":
            return False, "Invalid WAV header: expected RIFF/WAVE container magic bytes."

        try:
            with wave.open(path_str, "rb") as wf:
                channels = wf.getnchannels()
                rate = wf.getframerate()
                sampwidth = wf.getsampwidth()
                if channels < 1 or rate <= 0 or sampwidth < 1:
                    return False, "Invalid WAV stream parameters (channels/rate/sample width)."
        except (wave.Error, EOFError, OSError) as exc:
            return False, f"Malformed WAV stream: {exc}"

        return True, ""

    @staticmethod
    def postprocess_transcript(raw_text: str) -> str:
        """
        Clean raw speech-to-text transcripts and apply spoken formatting commands
        (``new paragraph``, ``new line``, ``period``, ``comma``, ``question mark``,
        ``exclamation mark``, ``colon``, ``semicolon``, parentheses, ``em dash``).
        """
        if not raw_text:
            return ""

        text = str(raw_text).replace("\r\n", "\n").replace("\r", "\n")
        # Strip whisper.cpp bracketed non-speech markers
        text = re.sub(r"\[(?:BLANK_AUDIO|MUSIC|SILENCE|INAUDIBLE)\]", " ", text, flags=re.IGNORECASE)

        for pattern, replacement in _SPOKEN_COMMANDS:
            text = pattern.sub(replacement, text)

        # Normalize horizontal spaces per paragraph while preserving explicit newlines
        paragraphs = re.split(r"\n{2,}", text)
        cleaned_paragraphs: List[str] = []

        for para in paragraphs:
            lines = para.split("\n")
            cleaned_lines: List[str] = []
            for ln in lines:
                s = re.sub(r"[ \t]+", " ", ln).strip()
                if not s:
                    continue
                # Remove stray space before closing punctuation
                s = re.sub(r"\s+([,.;?!:)])", r"\1", s)
                # Remove stray space right after opening parenthesis
                s = re.sub(r"\(\s+", "(", s)
                # Ensure a single space after sentence/clause punctuation when followed by word char
                s = re.sub(r"([,.;?!:])([^\s\"')\]\d.,;?!:])", r"\1 \2", s)
                # Collapse accidental duplicate punctuation like ".." or ",,"
                s = re.sub(r"([,;:])\1+", r"\1", s)
                # Normalize spaces around em dash
                s = re.sub(r"\s*—\s*", " — ", s)
                s = re.sub(r"[ \t]+", " ", s).strip()
                # Capitalize start of line and first letter after sentence-ending punctuation
                if s and s[0].isalpha():
                    s = s[0].upper() + s[1:]
                s = re.sub(
                    r"([.!?]\s+)([a-z])",
                    lambda m: m.group(1) + m.group(2).upper(),
                    s,
                )
                cleaned_lines.append(s)
            if cleaned_lines:
                cleaned_paragraphs.append("\n".join(cleaned_lines))

        return "\n\n".join(cleaned_paragraphs).strip()

    def _transcribe_with_whisper_cpp(
        self,
        bin_path: str,
        wav_abs: str,
        model_abs: str,
        language: str,
        timeout_s: int,
    ) -> Tuple[bool, str, str]:
        cmd = [
            bin_path,
            "-m",
            model_abs,
            "-f",
            wav_abs,
            "-l",
            language,
            "--no-timestamps",
        ]
        try:
            proc = subprocess.run(
                cmd,
                shell=False,
                capture_output=True,
                text=True,
                timeout=max(1, int(timeout_s)),
                check=False,
                env=_airgap_subprocess_env(),
            )
        except subprocess.TimeoutExpired:
            return False, "", f"whisper.cpp transcription timed out after {timeout_s}s."
        except OSError as exc:
            return False, "", f"Failed executing whisper.cpp binary: {exc}"

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip() or f"whisper.cpp exited with code {proc.returncode}"
            return False, "", err
        return True, (proc.stdout or "").strip(), ""

    def _transcribe_with_faster_whisper(
        self,
        wav_abs: str,
        model_abs: str,
        language: str,
    ) -> Tuple[bool, str, str]:
        if not os.path.exists(model_abs):
            return False, "", f"Local faster-whisper model path does not exist: {model_abs}"
        try:
            fw_mod = importlib.import_module("faster_whisper")
            model_cls = getattr(fw_mod, "WhisperModel")
            model = model_cls(model_abs, device="cpu", compute_type="int8", local_files_only=True)
            segments, _info = model.transcribe(wav_abs, language=language)
            raw = " ".join(str(getattr(seg, "text", "")).strip() for seg in segments if str(getattr(seg, "text", "")).strip())
            return True, raw, ""
        except Exception as exc:
            log_suppressed(_logger, "Offline faster-whisper transcription failed", exc)
            return False, "", f"faster-whisper offline execution failed: {exc}"

    def transcribe_wav(
        self,
        wav_path: Union[str, os.PathLike],
        model_path: Optional[Union[str, os.PathLike]] = None,
        language: str = "en",
        timeout_s: int = 120,
        expected_model_sha256: Optional[str] = None,
    ) -> DictationResult:
        """
        Transcribe a local RIFF/WAVE audio file strictly offline using ``whisper.cpp``
        or ``faster-whisper``. Gracefully returns ``DictationResult(ok=False, ...)``
        when binaries, models, or valid WAV inputs are absent.
        """
        t0 = time.perf_counter()

        def _elapsed_ms() -> int:
            return max(0, int(round((time.perf_counter() - t0) * 1000.0)))

        ok_wav, wav_err = self.validate_wav_header(wav_path)
        if not ok_wav:
            return DictationResult(
                ok=False,
                text="",
                engine="none",
                duration_ms=_elapsed_ms(),
                error=wav_err,
            )

        clean_lang = str(language or "en").strip()
        if not _VALID_LANG_RE.match(clean_lang):
            return DictationResult(
                ok=False,
                text="",
                engine="none",
                duration_ms=_elapsed_ms(),
                error=f"Invalid language code: {language!r}",
            )

        wav_abs = os.path.abspath(os.fspath(wav_path))
        whisper_cpp_bin = self._resolve_whisper_cpp_binary()
        faster_avail = self._has_faster_whisper()

        if not whisper_cpp_bin and not faster_avail:
            return DictationResult(
                ok=False,
                text="",
                engine="none",
                duration_ms=_elapsed_ms(),
                error=(
                    "Offline dictation unavailable: neither whisper.cpp ('whisper-cli') "
                    "nor 'faster-whisper' is installed locally."
                ),
            )

        resolved_model: Optional[str] = None
        if model_path is not None and str(model_path).strip():
            resolved_model = os.path.abspath(os.path.expanduser(os.fspath(model_path)))
        else:
            discovered = self._discover_local_models()
            if whisper_cpp_bin:
                ggml = [m for m in discovered if os.path.isfile(m)]
                resolved_model = ggml[0] if ggml else (discovered[0] if discovered else None)
            elif discovered:
                resolved_model = discovered[0]

        if not resolved_model or not os.path.exists(resolved_model):
            return DictationResult(
                ok=False,
                text="",
                engine="whisper.cpp" if whisper_cpp_bin else "faster-whisper",
                duration_ms=_elapsed_ms(),
                error=(
                    f"No local Whisper model found (checked model_path={model_path!r} and "
                    f"model_dir={self.model_dir!r}). Air-gap policy prohibits automatic downloads."
                ),
            )

        if expected_model_sha256:
            if not self.verify_model_sha256(resolved_model, expected_model_sha256):
                return DictationResult(
                    ok=False,
                    text="",
                    engine="whisper.cpp" if whisper_cpp_bin else "faster-whisper",
                    duration_ms=_elapsed_ms(),
                    error=f"Model SHA-256 verification failed for {resolved_model!r}.",
                )

        if whisper_cpp_bin and os.path.isfile(resolved_model):
            ok_run, raw_text, err = self._transcribe_with_whisper_cpp(
                whisper_cpp_bin, wav_abs, resolved_model, clean_lang, timeout_s
            )
            if not ok_run:
                return DictationResult(
                    ok=False,
                    text="",
                    engine="whisper.cpp",
                    duration_ms=_elapsed_ms(),
                    error=err,
                )
            processed = self.postprocess_transcript(raw_text)
            return DictationResult(
                ok=True,
                text=processed,
                raw_text=raw_text,
                engine="whisper.cpp",
                duration_ms=_elapsed_ms(),
                error="",
            )

        if faster_avail:
            ok_run, raw_text, err = self._transcribe_with_faster_whisper(
                wav_abs, resolved_model, clean_lang
            )
            if not ok_run:
                return DictationResult(
                    ok=False,
                    text="",
                    engine="faster-whisper",
                    duration_ms=_elapsed_ms(),
                    error=err,
                )
            processed = self.postprocess_transcript(raw_text)
            return DictationResult(
                ok=True,
                text=processed,
                raw_text=raw_text,
                engine="faster-whisper",
                duration_ms=_elapsed_ms(),
                error="",
            )

        return DictationResult(
            ok=False,
            text="",
            engine="none",
            duration_ms=_elapsed_ms(),
            error="No compatible local model + offline dictation engine pair available.",
        )


__all__ = [
    "DictationResult",
    "OfflineDictationEngine",
]
