"""
Wave B Regression Suite — 8 Sub-Widgets, Real-Qt Correctness & Book Sepia Parity.

Covers P0s #10, #11, #12, #13 and all P1 UI/UX/theming fixes across:
  1. multi_writer/scrivener/outliner.py
  2. multi_writer/scrivener/corkboard.py
  3. multi_writer/plottr/ui_tab.py
  4. multi_writer/scrivener/characters.py
  5. multi_writer/data_studio/data_viewer_widget.py
  6. multi_writer/data_studio/asset_shelf.py
  7. multi_writer/references/ui_tab.py
  8. multi_writer/editors/diff_viewer.py

Runs cleanly BOTH headless (`QT_AVAILABLE=False`) AND standalone under real
PySide6/PyQt6 (`QT_QPA_PLATFORM=offscreen`).
"""

import ast
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.project import BinderItem, MultiWriterProject
from tests.qt_test_helpers import emit_button_clicked_false, ensure_qapplication, sweep_orphan_qt_widgets
from multi_writer.data_studio.asset_shelf import (
    FigureTableAssetShelfDock,
    ShelfAsset,
    _escape_latex_caption,
)
from multi_writer.data_studio.data_viewer_widget import (
    DataStudioWidget,
    QTableWidgetItem as DSTableWidgetItem,
    _LocalScriptWorker,
    _SvgHtmlPreviewWidget,
    _build_airgap_script_env,
)
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.editors.diff_viewer import ManuscriptDiffViewer
from multi_writer.plottr.timeline import PlotTimelineData, SceneCard
from multi_writer.plottr.ui_tab import (
    PlottrTimelineTab,
    Qt as PlottrQt,
    QAbstractItemView as PlottrAbstractItemView,
    SceneCardDialog,
)
from multi_writer.references.manager import ReferenceItem, ReferenceManager
from multi_writer.references.ui_tab import (
    QAbstractItemView as RefAbstractItemView,
    ReferenceLibraryTab,
)
from multi_writer.scrivener.characters import (
    CharacterDossierTab,
    QMessageBox as CharMessageBox,
)
from multi_writer.scrivener.corkboard import CorkboardView, IndexCardWidget
from multi_writer.scrivener.outliner import (
    OutlinerView,
    QAbstractItemView as OutlinerAbstractItemView,
    QTableWidgetItem as OutlinerTableItem,
    Qt as OutlinerQt,
)
from multi_writer.ui.qt_compat import QT_AVAILABLE, QtWidgets
from multi_writer.ui.theme import get_theme_tokens

_QT_APP = None


def _ensure_qt_app():
    """Create or reuse a singleton offscreen QApplication when PySide6/PyQt6 is available."""
    global _QT_APP
    _QT_APP = ensure_qapplication()
    return _QT_APP


class _WaveBBaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ensure_qt_app()

    @classmethod
    def tearDownClass(cls):
        sweep_orphan_qt_widgets()
        super().tearDownClass()

    def tearDown(self):
        sweep_orphan_qt_widgets()
        super().tearDown()


