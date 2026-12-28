"""
Regression Tests — DOCX Visual Formatting Fidelity Hotfix
======================================================================
Tests all 6 visual formatting fidelity fixes across:
  1. `\\twocolumn[...]` / `@twocolumnfalse` unwrapping & separated frontmatter paragraphs
  2. `\\colorbox` / `\\fcolorbox` / `\\parbox` / `\\textcolor` / `\\dimexpr` / `\\makebox` /
     `\\resizebox` / `\\scalebox` / `\\adjustbox` / `minipage` consumption & shaded abstract block
  3. Inline & OMML math clean rendering (`5{,}927`, `\\ell`, `\\overline{LR}`, `\\hat{\\pi}^{(t)}`,
     `\\bar{\\eta}_{\\text{CPU}}`, standalone `^{*}`/`^{\\dagger}`/`^{\\S}`, `Model~B66`)
  4. `tcolorbox` rendering with nested `\\colorbox`/`\\textcolor` pills, ZERO empty `CalloutQuote`
     ghost paragraphs, and explicit `Normal` style on body paragraphs
  5. Publication-grade multi-panel 10-column & `sidewaystable` landscape Word tables with
     explicit positive DXA `tblW`, `tblLayout="fixed"`, `tblGrid`, `tcW`, adaptive font sizing,
     booktabs rules, panel shading, and `audit_openxml_compliance()` PASS
  6. Tightened `audit_pdf_docx_parity()` leak detection + AST check for 0 silent `except ...: pass`
"""

import ast
import os
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET

from docx import Document
from docx.enum.section import WD_ORIENTATION

from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity
from multiwriter.compiler import compile_overleaf_docx, render_docx_to_builtin_pdf
from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.docx_engine.omml_converter import OMML_NS, latex_equation_to_omml_paras
from multiwriter.parser.latex_ast import parse_latex_document, parse_latex_to_runs
from multiwriter.parser.math_extractor import parse_math_to_runs


W_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_URI = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = f"{{{W_URI}}}"
M = f"{{{M_URI}}}"


def _read_docx_xml(docx_path: str) -> ET.Element:
    with zipfile.ZipFile(docx_path, "r") as zf:
        return ET.fromstring(zf.read("word/document.xml"))


def _para_text(p_el: ET.Element) -> str:
    return "".join(el.text or "" for el in p_el.iter() if el.tag in (f"{W}t", f"{M}t"))


