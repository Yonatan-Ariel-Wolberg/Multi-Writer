"""
Wave K Live UI Internationalization Regression Suite
======================================================================
Verifies live, reversible, lossless 6-locale UI translation (`en`, `es`, `fr`,
`de`, `ar` RTL, `he` RTL) in `multi_writer/core/i18n.py`:
  1. 100% catalog key parity across all 6 locales with >= 130 idiomatic keys
     and genuine non-English translations across menus, submenus, all 14+
     workspace tabs, actions, docks, and status strings.
  2. `translate_ui_text()` English-phrase lookup with whitespace normalization,
     Qt `&` mnemonic preservation (without corrupting literal `' & '`),
     trailing `...` / `:` / dropdown arrow / `(Ctrl+...)` shortcut suffix
     preservation, leading icon/glyph prefix preservation, and custom JSON
     language pack compatibility.
  3. `retranslate_widget_tree()` across BOTH a realistic Qt/headless window
     mock AND a real `MultiWriterApp` instance, cycling
     `en -> es -> fr -> de -> ar -> he -> en`, verifying menus, nested
     submenus, actions, tooltips, all 14 tabs, docks, buttons, group boxes,
     labels, placeholders, child `retranslate_ui()` hooks, RTL/LTR flipping,
     and 100% lossless restoration back to English + idempotency.
  4. `save_locale_preference()` / `load_locale_preference()` atomic persistence
     and corrupt/missing/invalid JSON fallback resilience.
  5. AST hygiene: zero silent `except ...: pass` and zero network imports in
     `multi_writer/core/i18n.py`.
"""

from __future__ import annotations

import ast
import json
import os
import pathlib
import sys
import tempfile
import unittest
from typing import Any, Dict, List, Optional, Tuple

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.i18n import (
    BUILTIN_CATALOGS,
    I18nManager,
    apply_qt_layout_direction,
    get_default_locale_config_path,
    get_locale,
    is_rtl,
    load_locale_json,
    load_locale_preference,
    retranslate_widget_tree,
    save_locale_preference,
    set_locale,
    t,
    translate_ui_text,
)
from multi_writer.ui.headless_qt import QT_AVAILABLE, Qt
from tests.qt_test_helpers import cleanup_mainwindow, ensure_qapplication


# ---------------------------------------------------------------------------
# Realistic Qt-Compatible Window Mock (Exercises Real Qt & Headless Contracts)
# ---------------------------------------------------------------------------


class _MockPropertyMixin:
    def __init__(self) -> None:
        self._props: Dict[str, Any] = {}
        self._layout_direction: Any = None

    def setProperty(self, name: str, val: Any) -> None:
        self._props[name] = val

    def property(self, name: str) -> Any:
        return self._props.get(name)

    def setLayoutDirection(self, direction: Any) -> None:
        self._layout_direction = direction

    def layoutDirection(self) -> Any:
        return self._layout_direction


class _MockAction(_MockPropertyMixin):
    def __init__(self, text: str = "", tooltip: str = "", *, separator: bool = False, submenu: Any = None) -> None:
        super().__init__()
        self._text = text
        self._tooltip = tooltip
        self._separator = separator
        self._submenu = submenu

    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:
        self._text = str(text)

    def toolTip(self) -> str:
        return self._tooltip

    def setToolTip(self, tip: str) -> None:
        self._tooltip = str(tip)

    def isSeparator(self) -> bool:
        return self._separator

    def menu(self) -> Any:
        return self._submenu


class _MockMenu(_MockPropertyMixin):
    def __init__(self, title: str = "") -> None:
        super().__init__()
        self._title = title
        self._actions: List[_MockAction] = []
        self._submenus: List["_MockMenu"] = []

    def title(self) -> str:
        return self._title

    def setTitle(self, title: str) -> None:
        self._title = str(title)

    def addAction(self, text_or_action: Any, tooltip: str = "") -> _MockAction:
        if isinstance(text_or_action, _MockAction):
            act = text_or_action
        else:
            act = _MockAction(str(text_or_action), tooltip=tooltip)
        self._actions.append(act)
        return act

    def addSeparator(self) -> _MockAction:
        sep = _MockAction("", separator=True)
        self._actions.append(sep)
        return sep

    def addMenu(self, title: str) -> "_MockMenu":
        sub = _MockMenu(title)
        self._submenus.append(sub)
        self._actions.append(_MockAction(title, submenu=sub))
        return sub

    def actions(self) -> List[_MockAction]:
        return list(self._actions)


class _MockMenuBar(_MockPropertyMixin):
    def __init__(self) -> None:
        super().__init__()
        self._menus: List[_MockMenu] = []

    def addMenu(self, title: str) -> _MockMenu:
        menu = _MockMenu(title)
        self._menus.append(menu)
        return menu

    def actions(self) -> List[_MockAction]:
        return [_MockAction(m.title(), submenu=m) for m in self._menus]


