"""
Wave E Stage 2 Regression Suite — Mermaid Native `<asvg:svgBlip>` in DOCX,
Mid-Document Portrait <-> Landscape Section Breaks (Export + Lossless Import +
LaTeX Round-Trip), Markdown `/landscape`/`/portrait`/`/mermaid` Slash Commands,
and DocxEditor Landscape/Portrait Toolbar Controls across Light/Dark/Book Sepia.
"""

import ast
import io
import os
import pathlib
import posixpath
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest import mock

from PIL import Image

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.editors.docx_editor import (
    DocxEditorTab,
    WordPreviewRenderer,
    markdown_to_wysiwyg_html,
    wysiwyg_html_to_markdown,
)
from multi_writer.editors.markdown_editor import (
    OverleafMarkdownEditor,
    SLASH_COMMANDS,
    expand_slash_command,
    get_completion_candidates,
    get_slash_command_candidates,
)
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.exporter import ManuscriptExporter
from multi_writer.export.mermaid_renderer import MermaidRenderer
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from multiwriter.docx_engine.svg_vector import (
    ASVG_NS,
    A_NS,
    R_NS,
    SVG_CONTENT_TYPE,
    SVG_EXT_URI,
)
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication, move_editor_cursor_to_end


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _assert_docx_mermaid_svg_blips(
    testcase: unittest.TestCase,
    docx_path: str,
    expected_svg_count: int,
) -> None:
    """Assert ISO/IEC 29500 + Office `<asvg:svgBlip>` vector SVG & PNG fallback invariants."""
    testcase.assertTrue(os.path.isfile(docx_path), f"Missing DOCX: {docx_path}")

    with zipfile.ZipFile(docx_path, "r") as zf:
        testcase.assertIsNone(zf.testzip(), "DOCX ZIP failed CRC check")
        names = set(zf.namelist())

        svg_members = sorted(
            n for n in names if n.startswith("word/media/image_vec_") and n.endswith(".svg")
        )
        testcase.assertEqual(
            len(svg_members),
            expected_svg_count,
            f"Expected {expected_svg_count} word/media/image_vec_*.svg part(s), got {svg_members}",
        )

        ct_root = ET.fromstring(zf.read("[Content_Types].xml"))
        rels_root = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
        doc_root = ET.fromstring(zf.read("word/document.xml"))

        # Verify every XML part parses cleanly
        for member in names:
            if member.endswith((".xml", ".rels", ".svg")):
                ET.fromstring(zf.read(member))

        # Verify [Content_Types].xml declares image/svg+xml
        has_svg_ct = False
        for elem in ct_root:
            tag_local = elem.tag.split("}", 1)[-1]
            ctype = elem.attrib.get("ContentType", "")
            if ctype == SVG_CONTENT_TYPE:
                if tag_local == "Default" and elem.attrib.get("Extension", "").lower() == "svg":
                    has_svg_ct = True
                elif tag_local == "Override" and elem.attrib.get("PartName", "").lower().endswith(".svg"):
                    has_svg_ct = True
            if tag_local == "Override":
                p_name = elem.attrib["PartName"].lstrip("/")
                testcase.assertIn(p_name, names, f"Dangling Content_Types override: {p_name}")
        testcase.assertTrue(has_svg_ct, "[Content_Types].xml missing image/svg+xml declaration")

        rel_map = {}
        for rel in rels_root:
            rid = rel.attrib.get("Id")
            target = rel.attrib.get("Target", "")
            target_mode = (rel.attrib.get("TargetMode") or "").strip().lower()
            if rid:
                rel_map[rid] = (rel.attrib.get("Type", ""), target)
                if target_mode == "external":
                    continue
                if target.startswith("/"):
                    resolved = target.lstrip("/")
                else:
                    resolved = posixpath.normpath(posixpath.join("word", target))
                testcase.assertIn(resolved, names, f"Dangling relationship target: {resolved}")

        svg_blips_found = 0
        for blip in doc_root.iter(f"{{{A_NS}}}blip"):
            png_rid = blip.attrib.get(f"{{{R_NS}}}embed")
            svg_blip_el = None
            for ext in blip.findall(f"./{{{A_NS}}}extLst/{{{A_NS}}}ext"):
                if ext.attrib.get("uri") == SVG_EXT_URI:
                    cand = ext.find(f"./{{{ASVG_NS}}}svgBlip")
                    if cand is not None:
                        svg_blip_el = cand
                        break
            if svg_blip_el is None:
                continue

            svg_blips_found += 1
            # 1. Paired PNG fallback must exist and decode via Pillow with visible diagram pixels
            testcase.assertIn(png_rid, rel_map, f"Missing PNG fallback rel {png_rid}")
            png_rtype, png_target = rel_map[png_rid]
            testcase.assertTrue(png_rtype.endswith("/image"))
            png_member = f"word/{png_target.lstrip('/')}" if not png_target.startswith("word/") else png_target
            testcase.assertIn(png_member, names)
            png_bytes = zf.read(png_member)
            testcase.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))
            with Image.open(io.BytesIO(png_bytes)) as im:
                testcase.assertGreater(im.size[0], 30)
                testcase.assertGreater(im.size[1], 30)
                extrema = im.convert("RGB").getextrema()
                testcase.assertTrue(
                    any(lo < 245 for lo, _ in extrema),
                    "Rasterized Mermaid PNG fallback appears completely blank white",
                )

            # 2. Vector SVG target must exist and parse as <svg>
            svg_rid = svg_blip_el.attrib.get(f"{{{R_NS}}}embed")
            testcase.assertIn(svg_rid, rel_map, f"Missing SVG rel {svg_rid}")
            svg_rtype, svg_target = rel_map[svg_rid]
            testcase.assertTrue(svg_rtype.endswith("/image"))
            testcase.assertTrue(svg_target.lower().endswith(".svg"))
            svg_member = f"word/{svg_target.lstrip('/')}" if not svg_target.startswith("word/") else svg_target
            testcase.assertIn(svg_member, names)
            svg_root = ET.fromstring(zf.read(svg_member))
            testcase.assertEqual(svg_root.tag.split("}", 1)[-1].lower(), "svg")

        testcase.assertEqual(
            svg_blips_found,
            expected_svg_count,
            f"Expected {expected_svg_count} <asvg:svgBlip> element(s), found {svg_blips_found}",
        )

    audit = audit_openxml_compliance(docx_path)
    testcase.assertTrue(audit["passed"], f"audit_openxml_compliance failed: {audit.get('findings')}")


