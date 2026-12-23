"""
Comprehensive Clean-Room Parity Tests for:
1. Plottr Pro (6-template gallery, multi-facet filter bar, move_card, custom plotline colors,
   Series Bible JSON round-trip, standalone HTML/SVG & Markdown timeline export).
2. Word / LibreOffice .docx Pro (native ISO/IEC 29500 <w:ins>/<w:del> Track Changes,
   word/comments.xml + commentRangeStart/End, word/footnotes.xml, headers/footers, custom margins,
   zero missing ZIP rels or Content_Types overrides, extract_docx_comments_and_revisions round-trip,
   DocxEditorTab WYSIWYG Rich Text toggle & HTML<->Markdown conversion).
3. Vellum / Atticus EPUB 3 Book Builder (OCF 3.2 uncompressed first-entry mimetype, valid XML across
   container.xml/content.opf/nav.xhtml/toc.ncx/chapters, ornamental styles, drop caps, custom scene
   breaks, automated frontmatter/backmatter, cover PNG, and all 4 device previewers).
4. Fountain Screenplay Engine (full Fountain markup AST + HTML preview + pure-Python PDF-1.4
   Courier 12pt 1-page-per-minute screenplay PDF verified via pypdf.PdfReader).
"""

import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from pypdf import PdfReader

from multi_writer.plottr.timeline import (
    PLOTTR_TEMPLATES,
    PlotTimelineData,
    SceneCard,
    SeriesBible,
)
from multi_writer.plottr.ui_tab import PlottrTimelineTab, SceneCardDialog
from multi_writer.export.docx_export import DocxEngine
from multi_writer.editors.docx_editor import (
    DocxEditorTab,
    WordPreviewRenderer,
    markdown_to_wysiwyg_html,
    wysiwyg_html_to_markdown,
)
from multi_writer.export.epub_fountain import (
    BOOK_DEVICE_PROFILES,
    EPUB_CHAPTER_STYLES,
    Epub3Exporter,
    FountainExporter,
    FountainParser,
    render_book_device_preview_html,
)
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


