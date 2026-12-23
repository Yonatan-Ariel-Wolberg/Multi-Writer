"""
Wave H Comprehensive Verification Suite — Advanced Calc Formulas, 1M-Row Streaming
SQLite Pagination & Optional DuckDB/Parquet, Offline CSL 1.0.2 XML Citation Engine
& Clipper/OCR, 16 GB RAM-Safe Multi-Tier Offline AI, Map-Reduce, 15 Skills,
4 AI Engine Upgrades, and AssistantPane 3-Theme Qt UI.
"""

from __future__ import annotations

import ast
import builtins
import hashlib
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import threading
import unittest
from typing import Any, Dict, List
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multi_writer.ai.offline_ai import (
    DEFAULT_OFFLINE_MODEL,
    OFFLINE_MODEL_TIERS,
    SAFE_OFFLINE_MODELS,
    LocalAIConfig,
    ManagedOllamaRuntime,
    OfflineAIEngine,
    ProjectContextBuilder,
    analyze_full_manuscript_mapreduce,
    audit_ai_response_numbers,
    build_tracked_change_patch,
    check_ram_budget_for_tier,
    collect_troubleshooting_context,
    detect_system_memory_gb,
    recommend_safe_model_tier,
)
from multi_writer.ai.skills import BUILTIN_SKILLS, estimate_token_count, list_skills
from multi_writer.core.project import MultiWriterProject
from multi_writer.data_studio.calc_workbook import CalcWorkbook
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.data_studio.sql_studio import OfflineSqlEngine, SqlStudioPanel, attach_parquet_duckdb
from multi_writer.references.csl_engine import (
    BUILTIN_CSL_STYLES,
    OfflineCslEngine,
    generate_offline_bookmarklet_js,
    parse_bookmarklet_clipper_json,
)
from multi_writer.references.manager import ReferenceItem, ReferenceManager
from multi_writer.references.pdf_reader import LocalPdfDocument, ocr_pdf_page_if_scanned
from multi_writer.ui.assistant_pane import AntigravityDock, AssistantPane
from multi_writer.ui.theme import get_theme_tokens
from tests.qt_test_helpers import cleanup_widget, ensure_qapplication


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _build_minimal_pdf(pdf_path: str, page_text: str = "") -> str:
    """Writes a valid single-page PDF with either embedded text or a blank (scanned) stream."""
    if page_text:
        esc = page_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT\n/F1 12 Tf\n1 0 0 1 72 720 Tm ({esc}) Tj\nET\n".encode("latin-1")
    else:
        stream = b"q\nQ\n"

    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [4 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            b"4 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream\nendobj\n"
        ),
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    with open(pdf_path, "wb") as fh:
        fh.write(bytes(buf))
    return pdf_path


