"""
Comprehensive v1.2.0 UI/UX Overhaul Test Suite.
Validates cohesive Dark/Light themes, inline Find & Replace, Binder filter/actions,
MainWindow Activity Rail workspaces, collapsible Binder & default-hidden Inspector,
non-blocking Ctrl+S save, QSettings recent-project Program Files filtering,
theme-aware live preview, and Dark/Light theme parity across all editors and panels.

Designed to pass 100% cleanly on BOTH headless Linux (PYQT_AVAILABLE=False)
and real-PyQt6 Windows/macOS/Linux CI runners (PYQT_AVAILABLE=True).
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.core.project import MultiWriterProject, BinderItem
from multi_writer.data_studio.asset_shelf import FigureTableAssetShelfDock, ShelfAsset
from multi_writer.data_studio.data_viewer_widget import DataStudioWidget
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.editors.diff_viewer import ManuscriptDiffViewer
from multi_writer.editors.docx_editor import DocxEditorTab
from multi_writer.editors.latex_editor import OverleafLaTeXEditor
from multi_writer.editors.live_preview import PreviewRenderer
from multi_writer.editors.markdown_editor import OverleafMarkdownEditor
from multi_writer.plottr.timeline import PlotTimelineData, SceneCard
from multi_writer.plottr.ui_tab import PlottrTimelineTab
from multi_writer.scrivener import binder as binder_mod
from multi_writer.scrivener.binder import BinderTreeWidget
from multi_writer.scrivener.corkboard import CorkboardView, IndexCardWidget
from multi_writer.scrivener.outliner import OutlinerView
from multi_writer.ui import main_window as main_window_mod
from multi_writer.ui.assistant_pane import AntigravityDock, LocalContextDock
from multi_writer.ui.find_replace import FindReplaceBar, QPlainTextEdit as FRPlainTextEdit
from multi_writer.ui.theme import DARK_THEME, LIGHT_THEME, get_theme_tokens


_QT_APP = None


def _ensure_qt_app_if_available():
    """Initialize and retain a singleton offscreen QApplication when PyQt6 is installed."""
    global _QT_APP
    if main_window_mod.PYQT_AVAILABLE:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = main_window_mod.QApplication.instance()
        if app is None:
            app = main_window_mod.QApplication([])
        _QT_APP = app
        return app
    return None


class _InMemorySettings:
    """Isolated QSettings double so tests never read or mutate host OS user preferences."""

    def __init__(self, initial=None):
        self._store = dict(initial or {})

    def value(self, key, defaultValue=None, *args, **kwargs):
        return self._store.get(key, defaultValue)

    def setValue(self, key, val):
        self._store[key] = val

    def sync(self):
        pass


class TestThemeSystemContract(unittest.TestCase):
    """Verify DARK_THEME, LIGHT_THEME, and get_theme_tokens cover all required selectors & tokens."""

    def test_theme_qss_contains_required_selectors(self):
        required_selectors = [
            "QComboBox QAbstractItemView",
            "QTableCornerButton::section",
            "ActivityRail",
            "FindReplaceBar",
            "QFrame#BinderContainer",
            "QFrame#DocBreadcrumb",
            "QTabBar::tab",
        ]
        for selector in required_selectors:
            self.assertIn(selector, DARK_THEME, f"Missing {selector!r} in DARK_THEME")
            self.assertIn(selector, LIGHT_THEME, f"Missing {selector!r} in LIGHT_THEME")

    def test_get_theme_tokens_dark_and_light(self):
        dark_tokens = get_theme_tokens(True)
        light_tokens = get_theme_tokens(False)

        required_keys = (
            "bg",
            "surface",
            "surface_alt",
            "border",
            "text",
            "text_muted",
            "accent",
            "accent_hover",
            "card_bg",
            "card_border",
            "success",
            "warning",
            "danger",
        )
        for key in required_keys:
            self.assertIn(key, dark_tokens)
            self.assertIn(key, light_tokens)
            self.assertTrue(dark_tokens[key].startswith("#"), f"Non-hex dark token {key}")
            self.assertTrue(light_tokens[key].startswith("#"), f"Non-hex light token {key}")

        self.assertNotEqual(dark_tokens["bg"], light_tokens["bg"])
        self.assertNotEqual(dark_tokens["text"], light_tokens["text"])

        # Returned dict must be a defensive copy
        dark_tokens["bg"] = "#000000"
        self.assertNotEqual(get_theme_tokens(True)["bg"], "#000000")


class TestFindReplaceBarContract(unittest.TestCase):
    """Verify FindReplaceBar search, count, navigation, replace, case-sensitivity, and visibility."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_open_close_search_count_case_and_navigation(self):
        editor = FRPlainTextEdit()
        editor.setPlainText("Alpha beta ALPHA gamma alpha delta.")
        bar = FindReplaceBar(editor)

        self.assertEqual(bar.objectName(), "FindReplaceBar")
        self.assertTrue(bar.isHidden())

        bar.open_find(show_replace=False)
        self.assertFalse(bar.isHidden())
        self.assertTrue(bar.replace_row.isHidden())

        bar.open_find(show_replace=True)
        self.assertFalse(bar.isHidden())
        self.assertFalse(bar.replace_row.isHidden())

        # Case-insensitive match count
        bar.find_input.setText("alpha")
        self.assertEqual(bar.count_matches(), 3)
        self.assertEqual(bar.lbl_matches.text(), "3 matches")

        # Case-sensitive match count
        bar.btn_case.setChecked(True)
        self.assertEqual(bar.count_matches(), 1)
        self.assertEqual(bar.lbl_matches.text(), "1 match")

        # Missing query reports No matches
        bar.find_input.setText("nonexistent_token")
        self.assertEqual(bar.count_matches(), 0)
        self.assertEqual(bar.lbl_matches.text(), "No matches")
        self.assertFalse(bar.find_next())
        self.assertFalse(bar.find_previous())

        # Navigation forward & backward wraps cleanly
        bar.btn_case.setChecked(False)
        bar.find_input.setText("alpha")
        self.assertTrue(bar.find_next())
        self.assertTrue(bar.find_next())
        self.assertTrue(bar.find_previous())

        # Theme toggles cleanly
        bar.apply_theme(True)
        bar.apply_theme(False)

        # Close hides bar cleanly
        bar.close_bar()
        self.assertTrue(bar.isHidden())

    def test_replace_one_and_replace_all_including_latex_backslashes(self):
        editor = FRPlainTextEdit()
        editor.setPlainText("foo one Foo two foo three")
        bar = FindReplaceBar(editor)
        bar.open_find(show_replace=True)

        bar.btn_case.setChecked(True)
        bar.find_input.setText("foo")
        bar.replace_input.setText("bar")

        self.assertTrue(bar.replace_one())
        self.assertEqual(editor.toPlainText().count("bar"), 1)
        self.assertEqual(editor.toPlainText().count("Foo"), 1)

        # Replace All with case-insensitive toggle + LaTeX backslashes
        bar.btn_case.setChecked(False)
        bar.find_input.setText("foo")
        bar.replace_input.setText(r"\section{Intro}\1")
        replaced = bar.replace_all()
        self.assertEqual(replaced, 2)
        self.assertIn(r"\section{Intro}\1", editor.toPlainText())
        self.assertEqual(bar.count_matches(), 0)