class TestInlineAndOmmlMathFidelity(unittest.TestCase):
    def test_thousands_separator_braces_removed(self):
        for raw, expected in (
            (r"5{,}927", "5,927"),
            (r"18{,}136", "18,136"),
            (r"176{,}882", "176,882"),
            (r"71{,}496", "71,496"),
            (r"\mathbf{1{,}472}", "1,472"),
        ):
            joined = "".join(r["text"] for r in parse_math_to_runs(raw))
            self.assertEqual(joined, expected)
            self.assertNotIn("{", joined)
            self.assertNotIn("}", joined)

    def test_ell_overline_hat_bar_and_scripts(self):
        # \ell(\pi) and \ell'(0)
        ell_pi = "".join(r["text"] for r in parse_math_to_runs(r"\ell(\pi)"))
        self.assertEqual(ell_pi, "ℓ(π)")
        ell_prime = "".join(r["text"] for r in parse_math_to_runs(r"\ell'(0)"))
        self.assertEqual(ell_prime, "ℓ'(0)")

        # \overline{LR} and \overline{\text{LR}}
        for expr in (r"\overline{LR}", r"\overline{\text{LR}}"):
            txt = "".join(r["text"] for r in parse_math_to_runs(expr))
            self.assertNotIn("overline{", txt)
            self.assertNotIn("{", txt)
            self.assertIn("LR", txt)
            self.assertIn("\u0304", txt)

        # \hat{\pi}^{(t)} -> π̂ with superscript (t)
        runs_hat = parse_math_to_runs(r"\hat{\pi}^{(t)}")
        full_hat = "".join(r["text"] for r in runs_hat)
        self.assertNotIn("hat{", full_hat)
        self.assertNotIn("{", full_hat)
        self.assertIn("π\u0302", full_hat)
        self.assertIn("(t)", [r["text"] for r in runs_hat if r.get("sup")])

        # \bar{\eta}_{\text{CPU}} -> η̄ with subscript CPU
        runs_bar = parse_math_to_runs(r"\bar{\eta}_{\text{CPU}}")
        full_bar = "".join(r["text"] for r in runs_bar)
        self.assertNotIn("bar{", full_bar)
        self.assertNotIn("{", full_bar)
        self.assertIn("η\u0304", full_bar)
        self.assertIn("CPU", [r["text"] for r in runs_bar if r.get("sub")])

        # Standalone superscripts (^{1,*}, ^{*}, ^{\dagger}, ^{\ddagger}, ^{\S})
        for expr, expected_sup in (
            (r"^{1,*}", "1,*"),
            (r"^{*}", "*"),
            (r"^{\dagger}", "†"),
            (r"^{\ddagger}", "‡"),
            (r"^{\S}", "§"),
        ):
            runs = parse_math_to_runs(expr)
            sup_texts = [r["text"] for r in runs if r.get("sup")]
            self.assertEqual(sup_texts, [expected_sup], f"Failed for {expr}: {runs}")
            joined = "".join(r["text"] for r in runs)
            self.assertNotIn("{", joined)
            self.assertNotIn("^", joined)

        # Special symbol bases (\mathcal{S}_{QC-Pass}, \mathbb{Z}_{\ge 0}, |_{100-})
        runs_qc = parse_math_to_runs(r"\mathcal{S}_{\text{QC-Pass}}")
        self.assertIn("QC-Pass", [r["text"] for r in runs_qc if r.get("sub")])
        self.assertNotIn("{", "".join(r["text"] for r in runs_qc))

        # Genuine set braces preserved
        runs_set = parse_math_to_runs(r"b \in \{1,\dots,10\}")
        self.assertIn("{1,…,10}", "".join(r["text"] for r in runs_set))

    def test_omml_ell_and_thousands_comma(self):
        paras = latex_equation_to_omml_paras(r"\ell'(0) = N\bigl(\overline{\text{LR}} - 1\bigr), \quad P = 5{,}927")
        self.assertEqual(len(paras), 1)
        all_t = "".join(el.text or "" for el in paras[0].iter(f"{{{OMML_NS}}}t"))
        self.assertIn("ℓ", all_t)
        self.assertNotIn("ell", all_t)
        self.assertIn("5,927", all_t)
        self.assertNotIn("{,}", all_t)

    def test_prose_and_texttt_nonbreaking_tilde(self):
        runs_tt = parse_latex_to_runs(r"Legacy \texttt{Model~B66} and Manuscript~1 (Chapters~\ref{ch:1}) at ~ 90\%.", label_map={"ch:1": "3"})
        joined = "".join(r["text"] for r in runs_tt)
        self.assertIn("Model\u00a0B66", joined)
        self.assertIn("Manuscript\u00a01", joined)
        self.assertIn("Chapters\u00a03", joined)
        self.assertIn("~ 90%", joined)
        self.assertNotIn("Model~B66", joined)
        self.assertNotIn("Manuscript~1", joined)

        # Embedded \color inside \texttt must never leak
        runs_code = parse_latex_to_runs(r"\texttt{\color{codeblue}pg\_*}")
        joined_code = "".join(r["text"] for r in runs_code)
        self.assertEqual(joined_code, "pg_*")
        self.assertNotIn(r"\color", joined_code)


