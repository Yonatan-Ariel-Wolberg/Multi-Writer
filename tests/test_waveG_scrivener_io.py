"""
Wave G Comprehensive Regression Suite — Native Scrivener 2/3 (`.scriv` / `.scrivx` + RTF)
Importer, Exporter, Pure-Python RTF <-> Markdown Engine & Suite Menu/Palette Wiring.

Covers every Wave G deliverable:
  1. Pure-Python RTF <-> Markdown converter (`rtf_to_markdown`, `markdown_to_rtf`):
     - Nested `{...}` brace groups with state-stack push/pop
     - Destination & metadata group skipping (`\\fonttbl`, `\\colortbl`,
       `\\*\\expandedcolortbl`, `\\stylesheet`, `\\info`, `\\header`, `\\footer`, `\\*\\...`)
     - `\\'xx` cp1252/latin-1 hex escapes (`é`, `—`, `–`, curly quotes, `±`, `€`)
     - `\\uN?` Unicode codepoints including positive BMP (`α`), negative signed
       16-bit values (`ﬀ`), UTF-16 surrogate pairs (`🧬`), and `\\ucN` skip counts
     - `\\par`, `\\line`, Cocoa `\\\\\\n`, `\\tab`, `\\b`/`\\b0`, `\\i`/`\\i0`,
       `\\emdash`, `\\endash`, `\\lquote`, `\\rquote`, `\\ldblquote`, `\\rdblquote`
     - Round-trip fidelity for headings, bold, italic, bold+italic, inline code,
       blockquotes, bullet/ordered lists, multiple paragraphs, and Unicode (`é`, `—`, `±`, `α`)
  2. Scrivener 3 UUID `.scriv` full export -> fresh `MultiWriterProject` import round-trip:
     - Nested `Manuscript` -> `Part` -> `Chapter` -> `Scene` hierarchy
     - `Research` and `Trash` top-level folders with children
     - Exact prose text, synopses, notes, labels, statuses, word targets, and project title
     - Valid `.scrivx` XML, `Files/Data/<UUID>/{content.rtf,synopsis.txt,notes.rtf}`,
       and `Settings/ui-common.xml` written atomically
     - Strictly read-only behavior on source project during export
  3. Scrivener 2 numeric-ID `.scriv` bundle import (`Files/Docs/3.rtf`,
     `3_synopsis.txt`, `3_notes.rtf`) with `<LabelSettings>`, `<StatusSettings>`,
     word targets, and RTF decoding.
  4. Strict `os.path.realpath` security containment & XML hardening:
     - Hostile `.scrivx` UUID (`../../etc/passwd`) rejected with `SecurityError`
     - Hostile Scrivener 2 numeric ID (`../../etc/passwd`) rejected with `SecurityError`
     - Symlink escape inside `Files/Data/<UUID>` or `content.rtf` rejected with `SecurityError`
     - XXE / `<!DOCTYPE` / `<!ENTITY` payload in `.scrivx` rejected with `SecurityError`
  5. `SuiteTabsMixin` File menu & Command Palette wiring (`Import Scrivener (.scriv)...`,
     `Export Scrivener (.scriv)...`) preserving ALL Wave F Slide/Notebook/SQL/XLSX/IPYNB
     wiring intact without touching `main_window.py`.
  6. AST static hygiene check guaranteeing ZERO silent `except ...: pass` handlers across
     all 3 owned files.
"""

from __future__ import annotations

import ast
import os
import pathlib
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.project import MultiWriterProject
from multi_writer.core.scrivener_io import (
    ScrivenerExporter,
    ScrivenerImporter,
    markdown_to_rtf,
    rtf_to_markdown,
)
from multi_writer.core.security import SecurityError
from tests.qt_test_helpers import cleanup_mainwindow, ensure_qapplication


