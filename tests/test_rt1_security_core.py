"""
Red-Team Round 1 Security & Resilience Regression Test Suite (Core & Exporters).

Covers all 12 confirmed RT1 core breaks permanently:
  - CRITICAL #1  (`pdf_toolkit.py`): Bounded classic xref, XRef stream, and /ObjStm /N loops + EOF fail-closed
  - CRITICAL #2  (`pdf_toolkit.py`): Circular indirect object reference detection (`_loading_objs`)
  - CRITICAL #3  (`docx_export.py`, `odt_export.py`): Fail-closed XML <!DOCTYPE / <!ENTITY (XXE/Billion-Laughs) blocking
  - CRITICAL #4  (`vault_privacy.py`): Linear-time `_EMAIL_RE` + '@' short-circuit (defeats O(N^2) ReDoS)
  - CRITICAL #6  (`collab_merge.py`): `LanPairingSession` PBKDF2 `MAX_PIN_KDF_ITERATIONS` cap in `__init__`
  - CRITICAL #7  (`universal_import.py`): PDF `#XX` name escape + `/Encrypt<<` + XRef `/Encrypt` + bounded FlateDecode
  - HIGH     #9  (`doctor.py`): Bounded ZIP pre-check + streaming CRC verification (defeats `.mwbackup.zip` Zip-Bomb)
  - HIGH     #11 (`ole2_reader.py`): Short `< 0x9C` OLE2 `WordDocument` FIB `fEncrypted=1` fail-closed check
  - HIGH     #12 (`collab_merge.py`): O(N log N) `three_way_merge_markdown` for 5,000+ alternating paragraphs
  - HIGH     #13 (`pdf_toolkit.py`): `MAX_SELECTED_PAGES` (5,000) ceiling in `parse_page_spec()` / `split_pdf()`
  - MEDIUM   #18 (`pdf_toolkit.py`): Finite positive validation for `watermark/header/footer_font_size` in `stamp_pdf()`
  - MEDIUM   #21 (`doctor.py`): `enforce_rootless_unprivileged` detects `PKEXEC_UID`, `SUDO_COMMAND`, and `os.getuid() == 0`
"""

from __future__ import annotations

import os
import struct
import tempfile
import time
import unittest
from unittest import mock
import zipfile
import zlib

from multi_writer.core.collab_merge import (
    MAX_PIN_KDF_ITERATIONS,
    MIN_PIN_KDF_ITERATIONS,
    LanPairingSession,
    three_way_merge_markdown,
)
from multi_writer.core.doctor import (
    MultiWriterDoctor,
    PrivilegedExecutionError,
    enforce_rootless_unprivileged,
)
from multi_writer.core.ole2_reader import (
    ENDOFCHAIN,
    FATSECT,
    FREESECT,
    OLE2_MAGIC,
    Ole2EncryptedError,
    extract_ole2_word_text,
)
from multi_writer.core.universal_import import UniversalImportError, import_any_input
from multi_writer.core.vault_privacy import PrivacyPreflightScanner
from multi_writer.export.docx_export import DocxEngine
from multi_writer.export.odt_export import OdtExporter
from multi_writer.references.pdf_toolkit import (
    MAX_SELECTED_PAGES,
    PdfValidationError,
    _ParsedPdfDocument,
    parse_page_spec,
    split_pdf,
    stamp_pdf,
    validate_pdf_bytes,
)


