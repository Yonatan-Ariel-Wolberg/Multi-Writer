"""
Comprehensive Unit, Integration, Adversarial & Live Ghostscript Tests for
PaperScope Pure-Python PDF Toolkit & Annotator (`multi_writer.references.pdf_toolkit`).

Covers:
  1. Merging 2+ multi-page PDFs (uncompressed & FlateDecode compressed) with exact
     page count & text preservation and sequential object renumbering.
  2. Splitting & page range extraction ("2-3", "1,4", sequences) + fixed-size chunking.
  3. Reordering, deleting & rotating pages (0, 90, 180, 270; rejecting 45, -90, 360).
  4. Adding & extracting ISO 32000 /Text sticky notes & /Highlight annotations
     (/QuadPoints, /C RGB) + JSON, Markdown & BiblioDesk highlight export round-trips.
  5. Diagonal semi-transparent watermarking, headers, footers & "Page X of Y" stamping.
  6. Editing /Info metadata & complete POPIA/blind-review scrubbing (/Info, XMP /Metadata,
     /PieceInfo, dead objects).
  7. Fail-closed rejection of encrypted PDFs (/Encrypt) and >100 MiB payloads.
  8. Live Ghostscript (`/usr/bin/gs -q -dNOPAUSE -dBATCH -sDEVICE=nullpage`) verification
     asserting exit code 0 and empty stderr on all emitted PDFs.
  9. Pure-Python stdlib independence (with optional pypdf disabled), atomic file wrappers,
     PathSecurity confinement, and AST commercial-safety hygiene checks.
"""

from __future__ import annotations

import ast
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from typing import Dict, List
from unittest import mock

from multi_writer.core.native_pdf_fallback import markdown_to_native_pdf_bytes
from multi_writer.core.security import SecurityError
from multi_writer.references import pdf_toolkit as tk
from multi_writer.references.pdf_reader import LocalPdfDocument

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
GS_BIN = "/usr/bin/gs"


def _make_multipage_pdf(
    doc_label: str,
    num_pages: int = 4,
    *,
    author: str = "Dr. Alice Researcher",
    compress: bool = False,
) -> bytes:
    """Generate a real multi-page PDF using Multi-Writer's native PDF generator."""
    sections: List[str] = []
    for p in range(1, num_pages + 1):
        if p > 1:
            sections.append("<!-- pagebreak -->")
        sections.append(
            f"# {doc_label} Section {p}\n\n"
            f"Unique marker token: {doc_label}_PAGE_{p}_VERIFIED.\n\n"
            f"This paragraph belongs strictly to {doc_label} page {p} of {num_pages} "
            f"and validates intact content stream preservation across PDF transformations.\n"
        )
    md = "\n".join(sections)
    return markdown_to_native_pdf_bytes(
        md,
        title=f"{doc_label} Master Document",
        author=author,
        auto_roman_frontmatter=False,
        compress=compress,
    )


def _inject_xmp_and_pieceinfo(pdf_bytes: bytes, personal_marker: str, path_marker: str) -> bytes:
    """
    Build a structurally valid PDF derived from `pdf_bytes` that embeds both an XMP
    `/Metadata` XML stream and `/PieceInfo` in `/Catalog`, for testing POPIA scrubbing.
    """
    doc = tk._ParsedPdfDocument(pdf_bytes)
    builder = tk._PdfBuilder(version="1.4")
    for orig_pid, pdict in doc.get_pages():
        builder.append_page(doc, orig_pid, pdict)

    xmp_xml = (
        '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
        '  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '    <rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f"      <dc:creator><rdf:Seq><rdf:li>{personal_marker}</rdf:li></rdf:Seq></dc:creator>\n"
        f"      <xmp:CreatorTool>ProprietaryTool at {path_marker}</xmp:CreatorTool>\n"
        "    </rdf:Description>\n"
        "  </rdf:RDF>\n"
        "</x:xmpmeta>\n"
        '<?xpacket end="w"?>\n'
    ).encode("utf-8")

    xmp_stream = tk.PdfStream(
        tk.PdfDict({
            "Type": tk.PdfName("Metadata"),
            "Subtype": tk.PdfName("XML"),
        }),
        xmp_xml,
    )
    xmp_ref = builder.add_obj(xmp_stream)
    piece_ref = builder.add_obj(
        tk.PdfDict({
            "SourceTool": tk.PdfDict({
                "Private": tk.PdfString.from_text(f"Leaked path: {path_marker}"),
            })
        })
    )
    builder.catalog_extra["Metadata"] = xmp_ref
    builder.catalog_extra["PieceInfo"] = piece_ref
    builder.set_info_dict(
        tk.PdfDict({
            "Title": tk.PdfString.from_text("Confidential Blind Review Manuscript"),
            "Author": tk.PdfString.from_text(personal_marker),
            "Creator": tk.PdfString.from_text(f"CustomCreator ({path_marker})"),
            "Producer": tk.PdfString.from_text("LeakProducer Engine v9"),
            "Subject": tk.PdfString.from_text("Internal Pre-Submission Draft"),
            "Keywords": tk.PdfString.from_text("confidential, blind-review"),
        })
    )
    return builder.build_bytes()


def _assert_pdf_framing(tc: unittest.TestCase, pdf_bytes: bytes) -> Dict[str, object]:
    """Assert every emitted PDF starts with `%PDF-` and ends cleanly with valid `xref` + `%%EOF`."""
    tc.assertIsInstance(pdf_bytes, bytes)
    tc.assertTrue(pdf_bytes.startswith(b"%PDF-"), "Emitted PDF must start with %PDF-")
    tc.assertTrue(pdf_bytes.rstrip().endswith(b"%%EOF"), "Emitted PDF must end cleanly with %%EOF")
    tc.assertIn(b"\nxref\n", pdf_bytes, "Emitted PDF must contain a valid xref table")
    tc.assertIn(b"\nstartxref\n", pdf_bytes, "Emitted PDF must contain startxref")
    info = tk.validate_pdf_bytes(pdf_bytes)
    tc.assertTrue(info["valid"])
    return info


