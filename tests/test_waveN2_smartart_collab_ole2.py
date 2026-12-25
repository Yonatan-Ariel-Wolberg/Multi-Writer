"""
Wave N2 Comprehensive Verification Suite — Schematica SmartArt, MirrorLink /
DeltaTrace Collaboration, Pure-Python OLE2 MS-CFB Reader, and Native PDF 1.4
======================================================================
Tests every Wave N2 deliverable strictly offline using pure Python stdlib:
  1. Schematica SmartArt Visual Gallery (all 9 SVG layouts x 4 palettes,
     outline parsing, ET.fromstring validity, and strict XSS escaping).
  2. MirrorLink / DeltaTrace Zero-Cloud Multi-Author Collaboration:
     - Paragraph-level 3-way merge (clean auto-merge, convergent edits,
       non-overlapping insertions, and CriticMarkup `{>>CONFLICT ...<<}`).
     - Signed & optionally encrypted `.mwreview` bundles (HashReceipt SHA-256
       roundtrip, tamper rejection on manuscript/notes/manifest/extra file,
       encrypted `.mwvault` roundtrip + wrong-password/1-bit-tamper failure).
     - `LanPairingSession` CSPRNG 6-digit PIN, PBKDF2-HMAC-SHA256 session key,
       constant-time handshake + replay/skew rejection + authenticated merge.
  3. Pure-Python OLE2 MS-CFB Reader (`ole2_reader.py`) + `universal_import.py`:
     - Genuine synthetic MS-CFB v3 `.doc`/`.dot` with FAT, MiniFAT/MiniStream,
       Directory, and `[MS-DOC]` FIB + `Clx`/`PlcPcd` (CP1252 + UTF-16LE).
     - `EncryptedPackage` & FIB `fEncrypted` rejection; FAT/DIFAT/MiniFAT
       cycle protection, out-of-bounds sector rejection, and 32 MiB cap.
     - Encrypted `.pdf` -> `UniversalImportError` with `error_code == "MW-E018"`.
  4. Zero-TeX Native PDF 1.4 Fallback (`native_pdf_fallback.py`):
     - `%PDF-1.4` + exact byte-offset `xref` + `%%EOF`.
     - Multi-page pagination, Booktabs ruled tables, Roman (`i, ii, ...`) vs
       Arabic (`1, 2, ...`) section page numbering (`/PageLabels` + footers),
       and hierarchical clickable `/Outlines` bookmark tree.
  5. Static Hygiene AST Audit across all 6 owned files (0 PyQt, 0 eval/exec,
     0 silent `except ...: pass`, 0 forbidden cohort tokens).
"""

from __future__ import annotations

import ast
import io
import json
import os
import pathlib
import re
import struct
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.core.collab_merge import (
    LanPairingSession,
    MergeResult,
    ReviewBundleError,
    ReviewBundleTamperError,
    export_review_bundle,
    import_and_merge_review_bundle,
    three_way_merge_markdown,
    verify_review_bundle,
)
from multi_writer.core.native_pdf_fallback import (
    markdown_to_native_pdf_bytes,
    write_native_pdf,
)
from multi_writer.core.ole2_reader import (
    ENDOFCHAIN,
    FATSECT,
    FREESECT,
    MAX_OLE2_BYTES,
    OLE2_MAGIC,
    Ole2CompoundFile,
    Ole2CorruptError,
    Ole2EncryptedError,
    extract_ole2_word_text,
)
from multi_writer.core.universal_import import (
    UniversalImportError,
    detect_input_format,
    import_any_input,
)
from multi_writer.export.flowsketch_smartart import (
    list_smartart_layouts,
    list_smartart_palettes,
    parse_smartart_outline,
    render_smartart_svg,
)


# ---------------------------------------------------------------------------
# Helper: Spec-Compliant Synthetic MS-CFB v3 + MS-DOC FIB/Clx Builder
# ---------------------------------------------------------------------------


def _build_word_fib_and_table(
    cp1252_text: str,
    utf16_text: str,
    *,
    encrypted_flag: bool = False,
    use_1table: bool = True,
) -> Tuple[bytes, bytes]:
    """Construct valid `[MS-DOC]` `WordDocument` (with FIB + text) and `1Table`/`0Table` (`Clx`)."""
    text_offset = 0x0400  # 1024 bytes (safely past FIB)
    raw_cp = cp1252_text.encode("cp1252")
    raw_u16 = utf16_text.encode("utf-16-le")

    cp_off = text_offset
    u16_off = cp_off + len(raw_cp)
    if u16_off % 2 != 0:
        u16_off += 1

    word_buf = bytearray(u16_off + len(raw_u16) + 64)
    # FibBase
    struct.pack_into("<H", word_buf, 0x0000, 0xA5EC)  # wIdent
    struct.pack_into("<H", word_buf, 0x0002, 0x00C1)  # nFib (Word 97)
    flags = (0x0100 if encrypted_flag else 0) | (0x0200 if use_1table else 0)
    struct.pack_into("<H", word_buf, 0x000A, flags)

    # FibRgW97 (csw = 14 -> 28 bytes)
    struct.pack_into("<H", word_buf, 0x0020, 14)
    # FibRgLw97 (cslw = 22 -> 88 bytes; ccpText at 0x004C)
    struct.pack_into("<H", word_buf, 0x003E, 22)
    total_chars = len(cp1252_text) + len(utf16_text)
    struct.pack_into("<I", word_buf, 0x004C, total_chars)
    # FibRgFcLcb97 (cbRgFcLcb = 93; entry 33 = fcClx/lcbClx at 0x01A2)
    struct.pack_into("<H", word_buf, 0x0098, 93)

    # Place text runs inside WordDocument
    word_buf[cp_off : cp_off + len(raw_cp)] = raw_cp
    word_buf[u16_off : u16_off + len(raw_u16)] = raw_u16

    # Build Clx = Pcdt (0x02) + lcbPlcPcd + PlcPcd (3 CPs + 2 8-byte Pcds)
    n_pieces = 2
    lcb_plcpcd = 4 * (n_pieces + 1) + 8 * n_pieces
    plcpcd = bytearray(lcb_plcpcd)
    struct.pack_into("<3I", plcpcd, 0, 0, len(cp1252_text), total_chars)

    # Piece 0: compressed CP1252 (bit 30 set; fc = byte_offset * 2)
    pcd0_off = 12
    fc0 = 0x40000000 | (cp_off * 2)
    struct.pack_into("<HIH", plcpcd, pcd0_off, 0, fc0, 0)

    # Piece 1: uncompressed UTF-16LE (bit 30 clear; fc = byte_offset)
    pcd1_off = 20
    fc1 = u16_off
    struct.pack_into("<HIH", plcpcd, pcd1_off, 0, fc1, 0)

    clx_bytes = bytes([0x02]) + struct.pack("<I", lcb_plcpcd) + bytes(plcpcd)
    # Pad table stream slightly and point fcClx=16
    table_buf = b"\x00" * 16 + clx_bytes
    struct.pack_into("<II", word_buf, 0x01A2, 16, len(clx_bytes))

    return bytes(word_buf), table_buf