def _make_minimal_one_page_pdf(text: str = "Hello Page 1") -> bytes:
    """Build a valid single-page PDF 1.4 byte stream for regression testing."""
    stream_body = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET\n".encode("ascii")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>\nendobj\n"
        ),
        (
            f"4 0 obj\n<< /Length {len(stream_body)} >>\nstream\n".encode("ascii")
            + stream_body
            + b"endstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for ob in objs:
        offsets.append(len(out))
        out.extend(ob)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _build_minimal_cfb_with_word_stream(word_stream: bytes) -> bytes:
    """Build a valid 512-byte-sector MS-CFB (OLE2) container with a single `WordDocument` stream."""
    sector_size = 512
    # Pad stream to full 512-byte sectors (store in normal FAT by using mini_cutoff=0 or >=4096)
    # Using mini_stream_cutoff = 0 forces direct FAT storage even for a 64-byte WordDocument stream!
    stream_padded = word_stream + b"\x00" * ((sector_size - (len(word_stream) % sector_size)) % sector_size)
    if not stream_padded:
        stream_padded = b"\x00" * sector_size
    n_stream_sectors = len(stream_padded) // sector_size

    # Sector layout:
    #   sector 0: FAT
    #   sector 1: Directory
    #   sector 2..(2 + n_stream_sectors - 1): WordDocument stream
    fat_entries = [FREESECT] * 128
    fat_entries[0] = FATSECT
    fat_entries[1] = ENDOFCHAIN
    for i in range(n_stream_sectors):
        sec = 2 + i
        fat_entries[sec] = (sec + 1) if (i + 1 < n_stream_sectors) else ENDOFCHAIN
    fat_sector = struct.pack("<128I", *fat_entries)

    def _dir_entry(name: str, obj_type: int, start_sec: int, size: int, child_id: int = 0xFFFFFFFF) -> bytes:
        enc = (name + "\x00").encode("utf-16-le")
        raw_name = enc[:64].ljust(64, b"\x00")
        name_len = len(enc)
        entry = bytearray(128)
        entry[0:64] = raw_name
        struct.pack_into("<H", entry, 64, name_len)
        entry[66] = obj_type
        entry[67] = 1  # black
        struct.pack_into("<III", entry, 68, 0xFFFFFFFF, 0xFFFFFFFF, child_id)
        struct.pack_into("<II", entry, 116, start_sec, size)
        return bytes(entry)

    root_entry = _dir_entry("Root Entry", 5, ENDOFCHAIN, 0, child_id=1)
    word_entry = _dir_entry("WordDocument", 2, 2, len(word_stream), child_id=0xFFFFFFFF)
    empty_entry = b"\x00" * 128
    dir_sector = root_entry + word_entry + empty_entry + empty_entry

    header = bytearray(512)
    header[0:8] = OLE2_MAGIC
    struct.pack_into("<HH", header, 24, 0x003E, 0x0003)  # minor=0x3E, major=3 (512B sectors)
    struct.pack_into("<HHH", header, 28, 0xFFFE, 9, 6)  # byte order, sector_shift=9, mini_shift=6
    struct.pack_into("<I", header, 44, 1)               # num_fat_sectors = 1
    struct.pack_into("<I", header, 48, 1)               # first_dir_sector = 1
    struct.pack_into("<I", header, 56, 0)               # mini_stream_cutoff = 0 (always normal FAT)
    struct.pack_into("<I", header, 60, ENDOFCHAIN)      # first_minifat_sector
    struct.pack_into("<I", header, 64, 0)               # num_minifat_sectors
    struct.pack_into("<I", header, 68, ENDOFCHAIN)      # first_difat_sector
    struct.pack_into("<I", header, 72, 0)               # num_difat_sectors
    difat = [FREESECT] * 109
    difat[0] = 0  # FAT is at sector 0
    struct.pack_into("<109I", header, 76, *difat)

    return bytes(header) + fat_sector + dir_sector + stream_padded


def _make_minimal_docx_zip(path: str, extra_members: dict | None = None, doc_xml: bytes | None = None) -> None:
    """Write a minimal valid OOXML .docx archive with optional overrides for XXE testing."""
    default_doc = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b"<w:body><w:p><w:r><w:t>Hello clean DOCX</w:t></w:r></w:p></w:body></w:document>"
    )
    members = {
        "[Content_Types].xml": (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            b'<Default Extension="xml" ContentType="application/xml"/>'
            b'<Override PartName="/word/document.xml" '
            b'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            b"</Types>"
        ),
        "_rels/.rels": (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId1" '
            b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            b'Target="word/document.xml"/>'
            b"</Relationships>"
        ),
        "word/document.xml": doc_xml if doc_xml is not None else default_doc,
    }
    if extra_members:
        members.update(extra_members)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)


def _make_minimal_odt_zip(path: str, extra_members: dict | None = None, content_xml: bytes | None = None) -> None:
    """Write a minimal valid OASIS ODF 1.2 .odt archive with optional overrides for XXE testing."""
    default_content = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<office:document-content '
        b'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        b'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2">'
        b"<office:body><office:text><text:p>Hello clean ODT</text:p></office:text></office:body>"
        b"</office:document-content>"
    )
    members = {
        "mimetype": b"application/vnd.oasis.opendocument.text",
        "META-INF/manifest.xml": (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
            b'<manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
            b'<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
            b"</manifest:manifest>"
        ),
        "content.xml": content_xml if content_xml is not None else default_content,
    }
    if extra_members:
        members.update(extra_members)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            ctype = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
            zf.writestr(name, data, compress_type=ctype)


