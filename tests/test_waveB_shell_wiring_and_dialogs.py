"""
Wave B Shell Wiring, Studio Dialogs, CompileDialog Async, AssistantDock Safety
& 3-Theme Parity Regression Suite.

Covers every Wave B shell/dialog/AI fix and P0/P1 audit finding:
- P0 #14: AntigravityDock Cloud/Offline QThread retirement & _retired_workers cleanup,
  _on_skill_finished() insert enablement, compact collapsible layout, LocalContextDock &
  AntigravityDock shutdown() invoked from MainWindow.closeEvent().
- P0 #12: WordFrequencyDialog btn_refresh.clicked(False) preserves top-30 analysis.
- KnowledgeGraphDialog QtSvg fallback when QWebEngineView is unavailable.
- P1 CompileDialog: async _CompileWorker QThread lifecycle + blocking=True path,
  typst_compile_pdf / epub_style / epub_drop_caps / slide_theme options, user output
  path preservation on format change, degraded LaTeX->DOCX fallback warning surfacing.
- CommandPaletteDialog: single execution on double-click + Up/Down/Return/Escape
  keyboard navigation via eventFilter + headless QListWidget.currentRow().
- Theme QSS polish: visible QCheckBox/QRadioButton checked indicators & QComboBox
  down-arrow across Light, Dark, and Book Sepia, plus 3-theme Sepia parity across all
  studio dialogs, CompileDialog, CustomSkillDialog, BinderTreeWidget, and InspectorPanel.
- Full shell signal wiring: ref_tab.set_project() on startup/new/open, all 9+ signals,
  Data Studio single non-hijacking plot insert seam, dirty flushes on save/compile/export,
  export error handling, diff_tab.refresh_sources(), Menu Bar Wave 5 entries & deduplication,
  main_window.py < 4,500 LOC, and zero silent `except ...: pass`.
"""