def _pack_dir_entry(
    name: str,
    obj_type: int,
    start_sector: int,
    stream_size: int,
    *,
    left_sib: int = FREESECT,
    right_sib: int = FREESECT,
    child_id: int = FREESECT,
) -> bytes:
    buf = bytearray(128)
    if name:
        enc = (name + "\x00").encode("utf-16-le")[:64]
        buf[0 : len(enc)] = enc
        name_len = len(enc)
    else:
        name_len = 0
    struct.pack_into("<HBB", buf, 64, name_len, obj_type, 1)
    struct.pack_into("<3I", buf, 68, left_sib, right_sib, child_id)
    struct.pack_into("<I", buf, 116, start_sector)
    struct.pack_into("<I", buf, 120, stream_size)
    return bytes(buf)


def _build_synthetic_ole2_cfb(
    streams: dict,
    *,
    use_ministream: bool = True,
    mini_cutoff: int = 4096,
) -> bytes:
    """
    Build a genuine 512-byte-sector MS-CFB v3 OLE2 container with Header, FAT,
    Directory, optional MiniFAT/MiniStream (for streams < mini_cutoff), and streams.
    """
    sec_size = 512
    mini_sec_size = 64

    # Allocate sectors dynamically:
    # Sector 0 = FAT sector (supports up to 128 total sectors cleanly)
    # Sector 1 = Directory sector (up to 4 entries; expand if needed)
    sectors: list = []
    fat_entries: list = []

    def alloc_sector(data: bytes = b"") -> int:
        sid = len(sectors)
        padded = data[:sec_size].ljust(sec_size, b"\x00")
        sectors.append(bytearray(padded))
        fat_entries.append(FREESECT)
        return sid

    def write_fat_chain(payload: bytes) -> int:
        if not payload:
            return ENDOFCHAIN
        sids = []
        for off in range(0, len(payload), sec_size):
            sids.append(alloc_sector(payload[off : off + sec_size]))
        for idx in range(len(sids) - 1):
            fat_entries[sids[idx]] = sids[idx + 1]
        fat_entries[sids[-1]] = ENDOFCHAIN
        return sids[0]

    fat_sid = alloc_sector()
    fat_entries[fat_sid] = FATSECT

    # Reserve 1 directory sector (placeholder, overwritten after streams allocated)
    dir_sid = alloc_sector()
    fat_entries[dir_sid] = ENDOFCHAIN

    # Partition small streams into MiniStream if enabled
    mini_buf = bytearray()
    minifat: list = []
    stream_meta: list = []  # (name, start_sec, size)

    for sname, sbytes in streams.items():
        if use_ministream and 0 < len(sbytes) < mini_cutoff:
            start_ms = len(minifat)
            n_ms = (len(sbytes) + mini_sec_size - 1) // mini_sec_size
            for k in range(n_ms):
                chunk = sbytes[k * mini_sec_size : (k + 1) * mini_sec_size].ljust(mini_sec_size, b"\x00")
                mini_buf.extend(chunk)
                minifat.append(start_ms + k + 1 if k + 1 < n_ms else ENDOFCHAIN)
            stream_meta.append((sname, start_ms, len(sbytes)))
        else:
            start_s = write_fat_chain(sbytes)
            stream_meta.append((sname, start_s, len(sbytes)))

    # Write MiniStream & MiniFAT into regular FAT sectors if non-empty
    if mini_buf:
        ministream_start = write_fat_chain(bytes(mini_buf))
        minifat_bytes = struct.pack(f"<{len(minifat)}I", *minifat)
        first_minifat_sid = write_fat_chain(minifat_bytes)
        num_minifat_secs = (len(minifat_bytes) + sec_size - 1) // sec_size
    else:
        ministream_start = ENDOFCHAIN
        first_minifat_sid = ENDOFCHAIN
        num_minifat_secs = 0

    # Populate directory sector (Root Entry + stream entries)
    dir_entries = [
        _pack_dir_entry(
            "Root Entry",
            5,
            ministream_start,
            len(mini_buf),
            child_id=1 if stream_meta else FREESECT,
        )
    ]
    for idx, (sname, s_start, s_len) in enumerate(stream_meta, start=1):
        dir_entries.append(
            _pack_dir_entry(
                sname,
                2,
                s_start,
                s_len,
                right_sib=(idx + 1) if idx < len(stream_meta) else FREESECT,
            )
        )
    dir_blob = b"".join(dir_entries)
    if len(dir_blob) > sec_size:
        raise ValueError("Helper supports up to 3 streams per single directory sector.")
    sectors[dir_sid][:] = dir_blob.ljust(sec_size, b"\x00")

    # Populate FAT sector (128 uint32 entries)
    padded_fat = (fat_entries + [FREESECT] * 128)[:128]
    sectors[fat_sid][:] = struct.pack("<128I", *padded_fat)

    # Build 512-byte MS-CFB v3 header
    hdr = bytearray(512)
    hdr[0:8] = OLE2_MAGIC
    struct.pack_into("<5H", hdr, 24, 0x003E, 3, 0xFFFE, 9, 6)
    struct.pack_into(
        "<9I",
        hdr,
        40,
        0,                  # num_dir_sectors (0 for v3)
        1,                  # num_fat_sectors
        dir_sid,            # first_dir_sector
        0,                  # tx signature
        mini_cutoff,        # mini_stream_cutoff
        first_minifat_sid,  # first_minifat_sector
        num_minifat_secs,   # num_minifat_sectors
        ENDOFCHAIN,         # first_difat_sector
        0,                  # num_difat_sectors
    )
    difat_109 = [fat_sid] + [FREESECT] * 108
    struct.pack_into("<109I", hdr, 76, *difat_109)

    return bytes(hdr) + b"".join(bytes(s) for s in sectors)