class TestTwocolumnAbstractAndBoxUnwrapping(unittest.TestCase):
    def test_twocolumn_frontmatter_and_shaded_abstract_box(self):
        tex = r"""\documentclass[10pt,a4paper,twocolumn]{article}
\usepackage[a4paper,top=1.9cm,bottom=1.9cm,left=1.65cm,right=1.65cm]{geometry}
\begin{document}
\twocolumn[{%
\begin{@twocolumnfalse}
\vspace*{-0.55cm}
{\footnotesize\bfseries\color{oupblue} GENOME ANALYSIS \hfill ORIGINAL PAPER}\par
\vspace{0.2cm}
{\LARGE\bfseries\color{oupblue!90!black}\raggedright
Combinatorial Optimisation in Exome CNV Discovery\par}
\vspace{0.3cm}
{\normalsize\bfseries
Yonatan Ariel Wolberg$^{1,*}$, Scott Hazelhurst$^{1}$, and Zan\'e Lombard$^{1}$}\par
\vspace{0.12cm}
{\footnotesize\itshape
$^{1}$Division of Human Genetics, University of the Witwatersrand, Johannesburg, South Africa.\par
$^{*}$Correspondence: \href{mailto:yonatan.wolberg@wits.ac.za}{yonatan.wolberg@wits.ac.za}\par}
\vspace{0.25cm}
\noindent\colorbox{absbg}{%
\parbox{\dimexpr\textwidth-2\fboxsep\relax}{%
\small
\textbf{\color{oupblue}Abstract}\par\smallskip
\textbf{Motivation:} Testing $P = 5{,}927$ probes with $\ell(\pi)$ and $\overline{\text{LR}}$.\par\smallskip
\textbf{Results:} Achieved $\hat{\pi}^{(t)} \to 0$ and $\bar{\eta}_{\text{CPU}} = 55.8\%$ on \texttt{Model~B66}.\par\smallskip
\textbf{Keywords:} copy number variation; exome sequencing.
}%
}\par\medskip
\end{@twocolumnfalse}
}]

\section{Introduction}
Body text with \fcolorbox{oupblue}{absbg}{framed}, \scalebox{0.9}{scaled}, \adjustbox{max width=\textwidth}{adjusted}, \makebox[\textwidth][c]{boxed}, and \begin{minipage}[t]{\dimexpr\textwidth-2\fboxsep\relax}minipaged\end{minipage} content.
\end{document}
"""
        with tempfile.TemporaryDirectory() as tmp:
            tex_p = os.path.join(tmp, "paper.tex")
            docx_p = os.path.join(tmp, "paper.docx")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(tex)
            compile_overleaf_docx(tex_p, docx_p)

            ox = audit_openxml_compliance(docx_p)
            self.assertTrue(ox["passed"], f"OpenXML compliance failed: {ox['findings']}")

            root = _read_docx_xml(docx_p)
            body = root.find(f"{W}body")
            body_ps = body.findall(f"./{W}p")
            texts_and_styles = []
            for p in body_ps:
                pPr = p.find(f"{W}pPr")
                st = pPr.find(f"{W}pStyle").get(f"{W}val") if (pPr is not None and pPr.find(f"{W}pStyle") is not None) else None
                texts_and_styles.append((st, _para_text(p)))

            # Separated frontmatter blocks: Banner, Title, Authors, Affiliation, Correspondence, Abstract heading, Motivation, Results, Keywords
            self.assertEqual(texts_and_styles[0][0], "Subtitle")
            self.assertIn("GENOME ANALYSIS", texts_and_styles[0][1])
            self.assertNotIn("[", texts_and_styles[0][1])

            self.assertEqual(texts_and_styles[1][0], "Title")
            self.assertIn("Combinatorial Optimisation", texts_and_styles[1][1])

            self.assertEqual(texts_and_styles[2][0], "Subtitle")
            self.assertIn("Yonatan Ariel Wolberg", texts_and_styles[2][1])
            self.assertNotIn("^{", texts_and_styles[2][1])

            self.assertEqual(texts_and_styles[3][0], "Subtitle")
            self.assertIn("Division of Human Genetics", texts_and_styles[3][1])

            self.assertEqual(texts_and_styles[4][0], "Subtitle")
            self.assertIn("Correspondence", texts_and_styles[4][1])

            # Shaded Abstract paragraphs use CalloutQuote with #F4F7FA shading and #003366 left accent border
            abs_p = body_ps[5]
            self.assertEqual(texts_and_styles[5], ("CalloutQuote", "Abstract"))
            shd = abs_p.find(f".//{W}shd")
            self.assertIsNotNone(shd)
            self.assertEqual(shd.get(f"{W}fill"), "F4F7FA")
            left_bdr = abs_p.find(f".//{W}pBdr/{W}left")
            self.assertIsNotNone(left_bdr)
            self.assertEqual(left_bdr.get(f"{W}color"), "003366")

            # Body paragraph explicitly styled Normal (never style=None)
            intro_body = [t for st, t in texts_and_styles if "minipaged" in t]
            self.assertEqual(len(intro_body), 1)
            intro_styles = [st for st, t in texts_and_styles if "minipaged" in t]
            self.assertEqual(intro_styles, ["Normal"])

            full_text = "\n".join(t for _, t in texts_and_styles)
            for forbidden in ("absbg", "-2Abstract", "oupblue", "dimexpr", "{,}", "overline{", "hat{", "bar{", "ell(", "Model~B66", "^{"):
                self.assertNotIn(forbidden, full_text, f"Forbidden token {forbidden!r} leaked into DOCX")
            for required in ("5,927", "ℓ(π)", "LR\u0304", "π\u0302", "η\u0304", "Model\u00a0B66", "framed", "scaled", "adjusted", "boxed", "minipaged"):
                self.assertIn(required, full_text)