class TestRtfMarkdownConverter(unittest.TestCase):
    """Tests lossless pure-Python RTF 1.x <-> Markdown conversion."""

    def test_markdown_to_rtf_and_back_roundtrip_rich_formatting_and_unicode(self):
        source_md = (
            "# Chapter 1: Café & Resonance\n\n"
            "The signal shifted **rapidly** with *unexpected* precision — measured at α ± 0.05.\n\n"
            "Inspect `gene_locus_42` alongside ***critical*** markers and snake_case_token.\n\n"
            "> \"Remember the résumé,\" Elena murmured — calm yet resolute.\n\n"
            "- First observation with **bold** detail\n"
            "- Second observation with *italic* note and é / ﬀ / 🧬\n\n"
            "## Closing Section\n\n"
            "Final paragraph after multiple blocks."
        )

        rtf = markdown_to_rtf(source_md)
        self.assertTrue(rtf.startswith("{\\rtf1\\ansi\\ansicpg1252\\cocoartf"))
        self.assertIn("\\fonttbl", rtf)
        self.assertIn("\\colortbl", rtf)
        self.assertIn("{\\*\\expandedcolortbl", rtf)
        self.assertIn("\\u233?", rtf)    # é
        self.assertIn("\\u8212?", rtf)   # —
        self.assertIn("\\u177?", rtf)    # ±
        self.assertIn("\\u945?", rtf)    # α
        self.assertIn("\\u-1280?", rtf)  # ﬀ (signed 16-bit: 0xFB00 - 65536 = -1280)

        recovered = rtf_to_markdown(rtf)
        self.assertEqual(recovered, source_md)

    def test_rtf_parser_skips_destinations_and_decodes_hex_unicode_uc_and_symbols(self):
        raw_rtf = (
            "{\\rtf1\\ansi\\ansicpg1252\\cocoartf2709\n"
            "{\\fonttbl{\\f0\\fnil\\fcharset0 Times New Roman;}{\\f1\\fmodern Courier New;}}\n"
            "{\\colortbl;\\red255\\green255\\blue255;\\red0\\green0\\blue0;}\n"
            "{\\*\\expandedcolortbl;;\\cssrgb\\c0\\c0\\c0;}\n"
            "{\\stylesheet{\\s0 Normal;}{\\s1 Heading 1;}}\n"
            "{\\info{\\title Hidden Metadata Title}{\\author Hidden Author}}\n"
            "{\\header Running Header Should Vanish}\n"
            "{\\footer Page 99 Footer Should Vanish}\n"
            "{\\*\\generator Custom Generator 1.0;}\n"
            "\\pard\\plain\\uc1\n"
            "Caf\\'e9 \\emdash  a\\endash b, \\lquote hi\\rquote  and \\ldblquote hello\\rdblquote !\n"
            "\\par\n"
            "Nested {\\b bold \\i both\\i0  still-bold} normal \\b toggled \\b0 end.\n"
            "\\par\n"
            "Symbols: \\'b10.02, \\u945? Greek, negative \\u-1280? ligature, "
            "{\\uc0\\u946 }zero-skip, {\\uc2\\u8212--}two-skip, "
            "hex-skip \\u233\\'3fok, astral \\u-10178?\\u-8724?.\n"
            "\\par\n"
            "Line one\\line Line two\\tab tabbed \\{braces\\} and \\\\slash.\n"
            "\\\n"
            "Cocoa newline paragraph.\n"
            "}"
        )

        md = rtf_to_markdown(raw_rtf)

        # Metadata destinations must be 100% absent
        for forbidden in (
            "Times New Roman",
            "Courier New",
            "Hidden Metadata Title",
            "Hidden Author",
            "Running Header",
            "Page 99 Footer",
            "Custom Generator",
            "cssrgb",
            "expandedcolortbl",
        ):
            self.assertNotIn(forbidden, md)

        # Decoded escapes & formatting
        self.assertIn("Café — a–b, \u2018hi\u2019 and \u201chello\u201d!", md)
        self.assertIn("Nested **bold** ***both*** **still-bold** normal **toggled** end.", md)
        self.assertIn("±0.02", md)
        self.assertIn("α Greek", md)
        self.assertIn("negative ﬀ ligature", md)
        self.assertIn("βzero-skip", md)
        self.assertIn("—two-skip", md)
        self.assertIn("hex-skip éok", md)
        self.assertIn("astral 🧬.", md)
        self.assertIn("Line one\nLine two\ttabbed {braces} and \\slash.", md)
        self.assertIn("Cocoa newline paragraph.", md)

        # Multiple paragraphs separated cleanly by blank lines
        paragraphs = md.split("\n\n")
        self.assertEqual(len(paragraphs), 5)

    def test_rtf_whitespace_only_formatting_and_plain_text_passthrough(self):
        self.assertEqual(rtf_to_markdown(""), "")
        self.assertEqual(rtf_to_markdown("Plain text\r\nline 2"), "Plain text\nline 2")
        rtf_ws = "{\\rtf1\\ansi\\pard Hello {\\b  }world \\b bold \\b0 today.\\par}"
        md = rtf_to_markdown(rtf_ws)
        self.assertNotIn("** **", md)
        self.assertEqual(md, "Hello  world **bold** today.")

        # Binary \binN payload (4 raw bytes: `{}}x`) must not corrupt outer group parsing
        rtf_bin = "{\\rtf1\\ansi{\\pict\\bin4{}}x}Visible after binary.\\par}"
        self.assertEqual(rtf_to_markdown(rtf_bin), "Visible after binary.")


