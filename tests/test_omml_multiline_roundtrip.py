"""
Multi-Writer — Bidirectional Inline, Display & Multiline OMML Round-Trip Suite
======================================================================
Module:       tests.test_omml_multiline_roundtrip
Layer:        Verification / Unit & Integration Tests
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: unittest (stdlib), xml.etree.ElementTree (stdlib), zipfile (stdlib),
              optional python-docx

Purpose:
    Verifies full bidirectional visual and structural OMML parity (LaTeX <-> DOCX
    and DOCX -> LaTeX -> DOCX) across BOTH the python-docx exporter and the
    pure-stdlib OOXML fallback exporter for inline ($...$, \\(...\\)), single-line
    display ($$...$$, \\[...\\], equation), multiline environments (align, align*,
    aligned, gather, gather*, split, multline, flalign, subequations), piecewise
    cases, and matrices (pmatrix, bmatrix).
"""

from __future__ import annotations

import ast
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from typing import Dict, List, Tuple

from multi_writer.export.docx_export import DocxEngine
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.docx_engine.omml_converter import (
    OMML_NS,
    build_display_equation_omml_plan,
    latex_equation_to_omml_paras,
    latex_inline_to_omml,
    omml_eqarr_rows_to_latex,
    omml_to_latex,
)

W_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_URI = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = f"{{{W_URI}}}"
M = f"{{{M_URI}}}"
NS = {"w": W_URI, "m": M_URI}