def _inspect_docx_section_orientations(docx_path: str):
    """Extract ordered section `(orient, width_twips, height_twips)` tuples from `word/document.xml`."""
    with zipfile.ZipFile(docx_path, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    body = root.find(f"{{{W_NS}}}body")
    assert body is not None
    sect_prs = []
    for child in body:
        if child.tag == f"{{{W_NS}}}p":
            p_pr = child.find(f"{{{W_NS}}}pPr")
            if p_pr is not None:
                sp = p_pr.find(f"{{{W_NS}}}sectPr")
                if sp is not None:
                    sect_prs.append(sp)
        elif child.tag == f"{{{W_NS}}}sectPr":
            sect_prs.append(child)

    out = []
    for sp in sect_prs:
        pg_sz = sp.find(f"{{{W_NS}}}pgSz")
        assert pg_sz is not None
        w_val = int(pg_sz.get(f"{{{W_NS}}}w") or 0)
        h_val = int(pg_sz.get(f"{{{W_NS}}}h") or 0)
        orient = (pg_sz.get(f"{{{W_NS}}}orient") or "portrait").lower()
        out.append((orient, w_val, h_val))
    return out


class TestMermaidNativeSvgBlipInDocx(unittest.TestCase):
    """Verifies fenced ```mermaid blocks embed as native <asvg:svgBlip> + 600-DPI PNG in BOTH DOCX paths."""

    SAMPLE_MERMAID_MD = (
        "# Bioinformatics Pipeline Architecture\n\n"
        "The workflow executes multi-caller CNV detection followed by CatBoost scoring.\n\n"
        "<!-- caption: Figure 1: Multi-caller consensus workflow -->\n"
        "```mermaid\n"
        "flowchart LR\n"
        "    A[Aligned BAM] --> B[8 CNV Callers]\n"
        "    B --> C[SURVIVOR & Truvari]\n"
        "    C --> D[CatBoost Prioritization]\n"
        "```\n\n"
        "Next, we examine variant class proportions across the cohort.\n\n"
        "```mermaid\n"
        "pie title CNV Type Distribution\n"
        '    "Deletions" : 62\n'
        '    "Duplications" : 38\n'
        "```\n\n"
        "Finally, a third diagram uses the default fallback caption.\n\n"
        "```mermaid\n"
        "sequenceDiagram\n"
        "    Clinician->>Pipeline: Submit Trio\n"
        "    Pipeline-->>Clinician: ACMG Tier 1 Report\n"
        "```\n\n"
        "```python\n"
        "def keep_regular_code():\n"
        "    return 42\n"
        "```\n"
    )

    def test_mermaid_embedding_python_docx_path(self):
        self.assertTrue(DocxEngine.is_available(), "python-docx must be available in test environment")
        with tempfile.TemporaryDirectory(prefix="mw_we_pydocx_mmd_") as td:
            out_path = os.path.join(td, "mermaid_pydocx.docx")
            saved = DocxEngine.export_docx(
                self.SAMPLE_MERMAID_MD,
                out_path,
                title="Mermaid Vector Monograph",
                author="Y. A. Wolberg",
            )
            self.assertEqual(saved, out_path)
            _assert_docx_mermaid_svg_blips(self, out_path, expected_svg_count=3)

            with zipfile.ZipFile(out_path, "r") as zf:
                doc_xml = zf.read("word/document.xml").decode("utf-8")
                self.assertIn("Figure 1: Multi-caller consensus workflow", doc_xml)
                self.assertIn("Figure 2: CNV Type Distribution", doc_xml)
                self.assertIn("Figure 3: Mermaid diagram", doc_xml)
                # Regular Python code block stays a code block (not turned into Mermaid!)
                self.assertIn("keep_regular_code", doc_xml)
                # Mermaid source is NOT dumped as raw code text
                self.assertNotIn("flowchart LR", doc_xml)
                # Verify embedded SVG actually contains rendered diagram labels
                svg1 = zf.read("word/media/image_vec_1.svg").decode("utf-8")
                self.assertIn("CatBoost Prioritization", svg1)
                svg2 = zf.read("word/media/image_vec_2.svg").decode("utf-8")
                self.assertIn("CNV Type Distribution", svg2)

    def test_mermaid_embedding_pure_ooxml_path_and_svg_vector_fallback(self):
        with tempfile.TemporaryDirectory(prefix="mw_we_pure_mmd_") as td:
            out_path = os.path.join(td, "mermaid_pure.docx")
            # Pure-Python OOXML path via comments/margins/headers
            saved = DocxEngine.export_docx(
                self.SAMPLE_MERMAID_MD,
                out_path,
                title="Mermaid Reviewed Monograph",
                author="Y. A. Wolberg",
                comments=[{"anchor": "multi-caller CNV detection", "text": "Crisp vector diagram."}],
                header_text="{TITLE} — Draft",
                footer_text="Page {PAGE} of {NUMPAGES}",
            )
            self.assertEqual(saved, out_path)
            _assert_docx_mermaid_svg_blips(self, out_path, expected_svg_count=3)

            with zipfile.ZipFile(out_path, "r") as zf:
                doc_xml = zf.read("word/document.xml").decode("utf-8")
                self.assertIn("Figure 1: Multi-caller consensus workflow", doc_xml)
                self.assertIn("Figure 2: CNV Type Distribution", doc_xml)
                self.assertIn("Figure 3: Mermaid diagram", doc_xml)
                self.assertIn("keep_regular_code", doc_xml)
                self.assertNotIn("flowchart LR", doc_xml)

            # Verify clean fallback to rasterize_svg_to_png() when MermaidRenderer.svg_to_png returns None
            out_fb = os.path.join(td, "mermaid_fallback_png.docx")
            with mock.patch.object(MermaidRenderer, "svg_to_png", return_value=None):
                DocxEngine._export_via_pure_docx(
                    "# Fallback Test\n\n```mermaid\nflowchart TD\nA[Start] --> B[End]\n```\n\n*Figure 1: Trailing italic caption*\n",
                    out_fb,
                    title="Fallback",
                    author="Tester",
                    bibliography=None,
                )
            _assert_docx_mermaid_svg_blips(self, out_fb, expected_svg_count=1)
            with zipfile.ZipFile(out_fb, "r") as zf:
                doc_xml = zf.read("word/document.xml").decode("utf-8")
                self.assertEqual(doc_xml.count("Figure 1: Trailing italic caption"), 1)


class TestPortraitLandscapeDocxSectionsAndRoundTrip(unittest.TestCase):
    """Verifies mid-document Portrait <-> Landscape DOCX sections in both paths + lossless round-trips."""

    THREE_SECTION_MD = (
        "# Chapter 4: Ensemble Benchmarking\n\n"
        "Portrait introduction explaining the experimental setup.\n\n"
        "<!-- section:landscape -->\n\n"
        "## Wide Performance Comparison Table\n\n"
        "| Caller | Recall | Precision | F1 | Runtime |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| ExomeDepth | 0.89 | 0.84 | 0.86 | 12m |\n"
        "| Ensemble | 0.96 | 0.94 | 0.95 | 18m |\n\n"
        "```mermaid\n"
        "flowchart LR\n"
        "    A[Input Exomes] --> B[Wide Landscape Pipeline] --> C[Filtered Calls]\n"
        "```\n\n"
        "<!-- section:portrait -->\n\n"
        "## Discussion\n\n"
        "Final portrait discussion restoring standard page geometry.\n"
    )

    def _assert_three_section_geometry(self, docx_path: str) -> None:
        import docx as pydocx
        from docx.enum.section import WD_ORIENT

        # 1. Raw word/document.xml sectPr inspection
        sec_info = _inspect_docx_section_orientations(docx_path)
        self.assertEqual(len(sec_info), 3, f"Expected 3 sections, got {sec_info}")

        # Section 1: Portrait (width < height)
        self.assertEqual(sec_info[0][0], "portrait")
        self.assertLess(sec_info[0][1], sec_info[0][2])

        # Section 2: Landscape (orient="landscape", width > height)
        self.assertEqual(sec_info[1][0], "landscape")
        self.assertGreater(sec_info[1][1], sec_info[1][2])

        # Section 3: Portrait restored (width < height)
        self.assertEqual(sec_info[2][0], "portrait")
        self.assertLess(sec_info[2][1], sec_info[2][2])

        # 2. python-docx DOM verification (sections + unlinked headers/footers)
        opened = pydocx.Document(docx_path)
        self.assertEqual(len(opened.sections), 3)
        self.assertEqual(opened.sections[0].orientation, WD_ORIENT.PORTRAIT)
        self.assertEqual(opened.sections[1].orientation, WD_ORIENT.LANDSCAPE)
        self.assertEqual(opened.sections[2].orientation, WD_ORIENT.PORTRAIT)
        self.assertFalse(opened.sections[1].header.is_linked_to_previous)
        self.assertFalse(opened.sections[1].footer.is_linked_to_previous)
        self.assertFalse(opened.sections[2].header.is_linked_to_previous)
        self.assertFalse(opened.sections[2].footer.is_linked_to_previous)

        # 3. Full OpenXML + SVG vector compliance
        _assert_docx_mermaid_svg_blips(self, docx_path, expected_svg_count=1)

    def test_three_section_portrait_landscape_portrait_python_docx_and_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="mw_we_sec_pydocx_") as td:
            docx_path = os.path.join(td, "three_sections.docx")
            DocxEngine.export_docx(
                self.THREE_SECTION_MD,
                docx_path,
                title="Benchmark Study",
                author="Y. A. Wolberg",
            )
            self._assert_three_section_geometry(docx_path)

            # Lossless import_docx() recovers markers in exact document order
            imported_md = DocxEngine.import_docx(docx_path)
            self.assertIn("<!-- section:landscape -->", imported_md)
            self.assertIn("<!-- section:portrait -->", imported_md)
            idx_intro = imported_md.index("Portrait introduction")
            idx_land = imported_md.index("<!-- section:landscape -->")
            idx_wide = imported_md.index("Wide Performance Comparison Table")
            idx_port = imported_md.index("<!-- section:portrait -->")
            idx_disc = imported_md.index("Final portrait discussion")
            self.assertLess(idx_intro, idx_land)
            self.assertLess(idx_land, idx_wide)
            self.assertLess(idx_wide, idx_port)
            self.assertLess(idx_port, idx_disc)

            # Full Markdown -> DOCX -> Markdown -> LaTeX -> Markdown -> DOCX round-trip!
            tex = ManuscriptExporter.export_latex(imported_md, title="Roundtrip", author="Y. A. Wolberg")
            self.assertIn(r"\usepackage{pdflscape}", tex)
            self.assertEqual(tex.count(r"\begin{landscape}"), 1)
            self.assertEqual(tex.count(r"\end{landscape}"), 1)

            reimp_from_tex = ManuscriptExporter.import_latex(tex)["content"]
            self.assertIn("<!-- section:landscape -->", reimp_from_tex)
            self.assertIn("<!-- section:portrait -->", reimp_from_tex)

            docx_path_2 = os.path.join(td, "three_sections_rt2.docx")
            DocxEngine.export_docx(reimp_from_tex, docx_path_2, title="Roundtrip 2", author="Y. A. Wolberg")
            sec_info_2 = _inspect_docx_section_orientations(docx_path_2)
            self.assertEqual([s[0] for s in sec_info_2], ["portrait", "landscape", "portrait"])

    def test_three_section_portrait_landscape_portrait_pure_ooxml_and_xml_import(self):
        with tempfile.TemporaryDirectory(prefix="mw_we_sec_pure_") as td:
            docx_path = os.path.join(td, "three_sections_pure.docx")
            DocxEngine._export_via_pure_docx(
                self.THREE_SECTION_MD,
                docx_path,
                title="Pure OOXML Sections",
                author="Y. A. Wolberg",
                bibliography=None,
                header_text="{TITLE} — Header",
                footer_text="Page {PAGE} of {NUMPAGES}",
            )
            self._assert_three_section_geometry(docx_path)

            # Both import_docx() and pure XML _import_via_xml() recover exact section transitions
            for imported_md in (
                DocxEngine.import_docx(docx_path),
                DocxEngine._import_via_xml(docx_path),
            ):
                self.assertIn("<!-- section:landscape -->", imported_md)
                self.assertIn("<!-- section:portrait -->", imported_md)
                self.assertLess(
                    imported_md.index("Portrait introduction"),
                    imported_md.index("<!-- section:landscape -->"),
                )
                self.assertLess(
                    imported_md.index("<!-- section:landscape -->"),
                    imported_md.index("Wide Performance Comparison Table"),
                )
                self.assertLess(
                    imported_md.index("Wide Performance Comparison Table"),
                    imported_md.index("<!-- section:portrait -->"),
                )
                self.assertLess(
                    imported_md.index("<!-- section:portrait -->"),
                    imported_md.index("Final portrait discussion"),
                )

    def test_redundant_transitions_whitespace_case_variants_and_code_fence_safety(self):
        md_tricky = (
            "<!-- section: portrait -->\n\n"
            "# Leading Portrait Guarded\n\n"
            "Intro paragraph.\n\n"
            "```markdown\n"
            "<!-- section:landscape -->\n"
            "```\n\n"
            "<!--   SECTION:   Landscape   -->\n\n"
            "<!-- section:landscape -->\n\n"
            "Wide table text in single landscape section.\n\n"
            "<!--   Section : Portrait -->\n\n"
            "<!-- section:portrait -->\n\n"
            "Back to single portrait section.\n"
        )
        with tempfile.TemporaryDirectory(prefix="mw_we_sec_guard_") as td:
            py_path = os.path.join(td, "guarded_py.docx")
            pure_path = os.path.join(td, "guarded_pure.docx")
            DocxEngine.export_docx(md_tricky, py_path, title="Guarded", author="Tester")
            DocxEngine._export_via_pure_docx(md_tricky, pure_path, title="Guarded", author="Tester", bibliography=None)

            for path in (py_path, pure_path):
                sec_info = _inspect_docx_section_orientations(path)
                # Strictly 3 sections (redundant consecutive identical markers & fenced code marker ignored!)
                self.assertEqual([s[0] for s in sec_info], ["portrait", "landscape", "portrait"], path)
                audit = audit_openxml_compliance(path)
                self.assertTrue(audit["passed"], f"Compliance failed for {path}: {audit.get('findings')}")