class TestScrivener3RoundTrip(unittest.TestCase):
    """Tests full Scrivener 3 UUID `.scriv` export -> fresh `MultiWriterProject` import round-trip."""

    def test_scrivener3_full_hierarchy_prose_metadata_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="mw_scriv3_rt_") as tmp:
            src_dir = os.path.join(tmp, "src_project")
            scriv_dir = os.path.join(tmp, "Exported_Novel.scriv")
            dst_dir = os.path.join(tmp, "dst_project")

            # Build rich MultiWriterProject with Part -> Chapter -> Scene, Research, Trash
            src = MultiWriterProject(src_dir)
            src.initialize_new(title="The Archive Protocol: Vol. I", template="empty")
            src.author = "Yonatan Ariel Wolberg"

            manuscript = src.add_item("Manuscript", item_type="folder")
            part1 = src.add_item(
                "Part I — Origins",
                item_type="folder",
                parent_id=manuscript.id,
                synopsis="Opening movement establishing the discovery.",
            )
            part1.label = "Part"
            part1.status = "In Progress"
            part1.notes = "Keep pacing crisp across **Part I**."

            ch1 = src.add_item(
                "Chapter 1: First Contact",
                item_type="folder",
                parent_id=part1.id,
                synopsis="The anomaly appears in the sequencing trace.",
            )
            ch1.label = "Chapter"
            ch1.status = "First Draft"

            sc1_prose = (
                "# Scene 1: Midnight Trace\n\n"
                "Dr. Moreau leaned closer — the **coverage ratio** deviated by *α ± 0.05* across `chr22q11`.\n\n"
                "> \"Check the café backup logs before dawn.\"\n\n"
                "- Confirm exon depth\n"
                "- Cross-check trio inheritance"
            )
            sc1 = src.add_item(
                "Scene 1 - Midnight Trace",
                item_type="text",
                parent_id=ch1.id,
                synopsis="Elena spots a recurrent deletion in the midnight run.",
                target_words=1850,
            )
            sc1.label = "Scene"
            sc1.status = "Revised"
            sc1.notes = "Verify **exon 4** coordinates — cite *control cohort* α."
            src.save_text(sc1.id, sc1_prose)

            sc2_prose = "Dawn arrived over Johannesburg with quiet certainty.\n\nThe validation run succeeded."
            sc2 = src.add_item(
                "Scene 2 - Validation",
                item_type="text",
                parent_id=ch1.id,
                synopsis="Orthogonal confirmation closes the chapter.",
                target_words=2400,
            )
            sc2.label = "Custom_Milestone"
            sc2.status = "Final"
            sc2.notes = "Ready for supervisor sign-off."
            src.save_text(sc2.id, sc2_prose)

            research = src.add_item("Research", item_type="folder")
            field_note = src.add_item(
                "Laboratory Field Notes",
                item_type="research",
                parent_id=research.id,
                synopsis="Reference parameters for capture kit.",
                target_words=500,
            )
            field_note.label = "Note"
            field_note.status = "To Do"
            src.save_text(field_note.id, "Hybrid capture kit notes: **600x** mean depth.")

            trash = src.add_item("Trash", item_type="trash")
            cut_scene = src.add_item(
                "Cut Prologue",
                item_type="text",
                parent_id=trash.id,
                synopsis="Unused opening scene.",
            )
            src.save_text(cut_scene.id, "Discarded draft text.")

            src.save(force=True)
            src._dirty = False

            # Export to Scrivener 3 `.scriv` bundle
            exp_summary = ScrivenerExporter.export_scriv(src, scriv_dir)
            self.assertFalse(src._dirty, "ScrivenerExporter.export_scriv must be read-only on project")
            self.assertEqual(exp_summary["format_version"], "Scrivener 3")
            self.assertEqual(exp_summary["folders"], 5)   # Manuscript, Part I, Chapter 1, Research, Trash
            self.assertEqual(exp_summary["scenes"], 4)    # Scene 1, Scene 2, Field Notes, Cut Prologue
            self.assertEqual(exp_summary["exported_items"], 9)
            self.assertTrue(os.path.isfile(exp_summary["scrivx_path"]))
            self.assertTrue(os.path.isfile(os.path.join(scriv_dir, "Settings", "ui-common.xml")))

            # Validate exported XML structure & Scrivener 3 UUID Files/Data layout
            scrivx_root = ET.parse(exp_summary["scrivx_path"]).getroot()
            self.assertEqual(scrivx_root.tag, "ScrivenerProject")
            self.assertEqual(scrivx_root.attrib.get("Version"), "2.0")
            binder_roots = scrivx_root.findall("./Binder/BinderItem")
            self.assertEqual(
                [el.attrib.get("Type") for el in binder_roots],
                ["DraftFolder", "ResearchFolder", "TrashFolder"],
            )
            ET.parse(os.path.join(scriv_dir, "Settings", "ui-common.xml"))

            # Verify content.rtf, synopsis.txt, notes.rtf exist for Scene 1
            sc1_uuid = sc1.id.upper()
            sc1_data_dir = os.path.join(scriv_dir, "Files", "Data", sc1_uuid)
            self.assertTrue(os.path.isfile(os.path.join(sc1_data_dir, "content.rtf")))
            self.assertTrue(os.path.isfile(os.path.join(sc1_data_dir, "synopsis.txt")))
            self.assertTrue(os.path.isfile(os.path.join(sc1_data_dir, "notes.rtf")))
            with open(os.path.join(sc1_data_dir, "content.rtf"), "r", encoding="utf-8") as fh:
                self.assertTrue(fh.read().startswith("{\\rtf1\\ansi\\ansicpg1252\\cocoartf"))

            src.release_lock()

            # Import into a completely fresh MultiWriterProject
            dst = MultiWriterProject(dst_dir)
            dst.initialize_new(title="Imported Scrivener Project", template="empty")
            imp_summary = ScrivenerImporter.import_scriv(scriv_dir, dst)
            self.assertEqual(imp_summary["format_version"], "Scrivener 3")
            self.assertEqual(imp_summary["title"], "The Archive Protocol: Vol. I")
            self.assertEqual(imp_summary["folders"], 5)
            self.assertEqual(imp_summary["scenes"], 4)
            self.assertEqual(imp_summary["imported_items"], 9)
            self.assertEqual(imp_summary["warnings"], [])
            dst.release_lock()

            # Reload from disk to prove atomic project.save() persisted EVERY field
            reloaded = MultiWriterProject(dst_dir)
            reloaded.load()
            try:
                self.assertEqual(reloaded.title, "The Archive Protocol: Vol. I")
                self.assertEqual(reloaded.author, "Yonatan Ariel Wolberg")

                root_items = [reloaded.items[rid] for rid in reloaded.root_item_ids]
                self.assertEqual([r.title for r in root_items], ["Manuscript", "Research", "Trash"])
                self.assertEqual([r.type for r in root_items], ["folder", "folder", "trash"])

                # Verify nested Manuscript -> Part I -> Chapter 1 -> Scene 1 & Scene 2
                ms_item, res_item, trash_item = root_items
                self.assertEqual(len(ms_item.children), 1)
                imp_part1 = reloaded.items[ms_item.children[0]]
                self.assertEqual(imp_part1.title, "Part I — Origins")
                self.assertEqual(imp_part1.label, "Part")
                self.assertEqual(imp_part1.status, "In Progress")
                self.assertEqual(imp_part1.synopsis, "Opening movement establishing the discovery.")
                self.assertEqual(imp_part1.notes, "Keep pacing crisp across **Part I**.")

                self.assertEqual(len(imp_part1.children), 1)
                imp_ch1 = reloaded.items[imp_part1.children[0]]
                self.assertEqual(imp_ch1.title, "Chapter 1: First Contact")
                self.assertEqual(imp_ch1.label, "Chapter")
                self.assertEqual(imp_ch1.status, "First Draft")
                self.assertEqual(len(imp_ch1.children), 2)

                imp_sc1 = reloaded.items[imp_ch1.children[0]]
                self.assertEqual(imp_sc1.title, "Scene 1 - Midnight Trace")
                self.assertEqual(imp_sc1.type, "text")
                self.assertEqual(imp_sc1.label, "Scene")
                self.assertEqual(imp_sc1.status, "Revised")
                self.assertEqual(imp_sc1.target_words, 1850)
                self.assertEqual(imp_sc1.synopsis, "Elena spots a recurrent deletion in the midnight run.")
                self.assertEqual(imp_sc1.notes, "Verify **exon 4** coordinates — cite *control cohort* α.")
                self.assertEqual(reloaded.get_text(imp_sc1.id), sc1_prose)

                imp_sc2 = reloaded.items[imp_ch1.children[1]]
                self.assertEqual(imp_sc2.title, "Scene 2 - Validation")
                self.assertEqual(imp_sc2.label, "Custom_Milestone")
                self.assertEqual(imp_sc2.status, "Final")
                self.assertEqual(imp_sc2.target_words, 2400)
                self.assertEqual(imp_sc2.notes, "Ready for supervisor sign-off.")
                self.assertEqual(reloaded.get_text(imp_sc2.id), sc2_prose)

                # Research & Trash children preserved
                self.assertEqual(len(res_item.children), 1)
                imp_fn = reloaded.items[res_item.children[0]]
                self.assertEqual(imp_fn.title, "Laboratory Field Notes")
                self.assertEqual(imp_fn.type, "research")
                self.assertEqual(imp_fn.target_words, 500)
                self.assertEqual(reloaded.get_text(imp_fn.id), "Hybrid capture kit notes: **600x** mean depth.")

                self.assertEqual(len(trash_item.children), 1)
                imp_cut = reloaded.items[trash_item.children[0]]
                self.assertEqual(imp_cut.title, "Cut Prologue")
                self.assertEqual(reloaded.get_text(imp_cut.id), "Discarded draft text.")
                self.assertTrue(reloaded.is_in_trash(imp_cut.id))
            finally:
                reloaded.release_lock()


