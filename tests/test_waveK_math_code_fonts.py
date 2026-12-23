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
import os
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
    FONT_SIZE_LABELS,
    FONT_SIZE_SCALE_PT,
    SIL_OFL_FONT_CATALOG,
    SYMBOL_CATALOG,
    SYMBOL_CATEGORIES,
    CodeBlockDialog,
    SymbolEntry,
    SymbolPickerDialog,
    format_symbol_for_editor,
    get_font_entry,
    get_font_families,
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
                t_el = r.find("w:t", NS)
                if t_el is None or not t_el.text:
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
        self.assertGreaterEqual(len(SIL_OFL_FONT_CATALOG), 22)
        families = get_font_families(include_aliases=True)
        for req in (
            "Carlito", "Caladea", "Liberation Serif", "Liberation Sans", "Liberation Mono",
            "Inter", "IBM Plex Sans", "IBM Plex Serif", "IBM Plex Mono",
            "Source Serif 4", "Source Sans 3", "Source Code Pro", "EB Garamond",
            "Libertinus Serif", "Latin Modern Roman", "STIX Two Text", "STIX Two Math",
            "JetBrains Mono", "Fira Code", "Noto Sans", "Noto Serif", "Merriweather",
            "Calibri", "Times New Roman", "Arial", "Georgia", "Consolas",
        ):
            self.assertIn(req, families)
            entry = get_font_entry(req)
            self.assertIsNotNone(entry)
            self.assertIn(entry.category, ("Serif", "Sans", "Monospace", "Math"))
            self.assertIn(entry.license, ("SIL OFL 1.1", "Apache-2.0", "System Metric Reference"))
            self.assertTrue(entry.metric_equivalent)
            self.assertTrue(entry.latex_package)
            self.assertTrue(entry.css_stack)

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

    def test_360_plus_12_category_symbol_catalog(self):
        self.assertEqual(len(SYMBOL_CATEGORIES), 12)
        self.assertGreaterEqual(len(SYMBOL_CATALOG), 360)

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

        # Search & mode formatting
        alpha_hits = search_symbols("alpha", category="Greek Lowercase")
        self.assertTrue(any(e.symbol == "α" and e.latex == r"\alpha" for e in alpha_hits))
        alpha_entry = next(e for e in alpha_hits if e.symbol == "α")
        self.assertEqual(format_symbol_for_editor(alpha_entry, "markdown"), "α")
        self.assertEqual(format_symbol_for_editor(alpha_entry, "docx"), "α")
        self.assertEqual(format_symbol_for_editor(alpha_entry, "latex"), r"\alpha")

        # Headless SymbolPickerDialog & CodeBlockDialog
        ensure_qapplication()
        sym_dlg = SymbolPickerDialog(mode="latex")
        try:
            filtered = sym_dlg.filter_symbols("infinity", "Calculus & Linear Algebra")
            self.assertTrue(any(e.symbol == "∞" for e in filtered))
            emitted = []
            sym_dlg.symbol_selected.connect(emitted.append)
            sym_dlg.select_entry(filtered[0])
            self.assertEqual(emitted, [r"\infty"])
        finally:
            cleanup_widget(sym_dlg)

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


if __name__ == "__main__":
    unittest.main()