import ast
import os
import pathlib
import shutil
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from multi_writer.core.project import MultiWriterProject
from tests.qt_test_helpers import emit_button_clicked_false
from multi_writer.ui import (
    assistant_pane as assistant_pane_mod,
    command_palette as command_palette_mod,
    compile_dialog as compile_dialog_mod,
    headless_qt as headless_qt_mod,
    main_window as main_window_mod,
    qt_compat as qt_compat_mod,
    studio_dialogs as studio_dialogs_mod,
    theme as theme_mod,
)
from multi_writer.scrivener import binder as binder_mod, inspector as inspector_mod
from tests.qt_test_helpers import (
    cleanup_mainwindow,
    cleanup_widget,
    ensure_qapplication,
    make_close_event,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _ensure_qt_app() -> object:
    return ensure_qapplication()


class _InMemorySettings:
    def __init__(self, initial=None):
        self._store = dict(initial or {})

    def value(self, key, defaultValue=None, *a, **k):
        return self._store.get(key, defaultValue)

    def setValue(self, key, val):
        self._store[key] = val

    def sync(self):
        pass


class _FakeKeyEvent:
    def __init__(self, key_code: int, ev_type: int = None):
        self._key = key_code
        if ev_type is None:
            qev = getattr(headless_qt_mod, "QEvent", None)
            ev_type = getattr(getattr(qev, "Type", None), "KeyPress", 6) if qev is not None else 6
        self._type = ev_type

    def type(self):
        return self._type

    def key(self):
        return self._key


class _FakeSignal:
    def __init__(self):
        self._cbs = []

    def connect(self, cb):
        self._cbs.append(cb)

    def emit(self, *args, **kwargs):
        for cb in list(self._cbs):
            cb(*args, **kwargs)


class _FakeRunningWorker:
    """Deterministic fake QThread worker for verifying thread retirement, cleanup, and shutdown."""

    def __init__(self):
        self.finished = _FakeSignal()
        self.error = _FakeSignal()
        self.worker_stopped = _FakeSignal()
        self._running = True
        self.cancelled = False
        self.wait_calls = []

    def isRunning(self) -> bool:
        return self._running

    def cancel(self) -> None:
        self.cancelled = True

    def wait(self, msecs: int = 0) -> bool:
        self.wait_calls.append(msecs)
        self._running = False
        return True

    def complete_now(self, payload=None) -> None:
        self._running = False
        if payload is not None:
            self.finished.emit(payload)
        self.worker_stopped.emit()


def _make_isolated_window(project_dir: str, settings_store=None):
    mem_settings = _InMemorySettings(settings_store)
    with mock.patch.object(
        main_window_mod.MultiWriterApp,
        "_create_settings",
        staticmethod(lambda: mem_settings),
    ), mock.patch.object(main_window_mod.QMessageBox, "question"), \
         mock.patch.object(main_window_mod.QMessageBox, "information"), \
         mock.patch.object(main_window_mod.QMessageBox, "warning"):
        win = main_window_mod.MultiWriterApp(project_path=project_dir)
    return win, mem_settings


def _make_key_event(key_code: int):
    if qt_compat_mod.QT_AVAILABLE and qt_compat_mod.QtGui is not None and qt_compat_mod.QtCore is not None:
        qkey_ev = getattr(qt_compat_mod.QtGui, "QKeyEvent", None)
        qev = getattr(qt_compat_mod.QtCore, "QEvent", None)
        qt_ns = getattr(qt_compat_mod.QtCore, "Qt", None)
        if qkey_ev is not None and qev is not None and qt_ns is not None:
            return qkey_ev(qev.Type.KeyPress, key_code, qt_ns.KeyboardModifier.NoModifier)
    return _FakeKeyEvent(key_code)


def _cleanup_window(win):
    cleanup_mainwindow(win)


class TestWaveBAssistantDockAndLocalContextSafety(unittest.TestCase):
    """P0 #14: Cloud/Offline QThread retirement, leak cleanup, skill insert, layout & shutdown."""

    @classmethod
    def setUpClass(cls):
        _ensure_qt_app()

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="mw_wb_ai_")
        self.project = MultiWriterProject(self.temp_dir)
        self.project.initialize_new(title="Wave B AI Study", template="empty")
        ms = self.project.add_item("Manuscript", item_type="folder")
        self.ch1 = self.project.add_item("Chapter 1", item_type="text", parent_id=ms.id)
        self.project.save_text(self.ch1.id, "# Chapter 1\n\nDr. Elena Vance analyzed CNV calls in Johannesburg.")
        self.project.save()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_cloud_ai_worker_retired_and_cleaned_up_without_sigabrt_or_leak(self):
        with mock.patch.object(assistant_pane_mod.ManagedOllamaRuntime, "is_daemon_running", return_value=False), \
             mock.patch.object(assistant_pane_mod.ManagedOllamaRuntime, "find_ollama_binary", return_value=None):
            dock = assistant_pane_mod.AntigravityDock()
        try:
            # Enable opt-in Cloud mode with in-memory key
            dock.chk_allow_cloud.setChecked(True)
            dock._session_api_key = "test-session-key"

            prior_worker = _FakeRunningWorker()
            dock.worker = prior_worker

            created_workers = []

            def _fake_cloud_ctor(prompt, text, api_key):
                w = _FakeRunningWorker()
                w.start = lambda: None
                created_workers.append(w)
                return w

            with mock.patch.object(
                assistant_pane_mod.QMessageBox,
                "question",
                return_value=assistant_pane_mod.QMessageBox.StandardButton.Yes,
            ), mock.patch.object(
                assistant_pane_mod, "AntigravityReviewWorker", side_effect=_fake_cloud_ctor
            ):
                dock.run_review("Sample draft text for Cloud review.")

            self.assertTrue(prior_worker.cancelled, "Running prior worker must be cooperatively cancelled")
            self.assertIn(prior_worker, dock._retired_workers, "Prior running worker must be retained in _retired_workers")
            self.assertEqual(len(created_workers), 1)
            self.assertIs(dock.worker, created_workers[0])

            # Once retired worker completes, it must be removed from _retired_workers (no leak!)
            prior_worker.complete_now("stale response")
            self.assertNotIn(prior_worker, dock._retired_workers)
            # Stale response from retired worker must NOT overwrite chat_display / last_assistant_response
            self.assertEqual(dock.last_assistant_response, "")

            # Shutdown gracefully cancels and waits on active worker
            dock.shutdown(timeout_ms=1500)
            self.assertTrue(created_workers[0].cancelled)
            self.assertEqual(created_workers[0].wait_calls, [1500])
            self.assertEqual(dock._retired_workers, [])
        finally:
            dock.shutdown()

    def test_qthread_cleanup_waits_and_retains_still_running_workers_and_action_btn_compact(self):
        with mock.patch.object(assistant_pane_mod.ManagedOllamaRuntime, "is_daemon_running", return_value=False), \
             mock.patch.object(assistant_pane_mod.ManagedOllamaRuntime, "find_ollama_binary", return_value=None):
            dock = assistant_pane_mod.AntigravityDock()
        try:
            # 1. Worker emitting worker_stopped while still isRunning(): wait(500) called & cleared once stopped
            w_finishing = _FakeRunningWorker()
            dock._retired_workers.append(w_finishing)
            dock._cleanup_retired_worker(w_finishing)
            self.assertEqual(w_finishing.wait_calls, [500])
            self.assertNotIn(w_finishing, dock._retired_workers)

            # 2. Stubborn worker still running after wait(500) MUST remain retained in _retired_workers (no SIGABRT!)
            w_stuck = _FakeRunningWorker()
            w_stuck.wait = lambda msecs=0: (w_stuck.wait_calls.append(msecs) or False)
            dock._retired_workers.append(w_stuck)
            dock._cleanup_retired_worker(w_stuck)
            self.assertEqual(w_stuck.wait_calls, [500])
            self.assertIn(w_stuck, dock._retired_workers)
            w_stuck._running = False
            dock._cleanup_retired_worker(w_stuck)
            self.assertNotIn(w_stuck, dock._retired_workers)

            # 3. _on_action_finished restores compact "🚀 Start AI" label
            dock._on_action_finished(True, "Ready")
            self.assertEqual(dock.btn_start_ai.text(), "🚀 Start AI")
        finally:
            dock.shutdown()

        # 4. LocalContextDock._cleanup_worker also waits cleanly and retains still-running workers
        ctx_dock = assistant_pane_mod.LocalContextDock()
        ctx_w = _FakeRunningWorker()
        ctx_dock._retired_workers.append(ctx_w)
        ctx_dock._cleanup_worker(ctx_w)
        self.assertEqual(ctx_w.wait_calls, [500])
        self.assertNotIn(ctx_w, ctx_dock._retired_workers)

    def test_skill_finished_enables_insert_button_and_compact_controls_toggle(self):
        with mock.patch.object(assistant_pane_mod.ManagedOllamaRuntime, "is_daemon_running", return_value=False), \
             mock.patch.object(assistant_pane_mod.ManagedOllamaRuntime, "find_ollama_binary", return_value=None):
            dock = assistant_pane_mod.AntigravityDock()
        try:
            dock.set_project_provider(lambda: {"project": self.project, "active_doc_id": self.ch1.id})

            # Compact controls scroll drawer + non-overflowing Eco checkbox label
            self.assertTrue(hasattr(dock, "controls_scroll"))
            self.assertTrue(hasattr(dock, "btn_toggle_controls"))
            self.assertLessEqual(len(dock.chk_eco_cpu.text()), 18)
            self.assertFalse(dock.toggle_controls_section(False))
            self.assertTrue(dock.controls_scroll.isHidden())
            self.assertTrue(dock.toggle_controls_section(True))
            self.assertFalse(dock.controls_scroll.isHidden())

            # _on_skill_finished must populate last_assistant_response and enable btn_insert_ai
            self.assertFalse(dock.btn_insert_ai.isEnabled())
            fake_res = types.SimpleNamespace(
                source="heuristic_engine",
                data={"skill_id": "academic_rigor_style", "skill_name": "Academic Rigor", "feedback": "Tighten passive voice."},
                error_message="",
            )
            dock._on_skill_finished(fake_res)
            self.assertIn("Tighten passive voice.", dock.last_assistant_response)
            self.assertTrue(dock.btn_insert_ai.isEnabled())

            # CustomSkillDialog Sepia parity
            cdlg = assistant_pane_mod.CustomSkillDialog(self.temp_dir, dark=False, mode="sepia")
            self.assertEqual(cdlg._theme_mode, "sepia")
            self.assertIn(theme_mod.SEPIA_TOKENS["surface"], cdlg.styleSheet())
            self.assertIn(theme_mod.SEPIA_TOKENS["input_bg"], cdlg.txt_name.styleSheet())
        finally:
            dock.shutdown()

    def test_local_context_dock_shutdown_waits_and_cleans_workers(self):
        dock = assistant_pane_mod.LocalContextDock()
        w1 = _FakeRunningWorker()
        w2 = _FakeRunningWorker()
        dock._worker = w1
        dock._retired_workers.append(w2)

        dock.shutdown(timeout_ms=1200)
        self.assertTrue(w1.cancelled)
        self.assertTrue(w2.cancelled)
        self.assertEqual(w1.wait_calls, [1200])
        self.assertEqual(w2.wait_calls, [1200])
        self.assertIsNone(dock._worker)
        self.assertEqual(dock._retired_workers, [])