class TestScrivener2Import(unittest.TestCase):
    """Tests legacy Scrivener 2 numeric-ID `.scriv` bundle import (`Files/Docs/<ID>.rtf`)."""

    def test_scrivener2_numeric_id_bundle_import(self):
        with tempfile.TemporaryDirectory(prefix="mw_scriv2_") as tmp:
            scriv2_dir = os.path.join(tmp, "Legacy_Thesis.scriv")
            docs_dir = os.path.join(scriv2_dir, "Files", "Docs")
            os.makedirs(docs_dir, exist_ok=True)

            scrivx_xml = """<?xml version="1.0" encoding="UTF-8"?>
<ScrivenerProject Version="1.0" Creator="SCRMAC-2.9">
  <Binder>
    <BinderItem ID="1" Type="DraftFolder">
      <Title>Draft</Title>
      <Children>
        <BinderItem ID="2" Type="Folder">
          <Title>Chapter One</Title>
          <MetaData>
            <LabelID>1</LabelID>
            <StatusID>2</StatusID>
          </MetaData>
          <Children>
            <BinderItem ID="3" Type="Text">
              <Title>Opening Scene</Title>
              <MetaData>
                <LabelID>2</LabelID>
                <StatusID>3</StatusID>
                <Target CountType="Words">1200</Target>
              </MetaData>
            </BinderItem>
          </Children>
        </BinderItem>
      </Children>
    </BinderItem>
    <BinderItem ID="4" Type="ResearchFolder">
      <Title>Research</Title>
    </BinderItem>
    <BinderItem ID="5" Type="TrashFolder">
      <Title>Trash</Title>
    </BinderItem>
  </Binder>
  <LabelSettings>
    <Labels>
      <Label ID="-1">No Label</Label>
      <Label ID="1">Chapter</Label>
      <Label ID="2">Scene</Label>
    </Labels>
  </LabelSettings>
  <StatusSettings>
    <StatusItems>
      <Status ID="-1">No Status</Status>
      <Status ID="1">To Do</Status>
      <Status ID="2">First Draft</Status>
      <Status ID="3">Revised</Status>
    </StatusItems>
  </StatusSettings>
</ScrivenerProject>
"""
            with open(os.path.join(scriv2_dir, "Legacy_Thesis.scrivx"), "w", encoding="utf-8") as fh:
                fh.write(scrivx_xml)

            scene3_rtf = (
                "{\\rtf1\\ansi\\ansicpg1252\\cocoartf1504\n"
                "{\\fonttbl\\f0\\froman\\fcharset0 Palatino;}\n"
                "{\\colortbl;\\red255\\green255\\blue255;}\n"
                "{\\*\\expandedcolortbl;;}\n"
                "\\pard\\plain\\uc1\n"
                "The caf\\'e9 glowed \\emdash  {\\b vivid} and {\\i quiet}, \\u945? \\'b1 0.1.\n"
                "\\par\n"
                "Second legacy paragraph.\n"
                "}"
            )
            notes3_rtf = (
                "{\\rtf1\\ansi\\ansicpg1252\n"
                "{\\fonttbl\\f0\\fnil Helvetica;}\n"
                "\\pard Check {\\b archival} citation.\\par}"
            )
            with open(os.path.join(docs_dir, "3.rtf"), "w", encoding="utf-8") as fh:
                fh.write(scene3_rtf)
            with open(os.path.join(docs_dir, "3_synopsis.txt"), "w", encoding="utf-8") as fh:
                fh.write("Legacy Scrivener 2 synopsis text.")
            with open(os.path.join(docs_dir, "3_notes.rtf"), "w", encoding="utf-8") as fh:
                fh.write(notes3_rtf)

            dst_dir = os.path.join(tmp, "imported_s2")
            proj = MultiWriterProject(dst_dir)
            proj.initialize_new(title="Untitled Project", template="empty")
            try:
                summary = ScrivenerImporter.import_scriv(scriv2_dir, proj)
                self.assertEqual(summary["format_version"], "Scrivener 2")
                self.assertEqual(summary["title"], "Legacy_Thesis")
                self.assertEqual(summary["folders"], 4)   # Draft, Chapter One, Research, Trash
                self.assertEqual(summary["scenes"], 1)    # Opening Scene
                self.assertEqual(summary["imported_items"], 5)
                self.assertEqual(summary["warnings"], [])

                scenes = [it for it in proj.items.values() if it.type == "text"]
                self.assertEqual(len(scenes), 1)
                sc = scenes[0]
                self.assertEqual(sc.title, "Opening Scene")
                self.assertEqual(sc.label, "Scene")
                self.assertEqual(sc.status, "Revised")
                self.assertEqual(sc.target_words, 1200)
                self.assertEqual(sc.synopsis, "Legacy Scrivener 2 synopsis text.")
                self.assertEqual(sc.notes, "Check **archival** citation.")
                self.assertEqual(
                    proj.get_text(sc.id),
                    "The café glowed — **vivid** and *quiet*, α ± 0.1.\n\nSecond legacy paragraph.",
                )
            finally:
                proj.release_lock()


