"""
Wave I — Final UX Polish, Workspace Focus Presets, Welcome Hub,
Shortcut Cheat-Sheet & 1366x768 Ergonomics Regression Suite
======================================================================
Tests:
  1. All 5 Workspace Focus Presets (`academic_latex`, `novel_scrivener`,
     `data_sql_notebooks`, `office_suite`, `full_studio`) on real
     `MultiWriterApp` (`ensure_qapplication()`), verifying exact tab
     visibility, default active tab, fallback visibility stubs, status-bar
     `focus_preset_combo`, View/Tools menus, Command Palette wiring, AND full
     compatibility AFTER live `switch_ui_language("es")` / `"ar"` (RTL) -> `"en"`.
  2. Atomic Focus Preset JSON persistence (`save_focus_preset` /
     `load_focus_preset` + Welcome Hub startup preference) and corrupt/missing
     JSON fallback to `"full_studio"`.
  3. `WelcomeHubDialog` offline status badge, 5 Focus Preset cards, 5
     Quick-Start Project Templates, Recent Projects quick-open list,
     "Show on startup" toggle, signal/callback hooks, 3-theme parity, and
     live `retranslate_ui()`.
  4. `ShortcutCheatSheetDialog` (`>= 45` real shortcuts across all 7
     categories, instant live search & category filtering, grouped table
     rendering, 3-theme parity).
  5. 3-theme QSS ergonomics (WCAG-AA `2px solid` focus rings,
     `QComboBox#focusPresetCombo`, `QPushButton.preset-pill`, generous editor
     padding, 10pt monospace code blocks) + `apply_compact_viewport_ergonomics`
     at `1366x768` non-clipping audit.
  6. Strict AST hygiene across all 6 Wave I owned files: zero silent
     `except ...: pass`, zero GPL/PyQt6 imports, zero external network
     imports, and `main_window.py` < 4,500 LOC.
"""

from __future__ import annotations

import ast
import json
import os
import pathlib
import sys
import tempfile
import unittest
from typing import Any, List, Set

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.i18n import set_locale
from multi_writer.ui.focus_presets import (
    DEFAULT_FOCUS_PRESET_ID,
    FOCUS_PRESET_IDS,
    FOCUS_PRESET_LIST,
    FOCUS_PRESETS,
    FocusPresetManager,
    get_default_focus_preset_config_path,
    is_tab_visible_safe,
    load_focus_preset,
    load_welcome_hub_preference,
    save_focus_preset,
    save_welcome_hub_preference,
)
from multi_writer.ui.shortcut_cheatsheet import (
    SHORTCUT_CATALOG,
    SHORTCUT_CATEGORIES,
    ShortcutCheatSheetDialog,
    filter_shortcuts,
)
from multi_writer.ui.theme import (
    DARK_THEME,
    LIGHT_THEME,
    SEPIA_THEME,
    THEME_MODES,
    apply_compact_viewport_ergonomics,
    get_theme_stylesheet,
    get_theme_tokens,
)
from multi_writer.ui.welcome_hub import (
    OFFLINE_STATUS_BADGE_TEXT,
    QUICK_START_TEMPLATES,
    WelcomeHubDialog,
)
from tests.qt_test_helpers import (
    cleanup_mainwindow,
    cleanup_widget,
    ensure_qapplication,
)


class _MinimalStubTabs:
    """Minimal QTabWidget stub lacking `setTabVisible` to test clean visibility fallback."""

    def __init__(self, labels: List[str]) -> None:
        self._labels = list(labels)
        self._cur = 0

    def count(self) -> int:
        return len(self._labels)

    def tabText(self, idx: int) -> str:
        return self._labels[idx]

    def widget(self, idx: int) -> Any:
        return self._labels[idx]

    def currentIndex(self) -> int:
        return self._cur

    def setCurrentIndex(self, idx: int) -> None:
        self._cur = int(idx)


class _MinimalStubWindow:
    def __init__(self, labels: List[str]) -> None:
        self.tabs = _MinimalStubTabs(labels)