# ==============================================================================
# 1. Schematica SmartArt Visual Gallery
# ==============================================================================


class TestFlowSketchSmartArt(unittest.TestCase):
    EXPECTED_LAYOUTS = (
        "chevron_process",
        "circular_cycle",
        "pyramid",
        "inverted_funnel",
        "venn_diagram",
        "matrix_2x2",
        "radial_hub",
        "concentric_target",
        "pillar_cards",
    )
    EXPECTED_PALETTES = ("okabe_ito", "viridis", "academic_navy", "monochrome")

    def test_catalog_and_outline_parser(self):
        layouts = list_smartart_layouts()
        layout_ids = tuple(item["id"] for item in layouts)
        self.assertEqual(layout_ids, self.EXPECTED_LAYOUTS)
        self.assertEqual(tuple(list_smartart_palettes()), self.EXPECTED_PALETTES)

        outline = (
            "- Cohort Screening: Baseline Exomes (n=5,927)\n"
            "  - Target depth >= 30x\n"
            "  - Sex-concordant QC\n"
            "- Multi-Caller Consensus | SURVIVOR & Truvari [4,120]\n"
            "- Clinical Prioritisation: ACMG Tier 1-2 (n=148)\n"
        )
        items = parse_smartart_outline(outline)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0].title, "Cohort Screening")
        self.assertEqual(items[0].subtitle, "Baseline Exomes")
        self.assertEqual(items[0].metric, "n=5,927")
        self.assertEqual(items[0].children, ["Target depth >= 30x", "Sex-concordant QC"])
        self.assertEqual(items[1].metric, "4,120")

    def test_all_9_layouts_across_all_4_palettes_valid_xml_and_geometry(self):
        outline = (
            "- Ingestion: Validate inputs (1000)\n"
            "  - Schema check\n"
            "- Filtering: Quality gate (620)\n"
            "  - Depth >= 20x\n"
            "- Ensemble: Consensus merge (240)\n"
            "  - Reciprocal overlap\n"
            "- Reporting: Clinical sign-out (45)\n"
            "  - Audit trail\n"
        )
        for layout in self.EXPECTED_LAYOUTS:
            for palette in self.EXPECTED_PALETTES:
                svg = render_smartart_svg(
                    layout, outline, palette=palette, title=f"Diagram: {layout}"
                )
                root = ET.fromstring(svg)
                self.assertTrue(root.tag.endswith("svg"))
                self.assertIn("viewBox", root.attrib)
                self.assertEqual(root.attrib.get("data-flowsketch-layout"), layout)

        # Verify specific geometric primitives on key layouts
        svg_cycle = render_smartart_svg("circular_cycle", outline, title="Feedback Loop")
        self.assertIn("marker-end", svg_cycle)
        self.assertIn(" A ", svg_cycle)  # true SVG elliptical/circular arc command

        svg_venn2 = render_smartart_svg(
            "venn_diagram",
            "- Read-Depth Callers: ExomeDepth & XHMM\n- Assembly Callers: SvABA\n- Overlap: High-Confidence Calls\n",
            title="2-Set Venn",
        )
        self.assertEqual(svg_venn2.count("<circle "), 2)
        self.assertIn("fill-opacity", svg_venn2)
        venn2_text = " ".join(t.strip() for t in ET.fromstring(svg_venn2).itertext() if t.strip())
        self.assertIn("High-Confidence Calls", venn2_text)

        svg_venn3 = render_smartart_svg(
            "venn_diagram",
            "- Read Depth: HMM\n- Split Read: Breakends\n- ML Prioritisation: CatBoost\n- Consensus: Validated Core\n",
            title="3-Set Venn",
        )
        self.assertEqual(svg_venn3.count("<circle "), 3)
        venn3_text = " ".join(t.strip() for t in ET.fromstring(svg_venn3).itertext() if t.strip())
        self.assertIn("Validated Core", venn3_text)

        svg_matrix = render_smartart_svg("matrix_2x2", outline, title="SWOT")
        for q in ("Q1", "Q2", "Q3", "Q4"):
            self.assertIn(q, svg_matrix)

        svg_target = render_smartart_svg("concentric_target", outline, title="Target Rings")
        self.assertIn("<polyline", svg_target)

    def test_xss_escaping_and_invalid_args(self):
        hostile_outline = (
            '- <script>alert("xss")</script>: Body & "quotes" <img src=x onerror=alert(1)>\n'
            "  - Child \x00\x07<svg onload=evil()>\n"
            "- Stage 2: Safe & Sound > 95% < 100%\n"
            "- Stage 3: 'single' & \"double\"\n"
        )
        hostile_title = 'Title <script>alert("t")</script> & "x"'
        for layout in self.EXPECTED_LAYOUTS:
            svg = render_smartart_svg(layout, hostile_outline, title=hostile_title)
            root = ET.fromstring(svg)
            # Zero injected <script> or <img> child elements anywhere in the SVG tree
            tags = {el.tag.rsplit("}", 1)[-1].lower() for el in root.iter()}
            self.assertNotIn("script", tags)
            self.assertNotIn("img", tags)
            self.assertNotIn("<script>", svg)
            self.assertIn("&lt;script&gt;", svg)

        with self.assertRaises(ValueError):
            render_smartart_svg("nonexistent_layout", "- A\n- B")
        with self.assertRaises(ValueError):
            render_smartart_svg("pyramid", "- A\n- B", palette="neon_invalid")

    def test_smartart_edge_cases_empty_single_and_dict_items(self):
        dict_items = [
            {"title": "Core", "subtitle": "Central Engine", "metric": "100%", "children": ["Fast", "Offline"]},
            {"title": "Export", "subtitle": "Vector SVG", "children": ["Zoom-infinite"]},
        ]
        for layout in self.EXPECTED_LAYOUTS:
            for payload in ("", "- Solo Node: Standalone", dict_items):
                svg = render_smartart_svg(layout, payload, palette="academic_navy", title="Edge Case")
                root = ET.fromstring(svg)
                self.assertTrue(root.tag.endswith("svg"))