class TestWaveHAdvancedCalcFormulas(unittest.TestCase):
    """Tests all 10 Wave H Excel-compatible formulas + dynamic array spilling + criteria/wildcards."""

    def _make_sample_workbook(self) -> CalcWorkbook:
        wb = CalcWorkbook("WaveHCalc")
        s = wb.get_sheet("Sheet1")
        rows = [
            ("Bio-CNV", "North", 15, "pass"),
            ("Geo-Seq", "South", 5, "fail"),
            ("Bio-SV", "North", 25, "pass"),
            ("Chem-AI", "North", 8, "foo"),
            ("Bio-RNA", "South", 20, "pass"),
            ("Geo-Seq", "South", 12, "pass"),
        ]
        for r_idx, (name, region, score, tag) in enumerate(rows):
            s.set_cell(r_idx, 0, name)    # A1:A6
            s.set_cell(r_idx, 1, region)  # B1:B6
            s.set_cell(r_idx, 2, score)   # C1:C6
            s.set_cell(r_idx, 3, tag)     # D1:D6
        return wb

    def test_xlookup_index_match_iferror(self):
        wb = self._make_sample_workbook()
        s = wb.get_sheet("Sheet1")

        # XLOOKUP exact, default fallback, wildcard (match_mode=2), reverse search (search_mode=-1), approx (-1)
        s.set_cell_by_ref("F1", None, '=XLOOKUP("Bio-SV", A1:A6, C1:C6, "Missing")')
        s.set_cell_by_ref("F2", None, '=XLOOKUP("Nope", A1:A6, C1:C6, "NotFound")')
        s.set_cell_by_ref("F3", None, '=XLOOKUP("Nope", A1:A6, C1:C6)')
        s.set_cell_by_ref("F4", None, '=XLOOKUP("*RNA*", A1:A6, C1:C6, -1, 2)')
        s.set_cell_by_ref("F5", None, '=XLOOKUP("Geo-Seq", A1:A6, C1:C6, -1, 0, -1)')

        # INDEX & MATCH (exact, wildcard, approximate)
        s.set_cell_by_ref("F6", None, '=MATCH("Bio-RNA", A1:A6, 0)')
        s.set_cell_by_ref("F7", None, '=MATCH("*SV*", A1:A6, 0)')
        s.set_cell_by_ref("F8", None, '=INDEX(A1:D6, MATCH("Bio-SV", A1:A6, 0), 3)')
        s.set_cell_by_ref("F9", None, '=INDEX(A1:D6, 2, 1)')

        # IFERROR trapping #DIV/0!, #N/A, #NUM!, and passing valid values through
        s.set_cell_by_ref("F10", None, '=IFERROR(10/0, "DivZeroSafe")')
        s.set_cell_by_ref("F11", None, '=IFERROR(XLOOKUP("Ghost", A1:A6, C1:C6), 999)')
        s.set_cell_by_ref("F12", None, '=IFERROR(SQRT(-4), "BadSqrt")')
        s.set_cell_by_ref("F13", None, '=IFERROR(C1 + C3, 0)')

        wb.evaluate_all()

        self.assertEqual(s.get_cell_by_ref("F1").value, 25)
        self.assertEqual(s.get_cell_by_ref("F2").value, "NotFound")
        self.assertEqual(s.get_cell_by_ref("F3").value, "#N/A")
        self.assertEqual(s.get_cell_by_ref("F4").value, 20)
        self.assertEqual(s.get_cell_by_ref("F5").value, 12)  # last occurrence of Geo-Seq
        self.assertEqual(s.get_cell_by_ref("F6").value, 5)
        self.assertEqual(s.get_cell_by_ref("F7").value, 3)
        self.assertEqual(s.get_cell_by_ref("F8").value, 25)
        self.assertEqual(s.get_cell_by_ref("F9").value, "Geo-Seq")
        self.assertEqual(s.get_cell_by_ref("F10").value, "DivZeroSafe")
        self.assertEqual(s.get_cell_by_ref("F11").value, 999)
        self.assertEqual(s.get_cell_by_ref("F12").value, "BadSqrt")
        self.assertAlmostEqual(float(s.get_cell_by_ref("F13").value), 40.0, places=6)

    def test_sumifs_countifs_averageifs_with_criteria_and_wildcards(self):
        wb = self._make_sample_workbook()
        s = wb.get_sheet("Sheet1")

        # SUMIFS with wildcard "*bio*" and numeric ">10" -> rows 1 (15), 3 (25), 5 (20) => 60
        s.set_cell_by_ref("G1", None, '=SUMIFS(C1:C6, A1:A6, "*bio*", C1:C6, ">10")')
        # SUMIFS with North & "<>foo" -> rows 1 (15), 3 (25) => 40 (excludes Chem-AI row 4 with "foo")
        s.set_cell_by_ref("G2", None, '=SUMIFS(C1:C6, B1:B6, "North", D1:D6, "<>foo")')
        # COUNTIFS with "<=12" & "<>foo" -> rows 2 (5), 6 (12) => 2
        s.set_cell_by_ref("G3", None, '=COUNTIFS(C1:C6, "<=12", D1:D6, "<>foo")')
        # COUNTIFS with wildcard "*bio*" & South -> row 5 => 1
        s.set_cell_by_ref("G4", None, '=COUNTIFS(A1:A6, "*bio*", B1:B6, "South")')
        # AVERAGEIFS with North & ">10" -> (15 + 25) / 2 = 20.0
        s.set_cell_by_ref("G5", None, '=AVERAGEIFS(C1:C6, B1:B6, "North", C1:C6, ">10")')
        # AVERAGEIFS with 0 matches -> #DIV/0! (trappable by IFERROR!)
        s.set_cell_by_ref("G6", None, '=AVERAGEIFS(C1:C6, B1:B6, "West")')
        s.set_cell_by_ref("G7", None, '=IFERROR(AVERAGEIFS(C1:C6, B1:B6, "West"), 0)')

        wb.evaluate_all()

        self.assertAlmostEqual(float(s.get_cell_by_ref("G1").value), 60.0, places=6)
        self.assertAlmostEqual(float(s.get_cell_by_ref("G2").value), 40.0, places=6)
        self.assertEqual(s.get_cell_by_ref("G3").value, 2)
        self.assertEqual(s.get_cell_by_ref("G4").value, 1)
        self.assertAlmostEqual(float(s.get_cell_by_ref("G5").value), 20.0, places=6)
        self.assertEqual(s.get_cell_by_ref("G6").value, "#DIV/0!")
        self.assertEqual(s.get_cell_by_ref("G7").value, 0)

    def test_unique_sort_filter_and_dynamic_array_spilling(self):
        wb = self._make_sample_workbook()
        s = wb.get_sheet("Sheet1")

        # 1. UNIQUE spills vertically down column I (I1:I2 -> North, South)
        s.set_cell_by_ref("I1", None, "=UNIQUE(B1:B6)")
        # 2. UNIQUE with exactly_once=TRUE on A1:A6 drops duplicate "Geo-Seq" (returns 4 items)
        uniq_once = wb.evaluate_formula("=UNIQUE(A1:A6, FALSE, TRUE)", s)
        self.assertEqual(list(uniq_once), ["Bio-CNV", "Bio-SV", "Chem-AI", "Bio-RNA"])

        # 3. SORT descending by score (column 3) on A1:C6 -> spills into K1:M6
        s.set_cell_by_ref("K1", None, "=SORT(A1:C6, 3, -1)")

        # 4. FILTER with compound AND criteria (B1:B6="North")*(C1:C6>10) -> spills into O1:P2
        s.set_cell_by_ref("O1", None, '=FILTER(A1:C6, (B1:B6="North")*(C1:C6>10), "None")')
        # FILTER empty returns if_empty fallback
        s.set_cell_by_ref("O5", None, '=FILTER(A1:A6, C1:C6>999, "EmptySet")')

        # 5. Spill collision detection (#SPILL!) when a target cell is occupied
        s.set_cell_by_ref("S2", "BLOCKER")
        s.set_cell_by_ref("S1", None, "=UNIQUE(B1:B6)")

        wb.evaluate_all()

        # Verify UNIQUE vertical spill
        self.assertEqual(s.get_cell_by_ref("I1").value, "North")
        self.assertEqual(s.get_cell_by_ref("I2").value, "South")

        # Verify SORT descending multi-col spill (top row is Bio-SV with 25, last is Geo-Seq with 5)
        self.assertEqual(s.get_cell_by_ref("K1").value, "Bio-SV")
        self.assertEqual(s.get_cell_by_ref("M1").value, 25)
        self.assertEqual(s.get_cell_by_ref("K6").value, "Geo-Seq")
        self.assertEqual(s.get_cell_by_ref("M6").value, 5)

        # Verify FILTER compound criteria spill (rows: Bio-CNV/North/15, Bio-SV/North/25)
        self.assertEqual(s.get_cell_by_ref("O1").value, "Bio-CNV")
        self.assertEqual(s.get_cell_by_ref("Q1").value, 15)
        self.assertEqual(s.get_cell_by_ref("O2").value, "Bio-SV")
        self.assertEqual(s.get_cell_by_ref("Q2").value, 25)
        self.assertEqual(s.get_cell_by_ref("O5").value, "EmptySet")

        # Verify #SPILL! collision guard preserved blocker
        self.assertEqual(s.get_cell_by_ref("S1").value, "#SPILL!")
        self.assertEqual(s.get_cell_by_ref("S2").value, "BLOCKER")

        # Nested composition: INDEX(SORT(C1:C6, 1, -1), 1) == 25
        top_score = wb.evaluate_formula("=INDEX(SORT(C1:C6, 1, -1), 1)", s)
        self.assertEqual(top_score, 25)


