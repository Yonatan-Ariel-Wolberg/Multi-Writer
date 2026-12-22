"""
Comprehensive Unit Tests for Data Studio Crash-Safe Serialization,
Atomic Exports, Automatic Project Persistence, MainWindow Save/Close Integration,
and Encrypted Vault Round-Trips.
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.core.project import MultiWriterProject
from multi_writer.core.security import VaultEncryption
from multi_writer.data_studio.dataset import TabularDataset, TabularDataLoader
from multi_writer.data_studio.data_viewer_widget import (
    DataStudioWidget,
    QMessageBox as DSMessageBox,
    QTableWidgetItem,
    PYQT_AVAILABLE,
)
from multi_writer.ui import main_window as main_window_mod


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


class _FakeCloseEvent:
    def __init__(self):
        self._accepted = True

    def accept(self):
        self._accepted = True

    def ignore(self):
        self._accepted = False

    def isAccepted(self):
        return self._accepted


def _make_close_event():
    """Return a real QCloseEvent when PyQt6 is installed so QMainWindow.closeEvent accepts it."""
    if main_window_mod.PYQT_AVAILABLE:
        from PyQt6.QtGui import QCloseEvent
        return QCloseEvent()
    return _FakeCloseEvent()


class TestTabularDatasetSerializationAndAtomicExports(unittest.TestCase):
    """Task 1: TabularDataset.to_dict()/from_dict() and atomic CSV/TSV/XLSX exports."""

    def test_to_dict_and_from_dict_roundtrip_mixed_types(self):
        ds = TabularDataset(
            name="Clinical_Cohort",
            columns=["Sample", "Score", "VisitDate", "Formula", "Notes", "Passed"],
            rows=[
                ["S001", 98.5, "2026-01-15", "=SUM(B1:B3)", "", True],
                ["S002", 84, "2026-02-20", "=B1 + B2", None, False],
                ["S003", 91.25, "2026-03-10", "=AVERAGE(B1:B2)", "Reviewed", True],
            ],
        )

        payload = ds.to_dict()
        # Must be strictly JSON-serializable
        raw_json = json.dumps(payload, allow_nan=False)
        reloaded = TabularDataset.from_dict(json.loads(raw_json))

        self.assertEqual(reloaded.name, "Clinical_Cohort")
        self.assertEqual(reloaded.columns, ds.columns)
        self.assertEqual(reloaded.rows, ds.rows)
        self.assertEqual(reloaded.col_types["Sample"], "text")
        self.assertEqual(reloaded.col_types["Score"], "numeric")
        self.assertEqual(reloaded.col_types["VisitDate"], "date")
        self.assertEqual(reloaded.col_types["Formula"], "text")
        self.assertEqual(reloaded.col_types["Passed"], "boolean")
        self.assertEqual(reloaded.col_types, ds.col_types)
        # Empty cells preserved exactly ("" vs None)
        self.assertEqual(reloaded.rows[0][4], "")
        self.assertIsNone(reloaded.rows[1][4])
        # Formula string preserved verbatim
        self.assertEqual(reloaded.rows[0][3], "=SUM(B1:B3)")
        self.assertEqual(reloaded.evaluate_cell_formula("=SUM(B1:B3)"), 98.5 + 84 + 91.25)

    def test_to_dict_handles_non_finite_floats_and_from_dict_handles_malformed_inputs(self):
        ds = TabularDataset("Edge", ["x", "y"], [[float("nan"), float("inf")], [1.5, -2.5]])
        payload = ds.to_dict()
        # Strict JSON rejects NaN/Infinity; to_dict must sanitize them
        serialized = json.dumps(payload, allow_nan=False)
        restored = TabularDataset.from_dict(json.loads(serialized))
        self.assertIsNone(restored.rows[0][0])
        self.assertIsNone(restored.rows[0][1])
        self.assertEqual(restored.rows[1], [1.5, -2.5])

        # Completely malformed inputs must never crash
        for bad in (None, [], "corrupt", 12345):
            empty = TabularDataset.from_dict(bad)
            self.assertEqual(empty.name, "Dataset")
            self.assertEqual(empty.columns, [])
            self.assertEqual(empty.rows, [])

        # Missing/malformed subfields
        partial = TabularDataset.from_dict({
            "name": "",
            "columns": ["A", "B"],
            "rows": [["only_one"], ["too", "many", "cells"], "junk_row", {"A": "dict_a", "B": "42"}],
            "col_types": {"A": "invalid_type", "MissingCol": "numeric"},
        })
        self.assertEqual(partial.name, "Dataset")
        self.assertEqual(partial.columns, ["A", "B"])
        self.assertEqual(partial.rows, [["only_one", ""], ["too", "many"], ["dict_a", "42"]])
        self.assertEqual(partial.col_types["A"], "text")
        self.assertNotIn("MissingCol", partial.col_types)

    def test_atomic_save_csv_tsv_excel_no_tmp_residue_and_roundtrip(self):
        ds = TabularDataset(
            name="Benchmarks",
            columns=["Caller", "Precision", "Recall", "Active"],
            rows=[
                ["CANOES", 0.91, 0.88, True],
                ["GATK-gCNV", 0.95, 0.92, True],
                ["XHMM", 0.89, 0.79, False],
            ],
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "sub_csv", "export.csv")
            tsv_path = os.path.join(tmpdir, "sub_tsv", "export.tsv")
            xlsx_path = os.path.join(tmpdir, "sub_xlsx", "export.xlsx")

            TabularDataLoader.save_csv(ds, csv_path)
            TabularDataLoader.save_tsv(ds, tsv_path)
            TabularDataLoader.save_excel(ds, xlsx_path)

            # Assert zero .tmp_ residue across every output directory
            for sub in ("sub_csv", "sub_tsv", "sub_xlsx"):
                entries = os.listdir(os.path.join(tmpdir, sub))
                tmp_leftovers = [e for e in entries if ".tmp_" in e]
                self.assertEqual(tmp_leftovers, [], f"Temp residue left in {sub}: {entries}")

            # Verify CSV round-trip
            ds_csv = TabularDataLoader.load_file(csv_path)
            self.assertEqual(ds_csv.columns, ds.columns)
            self.assertEqual(ds_csv.row_count, 3)
            self.assertEqual(ds_csv.rows[1][0], "GATK-gCNV")
            self.assertAlmostEqual(float(ds_csv.rows[1][1]), 0.95)

            # Verify TSV round-trip
            ds_tsv = TabularDataLoader.load_file(tsv_path)
            self.assertEqual(ds_tsv.columns, ds.columns)
            self.assertEqual(ds_tsv.row_count, 3)
            self.assertEqual(ds_tsv.rows[2][0], "XHMM")
            self.assertAlmostEqual(float(ds_tsv.rows[2][2]), 0.79)

            # Verify XLSX round-trip
            ds_xlsx = TabularDataLoader.load_excel(xlsx_path)
            self.assertEqual(ds_xlsx.columns, ds.columns)
            self.assertEqual(ds_xlsx.row_count, 3)
            self.assertEqual(ds_xlsx.rows[0][0], "CANOES")
            self.assertAlmostEqual(float(ds_xlsx.rows[0][1]), 0.91)
            self.assertIs(ds_xlsx.rows[0][3], True)
            self.assertIs(ds_xlsx.rows[2][3], False)

    def test_atomic_save_preserves_existing_file_on_write_failure(self):
        ds = TabularDataset("Safe", ["K", "V"], [["a", 1]])
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "existing.csv")
            with open(csv_path, "w", encoding="utf-8") as fh:
                fh.write("ORIGINAL_CONTENT\n")

            with mock.patch("multi_writer.data_studio.dataset.atomic_write", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    TabularDataLoader.save_csv(ds, csv_path)

            with open(csv_path, "r", encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "ORIGINAL_CONTENT\n")


class TestDataStudioProjectPersistence(unittest.TestCase):
    """Task 2: Full DataStudioWidget save_to_project / load_from_project / set_project persistence."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def _make_sample_dataset(self) -> TabularDataset:
        return TabularDataset(
            name="Experiments",
            columns=["Group", "Yield", "Error", "Date"],
            rows=[
                ["Control", 42.5, 1.2, "2026-01-10"],
                ["Treated_A", 68.0, 2.1, "2026-01-11"],
                ["Treated_B", 74.3, 1.8, "2026-01-12"],
            ],
        )

    def test_empty_workspace_save_creates_no_clutter(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Empty Studio", template="empty")

            widget = DataStudioWidget()
            widget.set_project(proj)
            self.assertFalse(widget._is_dirty)

            saved = widget.save_to_project()
            self.assertIsNone(saved)
            self.assertFalse(os.path.exists(os.path.join(tmpdir, "data_studio", "workspace.json")))
            self.assertFalse(os.path.exists(os.path.join(tmpdir, "data_studio", "active_dataset.csv")))

    def test_full_persistence_roundtrip_edits_chart_config_filter_and_math_report(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Persistence Test", template="academic")

            w1 = DataStudioWidget()
            modified_events = []
            w1.data_modified.connect(lambda: modified_events.append("modified"))
            w1.set_project(proj)
            self.assertFalse(w1._is_dirty)
            self.assertEqual(len(modified_events), 0)

            # 1. Interactive load triggers dirty & data_modified
            ds = self._make_sample_dataset()
            source_csv_path = os.path.join(tmpdir, "source_experiments.csv")
            w1.load_dataset(ds, file_path=source_csv_path)
            self.assertTrue(w1._is_dirty)
            self.assertGreaterEqual(len(modified_events), 1)

            # 2. Simulate cell edit (including formula evaluation) & row addition
            if PYQT_AVAILABLE:
                w1.grid.setItem(0, 1, QTableWidgetItem("99.5"))
            else:
                cell_item = QTableWidgetItem("99.5")
                cell_item._row = 0
                cell_item._col = 1
                w1._on_cell_changed(cell_item)
            self.assertEqual(w1.dataset.rows[0][1], "99.5")

            # Add a row via handler
            count_before = len(modified_events)
            w1._on_add_row()
            self.assertEqual(w1.dataset.row_count, 4)
            self.assertGreater(len(modified_events), count_before)
            w1.dataset.set_cell(3, 0, "Treated_C")
            w1.dataset.set_cell(3, 1, "81.0")
            w1.dataset.set_cell(3, 2, "1.5")
            w1.dataset.set_cell(3, 3, "2026-01-13")

            # 3. Modify chart configuration interactively
            w1._is_dirty = False
            chart_events_before = len(modified_events)
            w1.cb_chart_type.setCurrentText("Line Chart")
            w1.cb_x_col.setCurrentText("Group")
            w1.cb_y_col.setCurrentText("Yield")
            w1.cb_color_col.setCurrentText("Date")
            w1.cb_agg.setCurrentText("Mean")
            w1.cb_palette.setCurrentText("Viridis")
            w1.txt_title.setText("Cohort Yield Progression")
            self.assertTrue(w1._is_dirty)
            self.assertGreater(len(modified_events), chart_events_before)

            # 4. Set filter text and math report
            w1.txt_search.setText("Treated")
            w1._last_math_report = "R Linear Regression Summary: R^2 = 0.9812"
            w1.txt_math_output.setPlainText(w1._last_math_report)

            # 5. Save to project -> writes workspace.json AND active_dataset.csv, clears _is_dirty
            saved_path = w1.save_to_project()
            expected_ws = os.path.join(tmpdir, "data_studio", "workspace.json")
            expected_csv = os.path.join(tmpdir, "data_studio", "active_dataset.csv")
            self.assertEqual(os.path.abspath(saved_path), os.path.abspath(expected_ws))
            self.assertTrue(os.path.isfile(expected_ws))
            self.assertTrue(os.path.isfile(expected_csv))
            self.assertFalse(w1._is_dirty)

            # Verify no .tmp_ residue inside data_studio/
            ds_entries = os.listdir(os.path.join(tmpdir, "data_studio"))
            self.assertEqual([e for e in ds_entries if ".tmp_" in e], [])

            # Verify human-readable CSV snapshot reflects edits
            csv_ds = TabularDataLoader.load_file(expected_csv)
            self.assertEqual(csv_ds.row_count, 4)
            self.assertEqual(csv_ds.rows[0][1], "99.5")
            self.assertEqual(csv_ds.rows[3][0], "Treated_C")

            # 6. Fresh DataStudioWidget automatically restores everything via set_project()
            w2 = DataStudioWidget()
            restore_events = []
            w2.data_modified.connect(lambda: restore_events.append("modified"))
            w2.set_project(proj)

            self.assertFalse(w2._is_dirty)
            self.assertEqual(restore_events, [], "Restoring from project must not emit data_modified")
            self.assertIsNotNone(w2.dataset)
            self.assertEqual(w2.dataset.name, "Experiments")
            self.assertEqual(w2.dataset.row_count, 4)
            self.assertEqual(w2.dataset.rows[0][1], "99.5")
            self.assertEqual(w2.dataset.rows[3][0], "Treated_C")
            self.assertEqual(w2.current_file_path, source_csv_path)
            self.assertEqual(w2.cb_chart_type.currentText(), "Line Chart")
            self.assertEqual(w2.cb_x_col.currentText(), "Group")
            self.assertEqual(w2.cb_y_col.currentText(), "Yield")
            self.assertEqual(w2.cb_color_col.currentText(), "Date")
            self.assertEqual(w2.cb_agg.currentText(), "Mean")
            self.assertEqual(w2.cb_palette.currentText(), "Viridis")
            self.assertEqual(w2.txt_title.text(), "Cohort Yield Progression")
            self.assertEqual(w2.txt_search.text(), "Treated")
            self.assertEqual(w2._last_math_report, "R Linear Regression Summary: R^2 = 0.9812")
            self.assertEqual(w2.txt_math_output.toPlainText(), "R Linear Regression Summary: R^2 = 0.9812")
            self.assertIn("<svg", w2._last_rendered_svg)

    def test_project_switching_zero_cross_project_bleed(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            dir_a = os.path.join(tmpdir, "Project_A")
            dir_b = os.path.join(tmpdir, "Project_B")
            proj_a = MultiWriterProject(dir_a)
            proj_a.initialize_new(title="Project A", template="empty")
            proj_b = MultiWriterProject(dir_b)
            proj_b.initialize_new(title="Project B", template="empty")

            widget = DataStudioWidget()
            widget.set_project(proj_a)
            widget.load_dataset(self._make_sample_dataset(), file_path=os.path.join(tmpdir, "project_a.csv"))
            widget.cb_chart_type.setCurrentText("Scatter Plot")
            widget.txt_title.setText("Project A Chart")
            widget.txt_search.setText("Control")
            widget._last_math_report = "Project A Secret Stats"
            widget.save_to_project()

            # Switch to empty Project B -> all Project A data MUST disappear!
            widget.set_project(proj_b)
            self.assertIsNone(widget.dataset)
            self.assertIsNone(widget.current_file_path)
            self.assertEqual(widget._last_math_report, "")
            self.assertEqual(widget._last_rendered_svg, "")
            self.assertEqual(widget.txt_search.text(), "")
            self.assertEqual(widget.txt_title.text(), "Dynamic Visual Analytics")
            self.assertEqual(widget.grid.rowCount(), 0)
            self.assertFalse(widget._is_dirty)

            # Switch back to Project A -> Project A state returns intact!
            widget.set_project(proj_a)
            self.assertIsNotNone(widget.dataset)
            self.assertEqual(widget.dataset.name, "Experiments")
            self.assertEqual(widget.cb_chart_type.currentText(), "Scatter Plot")
            self.assertEqual(widget.txt_title.text(), "Project A Chart")
            self.assertEqual(widget._last_math_report, "Project A Secret Stats")
            self.assertFalse(widget._is_dirty)

    def test_corrupt_workspace_json_fails_safely(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Corrupt Workspace", template="empty")
            ds_dir = os.path.join(tmpdir, "data_studio")
            os.makedirs(ds_dir, exist_ok=True)
            ws_path = os.path.join(ds_dir, "workspace.json")

            # Case 1: truncated/invalid JSON syntax
            with open(ws_path, "w", encoding="utf-8") as fh:
                fh.write("{not valid json :::")

            widget = DataStudioWidget()
            loaded = widget.load_from_project(tmpdir)
            self.assertFalse(loaded)
            self.assertIsNone(widget.dataset)
            self.assertFalse(widget._is_dirty)

            # Case 2: valid JSON but non-object root (list)
            with open(ws_path, "w", encoding="utf-8") as fh:
                fh.write('["unexpected", "array"]')

            loaded2 = widget.load_from_project(tmpdir)
            self.assertFalse(loaded2)
            self.assertIsNone(widget.dataset)
            self.assertFalse(widget._is_dirty)

            # Case 3: object with malformed dataset/plot_config fields does not crash
            with open(ws_path, "w", encoding="utf-8") as fh:
                json.dump({"schema_version": 1, "dataset": "bad", "plot_config": 123, "last_math_report": 999}, fh)
            loaded3 = widget.load_from_project(tmpdir)
            self.assertTrue(loaded3)
            self.assertIsNone(widget.dataset)
            self.assertFalse(widget._is_dirty)

    def test_sort_and_column_operations_emit_data_modified(self):
        widget = DataStudioWidget()
        signals = []
        widget.data_modified.connect(lambda: signals.append(1))

        widget.load_dataset(self._make_sample_dataset())
        widget._is_dirty = False
        signals.clear()

        ok = widget.sort_by_column("Yield", ascending=False)
        self.assertTrue(ok)
        self.assertTrue(widget._is_dirty)
        self.assertEqual(len(signals), 1)
        self.assertEqual(widget.dataset.rows[0][0], "Treated_B")

        # Column add / delete mark dirty
        widget._is_dirty = False
        signals.clear()
        with mock.patch("multi_writer.data_studio.data_viewer_widget.QInputDialog.getText", return_value=("Notes", True)):
            widget._on_add_column()
        self.assertIn("Notes", widget.dataset.columns)
        self.assertTrue(widget._is_dirty)
        self.assertEqual(len(signals), 1)

        widget._is_dirty = False
        signals.clear()
        notes_col = widget.dataset.columns.index("Notes")
        if PYQT_AVAILABLE:
            widget.grid.setCurrentCell(0, notes_col)
        else:
            widget.grid._current_col = notes_col
        with mock.patch.object(DSMessageBox, "question", return_value=DSMessageBox.StandardButton.Yes):
            widget._on_delete_column()
        self.assertNotIn("Notes", widget.dataset.columns)
        self.assertTrue(widget._is_dirty)
        self.assertEqual(len(signals), 1)


class TestVaultAndMainWindowIntegration(unittest.TestCase):
    """Tasks 3 & 5: Encrypted .mwvault round-trip and MainWindow save/close wiring."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_encrypted_vault_preserves_data_studio_workspace(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_proj_dir = os.path.join(tmpdir, "source_project")
            vault_file = os.path.join(tmpdir, "backup.mwvault")
            restored_dir = os.path.join(tmpdir, "restored_project")

            proj = MultiWriterProject(src_proj_dir)
            proj.initialize_new(title="Vault Genomics Study", template="academic")

            w1 = DataStudioWidget()
            w1.set_project(proj)
            ds = TabularDataset(
                name="CNV_Calls",
                columns=["Sample", "Event", "CopyNumber"],
                rows=[["P01", "DEL", 1], ["P02", "DUP", 3]],
            )
            w1.load_dataset(ds, file_path=os.path.join(tmpdir, "cnv.csv"))
            w1.cb_chart_type.setCurrentText("Horizontal Bar")
            w1.txt_title.setText("CNV Distribution")
            w1._last_math_report = "Welch t-test p = 0.0012"
            w1.save_to_project()

            # Export to AES-256 encrypted .mwvault and decrypt into a fresh directory
            VaultEncryption.export_project_to_vault(src_proj_dir, "Str0ngVaultPass!", vault_file)
            self.assertTrue(os.path.isfile(vault_file))

            VaultEncryption.import_vault_to_project(vault_file, "Str0ngVaultPass!", restored_dir)
            self.assertTrue(os.path.isfile(os.path.join(restored_dir, "data_studio", "workspace.json")))
            self.assertTrue(os.path.isfile(os.path.join(restored_dir, "data_studio", "active_dataset.csv")))

            restored_proj = MultiWriterProject(restored_dir)
            restored_proj.load()

            w2 = DataStudioWidget()
            w2.set_project(restored_proj)
            self.assertFalse(w2._is_dirty)
            self.assertIsNotNone(w2.dataset)
            self.assertEqual(w2.dataset.name, "CNV_Calls")
            self.assertEqual(w2.dataset.rows, [["P01", "DEL", 1], ["P02", "DUP", 3]])
            self.assertEqual(w2.cb_chart_type.currentText(), "Horizontal Bar")
            self.assertEqual(w2.txt_title.text(), "CNV Distribution")
            self.assertEqual(w2._last_math_report, "Welch t-test p = 0.0012")

    def test_main_window_save_and_close_flow_wires_data_studio(self):
        class _StubWidget:
            def __init__(self):
                self.manager = None
                self._text = ""
            def _refresh_table(self): pass
            def set_references(self, *a, **k): pass
            def set_project(self, *a, **k): pass
            def load_project(self, *a, **k): pass
            def set_text(self, *a, **k): pass
            def get_text(self): return ""
            def setCurrentWidget(self, *a, **k): pass
            def load_item(self, *a, **k): pass
            def analyze_text(self, *a, **k): pass
            def setText(self, text=""): self._text = str(text)
            def text(self): return self._text
            def start(self, *a, **k): pass
            def stop(self): pass

        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = os.path.join(tmpdir, "AppProject")
            os.makedirs(proj_dir, exist_ok=True)

            def fake_init_ui(app_self):
                app_self.ref_tab = _StubWidget()
                app_self.editor_tab = _StubWidget()
                app_self.latex_editor_tab = _StubWidget()
                app_self.plottr_tab = _StubWidget()
                app_self.chars_tab = _StubWidget()
                app_self.binder = _StubWidget()
                app_self.data_studio_tab = DataStudioWidget()
                app_self.data_studio_tab.data_modified.connect(app_self._mark_modified)
                app_self.asset_shelf = _StubWidget()
                app_self.inspector = _StubWidget()
                app_self.context_dock = _StubWidget()
                app_self.tabs = _StubWidget()
                app_self.status_lbl = _StubWidget()
                app_self.save_debounce_timer = _StubWidget()
                app_self.save_status_timer = _StubWidget()

            with mock.patch.object(main_window_mod.MultiWriterApp, "_init_ui", fake_init_ui), \
                 mock.patch.object(main_window_mod.MultiWriterApp, "_create_menus", lambda s: None), \
                 mock.patch.object(main_window_mod.MultiWriterApp, "apply_theme", lambda s, dark=True: None), \
                 mock.patch.object(main_window_mod.QMessageBox, "critical", lambda *a, **k: None), \
                 mock.patch.object(main_window_mod.QMessageBox, "information") as info_mock:
                app = main_window_mod.MultiWriterApp(project_path=proj_dir)

                # Reset dirty flags cleanly
                app.project._dirty = False
                app.data_studio_tab._is_dirty = False

                # Loading dataset into DataStudioWidget emits data_modified -> marks project dirty
                app.data_studio_tab.load_dataset(
                    TabularDataset("MainWinDS", ["A", "B"], [["x", 10], ["y", 20]])
                )
                self.assertTrue(app.data_studio_tab._is_dirty)
                self.assertTrue(app.project._dirty)

                # closeEvent when ONLY data_studio_tab._is_dirty is True must still prompt!
                app.project._dirty = False
                ev_cancel = _make_close_event()
                with mock.patch.object(
                    main_window_mod.QMessageBox,
                    "question",
                    return_value=main_window_mod.QMessageBox.StandardButton.Cancel,
                ) as q_mock:
                    app.closeEvent(ev_cancel)
                q_mock.assert_called_once()
                self.assertFalse(ev_cancel.isAccepted())

                # closeEvent choosing Save triggers save_project() and persists workspace.json
                ev_save = _make_close_event()
                with mock.patch.object(
                    main_window_mod.QMessageBox,
                    "question",
                    return_value=main_window_mod.QMessageBox.StandardButton.Save,
                ):
                    app.closeEvent(ev_save)

                self.assertTrue(ev_save.isAccepted())
                self.assertFalse(app.data_studio_tab._is_dirty)
                self.assertTrue(os.path.isfile(os.path.join(proj_dir, "data_studio", "workspace.json")))
                self.assertTrue(os.path.isfile(os.path.join(proj_dir, "data_studio", "active_dataset.csv")))
                # Verify non-blocking save confirmation (zero modal popup) mentioning datasets
                info_mock.assert_not_called()
                saved_msg = (
                    getattr(app, "last_save_message", "")
                    or (app.status_lbl.text() if hasattr(app, "status_lbl") else "")
                )
                self.assertIn("datasets", saved_msg.lower())


class TestVersionBumpParity(unittest.TestCase):
    """Task 4: Verify 1.3.1 version bump across all desktop/installer metadata files."""

    def test_version_1_3_1_across_packaging_and_installers(self):
        expected_snippets = {
            "pyproject.toml": 'version = "1.3.1"',
            "setup.py": 'version="1.3.1"',
            "installer/setup.iss": '#define MyAppVersion "1.3.1"',
            "install.ps1": '$appVersion = "1.3.1"',
            "docs/install.ps1": '$appVersion = "1.3.1"',
            "installer_gui.py": "Multi-Writer v1.3.1",
        }
        for rel_path, snippet in expected_snippets.items():
            full_path = os.path.join(REPO_ROOT, rel_path)
            with open(full_path, "r", encoding="utf-8") as fh:
                content = fh.read()
            self.assertIn(snippet, content, f"Expected {snippet!r} in {rel_path}")
            self.assertNotIn("1.2.0", content, f"Stale 1.2.0 found in {rel_path}")
            self.assertNotIn("1.1.3", content, f"Stale 1.1.3 found in {rel_path}")
            self.assertNotIn("1.1.0", content, f"Stale 1.1.0 found in {rel_path}")

        with open(os.path.join(REPO_ROOT, "install.ps1"), "rb") as f1, \
             open(os.path.join(REPO_ROOT, "docs", "install.ps1"), "rb") as f2:
            self.assertEqual(f1.read(), f2.read(), "docs/install.ps1 must be byte-identical to install.ps1")


if __name__ == "__main__":
    unittest.main()
