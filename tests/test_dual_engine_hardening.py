"""
Comprehensive Hardening & Regression Tests for the Multi-Writer Dual-Engine (`multiwriter/`).
Covers Phase 0 defects D02, D08, and D13:
  1. Zip Slip, symlink, and Zip Bomb enforcement + TeX compiler hardening & log error parsing
  2. Inline math longest-first boundary regex, calculus/set symbols, and \\sqrt[n]{x}
  3. Native OOXML OMML matrices, \\partial/\\nabla/n-ary/stacking, unary minus, <m:eqArr>, subequations
  4. Subfigure caption isolation, natbib, multi-label \\cref, \\graphicspath, @string, 2020a/b,
     bookmarks/hyperlinks, real Word TOC field, unlinked landscape headers/footers, documentclass, lazy init
  5. Strict non-greenwashing OpenXML compliance and PDF <-> DOCX parity auditor gates
"""

import inspect
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Pt
from PIL import Image

from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.auditor.pdf_docx_parity import audit_pdf_docx_parity
from multiwriter.compiler import (
    _build_latexmk_cmd,
    _build_pdflatex_cmd,
    _build_tex_env,
    compile_overleaf_docx,
    compile_overleaf_pdf,
    count_latex_log_errors,
)
from multiwriter.docx_engine import omml_converter
from multiwriter.docx_engine.builder import DocxBuilder
from multiwriter.docx_engine.omml_converter import (
    OMML_NS,
    latex_equation_to_omml_paras,
    latex_subequations_to_omml_rows,
)
from multiwriter.docx_engine.page_layout import end_landscape_section, start_landscape_section
from multiwriter.parser.bib_resolver import (
    format_bibliography_entry,
    format_citation_narrative,
    format_citation_short,
    parse_bib_text,
)
from multiwriter.parser.latex_ast import (
    clean_plain_text,
    extract_latex_caption,
    parse_latex_document,
    parse_latex_to_runs,
    sanitize_bookmark_name,
)
from multiwriter.parser.math_extractor import parse_math_to_runs, unwrap_latex_sqrts
from multiwriter.parser.overleaf_project import (
    build_ast_metadata,
    load_overleaf_project,
    parse_graphics_paths,
    safe_extract_zip,
)


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = {"w": W_NS, "m": OMML_NS}


def _collect_omml_texts(el) -> list:
    return [t.text for t in el.findall(f".//{{{OMML_NS}}}t") if t.text is not None]


