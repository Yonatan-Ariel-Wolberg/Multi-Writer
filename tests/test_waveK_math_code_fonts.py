"""
Multi-Writer — Wave K Verification Suite: Bidirectional OMML Math, 40-Language
10 pt Code Topology, SIL OFL 1.1 Fonts, 8-72 pt Scale & 360+ 12-Category Symbols
======================================================================
Module:       tests.test_waveK_math_code_fonts
Layer:        Verification / Unit & Integration Tests
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: unittest (stdlib), python-docx, lxml, tests.qt_test_helpers
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from docx import Document
from lxml import etree

from multiwriter.docx_engine.omml_converter import (
    OMML_NS,
    W_NS,
    expand_math_operators,
    extract_math_operators,
    is_complex_inline_math,
    latex_equation_to_omml_paras,
    latex_inline_to_omml,
    latex_subequations_to_omml_rows,
    latex_to_omml_xml,
    omml_to_latex,
)
from multiwriter.docx_engine.styles import setup_document_styles
from multiwriter.parser.math_extractor import (
    is_complex_inline_math as extractor_is_complex_inline_math,
    parse_math_to_runs,
)
from multi_writer.core.typography_symbols import (
    BUNDLED_HEBREW_FONT_FILES,
    DOTTED_CIRCLE,
    FONT_SIZE_LABELS,
    FONT_SIZE_SCALE_PT,
    KTAV_FONT_STACK,
    RASHI_FONT_STACK,
    SIL_OFL_FONT_CATALOG,
    SOLITREO_FONT_STACK,
    SYMBOL_CATALOG,
    SYMBOL_CATEGORIES,
    CodeBlockDialog,
    SymbolEntry,
    SymbolPickerDialog,
    format_hebrew_script_docx_run_xml,
    format_hebrew_script_html_span,
    format_rashi_docx_run_xml,
    format_rashi_html_span,
    format_symbol_for_editor,
    get_bundled_hebrew_font_paths,
    get_bundled_rashi_font_path,
    get_font_entry,
    get_font_families,
    load_bundled_hebrew_fonts,
    parse_custom_font_size,
    search_symbols,
)
from multi_writer.editors.docx_editor import DocxEditor, DocxEditorTab
from multi_writer.editors.latex_editor import LatexEditor, OverleafLaTeXEditor
from multi_writer.editors.markdown_editor import MarkdownEditor, OverleafMarkdownEditor
from multi_writer.export.docx_export import DocxEngine
from multi_writer.utils.syntax_highlighter import (
    CODE_BLOCK_FONT_SIZE_PT,
    LANGUAGE_SPECS,
    SUPPORTED_LANGUAGES,
    format_latex_code_block,
    format_latex_inline_code,
    format_markdown_code_block,
    format_markdown_inline_code,
    tokenize_code,
)
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


W_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_URI = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = f"{{{W_URI}}}"
M = f"{{{M_URI}}}"
NS = {"w": W_URI, "m": M_URI}


def _all_omml_text(el) -> str:
    return "".join(t.text or "" for t in el.iter(f"{{{OMML_NS}}}t"))


def _read_docx_xml(path: str, member: str = "word/document.xml") -> ET.Element:
    with zipfile.ZipFile(path, "r") as zf:
        return ET.fromstring(zf.read(member))


class TestOmmlForwardAndReverseEdgeCases(unittest.TestCase):
    """Verify forward LaTeX -> OMML XML validity and reverse OMML -> LaTeX round-trip."""

    def test_substack_overset_underset_stackrel_and_boxed(self):
        # \substack inside \sum
        omp_sub = latex_equation_to_omml_paras(r"\sum_{\substack{i=1 \\ i \neq j}}^{n} a_{ij}")[0]
        self.assertIsNotNone(omp_sub.find(f".//{{{OMML_NS}}}nary"))
        self.assertIsNotNone(omp_sub.find(f".//{{{OMML_NS}}}sub/{{{OMML_NS}}}eqArr"))
        rev_sub = omml_to_latex(omp_sub)
        self.assertIn(r"\sum", rev_sub)
        self.assertIn(r"\substack{", rev_sub)
        self.assertIn(r"\neq", rev_sub)

        # \overset, \underset, \stackrel
        omp_stack = latex_equation_to_omml_paras(
            r"\overset{\text{def}}{=} + \underset{k}{\min} + \stackrel{*}{\to}"
        )[0]
        self.assertEqual(len(omp_stack.findall(f".//{{{OMML_NS}}}limUpp")), 2)
        self.assertEqual(len(omp_stack.findall(f".//{{{OMML_NS}}}limLow")), 1)
        rev_stack = omml_to_latex(omp_stack)
        self.assertIn(r"\overset{", rev_stack)
        self.assertIn(r"\min_{k}", rev_stack)

        # \boxed -> <m:borderBox> -> \boxed
        omp_box = latex_equation_to_omml_paras(r"\boxed{E = mc^2}")[0]
        self.assertIsNotNone(omp_box.find(f".//{{{OMML_NS}}}borderBox"))
        rev_box = omml_to_latex(omp_box)
        self.assertTrue(rev_box.startswith(r"\boxed{"))
        self.assertIn("E = mc^2", rev_box.replace(" ", " "))

    def test_binomials_choose_and_math_alphabets(self):
        for expr in (r"\binom{n}{k}", r"\tbinom{n}{k}", r"\dbinom{n}{k}", r"{n \choose k}"):
            with self.subTest(expr=expr):
                omp = latex_equation_to_omml_paras(expr)[0]
                f_type = omp.find(f".//{{{OMML_NS}}}f/{{{OMML_NS}}}fPr/{{{OMML_NS}}}type")
                self.assertIsNotNone(f_type)
                self.assertEqual(f_type.get(f"{{{OMML_NS}}}val"), "noBar")
                self.assertIsNotNone(omp.find(f".//{{{OMML_NS}}}d"))
                rev = omml_to_latex(omp)
                self.assertEqual(rev, r"\binom{n}{k}")

        # \bm, \boldsymbol, \mathfrak, \mathscr, \mathbb
        omp_alpha = latex_equation_to_omml_paras(
            r"\bm{\alpha} + \boldsymbol{x} + \mathfrak{g} + \mathscr{L} + \mathbb{R}"
        )[0]
        stys = [el.get(f"{{{OMML_NS}}}val") for el in omp_alpha.findall(f".//{{{OMML_NS}}}rPr/{{{OMML_NS}}}sty")]
        self.assertIn("bi", stys)
        txt = _all_omml_text(omp_alpha)
        self.assertIn("𝔤", txt)
        self.assertIn("ℒ", txt)
        self.assertIn("ℝ", txt)
        rev_alpha = omml_to_latex(omp_alpha)
        self.assertIn(r"\bm{", rev_alpha)
        self.assertIn(r"\mathfrak{g}", rev_alpha)
        self.assertIn(r"\mathbb{R}", rev_alpha)

    def test_declare_math_operator_expansion(self):
        src = (
            r"\DeclareMathOperator{\argmin}{arg\,min}"
            r"\DeclareMathOperator*{\argmax}{arg\,max}"
            r"x^* = \argmax_{x \in \mathbb{R}} f(x) + \argmin g(x)"
        )
        cleaned, ops = extract_math_operators(src)
        self.assertIn("argmin", ops)
        self.assertEqual(ops["argmin"], (r"arg\,min", False))
        self.assertIn("argmax", ops)
        self.assertEqual(ops["argmax"], (r"arg\,max", True))
        expanded = expand_math_operators(src)
        self.assertIn(r"\operatorname*{arg\,max}", expanded)
        self.assertIn(r"\operatorname{arg\,min}", expanded)
        self.assertNotIn(r"\DeclareMathOperator", expanded)

        omp = latex_equation_to_omml_paras(src)[0]
        self.assertIsNotNone(omp.find(f".//{{{OMML_NS}}}limLow"))
        txt = _all_omml_text(omp)
        self.assertIn("arg max", txt)
        self.assertIn("arg min", txt)

    def test_additional_environments_middle_unbraced_and_prescripts(self):
        # smallmatrix, Bmatrix, Vmatrix, subequations, multline, split
        for env in ("smallmatrix", "Bmatrix", "Vmatrix"):
            with self.subTest(env=env):
                omp = latex_equation_to_omml_paras(rf"\begin{{{env}}} a & b \\ c & d \end{{{env}}}")[0]
                self.assertIsNotNone(omp.find(f".//{{{OMML_NS}}}m"))
                rev = omml_to_latex(omp)
                self.assertIn("a & b", rev)
                self.assertIn("c & d", rev)

        for env in ("multline", "split"):
            with self.subTest(env=env):
                omp = latex_equation_to_omml_paras(rf"\begin{{{env}}} a + b \\ = c + d \end{{{env}}}")[0]
                eq_arr = omp.find(f".//{{{OMML_NS}}}eqArr")
                self.assertIsNotNone(eq_arr)
                self.assertEqual(len(eq_arr.findall(f"./{{{OMML_NS}}}e")), 2)

        subeq_src = (
            r"\begin{subequations}"
            r"\begin{equation} a = 1 \end{equation}"
            r"\begin{equation} b = 2 \end{equation}"
            r"\end{subequations}"
        )
        omp_se = latex_equation_to_omml_paras(subeq_src)[0]
        self.assertEqual(len(omp_se.findall(f".//{{{OMML_NS}}}eqArr/{{{OMML_NS}}}e")), 2)
        rows = latex_subequations_to_omml_rows(subeq_src, base_num="2.1")
        self.assertEqual([r[1] for r in rows], ["2.1a", "2.1b"])

        # \middle| and \mid inside \left...\right
        omp_mid = latex_equation_to_omml_paras(r"\left\{ x \in \mathbb{R} \middle| x > 0 \right\}")[0]
        sep_el = omp_mid.find(f".//{{{OMML_NS}}}dPr/{{{OMML_NS}}}sepChr")
        self.assertIsNotNone(sep_el)
        self.assertEqual(sep_el.get(f"{{{OMML_NS}}}val"), "|")
        self.assertEqual(len(omp_mid.findall(f".//{{{OMML_NS}}}d/{{{OMML_NS}}}e")), 2)
        rev_mid = omml_to_latex(omp_mid)
        self.assertIn(r"\middle|", rev_mid)

        omp_mid2 = latex_equation_to_omml_paras(r"\left( A \mid B \right)")[0]
        self.assertIsNotNone(omp_mid2.find(f".//{{{OMML_NS}}}dPr/{{{OMML_NS}}}sepChr"))

        # Unbraced single-token shorthands \frac12, \sqrt2, x^2, x_i
        omp_short = latex_equation_to_omml_paras(r"\frac12 + \sqrt2 + x^2 + x_i")[0]
        self.assertIsNotNone(omp_short.find(f".//{{{OMML_NS}}}f"))
        self.assertIsNotNone(omp_short.find(f".//{{{OMML_NS}}}rad"))
        self.assertIsNotNone(omp_short.find(f".//{{{OMML_NS}}}sSup"))
        self.assertIsNotNone(omp_short.find(f".//{{{OMML_NS}}}sSub"))
        rev_short = omml_to_latex(omp_short)
        self.assertIn(r"\frac{1}{2}", rev_short)
        self.assertIn(r"\sqrt{2}", rev_short)
        self.assertIn("x^2", rev_short)
        self.assertIn("x_i", rev_short)

        # Pre-scripts: {}^a_b X and \prescript{a}{b}{X} -> <m:sPre>
        for pre_expr in (r"{}^a_b X", r"\prescript{a}{b}{X}"):
            with self.subTest(pre_expr=pre_expr):
                omp_pre = latex_equation_to_omml_paras(pre_expr)[0]
                spre = omp_pre.find(f".//{{{OMML_NS}}}sPre")
                self.assertIsNotNone(spre)
                self.assertEqual(omml_to_latex(omp_pre), r"\prescript{a}{b}{X}")

    def test_scientific_packages_mhchem_siunitx_braket(self):
        # mhchem: \ce{H2O}, \ce{Fe^{2+}}
        omp_chem = latex_equation_to_omml_paras(r"\ce{H2O} + \ce{Fe^{2+}}")[0]
        self.assertIsNotNone(omp_chem.find(f".//{{{OMML_NS}}}sSub"))
        self.assertIsNotNone(omp_chem.find(f".//{{{OMML_NS}}}sSup"))
        chem_txt = _all_omml_text(omp_chem)
        self.assertIn("H", chem_txt)
        self.assertIn("Fe", chem_txt)
        self.assertIn("2+", chem_txt)

        # siunitx: \SI{50}{\micro\metre}, \num{1.5e-4}
        omp_si = latex_equation_to_omml_paras(r"\SI{50}{\micro\metre}, \num{1.5e-4}")[0]
        si_txt = _all_omml_text(omp_si)
        self.assertIn("50", si_txt)
        self.assertIn("μm", si_txt)
        self.assertIn("1.5", si_txt)
        self.assertIn("10", si_txt)
        self.assertIsNotNone(omp_si.find(f".//{{{OMML_NS}}}sSup"))

        # braket: \bra{\psi}, \ket{\phi}, \braket{a|b}
        omp_bk = latex_equation_to_omml_paras(r"\bra{\psi}\ket{\phi} = \braket{a|b}")[0]
        rev_bk = omml_to_latex(omp_bk)
        self.assertIn(r"\bra{\psi}", rev_bk)
        self.assertIn(r"\ket{\phi}", rev_bk)
        self.assertIn(r"\braket{a|b}", rev_bk)

    def test_reverse_omml_to_latex_all_constructs_and_input_types(self):
        # Craft explicit OMML containing <m:func>, <m:acc>, <m:bar>, <m:rad>, <m:sSubSup>, <m:eqArr>, <m:d>, <m:m>
        raw_func_xml = (
            f'<m:oMath xmlns:m="{OMML_NS}" xmlns:w="{W_NS}">'
            '<m:func><m:fName><m:r><m:rPr><m:nor/></m:rPr><m:t>sin</m:t></m:r></m:fName>'
            '<m:e><m:r><m:t>θ</m:t></m:r></m:e></m:func>'
            '<m:r><m:t> + </m:t></m:r>'
            '<m:rad><m:deg><m:r><m:t>3</m:t></m:r></m:deg><m:e><m:r><m:t>x</m:t></m:r></m:e></m:rad>'
            '<m:r><m:t> + </m:t></m:r>'
            '<m:acc><m:accPr><m:chr m:val="\u0302"/></m:accPr><m:e><m:r><m:t>y</m:t></m:r></m:e></m:acc>'
            '<m:r><m:t> + </m:t></m:r>'
            '<m:bar><m:barPr><m:pos m:val="top"/></m:barPr><m:e><m:r><m:t>z</m:t></m:r></m:e></m:bar>'
            '<m:r><m:t> + </m:t></m:r>'
            '<m:bar><m:barPr><m:pos m:val="bot"/></m:barPr><m:e><m:r><m:t>w</m:t></m:r></m:e></m:bar>'
            '</m:oMath>'
        )
        # Verify str, stdlib ET.Element, AND lxml.etree._Element inputs all produce identical LaTeX
        from_str = omml_to_latex(raw_func_xml)
        from_et = omml_to_latex(ET.fromstring(raw_func_xml))
        from_lxml = omml_to_latex(etree.fromstring(raw_func_xml.encode("utf-8")))
        self.assertEqual(from_str, from_et)
        self.assertEqual(from_str, from_lxml)
        self.assertIn(r"\sin \theta", from_str)
        self.assertIn(r"\sqrt[3]{x}", from_str)
        self.assertIn(r"\hat{y}", from_str)
        self.assertIn(r"\overline{z}", from_str)
        self.assertIn(r"\underline{w}", from_str)

        # Round-trip align (<m:eqArr>), cases, and matrices
        align_omp = latex_equation_to_omml_paras(r"\begin{align} y_1 &= a x + b \\ y_2 &= c x + d \end{align}")[0]
        rev_align = omml_to_latex(align_omp)
        self.assertIn(r"\begin{aligned}", rev_align)
        self.assertIn("&", rev_align)
        self.assertIn(r"\\", rev_align)

        cases_omp = latex_equation_to_omml_paras(r"\begin{cases} 1 & x > 0 \\ 0 & x \le 0 \end{cases}")[0]
        self.assertIn(r"\begin{cases}", omml_to_latex(cases_omp))

    def test_complex_inline_math_promotion_and_math_extractor(self):
        for expr in (
            r"\frac{1}{2}",
            r"\sqrt{x+1}",
            r"\int_0^1 f(x)\,dx",
            r"\sum_{i=1}^n x_i",
            r"x^2 + y_i",
            r"\begin{smallmatrix} 1 & 0 \\ 0 & 1 \end{smallmatrix}",
        ):
            self.assertTrue(is_complex_inline_math(expr), f"Expected complex inline math: {expr}")
            self.assertTrue(extractor_is_complex_inline_math(expr))
            om = latex_inline_to_omml(expr)
            self.assertIsNotNone(om)
            self.assertEqual(om.tag, f"{{{OMML_NS}}}oMath")

        # Math extractor enhancements for \frac12, \sqrt2, \ce, \SI, \mathfrak, \mathscr
        joined = "".join(r["text"] for r in parse_math_to_runs(r"\frac12 + \sqrt2 + \ce{H2O} + \SI{50}{\micro\metre} + \mathfrak{g}"))
        self.assertIn("(1)/(2)", joined)
        self.assertIn("√(2)", joined)
        self.assertIn("H₂O", joined)
        self.assertIn("50", joined)
        self.assertIn("μm", joined)
        self.assertIn("𝔤", joined)


class TestDocxOmmlRoundTripAnd10PtCodeTopology(unittest.TestCase):
    """Verify Markdown <-> DOCX OMML round-trip and strict 10 pt monospace code blocks."""

    SAMPLE_MD = (
        "# Mathematical & Code Validation\n\n"
        "Inline complex math: $\\frac{a+b}{2}$ and $\\sqrt{x^2 + 1}$ with currency $50–$100 untouched.\n\n"
        "$$\n"
        "\\sum_{i=1}^{n} x_i^2 = \\boxed{\\frac{n(n+1)(2n+1)}{6}}\n"
        "$$\n\n"
        "Inline code: `samtools_depth --min-bq 20`.\n\n"
        "```rust\n"
        "fn score_cnv(depth: f64) -> &'static str {\n"
        "    if depth < 0.65 {\n"
        "        return \"LOSS\";\n"
        "    }\n"
        "    \"REF\"\n"
        "}\n"
        "```\n"
    )

    def _assert_omml_and_10pt_code(self, docx_path: str):
        root = _read_docx_xml(docx_path)
        # Native <m:oMathPara> for display math AND native <m:oMath> for inline math
        om_paras = root.findall(".//m:oMathPara", NS)
        om_all = root.findall(".//m:oMath", NS)
        self.assertGreaterEqual(len(om_paras), 1, "Expected native <m:oMathPara> in DOCX")
        self.assertGreaterEqual(len(om_all), 3, "Expected native display + inline <m:oMath> in DOCX")
        self.assertIsNotNone(root.find(".//m:borderBox", NS))
        self.assertIsNotNone(root.find(".//m:rad", NS))
        self.assertIsNotNone(root.find(".//m:f", NS))

        # Currency span $50–$100 must remain ordinary text (not mangled into OMML)
        plain_w_t = "".join(t.text or "" for t in root.findall(".//w:t", NS))
        self.assertIn("$50–$100", plain_w_t)

        # Verify fenced code block runs use 10 pt (w:sz w:val="20" AND w:szCs w:val="20"), Consolas, xml:space="preserve"
        found_code_10pt = False
        found_indented_preserve = False
        for tbl in root.findall(".//w:tbl", NS):
            for r in tbl.findall(".//w:r", NS):
                for t_el in r.findall("w:t", NS):
                    if not t_el.text:
                        continue
                    if "score_cnv" in t_el.text or "fn" == t_el.text:
                        rpr = r.find("w:rPr", NS)
                        self.assertIsNotNone(rpr)
                        sz = rpr.find("w:sz", NS)
                        sz_cs = rpr.find("w:szCs", NS)
                        self.assertIsNotNone(sz)
                        self.assertIsNotNone(sz_cs)
                        self.assertEqual(sz.get(f"{W}val"), "20", "Code block run must be 10 pt (w:val='20')")
                        self.assertEqual(sz_cs.get(f"{W}val"), "20", "Code block szCs must be 10 pt (w:val='20')")
                        rfonts = rpr.find("w:rFonts", NS)
                        self.assertIsNotNone(rfonts)
                        self.assertEqual(rfonts.get(f"{W}ascii"), "Consolas")
                        found_code_10pt = True
                    if t_el.text.startswith("    "):
                        self.assertEqual(
                            t_el.get("{http://www.w3.org/XML/1998/namespace}space"),
                            "preserve",
                        )
                        found_indented_preserve = True
        self.assertTrue(found_code_10pt, "Did not locate 10 pt monospace code block run")
        self.assertTrue(found_indented_preserve, "Did not locate xml:space='preserve' indented code run")

    def test_python_docx_omml_and_10pt_code_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            out_docx = os.path.join(td, "pydocx_math_code.docx")
            DocxEngine._export_via_docx(self.SAMPLE_MD, out_docx, title="MathCode", author="Tester", bibliography=None)
            self._assert_omml_and_10pt_code(out_docx)

            imported = DocxEngine.import_docx(out_docx)
            self.assertIn(r"\frac{a + b}{2}", imported.replace("+", " + ").replace("  ", " "))
            self.assertIn(r"\sqrt{", imported)
            self.assertIn(r"\boxed{", imported)
            self.assertIn("$$", imported)
            self.assertIn("```rust", imported)
            self.assertIn("    if depth < 0.65 {", imported)

    def test_pure_ooxml_omml_and_10pt_code_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            out_docx = os.path.join(td, "pure_math_code.docx")
            DocxEngine._export_via_pure_docx(self.SAMPLE_MD, out_docx, title="MathCode", author="Tester", bibliography=None)
            self._assert_omml_and_10pt_code(out_docx)

            imported = DocxEngine._import_via_xml(out_docx)
            self.assertIn(r"\sqrt{", imported)
            self.assertIn(r"\boxed{", imported)
            self.assertIn("$$", imported)
            self.assertIn("```rust", imported)

    def test_styles_py_codeblock_and_codeinline_10pt(self):
        doc = Document()
        setup_document_styles(doc)
        cb = doc.styles["CodeBlock"]
        ci = doc.styles["CodeInline"]
        self.assertEqual(cb.font.name, "Consolas")
        self.assertEqual(cb.font.size.pt, 10.0)
        self.assertAlmostEqual(cb.paragraph_format.line_spacing, 1.15, places=2)
        self.assertEqual(ci.font.name, "Consolas")
        self.assertEqual(ci.font.size.pt, 10.0)
        for st in (cb, ci):
            rpr = st._element.find(f"{W}rPr")
            self.assertIsNotNone(rpr)
            self.assertEqual(rpr.find(f"{W}sz").get(f"{W}val"), "20")
            self.assertEqual(rpr.find(f"{W}szCs").get(f"{W}val"), "20")


class TestLanguagesFontsAndSymbolCatalog(unittest.TestCase):
    """Verify >= 34 languages, >= 22 SIL OFL fonts, 8-72 pt scale, and >= 360 12-category symbols."""

    REQUIRED_LANGUAGES = (
        "python", "r", "bash", "sql", "latex", "nextflow", "c", "cpp", "csharp",
        "rust", "go", "java", "javascript", "typescript", "html", "css", "json",
        "yaml", "toml", "xml", "markdown", "julia", "matlab", "fortran", "perl",
        "awk", "ruby", "php", "kotlin", "swift", "scala", "groovy", "snakemake",
        "dockerfile", "makefile", "powershell", "diff", "typst", "graphql", "plaintext",
    )

    def test_supported_languages_and_code_formatters(self):
        self.assertGreaterEqual(len(SUPPORTED_LANGUAGES), 34)
        self.assertGreaterEqual(len(LANGUAGE_SPECS), 34)
        self.assertEqual(CODE_BLOCK_FONT_SIZE_PT, 10)
        for lang in self.REQUIRED_LANGUAGES:
            self.assertIn(lang, SUPPORTED_LANGUAGES)
            self.assertIn(lang, LANGUAGE_SPECS)

        # Spot-check lossless tokenization across newly added languages
        new_samples = {
            "rust": 'pub fn main() {\n    // greet\n    let x: i32 = 42;\n    println!("ok");\n}\n',
            "go": 'package main\n// main\nfunc main() { fmt.Println("hi", 7) }\n',
            "csharp": 'public class App { // cs\n  public static void Main() { Console.WriteLine(1); }\n}\n',
            "css": '/* style */\n.card { color: #0284c7; font-size: 10pt; }\n',
            "toml": '[tool.mw]\n# comment\nversion = "1.0"\nthreads = 8\n',
            "julia": '# julia\nfunction f(x)\n  return x + 1\nend\n',
            "matlab": '% matlab\nfunction y = f(x)\n  y = sin(x) + 1;\nend\n',
            "fortran": '! fortran\nPROGRAM main\n  INTEGER :: n = 5\nEND PROGRAM\n',
            "perl": '# perl\nmy $x = "ok";\nprint $x;\n',
            "awk": '# awk\nBEGIN { FS="," } { print NR, $1 }\n',
            "ruby": '# ruby\ndef hi(name)\n  puts "hello"\nend\n',
            "php": '// php\nfunction run() { return count([1, 2]); }\n',
            "kotlin": 'fun main() { val n = 10; println("ok") }\n',
            "swift": 'func greet() -> String { let n = 3; return "hi" }\n',
            "scala": 'object App { def run(): Int = 42 }\n',
            "snakemake": 'rule all:\n    input: expand("out/{s}.vcf", s=SAMPLES)\n',
            "dockerfile": 'FROM python:3.11-slim\nRUN pip install --no-cache-dir pytest\n',
            "makefile": 'CC := gcc\nall: main.o\n\techo "done"\n',
            "powershell": '# ps\n$x = 5\nWrite-Host "val=$x"\n',
            "diff": '--- a/file.py\n+++ b/file.py\n@@ -1,2 +1,2 @@\n-old\n+new\n',
            "typst": '// typst\n#let x = 10pt\n#heading[Results]\n',
            "graphql": '# gql\nquery GetSample($id: ID!) { sample(id: $id) { name } }\n',
        }
        for lang, code in new_samples.items():
            with self.subTest(lang=lang):
                toks = tokenize_code(code, lang)
                self.assertEqual("".join(t for _, t in toks), code)
                self.assertTrue(any(k != "plain" for k, _ in toks), f"No syntax tokens emitted for {lang}")

        # Formatting helpers
        tex_blk = format_latex_code_block("def f(x):\n    return x", language="python", font_size_pt=10)
        self.assertIn(r"\begin{lstlisting}[", tex_blk)
        self.assertIn("language=Python", tex_blk)
        self.assertIn(r"basicstyle=\ttfamily\fontsize{10}{12}\selectfont", tex_blk)
        self.assertIn("breaklines=true", tex_blk)
        self.assertIn("columns=fullflexible", tex_blk)
        self.assertIn("keepspaces=true", tex_blk)

        self.assertEqual(format_latex_inline_code("foo_bar"), r"\texttt{foo\_bar}")
        self.assertIn(r"\lstinline[", format_latex_inline_code("x + 1", language="python"))
        self.assertEqual(format_markdown_code_block("print(1)", "python"), "```python\nprint(1)\n```")
        self.assertEqual(format_markdown_inline_code("a_b"), "`a_b`")
        self.assertEqual(format_markdown_inline_code("a`b"), "``a`b``")

    def test_sil_ofl_fonts_and_8_to_72_scale(self):
        self.assertGreaterEqual(len(SIL_OFL_FONT_CATALOG), 33)
        families = get_font_families(include_aliases=True)
        for req in (
            "Carlito", "Caladea", "Liberation Serif", "Liberation Sans", "Liberation Mono",
            "Inter", "IBM Plex Sans", "IBM Plex Serif", "IBM Plex Mono",
            "Source Serif 4", "Source Sans 3", "Source Code Pro", "EB Garamond",
            "Libertinus Serif", "Latin Modern Roman", "STIX Two Text", "STIX Two Math",
            "JetBrains Mono", "Fira Code", "Noto Sans", "Noto Serif", "Merriweather",
            "Noto Rashi Hebrew", "Gveret Levin", "Solitreo",
            "Noto Serif Hebrew", "Frank Ruhl Libre", "Ezra SIL",
            "Calibri", "Times New Roman", "Arial", "Georgia", "Consolas",
        ):
            self.assertIn(req, families)
            entry = get_font_entry(req)
            self.assertIsNotNone(entry)
            self.assertIn(entry.category, ("Serif", "Sans", "Monospace", "Math", "Cursive"))
            self.assertIn(entry.license, ("SIL OFL 1.1", "Apache-2.0", "System Metric Reference"))
            self.assertTrue(entry.metric_equivalent)
            self.assertTrue(entry.latex_package)
            self.assertTrue(entry.css_stack)

        # Verify all 6 Hebrew, Rashi & Cursive (Ktav / Solitreo) fonts are SIL OFL 1.1
        for heb_font, expected_cat in (
            ("Noto Rashi Hebrew", "Serif"),
            ("Gveret Levin", "Cursive"),
            ("Solitreo", "Cursive"),
            ("Noto Serif Hebrew", "Serif"),
            ("Frank Ruhl Libre", "Serif"),
            ("Ezra SIL", "Serif"),
        ):
            entry = get_font_entry(heb_font)
            self.assertIsNotNone(entry)
            self.assertEqual(entry.license, "SIL OFL 1.1")
            self.assertEqual(entry.category, expected_cat)
        self.assertIn("Noto Rashi Hebrew", get_font_entry("Noto Rashi Hebrew").css_stack)
        self.assertIn("Gveret Levin", get_font_entry("Gveret Levin").css_stack)
        self.assertEqual(get_font_entry("Gveret Levin").metric_equivalent, "Cursive Hebrew (Ktav Yad)")
        self.assertIn("Solitreo", get_font_entry("Solitreo").css_stack)
        self.assertEqual(get_font_entry("Solitreo").metric_equivalent, "Sephardic Cursive Hebrew (Solitreo)")

        self.assertEqual(
            FONT_SIZE_SCALE_PT,
            [8, 9, 10, 10.5, 11, 12, 13, 14, 16, 18, 20, 22, 24, 26, 28, 32, 36, 48, 72],
        )
        self.assertEqual(parse_custom_font_size("10.5 pt"), 10.5)
        self.assertEqual(parse_custom_font_size("72pt"), 72.0)
        self.assertEqual(parse_custom_font_size(13.5), 13.5)
        self.assertEqual(parse_custom_font_size("2"), 4.0)
        self.assertEqual(parse_custom_font_size("999"), 200.0)
        with self.assertRaises(ValueError):
            parse_custom_font_size("not-a-size")

    def test_509_14_category_symbol_catalog_including_hebrew_niqqud_and_script_helpers(self):
        self.assertEqual(len(SYMBOL_CATEGORIES), 14)
        self.assertNotIn("Hebrew Rashi Script (27 Letters)", SYMBOL_CATEGORIES)
        self.assertEqual(len(SYMBOL_CATALOG), 509)
        self.assertGreaterEqual(len(SYMBOL_CATALOG), 500)

        # Zero duplicate (symbol, category) pairs AND every category populated
        pairs = [(e.symbol, e.category) for e in SYMBOL_CATALOG]
        self.assertEqual(len(pairs), len(set(pairs)), "Duplicate (symbol, category) found in SYMBOL_CATALOG")
        cats_present = {e.category for e in SYMBOL_CATALOG}
        self.assertEqual(cats_present, set(SYMBOL_CATEGORIES))
        for e in SYMBOL_CATALOG:
            self.assertIsInstance(e, SymbolEntry)
            self.assertTrue(e.unicode_hex.startswith("U+"))
            self.assertTrue(e.name)
            self.assertTrue(e.latex)

        # Search & mode formatting for existing symbols
        alpha_hits = search_symbols("alpha", category="Greek Lowercase")
        self.assertTrue(any(e.symbol == "α" and e.latex == r"\alpha" for e in alpha_hits))
        alpha_entry = next(e for e in alpha_hits if e.symbol == "α")
        self.assertEqual(format_symbol_for_editor(alpha_entry, "markdown"), "α")
        self.assertEqual(format_symbol_for_editor(alpha_entry, "docx"), "α")
        self.assertEqual(format_symbol_for_editor(alpha_entry, "latex"), r"\alpha")

        # 13. Hebrew Letters & Punctuation (exact 32: all 27 Hebrew letters U+05D0..U+05EA + 5 punct/currency)
        heb_letters = search_symbols("", category="Hebrew Letters & Punctuation")
        self.assertEqual(len(heb_letters), 32)
        heb_glyphs = {e.symbol for e in heb_letters}
        expected_27_hebrew = {chr(cp) for cp in range(0x05D0, 0x05EB)}
        self.assertTrue(expected_27_hebrew.issubset(heb_glyphs))
        for punct in ("\u05F3", "\u05F4", "\u05BE", "\u05C3", "\u20AA"):
            self.assertIn(punct, heb_glyphs)
        alef_entry = next(e for e in heb_letters if e.symbol == "\u05D0")
        self.assertEqual(format_symbol_for_editor(alef_entry, "latex"), r"\texthebrew{א}")
        self.assertEqual(format_symbol_for_editor(alef_entry, "markdown"), "\u05D0")
        self.assertEqual(format_symbol_for_editor(alef_entry, "docx"), "\u05D0")
        self.assertTrue(any(e.symbol == "\u05E5" for e in search_symbols("sofit")))
        self.assertTrue(any(e.symbol == "\u05F3" for e in search_symbols("geresh")))
        self.assertTrue(any(e.symbol == "\u05BE" for e in search_symbols("maqaf")))

        # 14. Hebrew Vowelisation (Niqqud & Vocalised): 16 combining marks + 48 (>=36) pre-vocalised = 64
        niqqud_entries = search_symbols("", category="Hebrew Vowelisation (Niqqud & Vocalised)")
        self.assertEqual(len(niqqud_entries), 64)
        expected_16_marks = [
            "\u05B0", "\u05B1", "\u05B2", "\u05B3", "\u05B4", "\u05B5", "\u05B6", "\u05B7",
            "\u05B8", "\u05B9", "\u05BB", "\u05BC", "\u05BD", "\u05BF", "\u05C1", "\u05C2",
        ]
        combining_entries = [e for e in niqqud_entries if len(e.symbol) == 1 and e.symbol in expected_16_marks]
        self.assertEqual(len(combining_entries), 16)
        for mark in expected_16_marks:
            m_entry = next(e for e in combining_entries if e.symbol == mark)
            self.assertEqual(m_entry.display_symbol, f"{DOTTED_CIRCLE}{mark}")
            self.assertEqual(m_entry.preview_symbol, f"{DOTTED_CIRCLE}{mark}")
            # Inserting in Markdown/DOCX inserts the raw combining mark (NOT the dotted circle)
            self.assertEqual(format_symbol_for_editor(m_entry, "markdown"), mark)
            self.assertEqual(format_symbol_for_editor(m_entry, "docx"), mark)

        prevocalised_entries = [e for e in niqqud_entries if len(e.symbol) >= 2]
        self.assertGreaterEqual(len(prevocalised_entries), 36)
        self.assertEqual(len(prevocalised_entries), 48)
        prevocalised_glyphs = {e.symbol for e in prevocalised_entries}
        for req_voc in (
            "\u05D0\u05B8", "\u05D0\u05B7", "\u05D0\u05B5", "\u05D0\u05B6", "\u05D0\u05B4",
            "\u05D0\u05B9", "\u05D0\u05BB", "\u05D0\u05B0", "\u05D0\u05B2", "\u05D0\u05B1", "\u05D0\u05B3",
            "\u05D1\u05BC", "\u05D1\u05BF", "\u05D2\u05BC", "\u05D3\u05BC", "\u05DB\u05BC", "\u05DA\u05BC",
            "\u05DB\u05BF", "\u05E4\u05BC", "\u05E3\u05BC", "\u05E4\u05BF", "\u05EA\u05BC", "\u05EA\u05BF",
            "\u05D5\u05BC", "\u05D5\u05B9", "\u05E9\u05C1", "\u05E9\u05C2", "\u05E9\u05BC\u05C1",
            "\u05E9\u05BC\u05C2", "\u05D4\u05BC", "\u05D9\u05B4", "\u05D9\u05BC",
            "\u05DC\u05B8", "\u05DE\u05B8", "\u05E0\u05B8", "\u05E8\u05B8", "\u05D7\u05B2", "\u05E2\u05B2",
        ):
            self.assertIn(req_voc, prevocalised_glyphs)

        # Multi-script Hebrew span & WordprocessingML helpers (Rashi, Ktav Yad / Gveret Levin, Solitreo)
        self.assertIn("Noto Rashi Hebrew", RASHI_FONT_STACK)
        self.assertIn("Gveret Levin", KTAV_FONT_STACK)
        self.assertIn("Solitreo", SOLITREO_FONT_STACK)
        for alias, expected_cls, expected_family in (
            ("rashi", "rashi-hebrew", "Noto Rashi Hebrew"),
            ("Noto Rashi Hebrew", "rashi-hebrew", "Noto Rashi Hebrew"),
            ("ktav", "ktav-hebrew", "Gveret Levin"),
            ("Gveret Levin", "ktav-hebrew", "Gveret Levin"),
            ("solitreo", "solitreo-hebrew", "Solitreo"),
            ("Solitreo", "solitreo-hebrew", "Solitreo"),
        ):
            span = format_hebrew_script_html_span("\u05E9\u05DC\u05D5\u05DD", alias)
            self.assertIn(f'class="{expected_cls}"', span)
            self.assertIn(expected_family, span)
            self.assertIn('dir="rtl"', span)
            self.assertIn("\u05E9\u05DC\u05D5\u05DD", span)
            ooxml = format_hebrew_script_docx_run_xml("\u05E9\u05DC\u05D5\u05DD", alias)
            self.assertIn(f'w:cs="{expected_family}"', ooxml)
            self.assertIn("<w:rtl/>", ooxml)
            self.assertIn(">\u05E9\u05DC\u05D5\u05DD</w:t>", ooxml)

        # Backwards compatibility for format_rashi_* + fail-closed unknown script rejection
        self.assertEqual(format_rashi_html_span("\u05D0"), format_hebrew_script_html_span("\u05D0", "rashi"))
        self.assertEqual(format_rashi_docx_run_xml("\u05D0"), format_hebrew_script_docx_run_xml("\u05D0", "rashi"))
        with self.assertRaises(ValueError):
            format_hebrew_script_html_span("\u05D0", "unknown_script")
        with self.assertRaises(ValueError):
            format_hebrew_script_docx_run_xml("\u05D0", "unknown_script")

        # Headless SymbolPickerDialog & CodeBlockDialog
        ensure_qapplication()
        sym_dlg = SymbolPickerDialog(mode="latex")
        try:
            self.assertEqual(sym_dlg.cb_category.count(), 15)  # All Categories + 14 categories
            if hasattr(sym_dlg, "windowTitle"):
                self.assertIn("14 Categories", sym_dlg.windowTitle())
            filtered = sym_dlg.filter_symbols("infinity", "Calculus & Linear Algebra")
            self.assertTrue(any(e.symbol == "∞" for e in filtered))
            emitted = []
            sym_dlg.symbol_selected.connect(emitted.append)
            sym_dlg.select_entry(filtered[0])
            self.assertEqual(emitted, [r"\infty"])

            heb_filtered = sym_dlg.filter_symbols("alef", "Hebrew Letters & Punctuation")
            self.assertEqual(len(heb_filtered), 1)
            self.assertEqual(sym_dlg.select_entry(heb_filtered[0]), r"\texthebrew{א}")
        finally:
            cleanup_widget(sym_dlg)

        sym_dlg_md = SymbolPickerDialog(mode="markdown")
        try:
            kamatz_hits = sym_dlg_md.filter_symbols("Niqqud Kamatz", "Hebrew Vowelisation (Niqqud & Vocalised)")
            self.assertEqual(len(kamatz_hits), 1)
            self.assertEqual(kamatz_hits[0].display_symbol, "\u25CC\u05B8")
            self.assertEqual(sym_dlg_md.select_entry(kamatz_hits[0]), "\u05B8")
        finally:
            cleanup_widget(sym_dlg_md)

        code_dlg = CodeBlockDialog(mode="latex", default_language="rust", initial_code="fn main() {}")
        try:
            self.assertIn("10 pt", code_dlg.lbl_font_badge.text())
            self.assertGreaterEqual(code_dlg.cb_language.count(), 34)
            self.assertIn("rust", code_dlg.filter_languages("rust"))
            code_dlg.set_language("python")
            formatted = code_dlg.get_formatted_block()
            self.assertIn(r"\fontsize{10}{12}\selectfont", formatted)
        finally:
            cleanup_widget(code_dlg)

    def test_web_studio_hebrew_niqqud_rashi_js_parity_and_hygiene(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        catalogs_js_path = os.path.join(repo_root, "web_studio", "src", "wave_k_catalogs.js")
        features_js_path = os.path.join(repo_root, "web_studio", "src", "wave_k_features.js")
        with open(catalogs_js_path, "r", encoding="utf-8") as fh:
            cat_src = fh.read()
        with open(features_js_path, "r", encoding="utf-8") as fh:
            feat_src = fh.read()

        # Hard hygiene gates on both JS files (0 premature </script, 0 eval/Function, 0 external CDNs)
        cdn_rx = re.compile(
            r"(?:fonts\.googleapis\.com|fonts\.gstatic\.com|cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com|"
            r"<script\b[^>]*\bsrc\s*=\s*[\"']https?://|<link\b[^>]*\bhref\s*=\s*[\"']https?://)",
            re.IGNORECASE,
        )
        for label, src in (("wave_k_catalogs.js", cat_src), ("wave_k_features.js", feat_src)):
            self.assertNotIn("</script", src.lower(), f"Premature closing script tag in {label}")
            self.assertIsNone(re.search(r"\beval\s*\(", src), f"Forbidden eval() in {label}")
            self.assertIsNone(re.search(r"\bnew\s+Function\s*\(", src), f"Forbidden new Function() in {label}")
            self.assertIsNone(cdn_rx.search(src), f"External CDN URL in {label}")

        node_bin = shutil.which("node")
        self.assertIsNotNone(node_bin, "Node.js is required to validate Web Studio JS catalogs")

        # Execute wave_k_catalogs.js + feature body inside isolated Node VM and cross-check Python parity
        probe_script = r"""