# ==============================================================================
# 2. Zero-Cloud Multi-Author Collaboration (3-Way Merge, .mwreview, LAN PIN)
# ==============================================================================


class TestCollabMergeReviewBundleAndLanPairing(unittest.TestCase):
    def test_three_way_merge_clean_convergent_and_criticmarkup_conflict(self):
        base = (
            "# Introduction\n\n"
            "Paragraph one establishes the genomic background.\n\n"
            "Paragraph two describes the cohort sampling frame.\n\n"
            "Paragraph three outlines the evaluation protocol.\n"
        )
        # 1. Clean non-overlapping auto-merge
        local_clean = base.replace(
            "Paragraph one establishes the genomic background.",
            "Paragraph one establishes the clinical exome background.",
        )
        remote_clean = base.replace(
            "Paragraph three outlines the evaluation protocol.",
            "Paragraph three outlines the target-aware evaluation protocol.",
        )
        res_clean = three_way_merge_markdown(base, local_clean, remote_clean, "Alice", "Bob")
        self.assertIsInstance(res_clean, MergeResult)
        self.assertFalse(res_clean.has_conflicts)
        self.assertEqual(res_clean.conflict_count, 0)
        self.assertEqual(res_clean.auto_merged_local, 1)
        self.assertEqual(res_clean.auto_merged_remote, 1)
        self.assertIn("clinical exome background", res_clean.merged_text)
        self.assertIn("target-aware evaluation protocol", res_clean.merged_text)
        self.assertNotIn("{>>CONFLICT", res_clean.merged_text)

        # 2. Convergent identical edit by both sides -> 0 conflicts
        res_conv = three_way_merge_markdown(base, local_clean, local_clean, "Alice", "Bob")
        self.assertFalse(res_conv.has_conflicts)
        self.assertEqual(res_conv.convergent_edits, 1)

        # 3. True conflict on paragraph 2 + clean non-overlapping edit on paragraph 3
        local_conf = base.replace(
            "Paragraph two describes the cohort sampling frame.",
            "Paragraph two describes the 505-proband cohort frame.",
        )
        remote_conf = (
            base.replace(
                "Paragraph two describes the cohort sampling frame.",
                "Paragraph two describes the multi-site African cohort frame.",
            ).replace(
                "Paragraph three outlines the evaluation protocol.",
                "Paragraph three details the GroupKFold evaluation protocol.",
            )
        )
        res_conf = three_way_merge_markdown(base, local_conf, remote_conf, "Local Author", "Supervisor")
        self.assertTrue(res_conf.has_conflicts)
        self.assertEqual(res_conf.conflict_count, 1)
        self.assertIn("{>>CONFLICT #1: Local Author vs Supervisor<<}", res_conf.merged_text)
        self.assertIn("505-proband cohort frame", res_conf.merged_text)
        self.assertIn("multi-site African cohort frame", res_conf.merged_text)
        # Non-overlapping paragraph 3 still auto-merged cleanly!
        self.assertIn("GroupKFold evaluation protocol", res_conf.merged_text)
        self.assertEqual(res_conf.auto_merged_remote, 1)

    def test_mwreview_bundle_roundtrip_tamper_rejection_and_encrypted_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN2_rev_") as tmp:
            base_md = "# Methods\n\nAlpha baseline paragraph.\n\nBeta baseline paragraph.\n"
            local_md = "# Methods\n\nAlpha refined locally.\n\nBeta baseline paragraph.\n"
            reviewer_md = "# Methods\n\nAlpha baseline paragraph.\n\nBeta expanded by co-author.\n"
            comments = [{"id": "c1", "author": "Prof Reviewer", "text": "Clarify threshold.", "line_no": 3}]
            changes = [{"id": "t1", "change_type": "ins", "text": "expanded by co-author", "author": "Prof Reviewer"}]

            # 1. Unencrypted HashReceipt .mwreview roundtrip
            bundle_plain = os.path.join(tmp, "review_plain.mwreview")
            exp_info = export_review_bundle(
                reviewer_md, comments, changes, "Prof Reviewer", bundle_plain, password=None
            )
            self.assertFalse(exp_info["encrypted"])
            self.assertEqual(len(exp_info["bundle_digest"]), 64)

            with zipfile.ZipFile(bundle_plain, "r") as zf:
                self.assertEqual(set(zf.namelist()), {"manifest.json", "manuscript.md", "review_notes.json"})

            imp_plain = import_and_merge_review_bundle(bundle_plain, base_md, local_md)
            self.assertTrue(imp_plain.verified)
            self.assertFalse(imp_plain.encrypted)
            self.assertFalse(imp_plain.merge.has_conflicts)
            self.assertIn("Alpha refined locally.", imp_plain.merged_markdown)
            self.assertIn("Beta expanded by co-author.", imp_plain.merged_markdown)
            self.assertEqual(len(imp_plain.comments), 1)
            self.assertEqual(len(imp_plain.tracked_changes), 1)

            # 2a. Tamper manuscript.md inside ZIP -> MUST fail closed!
            tampered_md = os.path.join(tmp, "tampered_md.mwreview")
            with zipfile.ZipFile(bundle_plain, "r") as zin, zipfile.ZipFile(tampered_md, "w") as zout:
                for name in zin.namelist():
                    data = zin.read(name)
                    if name == "manuscript.md":
                        data = data + b"\nInjected rogue text.\n"
                    zout.writestr(name, data)
            with self.assertRaises(ReviewBundleTamperError):
                import_and_merge_review_bundle(tampered_md, base_md, local_md)

            # 2b. Tamper manifest reviewer metadata -> bundle_digest catches it!
            tampered_meta = os.path.join(tmp, "tampered_meta.mwreview")
            with zipfile.ZipFile(bundle_plain, "r") as zin, zipfile.ZipFile(tampered_meta, "w") as zout:
                for name in zin.namelist():
                    data = zin.read(name)
                    if name == "manifest.json":
                        obj = json.loads(data.decode("utf-8"))
                        obj["reviewer"] = "Impostor"
                        data = json.dumps(obj).encode("utf-8")
                    zout.writestr(name, data)
            with self.assertRaises(ReviewBundleTamperError):
                verify_review_bundle(tampered_meta)

            # 2c. Inject extra unsigned file -> rejected!
            tampered_extra = os.path.join(tmp, "tampered_extra.mwreview")
            with zipfile.ZipFile(bundle_plain, "r") as zin, zipfile.ZipFile(tampered_extra, "w") as zout:
                for name in zin.namelist():
                    zout.writestr(name, zin.read(name))
                zout.writestr("unsigned_extra.txt", b"sneaky payload")
            with self.assertRaises(ReviewBundleTamperError):
                verify_review_bundle(tampered_extra)

            # 3. Encrypted .mwreview roundtrip (.mwvault envelope)
            bundle_enc = os.path.join(tmp, "review_secret.mwreview")
            pw = "ZeroCloud-Review-Key#2027"
            exp_enc = export_review_bundle(
                reviewer_md, comments, changes, "Dr CoAuthor", bundle_enc, password=pw, iterations=10_000
            )
            self.assertTrue(exp_enc["encrypted"])
            raw_enc = pathlib.Path(bundle_enc).read_bytes()
            self.assertTrue(raw_enc.startswith(b"MWVAULT1"))
            self.assertNotIn(b"Beta expanded by co-author", raw_enc)

            # Missing password -> ReviewBundleError; Wrong password -> ReviewBundleTamperError
            with self.assertRaises(ReviewBundleError):
                import_and_merge_review_bundle(bundle_enc, base_md, local_md, password=None)
            with self.assertRaises(ReviewBundleTamperError):
                import_and_merge_review_bundle(bundle_enc, base_md, local_md, password="WrongPassword!")

            # Flip 1 bit in encrypted ciphertext -> fails closed!
            flipped_enc = os.path.join(tmp, "review_flipped.mwreview")
            mut = bytearray(raw_enc)
            mut[-1] ^= 0x01
            pathlib.Path(flipped_enc).write_bytes(bytes(mut))
            with self.assertRaises(ReviewBundleTamperError):
                import_and_merge_review_bundle(flipped_enc, base_md, local_md, password=pw)

            # Valid password succeeds cleanly!
            imp_enc = import_and_merge_review_bundle(bundle_enc, base_md, local_md, password=pw)
            self.assertTrue(imp_enc.verified)
            self.assertTrue(imp_enc.encrypted)
            self.assertFalse(imp_enc.merge.has_conflicts)
            self.assertIn("Beta expanded by co-author.", imp_enc.merged_markdown)

    def test_lan_pairing_session_pin_verify_replay_guard_and_merge(self):
        host = LanPairingSession(peer_id="Alice", iterations=10_000)
        self.assertRegex(host.pin, r"^\d{6}$")

        peer_ok = LanPairingSession(peer_id="Bob", pin=host.pin, iterations=10_000)
        wrong_pin = f"{(int(host.pin) + 1) % 1_000_000:06d}"
        peer_bad = LanPairingSession(peer_id="Mallory", pin=wrong_pin, iterations=10_000)

        t0 = 1_750_000_000.0
        hs_bad = peer_bad.create_handshake(now=t0)
        self.assertFalse(host.verify_peer_handshake(hs_bad, now=t0 + 1.0))
        self.assertEqual(host.paired_peers, [])

        # Tampered handshake proof rejected
        hs_ok = peer_ok.create_handshake(now=t0)
        hs_tampered = dict(hs_ok)
        hs_tampered["proof_hex"] = ("0" if hs_ok["proof_hex"][0] != "0" else "1") + hs_ok["proof_hex"][1:]
        self.assertFalse(host.verify_peer_handshake(hs_tampered, now=t0 + 1.0))

        # Stale handshake outside skew window rejected
        self.assertFalse(host.verify_peer_handshake(hs_ok, now=t0 + 999.0))

        # Valid handshake succeeds once, and exact replay fails!
        self.assertTrue(host.verify_peer_handshake(hs_ok, now=t0 + 2.0))
        self.assertEqual(host.paired_peers, ["Bob"])
        self.assertFalse(host.verify_peer_handshake(hs_ok, now=t0 + 3.0))

        # Authenticated sync payload runs 3-way merge cleanly
        base = "P1 original.\n\nP2 original.\n"
        local = "P1 Alice edit.\n\nP2 original.\n"
        remote = "P1 original.\n\nP2 Bob edit.\n"
        payload = peer_ok.create_sync_payload(remote, doc_id="ch1", now=t0 + 4.0)

        # Tampered payload rejected
        bad_payload = dict(payload)
        bad_payload["manuscript_md"] = "P1 hacked.\n"
        with self.assertRaises(PermissionError):
            host.receive_and_merge_sync_payload(bad_payload, base, local, now=t0 + 5.0)

        # Valid payload merges cleanly
        merged = host.receive_and_merge_sync_payload(payload, base, local, now=t0 + 5.0)
        self.assertFalse(merged.has_conflicts)
        self.assertIn("P1 Alice edit.", merged.merged_text)
        self.assertIn("P2 Bob edit.", merged.merged_text)

        # Exact replay of sync payload rejected!
        with self.assertRaises(PermissionError):
            host.receive_and_merge_sync_payload(payload, base, local, now=t0 + 6.0)


