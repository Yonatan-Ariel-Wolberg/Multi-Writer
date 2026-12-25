"""
Multi-Writer — HealthBeacon: Rootless Structured Local Rotating Logger
==============================================================================
Module:       multi_writer.core.logging_utils
Layer:        Core — HealthBeacon Telemetry-Free Logging
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (logging, os, sys, tempfile)

Purpose:
    Provides Multi-Writer's centralized rotating local file logger and
    `log_suppressed()` helper so recoverable exceptions across persistence, UI,
    export, and ScribeMind layers are recorded cleanly instead of failing silently.

Security & Rootless Invariants:
    - Strictly rootless user-writable paths (`%LOCALAPPDATA%\\Multi-Writer\\logs`,
      `~/Library/Logs/Multi-Writer`, `~/.local/state/multi-writer`) with
      `tempfile.gettempdir()` fallback on read-only filesystems.
    - Bounded 2 MiB x 3 backup rotation, zero network telemetry, and zero raw
      manuscript prose or PHI emission.

Key Exports:
    - `get_default_log_dir`, `get_log_file_path`, `configure_logging`,
      `get_logger`, `log_suppressed`
"""

import logging
import os
import sys
import tempfile
from logging.handlers import RotatingFileHandler
from typing import Optional

_CONFIGURED_LOG_PATH: Optional[str] = None
_ROOT_LOGGER_NAME = "multi_writer"


def get_default_log_dir() -> str:
    """Resolve a rootless, user-writable directory for local Multi-Writer diagnostic logs."""
    override = os.environ.get("MULTIWRITER_LOG_DIR", "").strip()
    candidates = []
    if override:
        candidates.append(os.path.abspath(os.path.expanduser(override)))

    home = os.path.expanduser("~")
    if sys.platform.startswith("win"):
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            candidates.append(os.path.join(local_app, "Multi-Writer", "logs"))
        candidates.append(os.path.join(home, "AppData", "Local", "Multi-Writer", "logs"))
    elif sys.platform == "darwin":
        candidates.append(os.path.join(home, "Library", "Logs", "Multi-Writer"))
    else:
        xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
        if xdg_state:
            candidates.append(os.path.join(xdg_state, "multi-writer"))
        candidates.append(os.path.join(home, ".local", "state", "multi-writer"))

    candidates.append(os.path.join(tempfile.gettempdir(), "multi-writer-logs"))

    for cand in candidates:
        try:
            os.makedirs(cand, exist_ok=True)
            probe = os.path.join(cand, f".mw_log_probe_{os.getpid()}")
            with open(probe, "w", encoding="utf-8") as fh:
                fh.write("ok")
            os.unlink(probe)
            return cand
        except OSError:
            continue

    return tempfile.gettempdir()


def get_log_file_path(log_dir: Optional[str] = None) -> str:
    """Return the active rotating diagnostic log path."""
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
        return os.path.join(os.path.abspath(log_dir), "multi_writer.log")
    if _CONFIGURED_LOG_PATH:
        return _CONFIGURED_LOG_PATH
    return os.path.join(get_default_log_dir(), "multi_writer.log")


def configure_logging(
    log_dir: Optional[str] = None,
    *,
    level: int = logging.INFO,
    max_bytes: int = 2 * 1024 * 1024,
    backup_count: int = 3,
    force: bool = False,
) -> logging.Logger:
    """Configure the root `multi_writer` rotating file logger once (or re-bind when `force=True`)."""
    global _CONFIGURED_LOG_PATH
    root = logging.getLogger(_ROOT_LOGGER_NAME)
    root.setLevel(level)

    if root.handlers and not force:
        return root

    if force:
        for h in list(root.handlers):
            try:
                h.flush()
                h.close()
            except OSError:
                pass
            root.removeHandler(h)

    log_path = get_log_file_path(log_dir=log_dir)
    try:
        handler: logging.Handler = RotatingFileHandler(
            log_path,
            maxBytes=max(4096, int(max_bytes)),
            backupCount=max(1, int(backup_count)),
            encoding="utf-8",
        )
        _CONFIGURED_LOG_PATH = log_path
    except OSError:
        handler = logging.NullHandler()

    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    root.addHandler(handler)
    root.propagate = False
    return root


def get_logger(name: str = _ROOT_LOGGER_NAME) -> logging.Logger:
    """Return a child logger under `multi_writer`, lazily configuring the rotating handler."""
    root = logging.getLogger(_ROOT_LOGGER_NAME)
    if not root.handlers:
        configure_logging()
    if name == _ROOT_LOGGER_NAME or name.startswith(f"{_ROOT_LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{_ROOT_LOGGER_NAME}.{name}")


def log_suppressed(
    logger: logging.Logger,
    context: str,
    exc: BaseException,
    *,
    level: int = logging.DEBUG,
) -> None:
    """Record a recovered/suppressed exception with structured context instead of silent `pass`."""
    try:
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)
    except Exception:
        # Logging itself must never crash caller control flow
        return None
