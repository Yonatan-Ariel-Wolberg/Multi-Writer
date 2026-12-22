"""
Comprehensive Wave 2 Cross-Module Project Integration Test Suite.
Validates end-to-end integration across:
  1. Auto-population of Corkboard & Outliner on project open and Plan workspace switch
  2. Two-way Word (DOCX) <-> Binder synchronization
  3. Plottr SceneCard.binder_item_id persistence & open/create linked chapter signals
  4. Project-aware Diff Viewer comparing project chapters & snapshots
  5. Entity Tracker entity_clicked -> Character Bible focus_or_create_entity cross-link
  6. Project-Wide Search & Replace (search_project, replace_in_project, ProjectSearchDialog)
  7. Multi-Format Manuscript Compiler & Dual-Engine Parity (md, html, latex, docx, overleaf_zip, dual_parity)
  8. Inline Citation & Cross-Reference Autocomplete (including BibLaTeX \\parencite/\\parencites/\\textcite/\\textcites)
  9. Scrivenings Composite Editor, Typewriter Scrolling Mode, Snowflake Wizard & Session Writing Goal chip

Compatible with BOTH headless Linux (PYQT_AVAILABLE=False) and real-PyQt6 offscreen CI (PYQT_AVAILABLE=True).
"""

import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.core.project import MultiWriterProject
from multi_writer.editors.diff_viewer import ManuscriptDiffViewer
from multi_writer.editors.docx_editor import DocxEditorTab
from multi_writer.editors.latex_editor import (
    OverleafLaTeXEditor,
    get_completion_candidates as latex_get_completion_candidates,
)
from multi_writer.editors.markdown_editor import (
    OverleafMarkdownEditor,
    get_completion_candidates as md_get_completion_candidates,
)
from multi_writer.editors.typewriter_mode import TypewriterEditorWidget
from multi_writer.plottr.timeline import PlotTimelineData, SceneCard
from multi_writer.plottr.ui_tab import PlottrTimelineTab, SceneCardDialog
from multi_writer.references.manager import ReferenceManager, ReferenceItem
from multi_writer.scrivener.characters import CharacterDossierTab
from multi_writer.scrivener.scrivenings import ScriveningsEditor
from multi_writer.ui import main_window as main_window_mod
from multi_writer.ui.assistant_pane import LocalContextDock
from multi_writer.ui.compile_dialog import (
    CompileDialog,
    assemble_manuscript,
    compile_project,
    get_manuscript_compile_items,
)
from multi_writer.ui.project_search import (
    ProjectSearchDialog,
    replace_in_project,
    search_project,
)


_QT_APP = None


def _ensure_qt_app_if_available():
    """Initialize and retain a singleton offscreen QApplication when PyQt6 is installed."""
    global _QT_APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if main_window_mod.PYQT_AVAILABLE:
        app = main_window_mod.QApplication.instance()
        if app is None:
            app = main_window_mod.QApplication([])
        _QT_APP = app
        return app
    return None


class _InMemorySettings:
    """Isolated QSettings double preventing CI host state bleed."""

    def __init__(self, initial=None):
        self._store = dict(initial or {})

    def value(self, key, defaultValue=None, *args, **kwargs):
        return self._store.get(key, defaultValue)

    def setValue(self, key, val):
        self._store[key] = val

    def sync(self):
        pass


class _MainWindowTestMixin:
    """Shared safe setup/cleanup helpers for MainWindow integration tests."""

    def _make_isolated_app(self, proj_dir, settings_store=None):
        mem_settings = _InMemorySettings(settings_store)
        with mock.patch.object(
            main_window_mod.MultiWriterApp,
            "_create_settings",
            staticmethod(lambda: mem_settings),
        ):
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


