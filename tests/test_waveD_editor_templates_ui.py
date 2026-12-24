"""
Wave D Cross-Editor Template Gallery UI, LaTeX Table/Figure Pickers & Shell Wiring Regression Suite.

Covers every Wave D editors/shell deliverable:
1. `TemplateGalleryDialog` (Document, Table & Figure tabs): category filtering across all 5 categories,
   live search, format preview switching (Markdown / Word, LaTeX, Scrivener Binder), action states
   (`apply`, `new_project`, `insert_table`, `insert_figure`), and full Light / Dark / Book Sepia parity.
2. `LaTeXTemplateLibrary`: preserves all 7 legacy IDs on `get_templates()`, expands `get_all_templates()`
   and `get_template()` to cover all 35+ unified `TemplateLibrary` LaTeX templates.
3. `TableCorrectionDialog`: wires all 7 `TableTemplateGallery` presets into `cb_table_preset` and inserts
   clean LaTeX without mangling `longtable`, `sidewaystable`, `tabularx`, or `threeparttable`.
4. `FigureDialog` / `FigureInsertDialog`: wires all 7 `FigureTemplateGallery` presets (`single_figure`,
   `subfigures_1x2`, `subfigures_1x3`, `subfigures_2x2`, `figure_star_twocol`, `wrapfigure_inset`,
   `sidewaysfigure_landscape`) while preserving legacy Single + 2-Subfigure tabs/APIs.
5. `OverleafMarkdownEditor` & `DocxEditorTab`: `template_gallery_requested` signals, `📑 Templates`
   toolbar buttons, and `insert_table_template()` / `insert_figure_template()` helpers.
6. `MainWindow` & `DocumentSyncMixin`: Menu Bar entries, Command Palette entries, signal wiring,
   `apply_document_template()` 5-way sync (Markdown, LaTeX, Word, Scrivenings, Split + Preview),
   `insert_snippet_template()`, `create_project_from_template()` safe unique dir scaffolding,
   `main_window.py < 4,500 LOC`, and zero silent `except ...: pass` across all owned files.
"""

import ast
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.project import MultiWriterProject
from multi_writer.core.template_library import (
    FigureTemplateGallery,
    TableTemplateGallery,
    TemplateLibrary,
)
from multi_writer.editors import docx_editor as docx_editor_mod
from multi_writer.editors import latex_editor as latex_editor_mod
from multi_writer.editors import markdown_editor as markdown_editor_mod
from multi_writer.ui import main_window as main_window_mod
from multi_writer.ui import qt_compat as qt_compat_mod
from multi_writer.ui.template_gallery_dialog import TemplateGalleryDialog
from tests.qt_test_helpers import (
    cleanup_mainwindow,
    cleanup_widget,
    ensure_qapplication,
)


class _InMemorySettings:
    def __init__(self, initial=None):
        self._store = dict(initial or {})

    def value(self, key, defaultValue=None, *a, **k):
        return self._store.get(key, defaultValue)

    def setValue(self, key, val):
        self._store[key] = val

    def sync(self):
        pass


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