class _MockTabWidget(_MockPropertyMixin):
    def __init__(self) -> None:
        super().__init__()
        self._tabs: List[Tuple[Any, str]] = []

    def addTab(self, widget: Any, label: str) -> int:
        idx = len(self._tabs)
        self._tabs.append((widget, str(label)))
        return idx

    def count(self) -> int:
        return len(self._tabs)

    def widget(self, idx: int) -> Any:
        return self._tabs[idx][0]

    def tabText(self, idx: int) -> str:
        return self._tabs[idx][1]

    def setTabText(self, idx: int, label: str) -> None:
        self._tabs[idx] = (self._tabs[idx][0], str(label))


class _MockDockWidget(_MockPropertyMixin):
    def __init__(self, title: str, child: Any = None) -> None:
        super().__init__()
        self._window_title = str(title)
        self._widget = child

    def windowTitle(self) -> str:
        return self._window_title

    def setWindowTitle(self, title: str) -> None:
        self._window_title = str(title)

    def widget(self) -> Any:
        return self._widget


class _MockPushButton(_MockPropertyMixin):
    def __init__(self, text: str, tooltip: str = "") -> None:
        super().__init__()
        self._text = str(text)
        self._tooltip = str(tooltip)

    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:
        self._text = str(text)

    def toolTip(self) -> str:
        return self._tooltip

    def setToolTip(self, tip: str) -> None:
        self._tooltip = str(tip)


class _MockToolButton(_MockPushButton):
    def __init__(self, text: str, popup_menu: Optional[_MockMenu] = None) -> None:
        super().__init__(text)
        self._menu = popup_menu

    def menu(self) -> Optional[_MockMenu]:
        return self._menu


class _MockCheckBox(_MockPushButton):
    pass


class _MockLabel(_MockPushButton):
    pass


class _MockGroupBox(_MockPropertyMixin):
    def __init__(self, title: str) -> None:
        super().__init__()
        self._title = str(title)
        self._widgets: List[Any] = []

    def title(self) -> str:
        return self._title

    def setTitle(self, title: str) -> None:
        self._title = str(title)

    def add_child(self, widget: Any) -> None:
        self._widgets.append(widget)


class _MockLineEdit(_MockPropertyMixin):
    def __init__(self, text: str = "", placeholder: str = "") -> None:
        super().__init__()
        self._text = str(text)
        self._placeholder = str(placeholder)

    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:
        self._text = str(text)

    def placeholderText(self) -> str:
        return self._placeholder

    def setPlaceholderText(self, text: str) -> None:
        self._placeholder = str(text)


class _MockPlainTextEdit(_MockPropertyMixin):
    def __init__(self, content: str) -> None:
        super().__init__()
        self._content = str(content)

    def toPlainText(self) -> str:
        return self._content

    def text(self) -> str:
        return self._content

    def setText(self, text: str) -> None:
        self._content = str(text)


class _MockCustomRetranslatePanel(_MockPropertyMixin):
    def __init__(self) -> None:
        super().__init__()
        self.retranslate_calls: List[str] = []
        self.header_lbl = _MockLabel("Local Git Collaboration")

    def retranslate_ui(self) -> None:
        self.retranslate_calls.append(get_locale())
        self.header_lbl.setText(t("git.panel_title"))


