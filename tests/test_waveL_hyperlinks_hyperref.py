"""
Multi-Writer — Wave L Verification Suite: Hyperlinks, URLs, Bookmarks & \\hyperref Hardening
============================================================================================
Module:       tests.test_waveL_hyperlinks_hyperref
Layer:        Verification / Unit & Integration Tests
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: unittest (stdlib), zipfile, xml.etree.ElementTree, ast, python-docx
"""

from __future__ import annotations

import ast
import os
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.compiler import compile_overleaf_docx
from multiwriter.parser.latex_ast import parse_latex_to_runs, sanitize_bookmark_name
from multi_writer.editors.live_preview import PreviewRenderer
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.odt_export import (
    OFFICE_NS,
    TEXT_NS,
    XLINK_NS,
    OdtExporter,
)


W_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_URI = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL_URI = "http://schemas.openxmlformats.org/package/2006/relationships"
HYPERLINK_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"

W = f"{{{W_URI}}}"
R = f"{{{R_URI}}}"
NS = {"w": W_URI, "r": R_URI}


def _read_docx_parts(docx_path: str):
    with zipfile.ZipFile(docx_path, "r") as zf:
        doc_xml = ET.fromstring(zf.read("word/document.xml"))
        rels_xml = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
    rels_map = {}
    for rel in rels_xml:
        if rel.tag.endswith("Relationship"):
            rels_map[rel.get("Id")] = {
                "Type": rel.get("Type") or "",
                "Target": rel.get("Target") or "",
                "TargetMode": rel.get("TargetMode") or "",
            }
    return doc_xml, rels_map


def _elem_text(el: ET.Element) -> str:
    return "".join(t.text or "" for t in el.iter(f"{W}t"))


