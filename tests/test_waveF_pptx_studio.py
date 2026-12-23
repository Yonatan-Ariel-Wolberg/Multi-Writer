"""
Wave F Comprehensive Regression Suite — Offline PowerPoint/Slides (.pptx)
OOXML Engine (`PptxExporter`) & 3-Pane Visual Slide Studio (`SlideDeckStudioTab`).

Covers every Wave F PPTX Studio deliverable:
  1. OOXML `.pptx` ZIP structure integrity (`testzip() is None`), complete required
     parts (`[Content_Types].xml`, `_rels/.rels`, `docProps/{core,app}.xml`,
     `ppt/presentation.xml`, `ppt/theme/theme1.xml`, `slideMaster1.xml`,
     `slideLayout1.xml`, `notesMaster1.xml`, per-slide `slide{N}.xml` + `.rels`,
     per-slide `notesSlide{N}.xml` + `.rels`), 100% XML parseability via `ET.fromstring`,
     zero dangling relationship targets, and `16:9` / `4:3` EMU dimensions.
  2. All 6 slide layouts (`title`, `title_content`, `two_column`, `figure`, `table`,
     `blank`) and all 3 editorial themes (`academic_light`, `midnight_dark`,
     `editorial_sepia`).
  3. Bulleted/numbered lists, bold/italic/inline-code runs, monospace fenced code
     blocks, native `<a:tbl>` tables with styled header rows, and XML control-char
     sanitization.
  4. Embedded PNG, JPEG, direct `.svg` -> 600-DPI PNG fallback + native `<asvg:svgBlip>`
     (`http://schemas.microsoft.com/office/drawing/2016/SVG/main`, `image/svg+xml`),
     automatic sibling `.svg` upgrade next to `.png`, strict `os.path.realpath`
     LFI/traversal/symlink containment when `base_dir` is given, and fenced
     ```` ```mermaid ```` slides compiled via `MermaidRenderer.render_svg`.
  5. `markdown_to_slides()` (splitting on `---` rules OR `# `/`## ` headers without
     splitting inside code fences, extracting `Note:` / `<!-- notes: ... -->`,
     Markdown tables, and `![alt](path)` images), `slides_to_markdown()` round-trip,
     and `export_markdown_to_pptx()`.
  6. `import_pptx()` round-trip preserving exact `presentation.xml` `sldIdLst` order
     (verified even with reversed `sldIdLst` ordering), titles, subtitles, bullets,
     `<a:tbl>` tables, and `notesSlide*.xml` speaker notes.
  7. `SlideDeckStudioTab` Qt/headless UI workflow: `load_from_markdown`, `get_slides`,
     `to_markdown`, add/duplicate/move up/move down/delete, live form edits, HTML/SVG
     canvas preview, `export_pptx_to`, `import_pptx_from`, `push_to_markdown` signal
     emissions, and `apply_theme()` across `"light"`, `"dark"`, and `"sepia"`.
  8. AST static check confirming ZERO silent `except ...: pass` across all 3 owned files.
"""

from __future__ import annotations

import ast
import io
import os
import pathlib
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.logging_utils import get_logger, log_suppressed
from multi_writer.export.pptx_export import (
    ASVG_NS,
    A_NS,
    P_NS,
    R_NS,
    SVG_CONTENT_TYPE,
    SVG_EXT_URI,
    PptxExporter,
    SlideItem,
    _make_minimal_png_bytes,
)
from multi_writer.ui.slide_studio_tab import SlideDeckStudioTab
from multi_writer.ui.theme import DARK_TOKENS, LIGHT_TOKENS, SEPIA_TOKENS
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication

_logger = get_logger("tests.test_waveF_pptx_studio")

_SAMPLE_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="420" height="240" viewBox="0 0 420 240">
  <rect x="0" y="0" width="420" height="240" fill="#FFFFFF"/>
  <rect x="40" y="120" width="70" height="90" fill="#0072B2"/>
  <rect x="150" y="70" width="70" height="140" fill="#009E73"/>
  <rect x="260" y="35" width="70" height="175" fill="#D55E00"/>
  <text x="210" y="24" font-size="14" text-anchor="middle" fill="#1E293B">Benchmark Vector</text>