const fs = require('fs');
const vm = require('vm');
const catSrc = fs.readFileSync(process.argv[1], 'utf8');
const featRaw = fs.readFileSync(process.argv[2], 'utf8');
const featBody = featRaw.replace(/\/\*\s*@PART:WAVE_K_TEST_DEFS\s*\*\/[\s\S]*?\/\*\s*@END:WAVE_K_TEST_DEFS\s*\*\//, '');
const mockGrid = { innerHTML: '' };
const sandbox = {
    console,
    escapeHtml: (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'),
    escapeXml: (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'),
    document: {
        getElementById: (id) => (id === 'wk-symbol-grid' ? mockGrid : null),
        documentElement: { style: { setProperty: () => {} } }
    }
};
vm.createContext(sandbox);
vm.runInContext(catSrc + '\n' + featBody, sandbox);
sandbox.selectSymbolCategory('Hebrew Letters & Punctuation');
const hebrewGridHtml = mockGrid.innerHTML;
sandbox.selectSymbolCategory('Hebrew Vowelisation (Niqqud & Vocalised)');
const niqqudGridHtml = mockGrid.innerHTML;
const fonts = vm.runInContext('SIL_OFL_FONT_CATALOG', sandbox);
const cats = vm.runInContext('CROSS_EDITOR_SYMBOL_CATEGORIES', sandbox);
const syms = vm.runInContext('CROSS_EDITOR_SYMBOL_CATALOG', sandbox);
const hebrewCats = [
    'Hebrew Letters & Punctuation',
    'Hebrew Vowelisation (Niqqud & Vocalised)'
];
const hebrewDump = {};
for (const c of hebrewCats) {
    hebrewDump[c] = syms.filter((s) => s.category === c).map((s) => ({
        char: s.char,
        latex: s.latex,
        name: s.name,
        displayChar: s.displayChar || '',
        script: s.script || '',
        dir: s.dir || ''
    }));
}
const kamatzMark = syms.find((s) => s.category === 'Hebrew Vowelisation (Niqqud & Vocalised)' && s.char === '\u05B8');
const stashedTokens = [];
const stashedText = sandbox.stashSafeRashiSpansHtml(
    '<span class="rashi-hebrew" onclick="void(0)">\u05D0</span> ' +
    '<span class="ktav-hebrew" onerror="void(0)">\u05E9</span> ' +
    '<span class="solitreo-hebrew" style="color:red">\u05EA</span> ' +
    '<span data-class="ktav-hebrew">\u05D1</span>',
    stashedTokens,
    'MWTEST'
);
const out = {
    fontCount: fonts.length,
    allOfl: fonts.every((f) => f.license === 'SIL OFL 1.1' && f.commercialSafe === true),
    hebrewFonts: fonts.filter((f) => ['Noto Rashi Hebrew', 'Gveret Levin', 'Solitreo', 'Noto Serif Hebrew', 'Frank Ruhl Libre', 'Ezra SIL'].includes(f.name)).map((f) => f.name),
    catCount: cats.length,
    hasRemovedRashiCat: cats.includes('Hebrew Rashi Script (27 Letters)'),
    totalSyms: syms.length,
    hebrewDump,
    rashiSpan: sandbox.formatHebrewScriptSpanHtml('\u05D0', 'rashi'),
    ktavSpan: sandbox.formatHebrewScriptSpanHtml('\u05D0', 'ktav'),
    solitreoSpan: sandbox.formatHebrewScriptSpanHtml('\u05D0', 'solitreo'),
    stashedTokens,
    stashedText,
    kamatzMarkdown: sandbox.formatSymbolForEditor(kamatzMark, 'markdown'),
    hebrewGridHasRtl: hebrewGridHtml.includes('dir="rtl"'),
    niqqudGridHasDottedKamatz: niqqudGridHtml.includes('\u25CC\u05B8')
};
process.stdout.write(JSON.stringify(out));
"""
        proc = subprocess.run(
            [node_bin, "-e", probe_script, catalogs_js_path, features_js_path],
            capture_output=True,
            text=True,
            check=True,
        )
        js_data = json.loads(proc.stdout)
        self.assertEqual(js_data["fontCount"], 32)
        self.assertTrue(js_data["allOfl"])
        self.assertEqual(
            set(js_data["hebrewFonts"]),
            {"Noto Rashi Hebrew", "Gveret Levin", "Solitreo", "Noto Serif Hebrew", "Frank Ruhl Libre", "Ezra SIL"},
        )
        self.assertEqual(js_data["catCount"], 14)
        self.assertFalse(js_data["hasRemovedRashiCat"])
        self.assertEqual(js_data["totalSyms"], 509)
        self.assertGreaterEqual(js_data["totalSyms"], 500)

        # Bit-for-bit parity between Python and JS for both Hebrew categories (96 symbols)
        for cat in (
            "Hebrew Letters & Punctuation",
            "Hebrew Vowelisation (Niqqud & Vocalised)",
        ):
            py_items = [
                (e.symbol, e.latex, e.name, e.display_symbol, e.script)
                for e in SYMBOL_CATALOG
                if e.category == cat
            ]
            js_items = [
                (x["char"], x["latex"], x["name"], x["displayChar"], x["script"])
                for x in js_data["hebrewDump"][cat]
            ]
            self.assertEqual(py_items, js_items, f"Python/JS mismatch in category {cat}")

        self.assertEqual(js_data["rashiSpan"], format_hebrew_script_html_span("\u05D0", "rashi"))
        self.assertEqual(js_data["ktavSpan"], format_hebrew_script_html_span("\u05D0", "ktav"))
        self.assertEqual(js_data["solitreoSpan"], format_hebrew_script_html_span("\u05D0", "solitreo"))
        self.assertEqual(len(js_data["stashedTokens"]), 3)
        self.assertIn('class="rashi-hebrew"', js_data["stashedTokens"][0])
        self.assertIn('class="ktav-hebrew"', js_data["stashedTokens"][1])
        self.assertIn('class="solitreo-hebrew"', js_data["stashedTokens"][2])
        for tok in js_data["stashedTokens"]:
            self.assertNotIn("onclick", tok)
            self.assertNotIn("onerror", tok)
            self.assertNotIn("color:red", tok)
        # data-class="ktav-hebrew" must NOT be stashed
        self.assertIn('data-class="ktav-hebrew"', js_data["stashedText"])
        self.assertEqual(js_data["kamatzMarkdown"], "\u05B8")
        self.assertTrue(js_data["hebrewGridHasRtl"])
        self.assertTrue(js_data["niqqudGridHasDottedKamatz"])

    def test_bundled_offline_hebrew_script_fonts_desktop_and_mirrors(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        valid_sfnt_magics = (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1", b"ttcf")

        # 1. All 3 desktop bundled TTF paths exist & begin with valid TTF/OTF headers + SIL OFL 1.1 licenses
        rashi_path = get_bundled_rashi_font_path()
        self.assertIsNotNone(rashi_path, "Bundled NotoRashiHebrew-Regular.ttf must exist")
        self.assertTrue(rashi_path.endswith("NotoRashiHebrew-Regular.ttf"))

        bundled_paths = get_bundled_hebrew_font_paths()
        self.assertEqual(len(BUNDLED_HEBREW_FONT_FILES), 3)
        self.assertEqual(set(bundled_paths.keys()), {"Noto Rashi Hebrew", "Gveret Levin", "Solitreo"})
        for family, ttf_name, ofl_name in BUNDLED_HEBREW_FONT_FILES:
            fpath = bundled_paths[family]
            self.assertTrue(os.path.isfile(fpath), f"Missing bundled font file: {fpath}")
            self.assertTrue(fpath.endswith(ttf_name))
            with open(fpath, "rb") as fh:
                ttf_header = fh.read(4)
            self.assertIn(ttf_header, valid_sfnt_magics, f"Invalid TTF/OTF magic header for {ttf_name}: {ttf_header!r}")

            ofl_path = os.path.join(os.path.dirname(fpath), ofl_name)
            self.assertTrue(os.path.isfile(ofl_path), f"Missing SIL OFL 1.1 license alongside {ttf_name}: {ofl_path}")
            with open(ofl_path, "r", encoding="utf-8") as fh:
                self.assertIn("SIL OPEN FONT LICENSE", fh.read().upper())

        # 2. Root fonts/ and docs/fonts/ WOFF & TTF mirrors for all 3 fonts match byte-for-byte with valid magics
        for fname, expected_magics in (
            ("NotoRashiHebrew-Regular.woff", (b"wOFF",)),
            ("NotoRashiHebrew-Regular.ttf", valid_sfnt_magics),
            ("GveretLevin-Regular.woff", (b"wOFF",)),
            ("GveretLevin-Regular.ttf", valid_sfnt_magics),
            ("Solitreo-Regular.woff", (b"wOFF",)),
            ("Solitreo-Regular.ttf", valid_sfnt_magics),
        ):
            root_font = os.path.join(repo_root, "fonts", fname)
            docs_font = os.path.join(repo_root, "docs", "fonts", fname)
            self.assertTrue(os.path.isfile(root_font), f"Missing {root_font}")
            self.assertTrue(os.path.isfile(docs_font), f"Missing {docs_font}")
            with open(root_font, "rb") as rf, open(docs_font, "rb") as df:
                r_bytes = rf.read()
                d_bytes = df.read()
            self.assertEqual(r_bytes, d_bytes, f"Mirror drift between {root_font} and {docs_font}")
            self.assertIn(r_bytes[:4], expected_magics, f"Unexpected header for {fname}: {r_bytes[:4]!r}")

        # 3. sw.js and docs/sw.js are byte-identical on multiwriter-v6 and precache all 6 offline Hebrew font files
        root_sw_path = os.path.join(repo_root, "sw.js")
        docs_sw_path = os.path.join(repo_root, "docs", "sw.js")
        with open(root_sw_path, "r", encoding="utf-8") as rsf, open(docs_sw_path, "r", encoding="utf-8") as dsf:
            root_sw = rsf.read()
            docs_sw = dsf.read()
        self.assertEqual(root_sw, docs_sw, "sw.js and docs/sw.js must remain byte-identical")
        self.assertIn("multiwriter-v6", root_sw)
        for asset in (
            "./fonts/NotoRashiHebrew-Regular.woff",
            "./fonts/NotoRashiHebrew-Regular.ttf",
            "./fonts/GveretLevin-Regular.woff",
            "./fonts/GveretLevin-Regular.ttf",
            "./fonts/Solitreo-Regular.woff",
            "./fonts/Solitreo-Regular.ttf",
        ):
            self.assertIn(asset, root_sw)

        # 4. PySide6 desktop QFontDatabase loader runs cleanly and idempotently (0 GPL Qt bindings)
        ensure_qapplication()
        families_first = load_bundled_hebrew_fonts()
        families_second = load_bundled_hebrew_fonts()
        self.assertIsInstance(families_first, list)
        self.assertEqual(families_first, families_second)
        from multi_writer.ui.qt_compat import QT_AVAILABLE

        if QT_AVAILABLE:
            for expected_fam in ("Noto Rashi Hebrew", "Gveret Levin", "Solitreo"):
                self.assertIn(expected_fam, families_first)

        # 5. Assembled offline Web Studio declares @font-face & classes for all 3 fonts with zero external CDNs
        from scripts.build_web_studio import assemble_web_studio, audit_assembled_html

        assembled = assemble_web_studio()
        self.assertEqual(audit_assembled_html(assembled), [])
        for token in (
            "@font-face",
            "font-family: 'Noto Rashi Hebrew';",
            "url('./fonts/NotoRashiHebrew-Regular.woff') format('woff')",
            "url('./fonts/NotoRashiHebrew-Regular.ttf') format('truetype')",
            "font-family: 'Gveret Levin';",
            "url('./fonts/GveretLevin-Regular.woff') format('woff')",
            "url('./fonts/GveretLevin-Regular.ttf') format('truetype')",
            "font-family: 'Solitreo';",
            "url('./fonts/Solitreo-Regular.woff') format('woff')",
            "url('./fonts/Solitreo-Regular.ttf') format('truetype')",
            ".rashi-hebrew",
            ".ktav-hebrew",
            ".solitreo-hebrew",
            'id="web-font-family-select"',
            'id="web-md-font-family-select"',
            'id="web-latex-font-family-select"',
        ):
            self.assertIn(token, assembled, f"Missing offline Hebrew script token in assembled HTML: {token}")
        self.assertNotIn("fonts.googleapis.com", assembled)
        self.assertNotIn("fonts.gstatic.com", assembled)


class TestThreeCoreDesktopEditorsWaveK(unittest.TestCase):
    """Headless Qt tests (`ensure_qapplication()`) for MarkdownEditor, DocxEditor, and LatexEditor."""

    def setUp(self):
        ensure_qapplication()

    def test_markdown_editor_code_fonts_and_symbols(self):
        ed = MarkdownEditor()
        try:
            # Expanded SIL OFL Font Picker + 8-72 pt Editable Size Scale
            self.assertGreaterEqual(ed.cb_font.count(), 22)
            self.assertEqual(ed.cb_font_size.count(), len(FONT_SIZE_LABELS))
            self.assertTrue(ed.cb_font_size.isEditable())
            self.assertEqual(ed.set_font_family("IBM Plex Sans"), "IBM Plex Sans")
            self.assertEqual(ed.get_font_family(), "IBM Plex Sans")
            self.assertEqual(ed.set_font_size("10.5 pt"), 10.5)
            self.assertEqual(ed.set_font_size("72 pt"), 72.0)
            self.assertEqual(ed.set_font_size("15.5"), 15.5)
            self.assertEqual(ed.get_font_size(), 15.5)

            # Dedicated Inline Code + Code Block buttons & methods
            self.assertIsNotNone(ed.btn_inline_code)
            self.assertIsNotNone(ed.btn_code_block)
            ed.insert_inline_code("samtools_qc")
            self.assertIn("`samtools_qc`", ed.get_text())
            ed.insert_code_block(language="snakemake", code="rule all:\n    input: 'a.vcf'")
            self.assertIn("```snakemake\nrule all:\n    input: 'a.vcf'\n```", ed.get_text())

            # Unified 360+ Symbol Picker inserts Unicode in Markdown
            self.assertIsNotNone(ed.btn_symbol_picker)
            dlg = ed.open_symbol_picker(show_modal=False)
            try:
                pi_entry = next(e for e in search_symbols("pi", "Greek Lowercase") if e.symbol == "π")
                dlg.select_entry(pi_entry)
                self.assertIn("π", ed.get_text())
            finally:
                cleanup_widget(dlg)
        finally:
            cleanup_widget(ed)

    def test_docx_editor_code_fonts_and_symbols(self):
        ed = DocxEditor()
        try:
            self.assertIsInstance(ed, DocxEditorTab)
            self.assertGreaterEqual(ed.cb_font.count(), 22)
            self.assertEqual(ed.cb_font_size.count(), len(FONT_SIZE_LABELS))
            self.assertTrue(ed.cb_font_size.isEditable())
            self.assertEqual(ed.set_font_family("Carlito"), "Carlito")
            self.assertEqual(ed.set_font_size("10.5 pt"), 10.5)
            self.assertEqual(ed.set_font_size("48 pt"), 48.0)
            self.assertEqual(ed.set_font_size("13.25"), 13.25)

            # Markdown Source mode Inline Code & Code Block
            self.assertIsNotNone(ed.btn_inline_code)
            self.assertIsNotNone(ed.btn_code_block)
            ed.insert_inline_code("bcftools_norm")
            self.assertIn("`bcftools_norm`", ed.get_text())
            ed.insert_code_block(language="sql", code="SELECT * FROM variants;")
            self.assertIn("```sql\nSELECT * FROM variants;\n```", ed.get_text())

            # WYSIWYG Rich Text mode preserves 10 pt monospace code formatting
            ed.set_edit_mode("WYSIWYG Rich Text")
            ed.insert_inline_code("inline_10pt")
            ed.insert_code_block(language="python", code="def f():\n    return 1")
            wysiwyg_html = ed.editor.toHtml()
            self.assertIn("10pt", wysiwyg_html)
            self.assertIn("Consolas", wysiwyg_html)

            # Unified Symbol Picker inserts Unicode in DOCX
            ed.set_edit_mode("Markdown Source")
            dlg = ed.open_symbol_picker(show_modal=False)
            try:
                omega_entry = next(e for e in search_symbols("Omega", "Greek Uppercase") if e.symbol == "Ω")
                dlg.select_entry(omega_entry)
                self.assertIn("Ω", ed.get_text())
            finally:
                cleanup_widget(dlg)
        finally:
            cleanup_widget(ed)

    def test_latex_editor_code_fonts_and_symbols(self):
        ed = LatexEditor()
        try:
            self.assertIsInstance(ed, OverleafLaTeXEditor)
            self.assertGreaterEqual(ed.cb_font.count(), 22)
            self.assertEqual(ed.cb_font_size.count(), len(FONT_SIZE_LABELS))
            self.assertTrue(ed.cb_font_size.isEditable())
            self.assertEqual(ed.set_font_family("STIX Two Text"), "STIX Two Text")
            self.assertEqual(ed.set_font_size("10.5 pt"), 10.5)
            self.assertEqual(ed.set_font_size("72 pt"), 72.0)
            self.assertEqual(ed.set_font_size("17.5"), 17.5)

            # Dedicated Inline Code + 10 pt Code Block
            self.assertIsNotNone(ed.btn_inline_code)
            self.assertIsNotNone(ed.btn_code_block)
            ed.insert_inline_code("cnv_score")
            self.assertIn(r"\texttt{cnv\_score}", ed.get_text())
            ed.insert_inline_code("x + 1", language="python")
            self.assertIn(r"\lstinline[", ed.get_text())
            ed.insert_code_block(language="python", code="def run():\n    return 42")
            txt = ed.get_text()
            self.assertIn(r"\begin{lstlisting}[", txt)
            self.assertIn(r"\fontsize{10}{12}\selectfont", txt)

            # Unified Symbol Picker inserts LaTeX command in LatexEditor
            self.assertIsNotNone(ed.btn_symbol_picker)
            dlg = ed.open_symbol_picker(show_modal=False)
            try:
                lambda_entry = next(e for e in search_symbols("lambda", "Greek Lowercase") if e.symbol == "λ")
                dlg.select_entry(lambda_entry)
                self.assertIn(r"\lambda", ed.get_text())
            finally:
                cleanup_widget(dlg)
        finally:
            cleanup_widget(ed)


class TestWaveKAstAndLicenseHygiene(unittest.TestCase):
    """Verify zero silent `except ...: pass` and zero GPL/PyQt6 dependencies across all 10 owned files."""

    OWNED_FILES = (
        "multiwriter/docx_engine/omml_converter.py",
        "multiwriter/parser/math_extractor.py",
        "multiwriter/docx_engine/styles.py",
        "multi_writer/export/docx_export.py",
        "multi_writer/utils/syntax_highlighter.py",
        "multi_writer/core/typography_symbols.py",
        "multi_writer/editors/markdown_editor.py",
        "multi_writer/editors/docx_editor.py",
        "multi_writer/editors/latex_editor.py",
        "tests/test_waveK_math_code_fonts.py",
    )

    def test_zero_silent_except_pass_and_zero_direct_pyqt6_imports(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for rel in self.OWNED_FILES:
            fp = os.path.join(repo_root, rel)
            with open(fp, "r", encoding="utf-8") as fh:
                src = fh.read()
            tree = ast.parse(src, filename=fp)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    is_silent_pass = (
                        len(node.body) == 1
                        and isinstance(node.body[0], ast.Pass)
                    )
                    self.assertFalse(
                        is_silent_pass,
                        f"Silent `except ...: pass` found in {rel}:{node.lineno}",
                    )
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    mod_name = getattr(node, "module", "") or ""
                    names = [a.name for a in node.names]
                    self.assertFalse(
                        "PyQt6" in mod_name or any("PyQt6" in nm for nm in names),
                        f"Direct PyQt6 import found in {rel}:{node.lineno}",
                    )

    def test_rt1_typography_control_chars_quotes_and_nonfinite_font_size(self):
        """RT1 #17 & #23: strip XML 1.0 control chars, escape quotes, and reject ±Inf font sizes."""
        import xml.etree.ElementTree as ET
        from multi_writer.core.typography_symbols import (
            format_rashi_docx_run_xml,
            format_rashi_html_span,
            parse_custom_font_size,
        )

        # #17a: XML 1.0 illegal control characters must be stripped so OOXML parses cleanly
        xml_frag = format_rashi_docx_run_xml("א\x00\x07\x0b\x1f\"'<>&")
        wrapped = (
            '<root xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"{xml_frag}</root>"
        )
        root = ET.fromstring(wrapped)
        t_el = root.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")
        self.assertIsNotNone(t_el)
        self.assertEqual(t_el.text, "א\"'<>&")

        # #17b: HTML span must escape quotes and strip control characters
        span = format_rashi_html_span('א\x00" onclick="alert(1)')
        self.assertNotIn("\x00", span)
        self.assertNotIn('" onclick="', span)
        self.assertIn("&quot;", span)

        # #23: ±Inf and NaN must raise ValueError (never silently clamp)
        for bad in (float("inf"), float("-inf"), float("nan")):
            with self.assertRaises(ValueError):
                parse_custom_font_size(bad)


if __name__ == "__main__":
    unittest.main()