class TestLatexHyperrefHrefUrlAndDocxCompilation(unittest.TestCase):
    """Verify LaTeX \\hyperref[label]{custom text}, \\href, \\url, \\autoref, and \\cref."""

    def test_parse_latex_hyperref_with_nested_formatting_and_whitespace(self):
        tex = (
            r"Jump to \hyperref [sec:methods] "
            r"{\textbf{Methods} and \textit{notes} (\texttt{step\_1})} now."
        )
        runs = parse_latex_to_runs(tex)
        expected_anchor = sanitize_bookmark_name("sec:methods")

        anchored_runs = [r for r in runs if r.get("anchor") == expected_anchor]
        self.assertGreaterEqual(len(anchored_runs), 4)
        self.assertEqual("".join(r["text"] for r in anchored_runs), "Methods and notes (step_1)")

        self.assertTrue(any(r["text"] == "Methods" and r.get("bold") for r in anchored_runs))
        self.assertTrue(any(r["text"] == "notes" and r.get("italic") for r in anchored_runs))
        self.assertTrue(any(r["text"] == "step_1" and r.get("mono") for r in anchored_runs))

        # Surrounding prose must NOT inherit the anchor
        non_anchored = "".join(r["text"] for r in runs if not r.get("anchor"))
        self.assertIn("Jump to", non_anchored)
        self.assertIn("now.", non_anchored)

    def test_parse_latex_href_and_url_unescaping_and_xss_blocking(self):
        tex = (
            r"Safe \href{https://example.org/\~alice/a\_b\%20c\&d=1\#top}{Alice \textbf{Docs}} "
            r"and \url{https://example.org/\~bob/file\_2.pdf?x=1\&y=2\%20\#sec} "
            r"and \href{mailto:team@example.org}{Email} "
            r"and \href{ftp://files.example.org/pub\_1.tar.gz}{FTP} "
            r"but \href{javascript:alert(1)}{EvilJS} "
            r"and \href{data:text/html,<script>alert(1)</script>}{EvilData} "
            r"and \href{vbscript:msgbox(1)}{EvilVBS} "
            r"and \url{javascript:alert(2)}."
        )
        runs = parse_latex_to_runs(tex)
        full_text = "".join(r["text"] for r in runs)

        # Safe URLs unescaped cleanly
        urls = {r.get("url") for r in runs if r.get("url")}
        self.assertIn("https://example.org/~alice/a_b%20c&d=1#top", urls)
        self.assertIn("https://example.org/~bob/file_2.pdf?x=1&y=2%20#sec", urls)
        self.assertIn("mailto:team@example.org", urls)
        self.assertIn("ftp://files.example.org/pub_1.tar.gz", urls)

        # \url emits mono run with exact unescaped display text
        self.assertTrue(
            any(
                r.get("mono")
                and r["text"] == "https://example.org/~bob/file_2.pdf?x=1&y=2%20#sec"
                and r.get("url") == "https://example.org/~bob/file_2.pdf?x=1&y=2%20#sec"
                for r in runs
            )
        )

        # Unsafe schemes NEVER receive a clickable url attribute, while safe display labels survive
        for u in urls:
            self.assertFalse(u.lower().startswith(("javascript:", "data:", "vbscript:")))
        self.assertIn("EvilJS", full_text)
        self.assertIn("EvilData", full_text)
        self.assertIn("EvilVBS", full_text)
        for bad_lbl in ("EvilJS", "EvilData", "EvilVBS", "javascript:alert(2)"):
            self.assertFalse(
                any(bad_lbl in r["text"] and r.get("url") for r in runs),
                f"Unsafe link {bad_lbl!r} must not carry a URL",
            )

    def test_latex_to_docx_hyperref_href_url_autoref_cref_full_compilation(self):
        tex_src = r"""
\documentclass{article}
\usepackage{hyperref}
\title{Hyperlinks Hardening Paper}
\begin{document}

\section{Methods}\label{sec:methods}
See \hyperref[sec:results]{\textbf{Results} and \textit{metrics} (\texttt{run\_1})},
\autoref{sec:methods}, \cref{sec:methods,sec:results},
\href{https://example.org/docs/a\_b?x=1\&y=2\#sec\~1}{External \textbf{Guide}},
and \url{https://example.org/repo\_v2/archive\%201.zip}.
Blocked: \href{javascript:alert(1)}{PlainJS} and \href{data:text/html,hi}{PlainData}
and \href{vbscript:msgbox(1)}{PlainVBS}.

\section{Results}\label{sec:results}
Return to \hyperref[sec:methods]{\textbf{Methods}}.

\end{document}
"""
        with tempfile.TemporaryDirectory(prefix="mw_waveL_tex_") as tmp:
            tex_path = os.path.join(tmp, "paper.tex")
            out_docx = os.path.join(tmp, "paper.docx")
            with open(tex_path, "w", encoding="utf-8") as fh:
                fh.write(tex_src)

            res = compile_overleaf_docx(tex_path, out_docx)
            self.assertTrue(res["passed"], f"Compilation failed: {res}")

            compliance = audit_openxml_compliance(out_docx)
            self.assertTrue(compliance["passed"], f"OpenXML audit failed: {compliance}")

            doc_xml, rels_map = _read_docx_parts(out_docx)

            # 1. Bookmarks emitted on labeled sections
            bm_names = {el.get(f"{W}name") for el in doc_xml.findall(".//w:bookmarkStart", NS)}
            self.assertIn(sanitize_bookmark_name("sec:methods"), bm_names)
            self.assertIn(sanitize_bookmark_name("sec:results"), bm_names)

            # 2. Internal clickable <w:hyperlink w:anchor="..."> for \hyperref, \autoref, \cref
            anchor_links = [
                el for el in doc_xml.findall(".//w:hyperlink", NS) if el.get(f"{W}anchor")
            ]
            anchors_found = {el.get(f"{W}anchor") for el in anchor_links}
            self.assertIn(sanitize_bookmark_name("sec:methods"), anchors_found)
            self.assertIn(sanitize_bookmark_name("sec:results"), anchors_found)

            # Verify \hyperref[sec:results]{\textbf{Results} ...} preserves bold/italic/mono inside <w:hyperlink>
            results_links = [
                el for el in anchor_links if el.get(f"{W}anchor") == sanitize_bookmark_name("sec:results")
            ]
            results_link_texts = [_elem_text(el) for el in results_links]
            self.assertTrue(any("Results" in t for t in results_link_texts))
            self.assertTrue(any("metrics" in t for t in results_link_texts))
            self.assertTrue(any("run_1" in t for t in results_link_texts))

            methods_links = [
                el for el in anchor_links if el.get(f"{W}anchor") == sanitize_bookmark_name("sec:methods")
            ]
            bold_methods = [
                el
                for el in methods_links
                if "Methods" in _elem_text(el) and el.find(".//w:rPr/w:b", NS) is not None
            ]
            self.assertGreaterEqual(len(bold_methods), 1)

            # 3. External clickable <w:hyperlink r:id="..."> with TargetMode="External"
            ext_links = [
                el for el in doc_xml.findall(".//w:hyperlink", NS) if el.get(f"{R}id")
            ]
            ext_targets = set()
            for el in ext_links:
                rid = el.get(f"{R}id")
                self.assertIn(rid, rels_map)
                rel = rels_map[rid]
                self.assertEqual(rel["Type"], HYPERLINK_TYPE)
                self.assertEqual(rel["TargetMode"], "External")
                ext_targets.add(rel["Target"])

            self.assertIn("https://example.org/docs/a_b?x=1&y=2#sec~1", ext_targets)
            self.assertIn("https://example.org/repo_v2/archive%201.zip", ext_targets)

            # 4. Unsafe schemes blocked cleanly and zero leaked \hyperref macros
            for tgt in ext_targets:
                self.assertFalse(tgt.lower().startswith(("javascript:", "data:", "vbscript:")))
            full_doc_text = _elem_text(doc_xml)
            self.assertNotIn(r"\hyperref", full_doc_text)
            self.assertIn("PlainJS", full_doc_text)
            self.assertIn("PlainData", full_doc_text)
            self.assertIn("PlainVBS", full_doc_text)