class TestPageLensPdfToolkitCore(unittest.TestCase):
    """End-to-end tests for all 6 core PDF Toolkit operations and edge cases."""

    def setUp(self) -> None:
        self.pdf_a = _make_multipage_pdf("ALPHA", num_pages=3, author="Prof. Ada Lovelace")
        self.pdf_b = _make_multipage_pdf("BETA", num_pages=2, author="Dr. Alan Turing")
        self.pdf_4p = _make_multipage_pdf("DELTA", num_pages=4, author="Dr. Rosalind Franklin")
        self.pdf_5p = _make_multipage_pdf("EPSILON", num_pages=5, author="Dr. Barbara McClintock")

    # 1. Merge 2+ multi-page PDFs
    def test_01_merge_two_multipage_pdfs_and_text_preservation(self) -> None:
        merged = tk.merge_pdfs([self.pdf_a, self.pdf_b], title="Combined Alpha + Beta")
        val = _assert_pdf_framing(self, merged)
        self.assertEqual(val["page_count"], 5)

        pages_text = tk.extract_pdf_text_pages(merged)
        self.assertEqual(len(pages_text), 5)
        self.assertIn("ALPHA_PAGE_1_VERIFIED", pages_text[0])
        self.assertIn("ALPHA_PAGE_2_VERIFIED", pages_text[1])
        self.assertIn("ALPHA_PAGE_3_VERIFIED", pages_text[2])
        self.assertIn("BETA_PAGE_1_VERIFIED", pages_text[3])
        self.assertIn("BETA_PAGE_2_VERIFIED", pages_text[4])

        meta = tk.get_pdf_metadata(merged)
        self.assertEqual(meta.get("Title"), "Combined Alpha + Beta")

    def test_01b_merge_flate_compressed_and_uncompressed_pdfs(self) -> None:
        comp_pdf = _make_multipage_pdf("COMP", num_pages=2, compress=True)
        merged = tk.merge_pdfs([comp_pdf, self.pdf_b])
        val = _assert_pdf_framing(self, merged)
        self.assertEqual(val["page_count"], 4)
        texts = tk.extract_pdf_text_pages(merged)
        self.assertIn("COMP_PAGE_1_VERIFIED", texts[0])
        self.assertIn("COMP_PAGE_2_VERIFIED", texts[1])
        self.assertIn("BETA_PAGE_1_VERIFIED", texts[2])
        self.assertIn("BETA_PAGE_2_VERIFIED", texts[3])

    def test_01c_merge_rejects_fewer_than_two_pdfs(self) -> None:
        with self.assertRaises(tk.PdfToolkitError) as ctx:
            tk.merge_pdfs([self.pdf_a])
        self.assertEqual(ctx.exception.code, "INSUFFICIENT_INPUTS")
        with self.assertRaises(tk.PdfToolkitError):
            tk.merge_pdfs([])

    # 2. Split & extract page ranges + chunks
    def test_02_split_pdf_ranges_and_order(self) -> None:
        sub_2_3 = tk.split_pdf(self.pdf_4p, "2-3")
        _assert_pdf_framing(self, sub_2_3)
        texts_2_3 = tk.extract_pdf_text_pages(sub_2_3)
        self.assertEqual(len(texts_2_3), 2)
        self.assertIn("DELTA_PAGE_2_VERIFIED", texts_2_3[0])
        self.assertIn("DELTA_PAGE_3_VERIFIED", texts_2_3[1])

        sub_1_4 = tk.split_pdf(self.pdf_4p, "1,4")
        _assert_pdf_framing(self, sub_1_4)
        texts_1_4 = tk.extract_pdf_text_pages(sub_1_4)
        self.assertEqual(len(texts_1_4), 2)
        self.assertIn("DELTA_PAGE_1_VERIFIED", texts_1_4[0])
        self.assertIn("DELTA_PAGE_4_VERIFIED", texts_1_4[1])

        sub_seq = tk.split_pdf(self.pdf_4p, [4, 2, 1])
        _assert_pdf_framing(self, sub_seq)
        texts_seq = tk.extract_pdf_text_pages(sub_seq)
        self.assertEqual(len(texts_seq), 3)
        self.assertIn("DELTA_PAGE_4_VERIFIED", texts_seq[0])
        self.assertIn("DELTA_PAGE_2_VERIFIED", texts_seq[1])
        self.assertIn("DELTA_PAGE_1_VERIFIED", texts_seq[2])

    def test_02b_split_pdf_into_chunks_and_invalid_specs(self) -> None:
        chunks = tk.split_pdf_into_chunks(self.pdf_5p, chunk_size=2)
        self.assertEqual(len(chunks), 3)
        counts = [_assert_pdf_framing(self, c)["page_count"] for c in chunks]
        self.assertEqual(counts, [2, 2, 1])
        self.assertIn("EPSILON_PAGE_5_VERIFIED", tk.extract_pdf_text_pages(chunks[2])[0])

        for bad_spec in ("", "0", "1-9", "3-1", "abc", [], [True], [0], [6]):
            with self.assertRaises(tk.PdfToolkitError) as ctx:
                tk.split_pdf(self.pdf_4p, bad_spec)  # type: ignore[arg-type]
            self.assertEqual(ctx.exception.code, "INVALID_PAGE_SPEC")

        for bad_chunk in (0, -2, True):
            with self.assertRaises(tk.PdfToolkitError) as ctx:
                tk.split_pdf_into_chunks(self.pdf_4p, bad_chunk)  # type: ignore[arg-type]
            self.assertEqual(ctx.exception.code, "INVALID_CHUNK_SIZE")

    # 3. Reorder + delete + rotate
    def test_03_reorder_delete_and_rotate_pages(self) -> None:
        # Keep pages 4, 2, 1 (deleting page 3), rotating each to 90, 180, 270
        transformed = tk.reorder_delete_rotate_pages(
            self.pdf_4p,
            page_order=[4, 2, 1],
            rotations={4: 90, 2: 180, 1: 270},
        )
        _assert_pdf_framing(self, transformed)
        info = tk.get_pdf_info(transformed)
        self.assertEqual(info["page_count"], 3)
        self.assertEqual(info["rotations"], [90, 180, 270])

        texts = tk.extract_pdf_text_pages(transformed)
        self.assertIn("DELTA_PAGE_4_VERIFIED", texts[0])
        self.assertIn("DELTA_PAGE_2_VERIFIED", texts[1])
        self.assertIn("DELTA_PAGE_1_VERIFIED", texts[2])
        self.assertFalse(any("DELTA_PAGE_3_VERIFIED" in t for t in texts))

        # Relative rotation: add 90 degrees to each page (90->180, 180->270, 270->0)
        rel = tk.reorder_delete_rotate_pages(
            transformed,
            page_order=[1, 2, 3],
            rotations={1: 90, 2: 90, 3: 90},
            relative_rotation=True,
        )
        _assert_pdf_framing(self, rel)
        self.assertEqual(tk.get_pdf_info(rel)["rotations"], [180, 270, 0])

        # Cross-verify rotation with BSD-3 pypdf if installed
        if tk.PYPDF_AVAILABLE:
            import pypdf

            reader = pypdf.PdfReader(io.BytesIO(transformed))
            self.assertEqual(len(reader.pages), 3)
            self.assertEqual([p.rotation for p in reader.pages], [90, 180, 270])

    def test_03b_reject_invalid_rotation_angles(self) -> None:
        for bad_angle in (45, -90, 360, 135, True):
            with self.assertRaises(tk.PdfToolkitError) as ctx:
                tk.reorder_delete_rotate_pages(
                    self.pdf_4p,
                    page_order=[1, 2],
                    rotations={1: bad_angle},  # type: ignore[dict-item]
                )
            self.assertEqual(ctx.exception.code, "INVALID_ROTATION")

    # 4. Add & extract ISO 32000 /Text sticky notes & /Highlight annotations
    def test_04_annotations_roundtrip_and_citevault_exports(self) -> None:
        annots_in = [
            {
                "page": 1,
                "subtype": "Text",
                "contents": "Check methodology sample size & statistical power.",
                "author": "Reviewer Alpha",
                "subject": "Methods Review",
                "color": "yellow",
                "rect": [72.0, 700.0, 96.0, 724.0],
                "citekey": "franklin2026",
            },
            {
                "page": 2,
                "subtype": "Highlight",
                "quote": "Unique marker token: DELTA_PAGE_2_VERIFIED.",
                "note": "Primary empirical result for Figure 2.",
                "author": "Yonatan Wolberg",
                "subject": "Key Finding",
                "color": [0.55, 0.92, 0.60],
                "quad_points": [64.0, 720.0, 340.0, 720.0, 64.0, 706.0, 340.0, 706.0],
                "citekey": "franklin2026",
            },
            tk.PdfAnnotation(
                page=3,
                subtype="Highlight",
                contents="Unicode café & α-level note — verified.",
                author="Dr. Z. Lombard",
                color="#bfdbfe",
                rect=[64.0, 650.0, 420.0, 666.0],
                citekey="lombard2026",
            ),
        ]

        annotated = tk.add_pdf_annotations(self.pdf_4p, annots_in)
        _assert_pdf_framing(self, annotated)

        extracted = tk.extract_pdf_annotations(annotated)
        self.assertEqual(len(extracted), 3)

        # Sticky Note (/Text)
        a0 = extracted[0]
        self.assertEqual(a0["page"], 1)
        self.assertEqual(a0["subtype"], "Text")
        self.assertEqual(a0["contents"], "Check methodology sample size & statistical power.")
        self.assertEqual(a0["text"], a0["contents"])
        self.assertEqual(a0["author"], "Reviewer Alpha")
        self.assertEqual(a0["subject"], "Methods Review")
        self.assertEqual(a0["citekey"], "franklin2026")
        self.assertEqual(len(a0["rect"]), 4)

        # Highlight (/Highlight) with explicit /QuadPoints & /C RGB
        a1 = extracted[1]
        self.assertEqual(a1["page"], 2)
        self.assertEqual(a1["subtype"], "Highlight")
        self.assertIn("DELTA_PAGE_2_VERIFIED", a1["contents"])
        self.assertEqual(a1["author"], "Yonatan Wolberg")
        self.assertEqual(a1["quote"], "Unique marker token: DELTA_PAGE_2_VERIFIED.")
        self.assertEqual(a1["note"], "Primary empirical result for Figure 2.")
        self.assertEqual(a1["quad_points"], [64.0, 720.0, 340.0, 720.0, 64.0, 706.0, 340.0, 706.0])
        self.assertEqual(a1["color"], [0.55, 0.92, 0.6])
        self.assertEqual(a1["color_name"], "green")

        # Unicode Highlight with auto-derived QuadPoints from Rect
        a2 = extracted[2]
        self.assertEqual(a2["page"], 3)
        self.assertEqual(a2["subtype"], "Highlight")
        self.assertEqual(a2["contents"], "Unicode café & α-level note — verified.")
        self.assertEqual(a2["author"], "Dr. Z. Lombard")
        self.assertIsNotNone(a2["quad_points"])
        self.assertEqual(len(a2["quad_points"]), 8)

        # Appending a 4th annotation preserves all 3 existing annotations
        annotated_more = tk.add_pdf_annotations(
            annotated,
            [{"page": 1, "subtype": "Text", "contents": "Follow-up note", "author": "Editor"}],
        )
        _assert_pdf_framing(self, annotated_more)
        self.assertEqual(len(tk.extract_pdf_annotations(annotated_more)), 4)

        # JSON & Markdown export + BiblioDesk LocalPdfDocument compatibility
        exported_json = tk.export_annotations_json(annotated, citekey="franklin2026")
        parsed_json = json.loads(exported_json)
        self.assertEqual(parsed_json["schema"], "pagelens_annotations_v1")
        self.assertEqual(parsed_json["count"], 3)
        self.assertEqual(len(parsed_json["citevault_highlights"]), 3)

        # Load exported BiblioDesk highlights directly into LocalPdfDocument
        local_doc = LocalPdfDocument()
        local_doc.set_highlights(parsed_json["citevault_highlights"])
        self.assertEqual(len(local_doc.get_highlights()), 3)
        self.assertEqual(local_doc.get_highlights(page=2)[0]["color"], "green")

        exported_md = tk.export_annotations_markdown(annotated, citekey="franklin2026")
        self.assertIn("[@franklin2026, p. 2]", exported_md)
        self.assertIn("DELTA_PAGE_2_VERIFIED", exported_md)
        self.assertIn("Reviewer Alpha", exported_md)

        # Verify pypdf independently reads ISO 32000 /Annots dictionaries
        if tk.PYPDF_AVAILABLE:
            import pypdf

            reader = pypdf.PdfReader(io.BytesIO(annotated))
            p2_annots = reader.pages[1].get("/Annots")
            self.assertIsNotNone(p2_annots)
            hl_obj = p2_annots[0].get_object()
            self.assertEqual(str(hl_obj["/Subtype"]), "/Highlight")
            self.assertEqual(len(hl_obj["/QuadPoints"]), 8)
            self.assertEqual(len(hl_obj["/C"]), 3)
            self.assertEqual(str(hl_obj["/T"]), "Yonatan Wolberg")

    # 5. Watermark + Header + Footer + Page Numbers
    def test_05_stamp_watermark_header_footer_and_page_numbers(self) -> None:
        stamped = tk.stamp_pdf(
            self.pdf_4p,
            watermark="CONFIDENTIAL DRAFT",
            header="Multi-Writer Review Copy — Page {page}",
            footer="Internal Distribution Only",
            page_numbers=True,
        )
        _assert_pdf_framing(self, stamped)
        self.assertEqual(tk.get_pdf_info(stamped)["page_count"], 4)

        pages_text = tk.extract_pdf_text_pages(stamped)
        self.assertEqual(len(pages_text), 4)
        for p_idx, txt in enumerate(pages_text, start=1):
            # Original content intact
            self.assertIn(f"DELTA_PAGE_{p_idx}_VERIFIED", txt)
            # Overlays cleanly present
            self.assertIn("CONFIDENTIAL DRAFT", txt)
            self.assertIn(f"Multi-Writer Review Copy -- Page {p_idx}", txt)
            self.assertIn("Internal Distribution Only", txt)
            self.assertIn(f"Page {p_idx} of 4", txt)

        # Subset page stamping (pages 1 and 3 only)
        partial = tk.stamp_pdf(self.pdf_4p, watermark="EXCERPT", pages="1,3")
        _assert_pdf_framing(self, partial)
        p_texts = tk.extract_pdf_text_pages(partial)
        self.assertIn("EXCERPT", p_texts[0])
        self.assertNotIn("EXCERPT", p_texts[1])
        self.assertIn("EXCERPT", p_texts[2])
        self.assertNotIn("EXCERPT", p_texts[3])

        # Verify double-stamping causes zero resource name collisions
        double_stamped = tk.stamp_pdf(stamped, watermark="SECOND LAYER", header="Revision 2")
        _assert_pdf_framing(self, double_stamped)
        ds_texts = tk.extract_pdf_text_pages(double_stamped)
        self.assertIn("CONFIDENTIAL DRAFT", ds_texts[0])
        self.assertIn("SECOND LAYER", ds_texts[0])

    # 6. Edit Metadata & POPIA / Blind-Review Metadata Scrubbing
    def test_06_edit_metadata_and_popia_scrub_zero_residuals(self) -> None:
        edited = tk.edit_pdf_metadata(
            self.pdf_4p,
            {
                "Title": "Genomic Benchmark Study — Revision 3",
                "Author": "Dr. Secret Person",
                "Subject": "Computational Genomics",
                "Keywords": "exome, validation, benchmark",
                "Creator": "Personal Workstation Tool /users/secret_researcher",
                "Producer": "Custom Private Producer v4.2",
            },
        )
        _assert_pdf_framing(self, edited)
        meta = tk.get_pdf_metadata(edited)
        self.assertEqual(meta["Title"], "Genomic Benchmark Study — Revision 3")
        self.assertEqual(meta["Author"], "Dr. Secret Person")
        self.assertEqual(meta["Subject"], "Computational Genomics")
        self.assertEqual(meta["Keywords"], "exome, validation, benchmark")
        self.assertEqual(meta["Creator"], "Personal Workstation Tool /users/secret_researcher")
        self.assertEqual(meta["Producer"], "Custom Private Producer v4.2")

        # Remove a single field by passing None
        trimmed = tk.edit_pdf_metadata(edited, {"Keywords": None})
        self.assertNotIn("Keywords", tk.get_pdf_metadata(trimmed))
        self.assertEqual(tk.get_pdf_metadata(trimmed)["Author"], "Dr. Secret Person")

        # Build a leak-laden PDF containing BOTH /Info AND XMP /Metadata XML AND /PieceInfo
        leaky = _inject_xmp_and_pieceinfo(
            self.pdf_4p,
            personal_marker="Dr. Confidential Author",
            path_marker="/home/private_user/secret_thesis_draft.tex",
        )
        leaky_meta = tk.get_pdf_metadata(leaky)
        self.assertTrue(leaky_meta["_has_xmp_metadata"])
        self.assertEqual(leaky_meta["Author"], "Dr. Confidential Author")

        # Scrub completely for POPIA / double-blind peer review
        scrubbed = tk.scrub_pdf_metadata(leaky)
        _assert_pdf_framing(self, scrubbed)

        scrubbed_meta = tk.get_pdf_metadata(scrubbed)
        self.assertFalse(scrubbed_meta.pop("_has_xmp_metadata"))
        self.assertEqual(scrubbed_meta, {}, f"Expected empty /Info after scrub, got {scrubbed_meta!r}")

        # Raw byte-level forensic sweep: ZERO personal/tool/XMP strings anywhere in raw bytes!
        for forbidden_bytes in (
            b"Dr. Confidential Author",
            b"private_user",
            b"secret_thesis_draft",
            b"LeakProducer",
            b"ProprietaryTool",
            b"xmpmeta",
            b"dc:creator",
            b"/Author",
            b"/Creator",
            b"/Producer",
            b"/Info",
            b"/Metadata",
            b"/PieceInfo",
        ):
            self.assertNotIn(
                forbidden_bytes,
                scrubbed,
                f"Residual leak token {forbidden_bytes!r} survived scrub_pdf_metadata!",
            )

        # Page content text remains 100% intact after scrub
        scrubbed_texts = tk.extract_pdf_text_pages(scrubbed)
        self.assertEqual(len(scrubbed_texts), 4)
        for p_idx in range(1, 5):
            self.assertIn(f"DELTA_PAGE_{p_idx}_VERIFIED", scrubbed_texts[p_idx - 1])

        # Verify scrub_annotations_authors=True strips author metadata from annotations
        ann_pdf = tk.add_pdf_annotations(
            self.pdf_4p,
            [{"page": 1, "subtype": "Text", "contents": "Anonymous comment", "author": "Dr. Hidden Reviewer"}],
        )
        scrubbed_ann = tk.scrub_pdf_metadata(ann_pdf, scrub_annotations_authors=True)
        self.assertNotIn(b"Dr. Hidden Reviewer", scrubbed_ann)
        extracted_after = tk.extract_pdf_annotations(scrubbed_ann)
        self.assertEqual(len(extracted_after), 1)
        self.assertEqual(extracted_after[0]["contents"], "Anonymous comment")
        self.assertEqual(extracted_after[0]["author"], "")

    # 7. Fail-Closed Encrypted PDF Rejection & 100 MiB Limit
    def test_07_reject_encrypted_pdfs_fail_closed_and_size_cap(self) -> None:
        # Synthetic minimal PDF with /Encrypt dictionary in trailer
        synthetic_encrypted = (
            b"%PDF-1.4\n"
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n"
            b"3 0 obj\n<< /Filter /Standard /V 2 /R 3 /Length 128 >>\nendobj\n"
            b"trailer\n<< /Size 4 /Root 1 0 R /Encrypt 3 0 R >>\n"
            b"startxref\n0\n%%EOF\n"
        )

        # Build a real password-encrypted PDF via BSD-3 pypdf if available
        encrypted_samples = [synthetic_encrypted]
        if tk.PYPDF_AVAILABLE:
            import pypdf

            reader = pypdf.PdfReader(io.BytesIO(self.pdf_b))
            writer = pypdf.PdfWriter()
            for pg in reader.pages:
                writer.add_page(pg)
            writer.encrypt("secret-passphrase")
            buf = io.BytesIO()
            writer.write(buf)
            encrypted_samples.append(buf.getvalue())

        for enc_pdf in encrypted_samples:
            with self.assertRaises(tk.PdfToolkitError) as c1:
                tk.merge_pdfs([enc_pdf, self.pdf_b])
            self.assertEqual(c1.exception.code, "ENCRYPTED_PDF")

            with self.assertRaises(tk.PdfToolkitError) as c2:
                tk.split_pdf(enc_pdf, "1")
            self.assertEqual(c2.exception.code, "ENCRYPTED_PDF")

            with self.assertRaises(tk.PdfToolkitError) as c3:
                tk.reorder_delete_rotate_pages(enc_pdf, [1])
            self.assertEqual(c3.exception.code, "ENCRYPTED_PDF")

            with self.assertRaises(tk.PdfToolkitError) as c4:
                tk.add_pdf_annotations(enc_pdf, [{"page": 1, "subtype": "Text", "contents": "x"}])
            self.assertEqual(c4.exception.code, "ENCRYPTED_PDF")

            with self.assertRaises(tk.PdfToolkitError) as c5:
                tk.extract_pdf_annotations(enc_pdf)
            self.assertEqual(c5.exception.code, "ENCRYPTED_PDF")

            with self.assertRaises(tk.PdfToolkitError) as c6:
                tk.stamp_pdf(enc_pdf, watermark="DRAFT")
            self.assertEqual(c6.exception.code, "ENCRYPTED_PDF")

            with self.assertRaises(tk.PdfToolkitError) as c7:
                tk.edit_pdf_metadata(enc_pdf, {"Title": "Test"})
            self.assertEqual(c7.exception.code, "ENCRYPTED_PDF")

            with self.assertRaises(tk.PdfToolkitError) as c8:
                tk.scrub_pdf_metadata(enc_pdf)
            self.assertEqual(c8.exception.code, "ENCRYPTED_PDF")

        # Non-encrypted PDF mentioning "/Encrypt" inside annotation prose must NOT false-positive
        prose_pdf = tk.add_pdf_annotations(
            self.pdf_b,
            [{"page": 1, "subtype": "Text", "contents": "Ensure /Encrypt PDFs are refused."}],
        )
        extracted = tk.extract_pdf_annotations(prose_pdf)
        self.assertEqual(extracted[0]["contents"], "Ensure /Encrypt PDFs are refused.")

        # Enforce safe input size cap (> MAX_PDF_BYTES refused fail-closed without parsing)
        with mock.patch.object(tk, "MAX_PDF_BYTES", 512):
            with self.assertRaises(tk.PdfSizeLimitError) as sz_ctx:
                tk.split_pdf(self.pdf_b, "1")
            self.assertIsInstance(sz_ctx.exception, tk.PdfToolkitError)
            self.assertEqual(sz_ctx.exception.code, "SIZE_LIMIT_EXCEEDED")

    # 8. Live Ghostscript Verification
    def test_08_live_ghostscript_verification_all_outputs(self) -> None:
        if not os.path.isfile(GS_BIN):
            self.skipTest(f"Ghostscript not installed at {GS_BIN}")

        merged = tk.merge_pdfs([self.pdf_a, self.pdf_b])
        merged_comp = tk.merge_pdfs([_make_multipage_pdf("ZLIB", 2, compress=True), self.pdf_b])
        split_out = tk.split_pdf(self.pdf_4p, "2-3")
        rotated = tk.reorder_delete_rotate_pages(self.pdf_4p, [4, 2, 1], rotations={4: 90, 2: 180, 1: 270})
        annotated = tk.add_pdf_annotations(
            self.pdf_4p,
            [
                {
                    "page": 1,
                    "subtype": "Text",
                    "contents": "Ghostscript validation sticky note.",
                    "author": "QA Bot",
                    "color": "yellow",
                },
                {
                    "page": 2,
                    "subtype": "Highlight",
                    "contents": "Ghostscript validation highlight.",
                    "author": "QA Bot",
                    "color": "green",
                    "quad_points": [64.0, 720.0, 320.0, 720.0, 64.0, 706.0, 320.0, 706.0],
                },
            ],
        )
        watermarked = tk.stamp_pdf(
            self.pdf_4p,
            watermark="CONFIDENTIAL DRAFT",
            header="PaperScope Header",
            footer="PaperScope Footer",
            page_numbers=True,
        )
        edited = tk.edit_pdf_metadata(self.pdf_4p, {"Title": "GS Verified", "Author": "Tester"})
        leaky = _inject_xmp_and_pieceinfo(self.pdf_4p, "Personal Author", "/home/private/path.tex")
        scrubbed = tk.scrub_pdf_metadata(leaky)

        # Chained full pipeline: merge -> split -> rotate -> annotate -> stamp -> edit -> scrub
        chained = tk.merge_pdfs([self.pdf_a, self.pdf_b])
        chained = tk.split_pdf(chained, "1,3-5")
        chained = tk.reorder_delete_rotate_pages(chained, [4, 2, 1], rotations={4: 90, 2: 180})
        chained = tk.add_pdf_annotations(
            chained,
            [
                {"page": 1, "subtype": "Text", "contents": "Chain note", "author": "Chain Author"},
                {"page": 2, "subtype": "Highlight", "contents": "Chain HL", "color": "blue"},
            ],
        )
        chained = tk.stamp_pdf(chained, watermark="CONFIDENTIAL DRAFT", header="Chain", page_numbers=True)
        chained = tk.edit_pdf_metadata(chained, {"Title": "Chained", "Author": "Temp Author"})
        chained = tk.scrub_pdf_metadata(chained)

        # Merging two already-annotated PDFs preserves both sets of /Annots cleanly
        ann_a = tk.add_pdf_annotations(
            self.pdf_a,
            [{"page": 1, "subtype": "Text", "contents": "Note on A (parens \\ test)", "author": "A"}],
        )
        ann_b = tk.add_pdf_annotations(
            self.pdf_b,
            [{"page": 2, "subtype": "Highlight", "contents": "Highlight on B", "author": "B", "color": "pink"}],
        )
        merged_ann = tk.merge_pdfs([ann_a, ann_b])
        merged_ann_list = tk.extract_pdf_annotations(merged_ann)
        self.assertEqual(len(merged_ann_list), 2)
        self.assertEqual([(a["page"], a["subtype"]) for a in merged_ann_list], [(1, "Text"), (5, "Highlight")])

        # Special characters (parens, backslash) in watermark & Unicode in metadata
        special_stamped = tk.stamp_pdf(
            self.pdf_b,
            watermark="(CONFIDENTIAL — DO NOT DISTRIBUTE \\ v1)",
            header="Draft (Rev 2) — Page {page}/{total}",
            footer="Copyright (c) 2026",
            page_numbers=True,
        )
        special_stamped = tk.edit_pdf_metadata(
            special_stamped,
            {
                "Title": "Study (Draft 2) — α/β \\ Verification",
                "Author": "Prof. Zan'e Lombard & Dr. Gödel",
            },
        )

        artifacts = {
            "merged.pdf": merged,
            "merged_compressed.pdf": merged_comp,
            "merged_annotated.pdf": merged_ann,
            "split.pdf": split_out,
            "rotated.pdf": rotated,
            "annotated.pdf": annotated,
            "watermarked.pdf": watermarked,
            "special_stamped.pdf": special_stamped,
            "metadata_edited.pdf": edited,
            "scrubbed.pdf": scrubbed,
            "chained_pipeline.pdf": chained,
        }

        with tempfile.TemporaryDirectory(prefix="mw_gs_pdf_toolkit_") as tmpdir:
            for fname, payload in artifacts.items():
                _assert_pdf_framing(self, payload)
                out_path = os.path.join(tmpdir, fname)
                with open(out_path, "wb") as fh:
                    fh.write(payload)
                proc = subprocess.run(
                    [GS_BIN, "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=nullpage", out_path],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"Ghostscript failed on {fname} (rc={proc.returncode}): stderr={proc.stderr!r}",
                )
                self.assertEqual(
                    proc.stderr.strip(),
                    "",
                    f"Ghostscript emitted non-empty stderr on {fname}: {proc.stderr!r}",
                )