class TestTcolorboxAndZeroGhostParagraphs(unittest.TestCase):
    def test_tcolorbox_pills_and_zero_empty_callout_paragraphs(self):
        tex = r"""\documentclass[11pt,a4paper]{report}
\begin{document}
\chapter*{Publications and Presentations}
Introductory body paragraph.

\begin{tcolorbox}[colback=blue!2!white, colframe=NavyBlue]
    {\large\textbf{\enquote{A bioinformatics workflow for exome CNV analysis}}} \\[0.4em]
    \textbf{Authors:} \textbf{Wolberg, Y.A.}, Hazelhurst, S., Lombard, Z. \\[0.25em]
    \textbf{Event:} SAGS \& SASBi Student Symposium 2024 \\[0.25em]
    \textbf{Format:} \colorbox{NavyBlue!12}{\textcolor{NavyBlue}{\textbf{\footnotesize Rapid-Fire Talk}}} \quad
    \textbf{Date:} 22 September 2024
\end{tcolorbox}

\begin{tcolorbox}[colback=teal!2!white, colframe=TealBlue]
    {\large\textbf{\enquote{Poster Presentation Entry}}} \\[0.4em]
    \textbf{Format:} \colorbox{TealBlue!15}{\textcolor{TealBlue!80!black}{\textbf{\footnotesize Poster Presentation}}} \\[0.3em]
    \begin{flushright}
        \textbf{Yonatan Ariel Wolberg} \\
        (Signature)
    \end{flushright}
\end{tcolorbox}
\end{document}
"""
        with tempfile.TemporaryDirectory() as tmp:
            tex_p = os.path.join(tmp, "pubs.tex")
            docx_p = os.path.join(tmp, "pubs.docx")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(tex)
            compile_overleaf_docx(tex_p, docx_p)

            ox = audit_openxml_compliance(docx_p)
            self.assertTrue(ox["passed"], f"OpenXML compliance failed: {ox['findings']}")

            root = _read_docx_xml(docx_p)
            # Zero empty ghost CalloutQuote paragraphs anywhere in document
            empty_callouts = []
            for p in root.iter(f"{W}p"):
                pPr = p.find(f"{W}pPr")
                st = pPr.find(f"{W}pStyle").get(f"{W}val") if (pPr is not None and pPr.find(f"{W}pStyle") is not None) else None
                if st == "CalloutQuote" and not _para_text(p).strip():
                    empty_callouts.append(p)
            self.assertEqual(len(empty_callouts), 0, f"Found {len(empty_callouts)} empty CalloutQuote ghost paragraphs")

            all_txt = "\n".join(_para_text(p) for p in root.iter(f"{W}p"))
            self.assertIn("Rapid-Fire Talk", all_txt)
            self.assertIn("Poster Presentation", all_txt)
            self.assertNotIn("NavyBlue!12", all_txt)
            self.assertNotIn("TealBlue!15", all_txt)
            self.assertNotIn("2024Format:", all_txt)