def _make_tiny_png(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im = Image.new("RGB", (64, 48), color=(30, 58, 138))
    im.save(path)


class TestSecurityAndCompilerHardening(unittest.TestCase):
    def test_safe_extract_zip_blocks_zip_slip_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            z_slip = os.path.join(tmp, "slip.zip")
            with zipfile.ZipFile(z_slip, "w") as zf:
                zf.writestr("../../outside.tex", "evil")
            with self.assertRaises(ValueError):
                safe_extract_zip(z_slip, os.path.join(tmp, "out1"))

            z_sym = os.path.join(tmp, "sym.zip")
            with zipfile.ZipFile(z_sym, "w") as zf:
                zi = zipfile.ZipInfo("link.tex")
                zi.create_system = 3
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, "/etc/passwd")
            with self.assertRaises(ValueError):
                safe_extract_zip(z_sym, os.path.join(tmp, "out2"))

    def test_safe_extract_zip_enforces_zip_bomb_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1. File count limit
            z_many = os.path.join(tmp, "many.zip")
            with zipfile.ZipFile(z_many, "w") as zf:
                for idx in range(8):
                    zf.writestr(f"f_{idx}.txt", "ok")
            with self.assertRaises(ValueError):
                safe_extract_zip(z_many, os.path.join(tmp, "out_many"), max_files=5)

            # 2. Total uncompressed bytes limit
            z_big = os.path.join(tmp, "big.zip")
            with zipfile.ZipFile(z_big, "w", compression=zipfile.ZIP_STORED) as zf:
                zf.writestr("a.bin", b"A" * 1024)
                zf.writestr("b.bin", b"B" * 1024)
            with self.assertRaises(ValueError):
                safe_extract_zip(z_big, os.path.join(tmp, "out_big"), max_total_bytes=1500)

            # 3. Suspicious compression ratio (Zip Bomb of zeros)
            z_bomb = os.path.join(tmp, "bomb.zip")
            with zipfile.ZipFile(z_bomb, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("zeros.dat", b"\x00" * (256 * 1024))
            with self.assertRaises(ValueError):
                safe_extract_zip(z_bomb, os.path.join(tmp, "out_bomb"))

            # 4. Oversized single member
            z_mem = os.path.join(tmp, "mem.zip")
            with zipfile.ZipFile(z_mem, "w", compression=zipfile.ZIP_STORED) as zf:
                zf.writestr("big.bin", b"X" * 2048)
            with self.assertRaises(ValueError):
                safe_extract_zip(z_mem, os.path.join(tmp, "out_mem"), max_member_bytes=1024)

    def test_tex_env_and_command_hardening(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _build_tex_env(tmp)
            self.assertEqual(env.get("openin_any"), "p")
            self.assertEqual(env.get("openout_any"), "p")

        cmd_default = _build_latexmk_cmd("/usr/bin/latexmk", "main.tex")
        self.assertIn("-norc", cmd_default)
        self.assertIn("-no-shell-escape", cmd_default)
        self.assertTrue(any("--" in arg for arg in cmd_default))
        self.assertEqual(cmd_default[-1], "./main.tex")

        cmd_trusted = _build_latexmk_cmd("/usr/bin/latexmk", "main.tex", allow_trusted_rc=True)
        self.assertNotIn("-norc", cmd_trusted)
        self.assertIn("-no-shell-escape", cmd_trusted)

        cmd_pdf = _build_pdflatex_cmd("/usr/bin/pdflatex", "main.tex")
        self.assertIn("-no-shell-escape", cmd_pdf)
        self.assertEqual(cmd_pdf[-2:], ["--", "./main.tex"])

        with self.assertRaises(ValueError):
            _build_latexmk_cmd("/usr/bin/latexmk", "$(id).tex")
        with self.assertRaises(ValueError):
            _build_pdflatex_cmd("/usr/bin/pdflatex", "bad;rm.tex")

    def test_count_latex_log_errors_traditional_and_file_line(self):
        sample_log = "\n".join([
            "This is pdfTeX, Version 3.14159265",
            "LaTeX Warning: Reference `fig:x' on page 1 undefined on input line 12.",
            "./main.tex:12: Warning: harmless package notice",
            "./main.tex:14: Info: font info",
            "./main.tex:15: Overfull \\hbox (12.0pt too wide) in paragraph at lines 15--16",
            "https://example.org:443: not a TeX error",
            "2026-12-22 12:34:56: timestamp line",
            "./main.tex:42: Undefined control sequence.",
            "chapters/ch1.tex:88: LaTeX Error: Environment foo undefined.",
            "! Emergency stop.",
            "!  ==> Fatal error occurred, no output PDF file produced!",
        ])
        self.assertEqual(count_latex_log_errors(sample_log), 4)

    def test_live_compile_strips_malicious_latexmkrc_and_detects_file_line_error(self):
        env = _build_tex_env(tempfile.gettempdir())
        if not (shutil.which("latexmk", path=env["PATH"]) or shutil.which("pdflatex", path=env["PATH"])):
            self.skipTest("Neither latexmk nor pdflatex available")

        with tempfile.TemporaryDirectory() as tmp:
            pwn_marker = os.path.join(tmp, "pwned_marker.txt")
            mal_zip = os.path.join(tmp, "untrusted.zip")
            with zipfile.ZipFile(mal_zip, "w") as zf:
                zf.writestr(
                    "main.tex",
                    "\\documentclass{article}\n\\begin{document}\nHello hardened TeX.\n\\end{document}\n",
                )
                zf.writestr("latexmkrc", f'system("touch {pwn_marker}");\n')
                zf.writestr(".latexmkrc", f'system("touch {pwn_marker}");\n')

            out_pdf = os.path.join(tmp, "out.pdf")
            res = compile_overleaf_pdf(mal_zip, out_pdf, timeout_sec=60)
            self.assertFalse(os.path.exists(pwn_marker), "Untrusted latexmkrc must NEVER execute!")
            self.assertEqual(len(res["stripped_rc_files"]), 2)
            self.assertTrue(res["passed"], f"Expected clean compile: {res}")
            self.assertEqual(res["latex_errors"], 0)
            self.assertTrue(os.path.isfile(out_pdf))

            # Verify -file-line-error is counted as an error and fails passed=False
            bad_tex = os.path.join(tmp, "broken.tex")
            with open(bad_tex, "w", encoding="utf-8") as fh:
                fh.write("\\documentclass{article}\n\\begin{document}\n\\totallyUndefinedCmd\n\\end{document}\n")
            bad_res = compile_overleaf_pdf(bad_tex, os.path.join(tmp, "broken.pdf"), timeout_sec=60)
            self.assertFalse(bad_res["passed"])
            self.assertGreaterEqual(bad_res["latex_errors"], 1)

    def test_live_compile_nomenclature_fallback_without_latexmkrc(self):
        env = _build_tex_env(tempfile.gettempdir())
        makeindex_bin = shutil.which("makeindex", path=env["PATH"])
        if not (
            (shutil.which("latexmk", path=env["PATH"]) or shutil.which("pdflatex", path=env["PATH"]))
            and makeindex_bin
        ):
            self.skipTest("TeX compiler or makeindex unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            # Create a self-contained project with local .texmf/nomencl.ist and minimal .nlo -> .nls flow
            proj = os.path.join(tmp, "proj")
            texmf = os.path.join(proj, ".texmf")
            os.makedirs(texmf, exist_ok=True)
            with open(os.path.join(texmf, "nomencl.ist"), "w", encoding="utf-8") as fh:
                fh.write(
                    'keyword "\\\\nomenclatureentry"\n'
                    'preamble "\\\\begin{thenomenclature}\\n"\n'
                    'postamble "\\\\end{thenomenclature}\\n"\n'
                    'group_skip ""\n'
                    'delim_0 ""\n'
                    'delim_1 ""\n'
                    'delim_2 ""\n'
                )
            # Minimal LaTeX file that emits .nlo on pass 1 and inputs .nls on pass 2 (just like nomencl.sty)
            with open(os.path.join(proj, "main.tex"), "w", encoding="utf-8") as fh:
                fh.write(
                    "\\documentclass{article}\n"
                    "\\newenvironment{thenomenclature}{\\begin{itemize}}{\\end{itemize}}\n"
                    "\\newwrite\\nloout\n"
                    "\\begin{document}\n"
                    "Sample body text.\n"
                    "\\immediate\\openout\\nloout=main.nlo\n"
                    "\\immediate\\write\\nloout{\\string\\nomenclatureentry{omml@OMML Office Math Markup Language}{1}}\n"
                    "\\immediate\\closeout\\nloout\n"
                    "\\IfFileExists{main.nls}{\\input{main.nls}}{}\n"
                    "\\end{document}\n"
                )
            out_pdf = os.path.join(tmp, "nom.pdf")
            work_dir = os.path.join(tmp, "work")
            res = compile_overleaf_pdf(proj, out_pdf, work_dir=work_dir, timeout_sec=60)
            self.assertTrue(res["passed"], f"Nomenclature fallback compile failed without .latexmkrc: {res}")
            self.assertTrue(os.path.isfile(os.path.join(work_dir, "src", "main.nls")))
            from pypdf import PdfReader
            pdf_text = "\n".join((p.extract_text() or "") for p in PdfReader(out_pdf).pages)
            pdf_text = pdf_text.replace("ﬃ", "ffi").replace("ﬁ", "fi").replace("ﬂ", "fl")
            self.assertIn("Office Math Markup Language", pdf_text)


class TestInlineMathHardening(unittest.TestCase):
    def test_live_probe_no_prefix_corruption(self):
        runs = parse_math_to_runs(r"\int_0^\infty f(x) \ge 0, x \le 1, y \ne 2, a \simeq b")
        joined = "".join(r["text"] for r in runs)
        for bad in ("∈t", "∈fty", "ge", "le", "ne", "~eq"):
            self.assertNotIn(bad, joined, f"Corrupted token {bad!r} in {joined!r}")
        for good in ("∫", "∞", "≥", "≤", "≠", "≃"):
            self.assertIn(good, joined, f"Expected symbol {good!r} in {joined!r}")
        sub_texts = [r["text"] for r in runs if r.get("sub")]
        sup_texts = [r["text"] for r in runs if r.get("sup")]
        self.assertIn("0", sub_texts)
        self.assertIn("∞", sup_texts)

    def test_calculus_and_set_symbols(self):
        expr = r"\iint_D \partial f + \oint_C \nabla g, A \subset B \subseteq C, X \cup Y \cap Z"
        joined = "".join(r["text"] for r in parse_math_to_runs(expr))
        for sym in ("∬", "∂", "∮", "∇", "⊂", "⊆", "∪", "∩"):
            self.assertIn(sym, joined)

    def test_unwrap_latex_sqrts_optional_degree(self):
        self.assertEqual(unwrap_latex_sqrts(r"\sqrt[3]{x}"), "³√(x)")
        self.assertEqual(unwrap_latex_sqrts(r"\sqrt[n]{x+1}"), "ⁿ√(x+1)")
        self.assertEqual(unwrap_latex_sqrts(r"\sqrt[k]{a}"), "(k)√(a)")
        self.assertEqual(unwrap_latex_sqrts(r"\sqrt{\sqrt[3]{x}}"), "√(³√(x))")


class TestNativeOmmlHardening(unittest.TestCase):
    def test_omml_pmatrix_partial_and_nabla(self):
        expr = r"\nabla f = \frac{\partial}{\partial x}\begin{pmatrix} a & b \\ c & d \end{pmatrix}"
        paras = latex_equation_to_omml_paras(expr)
        self.assertEqual(len(paras), 1)
        omp = paras[0]

        # Matrix <m:m> inside <m:d> with () delimiters
        mat = omp.find(f".//{{{OMML_NS}}}m")
        self.assertIsNotNone(mat, "Expected native OOXML <m:m> matrix element")
        rows = mat.findall(f"./{{{OMML_NS}}}mr")
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(rows[0].findall(f"./{{{OMML_NS}}}e")), 2)

        delim = omp.find(f".//{{{OMML_NS}}}d/{{{OMML_NS}}}dPr")
        self.assertIsNotNone(delim)
        self.assertEqual(delim.find(f"{{{OMML_NS}}}begChr").get(f"{{{OMML_NS}}}val"), "(")
        self.assertEqual(delim.find(f"{{{OMML_NS}}}endChr").get(f"{{{OMML_NS}}}val"), ")")

        texts = _collect_omml_texts(omp)
        self.assertIn("∇", texts)
        self.assertIn("∂", texts)
        for literal in ("nabla", "partial", "begin", "pmatrix", "end"):
            self.assertNotIn(literal, texts)

    def test_omml_all_matrix_variants_and_array(self):
        for env, beg, end in [
            ("bmatrix", "[", "]"),
            ("vmatrix", "|", "|"),
            ("Bmatrix", "{", "}"),
            ("Vmatrix", "‖", "‖"),
        ]:
            paras = latex_equation_to_omml_paras(rf"\begin{{{env}}} 1 & 2 \\ 3 & 4 \end{{{env}}}")
            self.assertEqual(len(paras), 1)
            self.assertIsNotNone(paras[0].find(f".//{{{OMML_NS}}}m"))
            dpr = paras[0].find(f".//{{{OMML_NS}}}d/{{{OMML_NS}}}dPr")
            self.assertEqual(dpr.find(f"{{{OMML_NS}}}begChr").get(f"{{{OMML_NS}}}val"), beg)
            self.assertEqual(dpr.find(f"{{{OMML_NS}}}endChr").get(f"{{{OMML_NS}}}val"), end)

        arr_paras = latex_equation_to_omml_paras(r"\begin{array}{lcr} x & y & z \\ 1 & 2 & 3 \end{array}")
        mat = arr_paras[0].find(f".//{{{OMML_NS}}}m")
        self.assertIsNotNone(mat)
        aligns = [el.get(f"{{{OMML_NS}}}val") for el in mat.findall(f".//{{{OMML_NS}}}mcJc")]
        self.assertEqual(aligns, ["left", "center", "right"])

    def test_omml_nary_stacking_and_braces(self):
        expr = (
            r"\iint_D f + \oint_C g + \bigcup_{i=1}^n A_i + \bigcap_{j=1}^m B_j "
            r"\overset{\text{def}}{=} \underset{k}{\min} \underbrace{x + y}_{2} + \overbrace{a + b}^{n}"
        )
        paras = latex_equation_to_omml_paras(expr)
        omp = paras[0]
        nary_chrs = [el.get(f"{{{OMML_NS}}}val") for el in omp.findall(f".//{{{OMML_NS}}}naryPr/{{{OMML_NS}}}chr")]
        for sym in ("∬", "∮", "⋃", "⋂"):
            self.assertIn(sym, nary_chrs)
        self.assertIsNotNone(omp.find(f".//{{{OMML_NS}}}limUpp"))
        self.assertIsNotNone(omp.find(f".//{{{OMML_NS}}}limLow"))
        grp_chrs = [el.get(f"{{{OMML_NS}}}val") for el in omp.findall(f".//{{{OMML_NS}}}groupChrPr/{{{OMML_NS}}}chr")]
        self.assertIn("\u23df", grp_chrs)
        self.assertIn("\u23de", grp_chrs)

    def test_omml_unary_vs_binary_minus(self):
        p_unary = latex_equation_to_omml_paras(r"-x = (-y) + a - b")
        texts = _collect_omml_texts(p_unary[0])
        self.assertEqual(texts[0], "−")
        self.assertIn(" − ", texts)
        # Ensure (-y) has tight unary minus right after '('
        idx_paren = texts.index("(")
        self.assertEqual(texts[idx_paren + 1], "−")
        self.assertEqual(texts[idx_paren + 2], "y")

    def test_omml_multiline_align_uses_single_eqarr_and_subequations_per_line(self):
        align_blk = r"""
        \begin{align}
          y_1 &= a x + b \\
          y_2 &= c x + d
        \end{align}
        """
        paras = latex_equation_to_omml_paras(align_blk)
        self.assertEqual(len(paras), 1, "Multi-line align should emit a single <m:oMathPara> with <m:eqArr>")
        eq_arr = paras[0].find(f".//{{{OMML_NS}}}eqArr")
        self.assertIsNotNone(eq_arr)
        self.assertEqual(len(eq_arr.findall(f"./{{{OMML_NS}}}e")), 2)
        self.assertGreaterEqual(len(eq_arr.findall(f".//{{{OMML_NS}}}aln")), 2)

        subeq_blk = r"""
        \begin{subequations}\label{eq:system}
        \begin{align}
          E &= m c^2 \label{eq:energy} \\
          p &= m v \label{eq:momentum}
        \end{align}
        \end{subequations}
        """
        rows = latex_subequations_to_omml_rows(subeq_blk, base_num="3.1")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][1], "3.1a")
        self.assertEqual(rows[1][1], "3.1b")
        self.assertIn("eq:system", rows[0][2])
        self.assertIn("eq:energy", rows[0][2])
        self.assertIn("eq:momentum", rows[1][2])

    def test_no_hardcoded_genomics_identifiers_in_omml(self):
        src = inspect.getsource(omml_converter)
        for token in ('"CNQ"', '"PUE"', '"DUP"', '"DEL"'):
            self.assertNotIn(token, src)
        # Generalized ALL-CAPS >=3 acronym still stays upright (<m:nor/>)
        p = latex_equation_to_omml_paras(r"AUC = 0.95")[0]
        first_r = p.find(f".//{{{OMML_NS}}}r")
        self.assertIsNotNone(first_r.find(f".//{{{OMML_NS}}}nor"))