class TestMarkdownSlashCommandsAndDocxEditorSectionControls(unittest.TestCase):
    """Tests /landscape, /portrait, /mermaid slash commands and DocxEditor Landscape/Portrait controls."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_markdown_editor_landscape_portrait_and_mermaid_slash_commands(self):
        # 1. Registry & expansion helpers
        for cmd in ("/landscape", "/portrait", "/mermaid"):
            self.assertIn(cmd, SLASH_COMMANDS)

        land_md = expand_slash_command("/landscape", mode="markdown")
        port_md = expand_slash_command("/portrait", mode="markdown")
        mmd_md = expand_slash_command("/mermaid", mode="markdown")
        self.assertEqual(land_md, "\n\n<!-- section:landscape -->\n\n")
        self.assertEqual(port_md, "\n\n<!-- section:portrait -->\n\n")
        self.assertIn("```mermaid", mmd_md)
        self.assertIn("flowchart TD", mmd_md)
        self.assertIn(r"\begin{landscape}", expand_slash_command("/landscape", mode="latex"))
        self.assertIn(r"\end{landscape}", expand_slash_command("/portrait", mode="latex"))

        # Candidate discovery
        self.assertEqual(get_slash_command_candidates("Intro\n/land"), ("/land", ["/landscape"]))
        self.assertEqual(get_slash_command_candidates("Intro\n/port"), ("/port", ["/portrait"]))
        self.assertEqual(get_slash_command_candidates("Intro\n/merm"), ("/merm", ["/mermaid"]))
        trig, pref, cands = get_completion_candidates("Paragraph.\n/land", {}, "Paragraph.\n/land")
        self.assertEqual((trig, pref, cands), ("/", "/land", ["/landscape"]))

        # 2. Live OverleafMarkdownEditor widget
        ed = OverleafMarkdownEditor()
        try:
            ed.set_text("# Results\n\nPortrait overview.")
            self.assertTrue(ed.apply_slash_command("/landscape"))
            self.assertIn("\n\n<!-- section:landscape -->\n\n", ed.get_text())

            self.assertTrue(ed.apply_slash_command("/mermaid"))
            self.assertIn("```mermaid", ed.get_text())

            self.assertTrue(ed.apply_slash_command("/portrait"))
            self.assertIn("\n\n<!-- section:portrait -->\n\n", ed.get_text())

            # Autocomplete apply_completion for /land -> replaces prefix cleanly
            ed.set_text("Section text.\n/land")
            move_editor_cursor_to_end(ed)
            matches = ed.trigger_autocomplete()
            self.assertIn("/landscape", matches)
            self.assertTrue(ed.apply_completion("/landscape"))
            self.assertIn("<!-- section:landscape -->", ed.get_text())
            self.assertNotIn("/land", ed.get_text())

            # Rendered Mermaid snippet from /mermaid compiles cleanly to valid SVG
            mmd_body = mmd_md.split("```mermaid\n", 1)[1].split("\n```", 1)[0]
            svg = MermaidRenderer.render_svg(mmd_body, theme="light", prefer_mmdc=False)
            self.assertEqual(ET.fromstring(svg).tag.split("}", 1)[-1].lower(), "svg")
        finally:
            cleanup_widget(ed)

    def test_docx_editor_landscape_portrait_buttons_wysiwyg_sync_and_three_themes(self):
        tab = DocxEditorTab()
        try:
            # Toolbar controls exist with explicit Landscape Break / Portrait Break labels
            self.assertIn("Landscape Break", tab.btn_landscape_break.text())
            self.assertIn("Portrait Break", tab.btn_portrait_break.text())
            self.assertIn("Landscape Break", tab.btn_layout_landscape_break.text())
            self.assertIn("Portrait Break", tab.btn_layout_portrait_break.text())

            emitted = []
            tab.document_edited.connect(lambda item_id, text: emitted.append((item_id, text)))
            tab.set_document_text("# Chapter 5\n\nPortrait opening.", title="Chapter 5", binder_item_id="ch_5")

            # 1. Markdown Source mode button clicks insert clean markers & sync to Binder
            tab.btn_landscape_break.click()
            self.assertIn("<!-- section:landscape -->", tab.get_text())
            tab.insert_text_at_cursor("Wide comparative results table.")
            tab.btn_portrait_break.click()
            self.assertIn("<!-- section:portrait -->", tab.get_text())
            self.assertGreaterEqual(len(emitted), 1)
            self.assertIn("<!-- section:landscape -->", emitted[-1][1])
            self.assertIn("<!-- section:portrait -->", emitted[-1][1])

            # 2. Switch across Light, Dark, and Book Sepia themes -> visual preview & button styles adapt cleanly
            for dark_flag, mode_name, expected_land_border in (
                (False, "light", "#2563eb"),
                (True, "dark", "#3b82f6"),
                (False, "sepia", "#994c24"),
            ):
                tab.apply_theme(dark_flag, mode=mode_name)
                self.assertEqual(tab._theme_mode, mode_name)
                self.assertIn(expected_land_border, tab.ribbon_tabs.styleSheet())
                prev_html = WordPreviewRenderer.render(
                    tab.get_text(),
                    title="Chapter 5",
                    dark_mode=dark_flag,
                    theme_mode=mode_name,
                )
                self.assertIn("section-break-landscape", prev_html)
                self.assertIn("section-break-portrait", prev_html)
                self.assertIn("── Section Break: Landscape Page ──", prev_html)
                self.assertIn("── Section Break: Portrait Page ──", prev_html)
                self.assertIn(expected_land_border, prev_html)

            # 3. WYSIWYG Rich Text mode visual rendering + toolbar insertion + lossless sync back to Markdown
            tab.set_edit_mode("WYSIWYG Rich Text")
            self.assertTrue(tab.is_wysiwyg_mode())
            wysiwyg_raw = tab.editor.toHtml()
            self.assertIn("── Section Break: Landscape Page ──", wysiwyg_raw)
            self.assertIn("── Section Break: Portrait Page ──", wysiwyg_raw)

            # Clicking Landscape Break / Portrait Break inside WYSIWYG mode inserts styled visual blocks
            # AND get_text() / switching back to Markdown Source recovers canonical HTML comment markers!
            tab.set_text("# WYSIWYG Sync\n\nPortrait intro.")
            tab.btn_layout_landscape_break.click()
            tab.btn_layout_portrait_break.click()
            md_from_wysiwyg = tab.get_text()
            self.assertIn("<!-- section:landscape -->", md_from_wysiwyg)
            self.assertIn("<!-- section:portrait -->", md_from_wysiwyg)
            self.assertNotIn("── Section Break:", md_from_wysiwyg)

            # Theme switch while in WYSIWYG mode keeps markers intact without leaking banners
            tab.apply_theme(False, mode="sepia")
            sepia_wysiwyg_html = tab.editor.toHtml().lower()
            self.assertIn("#f3ead8", sepia_wysiwyg_html)
            self.assertIn("#7c3a18", sepia_wysiwyg_html)
            tab.set_edit_mode("Markdown Source")
            final_md = tab.get_text()
            self.assertIn("<!-- section:landscape -->", final_md)
            self.assertIn("<!-- section:portrait -->", final_md)
            self.assertNotIn("── Section Break:", final_md)

            # 4. Direct HTML <-> Markdown round-trip (including Qt-stripped class/data attributes!)
            src_md = "Portrait A.\n\n<!-- section:landscape -->\n\nLandscape B.\n\n<!-- section:portrait -->\n\nPortrait C."
            for theme in ("light", "dark", "sepia"):
                h = markdown_to_wysiwyg_html(src_md, theme_mode=theme)
                rt = wysiwyg_html_to_markdown(h)
                self.assertIn("<!-- section:landscape -->", rt)
                self.assertIn("<!-- section:portrait -->", rt)
                self.assertNotIn("── Section Break:", rt)

            qt_stripped_html = (
                "<html><body>"
                "<p>Before.</p>"
                '<p align="center"><span style="font-weight:600; color:#1d4ed8;">── Section Break: Landscape Page ──</span></p>'
                "<p>Wide content.</p>"
                '<p align="center"><span style="font-weight:600; color:#0f766e;">── Section Break: Portrait Page ──</span></p>'
                "<p>After.</p>"
                "</body></html>"
            )
            qt_rt = wysiwyg_html_to_markdown(qt_stripped_html)
            self.assertIn("<!-- section:landscape -->", qt_rt)
            self.assertIn("<!-- section:portrait -->", qt_rt)
            self.assertNotIn("── Section Break:", qt_rt)
        finally:
            cleanup_widget(tab)


class TestZeroSilentExceptPassInOwnedFiles(unittest.TestCase):
    """AST invariant: zero silent `except ...: pass` blocks across all Wave E Stage 2 owned files."""

    OWNED_FILES = (
        "multi_writer/export/docx_export.py",
        "multi_writer/editors/markdown_editor.py",
        "multi_writer/editors/docx_editor.py",
        "tests/test_waveE_sections_and_docx.py",
    )

    def test_zero_silent_except_pass(self):
        violations = []
        for rel in self.OWNED_FILES:
            fpath = REPO_ROOT / rel
            tree = ast.parse(fpath.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        violations.append(f"{rel}:{node.lineno}")
        self.assertEqual(violations, [], f"Silent except ...: pass found in owned files: {violations}")


if __name__ == "__main__":
    unittest.main()
