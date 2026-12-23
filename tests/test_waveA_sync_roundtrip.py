"""
Wave A Regression Suite: DOCX Standalone Unbinding, Scrivenings Dirty-Scene Tracking
& Unattributed Rescue, LaTeX <-> Markdown <-> DOCX Round-Trip Integrity, and
Overleaf ZIP Subdir / Zip-Slip / Streaming Zip-Bomb Hardening.

Covers Data Loss P0s #2, #5, and #6 across:
  - multi_writer/editors/docx_editor.py
  - multi_writer/scrivener/scrivenings.py
  - multi_writer/export/exporter.py
  - multi_writer/export/docx_export.py
"""

import io
import os
import struct
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.core.project import MultiWriterProject
from multi_writer.editors.docx_editor import (
    DocxEditorTab,
    WordPreviewRenderer,
    markdown_to_wysiwyg_html,
    wysiwyg_html_to_markdown,
)
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.scrivener.scrivenings import ScriveningsEditor, ScriveningsEngine
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


def _build_zip_with_spoofed_header_size(zip_path: str, member_name: str, real_payload: bytes, claimed_size: int = 10) -> None:
    """
    Creates a genuine DEFLATE-compressed ZIP archive whose local file header and
    central directory header spoof `uncompressed_size` to `claimed_size` while the
    actual compressed stream decompresses to `len(real_payload)` bytes.
    """
    raw_buf = io.BytesIO()
    with zipfile.ZipFile(raw_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, real_payload)
    data = bytearray(raw_buf.getvalue())

    real_len_bytes = struct.pack("<I", len(real_payload))
    spoof_len_bytes = struct.pack("<I", claimed_size)

    # Patch uncompressed_size in Local File Header (offset 22) and Central Directory Header
    lfh_sig = b"PK\x03\x04"
    cdh_sig = b"PK\x01\x02"
    lfh_pos = data.find(lfh_sig)
    assert lfh_pos != -1 and data[lfh_pos + 22 : lfh_pos + 26] == real_len_bytes
    data[lfh_pos + 22 : lfh_pos + 26] = spoof_len_bytes

    cdh_pos = data.find(cdh_sig)
    assert cdh_pos != -1 and data[cdh_pos + 24 : cdh_pos + 28] == real_len_bytes
    data[cdh_pos + 24 : cdh_pos + 28] = spoof_len_bytes

    with open(zip_path, "wb") as fh:
        fh.write(data)


