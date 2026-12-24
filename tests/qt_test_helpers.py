"""
Shared Qt6 (PySide6 / PyQt6) Offscreen Test Lifecycle Helpers.
==============================================================
Provides deterministic singleton ``QApplication`` bootstrapping, event draining,
cross-binding ``QCloseEvent`` construction, and clean ``MultiWriterApp`` /
``QWidget`` teardown so every GUI test module can run standalone in an isolated
subprocess under BOTH real PySide6 (``QT_QPA_PLATFORM=offscreen``) and headless
stub mode (``QT_AVAILABLE=False``) without ``SIGABRT``, leaked ``QTimer``s,
dangling ``QThread``s, or modal-dialog deadlocks.
"""

from __future__ import annotations

import atexit
import gc
import os
from typing import Any

from multi_writer.ui import qt_compat

try:
    import shiboken6 as _shiboken6  # type: ignore
except ImportError:
    _shiboken6 = None

# Module-level reference keeps the singleton QApplication alive for process lifetime.
_QT_APP: Any = None
_ATEXIT_SWEEP_REGISTERED: bool = False


def _is_qt_valid(obj: Any) -> bool:
    """Return False if a PySide6 C++ object has already been deleted."""
    if obj is None:
        return False
    if _shiboken6 is not None:
        try:
            return bool(_shiboken6.isValid(obj))
        except TypeError:
            # Non-shiboken object (e.g., headless stub or unittest Mock)
            return True
    return True


def ensure_qapplication() -> Any:
    """Ensure a singleton offscreen ``QApplication`` exists when Qt is available.

    Sets ``QT_QPA_PLATFORM=offscreen`` by default, checks ``QT_AVAILABLE`` from
    ``multi_writer.ui.qt_compat``, and returns ``QApplication.instance()`` or a
    newly constructed ``QApplication(["multi-writer-test"])`` (retained in a
    module-level ref so it is never garbage-collected prematurely). Returns
    ``None`` in headless mode.
    """
    global _QT_APP, _ATEXIT_SWEEP_REGISTERED
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if not qt_compat.QT_AVAILABLE or qt_compat.QtWidgets is None:
        return None
    qapp_cls = getattr(qt_compat.QtWidgets, "QApplication", None)
    if qapp_cls is None:
        return None
    app = qapp_cls.instance()
    if app is None:
        app = qapp_cls(["multi-writer-test"])
    _QT_APP = app
    if not _ATEXIT_SWEEP_REGISTERED:
        atexit.register(sweep_orphan_qt_widgets)
        _ATEXIT_SWEEP_REGISTERED = True
    return app


def process_qt_events() -> None:
    """Drain pending Qt events and flush ``DeferredDelete`` cleanly; safe no-op in headless mode."""
    if not qt_compat.QT_AVAILABLE or qt_compat.QtWidgets is None:
        return
    qapp_cls = getattr(qt_compat.QtWidgets, "QApplication", None)
    app = qapp_cls.instance() if qapp_cls is not None else _QT_APP
    if app is None:
        app = _QT_APP
    if app is None or not hasattr(app, "processEvents"):
        return
    app.processEvents()
    qt_core = getattr(qt_compat, "QtCore", None)
    qcore = getattr(qt_core, "QCoreApplication", None) if qt_core is not None else None
    qevent = getattr(qt_core, "QEvent", None) if qt_core is not None else None
    dd_type = getattr(getattr(qevent, "Type", None), "DeferredDelete", None) if qevent is not None else None
    if qcore is not None and dd_type is not None and hasattr(qcore, "sendPostedEvents"):
        qcore.sendPostedEvents(None, dd_type)
        app.processEvents()


class FakeCloseEvent:
    """Headless ``QCloseEvent`` stand-in mirroring Qt6 ``accept/ignore/isAccepted``."""

    def __init__(self) -> None:
        self._accepted = True

    def accept(self) -> None:
        self._accepted = True

    def ignore(self) -> None:
        self._accepted = False

    def isAccepted(self) -> bool:
        return self._accepted

    @property
    def accepted(self) -> bool:
        return self._accepted

    @property
    def ignored(self) -> bool:
        return not self._accepted