class TestPlanningAutoPopulateAndWordSync(unittest.TestCase, _MainWindowTestMixin):
    """Wave 2 Tasks 1 & 2: Corkboard/Outliner auto-population & Two-Way Word <-> Binder sync."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_corkboard_and_outliner_auto_populate_on_open_and_plan_workspace(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = os.path.join(tmpdir, "NovelProj")
            proj = MultiWriterProject(proj_dir)
            proj.initialize_new(title="Auto Plan Novel", template="novel")
            proj.save()

            app, _ = self._make_isolated_app(proj_dir)
            try:
                default_folder = app._get_default_manuscript_folder_id()
                self.assertIsNotNone(default_folder)
                self.assertIn(default_folder, app.project.items)
                self.assertEqual(app.project.items[default_folder].type, "folder")

                # Startup auto-populates planning views with the default Manuscript folder
                self.assertEqual(app._planning_folder_id, default_folder)

                # Switch to Plan workspace -> ensures Corkboard & Outliner are populated
                app.set_workspace("plan")
                self.assertEqual(app.current_workspace, "plan")
                self.assertEqual(app._planning_folder_id, default_folder)
                if "current_parent_id" in getattr(app.corkboard, "__dict__", {}):
                    self.assertEqual(app.corkboard.current_parent_id, default_folder)
                if "item_id_map" in getattr(app.outliner, "__dict__", {}):
                    self.assertGreater(len(app.outliner.item_id_map), 0)
            finally:
                self._cleanup_app(app)

    def test_docx_editor_two_way_sync_unit_and_main_window_persistence(self):
        # Unit check on DocxEditorTab signal behavior
        docx_ed = DocxEditorTab()
        emitted = []
        docx_ed.document_edited.connect(lambda iid, txt: emitted.append((iid, txt)))

        # Loading bound document must NOT spuriously emit document_edited
        docx_ed.set_document_text("# Chapter One\n\nInitial prose.", title="Chapter One", binder_item_id="doc_01")
        self.assertEqual(docx_ed._bound_binder_item_id, "doc_01")
        self.assertEqual(emitted, [])

        # Subsequent user edit MUST emit document_edited(item_id, new_text)
        docx_ed.editor.setPlainText("# Chapter One\n\nUpdated inside Word Studio!")
        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0][0], "doc_01")
        self.assertIn("Updated inside Word Studio!", emitted[0][1])

        # End-to-end MainWindow two-way sync to docs/<id>.md
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = os.path.join(tmpdir, "WordSyncProj")
            proj = MultiWriterProject(proj_dir)
            proj.initialize_new(title="Word Sync Study", template="novel")
            proj.save()

            app, _ = self._make_isolated_app(proj_dir)
            try:
                doc_id = app.active_doc_id
                self.assertIsNotNone(doc_id)

                # Switch to Word (DOCX) tab and simulate edit
                app.set_workspace("write", target_widget=app.docx_tab)
                edited_text = "# Synced From Word\n\nThis paragraph was authored directly in Word Studio."
                app._on_docx_document_edited(doc_id, edited_text)
                self.assertTrue(app.project._dirty)

                with mock.patch.object(main_window_mod.QMessageBox, "information"):
                    app.save_project()

                # Verify persisted to docs/<id>.md on disk
                reloaded = MultiWriterProject(proj_dir)
                reloaded.load()
                self.assertEqual(reloaded.get_text(doc_id), edited_text)
            finally:
                self._cleanup_app(app)


class TestPlottrSceneLinkingAndEntityBibleCrossLink(unittest.TestCase, _MainWindowTestMixin):
    """Wave 2 Tasks 3 & 5: Plottr <-> Binder linking & Entity Tracker <-> Character Bible cross-link."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_plottr_scene_card_binder_id_roundtrip_badge_and_signals(self):
        # 1. Backward-compatible SceneCard.binder_item_id serialization
        card_default = SceneCard(title="Cold Open", description="Storm hits harbor")
        self.assertEqual(card_default.binder_item_id, "")
        restored_legacy = SceneCard.from_dict({"title": "Legacy Card", "description": "No binder key"})
        self.assertEqual(restored_legacy.binder_item_id, "")

        card_linked = SceneCard(title="Climax", description="Final reveal", binder_item_id="chap_99")
        roundtrip = SceneCard.from_dict(card_linked.to_dict())
        self.assertEqual(roundtrip.binder_item_id, "chap_99")

        # 2. SceneCardDialog button label adapts to linked vs unlinked card
        dlg_unlinked = SceneCardDialog(card_default)
        self.assertIn("Create & Link", dlg_unlinked.btn_link_chapter.text())
        dlg_linked = SceneCardDialog(card_linked)
        self.assertIn("Open Linked", dlg_linked.btn_link_chapter.text())

        # 3. PlottrTimelineTab signals, bind_last_card_to_item, and visual 🔗 badge
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Plottr Link Proj", template="empty")
            proj.save()

            tl_data = PlotTimelineData.create_template("blank")
            tl_data.set_card(
                tl_data.plotlines[0].id,
                tl_data.columns[0].id,
                SceneCard(title="Act I Turn", description="Hero crosses threshold"),
            )
            tab = PlottrTimelineTab(data=tl_data)
            tab.project = proj
            tab._refresh_matrix()

            created_reqs = []
            open_reqs = []
            tab.create_linked_scene_requested.connect(lambda t, s: created_reqs.append((t, s)))
            tab.open_binder_item_requested.connect(lambda iid: open_reqs.append(iid))

            # Unlinked card emits create_linked_scene_requested
            self.assertTrue(tab.request_open_or_create_for_cell(0, 0))
            self.assertEqual(created_reqs, [("Act I Turn", "Hero crosses threshold")])
            self.assertNotIn("🔗", tab.table.item(0, 0).text())

            # Binding last card adds 🔗 badge & persists plottr.json
            self.assertTrue(tab.bind_last_card_to_item("scene_abc"))
            self.assertIn("🔗", tab.table.item(0, 0).text())
            self.assertTrue(os.path.isfile(proj.plottr_file))

            # Subsequent request on now-linked card emits open_binder_item_requested
            self.assertTrue(tab.request_open_or_create_for_cell(0, 0))
            self.assertEqual(open_reqs, ["scene_abc"])

    def test_entity_tracker_to_character_bible_cross_link(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="World Bible", template="novel")
            proj.save()

            # 1. LocalContextDock emits entity_clicked on double-click / button
            dock = LocalContextDock()
            clicked_events = []
            dock.entity_clicked.connect(lambda etype, name: clicked_events.append((etype, name)))
            dock.list_chars.addItems(["Dr. Elena Vance"])
            dock.list_locs.addItems(["Johannesburg Observatory"])
            dock.list_orgs.addItems(["Southern Genomics Guild"])

            dock.list_chars.itemDoubleClicked.emit(dock.list_chars.item(0))
            dock.list_locs.itemDoubleClicked.emit(dock.list_locs.item(0))
            dock.list_orgs.itemDoubleClicked.emit(dock.list_orgs.item(0))
            self.assertEqual(
                clicked_events,
                [
                    ("character", "Dr. Elena Vance"),
                    ("location", "Johannesburg Observatory"),
                    ("organization", "Southern Genomics Guild"),
                ],
            )

            # 2. CharacterDossierTab focus_or_create_entity creates & deduplicates case-insensitively
            chars_tab = CharacterDossierTab()
            chars_tab.apply_theme(True)
            chars_tab.apply_theme(False)
            chars_tab.load_project(proj)

            char_id = chars_tab.focus_or_create_entity("Dr. Elena Vance", item_type="character")
            self.assertIsNotNone(char_id)
            self.assertEqual(chars_tab.current_char_id, char_id)
            self.assertEqual(proj.items[char_id].type, "character")

            # Case-insensitive re-focus returns the SAME item ID without duplicating
            same_id = chars_tab.focus_or_create_entity("dr. elena vance", item_type="character")
            self.assertEqual(same_id, char_id)

            # Organization entity is stored as non-manuscript dossier with Organization role
            org_id = chars_tab.focus_or_create_entity("Southern Genomics Guild", item_type="organization")
            self.assertIsNotNone(org_id)
            self.assertIn(proj.items[org_id].type, proj.NON_MANUSCRIPT_TYPES)
            self.assertIn("Organization", proj.get_text(org_id))

            # 3. MainWindow wiring switches to Plan -> chars_tab
            app, _ = self._make_isolated_app(tmpdir)
            try:
                app._on_context_entity_clicked("character", "Prof. Ada Lovelace")
                self.assertEqual(app.current_workspace, "plan")
                self.assertIs(app.tabs.currentWidget(), app.chars_tab)
            finally:
                self._cleanup_app(app)


