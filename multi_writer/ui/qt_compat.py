"""
Multi-Writer — Studio Shell: Centralized LGPLv3 PySide6-First Qt Compatibility
==============================================================================
Module:       multi_writer.ui.qt_compat
Layer:        Desktop UI — Commercial-Safe Qt6 Binding Bridge
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`importlib`, `os`); optional `PySide6` (LGPLv3)

Purpose:
    Centralizes all Qt6 imports, `Signal`/`Slot` normalization, binding
    license introspection (`is_commercial_safe_qt`), and offscreen WebEngine
    safety guards (`can_use_webengine`) so the entire desktop studio runs
    seamlessly on LGPLv3 `PySide6` or pure headless CLI/CI environments.

Security & Rootless Invariants:
    - Resolves commercial-safe LGPLv3 `PySide6` first (dynamically linked in
      `--onedir` distributions) and falls back cleanly to pure-Python headless
      signal/slot descriptors when Qt is absent.
    - Blocks Chromium `QWebEngineView` under offscreen/minimal QPA platforms
      or `MW_DISABLE_WEBENGINE=1` to prevent headless GPU/sandbox crashes.

Key Exports:
    - `QtWidgets`, `QtCore`, `QtGui`, `QtWebEngineWidgets`, `QtWebEngineCore`,
      `Signal`, `pyqtSignal`, `Slot`, `pyqtSlot`, `QT_AVAILABLE`,
      `PYQT_AVAILABLE`, `WEBENGINE_AVAILABLE`, `QT_BINDING`, `QT_LICENSE`,
      `detect_qt_binding`, `is_offscreen_webengine_blocked`
"""

from __future__ import annotations

import importlib
import logging
import os
from typing import Any, Callable, Dict, List, Mapping, Optional

try:
    from ..core.logging_utils import get_logger, log_suppressed
except ImportError:
    def get_logger(name: str = "ui.qt_compat") -> logging.Logger:
        return logging.getLogger(name)

    def log_suppressed(logger: logging.Logger, context: str, exc: BaseException, *, level: int = logging.DEBUG) -> None:
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)

_logger = get_logger("ui.qt_compat")

_OFFSCREEN_PLATFORMS = frozenset({"offscreen", "minimal", "minimalegl"})


class _HeadlessBoundSignal:
    """Pure-Python bound signal instance for headless execution."""

    def __init__(self) -> None:
        self._callbacks: List[Callable[..., Any]] = []

    def connect(self, callback: Callable[..., Any]) -> None:
        if callable(callback) and callback not in self._callbacks:
            self._callbacks.append(callback)

    def disconnect(self, callback: Optional[Callable[..., Any]] = None) -> None:
        if callback is None:
            self._callbacks.clear()
        elif callback in self._callbacks:
            self._callbacks.remove(callback)

    def emit(self, *args: Any, **kwargs: Any) -> None:
        for cb in list(self._callbacks):
            cb(*args, **kwargs)