class TestWaveBStudioDialogsAndSvgFallback(unittest.TestCase):
    """P0 #12 WordFrequencyDialog clicked(False), KnowledgeGraph SVG fallback & Book Sepia parity."""

    @classmethod
    def setUpClass(cls):
        _ensure_qt_app()

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="mw_wb_dlg_")
        self.project = MultiWriterProject(self.temp_dir)
        self.project.initialize_new(title="Wave B Dialogs Study", template="empty")
        ms = self.project.add_item("Manuscript", item_type="folder")
        self.ch1 = self.project.add_item("Chapter 1", item_type="text", parent_id=ms.id)
        self.ch2 = self.project.add_item("Chapter 2", item_type="text", parent_id=ms.id)
        self.project.save_text(
            self.ch1.id,
            "# Chapter 1\n\n"
            "Genomics cohort variant discovery pipeline links [[Chapter 2]]. "
            "Genomics cohort variant sequencing analysis variant discovery.",
        )
        self.project.save_text(self.ch2.id, "# Chapter 2\n\nFollow-up cohort sequencing results.")
        self.project.save()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_word_frequency_btn_refresh_clicked_false_preserves_top_words(self):
        dlg = studio_dialogs_mod.WordFrequencyDialog(self.project, dark=False, mode="sepia")
        initial_top = list(dlg.last_analysis.get("top_words", []))
        self.assertGreater(len(initial_top), 0)

        # Simulate real Qt QPushButton.clicked(bool=False) emission!
        emit_button_clicked_false(dlg.btn_refresh)
        after_top = list(dlg.last_analysis.get("top_words", []))
        self.assertEqual(len(after_top), len(initial_top))
        self.assertGreater(len(after_top), 0, "btn_refresh.clicked(False) must NOT pass top_n=0")

        # Verify Book Sepia styling applied
        self.assertEqual(dlg._theme_mode, "sepia")
        self.assertIn(theme_mod.SEPIA_TOKENS["surface"], dlg.styleSheet())
        self.assertIn(theme_mod.SEPIA_TOKENS["bg"], dlg.last_html)

    def test_knowledge_graph_svg_fallback_uses_qtsvg_when_available(self):
        loaded_svgs = []

        class _MockSvgWidget(headless_qt_mod.QWidget):
            def load(self, data):
                loaded_svgs.append(data)

        with mock.patch.object(studio_dialogs_mod, "can_use_webengine", return_value=False), \
             mock.patch.object(studio_dialogs_mod, "QTSVG_AVAILABLE", True), \
             mock.patch.object(studio_dialogs_mod, "QSvgWidget", _MockSvgWidget):
            kg_dlg = studio_dialogs_mod.KnowledgeGraphDialog(
                self.project, initial_mode="graph", dark=False, theme_mode="sepia"
            )
            self.assertFalse(kg_dlg._uses_webengine)
            self.assertEqual(kg_dlg.viewer._render_backend, "qtsvg_widget")
            self.assertGreaterEqual(len(loaded_svgs), 1)
            svg_payload = loaded_svgs[-1]
            if isinstance(svg_payload, bytes):
                self.assertIn(b"<svg", svg_payload.lower())
            else:
                self.assertIn("<svg", str(svg_payload).lower())
            self.assertIn(theme_mod.SEPIA_TOKENS["surface"], kg_dlg.styleSheet())

    def test_all_studio_dialogs_binder_and_inspector_accept_sepia_mode(self):
        sepia_surface = theme_mod.SEPIA_TOKENS["surface"]
        sepia_input = theme_mod.SEPIA_TOKENS["input_bg"]

        dialogs = [
            studio_dialogs_mod.SnowflakeWizardDialog(self.project, dark=False, mode="sepia"),
            studio_dialogs_mod.KnowledgeGraphDialog(self.project, dark=False, theme_mode="sepia"),
            studio_dialogs_mod.ChronologyTimelineDialog(self.project, dark=False, mode="sepia"),
            studio_dialogs_mod.WordFrequencyDialog(self.project, dark=False, mode="sepia"),
            studio_dialogs_mod.ReviewCommentsDialog(self.project, doc_id=self.ch1.id, dark=False, mode="sepia"),
            studio_dialogs_mod.ReadabilityLinterDialog(self.project, text="Sample prose.", dark=False, mode="sepia"),
            studio_dialogs_mod.DeadlineSchedulerDialog(self.project, dark=False, mode="sepia"),
        ]
        for dlg in dialogs:
            self.assertEqual(dlg._theme_mode, "sepia", f"{type(dlg).__name__} did not store sepia mode")
            ss = dlg.styleSheet()
            self.assertTrue(
                sepia_surface in ss or sepia_input in ss,
                f"{type(dlg).__name__} stylesheet missing Sepia parchment tokens",
            )

        binder = binder_mod.BinderTreeWidget()
        binder.apply_theme(False, mode="sepia")
        self.assertEqual(binder._theme_mode, "sepia")
        self.assertIn(sepia_surface, binder.styleSheet())

        insp = inspector_mod.InspectorPanel()
        insp.apply_theme(False, mode="sepia")
        self.assertEqual(insp._theme_mode, "sepia")
        self.assertIn(sepia_surface, insp.styleSheet())