class TestMarkdownDocxHyperlinksBookmarksAndRoundTrip(unittest.TestCase):
    """Verify Markdown <-> DOCX clickable links, bookmarks, autolinks, XSS blocking & round-trip in BOTH engines."""

    SAMPLE_MD = (
        "# Main Overview {#main-overview}\n\n"
        "## Methods {#sec-methods}\n\n"
        "Read [Project Docs](https://example.org/docs?a=1&b=2), "
        "[**Bold** Guide](https://example.org/bold), "
        "[Wiki CNV](https://en.wikipedia.org/wiki/Copy_number_variation_(genetics)), "
        "[Contact Team](mailto:team@example.org), and "
        "[FTP Archive](ftp://files.example.org/pub/data.tar.gz).\n\n"
        "Internal jumps: [Jump to Methods](#sec-methods) and [See Results](#data-analysis-results).\n\n"
        "Autolinks: <https://angle.example.org/api> and <mailto:alice@example.org>. "
        "Bare URLs: https://bare.example.org/paper. (Also http://plain.example.org/ref).\n\n"
        "Code span must stay literal: `https://code-only.example.org`.\n\n"
        "Blocked XSS: [SafeJS](javascript:alert(1)), "
        "[SafeData](data:text/html,<script>alert(1)</script>), "
        "[SafeVBS](vbscript:msgbox(1)), "
        "[SafeEntity](&#x6A;avascript:alert(1)).\n\n"
        "| Resource | Link |\n"
        "| --- | --- |\n"
        "| Spec | [TableSpec](https://table.example.org/spec) |\n\n"
        "### Data Analysis & Results\n\n"
        "Return to [Main Overview](#main-overview).\n"
    )

    def _assert_docx_hyperlink_contract(self, docx_path: str, label: str) -> None:
        doc_xml, rels_map = _read_docx_parts(docx_path)

        # 1. Heading bookmarks emitted and explicit {#...} stripped from displayed text
        bm_starts = doc_xml.findall(".//w:bookmarkStart", NS)
        bm_ends = doc_xml.findall(".//w:bookmarkEnd", NS)
        bm_names = {el.get(f"{W}name") for el in bm_starts}
        bm_start_ids = {el.get(f"{W}id") for el in bm_starts}
        bm_end_ids = {el.get(f"{W}id") for el in bm_ends}
        self.assertEqual(bm_start_ids, bm_end_ids, f"[{label}] bookmarkStart/End IDs mismatch")
        self.assertIn("main_overview", bm_names, f"[{label}] Missing explicit main_overview bookmark")
        self.assertIn("sec_methods", bm_names, f"[{label}] Missing explicit sec_methods bookmark")
        self.assertIn("data_analysis_results", bm_names, f"[{label}] Missing auto-slug bookmark")

        full_text = _elem_text(doc_xml)
        self.assertNotIn("{#main-overview}", full_text, f"[{label}] Explicit anchor leaked into visible text")
        self.assertNotIn("{#sec-methods}", full_text, f"[{label}] Explicit anchor leaked into visible text")

        # Confirm <w:bookmarkStart> never precedes <w:pPr> inside any <w:p>
        for p in doc_xml.findall(".//w:p", NS):
            children = list(p)
            ppr_idx = next((idx for idx, ch in enumerate(children) if ch.tag == f"{W}pPr"), -1)
            for idx, ch in enumerate(children):
                if ch.tag == f"{W}bookmarkStart" and ppr_idx != -1:
                    self.assertGreater(idx, ppr_idx, f"[{label}] bookmarkStart placed before pPr")

        # 2. External hyperlinks wired to word/_rels/document.xml.rels with TargetMode="External" & #1D4ED8 underline
        all_hyperlinks = doc_xml.findall(".//w:hyperlink", NS)
        ext_links = [hl for hl in all_hyperlinks if hl.get(f"{R}id")]
        int_links = [hl for hl in all_hyperlinks if hl.get(f"{W}anchor")]

        ext_targets = {}
        for hl in ext_links:
            self.assertEqual(hl.get(f"{W}history"), "1", f"[{label}] Missing w:history='1'")
            rid = hl.get(f"{R}id")
            self.assertIn(rid, rels_map, f"[{label}] Dangling hyperlink rId {rid}")
            rel = rels_map[rid]
            self.assertEqual(rel["Type"], HYPERLINK_TYPE)
            self.assertEqual(rel["TargetMode"], "External")
            ext_targets[rel["Target"]] = _elem_text(hl)
            # Check blue #1D4ED8 + single underline styling
            col_el = hl.find(".//w:rPr/w:color", NS)
            u_el = hl.find(".//w:rPr/w:u", NS)
            self.assertIsNotNone(col_el, f"[{label}] Missing color on hyperlink run")
            self.assertEqual((col_el.get(f"{W}val") or "").upper(), "1D4ED8")
            self.assertIsNotNone(u_el, f"[{label}] Missing underline on hyperlink run")
            self.assertEqual(u_el.get(f"{W}val"), "single")

        for expected_url in (
            "https://example.org/docs?a=1&b=2",
            "https://example.org/bold",
            "https://en.wikipedia.org/wiki/Copy_number_variation_(genetics)",
            "mailto:team@example.org",
            "ftp://files.example.org/pub/data.tar.gz",
            "https://angle.example.org/api",
            "mailto:alice@example.org",
            "https://bare.example.org/paper",
            "http://plain.example.org/ref",
            "https://table.example.org/spec",
        ):
            self.assertIn(expected_url, ext_targets, f"[{label}] Missing external hyperlink {expected_url}")

        # Bare URL trailing punctuation must NOT be part of the linked URL
        self.assertNotIn("https://bare.example.org/paper.", ext_targets)
        self.assertNotIn("http://plain.example.org/ref).", ext_targets)

        # Inline code span URL must NOT become a hyperlink
        self.assertNotIn("https://code-only.example.org", ext_targets)
        self.assertIn("https://code-only.example.org", full_text)

        # 3. Internal bookmark hyperlinks match heading bookmarks
        int_anchors = {hl.get(f"{W}anchor") for hl in int_links}
        self.assertIn("sec_methods", int_anchors)
        self.assertIn("data_analysis_results", int_anchors)
        self.assertIn("main_overview", int_anchors)
        for hl in int_links:
            self.assertEqual(hl.get(f"{W}history"), "1")

        # 4. Unsafe XSS schemes blocked completely (0 hyperlinks, 0 rels, plain text preserved)
        for rel in rels_map.values():
            low_t = rel["Target"].lower()
            self.assertFalse(low_t.startswith(("javascript:", "data:", "vbscript:")))
        for hl in all_hyperlinks:
            hl_txt = _elem_text(hl)
            for blocked_lbl in ("SafeJS", "SafeData", "SafeVBS", "SafeEntity"):
                self.assertNotIn(blocked_lbl, hl_txt, f"[{label}] Unsafe link {blocked_lbl} emitted hyperlink XML")
        for blocked_lbl in ("SafeJS", "SafeData", "SafeVBS", "SafeEntity"):
            self.assertIn(blocked_lbl, full_text)

    def _assert_roundtrip_markdown(self, md_out: str, label: str) -> None:
        self.assertIn("[Project Docs](https://example.org/docs?a=1&b=2)", md_out, f"[{label}]")
        self.assertIn("[**Bold** Guide](https://example.org/bold)", md_out, f"[{label}]")
        self.assertIn(
            "[Wiki CNV](https://en.wikipedia.org/wiki/Copy_number_variation_(genetics))",
            md_out,
            f"[{label}]",
        )
        self.assertIn("[Contact Team](mailto:team@example.org)", md_out, f"[{label}]")
        self.assertIn("[FTP Archive](ftp://files.example.org/pub/data.tar.gz)", md_out, f"[{label}]")
        self.assertIn("[Jump to Methods](#sec_methods)", md_out, f"[{label}]")
        self.assertIn("[See Results](#data_analysis_results)", md_out, f"[{label}]")
        self.assertIn("[https://angle.example.org/api](https://angle.example.org/api)", md_out, f"[{label}]")
        self.assertIn("[alice@example.org](mailto:alice@example.org)", md_out, f"[{label}]")
        self.assertIn("[https://bare.example.org/paper](https://bare.example.org/paper)", md_out, f"[{label}]")
        self.assertIn("[TableSpec](https://table.example.org/spec)", md_out, f"[{label}]")
        self.assertNotIn("javascript:", md_out.lower(), f"[{label}]")
        self.assertNotIn("vbscript:", md_out.lower(), f"[{label}]")
        self.assertNotIn("data:text/html", md_out.lower(), f"[{label}]")

    def test_markdown_docx_both_python_docx_and_pure_xml_and_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveL_docx_") as tmp:
            pydocx_path = os.path.join(tmp, "via_python_docx.docx")
            pure_path = os.path.join(tmp, "via_pure_xml.docx")

            # Path 1: python-docx export path
            DocxEngine.export_docx(self.SAMPLE_MD, pydocx_path, title="Link Test", author="Author")
            self._assert_docx_hyperlink_contract(pydocx_path, "python-docx")

            # Path 2: pure-Python OOXML fallback path
            DocxEngine._export_via_pure_docx(self.SAMPLE_MD, pure_path, "Link Test", "Author", None)
            self._assert_docx_hyperlink_contract(pure_path, "pure-xml")

            # Round-trip recovery via BOTH import_docx() and _import_via_xml() on BOTH files
            for fpath, tag in ((pydocx_path, "python-docx"), (pure_path, "pure-xml")):
                md_py = DocxEngine.import_docx(fpath)
                self._assert_roundtrip_markdown(md_py, f"import_docx({tag})")

                md_xml = DocxEngine._import_via_xml(fpath)
                self._assert_roundtrip_markdown(md_xml, f"_import_via_xml({tag})")

    def test_docx_import_blocks_hostile_unsafe_hyperlink_schemes(self):
        """A hostile external .docx with javascript:/data:/vbscript: rels MUST NOT emit unsafe Markdown links."""
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            "<w:body>"
            '<w:p><w:hyperlink r:id="rIdSafe"><w:r><w:t>Good</w:t></w:r></w:hyperlink>'
            '<w:r><w:t xml:space="preserve"> </w:t></w:r>'
            '<w:hyperlink r:id="rIdJS"><w:r><w:t>EvilJS</w:t></w:r></w:hyperlink>'
            '<w:r><w:t xml:space="preserve"> </w:t></w:r>'
            '<w:hyperlink r:id="rIdData"><w:r><w:t>EvilData</w:t></w:r></w:hyperlink>'
            '<w:r><w:t xml:space="preserve"> </w:t></w:r>'
            '<w:hyperlink r:id="rIdVBS"><w:r><w:t>EvilVBS</w:t></w:r></w:hyperlink>'
            "</w:p>"
            "</w:body></w:document>"
        )
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rIdSafe" Type="{HYPERLINK_TYPE}" Target="https://safe.example.org" TargetMode="External"/>'
            f'<Relationship Id="rIdJS" Type="{HYPERLINK_TYPE}" Target="javascript:alert(1)" TargetMode="External"/>'
            f'<Relationship Id="rIdData" Type="{HYPERLINK_TYPE}" Target="data:text/html,&lt;script&gt;alert(1)&lt;/script&gt;" TargetMode="External"/>'
            f'<Relationship Id="rIdVBS" Type="{HYPERLINK_TYPE}" Target="vbscript:msgbox(1)" TargetMode="External"/>'
            "</Relationships>"
        )
        ct_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>"
        )
        root_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>"
        )
        with tempfile.TemporaryDirectory(prefix="mw_waveL_hostile_") as tmp:
            hostile_path = os.path.join(tmp, "hostile.docx")
            with zipfile.ZipFile(hostile_path, "w") as zf:
                zf.writestr("[Content_Types].xml", ct_xml)
                zf.writestr("_rels/.rels", root_rels)
                zf.writestr("word/_rels/document.xml.rels", rels_xml)
                zf.writestr("word/document.xml", doc_xml)

            for fn_name, importer in (
                ("import_docx", DocxEngine.import_docx),
                ("_import_via_xml", DocxEngine._import_via_xml),
            ):
                md_out = importer(hostile_path)
                self.assertIn("[Good](https://safe.example.org)", md_out, fn_name)
                self.assertIn("EvilJS", md_out, fn_name)
                self.assertIn("EvilData", md_out, fn_name)
                self.assertIn("EvilVBS", md_out, fn_name)
                self.assertNotIn("javascript:", md_out.lower(), fn_name)
                self.assertNotIn("data:text/html", md_out.lower(), fn_name)
                self.assertNotIn("vbscript:", md_out.lower(), fn_name)