class TestBinderFilterAndToolbarHelpers(unittest.TestCase):
    """Verify BinderTreeWidget.filter_items() and public toolbar helpers."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def _collect_nodes(self, tree: BinderTreeWidget):
        nodes = {}

        def _walk(node):
            item_id = node.data(0, binder_mod.Qt.ItemDataRole.UserRole)
            if item_id:
                nodes[item_id] = node
            for i in range(node.childCount()):
                _walk(node.child(i))

        for i in range(tree.topLevelItemCount()):
            _walk(tree.topLevelItem(i))
        return nodes

    def test_filter_items_matching_ancestor_visibility_and_clear(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Filter Study", template="empty")
            folder_a = proj.add_item("Part One", item_type="folder")
            folder_b = proj.add_item("Appendix", item_type="folder")
            doc_match = proj.add_item("Genomic Methods", item_type="text", parent_id=folder_a.id)
            doc_other = proj.add_item("Acknowledgements", item_type="text", parent_id=folder_b.id)
            proj.save()

            tree = BinderTreeWidget()
            tree.load_project(proj)

            visible_count = tree.filter_items("genomic")
            self.assertEqual(visible_count, 2)  # Part One (ancestor) + Genomic Methods
            nodes = self._collect_nodes(tree)
            self.assertFalse(nodes[folder_a.id].isHidden())
            self.assertFalse(nodes[doc_match.id].isHidden())
            self.assertTrue(nodes[folder_b.id].isHidden())
            self.assertTrue(nodes[doc_other.id].isHidden())

            # Empty query restores every node
            restored_count = tree.filter_items("")
            self.assertGreaterEqual(restored_count, 4)
            nodes_after = self._collect_nodes(tree)
            for iid in (folder_a.id, folder_b.id, doc_match.id, doc_other.id):
                self.assertFalse(nodes_after[iid].isHidden())

    def test_binder_toolbar_action_helpers(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Binder Helpers", template="empty")
            draft = proj.add_item("Draft", item_type="folder")
            proj.save()

            tree = BinderTreeWidget()
            tree.load_project(proj)
            self.assertTrue(tree.select_item_by_id(draft.id))

            changed_events = []
            tree.project_changed.connect(lambda: changed_events.append(1))

            with mock.patch.object(binder_mod.QInputDialog, "getText", return_value=("Subfolder A", True)):
                new_folder = tree.prompt_add_folder()
            self.assertIsNotNone(new_folder)
            self.assertEqual(new_folder.parent_id, draft.id)

            with mock.patch.object(binder_mod.QInputDialog, "getText", return_value=("Scene One", True)):
                new_doc = tree.prompt_add_document()
            self.assertIsNotNone(new_doc)
            self.assertEqual(new_doc.parent_id, new_folder.id)

            # Selecting a text document must add next doc as sibling (never nested inside text)
            self.assertTrue(tree.select_item_by_id(new_doc.id))
            with mock.patch.object(binder_mod.QInputDialog, "getText", return_value=("Scene Two", True)):
                sibling_doc = tree.prompt_add_document()
            self.assertIsNotNone(sibling_doc)
            self.assertEqual(sibling_doc.parent_id, new_folder.id)

            # Rename selected item
            self.assertTrue(tree.select_item_by_id(sibling_doc.id))
            with mock.patch.object(binder_mod.QInputDialog, "getText", return_value=("Scene Two Revised", True)):
                renamed = tree.prompt_rename_selected()
            self.assertTrue(renamed)
            self.assertEqual(proj.items[sibling_doc.id].title, "Scene Two Revised")

            # Delete selected item
            self.assertTrue(tree.select_item_by_id(sibling_doc.id))
            deleted = tree.prompt_delete_selected()
            self.assertTrue(deleted)
            self.assertGreaterEqual(len(changed_events), 5)


class TestMainWindowShellWorkspacesAndPersistence(unittest.TestCase):
    """Verify MainWindow Activity Rail, default-hidden Inspector, non-blocking Save, Theme & Recent Projects."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def _make_isolated_app(self, proj_dir, settings_store=None):
        mem_settings = _InMemorySettings(settings_store)
        with mock.patch.object(main_window_mod.MultiWriterApp, "_create_settings", staticmethod(lambda: mem_settings)):
            app = main_window_mod.MultiWriterApp(project_path=proj_dir)
        return app, mem_settings

    def _cleanup_app(self, app):
        for timer_attr in ("recovery_timer", "save_debounce_timer", "_save_status_timer", "nlp_timer"):
            tmr = getattr(app, timer_attr, None)
            if tmr is not None and hasattr(tmr, "stop"):
                tmr.stop()
        if getattr(app, "project", None) is not None:
            app.project._dirty = False
        ds_tab = getattr(app, "data_studio_tab", None)
        if ds_tab is not None and hasattr(ds_tab, "_is_dirty"):
            ds_tab._is_dirty = False
        if main_window_mod.PYQT_AVAILABLE and hasattr(app, "deleteLater"):
            app.close()
            app.deleteLater()

    def test_activity_rail_workspaces_toggles_nonblocking_save_and_theme_propagation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = os.path.join(tmpdir, "StudioProject")
            os.makedirs(proj_dir, exist_ok=True)
            app, _settings = self._make_isolated_app(proj_dir)
            try:
                # 1. Activity Rail has all 5 workspaces
                ws_keys = [k for k, *_ in app.WORKSPACES]
                self.assertEqual(ws_keys, ["write", "plan", "cite", "data", "review"])
                self.assertEqual(set(app.activity_buttons.keys()), set(ws_keys))

                # 2. Default layout: Binder visible, right Inspector/docks hidden
                self.assertTrue(app.binder_visible)
                self.assertFalse(app.inspector_visible)
                self.assertFalse(app.binder_panel.isHidden())
                self.assertTrue(app.inspector.isHidden())
                self.assertTrue(app.asset_shelf.isHidden())

                # 3. set_workspace() shows ONLY that workspace's grouped tabs
                expected_counts = {
                    "write": 4,   # Markdown, LaTeX, Word (DOCX), Scrivenings
                    "plan": 4,    # Corkboard, Outliner, Timeline, Characters
                    "cite": 1,    # References
                    "data": 1,    # Data Studio
                    "review": 1,  # Diff Viewer
                }
                for ws, exp_count in expected_counts.items():
                    app.set_workspace(ws)
                    self.assertEqual(app.current_workspace, ws)
                    self.assertTrue(app.activity_buttons[ws].isChecked())
                    visible_indices = [
                        i for i in range(app.tabs.count()) if app.tabs.isTabVisible(i)
                    ]
                    self.assertEqual(
                        len(visible_indices),
                        exp_count,
                        f"Workspace {ws!r} expected {exp_count} visible tabs, got {visible_indices}",
                    )
                    allowed_ids = {id(w) for w in app._workspace_tabs[ws]}
                    for idx in visible_indices:
                        self.assertIn(id(app.tabs.widget(idx)), allowed_ids)

                # 4. Toggle Binder & Toggle Inspector
                app.toggle_binder()
                self.assertFalse(app.binder_visible)
                self.assertTrue(app.binder_panel.isHidden())
                app.toggle_binder()
                self.assertTrue(app.binder_visible)
                self.assertFalse(app.binder_panel.isHidden())

                app.toggle_inspector()
                self.assertTrue(app.inspector_visible)
                self.assertFalse(app.inspector.isHidden())
                app.toggle_inspector()
                self.assertFalse(app.inspector_visible)
                self.assertTrue(app.inspector.isHidden())

                # 5. Non-blocking Ctrl+S save_project(): ZERO modal QMessageBox.information popup
                with mock.patch.object(main_window_mod.QMessageBox, "information") as info_mock:
                    app.save_project()
                    info_mock.assert_not_called()
                self.assertIn("datasets", app.last_save_message.lower())
                self.assertIn("datasets", app.status_lbl.text().lower())

                # 6. apply_theme(True) and apply_theme(False) propagate cleanly across all editors & panels
                app.apply_theme(True)
                self.assertTrue(app.is_dark_theme)
                app.apply_theme(False)
                self.assertFalse(app.is_dark_theme)
                theme_targets = (
                    "editor_tab",
                    "latex_editor_tab",
                    "docx_tab",
                    "corkboard",
                    "outliner",
                    "plottr_tab",
                    "diff_tab",
                    "data_studio_tab",
                    "context_dock",
                    "assistant_dock",
                    "asset_shelf",
                )
                for attr in theme_targets:
                    w = getattr(app, attr, None)
                    self.assertIsNotNone(w, f"Missing MainWindow attribute {attr}")
                    w_vars = vars(w)
                    if "last_theme_dark" in w_vars:
                        self.assertIs(w.last_theme_dark, False, f"{attr} did not receive apply_theme(False)")
                    elif "_is_dark_theme" in w_vars:
                        self.assertIs(w._is_dark_theme, False, f"{attr} did not update to Light Mode")

                app.apply_theme(True)
                self.assertTrue(app.is_dark_theme)
                for attr in theme_targets:
                    w = getattr(app, attr, None)
                    w_vars = vars(w)
                    if "last_theme_dark" in w_vars:
                        self.assertIs(w.last_theme_dark, True, f"{attr} did not receive apply_theme(True)")
                    elif "_is_dark_theme" in w_vars:
                        self.assertIs(w._is_dark_theme, True, f"{attr} did not update to Dark Mode")
            finally:
                self._cleanup_app(app)

    def test_qsettings_recent_projects_filters_program_files_and_missing_dirs(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            valid_proj_1 = os.path.join(tmpdir, "Thesis_2027")
            valid_proj_2 = os.path.join(tmpdir, "Novel_Draft")
            missing_proj = os.path.join(tmpdir, "Does_Not_Exist")
            os.makedirs(valid_proj_1, exist_ok=True)
            os.makedirs(valid_proj_2, exist_ok=True)

            dirty_recent = [
                r"C:\Program Files\Multi-Writer",
                r"c:\program files (x86)\Multi-Writer\Old_Project",
                "/opt/Program Files/Multi-Writer/Bad",
                missing_proj,
                valid_proj_1,
                valid_proj_1,  # duplicate
                valid_proj_2,
            ]

            sanitized = main_window_mod.MultiWriterApp.sanitize_recent_projects(dirty_recent)
            self.assertEqual(sanitized, [os.path.abspath(valid_proj_1), os.path.abspath(valid_proj_2)])

            # Verify startup QSettings restore drops Program Files & missing entries automatically
            app, settings = self._make_isolated_app(
                valid_proj_1,
                settings_store={"projects/recent": dirty_recent},
            )
            try:
                for p in app.recent_projects:
                    self.assertNotIn("program files", p.lower())
                    self.assertTrue(os.path.isdir(p))
                self.assertIn(os.path.abspath(valid_proj_1), app.recent_projects)
                self.assertIn(os.path.abspath(valid_proj_2), app.recent_projects)
                # Saved back cleanly without Program Files paths
                persisted = settings.value("projects/recent", [])
                for p in persisted:
                    self.assertNotIn("program files", p.lower())
            finally:
                self._cleanup_app(app)


class TestLivePreviewAndPanelsEditorsThemes(unittest.TestCase):
    """Verify theme-aware PreviewRenderer and Dark/Light apply_theme across all panels & editors."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_preview_renderer_explicit_dark_light_and_auto_tokens(self):
        sample_md = "# Analysis\n\nResult with citation [@wolberg2026] and `inline code`."

        dark_html = PreviewRenderer.render(sample_md, dark_mode=True)
        self.assertIn("--bg-color: #0f172a", dark_html)
        self.assertIn("--text-color: #e2e8f0", dark_html)
        self.assertIn("--code-bg: #1e293b", dark_html)
        self.assertIn("--border-color: #334155", dark_html)
        self.assertNotIn("@media (prefers-color-scheme: dark)", dark_html)

        light_html = PreviewRenderer.render(sample_md, dark_mode=False)
        self.assertIn("--bg-color: #ffffff", light_html)
        self.assertIn("--text-color: #1e293b", light_html)
        self.assertNotIn("--bg-color: #0f172a", light_html)
        self.assertNotIn("@media (prefers-color-scheme: dark)", light_html)

        auto_html = PreviewRenderer.render(sample_md, dark_mode=None)
        self.assertIn("@media (prefers-color-scheme: dark)", auto_html)

    def test_corkboard_and_index_card_themes_and_empty_state(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Corkboard Theme", template="empty")
            empty_folder = proj.add_item("Empty Chapter", item_type="folder")
            filled_folder = proj.add_item("Act One", item_type="folder")
            scene = proj.add_item("Opening", item_type="text", parent_id=filled_folder.id, synopsis="A dark night.")
            proj.save()

            # Direct IndexCardWidget theme toggle
            card = IndexCardWidget(scene, 420)
            self.assertTrue(card._is_dark_theme)
            self.assertIn("#1e293b", card.styleSheet())
            self.assertNotIn("#fffdf5", card.styleSheet())

            card.apply_theme(False)
            self.assertFalse(card._is_dark_theme)
            self.assertIn("#fffdf5", card.styleSheet())

            card.apply_theme(True)
            self.assertTrue(card._is_dark_theme)
            self.assertIn("#1e293b", card.styleSheet())

            # CorkboardView empty state + populated folder theme propagation
            board = CorkboardView()
            board.set_folder(proj, empty_folder.id)
            self.assertIsNotNone(board._empty_label)
            self.assertIn("no child documents", board._empty_label.text().lower())

            board.set_folder(proj, filled_folder.id)
            self.assertEqual(len(board._cards), 1)
            self.assertTrue(board._cards[0]._is_dark_theme)

            board.apply_theme(False)
            self.assertFalse(board._is_dark_theme)
            self.assertFalse(board._cards[0]._is_dark_theme)
            self.assertIn("#fffdf5", board._cards[0].styleSheet())

            board.apply_theme(True)
            self.assertTrue(board._is_dark_theme)
            self.assertTrue(board._cards[0]._is_dark_theme)
            self.assertIn("#1e293b", board._cards[0].styleSheet())

    def test_outliner_asset_shelf_datastudio_plottr_and_assistant_themes(self):
        # 1. OutlinerView
        outliner = OutlinerView()
        self.assertIn("double-click", outliner.lbl_hint.text().lower())
        outliner.apply_theme(True)
        self.assertIn("#0f172a", outliner.table.styleSheet())
        outliner.apply_theme(False)
        self.assertIn("#ffffff", outliner.table.styleSheet())

        # 2. FigureTableAssetShelfDock
        shelf = FigureTableAssetShelfDock()
        shelf.add_asset(
            ShelfAsset(
                id="fig_01",
                title="ROC Curve",
                caption="Classifier sensitivity vs specificity",
                label="fig:roc",
                asset_type="figure_svg",
                file_path="figures/roc.svg",
                content="<svg></svg>",
            )
        )
        shelf.apply_theme(True)
        self.assertTrue(shelf._is_dark_theme)
        self.assertIn("#0f172a", shelf.scroll.styleSheet())
        self.assertNotIn("#f8fafc", shelf.scroll.styleSheet())

        shelf.apply_theme(False)
        self.assertFalse(shelf._is_dark_theme)
        self.assertIn("#f8fafc", shelf.scroll.styleSheet())

        # 3. DataStudioWidget
        ds_widget = DataStudioWidget()
        ds_widget.load_dataset(TabularDataset("Metrics", ["Model", "F1"], [["CatBoost", 0.94], ["XGB", 0.91]]))
        ds_widget.apply_theme(True)
        self.assertTrue(ds_widget._is_dark_theme)
        self.assertIn("#1e293b", ds_widget.lbl_col_stats.styleSheet())
        self.assertNotIn("#f8fafc", ds_widget.lbl_col_stats.styleSheet())
        self.assertIn("#0f172a", ds_widget.plot_preview.styleSheet())
        self.assertNotIn("#ffffff", ds_widget.plot_preview.styleSheet())

        ds_widget.apply_theme(False)
        self.assertFalse(ds_widget._is_dark_theme)
        self.assertIn("#f8fafc", ds_widget.lbl_col_stats.styleSheet())
        self.assertIn("#f8fafc", ds_widget.plot_preview.styleSheet())

        # 4. PlottrTimelineTab
        tl_data = PlotTimelineData.create_template("blank")
        tl_data.set_card(
            tl_data.plotlines[0].id,
            tl_data.columns[0].id,
            SceneCard(title="Inciting Incident", description="The signal arrives."),
        )
        plottr = PlottrTimelineTab(data=tl_data)
        plottr.apply_theme(True)
        self.assertTrue(plottr._is_dark_theme)
        dark_cell = plottr.table.item(0, 0)
        self.assertIsNotNone(dark_cell)
        self.assertEqual(dark_cell.background().color().name().lower(), "#1e3a5f")
        self.assertEqual(dark_cell.foreground().color().name().lower(), "#f8fafc")

        plottr.apply_theme(False)
        self.assertFalse(plottr._is_dark_theme)
        light_cell = plottr.table.item(0, 0)
        self.assertIsNotNone(light_cell)
        self.assertEqual(light_cell.background().color().name().lower(), "#eff6ff")
        self.assertEqual(light_cell.foreground().color().name().lower(), "#0f172a")

        # 5. LocalContextDock & AntigravityDock (headless + PyQt6 safe)
        ctx_dock = LocalContextDock()
        ctx_dock.apply_theme(True)
        self.assertTrue(ctx_dock._is_dark_theme)
        ctx_dock.apply_theme(False)
        self.assertFalse(ctx_dock._is_dark_theme)

        ai_dock = AntigravityDock()
        ai_dock.apply_theme(True)
        self.assertTrue(ai_dock._is_dark_theme)
        ai_dock.apply_theme(False)
        self.assertFalse(ai_dock._is_dark_theme)

    def test_markdown_latex_docx_and_diff_viewer_themes_and_windows_paths(self):
        # 1. Markdown Editor
        md_ed = OverleafMarkdownEditor()
        md_ed.apply_theme(True)
        md_ed.apply_theme(False)
        md_ed.zoom_in()
        md_ed.zoom_out()
        md_ed.zoom_reset()
        md_ed.open_find(show_replace=False)

        # 2. LaTeX Editor
        tex_ed = OverleafLaTeXEditor()
        tex_ed.apply_theme(True)
        self.assertTrue(tex_ed._is_dark_theme)
        tex_ed.apply_theme(False)
        self.assertFalse(tex_ed._is_dark_theme)
        tex_ed.zoom_in()
        tex_ed.zoom_out()
        tex_ed.zoom_reset()
        tex_ed.open_find(show_replace=True)

        # 3. DOCX Editor
        docx_ed = DocxEditorTab()
        docx_ed.set_document_text("# Chapter One\n\nSynced from Binder.", title="Chapter One")
        self.assertIn("Chapter One", docx_ed.get_text())
        docx_ed.load_markdown_content("# Chapter Two\n\nAlias sync.", title="Chapter Two")
        self.assertIn("Chapter Two", docx_ed.get_text())
        docx_ed.apply_theme(True)
        self.assertTrue(docx_ed._is_dark_theme)
        docx_ed.apply_theme(False)
        self.assertFalse(docx_ed._is_dark_theme)
        docx_ed.zoom_in()
        docx_ed.zoom_out()
        docx_ed.zoom_reset()

        # 4. Diff Viewer: theme toggling + Windows backslash basename handling
        diff = ManuscriptDiffViewer()
        self.assertEqual(
            ManuscriptDiffViewer._display_filename(r"C:\Users\Author\Documents\chapter_1.md"),
            "chapter_1.md",
        )
        self.assertEqual(
            ManuscriptDiffViewer._display_filename("/home/author/manuscript/draft_v2.tex"),
            "draft_v2.tex",
        )
        diff.apply_theme(True)
        self.assertIn("#0f172a", diff._last_html)
        diff.set_diff("Line A\nLine B\n", "Line A\nLine B revised\n", "v1.md", "v2.md")
        self.assertIn("#0f172a", diff._last_html)
        diff.apply_theme(False)
        self.assertIn("#ffffff", diff._last_html)
        diff.apply_theme(True)
        self.assertIn("#0f172a", diff._last_html)


if __name__ == "__main__":
    unittest.main()