def make_close_event() -> Any:
    """Return a real ``QtGui.QCloseEvent`` when Qt is available, else ``FakeCloseEvent``."""
    if qt_compat.QT_AVAILABLE and qt_compat.QtGui is not None:
        close_ev_cls = getattr(qt_compat.QtGui, "QCloseEvent", None)
        if close_ev_cls is not None:
            return close_ev_cls()
    return FakeCloseEvent()


def cleanup_widget(widget: Any) -> None:
    """Safely shut down, close, and ``deleteLater()`` a standalone Qt widget or dock."""
    if not _is_qt_valid(widget):
        return
    if hasattr(widget, "shutdown"):
        widget.shutdown()
    elif hasattr(widget, "shutdown_runtime"):
        widget.shutdown_runtime()
    if not _is_qt_valid(widget):
        return
    if hasattr(widget, "close"):
        widget.close()
    if qt_compat.QT_AVAILABLE and _is_qt_valid(widget) and hasattr(widget, "deleteLater"):
        widget.deleteLater()
    process_qt_events()


def cleanup_mainwindow(win: Any) -> None:
    """Safely stop timers, clear dirty state, release locks, shut down docks, and destroy ``MultiWriterApp``."""
    if not _is_qt_valid(win):
        return

    # 1. Stop all background timers before tearing down state
    if hasattr(win, "_stop_all_background_timers"):
        win._stop_all_background_timers()
    else:
        for timer_attr in (
            "recovery_timer",
            "save_debounce_timer",
            "split_save_debounce_timer",
            "_save_status_timer",
            "nlp_timer",
            "auto_version_timer",
        ):
            tmr = getattr(win, timer_attr, None)
            if tmr is not None and hasattr(tmr, "stop"):
                tmr.stop()

    # 2. Clear all dirty / pending write flags so close() never opens a blocking modal prompt
    if hasattr(win, "_dirty"):
        win._dirty = False
    for pending_attr in (
        "_pending_save_doc_id",
        "_pending_save_text",
        "_pending_split_save_doc_id",
        "_pending_split_save_text",
        "_docx_dirty_doc_id",
    ):
        if hasattr(win, pending_attr):
            setattr(win, pending_attr, None)
    for map_attr in ("_pending_scrivenings_edits", "_docx_latest_text"):
        mapping = getattr(win, map_attr, None)
        if isinstance(mapping, dict):
            mapping.clear()

    proj = getattr(win, "project", None)
    if proj is not None:
        if hasattr(proj, "_dirty"):
            proj._dirty = False
        if hasattr(proj, "release_lock"):
            proj.release_lock()

    for attr in ("data_studio_tab", "docx_tab", "scrivenings_tab"):
        tab = getattr(win, attr, None)
        if tab is not None and hasattr(tab, "_is_dirty"):
            tab._is_dirty = False
    chars = getattr(win, "chars_tab", None)
    if chars is not None and hasattr(chars, "_dirty_form"):
        chars._dirty_form = False

    # 3. Shut down any background QThread docks cleanly
    for dock_attr in ("assistant_dock", "local_context_dock"):
        dock = getattr(win, dock_attr, None)
        if dock is None:
            continue
        if hasattr(dock, "shutdown"):
            dock.shutdown()
        elif hasattr(dock, "shutdown_runtime"):
            dock.shutdown_runtime()

    # 4. Close, break menu-retention ref cycles, and destroy immediately via DeferredDelete
    if hasattr(win, "close"):
        win.close()
    for ret_attr, empty_val in (
        ("_retained_menus", []),
        ("_retained_menu_ids", set()),
        ("_retained_menu_bar", None),
    ):
        if hasattr(win, ret_attr):
            setattr(win, ret_attr, empty_val)
    if qt_compat.QT_AVAILABLE and hasattr(win, "deleteLater"):
        win.deleteLater()
    process_qt_events()