class TestWaveHStreamingSqlPaginationAndDuckDB(unittest.TestCase):
    """Tests 2,500-row streaming SQLite pagination, read-only lock, DuckDB Parquet helper, and UI."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_paged_sqlite_over_2500_rows_readonly_lock_and_panel_controls(self):
        with tempfile.TemporaryDirectory(prefix="mw_wH_sql_") as td:
            db_path = os.path.join(td, "variants_2500.sqlite")
            conn = sqlite3.connect(db_path)
            try:
                conn.execute("CREATE TABLE variants (vid INTEGER PRIMARY KEY, chrom TEXT, score REAL)")
                conn.executemany(
                    "INSERT INTO variants VALUES (?, ?, ?)",
                    [(i, f"chr{(i % 22) + 1}", round(0.5 + (i % 50) * 0.01, 3)) for i in range(1, 2501)],
                )
                conn.commit()
            finally:
                conn.close()

            sha_before = _sha256_file(db_path)

            with OfflineSqlEngine(read_only=True) as eng:
                alias = eng.attach_sqlite_db(db_path, read_only=True)
                sql = f"SELECT vid, chrom, score FROM {alias}.variants ORDER BY vid"

                # Page 1..4 -> 500 rows each, has_more=True
                p1 = eng.execute_query_paged(sql, page=1, page_size=500, timeout_sec=10.0)
                self.assertTrue(p1["ok"], p1.get("error"))
                self.assertEqual(p1["row_count"], 500)
                self.assertTrue(p1["has_more"])
                self.assertFalse(p1["has_prev"])
                self.assertEqual(p1["rows"][0][0], 1)
                self.assertEqual(p1["rows"][-1][0], 500)

                p3 = eng.execute_query_paged(sql, page=3, page_size=500)
                self.assertTrue(p3["ok"])
                self.assertEqual(p3["row_count"], 500)
                self.assertTrue(p3["has_more"])
                self.assertTrue(p3["has_prev"])
                self.assertEqual(p3["rows"][0][0], 1001)
                self.assertEqual(p3["rows"][-1][0], 1500)

                # Page 5 -> final 500 rows, has_more=False!
                p5 = eng.execute_query_paged(sql, page=5, page_size=500)
                self.assertTrue(p5["ok"])
                self.assertEqual(p5["row_count"], 500)
                self.assertFalse(p5["has_more"])
                self.assertEqual(p5["rows"][0][0], 2001)
                self.assertEqual(p5["rows"][-1][0], 2500)

                # Page 6 -> empty, has_more=False
                p6 = eng.execute_query_paged(sql, page=6, page_size=500)
                self.assertTrue(p6["ok"])
                self.assertEqual(p6["row_count"], 0)
                self.assertFalse(p6["has_more"])

                # Mutation attempt via paged API MUST be blocked by strict read-only lock
                mut = eng.execute_query_paged(f"DELETE FROM {alias}.variants WHERE vid = 1")
                self.assertFalse(mut["ok"])

            self.assertEqual(_sha256_file(db_path), sha_before, "Read-only SQLite SHA-256 changed!")

            # SqlStudioPanel Prev / Next / Page Size UI controls across 3 themes
            panel = SqlStudioPanel()
            try:
                alias_ui = panel.attach_sqlite_db(db_path, read_only=True)
                res_p1 = panel.run_query_paged(
                    f"SELECT vid, chrom FROM {alias_ui}.variants ORDER BY vid",
                    page=1,
                    page_size=500,
                )
                self.assertTrue(res_p1["ok"])
                self.assertEqual(panel.results_table.rowCount(), 500)
                self.assertFalse(panel.btn_prev_page.isEnabled())
                self.assertTrue(panel.btn_next_page.isEnabled())

                res_p2 = panel.next_page()
                self.assertIsNotNone(res_p2)
                self.assertEqual(res_p2["page"], 2)
                self.assertEqual(res_p2["rows"][0][0], 501)
                self.assertTrue(panel.btn_prev_page.isEnabled())

                res_back = panel.prev_page()
                self.assertIsNotNone(res_back)
                self.assertEqual(res_back["page"], 1)

                panel.set_page_size("1000")
                self.assertEqual(panel.results_table.rowCount(), 1000)

                for mode in ("light", "dark", "sepia"):
                    panel.apply_theme(mode)
                    t = get_theme_tokens(dark=(mode == "dark"), mode=mode)
                    self.assertIn(t["bg"], panel.styleSheet())
            finally:
                cleanup_widget(panel)

    def test_attach_parquet_duckdb_graceful_when_absent(self):
        with tempfile.TemporaryDirectory(prefix="mw_wH_pq_") as td:
            pq_path = os.path.join(td, "sample.parquet")
            with open(pq_path, "wb") as fh:
                fh.write(b"PAR1fake_parquet")

            real_import = builtins.__import__

            def _no_duckdb(name, *args, **kwargs):
                if name == "duckdb":
                    raise ImportError("duckdb intentionally absent")
                return real_import(name, *args, **kwargs)

            with mock.patch("builtins.__import__", side_effect=_no_duckdb):
                res = attach_parquet_duckdb(pq_path)
            self.assertFalse(res["ok"])
            self.assertFalse(res["available"])
            self.assertIn("duckdb", res["message"].lower())

            missing_res = attach_parquet_duckdb(os.path.join(td, "missing.parquet"))
            self.assertFalse(missing_res["ok"])
            self.assertIn("not found", missing_res["error"].lower())


class TestWaveHOfflineCslClipperAndOcr(unittest.TestCase):
    """Tests Offline CSL 1.0.2 XML across 6 built-in styles + custom .csl, clipper, and OCR hook."""

    def _sample_refs(self) -> List[ReferenceItem]:
        return [
            ReferenceItem(
                citekey="wolberg2026",
                entry_type="article",
                title="Multi-Caller Exome CNV Ensemble Prioritization",
                authors=["Wolberg, Yonatan", "Lombard, Zane", "Hazelhurst, Scott"],
                year="2026",
                journal="Bioinformatics",
                volume="42",
                number="5",
                pages="101-118",
                doi="https://doi.org/10.1093/bioinformatics/btz001",
            ),
            ReferenceItem(
                citekey="smith2024",
                entry_type="article",
                title="Rare Variant Allele Frequency Calibration",
                authors=["Smith, Alice", "Patel, Raj"],
                year="2024",
                journal="Genome Medicine",
                volume="16",
                number="2",
                pages="44-59",
                doi="10.1186/s13073-024-0001",
            ),
        ]

    def test_all_six_builtin_csl_102_styles_and_custom_csl_file(self):
        refs = self._sample_refs()
        self.assertEqual(
            set(OfflineCslEngine.list_builtin_styles()),
            {"apa", "nature", "vancouver", "ieee", "chicago", "harvard"},
        )

        # 1. APA 7th: 3+ authors in citation -> et al.; bibliography uses "&" & https://doi.org/
        apa = OfflineCslEngine("apa")
        self.assertEqual(apa.get_style_info()["citation_format"], "author-date")
        self.assertEqual(apa.format_citation(refs[0]), "(Wolberg et al., 2026)")
        self.assertEqual(apa.format_citation(refs[1]), "(Smith & Patel, 2024)")
        apa_bib = apa.format_bibliography_entry(refs[0], output_format="markdown")
        self.assertIn("Wolberg, Y.", apa_bib)
        self.assertIn("& Hazelhurst, S.", apa_bib)
        self.assertIn("*Bioinformatics*", apa_bib)
        self.assertIn("https://doi.org/10.1093/bioinformatics/btz001", apa_bib)

        # 2. Nature: numeric superscript + italic journal + bold volume + (year)
        nat = OfflineCslEngine("nature")
        self.assertEqual(nat.get_style_info()["citation_format"], "numeric")
        self.assertEqual(nat.format_citation(refs[0], output_format="html"), "<sup>1</sup>")
        nat_bib = nat.format_bibliography_entry(refs[0], index=1, output_format="markdown")
        self.assertIn("*Bioinformatics*", nat_bib)
        self.assertIn("**42**", nat_bib)
        self.assertIn("(2026)", nat_bib)

        # 3. Vancouver: numeric (1) + ICMJE Year;Vol(Issue):Pages
        van = OfflineCslEngine("vancouver")
        self.assertEqual(van.format_citation(refs[0]), "(1)")
        van_bib = van.format_bibliography_entry(refs[0], index=1)
        self.assertIn("Wolberg Y", van_bib)
        self.assertIn("2026;42(5):101-118", van_bib)

        # 4. IEEE: numeric [1] + initials-first + quoted title + vol./no./pp.
        ieee = OfflineCslEngine("ieee")
        self.assertEqual(ieee.format_citation(refs[0]), "[1]")
        ieee_bib = ieee.format_bibliography_entry(refs[0], index=1)
        self.assertIn("[1]", ieee_bib)
        self.assertIn("Y. Wolberg", ieee_bib)
        self.assertIn('"Multi-Caller Exome CNV Ensemble Prioritization"', ieee_bib)
        self.assertIn("vol. 42", ieee_bib)
        self.assertIn("no. 5", ieee_bib)
        self.assertIn("pp. 101-118", ieee_bib)

        # 5. Chicago Author-Date: (Smith and Patel 2024) + full given names
        chi = OfflineCslEngine("chicago")
        self.assertEqual(chi.format_citation(refs[1]), "(Smith and Patel 2024)")
        chi_bib = chi.format_bibliography_entry(refs[1])
        self.assertIn("Smith, Alice, and Raj Patel", chi_bib)
        self.assertIn("2024", chi_bib)

        # 6. Harvard: (Smith and Patel, 2024) + single-quoted title + pp.
        har = OfflineCslEngine("harvard")
        self.assertEqual(har.format_citation(refs[1]), "(Smith and Patel, 2024)")
        har_bib = har.format_bibliography_entry(refs[1])
        self.assertIn("'Rare Variant Allele Frequency Calibration'", har_bib)
        self.assertIn("pp. 44-59", har_bib)

        # 7. Custom .csl 1.0.2 XML file loaded strictly offline + XXE guard
        custom_csl = """<?xml version="1.0" encoding="utf-8"?>
        <style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">
          <info>
            <title>Custom Genetics Journal</title>
            <id>local://custom-genetics</id>
            <category citation-format="author-date"/>
          </info>
          <citation et-al-min="3" et-al-use-first="1">
            <layout prefix="[" suffix="]" delimiter="; ">
              <group delimiter=" | ">
                <names variable="author"><name form="short" and="text"/></names>
                <date variable="issued"><date-part name="year"/></date>
              </group>
            </layout>
          </citation>
          <bibliography>
            <layout suffix=".">
              <group delimiter=" :: ">
                <text variable="title" font-style="italic"/>
                <text variable="container-title"/>
                <choose>
                  <if variable="DOI"><text variable="DOI" prefix="DOI="/></if>
                  <else><text value="NO-DOI"/></else>
                </choose>
              </group>
            </layout>
          </bibliography>
        </style>
        """
        with tempfile.TemporaryDirectory(prefix="mw_wH_csl_") as td:
            csl_file = os.path.join(td, "custom_genetics.csl")
            with open(csl_file, "w", encoding="utf-8") as fh:
                fh.write(custom_csl)
            eng = OfflineCslEngine(csl_path=csl_file)
            self.assertEqual(eng.get_style_info()["title"], "Custom Genetics Journal")
            self.assertEqual(eng.format_citation(refs[0]), "[Wolberg et al. | 2026]")
            self.assertEqual(eng.format_citation(refs[1]), "[Smith and Patel | 2024]")
            bib_md = eng.format_bibliography_entry(refs[0], output_format="markdown")
            self.assertIn("*Multi-Caller Exome CNV Ensemble Prioritization*", bib_md)
            self.assertIn("DOI=10.1093/bioinformatics/btz001", bib_md)

        # XXE / DOCTYPE injection MUST be rejected
        with self.assertRaises(ValueError):
            OfflineCslEngine(csl_xml='<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><style/>')

    def test_bookmarklet_clipper_and_graceful_pdf_ocr_hook(self):
        # Bookmarklet JS is strictly offline (no remote fetch/XHR URLs)
        bm_js = generate_offline_bookmarklet_js()
        self.assertTrue(bm_js.startswith("javascript:"))
        self.assertIn("citation_doi", bm_js)
        self.assertNotIn("http://", bm_js)
        self.assertNotIn("https://", bm_js)

        clip_json = json.dumps({
            "title": "Exome CNV Clinical Diagnostic Yield",
            "authors": ["Wolberg, Yonatan", "Lombard, Zane"],
            "year": "2026-05-12",
            "doi": "https://doi.org/10.1093/bioinf/clip01",
            "url": "https://academic.example.org/article/clip01",
            "journal": "Bioinformatics",
            "quote": "Diagnostic yield reached 95% with zero false positives.",
            "tags": ["CNV", "Clinical"],
        })
        item_dict = parse_bookmarklet_clipper_json(clip_json)
        self.assertIsInstance(item_dict, dict)
        self.assertEqual(item_dict["year"], "2026")
        self.assertEqual(item_dict["doi"], "10.1093/bioinf/clip01")
        self.assertEqual(item_dict["journal"], "Bioinformatics")
        self.assertEqual(len(item_dict["highlights"]), 1)
        self.assertIn("Diagnostic yield reached 95%", item_dict["highlights"][0]["quote"])
        # Cleanly instantiates ReferenceItem
        ref_obj = ReferenceItem(**item_dict)
        self.assertEqual(ref_obj.title, "Exome CNV Clinical Diagnostic Yield")

        # Batch array import
        batch = parse_bookmarklet_clipper_json([{"title": "Clip A", "year": "2025"}, {"title": "Clip B", "year": "2026"}])
        self.assertIsInstance(batch, list)
        self.assertEqual(len(batch), 2)

        # Optional local OCR hook on native-text PDF vs scanned PDF
        with tempfile.TemporaryDirectory(prefix="mw_wH_ocr_") as td:
            text_pdf = _build_minimal_pdf(os.path.join(td, "native.pdf"), "Selectable text on page 1.")
            scanned_pdf = _build_minimal_pdf(os.path.join(td, "scanned.pdf"), "")

            # 1. Native text page skips OCR cleanly
            res_native = ocr_pdf_page_if_scanned(text_pdf, 0)
            self.assertTrue(res_native["ok"])
            self.assertFalse(res_native["ocr_used"])
            self.assertIn("Selectable text", res_native["text"])

            # 2. Scanned page without tesseract degrades gracefully with guidance
            with mock.patch("multi_writer.references.pdf_reader.shutil.which", return_value=None):
                res_no_tess = ocr_pdf_page_if_scanned(scanned_pdf, 0)
            self.assertFalse(res_no_tess["ok"])
            self.assertFalse(res_no_tess["tesseract_available"])
            self.assertIn("tesseract", res_no_tess["message"].lower())

            # 3. Scanned page WITH mocked tesseract + rendered PNG returns OCR text
            fake_png = os.path.join(td, "page1.png")
            with open(fake_png, "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n")
            fake_proc = mock.MagicMock(returncode=0, stdout="Recovered OCR clinical abstract text.", stderr="")
            with mock.patch("multi_writer.references.pdf_reader.shutil.which", return_value="/usr/bin/tesseract"), \
                 mock.patch.object(LocalPdfDocument, "render_page_image", return_value=fake_png), \
                 mock.patch("multi_writer.references.pdf_reader.subprocess.run", return_value=fake_proc):
                res_ocr = ocr_pdf_page_if_scanned(scanned_pdf, 0)
            self.assertTrue(res_ocr["ok"])
            self.assertTrue(res_ocr["ocr_used"])
            self.assertEqual(res_ocr["engine"], "tesseract")
            self.assertIn("Recovered OCR clinical abstract text", res_ocr["text"])


class TestWaveHRamCappedAI15SkillsMapReduceAndUpgrades(unittest.TestCase):
    """Tests RAM-capped tiers, 15 skills, Map-Reduce over 8 chapters, BM25, Number Guard, Patch & UI."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ensure_qapplication()

    def test_ram_capped_tiers_block_32gb_on_16gb_laptop_and_preserve_default_model(self):
        self.assertEqual(DEFAULT_OFFLINE_MODEL, "smollm2:1.7b")
        self.assertEqual([m["name"] for m in SAFE_OFFLINE_MODELS], ["smollm2:1.7b", "smollm2:360m", "granite3.1-dense:2b"])
        self.assertEqual(set(OFFLINE_MODEL_TIERS.keys()), {"eco", "balanced_16gb", "deep_16gb", "workstation_32gb"})
        self.assertEqual(OFFLINE_MODEL_TIERS["eco"]["model"], "smollm2:1.7b")
        self.assertEqual(OFFLINE_MODEL_TIERS["balanced_16gb"]["model"], "phi4-mini")
        self.assertEqual(OFFLINE_MODEL_TIERS["deep_16gb"]["model"], "mistral:7b-instruct")
        self.assertEqual(OFFLINE_MODEL_TIERS["workstation_32gb"]["model"], "mistral-nemo:12b")

        # Live host RAM probe returns a positive float
        self.assertGreater(detect_system_memory_gb(), 0.0)

        # On 16 GB laptop: eco, balanced_16gb, deep_16gb ALLOWED; workstation_32gb HARD-BLOCKED!
        for ok_tier in ("eco", "balanced_16gb", "deep_16gb"):
            chk = check_ram_budget_for_tier(ok_tier, total_ram_gb=16.0, ram_ceiling_ratio=0.40)
            self.assertTrue(chk["allowed"], f"{ok_tier} should be allowed on 16 GB: {chk}")
            self.assertGreaterEqual(chk["headroom_gb"], 10.0)

        chk_ws_16 = check_ram_budget_for_tier("workstation_32gb", total_ram_gb=16.0, ram_ceiling_ratio=0.40)
        self.assertFalse(chk_ws_16["allowed"])
        self.assertIn("24 GB", chk_ws_16["reason"])
        with self.assertRaises(ValueError):
            LocalAIConfig.from_tier("workstation_32gb", total_ram_gb=16.0)

        # On 20 GB host: still < 24 GB -> workstation_32gb still hard-blocked
        self.assertFalse(check_ram_budget_for_tier("workstation_32gb", total_ram_gb=20.0)["allowed"])

        # On 32 GB workstation: workstation_32gb ALLOWED with num_ctx=16384
        chk_ws_32 = check_ram_budget_for_tier("workstation_32gb", total_ram_gb=32.0, ram_ceiling_ratio=0.40)
        self.assertTrue(chk_ws_32["allowed"])
        cfg_ws = LocalAIConfig.from_tier("workstation_32gb", total_ram_gb=32.0)
        self.assertEqual(cfg_ws.model, "mistral-nemo:12b")
        self.assertEqual(cfg_ws.effective_num_ctx(), 16384)

        # Recommendations scale cleanly with host RAM
        self.assertEqual(recommend_safe_model_tier(total_ram_gb=8.0)["recommended_tier_id"], "eco")
        self.assertEqual(recommend_safe_model_tier(total_ram_gb=12.0)["recommended_tier_id"], "balanced_16gb")
        self.assertEqual(recommend_safe_model_tier(total_ram_gb=16.0)["recommended_tier_id"], "deep_16gb")
        self.assertEqual(recommend_safe_model_tier(total_ram_gb=32.0)["recommended_tier_id"], "workstation_32gb")

    def test_mapreduce_over_8_chapters_full_coverage_and_cancel_support(self):
        chapters = [
            {
                "id": f"ch_{i}",
                "title": f"Chapter {i}: Genomics Study Phase {i}",
                "text": (
                    f"# Chapter {i}: Genomics Study Phase {i}\n\n"
                    f"Cohort analysis in chapter {i} evaluated {100 + i * 15} exomes with "
                    f"recall {88 + i}% using ensemble CNV filtering [@ref{i}].\n\n"
                    "Cross-chapter calibration stability remained consistent across panels."
                ),
            }
            for i in range(1, 9)
        ]

        progress_events: List[Dict[str, Any]] = []
        eng = OfflineAIEngine(LocalAIConfig(backend="heuristic_only"))
        res = analyze_full_manuscript_mapreduce(
            chapters,
            "Audit ensemble recall and calibration continuity across all 8 chapters.",
            progress_cb=progress_events.append,
            engine=eng,
        )
        self.assertTrue(res["success"])
        self.assertFalse(res["cancelled"])
        self.assertEqual(res["total_chapters"], 8)
        self.assertEqual(res["chapters_processed"], 8)
        self.assertEqual(res["coverage_pct"], 100.0)
        self.assertEqual(len(res["chapter_digests"]), 8)
        for i in range(1, 9):
            self.assertIn(f"Chapter {i}: Genomics Study Phase {i}", res["report"])
        self.assertTrue(any(ev["phase"] == "map" for ev in progress_events))
        self.assertTrue(any(ev["phase"] == "reduce" for ev in progress_events))
        self.assertGreaterEqual(res["elapsed_seconds"], 0.0)

        # Cancel mid-run after chapter 3
        cancel_ev = threading.Event()

        def _cancel_at_3(ev: Dict[str, Any]) -> None:
            if ev["phase"] == "map" and ev["completed"] >= 3:
                cancel_ev.set()

        res_cancel = analyze_full_manuscript_mapreduce(
            chapters,
            "Audit all chapters.",
            progress_cb=_cancel_at_3,
            cancel_event=cancel_ev,
            engine=eng,
        )
        self.assertFalse(res_cancel["success"])
        self.assertTrue(res_cancel["cancelled"])
        self.assertEqual(res_cancel["chapters_processed"], 3)
        self.assertLess(res_cancel["chapters_processed"], 8)

    def test_all_15_builtin_skills_present_compact_and_run_offline(self):
        expected_15 = [
            "academic_rigor_style",
            "latex_biblatex_auditor",
            "cross_chapter_continuity",
            "data_figures_citations",
            "conciseness_bloat_trimmer",
            "creative_scene_craft",
            "executive_summarizer",
            "cross_editor_format_troubleshooter",
            "results_table_narrator",
            "peer_reviewer_viva_interrogator",
            "slides_abstract_distiller",
            "sql_calc_notebook_copilot",
            "fiction_continuity_pacing",
            "citation_highlight_entailment",
            "reviewer_rebuttal_drafter",
        ]
        actual_ids = [s.skill_id for s in BUILTIN_SKILLS]
        self.assertEqual(len(BUILTIN_SKILLS), 65)
        for legacy_id in expected_15:
            self.assertIn(legacy_id, actual_ids)
        self.assertEqual(len(list_skills()), 65)

        for skill in BUILTIN_SKILLS:
            self.assertLess(
                estimate_token_count(skill.system_prompt),
                220,
                f"Skill {skill.skill_id} exceeds compact 220-token prompt budget",
            )
            self.assertTrue(callable(skill.precheck_fn))

        with tempfile.TemporaryDirectory(prefix="mw_wH_skills15_") as td:
            proj = MultiWriterProject(td)
            proj.initialize_new("Wave H 15-Skill Thesis", template="empty")
            ms = proj.add_item("Manuscript", "folder")
            ch1 = proj.add_item("Chapter 1: Results", "text", parent_id=ms.id)
            proj.save_text(
                ch1.id,
                "# Chapter 1: Results\n\n"
                "Our ensemble method proves superior sensitivity of 95% on 505 samples [@wolberg2026].\n"
                "<!-- section:landscape -->\n"
                "{>>Reviewer 1: Clarify confidence interval bounds.<<}\n"
                "TODO: Add 95% CI table.\n",
            )
            proj.save(force=True)
            ref_mgr = ReferenceManager(proj.references_file)
            ref_mgr.add(ReferenceItem(
                citekey="wolberg2026",
                title="Exome CNV Ensemble Sensitivity",
                authors=["Wolberg, Y."],
                year="2026",
                highlights=[{"id": "h1", "page": 2, "quote": "Ensemble sensitivity reached 95% on 505 samples."}],
            ))
            ref_mgr.save()
            ds = TabularDataset("cohort", ["Caller", "Recall"], [["Ensemble", 0.95], ["CANOES", 0.84]])
            ds_state = {"dataset": ds.to_dict(), "last_math_report": "Recall mean=0.895"}

            eng = OfflineAIEngine(LocalAIConfig(backend="heuristic_only"))
            for sid in expected_15:
                out = eng.run_skill(
                    sid,
                    proj,
                    active_doc_id=ch1.id,
                    ref_manager=ref_mgr,
                    data_studio_state=ds_state,
                )
                self.assertTrue(out.success, f"Skill {sid} failed offline execution")
                self.assertEqual(out.data["skill_id"], sid)
                self.assertIn("Deterministic Pre-Check", out.data["feedback"])
            proj.release_lock()

    def test_four_engine_upgrades_bm25_number_guard_tracked_patch_and_diagnostics(self):
        # 1. Pure-Python BM25 + Heading-Boosted Local RAG
        docs = [
            {
                "title": "Chapter 1: Background",
                "text": "General introduction mentioning calibration briefly in passing once.\n\nLots of unrelated filler prose about history and software design.",
            },
            {
                "title": "Chapter 4: Saerens Prior Calibration",
                "text": "# Saerens EM Prior Calibration\n\nDetailed derivation of Saerens EM prior shift calibration on African exome cohorts.",
            },
            {
                "title": "Chapter 7: Appendix",
                "text": "Supplementary tables for sequencing coverage.",
            },
        ]
        ranked = ProjectContextBuilder.rank_passages_bm25(docs, "Saerens EM calibration", top_k=3)
        self.assertGreaterEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["title"], "Chapter 4: Saerens Prior Calibration")
        self.assertTrue(ranked[0]["heading_matched"])

        # 2. Automatic Number-Hallucination Guard
        source = "The DDD-Africa benchmark evaluated 505 samples with 0.942 sensitivity (94.2%) and 12 callers."
        good_ai = "Across all 505 samples, sensitivity reached 94.2% using 12 callers."
        bad_ai = "Across 505 samples, specificity jumped to 99.8% and accuracy hit 87.3% over 612 patients."

        chk_good = audit_ai_response_numbers(good_ai, source)
        self.assertTrue(chk_good["passed"])
        self.assertFalse(chk_good["has_hallucinated_numbers"])
        self.assertEqual(chk_good["ungrounded_numbers"], [])

        chk_bad = audit_ai_response_numbers(bad_ai, source)
        self.assertFalse(chk_bad["passed"])
        self.assertTrue(chk_bad["has_hallucinated_numbers"])
        self.assertIn("99.8%", chk_bad["ungrounded_numbers"])
        self.assertIn("87.3%", chk_bad["ungrounded_numbers"])
        self.assertIn("612", chk_bad["ungrounded_numbers"])
        self.assertIn("Number-Hallucination Guard", chk_bad["warning_message"])

        # 3. Safe Tracked-Change CriticMarkup Diff Helper
        patch = build_tracked_change_patch(
            "The model was analyzed quickly by the team.",
            "The team analysed the model carefully.",
        )
        self.assertIn("{--", patch)
        self.assertIn("{++", patch)
        self.assertIn("--}", patch)
        self.assertIn("++}", patch)
        self.assertEqual(build_tracked_change_patch("Unchanged.", "Unchanged."), "Unchanged.")

        # 4. Cross-Editor Diagnostic Collector
        with tempfile.TemporaryDirectory(prefix="mw_wH_diag_") as td:
            proj = MultiWriterProject(td)
            proj.initialize_new("Diag Thesis", template="empty")
            diag = collect_troubleshooting_context(
                latex_log="! Undefined control sequence.\nl.42 \\badmacro{x}\nOverfull \\hbox (14.2pt too wide)",
                docx_audit={"passed": False, "findings": ["Missing w:tblGrid on Table 2"]},
                pdf_parity={"word_ratio": 0.91, "warnings": ["Page count delta +1"]},
                mermaid_errors=["Syntax error near node A -->"],
                sql_errors=["no such column: f1_score"],
                calc_errors=["#SPILL! at S1"],
                notebook_errors=["NameError: name 'df' is not defined"],
                project=proj,
            )
            proj.release_lock()
        self.assertGreaterEqual(diag["issue_count"], 7)
        for cat in (
            "LaTeX Log Diagnostics",
            "DOCX / OpenXML Audit",
            "PDF & Dual-Engine Parity",
            "Mermaid Diagram Errors",
            "SQL Studio Errors",
            "Calc Formula Errors",
            "Notebook Execution Errors",
            "Project Health Check",
        ):
            self.assertIn(cat, diag["categories"])
            self.assertIn(cat, diag["prompt"])

    def test_assistant_pane_qt_ui_tiers_mapreduce_troubleshoot_tracked_change_and_three_themes(self):
        self.assertIs(AssistantPane, AntigravityDock)
        with mock.patch.object(ManagedOllamaRuntime, "is_daemon_running", return_value=False), \
             mock.patch.object(ManagedOllamaRuntime, "find_ollama_binary", return_value=None):
            pane = AssistantPane()

        try:
            # 1. Hardware-aware tier selector locks workstation_32gb on 16 GB laptop
            pane.refresh_ram_tiers(total_ram_gb=16.0)
            self.assertTrue(pane.is_tier_locked("workstation_32gb"))
            self.assertFalse(pane.select_model_tier("workstation_32gb"))
            self.assertEqual(pane.selected_tier_id(), "eco")
            self.assertTrue(pane.select_model_tier("balanced_16gb"))
            self.assertEqual(pane.build_config().model, "phi4-mini")
            self.assertEqual(pane.build_config().effective_num_ctx(), 8192)
            self.assertTrue(pane.select_model_tier("eco"))
            self.assertEqual(pane.build_config().model, "smollm2:1.7b")

            # 2. Map-Reduce button/method & Troubleshoot Active Diagnostics
            docs = [
                {"title": f"Ch {i}", "text": f"Chapter {i} reports {10 * i}% recall across {50 * i} cases."}
                for i in range(1, 5)
            ]
            mr = pane.run_whole_manuscript_mapreduce(objective="Summarize recall.", documents=docs)
            self.assertTrue(mr["success"])
            self.assertEqual(mr["chapters_processed"], 4)
            self.assertIn("Ch 4", pane.chat_display.toPlainText())

            pane.set_diagnostics_provider(lambda: {
                "latex_log": "! Missing $ inserted.\nl.12 x_1",
                "sql_errors": ["syntax error near SELECT"],
            })
            tr = pane.run_troubleshoot_diagnostics()
            self.assertGreaterEqual(tr["diagnostics"]["issue_count"], 2)

            # 3. Apply as Tracked Change emits CriticMarkup patch via apply_tracked_change_requested
            patches: List[str] = []
            pane.apply_tracked_change_requested.connect(patches.append)
            emitted = pane.apply_as_tracked_change("Old draft sentence.", "Improved draft sentence.")
            self.assertEqual(len(patches), 1)
            self.assertIn("{--Old--}{++Improved++}", emitted)

            # 4. Number-Hallucination Warning banner activates on invented percentage
            audit = pane.audit_response_numbers("Yield reached 88.8%.", "Yield reached 92.0%.")
            self.assertTrue(audit["has_hallucinated_numbers"])
            self.assertIn("88.8%", pane.lbl_hallucination_warning.text())
            self.assertFalse(pane.lbl_hallucination_warning.isHidden())

            clean_audit = pane.audit_response_numbers("Yield reached 92.0%.", "Yield reached 92.0%.")
            self.assertTrue(clean_audit["passed"])
            self.assertTrue(pane.lbl_hallucination_warning.isHidden())

            # 5. Visual Custom Skill button label & Light/Dark/Book Sepia themes
            self.assertIn("New Custom Skill", pane.btn_add_custom_skill.text())
            for mode in ("light", "dark", "sepia"):
                pane.apply_theme(mode)
                t = get_theme_tokens(dark=(mode == "dark"), mode=mode)
                self.assertIn(t["editor_bg"], pane.chat_display.styleSheet())
                self.assertIn(t["bg"], pane.styleSheet())
        finally:
            cleanup_widget(pane)