# ==============================================================================
# 3. Pure-Python OLE2 MS-CFB Reader + Universal Import Encrypted PDF Guard
# ==============================================================================


class TestOle2CfbReaderAndUniversalImport(unittest.TestCase):
    def test_synthetic_ole2_cfb_fib_piece_table_ministream_and_universal_import(self):
        cp_prose = "Chapter One: Exome Copy Number Variation.\rBaseline compressed CP1252 piece.\r"
        u16_prose = "Unicode piece with precision metrics: \u03b1=0.05 and F1=0.94.\r"
        word_bytes, table1_bytes = _build_word_fib_and_table(cp_prose, u16_prose, use_1table=True)

        # Ensure table1_bytes (< 4096) exercises MiniFAT/MiniStream while word_bytes can be > 4096 too
        word_large = word_bytes.ljust(5120, b"\x00")
        cfb_bytes = _build_synthetic_ole2_cfb(
            {"WordDocument": word_large, "1Table": table1_bytes},
            use_ministream=True,
            mini_cutoff=4096,
        )

        # Direct Ole2CompoundFile inspection
        cfb = Ole2CompoundFile(cfb_bytes)
        self.assertEqual(cfb.sector_size, 512)
        self.assertTrue(cfb.has_stream("WordDocument"))
        self.assertTrue(cfb.has_stream("1Table"))
        self.assertEqual(cfb.read_stream("1Table"), table1_bytes)
        self.assertEqual(cfb.read_stream("WordDocument"), word_large)

        # Full MS-DOC FIB + Clx/PlcPcd extraction (both CP1252 and UTF-16LE pieces!)
        res = extract_ole2_word_text(cfb_bytes, strict_cfb=True)
        self.assertEqual(res.extraction_method, "fib_piece_table")
        self.assertIn("Chapter One: Exome Copy Number Variation.", res.text)
        self.assertIn("Baseline compressed CP1252 piece.", res.text)
        self.assertIn("Unicode piece with precision metrics: \u03b1=0.05 and F1=0.94.", res.text)

        # Wire-through check via universal_import.import_any_input for BOTH .doc and .dot!
        with tempfile.TemporaryDirectory(prefix="mw_waveN2_ole2_") as tmp:
            for ext, exp_fmt in ((".doc", "doc_legacy"), (".dot", "dot_legacy")):
                fp = os.path.join(tmp, f"thesis_draft{ext}")
                pathlib.Path(fp).write_bytes(cfb_bytes)
                doc = import_any_input(fp)
                self.assertEqual(doc.detected_format, exp_fmt)
                self.assertEqual(doc.metadata["extraction_method"], "fib_piece_table")
                self.assertIn("Chapter One: Exome Copy Number Variation.", doc.markdown)
                self.assertIn("F1=0.94", doc.markdown)

    def test_ole2_encryption_cycle_corrupt_and_size_cap_protection(self):
        # 1. EncryptedPackage stream inside full MS-CFB -> rejected cleanly
        enc_cfb = _build_synthetic_ole2_cfb({"EncryptedPackage": b"\x01\x02\x03\x04" * 16})
        with self.assertRaises(Ole2EncryptedError):
            extract_ole2_word_text(enc_cfb, strict_cfb=True)

        # 2. FIB fEncrypted=1 flag inside WordDocument -> rejected cleanly
        w_enc, t_enc = _build_word_fib_and_table("Secret text\r", "", encrypted_flag=True)
        fib_enc_cfb = _build_synthetic_ole2_cfb({"WordDocument": w_enc, "1Table": t_enc})
        with self.assertRaises(Ole2EncryptedError):
            extract_ole2_word_text(fib_enc_cfb, strict_cfb=True)

        # 3. FAT cycle attack (sector 2 -> sector 3 -> sector 2) -> Ole2CorruptError (no hang!)
        good = bytearray(_build_synthetic_ole2_cfb({"WordDocument": b"A" * 5120}, use_ministream=False))
        # FAT is at sector 0 -> byte offset 512. WordDocument starts at sector 2. Point 2->3 and 3->2!
        struct.pack_into("<II", good, 512 + 2 * 4, 3, 2)
        with self.assertRaises(Ole2CorruptError) as cyc_ctx:
            extract_ole2_word_text(bytes(good), strict_cfb=True)
        self.assertIn("cyclic", str(cyc_ctx.exception).lower())

        # 4. MiniFAT cycle attack -> Ole2CorruptError
        small_cfb = bytearray(_build_synthetic_ole2_cfb({"WordDocument": b"Hello MiniStream!" * 10}, use_ministream=True))
        # Find MiniFAT sector from header offset 60
        first_mf_sec = struct.unpack_from("<I", small_cfb, 60)[0]
        mf_off = (first_mf_sec + 1) * 512
        # Point mini-sector 0 -> 1 and 1 -> 0!
        struct.pack_into("<II", small_cfb, mf_off, 1, 0)
        with self.assertRaises(Ole2CorruptError) as mcyc_ctx:
            extract_ole2_word_text(bytes(small_cfb), strict_cfb=True)
        self.assertIn("cyclic", str(mcyc_ctx.exception).lower())

        # 5. Truncated/corrupt header & oversized > 32 MiB rejected fail-closed
        with self.assertRaises(Ole2CorruptError):
            Ole2CompoundFile(OLE2_MAGIC + b"\x00" * 100)
        with self.assertRaises(Ole2CorruptError):
            extract_ole2_word_text(OLE2_MAGIC + b"\x00" * (MAX_OLE2_BYTES + 16))

        # 6. Encrypted .doc rejected via universal_import with UniversalImportError
        with tempfile.TemporaryDirectory(prefix="mw_waveN2_encdoc_") as tmp:
            p_enc = os.path.join(tmp, "locked.doc")
            pathlib.Path(p_enc).write_bytes(fib_enc_cfb)
            with self.assertRaises(UniversalImportError):
                import_any_input(p_enc)

    def test_ole2_difat_cycle_and_oob_sector_rejected(self):
        # DIFAT self-loop at sector 2: last uint32 of sector 2 points back to sector 2!
        base_cfb = bytearray(_build_synthetic_ole2_cfb({"WordDocument": b"Hello" * 200}, use_ministream=False))
        # Point header first_difat_sector (offset 68) to sector 2, num_difat_sectors (offset 72) = 5
        struct.pack_into("<II", base_cfb, 68, 2, 5)
        # In sector 2 (offset 512 + 2*512 = 1536), set next-DIFAT pointer (last 4 bytes) to 2
        struct.pack_into("<I", base_cfb, (2 + 1) * 512 + 508, 2)
        with self.assertRaises(Ole2CorruptError) as dctx:
            Ole2CompoundFile(bytes(base_cfb))
        self.assertIn("difat", str(dctx.exception).lower())

        # Out-of-bounds directory sector pointer (sector 9999)
        oob_cfb = bytearray(_build_synthetic_ole2_cfb({"WordDocument": b"Hello" * 10}))
        struct.pack_into("<I", oob_cfb, 48, 9999)
        with self.assertRaises(Ole2CorruptError):
            Ole2CompoundFile(bytes(oob_cfb))

    def test_universal_import_encrypted_pdf_mw_e018_and_unencrypted_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="mw_waveN2_pdf_") as tmp:
            # 1. Encrypted PDF MUST return structured UniversalImportError with MW-E018!
            enc_pdf_path = os.path.join(tmp, "locked_manuscript.pdf")
            enc_pdf_bytes = (
                b"%PDF-1.4\n"
                b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
                b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n"
                b"3 0 obj\n<< /Filter /Standard /V 2 /R 3 /Length 128 >>\nendobj\n"
                b"trailer\n<< /Size 4 /Root 1 0 R /Encrypt 3 0 R >>\n"
                b"startxref\n0\n%%EOF\n"
            )
            pathlib.Path(enc_pdf_path).write_bytes(enc_pdf_bytes)
            self.assertEqual(detect_input_format(enc_pdf_path), "pdf")
            with self.assertRaises(UniversalImportError) as pdf_ctx:
                import_any_input(enc_pdf_path)
            self.assertEqual(pdf_ctx.exception.error_code, "MW-E018")
            self.assertIn("password", str(pdf_ctx.exception).lower())

            # 2. Unencrypted native PDF (both uncompressed and FlateDecode) imports cleanly!
            md_src = "# Overview\n\nPure stdlib PDF roundtrip check.\n"
            for comp, fn in ((False, "plain.pdf"), (True, "compressed.pdf")):
                p = os.path.join(tmp, fn)
                write_native_pdf(md_src, p, title="PDF Roundtrip", author="Tester", compress=comp)
                doc = import_any_input(p)
                self.assertEqual(doc.detected_format, "pdf")
                self.assertEqual(doc.title, "PDF Roundtrip")
                self.assertIn("Pure stdlib PDF roundtrip check.", doc.markdown)