def _is_transient_qt_popup(widget: Any) -> bool:
    """Return True for Qt internal popup/tooltip windows (e.g. QCompleter/QComboBox popups, QMenu)."""
    qt_core = getattr(qt_compat, "QtCore", None)
    qt_ns = getattr(qt_core, "Qt", None) if qt_core is not None else None
    win_type_enum = getattr(qt_ns, "WindowType", None) if qt_ns is not None else None
    if win_type_enum is None or not callable(getattr(widget, "windowType", None)):
        return False
    wtype = widget.windowType()
    popup_types = tuple(
        t
        for t in (
            getattr(win_type_enum, "Popup", None),
            getattr(win_type_enum, "ToolTip", None),
            getattr(win_type_enum, "SplashScreen", None),
        )
        if t is not None
    )
    return wtype in popup_types


def sweep_orphan_qt_widgets() -> int:
    """Destroy any leaked parentless non-popup Qt windows between unit tests so QApplication::allWidgets() stays clean."""
    if not qt_compat.QT_AVAILABLE or qt_compat.QtWidgets is None:
        return 0
    qapp_cls = getattr(qt_compat.QtWidgets, "QApplication", None)
    app = qapp_cls.instance() if qapp_cls is not None else _QT_APP
    if app is None or not hasattr(app, "topLevelWidgets"):
        return 0
    swept = 0
    top_widgets = [w for w in list(app.topLevelWidgets()) if _is_qt_valid(w)]

    # Pass 1: hide active Qt popups/tooltips WITHOUT deleting them directly (owned by QCompleter/QComboBox/etc.)
    for w in top_widgets:
        if not _is_qt_valid(w):
            continue
        try:
            if _is_transient_qt_popup(w) and callable(getattr(w, "hide", None)):
                w.hide()
        except RuntimeError:
            continue

    # Pass 2: destroy ONLY parentless non-popup root windows/widgets (their destructors safely free owned popups/children)
    for w in top_widgets:
        if not _is_qt_valid(w):
            continue
        try:
            if callable(getattr(w, "parent", None)) and w.parent() is not None:
                continue
            if _is_transient_qt_popup(w):
                continue
            if hasattr(w, "_stop_all_background_timers") or hasattr(w, "assistant_dock"):
                cleanup_mainwindow(w)
            else:
                cleanup_widget(w)
            swept += 1
        except RuntimeError:
            # Already deleted in C++ by an earlier parent destructor
            continue
    process_qt_events()
    gc.collect()
    process_qt_events()
    return swept


def emit_button_clicked_false(btn: Any) -> None:
    """Trigger a QPushButton click delivering `clicked(bool=False)` on BOTH real PySide6 and headless stubs."""
    if qt_compat.QT_AVAILABLE and callable(getattr(btn, "click", None)):
        btn.click()
        return
    btn.clicked.emit(False)


def move_editor_cursor_to_end(editor_widget: Any) -> None:
    """Move a QTextEdit/QPlainTextEdit cursor to document end on real PySide6 (headless stubs default to end)."""
    inner = getattr(editor_widget, "editor", editor_widget)
    if inner is None or not callable(getattr(inner, "textCursor", None)):
        return
    qt_gui = getattr(qt_compat, "QtGui", None)
    qtc = getattr(qt_gui, "QTextCursor", None) if qt_gui is not None else None
    end_op = getattr(getattr(qtc, "MoveOperation", None), "End", None)
    if end_op is None:
        return
    cur = inner.textCursor()
    if callable(getattr(cur, "movePosition", None)) and callable(getattr(inner, "setTextCursor", None)):
        cur.movePosition(end_op)
        inner.setTextCursor(cur)


__all__ = [
    "ensure_qapplication",
    "process_qt_events",
    "FakeCloseEvent",
    "make_close_event",
    "cleanup_widget",
    "cleanup_mainwindow",
    "sweep_orphan_qt_widgets",
    "emit_button_clicked_false",
    "move_editor_cursor_to_end",
]