class TestFocusPresetsOnMainWindowAndI18n(unittest.TestCase):
    """Tests all 5 Focus Presets on real MultiWriterApp including live es/ar/en i18n."""

    EXPECTED_PRESET_TABS = {
        "academic_focus": (
            {"Markdown", "LaTeX", "Data Studio", "References"},
            "LaTeX",
        ),
        "zen_writer": (
            {"Markdown"},
            "Markdown",
        ),
        "academic_latex": (
            {"Markdown", "LaTeX", "Word (DOCX)", "References", "Data Studio", "Diff Viewer"},
            "LaTeX",
        ),
        "novel_scrivener": (
            {"Markdown", "Scrivenings", "Corkboard", "Outliner", "Timeline", "Characters"},
            "Markdown",
        ),
        "data_sql_notebooks": (
            {"Data Studio", "Notebook Studio", "Markdown", "Slide Studio"},
            "Data Studio",
        ),
        "office_suite": (
            {"Word (DOCX)", "Slide Studio", "Data Studio", "Markdown", "Diff Viewer"},
            "Word (DOCX)",
        ),
    }

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        ensure_qapplication()

    def tearDown(self) -> None:
        set_locale("en")
        super().tearDown()

    @staticmethod
    def _visible_canonical_tabs(win: Any, orig_tabs: List[str]) -> Set[str]:
        return {
            orig_tabs[i]
            for i in range(win.tabs.count())
            if is_tab_visible_safe(win.tabs, i)
        }

    def test_all_five_focus_presets_and_live_multilingual_rtl_compatibility(self) -> None:
        ensure_qapplication()
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_waveI_presets_") as td:
            win = MultiWriterApp(project_path=td)
            try:
                total_tabs = win.tabs.count()
                self.assertEqual(total_tabs, 14)
                orig_tabs = [str(win.tabs.tabText(i)) for i in range(total_tabs)]

                # 1. Verify all 5 presets in English
                for preset_id, (expected_set, expected_default) in self.EXPECTED_PRESET_TABS.items():
                    res = win.apply_focus_preset(preset_id, persist=False)
                    self.assertEqual(res["preset_id"], preset_id)
                    self.assertEqual(win.active_focus_preset, preset_id)
                    self.assertEqual(set(res["visible_tabs"]), expected_set)
                    self.assertEqual(self._visible_canonical_tabs(win, orig_tabs), expected_set)
                    self.assertEqual(res["active_tab"], expected_default)
                    self.assertEqual(orig_tabs[win.tabs.currentIndex()], expected_default)
                    self.assertEqual(win.focus_preset_combo.currentData(), preset_id)

                # Full Studio reveals all 14 tabs
                full_res = win.apply_focus_preset("full_studio", persist=False)
                self.assertEqual(len(full_res["visible_tabs"]), total_tabs)
                self.assertEqual(self._visible_canonical_tabs(win, orig_tabs), set(orig_tabs))
                self.assertEqual(win.focus_preset_combo.currentData(), "full_studio")

                # 2. Switch UI to Spanish ("es") -> tabs translated -> presets MUST STILL match accurately!
                self.assertEqual(win.switch_ui_language("es", persist=False), "es")
                es_tabs = [str(win.tabs.tabText(i)) for i in range(total_tabs)]
                self.assertNotEqual(es_tabs, orig_tabs)
                self.assertEqual(getattr(win.tabs, "_mw_i18n_orig_tabs", None), orig_tabs)

                for preset_id, (expected_set, expected_default) in self.EXPECTED_PRESET_TABS.items():
                    res_es = win.apply_focus_preset(preset_id, persist=False)
                    self.assertEqual(set(res_es["visible_tabs"]), expected_set)
                    self.assertEqual(self._visible_canonical_tabs(win, orig_tabs), expected_set)
                    self.assertEqual(res_es["active_tab"], expected_default)
                    self.assertEqual(orig_tabs[win.tabs.currentIndex()], expected_default)

                # 3. Switch UI to Arabic ("ar", RTL!) -> presets MUST STILL match accurately!
                self.assertEqual(win.switch_ui_language("ar", persist=False), "ar")
                self.assertEqual(getattr(win, "_mw_layout_direction", None), "rtl")
                ar_tabs = [str(win.tabs.tabText(i)) for i in range(total_tabs)]
                self.assertNotEqual(ar_tabs, orig_tabs)

                for preset_id, (expected_set, expected_default) in self.EXPECTED_PRESET_TABS.items():
                    res_ar = win.apply_focus_preset(preset_id, persist=False)
                    self.assertEqual(set(res_ar["visible_tabs"]), expected_set)
                    self.assertEqual(self._visible_canonical_tabs(win, orig_tabs), expected_set)
                    self.assertEqual(res_ar["active_tab"], expected_default)

                # 4. Restore back to English ("en", LTR) -> Full Studio restores all 14 English tabs
                self.assertEqual(win.switch_ui_language("en", persist=False), "en")
                self.assertEqual(getattr(win, "_mw_layout_direction", None), "ltr")
                self.assertEqual([str(win.tabs.tabText(i)) for i in range(total_tabs)], orig_tabs)
                res_full_after = win.apply_focus_preset("full_studio", persist=False)
                self.assertEqual(len(res_full_after["visible_tabs"]), total_tabs)
                self.assertEqual(self._visible_canonical_tabs(win, orig_tabs), set(orig_tabs))

                # 5. Verify Command Palette & View/Tools menu wiring
                entries = win.build_command_palette_entries()
                cmd_ids = {e["id"] for e in entries}
                for req_id in (
                    "view:welcome_hub",
                    "help:shortcut_cheatsheet",
                    "preset:academic_focus",
                    "preset:zen_writer",
                    "preset:academic_latex",
                    "preset:novel_scrivener",
                    "preset:data_sql_notebooks",
                    "preset:office_suite",
                    "preset:full_studio",
                ):
                    self.assertIn(req_id, cmd_ids, f"Missing Wave I Command Palette entry {req_id!r}")

                self.assertIsNotNone(getattr(win, "focus_preset_combo", None))
                self.assertEqual(win.focus_preset_combo.objectName(), "focusPresetCombo")
                self.assertIsNotNone(getattr(win, "tools_drawer_btn", None))
                # Verify + Tools drawer single-tab reveal keeps other non-preset tabs hidden
                win.apply_focus_preset("academic_focus", persist=False)
                self.assertEqual(len(self._visible_canonical_tabs(win, orig_tabs)), 4)
                self.assertTrue(win.reveal_and_activate_tab("Slide Studio"))
                self.assertEqual(len(self._visible_canonical_tabs(win, orig_tabs)), 5)
                self.assertIsNotNone(getattr(win, "_menu_focus_presets", None))
                self.assertIsNotNone(getattr(win, "_act_welcome_hub", None))
                self.assertIsNotNone(getattr(win, "_act_shortcut_cheatsheet", None))
                self.assertEqual(set(getattr(win, "_focus_preset_actions", {}).keys()), set(FOCUS_PRESET_IDS))
            finally:
                cleanup_mainwindow(win)

    def test_focus_preset_fallback_on_stub_without_setTabVisible(self) -> None:
        stub_win = _MinimalStubWindow(
            ["Markdown", "LaTeX", "Word (DOCX)", "References", "Data Studio", "Diff Viewer", "Corkboard"]
        )
        res = FocusPresetManager.apply_preset(stub_win, "academic_latex")
        self.assertTrue(res["used_fallback_visibility"])
        self.assertEqual(res["active_tab"], "LaTeX")
        self.assertEqual(stub_win.tabs.currentIndex(), 1)
        self.assertTrue(is_tab_visible_safe(stub_win.tabs, 1))
        self.assertFalse(is_tab_visible_safe(stub_win.tabs, 6))  # Corkboard hidden

        # Also verify Qt JSON-string dynamic property `_mw_i18n_orig_tabs` matching on translated labels
        tr_stub = _MinimalStubWindow(["ماركداون", "لاتيكس", "استوديو البيانات", "استوديو الدفاتر", "استوديو الشرائح"])
        tr_stub.tabs.property = (
            lambda name: json.dumps(["Markdown", "LaTeX", "Data Studio", "Notebook Studio", "Slide Studio"])
            if name == "_mw_i18n_orig_tabs"
            else None
        )
        tr_res = FocusPresetManager.apply_preset(tr_stub, "data_sql_notebooks")
        self.assertEqual(
            set(tr_res["visible_tabs"]),
            {"Markdown", "Data Studio", "Notebook Studio", "Slide Studio"},
        )
        self.assertEqual(tr_res["active_tab"], "Data Studio")
        self.assertFalse(is_tab_visible_safe(tr_stub.tabs, 1))  # LaTeX hidden

        with self.assertRaises(ValueError):
            FocusPresetManager.apply_preset(stub_win, "nonexistent_preset")


