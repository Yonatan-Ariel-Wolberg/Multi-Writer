"""
Wave G Comprehensive Regression Suite — Zotero/Mendeley Collections & Tags,
Read-Only Zotero SQLite Import, Mendeley BibTeX Corruption Cleaner,
Duplicate Finder & Merger, RIS/CSL-JSON Round-Trip, Embedded Offline PDF
Reader & Highlight-to-Quote Extractor, and ReferenceManagerTab UI.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import unittest
from typing import List, Tuple
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.references.manager import (
    CollectionNode,
    ReferenceItem,
    ReferenceManager,
    clean_mendeley_bibtex,
)
from multi_writer.references.pdf_reader import (
    VALID_HIGHLIGHT_COLORS,
    LocalPdfDocument,
    LocalPdfReaderWidget,
    format_highlight_quote,
)
from multi_writer.references.ui_tab import ReferenceLibraryTab, ReferenceManagerTab
from multi_writer.ui.theme import DARK_TOKENS, LIGHT_TOKENS, SEPIA_TOKENS
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


def _escape_pdf_literal(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_valid_pdf(pdf_path: str, pages_lines: List[List[str]]) -> str:
    """
    Writes a standards-compliant multi-page PDF with real Type1 Helvetica text
    streams and an exact byte-offset xref table (100% offline pure-Python).
    """
    objects: List[bytes] = []
    # Obj 1: Catalog, Obj 2: Pages, Obj 3: Helvetica Font
    num_pages = max(1, len(pages_lines))
    page_obj_nums = [4 + idx * 2 for idx in range(num_pages)]
    kids_str = " ".join(f"{n} 0 R" for n in page_obj_nums)

    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {num_pages} >>\nendobj\n".encode("ascii"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    for idx, lines in enumerate(pages_lines):
        page_num = 4 + idx * 2
        stream_num = page_num + 1
        ops = ["BT", "/F1 12 Tf"]
        y = 720
        for line in lines:
            ops.append(f"1 0 0 1 72 {y} Tm ({_escape_pdf_literal(line)}) Tj")
            y -= 18
        ops.append("ET")
        stream_bytes = ("\n".join(ops) + "\n").encode("latin-1", errors="replace")

        page_obj = (
            f"{page_num} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {stream_num} 0 R >>\n"
            f"endobj\n"
        ).encode("ascii")
        stream_obj = (
            f"{stream_num} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"endstream\nendobj\n"
        )
        objects.append(page_obj)
        objects.append(stream_obj)

    header = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    buf = bytearray(header)
    offsets: List[int] = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )

    os.makedirs(os.path.dirname(os.path.abspath(pdf_path)), exist_ok=True)
    with open(pdf_path, "wb") as fh:
        fh.write(bytes(buf))
    return pdf_path


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class TestWaveGCollectionsAndTags(unittest.TestCase):
    """Nested Collections & Tags CRUD, recursive queries, unfiled filtering, and atomic persistence."""

    def test_nested_collections_crud_tags_and_atomic_persistence(self):
        with tempfile.TemporaryDirectory(prefix="mw_wg_col_") as td:
            lib_path = os.path.join(td, "references.json")
            mgr = ReferenceManager(lib_path)

            ref_root = ReferenceItem(
                citekey="wolberg2026",
                title="Exome CNV Ensemble Workflow",
                authors=["Wolberg, Yonatan"],
                year="2026",
                journal="Bioinformatics",
                tags=["CNV", "DDD-Africa"],
                highlights=[
                    {
                        "id": "hl_001",
                        "citekey": "wolberg2026",
                        "page": 3,
                        "quote": "Ensemble consensus lifts precision substantially.",
                        "note": "Key result",
                        "color": "yellow",
                        "created_at": "2026-12-23T00:00:00Z",
                    }
                ],
            )
            ref_child = ReferenceItem(
                citekey="lombard2025",
                title="African Paediatric Developmental Cohorts",
                authors=["Lombard, Zane"],
                year="2025",
                journal="AJHG",
                tags=["DDD-Africa", "Clinical"],
            )
            ref_unfiled = ReferenceItem(
                citekey="unfiled2024",
                title="Standalone Background Review",
                authors=["Hazelhurst, Scott"],
                year="2024",
                journal="Genome Medicine",
                tags=["HPC"],
            )
            mgr.add(ref_root)
            mgr.add(ref_child)
            mgr.add(ref_unfiled)

            c_parent = mgr.create_collection("Genomics")
            c_child = mgr.create_collection("Exome CNV", parent_id=c_parent.id)
            c_grand = mgr.create_collection("DDD-Africa Cohort", parent_id=c_child.id)

            self.assertIsInstance(c_parent, CollectionNode)
            self.assertTrue(mgr.assign_to_collection("wolberg2026", c_parent.id))
            self.assertTrue(mgr.assign_to_collection("lombard2025", c_grand.id))

            # Recursive vs direct collection retrieval
            direct_keys = {r.citekey for r in mgr.get_collection_items(c_parent.id, recursive=False)}
            rec_keys = {r.citekey for r in mgr.get_collection_items(c_parent.id, recursive=True)}
            self.assertEqual(direct_keys, {"wolberg2026"})
            self.assertEqual(rec_keys, {"wolberg2026", "lombard2025"})

            # Unfiled check
            self.assertEqual([r.citekey for r in mgr.get_unfiled_items()], ["unfiled2024"])

            # Tags listing & case-insensitive filter
            self.assertEqual(mgr.list_all_tags(), ["Clinical", "CNV", "DDD-Africa", "HPC"])
            self.assertEqual(
                {r.citekey for r in mgr.filter_by_tag("ddd-africa")},
                {"wolberg2026", "lombard2025"},
            )

            # Rename collection
            renamed = mgr.rename_collection(c_child.id, "Exome CNV Methods")
            self.assertIsNotNone(renamed)
            self.assertEqual(mgr.collections_tree[c_child.id].name, "Exome CNV Methods")

            # Atomic save & reload round-trip
            mgr.save()
            self.assertEqual([f for f in os.listdir(td) if ".tmp_" in f], [])
            # references.json remains flat {citekey: dict} for backwards compatibility
            with open(lib_path, "r", encoding="utf-8") as fh:
                raw_refs = json.load(fh)
            self.assertIn("wolberg2026", raw_refs)
            self.assertEqual(raw_refs["wolberg2026"]["highlights"][0]["id"], "hl_001")

            reloaded = ReferenceManager(lib_path)
            self.assertEqual(len(reloaded.collections_tree), 3)
            self.assertEqual(reloaded.collections_tree[c_child.id].name, "Exome CNV Methods")
            self.assertEqual(
                {r.citekey for r in reloaded.get_collection_items(c_parent.id, recursive=True)},
                {"wolberg2026", "lombard2025"},
            )
            self.assertEqual(len(reloaded.get("wolberg2026").highlights), 1)

            # Delete nested branch & confirm references survive as unfiled
            self.assertTrue(reloaded.delete_collection(c_child.id, recursive=True))
            self.assertNotIn(c_child.id, reloaded.collections_tree)
            self.assertNotIn(c_grand.id, reloaded.collections_tree)
            self.assertIsNotNone(reloaded.get("lombard2025"))
            self.assertEqual(reloaded.get("lombard2025").collections, [])
            reloaded.save()

            reloaded2 = ReferenceManager(lib_path)
            self.assertEqual(list(reloaded2.collections_tree.keys()), [c_parent.id])


class TestWaveGZoteroReadOnlyImport(unittest.TestCase):
    """Read-only Zotero SQLite import: nested collections, tags, Trash exclusion, PDF resolution & LFI guard."""

    def test_zotero_sqlite_readonly_nested_collections_tags_trash_pdf_and_lfi_block(self):
        with tempfile.TemporaryDirectory(prefix="mw_wg_zot_") as td:
            zot_dir = os.path.join(td, "ZoteroProfile")
            os.makedirs(zot_dir, exist_ok=True)
            db_path = os.path.join(zot_dir, "zotero.sqlite")

            # Real local PDF inside storage/<attachmentKey>/sample.pdf
            valid_pdf = _build_valid_pdf(
                os.path.join(zot_dir, "storage", "ATTVAL01", "sample.pdf"),
                [["Exome CNV calling benchmark on African cohorts."]],
            )

            # Outside file for LFI traversal & symlink escape tests
            outside_pdf = _build_valid_pdf(
                os.path.join(td, "outside_secret.pdf"),
                [["CONFIDENTIAL OUTSIDE STORAGE"]],
            )
            sym_dir = os.path.join(zot_dir, "storage", "ATTSYM01")
            os.makedirs(sym_dir, exist_ok=True)
            sym_pdf = os.path.join(sym_dir, "escape.pdf")
            os.symlink(outside_pdf, sym_pdf)

            conn = sqlite3.connect(db_path)
            c = conn.cursor()
            c.execute("CREATE TABLE itemTypes (itemTypeID INT, typeName TEXT)")
            c.executemany(
                "INSERT INTO itemTypes VALUES (?, ?)",
                [(1, "journalArticle"), (2, "attachment")],
            )
            c.execute("CREATE TABLE items (itemID INT, itemTypeID INT, key TEXT)")
            c.executemany(
                "INSERT INTO items VALUES (?, ?, ?)",
                [
                    (1, 1, "ITEM0001"),
                    (2, 1, "ITEM0002"),
                    (3, 1, "ITEM0003"),
                    (4, 1, "ITEM0004"),
                    (5, 1, "TRASH005"),
                    (101, 2, "ATTVAL01"),
                    (102, 2, "ATTBAD02"),
                    (103, 2, "ATTSYM01"),
                    (104, 2, "ATTABS04"),
                ],
            )
            c.execute("CREATE TABLE deletedItems (itemID INT)")
            c.execute("INSERT INTO deletedItems VALUES (5)")

            c.execute("CREATE TABLE fields (fieldID INT, fieldName TEXT)")
            c.executemany(
                "INSERT INTO fields VALUES (?, ?)",
                [(1, "title"), (2, "date"), (3, "publicationTitle"), (4, "DOI")],
            )
            c.execute("CREATE TABLE itemDataValues (valueID INT, value TEXT)")
            c.executemany(
                "INSERT INTO itemDataValues VALUES (?, ?)",
                [
                    (1, "Multi-Caller Exome CNV Benchmark"),
                    (2, "2026"),
                    (3, "Bioinformatics"),
                    (4, "10.1093/bioinformatics/wg001"),
                    (5, "Traversal Attempt Paper"),
                    (6, "Symlink Escape Paper"),
                    (7, "Absolute Path Paper"),
                    (8, "Deleted Trash Paper"),
                ],
            )
            c.execute("CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT)")
            c.executemany(
                "INSERT INTO itemData VALUES (?, ?, ?)",
                [
                    (1, 1, 1), (1, 2, 2), (1, 3, 3), (1, 4, 4),
                    (2, 1, 5), (2, 2, 2),
                    (3, 1, 6), (3, 2, 2),
                    (4, 1, 7), (4, 2, 2),
                    (5, 1, 8), (5, 2, 2),
                ],
            )
            c.execute("CREATE TABLE creatorTypes (creatorTypeID INT, creatorType TEXT)")
            c.execute("INSERT INTO creatorTypes VALUES (1, 'author')")
            c.execute("CREATE TABLE creatorData (creatorID INT, lastName TEXT, firstName TEXT)")
            c.executemany(
                "INSERT INTO creatorData VALUES (?, ?, ?)",
                [
                    (1, "Wolberg", "Yonatan"),
                    (2, "Trav", "Eve"),
                    (3, "Sym", "Mallory"),
                    (4, "Abs", "Trent"),
                    (5, "Trash", "Ghost"),
                ],
            )
            c.execute("CREATE TABLE itemCreators (itemID INT, creatorID INT, creatorTypeID INT, orderIndex INT)")
            c.executemany(
                "INSERT INTO itemCreators VALUES (?, ?, 1, 0)",
                [(1, 1), (2, 2), (3, 3), (4, 4), (5, 5)],
            )

            # Nested Zotero collections
            c.execute("CREATE TABLE collections (collectionID INT, collectionName TEXT, parentCollectionID INT)")
            c.executemany(
                "INSERT INTO collections VALUES (?, ?, ?)",
                [
                    (10, "PhD Literature", None),
                    (11, "Exome CNV Callers", 10),
                ],
            )
            c.execute("CREATE TABLE collectionItems (collectionID INT, itemID INT)")
            c.execute("INSERT INTO collectionItems VALUES (11, 1)")

            # Zotero tags + itemTags
            c.execute("CREATE TABLE tags (tagID INT, name TEXT)")
            c.executemany("INSERT INTO tags VALUES (?, ?)", [(1, "CNV"), (2, "DDD-Africa")])
            c.execute("CREATE TABLE itemTags (itemID INT, tagID INT)")
            c.executemany("INSERT INTO itemTags VALUES (1, ?)", [(1,), (2,)])

            # Zotero itemAttachments (1 valid + 3 LFI/escape attacks)
            c.execute("CREATE TABLE itemAttachments (itemID INT, parentItemID INT, contentType TEXT, path TEXT)")
            c.executemany(
                "INSERT INTO itemAttachments VALUES (?, ?, ?, ?)",
                [
                    (101, 1, "application/pdf", "storage:sample.pdf"),
                    (102, 2, "application/pdf", "storage:../../../outside_secret.pdf"),
                    (103, 3, "application/pdf", "storage:escape.pdf"),
                    (104, 4, "application/pdf", outside_pdf),
                ],
            )
            conn.commit()
            conn.close()

            sha_before = _sha256_file(db_path)

            mgr = ReferenceManager()
            imported = mgr.import_zotero_sqlite(db_path)

            sha_after = _sha256_file(db_path)
            self.assertEqual(sha_before, sha_after, "Zotero SQLite DB bytes must remain untouched (read-only)")
            self.assertEqual(imported, 4, "Deleted Trash row must be excluded")

            titles = {r.title for r in mgr.all_items()}
            self.assertNotIn("Deleted Trash Paper", titles)

            # Nested collections imported cleanly
            col_by_name = {n.name: n for n in mgr.collections_tree.values()}
            self.assertIn("PhD Literature", col_by_name)
            self.assertIn("Exome CNV Callers", col_by_name)
            parent_node = col_by_name["PhD Literature"]
            child_node = col_by_name["Exome CNV Callers"]
            self.assertEqual(child_node.parent_id, parent_node.id)

            parent_items = mgr.get_collection_items(parent_node.id, recursive=True)
            self.assertEqual(len(parent_items), 1)
            item1 = parent_items[0]
            self.assertEqual(item1.title, "Multi-Caller Exome CNV Benchmark")
            self.assertEqual(set(item1.tags), {"CNV", "DDD-Africa"})
            self.assertEqual(item1.pdf_path, os.path.realpath(valid_pdf))

            # Verify ALL LFI / symlink / absolute-path attachment attacks were strictly blocked
            by_title = {r.title: r for r in mgr.all_items()}
            self.assertEqual(by_title["Traversal Attempt Paper"].pdf_path, "")
            self.assertEqual(by_title["Symlink Escape Paper"].pdf_path, "")
            self.assertEqual(by_title["Absolute Path Paper"].pdf_path, "")


class TestWaveGMendeleyCleaner(unittest.TestCase):
    """Mendeley BibTeX export-corruption cleaner and clean importer."""

    def test_clean_mendeley_bibtex_repairs_dois_escapes_braces_duplicates_and_imports(self):
        corrupted_bib = (
            '@string{bioinf = "Bioinformatics"}\n\n'
            "@article{wolberg2024,\n"
            "  title = {GATK{\\_}gCNV {\\&} 95{\\%} Yield with {\\\\_}Double},\n"
            "  author = {Wolberg, Yonatan},\n"
            "  journal = bioinf,\n"
            "  journal = {Duplicate Journal},\n"
            "  year = {{2024}},\n"
            "  pages = {{100--125}},\n"
            "  doi = {http://dx.doi.org/ 10.1093 / bioinf{\\_}2024 },\n"
            "  annote = {},\n"
            "  file = {   }\n"
            "}\n\n"
            "@article{wolberg2024,\n"
            "  title = {Follow-Up Validation {\\&} Clinical Cohort},\n"
            "  author = {Wolberg, Yonatan},\n"
            "  journal = {Genome Medicine},\n"
            "  year = {{2024}},\n"
            "  doi = {https://doi.org/10.1186/s13073-024-001}\n"
            "}\n"
        )

        cleaned, stats = clean_mendeley_bibtex(corrupted_bib)
        self.assertGreaterEqual(stats["escaped_chars_fixed"], 5)
        self.assertEqual(stats["mangled_dois_fixed"], 2)
        self.assertGreaterEqual(stats["double_braced_fields_fixed"], 3)
        self.assertEqual(stats["empty_fields_removed"], 2)
        self.assertEqual(stats["duplicate_fields_removed"], 1)
        self.assertEqual(stats["duplicate_citekeys_fixed"], 1)
        self.assertGreater(stats["total_repairs"], 10)

        # Cleaned output contains zero Mendeley corruption patterns
        self.assertNotIn(r"{\_}", cleaned)
        self.assertNotIn(r"{\\_}", cleaned)
        self.assertNotIn(r"{\&}", cleaned)
        self.assertNotIn(r"{\%}", cleaned)
        self.assertNotIn("http://dx.doi.org/", cleaned)
        self.assertNotIn("https://doi.org/", cleaned)
        self.assertIn("year = {2024}", cleaned)
        self.assertIn("pages = {100--125}", cleaned)
        self.assertIn("doi = {10.1093/bioinf_2024}", cleaned)
        self.assertIn("@article{wolberg2024a,", cleaned)

        # End-to-end import from file via import_mendeley_bibtex
        with tempfile.TemporaryDirectory(prefix="mw_wg_mend_") as td:
            bib_file = os.path.join(td, "mendeley_export.bib")
            with open(bib_file, "w", encoding="utf-8") as fh:
                fh.write(corrupted_bib)

            mgr = ReferenceManager()
            imported_count, import_stats = mgr.import_mendeley_bibtex(bib_file)
            self.assertEqual(imported_count, 2)
            self.assertEqual(import_stats["duplicate_citekeys_fixed"], 1)

            first = mgr.get("wolberg2024")
            second = mgr.get("wolberg2024a")
            self.assertIsNotNone(first)
            self.assertIsNotNone(second)
            self.assertEqual(first.title, "GATK_gCNV & 95% Yield with _Double")
            self.assertEqual(first.journal, "Bioinformatics")
            self.assertEqual(first.year, "2024")
            self.assertEqual(first.pages, "100--125")
            self.assertEqual(first.doi, "10.1093/bioinf_2024")
            self.assertEqual(second.doi, "10.1186/s13073-024-001")
            self.assertEqual(second.title, "Follow-Up Validation & Clinical Cohort")


class TestWaveGDuplicateFinderAndMerger(unittest.TestCase):
    """Duplicate detection (exact DOI & title+year similarity) and lossless atomic merger."""

    def test_find_and_merge_duplicates_preserves_metadata_tags_collections_pdf_and_highlights(self):
        with tempfile.TemporaryDirectory(prefix="mw_wg_dup_") as td:
            lib_path = os.path.join(td, "references.json")
            mgr = ReferenceManager(lib_path)

            c1 = mgr.create_collection("Methods")
            c2 = mgr.create_collection("Clinical")

            # Pair A: Exact DOI match (prefixed vs bare), complementary metadata
            mgr.add(ReferenceItem(
                citekey="dup_a1",
                title="Exome CNV Prioritization with CatBoost",
                authors=["Wolberg, Yonatan"],
                year="2026",
                journal="Bioinformatics",
                volume="42",
                pages="10--22",
                doi="https://doi.org/10.1093/bioinf/dup1",
                abstract="Detailed ML benchmark abstract.",
                tags=["ML", "CNV"],
                notes="Primary note.",
                highlights=[{"id": "hl1", "citekey": "dup_a1", "page": 1, "quote": "Quote one", "note": "", "color": "yellow", "created_at": "2026-01-01T00:00:00Z"}],
            ))
            mgr.add(ReferenceItem(
                citekey="dup_a2",
                title="Exome CNV Prioritization with CatBoost",
                authors=["Wolberg, Yonatan"],
                year="2026",
                doi="10.1093/bioinf/dup1",
                url="https://example.org/dup1",
                pdf_path="/tmp/fake_local_paper.pdf",
                tags=["Clinical", "CNV"],
                notes="Secondary reading note.",
                highlights=[{"id": "hl2", "citekey": "dup_a2", "page": 4, "quote": "Quote two", "note": "Important", "color": "green", "created_at": "2026-01-02T00:00:00Z"}],
            ))
            mgr.assign_to_collection("dup_a1", c1.id)
            mgr.assign_to_collection("dup_a2", c2.id)

            # Pair B: High-similarity normalized title + matching year (no DOI)
            mgr.add(ReferenceItem(
                citekey="title_b1",
                title="Population-Agnostic Internal Allele Frequency Filtering for Rare Variants",
                authors=["Smith, Jane"],
                year="2025",
                journal="AJHG",
            ))
            mgr.add(ReferenceItem(
                citekey="title_b2",
                title="Population Agnostic Internal Allele Frequency Filtering for Rare Variants.",
                authors=["Smith, Jane"],
                year="2025",
                publisher="Cell Press",
            ))

            # Unrelated distinct paper (must not match)
            mgr.add(ReferenceItem(
                citekey="unique_c1",
                title="Unrelated Quantum Mechanics Monograph",
                authors=["Bohr, Niels"],
                year="1930",
                journal="Phys Rev",
            ))

            groups = mgr.find_duplicates()
            self.assertEqual(len(groups), 2)
            by_reason = {g["reason"]: g for g in groups}
            self.assertIn("exact_doi", by_reason)
            self.assertIn("title_year_similarity", by_reason)
            self.assertEqual(by_reason["exact_doi"]["confidence"], 1.0)
            self.assertGreaterEqual(by_reason["title_year_similarity"]["confidence"], 0.88)

            doi_grp = by_reason["exact_doi"]
            merged = mgr.merge_duplicates(doi_grp["primary_key"], doi_grp["duplicate_keys"])
            self.assertIsNotNone(merged)
            self.assertEqual(len(mgr.references), 4)
            # All metadata, tags, collections, pdf_path, notes, and highlights preserved
            self.assertEqual(merged.abstract, "Detailed ML benchmark abstract.")
            self.assertEqual(merged.url, "https://example.org/dup1")
            self.assertEqual(merged.pdf_path, "/tmp/fake_local_paper.pdf")
            self.assertIn("Primary note.", merged.notes)
            self.assertIn("Secondary reading note.", merged.notes)
            self.assertEqual(set(merged.tags), {"ML", "CNV", "Clinical"})
            self.assertEqual(set(merged.collections), {c1.id, c2.id})
            self.assertEqual({h["id"] for h in merged.highlights}, {"hl1", "hl2"})
            for hl in merged.highlights:
                self.assertEqual(hl["citekey"], merged.citekey)

            # Both collection nodes now point strictly to surviving primary key
            self.assertEqual([r.citekey for r in mgr.get_collection_items(c1.id)], [merged.citekey])
            self.assertEqual([r.citekey for r in mgr.get_collection_items(c2.id)], [merged.citekey])

            # Persisted atomically to disk
            reloaded = ReferenceManager(lib_path)
            self.assertIsNotNone(reloaded.get(merged.citekey))
            self.assertEqual(len(reloaded.get(merged.citekey).highlights), 2)


class TestWaveGRisAndCslJsonRoundTrip(unittest.TestCase):
    """RIS & CSL-JSON export -> re-import round-trip fidelity."""

    def test_ris_and_csl_json_export_reimport_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="mw_wg_exp_") as td:
            src = ReferenceManager()
            src.add(ReferenceItem(
                citekey="wolberg2026",
                entry_type="article",
                title="Exome CNV Ensemble Calling",
                authors=["Wolberg, Yonatan", "Lombard, Zane"],
                editors=["Hazelhurst, Scott"],
                year="2026",
                journal="Bioinformatics",
                publisher="Oxford University Press",
                volume="42",
                number="5",
                pages="101-118",
                doi="https://doi.org/10.1093/bioinformatics/btz999",
                url="https://example.org/wolberg2026",
                abstract="Ensemble calling improves clinical CNV diagnostic yield.",
                tags=["CNV", "Exome"],
            ))
            src.add(ReferenceItem(
                citekey="ismb2025",
                entry_type="inproceedings",
                title="Scalable Nextflow Pipelines",
                authors=["African Genomics Consortium"],
                year="2025",
                booktitle="Proceedings of ISMB",
                publisher="ISCB",
                pages="12-20",
                doi="10.1000/ismb.2025",
            ))

            # 1. RIS Export -> Re-import round-trip
            ris_path = os.path.join(td, "library.ris")
            ris_text = src.export_ris(output_path=ris_path)
            self.assertTrue(os.path.isfile(ris_path))
            for required_tag in ("TY  - JOUR", "TI  - ", "AU  - ", "JO  - ", "PY  - 2026", "VL  - 42", "IS  - 5", "SP  - 101", "EP  - 118", "DO  - 10.1093/bioinformatics/btz999", "UR  - ", "AB  - ", "KW  - CNV", "ER  -"):
                self.assertIn(required_tag, ris_text)

            dst_ris = ReferenceManager()
            self.assertEqual(dst_ris.import_ris(ris_path), 2)
            r_art = dst_ris.get("wolberg2026")
            self.assertIsNotNone(r_art)
            self.assertEqual(r_art.entry_type, "article")
            self.assertEqual(r_art.title, "Exome CNV Ensemble Calling")
            self.assertEqual(r_art.authors, ["Wolberg, Yonatan", "Lombard, Zane"])
            self.assertEqual(r_art.editors, ["Hazelhurst, Scott"])
            self.assertEqual(r_art.year, "2026")
            self.assertEqual(r_art.journal, "Bioinformatics")
            self.assertEqual(r_art.volume, "42")
            self.assertEqual(r_art.number, "5")
            self.assertEqual(r_art.pages, "101-118")
            self.assertEqual(r_art.doi, "10.1093/bioinformatics/btz999")
            self.assertEqual(r_art.url, "https://example.org/wolberg2026")
            self.assertIn("clinical CNV diagnostic yield", r_art.abstract)
            self.assertEqual(set(r_art.tags), {"CNV", "Exome"})

            # 2. CSL-JSON Export -> Re-import round-trip
            csl_path = os.path.join(td, "library.csl.json")
            csl_text = src.export_csl_json(output_path=csl_path)
            self.assertTrue(os.path.isfile(csl_path))
            parsed_csl = json.loads(csl_text)
            self.assertIsInstance(parsed_csl, list)
            self.assertEqual(len(parsed_csl), 2)
            c0 = parsed_csl[0]
            self.assertEqual(c0["id"], "wolberg2026")
            self.assertEqual(c0["type"], "article-journal")
            self.assertEqual(c0["author"][0], {"family": "Wolberg", "given": "Yonatan"})
            self.assertEqual(c0["issued"], {"date-parts": [[2026]]})
            self.assertEqual(c0["container-title"], "Bioinformatics")
            self.assertEqual(c0["DOI"], "10.1093/bioinformatics/btz999")
            self.assertEqual(c0["URL"], "https://example.org/wolberg2026")
            self.assertIn("clinical CNV diagnostic yield", c0["abstract"])
            # Corporate author preserved as literal
            self.assertEqual(parsed_csl[1]["author"][0], {"literal": "African Genomics Consortium"})

            dst_csl = ReferenceManager()
            self.assertEqual(dst_csl.import_csl_json(csl_path), 2)
            c_art = dst_csl.get("wolberg2026")
            self.assertIsNotNone(c_art)
            self.assertEqual(c_art.entry_type, "article")
            self.assertEqual(c_art.title, "Exome CNV Ensemble Calling")
            self.assertEqual(c_art.authors, ["Wolberg, Yonatan", "Lombard, Zane"])
            self.assertEqual(c_art.year, "2026")
            self.assertEqual(c_art.journal, "Bioinformatics")
            self.assertEqual(c_art.doi, "10.1093/bioinformatics/btz999")
            c_conf = dst_csl.get("ismb2025")
            self.assertIsNotNone(c_conf)
            self.assertEqual(c_conf.entry_type, "inproceedings")
            self.assertEqual(c_conf.booktitle, "Proceedings of ISMB")


class TestWaveGOfflinePdfReader(unittest.TestCase):
    """Offline LocalPdfDocument & LocalPdfReaderWidget text extraction, highlights, and quote formatting."""

    def test_local_pdf_document_extraction_search_highlights_render_and_formatting(self):
        with tempfile.TemporaryDirectory(prefix="mw_wg_pdf_") as td:
            pdf_path = _build_valid_pdf(
                os.path.join(td, "benchmark_paper.pdf"),
                [
                    ["Page One Introduction: Exome sequencing detects rare deletions."],
                    ["Page Two Results: Diagnostic yield reached 95% across African cohorts."],
                ],
            )
            doc = LocalPdfDocument(pdf_path, citekey="wolberg2026")
            self.assertEqual(doc.page_count, 2)
            self.assertIn("Exome sequencing detects rare deletions", doc.get_page_text(1))
            self.assertIn("Diagnostic yield reached 95%", doc.get_page_text(2))

            hits = doc.search("diagnostic yield")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["page"], 2)

            # Optional local offline page render via gs or pdftoppm when installed
            if LocalPdfDocument.available_render_backend() is not None:
                png_path = doc.render_page_image(1, dpi=96, output_dir=td)
                self.assertIsNotNone(png_path)
                self.assertTrue(os.path.isfile(png_path))
                with open(png_path, "rb") as fh:
                    self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")
            # Also verify safe None return when no local renderer is installed
            with mock.patch.object(LocalPdfDocument, "available_render_backend", return_value=None):
                self.assertIsNone(doc.render_page_image(1))

            # Highlights CRUD & atomic sidecar persistence
            hl = doc.add_highlight(
                page=2,
                quote="Diagnostic yield reached 95% across African cohorts.",
                note="Primary efficacy metric",
                color="green",
            )
            self.assertEqual(hl["color"], "green")
            self.assertIn(hl["color"], VALID_HIGHLIGHT_COLORS)
            sidecar = doc.save_highlights()
            self.assertTrue(os.path.isfile(sidecar))

            reloaded = LocalPdfDocument(pdf_path, citekey="wolberg2026")
            self.assertEqual(len(reloaded.get_highlights()), 1)
            self.assertEqual(reloaded.get_highlights(page=2)[0]["note"], "Primary efficacy metric")

            # 1-click Quote + Citation formatting (Markdown & LaTeX)
            md_q = format_highlight_quote(hl["quote"], "wolberg2026", 2, fmt="markdown")
            self.assertEqual(
                md_q,
                '> "Diagnostic yield reached 95% across African cohorts." [@wolberg2026, p. 2]',
            )
            tex_q = format_highlight_quote(hl["quote"], "wolberg2026", 2, fmt="latex")
            self.assertIn("\\begin{quote}", tex_q)
            self.assertIn(r"95\%", tex_q)
            self.assertIn(r"\end{quote}\cite[p.~2]{wolberg2026}", tex_q)

            doc.cleanup_render_cache()

    def test_local_pdf_reader_widget_navigation_signals_and_three_themes(self):
        ensure_qapplication()
        with tempfile.TemporaryDirectory(prefix="mw_wg_pdfw_") as td:
            pdf_path = _build_valid_pdf(
                os.path.join(td, "reader_sample.pdf"),
                [
                    ["First page overview of CNV calling."],
                    ["Second page discussion of clinical specificity."],
                ],
            )
            widget = LocalPdfReaderWidget()
            try:
                quotes_received: List[str] = []
                annots_received: List[Tuple[str, dict]] = []
                widget.quote_extracted.connect(quotes_received.append)
                widget.annotation_saved.connect(lambda k, d: annots_received.append((k, d)))

                pages = widget.load_pdf(pdf_path, citekey="wolberg2026")
                self.assertEqual(pages, 2)
                self.assertIn("First page overview", widget.txt_page_view.toPlainText())

                self.assertEqual(widget.next_page(), 2)
                self.assertIn("clinical specificity", widget.txt_page_view.toPlainText())
                self.assertEqual(widget.prev_page(), 1)

                hits = widget.search_text("clinical specificity")
                self.assertEqual(len(hits), 1)
                self.assertEqual(widget.spin_page.value(), 2)

                saved = widget.add_highlight_from_selection(
                    quote="Second page discussion of clinical specificity.",
                    note="Use in Ch. 5",
                    color="blue",
                )
                self.assertIsNotNone(saved)
                self.assertEqual(len(annots_received), 1)
                self.assertEqual(annots_received[0][0], "wolberg2026")
                self.assertEqual(annots_received[0][1]["color"], "blue")

                md_quote = widget.extract_selected_quote(fmt="markdown")
                self.assertEqual(
                    md_quote,
                    '> "Second page discussion of clinical specificity." [@wolberg2026, p. 2]',
                )
                tex_quote = widget.extract_selected_quote(fmt="latex")
                self.assertIn(r"\end{quote}\cite[p.~2]{wolberg2026}", tex_quote)
                self.assertEqual(len(quotes_received), 2)

                self.assertTrue(widget.delete_selected_highlight(saved["id"]))
                self.assertEqual(widget.document.get_highlights(), [])

                # Light / Dark / Book Sepia theme parity
                widget.apply_theme("light")
                self.assertIn(LIGHT_TOKENS["editor_bg"], widget.txt_page_view.styleSheet())
                widget.apply_theme("dark")
                self.assertIn(DARK_TOKENS["editor_bg"], widget.txt_page_view.styleSheet())
                widget.apply_theme("sepia")
                self.assertIn(SEPIA_TOKENS["editor_bg"], widget.txt_page_view.styleSheet())
                self.assertIn(SEPIA_TOKENS["surface"], widget.list_highlights.styleSheet())
            finally:
                cleanup_widget(widget)


class TestWaveGReferenceManagerTabUIAndStaticSafety(unittest.TestCase):
    """ReferenceManagerTab Qt UI workflows, 3-theme parity, and AST static safety checks."""

    def test_reference_manager_tab_collections_toolbar_pdf_quote_and_themes(self):
        ensure_qapplication()
        self.assertIs(ReferenceManagerTab, ReferenceLibraryTab)

        with tempfile.TemporaryDirectory(prefix="mw_wg_ui_") as td:
            lib_path = os.path.join(td, "references.json")
            pdf_path = _build_valid_pdf(
                os.path.join(td, "attached.pdf"),
                [["Clinical exome sequencing identifies pathogenic copy number variants."]],
            )

            mgr = ReferenceManager(lib_path)
            mgr.add(ReferenceItem(
                citekey="wolberg2026",
                title="Exome CNV Ensemble",
                authors=["Wolberg, Yonatan"],
                year="2026",
                journal="Bioinformatics",
                doi="10.1093/bioinf/001",
                tags=["CNV", "Pipeline"],
                pdf_path=pdf_path,
            ))
            mgr.add(ReferenceItem(
                citekey="dup2026",
                title="Exome CNV Ensemble",
                authors=["Wolberg, Yonatan"],
                year="2026",
                doi="https://doi.org/10.1093/bioinf/001",
                tags=["DuplicateTag"],
            ))
            mgr.add(ReferenceItem(
                citekey="other2025",
                title="Unrelated Clinical Protocol",
                authors=["Lombard, Zane"],
                year="2025",
                journal="AJHG",
                tags=["Clinical"],
            ))

            tab = ReferenceManagerTab(mgr)
            try:
                emitted_to_editor: List[str] = []
                tab.insert_citation_to_editor.connect(emitted_to_editor.append)

                # Collections & Tags tree CRUD + filtering
                c_root = tab.create_collection("Thesis Refs")
                c_sub = tab.create_collection("Chapter 4", parent_id=c_root.id)
                self.assertEqual(tab.collections_tree_widget.topLevelItemCount(), 4)

                # Select first row and assign to nested collection
                tab.table.selectRow(0)
                self.assertEqual(tab.assign_selected_to_collection(c_sub.id), 1)

                tab.set_library_filter("collection", c_root.id)
                self.assertEqual(tab.active_keys, ["wolberg2026"])

                tab.set_library_filter("unfiled")
                self.assertEqual(set(tab.active_keys), {"dup2026", "other2025"})

                tab.set_library_filter("tag", "Clinical")
                self.assertEqual(tab.active_keys, ["other2025"])

                tab.set_library_filter("all")
                self.assertEqual(len(tab.active_keys), 3)

                # Rename & delete collection check
                tab.rename_collection(c_sub.id, "Chapter 4 — Methods")
                self.assertEqual(mgr.collections_tree[c_sub.id].name, "Chapter 4 — Methods")

                # Find & merge duplicates from UI tab
                dup_groups = tab.find_and_merge_duplicates(auto_merge=True)
                self.assertEqual(len(dup_groups), 1)
                self.assertEqual(len(mgr.references), 2)
                self.assertIn("DuplicateTag", mgr.get("wolberg2026").tags)

                # Clean Import Mendeley .bib
                raw_mend = "@article{mend2023, title={A{\\_}B {\\&} C}, author={Doe, Jane}, year={{2023}}, doi={http://dx.doi.org/10.1000/m1}}"
                imp_cnt, imp_stats = tab.clean_import_mendeley_bibtex(raw_mend)
                self.assertEqual(imp_cnt, 1)
                self.assertGreaterEqual(imp_stats["mangled_dois_fixed"], 1)
                self.assertEqual(mgr.get("mend2023").doi, "10.1000/m1")

                # Export RIS & CSL-JSON from UI tab
                ris_out = os.path.join(td, "tab_out.ris")
                csl_out = os.path.join(td, "tab_out.csl.json")
                self.assertIn("TY  - JOUR", tab.export_ris(output_path=ris_out))
                self.assertEqual(len(json.loads(tab.export_csl_json(output_path=csl_out))), 3)

                # Open embedded Offline PDF Reader & extract quote citation back into active editor
                pages = tab.open_pdf_reader(citekey="wolberg2026")
                self.assertEqual(pages, 1)
                self.assertEqual(tab.inspector_tabs.currentIndex(), tab._pdf_tab_index)
                tab.pdf_reader.add_highlight_from_selection(
                    quote="Clinical exome sequencing identifies pathogenic copy number variants.",
                    note="Intro quote",
                    color="pink",
                )
                extracted = tab.pdf_reader.extract_selected_quote(fmt="markdown")
                self.assertEqual(
                    extracted,
                    '> "Clinical exome sequencing identifies pathogenic copy number variants." [@wolberg2026, p. 1]',
                )
                self.assertEqual(emitted_to_editor[-1], extracted)
                self.assertEqual(len(mgr.get("wolberg2026").highlights), 1)

                # Theme parity: Light, Dark, and Book Sepia
                tab.apply_theme("light")
                self.assertIn(LIGHT_TOKENS["surface"], tab.collections_tree_widget.styleSheet())
                self.assertIn(LIGHT_TOKENS["editor_bg"], tab.pdf_reader.txt_page_view.styleSheet())

                tab.apply_theme("dark")
                self.assertIn(DARK_TOKENS["surface"], tab.collections_tree_widget.styleSheet())
                self.assertIn(DARK_TOKENS["editor_bg"], tab.pdf_reader.txt_page_view.styleSheet())

                tab.apply_theme(False, mode="sepia")
                self.assertIn(SEPIA_TOKENS["editor_bg"], tab.table.styleSheet())
                self.assertIn(SEPIA_TOKENS["surface"], tab.collections_tree_widget.styleSheet())
                self.assertIn(SEPIA_TOKENS["editor_bg"], tab.pdf_reader.txt_page_view.styleSheet())
                self.assertIn(SEPIA_TOKENS["input_bg"], tab.search_input.styleSheet())

                # Delete collection preserves underlying references
                self.assertTrue(tab.delete_collection(c_root.id))
                self.assertEqual(len(mgr.references), 3)
            finally:
                cleanup_widget(tab)

    def test_ast_zero_silent_except_pass_and_offline_pdf_reader_isolation(self):
        owned_files = [
            "multi_writer/references/pdf_reader.py",
            "multi_writer/references/manager.py",
            "multi_writer/references/ui_tab.py",
            "tests/test_waveG_zotero_mendeley.py",
        ]
        for rel_path in owned_files:
            full_path = REPO_ROOT / rel_path
            tree = ast.parse(full_path.read_text(encoding="utf-8"), filename=rel_path)
            silent_hits = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler) and len(node.body) == 1:
                    stmt = node.body[0]
                    is_pass = isinstance(stmt, ast.Pass)
                    is_ellipsis = (
                        isinstance(stmt, ast.Expr)
                        and isinstance(stmt.value, ast.Constant)
                        and stmt.value.value is Ellipsis
                    )
                    if is_pass or is_ellipsis:
                        silent_hits.append(node.lineno)
            self.assertEqual(
                silent_hits,
                [],
                f"Silent except/pass found in {rel_path} at lines {silent_hits}",
            )

        # Verify pdf_reader.py imports ZERO networking modules (100% air-gapped)
        forbidden_net = {"urllib", "http", "socket", "requests", "aiohttp", "httpx", "ftplib", "smtplib"}
        pdf_tree = ast.parse((REPO_ROOT / "multi_writer/references/pdf_reader.py").read_text(encoding="utf-8"))
        imported_roots = set()
        for node in ast.walk(pdf_tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.split(".")[0])
        self.assertEqual(imported_roots & forbidden_net, set(), f"Forbidden network import in pdf_reader.py: {imported_roots & forbidden_net}")


if __name__ == "__main__":
    unittest.main()
