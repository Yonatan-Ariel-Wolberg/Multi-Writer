"""
Comprehensive Unit & Integration Tests for Seamless LaTeX PDF <-> Word DOCX Conversion:
  - Caveat #1: Preamble layout geometry (paper size, margins, font size, line spacing,
    chapter page breaks), unconditional `<w:updateFields w:val="true"/>`, and
    `keep_with_next` / `widow_control` on captions & equations.
  - Caveat #2: Parameterized `\\newcommand`/`\\renewcommand`/`\\providecommand`/`\\DeclareMathOperator`
    extraction & depth-guarded expansion + inline TikZ/PGFPlots/Forest/CircuiTikZ rendering
    with structured Pillow fallback and zero raw `\\draw`/`\\node` leakage.
  - Caveat #3: Zero-dead-end `discover_tex_engines()` (bundled Tectonic, PATH, MiKTeX, LibreOffice),
    `pdf_engine` modes (`auto`, `latex`, `tectonic`, `docx-exact`, `builtin`), pure-Python
    multi-page PDF-1.4 fallback, parity report metadata (`pdf_engine_used`, `layout_geometry`),
    and `multiwriter dual --pdf-engine ...` CLI flag.
"""

import json
import os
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
from multiwriter.cli import main as cli_main
from multiwriter.compiler import (
    compile_overleaf_docx,
    compile_tex_to_pdf,
    discover_tex_engines,
    dual_compile_and_certify,
)
from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.parser.latex_ast import (
    TikzBlock,
    expand_user_macros,
    extract_document_layout,
    extract_user_macros,
    parse_latex_document,
    sanitize_bookmark_name,
)
from multiwriter.parser.tikz_renderer import (
    detect_tikz_blocks,
    extract_tikz_preamble_extras,
    render_tikz_block,
)


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS = {"w": W_NS, "m": M_NS}