class TestFocusPresetAtomicPersistence(unittest.TestCase):
    """Tests atomic JSON persistence and corrupt/malformed fallback resilience."""

    def test_default_config_path_and_atomic_roundtrip(self) -> None:
        default_path = get_default_focus_preset_config_path()
        self.assertTrue(
            default_path.endswith(os.path.join(".config", "Multi-Writer", "focus_preset.json"))
        )

        with tempfile.TemporaryDirectory(prefix="mw_waveI_persist_") as td:
            cfg = os.path.join(td, "nested", "focus_preset.json")
            self.assertEqual(load_focus_preset(cfg), DEFAULT_FOCUS_PRESET_ID)

            for preset_id in FOCUS_PRESET_IDS:
                saved = save_focus_preset(preset_id, config_path=cfg)
                self.assertEqual(saved, preset_id)
                self.assertTrue(os.path.isfile(cfg))
                self.assertEqual(load_focus_preset(cfg), preset_id)

            # Normalization support & welcome preference coexistence
            self.assertEqual(save_focus_preset("Academic-LaTeX", config_path=cfg), "academic_latex")
            self.assertEqual(load_focus_preset(cfg), "academic_latex")
            self.assertIs(save_welcome_hub_preference(False, config_path=cfg), False)
            self.assertIs(load_welcome_hub_preference(cfg), False)
            self.assertEqual(load_focus_preset(cfg), "academic_latex")

            # Verify atomic write leaves zero stray temporary files
            leftovers = [f for f in os.listdir(os.path.dirname(cfg)) if f.endswith(".tmp")]
            self.assertEqual(leftovers, [])

            # Invalid preset rejected without corrupting persisted value
            with self.assertRaises(ValueError):
                save_focus_preset("invalid_mode", config_path=cfg)
            self.assertEqual(load_focus_preset(cfg), "academic_latex")

    def test_corrupt_and_malformed_json_falls_back_to_full_studio(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mw_waveI_corrupt_") as td:
            cfg = os.path.join(td, "focus_preset.json")
            bad_payloads = [
                "",
                "{not valid json",
                "[]",
                "null",
                "{}",
                '{"preset_id": ""}',
                '{"preset_id": 42}',
                '{"preset_id": "unknown_preset"}',
            ]
            for raw in bad_payloads:
                with open(cfg, "w", encoding="utf-8") as fh:
                    fh.write(raw)
                self.assertEqual(
                    load_focus_preset(cfg),
                    DEFAULT_FOCUS_PRESET_ID,
                    f"Expected {DEFAULT_FOCUS_PRESET_ID!r} fallback for payload {raw!r}",
                )


class TestWelcomeHubDialog(unittest.TestCase):
    """Tests WelcomeHubDialog creation, 5 preset cards, 5 templates, recents & themes."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        ensure_qapplication()

    def tearDown(self) -> None:
        set_locale("en")
        super().tearDown()

    def test_welcome_hub_cards_templates_recents_signals_themes_and_i18n(self) -> None:
        ensure_qapplication()
        preset_events: List[str] = []
        template_events: List[str] = []
        recent_events: List[str] = []
        startup_events: List[bool] = []

        recents = ["/tmp/PhD_Thesis_2027", "/tmp/Novel_Draft"]
        dlg = WelcomeHubDialog(
            recent_projects=recents,
            active_preset="academic_latex",
            show_on_startup=True,
            mode="light",
            on_preset_selected=preset_events.append,
            on_template_selected=template_events.append,
            on_open_recent=recent_events.append,
            on_show_on_startup_changed=startup_events.append,
        )
        try:
            # Offline badge & 5 Focus Preset cards
            self.assertEqual(dlg.offline_badge.text(), OFFLINE_STATUS_BADGE_TEXT)
            self.assertIn("100% Offline", dlg.offline_badge.text())
            self.assertIn("All Rights Reserved", dlg.offline_badge.text())
            self.assertEqual(len(dlg.preset_cards), len(FOCUS_PRESET_IDS))
            self.assertEqual(set(dlg.preset_cards.keys()), set(FOCUS_PRESET_IDS))
            self.assertTrue(dlg.preset_cards["academic_latex"].isChecked())

            # 5 Quick-Start Templates
            self.assertEqual(len(QUICK_START_TEMPLATES), 5)
            self.assertEqual(len(dlg.template_buttons), 5)
            for req_title in (
                "PhD Thesis",
                "Journal Article",
                "Novel Manuscript",
                "Data & SQL Notebook",
                "Executive Report & Slides",
            ):
                self.assertTrue(
                    any(req_title in btn.text() for btn in dlg.template_buttons.values()),
                    f"Missing Quick-Start template button for {req_title!r}",
                )

            # Signal / callback emissions
            dlg.select_preset("novel_scrivener")
            self.assertEqual(preset_events, ["novel_scrivener"])
            self.assertTrue(dlg.preset_cards["novel_scrivener"].isChecked())
            self.assertFalse(dlg.preset_cards["academic_latex"].isChecked())

            dlg.select_template("phd_thesis")
            self.assertEqual(template_events, ["phd_thesis"])

            self.assertEqual(dlg.recent_list.count(), 2)
            dlg.recent_list.setCurrentRow(1)
            opened = dlg.open_selected_recent()
            self.assertEqual(opened, "/tmp/Novel_Draft")
            self.assertEqual(recent_events, ["/tmp/Novel_Draft"])

            self.assertTrue(dlg.show_on_startup_enabled())
            dlg.chk_show_on_startup.setChecked(False)
            self.assertFalse(dlg.show_on_startup_enabled())
            self.assertEqual(startup_events, [False])

            # 3-theme compatibility (Light / Dark / Sepia)
            for mode_name in THEME_MODES:
                applied = dlg.apply_theme(mode=mode_name)
                self.assertEqual(applied, mode_name)
                tok = get_theme_tokens(dark=(mode_name == "dark"), mode=mode_name)
                self.assertIn(tok["surface"], dlg.styleSheet())

            # Live retranslate_ui compatibility
            tr_es = dlg.retranslate_ui("es")
            self.assertEqual(tr_es["locale"], "es")
            tr_ar = dlg.retranslate_ui("ar")
            self.assertEqual(tr_ar["locale"], "ar")
            self.assertEqual(getattr(dlg, "_mw_layout_direction", None), "rtl")
            tr_en = dlg.retranslate_ui("en")
            self.assertEqual(tr_en["locale"], "en")
            self.assertEqual(getattr(dlg, "_mw_layout_direction", None), "ltr")
        finally:
            cleanup_widget(dlg)

    def test_mainwindow_open_welcome_hub_headless_safe(self) -> None:
        ensure_qapplication()
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_waveI_whub_") as td:
            cfg = os.path.join(td, "focus_preset.json")
            win = MultiWriterApp(project_path=td)
            try:
                dlg = win.open_welcome_hub(exec_dialog=False, config_path=cfg)
                self.assertIsInstance(dlg, WelcomeHubDialog)
                dlg.select_preset("office_suite")
                self.assertEqual(win.active_focus_preset, "office_suite")
                self.assertEqual(load_focus_preset(cfg), "office_suite")
                cleanup_widget(dlg)
            finally:
                cleanup_mainwindow(win)


class TestShortcutCheatSheetDialog(unittest.TestCase):
    """Tests ShortcutCheatSheetDialog catalog coverage, 7 categories & instant live search."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        ensure_qapplication()

    def test_catalog_cardinality_categories_and_live_search_filter(self) -> None:
        ensure_qapplication()
        self.assertGreaterEqual(len(SHORTCUT_CATALOG), 45)
        self.assertEqual(
            SHORTCUT_CATEGORIES,
            (
                "File & Project",
                "Navigation & Focus",
                "Writing & Formatting",
                "Code, Math & Symbols",
                "Data, SQL & Notebooks",
                "Collaboration, Git & Review",
                "Export, Print & Security",
            ),
        )
        cats_present = {e["category"] for e in SHORTCUT_CATALOG}
        self.assertEqual(cats_present, set(SHORTCUT_CATEGORIES))
        for entry in SHORTCUT_CATALOG:
            self.assertTrue(entry["shortcut"].strip())
            self.assertTrue(entry["action"].strip())
            self.assertTrue(entry["description"].strip())

        # Pure helper search filter
        ctrl_k_hits = filter_shortcuts("Ctrl+K")
        self.assertGreaterEqual(len(ctrl_k_hits), 1)
        self.assertTrue(any("Command Palette" in h["action"] for h in ctrl_k_hits))

        sql_hits = filter_shortcuts("SQL")
        self.assertGreaterEqual(len(sql_hits), 1)

        cat_only = filter_shortcuts("", category="Export, Print & Security")
        self.assertGreaterEqual(len(cat_only), 5)
        self.assertTrue(all(e["category"] == "Export, Print & Security" for e in cat_only))

        # Dialog UI live filter & grouped table rendering
        dlg = ShortcutCheatSheetDialog(mode="sepia")
        try:
            self.assertEqual(len(dlg.filtered_entries), len(SHORTCUT_CATALOG))
            self.assertEqual(len(dlg.group_header_rows), 7)
            self.assertEqual(dlg.table.rowCount(), len(SHORTCUT_CATALOG) + 7)

            dlg.search_input.setText("Git")
            self.assertGreaterEqual(len(dlg.filtered_entries), 1)
            self.assertLess(len(dlg.filtered_entries), len(SHORTCUT_CATALOG))
            self.assertEqual(
                dlg.table.rowCount(),
                len(dlg.filtered_entries) + len(dlg.group_header_rows),
            )

            # Reset search restores full catalog
            dlg.search_input.setText("")
            self.assertEqual(len(dlg.filtered_entries), len(SHORTCUT_CATALOG))

            # All 3 themes apply cleanly
            for mode_name in THEME_MODES:
                self.assertEqual(dlg.apply_theme(mode=mode_name), mode_name)
        finally:
            cleanup_widget(dlg)

    def test_mainwindow_open_shortcut_cheatsheet(self) -> None:
        ensure_qapplication()
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_waveI_sc_") as td:
            win = MultiWriterApp(project_path=td)
            try:
                dlg = win.open_shortcut_cheatsheet(exec_dialog=False, initial_query="F11")
                self.assertIsInstance(dlg, ShortcutCheatSheetDialog)
                self.assertGreaterEqual(len(dlg.filtered_entries), 1)
                self.assertTrue(any("Focus" in e["action"] for e in dlg.filtered_entries))
                cleanup_widget(dlg)
            finally:
                cleanup_mainwindow(win)


class TestEditorialThemesViewportErgonomicsAndAstHygiene(unittest.TestCase):
    """Tests 3-theme QSS polish, 1366x768 non-clipping ergonomics, and strict AST hygiene."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        ensure_qapplication()

    def test_three_theme_qss_wcag_focus_rings_pills_padding_and_monospace_code(self) -> None:
        required_snippets = (
            "2px solid",
            "QComboBox#focusPresetCombo",
            "QPushButton.preset-pill",
            "padding: 10px 14px",
            "font-size: 10pt",
            "monospace",
        )
        for mode_name, css in (("light", LIGHT_THEME), ("dark", DARK_THEME), ("sepia", SEPIA_THEME)):
            self.assertEqual(get_theme_stylesheet(mode_name), css)
            for snippet in required_snippets:
                self.assertIn(snippet, css, f"Missing QSS polish {snippet!r} in {mode_name!r} theme")

    def test_compact_1366x768_viewport_ergonomics_zero_overflow(self) -> None:
        ensure_qapplication()
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_waveI_vp_") as td:
            win = MultiWriterApp(project_path=td)
            try:
                report = apply_compact_viewport_ergonomics(win, width=1366, height=768)
                self.assertEqual(report["viewport"], (1366, 768))
                self.assertTrue(report["compact_applied"])
                self.assertFalse(
                    report["toolbar_overflow"],
                    f"Toolbar overflowed 1366px: {report['estimated_toolbar_width']}px",
                )
                self.assertFalse(
                    report["statusbar_overflow"],
                    f"Status bar overflowed 1366px: {report['estimated_statusbar_width']}px",
                )
                self.assertLessEqual(report["estimated_toolbar_width"], 1366)
                self.assertLessEqual(report["estimated_statusbar_width"], 1366)
                self.assertGreaterEqual(report["workspace_available_width"], 1000)
                self.assertTrue(report["tab_scroll_buttons_enabled"])
                self.assertEqual(getattr(win, "_viewport_ergonomics", None), report)

                # Also verify wrapper method on MultiWriterApp & narrow 1024x768 resilience
                narrow = win.apply_compact_viewport_ergonomics(1024, 768)
                self.assertFalse(narrow["statusbar_overflow"])
                self.assertFalse(narrow["toolbar_overflow"])
            finally:
                cleanup_mainwindow(win)

    def test_ast_hygiene_zero_silent_except_pass_zero_pyqt6_zero_network_and_mw_loc(self) -> None:
        owned_files = (
            "multi_writer/ui/focus_presets.py",
            "multi_writer/ui/welcome_hub.py",
            "multi_writer/ui/shortcut_cheatsheet.py",
            "multi_writer/ui/theme.py",
            "multi_writer/ui/suite_tabs_mixin.py",
            "tests/test_waveI_ux_polish.py",
        )
        forbidden_net = {"urllib", "http", "requests", "socket", "ftplib", "ssl"}
        forbidden_gpl = {"PyQt6"}

        for rel in owned_files:
            full_path = REPO_ROOT / rel
            self.assertTrue(full_path.is_file(), f"Missing owned file: {rel}")
            src = full_path.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)

            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    body = node.body
                    is_silent = len(body) == 1 and (
                        isinstance(body[0], ast.Pass)
                        or (
                            isinstance(body[0], ast.Expr)
                            and isinstance(body[0].value, ast.Constant)
                            and body[0].value.value is Ellipsis
                        )
                    )
                    self.assertFalse(is_silent, f"Silent except handler in {rel}:{node.lineno}")
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        root_mod = alias.name.split(".", 1)[0]
                        self.assertNotIn(root_mod, forbidden_gpl, f"Forbidden GPL import in {rel}:{node.lineno}")
                        self.assertNotIn(root_mod, forbidden_net, f"Forbidden network import in {rel}:{node.lineno}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root_mod = node.module.split(".", 1)[0]
                    self.assertNotIn(root_mod, forbidden_gpl, f"Forbidden GPL import in {rel}:{node.lineno}")
                    self.assertNotIn(root_mod, forbidden_net, f"Forbidden network import in {rel}:{node.lineno}")

        # Verify main_window.py remains strictly modular (< 4,500 LOC)
        mw_lines = (REPO_ROOT / "multi_writer" / "ui" / "main_window.py").read_text(encoding="utf-8").splitlines()
        self.assertLess(len(mw_lines), 4500)


if __name__ == "__main__":
    unittest.main()
