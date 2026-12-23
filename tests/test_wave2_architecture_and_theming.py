"""
Wave 2 Architectural, Observability, Modularity & 3-Theme Parity Tests.

Verifies every P1 hardening guarantee introduced in Wave 2:
1. Centralized structured local rotating logger (`multi_writer.core.logging_utils`)
   and ZERO silent `except ...: pass` blocks in `project.py`, `recovery.py`, and
   `main_window.py`.
2. Broken circular `multiwriter -> multi_writer` top-level import, unified
   `multi_writer.export.dual_engine` facade (zero direct `multiwriter` imports
   in `main_window.py` or `compile_dialog.py`), and `nextgen/STATUS.md` quarantine.
3. Monolith decomposition of `multi_writer/ui/main_window.py` (< 4,500 LOC) with
   100% symbol re-export compatibility from `headless_qt.py`, `command_palette.py`,
   and `studio_dialogs.py`, plus diagnostic log viewer action in Command Palette.
4. Harmonized 3-theme parity (Light, Dark, Book Sepia `mode="sepia"`) across all
   8 upgraded sub-widgets and secondary studio dialogs without breaking any
   dark/light contracts.
5. CI `pyside6-gui-smoke` job covers Wave 1 & Wave 2 tests and verifies Light,
   Dark, Sepia, Minimalist Chrome, and Strict Air-Gap defaults under real PySide6.
"""

import ast
import logging
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.qt_test_helpers import cleanup_mainwindow, ensure_qapplication


def _read(rel_path: str) -> str:
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


def _find_silent_except_pass(rel_path: str):
    """Return line numbers of `except ...: pass` handlers whose sole body statement is `pass`."""
    tree = ast.parse(_read(rel_path), filename=rel_path)
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                hits.append(node.lineno)
    return hits


class TestWave2StructuredLogging(unittest.TestCase):
    """Verifies rotating file logger and elimination of silent except: pass blocks."""

    def test_rotating_logger_writes_structured_suppressed_entries(self):
        from multi_writer.core.logging_utils import (
            configure_logging,
            get_log_file_path,
            get_logger,
            log_suppressed,
        )

        with tempfile.TemporaryDirectory(prefix="mw_log_test_") as tmp_dir:
            configure_logging(log_dir=tmp_dir, level=logging.DEBUG, force=True)
            log_path = get_log_file_path(log_dir=tmp_dir)
            self.assertTrue(log_path.startswith(tmp_dir))

            logger = get_logger("test.wave2")
            try:
                raise RuntimeError("simulated-io-blip")
            except RuntimeError as exc:
                log_suppressed(logger, "Simulated recoverable error", exc, level=logging.WARNING)

            root_mw = logging.getLogger("multi_writer")
            for handler in list(root_mw.handlers):
                handler.flush()
                handler.close()
                root_mw.removeHandler(handler)

            self.assertTrue(os.path.isfile(log_path))
            content = pathlib.Path(log_path).read_text(encoding="utf-8")
            self.assertIn("Simulated recoverable error", content)
            self.assertIn("RuntimeError", content)
            self.assertIn("simulated-io-blip", content)

    def test_zero_silent_except_pass_in_hardened_core_and_shell_modules(self):
        for rel in (
            "multi_writer/core/project.py",
            "multi_writer/core/recovery.py",
            "multi_writer/ui/main_window.py",
        ):
            hits = _find_silent_except_pass(rel)
            self.assertEqual(
                hits,
                [],
                f"Silent `except ...: pass` handlers remain in {rel} at lines {hits}",
            )