class TestWaveBCommandPaletteUx(unittest.TestCase):
    """CommandPalette single execution on double-click + keyboard arrow navigation."""

    @classmethod
    def setUpClass(cls):
        _ensure_qt_app()

    def test_double_click_executes_once_and_keyboard_navigation_works(self):
        calls = []
        cmds = [
            {"id": "cmd:a", "category": "Write", "label": "Alpha Action", "callback": lambda: calls.append("a")},
            {"id": "cmd:b", "category": "Plan", "label": "Beta Action", "callback": lambda: calls.append("b")},
            {"id": "cmd:c", "category": "Tools", "label": "Gamma Action", "callback": lambda: calls.append("c")},
        ]
        dlg = command_palette_mod.CommandPaletteDialog(cmds, dark=False, mode="sepia")
        self.assertEqual(dlg.results_list.currentRow(), 0)

        # Simulate Qt6 double-click emitting BOTH itemDoubleClicked and itemActivated!
        first_item = dlg.results_list.item(0)
        dlg.results_list.itemDoubleClicked.emit(first_item)
        if hasattr(dlg.results_list, "itemActivated"):
            dlg.results_list.itemActivated.emit(first_item)
        self.assertEqual(calls, ["a"], "Double-click must execute selected command ONCE, never twice")

        # Keyboard Down -> Down -> Up lands on row 1 ("Beta Action"), then Return executes "b"
        qt_key = getattr(headless_qt_mod.Qt, "Key", None)
        k_down = getattr(qt_key, "Key_Down", 0x01000015)
        k_up = getattr(qt_key, "Key_Up", 0x01000013)
        k_ret = getattr(qt_key, "Key_Return", 0x01000004)
        k_esc = getattr(qt_key, "Key_Escape", 0x01000000)

        self.assertTrue(dlg.eventFilter(dlg.search_input, _make_key_event(k_down)))
        self.assertEqual(dlg.results_list.currentRow(), 1)
        self.assertTrue(dlg.eventFilter(dlg.search_input, _make_key_event(k_down)))
        self.assertEqual(dlg.results_list.currentRow(), 2)
        self.assertTrue(dlg.eventFilter(dlg.search_input, _make_key_event(k_up)))
        self.assertEqual(dlg.results_list.currentRow(), 1)
        self.assertTrue(dlg.eventFilter(dlg.search_input, _make_key_event(k_ret)))
        self.assertEqual(calls, ["a", "b"])
        self.assertEqual(dlg.last_executed_id, "cmd:b")

        with mock.patch.object(dlg, "reject") as mock_reject:
            self.assertTrue(dlg.eventFilter(dlg.search_input, _make_key_event(k_esc)))
            mock_reject.assert_called_once()
        cleanup_widget(dlg)