# ==============================================================================
# 4. Zero-TeX Native PDF 1.4 Fallback Writer
# ==============================================================================


class TestNativePdfFallback(unittest.TestCase):
    def test_multipage_booktabs_roman_arabic_outlines_and_exact_xref(self):
        long_para = (
            "Copy number variation detection from clinical exome sequencing requires "
            "robust multi-caller consensus integration, GC-bias normalization, and "
            "calibrated confidence estimation across heterogeneous capture kits. "
        ) * 14

        md = (
            "<!-- frontmatter -->\n"
            "# Abstract\n\n"
            f"{long_para}\n\n"
            "<!-- pagebreak -->\n"
            "# Acknowledgements\n\n"
            "We acknowledge institutional compute infrastructure and clinical collaborators.\n\n"
            "<!-- mainmatter -->\n"
            "# Chapter 1: Introduction\n\n"
            f"{long_para}\n\n"
            "## 1.1 Research Objectives\n\n"
            "- Develop an offline multi-caller consensus workflow.\n"
            "- Validate precision and recall on benchmark cohorts.\n\n"
            "> Quality control prevents catastrophic false-positive library bursts.\n\n"
            "# Chapter 2: Empirical Benchmark\n\n"
            "| Caller | Precision | Recall | F1 Score |\n"
            "| --- | --- | --- | --- |\n"
            "| ExomeDepth | 0.89 | 0.91 | 0.90 |\n"
            "| GATK-gCNV | 0.93 | 0.94 | 0.93 |\n"
            "| Ensemble | 0.96 | 0.95 | 0.95 |\n\n"
            "```python\n"
            "def f1(p, r):\n"
            "    return 2 * p * r / (p + r)\n"
            "```\n\n"
            f"{long_para}\n"
        )

        pdf = markdown_to_native_pdf_bytes(
            md, title="Doctoral Benchmark Report", author="A. Researcher"
        )
        # 1. Valid PDF 1.4 header & EOF
        self.assertTrue(pdf.startswith(b"%PDF-1.4\n"))
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))

        # 2. Multi-page count (>= 4 pages across frontmatter + mainmatter)
        m_count = re.search(rb"/Type /Pages /Kids \[[^\]]+\] /Count (\d+)", pdf)
        self.assertIsNotNone(m_count)
        page_count = int(m_count.group(1))
        self.assertGreaterEqual(page_count, 4)

        # 3. Booktabs rules (heavy 1.20 w top/bottom rules + medium 0.60 w midrule) & table cells
        self.assertIn(b"1.20 w", pdf)
        self.assertIn(b"0.60 w", pdf)
        self.assertIn(b"(ExomeDepth) Tj", pdf)
        self.assertIn(b"(Ensemble) Tj", pdf)

        # 4. Roman (i, ii) vs Arabic (1, 2) section page numbering in /PageLabels AND drawn footers
        self.assertIn(b"/PageLabels", pdf)
        self.assertIn(b"/S /r", pdf)
        self.assertIn(b"/S /D", pdf)
        self.assertIn(b"(i) Tj", pdf)
        self.assertIn(b"(ii) Tj", pdf)
        self.assertIn(b"(1) Tj", pdf)
        self.assertIn(b"(2) Tj", pdf)

        # 5. Clickable hierarchical /Outlines bookmark tree with /Dest [/XYZ]
        self.assertIn(b"/Type /Outlines", pdf)
        self.assertIn(b"/PageMode /UseOutlines", pdf)
        self.assertIn(b"(Chapter 1: Introduction)", pdf)
        self.assertIn(b"(1.1 Research Objectives)", pdf)
        self.assertIn(b"/Dest [", pdf)
        self.assertIn(b"/XYZ 0 ", pdf)

        # 6. Verify EVERY xref byte offset points cleanly to its exact `<oid> 0 obj`!
        m_sxref = re.search(rb"startxref\n(\d+)\n%%EOF", pdf)
        self.assertIsNotNone(m_sxref)
        xref_off = int(m_sxref.group(1))
        self.assertTrue(pdf[xref_off:].startswith(b"xref\n"))
        xref_block = pdf[xref_off:].split(b"trailer")[0].decode("ascii").splitlines()
        entries = [ln for ln in xref_block[2:] if ln.strip()]
        self.assertGreater(len(entries), 5)
        for oid, entry_line in enumerate(entries):
            if oid == 0:
                self.assertTrue(entry_line.startswith("0000000000 65535 f"))
                continue
            byte_off = int(entry_line.split()[0])
            expected_hdr = f"{oid} 0 obj\n".encode("ascii")
            self.assertEqual(
                pdf[byte_off : byte_off + len(expected_hdr)],
                expected_hdr,
                f"XREF mismatch for object {oid} at offset {byte_off}",
            )

    def test_native_pdf_auto_roman_frontmatter_and_multipage_booktabs_spillover(self):
        table_rows = "".join(f"| Cohort-{i:02d} | {0.80 + (i % 15) * 0.01:.2f} | Pass |\n" for i in range(55))
        md = (
            "# Abstract\n\n"
            "Automatic frontmatter detection yields Roman page i.\n\n"
            "# Chapter 1: Multi-Page Booktabs Table\n\n"
            "## 1.1 Cohort Summary\n\n"
            "| Cohort | F1 | Status |\n"
            "| --- | --- | --- |\n"
            f"{table_rows}"
        )
        pdf = markdown_to_native_pdf_bytes(md, title="Auto Paging Test", author="Researcher")
        self.assertTrue(pdf.startswith(b"%PDF-1.4\n"))
        self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
        self.assertIn(b"/S /r /St 1", pdf)
        self.assertIn(b"/S /D /St 1", pdf)
        # Table header repeated across page break (>= 2 occurrences of header cell)
        self.assertGreaterEqual(pdf.count(b"(Cohort) Tj"), 2)
        m_count = re.search(rb"/Type /Pages /Kids \[[^\]]+\] /Count (\d+)", pdf)
        self.assertIsNotNone(m_count)
        self.assertGreaterEqual(int(m_count.group(1)), 3)