class TestDocxEditorStandaloneUnbindAndCleanMarkdown(unittest.TestCase):
    """P0 #2: Standalone .docx save unbinds Binder chapter; WYSIWYG never bakes 💬/🔖 prose."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_write_docx_clears_binder_binding_and_stops_document_edited_emission(self):
        tab = DocxEditorTab()
        try:
            emitted = []
            tab.document_edited.connect(lambda item_id, text: emitted.append((item_id, text)))

            # 1. Bind to Binder chapter Doc A
            tab.set_document_text("# Chapter A\n\nOriginal Binder prose.", title="Chapter A", binder_item_id="doc_A")
            self.assertEqual(tab._bound_binder_item_id, "doc_A")
            self.assertIsNone(tab.current_filepath)

            # Editing while bound emits document_edited for doc_A
            tab.editor.setPlainText("# Chapter A\n\nEdited while bound.")
            if not emitted:
                tab._on_text_modified()
            self.assertGreaterEqual(len(emitted), 1)
            self.assertEqual(emitted[-1][0], "doc_A")

            # 2. Save As standalone external .docx -> MUST clear _bound_binder_item_id
            with tempfile.TemporaryDirectory() as td:
                out_path = os.path.join(td, "external_contract.docx")
                with mock.patch("multi_writer.editors.docx_editor.QMessageBox.information"):
                    tab._write_docx(out_path)

                self.assertEqual(tab.current_filepath, out_path)
                self.assertIsNone(tab._bound_binder_item_id)
                self.assertFalse(tab._is_dirty)

                # 3. Subsequent edits to standalone .docx MUST NEVER emit document_edited for doc_A!
                emitted.clear()
                tab.editor.setPlainText("# External Contract\n\nConfidential standalone edits.")
                tab._on_text_modified()
                self.assertEqual(emitted, [])
        finally:
            cleanup_widget(tab)

    def test_current_filepath_guard_blocks_emission_even_if_bound_id_set(self):
        tab = DocxEditorTab()
        try:
            emitted = []
            tab.document_edited.connect(lambda item_id, text: emitted.append((item_id, text)))

            tab.set_document_text("Doc A", title="Doc A", binder_item_id="doc_A")
            # Simulate external caller setting current_filepath directly
            tab.current_filepath = "/tmp/external_only.docx"
            tab.editor.setPlainText("External edit")
            tab._on_text_modified()
            self.assertEqual(emitted, [])
        finally:
            cleanup_widget(tab)

    def test_wysiwyg_roundtrip_preserves_comments_bookmarks_code_lang_math_without_emoji_baking(self):
        src_md = (
            "# Methods {#sec-methods}\n\n"
            "Evaluate **CatBoost** with `a_b_c` and $x*y*z$ [^comment: Verify cohort N=505].\n\n"
            "```python\n"
            "def f(x):\n"
            "    return x * 2\n"
            "```\n"
        )
        rendered_html = markdown_to_wysiwyg_html(src_md)
        # Inline code and math must NOT be mangled by _ / * regexes
        self.assertIn("<code>a_b_c</code>", rendered_html)
        self.assertIn("$x*y*z$", rendered_html)
        self.assertNotIn("<i>y</i>", rendered_html)

        # Round-trip back to Markdown must restore [^comment: ...] and {#sec-methods} with ZERO 💬/🔖 emojis!
        back_md = wysiwyg_html_to_markdown(rendered_html)
        self.assertNotIn("💬", back_md)
        self.assertNotIn("🔖", back_md)
        self.assertIn("[^comment: Verify cohort N=505]", back_md)
        self.assertIn("{#sec-methods}", back_md)
        self.assertIn("`a_b_c`", back_md)
        self.assertIn("$x*y*z$", back_md)
        self.assertIn("```python\ndef f(x):\n    return x * 2\n```", back_md)

        # Simulate Qt QTextEdit stripping class/data-* attributes and leaving only inline style + <a name="...">
        qt_rewritten_html = (
            '<html><body>'
            '<p>Text <a name="sec-methods"></a>'
            '<span style=" font-size:8.5pt; font-weight:600; color:#6366f1;">🔖 sec-methods</span> '
            'with <span style=" font-size:8.5pt; color:#92400e; background-color:#fef3c7;">💬 Check p-value</span>.</p>'
            '</body></html>'
        )
        qt_md = wysiwyg_html_to_markdown(qt_rewritten_html)
        self.assertNotIn("💬", qt_md)
        self.assertNotIn("🔖", qt_md)
        self.assertNotIn("[]", qt_md)
        self.assertIn("{#sec-methods}", qt_md)
        self.assertIn("[^comment: Check p-value]", qt_md)

        # Unclosed fenced code block must NOT be silently dropped
        unclosed_md = "Intro.\n\n```bash\necho hello"
        unclosed_html = WordPreviewRenderer._markdown_to_word_html(unclosed_md)
        self.assertIn("echo hello", unclosed_html)
        self.assertIn("language-bash", unclosed_html)

        # Direct _extract_clean_markdown strips leaked visual-only markers
        cleaned = DocxEditorTab._extract_clean_markdown("Intro **🔖 sec-one** and 💬 reviewer note")
        self.assertNotIn("🔖", cleaned)
        self.assertNotIn("💬", cleaned)
        self.assertIn("{#sec-one}", cleaned)
        self.assertIn("reviewer note", cleaned)


class TestScriveningsDirtyTrackingAndUnattributedRescue(unittest.TestCase):
    """P0 #5: Dirty scene tracking protects untouched LaTeX scenes; unattributed prose never lost."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_modified_scene_tracking_never_clobbers_untouched_latex_scene(self):
        with tempfile.TemporaryDirectory() as td:
            proj = MultiWriterProject(td)
            proj.initialize_new(title="Mixed Thesis", template="empty")
            ms = proj.add_item("Manuscript", item_type="folder")
            s_tex = proj.add_item("Chapter 1 LaTeX", item_type="text", parent_id=ms.id)
            s_md = proj.add_item("Chapter 2 Notes", item_type="text", parent_id=ms.id)

            raw_latex = (
                "\\documentclass[12pt]{report}\n"
                "\\newcommand{\\cohort}{DDD-Africa}\n"
                "\\begin{document}\n"
                "\\chapter{Methods}\n"
                "Untouched LaTeX prose.\n"
                "\\end{document}"
            )
            proj.save_text(s_tex.id, raw_latex)
            proj.save_text(s_md.id, "Scene 2 original text.")
            proj.save()

            scriv = ScriveningsEditor()
            try:
                self.assertEqual(scriv.load_folder(proj, folder_id=ms.id), 2)
                self.assertEqual(scriv.get_modified_scene_ids(), [])

                # Edit ONLY Scene 2
                comp = scriv.get_text()
                scriv.set_text(comp.replace("Scene 2 original text.", "Scene 2 updated cleanly."))
                self.assertEqual(scriv.get_modified_scene_ids(), [s_md.id])
                self.assertNotIn(s_tex.id, scriv.get_modified_scene_ids())

                # Spy on project.save_text to prove Scene 1 (LaTeX) is NEVER written on save_changes()
                saved_calls = []
                orig_save_text = proj.save_text

                def _spy_save_text(item_id, text, *args, **kwargs):
                    saved_calls.append(item_id)
                    return orig_save_text(item_id, text, *args, **kwargs)

                with mock.patch.object(proj, "save_text", side_effect=_spy_save_text):
                    res = scriv.save_changes()

                self.assertTrue(res["success"])
                self.assertEqual(res["updated_count"], 1)
                self.assertEqual(res["modified_scene_ids"], [s_md.id])
                self.assertEqual(saved_calls, [s_md.id])
                # Untouched LaTeX scene on disk is 100% intact!
                self.assertEqual(proj.get_text(s_tex.id), raw_latex)
                self.assertEqual(proj.get_text(s_md.id), "Scene 2 updated cleanly.")
                self.assertEqual(scriv.get_modified_scene_ids(), [])
                self.assertFalse(scriv._is_dirty)

                # Partial mark_clean & update_scene_content keep baselines synchronized
                scriv.update_scene_content(s_md.id, "External sync update.")
                self.assertEqual(scriv.get_modified_scene_ids(), [])

                comp2 = scriv.get_text()
                scriv.set_text(comp2.replace("External sync update.", "Manual edit 2."))
                self.assertEqual(scriv.get_modified_scene_ids(), [s_md.id])
                scriv.mark_clean([s_md.id])
                self.assertEqual(scriv.get_modified_scene_ids(), [])
                self.assertFalse(scriv._is_dirty)
            finally:
                cleanup_widget(scriv)
                proj.release_lock()

    def test_unattributed_prose_is_rescued_into_nearest_scene_on_save_and_survives_reload(self):
        with tempfile.TemporaryDirectory() as td:
            proj = MultiWriterProject(td)
            proj.initialize_new(title="Rescue Test", template="empty")
            ms = proj.add_item("Manuscript", item_type="folder")
            s1 = proj.add_item("Scene 1", item_type="text", parent_id=ms.id)
            s2 = proj.add_item("Scene 2", item_type="text", parent_id=ms.id)
            proj.save_text(s1.id, "Body of scene one.")
            proj.save_text(s2.id, "Body of scene two.")
            proj.save()

            scriv = ScriveningsEditor()
            try:
                scriv.load_folder(proj, folder_id=ms.id)
                comp = scriv.get_text()

                # Inject preamble BEFORE first marker, inter-scene prose BETWEEN scenes, and postscript AFTER final marker
                modified_comp = (
                    "Preamble thought before scene 1.\n\n"
                    + comp.replace(
                        f'<!-- MW_SCENE_END id="{s1.id}" -->',
                        f'<!-- MW_SCENE_END id="{s1.id}" -->\n\nBridge paragraph between scenes.',
                    )
                    + "\n\nTrailing postscript after scene 2."
                )
                scriv.set_text(modified_comp)

                # Backwards-compat check: raw ScriveningsEngine.decompose still reports unattributed separately
                raw_decomp = ScriveningsEngine.decompose(modified_comp)
                self.assertEqual(len(raw_decomp["unattributed"]), 3)
                # get_modified_scene_ids() AND get_scene_content() BOTH include rescued unattributed prose
                # so MainWindow's debounced sync flush never drops prose typed outside markers!
                self.assertEqual(scriv.get_modified_scene_ids(), [s1.id, s2.id])
                s1_live = scriv.get_scene_content(s1.id)
                s2_live = scriv.get_scene_content(s2.id)
                self.assertIn("Preamble thought before scene 1.", s1_live)
                self.assertIn("Bridge paragraph between scenes.", s1_live)
                self.assertIn("Trailing postscript after scene 2.", s2_live)

                res = scriv.save_changes()
                self.assertTrue(res["success"])
                self.assertEqual(res["updated_count"], 2)
                self.assertEqual(len(scriv.last_unattributed_text), 3)

                # All three unattributed fragments are persisted on disk (ZERO dropped prose!)
                s1_disk = proj.get_text(s1.id)
                s2_disk = proj.get_text(s2.id)
                self.assertIn("Preamble thought before scene 1.", s1_disk)
                self.assertIn("Body of scene one.", s1_disk)
                self.assertIn("Bridge paragraph between scenes.", s1_disk)
                self.assertIn("Body of scene two.", s2_disk)
                self.assertIn("Trailing postscript after scene 2.", s2_disk)

                # Reloading Scrivenings preserves 100% of rescued prose inside valid markers
                scriv.reload()
                reloaded_comp = scriv.get_text()
                self.assertIn("Preamble thought before scene 1.", reloaded_comp)
                self.assertIn("Bridge paragraph between scenes.", reloaded_comp)
                self.assertIn("Trailing postscript after scene 2.", reloaded_comp)
            finally:
                cleanup_widget(scriv)
                proj.release_lock()

    def test_wiped_markers_never_overwrite_disk_and_preserve_last_unattributed_text(self):
        with tempfile.TemporaryDirectory() as td:
            proj = MultiWriterProject(td)
            proj.initialize_new(title="Marker Guard", template="empty")
            ms = proj.add_item("Manuscript", item_type="folder")
            s1 = proj.add_item("Scene 1", item_type="text", parent_id=ms.id)
            proj.save_text(s1.id, "Precious scene text.")
            proj.save()

            scriv = ScriveningsEditor()
            try:
                scriv.load_folder(proj, folder_id=ms.id)
                scriv.set_text("Author accidentally deleted all HTML markers.")
                res = scriv.save_changes()

                self.assertFalse(res["success"])
                self.assertEqual(res["updated_count"], 0)
                self.assertEqual(proj.get_text(s1.id), "Precious scene text.")
                self.assertEqual(scriv.last_unattributed_text, ["Author accidentally deleted all HTML markers."])
            finally:
                cleanup_widget(scriv)
                proj.release_lock()