class TestCaveat1PreambleGeometryAndUpdateFields(unittest.TestCase):
    def test_extract_document_layout_a4_letter_margins_spacing_and_fonts(self):
        # 1. A4 + cm/mm margins + \onehalfspacing + 12pt + report class
        tex_a4 = r"""
        \documentclass[12pt, a4paper]{report}
        \usepackage[margin=2.5cm, left=30mm, right=20mm]{geometry}
        \usepackage{setspace}
        \onehalfspacing
        \begin{document}
        \chapter{Intro}
        Hello world.
        \end{document}
        """
        lay = extract_document_layout(tex_a4)
        self.assertEqual(lay["documentclass"], "report")
        self.assertTrue(lay["chapter_page_break"])
        self.assertEqual(lay["paper_size"], "a4paper")
        self.assertAlmostEqual(lay["page_width_mm"], 210.0, places=1)
        self.assertAlmostEqual(lay["page_height_mm"], 297.0, places=1)
        self.assertEqual(lay["base_font_size_pt"], 12.0)
        self.assertAlmostEqual(lay["line_spacing"], 1.5, places=3)
        self.assertAlmostEqual(lay["margins_mm"]["top"], 25.0, places=2)
        self.assertAlmostEqual(lay["margins_mm"]["bottom"], 25.0, places=2)
        self.assertAlmostEqual(lay["margins_mm"]["left"], 30.0, places=2)
        self.assertAlmostEqual(lay["margins_mm"]["right"], 20.0, places=2)

        # 2. US Letter + inches/pt margins + \setstretch{1.25} + 10pt + article class
        tex_letter = r"""
        \documentclass[10pt, letterpaper]{article}
        \usepackage{geometry}
        \geometry{top=1in, bottom=72.27pt, inner=1.25in, outer=0.75in}
        \setstretch{1.25}
        \begin{document}
        \section{Overview}
        Text here.
        \end{document}
        """
        lay2 = extract_document_layout(tex_letter)
        self.assertEqual(lay2["documentclass"], "article")
        self.assertFalse(lay2["chapter_page_break"])
        self.assertEqual(lay2["paper_size"], "letterpaper")
        self.assertAlmostEqual(lay2["page_width_in"], 8.5, places=2)
        self.assertAlmostEqual(lay2["page_height_in"], 11.0, places=2)
        self.assertEqual(lay2["base_font_size_pt"], 10.0)
        self.assertAlmostEqual(lay2["line_spacing"], 1.25, places=3)
        self.assertAlmostEqual(lay2["margins_in"]["top"], 1.0, places=2)
        self.assertAlmostEqual(lay2["margins_in"]["bottom"], 1.0, places=2)
        self.assertAlmostEqual(lay2["margins_in"]["left"], 1.25, places=2)
        self.assertAlmostEqual(lay2["margins_in"]["right"], 0.75, places=2)

        # 3. hmargin/vmargin + \doublespacing + \linespread + safe defaults
        tex_hv = r"""
        \documentclass[11pt]{book}
        \usepackage[hmargin={3cm,2cm}, vmargin=2.5cm]{geometry}
        \doublespacing
        \begin{document}
        Body.
        \end{document}
        """
        lay3 = extract_document_layout(tex_hv)
        self.assertTrue(lay3["chapter_page_break"])
        self.assertAlmostEqual(lay3["line_spacing"], 2.0, places=3)
        self.assertAlmostEqual(lay3["margins_mm"]["left"], 30.0, places=2)
        self.assertAlmostEqual(lay3["margins_mm"]["right"], 20.0, places=2)
        self.assertAlmostEqual(lay3["margins_mm"]["top"], 25.0, places=2)
        self.assertAlmostEqual(lay3["margins_mm"]["bottom"], 25.0, places=2)

        tex_ls = r"""
        \documentclass{thesis}
        \linespread{1.3}
        \begin{document}
        Body.
        \end{document}
        """
        lay4 = extract_document_layout(tex_ls)
        self.assertTrue(lay4["chapter_page_break"])
        self.assertAlmostEqual(lay4["line_spacing"], 1.3, places=3)
        self.assertFalse(lay4["has_explicit_geometry"])
        self.assertAlmostEqual(lay4["margins_in"]["left"], 1.2, places=2)

    def test_docx_section_geometry_styles_update_fields_and_pagination_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            tex_path = os.path.join(tmp, "thesis_layout.tex")
            out_docx = os.path.join(tmp, "thesis_layout.docx")
            tex_src = r"""
\documentclass[12pt, letterpaper]{report}
\usepackage[top=1in, bottom=1in, left=1.5in, right=0.75in]{geometry}
\usepackage{setspace}
\setstretch{1.25}
\begin{document}

\chapter{First Chapter}\label{ch:one}
Opening paragraph of the first chapter validating uniform twelve-point typography and spacing.

\begin{equation}\label{eq:loss}
  L(\theta) = \frac{1}{N} \sum_{i=1}^N (y_i - \hat{y}_i)^2
\end{equation}

\begin{table}[htbp]
\caption{Summary Evaluation Metrics}\label{tab:eval}
\begin{tabular}{l r}
\toprule
Metric & Score \\
\midrule
Recall & 0.9412 \\
\bottomrule
\end{tabular}
\end{table}

\chapter{Second Chapter}\label{ch:two}
Second chapter should start cleanly on a new page via Word pageBreakBefore.

\end{document}
"""
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(tex_src)

            res = compile_overleaf_docx(tex_path, out_docx)
            self.assertTrue(res["passed"])
            self.assertIn("layout_geometry", res)

            # Verify exact Word section geometry & Normal style parity
            doc = Document(out_docx)
            sec0 = doc.sections[0]
            self.assertAlmostEqual(sec0.page_width.inches, 8.5, delta=0.02)
            self.assertAlmostEqual(sec0.page_height.inches, 11.0, delta=0.02)
            self.assertAlmostEqual(sec0.top_margin.inches, 1.0, delta=0.02)
            self.assertAlmostEqual(sec0.bottom_margin.inches, 1.0, delta=0.02)
            self.assertAlmostEqual(sec0.left_margin.inches, 1.5, delta=0.02)
            self.assertAlmostEqual(sec0.right_margin.inches, 0.75, delta=0.02)

            normal_style = doc.styles["Normal"]
            self.assertAlmostEqual(normal_style.font.size.pt, 12.0, delta=0.05)
            self.assertAlmostEqual(normal_style.paragraph_format.line_spacing, 1.25, delta=0.02)

            # Verify <w:updateFields w:val="true"/> in word/settings.xml (even without \tableofcontents!)
            with zipfile.ZipFile(out_docx, "r") as zf:
                settings_xml = ET.fromstring(zf.read("word/settings.xml"))
                doc_xml = ET.fromstring(zf.read("word/document.xml"))

            upd = settings_xml.find(f"{{{W_NS}}}updateFields")
            self.assertIsNotNone(upd, "<w:updateFields w:val='true'/> must be injected in word/settings.xml")
            self.assertEqual(upd.get(f"{{{W_NS}}}val"), "true")

            # Verify chapter 2 has <w:pageBreakBefore/> and captions/equations have widowControl/keepNext
            ch2_has_pbb = False
            table_cap_ok = False
            eq_widow_ok = False
            for p in doc_xml.findall(".//w:p", NS):
                txt = "".join(t.text or "" for t in p.findall(".//w:t", NS))
                pPr = p.find("w:pPr", NS)
                if "Second Chapter" in txt and pPr is not None:
                    if pPr.find("w:pageBreakBefore", NS) is not None:
                        ch2_has_pbb = True
                if "Summary Evaluation Metrics" in txt and pPr is not None:
                    if pPr.find("w:keepNext", NS) is not None and pPr.find("w:widowControl", NS) is not None:
                        table_cap_ok = True
                if p.find(f".//{{{M_NS}}}oMath") is not None and pPr is not None:
                    if pPr.find("w:widowControl", NS) is not None:
                        eq_widow_ok = True

            self.assertTrue(ch2_has_pbb, "Second chapter heading must enforce pageBreakBefore in report/book/thesis classes")
            self.assertTrue(table_cap_ok, "Table caption must enforce keepNext and widowControl")
            self.assertTrue(eq_widow_ok, "Equation paragraph must enforce widowControl")

            # Must pass strict OpenXML compliance (#38 font consistency at 12pt!)
            ox = audit_openxml_compliance(out_docx)
            self.assertTrue(ox["passed"], f"OpenXML audit failed: {ox['findings']}")
            self.assertEqual(ox["dominant_body_size_pt"], 12.0)