class TestWaveBCompileDialogAsyncOptionsAndWarnings(unittest.TestCase):
    """CompileDialog async QThread, Typst/EPUB/Slide options, output preservation, degraded warnings, Sepia."""

    @classmethod
    def setUpClass(cls):
        _ensure_qt_app()

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="mw_wb_compile_")
        self.project = MultiWriterProject(self.temp_dir)
        self.project.initialize_new(title="Wave B Compiler", template="empty")
        ms = self.project.add_item("Manuscript", item_type="folder")
        self.ch1 = self.project.add_item("Chapter 1", item_type="text", parent_id=ms.id)
        self.project.save_text(self.ch1.id, "# Chapter 1\n\n## Slide 1\n\n- Key finding alpha\n")
        self.project.save()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_options_exposed_user_path_preserved_and_sepia_themed(self):
        dlg = compile_dialog_mod.CompileDialog(self.project, dark=False, mode="sepia")
        self.assertEqual(dlg._theme_mode, "sepia")
        self.assertIn(theme_mod.SEPIA_TOKENS["surface"], dlg.styleSheet())
        self.assertIn(theme_mod.SEPIA_TOKENS["input_bg"], dlg.txt_status.styleSheet())

        # Default suggested path updates when untouched
        default_docx = dlg.txt_output.text()
        self.assertTrue(default_docx.endswith(".docx"))
        dlg.set_selected_format("typst")
        self.assertTrue(dlg.txt_output.text().endswith(".typ"))
        self.assertFalse(dlg.typst_opts_widget.isHidden())
        self.assertTrue(dlg.epub_opts_widget.isHidden())

        # User-browsed custom output path MUST NOT be overwritten on format switch!
        custom_path = os.path.join(self.temp_dir, "custom_final_manuscript.typ")
        with mock.patch.object(compile_dialog_mod.QFileDialog, "getSaveFileName", return_value=(custom_path, "")):
            dlg._browse_output()
        self.assertEqual(dlg.txt_output.text(), custom_path)
        dlg.set_selected_format("epub")
        self.assertEqual(dlg.txt_output.text(), custom_path, "Switching format overwrote user-browsed path!")

        # Verify typst_compile_pdf forwarded cleanly via run_compile(blocking=True)
        typ_out = os.path.join(self.temp_dir, "thesis.typ")
        dlg.set_selected_format("typst")
        dlg.txt_output.setText(typ_out)
        dlg.set_typst_compile_pdf_enabled(True)
        with mock.patch.object(
            compile_dialog_mod.TypstExporter,
            "export_typst",
            wraps=compile_dialog_mod.TypstExporter.export_typst,
        ) as typ_spy:
            res = dlg.run_compile(blocking=True)
            self.assertIsNotNone(res)
            self.assertTrue(res["passed"])
            self.assertTrue(res["typst_compile_pdf"])
            self.assertTrue(typ_spy.call_args.kwargs.get("compile_pdf"))

        # Verify epub_style + epub_drop_caps forwarded
        epub_out = os.path.join(self.temp_dir, "novel.epub")
        dlg.set_selected_format("epub")
        dlg.txt_output.setText(epub_out)
        dlg.set_epub_style("academic")
        dlg.set_epub_drop_caps_enabled(False)
        with mock.patch.object(
            compile_dialog_mod.Epub3Exporter,
            "export_epub",
            wraps=compile_dialog_mod.Epub3Exporter.export_epub,
        ) as epub_spy:
            res_epub = dlg.run_compile(blocking=True)
            self.assertTrue(res_epub["passed"])
            self.assertEqual(epub_spy.call_args.kwargs.get("style"), "academic")
            self.assertIs(epub_spy.call_args.kwargs.get("drop_caps"), False)

        # Verify slide_theme forwarded for Beamer and Reveal.js
        beamer_out = os.path.join(self.temp_dir, "slides.tex")
        dlg.set_selected_format("beamer")
        dlg.txt_output.setText(beamer_out)
        dlg.set_slide_theme("Berlin")
        res_beamer = dlg.run_compile(blocking=True)
        self.assertTrue(res_beamer["passed"])
        self.assertEqual(res_beamer["slide_theme"], "Berlin")
        with open(beamer_out, "r", encoding="utf-8") as fh:
            self.assertIn(r"\usetheme{Berlin}", fh.read())

        reveal_out = os.path.join(self.temp_dir, "slides.html")
        dlg.set_selected_format("reveal_html")
        dlg.txt_output.setText(reveal_out)
        dlg.set_slide_theme("light")
        res_reveal = dlg.run_compile(blocking=True)
        self.assertTrue(res_reveal["passed"])
        self.assertEqual(res_reveal["slide_theme"], "light")

    def test_degraded_latex_to_docx_fallback_surfaces_explicit_warning(self):
        tex_doc = self.project.add_item("LaTeX Chapter", item_type="text")
        self.project.save_text(
            tex_doc.id,
            "\\documentclass{article}\n\\begin{document}\n\\section{Intro}\nHello world.\n\\end{document}\n",
        )
        self.project.save()

        docx_out = os.path.join(self.temp_dir, "degraded.docx")
        with mock.patch(
            "multi_writer.export.dual_engine.compile_overleaf_docx",
            side_effect=RuntimeError("simulated pandoc/dual_engine failure"),
        ):
            res = compile_dialog_mod.compile_project(
                self.project, [tex_doc.id], "docx", docx_out
            )
        self.assertTrue(res["passed"])
        self.assertTrue(res["degraded_fallback"])
        self.assertIn("simulated pandoc/dual_engine failure", res["fallback_reason"])
        self.assertIn("WARNING (DEGRADED FALLBACK)", res["summary"])
        self.assertIn("DEGRADED", res["summary"])
        self.assertNotIn("OpenXML Compliance: PASS\n", res["summary"] + "\n")

    def test_async_compile_worker_disables_button_shows_progress_and_cleans_up(self):
        dlg = compile_dialog_mod.CompileDialog(self.project)
        out_md = os.path.join(self.temp_dir, "async_out.md")
        dlg.set_selected_format("markdown")
        dlg.txt_output.setText(out_md)

        spawned = []

        class _DeferredWorker(_FakeRunningWorker):
            def __init__(self, *args, **kwargs):
                super().__init__()
                self.args = args
                self.kwargs = kwargs

            def start(self):
                spawned.append(self)

        with mock.patch.object(compile_dialog_mod, "PYQT_AVAILABLE", True), \
             mock.patch.object(compile_dialog_mod, "_CompileWorker", _DeferredWorker):
            ret = dlg.run_compile(blocking=False)
            self.assertIsNone(ret)
            self.assertEqual(len(spawned), 1)
            self.assertFalse(dlg.btn_compile.isEnabled())
            self.assertIn("Compiling", dlg.txt_status.toPlainText())
            self.assertFalse(dlg.progress_bar.isHidden())

            # Complete the worker and confirm UI re-enables and worker cleans up
            spawned[0].complete_now({"passed": True, "summary": "Async compile complete!"})
            self.assertTrue(dlg.btn_compile.isEnabled())
            self.assertTrue(dlg.progress_bar.isHidden())
            self.assertEqual(dlg.txt_status.toPlainText(), "Async compile complete!")
            self.assertIsNone(dlg._compile_worker)
            self.assertEqual(dlg._retired_workers, [])

            # Cleanup race guard: still-running worker during cleanup calls wait(500) and stays retained if still running
            stuck = _FakeRunningWorker()
            stuck.wait = lambda msecs=0: (stuck.wait_calls.append(msecs) or False)
            dlg._compile_worker = stuck
            dlg._cleanup_retired_worker(stuck)
            self.assertEqual(stuck.wait_calls, [500])
            self.assertIn(stuck, dlg._retired_workers)
            self.assertIsNone(dlg._compile_worker)
            stuck._running = False
            dlg._cleanup_retired_worker(stuck)
            self.assertNotIn(stuck, dlg._retired_workers)


