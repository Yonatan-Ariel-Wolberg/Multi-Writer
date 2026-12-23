"""
Wave G Regression Suite — Native OASIS ODF 1.2 (.odt) Exporter/Importer,
OOXML Track Changes (<w:ins>/<w:del>) & word/comments.xml Round-Trip (Both
python-docx and Pure-Python Paths), Pure Redline Resolvers, Hardened Batch
Mail Merge, CompileDialog ODT Target, and DocxEditorTab Review/Comments/MailMerge
GUI across Light, Dark, and Book Sepia Themes.
"""

import ast
import io
import os
import pathlib
import posixpath
import struct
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

from multi_writer.core.project import MultiWriterProject
from multi_writer.editors.docx_editor import (
    DocxEditorTab,
    MailMergeDialog,
    WordPreviewRenderer,
    markdown_to_wysiwyg_html,
    wysiwyg_html_to_markdown,
)
from multi_writer.export.docx_export import (
    DocxEngine,
    accept_all_changes,
    extract_docx_comments,
    list_tracked_changes,
    reject_all_changes,
    render_mail_merge,
    resolve_change_at,
)
from multi_writer.export.odt_export import (
    MANIFEST_NS,
    ODT_MIMETYPE,
    OFFICE_NS,
    STYLE_NS,
    TABLE_NS,
    TEXT_NS,
    OdtExporter,
)
from multi_writer.ui.compile_dialog import CompileDialog, compile_project
from multiwriter.auditor.openxml_compliance import audit_openxml_compliance
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

_SAMPLE_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180" viewBox="0 0 320 180">
  <rect x="0" y="0" width="320" height="180" fill="#ffffff"/>
  <rect x="30" y="60" width="80" height="90" fill="#2563eb"/>
  <rect x="140" y="30" width="80" height="120" fill="#16a34a"/>
  <text x="160" y="20" font-size="14" text-anchor="middle" fill="#1e293b">ODT Vector Chart</text>