class TestWaveDTemplateGalleryDialog(unittest.TestCase):
    """Tests 3-tab TemplateGalleryDialog filtering, search, previews, actions & 3-theme Sepia parity."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_document_tab_categories_search_previews_and_actions(self):
        dlg = TemplateGalleryDialog(initial_tab=0, default_format="markdown", dark=False, mode="light")
        try:
            self.assertEqual(dlg.tabs.count(), 3)
            self.assertEqual(dlg.tabs.tabText(0), "Document Templates")
            self.assertEqual(dlg.tabs.tabText(1), "Table Templates")
            self.assertEqual(dlg.tabs.tabText(2), "Figure Templates")

            # Verify all 5 categories + All appear in category combo
            combo_cats = [dlg.cb_category.itemText(i) for i in range(dlg.cb_category.count())]
            self.assertEqual(combo_cats[0], "All")
            for cat in TemplateLibrary.CATEGORIES:
                self.assertIn(cat, combo_cats)

            # Filter by every category
            for cat in TemplateLibrary.CATEGORIES:
                matched = dlg.filter_document_templates(query="", category=cat)
                self.assertGreater(len(matched), 0, f"Expected templates in category {cat}")
                self.assertTrue(all(t.category == cat for t in matched))

            # Live search across key Wave D template families
            for query, expected_id in [
                ("APA", "journal_apa7"),
                ("Elsevier", "journal_elsevier"),
                ("Bioinformatics", "journal_oxford_bioinformatics"),
                ("Screenplay", "fiction_screenplay"),
                ("Cover Letter", "prof_cover_letter"),
                ("Motivation", "prof_motivation_letter"),
                ("Open Letter", "prof_open_letter"),
                ("Newsletter", "prof_newsletter"),
            ]:
                hits = dlg.filter_document_templates(query=query, category="All")
                hit_ids = {t.id for t in hits}
                self.assertIn(expected_id, hit_ids, f"Search '{query}' missed template '{expected_id}'")

            # Preview format switcher: Markdown / Word, LaTeX, Scrivener Binder
            self.assertTrue(dlg.select_document_template("journal_oxford_bioinformatics"))
            md_prev = dlg.set_document_preview_format("Markdown / Word")
            self.assertIn("#", md_prev)

            tex_prev = dlg.set_document_preview_format("LaTeX")
            self.assertIn(r"\documentclass", tex_prev)
            self.assertIn(r"\begin{document}", tex_prev)

            scriv_prev = dlg.set_document_preview_format("Scrivener Binder")
            self.assertIn("Scrivener Binder Structure", scriv_prev)
            self.assertIn("📄", scriv_prev)

            # Apply action button click (clicked(bool=False) safe!)
            dlg.btn_apply_doc.click()
            self.assertEqual(dlg.selected_action, "apply")
            self.assertEqual(dlg.selected_kind, "document")
            self.assertEqual(dlg.selected_template_id, "journal_oxford_bioinformatics")

            # New project action button click
            self.assertTrue(dlg.select_document_template("fiction_screenplay"))
            dlg.btn_new_project.click()
            self.assertEqual(dlg.selected_action, "new_project")
            self.assertEqual(dlg.selected_kind, "document")
            self.assertEqual(dlg.selected_template_id, "fiction_screenplay")
        finally:
            cleanup_widget(dlg)

    def test_table_and_figure_tabs_and_three_theme_sepia_parity(self):
        dlg = TemplateGalleryDialog(initial_tab=1, default_format="latex", dark=False, mode="sepia")
        try:
            self.assertEqual(dlg.tabs.currentIndex(), 1)
            self.assertEqual(dlg._theme_mode, "sepia")
            self.assertIn("#f5eedf", dlg.styleSheet())
            self.assertIn("#994c24", dlg.styleSheet())

            # Switch across Light, Dark, and back to Book Sepia
            dlg.apply_theme(True, mode="dark")
            self.assertEqual(dlg._theme_mode, "dark")
            self.assertIn("#191d25", dlg.styleSheet())

            dlg.apply_theme(False, mode="light")
            self.assertEqual(dlg._theme_mode, "light")
            self.assertIn("#f9f8f4", dlg.styleSheet())

            dlg.apply_theme(False, mode="sepia")
            self.assertEqual(dlg._theme_mode, "sepia")

            # Table Templates tab lists all 7 presets with LaTeX & Markdown previews
            expected_tables = [
                "booktabs_results",
                "threeparttable_notes",
                "longtable_multipage",
                "tabularx_fullwidth",
                "sidewaystable_landscape",
                "clinical_table1",
                "comparison_matrix",
            ]
            self.assertEqual(dlg.table_list.count(), 7)
            for tid in expected_tables:
                self.assertTrue(dlg.select_table_template(tid))
                tex = dlg.set_table_preview_format("latex")
                md = dlg.set_table_preview_format("markdown")
                self.assertTrue(len(tex.strip()) > 20)
                self.assertIn("|", md)

            dlg.select_table_template("clinical_table1")
            dlg.set_table_preview_format("latex")
            dlg.btn_insert_table.click()
            self.assertEqual(dlg.selected_action, "insert_table")
            self.assertEqual(dlg.selected_kind, "table")
            self.assertEqual(dlg.selected_template_id, "clinical_table1")
            self.assertEqual(dlg.selected_format, "latex")

            # Figure Templates tab lists all 7 presets with LaTeX & Markdown previews
            expected_figs = [
                "single_figure",
                "subfigures_1x2",
                "subfigures_1x3",
                "subfigures_2x2",
                "figure_star_twocol",
                "wrapfigure_inset",
                "sidewaysfigure_landscape",
            ]
            self.assertEqual(dlg.figure_list.count(), 7)
            for fid in expected_figs:
                self.assertTrue(dlg.select_figure_template(fid))
                tex = dlg.set_figure_preview_format("latex")
                md = dlg.set_figure_preview_format("markdown")
                self.assertIn(r"\includegraphics", tex)
                self.assertIn("![", md)

            dlg.select_figure_template("subfigures_2x2")
            dlg.set_figure_preview_format("latex")
            dlg.btn_insert_figure.click()
            self.assertEqual(dlg.selected_action, "insert_figure")
            self.assertEqual(dlg.selected_kind, "figure")
            self.assertEqual(dlg.selected_template_id, "subfigures_2x2")
        finally:
            cleanup_widget(dlg)


class TestWaveDLaTeXTemplatesAndDialogs(unittest.TestCase):
    """Tests expanded LaTeXTemplateLibrary, TableCorrectionDialog (7 presets) & FigureInsertDialog (7 presets)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_latex_template_library_preserves_legacy_7_and_exposes_expanded_catalog(self):
        legacy = latex_editor_mod.LaTeXTemplateLibrary.get_templates()
        self.assertEqual(len(legacy), 7)
        self.assertEqual(
            {t["id"] for t in legacy},
            {"article", "ieee", "acm", "nature", "lncs", "beamer", "thesis"},
        )

        expanded = latex_editor_mod.LaTeXTemplateLibrary.get_all_templates()
        expanded_ids = {t["id"] for t in expanded}
        self.assertGreaterEqual(len(expanded), 40)
        for required_id in (
            "article",
            "ieee",
            "thesis",
            "journal_apa7",
            "journal_elsevier",
            "journal_plos",
            "journal_oxford_bioinformatics",
            "journal_cell_ajhg",
            "journal_neurips_icml",
            "tech_user_manual",
            "tech_sop",
            "tech_api_reference",
            "tech_rfc_adr",
            "tech_whitepaper",
            "fiction_novel",
            "fiction_screenplay",
            "nonfiction_book",
            "nonfiction_grant_proposal",
            "prof_academic_cv",
            "prof_industry_resume",
            "prof_cover_letter",
            "prof_motivation_letter",
            "prof_open_letter",
            "prof_newsletter",
            "prof_meeting_memo",
        ):
            self.assertIn(required_id, expanded_ids, f"Missing expanded LaTeX template '{required_id}'")
            tmpl = latex_editor_mod.LaTeXTemplateLibrary.get_template(required_id)
            self.assertIsNotNone(tmpl)
            self.assertIn(r"\documentclass", tmpl["code"])
            self.assertIn(r"\begin{document}", tmpl["code"])
            self.assertIn(r"\end{document}", tmpl["code"])

    def test_table_correction_dialog_all_7_presets(self):
        dlg = latex_editor_mod.TableCorrectionDialog()
        try:
            preset_ids = [
                dlg.cb_table_preset.itemData(i)
                for i in range(dlg.cb_table_preset.count())
                if dlg.cb_table_preset.itemData(i)
            ]
            self.assertEqual(len(preset_ids), 7)

            env_markers = {
                "booktabs_results": r"\toprule",
                "threeparttable_notes": "threeparttable",
                "longtable_multipage": "longtable",
                "tabularx_fullwidth": "tabularx",
                "sidewaystable_landscape": "sidewaystable",
                "clinical_table1": r"\toprule",
                "comparison_matrix": r"\toprule",
            }
            for tid, expected_marker in env_markers.items():
                idx = dlg.cb_table_preset.findData(tid)
                self.assertGreater(idx, 0, f"Preset '{tid}' missing from cb_table_preset")
                dlg.cb_table_preset.setCurrentIndex(idx)
                self.assertIn(expected_marker, dlg.txt_input.toPlainText())
                code = dlg.get_latex_code()
                self.assertIn(expected_marker, code)
                # Ensure longtable / sidewaystable are NOT mangled by _run_correction into nested tabular!
                if tid == "longtable_multipage":
                    self.assertIn(r"\begin{longtable}", code)
                    self.assertNotIn(r"\begin{table}[htbp]", code)
                if tid == "sidewaystable_landscape":
                    self.assertIn(r"\begin{sidewaystable}", code)
        finally:
            cleanup_widget(dlg)

    def test_figure_insert_dialog_all_7_presets_and_legacy_tabs(self):
        self.assertIs(latex_editor_mod.FigureInsertDialog, latex_editor_mod.FigureDialog)
        dlg = latex_editor_mod.FigureInsertDialog()
        try:
            # 1. Preserve legacy Tab 0 (Single Figure)
            dlg.tab_widget.setCurrentIndex(0)
            dlg.in_path.setText("figures/roc.png")
            dlg.in_caption.setText("ROC Curve")
            dlg.in_label.setText("fig:roc")
            single_code = dlg.get_latex_code()
            self.assertIn(r"\begin{figure}", single_code)
            self.assertIn("roc.png", single_code)
            self.assertIn("fig:roc", single_code)

            # 2. Preserve legacy Tab 1 (2-Subfigure Composite)
            dlg.tab_widget.setCurrentIndex(1)
            sub_code = dlg.get_latex_code()
            self.assertIn(r"\begin{subfigure}", sub_code)
            self.assertIn("subfig_a.png", sub_code)
            self.assertIn("subfig_b.png", sub_code)

            # 3. Verify all 7 FigureTemplateGallery presets in cb_figure_preset
            preset_ids = [
                dlg.cb_figure_preset.itemData(i)
                for i in range(dlg.cb_figure_preset.count())
                if dlg.cb_figure_preset.itemData(i)
            ]
            self.assertEqual(len(preset_ids), 7)

            expected_markers = {
                "single_figure": r"\begin{figure}",
                "subfigures_1x2": r"\begin{subfigure}",
                "subfigures_1x3": r"\begin{subfigure}",
                "subfigures_2x2": r"\begin{subfigure}",
                "figure_star_twocol": r"\begin{figure*}",
                "wrapfigure_inset": r"\begin{wrapfigure}",
                "sidewaysfigure_landscape": r"\begin{sidewaysfigure}",
            }
            for fid, marker in expected_markers.items():
                idx = dlg.cb_figure_preset.findData(fid)
                self.assertGreater(idx, 0, f"Preset '{fid}' missing from cb_figure_preset")
                dlg.cb_figure_preset.setCurrentIndex(idx)
                code = dlg.get_latex_code()
                self.assertIn(marker, code, f"Preset '{fid}' missing '{marker}'")
                self.assertIn(r"\includegraphics", code)
        finally:
            cleanup_widget(dlg)