class TestWave2PackageBoundariesAndQuarantine(unittest.TestCase):
    """Verifies circular import break, unified dual_engine facade, and nextgen quarantine."""

    def test_zero_top_level_multiwriter_to_multi_writer_imports(self):
        mw_pkg = REPO_ROOT / "multiwriter"
        self.assertTrue(mw_pkg.is_dir())
        violations = []
        for py_file in sorted(mw_pkg.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in tree.body:
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "multi_writer" or alias.name.startswith("multi_writer."):
                            violations.append((str(py_file.relative_to(REPO_ROOT)), node.lineno, alias.name))
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    if mod == "multi_writer" or mod.startswith("multi_writer."):
                        violations.append((str(py_file.relative_to(REPO_ROOT)), node.lineno, mod))
        self.assertEqual(
            violations,
            [],
            f"Top-level reverse imports from multiwriter -> multi_writer found: {violations}",
        )

    def test_dual_engine_facade_used_by_ui_without_direct_multiwriter_imports(self):
        from multi_writer.export import dual_engine

        for fn_name in (
            "audit_openxml_compliance",
            "compile_overleaf_docx",
            "discover_tex_engines",
            "dual_compile_and_certify",
        ):
            self.assertTrue(
                callable(getattr(dual_engine, fn_name, None)),
                f"multi_writer.export.dual_engine missing callable {fn_name}",
            )

        for rel in ("multi_writer/ui/main_window.py", "multi_writer/ui/compile_dialog.py"):
            tree = ast.parse(_read(rel), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("multiwriter"):
                    self.fail(f"{rel}:{node.lineno} still imports `{node.module}` directly instead of dual_engine")
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "multiwriter" or alias.name.startswith("multiwriter."):
                            self.fail(f"{rel}:{node.lineno} still imports `{alias.name}` directly")

    def test_nextgen_quarantine_status_document_exists(self):
        status_path = REPO_ROOT / "nextgen" / "STATUS.md"
        self.assertTrue(status_path.is_file(), "nextgen/STATUS.md quarantine notice missing")
        text = status_path.read_text(encoding="utf-8").lower()
        self.assertIn("experimental", text)
        self.assertIn("unshipped", text)


class TestWave2MainWindowModularity(unittest.TestCase):
    """Verifies main_window.py monolith decomposition and 100% backwards-compatible re-exports."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_main_window_slimmed_and_modular_files_exist(self):
        for rel in (
            "multi_writer/ui/headless_qt.py",
            "multi_writer/ui/command_palette.py",
            "multi_writer/ui/studio_dialogs.py",
            "multi_writer/ui/main_window.py",
        ):
            self.assertTrue((REPO_ROOT / rel).is_file(), f"Missing extracted UI module {rel}")

        mw_lines = _read("multi_writer/ui/main_window.py").splitlines()
        self.assertLess(
            len(mw_lines),
            4500,
            f"main_window.py should be decomposed below 4,500 LOC (found {len(mw_lines)} LOC)",
        )

    def test_main_window_preserves_all_public_reexports_and_diagnostic_log_command(self):
        from multi_writer.ui import command_palette, headless_qt, main_window, studio_dialogs

        self.assertIs(main_window.CommandPaletteDialog, command_palette.CommandPaletteDialog)
        self.assertIs(main_window.QT_AVAILABLE, headless_qt.QT_AVAILABLE)
        self.assertIs(main_window.PYQT_AVAILABLE, headless_qt.PYQT_AVAILABLE)
        for sym in (
            "_FallbackScriveningsWidget",
            "SnowflakeWizardDialog",
            "_create_html_view_widget",
            "_set_html_view_content",
            "DualSplitEditorPane",
            "KnowledgeGraphDialog",
            "ChronologyTimelineDialog",
            "WordFrequencyDialog",
            "ReviewCommentsDialog",
            "ReadabilityLinterDialog",
            "DeadlineSchedulerDialog",
        ):
            self.assertIs(
                getattr(main_window, sym),
                getattr(studio_dialogs, sym),
                f"main_window.{sym} must re-export studio_dialogs.{sym}",
            )

        with tempfile.TemporaryDirectory(prefix="mw_palette_log_") as tmp_dir:
            win = main_window.MultiWriterApp(project_path=tmp_dir)
            try:
                entries = win.build_command_palette_entries()
                cmd_ids = {e["id"] for e in entries}
                self.assertIn("tool:log", cmd_ids, "Diagnostic Log command missing from Command Palette")
                with mock.patch.object(main_window.QMessageBox, "information"):
                    log_path = win.show_diagnostic_log()
                self.assertTrue(isinstance(log_path, str) and len(log_path) > 0)
            finally:
                cleanup_mainwindow(win)


class TestWave2ThreeThemeParity(unittest.TestCase):
    """Verifies Book Sepia (`mode='sepia'`), Light, and Dark parity across all 8 sub-widgets."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    SUBWIDGET_FILES = [
        "multi_writer/scrivener/corkboard.py",
        "multi_writer/scrivener/outliner.py",
        "multi_writer/scrivener/characters.py",
        "multi_writer/plottr/ui_tab.py",
        "multi_writer/references/ui_tab.py",
        "multi_writer/data_studio/asset_shelf.py",
        "multi_writer/data_studio/data_viewer_widget.py",
        "multi_writer/editors/diff_viewer.py",
    ]

    def test_all_eight_subwidgets_declare_sepia_mode_signature_and_palette(self):
        for rel in self.SUBWIDGET_FILES:
            src = _read(rel)
            tree = ast.parse(src, filename=rel)
            found_sig = False
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name == "apply_theme":
                    arg_names = [a.arg for a in node.args.args]
                    if "mode" in arg_names:
                        found_sig = True
            self.assertTrue(found_sig, f"{rel} apply_theme() must accept optional `mode` parameter")
            self.assertIn(
                "sepia",
                src.lower(),
                f"{rel} must handle Book Sepia (`mode='sepia'`) palette",
            )
            self.assertTrue(
                "#faf4e6" in src.lower() or "#f5eedf" in src.lower(),
                f"{rel} missing canonical Book Sepia parchment hex tokens (#faf4e6 / #f5eedf)",
            )

    def test_mainwindow_and_subwidgets_runtime_theme_cycle_light_sepia_dark(self):
        from multi_writer.ui.main_window import MultiWriterApp, QT_AVAILABLE

        with tempfile.TemporaryDirectory(prefix="mw_theme3_") as tmp_dir:
            win = MultiWriterApp(project_path=tmp_dir)
            try:
                self.assertEqual(win.theme_mode, "light")
                self.assertFalse(win.is_dark_theme)

                win.set_theme_mode("sepia", persist=False)
                self.assertEqual(win.theme_mode, "sepia")
                self.assertFalse(win.is_dark_theme)

                if QT_AVAILABLE:
                    # Under real PySide6 CI, confirm sepia parchment styling propagated into sub-widgets
                    for attr in (
                        "corkboard_tab",
                        "outliner_tab",
                        "characters_tab",
                        "plottr_tab",
                        "references_tab",
                        "data_studio_tab",
                        "diff_viewer_tab",
                        "asset_shelf_dock",
                    ):
                        w = getattr(win, attr, None)
                        if w is not None and hasattr(w, "styleSheet"):
                            ss = str(w.styleSheet()).lower()
                            self.assertTrue(
                                any(tok in ss for tok in ("#faf4e6", "#f5eedf", "#eee6d4", "#2f251b")),
                                f"Sub-widget `{attr}` did not receive Book Sepia stylesheet tokens",
                            )

                win.set_theme_mode("dark", persist=False)
                self.assertEqual(win.theme_mode, "dark")
                self.assertTrue(win.is_dark_theme)

                win.set_theme_mode("light", persist=False)
                self.assertEqual(win.theme_mode, "light")
                self.assertFalse(win.is_dark_theme)
            finally:
                cleanup_mainwindow(win)

    def test_theme_adaptive_logo_and_icon_sync_desktop_and_web(self):
        from multi_writer.ui.main_window import MultiWriterApp
        from multi_writer.ui.theme import (
            build_themed_app_icon,
            get_app_logo_svg,
            get_icon_palette,
            render_app_icon_pixmap,
        )

        # Verify distinct theme-matched SVG & palettes for all 3 editorial themes
        svgs = {}
        for mode, expected_nib in (("light", "#2b64a8"), ("dark", "#3b82f6"), ("sepia", "#994c24")):
            pal = get_icon_palette(mode=mode)
            svg = get_app_logo_svg(mode=mode)
            icon = build_themed_app_icon(mode=mode)
            pm = render_app_icon_pixmap(mode=mode, size=48)
            self.assertEqual(pal["nib_fill"], expected_nib)
            self.assertIn(expected_nib, svg)
            self.assertIn("<svg", svg)
            self.assertIsNotNone(icon)
            self.assertIsNotNone(pm)
            svgs[mode] = svg
        self.assertEqual(len(set(svgs.values())), 3, "Each theme must produce a distinct logo SVG")

        # Verify MultiWriterApp live-updates window icon + Activity Rail brand badge on theme switch
        with tempfile.TemporaryDirectory(prefix="mw_logo_sync_") as tmp_dir:
            win = MultiWriterApp(project_path=tmp_dir)
            try:
                self.assertIn("#2b64a8", win.current_logo_svg)
                self.assertIsNotNone(win.windowIcon())
                self.assertIsNotNone(win.rail_logo_label)

                win.set_theme_mode("dark", persist=False)
                self.assertIn("#3b82f6", win.current_logo_svg)
                self.assertEqual(win.current_icon_palette["shield_bg"], "#0f172a")

                win.set_theme_mode("sepia", persist=False)
                self.assertIn("#994c24", win.current_logo_svg)
                self.assertEqual(win.current_icon_palette["card_bg"], "#faf4e6")

                win.set_theme_mode("light", persist=False)
                self.assertIn("#2b64a8", win.current_logo_svg)
            finally:
                cleanup_mainwindow(win)

        # Verify Web Studio / GitHub Pages updates navbar logo, preview rail logo, and favicon
        for html_rel in ("docs/index.html", "index.html"):
            html_text = _read(html_rel)
            self.assertIn('id="dynamic-favicon"', html_text)
            self.assertIn('id="brand-logo-img"', html_text)
            self.assertIn('id="preview-rail-logo-img"', html_text)
            self.assertIn("buildThemedLogoSvgDataUri", html_text)
            self.assertIn("updateWebBrandLogos(safeMode)", html_text)

    def test_ci_real_qt_smoke_includes_wave1_and_wave2_checks(self):
        ci_text = _read(".github/workflows/ci.yml")
        self.assertIn("tests/test_wave1_safety_and_integrity.py", ci_text)
        self.assertIn("tests/test_wave2_architecture_and_theming.py", ci_text)
        self.assertIn('win.set_theme_mode("sepia", persist=False)', ci_text)
        self.assertIn('win.theme_mode == "light"', ci_text)


if __name__ == "__main__":
    unittest.main()