class TestPlottrPro(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    EXPECTED_TEMPLATES = [
        "Three-Act Structure",
        "Save the Cat (15 Beats)",
        "Hero's Journey (12 Stages)",
        "Seven-Point Story Structure",
        "Dan Harmon Story Circle",
        "IMRaD / Doctoral Thesis Arc",
    ]

    def test_all_six_structural_templates_gallery_and_apply_template(self):
        for name in self.EXPECTED_TEMPLATES:
            self.assertIn(name, PLOTTR_TEMPLATES)

        expected_min_beats = {
            "Three-Act Structure": 9,
            "Save the Cat (15 Beats)": 15,
            "Hero's Journey (12 Stages)": 12,
            "Seven-Point Story Structure": 7,
            "Dan Harmon Story Circle": 8,
            "IMRaD / Doctoral Thesis Arc": 7,
        }

        tl = PlotTimelineData()
        for tmpl_name, expected_beats in expected_min_beats.items():
            returned = tl.apply_template(tmpl_name)
            self.assertIs(returned, tl)
            self.assertEqual(len(tl.columns), expected_beats, msg=f"Beat count mismatch for {tmpl_name}")
            self.assertGreaterEqual(len(tl.plotlines), 2)
            self.assertEqual(len(tl.cards), expected_beats)

    def test_scene_card_tagging_locations_backward_compat_and_multifacet_filtering(self):
        # Legacy dict (only "places", no "locations") deserializes cleanly
        legacy = SceneCard.from_dict({
            "id": "c-legacy",
            "title": "Vault Break-In",
            "places": ["Johannesburg Vault"],
            "characters": ["Dr. Maya"],
            "tags": ["Heist", "Twist"],
        })
        self.assertEqual(legacy.places, ["Johannesburg Vault"])
        self.assertEqual(legacy.locations, ["Johannesburg Vault"])

        # New dict using "locations" + custom color round-trips cleanly
        modern = SceneCard(
            title="Lab Discovery",
            description="Unexpected copy-number variant in exon 4.",
            color="#059669",
            characters=["Dr. Maya", "Prof. Nkosi"],
            locations=["Genomics Lab"],
            tags=["Breakthrough", "Exome"],
            act="Act 2",
        )
        reloaded = SceneCard.from_dict(modern.to_dict())
        self.assertEqual(reloaded.locations, ["Genomics Lab"])
        self.assertEqual(reloaded.places, ["Genomics Lab"])
        self.assertEqual(reloaded.tags, ["Breakthrough", "Exome"])
        self.assertEqual(reloaded.color, "#059669")

        # Multi-facet filtering on PlotTimelineData and live UI filter bar
        tl = PlotTimelineData()
        p_main = tl.add_plotline("Main Plot", "#2563eb")
        p_sub = tl.add_plotline("Mystery Subplot", "#7c3aed")
        c1 = tl.add_column("Beat 1")
        c2 = tl.add_column("Beat 2")

        tl.set_card(p_main.id, c1.id, legacy)
        tl.set_card(p_sub.id, c2.id, modern)

        self.assertEqual(len(tl.filter_cards(character="Dr. Maya")), 2)
        self.assertEqual(len(tl.filter_cards(character="Prof. Nkosi", tag="Exome")), 1)
        self.assertEqual(len(tl.filter_cards(location="Genomics Lab")), 1)
        self.assertEqual(len(tl.filter_cards(plotline="Mystery Subplot")), 1)
        self.assertEqual(len(tl.filter_cards(search="exon 4")), 1)

        tab = PlottrTimelineTab(data=tl)
        try:
            tab.apply_theme(True)
            tab.apply_theme(False)
            self.assertEqual(len(tab.get_visible_cards()), 2)

            vis_tag = tab.set_filters(tag="Breakthrough")
            self.assertEqual([c.title for c in vis_tag], ["Lab Discovery"])

            vis_plot = tab.set_filters(plotline="Main Plot")
            self.assertEqual([c.title for c in vis_plot], ["Vault Break-In"])

            vis_search = tab.set_filters(search="vault")
            self.assertEqual([c.title for c in vis_search], ["Vault Break-In"])

            tab.clear_filters()
            self.assertEqual(len(tab.get_visible_cards()), 2)
        finally:
            cleanup_widget(tab)

    def test_move_card_across_plotlines_and_beats_and_custom_plotline_color(self):
        tl = PlotTimelineData()
        p1 = tl.add_plotline("A-Story", "#2563eb")
        p2 = tl.add_plotline("B-Story", "#7c3aed")
        b1 = tl.add_column("Chapter 1")
        b2 = tl.add_column("Chapter 2")

        card_a = SceneCard(card_id="card-a", title="Opening Duel")
        card_b = SceneCard(card_id="card-b", title="Quiet Betrayal")
        tl.set_card(p1.id, b1.id, card_a)
        tl.set_card(p2.id, b2.id, card_b)

        # Move to empty cell
        self.assertTrue(tl.move_card("card-a", p1.id, b2.id))
        self.assertIsNone(tl.get_card(p1.id, b1.id))
        self.assertEqual(tl.get_card(p1.id, b2.id).id, "card-a")

        # Move onto occupied cell swaps cleanly so zero data is lost
        self.assertTrue(tl.move_card("card-a", p2.id, b2.id, swap=True))
        self.assertEqual(tl.get_card(p2.id, b2.id).id, "card-a")
        self.assertEqual(tl.get_card(p1.id, b2.id).id, "card-b")

        # Invalid target fails gracefully
        self.assertFalse(tl.move_card("nonexistent", p1.id, b1.id))
        self.assertFalse(tl.move_card("card-a", "bad-line", b1.id))

        # PlottrTimelineTab custom plotline color + card move UI wrapper
        tab = PlottrTimelineTab(data=tl)
        dlg = None
        try:
            self.assertTrue(tab.set_plotline_color(p2.id, "#db2777"))
            self.assertEqual(tl.get_plotline(p2.id).color, "#db2777")
            self.assertTrue(tab.move_card("card-a", p1.id, b1.id))
            self.assertEqual(tl.get_card(p1.id, b1.id).id, "card-a")

            # SceneCardDialog preserves tags, act, and color
            dlg = SceneCardDialog(SceneCard(title="Test", tags=["Arc"], act="Act 3", color="#ea580c"))
            res_card = dlg.get_card()
            self.assertEqual(res_card.tags, ["Arc"])
            self.assertEqual(res_card.act, "Act 3")
            self.assertEqual(res_card.color, "#ea580c")
        finally:
            cleanup_widget(dlg)
            cleanup_widget(tab)

    def test_series_bible_roundtrip_and_html_svg_markdown_timeline_export(self):
        tl_book1 = PlotTimelineData.create_template("Three-Act Structure")
        first_card = next(iter(tl_book1.cards.values()))
        first_card.characters = ["Amara", "Kofi"]
        first_card.locations = ["Cape Observatory"]
        first_card.tags = ["Prologue", "Signal"]

        bible = SeriesBible(series_title="Southern Skies Trilogy", description="Multi-book sci-fi saga")
        bible.add_character("Amara", role="Protagonist", description="Radio astronomer", tags=["Lead"])
        bible.add_place("Cape Observatory", description="High-altitude dish array")
        bible.add_tag("Signal", color="#0284c7", category="mystery")
        bible.add_book("Book 1: First Echo", tl_book1, order=1)
        bible.series_timeline = PlotTimelineData.create_template("Seven-Point Story Structure")

        with tempfile.TemporaryDirectory() as td:
            bible_path = os.path.join(td, "series_bible.json")
            bible.export_json(bible_path)
            self.assertTrue(os.path.isfile(bible_path))

            reloaded = SeriesBible.import_json(bible_path)
            self.assertEqual(reloaded.series_title, "Southern Skies Trilogy")
            self.assertEqual(len(reloaded.books), 1)
            self.assertTrue(any(c["name"] == "Amara" for c in reloaded.characters))
            self.assertTrue(any(c["name"] == "Kofi" for c in reloaded.characters))
            self.assertTrue(any(p["name"] == "Cape Observatory" for p in reloaded.locations))
            self.assertTrue(any(t["name"] == "Signal" for t in reloaded.tags))
            self.assertEqual(len(reloaded.series_timeline.columns), 7)

            reloaded_b1 = reloaded.get_book_timeline("Book 1: First Echo")
            self.assertIsNotNone(reloaded_b1)
            self.assertEqual(len(reloaded_b1.columns), 9)

            # Standalone HTML/SVG and Markdown outline exports
            html_path = os.path.join(td, "timeline.html")
            md_path = os.path.join(td, "outline.md")
            tl_book1.export_html_file(html_path, title="Book 1 Arc", dark=True)
            tl_book1.export_markdown_file(md_path)

            with open(html_path, "r", encoding="utf-8") as fh:
                html_str = fh.read()
            self.assertIn("<svg", html_str)
            self.assertIn("</svg>", html_str)
            self.assertIn("Amara", html_str)
            self.assertIn("Cape Observatory", html_str)

            # Verify standalone SVG parses as strict valid XML
            svg_str = tl_book1.export_timeline_svg(title="Book 1 Arc")
            svg_root = ET.fromstring(svg_str)
            self.assertTrue(svg_root.tag.endswith("svg"))

            with open(md_path, "r", encoding="utf-8") as fh:
                md_str = fh.read()
            self.assertIn("# Narrative Timeline & Plot Outline", md_str)
            self.assertIn("Amara", md_str)


class TestWordDocxPro(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_native_ooxml_track_changes_comments_footnotes_headers_margins_roundtrip(self):
        md_doc = (
            "# Clinical Validation Study\n\n"
            "The ensemble achieved {++98.4%++}{--91.0%--} sensitivity across all exons[^1].\n\n"
            "All samples underwent strict quality control [^comment: Verify cohort N=505] prior to merging.\n\n"
            "| Caller | Recall |\n"
            "| --- | --- |\n"
            "| Ensemble | 0.984 |\n\n"
            "[^1]: Validated on benchmark gold-standard reference panel.\n"
        )

        explicit_comments = [
            {
                "author": "Prof. Lombard",
                "initials": "ZL",
                "text": "Please expand the specificity discussion.",
                "anchor": "strict quality control",
            }
        ]
        explicit_revs = [
            {
                "type": "ins",
                "text": " with zero false negatives",
                "author": "Dr. Reviewer",
                "anchor": "prior to merging",
            },
            {
                "type": "del",
                "text": "obsolete baseline clause",
                "author": "Dr. Reviewer",
            },
        ]

        with tempfile.TemporaryDirectory() as td:
            out_docx = os.path.join(td, "reviewed_manuscript.docx")
            saved = DocxEngine.export_docx(
                md_doc,
                out_docx,
                title="Clinical Validation Study",
                author="Y. Wolberg",
                comments=explicit_comments,
                track_changes=explicit_revs,
                footnotes={"2": "Supplementary table S1 lists per-gene counts."},
                page_margins_in={"top": 1.0, "bottom": 1.0, "left": 1.25, "right": 0.75},
                header_text="{TITLE} — {AUTHOR}",
                footer_text="Page {PAGE} of {NUMPAGES}",
            )
            self.assertTrue(os.path.isfile(saved))

            # 1. Inspect ZIP archive for zero missing rels & valid XML parts
            with zipfile.ZipFile(saved, "r") as zf:
                names = set(zf.namelist())
                for required_part in (
                    "[Content_Types].xml",
                    "_rels/.rels",
                    "word/_rels/document.xml.rels",
                    "word/document.xml",
                    "word/styles.xml",
                    "word/comments.xml",
                    "word/footnotes.xml",
                    "word/header1.xml",
                    "word/footer1.xml",
                ):
                    self.assertIn(required_part, names)
                    # Every XML file must parse strictly with zero syntax errors
                    ET.fromstring(zf.read(required_part))

                # Verify every Relationship target in word/_rels/document.xml.rels exists in ZIP!
                rels_root = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
                for rel in rels_root:
                    target = rel.attrib["Target"]
                    resolved = f"word/{target}" if not target.startswith("/") else target.lstrip("/")
                    self.assertIn(resolved, names, msg=f"Dangling relationship target: {resolved}")

                # Verify every Override PartName in [Content_Types].xml exists in ZIP!
                ct_root = ET.fromstring(zf.read("[Content_Types].xml"))
                ct_parts = set()
                for child in ct_root:
                    if child.tag.endswith("Override"):
                        p_name = child.attrib["PartName"].lstrip("/")
                        ct_parts.add(p_name)
                        self.assertIn(p_name, names, msg=f"Dangling Content_Types override: {p_name}")
                self.assertIn("word/comments.xml", ct_parts)
                self.assertIn("word/footnotes.xml", ct_parts)
                self.assertIn("word/header1.xml", ct_parts)
                self.assertIn("word/footer1.xml", ct_parts)

                # Verify native OOXML tags inside word/document.xml
                doc_xml_str = zf.read("word/document.xml").decode("utf-8")
                self.assertIn("<w:ins ", doc_xml_str)
                self.assertIn("<w:del ", doc_xml_str)
                self.assertIn("<w:delText ", doc_xml_str)
                self.assertIn("<w:commentRangeStart ", doc_xml_str)
                self.assertIn("<w:commentRangeEnd ", doc_xml_str)
                self.assertIn("<w:commentReference ", doc_xml_str)
                self.assertIn("<w:footnoteReference ", doc_xml_str)
                self.assertIn("<w:headerReference ", doc_xml_str)
                self.assertIn("<w:footerReference ", doc_xml_str)

            # 2. Verify python-docx opens it cleanly with zero errors when available
            if DocxEngine.is_available():
                import docx as pydocx
                opened = pydocx.Document(saved)
                self.assertEqual(len(opened.tables), 1)
                self.assertGreater(len(opened.paragraphs), 2)

            # 3. Verify extract_docx_comments_and_revisions round-trips everything accurately
            extracted = DocxEngine.extract_docx_comments_and_revisions(saved)
            self.assertEqual(len(extracted["comments"]), 2)
            comment_texts = [c["text"] for c in extracted["comments"]]
            self.assertIn("Please expand the specificity discussion.", comment_texts)
            self.assertIn("Verify cohort N=505", comment_texts)
            anchored = [c for c in extracted["comments"] if c["author"] == "Prof. Lombard"][0]
            self.assertIn("strict quality control", anchored["anchor_text"])

            ins_texts = [r["text"] for r in extracted["insertions"]]
            del_texts = [r["text"] for r in extracted["deletions"]]
            self.assertIn("98.4%", ins_texts)
            self.assertIn(" with zero false negatives", ins_texts)
            self.assertIn("91.0%", del_texts)
            self.assertIn("obsolete baseline clause", del_texts)

            self.assertEqual(len(extracted["footnotes"]), 2)
            self.assertTrue(any("gold-standard" in v for v in extracted["footnotes"].values()))
            self.assertTrue(any("Supplementary table S1" in v for v in extracted["footnotes"].values()))

            self.assertTrue(any("Clinical Validation Study" in h for h in extracted["headers"]))
            self.assertTrue(any("Page" in f for f in extracted["footers"]))
            self.assertAlmostEqual(extracted["page_margins_in"]["left"], 1.25, places=2)
            self.assertAlmostEqual(extracted["page_margins_in"]["right"], 0.75, places=2)

    def test_docx_editor_wysiwyg_toggle_formatting_and_page_setup_bar(self):
        # 1. Bidirectional HTML <-> Markdown conversion
        src_md = (
            "# Methods Overview\n\n"
            "This study applies **CatBoost** with *GroupKFold* and __calibrated__ scores.\n\n"
            "- Step one\n"
            "- Step two\n\n"
            "> Key methodological assumption."
        )
        wysiwyg_html = markdown_to_wysiwyg_html(src_md)
        self.assertIn("<h1>Methods Overview</h1>", wysiwyg_html)
        self.assertIn("<b>CatBoost</b>", wysiwyg_html)
        self.assertIn("<i>GroupKFold</i>", wysiwyg_html)
        self.assertIn("<u>calibrated</u>", wysiwyg_html)

        roundtrip_md = wysiwyg_html_to_markdown(wysiwyg_html)
        self.assertIn("# Methods Overview", roundtrip_md)
        self.assertIn("**CatBoost**", roundtrip_md)
        self.assertIn("*GroupKFold*", roundtrip_md)
        self.assertIn("__calibrated__", roundtrip_md)
        self.assertIn("- Step one", roundtrip_md)
        self.assertIn("> Key methodological assumption.", roundtrip_md)

        # 2. DocxEditorTab WYSIWYG mode toggle, rich-text formatting & page setup bar
        tab = DocxEditorTab()
        try:
            tab.set_text(src_md)
            self.assertEqual(tab.get_edit_mode(), "Markdown Source")
            self.assertFalse(tab.is_wysiwyg_mode())

            tab.set_edit_mode("WYSIWYG Rich Text")
            self.assertTrue(tab.is_wysiwyg_mode())
            self.assertIn("Methods Overview", tab.get_text())
            self.assertIn("#ffffff", tab.editor.styleSheet())

            # Rich-text formatting calls work cleanly headless & in real Qt6
            tab._wrap_selection("**", "**")
            tab._wrap_selection("*", "*")
            tab._wrap_selection("__", "__")
            tab.set_paragraph_alignment("center")
            tab.set_text_color("#1e3a8a")
            tab._apply_style("Heading 2")

            # Toggle back to Markdown Source preserves prose cleanly
            tab.set_edit_mode("Markdown Source")
            self.assertFalse(tab.is_wysiwyg_mode())
            self.assertIn("Methods Overview", tab.get_text())
            self.assertIn("**CatBoost**", tab.get_text())

            # Header/Footer/Margins bar + WordPreviewRenderer integration
            tab.set_header_text("{TITLE} — Draft")
            tab.set_footer_text("Page {PAGE} of {NUMPAGES}")
            tab.set_page_margins({"top": 0.75, "bottom": 0.75, "left": 1.25, "right": 1.25})
            self.assertEqual(tab.get_header_text(), "{TITLE} — Draft")
            self.assertEqual(tab.get_footer_text(), "Page {PAGE} of {NUMPAGES}")
            self.assertAlmostEqual(tab.get_page_margins()["left"], 1.25)

            preview_html = WordPreviewRenderer.render(
                src_md,
                title="Thesis Ch4",
                header_text=tab.get_header_text(),
                footer_text=tab.get_footer_text(),
                page_margins_in=tab.get_page_margins(),
            )
            self.assertIn("Thesis Ch4 — Draft", preview_html)
            self.assertIn("Page 1 of 1", preview_html)

            # Dark/Light theme toggle stays safe with new page setup bar
            tab.apply_theme(True)
            tab.apply_theme(False)
        finally:
            cleanup_widget(tab)


class TestEpub3AndFountain(unittest.TestCase):
    def test_epub3_zip_compliance_styles_dropcaps_frontmatter_backmatter_and_cover(self):
        chapters = [
            {
                "title": "The First Signal",
                "subtitle": "Johannesburg, 2027",
                "epigraph": "Every genome keeps its own archive.",
                "content": (
                    "Across the silent sequencing hall, the terminal chimed with a **rare** variant.\n\n"
                    "***\n\n"
                    "Hours later, *Dr. Maya* verified the breakpoints in `chr17:43044295`."
                ),
            },
            {
                "title": "Convergence",
                "content": "Two independent cohorts converged on the exact same deletion.",
            },
        ]

        with tempfile.TemporaryDirectory() as td:
            for style_name in ("classic", "modern", "minimal", "academic"):
                self.assertIn(style_name, EPUB_CHAPTER_STYLES)
                epub_path = os.path.join(td, f"book_{style_name}.epub")
                saved = Epub3Exporter.export_epub(
                    chapters,
                    epub_path,
                    title="Signals in the Exome",
                    subtitle="A Genomic Monograph",
                    author="Y. A. Wolberg",
                    style=style_name,
                    drop_caps=True,
                    scene_break="❦",
                    frontmatter={
                        "title_page": True,
                        "copyright": True,
                        "dedication": "For every curious reader.",
                    },
                    backmatter={
                        "acknowledgments": "Grateful thanks to colleagues and supervisors.",
                        "about_author": "Researcher in bioinformatics and human genetics.",
                    },
                    cover_png="auto",
                )
                self.assertTrue(os.path.isfile(saved))

                with zipfile.ZipFile(saved, "r") as zf:
                    infos = zf.infolist()
                    # OCF 3.2 mandatory rule: mimetype MUST be first entry and uncompressed (ZIP_STORED)
                    self.assertEqual(infos[0].filename, "mimetype")
                    self.assertEqual(infos[0].compress_type, zipfile.ZIP_STORED)
                    self.assertEqual(zf.read("mimetype"), b"application/epub+zip")

                    names = set(zf.namelist())
                    expected_members = [
                        "META-INF/container.xml",
                        "OEBPS/content.opf",
                        "OEBPS/nav.xhtml",
                        "OEBPS/toc.ncx",
                        "OEBPS/styles.css",
                        "OEBPS/images/cover.png",
                        "OEBPS/cover.xhtml",
                        "OEBPS/front_title.xhtml",
                        "OEBPS/front_copyright.xhtml",
                        "OEBPS/front_dedication.xhtml",
                        "OEBPS/chapter_001.xhtml",
                        "OEBPS/chapter_002.xhtml",
                        "OEBPS/back_acknowledgments.xhtml",
                        "OEBPS/back_about_author.xhtml",
                    ]
                    for m in expected_members:
                        self.assertIn(m, names)

                    # Strict XML well-formedness across every XML/XHTML/OPF/NCX part
                    for m in names:
                        if m.endswith((".xml", ".opf", ".xhtml", ".ncx")):
                            ET.fromstring(zf.read(m))

                    # Verify cover PNG header magic bytes
                    self.assertTrue(zf.read("OEBPS/images/cover.png").startswith(b"\x89PNG\r\n\x1a\n"))

                    # Verify ornamental drop cap, scene break glyph, frontmatter & backmatter content
                    ch1_xhtml = zf.read("OEBPS/chapter_001.xhtml").decode("utf-8")
                    self.assertIn('class="dropcap">A</span>', ch1_xhtml)
                    self.assertIn('class="scene-break"', ch1_xhtml)
                    self.assertIn("❦", ch1_xhtml)
                    self.assertIn("Every genome keeps its own archive.", ch1_xhtml)

                    css = zf.read("OEBPS/styles.css").decode("utf-8")
                    self.assertIn(".dropcap", css)

                    ded_xhtml = zf.read("OEBPS/front_dedication.xhtml").decode("utf-8")
                    self.assertIn("For every curious reader.", ded_xhtml)
                    about_xhtml = zf.read("OEBPS/back_about_author.xhtml").decode("utf-8")
                    self.assertIn("bioinformatics and human genetics", about_xhtml)

    def test_all_four_book_device_previewers(self):
        chapters = [("Chapter One", "It was a bright cold day in April.\n\n— ◆ —\n\nThe clocks struck thirteen.")]
        for dev in ("paperback_6x9", "kindle", "tablet", "phone"):
            self.assertIn(dev, BOOK_DEVICE_PROFILES)
            html_out = render_book_device_preview_html(
                chapters,
                device=dev,
                style="classic",
                title="Preview Book",
                author="Author Name",
                scene_break="— ◆ —",
            )
            self.assertIn(f"device-{dev}", html_out)
            self.assertIn("Chapter One", html_out)
            self.assertIn('class="dropcap">I</span>', html_out)
            self.assertIn("— ◆ —", html_out)

        with self.assertRaises(ValueError):
            render_book_device_preview_html(chapters, device="unknown_device")

    def test_fountain_parser_html_preview_and_pdf_export_readable_by_pypdf(self):
        fountain_script = (
            "Title: THE SIGNAL AT DAWN\n"
            "Credit: Written by\n"
            "Author: Y. A. Wolberg\n"
            "Draft date: 2026-12-22\n"
            "Contact: script@example.org\n\n"
            "# Act I\n"
            "= Opening discovery in the observatory.\n\n"
            "[[Remember to verify telescope sound effects]]\n\n"
            "INT. OBSERVATORY CONTROL ROOM - NIGHT #1#\n\n"
            "Blue monitor light washes over racks of humming servers.\n\n"
            "MAYA\n"
            "(leaning closer)\n"
            "Look at the waveform. That is not terrestrial noise.\n\n"
            "KOFI ^\n"
            "It's repeating every forty-two seconds!\n\n"
            "CUT TO:\n\n"
            "EXT. KAROO DESERT - DAWN\n\n"
            "Sixty-four white radio dishes tilt toward the horizon in unison.\n\n"
            "> THE END <\n"
        )

        doc = FountainParser.parse(fountain_script)

        # 1. AST verification across all Fountain element types
        self.assertEqual(doc.title_page["title"], "THE SIGNAL AT DAWN")
        self.assertEqual(doc.title_page["author"], "Y. A. Wolberg")
        self.assertEqual(len(doc.sections), 1)
        self.assertEqual(doc.sections[0].text, "Act I")
        self.assertEqual(len(doc.synopses), 1)
        self.assertIn("observatory", doc.synopses[0].text)
        self.assertIn("Remember to verify telescope sound effects", doc.notes)

        el_types = [e.type for e in doc.elements]
        self.assertIn("scene_heading", el_types)
        self.assertIn("action", el_types)
        self.assertIn("dual_dialogue", el_types)
        self.assertIn("transition", el_types)
        self.assertIn("centered", el_types)

        headings = [e for e in doc.elements if e.type == "scene_heading"]
        self.assertEqual(len(headings), 2)
        self.assertEqual(headings[0].scene_number, "1")
        self.assertIn("OBSERVATORY CONTROL ROOM", headings[0].text)

        dual = [e for e in doc.elements if e.type == "dual_dialogue"][0]
        self.assertEqual(dual.left[0].text, "MAYA")
        self.assertEqual(dual.left[1].type, "parenthetical")
        self.assertEqual(dual.right[0].text, "KOFI")
        self.assertIn("forty-two seconds", dual.right[1].text)

        # 2. Formatted HTML preview verification
        html_preview = FountainExporter.export_html(doc)
        self.assertIn("THE SIGNAL AT DAWN", html_preview)
        self.assertIn("dual-dialogue", html_preview)
        self.assertIn("CUT TO:", html_preview)
        self.assertIn("THE END", html_preview)

        # 3. Pure-Python PDF-1.4 Courier 12pt export verified with pypdf.PdfReader
        with tempfile.TemporaryDirectory() as td:
            pdf_path = os.path.join(td, "signal_at_dawn.pdf")
            saved_pdf = FountainExporter.export_screenplay_pdf(doc, pdf_path, include_title_page=True)
            self.assertTrue(os.path.isfile(saved_pdf))

            reader = PdfReader(saved_pdf)
            # Page 1 = Title Page, Page 2 = Script Page 1
            self.assertGreaterEqual(len(reader.pages), 2)

            tp_text = reader.pages[0].extract_text() or ""
            self.assertIn("THE SIGNAL AT DAWN", tp_text)
            self.assertIn("Y. A. Wolberg", tp_text)

            script_text = "\n".join((p.extract_text() or "") for p in reader.pages[1:])
            normalized_script = re.sub(r"\s+", " ", script_text)
            self.assertIn("INT. OBSERVATORY CONTROL ROOM - NIGHT", normalized_script)
            self.assertIn("MAYA", normalized_script)
            self.assertIn("(leaning closer)", normalized_script)
            self.assertIn("not terrestrial noise", normalized_script)
            self.assertIn("KOFI", normalized_script)
            self.assertIn("forty-two seconds", normalized_script)
            self.assertIn("CUT TO:", normalized_script)
            self.assertIn("EXT. KAROO DESERT - DAWN", normalized_script)
            self.assertIn("THE END", normalized_script)

            # Page count estimation works for multi-page scripts too
            long_script = "\n\n".join(
                f"INT. ROOM {i} - DAY\n\nAction description line for scene {i}.\n\nSPEAKER\nDialogue line number {i}."
                for i in range(1, 35)
            )
            est_pages = FountainExporter.estimate_page_count(long_script)
            self.assertGreaterEqual(est_pages, 3)


if __name__ == "__main__":
    unittest.main()
