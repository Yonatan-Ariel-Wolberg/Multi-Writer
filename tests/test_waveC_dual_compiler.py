"""
Wave C Comprehensive Regression Suite — Dual-Engine Compiler, LFI Security,
SEQ Caption Fields, Honest Built-in PDF Certification, Compile Backend Routing
& LaTeX Editor Hardening.

Covers:
  - P0 #16: \\multirow column preservation (zero column shift / rightmost data loss),
    multi-row booktabs \\multicolumn+\\cmidrule <w:tblHeader/>, longtable without \\endfoot,
    standard LaTeX environments (abstract, quote, quotation, theorem, proof, singlespace,
    multline, flalign, eqnarray, wrapfigure), \\SI / \\qty unit formatting, unresolved \\ref detection.
  - P0 #17: Strict os.path.realpath LFI blocking in expand_tex_inputs() and resolve_figure_path()
    (blocking ../ traversal, absolute paths outside project root, and symlink escapes).
  - P0 #18: Honest builtin PDF non-certification when images/tables/OMML math are degraded,
    real image embedding in render_docx_to_builtin_pdf(), air_gapped=True --only-cached for tectonic,
    isolated discover_tex_engines(search_path=""), pdflatex bibtex pass, strict undefined_refs /
    undefined_cites certification gate, AST LOF/LOT fallback, multi-\\includegraphics per paragraph.
  - P0 #19: Genuine Word SEQ Figure / SEQ Table OOXML field codes in captions; compile_project()
    LaTeX asset staging, Markdown bibliography resolution, truthful passed gate across dual_parity/
    docx/typst, single Quarto chunk execution in EPUB, LaTeX->Markdown conversion before EPUB/
    Beamer/Reveal/Fountain, multi-chapter LaTeX assembly without double \\documentclass.
  - P1 Hardening: gswin64c/gswin32c/pdftoppm discovery & sibling PNG fallback, honest PGFPlots
    TikZ placeholder (no fabricated synthetic curve), complete 26-letter _BB/_CAL & \\operatorname*
    & \\tag preservation in OMML, LaTeX editor engine alignment / 2-pass+bibtex / verbatim-aware
    diagnostics / hardened TableCorrectionEngine, and zero silent `except ...: pass`.
"""

import ast
import inspect
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from unittest import mock

from docx import Document
from PIL import Image
from pypdf import PdfReader

from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity
from multiwriter.compiler import (
    compile_overleaf_docx,
    compile_overleaf_pdf,
    discover_tex_engines,
    dual_compile_and_certify,
    render_docx_to_builtin_pdf,
)
from multiwriter.docx_engine.builder import DocxBuilder, _discover_pdf_rasterizer
from multiwriter.docx_engine.omml_converter import (
    OMML_NS,
    _BB,
    _CAL,
    extract_equation_tag,
    latex_equation_to_omml_paras,
)
from multiwriter.parser.latex_ast import (
    clean_plain_text,
    parse_latex_document,
    parse_latex_table_block_rich,
    parse_latex_to_runs,
)
from multiwriter.parser.overleaf_project import expand_tex_inputs
from multiwriter.parser.tikz_renderer import (
    _discover_tikz_tools,
    render_tikz_fallback_png,
)
from multi_writer.core.project import MultiWriterProject
from multi_writer.editors.latex_editor import (
    LaTeXDiagnosticsEngine,
    OfflinePDFCompiler,
    TableCorrectionEngine,
)
from multi_writer.references.manager import ReferenceItem, ReferenceManager
from multi_writer.ui.compile_dialog import compile_project

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W_NS, "m": OMML_NS}


def _make_png(path: str, color=(30, 58, 138)) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    im = Image.new("RGB", (80, 50), color=color)
    im.save(path, format="PNG")
    return path


class TestP0_16MultirowBooktabsLongtableEnvironmentsAndSI(unittest.TestCase):
    """P0 #16: \\multirow column preservation, booktabs headers, longtable, envs, \\SI, unresolved \\ref."""

    def test_multirow_follower_cells_preserve_exact_columns_and_rightmost_data(self):
        tex_src = r"""
\documentclass{article}
\usepackage{booktabs,multirow}
\begin{document}
\begin{table}[htbp]
\caption{Multirow Benchmark Metrics}\label{tab:mr}
\begin{tabular}{l l r}
\toprule
Group & Metric & Score \\
\midrule
\multirow{2}{*}{Group A} & Recall & 0.94 \\
 & Precision & 0.88 \\
\midrule
B1 & \multirow{2}{*}{Middle} & 0.71 \\
B2 &  & 0.72 \\
\bottomrule
\end{tabular}
\end{table}
\end{document}
"""
        with tempfile.TemporaryDirectory() as tmp:
            tex_p = os.path.join(tmp, "mr.tex")
            out_docx = os.path.join(tmp, "mr.docx")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(tex_src)

            res = compile_overleaf_docx(tex_p, out_docx)
            self.assertTrue(res["passed"])

            doc = Document(out_docx)
            self.assertEqual(len(doc.tables), 1)
            tbl = doc.tables[0]
            self.assertEqual(len(tbl.rows), 5)
            self.assertEqual(len(tbl.columns), 3)

            # Row 1: Group A | Recall | 0.94
            r1 = [c.text.strip() for c in tbl.rows[1].cells]
            self.assertEqual(r1[0], "Group A")
            self.assertEqual(r1[1], "Recall")
            self.assertEqual(r1[2], "0.94")

            # Row 2: merged Group A | Precision | 0.88 (MUST NOT drop 0.88 or shift Precision to col 2!)
            r2 = [c.text.strip() for c in tbl.rows[2].cells]
            self.assertEqual(r2[1], "Precision")
            self.assertEqual(r2[2], "0.88")

            # Middle-column \multirow: B1 | Middle | 0.71 and B2 | (merged) | 0.72
            r3 = [c.text.strip() for c in tbl.rows[3].cells]
            r4 = [c.text.strip() for c in tbl.rows[4].cells]
            self.assertEqual((r3[0], r3[1], r3[2]), ("B1", "Middle", "0.71"))
            self.assertEqual((r4[0], r4[2]), ("B2", "0.72"))

            ox = audit_openxml_compliance(out_docx)
            self.assertTrue(ox["passed"], f"Multirow DOCX failed OpenXML audit: {ox['findings']}")

    def test_multirow_booktabs_multicolumn_cmidrule_sets_tblHeader_on_all_header_rows(self):
        tex_src = r"""
\documentclass{article}
\usepackage{booktabs}
\begin{document}
\begin{table}[htbp]
\caption{Grouped Caller Performance}\label{tab:grp}
\begin{tabular}{l r r r r}
\toprule
 & \multicolumn{2}{c}{Deletions} & \multicolumn{2}{c}{Duplications} \\
\cmidrule(lr){2-3} \cmidrule(lr){4-5}
Caller & Recall & Prec & Recall & Prec \\
\midrule
CNVkit & 0.90 & 0.85 & 0.88 & 0.82 \\
ExomeDepth & 0.92 & 0.87 & 0.89 & 0.84 \\
\bottomrule
\end{tabular}
\end{table}
\end{document}
"""
        tb = parse_latex_table_block_rich(tex_src)
        self.assertEqual(tb.header_row_count, 2)

        with tempfile.TemporaryDirectory() as tmp:
            tex_p = os.path.join(tmp, "grp.tex")
            out_docx = os.path.join(tmp, "grp.docx")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(tex_src)
            compile_overleaf_docx(tex_p, out_docx)

            with zipfile.ZipFile(out_docx, "r") as zf:
                doc_xml = ET.fromstring(zf.read("word/document.xml"))
            tbl = doc_xml.find(".//w:tbl", NS)
            self.assertIsNotNone(tbl)
            rows = tbl.findall("./w:tr", NS)
            self.assertEqual(len(rows), 4)
            # BOTH header rows (0 and 1) must have <w:tblHeader/>; data rows (2 and 3) must NOT
            self.assertIsNotNone(rows[0].find("w:trPr/w:tblHeader", NS))
            self.assertIsNotNone(rows[1].find("w:trPr/w:tblHeader", NS))
            self.assertIsNone(rows[2].find("w:trPr/w:tblHeader", NS))
            self.assertIsNone(rows[3].find("w:trPr/w:tblHeader", NS))

    def test_longtable_without_endfoot_does_not_leak_caption_or_headers_as_footnotes(self):
        lt_tex = r"""
\begin{longtable}{l r}
\caption{Cohort Summary Table}\label{tab:lt} \\
\toprule
Cohort & Samples \\
\midrule
\endfirsthead
\toprule
Cohort & Samples \\
\midrule
\endhead
\bottomrule
\multicolumn{2}{l}{\footnotesize Note: Quality-filtered exome samples only.} \\
\endlastfoot
DDD-UK & 13,450 \\
DDD-Africa & 505 \\
\end{longtable}
"""
        tb = parse_latex_table_block_rich(lt_tex)
        self.assertIn("Cohort Summary Table", tb.caption)
        self.assertEqual(len(tb.footnotes), 1)
        self.assertIn("Quality-filtered exome samples only", tb.footnotes[0])
        for fn in tb.footnotes:
            self.assertNotIn("Cohort Summary Table", fn)
            self.assertNotIn("Samples", fn)

    def test_standard_environments_no_literal_leak_and_si_and_unresolved_ref(self):
        tex_src = r"""
\documentclass{article}
\usepackage{amsmath,amsthm,siunitx,wrapfig}
\begin{document}
\begin{abstract}
Concise abstract velocity \SI{10}{\micro\metre\per\second} and acceleration \qty{9.81}{\meter\per\second\squared}.
\end{abstract}

\begin{quote}
Quoted methodological insight from prior benchmark.
\end{quote}

\begin{quotation}
Extended quotation block without leaking environment tokens.
\end{quotation}

\begin{singlespace}
Single-spaced explanatory note referencing missing target \ref{fig:missing_panel}.
\end{singlespace}

\begin{theorem}[Convergence]\label{thm:conv}
Estimator converges asymptotically.
\end{theorem}

\begin{proof}
Follows by law of large numbers.
\end{proof}

\begin{multline}
a + b \\
+ c + d
\end{multline}

\begin{flalign}
x &= y + 1 &
\end{flalign}

\begin{eqnarray}
u &=& v + w
\end{eqnarray}

\begin{wrapfigure}{r}{0.4\textwidth}
\caption{Wrapped schematic}\label{fig:wrap}
\end{wrapfigure}
\end{document}
"""
        with tempfile.TemporaryDirectory() as tmp:
            tex_p = os.path.join(tmp, "envs.tex")
            out_docx = os.path.join(tmp, "envs.docx")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(tex_src)
            res = compile_overleaf_docx(tex_p, out_docx)
            self.assertTrue(res["passed"])
            self.assertEqual(res["stats"]["equations"], 3)
            self.assertEqual(res["stats"]["omml_equations"], 3)

            with zipfile.ZipFile(out_docx, "r") as zf:
                doc_xml = ET.fromstring(zf.read("word/document.xml"))
            full_txt = "".join(t.text or "" for t in doc_xml.findall(".//w:t", NS))

            # Clean SI formatting
            self.assertIn("10 μm/s", full_txt)
            self.assertIn("9.81 m/s²", full_txt)
            self.assertNotIn("micrometrepersecond", full_txt)

            # Zero literal environment-name leakage
            for leaked in ("{abstract}", "{quote}", "{quotation}", "{singlespace}", "{theorem}", "{proof}", "{wrapfigure}"):
                self.assertNotIn(leaked, full_txt)
            self.assertIn("Concise abstract velocity", full_txt)
            self.assertIn("Quoted methodological insight", full_txt)
            self.assertIn("Theorem 1 (Convergence).", full_txt)
            self.assertIn("Proof.", full_txt)

            # Unresolved \ref{fig:missing_panel} clearly marked as [fig:missing_panel] so parity audit catches it!
            self.assertIn("[fig:missing_panel]", full_txt)
            pdf_out = os.path.join(tmp, "envs.pdf")
            render_docx_to_builtin_pdf(out_docx, pdf_out)
            pa = audit_pdf_docx_parity(pdf_out, out_docx)
            self.assertFalse(pa["passed"])
            self.assertIn("[fig:missing_panel]", pa["unresolved_markers"])

        # Direct unit check for \SI formatting
        self.assertEqual(clean_plain_text(r"\SI{10}{\micro\metre\per\second}"), "10 μm/s")
        self.assertEqual(clean_plain_text(r"\SI[per-mode=symbol]{50}{\percent}"), "50%")