class TestPublicationTablesAndLandscape(unittest.TestCase):
    def test_ten_column_multipanel_table_and_sidewaystable(self):
        tex = r"""\documentclass[10pt,a4paper]{article}
\usepackage[a4paper,top=1.9cm,bottom=1.9cm,left=1.65cm,right=1.65cm]{geometry}
\begin{document}
\section{Benchmarks}
Results appear in Table~\ref{tab:wide10} and Table~\ref{tab:sideways}.

\begin{table*}[t]
\centering
\caption{\textbf{Multi-panel 10-column benchmark} across $P = 5{,}927$ probes.}
\label{tab:wide10}
\begin{tabular}{lccccccccc}
\toprule
\multicolumn{10}{l}{\textbf{Panel A: Segment Benchmarks ($18{,}136$ Calls)}} \\
\midrule
\textbf{Model} & \textbf{Thresh.} & \textbf{ROC} & \textbf{PR} & \textbf{Rec.} & \textbf{Prec.} & \textbf{$F_2$} & \textbf{MCC} & \textbf{ECE} & \textbf{Note} \\
\midrule
\rowcolor{rowhl}\textbf{CatBoost 46f}$^{*}$ & 0.1112 & 0.9235 & 0.3373 & 0.5164 & 0.2158 & 0.4038 & 0.3271 & 0.0027 & Baseline \\
\midrule
\multicolumn{10}{l}{\textbf{Panel B: Probe Contingency ($P = 5{,}927$)}} \\
\midrule
DRAGEN~v4.4.6$^{\dagger}$ & 0.5000 & 0.9669 & 0.1444 & 0.9669 & 0.1444 & 0.4521 & 0.3734 & 0.0100 & Pre-IAF \\
\bottomrule
\end{tabular}
{\scriptsize\raggedright $^{\dagger}$Matched pre-IAF commercial baseline.\par}
\end{table*}

\begin{sidewaystable}[p]
\centering
\caption{Explicit sideways landscape table.}
\label{tab:sideways}
\begin{tabular}{lcc}
\toprule
\textbf{Metric} & \textbf{Linear} & \textbf{Pangenome} \\
\midrule
Recall & 0.9100 & 0.9520 \\
\bottomrule
\end{tabular}
\end{sidewaystable}

Final body paragraph back in portrait orientation.
\end{document}
"""
        with tempfile.TemporaryDirectory() as tmp:
            tex_p = os.path.join(tmp, "tables.tex")
            docx_p = os.path.join(tmp, "tables.docx")
            with open(tex_p, "w", encoding="utf-8") as fh:
                fh.write(tex)
            compile_overleaf_docx(tex_p, docx_p)

            ox = audit_openxml_compliance(docx_p)
            self.assertTrue(ox["passed"], f"OpenXML compliance failed: {ox['findings']}")
            self.assertTrue(ox["body_font_consistent"])
            self.assertEqual(ox["data_tables"], 2)

            doc = Document(docx_p)
            orientations = [sec.orientation for sec in doc.sections]
            self.assertIn(WD_ORIENTATION.LANDSCAPE, orientations)
            self.assertEqual(orientations[-1], WD_ORIENTATION.PORTRAIT)

            root = _read_docx_xml(docx_p)
            tbls = root.findall(f".//{W}tbl")
            self.assertEqual(len(tbls), 2)

            # Verify BOTH tables have positive DXA tblW, tblLayout=fixed, valid tblGrid & tcW
            for tbl in tbls:
                tblPr = tbl.find(f"{W}tblPr")
                tw = tblPr.find(f"{W}tblW")
                self.assertIsNotNone(tw)
                self.assertEqual(tw.get(f"{W}type"), "dxa")
                tw_val = int(tw.get(f"{W}w", "0"))
                self.assertGreater(tw_val, 5000)

                lay = tblPr.find(f"{W}tblLayout")
                self.assertIsNotNone(lay)
                self.assertEqual(lay.get(f"{W}type"), "fixed")

                gcols = tbl.findall(f"./{W}tblGrid/{W}gridCol")
                self.assertGreater(len(gcols), 0)
                self.assertEqual(sum(int(gc.get(f"{W}w", "0")) for gc in gcols), tw_val)

                for tc in tbl.findall(f".//{W}tc"):
                    tcw = tc.find(f"./{W}tcPr/{W}tcW")
                    self.assertIsNotNone(tcw)
                    self.assertEqual(tcw.get(f"{W}type"), "dxa")
                    self.assertGreater(int(tcw.get(f"{W}w", "0")), 0)

            # Verify 10-column table specifically: 10 gridCols, 7.5pt (sz=15) adaptive font, authentic Booktabs rules
            t10 = tbls[0]
            self.assertEqual(len(t10.findall(f"./{W}tblGrid/{W}gridCol")), 10)
            tr0 = t10.findall(f"./{W}tr")[0]
            bdr0 = tr0.find(f".//{W}tcPr/{W}tcBorders")
            self.assertIsNotNone(bdr0)
            self.assertEqual(bdr0.find(f"{W}bottom").get(f"{W}color"), "000000")
            # Pure Booktabs: no dark-navy banner override or alternating zebra fills
            fills10 = {el.get(f"{W}fill") for el in t10.findall(f".//{W}shd")}
            self.assertNotIn("003366", fills10)
            self.assertNotIn("1E3A8A", fills10)
            self.assertNotIn("F8FAFC", fills10)
            sz_vals = {el.get(f"{W}val") for el in t10.findall(f".//{W}rPr/{W}sz")}
            self.assertIn("15", sz_vals)

            # Verify post-tabular {\scriptsize ...} footnote was preserved and zero raw leaks exist
            all_txt = "\n".join(_para_text(p) for p in root.iter(f"{W}p"))
            self.assertIn("Matched pre-IAF commercial baseline.", all_txt)
            self.assertIn("5,927", all_txt)
            self.assertNotIn("{,}", all_txt)
            self.assertNotIn("^{*}", all_txt)
            self.assertNotIn("^{†}", all_txt)