class TestP0_10_OutlinerSortingAndDoubleClick(_WaveBBaseTest):
    """P0 #10: Pure-Python header sort keeps item_id_map synced; non-Title double-click allows inline editing."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="mw_wb_outliner_")
        self.proj = MultiWriterProject(self.tmpdir)
        self.proj.initialize_new(title="Outliner Sort Test", template="empty")
        self.folder = self.proj.add_item("Draft", item_type="folder")
        self.ch_z = self.proj.add_item(
            "Zebra Chapter", item_type="text", parent_id=self.folder.id,
            synopsis="Z synopsis", pov_character="Zara", location="Zurich",
            tension_rating=2, goal="Z goal",
        )
        self.ch_a = self.proj.add_item(
            "Alpha Chapter", item_type="text", parent_id=self.folder.id,
            synopsis="A synopsis", pov_character="Alice", location="Athens",
            tension_rating=9, goal="A goal",
        )
        self.ch_m = self.proj.add_item(
            "Middle Chapter", item_type="text", parent_id=self.folder.id,
            synopsis="M synopsis", pov_character="Marcus", location="Milan",
            tension_rating=5, goal="M goal",
        )
        self.proj.save_text(self.ch_z.id, "word " * 10)
        self.proj.save_text(self.ch_a.id, "word " * 50)
        self.proj.save_text(self.ch_m.id, "word " * 30)
        self.proj.save(force=True)

    def tearDown(self):
        sweep_orphan_qt_widgets()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_native_qt_sort_disabled_header_click_syncs_item_id_map_and_inline_edits(self):
        outliner = OutlinerView()
        outliner.populate(self.proj, root_folder_id=self.folder.id)

        # Native C++ Qt6 sorting must stay strictly disabled so QTableModel::sort never scrambles rows
        self.assertFalse(outliner.table.is_native_qt_sorting_enabled())
        self.assertTrue(outliner.table.isSortingEnabled())

        # Header sectionClicked must be connected unconditionally (not gated by `if not PYQT_AVAILABLE:`)
        src = (REPO_ROOT / "multi_writer" / "scrivener" / "outliner.py").read_text("utf-8")
        self.assertNotIn("if not PYQT_AVAILABLE and hasattr(hdr, \"sectionClicked\")", src)

        # Click Title header (col 0) -> ascending: Alpha, Middle, Zebra
        hdr = outliner.table.horizontalHeader()
        hdr.sectionClicked.emit(0)
        self.assertEqual(outliner.item_id_map, [self.ch_a.id, self.ch_m.id, self.ch_z.id])
        self.assertEqual(hdr.sortIndicatorSection(), 0)
        self.assertEqual(hdr.sortIndicatorOrder(), OutlinerQt.SortOrder.AscendingOrder)
        self.assertIn("Alpha Chapter", outliner.table.item(0, 0).text())

        # Second click on Title header -> descending: Zebra, Middle, Alpha
        hdr.sectionClicked.emit(0)
        self.assertEqual(outliner.item_id_map, [self.ch_z.id, self.ch_m.id, self.ch_a.id])
        self.assertEqual(hdr.sortIndicatorOrder(), OutlinerQt.SortOrder.DescendingOrder)
        self.assertIn("Zebra Chapter", outliner.table.item(0, 0).text())

        # Click Tension header (col 8) -> ascending: 2 (Zebra), 5 (Middle), 9 (Alpha)
        hdr.sectionClicked.emit(8)
        self.assertEqual(outliner.item_id_map, [self.ch_z.id, self.ch_m.id, self.ch_a.id])

        # Click Tension header again -> descending: 9 (Alpha) is now row 0!
        hdr.sectionClicked.emit(8)
        self.assertEqual(outliner.item_id_map, [self.ch_a.id, self.ch_m.id, self.ch_z.id])

        # Inline edit on row 0 Synopsis (col 1) MUST write to Alpha Chapter, NOT Zebra Chapter!
        syn_item = outliner.table.item(0, 1)
        syn_item.setText("Updated Alpha Synopsis After Sort")
        if not QT_AVAILABLE:
            outliner._on_item_changed(syn_item)
        self.assertEqual(self.proj.items[self.ch_a.id].synopsis, "Updated Alpha Synopsis After Sort")
        self.assertEqual(self.proj.items[self.ch_z.id].synopsis, "Z synopsis")

        # Inline status combo on row 0 MUST write to Alpha Chapter!
        cb_status = outliner.table.cellWidget(0, 2)
        self.assertIsNotNone(cb_status)
        cb_status.setCurrentText("Final")
        self.assertEqual(self.proj.items[self.ch_a.id].status, "Final")
        self.assertNotEqual(self.proj.items[self.ch_z.id].status, "Final")

    def test_double_click_editable_columns_does_not_hijack_only_title_or_enter_opens(self):
        outliner = OutlinerView()
        outliner.populate(self.proj, root_folder_id=self.folder.id)

        opened = []
        outliner.open_document_requested.connect(lambda doc_id: opened.append(doc_id))

        # Double-clicking editable columns (Synopsis=1, POV=6, Location=7, Tension=8, StoryDate=10, Goal=11) must NOT open doc
        for editable_col in (1, 2, 3, 6, 7, 8, 9, 10, 11):
            cell = outliner.table.item(0, editable_col)
            self.assertIsNotNone(cell)
            outliner._on_double_click(cell)
        self.assertEqual(opened, [], "Double-clicking editable columns must not hijack workspace out of Outliner")

        # Double-clicking Column 0 (Title) opens the document
        title_cell = outliner.table.item(0, 0)
        outliner._on_double_click(title_cell)
        self.assertEqual(opened, [self.ch_z.id])

        # Pressing Enter on non-editing selection also opens the document
        outliner.table.enter_pressed.emit(1)
        self.assertEqual(opened, [self.ch_z.id, self.ch_a.id])

    def test_outliner_drop_event_uses_dragdrop_copy_action_and_non_destructive_reorder(self):
        outliner = OutlinerView()
        outliner.populate(self.proj, root_folder_id=self.folder.id)

        # Must NOT use Qt6 destructive InternalMove / MoveAction
        self.assertEqual(
            outliner.table.dragDropMode(),
            OutlinerAbstractItemView.DragDropMode.DragDrop,
        )
        self.assertNotEqual(
            outliner.table.dragDropMode(),
            OutlinerAbstractItemView.DragDropMode.InternalMove,
        )
        self.assertEqual(
            outliner.table.defaultDropAction(),
            OutlinerQt.DropAction.CopyAction,
        )

        # Simulate dropEvent moving row 2 (Middle) onto row 0 (Zebra)
        class _FakePoint:
            def __init__(self, y): self._y = y
            def y(self): return self._y
            def toPoint(self): return self

        class _FakeDropEvent:
            def __init__(self, y):
                self._pt = _FakePoint(y)
                self.drop_action = None
                self.accepted = False
            def position(self): return self._pt
            def setDropAction(self, action): self.drop_action = action
            def accept(self): self.accepted = True
            def ignore(self): pass

        outliner.table.selectRow(2)
        with mock.patch.object(outliner.table, "rowAt", return_value=0):
            ev = _FakeDropEvent(0)
            outliner.table.dropEvent(ev)

        self.assertTrue(ev.accepted)
        self.assertEqual(ev.drop_action, OutlinerQt.DropAction.CopyAction)
        if QT_AVAILABLE:
            # Flush QTimer.singleShot(0, ...) deferred reorder under real Qt6
            QtWidgets.QApplication.processEvents()
        self.assertEqual(outliner.item_id_map, [self.ch_m.id, self.ch_z.id, self.ch_a.id])
        self.assertEqual(self.proj.items[self.folder.id].children, [self.ch_m.id, self.ch_z.id, self.ch_a.id])


class TestP0_11_DataStudioPreviewPresetsWorkbookAndInsert(_WaveBBaseTest):
    """P0 #11 + P0 #12 + P1s in DataStudioWidget."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="mw_wb_ds_")
        self.proj = MultiWriterProject(self.tmpdir)
        self.proj.initialize_new(title="Data Studio Wave B", template="empty")
        self.ds = TabularDataset(
            name="CohortMetrics",
            columns=["Group", "ScoreA", "ScoreB"],
            rows=[
                ["Ctrl", 10.0, 20.0],
                ["Ctrl", 12.0, 22.0],
                ["Treat", 18.0, 35.0],
                ["Treat", 21.0, 40.0],
            ],
        )

    def tearDown(self):
        sweep_orphan_qt_widgets()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_preview_backend_uses_svg_html_preview_widget_not_bare_textbrowser(self):
        widget = DataStudioWidget()
        self.assertIsInstance(widget.plot_preview, _SvgHtmlPreviewWidget)
        self.assertIsInstance(widget.dashboard_preview, _SvgHtmlPreviewWidget)

        widget.load_dataset(self.ds)
        self.assertIn("<svg", widget._last_rendered_svg)
        self.assertIn("<svg", widget.plot_preview.get_rendered_svg())

        # Dashboard builds cleanly and provides QTextDocument-safe fallback HTML
        dash_html = widget.build_dashboard()
        self.assertIn("Executive Dashboard", dash_html)
        fallback = widget._render_dashboard_fallback_html(widget.dashboard)
        self.assertIn("<table", fallback)
        self.assertIn("CohortMetrics", fallback)

    def test_clicked_false_and_signal_arity_safety(self):
        widget = DataStudioWidget()
        widget.load_dataset(self.ds)

        # Simulate Qt6 QPushButton.clicked(False)
        emit_button_clicked_false(widget.btn_wb_sync_ds)
        self.assertEqual(widget.workbook.get_sheet("Sheet1").get_value(0, 0), "Group")

        emit_button_clicked_false(widget.btn_dash_refresh)
        self.assertIsNotNone(widget.dashboard)

        # Simulate Qt6 4-arg currentCellChanged and 1-arg currentTextChanged
        widget._on_cell_selected(0, 1, -1, -1)
        self.assertIn("ScoreA", widget.lbl_col_stats.text())
        widget._on_math_preset_changed("Biostats Mann-Whitney U Test")

    def test_all_six_biostats_presets_populate_and_run_cleanly(self):
        widget = DataStudioWidget()
        widget.load_dataset(self.ds)

        biostats_presets = [
            "Biostats Mann-Whitney U Test",
            "Biostats Kruskal-Wallis H Test",
            "Biostats Fisher Exact 2x2 & Clopper-Pearson CI",
            "Biostats Logistic Regression (IRLS)",
            "Biostats Kaplan-Meier & Log-Rank Survival",
            "Biostats ROC / PR / Brier / ECE Calibration",
        ]
        for preset in biostats_presets:
            widget.cb_math_preset.setCurrentText(preset)
            widget._on_math_preset_changed(preset)
            inp = widget.txt_math_input.toPlainText().strip()
            self.assertTrue(len(inp) > 10, f"Preset {preset!r} left txt_math_input empty/stale")
            widget._on_run_math_analytics()
            out = widget.txt_math_output.toPlainText()
            self.assertNotIn("Execution Error", out, f"Preset {preset!r} failed:\n{out}")

    def test_unified_insert_plot_seam_prevents_double_insert(self):
        widget = DataStudioWidget()
        widget.set_project(self.proj)
        widget.load_dataset(self.ds)

        unified_hits = []
        md_hits = []
        tex_hits = []
        widget.insert_plot_requested.connect(lambda m, l: unified_hits.append((m, l)))
        widget.insert_markdown_requested.connect(lambda m: md_hits.append(m))
        widget.insert_latex_requested.connect(lambda l: tex_hits.append(l))

        # 1. Bound MainWindow unified handler -> emits ONLY insert_plot_requested ONCE
        widget._unified_insert_handler_bound = True
        widget._on_insert_plot_to_editor()
        self.assertEqual(len(unified_hits), 1)
        self.assertIn("![", unified_hits[0][0])
        self.assertIn("\\begin{figure}", unified_hits[0][1])
        self.assertEqual(md_hits, [])
        self.assertEqual(tex_hits, [])

        # 2. Legacy standalone widget mode -> preserves dual signals for backwards compatibility
        unified_hits.clear()
        widget._unified_insert_handler_bound = False
        widget._on_insert_plot_to_editor()
        self.assertEqual(unified_hits, [])
        self.assertEqual(len(md_hits), 1)
        self.assertEqual(len(tex_hits), 1)

    def test_workbook_inline_edit_knime_and_script_workspace_persistence(self):
        w1 = DataStudioWidget()
        w1.set_project(self.proj)
        w1.load_dataset(self.ds)

        # Direct wb_grid cell edit persists into CalcSheet + evaluates formula
        w1.add_workbook_sheet("Budget")
        sh = w1.workbook.get_sheet("Budget")
        sh.set_cell(0, 0, 10)
        sh.set_cell(1, 0, 25)
        w1._refresh_workbook_grid()

        if QT_AVAILABLE:
            w1.wb_grid.setRowCount(3)
            w1.wb_grid.setItem(2, 0, DSTableWidgetItem("=SUM(A1:A2)"))
        else:
            it = DSTableWidgetItem("=SUM(A1:A2)")
            it._row = 2
            it._col = 0
            w1._on_wb_cell_changed(it)
        self.assertAlmostEqual(float(w1.workbook.get_sheet("Budget").get_value(2, 0)), 35.0, places=5)

        # KNIME steps + Script editor code
        w1.add_knime_node("RowFilter", {"column": "Group", "operator": "==", "value": "Treat"})
        w1.cb_script_lang.setCurrentText("R (Rscript)")
        w1.txt_script_editor.setPlainText("cat('hello from R\\n')")

        state = w1.get_workspace_state()
        self.assertIn("workbook", state)
        self.assertIn("knime_steps", state)
        self.assertIn("script_editor", state)
        w1.save_to_project()

        # Fresh widget restores workbook, KNIME steps, and script editor
        w2 = DataStudioWidget()
        w2.set_project(self.proj)
        self.assertIn("Budget", w2.workbook.sheets)
        self.assertAlmostEqual(float(w2.workbook.get_sheet("Budget").get_value(2, 0)), 35.0, places=5)
        self.assertEqual(len(w2._knime_steps), 1)
        self.assertEqual(w2._knime_steps[0]["type"], "RowFilter")
        self.assertEqual(w2.cb_script_lang.currentText(), "R (Rscript)")
        self.assertIn("hello from R", w2.txt_script_editor.toPlainText())
        self.assertFalse(w2._is_dirty)

    def test_script_runner_airgap_env_tempdir_cleanup_and_worker_cancel(self):
        env = _build_airgap_script_env("/tmp/fake_mpl")
        self.assertEqual(env["NO_PROXY"], "*")
        self.assertEqual(env["HTTP_PROXY"], "")
        self.assertEqual(env["HTTPS_PROXY"], "")
        self.assertEqual(env["MPLBACKEND"], "Agg")

        # Verify TemporaryDirectory leaves zero mw_ds_runner_* leftovers
        before = {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("mw_ds_runner_")}
        widget = DataStudioWidget()
        widget.set_project(self.proj)
        widget.load_dataset(self.ds)
        res = widget.run_local_script(
            "import os; print('NO_PROXY=' + os.environ.get('NO_PROXY', ''))",
            language="Python",
            allow_execute=True,
            blocking=True,
        )
        after = {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("mw_ds_runner_")}
        self.assertTrue(res["executed"])
        self.assertIn("NO_PROXY=*", res["stdout"])
        self.assertEqual(after - before, set(), "TemporaryDirectory leaked mw_ds_runner_* folder")
        self.assertTrue(hasattr(_LocalScriptWorker, "cancel"))
        widget.shutdown()