class TestWaveDMarkdownAndWordEditorTemplates(unittest.TestCase):
    """Tests template_gallery_requested signals, toolbar buttons & Markdown table/figure insertion helpers."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_markdown_editor_template_button_signal_and_snippet_helpers(self):
        ed = markdown_editor_mod.OverleafMarkdownEditor()
        try:
            fired = []
            ed.template_gallery_requested.connect(lambda: fired.append("md"))
            self.assertIn("Templates", ed.btn_templates.text())
            ed.btn_templates.click()
            self.assertEqual(fired, ["md"])

            ed.set_text("# Results\n")
            tbl_snip = ed.insert_table_template("booktabs_results")
            self.assertIn("|", tbl_snip)
            self.assertIn(tbl_snip.strip().splitlines()[0], ed.get_text())

            fig_snip = ed.insert_figure_template("subfigures_1x2")
            self.assertIn("![", fig_snip)
            self.assertIn(fig_snip.strip().splitlines()[0], ed.get_text())
        finally:
            cleanup_widget(ed)

    def test_docx_editor_template_button_signal_and_snippet_helpers(self):
        ed = docx_editor_mod.DocxEditorTab()
        try:
            fired = []
            ed.template_gallery_requested.connect(lambda: fired.append("docx"))
            self.assertIn("Templates", ed.btn_templates.text())
            ed.btn_templates.click()
            self.assertEqual(fired, ["docx"])

            ed.set_text("# Clinical Summary\n")
            tbl_snip = ed.insert_table_template("clinical_table1")
            self.assertIn("|", tbl_snip)
            self.assertIn(tbl_snip.strip().splitlines()[0], ed.get_text())

            fig_snip = ed.insert_figure_template("single_figure")
            self.assertIn("![", fig_snip)
            self.assertIn(fig_snip.strip().splitlines()[0], ed.get_text())
        finally:
            cleanup_widget(ed)


class TestWaveDShellWiringSyncAndHygiene(unittest.TestCase):
    """Tests MainWindow menus, Command Palette, editor signals, 5-way template sync, scaffolding & code hygiene."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="mw_wd_shell_")
        self.proj_dir = os.path.join(self.temp_dir, "WaveDProj")
        proj = MultiWriterProject(self.proj_dir)
        proj.initialize_new(title="Wave D Sync Study", template="empty")
        ms = proj.add_item("Manuscript", item_type="folder")
        self.ch1 = proj.add_item("Chapter 1", item_type="text", parent_id=ms.id)
        proj.save_text(self.ch1.id, "# Initial Chapter\n\nPlaceholder text.\n")
        proj.save()

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_menus_command_palette_and_editor_signals_wiring(self):
        app, _ = _make_isolated_window(self.proj_dir)
        try:
            # Menu Bar entries
            from multi_writer.ui.qt_compat import get_direct_child_menus
            mb = app.menuBar()
            menus = get_direct_child_menus(mb)
            by_title = {
                m.title(): [a.text() for a in m.actions() if a.text()]
                for m in menus
            }
            self.assertIn("New From Template / Template Library...", by_title.get("&File", []))
            self.assertIn("Table & Figure Template Gallery...", by_title.get("&Tools", []))

            # Command Palette entries
            entries = app.build_command_palette_entries()
            labels = {e["label"] for e in entries}
            self.assertIn("Open Cross-Editor Template Library (Journals, Manuals, CV, Letters)", labels)
            self.assertIn("Insert Table / Figure Template", labels)

            # Signal wiring from Markdown & Word editors -> show_template_gallery
            opened = []
            with mock.patch.object(app, "show_template_gallery", side_effect=lambda initial_tab=0: opened.append(initial_tab)):
                app.editor_tab.template_gallery_requested.emit()
                app.docx_tab.template_gallery_requested.emit()
            self.assertEqual(opened, [0, 0])

            # Non-blocking show_template_gallery(exec_dialog=False) applies active theme (Sepia)
            app.set_theme_mode("sepia", persist=False)
            dlg = app.show_template_gallery(initial_tab=2, exec_dialog=False)
            try:
                self.assertEqual(dlg.tabs.currentIndex(), 2)
                self.assertEqual(dlg._theme_mode, "sepia")
            finally:
                cleanup_widget(dlg)
        finally:
            cleanup_mainwindow(app)

    def test_apply_document_template_syncs_all_5_views_in_markdown_and_latex_modes(self):
        app, _ = _make_isolated_window(self.proj_dir)
        try:
            app._open_document_by_id(self.ch1.id)
            app.toggle_split_editor(True, persist=False)

            # 1. Markdown-active apply_document_template syncs all 5 views!
            app.set_workspace("write", target_widget=app.editor_tab)
            ok = app.apply_document_template("journal_oxford_bioinformatics")
            self.assertTrue(ok)

            md_text = app.editor_tab.get_text()
            tex_text = app.latex_editor_tab.get_text()
            docx_text = app.docx_tab.get_text()
            scriv_text = app.scrivenings_tab.get_scene_content(self.ch1.id) or ""
            split_text = app.get_split_editor_text()

            first_heading = next(
                (ln.lstrip("#").strip() for ln in md_text.splitlines() if ln.strip().startswith("#")),
                "",
            )
            self.assertTrue(len(first_heading) > 0)
            self.assertIn(first_heading, docx_text)
            self.assertIn(first_heading, tex_text)
            self.assertIn(first_heading, scriv_text)
            self.assertIn(first_heading, split_text)

            # Also verify a correspondence template without leading '#' heading syncs cleanly across all 5 views
            ok_letter = app.apply_document_template("prof_cover_letter")
            self.assertTrue(ok_letter)
            letter_md = app.editor_tab.get_text()
            letter_anchor = next(
                (ln.strip().strip("*").strip() for ln in letter_md.splitlines() if len(ln.strip()) > 12),
                "",
            )
            self.assertTrue(len(letter_anchor) > 0)
            self.assertIn(letter_anchor, app.docx_tab.get_text())
            self.assertIn(letter_anchor, app.scrivenings_tab.get_scene_content(self.ch1.id) or "")
            self.assertIn(letter_anchor, app.get_split_editor_text())

            # 2. LaTeX-active apply_document_template loads native LaTeX and syncs all views!
            app.set_workspace("write", target_widget=app.latex_editor_tab)
            ok_tex = app.apply_document_template("journal_elsevier")
            self.assertTrue(ok_tex)
            self.assertIn(r"\documentclass", app.latex_editor_tab.get_text())
            self.assertIn(r"\begin{document}", app.latex_editor_tab.get_text())
            self.assertTrue(len(app.editor_tab.get_text().strip()) > 30)
            self.assertTrue(len(app.docx_tab.get_text().strip()) > 30)
            self.assertIn(r"\documentclass", app.get_split_editor_text())

            # 3. insert_snippet_template routes LaTeX in LaTeX tab and Markdown + sync in Markdown tab
            snip_tex = app.insert_snippet_template("table", "threeparttable_notes")
            self.assertIn("threeparttable", snip_tex)
            self.assertIn("threeparttable", app.latex_editor_tab.get_text())

            app.set_workspace("write", target_widget=app.editor_tab)
            app.apply_document_template("tech_sop")
            snip_md = app.insert_snippet_template("figure", "subfigures_2x2")
            self.assertIn("![", snip_md)
            self.assertIn(snip_md.strip().splitlines()[0], app.editor_tab.get_text())
            self.assertIn(snip_md.strip().splitlines()[0], app.docx_tab.get_text())

            # 4. create_project_from_template scaffolds into a safe unique directory without overwriting!
            parent_dir = os.path.join(self.temp_dir, "ScaffoldRoot")
            os.makedirs(parent_dir, exist_ok=True)
            # Pre-populate parent_dir so _allocate_template_project_dir creates a safe unique subfolder
            with open(os.path.join(parent_dir, "keep.txt"), "w", encoding="utf-8") as fh:
                fh.write("existing user file")
            created_ok = app.create_project_from_template(
                "tech_user_manual",
                directory=parent_dir,
                title="Wave D User Manual",
            )
            self.assertTrue(created_ok)
            self.assertEqual(app.project.title, "Wave D User Manual")
            self.assertNotEqual(os.path.abspath(app.project.root_dir), os.path.abspath(parent_dir))
            self.assertTrue(os.path.isfile(os.path.join(parent_dir, "keep.txt")))
            self.assertTrue(os.path.isfile(os.path.join(app.project.root_dir, "project.json")))
        finally:
            cleanup_mainwindow(app)

    def test_main_window_loc_and_zero_silent_except_pass_in_owned_files(self):
        mw_lines = (REPO_ROOT / "multi_writer" / "ui" / "main_window.py").read_text(encoding="utf-8").splitlines()
        self.assertLess(len(mw_lines), 4500, f"main_window.py exceeded 4,500 LOC: {len(mw_lines)}")

        owned_py_files = [
            "multi_writer/ui/template_gallery_dialog.py",
            "multi_writer/editors/latex_editor.py",
            "multi_writer/editors/markdown_editor.py",
            "multi_writer/editors/docx_editor.py",
            "multi_writer/ui/main_window.py",
            "multi_writer/ui/document_sync_mixin.py",
            "tests/test_waveD_editor_templates_ui.py",
        ]
        for rel in owned_py_files:
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            silent_hits = [
                node.lineno
                for node in ast.walk(tree)
                if isinstance(node, ast.ExceptHandler)
                and len(node.body) == 1
                and isinstance(node.body[0], ast.Pass)
            ]
            self.assertEqual(silent_hits, [], f"Silent `except ...: pass` found in {rel}: {silent_hits}")


if __name__ == "__main__":
    unittest.main()