# ==============================================================================
# 5. Static Hygiene & Zero Silent-Except AST Verification
# ==============================================================================


class TestWaveN2StaticHygiene(unittest.TestCase):
    def test_zero_pyqt_zero_eval_exec_zero_silent_except_and_zero_forbidden_tokens(self):
        forbidden_tokens = (
            "".join(("E", "G", "A", "F")),
            "".join(("E", "G", "A", "N")),
            "".join(("D", "3", "S")),
        )
        owned_files = (
            "multi_writer/export/flowsketch_smartart.py",
            "multi_writer/core/collab_merge.py",
            "multi_writer/core/ole2_reader.py",
            "multi_writer/core/universal_import.py",
            "multi_writer/core/native_pdf_fallback.py",
            "tests/test_waveN2_smartart_collab_ole2.py",
        )
        for rel in owned_files:
            full = REPO_ROOT / rel
            text = full.read_text(encoding="utf-8")
            for tok in forbidden_tokens:
                self.assertNotIn(tok, text, f"Forbidden cohort token found in {rel}")
            tree = ast.parse(text, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(alias.name.startswith("PyQt"), f"PyQt import in {rel}")
                elif isinstance(node, ast.ImportFrom):
                    self.assertFalse((node.module or "").startswith("PyQt"), f"PyQt import in {rel}")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec"), f"Forbidden {node.func.id} in {rel}")
                elif isinstance(node, ast.ExceptHandler):
                    body = node.body
                    is_silent = len(body) == 1 and (
                        isinstance(body[0], ast.Pass)
                        or (
                            isinstance(body[0], ast.Expr)
                            and isinstance(body[0].value, ast.Constant)
                            and body[0].value.value is Ellipsis
                        )
                    )
                    self.assertFalse(is_silent, f"Silent except...pass in {rel}:{node.lineno}")


if __name__ == "__main__":
    unittest.main()