class _MockMainWindow(_MockPropertyMixin):
    def __init__(self) -> None:
        super().__init__()
        self._menu_bar = _MockMenuBar()
        self.tabs = _MockTabWidget()
        self._docks: List[_MockDockWidget] = []
        self._widgets: List[Any] = []

        # Populate all 8 top-level menus + nested submenus + actions
        m_file = self._menu_bar.addMenu("&File")
        m_file.addAction("New Project", tooltip="New Project")
        m_file.addAction("Open Project...")
        m_file.addMenu("Recent Projects")
        m_file.addAction("Save")
        m_file.addAction("Save As...")
        m_file.addAction("Compile / Export...")
        m_file.addAction("Print")
        m_import = m_file.addMenu("Import")
        m_import.addAction("Import Scrivener (.scriv)...")
        m_export = m_file.addMenu("Export")
        m_export.addAction("Export PDF")
        m_export.addAction("Export DOCX")
        m_export.addAction("Export ODT")
        m_export.addAction("Export EPUB")
        m_export.addAction("Export HTML")
        m_vault = m_file.addMenu("Encrypted Vault & Security")
        m_vault.addAction("Export to Encrypted Vault (.mwvault)...")
        m_file.addSeparator()
        m_file.addAction("Quit")

        m_edit = self._menu_bar.addMenu("&Edit")
        m_edit.addAction("Undo")
        m_edit.addAction("Redo")
        m_edit.addAction("Cut")
        m_edit.addAction("Copy")
        m_edit.addAction("Paste")
        m_edit.addAction("Find & Replace (Ctrl+H)")

        m_view = self._menu_bar.addMenu("&View")
        m_view.addAction("Command Palette...")
        m_view.addAction("Focus Mode")
        m_view.addAction("Typewriter Mode")
        m_panels = m_view.addMenu("Panels")
        m_panels.addAction("Inspector")
        m_panels.addAction("AI Assistant")
        m_app = m_view.addMenu("Appearance")
        m_app.addAction("Dark Mode")
        m_app.addAction("Light Mode")
        m_app.addAction("Sepia Mode")

        m_plan = self._menu_bar.addMenu("&Plan")
        m_cols = m_plan.addMenu("Binder Smart Collections")
        m_cols.addAction("All Documents")

        m_review = self._menu_bar.addMenu("&Review")
        m_review.addAction("Grammar Check")
        m_review.addAction("Spell Check")

        m_tools = self._menu_bar.addMenu("&Tools")
        m_tools.addAction("Switch UI Language / RTL...")
        m_tools.addAction("Privacy Pre-Flight")
        m_tools.addAction("Offline Dictation")
        m_tools.addAction("Smart Diagrams")
        m_tools.addAction("Support Diagnostics")
        m_tools.addAction("Settings")

        m_insert = self._menu_bar.addMenu("&Insert")
        m_insert.addAction("Insert Symbol")
        m_insert.addAction("Insert Table")
        m_insert.addAction("Insert Figure")

        m_help = self._menu_bar.addMenu("&Help")
        m_help.addAction("About")

        # Populate all 14 canonical workspace tabs
        self.all_14_tabs = [
            "Markdown",
            "LaTeX",
            "Word (DOCX)",
            "Scrivenings",
            "Corkboard",
            "Outliner",
            "Timeline",
            "Characters",
            "References",
            "Data Studio",
            "Diff Viewer",
            "Slide Studio",
            "Notebook Studio",
            "Git Collab",
        ]
        self.custom_panel = _MockCustomRetranslatePanel()
        self.manuscript_editor = _MockPlainTextEdit("Save")  # Must NEVER be touched!
        for tab_name in self.all_14_tabs:
            page = self.custom_panel if tab_name == "Git Collab" else (
                self.manuscript_editor if tab_name == "Markdown" else _MockPropertyMixin()
            )
            self.tabs.addTab(page, tab_name)

        # Populate docks
        self.dock_inspector = _MockDockWidget("Inspector")
        self.dock_outline = _MockDockWidget("Document Outline")
        self.dock_ai = _MockDockWidget("Offline AI Assistant (Air-Gapped)")
        self.dock_shelf = _MockDockWidget("🎨 Figures & Tables Shelf")
        self._docks.extend([self.dock_inspector, self.dock_outline, self.dock_ai, self.dock_shelf])

        # Populate buttons, checkboxes, group box, labels, search input
        self.btn_bold = _MockPushButton("Bold", tooltip="Bold")
        self.btn_inline = _MockPushButton("Inline Code")
        self.btn_code_block = _MockPushButton("Code Block")
        popup_export = _MockMenu("Export")
        popup_export.addAction("Export PDF")
        self.btn_export_drop = _MockToolButton("Export ▾", popup_menu=popup_export)
        self.chk_preview = _MockCheckBox("Live Preview")
        self.grp_binder = _MockGroupBox("Binder")
        self.lbl_status = _MockLabel("● Ready")
        self.lbl_saved = _MockLabel("Saved")
        self.lbl_unsaved = _MockLabel("Unsaved changes")
        self.edt_filter = _MockLineEdit(text="Save", placeholder="Filter binder...")
        self._widgets.extend(
            [
                self.btn_bold,
                self.btn_inline,
                self.btn_code_block,
                self.btn_export_drop,
                self.chk_preview,
                self.grp_binder,
                self.lbl_status,
                self.lbl_saved,
                self.lbl_unsaved,
                self.edt_filter,
            ]
        )

    def menuBar(self) -> _MockMenuBar:
        return self._menu_bar


# ---------------------------------------------------------------------------
# Test Cases
# ---------------------------------------------------------------------------