class TestP0_17LocalFileInclusionSecurity(unittest.TestCase):
    """P0 #17: Strict os.path.realpath containment blocking LFI in expand_tex_inputs & resolve_figure_path."""

    def test_expand_tex_inputs_blocks_traversal_absolute_and_symlink_escape(self):
        with tempfile.TemporaryDirectory() as outer:
            secret_file = os.path.join(outer, "secret_outside.txt")
            with open(secret_file, "w", encoding="utf-8") as fh:
                fh.write("TOP_SECRET_HOST_TOKEN_987654")

            proj_dir = os.path.join(outer, "project")
            ch_dir = os.path.join(proj_dir, "chapters")
            os.makedirs(ch_dir, exist_ok=True)
            with open(os.path.join(ch_dir, "valid.tex"), "w", encoding="utf-8") as fh:
                fh.write("SAFE_CHAPTER_CONTENT")

            symlink_tex = os.path.join(proj_dir, "evil_link.tex")
            os.symlink(secret_file, symlink_tex)

            mal_tex = (
                "\\documentclass{article}\n"
                "\\begin{document}\n"
                "\\input{chapters/valid}\n"
                "\\input{../secret_outside.txt}\n"
                f"\\input{{{secret_file}}}\n"
                "\\input{evil_link.tex}\n"
                "\\end{document}\n"
            )
            expanded = expand_tex_inputs(mal_tex, proj_dir, proj_dir)
            self.assertIn("SAFE_CHAPTER_CONTENT", expanded)
            self.assertNotIn("TOP_SECRET_HOST_TOKEN_987654", expanded)

            # End-to-end compile_overleaf_docx must NOT embed host secret
            main_tex = os.path.join(proj_dir, "main.tex")
            with open(main_tex, "w", encoding="utf-8") as fh:
                fh.write(mal_tex)
            out_docx = os.path.join(outer, "safe.docx")
            compile_overleaf_docx(main_tex, out_docx)
            with zipfile.ZipFile(out_docx, "r") as zf:
                xml_txt = zf.read("word/document.xml").decode("utf-8", errors="ignore")
            self.assertIn("SAFE_CHAPTER_CONTENT", xml_txt)
            self.assertNotIn("TOP_SECRET_HOST_TOKEN_987654", xml_txt)

    def test_resolve_figure_path_blocks_traversal_absolute_symlink_and_graphicspath_escape(self):
        with tempfile.TemporaryDirectory() as outer:
            outside_png = _make_png(os.path.join(outer, "outside_secret.png"), color=(220, 38, 38))
            proj_dir = os.path.join(outer, "project")
            fig_dir = os.path.join(proj_dir, "figures")
            inside_png = _make_png(os.path.join(fig_dir, "inside_ok.png"), color=(22, 163, 74))

            evil_link = os.path.join(fig_dir, "symlink_escape.png")
            os.symlink(outside_png, evil_link)

            builder = DocxBuilder(
                title="LFI Guard",
                project_root=proj_dir,
                graphics_paths=["figures/", "../"],
            )
            try:
                # Valid in-root figure resolves
                self.assertEqual(
                    os.path.realpath(builder.resolve_figure_path("figures/inside_ok.png")),
                    os.path.realpath(inside_png),
                )
                # ../ traversal blocked
                self.assertIsNone(builder.resolve_figure_path("../outside_secret.png"))
                # Absolute path outside root blocked
                self.assertIsNone(builder.resolve_figure_path(outside_png))
                # Symlink escape blocked
                self.assertIsNone(builder.resolve_figure_path("figures/symlink_escape.png"))
                # Out-of-root \graphicspath entry blocked
                self.assertIsNone(builder.resolve_figure_path("outside_secret.png"))
            finally:
                builder.cleanup()