class TestRT1SecurityCore(unittest.TestCase):
    """Comprehensive regression tests for all 12 RT1 core security and resilience fixes."""

    # ------------------------------------------------------------------
    # CRITICAL #1: pdf_toolkit.py — unbounded xref / ObjStm CPU hang
    # ------------------------------------------------------------------
    def test_01a_pdf_classic_xref_huge_count_fails_closed_fast(self) -> None:
        # 120-byte crafted PDF claiming 999,999,999 xref entries past EOF
        payload = (
            b"%PDF-1.4\n"
            b"1 0 obj << /Type /Catalog >> endobj\n"
            b"xref\n"
            b"0 999999999\n"
            b"startxref\n"
            b"45\n"
            b"%%EOF\n"
        )
        t0 = time.perf_counter()
        with self.assertRaises(PdfValidationError):
            validate_pdf_bytes(payload)
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.25, f"Classic xref DoS took {elapsed:.3f}s")

    def test_01b_pdf_classic_xref_truncated_entries_fails_closed(self) -> None:
        payload = (
            b"%PDF-1.4\n"
            b"xref\n"
            b"0 6\n"
            b"0000000000 65535 f \n"
            b"startxref\n"
            b"9\n"
            b"%%EOF\n"
        )
        with self.assertRaises(PdfValidationError):
            validate_pdf_bytes(payload)

    def test_01c_pdf_objstm_huge_n_fails_closed_fast(self) -> None:
        # ObjStm (object 2) with /N 999999999 on a tiny stream, referenced via PDF 1.5 XRef stream
        objstm_body = b"1 0 << /Type /Catalog >>"
        objstm_bytes = (
            f"2 0 obj\n<< /Type /ObjStm /N 999999999 /First 4 /Length {len(objstm_body)} >>\n"
            f"stream\n".encode("ascii")
            + objstm_body
            + b"\nendstream\nendobj\n"
        )
        header = b"%PDF-1.5\n"
        objstm_off = len(header)
        # XRef stream entries: W=[1, 2, 1], entries for obj 0, 1 (in objstm 2 idx 0), 2 (offset objstm_off)
        xref_raw = (
            bytes([0, 0, 0, 0])
            + bytes([2, 0, 2, 0])
            + bytes([1, (objstm_off >> 8) & 0xFF, objstm_off & 0xFF, 0])
        )
        xref_off = len(header) + len(objstm_bytes)
        xref_obj = (
            f"3 0 obj\n<< /Type /XRef /Size 3 /W [1 2 1] /Root 1 0 R /Length {len(xref_raw)} >>\n"
            f"stream\n".encode("ascii")
            + xref_raw
            + b"\nendstream\nendobj\n"
        )
        pdf = header + objstm_bytes + xref_obj + f"startxref\n{xref_off}\n%%EOF\n".encode("ascii")
        t0 = time.perf_counter()
        with self.assertRaises(PdfValidationError):
            validate_pdf_bytes(pdf)
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.25, f"ObjStm /N DoS took {elapsed:.3f}s")

    def test_01d_pdf_xref_stream_huge_size_fails_closed_fast(self) -> None:
        header = b"%PDF-1.5\n"
        xref_raw = bytes([0, 0, 0, 0])
        xref_off = len(header)
        xref_obj = (
            f"1 0 obj\n<< /Type /XRef /Size 999999999 /W [1 2 1] /Length {len(xref_raw)} >>\n"
            f"stream\n".encode("ascii")
            + xref_raw
            + b"\nendstream\nendobj\n"
        )
        pdf = header + xref_obj + f"startxref\n{xref_off}\n%%EOF\n".encode("ascii")
        t0 = time.perf_counter()
        with self.assertRaises(PdfValidationError):
            validate_pdf_bytes(pdf)
        self.assertLess(time.perf_counter() - t0, 0.25)

    # ------------------------------------------------------------------
    # CRITICAL #2: pdf_toolkit.py — circular indirect object references
    # ------------------------------------------------------------------
    def test_02a_self_referencing_stream_length_raises_validation_error(self) -> None:
        header = b"%PDF-1.4\n"
        obj5_off = len(header)
        obj5 = b"5 0 obj\n<< /Length 5 0 R >>\nstream\nhello\nendstream\nendobj\n"
        xref_off = len(header) + len(obj5)
        pdf = (
            header
            + obj5
            + f"xref\n5 1\n{obj5_off:010d} 00000 n \n"
            + f"trailer\n<< /Size 6 /Root 5 0 R >>\nstartxref\n{xref_off}\n%%EOF\n"
        ).encode("ascii") if isinstance(header, str) else (
            header
            + obj5
            + f"xref\n5 1\n{obj5_off:010d} 00000 n \n"
            f"trailer\n<< /Size 6 /Root 5 0 R >>\nstartxref\n{xref_off}\n%%EOF\n".encode("ascii")
        )
        doc = _ParsedPdfDocument(pdf)
        with self.assertRaises(PdfValidationError) as ctx:
            doc.get_object(5)
        self.assertIn("Circular", str(ctx.exception))

    def test_02b_mutual_stream_length_cycle_raises_validation_error(self) -> None:
        header = b"%PDF-1.4\n"
        obj5_off = len(header)
        obj5 = b"5 0 obj\n<< /Length 6 0 R >>\nstream\nhello\nendstream\nendobj\n"
        obj6_off = obj5_off + len(obj5)
        obj6 = b"6 0 obj\n<< /Length 5 0 R >>\nstream\nworld\nendstream\nendobj\n"
        xref_off = obj6_off + len(obj6)
        pdf = (
            header
            + obj5
            + obj6
            + f"xref\n5 2\n{obj5_off:010d} 00000 n \n{obj6_off:010d} 00000 n \n"
            f"trailer\n<< /Size 7 /Root 5 0 R >>\nstartxref\n{xref_off}\n%%EOF\n".encode("ascii")
        )
        doc = _ParsedPdfDocument(pdf)
        with self.assertRaises(PdfValidationError) as ctx:
            doc.get_object(5)
        self.assertIn("Circular", str(ctx.exception))

    def test_02c_self_resident_and_mutual_objstm_cycle_raises_validation_error(self) -> None:
        # Obj 5 claims residence in ObjStm 5; Obj 6 in ObjStm 7 and Obj 7 in ObjStm 6
        header = b"%PDF-1.5\n"
        xref_raw = (
            bytes([2, 0, 5, 0])  # obj 5 -> objstm 5
            + bytes([2, 0, 7, 0])  # obj 6 -> objstm 7
            + bytes([2, 0, 6, 0])  # obj 7 -> objstm 6
        )
        xref_off = len(header)
        xref_obj = (
            f"1 0 obj\n<< /Type /XRef /Size 8 /Index [5 3] /W [1 2 1] /Root 5 0 R /Length {len(xref_raw)} >>\n"
            f"stream\n".encode("ascii")
            + xref_raw
            + b"\nendstream\nendobj\n"
        )
        pdf = header + xref_obj + f"startxref\n{xref_off}\n%%EOF\n".encode("ascii")
        doc = _ParsedPdfDocument(pdf)
        with self.assertRaises(PdfValidationError) as ctx1:
            doc.get_object(5)
        self.assertIn("Circular", str(ctx1.exception))
        with self.assertRaises(PdfValidationError) as ctx2:
            doc.get_object(6)
        self.assertIn("Circular", str(ctx2.exception))

    # ------------------------------------------------------------------
    # CRITICAL #3: docx_export.py & odt_export.py — XML XXE / Billion-Laughs
    # ------------------------------------------------------------------
    def test_03a_docx_billion_laughs_and_xxe_blocked_across_all_xml_and_rels(self) -> None:
        billion_laughs_doc = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b"<!DOCTYPE lolz ["
            b' <!ENTITY lol "lol">'
            b' <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">'
            b' <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">'
            b"]>"
            b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            b"<w:body><w:p><w:r><w:t>&lol3;</w:t></w:r></w:p></w:body></w:document>"
        )
        xxe_core = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<!DOCTYPE foo [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>'
            b"<coreProperties><title>&xxe;</title></coreProperties>"
        )
        xxe_rels = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<!DOCTYPE rels [ <!ENTITY ext "bad"> ]>'
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Billion Laughs directly in word/document.xml
            p_bl = os.path.join(tmp, "bl.docx")
            _make_minimal_docx_zip(p_bl, doc_xml=billion_laughs_doc)
            with self.assertRaises(ValueError):
                DocxEngine.import_docx(p_bl)
            with self.assertRaises(ValueError):
                DocxEngine._import_via_xml(p_bl)
            with self.assertRaises(ValueError):
                DocxEngine.extract_docx_comments_and_revisions(p_bl)

            # 2. XXE hidden in secondary XML member (docProps/core.xml)
            p_core = os.path.join(tmp, "xxe_core.docx")
            _make_minimal_docx_zip(p_core, extra_members={"docProps/core.xml": xxe_core})
            with self.assertRaises(ValueError):
                DocxEngine.import_docx(p_core)
            with self.assertRaises(ValueError):
                DocxEngine.extract_docx_comments_and_revisions(p_core)

            # 3. XXE hidden in .rels member
            p_rels = os.path.join(tmp, "xxe_rels.docx")
            _make_minimal_docx_zip(p_rels, extra_members={"word/_rels/document.xml.rels": xxe_rels})
            with self.assertRaises(ValueError):
                DocxEngine.import_docx(p_rels)
            with self.assertRaises(ValueError):
                DocxEngine.extract_docx_comments_and_revisions(p_rels)

            # 4. UTF-16LE encoded DTD smuggling
            p_u16 = os.path.join(tmp, "xxe_utf16.docx")
            utf16_xxe = (
                '<?xml version="1.0" encoding="UTF-16"?>'
                '<!DOCTYPE x [ <!ENTITY y "z"> ]>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'
            ).encode("utf-16")
            _make_minimal_docx_zip(p_u16, doc_xml=utf16_xxe)
            with self.assertRaises(ValueError):
                DocxEngine.import_docx(p_u16)

            # 5. Clean DOCX still imports properly
            p_clean = os.path.join(tmp, "clean.docx")
            _make_minimal_docx_zip(p_clean)
            md = DocxEngine.import_docx(p_clean)
            self.assertIn("Hello clean DOCX", md)

    def test_03b_odt_billion_laughs_and_xxe_blocked_across_all_xml(self) -> None:
        billion_laughs_odt = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b"<!DOCTYPE lolz ["
            b' <!ENTITY lol "lol">'
            b' <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;">'
            b"]>"
            b'<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            b'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            b"<office:body><office:text><text:p>&lol2;</text:p></office:text></office:body>"
            b"</office:document-content>"
        )
        xxe_styles = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<!DOCTYPE styles [ <!ENTITY xxe SYSTEM "file:///etc/hostname"> ]>'
            b'<office:document-styles xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"/>'
        )
        xxe_meta = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<!DOCTYPE meta [ <!ENTITY xxe "secret"> ]>'
            b'<office:document-meta xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"/>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, "bl.odt")
            _make_minimal_odt_zip(p1, content_xml=billion_laughs_odt)
            with self.assertRaises(ValueError):
                OdtExporter.import_odt(p1)

            p2 = os.path.join(tmp, "xxe_styles.odt")
            _make_minimal_odt_zip(p2, extra_members={"styles.xml": xxe_styles})
            with self.assertRaises(ValueError):
                OdtExporter.import_odt(p2)

            p3 = os.path.join(tmp, "xxe_meta.odt")
            _make_minimal_odt_zip(p3, extra_members={"meta.xml": xxe_meta})
            with self.assertRaises(ValueError):
                OdtExporter.import_odt(p3)

            # Clean ODT still imports cleanly
            p_clean = os.path.join(tmp, "clean.odt")
            _make_minimal_odt_zip(p_clean)
            md = OdtExporter.import_odt(p_clean)
            self.assertIn("Hello clean ODT", md)

    # ------------------------------------------------------------------
    # CRITICAL #4: vault_privacy.py — _EMAIL_RE O(N^2) ReDoS
    # ------------------------------------------------------------------
    def test_04_privacy_scanner_email_redos_eliminated(self) -> None:
        scanner = PrivacyPreflightScanner()
        for payload in (
            "4111-" * 5000,
            "123-456-" * 2000,
            "a-" * 5000 + "@",
            "a." * 2000 + "@example",
        ):
            t0 = time.perf_counter()
            res = scanner.scan_text(payload, source="redos_probe.md")
            elapsed = time.perf_counter() - t0
            self.assertLess(elapsed, 0.5, f"ReDoS detected on payload len={len(payload)}: {elapsed:.4f}s")
            self.assertEqual(res["status"], "CLEAN")

        # Valid personal emails must still be detected and strictly redacted
        res_ok = scanner.scan_text("Contact author.name+study@example.org for protocol access.", source="ok.md")
        self.assertEqual(res_ok["warn_count"], 1)
        self.assertEqual(res_ok["findings"][0]["category"], "personal_email")
        self.assertNotIn("author.name", res_ok["findings"][0]["redacted_match"])

    # ------------------------------------------------------------------
    # CRITICAL #6: collab_merge.py — LanPairingSession PBKDF2 DoS
    # ------------------------------------------------------------------
    def test_05_lan_pairing_session_enforces_iteration_bounds(self) -> None:
        t0 = time.perf_counter()
        with self.assertRaises(ValueError):
            LanPairingSession(iterations=99_999_999)
        self.assertLess(time.perf_counter() - t0, 0.5)

        with self.assertRaises(ValueError):
            LanPairingSession(iterations=MAX_PIN_KDF_ITERATIONS + 1)
        with self.assertRaises(ValueError):
            LanPairingSession(iterations=MIN_PIN_KDF_ITERATIONS - 1)
        with self.assertRaises(ValueError):
            LanPairingSession(iterations=True)  # type: ignore[arg-type]

        # Valid minimum iterations succeeds quickly
        sess = LanPairingSession(pin="123456", iterations=MIN_PIN_KDF_ITERATIONS)
        self.assertEqual(sess.iterations, MIN_PIN_KDF_ITERATIONS)

    # ------------------------------------------------------------------
    # CRITICAL #7: universal_import.py — PDF /Encrypt bypass & FlateDecode bomb
    # ------------------------------------------------------------------
    def test_06a_universal_import_pdf_encrypt_variants_all_blocked(self) -> None:
        variants = {
            "nospace.pdf": (
                b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n"
                b"trailer << /Root 1 0 R /Encrypt<< /Filter /Standard /V 2 >> >>\n%%EOF\n"
            ),
            "hexescape.pdf": (
                b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n"
                b"2 0 obj << /Filter /Standard >> endobj\n"
                b"trailer << /Root 1 0 R /#45ncrypt 2 0 R >>\n%%EOF\n"
            ),
            "hexescape_nospace.pdf": (
                b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n"
                b"trailer << /Root 1 0 R /#45#6E#63#72#79#70#74<< /Filter /Standard >> >>\n%%EOF\n"
            ),
            "xref_encrypt.pdf": (
                b"%PDF-1.5\n1 0 obj << /Type /XRef /Size 2 /W [1 2 1] "
                b"/Encrypt<< /Filter /Standard >> /Length 4 >>\n"
                b"stream\n\x00\x00\x00\x00\nendstream\nendobj\nstartxref\n9\n%%EOF\n"
            ),
        }
        with tempfile.TemporaryDirectory() as tmp:
            for fname, data in variants.items():
                fp = os.path.join(tmp, fname)
                with open(fp, "wb") as fh:
                    fh.write(data)
                with self.assertRaises(UniversalImportError, msg=f"Failed to block {fname}") as ctx:
                    import_any_input(fp)
                self.assertEqual(ctx.exception.error_code, "MW-E018", fname)

    def test_06b_universal_import_pdf_flatedecode_ratio_and_cumulative_bombs_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Single high-ratio FlateDecode bomb (25 MB of zeros -> ~25 KB compressed)
            comp_zero = zlib.compress(b"\x00" * (25 * 1024 * 1024))
            bomb1 = (
                b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode /Length "
                + str(len(comp_zero)).encode("ascii")
                + b" >>\nstream\n"
                + comp_zero
                + b"\nendstream\nendobj\n%%EOF\n"
            )
            p1 = os.path.join(tmp, "ratio_bomb.pdf")
            with open(p1, "wb") as fh:
                fh.write(bomb1)
            t0 = time.perf_counter()
            with self.assertRaises(UniversalImportError) as ctx1:
                import_any_input(p1)
            self.assertEqual(ctx1.exception.error_code, "MW-E008")
            self.assertLess(time.perf_counter() - t0, 1.0)

            # 2. Hex-escaped /#46lateDecode bomb
            bomb_hex = bomb1.replace(b"/FlateDecode", b"/#46lateDecode")
            p_hex = os.path.join(tmp, "hex_flate_bomb.pdf")
            with open(p_hex, "wb") as fh:
                fh.write(bomb_hex)
            with self.assertRaises(UniversalImportError) as ctx_hex:
                import_any_input(p_hex)
            self.assertEqual(ctx_hex.exception.error_code, "MW-E008")

            # 3. Cumulative bomb: 6 streams x 12 MB each (ratio < 100:1, total 72 MB > 50 MB cap)
            # Build a low-ratio (~4:1..30:1) 12 MB block whose period (65536 B) exceeds zlib's 32 KiB window
            base_block = bytes(((i * 131) ^ (i >> 2) ^ ((i * 17) >> 5)) & 0xFF for i in range(65536))
            chunk_12m = base_block * 192  # 12 MiB
            comp_12m = zlib.compress(chunk_12m, level=1)
            ratio_12m = len(chunk_12m) / float(len(comp_12m))
            self.assertLess(ratio_12m, 100.0, f"Expected ratio < 100x to isolate cumulative cap, got {ratio_12m:.1f}x")
            parts = [b"%PDF-1.4\n"]
            for idx in range(1, 7):
                parts.append(
                    f"{idx} 0 obj\n<< /Filter /FlateDecode /Length {len(comp_12m)} >>\nstream\n".encode("ascii")
                    + comp_12m
                    + b"\nendstream\nendobj\n"
                )
            parts.append(b"%%EOF\n")
            p2 = os.path.join(tmp, "cumulative_bomb.pdf")
            with open(p2, "wb") as fh:
                fh.write(b"".join(parts))
            t0 = time.perf_counter()
            with self.assertRaises(UniversalImportError) as ctx2:
                import_any_input(p2)
            self.assertEqual(ctx2.exception.error_code, "MW-E008")
            self.assertIn("cumulative", str(ctx2.exception).lower())
            self.assertLess(time.perf_counter() - t0, 2.0, f"ratio={ratio_12m:.1f}")

            # 4. Legitimate FlateDecode PDF still extracts text cleanly
            good_stream = zlib.compress(b"BT /F1 12 Tf (Clean Compressed Text) Tj ET\n")
            good_pdf = (
                b"%PDF-1.4\n1 0 obj\n<< /Filter /FlateDecode /Length "
                + str(len(good_stream)).encode("ascii")
                + b" >>\nstream\n"
                + good_stream
                + b"\nendstream\nendobj\n%%EOF\n"
            )
            p_ok = os.path.join(tmp, "clean_flate.pdf")
            with open(p_ok, "wb") as fh:
                fh.write(good_pdf)
            imp = import_any_input(p_ok)
            self.assertIn("Clean Compressed Text", imp.markdown)

    # ------------------------------------------------------------------
    # HIGH #9: doctor.py — .mwbackup.zip Zip-Bomb DoS in inspect_project
    # ------------------------------------------------------------------
    def test_07_doctor_inspect_project_blocks_zip_bomb_and_detects_crc_error(self) -> None:
        doc = MultiWriterDoctor()
        with tempfile.TemporaryDirectory() as tmp:
            # 1. 200 MB of zeros compressed into ~205 KB .mwbackup.zip
            bomb_path = os.path.join(tmp, "evil.mwbackup.zip")
            with zipfile.ZipFile(bomb_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                with zf.open("zeros.bin", "w") as out:
                    zero_mb = b"\x00" * (1024 * 1024)
                    for _ in range(200):
                        out.write(zero_mb)

            t0 = time.perf_counter()
            rep = doc.inspect_project(tmp)
            elapsed = time.perf_counter() - t0
            self.assertLess(elapsed, 0.5, f"Doctor Zip-Bomb check took {elapsed:.3f}s")
            self.assertEqual(rep["status"], "NEEDS_REPAIR")
            zip_issues = [i for i in rep["issues"] if i.get("corrupt_archive")]
            self.assertEqual(len(zip_issues), 1)
            self.assertEqual(zip_issues[0]["code"], "MW-E009")

            # Remove bomb, test clean backup archive passes cleanly
            os.unlink(bomb_path)
            ok_path = os.path.join(tmp, "good.mwbackup.zip")
            with zipfile.ZipFile(ok_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("notes.md", b"# Clean backup\nAll good.\n")
            rep_ok = doc.inspect_project(tmp)
            self.assertEqual(rep_ok["status"], "HEALTHY")
            self.assertEqual(rep_ok["issue_count"], 0)

            # Corrupt CRC inside ZIP payload (flip stored member bytes AND Central Directory CRC)
            with zipfile.ZipFile(ok_path, "w", compression=zipfile.ZIP_STORED) as zf:
                zf.writestr("notes.md", b"# Clean backup\nAll good payload text.\n")
            with open(ok_path, "rb") as fh:
                raw_zip = bytearray(fh.read())
            payload_pos = raw_zip.find(b"All good payload text.")
            self.assertGreater(payload_pos, 0)
            raw_zip[payload_pos] ^= 0xFF  # corrupt payload byte -> CRC mismatch!
            with open(ok_path, "wb") as fh:
                fh.write(raw_zip)
            rep_crc = doc.inspect_project(tmp)
            self.assertEqual(rep_crc["status"], "NEEDS_REPAIR")
            self.assertTrue(any(i.get("corrupt_archive") for i in rep_crc["issues"]))

    # ------------------------------------------------------------------
    # HIGH #11: ole2_reader.py — Short <0x9C WordDocument fEncrypted=1
    # ------------------------------------------------------------------
    def test_08_short_encrypted_ole2_word_document_fails_closed(self) -> None:
        # 64-byte (< 0x9C) WordDocument stream with wIdent=0xA5EC and fEncrypted=1 (0x0100 at 0x000A)
        # followed by decoy readable ASCII text that must NEVER be leaked via fallback.
        short_word = bytearray(64)
        struct.pack_into("<HH", short_word, 0x0000, 0xA5EC, 0x00C1)
        struct.pack_into("<H", short_word, 0x000A, 0x0100)  # fEncrypted = 1
        short_word[0x10 : 0x10 + 36] = b"Decoy confidential text never leaked"
        cfb_bytes = _build_minimal_cfb_with_word_stream(bytes(short_word))

        with self.assertRaises(Ole2EncryptedError):
            extract_ole2_word_text(cfb_bytes, strict_cfb=True)
        with self.assertRaises(Ole2EncryptedError):
            extract_ole2_word_text(cfb_bytes, strict_cfb=False)

        # Also verify end-to-end via universal_import.import_any_input
        with tempfile.TemporaryDirectory() as tmp:
            doc_path = os.path.join(tmp, "short_encrypted.doc")
            with open(doc_path, "wb") as fh:
                fh.write(cfb_bytes)
            with self.assertRaises(UniversalImportError) as ctx:
                import_any_input(doc_path)
            self.assertIn("Password-protected", str(ctx.exception))

    # ------------------------------------------------------------------
    # HIGH #12: collab_merge.py — 5,000 alternating paragraphs < 1.0s
    # ------------------------------------------------------------------
    def test_09_three_way_merge_5000_alternating_paragraphs_fast_and_accurate(self) -> None:
        n = 5000
        base_paras = [f"Paragraph {i}: baseline content." for i in range(n)]
        local_paras = [f"Paragraph {i}: LOCAL edit." if i % 2 == 0 else base_paras[i] for i in range(n)]
        remote_paras = [f"Paragraph {i}: REMOTE edit." if i % 2 == 1 else base_paras[i] for i in range(n)]

        t0 = time.perf_counter()
        res = three_way_merge_markdown(
            "\n\n".join(base_paras),
            "\n\n".join(local_paras),
            "\n\n".join(remote_paras),
        )
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 1.0, f"5,000-paragraph alternating merge took {elapsed:.3f}s")
        self.assertFalse(res.has_conflicts)
        self.assertEqual(res.auto_merged_local, 2500)
        self.assertEqual(res.auto_merged_remote, 2500)
        expected = "\n\n".join(
            f"Paragraph {i}: LOCAL edit." if i % 2 == 0 else f"Paragraph {i}: REMOTE edit."
            for i in range(n)
        ) + "\n"
        self.assertEqual(res.merged_text, expected)

        # Also verify accuracy with leading insertions + 3 true divergent conflicts
        local_shift = ["New Prologue Paragraph A", "New Prologue Paragraph B"] + list(local_paras)
        remote_conf = list(remote_paras)
        for c_idx in (100, 2500, 4900):  # even indices already edited by local
            remote_conf[c_idx] = f"Paragraph {c_idx}: CONFLICTING remote edit."
        t1 = time.perf_counter()
        res2 = three_way_merge_markdown(
            "\n\n".join(base_paras),
            "\n\n".join(local_shift),
            "\n\n".join(remote_conf),
        )
        self.assertLess(time.perf_counter() - t1, 1.0)
        self.assertTrue(res2.has_conflicts)
        self.assertEqual(res2.conflict_count, 3)
        self.assertIn("New Prologue Paragraph A", res2.merged_text)

    # ------------------------------------------------------------------
    # HIGH #13: pdf_toolkit.py — parse_page_spec / split_pdf page cap
    # ------------------------------------------------------------------
    def test_10_pdf_parse_page_spec_and_split_pdf_enforce_max_selected_pages(self) -> None:
        one_page = _make_minimal_one_page_pdf("Single Page")
        t0 = time.perf_counter()
        with self.assertRaises(PdfValidationError):
            split_pdf(one_page, ",".join(["1"] * 20_000))
        self.assertLess(time.perf_counter() - t0, 0.25)

        with self.assertRaises(PdfValidationError):
            parse_page_spec(f"1-{MAX_SELECTED_PAGES + 1}", MAX_SELECTED_PAGES + 10)
        with self.assertRaises(PdfValidationError):
            parse_page_spec([1] * (MAX_SELECTED_PAGES + 1), 1)
        # Exactly MAX_SELECTED_PAGES is allowed
        ok_pages = parse_page_spec([1] * MAX_SELECTED_PAGES, 1)
        self.assertEqual(len(ok_pages), MAX_SELECTED_PAGES)

    # ------------------------------------------------------------------
    # MEDIUM #18: pdf_toolkit.py — stamp_pdf non-finite font sizes
    # ------------------------------------------------------------------
    def test_11_stamp_pdf_rejects_nonfinite_and_invalid_font_sizes(self) -> None:
        one_page = _make_minimal_one_page_pdf("Stamp Target")
        bad_values = [float("inf"), float("-inf"), float("nan"), 0, -12.0, True]
        for bad in bad_values:
            with self.assertRaises(PdfValidationError, msg=f"watermark_font_size={bad!r}"):
                stamp_pdf(one_page, watermark="DRAFT", watermark_font_size=bad)  # type: ignore[arg-type]
            with self.assertRaises(PdfValidationError, msg=f"header_font_size={bad!r}"):
                stamp_pdf(one_page, header="Header", header_font_size=bad)  # type: ignore[arg-type]
            with self.assertRaises(PdfValidationError, msg=f"footer_font_size={bad!r}"):
                stamp_pdf(one_page, footer="Footer", footer_font_size=bad)  # type: ignore[arg-type]

        # Valid finite positive sizes succeed and emit zero literal inf/nan tokens
        stamped = stamp_pdf(
            one_page,
            watermark="DRAFT",
            header="Manuscript Header",
            footer="Manuscript Footer",
            watermark_font_size=36.0,
            header_font_size=10.0,
            footer_font_size=9.5,
        )
        self.assertTrue(stamped.startswith(b"%PDF-"))
        self.assertNotIn(b" inf ", stamped.lower())
        self.assertNotIn(b" nan ", stamped.lower())

    # ------------------------------------------------------------------
    # MEDIUM #21: doctor.py — enforce_rootless_unprivileged hardening
    # ------------------------------------------------------------------
    def test_12_enforce_rootless_unprivileged_catches_pkexec_sudo_cmd_and_real_uid_zero(self) -> None:
        # 1. PKEXEC_UID and SUDO_COMMAND must trigger PrivilegedExecutionError
        for marker, val in (("PKEXEC_UID", "1000"), ("SUDO_COMMAND", "/usr/bin/python3")):
            res = enforce_rootless_unprivileged(
                platform_name="Linux",
                env={marker: val},
                geteuid_fn=lambda: 1000,
                getuid_fn=lambda: 1000,
                raise_on_privileged=False,
            )
            self.assertFalse(res["rootless"], marker)
            self.assertTrue(res["privileged"], marker)
            with self.assertRaises(PrivilegedExecutionError, msg=marker):
                enforce_rootless_unprivileged(
                    platform_name="Linux",
                    env={marker: val},
                    geteuid_fn=lambda: 1000,
                    getuid_fn=lambda: 1000,
                    raise_on_privileged=True,
                )

        # 2. Real UID == 0 rejected even when effective UID is dropped to 1000
        with self.assertRaises(PrivilegedExecutionError):
            enforce_rootless_unprivileged(
                platform_name="Linux",
                env={},
                geteuid_fn=lambda: 1000,
                getuid_fn=lambda: 0,
                raise_on_privileged=True,
            )

        # 3. Direct os.getuid() == 0 probe works without passing getuid_fn explicitly
        if hasattr(os, "getuid"):
            with mock.patch("os.getuid", return_value=0):
                with self.assertRaises(PrivilegedExecutionError):
                    enforce_rootless_unprivileged(
                        platform_name="Linux",
                        env={},
                        geteuid_fn=lambda: 1000,
                        raise_on_privileged=True,
                    )

        # 4. Clean unprivileged user passes cleanly
        ok = enforce_rootless_unprivileged(
            platform_name="Linux",
            env={"HOME": "/tmp/user"},
            geteuid_fn=lambda: 1000,
            getuid_fn=lambda: 1000,
            raise_on_privileged=True,
        )
        self.assertTrue(ok["rootless"])
        self.assertFalse(ok["privileged"])


if __name__ == "__main__":
    unittest.main()