</svg>
"""


def _build_spoofed_zip(zip_path: str, member_name: str, real_payload: bytes, claimed_size: int = 10) -> None:
    """Create a DEFLATE ZIP whose headers spoof uncompressed_size to `claimed_size`."""
    raw_buf = io.BytesIO()
    with zipfile.ZipFile(raw_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(member_name, real_payload)
    data = bytearray(raw_buf.getvalue())
    real_len = struct.pack("<I", len(real_payload))
    spoof_len = struct.pack("<I", claimed_size)
    lfh = data.find(b"PK\x03\x04")
    cdh = data.find(b"PK\x01\x02")
    assert lfh != -1 and cdh != -1
    assert data[lfh + 22 : lfh + 26] == real_len
    assert data[cdh + 24 : cdh + 28] == real_len
    data[lfh + 22 : lfh + 26] = spoof_len
    data[cdh + 24 : cdh + 28] = spoof_len
    with open(zip_path, "wb") as fh:
        fh.write(data)


class TestOdtExporterOdf12AndRoundTrip(unittest.TestCase):
    """Verifies OASIS ODF 1.2 .odt archive invariants, features, LFI/Zip guards, and import_odt() round-trip."""

    def test_odt_odf12_zip_structure_tables_landscape_images_mermaid_and_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="mw_wg_odt_") as outer:
            proj = os.path.join(outer, "proj")
            figs = os.path.join(proj, "figures")
            os.makedirs(figs, exist_ok=True)

            svg_path = os.path.join(figs, "chart.svg")
            png_path = os.path.join(figs, "photo.png")
            secret_svg = os.path.join(outer, "secret.svg")
            with open(svg_path, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_SVG)
            with open(secret_svg, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_SVG)
            Image.new("RGB", (240, 140), (37, 99, 235)).save(png_path, format="PNG")

            md = (
                "# Chapter 1: OpenDocument Architecture\n\n"
                "Body paragraph with **bold**, *italic*, `inline_code`, and ~~obsolete~~ phrasing[^1].\n\n"
                "> Blockquote highlighting OASIS ODF 1.2 compliance.\n\n"
                "- Bullet alpha\n"
                "- Bullet beta\n\n"
                "1. Step one\n"
                "2. Step two\n\n"
                "```python\n"
                "def score(x):\n"
                "    return x * 2\n"
                "```\n\n"
                "![Contained Vector Chart](figures/chart.svg)\n\n"
                "![Contained Raster Image](figures/photo.png)\n\n"
                "![Blocked Escape](../secret.svg)\n\n"
                "```mermaid\n"
                "flowchart LR\n"
                "    A[Input] --> B[ODF 1.2 Engine] --> C[Writer]\n"
                "```\n\n"
                "<!-- section:landscape -->\n\n"
                "## Wide Landscape Comparison\n\n"
                "| Caller | Recall | Precision | F1 |\n"
                "| --- | --- | --- | --- |\n"
                "| ExomeDepth | 0.89 | 0.84 | 0.86 |\n"
                "| Ensemble | 0.96 | 0.94 | 0.95 |\n\n"
                "<!-- section:portrait -->\n\n"
                "###### Deepest Heading Level Six\n\n"
                "Portrait conclusion paragraph restored cleanly.\n\n"
                "[^1]: Validated strictly offline with pure Python stdlib.\n"
            )

            out_odt = os.path.join(proj, "manuscript.odt")
            saved = OdtExporter.export_odt(
                md,
                out_odt,
                title="OpenDocument Study",
                author="Y. A. Wolberg",
                base_dir=proj,
            )
            self.assertEqual(saved, out_odt)
            self.assertTrue(os.path.isfile(out_odt))

            with zipfile.ZipFile(out_odt, "r") as zf:
                self.assertIsNone(zf.testzip(), "ODT archive failed CRC check")
                names = zf.namelist()

                # 1. OASIS ODF 1.2 Section 3.3: mimetype MUST be FIRST entry & ZIP_STORED uncompressed
                self.assertEqual(names[0], "mimetype")
                mime_info = zf.getinfo("mimetype")
                self.assertEqual(mime_info.compress_type, zipfile.ZIP_STORED)
                self.assertEqual(zf.read("mimetype"), ODT_MIMETYPE.encode("ascii"))

                # 2. Mandatory XML parts exist and parse cleanly
                for req in ("META-INF/manifest.xml", "meta.xml", "styles.xml", "content.xml"):
                    self.assertIn(req, names)
                    ET.fromstring(zf.read(req))

                # 3. Verify embedded Pictures/ (.svg + .png) declared in META-INF/manifest.xml & LFI blocked
                pic_members = [n for n in names if n.startswith("Pictures/")]
                svg_pics = [n for n in pic_members if n.endswith(".svg")]
                png_pics = [n for n in pic_members if n.endswith(".png")]
                # 1 local SVG + 1 Mermaid SVG = 2 SVGs; 1 local SVG fallback PNG + 1 photo PNG + 1 Mermaid PNG = 3 PNGs
                self.assertEqual(len(svg_pics), 2, f"Expected 2 SVGs in Pictures/, got {svg_pics}")
                self.assertGreaterEqual(len(png_pics), 2, f"Expected >=2 PNGs in Pictures/, got {png_pics}")
                self.assertFalse(any("secret" in p for p in pic_members))

                manifest_root = ET.fromstring(zf.read("META-INF/manifest.xml"))
                manifest_paths = {
                    el.get(f"{{{MANIFEST_NS}}}full-path"): el.get(f"{{{MANIFEST_NS}}}media-type")
                    for el in manifest_root.findall(f"{{{MANIFEST_NS}}}file-entry")
                }
                self.assertEqual(manifest_paths.get("/"), ODT_MIMETYPE)
                for p in pic_members:
                    self.assertIn(p, manifest_paths, f"Missing manifest entry for {p}")
                    if p.endswith(".svg"):
                        self.assertEqual(manifest_paths[p], "image/svg+xml")
                    elif p.endswith(".png"):
                        self.assertEqual(manifest_paths[p], "image/png")

                # 4. Verify meta.xml metadata
                meta_str = zf.read("meta.xml").decode("utf-8")
                self.assertIn("OpenDocument Study", meta_str)
                self.assertIn("Y. A. Wolberg", meta_str)

                # 5. Verify styles.xml defines Portrait & Landscape page-layout + master-page
                styles_root = ET.fromstring(zf.read("styles.xml"))
                master_pages = {
                    mp.get(f"{{{STYLE_NS}}}name"): mp.get(f"{{{STYLE_NS}}}page-layout-name")
                    for mp in styles_root.findall(f".//{{{STYLE_NS}}}master-page")
                }
                self.assertIn("Standard", master_pages)
                self.assertIn("Landscape", master_pages)
                pl_orients = {}
                for pl in styles_root.findall(f".//{{{STYLE_NS}}}page-layout"):
                    props = pl.find(f"{{{STYLE_NS}}}page-layout-properties")
                    if props is not None:
                        pl_orients[pl.get(f"{{{STYLE_NS}}}name")] = props.get(f"{{{STYLE_NS}}}print-orientation")
                self.assertEqual(pl_orients.get(master_pages["Standard"]), "portrait")
                self.assertEqual(pl_orients.get(master_pages["Landscape"]), "landscape")

                # 6. Verify content.xml has native <table:table>, header rows, footnotes, and Landscape transition
                content_root = ET.fromstring(zf.read("content.xml"))
                tables = content_root.findall(f".//{{{TABLE_NS}}}table")
                self.assertEqual(len(tables), 1)
                self.assertIsNotNone(tables[0].find(f"{{{TABLE_NS}}}table-header-rows"))
                notes = content_root.findall(f".//{{{TEXT_NS}}}note")
                self.assertEqual(len(notes), 1)
                content_str = zf.read("content.xml").decode("utf-8")
                self.assertIn('style:master-page-name="Landscape"', content_str)
                self.assertIn("H2_Landscape", content_str)

            # 7. Lossless import_odt() round-trip
            imported = OdtExporter.import_odt(out_odt)
            self.assertIn("# Chapter 1: OpenDocument Architecture", imported)
            self.assertIn("**bold**", imported)
            self.assertIn("*italic*", imported)
            self.assertIn("`inline_code`", imported)
            self.assertIn("~~obsolete~~", imported)
            self.assertIn("> Blockquote highlighting OASIS ODF 1.2 compliance.", imported)
            self.assertIn("- Bullet alpha", imported)
            self.assertIn("1. Step one", imported)
            self.assertIn("def score(x):", imported)
            self.assertIn("| Caller | Recall | Precision | F1 |", imported)
            self.assertIn("| Ensemble | 0.96 | 0.94 | 0.95 |", imported)
            self.assertIn("###### Deepest Heading Level Six", imported)
            self.assertIn("[^1]", imported)
            self.assertIn("[^1]: Validated strictly offline with pure Python stdlib.", imported)
            self.assertIn("<!-- section:landscape -->", imported)
            self.assertIn("<!-- section:portrait -->", imported)
            self.assertLess(
                imported.index("Chapter 1"),
                imported.index("<!-- section:landscape -->"),
            )
            self.assertLess(
                imported.index("<!-- section:landscape -->"),
                imported.index("Wide Landscape Comparison"),
            )
            self.assertLess(
                imported.index("Wide Landscape Comparison"),
                imported.index("<!-- section:portrait -->"),
            )
            self.assertLess(
                imported.index("<!-- section:portrait -->"),
                imported.index("Portrait conclusion paragraph"),
            )

    def test_odt_import_zip_slip_and_streaming_zip_bomb_blocked(self):
        with tempfile.TemporaryDirectory(prefix="mw_wg_odt_sec_") as td:
            # 1. Parent traversal Zip-Slip
            slip_path = os.path.join(td, "slip.odt")
            with zipfile.ZipFile(slip_path, "w") as zf:
                zf.writestr("../../etc/evil.xml", "<x/>")
                zf.writestr("content.xml", "<x/>")
            with self.assertRaises(ValueError):
                OdtExporter.import_odt(slip_path)

            # 2. Absolute path Zip-Slip
            abs_slip = os.path.join(td, "abs_slip.odt")
            with zipfile.ZipFile(abs_slip, "w") as zf:
                zf.writestr("/etc/passwd", "root:x:0:0")
                zf.writestr("content.xml", "<x/>")
            with self.assertRaises(ValueError):
                OdtExporter.import_odt(abs_slip)

            # 3. Spoofed-header streaming Zip-Bomb
            bomb_path = os.path.join(td, "bomb.odt")
            big_xml = (
                f'<?xml version="1.0"?><office:document-content xmlns:office="{OFFICE_NS}" '
                f'xmlns:text="{TEXT_NS}"><office:body><office:text><text:p>'
                + ("A" * (128 * 1024))
                + "</text:p></office:text></office:body></office:document-content>"
            ).encode("utf-8")
            _build_spoofed_zip(bomb_path, "content.xml", big_xml, claimed_size=10)
            with mock.patch.object(OdtExporter, "MAX_ODT_MEMBER_BYTES", 32 * 1024):
                with self.assertRaises((ValueError, zipfile.BadZipFile)):
                    OdtExporter.import_odt(bomb_path)


class TestDocxTrackChangesAndCommentsBothPaths(unittest.TestCase):
    """Verifies <w:ins>, <w:del>/<w:delText>, and word/comments.xml round-trip on BOTH python-docx & pure-Python paths."""

    REDLINE_MD = (
        "# Clinical Review Draft\n\n"
        "The core cohort achieved {++98.4% sensitivity++} across {--legacy baseline--} samples "
        "using {~~random forest~>CatBoost gradient boosting~~} {>>Prof. Lombard: Verify p-value<<}.\n\n"
        "All tables follow strict ISO/IEC 29500 compliance.\n\n"
        "| Cohort | N | Yield |\n"
        "| --- | --- | --- |\n"
        "| DDD-UK | 5927 | 0.94 |\n"
        "| DDD-Africa | 505 | 0.91 |\n"
    )

    EXPLICIT_COMMENTS = [
        {
            "anchor": "core cohort",
            "author": "Prof. Hazelhurst",
            "text": "Confirm ethical clearance M2502103.",
        }
    ]

    def _verify_ooxml_track_changes_and_comments(self, docx_path: str) -> None:
        self.assertTrue(os.path.isfile(docx_path))
        with zipfile.ZipFile(docx_path, "r") as zf:
            self.assertIsNone(zf.testzip(), f"ZIP CRC failed: {docx_path}")
            names = set(zf.namelist())
            for req in (
                "[Content_Types].xml",
                "_rels/.rels",
                "word/_rels/document.xml.rels",
                "word/document.xml",
                "word/comments.xml",
            ):
                self.assertIn(req, names, f"Missing {req} in {docx_path}")
                ET.fromstring(zf.read(req))

            # Verify [Content_Types].xml declares comments.xml & zero dangling overrides
            ct_root = ET.fromstring(zf.read("[Content_Types].xml"))
            ct_overrides = {}
            for el in ct_root:
                if el.tag.endswith("Override"):
                    pname = el.attrib["PartName"].lstrip("/")
                    self.assertIn(pname, names, f"Dangling Content_Types override: {pname}")
                    ct_overrides[pname] = el.attrib["ContentType"]
            self.assertEqual(
                ct_overrides.get("word/comments.xml"),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml",
            )

            # Verify word/_rels/document.xml.rels links comments.xml & zero dangling rels
            rels_root = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
            has_comments_rel = False
            for rel in rels_root:
                target = rel.attrib["Target"]
                if (rel.attrib.get("TargetMode") or "").lower() == "external":
                    continue
                resolved = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("word", target))
                self.assertIn(resolved, names, f"Dangling relationship target: {resolved}")
                if resolved == "word/comments.xml" and rel.attrib["Type"].endswith("/comments"):
                    has_comments_rel = True
            self.assertTrue(has_comments_rel, f"Missing comments relationship in {docx_path}")

            # Verify genuine <w:ins>, <w:del>/<w:delText>, commentRangeStart/End/Reference in word/document.xml
            doc_root = ET.fromstring(zf.read("word/document.xml"))
            ins_els = list(doc_root.iter(f"{{{W_NS}}}ins"))
            del_els = list(doc_root.iter(f"{{{W_NS}}}del"))
            del_texts = [el.text for el in doc_root.iter(f"{{{W_NS}}}delText") if el.text]
            self.assertGreaterEqual(len(ins_els), 2, "Expected >=2 <w:ins> elements")
            self.assertGreaterEqual(len(del_els), 2, "Expected >=2 <w:del> elements")
            self.assertIn("legacy baseline", del_texts)
            self.assertIn("random forest", del_texts)
            for rev_el in ins_els + del_els:
                self.assertIsNotNone(rev_el.get(f"{{{W_NS}}}id"))
                self.assertTrue(rev_el.get(f"{{{W_NS}}}author"))
                self.assertTrue(rev_el.get(f"{{{W_NS}}}date"))

            self.assertGreaterEqual(len(list(doc_root.iter(f"{{{W_NS}}}commentRangeStart"))), 2)
            self.assertGreaterEqual(len(list(doc_root.iter(f"{{{W_NS}}}commentRangeEnd"))), 2)
            self.assertGreaterEqual(len(list(doc_root.iter(f"{{{W_NS}}}commentReference"))), 2)

            # Verify word/comments.xml structure
            c_root = ET.fromstring(zf.read("word/comments.xml"))
            c_nodes = list(c_root.findall(f"{{{W_NS}}}comment"))
            self.assertEqual(len(c_nodes), 2)

        # Verify ISO/IEC 29500 OpenXML Compliance Auditor passes cleanly
        audit = audit_openxml_compliance(docx_path)
        self.assertTrue(audit["passed"], f"audit_openxml_compliance failed for {docx_path}: {audit.get('findings')}")

        # Verify extract_docx_comments() returns id, author, date, text, quoted_text
        extracted = extract_docx_comments(docx_path)
        self.assertEqual(len(extracted), 2)
        by_author = {c["author"]: c for c in extracted}
        self.assertIn("Prof. Lombard", by_author)
        self.assertIn("Prof. Hazelhurst", by_author)
        self.assertEqual(by_author["Prof. Lombard"]["text"], "Verify p-value")
        self.assertEqual(by_author["Prof. Hazelhurst"]["text"], "Confirm ethical clearance M2502103.")
        self.assertEqual(by_author["Prof. Hazelhurst"]["quoted_text"], "core cohort")
        for c in extracted:
            for key in ("id", "author", "date", "text", "quoted_text"):
                self.assertIn(key, c)

        # Verify BOTH import_docx() AND _import_via_xml() preserve redlines & comments when preserve_redlines=True
        for md_rt in (
            DocxEngine.import_docx(docx_path, preserve_redlines=True),
            DocxEngine._import_via_xml(docx_path, preserve_redlines=True),
        ):
            self.assertIn("{++98.4% sensitivity++}", md_rt)
            self.assertIn("{--legacy baseline--}", md_rt)
            self.assertIn("{--random forest--}", md_rt)
            self.assertIn("{++CatBoost gradient boosting++}", md_rt)
            self.assertIn("{>>Prof. Lombard: Verify p-value<<}", md_rt)
            self.assertIn("{>>Prof. Hazelhurst: Confirm ethical clearance M2502103.<<}", md_rt)

        # Verify preserve_redlines=False accepts insertions and omits deletions & comments
        for md_clean in (
            DocxEngine.import_docx(docx_path, preserve_redlines=False),
            DocxEngine._import_via_xml(docx_path, preserve_redlines=False),
        ):
            self.assertIn("98.4% sensitivity", md_clean)
            self.assertIn("CatBoost gradient boosting", md_clean)
            self.assertNotIn("legacy baseline", md_clean)
            self.assertNotIn("random forest", md_clean)
            self.assertNotIn("{++", md_clean)
            self.assertNotIn("{--", md_clean)
            self.assertNotIn("{>>", md_clean)

    def test_track_changes_and_comments_via_python_docx_and_pure_ooxml(self):
        self.assertTrue(DocxEngine.is_available(), "python-docx required to verify python-docx path")
        with tempfile.TemporaryDirectory(prefix="mw_wg_docx_") as td:
            py_path = os.path.join(td, "via_pydocx.docx")
            pure_path = os.path.join(td, "via_pure.docx")

            DocxEngine._export_via_docx(
                self.REDLINE_MD,
                py_path,
                title="Clinical Review",
                author="Y. A. Wolberg",
                bibliography=None,
                comments=self.EXPLICIT_COMMENTS,
            )
            self._verify_ooxml_track_changes_and_comments(py_path)

            DocxEngine._export_via_pure_docx(
                self.REDLINE_MD,
                pure_path,
                title="Clinical Review",
                author="Y. A. Wolberg",
                bibliography=None,
                comments=self.EXPLICIT_COMMENTS,
            )
            self._verify_ooxml_track_changes_and_comments(pure_path)


class TestPureRedlineHelpersAndMailMerge(unittest.TestCase):
    """Tests accept/reject bulk & individual redline helpers plus hardened batch render_mail_merge."""

    def test_list_accept_reject_and_resolve_change_at(self):
        src = (
            "Alpha {++inserted++} beta {--removed--} gamma {~~old~>new~~} delta.\n"
            "```python\n"
            "# {++do_not_touch_inside_code++}\n"
            "```\n"
        )
        changes = list_tracked_changes(src)
        self.assertEqual(len(changes), 3)
        self.assertEqual([c["type"] for c in changes], ["ins", "del", "sub"])
        self.assertEqual(changes[0]["new_text"], "inserted")
        self.assertEqual(changes[1]["old_text"], "removed")
        self.assertEqual((changes[2]["old_text"], changes[2]["new_text"]), ("old", "new"))

        # Individual accept on index 0 leaves indices 1 & 2 intact
        step1 = resolve_change_at(src, 0, accept=True)
        self.assertIn("Alpha inserted beta {--removed--} gamma {~~old~>new~~}", step1)
        self.assertEqual(len(list_tracked_changes(step1)), 2)

        # Individual reject on index 0 (the deletion) restores 'removed'
        step2 = resolve_change_at(step1, 0, accept=False)
        self.assertIn("Alpha inserted beta removed gamma {~~old~>new~~}", step2)

        # Individual accept on substitution replaces with 'new'
        step3 = resolve_change_at(step2, 0, accept=True)
        self.assertIn("Alpha inserted beta removed gamma new delta.", step3)
        # Fenced code block remained untouched!
        self.assertIn("{++do_not_touch_inside_code++}", step3)

        # Bulk accept & reject
        accepted = accept_all_changes(src)
        self.assertIn("Alpha inserted beta  gamma new delta.", accepted)
        self.assertIn("{++do_not_touch_inside_code++}", accepted)

        rejected = reject_all_changes(src)
        self.assertIn("Alpha  beta removed gamma old delta.", rejected)
        self.assertIn("{++do_not_touch_inside_code++}", rejected)

        with self.assertRaises(IndexError):
            resolve_change_at(src, 99, accept=True)
        with self.assertRaises(IndexError):
            resolve_change_at(src, -1, accept=True)

    def test_render_mail_merge_batch_docx_odt_md_and_path_traversal_blocking(self):
        template = "# Decision Letter\n\nDear {{Recipient}},\n\nStatus: **{{Status}}**.\n"
        records = [
            {"Recipient": "Dr. Jane Doe", "Status": "Accepted", "Slug": "jane_doe"},
            {"Recipient": "Evil Escape", "Status": "Review", "Slug": "../../etc/passwd"},
            {"Recipient": "Win Escape", "Status": "Review", "Slug": "..\\..\\system32\\evil"},
            {"Recipient": "Dot Escape", "Status": "Review", "Slug": "../../../.."},
            {"Recipient": "Device Name", "Status": "Review", "Slug": "CON"},
        ]

        with tempfile.TemporaryDirectory(prefix="mw_wg_mm_") as outer:
            for fmt in ("docx", "odt", "md"):
                out_dir = os.path.join(outer, f"batch_{fmt}")
                created = render_mail_merge(
                    template,
                    records,
                    out_dir,
                    fmt=fmt,
                    filename_field="Slug",
                    title="Decision Letter",
                    author="Editorial Office",
                )
                self.assertEqual(len(created), len(records))
                real_out = os.path.realpath(out_dir)
                for fp in created:
                    real_fp = os.path.realpath(fp)
                    self.assertTrue(
                        os.path.commonpath([real_out, real_fp]) == real_out,
                        f"Mail merge escaped output_dir: {real_fp} not under {real_out}",
                    )
                    self.assertTrue(real_fp.endswith(f".{fmt}"))
                    self.assertTrue(os.path.isfile(real_fp))

                # Spot-check substituted content and format validity
                if fmt == "md":
                    txt = pathlib.Path(created[0]).read_text(encoding="utf-8")
                    self.assertIn("Dear Dr. Jane Doe,", txt)
                    self.assertIn("Status: **Accepted**.", txt)
                elif fmt == "odt":
                    with zipfile.ZipFile(created[0], "r") as zf:
                        self.assertEqual(zf.namelist()[0], "mimetype")
                        self.assertEqual(zf.getinfo("mimetype").compress_type, zipfile.ZIP_STORED)
                    self.assertIn("Dr. Jane Doe", OdtExporter.import_odt(created[0]))
                elif fmt == "docx":
                    audit = audit_openxml_compliance(created[0])
                    self.assertTrue(audit["passed"], f"DOCX mail merge audit failed: {audit.get('findings')}")
                    self.assertIn("Dr. Jane Doe", DocxEngine.import_docx(created[0]))

            # Zero files written into outer directory outside batch_* folders!
            outer_entries = sorted(os.listdir(outer))
            self.assertEqual(outer_entries, ["batch_docx", "batch_md", "batch_odt"])


class TestCompileProjectOdtTarget(unittest.TestCase):
    """Tests CompileDialog & compile_project(fmt='odt') while preserving Wave F formats."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_compile_project_odt_and_dialog_preserves_existing_formats(self):
        with tempfile.TemporaryDirectory(prefix="mw_wg_compile_odt_") as td:
            proj = MultiWriterProject(td)
            proj.initialize_new(title="ODT Compile Study", template="empty")
            proj.author = "Y. A. Wolberg"
            ms = proj.add_item("Manuscript", item_type="folder")
            ch1 = proj.add_item("Introduction", item_type="text", parent_id=ms.id)
            ch2 = proj.add_item("Landscape Results", item_type="text", parent_id=ms.id)
            proj.save_text(ch1.id, "# Introduction\n\nCompiled natively to ODF 1.2.")
            proj.save_text(
                ch2.id,
                "<!-- section:landscape -->\n\n## Results Table\n\n"
                "| Metric | Score |\n| --- | --- |\n| Precision | 0.97 |\n",
            )
            proj.save()

            try:
                out_odt = os.path.join(td, "exports", "study.odt")
                res = compile_project(proj, [ch1.id, ch2.id], fmt="odt", output_path=out_odt)
                self.assertTrue(res["passed"])
                self.assertEqual(res["format"], "odt")
                self.assertTrue(os.path.isfile(out_odt))
                with zipfile.ZipFile(out_odt, "r") as zf:
                    self.assertEqual(zf.namelist()[0], "mimetype")
                    self.assertEqual(zf.getinfo("mimetype").compress_type, zipfile.ZIP_STORED)
                imp = OdtExporter.import_odt(out_odt)
                self.assertIn("# Introduction", imp)
                self.assertIn("<!-- section:landscape -->", imp)
                self.assertIn("0.97", imp)

                # CompileDialog exposes 'odt' AND retains every existing format (including Wave F pptx/xlsx/ipynb)
                dlg = CompileDialog(project=proj)
                try:
                    avail = dlg.get_available_formats()
                    for required_fmt in (
                        "docx",
                        "odt",
                        "overleaf_zip",
                        "dual_parity",
                        "latex",
                        "pptx",
                        "xlsx",
                        "ipynb",
                        "epub",
                        "fountain_pdf",
                        "beamer",
                        "reveal_html",
                        "typst",
                        "markdown",
                        "html",
                    ):
                        self.assertIn(required_fmt, avail)

                    dlg.set_selected_format("odt")
                    self.assertEqual(dlg.get_selected_format(), "odt")
                    self.assertTrue(dlg.txt_output.text().endswith(".odt"))
                    dlg_out = os.path.join(td, "exports", "dialog_compiled.odt")
                    dlg.txt_output.setText(dlg_out)
                    dlg_res = dlg.run_compile(blocking=True)
                    self.assertIsNotNone(dlg_res)
                    self.assertTrue(dlg_res["passed"])
                    self.assertTrue(os.path.isfile(dlg_out))
                finally:
                    cleanup_widget(dlg)
            finally:
                proj.release_lock()