class TestOdtHyperlinksBookmarksAndXssBlocking(unittest.TestCase):
    """Verify ODF 1.2 <text:a xlink:type='simple' xlink:href='...'>, <text:bookmark>, XSS blocking & round-trip."""

    def test_odt_hyperlinks_bookmarks_autolinks_xss_and_roundtrip(self):
        md = (
            "# Introduction {#sec-intro}\n\n"
            "Visit [Project Portal](https://example.org/portal?x=1&y=2), "
            "[Email](mailto:info@example.org), and [FTP](ftp://files.example.org/pub/a.zip).\n\n"
            "Jump to [Introduction](#sec-intro) or [Methods & Setup](#methods-setup).\n\n"
            "Autolinks: <https://angle.example.org/docs>, <mailto:bob@example.org>, "
            "and bare https://bare.example.org/item.\n\n"
            "Literal code: `https://code.example.org`.\n\n"
            "XSS attempts: [BadJS](javascript:alert(1)), "
            "[BadData](data:text/html,<script>alert(1)</script>), "
            "[BadVBS](vbscript:msgbox(1)).\n\n"
            "## Methods & Setup\n\n"
            "Body text.\n"
        )
        with tempfile.TemporaryDirectory(prefix="mw_waveL_odt_") as tmp:
            odt_path = os.path.join(tmp, "links.odt")
            OdtExporter.export_odt(md, odt_path, title="Introduction", author="Author")

            with zipfile.ZipFile(odt_path, "r") as zf:
                raw_content = zf.read("content.xml").decode("utf-8")
            # Must declare xlink namespace on <office:document-content> and parse as valid XML
            self.assertIn(f'xmlns:xlink="{XLINK_NS}"', raw_content)
            root = ET.fromstring(raw_content.encode("utf-8"))
            self.assertEqual(root.tag, f"{{{OFFICE_NS}}}document-content")

            # Headings have <text:bookmark text:name="..."/> and stripped {#sec-intro}
            bookmarks = [
                el.get(f"{{{TEXT_NS}}}name")
                for el in root.findall(f".//{{{TEXT_NS}}}bookmark")
            ]
            self.assertIn("sec-intro", bookmarks)
            self.assertIn("methods-setup", bookmarks)
            full_text = "".join(root.itertext())
            self.assertNotIn("{#sec-intro}", full_text)

            # All <text:a> elements carry xlink:type="simple" and safe xlink:href
            anchors = root.findall(f".//{{{TEXT_NS}}}a")
            href_map = {}
            for a_el in anchors:
                self.assertEqual(a_el.get(f"{{{XLINK_NS}}}type"), "simple")
                href = a_el.get(f"{{{XLINK_NS}}}href") or ""
                href_map[href] = "".join(a_el.itertext())

            self.assertEqual(href_map.get("https://example.org/portal?x=1&y=2"), "Project Portal")
            self.assertEqual(href_map.get("mailto:info@example.org"), "Email")
            self.assertEqual(href_map.get("ftp://files.example.org/pub/a.zip"), "FTP")
            self.assertEqual(href_map.get("#sec-intro"), "Introduction")
            self.assertEqual(href_map.get("#methods-setup"), "Methods & Setup")
            self.assertEqual(href_map.get("https://angle.example.org/docs"), "https://angle.example.org/docs")
            self.assertEqual(href_map.get("mailto:bob@example.org"), "bob@example.org")
            self.assertEqual(href_map.get("https://bare.example.org/item"), "https://bare.example.org/item")

            # Code span URL NOT linked; trailing period NOT part of bare URL
            self.assertNotIn("https://code.example.org", href_map)
            self.assertNotIn("https://bare.example.org/item.", href_map)
            self.assertIn("https://code.example.org", full_text)

            # XSS schemes completely absent from <text:a>, safe text preserved
            for href in href_map:
                self.assertFalse(href.lower().startswith(("javascript:", "data:", "vbscript:")))
            self.assertIn("BadJS", full_text)
            self.assertIn("BadData", full_text)
            self.assertIn("BadVBS", full_text)

            # ODT -> Markdown round-trip recovers safe links and clean heading text
            rt_md = OdtExporter.import_odt(odt_path)
            self.assertIn("# Introduction", rt_md)
            self.assertIn("## Methods & Setup", rt_md)
            self.assertIn("[Project Portal](https://example.org/portal?x=1&y=2)", rt_md)
            self.assertIn("[Introduction](#sec-intro)", rt_md)
            self.assertNotIn("javascript:", rt_md.lower())