class TestCaveat2CustomMacrosAndInlineTikz(unittest.TestCase):
    def test_extract_and_expand_user_macros_including_bomb_guard(self):
        tex = r"""
        \newcommand{\cohort}{DDD-Africa}
        \newcommand{\highlight}[1]{\textbf{#1}}
        \newcommand{\kv}[2]{#1 = #2}
        \newcommand{\triple}[3]{#1 (#2; #3)}
        \newcommand{\quadfmt}[4]{#1 / #2 / #3 / #4}
        \newcommand{\optgreet}[2][Hello]{#1, #2}
        \providecommand{\cohort}{SHOULD_NOT_OVERWRITE}
        \renewcommand{\nomname}{Abbreviations}
        \renewcommand{\arraystretch}{1.2}
        \DeclareMathOperator{\argmax}{arg\,max}
        \DeclareMathOperator*{\argmin}{arg\,min}
        \begin{document}
        The \cohort{} cohort achieves \highlight{96.4\%} with \kv{F1}{0.95},
        \triple{A}{B}{C}, \quadfmt{1}{2}{3}{4}, \optgreet{World}, \optgreet[Welcome]{Team},
        and $\argmax_x f(x) + \argmin_y g(y)$.
        \end{document}
        """
        macros = extract_user_macros(tex)
        self.assertIn("cohort", macros)
        self.assertEqual(macros["cohort"]["body"], "DDD-Africa")
        self.assertEqual(macros["highlight"]["nargs"], 1)
        self.assertEqual(macros["kv"]["nargs"], 2)
        self.assertEqual(macros["triple"]["nargs"], 3)
        self.assertEqual(macros["quadfmt"]["nargs"], 4)
        self.assertEqual(macros["optgreet"]["default"], "Hello")
        self.assertIn("argmax", macros)
        self.assertIn("argmin", macros)
        # Built-in structural redefinitions must be strictly skipped!
        self.assertNotIn("nomname", macros)
        self.assertNotIn("arraystretch", macros)

        expanded = expand_user_macros(tex, max_depth=8)
        body = expanded.split(r"\begin{document}", 1)[1]
        self.assertIn("The DDD-Africa cohort achieves \\textbf{96.4\\%} with F1 = 0.95", body)
        self.assertIn("A (B; C)", body)
        self.assertIn("1 / 2 / 3 / 4", body)
        self.assertIn("Hello, World", body)
        self.assertIn("Welcome, Team", body)
        self.assertIn(r"\operatorname{arg\,max}_x", body)
        self.assertIn(r"\operatorname{arg\,min}_y", body)
        # Definitions themselves in preamble must remain intact
        preamble_part = expanded.split(r"\begin{document}", 1)[0]
        self.assertIn(r"\newcommand{\cohort}{DDD-Africa}", preamble_part)

        # Macro-bomb depth & expansion-size guard must terminate rapidly without crashing
        bomb_tex = r"""
        \newcommand{\boom}{\boom\boom}
        \newcommand{\ping}{\pong}
        \newcommand{\pong}{\ping}
        \begin{document}
        Trigger: \boom and \ping.
        \end{document}
        """
        safe_out = expand_user_macros(bomb_tex, max_depth=5)
        self.assertIsInstance(safe_out, str)
        self.assertLess(len(safe_out), 250_000)

    def test_custom_macros_zero_leak_in_generated_docx(self):
        with tempfile.TemporaryDirectory() as tmp:
            tex_path = os.path.join(tmp, "macros_doc.tex")
            out_docx = os.path.join(tmp, "macros_doc.docx")
            tex_src = r"""
\documentclass{article}
\newcommand{\pipelinename}{CNV-Caller-Combiner}
\newcommand{\metric}[2]{\textbf{#1}: #2}
\DeclareMathOperator{\aucscore}{AUC}
\begin{document}
\section{Evaluation of \pipelinename}
In this study, \pipelinename{} achieved \metric{Sensitivity}{94.12\%} with $\aucscore = 0.9850$.
\end{document}
"""
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(tex_src)

            res = compile_overleaf_docx(tex_path, out_docx)
            self.assertTrue(res["passed"])
            self.assertGreaterEqual(res["stats"]["user_macros_expanded"], 3)

            with zipfile.ZipFile(out_docx, "r") as zf:
                doc_xml = ET.fromstring(zf.read("word/document.xml"))
            full_text = "".join(t.text or "" for t in doc_xml.findall(".//w:t", NS))
            self.assertIn("CNV-Caller-Combiner", full_text)
            self.assertIn("Sensitivity: 94.12%", full_text)
            self.assertIn("AUC = 0.9850", full_text)
            for leaked in (r"\pipelinename", r"\metric", r"\aucscore", r"\newcommand"):
                self.assertNotIn(leaked, full_text)

    def test_inline_tikz_parsing_fallback_and_zero_leak_in_docx(self):
        tex_src = r"""
\documentclass{article}
\usepackage{tikz}
\usetikzlibrary{arrows.meta,positioning}
\usepgfplotslibrary{groupplots}
\definecolor{witsnavy}{HTML}{1E3A8A}
\begin{document}
\section{Workflow Architecture}
As illustrated in Figure~\ref{fig:tikz_arch}, data flows through three stages.

\begin{figure}[htbp]
  \centering
  \begin{tikzpicture}[node distance=2cm]
    \node[draw, fill=witsnavy!10] (a) {BAM Input};
    \node[draw, right=of a] (b) {Multi-Caller Ensemble};
    \node[draw, right=of b] (c) {CatBoost Ranking};
    \draw[->] (a) -- (b);
    \draw[->] (b) -- (c);
  \end{tikzpicture}
  \caption{End-to-end architecture rendered from inline TikZ.}
  \label{fig:tikz_arch}
\end{figure}
\end{document}
"""
        # 1. Preamble extras extraction
        extras = extract_tikz_preamble_extras(tex_src)
        self.assertIn(r"\usetikzlibrary{arrows.meta,positioning}", extras)
        self.assertIn(r"\usepgfplotslibrary{groupplots}", extras)
        self.assertIn(r"\definecolor{witsnavy}{HTML}{1E3A8A}", extras)

        # 2. Block detection & AST TikzBlock emission preserving caption & label
        detected = detect_tikz_blocks(tex_src)
        self.assertEqual(len(detected), 1)
        self.assertEqual(detected[0].env, "tikzpicture")
        self.assertIn("End-to-end architecture", detected[0].caption)
        self.assertIn("fig:tikz_arch", detected[0].labels)

        body = tex_src.split(r"\begin{document}", 1)[1].split(r"\end{document}", 1)[0]
        ast_els = parse_latex_document(body)
        tikz_els = [el for el in ast_els if el["type"] == "tikz"]
        self.assertEqual(len(tikz_els), 1)
        self.assertIsInstance(tikz_els[0]["tikz_block"], TikzBlock)
        self.assertTrue(tikz_els[0]["is_figure"])
        self.assertEqual(tikz_els[0]["tikz_block"].labels, ["fig:tikz_arch"])

        # 3. Forced-offline Pillow fallback (mock PATH="" so TeX is unavailable) -> crisp PNG + zero leak in DOCX
        with tempfile.TemporaryDirectory() as tmp:
            tex_path = os.path.join(tmp, "tikz_doc.tex")
            out_docx = os.path.join(tmp, "tikz_doc.docx")
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(tex_src)

            with mock.patch.dict(os.environ, {"PATH": ""}, clear=False):
                png_path = render_tikz_block(detected[0].code, extras, out_dir=tmp, dpi=300)
                self.assertTrue(os.path.isfile(png_path))
                with Image.open(png_path) as im:
                    self.assertGreater(im.width, 400)
                    self.assertGreater(im.height, 200)

                res = compile_overleaf_docx(tex_path, out_docx)
                self.assertTrue(res["passed"])
                self.assertEqual(res["stats"]["tikz_diagrams"], 1)
                self.assertEqual(res["stats"]["embedded_images"], 1)

            with zipfile.ZipFile(out_docx, "r") as zf:
                doc_xml = ET.fromstring(zf.read("word/document.xml"))
                media = [n for n in zf.namelist() if n.startswith("word/media/")]

            self.assertEqual(len(media), 1, "Fallback TikZ diagram PNG must be embedded in word/media/")
            full_text = "".join(t.text or "" for t in doc_xml.findall(".//w:t", NS))
            self.assertIn("Figure 1:", full_text)
            self.assertIn("End-to-end architecture rendered from inline TikZ.", full_text)
            for forbidden in (r"\draw", r"\node", r"\begin{tikzpicture}", r"\end{tikzpicture}"):
                self.assertNotIn(forbidden, full_text, f"Raw TikZ syntax leaked into Word: {forbidden}")

            bm_names = {el.get(f"{{{W_NS}}}name") for el in doc_xml.findall(".//w:bookmarkStart", NS)}
            self.assertIn(sanitize_bookmark_name("fig:tikz_arch"), bm_names)

            ox = audit_openxml_compliance(out_docx)
            self.assertTrue(ox["passed"], f"TikZ DOCX failed OpenXML audit: {ox['findings']}")

    def test_all_four_tikz_environments_and_live_tex_compile(self):
        multi_env_tex = r"""
\documentclass{article}
\begin{document}
\begin{pgfpicture}
  \pgfpathmoveto{\pgfpoint{0cm}{0cm}}
  \pgfpathlineto{\pgfpoint{2cm}{1cm}}
  \pgfusepath{stroke}
\end{pgfpicture}

\begin{forest}
  [Root [Branch A] [Branch B]]
\end{forest}

\begin{circuitikz}
  \draw (0,0) to[R, l=$R_1$] (2,0);
\end{circuitikz}

\begin{tikzpicture}
  \begin{axis}[title={ROC Performance}, xlabel={FPR}, ylabel={TPR}]
    \addplot coordinates {(0,0) (0.2,0.85) (1,1)};
  \end{axis}
\end{tikzpicture}
\end{document}
"""
        detected = detect_tikz_blocks(multi_env_tex)
        self.assertEqual([b.env for b in detected], ["pgfpicture", "forest", "circuitikz", "tikzpicture"])

        with tempfile.TemporaryDirectory() as tmp:
            # Forced offline fallback works for all 4 diagram types (incl. PGFPlots axis chart)
            with mock.patch.dict(os.environ, {"PATH": ""}, clear=False):
                for blk in detected:
                    png_p = render_tikz_block(blk.code, "", out_dir=tmp, dpi=300)
                    self.assertTrue(os.path.isfile(png_p))
                    with Image.open(png_p) as im:
                        self.assertGreater(im.width, 300)

            # Live TeX compilation when pdflatex + pdftoppm/gs are available
            engines = discover_tex_engines()
            if engines.get("pdflatex") and (engines.get("pdftoppm") or engines.get("gs")):
                simple_tikz = (
                    "\\begin{tikzpicture}\n"
                    "  \\draw[thick] (0,0) rectangle (3,1.5);\n"
                    "  \\node at (1.5,0.75) {Live Vector};\n"
                    "\\end{tikzpicture}\n"
                )
                live_dir = os.path.join(tmp, "live_tikz")
                live_png = render_tikz_block(simple_tikz, "", out_dir=live_dir, dpi=300)
                self.assertTrue(os.path.isfile(live_png))
                with Image.open(live_png) as im:
                    self.assertGreater(im.width, 100)
                    self.assertGreater(im.height, 50)