</svg>
"""

_MINIMAL_JPEG_BYTES = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    b"\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c"
    b"\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a\x1f\x1e\x1d\x1a\x1c"
    b"\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342"
    b"\xff\xc0\x00\x0b\x08\x00\x10\x00\x20\x01\x01\x11\x00"
    b"\xff\xc4\x00\x14\x00\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x08"
    b"\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xbf\x00\xff\xd9"
)


def _assert_valid_pptx_package(
    tc: unittest.TestCase,
    pptx_path: str,
    expected_slides: int,
) -> Dict[str, ET.Element]:
    """Validate `.pptx` ZIP CRC, required OOXML parts, XML well-formedness, and rel target integrity."""
    tc.assertTrue(os.path.isfile(pptx_path), f"Missing PPTX: {pptx_path}")
    parsed_xml: Dict[str, ET.Element] = {}

    with zipfile.ZipFile(pptx_path, "r") as zf:
        tc.assertIsNone(zf.testzip(), "PPTX ZIP CRC verification failed")
        names = set(zf.namelist())

        required = [
            "[Content_Types].xml",
            "_rels/.rels",
            "docProps/core.xml",
            "docProps/app.xml",
            "ppt/presentation.xml",
            "ppt/_rels/presentation.xml.rels",
            "ppt/theme/theme1.xml",
            "ppt/slideMasters/slideMaster1.xml",
            "ppt/slideMasters/_rels/slideMaster1.xml.rels",
            "ppt/slideLayouts/slideLayout1.xml",
            "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
            "ppt/notesMasters/notesMaster1.xml",
            "ppt/notesMasters/_rels/notesMaster1.xml.rels",
        ]
        for idx in range(1, expected_slides + 1):
            required.extend([
                f"ppt/slides/slide{idx}.xml",
                f"ppt/slides/_rels/slide{idx}.xml.rels",
                f"ppt/notesSlides/notesSlide{idx}.xml",
                f"ppt/notesSlides/_rels/notesSlide{idx}.xml.rels",
            ])

        for member in required:
            tc.assertIn(member, names, f"Missing required OOXML part: {member}")

        # Parse EVERY .xml and .rels entry via ET.fromstring
        for member in sorted(names):
            if member.endswith(".xml") or member.endswith(".rels"):
                raw = zf.read(member)
                try:
                    parsed_xml[member] = ET.fromstring(raw)
                except ET.ParseError as exc:
                    tc.fail(f"XML parse error in {member}: {exc}")

        # Verify EVERY relationship target resolves to an existing archive member
        for member, root in parsed_xml.items():
            if not member.endswith(".rels"):
                continue
            if member == "_rels/.rels":
                base_part = ""
            else:
                # e.g. ppt/slides/_rels/slide1.xml.rels -> ppt/slides/slide1.xml
                rel_dir = os.path.dirname(os.path.dirname(member))
                rel_base = os.path.basename(member)[: -len(".rels")]
                base_part = f"{rel_dir}/{rel_base}" if rel_dir else rel_base

            for rel in root:
                if not rel.tag.endswith("Relationship"):
                    continue
                tgt = rel.attrib.get("Target", "")
                resolved = PptxExporter._normalize_zip_rel_target(base_part, tgt)
                tc.assertIn(
                    resolved,
                    names,
                    f"Dangling relationship target {tgt!r} (resolved {resolved!r}) in {member}",
                )

    return parsed_xml


def _assert_slide_has_svg_blip(
    tc: unittest.TestCase,
    pptx_path: str,
    slide_num: int,
) -> None:
    """Assert slide `slide_num` embeds BOTH valid PNG fallback and native `<asvg:svgBlip>` SVG."""
    with zipfile.ZipFile(pptx_path, "r") as zf:
        names = set(zf.namelist())
        ct_root = ET.fromstring(zf.read("[Content_Types].xml"))
        slide_root = ET.fromstring(zf.read(f"ppt/slides/slide{slide_num}.xml"))
        rels_root = ET.fromstring(zf.read(f"ppt/slides/_rels/slide{slide_num}.xml.rels"))

        # [Content_Types].xml declares image/svg+xml
        has_svg_ct = any(
            el.attrib.get("Extension", "").lower() == "svg"
            and el.attrib.get("ContentType", "") == SVG_CONTENT_TYPE
            for el in ct_root
        )
        tc.assertTrue(has_svg_ct, "[Content_Types].xml missing image/svg+xml default declaration")

        rid_map = {
            rel.attrib.get("Id", ""): PptxExporter._normalize_zip_rel_target(
                f"ppt/slides/slide{slide_num}.xml", rel.attrib.get("Target", "")
            )
            for rel in rels_root
            if rel.tag.endswith("Relationship")
        }

        blips = list(slide_root.iter(f"{{{A_NS}}}blip"))
        tc.assertGreaterEqual(len(blips), 1, f"Slide {slide_num} missing <a:blip>")
        found_svg_blip = False
        for blip in blips:
            png_rid = blip.attrib.get(f"{{{R_NS}}}embed", "")
            tc.assertIn(png_rid, rid_map)
            png_member = rid_map[png_rid]
            tc.assertIn(png_member, names)
            png_bytes = zf.read(png_member)
            tc.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"), f"{png_member} is not a valid PNG")
            tc.assertGreaterEqual(len(png_bytes), 64)

            for ext_el in blip.iter(f"{{{A_NS}}}ext"):
                if ext_el.attrib.get("uri") == SVG_EXT_URI:
                    svg_blip = ext_el.find(f"{{{ASVG_NS}}}svgBlip")
                    if svg_blip is not None:
                        svg_rid = svg_blip.attrib.get(f"{{{R_NS}}}embed", "")
                        tc.assertIn(svg_rid, rid_map)
                        svg_member = rid_map[svg_rid]
                        tc.assertIn(svg_member, names)
                        tc.assertTrue(svg_member.endswith(".svg"))
                        svg_root = ET.fromstring(zf.read(svg_member))
                        tc.assertTrue(svg_root.tag.endswith("svg"))
                        found_svg_blip = True

        tc.assertTrue(found_svg_blip, f"Slide {slide_num} missing native <asvg:svgBlip> extension")


class TestPptxExporterCore(unittest.TestCase):
    """Tests pure-Python OOXML `.pptx` generation, themes, layouts, tables, media, and round-trip import."""

    def test_all_layouts_ooxml_structure_xml_validity_and_aspect_ratios(self):
        slides = [
            SlideItem(
                title="Exome CNV Ensemble Optimisation",
                subtitle="Yonatan Ariel Wolberg · University of the Witwatersrand",
                speaker_notes="Welcome examiners and state doctoral aim.",
                layout="title",
            ),
            SlideItem(
                title="Core Findings & Typography",
                subtitle="Sensitivity vs Precision",
                body_markdown=(
                    "- **Ensemble voting** lifts F1 from *0.71* to `0.94`\n"
                    "- Control chars sanitized \x00\x07 & symbols α ≥ β ± 0.02\n"
                    "  - Nested sub-bullet check\n"
                    "1. First ordered step\n"
                    "2. Second ordered step\n\n"
                    "```python\n"
                    "def score(tp, fp, fn):\n"
                    "    return 2 * tp / (2 * tp + fp + fn)\n"
                    "```"
                ),
                speaker_notes="Highlight F1 gain across 5,927 benchmark truth events.",
                layout="title_content",
            ),
            SlideItem(
                title="Two-Column Comparison",
                body_markdown="- **Left metric**: Recall 94.2%\n- Fast offline runtime\n<!-- col -->\n- **Right metric**: Precision 93.8%\n- Zero network egress",
                speaker_notes="Contrast sensitivity and precision.",
                layout="two_column",
            ),
            SlideItem(
                title="Caller Benchmark Table",
                table_data=[
                    ["Caller", "Sensitivity", "Precision", "F1"],
                    ["ExomeDepth", "0.84", "0.79", "0.81"],
                    ["GATK-gCNV", "0.88", "0.82", "0.85"],
                    ["CatBoost Ensemble", "0.94", "0.93", "0.94"],
                ],
                speaker_notes="Point to CatBoost Ensemble row.",
                layout="table",
            ),
            SlideItem(
                title="Blank Canvas Check",
                body_markdown="Freeform summary callout.",
                layout="blank",
            ),
        ]

        with tempfile.TemporaryDirectory(prefix="mw_wf_pptx_core_") as tmp:
            out_169 = os.path.join(tmp, "deck_16_9.pptx")
            ret = PptxExporter.export_pptx(
                slides=slides,
                output_path=out_169,
                title="PhD Viva Deck",
                author="Yonatan Ariel Wolberg",
                theme="academic_light",
                aspect="16:9",
            )
            self.assertEqual(ret, out_169)
            parsed = _assert_valid_pptx_package(self, out_169, expected_slides=5)

            # Check 16:9 sldSz
            sld_sz = parsed["ppt/presentation.xml"].find(f"{{{P_NS}}}sldSz")
            self.assertIsNotNone(sld_sz)
            self.assertEqual(sld_sz.attrib.get("cx"), "12192000")
            self.assertEqual(sld_sz.attrib.get("cy"), "6858000")

            # Check core.xml metadata
            core_xml = ET.tostring(parsed["docProps/core.xml"], encoding="unicode")
            self.assertIn("PhD Viva Deck", core_xml)
            self.assertIn("Yonatan Ariel Wolberg", core_xml)

            # Check slide 2 bullets, bold, italic, code font, and code block card
            s2_xml = ET.tostring(parsed["ppt/slides/slide2.xml"], encoding="unicode")
            self.assertIn("buChar", s2_xml)
            self.assertIn("buAutoNum", s2_xml)
            self.assertIn('b="1"', s2_xml)
            self.assertIn('i="1"', s2_xml)
            self.assertIn("Consolas", s2_xml)
            self.assertIn("def score(tp, fp, fn):", s2_xml)

            # Check slide 4 native <a:tbl> XML structure
            s4_root = parsed["ppt/slides/slide4.xml"]
            tbl = s4_root.find(f".//{{{A_NS}}}tbl")
            self.assertIsNotNone(tbl, "Slide 4 missing native <a:tbl>")
            tbl_rows = tbl.findall(f"{{{A_NS}}}tr")
            self.assertEqual(len(tbl_rows), 4)
            s4_text = "".join(t.text or "" for t in tbl.iter(f"{{{A_NS}}}t"))
            self.assertIn("CatBoost Ensemble", s4_text)
            self.assertIn("0.94", s4_text)

            # Check 4:3 aspect ratio
            out_43 = os.path.join(tmp, "deck_4_3.pptx")
            PptxExporter.export_pptx(slides=slides[:2], output_path=out_43, aspect="4:3")
            parsed_43 = _assert_valid_pptx_package(self, out_43, expected_slides=2)
            sld_sz_43 = parsed_43["ppt/presentation.xml"].find(f"{{{P_NS}}}sldSz")
            self.assertEqual(sld_sz_43.attrib.get("cx"), "9144000")
            self.assertEqual(sld_sz_43.attrib.get("cy"), "6858000")

    def test_three_themes_applied_distinctly(self):
        self.assertIn("academic_light", PptxExporter.THEMES)
        self.assertIn("midnight_dark", PptxExporter.THEMES)
        self.assertIn("editorial_sepia", PptxExporter.THEMES)

        slide = SlideItem(title="Theme Probe", body_markdown="- Item 1", layout="title_content")
        expected_bgs = {
            "academic_light": "FDFCF9",
            "midnight_dark": "141821",
            "editorial_sepia": "FAF4E6",
        }
        with tempfile.TemporaryDirectory(prefix="mw_wf_pptx_themes_") as tmp:
            for tkey, expected_bg in expected_bgs.items():
                out_p = os.path.join(tmp, f"{tkey}.pptx")
                PptxExporter.export_pptx([slide], out_p, theme=tkey)
                parsed = _assert_valid_pptx_package(self, out_p, expected_slides=1)
                s1_str = ET.tostring(parsed["ppt/slides/slide1.xml"], encoding="unicode")
                self.assertIn(expected_bg, s1_str, f"Theme {tkey} background {expected_bg} missing")
                t1_str = ET.tostring(parsed["ppt/theme/theme1.xml"], encoding="unicode")
                self.assertIn(expected_bg, t1_str)

    def test_svg_png_jpeg_sibling_svg_mermaid_and_lfi_containment(self):
        with tempfile.TemporaryDirectory(prefix="mw_wf_pptx_media_") as outer_tmp:
            safe_dir = os.path.join(outer_tmp, "project")
            os.makedirs(safe_dir, exist_ok=True)

            # 1. Direct .svg inside safe_dir
            direct_svg = os.path.join(safe_dir, "direct.svg")
            with open(direct_svg, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_SVG)

            # 2. .png WITH contained sibling .svg inside safe_dir
            paired_png = os.path.join(safe_dir, "paired.png")
            paired_svg = os.path.join(safe_dir, "paired.svg")
            with open(paired_png, "wb") as fh:
                fh.write(_make_minimal_png_bytes(240, 160))
            with open(paired_svg, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_SVG)

            # 3. Standalone .jpg inside safe_dir
            plain_jpg = os.path.join(safe_dir, "photo.jpg")
            with open(plain_jpg, "wb") as fh:
                fh.write(_MINIMAL_JPEG_BYTES)

            # 4. Out-of-root secret SVG + escaping symlink inside safe_dir
            secret_svg = os.path.join(outer_tmp, "secret.svg")
            with open(secret_svg, "w", encoding="utf-8") as fh:
                fh.write(_SAMPLE_SVG)

            escape_link = os.path.join(safe_dir, "escape_link.svg")
            os.symlink(secret_svg, escape_link)

            # 5. Safe PNG whose sibling .svg is an escaping symlink -> must NOT embed escaped SVG!
            tricky_png = os.path.join(safe_dir, "tricky.png")
            tricky_svg_link = os.path.join(safe_dir, "tricky.svg")
            with open(tricky_png, "wb") as fh:
                fh.write(_make_minimal_png_bytes(200, 120))
            os.symlink(secret_svg, tricky_svg_link)

            slides = [
                SlideItem(title="Direct Vector SVG", image_path="direct.svg", layout="figure"),
                SlideItem(title="PNG Upgraded via Sibling SVG", image_path="paired.png", layout="figure"),
                SlideItem(title="JPEG Slide", image_path="photo.jpg", layout="figure"),
                SlideItem(
                    title="Mermaid Workflow Diagram",
                    body_markdown=(
                        "- Automated offline vector compilation\n\n"
                        "```mermaid\n"
                        "flowchart LR\n"
                        "  A[Exome BAM] --> B[8 CNV Callers] --> C[CatBoost ML]\n"
                        "```"
                    ),
                    speaker_notes="Explain Mermaid SVG embedding.",
                    layout="title_content",
                ),
                SlideItem(title="Blocked Traversal", image_path="../secret.svg", layout="figure"),
                SlideItem(title="Blocked Symlink", image_path="escape_link.svg", layout="figure"),
                SlideItem(title="Blocked Out-of-Root Abs", image_path=secret_svg, layout="figure"),
                SlideItem(title="Tricky PNG With Escaped Sibling SVG", image_path="tricky.png", layout="figure"),
            ]

            out_pptx = os.path.join(safe_dir, "media_suite.pptx")
            PptxExporter.export_pptx(slides, out_pptx, theme="academic_light", base_dir=safe_dir)
            parsed = _assert_valid_pptx_package(self, out_pptx, expected_slides=8)

            # Slides 1, 2, 4 MUST have paired PNG fallback + native <asvg:svgBlip>
            _assert_slide_has_svg_blip(self, out_pptx, slide_num=1)
            _assert_slide_has_svg_blip(self, out_pptx, slide_num=2)
            _assert_slide_has_svg_blip(self, out_pptx, slide_num=4)

            # Slide 3 JPEG embedded cleanly (no svgBlip)
            s3_blips = list(parsed["ppt/slides/slide3.xml"].iter(f"{{{A_NS}}}blip"))
            self.assertEqual(len(s3_blips), 1)
            self.assertEqual(len(list(parsed["ppt/slides/slide3.xml"].iter(f"{{{ASVG_NS}}}svgBlip"))), 0)

            # Slides 5, 6, 7 MUST have ZERO <p:pic> (all LFI/symlink escapes blocked!)
            for blocked_slide in (5, 6, 7):
                pics = list(parsed[f"ppt/slides/slide{blocked_slide}.xml"].iter(f"{{{P_NS}}}pic"))
                self.assertEqual(len(pics), 0, f"Slide {blocked_slide} should have blocked escaped image")

            # Slide 8 embeds safe tricky.png ONLY, with ZERO escaped svgBlip!
            s8_pics = list(parsed["ppt/slides/slide8.xml"].iter(f"{{{P_NS}}}pic"))
            self.assertEqual(len(s8_pics), 1)
            self.assertEqual(len(list(parsed["ppt/slides/slide8.xml"].iter(f"{{{ASVG_NS}}}svgBlip"))), 0)

    def test_markdown_to_slides_and_slides_to_markdown_roundtrip(self):
        # 1. Explicit `---` delimiter deck with frontmatter, Note:, <!-- notes: -->, table, image, code fence containing ---
        md_rules = """---