class TestWaveBShellSignalWiringDataStudioAndMenus(unittest.TestCase):
    """Verifies ref_tab bind, all 9+ signals, Data Studio unified insert, menus, shutdown & hygiene."""

    @classmethod
    def setUpClass(cls):
        _ensure_qt_app()

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="mw_wb_shell_")
        self.proj_dir = os.path.join(self.temp_dir, "WaveBProj")
        proj = MultiWriterProject(self.proj_dir)
        proj.initialize_new(title="Wave B Master Thesis", template="empty")
        ms = proj.add_item("Manuscript", item_type="folder")
        self.ms_id = ms.id
        self.ch1 = proj.add_item("Chapter 1: Intro", item_type="text", parent_id=ms.id)
        self.ch2 = proj.add_item("Chapter 2: Methods", item_type="text", parent_id=ms.id)
        proj.save_text(self.ch1.id, "# Chapter 1\n\nIntro paragraph.\n")
        proj.save_text(self.ch2.id, "# Chapter 2\n\nMethods paragraph.\n")
        proj.save()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_ref_tab_set_project_bound_on_startup_open_and_new(self):
        app, _ = _make_isolated_window(self.proj_dir)
        try:
            # Startup (via open_project) bound ref_tab to project
            bound_proj = getattr(app.ref_tab, "_project", getattr(app.ref_tab, "project", None))
            self.assertIs(bound_proj, app.project)

            # create_new_project binds ref_tab to the new project too
            new_dir = os.path.join(self.temp_dir, "FreshNewProj")
            self.assertTrue(app.create_new_project(new_dir, title="Fresh Study", template="novel"))
            bound_new = getattr(app.ref_tab, "_project", getattr(app.ref_tab, "project", None))
            self.assertIs(bound_new, app.project)
            self.assertEqual(app.project.title, "Fresh Study")

            # open_project re-binds ref_tab cleanly
            self.assertTrue(app.open_project(self.proj_dir))
            bound_reopen = getattr(app.ref_tab, "_project", getattr(app.ref_tab, "project", None))
            self.assertIs(bound_reopen, app.project)
        finally:
            _cleanup_window(app)

    def test_all_nine_plus_signals_wired_and_fire_handlers(self):
        app, _ = _make_isolated_window(self.proj_dir)
        try:
            # 1 & 2. docx_tab.send_to_latex and docx_tab.send_to_markdown
            app.docx_tab.send_to_latex.emit("# Draft From Word\n\nBody text.")
            self.assertEqual(app.tabs.currentWidget(), app.latex_editor_tab)
            self.assertIn("Draft From Word", app.latex_editor_tab.get_text())

            app.docx_tab.send_to_markdown.emit("# Back To Markdown\n\nClean prose.")
            self.assertEqual(app.tabs.currentWidget(), app.editor_tab)
            self.assertIn("Back To Markdown", app.editor_tab.get_text())

            # 3 & 4. corkboard.order_changed & outliner.order_changed -> Binder, Scrivenings & diff_tab
            with mock.patch.object(app.binder, "load_project", wraps=app.binder.load_project) as binder_spy, \
                 mock.patch.object(app, "_refresh_scrivenings", wraps=app._refresh_scrivenings) as scriv_spy, \
                 mock.patch.object(app, "_refresh_diff_sources") as diff_spy:
                app.corkboard.order_changed.emit(self.ms_id, [self.ch2.id, self.ch1.id])
                self.assertEqual(binder_spy.call_count, 1)
                self.assertEqual(scriv_spy.call_count, 1)
                self.assertEqual(diff_spy.call_count, 1)

                app.outliner.order_changed.emit(self.ms_id, [self.ch1.id, self.ch2.id])
                self.assertEqual(binder_spy.call_count, 2)
                self.assertEqual(scriv_spy.call_count, 2)
                self.assertEqual(diff_spy.call_count, 2)

            # 5 & 6. chars_tab.binder_changed & plottr_tab.binder_changed -> refresh Binder
            with mock.patch.object(app.binder, "load_project", wraps=app.binder.load_project) as binder_spy:
                app.chars_tab.binder_changed.emit()
                self.assertEqual(binder_spy.call_count, 1)
                if hasattr(app.plottr_tab, "binder_changed"):
                    app.plottr_tab.binder_changed.emit()
                    self.assertEqual(binder_spy.call_count, 2)

            # 7. ref_tab.insert_note_to_research -> creates Research note in Binder
            before_ids = set(app.project.items.keys())
            app.ref_tab.insert_note_to_research.emit("# Smith 2025 Key Findings\n\nSensitivity reached 96%.")
            added_ids = set(app.project.items.keys()) - before_ids
            self.assertTrue(added_ids, "insert_note_to_research must create Research folder/note in Binder")
            added_texts = [
                app.project.get_text(iid)
                for iid in added_ids
                if app.project.items[iid].type == "text"
            ]
            self.assertTrue(any("Sensitivity reached 96%" in t for t in added_texts))

            # 8. inspector.bookmark_activated -> opens bookmarked Binder item
            app._open_document_by_id(self.ch1.id)
            self.assertEqual(app.active_doc_id, self.ch1.id)
            app.inspector.bookmark_activated.emit(self.ch2.id)
            self.assertEqual(app.active_doc_id, self.ch2.id)

            # Air-gap lock blocks external URL bookmark cleanly
            with mock.patch.object(main_window_mod.QMessageBox, "information") as info_spy:
                app.set_strict_airgap_enabled(True, persist=False)
                app.inspector.bookmark_activated.emit("https://example.org/paper")
                info_spy.assert_called_once()

            # 9 & 10. editor_tab.comment_added & request_add_comment -> refreshes Inspector / Review dialog
            rev_dlg = app.show_review_comments_dialog(doc_id=self.ch2.id, exec_dialog=False)
            with mock.patch.object(rev_dlg, "refresh_lists", wraps=rev_dlg.refresh_lists) as rev_spy:
                app.editor_tab.request_add_comment.emit("Methods paragraph", 3)
                self.assertEqual(app._last_comment_request, ("Methods paragraph", 3))
                self.assertEqual(rev_dlg.txt_comment_quote.text(), "Methods paragraph")
                app.editor_tab.comment_added.emit({"id": "c1", "text": "Clarify threshold"})
                self.assertGreaterEqual(rev_spy.call_count, 2)
            app._open_v130_dialogs.clear()

            # 11. binder.collection_changed -> propagates to Corkboard filter
            filter_calls = []
            app.corkboard.set_filters = lambda **kw: filter_calls.append(kw)
            app.binder.collection_changed.emit("status:First Draft")
            self.assertEqual(app._active_collection_rule, "status:First Draft")
            self.assertEqual(filter_calls[-1], {"status": "First Draft", "label": "All Labels"})
        finally:
            _cleanup_window(app)

    def test_data_studio_unified_insert_single_non_hijacking(self):
        app, _ = _make_isolated_window(self.proj_dir)
        try:
            self.assertTrue(getattr(app.data_studio_tab, "_unified_insert_handler_bound", False))

            # Active editor = Markdown, user switches to Data Studio tab and inserts a plot
            app.set_workspace("write", target_widget=app.editor_tab)
            app.editor_tab.set_text("# Analysis\n")
            app.set_workspace("data", target_widget=app.data_studio_tab)
            self.assertEqual(app.tabs.currentWidget(), app.data_studio_tab)

            md_snip = "\n![Cohort Plot](figures/cohort.svg)\n"
            tex_snip = "\n\\includegraphics{figures/cohort.pdf}\n"
            app.data_studio_tab.insert_plot_requested.emit(md_snip, tex_snip)

            # Must stay on Data Studio tab (no tab hijack!) and insert Markdown ONCE!
            self.assertEqual(app.tabs.currentWidget(), app.data_studio_tab)
            self.assertEqual(app.editor_tab.get_text().count("figures/cohort.svg"), 1)
            self.assertNotIn("\\includegraphics{figures/cohort.pdf}", app.editor_tab.get_text())

            # Now active write editor = LaTeX, switch to Data Studio and insert plot
            app.set_workspace("write", target_widget=app.latex_editor_tab)
            app.latex_editor_tab.set_text("\\documentclass{article}\n\\begin{document}\n\\end{document}\n")
            app.set_workspace("data", target_widget=app.data_studio_tab)
            app.data_studio_tab.insert_plot_requested.emit(md_snip, tex_snip)

            self.assertEqual(app.tabs.currentWidget(), app.data_studio_tab)
            self.assertEqual(app.latex_editor_tab.get_text().count("\\includegraphics{figures/cohort.pdf}"), 1)
        finally:
            _cleanup_window(app)

    def test_close_event_shuts_down_both_docks_and_export_and_snapshot_safety(self):
        app, _ = _make_isolated_window(self.proj_dir)
        try:
            # Verify _take_quick_snapshot calls diff_tab.refresh_sources()
            refresh_calls = []
            app.diff_tab.refresh_sources = lambda: refresh_calls.append(1)
            with mock.patch.object(main_window_mod.QInputDialog, "getText", return_value=("v1", True)):
                app._take_quick_snapshot()
            self.assertEqual(len(refresh_calls), 1)

            # Verify show_compile_dialog flushes dirty scrivenings & chars_tab and applies Sepia
            app.set_theme_mode("sepia", persist=False)
            char_item = app.project.add_item("Dr. Elena Vance", item_type="character")
            app.chars_tab.current_char_id = char_item.id
            app.chars_tab._dirty_form = True
            char_saved = []
            app.chars_tab._save_sheet = lambda **kw: char_saved.append(kw)
            dlg = app.show_compile_dialog(exec_dialog=False)
            self.assertIsNotNone(dlg)
            self.assertEqual(dlg._theme_mode, "sepia")
            self.assertEqual(len(char_saved), 1)
            cleanup_widget(dlg)

            # Verify Export action catches I/O error with QMessageBox.critical instead of unhandled crash
            with mock.patch.object(
                main_window_mod.QFileDialog,
                "getSaveFileName",
                return_value=(os.path.join(self.temp_dir, "out.md"), ""),
            ), mock.patch.object(
                main_window_mod.ManuscriptExporter,
                "export_markdown",
                side_effect=OSError("disk full"),
            ), mock.patch.object(main_window_mod.QMessageBox, "critical") as crit_spy:
                app._export_markdown()
                crit_spy.assert_called_once()
                self.assertIn("disk full", str(crit_spy.call_args))

            # Verify closeEvent invokes shutdown() on BOTH local_context_dock and assistant_dock
            # and safely handles non-QCloseEvent stubs even when PYQT_AVAILABLE is simulated True
            ctx_shutdown = mock.MagicMock()
            ai_shutdown = mock.MagicMock()
            app.context_dock.shutdown = ctx_shutdown
            app.assistant_dock.shutdown = ai_shutdown
            app.project._dirty = False
            app._pending_save_text = None
            app.chars_tab._dirty_form = False
            app.closeEvent(make_close_event())
            ctx_shutdown.assert_called_once()
            ai_shutdown.assert_called_once()

            stub_ev = types.SimpleNamespace(ignore=lambda: None, accepted=False)
            stub_ev.accept = lambda: setattr(stub_ev, "accepted", True)
            with mock.patch.object(main_window_mod, "PYQT_AVAILABLE", True), \
                 mock.patch.object(main_window_mod, "QtGui", types.SimpleNamespace(QCloseEvent=type("QCloseEvent", (), {}))):
                app.closeEvent(stub_ev)
            self.assertTrue(stub_ev.accepted)
        finally:
            _cleanup_window(app)

    def test_menu_bar_wave5_entries_deduplication_qss_and_hygiene(self):
        app, _ = _make_isolated_window(self.proj_dir)
        try:
            from multi_writer.ui.qt_compat import get_direct_child_menus
            mb = app.menuBar()
            menus = get_direct_child_menus(mb)
            by_title = {}
            for m in menus:
                title = m.title()
                actions = [a.text() for a in m.actions() if a.text()]
                by_title[title] = actions

            # Wave 5 actions MUST appear on the Menu Bar
            file_actions = " | ".join(by_title.get("&File", []))
            review_actions = " | ".join(by_title.get("&Review", []))
            tools_actions = " | ".join(by_title.get("&Tools", []))
            self.assertIn("Verified Portable Backup", file_actions)
            self.assertIn("Terminology Audit", review_actions)
            self.assertIn("Project Health Check", tools_actions)
            self.assertIn("Diagnostic Log", tools_actions)

            # Zero duplicate action labels across &Plan, &Review, and &Tools!
            plan_set = set(by_title.get("&Plan", []))
            review_set = set(by_title.get("&Review", []))
            tools_set = set(by_title.get("&Tools", []))
            self.assertEqual(plan_set & tools_set, set(), f"Duplicate Plan/Tools menu items: {plan_set & tools_set}")
            self.assertEqual(review_set & tools_set, set(), f"Duplicate Review/Tools menu items: {review_set & tools_set}")
        finally:
            _cleanup_window(app)

        # Theme QSS polish: check indicators & dropdown arrows present across all 3 themes
        for qss in (theme_mod.LIGHT_THEME, theme_mod.DARK_THEME, theme_mod.SEPIA_THEME):
            self.assertIn("QComboBox::down-arrow", qss)
            self.assertIn("QCheckBox::indicator:checked", qss)
            self.assertIn("QRadioButton::indicator:checked", qss)
            self.assertIn("border: 4px solid", qss)

        # Modularity & zero silent except:pass across all owned production modules
        mw_lines = (REPO_ROOT / "multi_writer" / "ui" / "main_window.py").read_text(encoding="utf-8").splitlines()
        self.assertLess(len(mw_lines), 4500)

        for rel in (
            "multi_writer/ui/assistant_pane.py",
            "multi_writer/ui/studio_dialogs.py",
            "multi_writer/ui/compile_dialog.py",
            "multi_writer/ui/command_palette.py",
            "multi_writer/ui/headless_qt.py",
            "multi_writer/ui/theme.py",
            "multi_writer/ui/main_window.py",
            "multi_writer/ui/document_sync_mixin.py",
            "multi_writer/scrivener/binder.py",
            "multi_writer/scrivener/inspector.py",
        ):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            hits = [
                n.lineno
                for n in ast.walk(tree)
                if isinstance(n, ast.ExceptHandler) and len(n.body) == 1 and isinstance(n.body[0], ast.Pass)
            ]
            self.assertEqual(hits, [], f"Silent except:pass found in {rel}: {hits}")


if __name__ == "__main__":
    unittest.main()