class TestP0_18HonestBuiltinAndCompilerHardening(unittest.TestCase):
    """P0 #18: Honest builtin non-certification, tectonic --only-cached, isolated discovery,
    bibtex fallback, strict undef ref/cite gate, LOF/LOT fallback, multi-\\includegraphics.
    """

    def test_builtin_embeds_images_and_never_certifies_visual_math_or_dropped_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            img_p = _make_png(os.path.join(tmp, "figures", "roc.png"))
            tex_p = os.path.join(tmp, "study.tex")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(
                    "\\documentclass{article}\n"
                    "\\usepackage{graphicx,amsmath}\n"
                    "\\begin{document}\n"
                    "\\section{Results}\n"
                    "Figure~\\ref{fig:roc} illustrates the ROC curve and Equation~\\eqref{eq:f1} gives F1.\n"
                    "\\begin{equation}\\label{eq:f1}\n"
                    "  F_1 = \\frac{2 \\cdot TP}{2 \\cdot TP + FP + FN}\n"
                    "\\end{equation}\n"
                    "\\begin{figure}[htbp]\n"
                    "  \\includegraphics{figures/roc.png}\n"
                    "  \\caption{ROC Curve}\n"
                    "  \\label{fig:roc}\n"
                    "\\end{figure}\n"
                    "\\end{document}\n"
                )
            out_dir = os.path.join(tmp, "dual")
            summary = dual_compile_and_certify(tex_p, out_dir, stem="study", pdf_engine="builtin")
            self.assertEqual(summary["pdf_engine_used"], "builtin")
            self.assertEqual(summary["parity_tier"], "text_only_fallback")
            self.assertFalse(summary["certified"])
            self.assertIn("flattened_omml_math", summary["degraded_features"])
            self.assertTrue(summary["certification_reason"])
            # Real PNG image WAS embedded in the built-in PDF
            self.assertGreaterEqual(summary["pdf_compile"]["pdf_images"], 1)
            self.assertGreaterEqual(summary["parity_audit"]["pdf_images"], 1)

            # Explicit dropped-image check: embed_images=False produces pdf_images=0 vs docx_images=1 -> FAIL
            no_img_pdf = os.path.join(tmp, "no_img.pdf")
            bi = render_docx_to_builtin_pdf(
                os.path.join(out_dir, "study.docx"),
                no_img_pdf,
                embed_images=False,
            )
            self.assertEqual(bi["pdf_images"], 0)
            self.assertEqual(bi["dropped_images"], 1)
            pa_drop = audit_pdf_docx_parity(
                no_img_pdf,
                os.path.join(out_dir, "study.docx"),
                pdf_engine_used="builtin",
            )
            self.assertFalse(pa_drop["passed"])
            self.assertEqual(pa_drop["parity_tier"], "text_only_fallback")
            self.assertIn("dropped_images", pa_drop["degraded_features"])

    def test_tectonic_air_gapped_passes_only_cached_and_isolated_discovery_ignores_home_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = os.path.join(tmp, "home")
            home_bundle = os.path.join(fake_home, ".local", "share", "multi-writer", "tex_bundle")
            os.makedirs(home_bundle, exist_ok=True)
            fake_home_tec = os.path.join(home_bundle, "tectonic")
            with open(fake_home_tec, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nexit 0\n")

            iso_env = {
                "PATH": "",
                "HOME": fake_home,
                "USERPROFILE": fake_home,
                "LOCALAPPDATA": os.path.join(tmp, "empty_la"),
                "ProgramFiles": os.path.join(tmp, "empty_pf"),
                "ProgramFiles(x86)": os.path.join(tmp, "empty_pf86"),
                "MULTIWRITER_TEX_BUNDLE": "",
            }
            with mock.patch.dict(os.environ, iso_env, clear=False):
                info = discover_tex_engines(search_path="")
            self.assertIsNone(info["bundled_tectonic"], "search_path='' must NOT leak ~/.local/share/multi-writer/tex_bundle")
            self.assertIsNone(info["tectonic"])
            self.assertEqual(info["recommended_mode"], "builtin")

            # Tectonic air_gapped=True passes --only-cached
            tex_p = os.path.join(tmp, "air.tex")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write("\\documentclass{article}\\begin{document}Air-gapped\\end{document}\n")
            captured = []

            def _fake_run(cmd, **kwargs):
                captured.append(cmd)
                m = mock.MagicMock()
                m.returncode = 0
                return m

            fake_engines = {
                "has_native_tex": True,
                "has_libreoffice": False,
                "tectonic": "/opt/fake/tectonic",
                "latexmk": None,
                "pdflatex": None,
                "xelatex": None,
                "lualatex": None,
                "bibtex": None,
                "biber": None,
                "makeindex": None,
            }
            with mock.patch("multiwriter.compiler.discover_tex_engines", return_value=fake_engines), \
                 mock.patch("multiwriter.compiler.subprocess.run", side_effect=_fake_run):
                compile_overleaf_pdf(tex_p, os.path.join(tmp, "air.pdf"), pdf_engine="tectonic", air_gapped=True)
            self.assertEqual(len(captured), 1)
            self.assertIn("--only-cached", captured[0])

    def test_pdflatex_fallback_invokes_bibtex_and_strict_undef_refs_cites_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            tex_p = os.path.join(tmp, "bibtest.tex")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(
                    "\\documentclass{article}\n"
                    "\\begin{document}\n"
                    "Ref \\cite{smith2025}.\n"
                    "\\bibliographystyle{plain}\n"
                    "\\bibliography{refs}\n"
                    "\\end{document}\n"
                )
            calls = []

            def _fake_run(cmd, cwd=None, **kwargs):
                calls.append(cmd)
                if cwd and os.path.basename(cmd[0]) == "pdflatex":
                    aux_p = os.path.join(cwd, "bibtest.aux")
                    with open(aux_p, "w", encoding="utf-8") as af:
                        af.write("\\citation{smith2025}\n\\bibdata{refs}\n")
                    log_p = os.path.join(cwd, "bibtest.log")
                    with open(log_p, "w", encoding="utf-8") as lf:
                        lf.write("LaTeX Warning: Reference `fig:missing' on page 1 undefined.\n")
                    pdf_p = os.path.join(cwd, "bibtest.pdf")
                    with open(pdf_p, "wb") as pf:
                        pf.write(b"%PDF-1.4\n" + b"0" * 1200)
                m = mock.MagicMock()
                m.returncode = 0
                return m

            fake_engines = {
                "has_native_tex": True,
                "has_libreoffice": False,
                "tectonic": None,
                "latexmk": None,
                "pdflatex": "/usr/bin/pdflatex",
                "xelatex": None,
                "lualatex": None,
                "bibtex": "/usr/bin/bibtex",
                "biber": None,
                "makeindex": None,
            }
            with mock.patch("multiwriter.compiler.discover_tex_engines", return_value=fake_engines), \
                 mock.patch("multiwriter.compiler.subprocess.run", side_effect=_fake_run):
                res = compile_overleaf_pdf(tex_p, os.path.join(tmp, "bibtest.pdf"), pdf_engine="latex")

            called_bins = [os.path.basename(c[0]) for c in calls]
            self.assertIn("bibtex", called_bins, f"Expected bibtex invocation in pdflatex fallback: {called_bins}")
            # Undefined ref MUST fail strict pdf_compile passed!
            self.assertEqual(res["undefined_refs"], 1)
            self.assertFalse(res["passed"])

    def test_lof_lot_fallback_without_aux_and_multiple_includegraphics_per_paragraph(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_png(os.path.join(tmp, "img1.png"), color=(10, 20, 30))
            _make_png(os.path.join(tmp, "img2.png"), color=(40, 50, 60))
            tex_p = os.path.join(tmp, "lof_multi.tex")
            out_docx = os.path.join(tmp, "lof_multi.docx")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(
                    "\\documentclass{article}\n"
                    "\\usepackage{graphicx}\n"
                    "\\begin{document}\n"
                    "\\listoffigures\n"
                    "\\listoftables\n"
                    "\\section{Media}\n"
                    "Inline pair \\includegraphics{img1.png} and \\includegraphics{img2.png} in one paragraph.\n"
                    "\\begin{figure*}[htbp]\n"
                    "  \\includegraphics{img1.png}\n"
                    "  \\caption{Two-Column Starred Figure}\n"
                    "  \\label{fig:star}\n"
                    "\\end{figure*}\n"
                    "\\begin{table*}[htbp]\n"
                    "  \\caption{Two-Column Starred Table}\n"
                    "  \\label{tab:star}\n"
                    "  \\begin{tabular}{l r}\n"
                    "    \\toprule\n"
                    "    A & B \\\\\n"
                    "    \\midrule\n"
                    "    1 & 2 \\\\\n"
                    "    \\bottomrule\n"
                    "  \\end{tabular}\n"
                    "\\end{table*}\n"
                    "\\end{document}\n"
                )
            res = compile_overleaf_docx(tex_p, out_docx)
            self.assertTrue(res["passed"])
            # 2 inline images + 1 figure* image = 3 embedded images
            self.assertEqual(res["stats"]["embedded_images"], 3)

            with zipfile.ZipFile(out_docx, "r") as zf:
                doc_xml = ET.fromstring(zf.read("word/document.xml"))
            full_txt = "".join(t.text or "" for t in doc_xml.findall(".//w:t", NS))
            self.assertIn("List of Figures", full_txt)
            self.assertIn("Two-Column Starred Figure", full_txt)
            self.assertIn("List of Tables", full_txt)
            self.assertIn("Two-Column Starred Table", full_txt)


class TestP0_19SeqFieldsAndCompileProjectRouting(unittest.TestCase):
    """P0 #19: Real Word SEQ Figure/Table OOXML fields + compile_project() routing fixes."""

    def test_word_captions_emit_real_seq_figure_and_seq_table_ooxml_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            _make_png(os.path.join(tmp, "panel.png"))
            tex_p = os.path.join(tmp, "seq.tex")
            out_docx = os.path.join(tmp, "seq.docx")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(
                    "\\documentclass{report}\n"
                    "\\usepackage{graphicx,booktabs}\n"
                    "\\begin{document}\n"
                    "\\listoffigures\n"
                    "\\listoftables\n"
                    "\\chapter{Results}\n"
                    "\\begin{figure}[htbp]\n"
                    "  \\includegraphics{panel.png}\n"
                    "  \\caption{Genome-wide recall distribution.}\n"
                    "  \\label{fig:dist}\n"
                    "\\end{figure}\n"
                    "\\begin{table}[htbp]\n"
                    "  \\caption{Caller accuracy summary.}\n"
                    "  \\label{tab:acc}\n"
                    "  \\begin{tabular}{l r}\n"
                    "    \\toprule\n"
                    "    Caller & Recall \\\\\n"
                    "    \\midrule\n"
                    "    Ensemble & 0.96 \\\\\n"
                    "    \\bottomrule\n"
                    "  \\end{tabular}\n"
                    "\\end{table}\n"
                    "\\end{document}\n"
                )
            res = compile_overleaf_docx(tex_p, out_docx)
            self.assertTrue(res["passed"])

            with zipfile.ZipFile(out_docx, "r") as zf:
                doc_xml = ET.fromstring(zf.read("word/document.xml"))

            instrs = [el.text or "" for el in doc_xml.findall(".//w:instrText", NS)]
            fld_simples = [el.attrib.get(f"{{{NS['w']}}}instr", "") for el in doc_xml.findall(".//w:fldSimple", NS)]
            joined_instr = "\n".join(instrs)
            joined_simple = "\n".join(fld_simples)
            self.assertNotIn(r'TOC \h \z \c "Figure"', joined_instr)
            self.assertNotIn(r'TOC \h \z \c "Table"', joined_instr)
            self.assertIn("PAGEREF", joined_simple)
            self.assertIn("fig_1_1", joined_simple)
            self.assertIn("tab_1_1", joined_simple)
            self.assertIn(r"SEQ Figure \* ARABIC \r 1", joined_instr)
            self.assertIn(r"SEQ Table \* ARABIC \r 1", joined_instr)

            # Cached visible text still reads "Figure 1.1: ..." and "Table 1.1: ..."
            full_txt = "".join(t.text or "" for t in doc_xml.findall(".//w:t", NS))
            self.assertIn("Figure 1.1: Genome-wide recall distribution.", full_txt)
            self.assertIn("Table 1.1: Caller accuracy summary.", full_txt)

            ox = audit_openxml_compliance(out_docx)
            self.assertTrue(ox["passed"], f"SEQ field DOCX failed OpenXML audit: {ox['findings']}")

    def test_compile_project_latex_docx_stages_assets_and_blocks_symlink_lfi(self):
        with tempfile.TemporaryDirectory() as outer:
            outside_secret = os.path.join(outer, "host_secret.tex")
            with open(outside_secret, "w", encoding="utf-8") as fh:
                fh.write("HOST_SECRET_SHOULD_NEVER_STAGE")

            proj_dir = os.path.join(outer, "LatexProj")
            proj = MultiWriterProject(proj_dir)
            proj.initialize_new(title="Thesis Stage Test", template="empty")
            _make_png(os.path.join(proj_dir, "figures", "fig_stage.png"))
            os.makedirs(os.path.join(proj_dir, "sections"), exist_ok=True)
            with open(os.path.join(proj_dir, "sections", "methods.tex"), "w", encoding="utf-8") as fh:
                fh.write("STAGED_SUBFILE_METHODS_TEXT")
            # Place a symlink inside project_dir pointing outside
            os.symlink(outside_secret, os.path.join(proj_dir, "sections", "evil.tex"))

            doc_item = proj.add_item("Main", item_type="text")
            proj.save_text(
                doc_item.id,
                "\\documentclass{article}\n"
                "\\usepackage{graphicx}\n"
                "\\begin{document}\n"
                "\\section{Methods}\n"
                "\\input{sections/methods}\n"
                "\\input{sections/evil}\n"
                "\\begin{figure}[htbp]\n"
                "  \\includegraphics{figures/fig_stage.png}\n"
                "  \\caption{Staged Project Figure}\n"
                "\\end{figure}\n"
                "\\end{document}\n",
            )
            proj.save()

            out_docx = os.path.join(outer, "compiled.docx")
            res = compile_project(proj, [doc_item.id], "docx", out_docx)
            self.assertTrue(res["passed"], f"LaTeX->DOCX compile failed: {res}")
            self.assertGreaterEqual(res["staged_assets"], 2)

            with zipfile.ZipFile(out_docx, "r") as zf:
                media = [n for n in zf.namelist() if n.startswith("word/media/")]
                xml_txt = zf.read("word/document.xml").decode("utf-8", errors="ignore")
            self.assertEqual(len(media), 1, "Project figure must be embedded via staged assets")
            self.assertIn("STAGED_SUBFILE_METHODS_TEXT", xml_txt)
            self.assertNotIn("HOST_SECRET_SHOULD_NEVER_STAGE", xml_txt)

    def test_compile_project_markdown_docx_resolves_citations_and_bibliography(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = MultiWriterProject(os.path.join(tmp, "MdProj"))
            proj.initialize_new(title="Markdown Ref Test", template="empty")
            ch1 = proj.add_item("Chapter 1", item_type="text")
            proj.save_text(ch1.id, "# Introduction\n\nEnsemble calling outperforms single callers [@smith2020].\n")
            proj.save()

            refs = ReferenceManager()
            refs.add(ReferenceItem(
                citekey="smith2020",
                title="Exome CNV Ensemble Methods",
                authors=["Smith, Jane"],
                year="2020",
                journal="Genome Medicine",
            ))

            out_docx = os.path.join(tmp, "md_refs.docx")
            res = compile_project(proj, [ch1.id], "docx", out_docx, ref_manager=refs)
            self.assertTrue(res["passed"])

            with zipfile.ZipFile(out_docx, "r") as zf:
                xml_txt = zf.read("word/document.xml").decode("utf-8", errors="ignore")
            self.assertNotIn("[@smith2020]", xml_txt)
            self.assertIn("Smith, 2020", xml_txt)
            self.assertIn("References", xml_txt)
            self.assertIn("Exome CNV Ensemble Methods", xml_txt)

    def test_compile_project_dual_parity_truthful_passed_and_typst_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = MultiWriterProject(os.path.join(tmp, "DualProj"))
            proj.initialize_new(title="Truthful Gate", template="empty")
            ch1 = proj.add_item("Chapter 1", item_type="text")
            proj.save_text(ch1.id, "# Intro\n\nSome prose.\n")
            proj.save()

            # 1. dual_parity MUST return passed=False when certified=False / pdf_passed=False
            fake_fail_report = {
                "certified": False,
                "certification_reason": "Built-in fallback dropped images",
                "pdf_compile": {"passed": False, "pdf_path": None},
                "openxml_audit": {"passed": True, "findings": []},
                "parity_audit": {"passed": False, "findings": ["Dropped image"]},
            }
            dual_out = os.path.join(tmp, "dual_fail")
            with mock.patch("multi_writer.export.dual_engine.dual_compile_and_certify", return_value=fake_fail_report):
                res = compile_project(proj, [ch1.id], "dual_parity", dual_out)
            self.assertFalse(res["passed"])
            self.assertFalse(res["certified"])
            self.assertFalse(res["pdf_passed"])

            # 2. typst MUST return passed=False if typst CLI returns non-zero exit code
            typ_out = os.path.join(tmp, "broken.typ")
            with mock.patch(
                "multi_writer.ui.compile_dialog.TypstExporter.export_typst",
                return_value={"typ_path": typ_out, "pdf_path": None, "compiled": False, "returncode": 1, "stderr": "syntax error"},
            ):
                with open(typ_out, "w", encoding="utf-8") as fh:
                    fh.write("invalid typst")
                res_typ = compile_project(proj, [ch1.id], "typst", typ_out, typst_compile_pdf=True)
            self.assertFalse(res_typ["passed"])

    def test_compile_project_epub_executes_quarto_once_and_converts_latex_for_all_non_tex_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = MultiWriterProject(os.path.join(tmp, "QuartoEpubProj"))
            proj.initialize_new(title="Single Exec Book", template="empty")
            counter_file = os.path.join(tmp, "exec_count.txt")
            ch1 = proj.add_item("Chapter 1", item_type="text")
            proj.save_text(
                ch1.id,
                "# Chapter 1\n\n"
                "```{python}\n"
                f"with open({counter_file!r}, 'a', encoding='utf-8') as f:\n"
                "    f.write('1\\n')\n"
                "print('CHUNK_VALUE_99')\n"
                "```\n",
            )
            proj.save()

            epub_out = os.path.join(tmp, "book.epub")
            res_ep = compile_project(
                proj, [ch1.id], "epub", epub_out, execute_quarto_chunks=True
            )
            self.assertTrue(res_ep["passed"])
            self.assertTrue(res_ep["quarto_chunks_executed"])
            with open(counter_file, "r", encoding="utf-8") as fh:
                lines = [ln.strip() for ln in fh if ln.strip()]
            self.assertEqual(len(lines), 1, f"EPUB must execute Quarto chunk ONCE, ran {len(lines)} times")

            # Raw LaTeX chapters must convert cleanly (zero \documentclass leakage) in epub, beamer, reveal_html, fountain_pdf
            tex_ch1 = proj.add_item("LaTeX 1", item_type="text")
            tex_ch2 = proj.add_item("LaTeX 2", item_type="text")
            proj.save_text(
                tex_ch1.id,
                "\\documentclass{article}\n\\begin{document}\n\\section{First}\nHello LaTeX world.\n\\end{document}\n",
            )
            proj.save_text(
                tex_ch2.id,
                "\\documentclass{article}\n\\begin{document}\n\\section{Second}\nSecond chapter body.\n\\end{document}\n",
            )
            proj.save()

            # 1. Multi-chapter LaTeX compile -> single \documentclass, zero double-preamble
            merged_tex = os.path.join(tmp, "merged.tex")
            res_tex = compile_project(proj, [tex_ch1.id, tex_ch2.id], "latex", merged_tex)
            self.assertTrue(res_tex["passed"])
            with open(merged_tex, "r", encoding="utf-8") as fh:
                merged_src = fh.read()
            self.assertEqual(merged_src.count(r"\documentclass"), 1)
            self.assertEqual(merged_src.count(r"\begin{document}"), 1)
            self.assertIn(r"\section{First}", merged_src)
            self.assertIn(r"\section{Second}", merged_src)

            # 2. EPUB from LaTeX -> zero raw \documentclass in OEBPS XHTML
            epub_tex_out = os.path.join(tmp, "from_tex.epub")
            res_ep2 = compile_project(proj, [tex_ch1.id], "epub", epub_tex_out)
            self.assertTrue(res_ep2["passed"])
            with zipfile.ZipFile(epub_tex_out, "r") as zf:
                xhtml_blob = "\n".join(
                    zf.read(n).decode("utf-8", errors="ignore")
                    for n in zf.namelist()
                    if n.endswith(".xhtml")
                )
            self.assertNotIn(r"\documentclass", xhtml_blob)
            xhtml_plain = re.sub(r"<[^>]+>", "", xhtml_blob)
            self.assertIn("Hello LaTeX world", xhtml_plain)

            # 3. Reveal HTML & Beamer & Fountain PDF from LaTeX -> zero raw \documentclass leakage
            rev_out = os.path.join(tmp, "from_tex_reveal.html")
            compile_project(proj, [tex_ch1.id], "reveal_html", rev_out)
            with open(rev_out, "r", encoding="utf-8") as fh:
                rev_txt = fh.read()
            self.assertNotIn(r"\documentclass", rev_txt)
            self.assertIn("Hello LaTeX world", rev_txt)

            beamer_out = os.path.join(tmp, "from_tex_beamer.tex")
            compile_project(proj, [tex_ch1.id], "beamer", beamer_out)
            with open(beamer_out, "r", encoding="utf-8") as fh:
                b_txt = fh.read()
            self.assertEqual(b_txt.count(r"\documentclass"), 1)
            self.assertIn("{beamer}", b_txt)

            fnt_out = os.path.join(tmp, "from_tex_fountain.pdf")
            compile_project(proj, [tex_ch1.id], "fountain_pdf", fnt_out)
            fnt_text = "\n".join((p.extract_text() or "") for p in PdfReader(fnt_out).pages)
            self.assertNotIn(r"\documentclass", fnt_text)

            # 4. Single LaTeX chapter without \documentclass still compiles as LaTeX cleanly
            frag_ch = proj.add_item("Fragment", item_type="text")
            proj.save_text(frag_ch.id, "\\chapter{Methods}\nWe evaluated 505 samples.\n")
            proj.save()
            frag_tex = os.path.join(tmp, "frag.tex")
            res_frag = compile_project(proj, [frag_ch.id], "latex", frag_tex)
            self.assertTrue(res_frag["passed"])
            with open(frag_tex, "r", encoding="utf-8") as fh:
                frag_src = fh.read()
            self.assertIn(r"\documentclass", frag_src)
            self.assertIn(r"\chapter{Methods}", frag_src)


class TestP1HardeningRasterizerTikzOmmlAndLatexEditor(unittest.TestCase):
    """P1 hardening: rasterizer discovery/sibling fallback, honest TikZ placeholder,
    complete OMML _BB/_CAL/\\operatorname*/\\tag, LaTeX editor diagnostics/compiler/table corrector.
    """

    def test_rasterizer_discovery_gswin_pdftoppm_and_sibling_png_fallback(self):
        # Verify Windows gswin64c / gswin32c / pdftoppm discovery
        with mock.patch.dict(os.environ, {"PATH": "/fake/bin"}, clear=False), \
             mock.patch("multiwriter.docx_engine.builder.shutil.which", side_effect=lambda name, path=None: "/fake/bin/gswin64c.exe" if name == "gswin64c" else None):
            r_name, r_bin = _discover_pdf_rasterizer()
            self.assertEqual(r_name, "gswin64c")
            self.assertEqual(r_bin, "/fake/bin/gswin64c.exe")

        with mock.patch.dict(os.environ, {"PATH": "/fake/bin"}, clear=False), \
             mock.patch("multiwriter.parser.tikz_renderer.shutil.which", side_effect=lambda name, path=None: "/fake/bin/gswin32c.exe" if name == "gswin32c" else None):
            _, _, tr_name, tr_bin = _discover_tikz_tools()
            self.assertEqual(tr_name, "gswin32c")
            self.assertEqual(tr_bin, "/fake/bin/gswin32c.exe")

        # When NO PDF rasterizer is installed, resolve_figure_path() prefers sibling .png over .pdf!
        with tempfile.TemporaryDirectory() as tmp:
            pdf_fig = os.path.join(tmp, "chart.pdf")
            with open(pdf_fig, "wb") as fh:
                fh.write(b"%PDF-1.4\n%%EOF\n")
            png_fig = _make_png(os.path.join(tmp, "chart.png"))

            builder = DocxBuilder(title="Fallback", project_root=tmp)
            try:
                with mock.patch.dict(os.environ, {"PATH": ""}, clear=False):
                    resolved_noext = builder.resolve_figure_path("chart")
                    resolved_pdf = builder.resolve_figure_path("chart.pdf")
                self.assertEqual(os.path.realpath(resolved_noext), os.path.realpath(png_fig))
                self.assertEqual(os.path.realpath(resolved_pdf), os.path.realpath(png_fig))
            finally:
                builder.cleanup()

    def test_tikz_fallback_has_no_fabricated_synthetic_curve_and_renders_honest_placeholder(self):
        src = inspect.getsource(render_tikz_fallback_png)
        self.assertNotIn("0.18 + 0.65", src, "Fabricated PGFPlots curve formula must be removed!")
        self.assertNotIn("frac_x ** 0.75", src, "Fabricated PGFPlots curve formula must be removed!")
        self.assertIn("TikZ/PGFPlots diagram (TeX engine required)", src)

        pgf_code = r"""
\begin{tikzpicture}
  \begin{axis}[title={Real Sensitivity Curve}, xlabel={Threshold}, ylabel={Recall}]
    \addplot coordinates {(0,0) (0.5,0.8) (1,1)};
  \end{axis}
\end{tikzpicture}
"""
        with tempfile.TemporaryDirectory() as tmp:
            out_png = os.path.join(tmp, "honest_pgf.png")
            render_tikz_fallback_png(pgf_code, out_png, dpi=300)
            self.assertTrue(os.path.isfile(out_png))
            with Image.open(out_png) as im:
                self.assertGreater(im.width, 400)
                self.assertGreater(im.height, 200)

    def test_omml_complete_bb_cal_operatorname_star_and_tag_preservation(self):
        # All 26 uppercase letters present in _BB and _CAL
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            self.assertIn(ch, _BB)
            self.assertNotEqual(_BB[ch], ch)
            self.assertIn(ch, _CAL)
            self.assertNotEqual(_CAL[ch], ch)

        # \mathcal{X}, \mathbb{F}, and \operatorname*{argmax}_{x} (no leaked '*'!)
        om_paras = latex_equation_to_omml_paras(r"\hat{x} = \operatorname*{argmax}_{x \in \mathcal{X}} \mathbb{F}(x)")
        self.assertEqual(len(om_paras), 1)
        texts = [t.text for t in om_paras[0].findall(f".//{{{OMML_NS}}}t") if t.text is not None]
        self.assertIn("argmax", texts)
        self.assertIn("𝒳", texts)
        self.assertIn("𝔽", texts)
        self.assertNotIn("*", texts)
        self.assertIsNotNone(om_paras[0].find(f".//{{{OMML_NS}}}limLow"))

        # \tag{S1} and \tag*{[A]} extraction and preservation in DOCX
        self.assertEqual(extract_equation_tag(r"E = mc^2 \tag{S1}"), ("S1", False))
        self.assertEqual(extract_equation_tag(r"E = mc^2 \tag*{[A]}"), ("[A]", True))

        with tempfile.TemporaryDirectory() as tmp:
            tex_p = os.path.join(tmp, "tags.tex")
            out_docx = os.path.join(tmp, "tags.docx")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(
                    "\\documentclass{article}\n\\usepackage{amsmath}\n\\begin{document}\n"
                    "\\begin{equation} E = mc^2 \\tag{S1} \\end{equation}\n"
                    "\\begin{equation*} F = ma \\tag*{[A]} \\end{equation*}\n"
                    "\\end{document}\n"
                )
            compile_overleaf_docx(tex_p, out_docx)
            with zipfile.ZipFile(out_docx, "r") as zf:
                doc_xml = ET.fromstring(zf.read("word/document.xml"))
            full_txt = "".join(t.text or "" for t in doc_xml.findall(".//w:t", NS))
            self.assertIn("(S1)", full_txt)
            self.assertIn("[A]", full_txt)

    def test_latex_editor_engine_priority_airgap_multipass_diagnostics_and_table_corrector(self):
        # 1. Engine priority aligned with compiler.py (pdflatex before tectonic)
        self.assertLess(
            OfflinePDFCompiler.SUPPORTED_ENGINES.index("pdflatex"),
            OfflinePDFCompiler.SUPPORTED_ENGINES.index("tectonic"),
        )

        # 2. OfflinePDFCompiler: tectonic air_gapped=True passes --only-cached
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(OfflinePDFCompiler, "detect_available_engines", return_value=["tectonic"]), \
                 mock.patch.object(OfflinePDFCompiler, "resolve_engine_path", return_value="/opt/tectonic"), \
                 mock.patch("multi_writer.editors.latex_editor.subprocess.run") as mock_run:
                mock_run.return_value.returncode = 0
                mock_run.return_value.stdout = ""
                OfflinePDFCompiler.compile(
                    "\\documentclass{article}\\begin{document}Hi\\end{document}",
                    engine="tectonic",
                    output_dir=td,
                    air_gapped=True,
                )
                cmd = mock_run.call_args[0][0]
                self.assertIn("--only-cached", cmd)

        # 3. OfflinePDFCompiler: 2-pass + bibtex + project_dir asset staging
        with tempfile.TemporaryDirectory() as td:
            proj_d = os.path.join(td, "proj")
            out_d = os.path.join(td, "build")
            os.makedirs(os.path.join(proj_d, "chapters"), exist_ok=True)
            with open(os.path.join(proj_d, "chapters", "ch1.tex"), "w", encoding="utf-8") as fh:
                fh.write("Chapter body")

            run_cmds = []

            def _fake_compile_run(cmd, cwd=None, **kwargs):
                run_cmds.append(cmd)
                if cwd and os.path.basename(cmd[0]) == "pdflatex":
                    with open(os.path.join(cwd, "paper.aux"), "w", encoding="utf-8") as af:
                        af.write("\\citation{smith2025}\n\\bibdata{refs}\n")
                m = mock.MagicMock()
                m.returncode = 0
                m.stdout = ""
                return m

            with mock.patch.object(OfflinePDFCompiler, "detect_available_engines", return_value=["pdflatex"]), \
                 mock.patch.object(OfflinePDFCompiler, "resolve_engine_path", return_value="/usr/bin/pdflatex"), \
                 mock.patch("multi_writer.editors.latex_editor.shutil.which", side_effect=lambda x: f"/usr/bin/{x}" if x in ("pdflatex", "bibtex") else None), \
                 mock.patch("multi_writer.editors.latex_editor.subprocess.run", side_effect=_fake_compile_run):
                OfflinePDFCompiler.compile(
                    "\\documentclass{article}\\begin{document}\\input{chapters/ch1}\\cite{smith2025}\\end{document}",
                    engine="pdflatex",
                    output_dir=out_d,
                    job_name="paper",
                    project_dir=proj_d,
                )
            self.assertTrue(os.path.isfile(os.path.join(out_d, "chapters", "ch1.tex")))
            bins = [os.path.basename(c[0]) for c in run_cmds]
            self.assertEqual(bins.count("pdflatex"), 3, f"Expected pass1 + bibtex + 2 passes, got {bins}")
            self.assertIn("bibtex", bins)

        # 4. LaTeXDiagnosticsEngine ignores verbatim / lstlisting / \verb payloads
        tex_verb = (
            "\\documentclass{article}\n"
            "\\usepackage{listings}\n"
            "\\begin{document}\n"
            "Inline code \\verb|{ unbalanced $ \\cite{fake1} \\ref{fake2} \\end{bogus}| ok.\n"
            "\\begin{verbatim}\n"
            "if (a) { printf(\"$$ \\cite{nope} \\ref{nope2} \\begin{fake}\");\n"
            "\\end{verbatim}\n"
            "\\begin{lstlisting}[language=Python]\n"
            "d = {'unclosed': [1, 2 # \\cite{fake3} }\n"
            "\\end{lstlisting}\n"
            "\\end{document}\n"
        )
        issues = LaTeXDiagnosticsEngine.diagnose(tex_verb, bib_keys=[])
        self.assertEqual(issues, [], f"Verbatim/lstlisting/\\verb triggered false diagnostics: {issues}")

        # 5. TableCorrectionEngine handles \&, \multicolumn, \multirow, tabularx, longtable
        raw_complex = (
            "\\begin{tabularx}{\\textwidth}{l X r}\n"
            "\\toprule\n"
            "Dept & \\multicolumn{2}{c}{Q1 \\& Q2 Metrics} \\\\\n"
            "\\cmidrule(lr){2-3}\n"
            "\\multirow{2}{*}{R\\&D} & Recall & 0.95 \\\\\n"
            " & Precision & 0.91 \\\\\n"
            "\\bottomrule\n"
            "\\end{tabularx}\n"
        )
        corrected_tx = TableCorrectionEngine.correct_table(raw_complex, use_booktabs=True)
        self.assertIn(r"\begin{tabularx}{\textwidth}{l X r}", corrected_tx)
        self.assertIn(r"\multirow{2}{*}{R\&D} & Recall & 0.95 \\", corrected_tx)
        # \multicolumn{2}{c}{...} row must NOT get a bogus trailing '& ' cell!
        self.assertIn(r"Dept & \multicolumn{2}{c}{Q1 \& Q2 Metrics} \\", corrected_tx)
        self.assertNotIn(r"\multicolumn{2}{c}{Q1 \& Q2 Metrics} &", corrected_tx)
        self.assertIn(r"\cmidrule(lr){2-3}", corrected_tx)

        raw_lt = (
            "\\begin{longtable}{l r}\n"
            "\\caption{Long Metrics}\\label{tab:long} \\\\\n"
            "Item & Count \\\\\n"
            "Alpha \\& Beta & 42 \\\\\n"
            "\\end{longtable}\n"
        )
        corrected_lt = TableCorrectionEngine.correct_table(raw_lt, use_booktabs=True)
        self.assertIn(r"\begin{longtable}{l r}", corrected_lt)
        self.assertNotIn(r"\begin{table}", corrected_lt)
        self.assertIn(r"Alpha \& Beta & 42 \\", corrected_lt)

    def test_tex_file_path_stages_sibling_assets_skips_stale_artifacts_and_blocks_escapes(self):
        """Regression (#213/#214): passing a .tex file stages sibling figures/, .bib, .sty,
        and \\input{} subfiles cleanly into compile_overleaf_pdf()'s sandbox while skipping
        stale build artifacts (.aux, .bbl, .pdf, .docx, .synctex.gz), .git/__pycache__, and
        blocking escaping/cyclic symlinks without recursing into a nested work_dir.
        """
        with tempfile.TemporaryDirectory() as outer:
            outside_secret = os.path.join(outer, "host_secret.tex")
            with open(outside_secret, "w", encoding="utf-8") as fh:
                fh.write("HOST_SECRET_SHOULD_NEVER_STAGE")
            outside_dir = os.path.join(outer, "outside_assets")
            _make_png(os.path.join(outside_dir, "secret.png"), color=(220, 38, 38))

            proj_dir = os.path.join(outer, "manuscript")
            fig_dir = os.path.join(proj_dir, "figures")
            sec_dir = os.path.join(proj_dir, "sections")
            os.makedirs(fig_dir, exist_ok=True)
            os.makedirs(sec_dir, exist_ok=True)

            fig1_png = _make_png(os.path.join(fig_dir, "fig1.png"), color=(30, 58, 138))
            fig2_pdf = os.path.join(fig_dir, "fig2.pdf")
            with open(fig2_pdf, "wb") as fh:
                fh.write(b"%PDF-1.4\n%%EOF\n")
            with open(os.path.join(sec_dir, "intro.tex"), "w", encoding="utf-8") as fh:
                fh.write("Introduction subfile body citing \\cite{smith2025}.\n")
            with open(os.path.join(proj_dir, "refs.bib"), "w", encoding="utf-8") as fh:
                fh.write(
                    "@article{smith2025,\n"
                    "  author = {Smith, Jane},\n"
                    "  title = {Exome CNV Consensus},\n"
                    "  journal = {Bioinformatics},\n"
                    "  year = {2025}\n"
                    "}\n"
                )
            with open(os.path.join(proj_dir, "custom.sty"), "w", encoding="utf-8") as fh:
                fh.write("\\ProvidesPackage{custom}\n")

            paper_tex = os.path.join(proj_dir, "paper.tex")
            with open(paper_tex, "w", encoding="utf-8") as fh:
                fh.write(
                    "\\documentclass{article}\n"
                    "\\usepackage{graphicx}\n"
                    "\\begin{document}\n"
                    "\\input{sections/intro}\n"
                    "\\begin{figure}[h]\\includegraphics[width=0.5\\textwidth]{figures/fig1.png}\\end{figure}\n"
                    "\\bibliographystyle{plain}\n"
                    "\\bibliography{refs}\n"
                    "\\end{document}\n"
                )

            # Stale build artifacts that MUST NOT be staged
            stale_files = [
                "paper.aux",
                "paper.bbl",
                "paper.blg",
                "paper.fls",
                "paper.fdb_latexmk",
                "paper.log",
                "paper.out",
                "paper.toc",
                "paper.lof",
                "paper.lot",
                "paper.pdf",
                "stale_prev.pdf",
                "paper.docx",
                "paper.synctex.gz",
            ]
            for sf in stale_files:
                with open(os.path.join(proj_dir, sf), "wb") as fh:
                    fh.write(b"stale artifact payload")

            # Ignored VCS / cache directories
            os.makedirs(os.path.join(proj_dir, ".git"), exist_ok=True)
            with open(os.path.join(proj_dir, ".git", "config"), "w", encoding="utf-8") as fh:
                fh.write("[core]\n")
            os.makedirs(os.path.join(proj_dir, "__pycache__"), exist_ok=True)
            with open(os.path.join(proj_dir, "__pycache__", "mod.pyc"), "wb") as fh:
                fh.write(b"\x00\x00")

            # Safe intra-project symlink (MUST stage) vs escaping & cyclic symlinks (MUST block)
            os.symlink(fig1_png, os.path.join(fig_dir, "fig1_alias.png"))
            os.symlink(outside_secret, os.path.join(proj_dir, "evil_escape.tex"))
            os.symlink(outside_dir, os.path.join(proj_dir, "evil_dir"))
            os.symlink(proj_dir, os.path.join(sec_dir, "loop_parent"))

            # Put work_dir INSIDE proj_dir to verify nested build_root never recurses infinitely
            work_dir = os.path.join(proj_dir, "_nested_build_work")
            out_pdf = os.path.join(outer, "paper_out.pdf")

            fake_engines = {
                "has_native_tex": True,
                "has_libreoffice": False,
                "tectonic": None,
                "latexmk": "/usr/bin/latexmk",
                "pdflatex": "/usr/bin/pdflatex",
                "xelatex": None,
                "lualatex": None,
                "bibtex": "/usr/bin/bibtex",
                "biber": None,
                "makeindex": None,
            }
            captured_cwds = []

            def _fake_run(cmd, cwd=None, **kwargs):
                captured_cwds.append(cwd)
                m = mock.MagicMock()
                m.returncode = 0
                return m

            with mock.patch("multiwriter.compiler.discover_tex_engines", return_value=fake_engines), \
                 mock.patch("multiwriter.compiler.subprocess.run", side_effect=_fake_run):
                compile_overleaf_pdf(paper_tex, out_pdf, work_dir=work_dir, pdf_engine="latex")

            src_dir = os.path.join(work_dir, "src")
            self.assertEqual(captured_cwds, [src_dir])

            # Required project assets staged cleanly
            self.assertTrue(os.path.isfile(os.path.join(src_dir, "paper.tex")))
            self.assertTrue(os.path.isfile(os.path.join(src_dir, "figures", "fig1.png")))
            self.assertTrue(os.path.isfile(os.path.join(src_dir, "figures", "fig2.pdf")))
            self.assertTrue(os.path.isfile(os.path.join(src_dir, "figures", "fig1_alias.png")))
            self.assertFalse(os.path.islink(os.path.join(src_dir, "figures", "fig1_alias.png")))
            self.assertTrue(os.path.isfile(os.path.join(src_dir, "refs.bib")))
            self.assertTrue(os.path.isfile(os.path.join(src_dir, "custom.sty")))
            self.assertTrue(os.path.isfile(os.path.join(src_dir, "sections", "intro.tex")))

            # Stale artifacts strictly skipped
            for sf in stale_files:
                self.assertFalse(
                    os.path.exists(os.path.join(src_dir, sf)),
                    f"Stale build artifact should have been skipped: {sf}",
                )

            # VCS/cache dirs, nested work_dir, and escaping/cyclic symlinks strictly blocked
            self.assertFalse(os.path.exists(os.path.join(src_dir, ".git")))
            self.assertFalse(os.path.exists(os.path.join(src_dir, "__pycache__")))
            self.assertFalse(os.path.exists(os.path.join(src_dir, "_nested_build_work")))
            self.assertFalse(os.path.exists(os.path.join(src_dir, "evil_escape.tex")))
            self.assertFalse(os.path.exists(os.path.join(src_dir, "evil_dir")))
            self.assertFalse(os.path.exists(os.path.join(src_dir, "sections", "loop_parent")))

            # Live end-to-end compile check: run real TeX when a runnable TeX engine is available,
            # or verify clean bare-PATH builtin/docx-exact fallback when ZERO TeX engine exists.
            live_engines = discover_tex_engines()
            has_runnable_tex = bool(
                live_engines.get("pdflatex")
                or live_engines.get("tectonic")
                or live_engines.get("xelatex")
                or live_engines.get("lualatex")
            )
            live_pdf = os.path.join(outer, "live_paper.pdf")
            if has_runnable_tex:
                live_res = compile_overleaf_pdf(paper_tex, live_pdf, timeout_sec=60)
                self.assertTrue(live_res["passed"], f"Live file-path TeX compile failed: {live_res}")
                self.assertEqual(live_res["latex_errors"], 0)
                self.assertEqual(live_res["undefined_cites"], 0)
                self.assertTrue(os.path.isfile(live_pdf))
                pdf_text = "\n".join((p.extract_text() or "") for p in PdfReader(live_pdf).pages)
                self.assertIn("exome cnv consensus", pdf_text.lower())
                self.assertIn("jane smith", pdf_text.lower())
            else:
                self.assertIsNone(live_engines.get("latexmk"))
                self.assertFalse(live_engines.get("has_native_tex"))
                live_res = compile_overleaf_pdf(paper_tex, live_pdf, timeout_sec=60)
                self.assertTrue(live_res["passed"], f"Bare-PATH fallback compile failed: {live_res}")
                self.assertEqual(live_res["returncode"], 0)
                expected_fb = "docx-exact" if live_engines.get("has_libreoffice") else "builtin"
                self.assertEqual(live_res["engine"], expected_fb)
                self.assertTrue(os.path.isfile(live_pdf))
                pdf_text = "\n".join((p.extract_text() or "") for p in PdfReader(live_pdf).pages)
                self.assertIn("introduction subfile body", pdf_text.lower())

    def test_discover_tex_engines_ignores_orphan_latexmk_without_tex_backend(self):
        """Regression (#270): when ~/.local/bin/latexmk exists on a bare-PATH CI runner
        without pdflatex/xelatex/lualatex, discover_tex_engines() must NOT claim latexmk is
        ready (which exits 127), and compile_overleaf_pdf(..., pdf_engine='auto') must fall
        back cleanly to tectonic/docx-exact/builtin. When both exist, latexmk receives the
        resolved absolute TeX driver path.
        """
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = os.path.join(tmp, "home")
            local_bin = os.path.join(fake_home, ".local", "bin")
            bare_bin = os.path.join(tmp, "bare_bin")
            os.makedirs(local_bin, exist_ok=True)
            os.makedirs(bare_bin, exist_ok=True)

            exe_sfx = ".exe" if os.name == "nt" else ""
            fake_latexmk = os.path.join(local_bin, f"latexmk{exe_sfx}")
            with open(fake_latexmk, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nexit 127\n")
            os.chmod(fake_latexmk, 0o755)

            base_env = {
                "PATH": bare_bin,
                "HOME": fake_home,
                "USERPROFILE": fake_home,
                "LOCALAPPDATA": os.path.join(tmp, "empty_la"),
                "ProgramFiles": os.path.join(tmp, "empty_pf"),
                "ProgramFiles(x86)": os.path.join(tmp, "empty_pf86"),
                "MULTIWRITER_TEX_BUNDLE": "",
            }

            # 1. Orphan latexmk alone -> NOT ready, falls back cleanly to builtin
            with mock.patch.dict(os.environ, base_env, clear=False):
                info = discover_tex_engines()
                self.assertIsNone(info["latexmk"])
                self.assertNotIn("latexmk", info["available_tex_engines"])
                self.assertFalse(info["has_native_tex"])
                self.assertEqual(info["recommended_mode"], "builtin")

                tex_p = os.path.join(tmp, "bare.tex")
                out_pdf = os.path.join(tmp, "bare.pdf")
                with open(tex_p, "w", encoding="utf-8") as fh:
                    fh.write("\\documentclass{article}\\begin{document}Bare PATH OK\\end{document}\n")
                fb_res = compile_overleaf_pdf(tex_p, out_pdf, pdf_engine="auto")
                self.assertTrue(fb_res["passed"], f"Expected clean builtin fallback: {fb_res}")
                self.assertEqual(fb_res["engine"], "builtin")
                self.assertEqual(fb_res["returncode"], 0)

            # 2. Orphan latexmk + bundled tectonic -> skips broken latexmk, selects tectonic
            bundle_dir = os.path.join(tmp, "tex_bundle")
            os.makedirs(bundle_dir, exist_ok=True)
            fake_tec = os.path.join(bundle_dir, f"tectonic{exe_sfx}")
            with open(fake_tec, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(fake_tec, 0o755)
            tec_env = dict(base_env, MULTIWRITER_TEX_BUNDLE=bundle_dir)
            with mock.patch.dict(os.environ, tec_env, clear=False):
                info_tec = discover_tex_engines()
                self.assertIsNone(info_tec["latexmk"])
                self.assertEqual(os.path.normcase(os.path.abspath(info_tec["tectonic"])), os.path.normcase(os.path.abspath(fake_tec)))
                self.assertEqual(info_tec["preferred_tex_engine"], "tectonic")
                self.assertEqual(info_tec["recommended_mode"], "tectonic")

            # 3. Both latexmk (in ~/.local/bin) AND pdflatex (in separate TeX dir) -> latexmk ready
            #    and receives the resolved absolute pdflatex path in -pdflatex=...
            tex_dir = os.path.join(tmp, "tex_bin")
            os.makedirs(tex_dir, exist_ok=True)
            fake_pdflatex = os.path.join(tex_dir, f"pdflatex{exe_sfx}")
            with open(fake_pdflatex, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(fake_pdflatex, 0o755)
            both_env = dict(base_env, PATH=f"{bare_bin}{os.pathsep}{tex_dir}")
            captured_cmds = []

            def _capture_run(cmd, **kwargs):
                captured_cmds.append(cmd)
                m = mock.MagicMock()
                m.returncode = 0
                return m

            with mock.patch.dict(os.environ, both_env, clear=False):
                info_both = discover_tex_engines()
                self.assertEqual(os.path.normcase(os.path.abspath(info_both["latexmk"])), os.path.normcase(os.path.abspath(fake_latexmk)))
                self.assertEqual(os.path.normcase(os.path.abspath(info_both["pdflatex"])), os.path.normcase(os.path.abspath(fake_pdflatex)))
                self.assertEqual(info_both["preferred_tex_engine"], "latexmk")
                self.assertEqual(info_both["recommended_mode"], "latex")

                with mock.patch("multiwriter.compiler.subprocess.run", side_effect=_capture_run):
                    compile_overleaf_pdf(tex_p, os.path.join(tmp, "both.pdf"), pdf_engine="latex")
            self.assertEqual(len(captured_cmds), 1)
            expected_pdflatex_prefix = (
                f"-pdflatex={os.path.normcase(os.path.abspath(fake_pdflatex)).replace(chr(92), '/')} "
            )
            self.assertTrue(
                any(os.path.normcase(arg).replace("\\", "/").startswith(expected_pdflatex_prefix) for arg in captured_cmds[0]),
                f"Expected resolved absolute pdflatex in latexmk command: {captured_cmds[0]}",
            )

    def test_python_module_cli_entrypoint_help(self):
        """Regression (#211/#214): `python3 -m multiwriter --help` exits 0 and lists all 4 subcommands."""
        env = os.environ.copy()
        prev_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{REPO_ROOT}{os.pathsep}{prev_pp}" if prev_pp else str(REPO_ROOT)
        proc = subprocess.run(
            [sys.executable, "-m", "multiwriter", "--help"],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"`python3 -m multiwriter --help` failed: {proc.stderr}")
        for core_cmd in ("thesis", "dual", "audit", "--help-all"):
            self.assertIn(core_cmd, proc.stdout, f"Missing core command {core_cmd!r} in CLI help output")

        proc_all = subprocess.run(
            [sys.executable, "-m", "multiwriter", "--help-all"],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc_all.returncode, 0, f"`python3 -m multiwriter --help-all` failed: {proc_all.stderr}")
        for subcmd in ("build", "dual", "audit", "parity"):
            self.assertIn(subcmd, proc_all.stdout, f"Missing subcommand {subcmd!r} in CLI --help-all output")

    def test_zero_silent_except_pass_in_all_waveC_owned_files(self):
        owned = [
            "multiwriter/__main__.py",
            "multiwriter/parser/latex_ast.py",
            "multiwriter/parser/overleaf_project.py",
            "multiwriter/parser/tikz_renderer.py",
            "multiwriter/docx_engine/table_formatter.py",
            "multiwriter/docx_engine/builder.py",
            "multiwriter/docx_engine/omml_converter.py",
            "multiwriter/compiler.py",
            "multiwriter/auditor/pdf_docx_parity.py",
            "multi_writer/ui/compile_dialog.py",
            "multi_writer/editors/latex_editor.py",
        ]
        for rel in owned:
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            hits = [
                n.lineno
                for n in ast.walk(tree)
                if isinstance(n, ast.ExceptHandler)
                and len(n.body) == 1
                and isinstance(n.body[0], ast.Pass)
            ]
            self.assertEqual(hits, [], f"Silent except:pass found in {rel}: lines {hits}")


if __name__ == "__main__":
    unittest.main()