class TestLaTeXExportAndImportRoundtripSafety(unittest.TestCase):
    """P0 #6: Bullet lists, TeX escaping, code protection, tabularx/raw tables, \\&, \\printbibliography."""

    def test_export_latex_bullet_lists_before_italic_and_special_char_escaping(self):
        md = (
            "# 50% Reduction & A_B #1\n\n"
            "Achieved 95.4% recall & #1 rank for gene_A while keeping already escaped 99\\% intact.\n\n"
            "* First item with *real emphasis* and **bold**\n"
            "* Second item with 100% accuracy & foo_bar\n"
            "* Third item\n\n"
            "Math $a_i + b_j = c_k$ and $$x_1 & x_2$$ stay raw.\n\n"
            "Inline `code_var 100% #1 & $x` stays single-escaped.\n\n"
            "Existing commands: \\label{tab:a_b} \\ref{tab:a_b} \\cite{smith_2024} "
            "\\url{https://example.org/a_b?x=1&y=2#top} and [@jones_2025].\n\n"
            "![Accuracy 99% & R&D_1](figures/roc_curve.png){#fig:roc_1 width=0.8\\linewidth}\n\n"
            "| Group_Name | Rate % |\n"
            "| --- | --- |\n"
            "| R&D_1 | 95% #2 |\n"
        )
        tex = ManuscriptExporter.export_latex(md, title="Study 100% & A_B", author="Y. Wolberg #1")

        # 1. Bullet lists must NEVER be corrupted into \textit{ First item\n} Second item!
        self.assertNotIn(r"\textit{ First item", tex)
        self.assertIn(r"\begin{itemize}", tex)
        self.assertIn(r"\item First item with \textit{real emphasis} and \textbf{bold}", tex)
        self.assertIn(r"\item Second item with 100\% accuracy \& foo\_bar", tex)
        self.assertIn(r"\item Third item", tex)

        # 2. Bare %, &, #, _ escaped in title, author, heading, prose, caption, and table cells
        self.assertIn(r"\title{Study 100\% \& A\_B}", tex)
        self.assertIn(r"\author{Y. Wolberg \#1}", tex)
        self.assertIn(r"\section{50\% Reduction \& A\_B \#1}", tex)
        self.assertIn(r"Achieved 95.4\% recall \& \#1 rank for gene\_A", tex)
        self.assertIn(r"already escaped 99\% intact", tex)
        self.assertNotIn(r"99\\\%", tex)
        self.assertIn(r"\caption{Accuracy 99\% \& R\&D\_1}", tex)
        self.assertIn(r"Group\_Name & Rate \% \\", tex)
        self.assertIn(r"R\&D\_1 & 95\% \#2 \\", tex)

        # 3. Protected math, code, paths, labels, citekeys, and URLs stay untouched
        self.assertIn("$a_i + b_j = c_k$", tex)
        self.assertIn("x_1 & x_2", tex)
        self.assertIn(r"\texttt{code\_var 100\% \#1 \& \$x}", tex)
        self.assertIn(r"\label{tab:a_b}", tex)
        self.assertIn(r"\ref{tab:a_b}", tex)
        self.assertIn(r"\cite{smith_2024}", tex)
        self.assertIn(r"\cite{jones_2025}", tex)
        self.assertIn(r"\url{https://example.org/a_b?x=1&y=2#top}", tex)
        self.assertIn(r"\includegraphics[width=0.8\linewidth]{figures/roc_curve.png}", tex)
        self.assertIn(r"\label{fig:roc_1}", tex)

    def test_import_latex_protects_code_blocks_before_regexes_and_roundtrips_texttt(self):
        tex = (
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "\\section{Code \\textbf{Safety}}\n\n"
            "Inspect \\texttt{cnv\\_caller\\_v2} now.\n\n"
            "\\begin{lstlisting}[language=bash]\n"
            "# \\section{NOT_A_HEADING} \\textbf{RAW} \\cite{not_cite}\n"
            "echo $HOME $USER\n"
            "\\begin{equation}x=1\\end{equation}\n"
            "\\end{lstlisting}\n\n"
            "\\begin{verbatim}\n"
            "\\textbf{literal_verbatim} $100\n"
            "\\end{verbatim}\n"
            "\\end{document}\n"
        )
        parsed = ManuscriptExporter.import_latex(tex)
        md = parsed["content"]

        # Nested braces in heading preserved
        self.assertIn("# Code **Safety**", md)
        # Code blocks completely protected from section/formatting/citation/math regexes
        self.assertIn(r"# \section{NOT_A_HEADING} \textbf{RAW} \cite{not_cite}", md)
        self.assertIn("echo $HOME $USER", md)
        self.assertIn(r"\textbf{literal_verbatim} $100", md)
        # \texttt{cnv\_caller\_v2} unescaped cleanly to `cnv_caller_v2`
        self.assertIn("`cnv_caller_v2`", md)
        self.assertNotIn(r"`cnv\_caller\_v2`", md)

        # 3 consecutive MD <-> LaTeX round-trips keep `cnv_caller_v2` idempotent
        cur_md = md
        env = parsed["envelope"]
        for _ in range(3):
            out_tex = ManuscriptExporter.export_latex(cur_md, latex_envelope=env)
            self.assertIn(r"\texttt{cnv\_caller\_v2}", out_tex)
            self.assertNotIn(r"\\_", out_tex)
            reimp = ManuscriptExporter.import_latex(out_tex)
            cur_md = reimp["content"]
            env = reimp["envelope"]
            self.assertIn("`cnv_caller_v2`", cur_md)

    def test_import_latex_tables_tabularx_escaped_amp_raw_fallback_and_printbibliography_dedup(self):
        tex = (
            "\\documentclass{article}\n"
            "\\usepackage[backend=biber]{biblatex}\n"
            "\\addbibresource{refs.bib}\n"
            "\\begin{document}\n"
            "\\section{Tables}\n\n"
            "\\begin{table}[htbp]\n"
            "  \\centering\n"
            "  \\caption{Department Metrics}\n"
            "  \\label{tab:dept}\n"
            "  \\begin{tabularx}{\\textwidth}{lXr}\n"
            "    \\toprule\n"
            "    Dept & Notes & Score \\\\\n"
            "    \\midrule\n"
            "    R\\&D & A \\& B group & 98.5\\% \\\\\n"
            "    QA & Clean & 99.1\\% \\\\\n"
            "    \\bottomrule\n"
            "  \\end{tabularx}\n"
            "\\end{table}\n\n"
            "\\begin{table}[htbp]\n"
            "  \\caption{External Included Table}\n"
            "  \\input{tables/generated_summary.tex}\n"
            "\\end{table}\n\n"
            "\\begin{table}[htbp]\n"
            "  \\caption{Array Table}\n"
            "  $\\begin{array}{cc} 1 & 2 \\\\ 3 & 4 \\end{array}$\n"
            "\\end{table}\n\n"
            "\\begin{enumerate}\n"
            "  \\item Step one\n"
            "  \\item Step two\n"
            "\\end{enumerate}\n\n"
            "\\printbibliography\n"
            "\\end{document}\n"
        )
        parsed = ManuscriptExporter.import_latex(tex)
        md = parsed["content"]
        env = parsed["envelope"]

        # 1. tabularx converted to Markdown pipe table with metadata + escaped \& NOT splitting columns!
        self.assertIn("<!-- mw-table:", md)
        self.assertIn('"env": "tabularx"', md)
        self.assertIn("| R&D | A & B group | 98.5\\% |", md)
        rd_lines = [ln for ln in md.splitlines() if "R&D" in ln]
        self.assertEqual(len(rd_lines), 1)
        self.assertEqual(rd_lines[0].count("|"), 4)  # exactly 3 columns -> 4 pipes

        # 2. \input table and array table are NEVER silently deleted!
        self.assertIn(r"\input{tables/generated_summary.tex}", md)
        self.assertIn(r"\begin{array}{cc}", md)

        # 3. enumerate preserved as numbered list
        self.assertIn("1. Step one", md)
        self.assertIn("2. Step two", md)

        # 4. \printbibliography NOT left raw in body, and NEVER duplicated across 3 round-trips!
        self.assertNotIn(r"\printbibliography", md)
        cur_md = md
        cur_env = env
        for _ in range(3):
            out_tex = ManuscriptExporter.export_latex(cur_md, latex_envelope=cur_env)
            self.assertEqual(out_tex.count(r"\printbibliography"), 1)
            self.assertIn(r"\begin{tabularx}{\textwidth}{lXr}", out_tex)
            self.assertIn(r"R\&D & A \& B group & 98.5\% \\", out_tex)
            self.assertIn(r"\input{tables/generated_summary.tex}", out_tex)
            reimp = ManuscriptExporter.import_latex(out_tex)
            cur_md = reimp["content"]
            cur_env = reimp["envelope"]