def _validate_and_parse_docx(docx_path: str) -> ET.Element:
    """Validate ZIP CRC integrity and ET.fromstring well-formedness of EVERY XML/rels member."""
    with zipfile.ZipFile(docx_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise AssertionError(f"Corrupt ZIP member in {docx_path}: {bad}")
        names = zf.namelist()
        if "word/document.xml" not in names:
            raise AssertionError(f"Missing word/document.xml in {docx_path}")
        doc_root = None
        for member in names:
            if member.lower().endswith((".xml", ".rels")):
                parsed = ET.fromstring(zf.read(member))
                if member == "word/document.xml":
                    doc_root = parsed
        assert doc_root is not None
        return doc_root


def _omml_topology(root: ET.Element) -> Dict[str, int]:
    """Summarize native OMML structural counts in word/document.xml."""
    return {
        "oMathPara": len(root.findall(".//m:oMathPara", NS)),
        "oMath": len(root.findall(".//m:oMath", NS)),
        "eqArr": len(root.findall(".//m:eqArr", NS)),
        "aln": len(root.findall(".//m:aln", NS)),
        "f": len(root.findall(".//m:f", NS)),
        "rad": len(root.findall(".//m:rad", NS)),
        "nary": len(root.findall(".//m:nary", NS)),
        "m": len(root.findall(".//m:m", NS)),
        "sSup": len(root.findall(".//m:sSup", NS)),
        "sSub": len(root.findall(".//m:sSub", NS)),
        "sSubSup": len(root.findall(".//m:sSubSup", NS)),
        "tbl": len(root.findall(".//w:tbl", NS)),
    }


def _extract_eq_table_right_labels(root: ET.Element) -> List[List[str]]:
    """Return right-column label paragraphs for every 1x2 borderless equation layout table."""
    out: List[List[str]] = []
    for tbl in root.findall(".//w:tbl", NS):
        rows = tbl.findall("./w:tr", NS)
        if len(rows) != 1:
            continue
        cells = rows[0].findall("./w:tc", NS)
        if len(cells) != 2:
            continue
        if cells[0].find(".//m:oMath", NS) is None:
            continue
        labels: List[str] = []
        for p in cells[1].findall("./w:p", NS):
            jc = p.find("./w:pPr/w:jc", NS)
            if jc is None or jc.get(f"{W}val") != "right":
                raise AssertionError("Equation number paragraph must be right-aligned (w:jc w:val='right')")
            labels.append("".join(t.text or "" for t in p.findall(".//w:t", NS)).strip())
        out.append(labels)
    return out


def _exporters() -> List[Tuple[str, object]]:
    exps: List[Tuple[str, object]] = [("pure_stdlib", DocxEngine._export_via_pure_docx)]
    if DocxEngine.is_available():
        exps.insert(0, ("python_docx", DocxEngine._export_via_docx))
    return exps


def _importers() -> List[Tuple[str, object]]:
    imps: List[Tuple[str, object]] = [("pure_xml", DocxEngine._import_via_xml)]
    if DocxEngine.is_available():
        imps.insert(0, ("python_docx", DocxEngine.import_docx))
    return imps


class TestInlineOmmlParityBothExporters(unittest.TestCase):
    """Verify native inline <m:oMath> parity for $...$ and \\(...\\) across BOTH exporters."""

    INLINE_MD = (
        "# Inline $E = mc^2$ Heading\n\n"
        "Dollar inline equations: $E = mc^2$, $\\alpha_i + \\beta^2$, and $\\frac{a}{b}$.\n\n"
        "Paren inline equations: \\(E = mc^2\\), \\(\\alpha_i + \\beta^2\\), and \\(\\frac{a}{b}\\).\n\n"
        "Simple and spaced paren: $x$, \\( y + z \\), \\(\\sqrt{x^2 + 1}\\), and $\\sum_{i=1}^{n} x_i$.\n\n"
        "- List item with $\\frac{a}{b}$ and \\(E = mc^2\\).\n\n"
        "> Blockquote with $\\alpha_i + \\beta^2$.\n\n"
        "| Quantity | Formula |\n"
        "| --- | --- |\n"
        "| Energy | $E = mc^2$ |\n"
        "| Ratio | \\(\\frac{a}{b}\\) |\n\n"
        "Currency untouched: $50-$100, $50–$100, and escaped \\$50.\n"
    )

    def test_inline_dollar_and_paren_emit_native_omath_both_exporters(self):
        with tempfile.TemporaryDirectory() as td:
            topologies: Dict[str, Dict[str, int]] = {}
            for exp_name, exp_fn in _exporters():
                with self.subTest(exporter=exp_name):
                    out_path = os.path.join(td, f"inline_{exp_name}.docx")
                    exp_fn(self.INLINE_MD, out_path, title="Inline OMML", author="Tester", bibliography=None)
                    root = _validate_and_parse_docx(out_path)
                    topo = _omml_topology(root)
                    topologies[exp_name] = topo

                    # 16 inline equations total (1 heading + 3 dollar + 3 paren + 4 simple/spaced + 2 list + 1 quote + 2 table)
                    self.assertEqual(topo["oMathPara"], 0, "Inline math must not emit display <m:oMathPara>")
                    self.assertEqual(topo["oMath"], 16, f"Every inline equation must emit native <m:oMath> ({exp_name})")
                    self.assertEqual(topo["f"], 4, "Expected 4 inline fractions <m:f>")
                    self.assertEqual(topo["rad"], 1, "Expected 1 inline radical <m:rad>")
                    self.assertEqual(topo["nary"], 1, "Expected 1 inline summation <m:nary>")
                    self.assertGreaterEqual(topo["sSup"], 8)
                    self.assertGreaterEqual(topo["sSub"], 4)

                    # Zero raw LaTeX command leakage into plain <w:t> runs (no silent degradation!)
                    plain_w_t = "".join(t.text or "" for t in root.findall(".//w:t", NS))
                    self.assertNotIn(r"\frac", plain_w_t)
                    self.assertNotIn(r"\alpha", plain_w_t)
                    self.assertNotIn(r"\sqrt", plain_w_t)
                    self.assertNotIn(r"\sum", plain_w_t)
                    self.assertNotIn(r"\(", plain_w_t)
                    self.assertNotIn(r"\)", plain_w_t)

                    # Currency spans stay untouched in plain text
                    self.assertIn("$50-$100", plain_w_t)
                    self.assertIn("$50–$100", plain_w_t)

                    # Bidirectional DOCX -> LaTeX -> DOCX round-trip across BOTH importers
                    for imp_name, imp_fn in _importers():
                        imported_md = imp_fn(out_path)
                        self.assertIn("$E = mc^2$", imported_md, f"Missing $E = mc^2$ ({exp_name}->{imp_name})")
                        self.assertIn(r"$\alpha_i + \beta^2$", imported_md)
                        self.assertIn(r"$\frac{a}{b}$", imported_md)
                        self.assertIn(r"$\sqrt{x^2 + 1}$", imported_md)
                        self.assertIn(r"$\sum_{i = 1}^n x_i$", imported_md)

                        rt_path = os.path.join(td, f"inline_{exp_name}_rt_{imp_name}.docx")
                        exp_fn(imported_md, rt_path, title="Inline OMML", author="Tester", bibliography=None)
                        rt_root = _validate_and_parse_docx(rt_path)
                        rt_topo = _omml_topology(rt_root)
                        self.assertEqual(rt_topo["oMath"], topo["oMath"])
                        self.assertEqual(rt_topo["f"], topo["f"])
                        self.assertEqual(rt_topo["rad"], topo["rad"])
                        self.assertEqual(rt_topo["nary"], topo["nary"])

            # Identical OMML topology between python-docx and pure-stdlib exporters
            if "python_docx" in topologies and "pure_stdlib" in topologies:
                self.assertEqual(topologies["python_docx"], topologies["pure_stdlib"])

    def test_build_ooxml_table_standalone_inline_math(self):
        rows = [
            "| Metric | Equation |",
            "| --- | --- |",
            "| Energy | $E = mc^2$ |",
            "| Fraction | \\(\\frac{a}{b}\\) |",
        ]
        tbl_xml = DocxEngine._build_ooxml_table(rows, inline_renderer=None)
        wrapped = (
            f'<root xmlns:w="{W_URI}" xmlns:m="{M_URI}">'
            f"{tbl_xml}</root>"
        )
        root = ET.fromstring(wrapped)
        self.assertEqual(len(root.findall(".//m:oMath", NS)), 2)
        self.assertEqual(len(root.findall(".//m:f", NS)), 1)


class TestSingleLineDisplayEquationsBothExporters(unittest.TestCase):
    """Verify $$...$$, \\[...\\], \\begin{equation}, \\begin{equation*}, \\tag, \\nonumber across BOTH exporters."""

    DISPLAY_MD = (
        "Single-line dollar display:\n\n"
        "$$E = mc^2$$\n\n"
        "Multi-line delimited display with integral and root:\n\n"
        "$$\n"
        "\\int_0^{\\infty} e^{-x^2} dx = \\frac{\\sqrt{\\pi}}{2}\n"
        "$$\n\n"
        "Bracket display with explicit tag:\n\n"
        "\\[\\sum_{k=1}^{n} k^2 = \\frac{n(n+1)(2n+1)}{6} \\tag{2.1}\\]\n\n"
        "Numbered equation environment:\n\n"
        "\\begin{equation}\n"
        "a^2 + b^2 = c^2\n"
        "\\end{equation}\n\n"
        "Starred equation environment (unnumbered):\n\n"
        "\\begin{equation*}\n"
        "\\alpha_i + \\beta^2 = \\gamma_{i}^{2}\n"
        "\\end{equation*}\n\n"
        "Equation with starred bare tag:\n\n"
        "\\begin{equation}\n"
        "F = ma \\tag*{Eq. A}\n"
        "\\end{equation}\n\n"
        "Equation suppressed with nonumber:\n\n"
        "\\begin{equation}\n"
        "p = mv \\nonumber\n"
        "\\end{equation}\n"
    )

    def test_single_line_display_roundtrip_and_numbering_both_exporters(self):
        with tempfile.TemporaryDirectory() as td:
            topologies: Dict[str, Dict[str, int]] = {}
            for exp_name, exp_fn in _exporters():
                with self.subTest(exporter=exp_name):
                    out_path = os.path.join(td, f"single_disp_{exp_name}.docx")
                    exp_fn(self.DISPLAY_MD, out_path, title="Single Display", author="Tester", bibliography=None)
                    root = _validate_and_parse_docx(out_path)
                    ox = audit_openxml_compliance(out_path)
                    self.assertTrue(ox["passed"], f"OpenXML compliance failed ({exp_name}): {ox['findings']}")

                    topo = _omml_topology(root)
                    topologies[exp_name] = topo
                    self.assertEqual(topo["oMathPara"], 7)
                    self.assertEqual(topo["oMath"], 7)
                    self.assertEqual(topo["nary"], 2)
                    self.assertEqual(topo["f"], 2)
                    self.assertEqual(topo["rad"], 1)
                    self.assertEqual(topo["sSubSup"], 1)

                    # Exactly 3 numbered equations: (2.1), (1), and bare Eq. A
                    labels = _extract_eq_table_right_labels(root)
                    self.assertEqual(labels, [["(2.1)"], ["(1)"], ["Eq. A"]])

                    # Round-trip DOCX -> LaTeX -> DOCX
                    for imp_name, imp_fn in _importers():
                        imported = imp_fn(out_path)
                        self.assertIn("$$E = mc^2$$", imported)
                        self.assertIn(r"\int_0^{\infty}", imported)
                        self.assertIn(r"\sqrt{\pi}", imported)
                        self.assertIn(r"\tag{2.1}", imported)
                        self.assertIn(r"\tag{1}", imported)
                        self.assertIn(r"\tag*{Eq. A}", imported)

                        rt_path = os.path.join(td, f"single_disp_{exp_name}_rt_{imp_name}.docx")
                        exp_fn(imported, rt_path, title="Single Display", author="Tester", bibliography=None)
                        rt_root = _validate_and_parse_docx(rt_path)
                        self.assertEqual(_omml_topology(rt_root), topo)
                        self.assertEqual(_extract_eq_table_right_labels(rt_root), labels)

            if "python_docx" in topologies and "pure_stdlib" in topologies:
                self.assertEqual(topologies["python_docx"], topologies["pure_stdlib"])


class TestMultilineAlignAndEnvironmentsBothExporters(unittest.TestCase):
    """Verify align, align*, aligned, gather, gather*, split, multline, flalign, subequations across BOTH exporters."""

    def test_align_with_tags_nonumber_notag_and_align_star(self):
        md = (
            "\\begin{align}\n"
            "  y_1 &= a x + b \\tag{4.1} \\\\\n"
            "  y_2 &= c x + d \\nonumber \\\\\n"
            "  y_3 &= e x + f \\notag \\\\\n"
            "  y_4 &= g x + h\n"
            "\\end{align}\n\n"
            "\\begin{align*}\n"
            "  f(x) &= x^2 + 1 \\\\\n"
            "       &= (x + 1)(x - 1) + 2\n"
            "\\end{align*}\n"
        )
        with tempfile.TemporaryDirectory() as td:
            topologies: Dict[str, Dict[str, int]] = {}
            for exp_name, exp_fn in _exporters():
                with self.subTest(exporter=exp_name):
                    out_path = os.path.join(td, f"align_{exp_name}.docx")
                    exp_fn(md, out_path, title="Align", author="Tester", bibliography=None)
                    root = _validate_and_parse_docx(out_path)
                    ox = audit_openxml_compliance(out_path)
                    self.assertTrue(ox["passed"], f"OpenXML audit failed ({exp_name}): {ox['findings']}")

                    topo = _omml_topology(root)
                    topologies[exp_name] = topo
                    self.assertEqual(topo["oMathPara"], 2)
                    self.assertEqual(topo["eqArr"], 2)
                    self.assertEqual(topo["aln"], 6, "Expected 4 <m:aln/> in align + 2 <m:aln/> in align*")

                    # Verify exact row counts inside each <m:eqArr>
                    eq_arrs = root.findall(".//m:eqArr", NS)
                    self.assertEqual(len(eq_arrs[0].findall("./m:e", NS)), 4)
                    self.assertEqual(len(eq_arrs[1].findall("./m:e", NS)), 2)

                    # Verify per-line right-aligned numbers: (4.1), empty, empty, (1)
                    labels = _extract_eq_table_right_labels(root)
                    self.assertEqual(labels, [["(4.1)", "", "", "(1)"]])

                    # Reverse DOCX -> LaTeX -> DOCX round-trip
                    for imp_name, imp_fn in _importers():
                        imported = imp_fn(out_path)
                        self.assertIn(r"\begin{aligned}", imported)
                        self.assertIn(r"\end{aligned}", imported)
                        self.assertIn("&=", imported)
                        self.assertIn(r"\\", imported)
                        self.assertIn(r"\tag{4.1}", imported)
                        self.assertIn(r"\nonumber", imported)
                        self.assertIn(r"\tag{1}", imported)

                        rt_path = os.path.join(td, f"align_{exp_name}_rt_{imp_name}.docx")
                        exp_fn(imported, rt_path, title="Align", author="Tester", bibliography=None)
                        rt_root = _validate_and_parse_docx(rt_path)
                        self.assertEqual(_omml_topology(rt_root), topo)
                        self.assertEqual(_extract_eq_table_right_labels(rt_root), labels)

            if "python_docx" in topologies and "pure_stdlib" in topologies:
                self.assertEqual(topologies["python_docx"], topologies["pure_stdlib"])

    def test_aligned_gather_split_multline_flalign_and_subequations(self):
        md = (
            "$$\n"
            "\\begin{aligned}\n"
            "  u &= \\frac{a}{b} \\\\\n"
            "  v &= \\sqrt{c}\n"
            "\\end{aligned}\n"
            "$$\n\n"
            "\\begin{gather}\n"
            "  a = b + c \\\\\n"
            "  d = e + f \\nonumber \\\\\n"
            "  g = h + i\n"
            "\\end{gather}\n\n"
            "\\begin{gather*}\n"
            "  \\sum_{k=1}^{n} k = \\frac{n(n+1)}{2} \\\\\n"
            "  \\int_0^1 x^2 dx = \\frac{1}{3}\n"
            "\\end{gather*}\n\n"
            "\\begin{equation}\n"
            "\\begin{split}\n"
            "  S &= a + b \\\\\n"
            "    &= c + d\n"
            "\\end{split}\n"
            "\\end{equation}\n\n"
            "\\begin{split}\n"
            "  T &= p + q \\\\\n"
            "    &= r + s\n"
            "\\end{split}\n\n"
            "\\begin{multline}\n"
            "  x_1 + x_2 + x_3 \\\\\n"
            "  + x_4 + x_5 + x_6\n"
            "\\end{multline}\n\n"
            "\\begin{flalign}\n"
            "  x &= y + 1 & \\\\\n"
            "  z &= w + 2 &\n"
            "\\end{flalign}\n\n"
            "\\begin{subequations}\n"
            "\\begin{align}\n"
            "  E &= mc^2 \\\\\n"
            "  p &= mv\n"
            "\\end{align}\n"
            "\\end{subequations}\n"
        )
        with tempfile.TemporaryDirectory() as td:
            topologies: Dict[str, Dict[str, int]] = {}
            for exp_name, exp_fn in _exporters():
                with self.subTest(exporter=exp_name):
                    out_path = os.path.join(td, f"envs_{exp_name}.docx")
                    exp_fn(md, out_path, title="Multiline Envs", author="Tester", bibliography=None)
                    root = _validate_and_parse_docx(out_path)
                    ox = audit_openxml_compliance(out_path)
                    self.assertTrue(ox["passed"], f"OpenXML audit failed ({exp_name}): {ox['findings']}")

                    topo = _omml_topology(root)
                    topologies[exp_name] = topo
                    self.assertEqual(topo["oMathPara"], 8)
                    self.assertEqual(topo["eqArr"], 8)
                    # aligned(2) + equation/split(2) + split(2) + flalign(2, trailing & stripped!) + subequations(2) = 10
                    self.assertEqual(topo["aln"], 10)
                    self.assertEqual(topo["f"], 3)
                    self.assertEqual(topo["rad"], 1)
                    self.assertEqual(topo["nary"], 2)

                    expected_labels = [
                        ["(1)", "", "(2)"],    # gather with \nonumber on middle row
                        ["(3)"],               # equation wrapping split (block number)
                        ["(4)"],               # multline (block number)
                        ["(5)", "(6)"],        # flalign (per-line numbers)
                        ["(7a)", "(7b)"],      # subequations
                    ]
                    self.assertEqual(_extract_eq_table_right_labels(root), expected_labels)

                    # Reverse DOCX -> LaTeX -> DOCX round-trip
                    for imp_name, imp_fn in _importers():
                        imported = imp_fn(out_path)
                        self.assertGreaterEqual(imported.count(r"\begin{aligned}"), 8)
                        self.assertNotIn(r"\qquad &", imported, "flalign trailing & spacer must not leak")
                        self.assertIn(r"\tag{7a}", imported)
                        self.assertIn(r"\tag{7b}", imported)

                        rt_path = os.path.join(td, f"envs_{exp_name}_rt_{imp_name}.docx")
                        exp_fn(imported, rt_path, title="Multiline Envs", author="Tester", bibliography=None)
                        rt_root = _validate_and_parse_docx(rt_path)
                        self.assertEqual(_omml_topology(rt_root), topo)
                        self.assertEqual(_extract_eq_table_right_labels(rt_root), expected_labels)

            if "python_docx" in topologies and "pure_stdlib" in topologies:
                self.assertEqual(topologies["python_docx"], topologies["pure_stdlib"])


class TestCasesAndMatricesBothExporters(unittest.TestCase):
    """Verify piecewise cases and pmatrix/bmatrix (standalone, display, and nested in align)."""

    CASES_MAT_MD = (
        "$$\n"
        "f(x) = \\begin{cases}\n"
        "  x^2 & x \\ge 0 \\\\\n"
        "  -x & x < 0\n"
        "\\end{cases}\n"
        "$$\n\n"
        "\\begin{pmatrix}\n"
        "  a & b \\\\\n"
        "  c & d\n"
        "\\end{pmatrix}\n\n"
        "\\begin{bmatrix}\n"
        "  1 & 2 \\\\\n"
        "  3 & 4\n"
        "\\end{bmatrix}\n\n"
        "\\begin{align}\n"
        "  g(x) &= \\begin{cases} 1 & x > 0 \\\\ 0 & x \\le 0 \\end{cases} \\tag{5.1} \\\\\n"
        "  M &= \\begin{pmatrix} \\alpha & \\beta \\\\ \\gamma & \\delta \\end{pmatrix} \\nonumber\n"
        "\\end{align}\n"
    )

    def test_cases_and_matrices_roundtrip_both_exporters(self):
        with tempfile.TemporaryDirectory() as td:
            topologies: Dict[str, Dict[str, int]] = {}
            for exp_name, exp_fn in _exporters():
                with self.subTest(exporter=exp_name):
                    out_path = os.path.join(td, f"cases_mat_{exp_name}.docx")
                    exp_fn(self.CASES_MAT_MD, out_path, title="Cases & Matrices", author="Tester", bibliography=None)
                    root = _validate_and_parse_docx(out_path)
                    ox = audit_openxml_compliance(out_path)
                    self.assertTrue(ox["passed"], f"OpenXML audit failed ({exp_name}): {ox['findings']}")

                    topo = _omml_topology(root)
                    topologies[exp_name] = topo
                    self.assertEqual(topo["oMathPara"], 4)
                    # 2 cases <m:eqArr> + 1 outer align <m:eqArr> = 3
                    self.assertEqual(topo["eqArr"], 3)
                    # 2 aln in first cases + 2 aln in nested cases + 2 aln in outer align = 6
                    self.assertEqual(topo["aln"], 6)
                    # pmatrix + bmatrix + nested pmatrix = 3 <m:m>
                    self.assertEqual(topo["m"], 3)
                    self.assertEqual(_extract_eq_table_right_labels(root), [["(5.1)", ""]])

                    # Verify delimiter attributes on cases ({,"") and matrices ((,) and [,])
                    delim_pairs = []
                    for d_el in root.findall(".//m:d", NS):
                        dpr = d_el.find("m:dPr", NS)
                        beg = dpr.find("m:begChr", NS).get(f"{M}val") if dpr is not None and dpr.find("m:begChr", NS) is not None else "("
                        end = dpr.find("m:endChr", NS).get(f"{M}val") if dpr is not None and dpr.find("m:endChr", NS) is not None else ")"
                        delim_pairs.append((beg, end))
                    self.assertIn(("{", ""), delim_pairs)
                    self.assertIn(("(", ")"), delim_pairs)
                    self.assertIn(("[", "]"), delim_pairs)

                    # Round-trip DOCX -> LaTeX -> DOCX
                    for imp_name, imp_fn in _importers():
                        imported = imp_fn(out_path)
                        self.assertIn(r"\begin{cases} x^2 & x \ge 0 \\ -x & x < 0 \end{cases}", imported)
                        self.assertIn(r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}", imported)
                        self.assertIn(r"\begin{bmatrix} 1 & 2 \\ 3 & 4 \end{bmatrix}", imported)
                        self.assertIn(r"\tag{5.1}", imported)
                        self.assertIn(r"\nonumber", imported)

                        rt_path = os.path.join(td, f"cases_mat_{exp_name}_rt_{imp_name}.docx")
                        exp_fn(imported, rt_path, title="Cases & Matrices", author="Tester", bibliography=None)
                        rt_root = _validate_and_parse_docx(rt_path)
                        self.assertEqual(_omml_topology(rt_root), topo)
                        self.assertEqual(_extract_eq_table_right_labels(rt_root), [["(5.1)", ""]])

            if "python_docx" in topologies and "pure_stdlib" in topologies:
                self.assertEqual(topologies["python_docx"], topologies["pure_stdlib"])


class TestCrossExporterProRoutingAndHygiene(unittest.TestCase):
    """Verify cross-exporter round-trips, pro-feature routing, XML escaping, and static hygiene."""

    def test_cross_exporter_and_pro_feature_fallback_routing(self):
        md = (
            "Inline $E = mc^2$ and \\(\\frac{a}{b}\\) with comparison $x < y$ and $z > 0$.\n\n"
            "\\begin{align}\n"
            "  a &= b + c \\tag{9.1} \\\\\n"
            "  d &= e + f \\nonumber\n"
            "\\end{align}\n\n"
            "$$\\begin{bmatrix} 1 & 0 \\\\ 0 & 1 \\end{bmatrix}$$\n"
        )
        with tempfile.TemporaryDirectory() as td:
            # Pro-feature routing (header_text + comments) automatically exercises _export_via_pure_docx
            pro_path = os.path.join(td, "pro_fallback.docx")
            DocxEngine.export_docx(
                md,
                pro_path,
                title="Pro Math",
                author="Tester",
                header_text="{TITLE}",
                comments=[{"author": "Rev", "text": "Verify equation 9.1", "anchor": "comparison"}],
            )
            pro_root = _validate_and_parse_docx(pro_path)
            self.assertEqual(len(pro_root.findall(".//m:oMathPara", NS)), 2)
            self.assertEqual(len(pro_root.findall(".//m:oMath", NS)), 6)  # 4 inline + 2 display
            self.assertEqual(len(pro_root.findall(".//m:eqArr", NS)), 1)
            self.assertEqual(len(pro_root.findall(".//m:aln", NS)), 2)
            self.assertEqual(len(pro_root.findall(".//m:m", NS)), 1)
            self.assertEqual(_extract_eq_table_right_labels(pro_root), [["(9.1)", ""]])

            # Cross-exporter round-trip: pure_stdlib -> import_docx -> python_docx -> _import_via_xml
            if DocxEngine.is_available():
                imp_py = DocxEngine.import_docx(pro_path, preserve_redlines=False)
                py_path = os.path.join(td, "cross_pydocx.docx")
                DocxEngine._export_via_docx(imp_py, py_path, title="Pro Math", author="Tester", bibliography=None)
                py_root = _validate_and_parse_docx(py_path)
                self.assertEqual(_omml_topology(py_root), _omml_topology(pro_root))
                self.assertEqual(_extract_eq_table_right_labels(py_root), [["(9.1)", ""]])

                imp_xml = DocxEngine._import_via_xml(py_path, preserve_redlines=False)
                self.assertIn("$E = mc^2$", imp_xml)
                self.assertIn(r"$\frac{a}{b}$", imp_xml)
                self.assertIn(r"\tag{9.1}", imp_xml)
                self.assertIn(r"\begin{bmatrix} 1 & 0 \\ 0 & 1 \end{bmatrix}", imp_xml)

    def test_converter_helpers_direct_api_contracts(self):
        # Direct unit check of build_display_equation_omml_plan + omml_eqarr_rows_to_latex + latex_inline_to_omml
        om = latex_inline_to_omml(r"\(\alpha_i + \beta^2\)")
        self.assertIsNotNone(om)
        self.assertEqual(omml_to_latex(om), r"\alpha_i + \beta^2")

        ctr = [0]
        plan = build_display_equation_omml_plan(
            r"\begin{align} x &= 1 \tag{4.1} \\ y &= 2 \nonumber \\ z &= 3 \end{align}",
            eq_counter=ctr,
        )
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["line_labels"], ["(4.1)", "", "(1)"])
        self.assertTrue(plan[0]["has_numbers"])
        self.assertEqual(ctr, [1])
        rows = omml_eqarr_rows_to_latex(plan[0]["omml_para"])
        self.assertEqual(rows, ["x &= 1", "y &= 2", "z &= 3"])

        # Single-line flalign retains <m:eqArr> + <m:aln/> without trailing empty column leak
        fl_paras = latex_equation_to_omml_paras(r"\begin{flalign} x &= y + 1 & \end{flalign}")
        self.assertEqual(len(fl_paras), 1)
        self.assertEqual(len(fl_paras[0].findall(f".//{{{OMML_NS}}}aln")), 1)
        self.assertEqual(omml_to_latex(fl_paras[0]), r"\begin{aligned} x &= y + 1 \end{aligned}")

        # Split multiline display mode prevents nested <m:eqArr> when \begin{cases} sits inside gathered/aligned
        nested_cases_tex = (
            r"\begin{equation}\begin{gathered}"
            r"\Phi_{\text{raw}} = \begin{cases} a & x = 1 \\ b & x \ge 2 \end{cases} \\"
            r"\text{guard } N \ge 1"
            r"\end{gathered}\end{equation}"
        )
        split_paras = latex_equation_to_omml_paras(nested_cases_tex, split_multiline_paras=True)
        self.assertEqual(len(split_paras), 2)
        for p in split_paras:
            for ea in p.findall(f".//{{{OMML_NS}}}eqArr"):
                self.assertEqual(len(ea.findall(f".//{{{OMML_NS}}}eqArr")), 0, "Nested <m:eqArr> must never occur")

        # Subequations emit zero stray <m:aln/> outside <m:eqArr>
        from multiwriter.docx_engine.omml_converter import latex_subequations_to_omml_rows
        sub_rows = latex_subequations_to_omml_rows(
            r"\begin{subequations}\begin{align} a &= 1 \\ b &= 2 \end{align}\end{subequations}",
            base_num="3.5",
        )
        self.assertEqual(len(sub_rows), 2)
        for omp, snum, _ in sub_rows:
            self.assertIn(snum, ("3.5a", "3.5b"))
            self.assertEqual(len(omp.findall(f".//{{{OMML_NS}}}aln")), 0)

        # Structural inline math (\sum + \frac) promotes to native <m:oMath>; simple sub/sup stays plain text
        from multiwriter.parser.latex_ast import parse_latex_to_runs
        runs = parse_latex_to_runs(r"Metric $F_2$ and gap $\sum_{b=1}^{10} \frac{n_b}{N}$ with $\overline{\text{LR}}$.")
        omml_runs = [r for r in runs if r.get("omml_latex")]
        self.assertEqual(len(omml_runs), 1)
        self.assertIn(r"\sum", omml_runs[0]["omml_latex"])

    def test_owned_files_ast_license_and_popia_hygiene(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        owned = (
            "multiwriter/docx_engine/omml_converter.py",
            "multi_writer/export/docx_export.py",
            "tests/test_omml_multiline_roundtrip.py",
        )
        forbidden_tokens = ("EG" + "AF", "EG" + "AN", "D3" + "S")
        for rel in owned:
            fp = os.path.join(repo_root, rel)
            with open(fp, "r", encoding="utf-8") as fh:
                src = fh.read()
            tree = ast.parse(src, filename=fp)
            if rel != "tests/test_omml_multiline_roundtrip.py":
                for tok in forbidden_tokens:
                    self.assertNotIn(tok, src, f"Forbidden PHI token {tok} found in {rel}")
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    is_silent_pass = len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
                    self.assertFalse(is_silent_pass, f"Silent except:pass in {rel}:{node.lineno}")
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    mod_name = getattr(node, "module", "") or ""
                    names = [a.name for a in node.names]
                    self.assertFalse(
                        "PyQt" in mod_name or any("PyQt" in nm for nm in names),
                        f"Forbidden PyQt import in {rel}:{node.lineno}",
                    )
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(
                        node.func.id,
                        ("eval", "exec"),
                        f"Forbidden {node.func.id}() call in {rel}:{node.lineno}",
                    )


if __name__ == "__main__":
    unittest.main()