class TestLatexAstCitationsCrossRefsAndBuilder(unittest.TestCase):
    def test_subfigure_caption_isolation(self):
        fig_tex = r"""
        \begin{figure}[htbp]
          \begin{subfigure}{0.48\textwidth}
            \includegraphics{panel_a.png}
            \caption{Subfigure A caption}
            \label{fig:sub_a}
          \end{subfigure}
          \begin{subfigure}{0.48\textwidth}
            \includegraphics{panel_b.png}
            \caption{Subfigure B caption}
            \label{fig:sub_b}
          \end{subfigure}
          \caption{True main parent figure caption}
          \label{fig:parent_main}
        \end{figure}
        """
        self.assertEqual(extract_latex_caption(fig_tex), "True main parent figure caption")
        label_map, _, _, lof, _ = build_ast_metadata(fig_tex, documentclass="article")
        self.assertEqual(label_map.get("fig:parent_main"), "1")
        self.assertEqual(label_map.get("fig:sub_a"), "1a")
        self.assertEqual(label_map.get("fig:sub_b"), "1b")
        self.assertEqual(lof[0]["caption"], "True main parent figure caption")

    def test_natbib_citations_string_macros_and_year_disambiguation(self):
        bib_raw = r"""
        @string{natgen = "Nature Genetics"}
        @string{supp = " Supplement"}

        @article{smith2020alpha,
          author = {Smith, Jane and Doe, John},
          title = {Alpha analysis},
          journal = natgen # supp,
          year = {2020},
          month = jan
        }
        @article{smith2020beta,
          author = {Smith, Jane and Doe, John},
          title = {Beta analysis},
          journal = natgen,
          year = {2020}
        }
        """
        bib_db = parse_bib_text(bib_raw)
        self.assertEqual(bib_db["smith2020alpha"]["journal"], "Nature Genetics Supplement")
        self.assertEqual(bib_db["smith2020alpha"]["month"], "January")
        self.assertEqual(bib_db["smith2020beta"]["journal"], "Nature Genetics")

        self.assertEqual(format_citation_short("smith2020alpha", bib_db), "Smith and Doe, 2020a")
        self.assertEqual(format_citation_short("smith2020beta", bib_db), "Smith and Doe, 2020b")
        self.assertEqual(format_citation_narrative("smith2020beta", bib_db), "Smith and Doe (2020b)")
        self.assertIn("2020a.", format_bibliography_entry("smith2020alpha", bib_db))
        self.assertIn("2020b.", format_bibliography_entry("smith2020beta", bib_db))

        cited = []
        txt = clean_plain_text(
            r"As shown by \citet{smith2020alpha} \citep[see][p.~4]{smith2020beta}, "
            r"also \citealp{smith2020alpha}, \citealt{smith2020beta}, "
            r"\citeauthor{smith2020alpha} in \citeyear{smith2020beta}.",
            bib_db=bib_db,
            cited_keys=cited,
        )
        self.assertIn("Smith and Doe (2020a)", txt)
        self.assertIn("(see Smith and Doe, 2020b, p. 4)", txt)
        self.assertIn("Smith and Doe, 2020a", txt)
        self.assertIn("Smith and Doe 2020b", txt)
        self.assertIn("Smith and Doe in 2020b", txt)
        self.assertEqual(set(cited), {"smith2020alpha", "smith2020beta"})

    def test_multilabel_cref_and_href_runs(self):
        lmap = {"fig:a": "1.1", "fig:b": "1.2", "eq:one": "2.1", "sec:intro": "1"}
        nmap = {"sec:intro": "Introduction"}
        runs = parse_latex_to_runs(
            r"See \cref{fig:a,fig:b}, \Cref{fig:a,fig:b}, \eqref{eq:one}, \nameref{sec:intro}, "
            r"and \href{https://example.org/docs}{Docs}.",
            label_map=lmap,
            nameref_map=nmap,
        )
        full = "".join(r["text"] for r in runs)
        self.assertIn("figures 1.1 and 1.2", full)
        self.assertIn("Figures 1.1 and 1.2", full)
        self.assertIn("(2.1)", full)
        self.assertIn("Introduction", full)
        self.assertIn("Docs", full)

        anchors = {r.get("anchor") for r in runs if r.get("anchor")}
        self.assertIn(sanitize_bookmark_name("fig:a"), anchors)
        self.assertIn(sanitize_bookmark_name("fig:b"), anchors)
        self.assertIn(sanitize_bookmark_name("eq:one"), anchors)
        self.assertIn(sanitize_bookmark_name("sec:intro"), anchors)
        urls = {r.get("url") for r in runs if r.get("url")}
        self.assertIn("https://example.org/docs", urls)

    def test_article_documentclass_graphicspath_bookmarks_hyperlinks_toc_and_landscape_unlinking(self):
        with tempfile.TemporaryDirectory() as tmp:
            img_dir = os.path.join(tmp, "custom_figs")
            _make_tiny_png(os.path.join(img_dir, "plot1.png"))
            _make_tiny_png(os.path.join(img_dir, "plot2.png"))

            tex_path = os.path.join(tmp, "paper.tex")
            tex_src = r"""
\documentclass{article}
\title{Hardened Article Test}
\graphicspath{{custom_figs/}}
\begin{document}
\tableofcontents

\section{Introduction}\label{sec:intro}
Refer to \ref{sec:intro}, \cref{fig:a,fig:b}, \eqref{eq:first}, and \href{https://example.org}{Example Site}.

\subsection{Background}\label{sec:bg}
Inline math: $\int_0^\infty f(x) \ge 0$.

\begin{figure}[htbp]
  \begin{subfigure}{0.45\textwidth}
    \includegraphics{plot1}
    \caption{Left panel}
    \label{fig:a}
  \end{subfigure}
  \begin{subfigure}{0.45\textwidth}
    \includegraphics{plot2}
    \caption{Right panel}
    \label{fig:b}
  \end{subfigure}
  \caption{Combined comparison plot}
  \label{fig:main}
\end{figure}

\begin{subequations}\label{eq:sys}
\begin{align}
  a &= -b \label{eq:first} \\
  c &= d \label{eq:second}
\end{align}
\end{subequations}

\begin{table}[htbp]
\caption{Wide Metrics}\label{tab:wide}
\begin{tabular}{l c c c c c}
\toprule
A & B & C & D & E & F \\
\midrule
1 & 2 & 3 & 4 & 5 & 6 \\
\bottomrule
\end{tabular}
\end{table}
\end{document}
"""
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(tex_src)

            proj = load_overleaf_project(tex_path)
            self.assertEqual(proj.documentclass, "article")
            self.assertEqual(proj.graphics_paths, ["custom_figs/"])
            proj.cleanup()

            out_docx = os.path.join(tmp, "paper.docx")
            res = compile_overleaf_docx(tex_path, out_docx)
            self.assertTrue(res["passed"])
            self.assertEqual(res["stats"]["embedded_images"], 2)

            # Inspect generated DOCX XML directly
            with zipfile.ZipFile(out_docx, "r") as zf:
                doc_xml = ET.fromstring(zf.read("word/document.xml"))
                rels_xml = zf.read("word/_rels/document.xml.rels").decode("utf-8")
                settings_xml = zf.read("word/settings.xml").decode("utf-8")

            # 1. Article \section -> Heading 1, \subsection -> Heading 2
            heading_styles = {}
            for p in doc_xml.findall(".//w:p", NS):
                ps = p.find("w:pPr/w:pStyle", NS)
                if ps is not None:
                    sval = ps.get(f"{{{W_NS}}}val", "")
                    txt = "".join(t.text or "" for t in p.findall(".//w:t", NS))
                    if "Introduction" in txt:
                        heading_styles["intro"] = sval
                    elif "Background" in txt:
                        heading_styles["bg"] = sval
            self.assertEqual(heading_styles.get("intro"), "Heading1")
            self.assertEqual(heading_styles.get("bg"), "Heading2")

            # 2. Native bookmarks present on heading, figure, table, subequations
            bm_names = {el.get(f"{{{W_NS}}}name") for el in doc_xml.findall(".//w:bookmarkStart", NS)}
            for lbl in ("sec:intro", "fig:main", "fig:a", "fig:b", "tab:wide", "eq:sys", "eq:first", "eq:second"):
                self.assertIn(sanitize_bookmark_name(lbl), bm_names)

            # 3. Clickable internal <w:hyperlink w:anchor> and external <w:hyperlink r:id>
            anchors = {el.get(f"{{{W_NS}}}anchor") for el in doc_xml.findall(".//w:hyperlink", NS) if el.get(f"{{{W_NS}}}anchor")}
            self.assertIn(sanitize_bookmark_name("sec:intro"), anchors)
            self.assertIn(sanitize_bookmark_name("fig:a"), anchors)
            self.assertIn(sanitize_bookmark_name("eq:first"), anchors)
            ext_links = [el for el in doc_xml.findall(".//w:hyperlink", NS) if el.get(f"{{{R_NS}}}id")]
            self.assertGreaterEqual(len(ext_links), 1)
            self.assertIn("https://example.org", rels_xml)

            # 4. Real Word TOC field + updateFields
            instrs = "".join(el.text or "" for el in doc_xml.findall(".//w:instrText", NS))
            self.assertIn('TOC \\o "1-3" \\h \\z \\u', instrs)
            self.assertIn("updateFields", settings_xml)

            # 5. Subequation numbers (1a) and (1b) present in document
            all_text = "".join(el.text or "" for el in doc_xml.findall(".//w:t", NS))
            self.assertIn("(1a)", all_text)
            self.assertIn("(1b)", all_text)
            self.assertIn("Combined comparison plot", all_text)

            # 6. Landscape section headers & footers unlinked
            doc = Document(out_docx)
            self.assertGreaterEqual(len(doc.sections), 3)
            for sec in doc.sections[1:]:
                self.assertFalse(sec.header.is_linked_to_previous)
                self.assertFalse(sec.footer.is_linked_to_previous)

            # 7. Strict OpenXML audit MUST PASS on our own generated document!
            ox = audit_openxml_compliance(out_docx)
            self.assertTrue(ox["passed"], f"Self-generated DOCX must pass strict OpenXML audit: {ox['findings']}")
            self.assertEqual(ox["data_tables"], 1)
            self.assertGreaterEqual(ox["layout_tables"], 2)

    def test_lazy_init_imports_without_optional_dependencies(self):
        code = (
            "import sys\n"
            "for mod in ('docx', 'lxml', 'PIL', 'pypdf'):\n"
            "    sys.modules[mod] = None\n"
            "import multiwriter\n"
            "from multiwriter.parser.math_extractor import parse_math_to_runs\n"
            "assert any(r['text'] == '\\u221e' for r in parse_math_to_runs(r'\\infty'))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=os.path.abspath(os.path.join(os.path.dirname(__file__), "..")),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertEqual(proc.returncode, 0, f"Lazy import failed without optional deps:\n{proc.stderr}")


class TestAuditorsHardGates(unittest.TestCase):
    def test_openxml_compliance_strict_failure_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Compliant document with data table + equation + callout -> PASS
            ok_path = os.path.join(tmp, "ok.docx")
            b = DocxBuilder(title="Compliant")
            b.add_heading("Section One", level=1)
            b.add_paragraph("Uniform body prose in Calibri 11pt.")
            b.add_equation(r"a = b + c", eq_num="1.1")
            b.add_callout_box(r"\begin{tcolorbox}[title=Note] Key point. \end{tcolorbox}")
            b.add_table("Results", [["Metric", "Score"], ["Recall", "0.95"]])
            b.save(ok_path)
            b.cleanup()
            res_ok = audit_openxml_compliance(ok_path)
            self.assertTrue(res_ok["passed"], f"Expected pass: {res_ok['findings']}")
            self.assertEqual(res_ok["data_tables"], 1)
            self.assertEqual(res_ok["layout_tables"], 2)

            # 2. Floating frame -> FAIL
            p_frame = os.path.join(tmp, "frame.docx")
            d_frame = Document()
            p = d_frame.add_paragraph("Framed text")
            p._p.get_or_add_pPr().append(parse_xml(f'<w:framePr {nsdecls("w")} w:w="2000"/>'))
            d_frame.save(p_frame)
            r_frame = audit_openxml_compliance(p_frame)
            self.assertFalse(r_frame["passed"])
            self.assertGreater(r_frame["floating_frames_detected"], 0)

            # 3. Body font drift -> FAIL
            p_font = os.path.join(tmp, "font_drift.docx")
            d_font = Document()
            p1 = d_font.add_paragraph()
            r1 = p1.add_run("Normal text in Calibri eleven point.")
            r1.font.name = "Calibri"
            r1.font.size = Pt(11.0)
            p2 = d_font.add_paragraph()
            r2 = p2.add_run("Drifted text in Times New Roman fourteen point.")
            r2.font.name = "Times New Roman"
            r2.font.size = Pt(14.0)
            d_font.save(p_font)
            r_font = audit_openxml_compliance(p_font)
            self.assertFalse(r_font["body_font_consistent"])
            self.assertFalse(r_font["passed"])

            # 4. Heading missing w:keepNext -> FAIL
            p_kn = os.path.join(tmp, "no_keepnext.docx")
            d_kn = Document()
            h1_style = d_kn.styles["Heading 1"]
            h1_style.paragraph_format.keep_with_next = False
            st_ppr = h1_style._element.find(f"{{{W_NS}}}pPr")
            if st_ppr is not None:
                for kn in list(st_ppr.findall(f"{{{W_NS}}}keepNext")):
                    st_ppr.remove(kn)
            hp = d_kn.add_paragraph("Broken Heading", style="Heading 1")
            hp.paragraph_format.keep_with_next = False
            d_kn.save(p_kn)
            r_kn = audit_openxml_compliance(p_kn)
            self.assertEqual(r_kn["headings_total"], 1)
            self.assertEqual(r_kn["headings_with_keepnext"], 0)
            self.assertFalse(r_kn["passed"])

            # 5. Raw multi-row data table missing w:tblHeader and w:cantSplit -> FAIL
            p_tbl = os.path.join(tmp, "bad_table.docx")
            d_tbl = Document()
            t = d_tbl.add_table(rows=2, cols=2)
            t.rows[0].cells[0].text = "Col1"
            t.rows[1].cells[0].text = "Val1"
            d_tbl.save(p_tbl)
            r_tbl = audit_openxml_compliance(p_tbl)
            self.assertEqual(r_tbl["data_tables"], 1)
            self.assertEqual(r_tbl["data_tables_with_header_repeat"], 0)
            self.assertFalse(r_tbl["passed"])

    def test_pdf_docx_parity_strict_failure_gates(self):
        env = _build_tex_env(tempfile.gettempdir())
        if not (shutil.which("latexmk", path=env["PATH"]) or shutil.which("pdflatex", path=env["PATH"])):
            self.skipTest("Neither latexmk nor pdflatex available")

        with tempfile.TemporaryDirectory() as tmp:
            # Build a real minimal PDF containing Figure 1, Table 1, prose metrics, and body words
            tex_file = os.path.join(tmp, "sample.tex")
            tex_body = r"""
\documentclass{article}
\begin{document}
\section{Overview}
This benchmark reports a recall of 0.9412 across 5,927 validated calls with precision 0.9850.
Additional body narrative ensures a well-defined word count across both PDF and Word outputs.
Figure 1 summarizes the overall distribution and Table 1 reports the summary metrics.

\begin{table}[h]
\caption{Summary metrics}
\begin{tabular}{l r}
Metric & Value \\
Recall & 0.9412 \\
Precision & 0.9850 \\
\end{tabular}
\end{table}

\begin{figure}[h]
\caption{Distribution overview}
\end{figure}
\end{document}
"""
            with open(tex_file, "w", encoding="utf-8") as fh:
                fh.write(tex_body)

            pdf_path = os.path.join(tmp, "sample.pdf")
            pdf_res = compile_overleaf_pdf(tex_file, pdf_path, timeout_sec=60)
            self.assertTrue(pdf_res["passed"], f"PDF compile failed: {pdf_res}")

            # 1. Matching DOCX -> PASS with prose/table numeric metrics
            ok_docx = os.path.join(tmp, "ok.docx")
            compile_overleaf_docx(tex_file, ok_docx)
            pa_ok = audit_pdf_docx_parity(pdf_path, ok_docx)
            self.assertTrue(pa_ok["passed"], f"Expected parity pass: {pa_ok}")
            self.assertGreaterEqual(pa_ok["docx_prose_numeric_tokens"], 2)
            self.assertGreaterEqual(pa_ok["docx_table_numeric_tokens"], 2)
            self.assertIn("prose", pa_ok["numeric_audit_note"].lower())

            # Helper to create mutated DOCX files with matching word counts
            def _write_docx(name: str, text: str) -> str:
                p_out = os.path.join(tmp, name)
                d = Document()
                d.add_paragraph(text)
                d.save(p_out)
                return p_out

            base_text = (
                "Overview This benchmark reports a recall of 0.9412 across 5,927 validated calls with precision 0.9850. "
                "Additional body narrative ensures a well-defined word count across both PDF and Word outputs. "
                "Figure 1 summarizes the overall distribution and Table 1 reports the summary metrics. "
                "Table 1: Summary metrics Metric Value Recall 0.9412 Precision 0.9850 Figure 1: Distribution overview"
            )

            # 2. Missing figure -> FAIL
            d_nofig = _write_docx("nofig.docx", base_text.replace("Figure 1", "Diagram"))
            pa_nofig = audit_pdf_docx_parity(pdf_path, d_nofig)
            self.assertFalse(pa_nofig["passed"])
            self.assertIn("1", pa_nofig["missing_figures"])

            # 3. Missing table -> FAIL
            d_notab = _write_docx("notab.docx", base_text.replace("Table 1", "Summary"))
            pa_notab = audit_pdf_docx_parity(pdf_path, d_notab)
            self.assertFalse(pa_notab["passed"])
            self.assertIn("1", pa_notab["missing_tables"])

            # 4. Leaked LaTeX token -> FAIL
            d_leak = _write_docx("leak.docx", base_text + r" \citep{smith2020}")
            pa_leak = audit_pdf_docx_parity(pdf_path, d_leak)
            self.assertFalse(pa_leak["passed"])
            self.assertGreater(len(pa_leak["leaked_latex_tokens"]), 0)

            # 5. Unresolved marker -> FAIL
            d_unres = _write_docx("unres.docx", base_text + " See [fig:missing_panel].")
            pa_unres = audit_pdf_docx_parity(pdf_path, d_unres)
            self.assertFalse(pa_unres["passed"])
            self.assertIn("[fig:missing_panel]", pa_unres["unresolved_markers"])

            # 6. Word count ratio outside [0.80, 1.20] (e.g. ~0.72) -> FAIL
            short_words = " ".join(base_text.split()[:30]) + " Figure 1 Table 1"
            d_short = _write_docx("short.docx", short_words)
            pa_short = audit_pdf_docx_parity(pdf_path, d_short)
            self.assertLess(pa_short["word_count_ratio"], 0.80)
            self.assertFalse(pa_short["passed"])


if __name__ == "__main__":
    unittest.main()