class TestScrivenerSecurityContainment(unittest.TestCase):
    """Tests strict `os.path.realpath` containment and XML XXE/DTD rejection on hostile `.scrivx` bundles."""

    def test_hostile_scriv3_uuid_path_traversal_blocked_atomically(self):
        with tempfile.TemporaryDirectory(prefix="mw_scriv_sec_uuid_") as tmp:
            scriv_dir = os.path.join(tmp, "Hostile.scriv")
            os.makedirs(os.path.join(scriv_dir, "Files", "Data"), exist_ok=True)
            hostile_xml = """<?xml version="1.0" encoding="UTF-8"?>
<ScrivenerProject Version="2.0">
  <Binder>
    <BinderItem UUID="SAFE-ROOT-0001" Type="DraftFolder">
      <Title>Manuscript</Title>
      <Children>
        <BinderItem UUID="../../etc/passwd" Type="Text">
          <Title>Traversal Payload</Title>
        </BinderItem>
      </Children>
    </BinderItem>
  </Binder>
</ScrivenerProject>
"""
            with open(os.path.join(scriv_dir, "Hostile.scrivx"), "w", encoding="utf-8") as fh:
                fh.write(hostile_xml)

            proj = MultiWriterProject(os.path.join(tmp, "proj"))
            proj.initialize_new(title="Clean", template="empty")
            try:
                with self.assertRaises(SecurityError):
                    ScrivenerImporter.import_scriv(scriv_dir, proj)
                # Pre-flight validation must leave target project completely untouched
                self.assertEqual(len(proj.items), 0)
            finally:
                proj.release_lock()

    def test_hostile_scriv2_numeric_id_traversal_blocked(self):
        with tempfile.TemporaryDirectory(prefix="mw_scriv_sec_id_") as tmp:
            scriv_dir = os.path.join(tmp, "Hostile2.scriv")
            os.makedirs(os.path.join(scriv_dir, "Files", "Docs"), exist_ok=True)
            hostile_xml = """<?xml version="1.0" encoding="UTF-8"?>
<ScrivenerProject Version="1.0">
  <Binder>
    <BinderItem ID="../../etc/passwd" Type="Text">
      <Title>Scriv2 Escape</Title>
    </BinderItem>
  </Binder>
</ScrivenerProject>
"""
            with open(os.path.join(scriv_dir, "Hostile2.scrivx"), "w", encoding="utf-8") as fh:
                fh.write(hostile_xml)

            proj = MultiWriterProject(os.path.join(tmp, "proj"))
            proj.initialize_new(title="Clean", template="empty")
            try:
                with self.assertRaises(SecurityError):
                    ScrivenerImporter.import_scriv(scriv_dir, proj)
                self.assertEqual(len(proj.items), 0)
            finally:
                proj.release_lock()

    def test_symlink_escape_inside_files_data_blocked_by_realpath(self):
        with tempfile.TemporaryDirectory(prefix="mw_scriv_sec_sym_") as tmp:
            outside_secret = os.path.join(tmp, "outside_secret.rtf")
            with open(outside_secret, "w", encoding="utf-8") as fh:
                fh.write("{\\rtf1\\ansi TOP_SECRET_OUTSIDE_DATA}")

            scriv_dir = os.path.join(tmp, "SymBundle.scriv")
            uuid_val = "A1B2C3D4-1111-2222-3333-444455556666"
            uuid_dir = os.path.join(scriv_dir, "Files", "Data", uuid_val)
            os.makedirs(uuid_dir, exist_ok=True)
            os.symlink(outside_secret, os.path.join(uuid_dir, "content.rtf"))

            xml_text = f"""<?xml version="1.0" encoding="UTF-8"?>
<ScrivenerProject Version="2.0">
  <Binder>
    <BinderItem UUID="{uuid_val}" Type="Text">
      <Title>Symlink Escape Scene</Title>
    </BinderItem>
  </Binder>
</ScrivenerProject>
"""
            with open(os.path.join(scriv_dir, "SymBundle.scrivx"), "w", encoding="utf-8") as fh:
                fh.write(xml_text)

            proj = MultiWriterProject(os.path.join(tmp, "proj"))
            proj.initialize_new(title="Clean", template="empty")
            try:
                with self.assertRaises(SecurityError):
                    ScrivenerImporter.import_scriv(scriv_dir, proj)
                self.assertEqual(len(proj.items), 0)
            finally:
                proj.release_lock()

    def test_symlink_escape_in_scrivener2_docs_blocked_by_realpath(self):
        with tempfile.TemporaryDirectory(prefix="mw_scriv2_sec_sym_") as tmp:
            outside_secret = os.path.join(tmp, "outside_s2.rtf")
            with open(outside_secret, "w", encoding="utf-8") as fh:
                fh.write("{\\rtf1\\ansi OUTSIDE_SECRET}")

            scriv_dir = os.path.join(tmp, "SymS2.scriv")
            docs_dir = os.path.join(scriv_dir, "Files", "Docs")
            os.makedirs(docs_dir, exist_ok=True)
            os.symlink(outside_secret, os.path.join(docs_dir, "7.rtf"))

            xml_text = """<?xml version="1.0" encoding="UTF-8"?>
<ScrivenerProject Version="1.0">
  <Binder>
    <BinderItem ID="7" Type="Text">
      <Title>Symlink S2 Escape</Title>
    </BinderItem>
  </Binder>
</ScrivenerProject>
"""
            with open(os.path.join(scriv_dir, "SymS2.scrivx"), "w", encoding="utf-8") as fh:
                fh.write(xml_text)

            proj = MultiWriterProject(os.path.join(tmp, "proj"))
            proj.initialize_new(title="Clean", template="empty")
            try:
                with self.assertRaises(SecurityError):
                    ScrivenerImporter.import_scriv(scriv_dir, proj)
                self.assertEqual(len(proj.items), 0)
            finally:
                proj.release_lock()

    def test_xxe_doctype_in_scrivx_rejected(self):
        with tempfile.TemporaryDirectory(prefix="mw_scriv_sec_xxe_") as tmp:
            scriv_dir = os.path.join(tmp, "Xxe.scriv")
            os.makedirs(scriv_dir, exist_ok=True)
            xxe_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE ScrivenerProject [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>\n'
                '<ScrivenerProject Version="2.0"><Binder/></ScrivenerProject>'
            )
            with open(os.path.join(scriv_dir, "Xxe.scrivx"), "w", encoding="utf-8") as fh:
                fh.write(xxe_xml)

            proj = MultiWriterProject(os.path.join(tmp, "proj"))
            proj.initialize_new(title="Clean", template="empty")
            try:
                with self.assertRaises(SecurityError):
                    ScrivenerImporter.import_scriv(scriv_dir, proj)
            finally:
                proj.release_lock()