class TestBuiltinCatalogParityAndCoverage(unittest.TestCase):
    """Verifies >= 130 idiomatic keys with 100% parity across all 6 locales."""

    ALL_LOCALES = ("en", "es", "fr", "de", "ar", "he")
    NON_EN_LOCALES = ("es", "fr", "de", "ar", "he")

    def test_six_locales_have_exact_key_parity_and_minimum_key_count(self):
        mgr = I18nManager("en")
        for loc in self.ALL_LOCALES:
            self.assertIn(loc, BUILTIN_CATALOGS)
            self.assertIn(loc, mgr.available_locales())

        en_keys = set(BUILTIN_CATALOGS["en"].keys())
        self.assertGreaterEqual(
            len(en_keys),
            130,
            f"Expected >= 130 built-in keys per locale, found {len(en_keys)}",
        )

        for loc in self.ALL_LOCALES:
            loc_keys = set(BUILTIN_CATALOGS[loc].keys())
            self.assertEqual(
                loc_keys,
                en_keys,
                f"Locale {loc!r} key set diverges from canonical 'en' catalog",
            )
            for key, val in BUILTIN_CATALOGS[loc].items():
                self.assertIsInstance(val, str, f"Non-string value for {loc}.{key}")
                self.assertTrue(val.strip(), f"Empty translation value for {loc}.{key}")

    def test_duplicate_english_phrases_translate_consistently(self):
        en_to_keys: Dict[str, List[str]] = {}
        for key, en_val in BUILTIN_CATALOGS["en"].items():
            en_to_keys.setdefault(en_val.strip().lower(), []).append(key)

        for en_phrase, keys in en_to_keys.items():
            if len(keys) <= 1:
                continue
            for loc in self.NON_EN_LOCALES:
                vals = {BUILTIN_CATALOGS[loc][k] for k in keys}
                self.assertEqual(
                    len(vals),
                    1,
                    f"Duplicate English phrase {en_phrase!r} ({keys}) has divergent {loc!r} values: {vals}",
                )

    def test_core_menus_tabs_and_actions_have_non_english_translations(self):
        required_english_phrases = [
            # Top-level menus & submenus
            "File",
            "Edit",
            "View",
            "Plan",
            "Review",
            "Tools",
            "Insert",
            "Help",
            "Recent Projects",
            "Import",
            "Export",
            "Encrypted Vault & Security",
            "Panels",
            "Appearance",
            "Binder Smart Collections",
            # Workspace tabs
            "Markdown",
            "Markdown Editor",
            "LaTeX",
            "LaTeX Editor",
            "Word (DOCX)",
            "Scrivenings",
            "Corkboard",
            "Outliner",
            "Timeline",
            "Characters",
            "References",
            "Data Studio",
            "Diff Viewer",
            "Slide Studio",
            "Notebook Studio",
            "Git Collab",
            # Core actions & controls
            "New Project",
            "Open Project",
            "Save",
            "Save As",
            "Compile / Export",
            "Print",
            "Quit",
            "Undo",
            "Redo",
            "Cut",
            "Copy",
            "Paste",
            "Find & Replace",
            "Command Palette",
            "Switch UI Language / RTL",
            "Settings",
            "About",
            "Inline Code",
            "Code Block",
            "Insert Symbol",
            "Insert Table",
            "Insert Figure",
            "Bold",
            "Italic",
            "Underline",
            "Focus Mode",
            "Typewriter Mode",
            "Dark Mode",
            "Light Mode",
            "Sepia Mode",
            "Live Preview",
            "Binder",
            "Inspector",
            "Document Outline",
            "AI Assistant",
            "Project Search",
            "Grammar Check",
            "Spell Check",
            "Privacy Pre-Flight",
            "Offline Dictation",
            "Smart Diagrams",
            "Support Diagnostics",
            "Export PDF",
            "Export DOCX",
            "Export ODT",
            "Export EPUB",
            "Export HTML",
            "Ready",
            "Saved",
            "Unsaved changes",
        ]

        for loc in self.NON_EN_LOCALES:
            for phrase in required_english_phrases:
                translated = translate_ui_text(phrase, locale=loc)
                self.assertNotEqual(
                    translated,
                    phrase,
                    f"Core UI term {phrase!r} was NOT translated for locale {loc!r}",
                )