class TestWaveHStaticAstHygieneAndPolicy(unittest.TestCase):
    """Enforces 0 silent except:pass, 0 eval/exec, 0 direct PyQt6, and 0 disallowed model tokens."""

    OWNED_FILES = (
        "multi_writer/data_studio/calc_workbook.py",
        "multi_writer/data_studio/sql_studio.py",
        "multi_writer/references/csl_engine.py",
        "multi_writer/references/pdf_reader.py",
        "multi_writer/ai/offline_ai.py",
        "multi_writer/ai/skills.py",
        "multi_writer/ui/assistant_pane.py",
        "tests/test_waveH_calc_csl_ai.py",
    )

    def test_zero_silent_except_pass_and_zero_eval_exec_or_direct_pyqt6(self):
        for rel in self.OWNED_FILES:
            src = (REPO_ROOT / rel).read_text("utf-8")
            tree = ast.parse(src, filename=rel)
            silent_hits = [
                n.lineno
                for n in ast.walk(tree)
                if isinstance(n, ast.ExceptHandler)
                and len(n.body) == 1
                and isinstance(n.body[0], ast.Pass)
            ]
            self.assertEqual(silent_hits, [], f"Silent except: pass in {rel} at lines {silent_hits}")

            if rel.startswith("multi_writer/"):
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                        self.assertNotIn(
                            node.func.id,
                            ("eval", "exec"),
                            f"Forbidden {node.func.id}() in {rel}:{node.lineno}",
                        )
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            self.assertFalse(
                                alias.name == "PyQt6" or alias.name.startswith("PyQt6."),
                                f"Direct PyQt6 import in {rel}:{node.lineno}",
                            )
                    if isinstance(node, ast.ImportFrom):
                        mod = node.module or ""
                        self.assertFalse(
                            mod == "PyQt6" or mod.startswith("PyQt6."),
                            f"Direct PyQt6 import in {rel}:{node.lineno}",
                        )

    def test_zero_disallowed_model_tokens_in_ai_and_ui_modules(self):
        forbidden = (
            "".join(["q", "w", "e", "n"]),
            "".join(["d", "e", "e", "p", "s", "e", "e", "k"]),
            "".join(["b", "a", "i", "c", "h", "u", "a", "n"]),
            "".join(["c", "h", "a", "t", "g", "l", "m"]),
            "".join(["y", "i", ":"]),
        )
        for rel in (
            "multi_writer/ai/offline_ai.py",
            "multi_writer/ai/skills.py",
            "multi_writer/ui/assistant_pane.py",
        ):
            low = (REPO_ROOT / rel).read_text("utf-8").lower()
            for tok in forbidden:
                self.assertNotIn(tok, low, f"Disallowed AI model token found in {rel}")


if __name__ == "__main__":
    unittest.main()