class TestCaveat3EngineDiscoveryAndZeroDeadEndPdf(unittest.TestCase):
    def test_discover_tex_engines_bare_pc_and_bundled_tectonic(self):
        # 1. Bare PC with empty PATH and no bundled tectonic -> recommends builtin
        with tempfile.TemporaryDirectory() as tmp:
            fake_env = {
                "PATH": "",
                "LOCALAPPDATA": os.path.join(tmp, "empty_localappdata"),
                "ProgramFiles": os.path.join(tmp, "empty_pf"),
                "ProgramFiles(x86)": os.path.join(tmp, "empty_pf86"),
                "MULTIWRITER_TEX_BUNDLE": "",
            }
            with mock.patch.dict(os.environ, fake_env, clear=False):
                info = discover_tex_engines(search_path="")
            self.assertFalse(info["has_native_tex"])
            self.assertFalse(info["has_libreoffice"])
            self.assertEqual(info["recommended_mode"], "builtin")
            self.assertIsNone(info["preferred_tex_engine"])

            # 2. Rootless bundled tectonic discovered even with empty PATH
            bundle_dir = os.path.join(tmp, "tex_bundle")
            os.makedirs(bundle_dir, exist_ok=True)
            fake_tectonic = os.path.join(bundle_dir, "tectonic")
            with open(fake_tectonic, "wb") as fh:
                fh.write(b"#!/bin/sh\nexit 0\n")
            fake_env["MULTIWRITER_TEX_BUNDLE"] = bundle_dir
            with mock.patch.dict(os.environ, fake_env, clear=False):
                info_tec = discover_tex_engines(search_path="")
            self.assertEqual(info_tec["bundled_tectonic"], os.path.abspath(fake_tectonic))
            self.assertEqual(info_tec["tectonic"], os.path.abspath(fake_tectonic))
            self.assertTrue(info_tec["has_native_tex"])
            self.assertEqual(info_tec["preferred_tex_engine"], "tectonic")
            self.assertEqual(info_tec["recommended_mode"], "tectonic")

            # 3. Standard Windows MiKTeX path under %LOCALAPPDATA%\Programs\MiKTeX\miktex\bin\x64
            miktex_bin = os.path.join(tmp, "win_la", "Programs", "MiKTeX", "miktex", "bin", "x64")
            os.makedirs(miktex_bin, exist_ok=True)
            exe_suffix = ".exe" if os.name == "nt" else ""
            fake_pdflatex = os.path.join(miktex_bin, f"pdflatex{exe_suffix}")
            with open(fake_pdflatex, "w", encoding="utf-8") as fh:
                fh.write("#!/bin/sh\nexit 0\n")
            os.chmod(fake_pdflatex, 0o755)
            miktex_env = {
                "PATH": "",
                "LOCALAPPDATA": os.path.join(tmp, "win_la"),
                "ProgramFiles": os.path.join(tmp, "empty_pf"),
                "ProgramFiles(x86)": os.path.join(tmp, "empty_pf86"),
                "MULTIWRITER_TEX_BUNDLE": "",
            }
            with mock.patch.dict(os.environ, miktex_env, clear=False):
                info_mk = discover_tex_engines(search_path="")
            self.assertIsNotNone(info_mk["pdflatex"])
            self.assertEqual(os.path.normcase(os.path.abspath(info_mk["pdflatex"])), os.path.normcase(os.path.abspath(fake_pdflatex)))
            self.assertEqual(info_mk["recommended_mode"], "latex")

    def test_docx_exact_mode_and_parity_tikz_leak_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            tex_path = os.path.join(tmp, "exact_doc.tex")
            tex_src = r"""
\documentclass[11pt, letterpaper]{article}
\usepackage[margin=1in]{geometry}
\usepackage{setspace}
\onehalfspacing
\newcommand{\studyname}{Multi-Writer Parity Study}
\begin{document}
\section{Introduction}
The \studyname{} validates one-to-one layout parity between PDF and Microsoft Word across 5,927 records with recall 0.9412 and precision 0.9850.

\begin{table}[htbp]
\caption{Parity Metrics}\label{tab:pm}
\begin{tabular}{l r}
\toprule
Metric & Value \\
\midrule
Recall & 0.9412 \\
Precision & 0.9850 \\
\bottomrule
\end{tabular}
\end{table}
\end{document}
"""
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(tex_src)

            # Test pdf_engine="docx-exact" (uses headless LibreOffice if available, else built-in fallback)
            out_dir = os.path.join(tmp, "exact_out")
            summary = dual_compile_and_certify(tex_path, out_dir, stem="exact_study", pdf_engine="docx-exact")
            self.assertIn(summary["pdf_engine_used"], ("docx-exact", "builtin"))
            self.assertTrue(summary["pdf_compile"]["passed"], f"docx-exact PDF failed: {summary['pdf_compile']}")
            self.assertTrue(summary["docx_build"]["passed"])
            self.assertTrue(summary["openxml_audit"]["passed"], f"OpenXML failed: {summary['openxml_audit']['findings']}")
            if summary["pdf_engine_used"] == "docx-exact":
                self.assertTrue(summary["parity_audit"]["passed"], f"Parity failed: {summary['parity_audit']['findings']}")
                self.assertEqual(summary["parity_tier"], "full")
                self.assertTrue(summary["certified"])
            else:
                # Honest non-certification when LibreOffice is absent and builtin PDF flattens tables
                self.assertEqual(summary["parity_tier"], "text_only_fallback")
                self.assertFalse(summary["certified"])
                self.assertIn("flattened_tables", summary["degraded_features"])
                self.assertTrue(summary["certification_reason"])

            # Verify parity auditor strictly catches raw TikZ leakage if present in a mutated DOCX
            bad_docx = os.path.join(tmp, "leaked_tikz.docx")
            d = Document()
            d.add_paragraph(
                "Introduction The Multi-Writer Parity Study validates one-to-one layout parity between PDF and "
                "Microsoft Word across 5,927 records with recall 0.9412 and precision 0.9850. "
                "Table 1: Parity Metrics Metric Value Recall 0.9412 Precision 0.9850 "
                r"\begin{tikzpicture} \draw[->] (0,0) -- (1,1); \end{tikzpicture}"
            )
            d.save(bad_docx)
            pa_bad = audit_pdf_docx_parity(os.path.join(out_dir, "exact_study.pdf"), bad_docx)
            self.assertFalse(pa_bad["passed"])
            self.assertGreater(len(pa_bad["leaked_latex_tokens"]), 0)

    def test_builtin_and_auto_fallback_produce_multipage_pdf_and_pass_parity(self):
        with tempfile.TemporaryDirectory() as tmp:
            tex_path = os.path.join(tmp, "multipage_study.tex")
            para_block = (
                "Exome sequencing copy number variation detection improves substantially when "
                "combining orthogonal read-depth callers across diverse clinical cohorts with "
                "calibrated sensitivity 0.9412 and precision 0.9850 over 5,927 benchmarked calls. "
            ) * 8

            tex_src = (
                "\\documentclass[11pt, a4paper]{report}\n"
                "\\usepackage[margin=2.5cm]{geometry}\n"
                "\\usepackage{setspace}\n"
                "\\onehalfspacing\n"
                "\\newcommand{\\cohort}{DDD-Africa}\n"
                "\\begin{document}\n"
                "\\chapter{Introduction}\\label{ch:intro}\n"
                f"The \\cohort{{}} cohort analysis is summarized below. {para_block}\n\n"
                f"{para_block}\n\n"
                "\\begin{table}[htbp]\n"
                "\\caption{Benchmark Summary Metrics}\\label{tab:summary}\n"
                "\\begin{tabular}{l r}\n"
                "\\toprule\n"
                "Metric & Value \\\\\n"
                "\\midrule\n"
                "Sensitivity & 0.9412 \\\\\n"
                "Precision & 0.9850 \\\\\n"
                "\\bottomrule\n"
                "\\end{tabular}\n"
                "\\end{table}\n\n"
                "\\chapter{Results and Discussion}\\label{ch:results}\n"
                f"Chapter two extends the validation across Figure~1 and Table~1. {para_block}\n\n"
                "\\begin{figure}[htbp]\n"
                "  \\begin{tikzpicture}\n"
                "    \\node (x) {Input};\n"
                "    \\node (y) {Output};\n"
                "    \\draw[->] (x) -- (y);\n"
                "  \\end{tikzpicture}\n"
                "  \\caption{Pipeline workflow diagram.}\n"
                "  \\label{fig:pipe}\n"
                "\\end{figure}\n"
                "\\end{document}\n"
            )
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(tex_src)

            # 1. Explicit pdf_engine="builtin" via compile_tex_to_pdf
            direct_pdf = os.path.join(tmp, "direct_builtin.pdf")
            direct_res = compile_tex_to_pdf(tex_path, direct_pdf, pdf_engine="builtin")
            self.assertTrue(direct_res["passed"], f"Direct builtin PDF failed: {direct_res}")
            self.assertEqual(direct_res["pdf_engine_used"], "builtin")
            reader = PdfReader(direct_pdf)
            self.assertGreaterEqual(len(reader.pages), 2, "Built-in fallback PDF must produce multiple pages")
            pdf_text = "\n".join((p.extract_text() or "") for p in reader.pages)
            self.assertIn("DDD-Africa", pdf_text)
            self.assertIn("0.9412", pdf_text)

            # 2. Auto mode on a mocked bare PC (no TeX, no LibreOffice on PATH) -> seamless builtin fallback!
            out_dir = os.path.join(tmp, "dual_bare_pc")
            bare_env = {
                "PATH": "",
                "LOCALAPPDATA": os.path.join(tmp, "none_la"),
                "ProgramFiles": os.path.join(tmp, "none_pf"),
                "ProgramFiles(x86)": os.path.join(tmp, "none_pf86"),
                "MULTIWRITER_TEX_BUNDLE": "",
            }
            with mock.patch.dict(os.environ, bare_env, clear=False):
                summary = dual_compile_and_certify(
                    tex_path,
                    out_dir,
                    stem="bare_pc_study",
                    pdf_engine="auto",
                )

            self.assertEqual(summary["pdf_engine_used"], "builtin")
            self.assertEqual(summary["parity_tier"], "text_only_fallback")
            self.assertIsInstance(summary["layout_geometry"], dict)
            self.assertEqual(summary["layout_geometry"]["paper_size"], "a4paper")
            self.assertTrue(summary["pdf_compile"]["passed"], f"Bare-PC PDF failed: {summary['pdf_compile']}")
            self.assertGreaterEqual(summary["pdf_compile"]["pdf_images"], 1, "Built-in PDF should embed real figure PNGs")
            self.assertTrue(summary["docx_build"]["passed"], f"Bare-PC DOCX failed: {summary['docx_build']}")
            self.assertTrue(summary["openxml_audit"]["passed"], f"OpenXML audit failed: {summary['openxml_audit']['findings']}")
            # Text/figure-label parity metrics remain clean, while full visual certification is honestly withheld
            self.assertEqual(summary["parity_audit"]["missing_figures"], [])
            self.assertEqual(summary["parity_audit"]["missing_tables"], [])
            self.assertEqual(summary["parity_audit"]["leaked_latex_tokens"], [])
            self.assertGreaterEqual(summary["parity_audit"]["pdf_images"], 1)
            self.assertFalse(summary["certified"], "Built-in fallback with flattened tables/images must NEVER self-certify True")
            self.assertIn("flattened_tables", summary["degraded_features"])
            self.assertTrue(summary["certification_reason"])

            # Verify parity audit report records pdf_engine_used, parity_tier & layout_geometry
            self.assertEqual(summary["parity_audit"]["pdf_engine_used"], "builtin")
            self.assertEqual(summary["parity_audit"]["parity_tier"], "text_only_fallback")
            self.assertIn("pdf", summary["parity_audit"]["layout_geometry"])
            self.assertIn("docx", summary["parity_audit"]["layout_geometry"])

            pdf_out = os.path.join(out_dir, "bare_pc_study.pdf")
            docx_out = os.path.join(out_dir, "bare_pc_study.docx")
            bare_reader = PdfReader(pdf_out)
            self.assertGreaterEqual(len(bare_reader.pages), 2)
            self.assertAlmostEqual(float(bare_reader.pages[0].mediabox.width) / 72.0, 210.0 / 25.4, delta=0.05)

            # Verify CLI `multiwriter dual --pdf-engine builtin` reports honest non-certification (rc=1)
            # when tables/visuals are present in built-in fallback mode, and certifies (rc=0) on pure prose!
            def _run_dual_cli(argv):
                if os.name == "nt":
                    from multi_writer.core import doctor as _doctor_mod

                    if _doctor_mod._is_windows_admin_default():
                        with mock.patch.object(_doctor_mod, "_is_windows_admin_default", return_value=False):
                            return cli_main(argv)
                return cli_main(argv)

            cli_out = os.path.join(tmp, "cli_dual_out")
            rc = _run_dual_cli(["dual", tex_path, "-o", cli_out, "--stem", "cli_test", "--pdf-engine", "builtin"])
            self.assertEqual(rc, 1)
            rep_path = os.path.join(cli_out, "cli_test_parity_report.json")
            self.assertTrue(os.path.isfile(rep_path))
            with open(rep_path, "r", encoding="utf-8") as fh:
                rep_json = json.load(fh)
            self.assertEqual(rep_json["pdf_engine_used"], "builtin")
            self.assertEqual(rep_json["parity_tier"], "text_only_fallback")
            self.assertFalse(rep_json["certified"])

            # Pure-prose document (zero images, zero tables, zero OMML math) cleanly verifies text-only fallback
            prose_tex = os.path.join(tmp, "pure_prose.tex")
            with open(prose_tex, "w", encoding="utf-8") as fh:
                fh.write(
                    "\\documentclass[11pt, a4paper]{article}\n"
                    "\\begin{document}\n"
                    "\\section{Introduction}\n"
                    f"{para_block}\n"
                    "\\end{document}\n"
                )
            cli_prose_out = os.path.join(tmp, "cli_prose_out")
            rc_prose = _run_dual_cli(["dual", prose_tex, "-o", cli_prose_out, "--stem", "prose_test", "--pdf-engine", "builtin"])
            self.assertEqual(rc_prose, 0)
            with open(os.path.join(cli_prose_out, "prose_test_parity_report.json"), "r", encoding="utf-8") as fh:
                prose_rep = json.load(fh)
            self.assertEqual(prose_rep["parity_tier"], "text_only_fallback")
            self.assertEqual(prose_rep["degraded_features"], [])
            self.assertTrue(prose_rep["certified"])


if __name__ == "__main__":
    unittest.main()