title: Genomics Defence
author: Y. A. Wolberg
---

# Genomics Defence

## Clinical Exome CNV Pipeline

Note: Open with cohort context.
Mention Wits HREC M2502103.

---

## Methods & Code

- Uses **CatBoost** with `GroupKFold`

```yaml
---
not_a_slide_break: true
# not_a_heading: true
```

<!-- notes: Emphasize zero data leakage across families. -->

---

## Cohort Summary

| Cohort | Samples | Pathogenic |
| --- | --- | --- |
| DDD-UK | 1000 | 42 |
| DDD-Africa | 505 | 38 |

Note: Discuss African diversity gains.

---

## Architecture Figure

![Pipeline Overview](figures/pipeline.svg)
"""
        slides = PptxExporter.markdown_to_slides(md_rules)
        self.assertEqual(len(slides), 4)
        self.assertEqual(slides[0].layout, "title")
        self.assertEqual(slides[0].title, "Genomics Defence")
        self.assertEqual(slides[0].subtitle, "Clinical Exome CNV Pipeline")
        self.assertIn("Open with cohort context.", slides[0].speaker_notes)
        self.assertIn("M2502103", slides[0].speaker_notes)

        self.assertEqual(slides[1].title, "Methods & Code")
        self.assertIn("not_a_slide_break: true", slides[1].body_markdown)
        self.assertIn("zero data leakage", slides[1].speaker_notes)

        self.assertEqual(slides[2].layout, "table")
        self.assertIsNotNone(slides[2].table_data)
        self.assertEqual(len(slides[2].table_data), 3)
        self.assertEqual(slides[2].table_data[2][0], "DDD-Africa")
        self.assertIn("African diversity", slides[2].speaker_notes)

        self.assertEqual(slides[3].layout, "figure")
        self.assertEqual(slides[3].image_path, "figures/pipeline.svg")

        # Round-trip slides_to_markdown -> markdown_to_slides
        rt_md = PptxExporter.slides_to_markdown(slides)
        rt_slides = PptxExporter.markdown_to_slides(rt_md)
        self.assertEqual(len(rt_slides), len(slides))
        for orig, rt in zip(slides, rt_slides):
            self.assertEqual(orig.title, rt.title)
            self.assertEqual(orig.speaker_notes, rt.speaker_notes)
            self.assertEqual(orig.image_path, rt.image_path)
            self.assertEqual(orig.table_data, rt.table_data)

        # 2. Header-only Markdown (no `---` rules) splits cleanly on `# ` and `## `
        md_headers = """# Introduction