class TestProjectAwareDiffViewer(unittest.TestCase):
    """Wave 2 Task 4: Project-aware Diff Viewer comparing chapters and snapshots."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_diff_viewer_lists_and_compares_project_chapters_and_snapshots(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Diff Study", template="empty")
            folder = proj.add_item("Manuscript", item_type="folder")
            ch1 = proj.add_item("Chapter 1", item_type="text", parent_id=folder.id)
            ch2 = proj.add_item("Chapter 2", item_type="text", parent_id=folder.id)

            proj.save_text(ch1.id, "Original opening line.\nSecond steady sentence.\n")
            proj.take_snapshot(ch1.id, note="Draft v1")
            proj.save_text(ch1.id, "Revised opening line with flair.\nSecond steady sentence.\n")
            proj.save_text(ch2.id, "Chapter two begins elsewhere.\n")
            proj.save()

            viewer = ManuscriptDiffViewer()
            viewer.set_project(proj)
            viewer.set_active_document(ch1.id)

            left_labels = [viewer.cb_left_source.itemText(i) for i in range(viewer.cb_left_source.count())]
            right_labels = [viewer.cb_right_source.itemText(i) for i in range(viewer.cb_right_source.count())]
            self.assertTrue(any("Chapter 1" in lbl for lbl in left_labels), f"Missing Chapter 1 in {left_labels}")
            self.assertTrue(any("Chapter 2" in lbl for lbl in left_labels), f"Missing Chapter 2 in {left_labels}")
            self.assertTrue(any("Draft v1" in lbl or "Snapshot" in lbl for lbl in left_labels), f"Missing snapshot in {left_labels}")
            self.assertTrue(any("External File" in lbl for lbl in right_labels))

            # Compare selected (defaults to latest snapshot vs active doc!)
            viewer.compare_selected()
            self.assertTrue(viewer._has_diff)
            self.assertIn("Original", viewer._last_html)
            self.assertIn("Revised", viewer._last_html)

            # Theme toggle re-renders diff cleanly
            viewer.apply_theme(True)
            self.assertIn("#0f172a", viewer._last_html)
            viewer.apply_theme(False)
            self.assertIn("#ffffff", viewer._last_html)


class TestProjectSearchAndCompileDualParity(unittest.TestCase):
    """Wave 2 Tasks 6 & 7: Project-Wide Search/Replace & Multi-Format Compiler + Dual-Engine Parity."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_search_project_replace_in_project_and_dialog(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Searchable Thesis", template="empty")
            draft = proj.add_item("Manuscript", item_type="folder")
            trash = proj.add_item("Trash", item_type="trash")
            ch1 = proj.add_item("Introduction", item_type="text", parent_id=draft.id, synopsis="Mentions Alpha baseline")
            ch1.notes = "Reviewer note about alpha calibration"
            ch2 = proj.add_item("Methods", item_type="text", parent_id=draft.id)
            deleted = proj.add_item("Old Draft", item_type="text", parent_id=trash.id)

            proj.save_text(ch1.id, "The Alpha model outperforms.\nSecond alpha check.\n")
            proj.save_text(ch2.id, "Using Alpha in production.\n")
            proj.save_text(deleted.id, "Deleted Alpha should NEVER appear.\n")
            proj.save()

            # Case-insensitive search across text + synopsis + notes (excluding Trash!)
            hits = search_project(proj, "alpha", case_sensitive=False, include_synopses=True, include_notes=True)
            hit_ids = {h["item_id"] for h in hits}
            hit_fields = {h["field"] for h in hits}
            self.assertIn(ch1.id, hit_ids)
            self.assertIn(ch2.id, hit_ids)
            self.assertNotIn(deleted.id, hit_ids, "Trash items must be excluded from project search")
            self.assertEqual(hit_fields, {"text", "synopsis", "notes"})

            # Case-sensitive search narrows hits
            cs_hits = search_project(proj, "Alpha", case_sensitive=True, include_synopses=False, include_notes=False)
            self.assertEqual(sum(h["count"] for h in cs_hits), 2)

            # Scoped atomic replace (with LaTeX backslash safety!)
            replaced = replace_in_project(
                proj, "Alpha", r"\textbf{Beta}", case_sensitive=True, item_ids=[ch1.id]
            )
            self.assertEqual(replaced, {ch1.id: 1})
            self.assertIn(r"\textbf{Beta}", proj.get_text(ch1.id))
            self.assertIn("Using Alpha", proj.get_text(ch2.id))  # untouched by scoped replace

            # ProjectSearchDialog wiring
            dlg = ProjectSearchDialog(proj)
            dlg.apply_theme(True)
            dlg.apply_theme(False)
            jumps = []
            mod_events = []
            dlg.jump_to_item.connect(lambda iid, line: jumps.append((iid, line)))
            dlg.project_modified.connect(lambda: mod_events.append(1))

            dlg.search_input.setText("alpha")
            dlg.run_search()
            self.assertGreaterEqual(dlg.results_list.count(), 1)
            dlg.results_list.itemDoubleClicked.emit(dlg.results_list.item(0))
            self.assertEqual(len(jumps), 1)

            dlg.replace_input.setText("Gamma")
            with mock.patch("multi_writer.ui.project_search.QMessageBox.question",
                            return_value=1), \
                 mock.patch("multi_writer.ui.project_search.QMessageBox.information"):
                dlg.run_replace_all(confirm=False)
            self.assertGreaterEqual(len(mod_events), 1)

    def test_assemble_manuscript_and_compile_all_six_formats_including_dual_parity(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = os.path.join(tmpdir, "CompileProj")
            proj = MultiWriterProject(proj_dir)
            proj.initialize_new(title="Genomics Monograph", template="empty")
            draft = proj.add_item("Manuscript", item_type="folder")
            ch1 = proj.add_item("Chapter 1", item_type="text", parent_id=draft.id)
            ch2 = proj.add_item("Chapter 2", item_type="text", parent_id=draft.id)
            unused = proj.add_item("Cut Scene", item_type="text", parent_id=draft.id)
            unused.is_unused = True

            proj.save_text(ch1.id, "# Chapter 1: Introduction\n\nCNV calling accuracy improves with ensembles [@smith2025].")
            proj.save_text(ch2.id, "# Chapter 2: Results\n\nPrecision reached 96.4% across cohorts.")
            proj.save_text(unused.id, "Unused cut scene content.")
            proj.save()

            refs = ReferenceManager()
            refs.references["smith2025"] = ReferenceItem(
                citekey="smith2025",
                title="Ensemble Exome CNV Calling",
                authors=["Jane Smith"],
                year="2025",
                journal="Bioinformatics",
            )

            items = get_manuscript_compile_items(proj)
            self.assertEqual([it.id for it in items], [ch1.id, ch2.id, unused.id])

            assembled = assemble_manuscript(proj, [ch1.id, ch2.id])
            self.assertIn("Chapter 1: Introduction", assembled)
            self.assertIn("Chapter 2: Results", assembled)
            self.assertNotIn("Unused cut scene", assembled)

            out_dir = os.path.join(tmpdir, "exports")
            selected = [ch1.id, ch2.id]

            # 1. Markdown
            res_md = compile_project(proj, selected, "markdown", os.path.join(out_dir, "book.md"), ref_manager=refs)
            self.assertTrue(res_md["passed"])
            self.assertTrue(os.path.isfile(res_md["output_path"]))

            # 2. HTML
            res_html = compile_project(proj, selected, "html", os.path.join(out_dir, "book.html"), ref_manager=refs)
            self.assertTrue(res_html["passed"])
            with open(res_html["output_path"], "r", encoding="utf-8") as fh:
                self.assertIn("Genomics Monograph", fh.read())

            # 3. LaTeX
            res_tex = compile_project(proj, selected, "latex", os.path.join(out_dir, "book.tex"), ref_manager=refs)
            self.assertTrue(res_tex["passed"])
            with open(res_tex["output_path"], "r", encoding="utf-8") as fh:
                self.assertIn("\\documentclass", fh.read())

            # 4. Word DOCX
            res_docx = compile_project(proj, selected, "docx", os.path.join(out_dir, "book.docx"), ref_manager=refs)
            self.assertTrue(res_docx["passed"])
            self.assertTrue(zipfile.is_zipfile(res_docx["output_path"]))

            # 5. Overleaf ZIP
            res_zip = compile_project(proj, selected, "overleaf_zip", os.path.join(out_dir, "overleaf.zip"), ref_manager=refs)
            self.assertTrue(res_zip["passed"])
            with zipfile.ZipFile(res_zip["output_path"], "r") as zf:
                self.assertIn("main.tex", zf.namelist())

            # 6. Dual-Engine Parity (Overleaf ZIP + DOCX + OpenXML audit)
            res_dual = compile_project(proj, selected, "dual_parity", os.path.join(out_dir, "dual_out"), ref_manager=refs)
            self.assertEqual(res_dual["format"], "dual_parity")
            self.assertTrue(os.path.isfile(res_dual["overleaf_zip"]))
            self.assertTrue(os.path.isfile(res_dual["docx_path"]))
            self.assertIn("openxml_audit", res_dual)
            self.assertTrue(res_dual["passed"])

            # CompileDialog UI defaults (non-unused checked, unused unchecked)
            dlg = CompileDialog(proj, ref_manager=refs)
            dlg.apply_theme(True)
            dlg.apply_theme(False)
            self.assertEqual(dlg.get_selected_item_ids(), [ch1.id, ch2.id])


class TestCitationAutocompleteBibLaTeXScriveningsTypewriterAndGoals(unittest.TestCase, _MainWindowTestMixin):
    """Wave 2 Tasks 8 & 9 + #66 BibLaTeX: Autocomplete, Scrivenings, Typewriter & Session Goals."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_citation_and_crossref_autocomplete_including_biblatex_plurals(self):
        refs = {
            "wolberg2026": "Wolberg (2026) Multi-Caller Exome CNV",
            "wolf2024": "Wolf (2024) Genome Benchmarks",
            "smith2025": "Smith (2025) Ensemble Diagnostics",
        }
        full_tex = (
            "\\section{Methods}\\label{sec:methods}\n"
            "\\begin{equation}\\label{eq:bayes_cnv}\nP(C|D)\n\\end{equation}\n"
            "\\begin{figure}\\label{fig:roc_curve}\\end{figure}\n"
        )

        # Verify BOTH markdown_editor and latex_editor helpers agree across all triggers
        for fn in (md_get_completion_candidates, latex_get_completion_candidates):
            # Markdown [@
            trig, pref, matches = fn("See prior work [@wol", refs, full_tex)
            self.assertEqual(trig, "[@")
            self.assertEqual(pref, "wol")
            self.assertEqual(set(matches), {"wolberg2026", "wolf2024"})

            # Standard \cite{
            trig, pref, matches = fn("As shown in \\cite{smi", refs, full_tex)
            self.assertEqual(trig, "\\cite{")
            self.assertEqual(matches, ["smith2025"])

            # BibLaTeX \parencite{
            trig, pref, matches = fn("Previous cohorts \\parencite{wol", refs, full_tex)
            self.assertEqual(trig, "\\parencite{")
            self.assertEqual(set(matches), {"wolberg2026", "wolf2024"})

            # BibLaTeX plural chained braces \parencites{key1}{
            trig, pref, matches = fn("Multiple studies \\parencites{smith2025}{wol", refs, full_tex)
            self.assertEqual(trig, "\\parencites{")
            self.assertEqual(pref, "wol")
            self.assertEqual(set(matches), {"wolberg2026", "wolf2024"})

            # BibLaTeX \parencites{key1}{ with empty prefix returns all keys
            trig, pref, matches = fn("See \\parencites{smith2025}{", refs, full_tex)
            self.assertEqual(trig, "\\parencites{")
            self.assertEqual(pref, "")
            self.assertEqual(set(matches), set(refs.keys()))

            # BibLaTeX \textcite{
            trig, pref, matches = fn("\\textcite{smi", refs, full_tex)
            self.assertEqual(trig, "\\textcite{")
            self.assertEqual(matches, ["smith2025"])

            # BibLaTeX plural chained braces \textcites{key1}{ and with optional args
            trig, pref, matches = fn("\\textcites[see][p. 4]{smith2025}{wolb", refs, full_tex)
            self.assertEqual(trig, "\\textcites{")
            self.assertEqual(pref, "wolb")
            self.assertEqual(matches, ["wolberg2026"])

            # Cross-reference \ref{ and \eqref{
            trig, pref, matches = fn("Details in Section~\\ref{sec:", refs, full_tex)
            self.assertEqual(trig, "\\ref{")
            self.assertEqual(matches, ["sec:methods"])

            trig, pref, matches = fn("From Equation~\\eqref{eq:", refs, full_tex)
            self.assertEqual(trig, "\\eqref{")
            self.assertEqual(matches, ["eq:bayes_cnv"])

    def test_main_window_biblatex_citation_insertion(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = os.path.join(tmpdir, "BibLaTeXProj")
            os.makedirs(proj_dir, exist_ok=True)
            app, _ = self._make_isolated_app(proj_dir)
            try:
                app.set_workspace("write", target_widget=app.latex_editor_tab)

                # Standard BibTeX document -> \cite{...}
                app.latex_editor_tab.set_text("\\documentclass{article}\n\\begin{document}\nHello ")
                app._insert_citation_text("[@smith2025]")
                self.assertIn("\\cite{smith2025}", app.latex_editor_tab.get_text())

                # BibLaTeX document -> \parencite{...} for single, \parencites{k1}{k2} for multiple
                app.latex_editor_tab.set_text(
                    "\\documentclass{article}\n\\usepackage[style=authoryear]{biblatex}\n\\begin{document}\n"
                )
                app._insert_citation_text("[@wolberg2026]")
                self.assertIn("\\parencite{wolberg2026}", app.latex_editor_tab.get_text())

                app._insert_citation_text("[@wolberg2026; @smith2025]")
                self.assertIn("\\parencites{wolberg2026}{smith2025}", app.latex_editor_tab.get_text())
            finally:
                self._cleanup_app(app)

    def test_scrivenings_composite_editor_load_edit_save_and_theme(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Scrivenings Novel", template="empty")
            manuscript = proj.add_item("Manuscript", item_type="folder")
            s1 = proj.add_item("Scene 1", item_type="text", parent_id=manuscript.id)
            s2 = proj.add_item("Scene 2", item_type="text", parent_id=manuscript.id)
            proj.save_text(s1.id, "First scene original.")
            proj.save_text(s2.id, "Second scene original.")
            proj.save()

            scriv = ScriveningsEditor()
            modified = []
            scriv.content_modified.connect(lambda: modified.append(1))

            # Defaults to root Manuscript folder
            count = scriv.set_project(proj)
            self.assertEqual(count, 2)
            self.assertEqual(scriv.current_folder_id, manuscript.id)
            self.assertEqual(modified, [])

            composite = scriv.get_text()
            self.assertIn("First scene original.", composite)
            self.assertIn("Second scene original.", composite)

            # Edit both scenes in composite buffer & save back
            updated = composite.replace("First scene original.", "First scene polished.").replace(
                "Second scene original.", "Second scene expanded."
            )
            scriv.set_text(updated)
            self.assertGreaterEqual(len(modified), 1)

            res = scriv.save_changes()
            self.assertEqual(res["updated_count"], 2)
            self.assertTrue(res["success"])
            self.assertEqual(proj.get_text(s1.id), "First scene polished.")
            self.assertEqual(proj.get_text(s2.id), "Second scene expanded.")

            # Theme toggles cleanly
            scriv.apply_theme(True)
            self.assertIn("#0f172a", scriv.editor.styleSheet())
            scriv.apply_theme(False)
            self.assertIn("#ffffff", scriv.editor.styleSheet())

    def test_typewriter_mode_and_session_writing_goal_chip(self):
        # 1. Direct editor & TypewriterEditorWidget checks
        tw_widget = TypewriterEditorWidget()
        tw_widget.apply_theme(True)
        tw_widget.apply_theme(False)
        tw_widget.set_text("Focused sentence.")
        self.assertEqual(tw_widget.get_text(), "Focused sentence.")

        md_ed = OverleafMarkdownEditor()
        tex_ed = OverleafLaTeXEditor()
        self.assertFalse(md_ed.is_typewriter_mode())
        self.assertFalse(tex_ed.is_typewriter_mode())
        md_ed.set_typewriter_mode(True)
        tex_ed.set_typewriter_mode(True)
        self.assertTrue(md_ed.is_typewriter_mode())
        self.assertTrue(tex_ed.is_typewriter_mode())
        md_ed.set_typewriter_mode(False)
        tex_ed.set_typewriter_mode(False)
        self.assertFalse(md_ed.is_typewriter_mode())
        self.assertFalse(tex_ed.is_typewriter_mode())

        # 2. MainWindow Typewriter toggle & Session Writing Goal chip
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = os.path.join(tmpdir, "GoalProj")
            proj = MultiWriterProject(proj_dir)
            proj.initialize_new(title="Goal Tracker", template="novel")
            proj.save()

            app, _ = self._make_isolated_app(proj_dir)
            try:
                # Toggle typewriter mode propagates cleanly
                app.toggle_typewriter_mode()
                self.assertTrue(app.is_typewriter_mode)
                app.toggle_typewriter_mode()
                self.assertFalse(app.is_typewriter_mode)

                # Session writing goal chip updates cleanly
                self.assertTrue(hasattr(app, "goal_chip"))
                app.set_session_word_goal(500)
                self.assertEqual(app.session_goal_words, 500)
                start_words = app.session_start_words
                delta = app.update_session_goal_chip(current_total_words=start_words + 125)
                self.assertEqual(delta, 125)
                self.assertIn("+125", app.goal_chip.text())
                self.assertIn("500", app.goal_chip.text())
            finally:
                self._cleanup_app(app)


if __name__ == "__main__":
    unittest.main()