class TestLivePreviewSafeLinksAutolinksHeadingsAndXss(unittest.TestCase):
    """Verify Live Preview safe links, autolinks, heading id anchors, code protection & XSS stripping."""

    def test_live_preview_safe_links_autolinks_headings_and_xss_blocking(self):
        md = (
            "# Overview {#top-overview}\n\n"
            "## Methods & Metrics\n\n"
            "Links: [HTTPS](https://example.org/a?x=1&y=2), "
            "[HTTP](http://example.org/plain), "
            "[Mail](mailto:dev@example.org), "
            "[FTP](ftp://files.example.org/archive.tar.gz), "
            "[Jump](#top-overview), "
            "[Relative](docs/guide.html).\n\n"
            "Autolinks: <https://angle.example.org/v1?p=1&q=2> and <mailto:alice@example.org> "
            "and <ftp://ftp.example.org/data>.\n\n"
            "Bare URLs: Visit https://bare.example.org/page. (See http://plain.example.org/ref).\n\n"
            "Already linked URL text: [https://already.example.org](https://already.example.org).\n\n"
            "Inline code: `https://inline-code.example.org` and `<mailto:code@example.org>`.\n\n"
            "```python\n"
            "ENDPOINT = 'https://fenced-code.example.org/api'\n"
            "```\n\n"
            "XSS Links: [BadJS](javascript:alert(1)), "
            "[BadData](data:text/html,<script>alert(1)</script>), "
            "[BadVBS](vbscript:msgbox(1)), "
            "[BadEntity](&#x6A;avascript:alert(1)), "
            "[BadTab](java\tscript:alert(1)).\n\n"
            "## Duplicate Heading\n\n"
            "## Duplicate Heading\n"
        )
        rendered = PreviewRenderer.render(md, title="Preview Security Test")

        # 1. Heading id anchors (explicit {#id} stripped from text, plus auto-slug and deduplication)
        self.assertIn('<h1 id="top-overview">Overview</h1>', rendered)
        self.assertNotIn("{#top-overview}", rendered)
        self.assertIn('<h2 id="methods-metrics">Methods &amp; Metrics</h2>', rendered)
        self.assertIn('<h2 id="duplicate-heading">Duplicate Heading</h2>', rendered)
        self.assertIn('<h2 id="duplicate-heading-2">Duplicate Heading</h2>', rendered)

        # 2. Safe external links carry target="_blank" rel="noopener noreferrer"
        self.assertIn(
            '<a href="https://example.org/a?x=1&amp;y=2" target="_blank" rel="noopener noreferrer">HTTPS</a>',
            rendered,
        )
        self.assertIn(
            '<a href="http://example.org/plain" target="_blank" rel="noopener noreferrer">HTTP</a>',
            rendered,
        )
        self.assertIn(
            '<a href="mailto:dev@example.org" target="_blank" rel="noopener noreferrer">Mail</a>',
            rendered,
        )
        self.assertIn(
            '<a href="ftp://files.example.org/archive.tar.gz" target="_blank" rel="noopener noreferrer">FTP</a>',
            rendered,
        )

        # Internal #anchor and relative path rendered as safe links without _blank
        self.assertIn('<a href="#top-overview">Jump</a>', rendered)
        self.assertIn('<a href="docs/guide.html">Relative</a>', rendered)

        # 3. Angle-bracket & bare autolinks (with trailing punctuation outside </a>)
        self.assertIn(
            '<a href="https://angle.example.org/v1?p=1&amp;q=2" target="_blank" rel="noopener noreferrer">https://angle.example.org/v1?p=1&amp;q=2</a>',
            rendered,
        )
        self.assertIn(
            '<a href="mailto:alice@example.org" target="_blank" rel="noopener noreferrer">alice@example.org</a>',
            rendered,
        )
        self.assertIn(
            '<a href="ftp://ftp.example.org/data" target="_blank" rel="noopener noreferrer">ftp://ftp.example.org/data</a>',
            rendered,
        )
        self.assertIn(
            '<a href="https://bare.example.org/page" target="_blank" rel="noopener noreferrer">https://bare.example.org/page</a>.',
            rendered,
        )
        self.assertIn(
            '(See <a href="http://plain.example.org/ref" target="_blank" rel="noopener noreferrer">http://plain.example.org/ref</a>).',
            rendered,
        )

        # 4. Inline code, fenced code, and already-linked URLs NOT corrupted or double-linked
        self.assertIn("<code>https://inline-code.example.org</code>", rendered)
        self.assertNotIn('href="https://inline-code.example.org"', rendered)
        self.assertNotIn('href="https://fenced-code.example.org/api"', rendered)
        self.assertIn("https://fenced-code.example.org/api", rendered)
        self.assertEqual(rendered.count('href="https://already.example.org"'), 1)

        # 5. All javascript:/data:/vbscript: Markdown XSS vectors completely stripped to plain safe text
        low_html = rendered.lower()
        self.assertNotIn("javascript:", low_html)
        self.assertNotIn("vbscript:", low_html)
        self.assertNotIn("data:text/html", low_html)
        for safe_lbl in ("BadJS", "BadData", "BadVBS", "BadEntity", "BadTab"):
            self.assertIn(safe_lbl, rendered)
            self.assertIsNone(
                re.search(rf"<a\b[^>]*>\s*{re.escape(safe_lbl)}\s*</a>", rendered, re.IGNORECASE),
                f"Unsafe link {safe_lbl!r} must NOT be wrapped in <a>",
            )

        # 6. Raw HTML <a href="javascript:..."> sanitized & unwrapped safely (covers python-markdown path too)
        from multi_writer.core.security import HTMLSanitizer

        raw_html = (
            '<p><a href="javascript:alert(9)">RawAnchorXSS</a> '
            '<a href="https://safe.example.org">SafeExt</a> '
            'and bare https://post.example.org/doc.</p>'
            '<h2>Custom {#my-custom-id}</h2>'
        )
        post = PreviewRenderer._postprocess_links_and_headings(HTMLSanitizer.sanitize(raw_html))
        self.assertNotIn("javascript:", post.lower())
        self.assertIn("RawAnchorXSS", post)
        self.assertIsNone(re.search(r"<a\b[^>]*>RawAnchorXSS</a>", post, re.IGNORECASE))
        self.assertIn('<a href="https://safe.example.org" target="_blank" rel="noopener noreferrer">SafeExt</a>', post)
        self.assertIn('<a href="https://post.example.org/doc" target="_blank" rel="noopener noreferrer">https://post.example.org/doc</a>.', post)
        self.assertIn('<h2 id="my-custom-id">Custom</h2>', post)


class TestWaveLAstHygiene(unittest.TestCase):
    """Static AST hygiene check across all 5 owned Wave L files."""

    OWNED_FILES = [
        "multiwriter/parser/latex_ast.py",
        "multi_writer/export/docx_export.py",
        "multi_writer/export/odt_export.py",
        "multi_writer/editors/live_preview.py",
        "tests/test_waveL_hyperlinks_hyperref.py",
    ]

    def test_zero_silent_except_pass_zero_pyqt6_and_zero_network_imports(self):
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for rel_path in self.OWNED_FILES:
            full_path = os.path.join(repo_root, rel_path)
            with open(full_path, "r", encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=rel_path)

            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    self.assertFalse(
                        len(node.body) == 1 and isinstance(node.body[0], ast.Pass),
                        f"Silent except...pass found in {rel_path}:{node.lineno}",
                    )
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertNotIn(top, ("PyQt6", "PyQt5", "requests", "urllib3", "httpx"))
                elif isinstance(node, ast.ImportFrom):
                    top = (node.module or "").split(".")[0]
                    self.assertNotIn(top, ("PyQt6", "PyQt5", "requests", "urllib3", "httpx"))


if __name__ == "__main__":
    unittest.main()