class TestTranslateUiTextHelper(unittest.TestCase):
    """Tests `translate_ui_text()` normalization, mnemonics, suffixes, icons, and fallbacks."""

    def tearDown(self):
        set_locale("en")
        super().tearDown()

    def test_mnemonics_literal_ampersands_suffixes_and_whitespace(self):
        # Leading Qt mnemonics preserved cleanly
        self.assertEqual(translate_ui_text("&File", "es"), "&Archivo")
        self.assertEqual(translate_ui_text("&Edit", "fr"), "&Édition")
        self.assertEqual(translate_ui_text("&View", "de"), "&Ansicht")
        self.assertEqual(translate_ui_text("&Tools", "ar"), "&أدوات")
        self.assertEqual(translate_ui_text("&Help", "he"), "&עזרה")

        # Literal " & " is NOT corrupted as a mnemonic
        self.assertEqual(translate_ui_text("Find & Replace", "es"), "Buscar y reemplazar")
        self.assertEqual(translate_ui_text("Find && Replace", "es"), "Buscar y reemplazar")
        self.assertEqual(
            translate_ui_text("Encrypted Vault & Security", "de"),
            "Verschlüsselter Tresor & Sicherheit",
        )

        # Trailing ellipsis, colon, dropdown arrow, and shortcut suffixes preserved
        self.assertEqual(translate_ui_text("Save As...", "es"), "Guardar como...")
        self.assertEqual(translate_ui_text("Save As...", "fr"), "Enregistrer sous...")
        self.assertEqual(
            translate_ui_text("Switch UI Language / RTL...", "de"),
            "UI-Sprache / RTL wechseln...",
        )
        self.assertEqual(translate_ui_text("UI Language:", "es"), "Idioma de la interfaz:")
        self.assertEqual(
            translate_ui_text("Find & Replace (Ctrl+H)", "es"),
            "Buscar y reemplazar (Ctrl+H)",
        )
        self.assertEqual(translate_ui_text("Export ▾", "fr"), "Exporter ▾")
        self.assertEqual(translate_ui_text("⌘ Commands  Ctrl+K", "es"), "⌘ Comandos  Ctrl+K")

        # Leading/trailing whitespace & case-insensitive fallback
        self.assertEqual(translate_ui_text("  Save  ", "de"), "  Speichern  ")
        self.assertEqual(translate_ui_text("project binder", "es"), "Archivador del proyecto")

        # Non-ASCII icons & compound prefixes
        self.assertEqual(translate_ui_text("● Ready", "fr"), "● Prêt")
        self.assertEqual(translate_ui_text("● Ready", "ar"), "● جاهز")
        self.assertEqual(translate_ui_text("● Ready", "he"), "● מוכן")
        self.assertEqual(translate_ui_text("✎\nWrite", "es"), "✎\nEscribir")
        self.assertEqual(
            translate_ui_text("🎨 Figures & Tables Shelf", "de"),
            "🎨 Abbildungs- & Tabellenablage",
        )
        self.assertEqual(
            translate_ui_text("Collection: All Documents", "es"),
            "Colección: Todos los documentos",
        )

        # Untranslated strings & English lossless identity
        self.assertEqual(translate_ui_text("Untranslated Chapter Title", "es"), "Untranslated Chapter Title")
        self.assertEqual(translate_ui_text("&File", "en"), "&File")
        self.assertEqual(translate_ui_text("", "es"), "")

    def test_custom_json_locale_works_with_translate_ui_text(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveK_json_") as tmp:
            pt_file = os.path.join(tmp, "pt.json")
            with open(pt_file, "w", encoding="utf-8") as fh:
                json.dump({"menu.file": "Ficheiro", "action.save": "Guardar"}, fh)
            code = load_locale_json(pt_file)
            self.assertEqual(code, "pt")
            self.assertEqual(translate_ui_text("&File", "pt"), "&Ficheiro")
            self.assertEqual(translate_ui_text("Save", "pt"), "Guardar")


class TestRetranslateWidgetTreeRealisticMock(unittest.TestCase):
    """Tests reversible, idempotent `retranslate_widget_tree()` on a complete mock Qt window."""

    def tearDown(self):
        set_locale("en")
        super().tearDown()

    def test_full_six_locale_cycle_and_lossless_english_restoration(self):
        win = _MockMainWindow()

        def capture_snapshot() -> Dict[str, Any]:
            menus = []
            for m in win.menuBar()._menus:
                sub_snap = [(s.title(), [a.text() for a in s.actions() if not a.isSeparator()]) for s in m._submenus]
                act_snap = [
                    (a.text(), a.toolTip())
                    for a in m.actions()
                    if not a.isSeparator() and a.menu() is None
                ]
                menus.append((m.title(), act_snap, sub_snap))
            return {
                "menus": menus,
                "tabs": [win.tabs.tabText(i) for i in range(win.tabs.count())],
                "docks": [d.windowTitle() for d in win._docks],
                "widgets": [
                    win.btn_bold.text(),
                    win.btn_bold.toolTip(),
                    win.btn_inline.text(),
                    win.btn_code_block.text(),
                    win.btn_export_drop.text(),
                    win.btn_export_drop.menu().title(),
                    win.btn_export_drop.menu().actions()[0].text(),
                    win.chk_preview.text(),
                    win.grp_binder.title(),
                    win.lbl_status.text(),
                    win.lbl_saved.text(),
                    win.lbl_unsaved.text(),
                    win.edt_filter.placeholderText(),
                    win.custom_panel.header_lbl.text(),
                ],
                "user_content": (win.edt_filter.text(), win.manuscript_editor.toPlainText()),
            }

        orig_snap = capture_snapshot()

        for loc in ("es", "fr", "de", "ar", "he"):
            summary = retranslate_widget_tree(win, loc)
            self.assertEqual(summary["locale"], loc)
            self.assertEqual(
                summary["total_updated"],
                summary["menus"]
                + summary["actions"]
                + summary["tabs"]
                + summary["docks"]
                + summary["widgets"],
            )
            self.assertGreaterEqual(summary["menus"], 15)
            self.assertGreaterEqual(summary["actions"], 35)
            self.assertEqual(summary["tabs"], 14)
            self.assertEqual(summary["docks"], 4)
            self.assertGreaterEqual(summary["widgets"], 10)

            # Verify RTL/LTR layout direction
            expected_dir = "rtl" if loc in ("ar", "he") else "ltr"
            self.assertEqual(getattr(win, "_mw_layout_direction", None), expected_dir)
            expected_ld = (
                (Qt.LayoutDirection.RightToLeft if expected_dir == "rtl" else Qt.LayoutDirection.LeftToRight)
                if QT_AVAILABLE
                else expected_dir
            )
            self.assertEqual(win.layoutDirection(), expected_ld)

            # Verify ALL 8 top-level menus changed
            top_titles = [m.title() for m in win.menuBar()._menus]
            orig_top_titles = [m[0] for m in orig_snap["menus"]]
            for o, n in zip(orig_top_titles, top_titles):
                self.assertNotEqual(n, o, f"Top-level menu {o!r} failed to translate for {loc!r}")
                self.assertTrue(n.startswith("&"), f"Mnemonic '&' lost for {o!r} -> {n!r}")

            # Verify ALL 14 workspace tabs changed
            cur_tabs = [win.tabs.tabText(i) for i in range(win.tabs.count())]
            self.assertEqual(len(cur_tabs), 14)
            for o_tab, n_tab in zip(orig_snap["tabs"], cur_tabs):
                self.assertNotEqual(n_tab, o_tab, f"Tab {o_tab!r} did not translate in {loc!r}")

            # Verify ALL 4 docks changed
            cur_docks = [d.windowTitle() for d in win._docks]
            for o_dock, n_dock in zip(orig_snap["docks"], cur_docks):
                self.assertNotEqual(n_dock, o_dock, f"Dock {o_dock!r} did not translate in {loc!r}")

            # Verify buttons, popup menu, checkbox, groupbox, labels, placeholder, and custom panel
            self.assertNotEqual(win.btn_bold.text(), "Bold")
            self.assertNotEqual(win.btn_inline.text(), "Inline Code")
            self.assertNotEqual(win.btn_export_drop.text(), "Export ▾")
            self.assertTrue(win.btn_export_drop.text().endswith("▾"))
            self.assertNotEqual(win.btn_export_drop.menu().actions()[0].text(), "Export PDF")
            self.assertNotEqual(win.chk_preview.text(), "Live Preview")
            self.assertNotEqual(win.grp_binder.title(), "Binder")
            self.assertTrue(win.lbl_status.text().startswith("● "))
            self.assertNotEqual(win.lbl_status.text(), "● Ready")
            self.assertNotEqual(win.edt_filter.placeholderText(), "Filter binder...")
            self.assertEqual(win.custom_panel.retranslate_calls[-1], loc)
            self.assertEqual(win.custom_panel.header_lbl.text(), t("git.panel_title", locale=loc))

            # User-entered text & manuscript body MUST remain completely untouched
            self.assertEqual(win.edt_filter.text(), "Save")
            self.assertEqual(win.manuscript_editor.toPlainText(), "Save")

            # Verify original English caches remain intact
            self.assertEqual(getattr(win.tabs, "_mw_i18n_orig_tabs", None), orig_snap["tabs"])
            self.assertEqual(getattr(win.dock_inspector, "_mw_i18n_orig_title", None), "Inspector")
            self.assertEqual(getattr(win.btn_bold, "_mw_i18n_orig_text", None), "Bold")

        # Restore back to English and verify 100% lossless round-trip!
        restored_summary = retranslate_widget_tree(win, "en")
        self.assertEqual(restored_summary["locale"], "en")
        self.assertEqual(restored_summary["tabs"], 14)
        self.assertEqual(restored_summary["docks"], 4)
        self.assertEqual(getattr(win, "_mw_layout_direction", None), "ltr")
        self.assertEqual(capture_snapshot(), orig_snap)

        # Idempotency: re-running with same locale performs 0 redundant updates
        idem = retranslate_widget_tree(win, "en")
        self.assertEqual(idem["total_updated"], 0)
        self.assertEqual(capture_snapshot(), orig_snap)


class TestRetranslateRealMultiWriterApp(unittest.TestCase):
    """End-to-end live retranslation test on real `MultiWriterApp` with `ensure_qapplication()`."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def tearDown(self):
        set_locale("en")
        super().tearDown()

    @staticmethod
    def _collect_menus(menu_bar: Any) -> Dict[str, List[str]]:
        collected: Dict[str, List[str]] = {}

        def _walk(menu: Any, path: str = "") -> None:
            key = f"{path}{menu.title()}"
            collected[key] = [
                a.text()
                for a in menu.actions()
                if not (callable(getattr(a, "isSeparator", None)) and a.isSeparator())
                and not (callable(getattr(a, "menu", None)) and a.menu() is not None)
            ]
            for sub in getattr(menu, "_submenus", []):
                _walk(sub, key + " > ")
            for act in menu.actions():
                sub_fn = getattr(act, "menu", None)
                sub = sub_fn() if callable(sub_fn) else None
                if sub is not None and f"{key} > {sub.title()}" not in collected:
                    _walk(sub, key + " > ")

        top_menus = list(getattr(menu_bar, "_menus", []))
        if not top_menus and callable(getattr(menu_bar, "actions", None)):
            top_menus = [a.menu() for a in menu_bar.actions() if callable(getattr(a, "menu", None)) and a.menu() is not None]
        for m in top_menus:
            _walk(m)
        return collected

    def test_real_mainwindow_retranslates_all_menus_14_tabs_docks_buttons_and_restores_en(self):
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_waveK_real_app_") as tmp:
            win = MultiWriterApp(project_path=tmp)
            try:
                orig_menus = self._collect_menus(win.menuBar())
                orig_tabs = [win.tabs.tabText(i) for i in range(win.tabs.count())]
                orig_rail = {k: b.text() for k, b in win.activity_buttons.items()}
                orig_status = win.status_lbl.text()
                orig_save_btn = win.btn_minimal_save.text()
                orig_export_btn = win.btn_minimal_export.text()
                orig_ai_dock_title = win.assistant_dock.windowTitle()

                self.assertEqual(len(orig_tabs), 14)

                for loc in ("es", "fr", "de", "ar", "he"):
                    summary = retranslate_widget_tree(win, loc)
                    self.assertEqual(summary["locale"], loc)
                    self.assertGreaterEqual(summary["menus"], 14)
                    self.assertGreaterEqual(summary["actions"], 100)
                    self.assertEqual(summary["tabs"], 14)
                    self.assertGreaterEqual(summary["docks"], 1)
                    self.assertGreaterEqual(summary["widgets"], 20)

                    # RTL vs LTR direction check
                    expected_dir = "rtl" if loc in ("ar", "he") else "ltr"
                    self.assertEqual(getattr(win, "_mw_layout_direction", None), expected_dir)
                    if QT_AVAILABLE and hasattr(win, "layoutDirection"):
                        expected_qt_dir = (
                            Qt.LayoutDirection.RightToLeft
                            if expected_dir == "rtl"
                            else Qt.LayoutDirection.LeftToRight
                        )
                        self.assertEqual(win.layoutDirection(), expected_qt_dir)

                    # Core top-level menus (File, Edit, View, Tools) translated
                    cur_menus = self._collect_menus(win.menuBar())
                    for expected_menu_key in ("menu.file", "menu.edit", "menu.view", "menu.tools"):
                        expected_title = f"&{t(expected_menu_key, locale=loc)}"
                        self.assertIn(
                            expected_title,
                            cur_menus,
                            f"Expected translated menu {expected_title!r} missing in {loc!r}: {list(cur_menus.keys())[:10]}",
                        )

                    # ALL 14 workspace tabs genuinely changed
                    cur_tabs = [win.tabs.tabText(i) for i in range(win.tabs.count())]
                    for o_tab, n_tab in zip(orig_tabs, cur_tabs):
                        self.assertNotEqual(
                            n_tab,
                            o_tab,
                            f"MultiWriterApp tab {o_tab!r} stayed unchanged in {loc!r}",
                        )

                    # Dock, buttons, rail, and status label genuinely changed
                    self.assertNotEqual(win.assistant_dock.windowTitle(), orig_ai_dock_title)
                    self.assertNotEqual(win.btn_minimal_save.text(), orig_save_btn)
                    self.assertNotEqual(win.btn_minimal_export.text(), orig_export_btn)
                    self.assertNotEqual(win.status_lbl.text(), orig_status)
                    for k, orig_lbl in orig_rail.items():
                        self.assertNotEqual(win.activity_buttons[k].text(), orig_lbl)

                    # GitCollabPanel retranslated in sync
                    if getattr(win, "git_collab_panel", None) is not None and hasattr(
                        win.git_collab_panel, "btn_commit"
                    ):
                        self.assertEqual(
                            win.git_collab_panel.btn_commit.text(),
                            t("git.commit_locally", locale=loc),
                        )

                # Switch back to English -> 100% exact restoration
                res_en = retranslate_widget_tree(win, "en")
                self.assertEqual(res_en["locale"], "en")
                self.assertEqual(res_en["tabs"], 14)
                self.assertEqual(getattr(win, "_mw_layout_direction", None), "ltr")

                self.assertEqual(self._collect_menus(win.menuBar()), orig_menus)
                self.assertEqual([win.tabs.tabText(i) for i in range(win.tabs.count())], orig_tabs)
                self.assertEqual({k: b.text() for k, b in win.activity_buttons.items()}, orig_rail)
                self.assertEqual(win.status_lbl.text(), orig_status)
                self.assertEqual(win.btn_minimal_save.text(), orig_save_btn)
                self.assertEqual(win.btn_minimal_export.text(), orig_export_btn)
                self.assertEqual(win.assistant_dock.windowTitle(), orig_ai_dock_title)
            finally:
                cleanup_mainwindow(win)


class TestLocalePreferencePersistence(unittest.TestCase):
    """Tests atomic offline locale persistence & corrupt-file resilience."""

    def test_default_config_path_location(self):
        default_path = get_default_locale_config_path()
        self.assertTrue(default_path.endswith(os.path.join(".config", "Multi-Writer", "locale.json")))

    def test_atomic_save_load_roundtrip_and_normalization(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveK_pref_") as tmp:
            cfg = os.path.join(tmp, "nested", "locale.json")
            # Missing file falls back cleanly to "en"
            self.assertEqual(load_locale_preference(cfg), "en")

            for loc in ("es", "fr", "de", "ar", "he", "en"):
                saved = save_locale_preference(loc, config_path=cfg)
                self.assertEqual(saved, loc)
                self.assertTrue(os.path.isfile(cfg))
                with open(cfg, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                self.assertEqual(raw, {"locale": loc})
                self.assertEqual(load_locale_preference(cfg), loc)

            # Regional tags normalize cleanly on save
            self.assertEqual(save_locale_preference("ar-EG", config_path=cfg), "ar")
            self.assertEqual(load_locale_preference(cfg), "ar")
            self.assertEqual(save_locale_preference("he_IL", config_path=cfg), "he")
            self.assertEqual(load_locale_preference(cfg), "he")

            # Verify atomic write leaves zero stray temporary files
            leftovers = [f for f in os.listdir(os.path.dirname(cfg)) if f.endswith(".tmp")]
            self.assertEqual(leftovers, [])

            # Invalid locale rejected cleanly without corrupting existing preference
            with self.assertRaises(ValueError):
                save_locale_preference("zz-nonexistent", config_path=cfg)
            self.assertEqual(load_locale_preference(cfg), "he")

    def test_corrupt_and_malformed_json_fallback_to_en(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveK_corrupt_") as tmp:
            cfg = os.path.join(tmp, "locale.json")
            malformed_payloads = [
                "",
                "{corrupt json without closing brace",
                "[]",
                "null",
                "{}",
                '{"locale": ""}',
                '{"locale": 12345}',
                '{"locale": "xx-unsupported"}',
            ]
            for payload in malformed_payloads:
                with open(cfg, "w", encoding="utf-8") as fh:
                    fh.write(payload)
                self.assertEqual(
                    load_locale_preference(cfg),
                    "en",
                    f"Expected 'en' fallback for malformed payload: {payload!r}",
                )


class TestWaveKI18nAstHygiene(unittest.TestCase):
    """Enforces zero silent `except ...: pass` and zero network imports in Wave K i18n files."""

    def test_zero_silent_except_pass_and_zero_network_deps(self):
        owned = (
            REPO_ROOT / "multi_writer" / "core" / "i18n.py",
            REPO_ROOT / "tests" / "test_waveK_i18n_live.py",
        )
        forbidden_net_modules = {"urllib", "http", "requests", "socket", "ftplib", "ssl"}

        for path in owned:
            self.assertTrue(path.is_file(), f"Missing owned file: {path}")
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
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
                    self.assertFalse(
                        is_silent,
                        f"Silent except handler found in {path.name}:{node.lineno}",
                    )
                if path.name == "i18n.py":
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            root_mod = alias.name.split(".", 1)[0]
                            self.assertNotIn(root_mod, forbidden_net_modules)
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        root_mod = node.module.split(".", 1)[0]
                        self.assertNotIn(root_mod, forbidden_net_modules)


if __name__ == "__main__":
    unittest.main()