class TestDocxEditorTabTrackChangesCommentsMailMergeAndOdtUi(unittest.TestCase):
    """Tests DocxEditorTab Track Changes Drawer, Margin Comments sync, MailMergeDialog, ODT buttons, and 3 themes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_docx_editor_track_changes_comments_mail_merge_odt_and_three_themes(self):
        tab = DocxEditorTab()
        try:
            sample_md = (
                "# Review Draft\n\n"
                "We observed {++higher recall++} and {--noisy calls--} after {~~v1~>v2~~} calibration "
                "{>>Prof. Lombard: Great gain<<}.\n"
            )
            tab.set_text(sample_md)

            # 1. Track Changes toggle activates Review Drawer & lists every redline and comment
            self.assertFalse(tab.is_track_changes_enabled())
            tab.btn_track_changes.click()
            self.assertTrue(tab.is_track_changes_enabled())
            self.assertTrue(tab._review_drawer_visible)
            self.assertEqual(tab.changes_list.count(), 3)
            self.assertGreaterEqual(tab.comments_list.count(), 1)

            # 2. Individual Accept & Reject in Review Drawer
            tab.accept_change_at(0)
            self.assertIn("higher recall", tab.get_text())
            self.assertNotIn("{++higher recall++}", tab.get_text())
            self.assertEqual(tab.changes_list.count(), 2)

            tab.reject_change_at(0)
            self.assertIn("noisy calls", tab.get_text())
            self.assertEqual(tab.changes_list.count(), 1)

            # Bulk Accept All resolves remaining substitution
            tab.accept_all_tracked_changes()
            self.assertIn("v2 calibration", tab.get_text())
            self.assertEqual(tab.changes_list.count(), 0)

            # Bulk Reject All test
            tab.set_text("Keep {--original--} drop {++extra++} revert {~~old~>new~~}.")
            tab.reject_all_tracked_changes()
            self.assertEqual(tab.get_text(), "Keep original drop  revert old.")

            # 3. Threaded Margin Comments synced to word/comments.xml on .docx export & import
            tab.set_text("# Manuscript\n\nCohort validation across African exomes with {++CatBoost++}.\n")
            c0 = tab.add_margin_comment(
                "Please cite DDD-Africa.",
                author="Prof. Hazelhurst",
                quoted_text="African exomes",
                insert_inline=False,
            )
            self.assertEqual(c0["author"], "Prof. Hazelhurst")
            tab.reply_to_comment(0, "Added citation in Methods.", author="Y. Wolberg")
            self.assertEqual(len(tab._margin_comments[0]["replies"]), 1)

            c1 = tab.add_margin_comment("Resolved editorial typo.", author="Editor", insert_inline=False)
            tab.resolve_comment(1, resolved=True)
            self.assertTrue(tab._margin_comments[1]["resolved"])

            with tempfile.TemporaryDirectory(prefix="mw_wg_tab_io_") as td:
                docx_out = os.path.join(td, "reviewed.docx")
                tab.export_docx(docx_out, title="Reviewed Draft", author="Y. Wolberg")
                comments_in_docx = extract_docx_comments(docx_out)
                # Only unresolved comment c0 exported (with threaded reply included!)
                self.assertEqual(len(comments_in_docx), 1)
                self.assertEqual(comments_in_docx[0]["author"], "Prof. Hazelhurst")
                self.assertIn("Please cite DDD-Africa.", comments_in_docx[0]["text"])
                self.assertIn("Added citation in Methods.", comments_in_docx[0]["text"])
                self.assertEqual(comments_in_docx[0]["quoted_text"], "African exomes")

                # Re-import .docx into a fresh tab -> recovers redline & margin comment cleanly!
                tab2 = DocxEditorTab()
                try:
                    tab2.import_docx(docx_out, preserve_redlines=True)
                    self.assertIn("{++CatBoost++}", tab2.get_text())
                    self.assertEqual(len(tab2._margin_comments), 1)
                    self.assertEqual(tab2._margin_comments[0]["author"], "Prof. Hazelhurst")
                finally:
                    cleanup_widget(tab2)

                # 4. Native .odt export & import from DocxEditorTab
                odt_out = os.path.join(td, "writer_export.odt")
                tab.set_text("# ODT Tab Test\n\n<!-- section:landscape -->\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n")
                saved_odt = tab.export_odt(odt_out)
                self.assertEqual(saved_odt, odt_out)
                self.assertTrue(os.path.isfile(odt_out))
                imported_odt_md = tab.import_odt(odt_out)
                self.assertIn("# ODT Tab Test", imported_odt_md)
                self.assertIn("<!-- section:landscape -->", imported_odt_md)
                self.assertIn("| A | B |", imported_odt_md)

                # 5. Visual green-underlined insertions & red-strikethrough deletions across 3 themes
                tab.set_text("Check {++added green++} and {--deleted red--} and {~~old~>new~~} prose.")
                for dark_flag, mode_name, exp_ins_fg, exp_del_fg in (
                    (False, "light", "#166534", "#991b1b"),
                    (True, "dark", "#15803d", "#b91c1c"),
                    (False, "sepia", "#1e5631", "#8b2c1d"),
                ):
                    tab.apply_theme(dark_flag, mode=mode_name)
                    self.assertEqual(tab._theme_mode, mode_name)
                    self.assertTrue(bool(tab.review_drawer.styleSheet()))
                    prev_html = WordPreviewRenderer.render(
                        tab.get_text(),
                        title="Theme Check",
                        dark_mode=dark_flag,
                        theme_mode=mode_name,
                    )
                    self.assertIn(exp_ins_fg, prev_html)
                    self.assertIn(exp_del_fg, prev_html)
                    self.assertIn("text-decoration: underline", prev_html)
                    self.assertIn("text-decoration: line-through", prev_html)

                    wysiwyg_h = markdown_to_wysiwyg_html(tab.get_text(), theme_mode=mode_name)
                    self.assertIn(exp_ins_fg, wysiwyg_h)
                    self.assertIn(exp_del_fg, wysiwyg_h)
                    rt_md = wysiwyg_html_to_markdown(wysiwyg_h)
                    self.assertIn("{++added green++}", rt_md)
                    self.assertIn("{--deleted red--}", rt_md)

                # 6. MailMergeDialog: CSV/TSV loading, live preview, 3 themes, and batch export (.docx/.odt/.md)
                csv_path = os.path.join(td, "recipients.csv")
                with open(csv_path, "w", encoding="utf-8") as fh:
                    fh.write("Name,Role,FileKey\nAlice,PI,alice_pi\nBob,Co-Author,../bob_escape\n")

                tab.set_text("# Invite\n\nHello **{{Name}}** ({{Role}}).\n")
                mm_dlg = tab.open_mail_merge_dialog()
                try:
                    loaded = mm_dlg.load_csv_file(csv_path)
                    self.assertEqual(loaded, 2)
                    p0 = mm_dlg.preview_record(0)
                    self.assertIn("Hello **Alice** (PI).", p0)
                    p1 = mm_dlg.next_record()
                    self.assertIn("Hello **Bob** (Co-Author).", p1)
                    self.assertEqual(mm_dlg.prev_record(), p0)

                    for dark_flag, mode_name in ((False, "light"), (True, "dark"), (False, "sepia")):
                        mm_dlg.apply_theme(dark_flag, mode=mode_name)
                        self.assertEqual(mm_dlg._theme_mode, mode_name)

                    for fmt in ("docx", "odt", "md"):
                        batch_dir = os.path.join(td, f"dlg_{fmt}")
                        mm_dlg.set_selected_format(fmt)
                        mm_dlg.set_filename_field("FileKey")
                        mm_dlg.ed_output_dir.setText(batch_dir)
                        files = mm_dlg.run_batch_export()
                        self.assertEqual(len(files), 2)
                        real_batch = os.path.realpath(batch_dir)
                        for f in files:
                            self.assertEqual(os.path.commonpath([real_batch, os.path.realpath(f)]), real_batch)
                            self.assertTrue(os.path.isfile(f))
                finally:
                    cleanup_widget(mm_dlg)
        finally:
            cleanup_widget(tab)


class TestZeroSilentExceptPassWaveG(unittest.TestCase):
    """AST invariant: zero silent `except ...: pass` blocks across all 5 Wave G owned files."""

    OWNED_FILES = (
        "multi_writer/export/odt_export.py",
        "multi_writer/export/docx_export.py",
        "multi_writer/editors/docx_editor.py",
        "multi_writer/ui/compile_dialog.py",
        "tests/test_waveG_word_odt_track.py",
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