- Background bullet

## Experimental Design

- Cohort A
- Cohort B

## Conclusion

Final summary point.
"""
        h_slides = PptxExporter.markdown_to_slides(md_headers)
        self.assertEqual(len(h_slides), 3)
        self.assertEqual([s.title for s in h_slides], ["Introduction", "Experimental Design", "Conclusion"])

    def test_export_markdown_to_pptx_and_import_pptx_roundtrip_and_sldidlst_order(self):
        md_deck = """# Multi-Writer Presentation

## Offline OOXML Engine

Note: Opening remarks for the panel.

---

## Key Metrics

- **Recall**: 94.2%
- *Precision*: 93.8%
- Inline `F1` = 0.94

<!-- notes: Mention benchmark SQLite provenance. -->

---

## Performance Matrix

| Model | Recall | Precision |
| --- | --- | --- |
| Baseline | 0.81 | 0.77 |
| CatBoost | 0.94 | 0.93 |

---

## Workflow Diagram

```mermaid
sequenceDiagram
    participant U as User
    participant E as PptxExporter
    U->>E: Export Markdown
    E-->>U: Valid .pptx ZIP
```

Note: Vector diagram rendered completely offline.
"""
        with tempfile.TemporaryDirectory(prefix="mw_wf_pptx_rt_") as tmp:
            out_path = os.path.join(tmp, "roundtrip.pptx")
            result = PptxExporter.export_markdown_to_pptx(
                md_deck,
                out_path,
                title="Roundtrip Deck",
                author="Tester",
                theme="midnight_dark",
                base_dir=tmp,
            )
            self.assertEqual(result, out_path)
            _assert_valid_pptx_package(self, out_path, expected_slides=4)
            _assert_slide_has_svg_blip(self, out_path, slide_num=4)

            imported = PptxExporter.import_pptx(out_path)
            self.assertEqual(len(imported), 4)
            self.assertEqual(imported[0].title, "Multi-Writer Presentation")
            self.assertEqual(imported[0].subtitle, "Offline OOXML Engine")
            self.assertEqual(imported[0].speaker_notes, "Opening remarks for the panel.")

            self.assertEqual(imported[1].title, "Key Metrics")
            self.assertIn("**Recall**", imported[1].body_markdown)
            self.assertIn("*Precision*", imported[1].body_markdown)
            self.assertIn("`F1`", imported[1].body_markdown)
            self.assertEqual(imported[1].speaker_notes, "Mention benchmark SQLite provenance.")

            self.assertEqual(imported[2].title, "Performance Matrix")
            self.assertIsNotNone(imported[2].table_data)
            self.assertEqual(imported[2].table_data[0], ["Model", "Recall", "Precision"])
            self.assertEqual(imported[2].table_data[2], ["CatBoost", "0.94", "0.93"])

            self.assertEqual(imported[3].title, "Workflow Diagram")
            self.assertEqual(imported[3].speaker_notes, "Vector diagram rendered completely offline.")

            # Verify import_pptx strictly honors presentation.xml <p:sldIdLst> order (reversed!)
            reordered_path = os.path.join(tmp, "reordered.pptx")
            with zipfile.ZipFile(out_path, "r") as zin, zipfile.ZipFile(reordered_path, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info.filename)
                    if info.filename == "ppt/presentation.xml":
                        root = ET.fromstring(data)
                        sld_lst = root.find(f"{{{P_NS}}}sldIdLst")
                        items = list(sld_lst)
                        for el in items:
                            sld_lst.remove(el)
                        for el in reversed(items):
                            sld_lst.append(el)
                        data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                    zout.writestr(info, data)

            reordered_slides = PptxExporter.import_pptx(reordered_path)
            self.assertEqual(
                [s.title for s in reordered_slides],
                ["Workflow Diagram", "Performance Matrix", "Key Metrics", "Multi-Writer Presentation"],
            )

    def test_edge_cases_empty_inputs_inline_tables_and_missing_import(self):
        # Empty markdown returns empty slide list; export_markdown_to_pptx still yields valid 1-slide deck
        self.assertEqual(PptxExporter.markdown_to_slides("   \n\n  "), [])
        self.assertEqual(PptxExporter.slides_to_markdown([]), "")

        with tempfile.TemporaryDirectory(prefix="mw_wf_pptx_edge_") as tmp:
            empty_pptx = os.path.join(tmp, "empty_fallback.pptx")
            PptxExporter.export_markdown_to_pptx("", empty_pptx, title="Fallback Title", author="Author")
            _assert_valid_pptx_package(self, empty_pptx, expected_slides=1)
            imp = PptxExporter.import_pptx(empty_pptx)
            self.assertEqual(len(imp), 1)
            self.assertEqual(imp[0].title, "Fallback Title")

            # SlideItem with inline Markdown table inside body_markdown (table_data=None)
            inline_tbl_slide = SlideItem(
                title="Inline Markdown Table",
                body_markdown="- Intro point\n\n| Gene | Tier |\n| --- | --- |\n| BRCA1 | Pathogenic |",
                layout="title_content",
            )
            inline_pptx = os.path.join(tmp, "inline_tbl.pptx")
            PptxExporter.export_pptx([inline_tbl_slide], inline_pptx)
            parsed = _assert_valid_pptx_package(self, inline_pptx, expected_slides=1)
            self.assertIsNotNone(parsed["ppt/slides/slide1.xml"].find(f".//{{{A_NS}}}tbl"))
            imp_tbl = PptxExporter.import_pptx(inline_pptx)
            self.assertEqual(imp_tbl[0].table_data, [["Gene", "Tier"], ["BRCA1", "Pathogenic"]])

            # Missing file raises FileNotFoundError cleanly
            with self.assertRaises(FileNotFoundError):
                PptxExporter.import_pptx(os.path.join(tmp, "does_not_exist.pptx"))

    def test_two_column_auto_split_and_speaker_notes_with_xml_special_chars(self):
        slides = [
            SlideItem(
                title="Auto Split Columns & Notes",
                body_markdown="- Point 1 <alpha>\n- Point 2 > beta\n- Point 3 & gamma\n- Point 4 \"quoted\"",
                speaker_notes="Verify <tag> & \"quotes\" survive XML round-trip.\nSecond line of notes.",
                layout="two_column",
            )
        ]
        with tempfile.TemporaryDirectory(prefix="mw_wf_pptx_2col_") as tmp:
            out_p = os.path.join(tmp, "twocol.pptx")
            PptxExporter.export_pptx(slides, out_p, theme="editorial_sepia")
            _assert_valid_pptx_package(self, out_p, expected_slides=1)
            imp = PptxExporter.import_pptx(out_p)
            self.assertEqual(len(imp), 1)
            self.assertEqual(imp[0].layout, "two_column")
            self.assertIn("<!-- col -->", imp[0].body_markdown)
            self.assertIn("<tag>", imp[0].speaker_notes)
            self.assertIn("Second line of notes.", imp[0].speaker_notes)


class TestSlideDeckStudioTabUI(unittest.TestCase):
    """Tests 3-pane `SlideDeckStudioTab` under Qt/headless mode via `ensure_qapplication()`."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_studio_lifecycle_crud_themes_preview_sync_export_and_import(self):
        tab = SlideDeckStudioTab()
        try:
            synced_payloads = []
            status_msgs = []
            tab.slides_synced_to_markdown.connect(lambda md: synced_payloads.append(md))
            tab.status_message.connect(lambda msg: status_msgs.append(msg))

            md_input = (
                "# Opening Slide\n\n"
                "## Research Overview\n\n"
                "Note: Introduce motivation.\n\n"
                "---\n\n"
                "## Results Summary\n\n"
                "- **Sensitivity**: 94.2%\n"
                "- **Specificity**: 99.1%\n\n"
                "```mermaid\n"
                "flowchart TD\n"
                "  A[Input] --> B[Output]\n"
                "```\n\n"
                "<!-- notes: Show key metric highlights. -->\n"
            )

            with tempfile.TemporaryDirectory(prefix="mw_wf_studio_") as tmp:
                count = tab.load_from_markdown(md_input, base_dir=tmp)
                self.assertEqual(count, 2)
                self.assertEqual(tab.slide_list.count(), 2)
                self.assertEqual(tab.title_edit.text(), "Opening Slide")
                self.assertIn("Introduce motivation.", tab.notes_edit.toPlainText())
                self.assertIn("Slide 1 / 2", tab.stats_label.text())

                # Select slide 2 and verify live HTML/SVG Mermaid preview
                tab.select_slide(1)
                self.assertEqual(tab.title_edit.text(), "Results Summary")
                preview_html = tab.preview_browser.toHtml()
                self.assertIn("Results Summary", preview_html)
                self.assertIn("data:image/svg+xml;base64,", tab._last_preview_html)

                # Add a slide via button click (verifies clicked(bool=False) safety)
                tab.btn_add_slide.click()
                self.assertEqual(len(tab.get_slides()), 3)
                tab.title_edit.setText("Discussion")
                tab.subtitle_edit.setText("Clinical Impact")
                tab.body_edit.setPlainText("- Improves diagnostic yield")
                tab.notes_edit.setPlainText("Cite DDD-Africa cohort.")
                self.assertEqual(tab.get_slides()[2].title, "Discussion")
                self.assertEqual(tab.get_slides()[2].speaker_notes, "Cite DDD-Africa cohort.")

                # Duplicate current slide
                tab.btn_duplicate_slide.click()
                self.assertEqual(len(tab.get_slides()), 4)
                self.assertIn("Copy", tab.get_slides()[3].title)

                # Move Up & Move Down
                moved_up_idx = tab.move_current_slide_up()
                self.assertEqual(moved_up_idx, 2)
                self.assertIn("Copy", tab.get_slides()[2].title)

                moved_dn_idx = tab.move_current_slide_down()
                self.assertEqual(moved_dn_idx, 3)
                self.assertIn("Copy", tab.get_slides()[3].title)

                # Delete duplicated slide
                tab.btn_delete_slide.click()
                self.assertEqual(len(tab.get_slides()), 3)

                # Apply all 3 UI themes (light / dark / sepia) and verify token colors in QSS
                tab.apply_theme("light")
                self.assertEqual(tab._ui_theme_mode, "light")
                self.assertIn(LIGHT_TOKENS["surface"], tab.styleSheet())

                tab.apply_theme("dark")
                self.assertEqual(tab._ui_theme_mode, "dark")
                self.assertIn(DARK_TOKENS["surface"], tab.styleSheet())

                tab.apply_theme("sepia")
                self.assertEqual(tab._ui_theme_mode, "sepia")
                self.assertIn(SEPIA_TOKENS["surface"], tab.styleSheet())

                # Switch slide theme & aspect ratio
                tab.set_slide_theme("editorial_sepia")
                tab.set_aspect_ratio("4:3")
                self.assertEqual(tab._slide_theme, "editorial_sepia")
                self.assertEqual(tab._aspect_ratio, "4:3")

                # Push to Manuscript emits slides_synced_to_markdown
                tab.btn_push_manuscript.click()
                self.assertGreaterEqual(len(synced_payloads), 1)
                self.assertIn("Opening Slide", synced_payloads[-1])
                self.assertIn("Discussion", synced_payloads[-1])
                self.assertEqual(tab.to_markdown(), synced_payloads[-1])

                # Export .pptx and re-import into a fresh tab
                out_pptx = os.path.join(tmp, "studio_deck.pptx")
                exported_path = tab.export_pptx_to(out_pptx, theme="editorial_sepia")
                self.assertEqual(exported_path, out_pptx)
                _assert_valid_pptx_package(self, out_pptx, expected_slides=3)

                tab2 = SlideDeckStudioTab()
                try:
                    imp_count = tab2.import_pptx_from(out_pptx)
                    self.assertEqual(imp_count, 3)
                    imp_slides = tab2.get_slides()
                    self.assertEqual(imp_slides[0].title, "Opening Slide")
                    self.assertEqual(imp_slides[2].title, "Discussion")
                    self.assertEqual(imp_slides[2].speaker_notes, "Cite DDD-Africa cohort.")
                finally:
                    cleanup_widget(tab2)

                self.assertGreaterEqual(len(status_msgs), 3)

                # Sync from manuscript signal & deleting down to last slide keeps studio valid
                sync_req_hits = []
                tab.sync_from_manuscript_requested.connect(lambda: sync_req_hits.append(True))
                tab.btn_sync_from_manuscript.click()
                self.assertEqual(len(sync_req_hits), 1)

                while len(tab.get_slides()) > 1:
                    tab.delete_current_slide()
                tab.delete_current_slide()
                self.assertEqual(len(tab.get_slides()), 1)
        finally:
            cleanup_widget(tab)


class TestWaveFPptxAstHygiene(unittest.TestCase):
    """Static AST hygiene check enforcing zero silent `except ...: pass` across all owned files."""

    OWNED_FILES = (
        "multi_writer/export/pptx_export.py",
        "multi_writer/ui/slide_studio_tab.py",
        "tests/test_waveF_pptx_studio.py",
    )

    def test_zero_silent_except_pass_handlers(self):
        offenders = []
        for rel_path in self.OWNED_FILES:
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