class TestWaveGSuiteTabsWiringAndHygiene(unittest.TestCase):
    """Verifies File menu, Command Palette, helper methods, Wave F preservation, and AST hygiene."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    @staticmethod
    def _get_submenus(menu):
        if hasattr(menu, "_submenus"):
            return list(menu._submenus)
        return [a.menu() for a in menu.actions() if hasattr(a, "menu") and a.menu() is not None]

    @staticmethod
    def _get_top_menus(menu_bar):
        if hasattr(menu_bar, "_menus"):
            return list(menu_bar._menus)
        return [a.menu() for a in menu_bar.actions() if hasattr(a, "menu") and a.menu() is not None]

    def test_file_menu_command_palette_and_roundtrip_helpers_preserve_waveF(self):
        from multi_writer.ui.main_window import MultiWriterApp

        with tempfile.TemporaryDirectory(prefix="mw_wg_ui_") as tmp:
            proj_dir = os.path.join(tmp, "active_proj")
            win = MultiWriterApp(project_path=proj_dir)
            try:
                # 1. Command Palette has BOTH Wave G Scrivener entries AND all Wave F entries intact
                entries = win.build_command_palette_entries()
                by_id = {e["id"]: e for e in entries}
                for expected_id in (
                    "ws:slides",
                    "ws:notebook",
                    "ws:sql",
                    "export:pptx",
                    "export:xlsx",
                    "export:ipynb",
                    "import:scrivener",
                    "export:scrivener",
                ):
                    self.assertIn(expected_id, by_id, f"Missing Command Palette entry: {expected_id}")
                self.assertEqual(by_id["import:scrivener"]["label"], "Import Scrivener (.scriv)...")
                self.assertEqual(by_id["export:scrivener"]["label"], "Export Scrivener (.scriv)...")

                # 2. File -> Import and File -> Export submenus expose Wave G & Wave F actions
                top_menus = self._get_top_menus(win.menuBar())
                file_menu = next(
                    (m for m in top_menus if m.title().replace("&", "").strip().lower() == "file"),
                    None,
                )
                self.assertIsNotNone(file_menu, "File menu missing from menuBar()")
                submenus = {
                    sub.title().replace("&", "").strip().lower(): sub
                    for sub in self._get_submenus(file_menu)
                }
                self.assertIn("import", submenus)
                self.assertIn("export", submenus)

                import_labels = [a.text() for a in submenus["import"].actions()]
                export_labels = [a.text() for a in submenus["export"].actions()]
                self.assertIn("Import Scrivener (.scriv)...", import_labels)
                self.assertIn("Export Scrivener (.scriv)...", export_labels)
                self.assertIn("PowerPoint Slides (.pptx)...", export_labels)
                self.assertIn("Excel Workbook (.xlsx)...", export_labels)
                self.assertIn("Jupyter Notebook (.ipynb)...", export_labels)

                # 3. End-to-end `_export_scrivener_project` -> `_import_scrivener_project` via SuiteTabsMixin
                out_scriv = os.path.join(tmp, "shell_export.scriv")
                reimport_dir = os.path.join(tmp, "shell_reimport")
                exp_summary = win._export_scrivener_project(output_dir=out_scriv)
                self.assertIsNotNone(exp_summary)
                self.assertGreaterEqual(exp_summary["exported_items"], 1)
                self.assertTrue(os.path.isfile(exp_summary["scrivx_path"]))

                imp_summary = win._import_scrivener_project(scriv_dir=out_scriv, target_dir=reimport_dir)
                self.assertIsNotNone(imp_summary)
                self.assertEqual(imp_summary["imported_items"], exp_summary["exported_items"])
                self.assertEqual(os.path.abspath(win.project.root_dir), os.path.abspath(reimport_dir))

                # 4. Interactive cancel path returns None gracefully without crashing
                with mock.patch("multi_writer.ui.suite_tabs_mixin.QFileDialog.getExistingDirectory", return_value=""):
                    self.assertIsNone(win._import_scrivener_project())
                with mock.patch("multi_writer.ui.suite_tabs_mixin.QFileDialog.getSaveFileName", return_value=("", "")):
                    self.assertIsNone(win._export_scrivener_project())
            finally:
                cleanup_mainwindow(win)

    def test_zero_silent_except_pass_in_all_waveG_owned_files(self):
        owned_files = (
            "multi_writer/core/scrivener_io.py",
            "multi_writer/ui/suite_tabs_mixin.py",
            "tests/test_waveG_scrivener_io.py",
        )
        offenders = []
        for rel_path in owned_files:
            full_path = REPO_ROOT / rel_path
            self.assertTrue(full_path.is_file(), f"Owned file missing: {full_path}")
            tree = ast.parse(full_path.read_text(encoding="utf-8"), filename=str(full_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    body = node.body
                    is_silent = (
                        len(body) == 1
                        and (
                            isinstance(body[0], ast.Pass)
                            or (
                                isinstance(body[0], ast.Expr)
                                and isinstance(body[0].value, ast.Constant)
                                and body[0].value.value is Ellipsis
                            )
                        )
                    )
                    if is_silent:
                        offenders.append(f"{rel_path}:{node.lineno}")
        self.assertEqual(offenders, [], f"Found silent except...pass handlers: {offenders}")


if __name__ == "__main__":
    unittest.main()