class TestPurePythonIndependenceAndFileWrappers(unittest.TestCase):
    """Tests 100% pure-Python operation without pypdf, atomic file wrappers, and PathSecurity."""

    def test_09_pure_python_mode_without_pypdf(self) -> None:
        pdf_1 = _make_multipage_pdf("PURE1", num_pages=2)
        pdf_2 = _make_multipage_pdf("PURE2", num_pages=2, compress=True)

        with mock.patch.object(tk, "PYPDF_AVAILABLE", False), mock.patch.object(tk, "_pypdf_mod", None):
            caps = tk.get_toolkit_capabilities()
            self.assertEqual(caps["engine"], "pure_python_stdlib")
            self.assertFalse(caps["pypdf_interop_available"])
            self.assertEqual(caps["gpl_dependencies"], [])

            merged = tk.merge_pdfs([pdf_1, pdf_2])
            self.assertEqual(_assert_pdf_framing(self, merged)["page_count"], 4)

            split_out = tk.split_pdf(merged, "2-3")
            self.assertEqual(_assert_pdf_framing(self, split_out)["page_count"], 2)

            rot_out = tk.reorder_delete_rotate_pages(split_out, [2, 1], rotations={2: 270})
            self.assertEqual(tk.get_pdf_info(rot_out)["rotations"], [270, 0])

            ann_out = tk.add_pdf_annotations(
                rot_out,
                [{"page": 1, "subtype": "Highlight", "contents": "Pure stdlib highlight", "author": "Stdlib"}],
            )
            extracted = tk.extract_pdf_annotations(ann_out)
            self.assertEqual(len(extracted), 1)
            self.assertEqual(extracted[0]["contents"], "Pure stdlib highlight")

            stamped = tk.stamp_pdf(ann_out, watermark="STDLIB DRAFT", page_numbers=True)
            texts = tk.extract_pdf_text_pages(stamped)
            self.assertEqual(len(texts), 2)
            self.assertIn("STDLIB DRAFT", texts[0])
            self.assertIn("Page 1 of 2", texts[0])

            scrubbed = tk.scrub_pdf_metadata(stamped)
            self.assertEqual(tk.get_pdf_metadata(scrubbed), {"_has_xmp_metadata": False})

    def test_10_convenience_atomic_file_wrappers_and_path_security(self) -> None:
        pdf_1 = _make_multipage_pdf("FILEA", num_pages=2)
        pdf_2 = _make_multipage_pdf("FILEB", num_pages=3)

        with tempfile.TemporaryDirectory(prefix="mw_pdf_wrappers_") as tmpdir:
            f1 = os.path.join(tmpdir, "a.pdf")
            f2 = os.path.join(tmpdir, "b.pdf")
            with open(f1, "wb") as fh:
                fh.write(pdf_1)
            with open(f2, "wb") as fh:
                fh.write(pdf_2)

            # Merge files atomically inside confined base_dir
            m_res = tk.merge_pdf_files(["a.pdf", "b.pdf"], "out/merged.pdf", base_dir=tmpdir, title="Merged File")
            self.assertEqual(m_res["page_count"], 5)
            self.assertTrue(os.path.isfile(m_res["out_path"]))

            # Split file
            s_res = tk.split_pdf_file("out/merged.pdf", "1,3-4", "out/split.pdf", base_dir=tmpdir)
            self.assertEqual(s_res["page_count"], 3)

            # Split into chunks
            c_res = tk.split_pdf_file_into_chunks("out/merged.pdf", 2, "out/chunks", prefix="part", base_dir=tmpdir)
            self.assertEqual([c["page_count"] for c in c_res], [2, 2, 1])

            # Reorder / delete / rotate file
            r_res = tk.reorder_delete_rotate_pdf_file(
                "out/split.pdf", "out/rot.pdf", [3, 1], rotations={3: 90, 1: 180}, base_dir=tmpdir
            )
            self.assertEqual(r_res["page_count"], 2)

            # Annotate, extract & export JSON/Markdown files
            a_res = tk.annotate_pdf_file(
                "out/rot.pdf",
                "out/annot.pdf",
                [{"page": 1, "subtype": "Text", "contents": "Wrapper note", "author": "Tester"}],
                base_dir=tmpdir,
            )
            self.assertEqual(a_res["annotations_added"], 1)
            extracted = tk.extract_pdf_annotations_from_file("out/annot.pdf", base_dir=tmpdir)
            self.assertEqual(len(extracted), 1)
            self.assertEqual(extracted[0]["contents"], "Wrapper note")

            ej_res = tk.export_pdf_annotations_file("out/annot.pdf", "out/annots.json", fmt="json", base_dir=tmpdir)
            self.assertEqual(ej_res["annotation_count"], 1)
            with open(ej_res["out_path"], "r", encoding="utf-8") as fh:
                self.assertEqual(json.load(fh)["count"], 1)

            em_res = tk.export_pdf_annotations_file("out/annot.pdf", "out/annots.md", fmt="markdown", base_dir=tmpdir)
            self.assertEqual(em_res["annotation_count"], 1)
            with open(em_res["out_path"], "r", encoding="utf-8") as fh:
                self.assertIn("Wrapper note", fh.read())

            # Stamp file
            st_res = tk.stamp_pdf_file(
                "out/annot.pdf",
                "out/stamped.pdf",
                watermark="DRAFT",
                header="Top",
                footer="Bottom",
                page_numbers=True,
                base_dir=tmpdir,
            )
            self.assertEqual(st_res["page_count"], 2)

            # Edit metadata & scrub file
            tk.edit_pdf_metadata_file(
                "out/stamped.pdf",
                "out/meta.pdf",
                {"Author": "File Author", "Creator": "File Creator"},
                base_dir=tmpdir,
            )
            sc_res = tk.scrub_pdf_file("out/meta.pdf", "out/scrubbed.pdf", base_dir=tmpdir)
            self.assertEqual(sc_res["page_count"], 2)
            with open(sc_res["out_path"], "rb") as fh:
                raw_scrubbed = fh.read()
            self.assertNotIn(b"File Author", raw_scrubbed)
            self.assertNotIn(b"File Creator", raw_scrubbed)

            # Path traversal confinement check (PathSecurity.safe_join)
            with self.assertRaises(SecurityError):
                tk.scrub_pdf_file("out/meta.pdf", "../escape_attempt.pdf", base_dir=tmpdir)
            with self.assertRaises(SecurityError):
                tk.split_pdf_file("../escape_read.pdf", "1", "out/x.pdf", base_dir=tmpdir)

    def test_11_ast_commercial_safety_and_hygiene_contract(self) -> None:
        owned_files = (
            "multi_writer/references/pdf_toolkit.py",
            "tests/test_pdf_toolkit.py",
        )
        forbidden_imports = {
            "fitz",
            "pymupdf",
            "pikepdf",
            "poppler",
            "qtpoppler",
            "Py" + "Qt5",
            "Py" + "Qt6",
            "PySide6",
        }
        forbidden_tokens = (
            "EG" + "AF",
            "EG" + "AN",
            "D3" + "S",
        )

        for rel in owned_files:
            src = (pathlib.Path(REPO_ROOT) / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)

            # 0 silent except: pass
            silent_excepts = [
                n.lineno
                for n in ast.walk(tree)
                if isinstance(n, ast.ExceptHandler)
                and len(n.body) == 1
                and isinstance(n.body[0], ast.Pass)
            ]
            self.assertEqual(silent_excepts, [], f"Silent except: pass in {rel}:{silent_excepts}")

            # 0 eval/exec and 0 GPL/AGPL or Qt imports
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec"), f"Forbidden {node.func.id}() in {rel}:{node.lineno}")
                if isinstance(node, ast.Import):
                    for al in node.names:
                        root_mod = al.name.split(".", 1)[0]
                        self.assertNotIn(root_mod, forbidden_imports, f"Forbidden import {al.name} in {rel}:{node.lineno}")
                if isinstance(node, ast.ImportFrom):
                    root_mod = (node.module or "").split(".", 1)[0]
                    self.assertNotIn(root_mod, forbidden_imports, f"Forbidden import-from {node.module} in {rel}:{node.lineno}")

            # 0 restricted identifiers
            for tok in forbidden_tokens:
                self.assertNotIn(tok, src, f"Forbidden identifier token detected in {rel}")

    def test_12_nested_pages_inherited_attributes_and_incremental_prev_xref(self) -> None:
        """Verify nested /Pages inheritance (/MediaBox, /Resources, /Rotate) and /Prev incremental updates."""
        # Build a PDF with a 2-level /Pages tree where /MediaBox, /Resources, /Rotate live on the parent node
        objs: Dict[int, bytes] = {
            1: b"<< /Type /Catalog /Pages 2 0 R >>",
            2: (
                b"<< /Type /Pages /Kids [3 0 R] /Count 2 "
                b"/MediaBox [0 0 612 792] /Rotate 90 "
                b"/Resources << /Font << /F1 6 0 R >> >> >>"
            ),
            3: b"<< /Type /Pages /Parent 2 0 R /Kids [4 0 R 5 0 R] /Count 2 >>",
            4: b"<< /Type /Page /Parent 3 0 R /Contents 7 0 R >>",
            5: b"<< /Type /Page /Parent 3 0 R /Rotate 180 /Contents 8 0 R >>",
            6: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
            7: b"<< /Length 49 >>\nstream\nBT /F1 12 Tf 72 720 Td (NESTED_PAGE_ONE) Tj ET\n\nendstream",
            8: b"<< /Length 49 >>\nstream\nBT /F1 12 Tf 72 720 Td (NESTED_PAGE_TWO) Tj ET\n\nendstream",
            9: b"<< /Title (Original Title) /Author (Original Author) >>",
        }
        buf = bytearray(b"%PDF-1.4\n")
        offsets: Dict[int, int] = {}
        for oid in range(1, 10):
            offsets[oid] = len(buf)
            buf.extend(f"{oid} 0 obj\n".encode("ascii") + objs[oid] + b"\nendobj\n")
        xref1 = len(buf)
        buf.extend(b"xref\n0 10\n0000000000 65535 f \n")
        for oid in range(1, 10):
            buf.extend(f"{offsets[oid]:010d} 00000 n \n".encode("ascii"))
        buf.extend(f"trailer\n<< /Size 10 /Root 1 0 R /Info 9 0 R >>\nstartxref\n{xref1}\n%%EOF\n".encode("ascii"))

        # Append an incremental update updating object 9 (/Info) with /Prev pointing to xref1
        off9_new = len(buf)
        buf.extend(b"9 0 obj\n<< /Title (Updated Incremental Title) /Author (Original Author) >>\nendobj\n")
        xref2 = len(buf)
        buf.extend(f"xref\n9 1\n{off9_new:010d} 00000 n \n".encode("ascii"))
        buf.extend(
            f"trailer\n<< /Size 10 /Root 1 0 R /Info 9 0 R /Prev {xref1} >>\nstartxref\n{xref2}\n%%EOF\n".encode("ascii")
        )
        inc_pdf = bytes(buf)

        with mock.patch.object(tk, "PYPDF_AVAILABLE", False), mock.patch.object(tk, "_pypdf_mod", None):
            info = tk.get_pdf_info(inc_pdf)
            self.assertEqual(info["page_count"], 2)
            self.assertEqual(info["page_sizes"], [(612.0, 792.0), (612.0, 792.0)])
            self.assertEqual(info["rotations"], [90, 180])
            self.assertEqual(info["metadata"]["Title"], "Updated Incremental Title")

            split_p1 = tk.split_pdf(inc_pdf, "1")
            _assert_pdf_framing(self, split_p1)
            self.assertIn("NESTED_PAGE_ONE", tk.extract_pdf_text_pages(split_p1)[0])
            self.assertEqual(tk.get_pdf_info(split_p1)["rotations"], [90])

    def test_13_pdf15_xref_stream_and_objstm_pure_python(self) -> None:
        """Verify pure-Python parser handles PDF 1.5 /Type /XRef (PNG Up predictor) and /Type /ObjStm."""
        import zlib

        # Place Catalog (1) and Pages (2) inside ObjStm (5); Page (3) and Content (4) uncompressed
        obj1_body = b"<< /Type /Catalog /Pages 2 0 R >>"
        obj2_body = b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"
        header = f"1 0 2 {len(obj1_body) + 1} ".encode("ascii")
        objstm_plain = header + obj1_body + b" " + obj2_body
        objstm_comp = zlib.compress(objstm_plain)

        buf = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
        off3 = len(buf)
        buf.extend(
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> "
            b"/Contents 4 0 R >>\nendobj\n"
        )
        stream4 = b"BT /F1 12 Tf 72 720 Td (PDF15_OBJSTM_OK) Tj ET\n"
        off4 = len(buf)
        buf.extend(f"4 0 obj\n<< /Length {len(stream4)} >>\nstream\n".encode("ascii") + stream4 + b"\nendstream\nendobj\n")
        off5 = len(buf)
        buf.extend(
            (
                f"5 0 obj\n<< /Type /ObjStm /N 2 /First {len(header)} "
                f"/Filter /FlateDecode /Length {len(objstm_comp)} >>\nstream\n"
            ).encode("ascii")
            + objstm_comp
            + b"\nendstream\nendobj\n"
        )

        # Build /Type /XRef stream (obj 6) with W=[1, 2, 1] and PNG Up predictor (Predictor=12, Columns=4)
        off6 = len(buf)
        raw_rows = [
            bytes([0, 0, 0, 0]),                              # obj 0: free
            bytes([2, 0, 5, 0]),                              # obj 1: in ObjStm 5, idx 0
            bytes([2, 0, 5, 1]),                              # obj 2: in ObjStm 5, idx 1
            bytes([1]) + off3.to_bytes(2, "big") + bytes([0]),  # obj 3: uncompressed
            bytes([1]) + off4.to_bytes(2, "big") + bytes([0]),  # obj 4: uncompressed
            bytes([1]) + off5.to_bytes(2, "big") + bytes([0]),  # obj 5: ObjStm
            bytes([1]) + off6.to_bytes(2, "big") + bytes([0]),  # obj 6: XRef itself
        ]
        # Apply PNG Up predictor (filter byte 2) row by row
        encoded_rows = bytearray()
        prev = bytes(4)
        for row in raw_rows:
            encoded_rows.append(2)  # Up filter
            for b_cur, b_prev in zip(row, prev):
                encoded_rows.append((b_cur - b_prev) & 0xFF)
            prev = row
        xref_comp = zlib.compress(bytes(encoded_rows))

        buf.extend(
            (
                f"6 0 obj\n<< /Type /XRef /Size 7 /W [1 2 1] /Root 1 0 R "
                f"/Filter /FlateDecode /DecodeParms << /Predictor 12 /Columns 4 >> "
                f"/Length {len(xref_comp)} >>\nstream\n"
            ).encode("ascii")
            + xref_comp
            + b"\nendstream\nendobj\n"
            + f"startxref\n{off6}\n%%EOF\n".encode("ascii")
        )
        pdf15 = bytes(buf)

        with mock.patch.object(tk, "PYPDF_AVAILABLE", False), mock.patch.object(tk, "_pypdf_mod", None):
            info = tk.get_pdf_info(pdf15)
            self.assertEqual(info["version"], "1.5")
            self.assertEqual(info["page_count"], 1)
            self.assertIn("PDF15_OBJSTM_OK", tk.extract_pdf_text_pages(pdf15)[0])

            stamped = tk.stamp_pdf(pdf15, watermark="PDF15 OK", page_numbers=True)
            _assert_pdf_framing(self, stamped)
            st_text = tk.extract_pdf_text_pages(stamped)[0]
            self.assertIn("PDF15_OBJSTM_OK", st_text)
            self.assertIn("PDF15 OK", st_text)

    def test_14_duplicated_pages_independence_and_adversarial_validation(self) -> None:
        """Verify duplicated pages stay independent and malformed inputs fail closed cleanly."""
        src = _make_multipage_pdf("DUP", num_pages=2)
        dup = tk.reorder_delete_rotate_pages(src, [1, 1, 2], rotations={1: 90})
        _assert_pdf_framing(self, dup)
        self.assertEqual(tk.get_pdf_info(dup)["rotations"], [90, 90, 0])

        # Annotate ONLY output page 1; output page 2 (copy of source page 1) must stay unannotated
        ann = tk.add_pdf_annotations(
            dup,
            [{"page": 1, "subtype": "Text", "contents": "Only on copy 1", "color": [255, 220, 80]}],
        )
        extracted = tk.extract_pdf_annotations(ann)
        self.assertEqual(len(extracted), 1)
        self.assertEqual(extracted[0]["page"], 1)

        # Invalid headers / non-bytes / invalid annotations fail closed with structured PdfToolkitError
        with self.assertRaises(tk.PdfToolkitError) as e_hdr:
            tk.split_pdf(b"NOT A PDF DOCUMENT", "1")
        self.assertEqual(e_hdr.exception.code, "INVALID_HEADER")

        with self.assertRaises(tk.PdfToolkitError) as e_empty:
            tk.split_pdf(b"", "1")
        self.assertEqual(e_empty.exception.code, "EMPTY_PDF")

        for bad_annot in (
            {"page": 1, "subtype": "Highlight", "quad_points": [1, 2, 3, 4, 5, 6]},
            {"page": 1, "subtype": "Highlight", "quad_points": [1, 2, 3, 4, 5, 6, 7, float("nan")]},
            {"page": 1, "subtype": "Text", "color": [300, 0, 0]},
            {"page": 1, "subtype": "Text", "color": [-0.2, 0.5, 0.5]},
            {"page": 1, "subtype": "UnsupportedSubtype"},
            {"page": 99, "subtype": "Text", "contents": "Out of bounds"},
        ):
            with self.assertRaises(tk.PdfToolkitError) as e_ann:
                tk.add_pdf_annotations(src, [bad_annot])
            self.assertEqual(e_ann.exception.code, "INVALID_ANNOTATION")

        with self.assertRaises(tk.PdfToolkitError) as e_meta:
            tk.edit_pdf_metadata(src, {"Bad Key With Spaces": "value"})
        self.assertEqual(e_meta.exception.code, "INVALID_METADATA")


if __name__ == "__main__":
    unittest.main()