class TestOverleafZipPackageSecurityAndSubdirs(unittest.TestCase):
    """P0 #6 + P1 #8: Subdirectory \\input/\\include resolution, Zip-Slip containment, streaming zip-bomb guard."""

    def test_overleaf_subdirectory_root_resolves_nested_inputs_and_blocks_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            zip_path = os.path.join(td, "thesis_bundle.zip")
            main_tex = (
                "\\documentclass{report}\n"
                "\\title{Nested Thesis}\n"
                "\\author{Y. Wolberg}\n"
                "\\begin{document}\n"
                "\\input{chapters/ch1}\n"
                "\\include{chapters/ch2.tex}\n"
                "\\input{../secret_outside}\n"
                "\\end{document}\n"
            )
            ch1_tex = "\\chapter{Introduction}\nIntro prose.\n\\input{chapters/sections/sec1}\n"
            sec1_tex = "\\section{Background}\nDeep nested section content.\n"
            ch2_tex = "\\chapter{Results}\nEmpirical findings.\n"
            secret_tex = "TOP_SECRET_OUTSIDE_PROJECT_ROOT"

            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("my_thesis/main.tex", main_tex)
                zf.writestr("my_thesis/chapters/ch1.tex", ch1_tex)
                zf.writestr("my_thesis/chapters/sections/sec1.tex", sec1_tex)
                zf.writestr("my_thesis/chapters/ch2.tex", ch2_tex)
                zf.writestr("secret_outside.tex", secret_tex)

            parsed = ManuscriptExporter.import_overleaf_package(zip_path)
            content = parsed["content"]
            self.assertEqual(parsed["main_file"], "my_thesis/main.tex")
            self.assertIn("# Introduction", content)
            self.assertIn("## Background", content)
            self.assertIn("Deep nested section content.", content)
            self.assertIn("# Results", content)
            self.assertIn("Empirical findings.", content)
            # Containment MUST block ../secret_outside from escaping my_thesis/ project_root!
            self.assertNotIn("TOP_SECRET_OUTSIDE_PROJECT_ROOT", content)

    def test_overleaf_rejects_zip_slip_archive_member(self):
        with tempfile.TemporaryDirectory() as td:
            zip_path = os.path.join(td, "zipslip.zip")
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("../../etc/evil.tex", "\\documentclass{article}\\begin{document}pwn\\end{document}")

            with self.assertRaises(ValueError):
                ManuscriptExporter.import_overleaf_package(zip_path)

    def test_overleaf_streaming_cap_blocks_spoofed_header_zip_bomb(self):
        with tempfile.TemporaryDirectory() as td:
            # 1. Verify streaming decompression catches a stream that exceeds MAX_ZIP_MEMBER_BYTES
            #    EVEN when info.file_size header falsely claims only 10 bytes!
            fake_info = zipfile.ZipInfo("main.tex")
            fake_info.file_size = 10  # Spoofed header far below 32 KB limit
            fake_stream = io.BytesIO(b"A" * (128 * 1024))

            class _SpoofedZip:
                def open(self, info, mode="r"):
                    return fake_stream

            with self.assertRaises(ValueError) as ctx:
                ManuscriptExporter._read_zip_member_streaming(
                    _SpoofedZip(),
                    fake_info,
                    max_member_bytes=32 * 1024,
                    remaining_total_bytes=64 * 1024,
                )
            self.assertIn("streaming", str(ctx.exception).lower())

            # 2. Verify a binary-patched spoofed-header ZIP on disk is rejected (never succeeds)
            zip_path = os.path.join(td, "spoofed_bomb.zip")
            real_payload = ("A" * (128 * 1024)).encode("utf-8")
            _build_zip_with_spoofed_header_size(zip_path, "main.tex", real_payload, claimed_size=10)
            with mock.patch.object(ManuscriptExporter, "MAX_ZIP_MEMBER_BYTES", 32 * 1024):
                with self.assertRaises((ValueError, zipfile.BadZipFile)):
                    ManuscriptExporter.import_overleaf_package(zip_path)

            # 3. Verify aggregate MAX_ZIP_TOTAL_BYTES blocks multi-member archive bombs
            multi_zip = os.path.join(td, "multi_bomb.zip")
            with zipfile.ZipFile(multi_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("main.tex", "\\documentclass{article}\\begin{document}Hi\\end{document}")
                zf.writestr("assets/blob1.bin", b"X" * (24 * 1024))
                zf.writestr("assets/blob2.bin", b"Y" * (24 * 1024))
            with mock.patch.object(ManuscriptExporter, "MAX_ZIP_TOTAL_BYTES", 32 * 1024):
                with self.assertRaises(ValueError):
                    ManuscriptExporter.import_overleaf_package(multi_zip)


class TestDocxExportImportStylingAndCodeBlocks(unittest.TestCase):
    """P0 #6: DOCX export/import preserves inline bold/italic/code runs and multi-line fenced code blocks."""

    SAMPLE_MD = (
        "# Architecture Notes\n\n"
        "Use **CatBoost** with *GroupKFold*, ***strict CV***, and `samtools_depth --min-bq 20`.\n\n"
        "```python\n"
        "def score_cnv(ratio):\n"
        "    if ratio < 0.65:\n"
        "        return 'DEL'\n"
        "    return 'REF'\n"
        "```\n\n"
        "| Caller | Mode |\n"
        "| --- | --- |\n"
        "| **ExomeDepth** | `beta_binom` |\n"
    )

    def _verify_roundtrip_markdown(self, md_out: str):
        self.assertIn("# Architecture Notes", md_out)
        self.assertIn("**CatBoost**", md_out)
        self.assertIn("*GroupKFold*", md_out)
        self.assertIn("***strict CV***", md_out)
        self.assertIn("`samtools_depth --min-bq 20`", md_out)

        # Multi-line fenced code block must come back as a fenced code block (NOT a 1-cell pipe table!)
        self.assertIn("```python", md_out)
        self.assertIn("def score_cnv(ratio):", md_out)
        self.assertIn("    if ratio < 0.65:", md_out)
        self.assertIn("        return 'DEL'", md_out)
        self.assertNotIn("| PYTHON", md_out)
        self.assertNotIn("| def score_cnv", md_out)

        # Regular table still imports cleanly as a Markdown pipe table with inline formatting intact
        self.assertIn("| Caller | Mode |", md_out)
        self.assertIn("**ExomeDepth**", md_out)
        self.assertIn("`beta_binom`", md_out)

    def test_docx_python_docx_roundtrip_preserves_inline_styles_and_multiline_code_blocks(self):
        with tempfile.TemporaryDirectory() as td:
            out_path = os.path.join(td, "pydocx_roundtrip.docx")
            DocxEngine.export_docx(self.SAMPLE_MD, out_path, title="Arch", author="Tester")
            imported = DocxEngine.import_docx(out_path)
            self._verify_roundtrip_markdown(imported)

    def test_docx_pure_ooxml_roundtrip_preserves_inline_styles_and_multiline_code_blocks(self):
        with tempfile.TemporaryDirectory() as td:
            out_path = os.path.join(td, "pure_ooxml_roundtrip.docx")
            DocxEngine._export_via_pure_docx(
                self.SAMPLE_MD, out_path, title="Arch", author="Tester", bibliography=None
            )
            imported = DocxEngine._import_via_xml(out_path)
            self._verify_roundtrip_markdown(imported)


if __name__ == "__main__":
    unittest.main()