class TestP0_12_And_P0_13_PlottrAndCharacters(_WaveBBaseTest):
    """P0 #12 (clicked(False)) and P0 #13 (Plottr non-destructive dropEvent) + Binder sync + Cancel."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="mw_wb_plottr_")
        self.proj = MultiWriterProject(self.tmpdir)
        self.proj.initialize_new(title="Plottr & Chars Wave B", template="novel")

    def tearDown(self):
        sweep_orphan_qt_widgets()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_plottr_clear_filters_clicked_false_refreshes_matrix(self):
        tl = PlotTimelineData.create_template("blank")
        tl.cards.clear()
        tl.set_card(tl.plotlines[0].id, tl.columns[0].id, SceneCard(title="Alpha", characters=["Elena"]))
        tl.set_card(tl.plotlines[0].id, tl.columns[1].id, SceneCard(title="Beta", characters=["Marcus"]))
        tab = PlottrTimelineTab(data=tl)

        tab.set_filters(character="Elena")
        self.assertEqual(len(tab.get_visible_cards()), 1)

        # Qt6 QPushButton.clicked emits False; must still refresh matrix and restore all 2 cards!
        emit_button_clicked_false(tab.btn_clear_filters)
        self.assertEqual(len(tab.get_visible_cards()), 2)

    def test_plottr_drop_event_uses_copy_action_and_preserves_both_swapped_cells(self):
        tl = PlotTimelineData.create_template("blank")
        l0 = tl.plotlines[0].id
        c0, c1 = tl.columns[0].id, tl.columns[1].id
        tl.set_card(l0, c0, SceneCard(title="Opening"))
        tl.set_card(l0, c1, SceneCard(title="Climax"))
        tab = PlottrTimelineTab(data=tl)

        # Must NOT use destructive InternalMove
        if QT_AVAILABLE:
            self.assertNotEqual(
                tab.table.dragDropMode(),
                PlottrAbstractItemView.DragDropMode.InternalMove,
            )

        # Simulate a drag-and-drop from (0, 0) -> (0, 1) with a drop event probe
        class _FakePoint:
            def __init__(self, x, y):
                self._x, self._y = x, y
            def x(self): return self._x
            def y(self): return self._y
            def toPoint(self): return self

        class _FakeDropEvent:
            def __init__(self, x, y):
                self._pt = _FakePoint(x, y)
                self.drop_action = None
                self.accepted = False
                self.ignored = False
            def position(self): return self._pt
            def setDropAction(self, action): self.drop_action = action
            def accept(self): self.accepted = True
            def ignore(self): self.ignored = True

        tab.table._drag_origin = (0, 0)
        with mock.patch.object(tab.table, "rowAt", return_value=0), \
             mock.patch.object(tab.table, "columnAt", return_value=1):
            ev = _FakeDropEvent(1, 0)
            tab.table.dropEvent(ev)

        self.assertTrue(ev.accepted)
        self.assertEqual(ev.drop_action, PlottrQt.DropAction.CopyAction)
        # Verify BOTH swapped cards remain intact in PlotTimelineData
        self.assertEqual(tab.data.get_card(l0, c0).title, "Climax")
        self.assertEqual(tab.data.get_card(l0, c1).title, "Opening")

    def test_plottr_sync_to_binder_emits_binder_changed_and_scene_dialog_has_cancel(self):
        tl = PlotTimelineData.create_template("blank")
        tl.set_card(tl.plotlines[0].id, tl.columns[0].id, SceneCard(title="Beat One", description="Desc"))
        tab = PlottrTimelineTab(data=tl)
        tab.set_project(self.proj)
        tab.data = tl
        tab._refresh_matrix()

        binder_signals = []
        tab.binder_changed.connect(lambda: binder_signals.append(True))
        with mock.patch("multi_writer.plottr.ui_tab.QMessageBox.information"):
            tab._sync_to_binder()
        self.assertEqual(len(binder_signals), 1)

        # SceneCardDialog has Cancel button + Sepia styling
        dlg = SceneCardDialog(SceneCard(title="Test"), dark=False, mode="sepia")
        self.assertEqual(dlg.btn_cancel.text(), "Cancel")
        sepia = get_theme_tokens(mode="sepia")
        self.assertIn(sepia["surface"], dlg.styleSheet())

    def test_characters_save_clicked_false_shows_popup_and_save_current_if_dirty(self):
        tab = CharacterDossierTab()
        tab.load_project(self.proj)
        if tab.list_entities.count() == 0:
            tab._add_character()
        tab.name_in.setText("Elena Vance")
        tab.bio_in.setPlainText("Lead investigator.")

        # Qt6 clicked(False) must still pass show_popup=True to _save_sheet!
        with mock.patch.object(CharMessageBox, "information") as mock_info:
            emit_button_clicked_false(tab.btn_save_sheet)
            mock_info.assert_called_once()

        # save_current_if_dirty returns False when clean, True and saves silently when dirty
        self.assertFalse(tab.save_current_if_dirty())
        tab.goal_in.setText("Decode the cipher")
        self.assertTrue(tab._dirty_form)
        with mock.patch.object(CharMessageBox, "information") as mock_info2:
            self.assertTrue(tab.save_current_if_dirty())
            mock_info2.assert_not_called()
        self.assertFalse(tab._dirty_form)
        saved_md = self.proj.get_text(tab.current_char_id)
        self.assertIn("Decode the cipher", saved_md)


class TestAssetShelfReferencesAndBookSepiaAcrossAllEightWidgets(_WaveBBaseTest):
    """Asset Shelf LaTeX escaping, References Tab C auto-focus + NoEditTriggers, and Book Sepia parity across all 8 widgets."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="mw_wb_theme_")
        self.proj = MultiWriterProject(self.tmpdir)
        self.proj.initialize_new(title="Sepia Study", template="empty")
        self.folder = self.proj.add_item("Manuscript", item_type="folder")
        self.scene = self.proj.add_item("Chapter 1", item_type="text", parent_id=self.folder.id, synopsis="Warm paper.")
        self.proj.save_text(self.scene.id, "See [@wolberg2026] and [@missing99].")
        self.proj.save(force=True)

    def tearDown(self):
        sweep_orphan_qt_widgets()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_asset_shelf_latex_caption_escaping_and_signal_arity(self):
        self.assertEqual(
            _escape_latex_caption("Cohort_1 95% A&B #2"),
            r"Cohort\_1 95\% A\&B \#2",
        )
        # Idempotent on already-escaped sequences
        self.assertEqual(
            _escape_latex_caption(r"Already \_ \% \& \# escaped"),
            r"Already \_ \% \& \# escaped",
        )

        shelf = FigureTableAssetShelfDock()
        emitted = []
        shelf.insert_latex_requested.connect(lambda code: emitted.append(code))
        asset = ShelfAsset(
            id="fig_roc",
            title="ROC_Curve",
            caption="Sensitivity_95% for A&B #1",
            label="fig:roc_1",
            asset_type="figure_svg",
            file_path="figures/roc_1.svg",
            content="<svg></svg>",
        )
        shelf._insert_to_latex(asset)
        self.assertEqual(len(emitted), 1)
        self.assertIn(r"\caption{Sensitivity\_95\% for A\&B \#1}", emitted[0])
        self.assertIn(r"\includegraphics[width=0.85\linewidth]{figures/roc_1.svg}", emitted[0])

        # currentTextChanged 1-arg signal works cleanly
        shelf.cb_filter.currentTextChanged.emit("Figures Only")

    def test_references_tab_c_auto_focus_no_edit_triggers_cancel_and_signal_arity(self):
        mgr = ReferenceManager()
        mgr.add(ReferenceItem(citekey="wolberg2026", title="CNV Workflow", authors=["Wolberg, Y."], year="2026", journal="Bioinformatics"))
        tab = ReferenceLibraryTab(mgr, project=self.proj)

        # Table must block unpersisted inline cell edits
        self.assertEqual(tab.table.editTriggers(), RefAbstractItemView.EditTrigger.NoEditTriggers)

        # Tab starts on index 0 (Details); Citation Audit auto-focuses Tab C (Audit & Notes, index 2)
        tab.inspector_tabs.setCurrentIndex(0)
        audit = tab.run_citation_audit()
        self.assertEqual(audit["missing_keys"], ["missing99"])
        self.assertEqual(tab.inspector_tabs.currentIndex(), 2)

        # Lookup also auto-focuses Tab C
        tab.inspector_tabs.setCurrentIndex(0)
        with mock.patch(
            "multi_writer.references.ui_tab.fetch_identifier_metadata",
            return_value={
                "source": "CrossRef",
                "identifier_type": "doi",
                "identifier": "10.1000/test",
                "citekey": "test2026",
                "title": "Test",
                "authors": ["Doe, J."],
                "year": "2026",
                "retracted": False,
                "retraction_notice": "",
                "item": None,
            },
        ):
            tab.lookup_identifier("10.1000/test", allow_network=True, add_to_library=False)
        self.assertEqual(tab.inspector_tabs.currentIndex(), 2)

        # Extract PDF Notes also auto-focuses Tab C
        tab.inspector_tabs.setCurrentIndex(0)
        with mock.patch("multi_writer.references.ui_tab.extract_pdf_annotations", return_value=[]):
            tab.extract_pdf_notes(pdf_path="/tmp/dummy.pdf")
        self.assertEqual(tab.inspector_tabs.currentIndex(), 2)

        # Add Entry dialog has Cancel button & Sepia theme
        tab.apply_theme(False, mode="sepia")
        diag = tab._build_add_entry_dialog()
        self.assertEqual(diag._btn_cancel.text(), "Cancel")
        self.assertIn(get_theme_tokens(mode="sepia")["surface"], diag.styleSheet())

        # currentTextChanged 1-arg signal works cleanly
        tab.cb_style.currentTextChanged.emit("IEEE")

    def test_book_sepia_parity_across_all_eight_widgets(self):
        sepia = get_theme_tokens(mode="sepia")

        # 1. OutlinerView
        outliner = OutlinerView()
        outliner.apply_theme(False, mode="sepia")
        self.assertIn(sepia["editor_bg"], outliner.table.styleSheet())
        self.assertIn(sepia["border"], outliner.table.styleSheet())

        # 2. CorkboardView + newly rendered IndexCardWidget + empty label + translucent synopsis
        board = CorkboardView()
        board.apply_theme(False, mode="sepia")
        self.assertIn(sepia["text_muted"], board._empty_label.styleSheet())
        board.set_folder(self.proj, self.folder.id)
        self.assertEqual(len(board._cards), 1)
        card = board._cards[0]
        self.assertEqual(card._theme_mode, "sepia")
        self.assertIn(sepia["card_bg"], card.styleSheet())
        self.assertIn("rgba(", card.txt_synopsis.styleSheet())

        # 3. PlottrTimelineTab (no #ffffff/#eff6ff bleed in Sepia matrix cells!)
        tl = PlotTimelineData.create_template("blank")
        tl.cards.clear()
        tl.set_card(tl.plotlines[0].id, tl.columns[0].id, SceneCard(title="Sepia Beat"))
        plottr = PlottrTimelineTab(data=tl)
        plottr.apply_theme(False, mode="sepia")
        card_cell = plottr.table.item(0, 0)
        empty_cell = plottr.table.item(0, 1)
        self.assertEqual(card_cell.background().color().name().lower(), sepia["accent_subtle"])
        self.assertEqual(card_cell.foreground().color().name().lower(), sepia["text"])
        self.assertEqual(empty_cell.background().color().name().lower(), sepia["editor_bg"])

        # 4. CharacterDossierTab (including role_in QComboBox!)
        chars = CharacterDossierTab()
        chars.apply_theme(False, mode="sepia")
        self.assertIn(sepia["input_bg"], chars.role_in.styleSheet())
        self.assertIn(sepia["text"], chars.role_in.styleSheet())
        self.assertIn(sepia["editor_bg"], chars.list_entities.styleSheet())

        # 5. DataStudioWidget (including _wrap_plot_html, txt_math_input, grid, wb_grid, txt_search)
        ds_w = DataStudioWidget()
        ds_w.apply_theme(False, mode="sepia")
        self.assertIn(sepia["surface"], ds_w._wrap_plot_html("<svg></svg>"))
        self.assertIn(sepia["editor_bg"], ds_w.txt_math_input.styleSheet())
        self.assertIn(sepia["editor_bg"], ds_w.grid.styleSheet())
        self.assertIn(sepia["editor_bg"], ds_w.wb_grid.styleSheet())
        self.assertIn(sepia["input_bg"], ds_w.txt_search.styleSheet())
        self.assertIn(sepia["accent"], ds_w.btn_open.styleSheet())

        # 6. FigureTableAssetShelfDock (scroll AND cards use Sepia parchment, not #ffffff!)
        shelf = FigureTableAssetShelfDock()
        shelf.apply_theme(False, mode="sepia")
        shelf_card = shelf._create_asset_card(
            ShelfAsset("s1", "Plot", "Cap", "fig:1", "figure_svg", "figures/a.svg", "<svg/>")
        )
        self.assertIn(sepia["card_bg"], shelf_card.styleSheet())
        self.assertNotIn("#ffffff", shelf_card.styleSheet().lower())

        # 7. ReferenceLibraryTab
        refs = ReferenceLibraryTab(ReferenceManager())
        refs.apply_theme(False, mode="sepia")
        self.assertIn(sepia["editor_bg"], refs.table.styleSheet())
        self.assertIn(sepia["editor_bg"], refs.txt_raw_bibtex.styleSheet())
        self.assertIn(sepia["input_bg"], refs.search_input.styleSheet())

        # 8. ManuscriptDiffViewer (no hardcoded #4f46e5 over Sepia!)
        diff = ManuscriptDiffViewer()
        diff.apply_theme(False, mode="sepia")
        self.assertNotIn("#4f46e5", diff.project_bar_widget.styleSheet().lower())
        self.assertNotIn("#4f46e5", diff.toolbar_widget.styleSheet().lower())
        self.assertIn(sepia["accent"], diff.project_bar_widget.styleSheet().lower())
        self.assertIn(sepia["editor_bg"], diff._last_html.lower())

    def test_zero_silent_except_pass_in_all_eight_owned_modules(self):
        owned = [
            "multi_writer/scrivener/outliner.py",
            "multi_writer/scrivener/corkboard.py",
            "multi_writer/plottr/ui_tab.py",
            "multi_writer/scrivener/characters.py",
            "multi_writer/data_studio/data_viewer_widget.py",
            "multi_writer/data_studio/asset_shelf.py",
            "multi_writer/references/ui_tab.py",
            "multi_writer/editors/diff_viewer.py",
        ]
        for rel in owned:
            tree = ast.parse((REPO_ROOT / rel).read_text("utf-8"), filename=rel)
            hits = [
                n.lineno
                for n in ast.walk(tree)
                if isinstance(n, ast.ExceptHandler)
                and len(n.body) == 1
                and isinstance(n.body[0], ast.Pass)
            ]
            self.assertEqual(hits, [], f"Silent except: pass found in {rel} at lines {hits}")


if __name__ == "__main__":
    unittest.main()