class _HeadlessSignalDescriptor:
    """Per-instance signal descriptor matching PySide6 Signal / PyQt6 pyqtSignal semantics."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._arg_types = args
        self._attr_name = f"_mw_signal_{id(self)}"
        self._direct = _HeadlessBoundSignal()

    def __set_name__(self, owner: Any, name: str) -> None:
        self._attr_name = f"_mw_signal_{name}_{id(self)}"

    def __get__(self, instance: Any, owner: Any = None) -> Any:
        if instance is None:
            return self
        bound = instance.__dict__.get(self._attr_name)
        if bound is None:
            bound = _HeadlessBoundSignal()
            instance.__dict__[self._attr_name] = bound
        return bound

    def connect(self, callback: Callable[..., Any]) -> None:
        self._direct.connect(callback)

    def disconnect(self, callback: Optional[Callable[..., Any]] = None) -> None:
        self._direct.disconnect(callback)

    def emit(self, *args: Any, **kwargs: Any) -> None:
        self._direct.emit(*args, **kwargs)


def _headless_signal(*args: Any, **kwargs: Any) -> _HeadlessSignalDescriptor:
    """Headless drop-in factory for Signal / pyqtSignal."""
    return _HeadlessSignalDescriptor(*args, **kwargs)


def _headless_slot(*args: Any, **kwargs: Any) -> Callable[..., Any]:
    """Headless drop-in decorator for Slot / pyqtSlot supporting both @Slot and @Slot(...)."""
    if len(args) == 1 and callable(args[0]) and not isinstance(args[0], type) and not kwargs:
        return args[0]

    def _decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        return func

    return _decorator


def _try_import_optional(import_fn: Callable[[str], Any], module_name: str) -> Optional[Any]:
    try:
        return import_fn(module_name)
    except ImportError:
        return None


def detect_qt_binding(import_fn: Callable[[str], Any] = importlib.import_module) -> Dict[str, Any]:
    """
    Attempts to load Qt bindings strictly in PySide6 (LGPLv3) -> PyQt6 (GPLv3) -> headless order.
    Returns a normalized dictionary of modules, Signal/Slot symbols, and license metadata.
    """
    # 1. Preferred: Official PySide6 (LGPLv3 — commercial-safe with dynamic linking)
    try:
        qt_widgets = import_fn("PySide6.QtWidgets")
        qt_core = import_fn("PySide6.QtCore")
        qt_gui = import_fn("PySide6.QtGui")
        qt_webengine_widgets = _try_import_optional(import_fn, "PySide6.QtWebEngineWidgets")
        qt_webengine_core = _try_import_optional(import_fn, "PySide6.QtWebEngineCore")
        sig = getattr(qt_core, "Signal", None) or getattr(qt_core, "pyqtSignal", _headless_signal)
        slt = getattr(qt_core, "Slot", None) or getattr(qt_core, "pyqtSlot", _headless_slot)
        return {
            "QtWidgets": qt_widgets,
            "QtCore": qt_core,
            "QtGui": qt_gui,
            "QtWebEngineWidgets": qt_webengine_widgets,
            "QtWebEngineCore": qt_webengine_core,
            "Signal": sig,
            "pyqtSignal": sig,
            "Slot": slt,
            "pyqtSlot": slt,
            "QT_AVAILABLE": True,
            "PYQT_AVAILABLE": True,
            "WEBENGINE_AVAILABLE": qt_webengine_widgets is not None,
            "QT_BINDING": "PySide6",
            "QT_LICENSE": "LGPLv3",
        }
    except ImportError as exc:
        log_suppressed(_logger, "PySide6 binding unavailable; checking fallback Qt binding", exc)

    # 2. Fallback: Legacy developer PyQt6 (GPLv3)
    try:
        qt_widgets = import_fn("PyQt6.QtWidgets")
        qt_core = import_fn("PyQt6.QtCore")
        qt_gui = import_fn("PyQt6.QtGui")
        qt_webengine_widgets = _try_import_optional(import_fn, "PyQt6.QtWebEngineWidgets")
        qt_webengine_core = _try_import_optional(import_fn, "PyQt6.QtWebEngineCore")
        sig = getattr(qt_core, "pyqtSignal", None) or getattr(qt_core, "Signal", _headless_signal)
        slt = getattr(qt_core, "pyqtSlot", None) or getattr(qt_core, "Slot", _headless_slot)
        return {
            "QtWidgets": qt_widgets,
            "QtCore": qt_core,
            "QtGui": qt_gui,
            "QtWebEngineWidgets": qt_webengine_widgets,
            "QtWebEngineCore": qt_webengine_core,
            "Signal": sig,
            "pyqtSignal": sig,
            "Slot": slt,
            "pyqtSlot": slt,
            "QT_AVAILABLE": True,
            "PYQT_AVAILABLE": True,
            "WEBENGINE_AVAILABLE": qt_webengine_widgets is not None,
            "QT_BINDING": "PyQt6",
            "QT_LICENSE": "GPLv3",
        }
    except ImportError as exc:
        log_suppressed(_logger, "Fallback Qt binding unavailable; entering headless mode", exc)

    # 3. Clean Headless Mode (CLI / CI / non-GUI servers)
    return {
        "QtWidgets": None,
        "QtCore": None,
        "QtGui": None,
        "QtWebEngineWidgets": None,
        "QtWebEngineCore": None,
        "Signal": _headless_signal,
        "pyqtSignal": _headless_signal,
        "Slot": _headless_slot,
        "pyqtSlot": _headless_slot,
        "QT_AVAILABLE": False,
        "PYQT_AVAILABLE": False,
        "WEBENGINE_AVAILABLE": False,
        "QT_BINDING": "headless",
        "QT_LICENSE": "none",
    }


_RESOLVED = detect_qt_binding()

QtWidgets: Any = _RESOLVED["QtWidgets"]
QtCore: Any = _RESOLVED["QtCore"]
QtGui: Any = _RESOLVED["QtGui"]
QtWebEngineWidgets: Any = _RESOLVED["QtWebEngineWidgets"]
QtWebEngineCore: Any = _RESOLVED["QtWebEngineCore"]

Signal: Any = _RESOLVED["Signal"]
pyqtSignal: Any = _RESOLVED["pyqtSignal"]
Slot: Any = _RESOLVED["Slot"]
pyqtSlot: Any = _RESOLVED["pyqtSlot"]

QT_AVAILABLE: bool = bool(_RESOLVED["QT_AVAILABLE"])
PYQT_AVAILABLE: bool = bool(_RESOLVED["PYQT_AVAILABLE"])
WEBENGINE_AVAILABLE: bool = bool(_RESOLVED["WEBENGINE_AVAILABLE"])
QT_BINDING: str = str(_RESOLVED["QT_BINDING"])
QT_LICENSE: str = str(_RESOLVED["QT_LICENSE"])


def is_offscreen_webengine_blocked(env: Optional[Mapping[str, str]] = None) -> bool:
    """
    Returns True when QtWebEngineView instantiation must be bypassed to prevent
    Chromium GPU/sandbox crashes in headless CI or offscreen QPA sessions.
    """
    source = os.environ if env is None else env
    # Chromium's embedded renderer crashes or hangs under offscreen/minimal QPA plugins
    qpa = str(source.get("QT_QPA_PLATFORM", "") or "").strip().lower()
    if qpa in _OFFSCREEN_PLATFORMS:
        return True
    # Explicit opt-out escape hatch for constrained VMs or remote X11 sessions
    disable_flag = str(source.get("MW_DISABLE_WEBENGINE", "") or "").strip().lower()
    if disable_flag in ("1", "true", "yes", "on"):
        return True
    return False


def can_use_webengine(env: Optional[Mapping[str, str]] = None) -> bool:
    """Returns True only when QtWebEngineWidgets is installed AND not blocked by offscreen QPA."""
    return bool(WEBENGINE_AVAILABLE and QtWebEngineWidgets is not None and not is_offscreen_webengine_blocked(env))


def is_commercial_safe_binding() -> bool:
    """Returns True for LGPLv3 dynamic-linked PySide6 or headless mode (False for GPLv3 PyQt6)."""
    return QT_LICENSE in ("LGPLv3", "none")


def get_direct_child_menus(container: Any) -> list:
    """Return direct child QMenus of a QMenuBar or QMenu safely across PySide6 6.10+ & headless stubs.

    Avoids calling ``QAction.menu()`` on real PySide6 where PySide6 6.10's shiboken wrapper
    marks the returned QMenu as Python-owned and deletes live C++ menus on garbage collection.
    """
    if container is None:
        return []
    if hasattr(container, "_menus"):
        return list(container._menus)
    if hasattr(container, "_submenus"):
        return list(container._submenus)
    if QT_AVAILABLE and QtWidgets is not None and callable(getattr(container, "children", None)):
        qmenu_cls = getattr(QtWidgets, "QMenu", None)
        if qmenu_cls is not None:
            return [
                c
                for c in container.children()
                if isinstance(c, qmenu_cls)
                and str(c.title() if callable(getattr(c, "title", None)) else "").strip()
            ]
    if callable(getattr(container, "actions", None)):
        out = []
        for act in container.actions():
            menu_fn = getattr(act, "menu", None)
            if callable(menu_fn):
                sub = menu_fn()
                if sub is not None:
                    out.append(sub)
        return out
    return []


def get_qt_binding_info() -> Dict[str, Any]:
    """Returns structured diagnostic metadata for the active Qt binding and license."""
    return {
        "binding": QT_BINDING,
        "license": QT_LICENSE,
        "qt_available": QT_AVAILABLE,
        "webengine_available": WEBENGINE_AVAILABLE,
        "offscreen_webengine_blocked": is_offscreen_webengine_blocked(),
        "can_use_webengine": can_use_webengine(),
        "commercial_safe": is_commercial_safe_binding(),
    }


__all__ = [
    "QtWidgets",
    "QtCore",
    "QtGui",
    "QtWebEngineWidgets",
    "QtWebEngineCore",
    "Signal",
    "pyqtSignal",
    "Slot",
    "pyqtSlot",
    "QT_AVAILABLE",
    "PYQT_AVAILABLE",
    "WEBENGINE_AVAILABLE",
    "QT_BINDING",
    "QT_LICENSE",
    "detect_qt_binding",
    "is_offscreen_webengine_blocked",
    "can_use_webengine",
    "is_commercial_safe_binding",
    "get_direct_child_menus",
    "get_qt_binding_info",
]