class TestTightenedParityLeakDetectorAndAstHygiene(unittest.TestCase):
    def test_parity_auditor_flags_leaked_box_and_math_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            clean_docx = os.path.join(tmp, "clean.docx")
            ref_pdf = os.path.join(tmp, "ref.pdf")
            b = DocxBuilder(title="Clean")
            b.add_paragraph("Evaluation across 5,927 validated probes with recall 0.9281 and precision 0.5967.")
            b.save(clean_docx)
            b.cleanup()
            render_docx_to_builtin_pdf(clean_docx, ref_pdf)

            for bad_token in (
                "absbg-2Abstract",
                "5{,}927",
                "overline{LR}",
                "hat{π}",
                "bar{η}",
                "^{*}",
                "^{†}",
                "ell(π)",
                "NavyBlue!12",
                "[  GENOME ANALYSIS",
            ):
                bad_docx = os.path.join(tmp, "bad.docx")
                d = Document()
                d.add_paragraph(f"Evaluation across 5,927 validated probes with recall 0.9281 and precision 0.5967. {bad_token}")
                d.save(bad_docx)
                res = audit_pdf_docx_parity(ref_pdf, bad_docx)
                self.assertFalse(res["passed"], f"Parity auditor failed to reject leaked token {bad_token!r}")
                self.assertGreater(len(res["leaked_latex_tokens"]), 0, f"No leak recorded for {bad_token!r}")

    def test_zero_silent_except_pass_in_owned_modules(self):
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        owned = [
            "multiwriter/parser/latex_ast.py",
            "multiwriter/parser/math_extractor.py",
            "multiwriter/docx_engine/builder.py",
            "multiwriter/docx_engine/omml_converter.py",
            "multiwriter/auditor/pdf_docx_parity.py",
        ]
        for rel in owned:
            full = os.path.join(repo_root, rel)
            with open(full, "r", encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=full)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        self.fail(f"Silent `except ...: pass` found in {rel}:{node.lineno}")


if __name__ == "__main__":
    unittest.main()
