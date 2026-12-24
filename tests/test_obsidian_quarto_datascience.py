"""
Comprehensive Unit Test Suite for:
1. Obsidian / Logseq Knowledge Graph & Persistent Visual Canvas
2. Quarto / R Markdown Opt-In Code Chunks, Beamer/Reveal.js Slides & Typst Exporter
3. JabRef / Zotero Pro (Citation Audit, PDF Annotation Extractor, Air-Gap DOI/PMID Lookup, UI Tab)
4. R / Python / ggplot2 / Tableau Data Science Pro (Biostatistics, Data Wrangling,
   Publication Vector SVG / 600-DPI PNG Charts, and DataStudioWidget Workbook/Dashboard/KNIME/Runner Tabs)
"""

import io
import json
import math
import os
import shutil
import sqlite3
import struct
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.core.project import MultiWriterProject
from multi_writer.core.entity_bible import EntityBible
from multi_writer.core.knowledge_graph import (
    CanvasEdge,
    CanvasNode,
    KnowledgeGraphEngine,
    parse_wikilinks,
)
from multi_writer.export.quarto_slides import (
    SlideDeckExporter,
    TypstExporter,
    execute_code_chunks,
)
from multi_writer.references.manager import (
    ReferenceItem,
    ReferenceManager,
    audit_project_citations,
    extract_pdf_annotations,
    fetch_identifier_metadata,
)
from multi_writer.references.ui_tab import ReferenceLibraryTab
from multi_writer.data_studio.dataset import TabularDataLoader, TabularDataset
from multi_writer.data_studio.plotter import PlotConfig, TableauPlotterEngine
from multi_writer.data_studio.stat_engine import (
    adjust_pvalues,
    bootstrap_ci,
    clopper_pearson_ci,
    compute_vif,
    fisher_exact_2x2,
    kaplan_meier,
    kruskal_wallis,
    levene_test,
    log_rank_test,
    logistic_regression_irls,
    mann_whitney_u,
    poisson_regression_irls,
    roc_pr_calibration_metrics,
    shapiro_wilk_approx,
    wilcoxon_signed_rank,
)
from multi_writer.data_studio.data_viewer_widget import DataStudioWidget
from tests.qt_test_helpers import ensure_qapplication, sweep_orphan_qt_widgets


def setUpModule():
    ensure_qapplication()


def tearDownModule():
    sweep_orphan_qt_widgets()


# ==============================================================================
# 1. Obsidian / Logseq Knowledge Graph & Persistent Visual Canvas
# ==============================================================================

class TestObsidianKnowledgeGraphAndCanvas(unittest.TestCase):

    def test_parse_wikilinks_extracts_targets_aliases_and_ignores_code_blocks(self):
        md = (
            "In [[Chapter 1]], see [[Alex Vance|the hero]] and [[Archive Tower#Vault|Vault]].\n"
            "Inline code `[[InlineIgnored]]` must not match.\n"
            "```python\n"
            "# [[FencedIgnored|Nope]]\n"
            "x = '[[AlsoIgnored]]'\n"
            "```\n"
            "~~~\n"
            "[[TildeFenceIgnored]]\n"
            "~~~\n"
            "Trailing [[Epilogue]].\n"
        )
        links = parse_wikilinks(md)
        targets = [l.target for l in links]
        aliases = [l.alias for l in links]
        self.assertEqual(targets, ["Chapter 1", "Alex Vance", "Archive Tower", "Epilogue"])
        self.assertEqual(aliases, [None, "the hero", "Vault", None])
        self.assertEqual(links[2].heading, "Vault")

    def test_bidirectional_graph_backlinks_unlinked_mentions_layout_and_html(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Chronicles of Genomics", template="empty")

            ch1 = proj.add_item("Chapter 1", item_type="text")
            ch2 = proj.add_item("Chapter 2", item_type="text")
            char_a = proj.add_item("Elena", item_type="character")
            loc_a = proj.add_item("Observatory", item_type="location")
            note_a = proj.add_item("Methods Note", item_type="research")
            trash_folder = proj.add_item("Trash", item_type="trash")
            deleted_doc = proj.add_item("Deleted Scene", item_type="text", parent_id=trash_folder.id)

            proj.save_text(
                ch1.id,
                "[[Elena|Dr. Elena]] visited the [[Observatory]] and cited [@wolberg2026]. "
                "Later Elena reviewed the Methods Note carefully.",
            )
            proj.save_text(
                ch2.id,
                "At dawn, elena returned to the Observatory. Wait: `Elena` in code is ignored. "
                "Also Elena's rival visited the [[Observatory]].",
            )
            proj.save_text(char_a.id, "Lead researcher at the [[Observatory]].")
            proj.save_text(loc_a.id, "High-altitude genomic research dome.")
            proj.save_text(note_a.id, "Notes linking back to [[Chapter 1]].")
            proj.save_text(deleted_doc.id, "[[Elena]] should NEVER appear from trash!")

            # Add organization in EntityBible & reference in ReferenceManager
            bible = EntityBible(tmpdir)
            org = bible.add_entity("BioCore Institute", "organization", aliases=["BioCore"])
            refs = ReferenceManager(proj.references_file)
            refs.add(ReferenceItem(citekey="wolberg2026", title="Exome CNV Ensemble", authors=["Wolberg, Y."], year="2026"))
            refs.save()

            proj.save_text(
                note_a.id,
                "Notes linking back to [[Chapter 1]] and collaborating with BioCore.",
            )

            kg = KnowledgeGraphEngine(proj, ref_manager=refs, entity_bible=bible)

            # Trash item must be completely excluded
            self.assertNotIn(deleted_doc.id, kg.nodes)
            self.assertIn(ch1.id, kg.nodes)
            self.assertIn(org.id, kg.nodes)
            self.assertIn("ref:wolberg2026", kg.nodes)

            # Backlinks to Observatory: ch1, ch2, char_a
            obs_bl = kg.get_backlinks(loc_a.id)
            obs_sources = {b["source_id"] for b in obs_bl}
            self.assertEqual(obs_sources, {ch1.id, ch2.id, char_a.id})

            # Backlinks to Elena: only ch1 (deleted_doc excluded!)
            elena_bl = kg.get_backlinks(char_a.id)
            self.assertEqual({b["source_id"] for b in elena_bl}, {ch1.id})

            # Citation backlink to wolberg2026 from ch1 (and NOT falsely flagged as unlinked mention!)
            ref_bl = kg.get_backlinks("wolberg2026")
            self.assertEqual({b["source_id"] for b in ref_bl}, {ch1.id})
            self.assertEqual(kg.get_unlinked_mentions("wolberg2026"), [])

            # Unlinked mentions of Elena:
            # - ch1 has ONE bare "Elena" (outside [[Elena|Dr. Elena]])
            # - ch2 has TWO bare "elena"/"Elena" (ignoring `Elena` inline code)
            # - deleted_doc is excluded
            elena_unlinked = kg.get_unlinked_mentions(char_a.id)
            ch1_mentions = [m for m in elena_unlinked if m["source_id"] == ch1.id]
            ch2_mentions = [m for m in elena_unlinked if m["source_id"] == ch2.id]
            self.assertEqual(len(ch1_mentions), 1)
            self.assertEqual(len(ch2_mentions), 2)
            self.assertFalse(any(m["source_id"] == deleted_doc.id for m in elena_unlinked))

            # Unlinked mention of organization via alias "BioCore" in note_a
            org_unlinked = kg.get_unlinked_mentions(org.id)
            self.assertTrue(any(m["source_id"] == note_a.id for m in org_unlinked))

            # Deterministic layout
            layout1 = kg.compute_graph_layout(width=900, height=600)
            layout2 = kg.compute_graph_layout(width=900, height=600)
            self.assertEqual(layout1, layout2)
            self.assertEqual(set(layout1.keys()), set(kg.nodes.keys()))
            for x, y in layout1.values():
                self.assertTrue(math.isfinite(x) and math.isfinite(y))
                self.assertGreaterEqual(x, 0.0)
                self.assertLessEqual(x, 900.0)

            # Offline HTML/SVG Graph View (zero external CDN scripts/stylesheets!)
            html_dark = kg.render_graph_html(dark=True)
            html_light = kg.render_graph_html(dark=False)
            self.assertIn("<svg", html_dark)
            self.assertIn("Observatory", html_dark)
            self.assertIn("#0b1120", html_dark)
            self.assertIn("#f8fafc", html_light)
            self.assertNotIn("https://", html_dark)
            self.assertNotIn("http://", html_dark.replace("http://www.w3.org/2000/svg", ""))

    def test_persistent_visual_canvas_atomic_save_load_and_render(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Canvas Project", template="empty")
            kg = KnowledgeGraphEngine(proj)

            n1 = kg.add_canvas_node("Hypothesis 1", node_type="note", text="Ensemble improves recall.", x=50, y=60, color="#10b981")
            n2 = kg.add_canvas_node("Cohort Validation", node_type="chapter", text="DDD-UK benchmark.", linked_item_id="ch_val", x=380, y=120, color="#3b82f6")
            edge = kg.add_canvas_edge(n1.id, n2.id, label="validated by")

            saved_path = kg.save_canvas()
            self.assertEqual(os.path.basename(saved_path), "canvas.json")
            self.assertTrue(os.path.isfile(saved_path))
            # Zero atomic temp file residue
            self.assertEqual([f for f in os.listdir(tmpdir) if ".tmp_" in f], [])

            # Reload in fresh engine instance
            kg2 = KnowledgeGraphEngine(proj)
            self.assertIn(n1.id, kg2.canvas_nodes)
            self.assertIn(n2.id, kg2.canvas_nodes)
            self.assertIn(edge.id, kg2.canvas_edges)
            self.assertEqual(kg2.canvas_nodes[n2.id].linked_item_id, "ch_val")
            self.assertEqual(kg2.canvas_edges[edge.id].label, "validated by")

            svg = kg2.render_canvas_svg(dark=True)
            self.assertIn("<svg", svg)
            self.assertIn("Hypothesis 1", svg)
            self.assertIn("validated by", svg)

            html_canvas = kg2.render_canvas_html(dark=False)
            self.assertIn("<!DOCTYPE html>", html_canvas)
            self.assertIn("<svg", html_canvas)


# ==============================================================================
# 2. Quarto Code Chunks, Beamer / Reveal.js Slides & Typst Exporter
# ==============================================================================

class TestQuartoSlidesAndTypst(unittest.TestCase):

    def test_quarto_code_chunks_blocked_by_default_and_runs_opt_in(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            sentinel = os.path.join(tmpdir, "should_not_exist.txt")
            md_doc = (
                "# Empirical Analysis\n\n"
                "```{python}\n"
                f"open({sentinel!r}, 'w').write('EXECUTED')\n"
                "print('Computed mean = 42.5')\n"
                "print('| Metric | Value |')\n"
                "print('| --- | --- |')\n"
                "print('| F1 | 0.94 |')\n"
                "with open('demo_plot.svg', 'w') as fh:\n"
                "    fh.write('<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 100 60\"><rect width=\"100\" height=\"60\" fill=\"#0072B2\"/></svg>')\n"
                "```\n"
            )

            # 1. Default allow_execute=False MUST NOT execute anything!
            blocked = execute_code_chunks(md_doc, work_dir=tmpdir)
            self.assertTrue(blocked.blocked)
            self.assertFalse(blocked.executed)
            self.assertFalse(os.path.exists(sentinel))
            self.assertEqual(blocked.markdown, md_doc)

            # 2. Explicit opt-in allow_execute=True runs Python, captures stdout, table, and SVG figure!
            res = execute_code_chunks(md_doc, allow_execute=True, work_dir=tmpdir, timeout=15)
            self.assertTrue(res.executed)
            self.assertFalse(res.blocked)
            self.assertTrue(os.path.exists(sentinel))
            self.assertIn("Computed mean = 42.5", res.markdown)
            self.assertIn("| F1 | 0.94 |", res.markdown)
            self.assertIn("![Chunk 1 Output Figure](demo_plot.svg)", res.markdown)
            self.assertEqual(len(res.figures), 1)
            self.assertEqual(len(res.chunks[0].markdown_tables), 1)

    def test_quarto_r_chunk_if_rscript_installed(self):
        if not shutil.which("Rscript"):
            self.skipTest("Rscript not installed")
        with tempfile.TemporaryDirectory() as tmpdir:
            md_r = "```{r}\ncat('R_SUM =', sum(1:5), '\\n')\n```\n"
            res = execute_code_chunks(md_r, allow_execute=True, work_dir=tmpdir, timeout=15)
            self.assertTrue(res.executed)
            self.assertEqual(res.chunks[0].returncode, 0)
            self.assertIn("R_SUM = 15", res.markdown)

    def test_slide_deck_exporter_beamer_and_offline_reveal_html(self):
        manuscript = (
            "---\n"
            "title: Exome CNV Consensus\n"
            "author: Yonatan Wolberg\n"
            "---\n\n"
            "## Background\n"
            "- High false-positive rates in single callers [@smith2020]\n"
            "- Multi-caller ensemble improves precision\n\n"
            "::: {.notes}\n"
            "Emphasize clinical sensitivity on pediatric cohorts.\n"
            ":::\n\n"
            "---\n\n"
            "## Code Demo\n"
            "```python\n"
            "print('hello')\n"
            "```\n\n"
            "\\section{Results Summary}\n"
            "| Caller | F1 |\n"
            "| --- | --- |\n"
            "| Ensemble | 0.94 |\n"
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            beamer_path = os.path.join(tmpdir, "deck.tex")
            reveal_path = os.path.join(tmpdir, "deck.html")

            tex = SlideDeckExporter.export_beamer(manuscript, beamer_path, include_notes=True)
            self.assertTrue(os.path.isfile(beamer_path))
            self.assertIn(r"\documentclass[aspectratio=169]{beamer}", tex)
            self.assertIn(r"\begin{frame}{Background}", tex)
            self.assertIn(r"\begin{frame}[fragile]{Code Demo}", tex)
            self.assertIn(r"\begin{frame}{Results Summary}", tex)
            self.assertIn(r"\cite{smith2020}", tex)
            self.assertIn(r"\note{Emphasize clinical sensitivity", tex)

            html_deck = SlideDeckExporter.export_reveal_html(manuscript, reveal_path, theme="dark")
            self.assertTrue(os.path.isfile(reveal_path))
            self.assertIn("ArrowRight", html_deck)
            self.assertIn("progress-fill", html_deck)
            self.assertIn("Presenter Notes", html_deck)
            self.assertIn('data-theme="dark"', html_deck)
            self.assertIn("Emphasize clinical sensitivity", html_deck)
            # 100% offline: zero external CDN links
            self.assertNotIn("https://", html_deck)
            self.assertNotIn("http://", html_deck)

    def test_typst_exporter_markup_and_graceful_compile(self):
        md = (
            "# Introduction\n\n"
            "Prior work [@wolberg2026] shows $E = mc^2$ and:\n\n"
            "$$\\frac{a}{b} = \\alpha + \\beta$$\n\n"
            "![Benchmark Plot](fig1.svg)\n\n"
            "| Model | AUC |\n"
            "| --- | --- |\n"
            "| CatBoost | 0.96 |\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            typ_path = os.path.join(tmpdir, "paper.typ")
            res = TypstExporter.export_typst(
                md,
                typ_path,
                title="Genomics Study",
                author="Y. Wolberg",
                compile_pdf=True,
            )
            self.assertTrue(os.path.isfile(typ_path))
            typ = res["typst"]
            self.assertIn("= Introduction", typ)
            self.assertIn("@wolberg2026", typ)
            self.assertIn("#figure(", typ)
            self.assertIn("  table(", typ)
            self.assertNotIn("#table(", typ)
            self.assertIn("$E = mc^2$", typ)
            self.assertIn("(a) / (b) = alpha + beta", typ)
            self.assertIn('#bibliography("references.bib")', typ)
            if not shutil.which("typst"):
                self.assertFalse(res["compiled"])


# ==============================================================================
# 3. JabRef / Zotero Pro (Citation Audit, PDF Annotations, Air-Gap Lookup, UI)
# ==============================================================================

class TestJabRefZoteroPro(unittest.TestCase):

    def test_manuscript_wide_citation_audit(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj = MultiWriterProject(tmpdir)
            proj.initialize_new(title="Thesis", template="empty")

            c1 = proj.add_item("Chapter 1", item_type="text")
            c2 = proj.add_item("Chapter 2", item_type="text")
            trash = proj.add_item("Trash", item_type="trash")
            deleted = proj.add_item("Old Draft", item_type="text", parent_id=trash.id)

            proj.save_text(
                c1.id,
                "Pandoc [@smith2020; @jones2021] and LaTeX \\cite{smith2020} "
                "and \\parencites[see][p. 4]{doe2022}[and]{missing2025}. "
                "Code `[@ignoredCode]` should not count.",
            )
            proj.save_text(
                c2.id,
                "Narrative \\textcites{jones2021}{ghost2026} plus \\autocite[cf.]{smith2020} "
                "and \\citep{doe2022} and \\citet{alpha2019}.",
            )
            proj.save_text(deleted.id, "Trash cite [@trashOnlyKey] must be ignored.")

            mgr = ReferenceManager()
            for k in ("smith2020", "jones2021", "doe2022", "alpha2019", "uncited2018"):
                mgr.add(ReferenceItem(citekey=k, title=f"Paper {k}", authors=["Author"], year="2020"))

            audit = audit_project_citations(proj, mgr)
            self.assertEqual(
                audit["cited_keys"],
                sorted(["smith2020", "jones2021", "doe2022", "missing2025", "ghost2026", "alpha2019"]),
            )
            self.assertEqual(audit["missing_keys"], ["ghost2026", "missing2025"])
            self.assertEqual(audit["uncited_library_keys"], ["uncited2018"])
            self.assertNotIn("trashOnlyKey", audit["cited_keys"])
            self.assertEqual(audit["per_chapter_counts"]["Chapter 1"]["smith2020"], 2)
            self.assertEqual(audit["per_chapter_counts"]["Chapter 2"]["ghost2026"], 1)

    def test_extract_pdf_annotations_highlights_and_text_notes(self):
        from pypdf import PdfWriter
        from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, TextStringObject

        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_path = os.path.join(tmpdir, "annotated.pdf")
            writer = PdfWriter()
            page = writer.add_blank_page(width=612, height=792)

            hl_annot = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Annot"),
                    NameObject("/Subtype"): NameObject("/Highlight"),
                    NameObject("/Rect"): ArrayObject([FloatObject(72), FloatObject(700), FloatObject(300), FloatObject(720)]),
                    NameObject("/Contents"): TextStringObject("Key finding on exon-level recall"),
                    NameObject("/T"): TextStringObject("Reviewer"),
                }
            )
            txt_annot = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Annot"),
                    NameObject("/Subtype"): NameObject("/Text"),
                    NameObject("/Rect"): ArrayObject([FloatObject(72), FloatObject(620), FloatObject(96), FloatObject(644)]),
                    NameObject("/Contents"): TextStringObject("Check supplementary Table S3"),
                }
            )
            page[NameObject("/Annots")] = ArrayObject([writer._add_object(hl_annot), writer._add_object(txt_annot)])

            with open(pdf_path, "wb") as fh:
                writer.write(fh)

            annots = extract_pdf_annotations(pdf_path)
            self.assertEqual(len(annots), 2)
            self.assertEqual(annots[0]["page"], 1)
            self.assertEqual(annots[0]["subtype"], "Highlight")
            self.assertEqual(annots[0]["contents"], "Key finding on exon-level recall")
            self.assertIn("Key finding on exon-level recall", annots[0]["quote_markdown"])
            self.assertEqual(annots[1]["subtype"], "Text")
            self.assertEqual(annots[1]["contents"], "Check supplementary Table S3")

    def test_fetch_identifier_metadata_airgap_guard_and_mocked_retraction(self):
        # Strictly blocked by default (air-gap safety!)
        with self.assertRaises(PermissionError):
            fetch_identifier_metadata("10.1038/s41586-020-2649-2")

        with self.assertRaises(PermissionError):
            fetch_identifier_metadata("10.1038/s41586-020-2649-2", allow_network=False)

        # Mocked opt-in CrossRef response with retraction flag
        fake_crossref = json.dumps(
            {
                "message": {
                    "title": ["RETRACTED: Synthetic Study"],
                    "author": [{"family": "Doe", "given": "Jane"}],
                    "issued": {"date-parts": [[2021]]},
                    "container-title": ["Nature"],
                    "DOI": "10.1038/fake-retracted",
                    "update-to": [{"type": "retraction", "label": "Retraction Notice"}],
                }
            }
        )
        with mock.patch("multi_writer.references.manager._http_get_text", return_value=fake_crossref):
            res = fetch_identifier_metadata("10.1038/fake-retracted", allow_network=True)
            self.assertTrue(res["retracted"])
            self.assertEqual(res["source"], "CrossRef")
            self.assertEqual(res["year"], "2021")
            self.assertEqual(res["authors"], ["Doe, Jane"])
            self.assertIn("RETRACTED", res["item"].tags)

    def test_reference_library_tab_headless_safe_controls_and_theme(self):
        mgr = ReferenceManager()
        mgr.add(ReferenceItem(citekey="turing1950", title="Computing Machinery", authors=["Turing, Alan"], year="1950", journal="Mind"))
        tab = ReferenceLibraryTab(mgr)

        # Theme toggle
        tab.apply_theme(True)
        self.assertTrue(tab._is_dark_theme)
        self.assertIn("#0f172a", tab.txt_raw_bibtex.styleSheet())
        tab.apply_theme(False)
        self.assertFalse(tab._is_dark_theme)
        self.assertIn("#ffffff", tab.txt_raw_bibtex.styleSheet())

        # Air-gap checkbox defaults False
        self.assertFalse(tab.chk_allow_network.isChecked())
        with self.assertRaises(PermissionError):
            tab.lookup_identifier("10.1038/test")

        # Raw BibTeX edit roundtrip
        tab.table.selectRow(0)
        self.assertIn("@article{turing1950", tab.txt_raw_bibtex.toPlainText())
        tab.txt_raw_bibtex.setPlainText(
            "@article{turing1950,\n  title = {Computing Machinery Updated},\n  author = {Turing, Alan},\n  year = {1950},\n}"
        )
        updated = tab.apply_raw_bibtex()
        self.assertIsNotNone(updated)
        self.assertEqual(mgr.get("turing1950").title, "Computing Machinery Updated")

        # Citation Audit via tab
        audit = tab.run_citation_audit({"Ch1": "See [@turing1950] and [@missing2099]."})
        self.assertEqual(audit["missing_keys"], ["missing2099"])
        self.assertIn("missing2099", tab.txt_audit_output.toPlainText())


# ==============================================================================
# 4. Biostatistics, Data Wrangling, Publication Charts & DataStudioWidget Pro
# ==============================================================================

class TestBiostatisticsDataWranglingAndCharts(unittest.TestCase):

    def test_biostatistics_nonparametric_exact_and_fdr(self):
        # Mann-Whitney U (both default & pure-Python fallback)
        g1 = [1.0, 2.0, 3.0, 4.0, 5.0]
        g2 = [10.0, 11.0, 12.0, 13.0, 14.0]
        mw = mann_whitney_u(g1, g2)
        mw_pure = mann_whitney_u(g1, g2, use_scipy=False)
        self.assertLess(mw["p_value"], 0.02)
        self.assertLess(mw_pure["p_value"], 0.02)
        self.assertAlmostEqual(mw["rank_biserial_r"], -1.0, places=5)

        # Wilcoxon signed-rank (paired)
        pre = [10.0, 12.0, 14.0, 11.0, 15.0, 13.0, 16.0, 14.0]
        post = [15.0, 18.0, 20.0, 17.0, 22.0, 19.0, 24.0, 21.0]
        wsr = wilcoxon_signed_rank(post, pre)
        wsr_pure = wilcoxon_signed_rank(post, pre, use_scipy=False)
        self.assertEqual(wsr["w_statistic"], 0.0)
        self.assertLess(wsr["p_value"], 0.02)
        self.assertLess(wsr_pure["p_value"], 0.02)

        # Kruskal-Wallis
        kw = kruskal_wallis([1, 2, 3, 4], [10, 11, 12, 13], [20, 21, 22, 23])
        self.assertEqual(kw["df"], 2)
        self.assertGreater(kw["h_statistic"], 8.0)
        self.assertLess(kw["p_value"], 0.02)

        # Fisher Exact 2x2 (classic tea-tasting / enrichment table)
        fe = fisher_exact_2x2(12, 2, 1, 15)
        self.assertAlmostEqual(fe["odds_ratio"], 90.0, places=5)
        self.assertLess(fe["p_value"], 1e-4)

        # Clopper-Pearson exact binomial 95% CI
        cp = clopper_pearson_ci(8, 10, alpha=0.05)
        self.assertAlmostEqual(cp["proportion"], 0.8, places=6)
        self.assertAlmostEqual(cp["lower"], 0.4439045, places=4)
        self.assertAlmostEqual(cp["upper"], 0.9747893, places=4)
        self.assertEqual(clopper_pearson_ci(0, 10)["lower"], 0.0)
        self.assertEqual(clopper_pearson_ci(10, 10)["upper"], 1.0)

        # Benjamini-Hochberg FDR & Bonferroni
        pvals = [0.001, 0.01, 0.04, 0.20, 0.50]
        bh = adjust_pvalues(pvals, method="bh")
        bonf = adjust_pvalues(pvals, method="bonferroni")
        self.assertAlmostEqual(bh[0], 0.005, places=6)
        self.assertAlmostEqual(bh[1], 0.025, places=6)
        self.assertAlmostEqual(bh[2], 0.0666667, places=5)
        self.assertAlmostEqual(bonf[0], 0.005, places=6)
        self.assertEqual(bonf[4], 1.0)

    def test_biostatistics_glms_survival_diagnostics_bootstrap_and_ml_metrics(self):
        # Logistic regression IRLS
        X_log = [[-3.0], [-2.5], [-2.0], [-1.5], [-1.0], [-0.5], [0.5], [1.0], [1.5], [2.0], [2.5], [3.0]]
        y_log = [0, 0, 0, 0, 0, 1, 0, 1, 1, 1, 1, 1]
        lr = logistic_regression_irls(X_log, y_log, feature_names=["score"])
        self.assertTrue(lr["converged"])
        self.assertGreater(lr["coefficients"]["score"], 0.5)
        self.assertGreater(lr["odds_ratios"]["score"], 1.5)
        lo, hi = lr["ci_95"]["score"]
        self.assertLess(lo, lr["odds_ratios"]["score"])
        self.assertGreater(hi, lr["odds_ratios"]["score"])

        # Poisson regression IRLS (count ~ exp(0.5 + 0.6 * x))
        X_pois = [[0.0], [0.5], [1.0], [1.5], [2.0], [2.5], [3.0], [3.5]]
        y_pois = [2, 2, 3, 4, 6, 7, 10, 14]
        pr = poisson_regression_irls(X_pois, y_pois, feature_names=["dose"])
        self.assertTrue(pr["converged"])
        self.assertGreater(pr["coefficients"]["dose"], 0.3)
        self.assertGreater(pr["rate_ratios"]["dose"], 1.3)

        # Kaplan-Meier & Log-Rank test
        t1, e1 = [1, 2, 3, 4, 5, 6], [1, 1, 1, 1, 1, 1]
        t2, e2 = [10, 12, 14, 16, 18, 20], [1, 0, 1, 0, 1, 0]
        km1 = kaplan_meier(t1, e1)
        self.assertEqual(km1["times"][0], 0.0)
        self.assertEqual(km1["survival"][0], 1.0)
        self.assertAlmostEqual(km1["survival"][-1], 0.0, places=6)
        self.assertEqual(km1["median_survival"], 3.0)

        lrt = log_rank_test(t1, e1, t2, e2)
        self.assertGreater(lrt["chi2_statistic"], 6.0)
        self.assertLess(lrt["p_value"], 0.02)

        # Shapiro-Wilk normality (both scipy and pure-Python)
        norm_sample = [-1.8, -1.2, -0.7, -0.3, 0.0, 0.2, 0.5, 0.9, 1.3, 1.9]
        sw = shapiro_wilk_approx(norm_sample)
        sw_pure = shapiro_wilk_approx(norm_sample, use_scipy=False)
        self.assertGreater(sw["w_statistic"], 0.9)
        self.assertGreater(sw["p_value"], 0.05)
        self.assertGreater(sw_pure["w_statistic"], 0.9)

        # Levene's test for variance equality (cross-verified against scipy if available)
        tight = [10.0, 10.1, 9.9, 10.2, 9.8, 10.0, 10.1, 9.9]
        wide = [0.0, 20.0, 1.0, 21.0, 0.5, 22.0, 2.0, 20.5]
        lev = levene_test(tight, wide)
        self.assertGreater(lev["f_statistic"], 10.0)
        self.assertLess(lev["p_value"], 0.01)
        import importlib.util
        if importlib.util.find_spec("scipy") is not None:
            from scipy import stats as sp_stats
            sp_f, sp_p = sp_stats.levene(tight, wide, center="median")
            self.assertAlmostEqual(lev["f_statistic"], float(sp_f), places=5)
            self.assertAlmostEqual(lev["p_value"], float(sp_p), places=5)

        # VIF multicollinearity diagnostic (x2 = 2*x1 + orthogonal tiny noise; x3 orthogonal -> low VIF!)
        X_vif = [
            [1.0, 2.01, 1.0],
            [2.0, 4.02, 4.0],
            [3.0, 5.99, 9.0],
            [4.0, 7.98, 9.0],
            [5.0, 10.02, 4.0],
            [6.0, 11.99, 1.0],
        ]
        vifs = compute_vif(X_vif, feature_names=["x1", "x2", "x3"])
        self.assertGreater(vifs["x1"], 100.0)
        self.assertGreater(vifs["x2"], 100.0)
        self.assertLess(vifs["x3"], 2.0)

        # Bootstrap CI (deterministic seed)
        b1 = bootstrap_ci([10, 12, 14, 16, 18, 20], lambda xs: sum(xs) / len(xs), n_boot=300, seed=42)
        b2 = bootstrap_ci([10, 12, 14, 16, 18, 20], lambda xs: sum(xs) / len(xs), n_boot=300, seed=42)
        self.assertEqual(b1, b2)
        self.assertAlmostEqual(b1["estimate"], 15.0)
        self.assertLess(b1["lower"], 15.0)
        self.assertGreater(b1["upper"], 15.0)

        # ROC / PR / Brier / ECE / Confusion Matrix
        y_true = [0, 0, 0, 0, 1, 1, 1, 1]
        y_prob = [0.05, 0.15, 0.25, 0.40, 0.65, 0.80, 0.90, 0.95]
        ml = roc_pr_calibration_metrics(y_true, y_prob, threshold=0.5)
        self.assertAlmostEqual(ml["roc_auc"], 1.0, places=6)
        self.assertAlmostEqual(ml["pr_auc"], 1.0, places=6)
        self.assertLess(ml["brier_score"], 0.08)
        self.assertGreaterEqual(ml["ece"], 0.0)
        self.assertEqual(ml["confusion_matrix"]["tp"], 4)
        self.assertEqual(ml["confusion_matrix"]["tn"], 4)
        self.assertEqual(ml["confusion_matrix"]["fp"], 0)
        self.assertEqual(ml["confusion_matrix"]["fn"], 0)

    def test_data_wrangling_join_pivot_melt_calc_impute_undo_redo_and_sqlite_ro(self):
        left = TabularDataset("Left", ["ID", "Group", "Score"], [["S1", "A", 10], ["S2", "A", 20], ["S3", "B", 30]])
        right = TabularDataset("Right", ["ID", "Weight"], [["S1", 2.0], ["S2", 4.0], ["S4", 8.0]])

        j_inner = left.join(right, on="ID", how="inner")
        self.assertEqual(j_inner.row_count, 2)
        self.assertEqual(j_inner.columns, ["ID", "Group", "Score", "Weight"])

        j_left = left.join(right, on="ID", how="left")
        self.assertEqual(j_left.row_count, 3)
        self.assertIsNone(j_left.rows[2][3])

        j_full = left.join(right, on="ID", how="full")
        self.assertEqual(j_full.row_count, 4)

        # GroupBy Agg
        gb = left.group_by_agg("Group", {"Score": ["mean", "sum"]})
        self.assertEqual(gb.columns, ["Group", "Score_mean", "Score_sum"])
        self.assertEqual(gb.rows[0], ["A", 15.0, 30.0])

        # Pivot & Melt roundtrip
        long_ds = TabularDataset(
            "Long",
            ["Sample", "Metric", "Val"],
            [["P1", "Precision", 0.90], ["P1", "Recall", 0.80], ["P2", "Precision", 0.95], ["P2", "Recall", 0.85]],
        )
        wide = long_ds.pivot(index="Sample", columns="Metric", values="Val", agg="mean")
        self.assertEqual(wide.columns, ["Sample", "Precision", "Recall"])
        self.assertAlmostEqual(wide.rows[0][1], 0.90)

        melted = wide.melt(id_vars=["Sample"], value_vars=["Precision", "Recall"])
        self.assertEqual(melted.row_count, 4)
        self.assertEqual(melted.columns, ["Sample", "variable", "value"])

        # Safe Calculated Column (zero eval!) + Undo/Redo
        calc_ds = TabularDataset("Calc", ["A", "B"], [[10, 2], [20, 4]])
        calc_ds.add_calculated_column("Ratio", "(A + B) / B")
        self.assertIn("Ratio", calc_ds.columns)
        self.assertAlmostEqual(calc_ds.rows[0][2], 6.0)
        self.assertTrue(calc_ds.can_undo())
        self.assertTrue(calc_ds.undo())
        self.assertNotIn("Ratio", calc_ds.columns)
        self.assertTrue(calc_ds.redo())
        self.assertIn("Ratio", calc_ds.columns)

        # Impute missing (mean, median, mode, constant) + Undo
        imp_ds = TabularDataset("Imp", ["Val", "Cat"], [[10, "X"], [None, "X"], [30, ""], ["NA", "Y"]])
        imp_ds.impute_missing("Val", strategy="mean")
        self.assertAlmostEqual(imp_ds.rows[1][0], 20.0)
        self.assertAlmostEqual(imp_ds.rows[3][0], 20.0)
        imp_ds.impute_missing("Cat", strategy="mode")
        self.assertEqual(imp_ds.rows[2][1], "X")
        self.assertTrue(imp_ds.undo())
        self.assertEqual(imp_ds.rows[2][1], "")

        # SQLite strict read-only loader + SQL injection rejection
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = os.path.join(tmpdir, "bench.sqlite")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE caller_metrics (caller TEXT, f1 REAL)")
            conn.execute("INSERT INTO caller_metrics VALUES ('CANOES', 0.91), ('GATK', 0.95)")
            conn.commit()
            conn.close()

            tables = TabularDataLoader.list_sqlite_tables(db_path)
            self.assertEqual(tables, ["caller_metrics"])

            loaded = TabularDataLoader.load_sqlite_table(db_path, "caller_metrics")
            self.assertEqual(loaded.row_count, 2)
            self.assertEqual(loaded.rows[1][0], "GATK")

            # SQL injection attempt must raise ValueError
            with self.assertRaises(ValueError):
                TabularDataLoader.load_sqlite_table(db_path, "caller_metrics; DROP TABLE caller_metrics")

    def test_publication_vector_svg_charts_and_600dpi_png_export(self):
        # 1. Grouped numeric dataset for Violin, Box+Jitter, Bar+ErrorBars+Brackets, Faceted, Multi-Panel
        grp_ds = TabularDataset(
            "Groups",
            ["Cohort", "Arm", "Score"],
            [
                ["A", "Ctrl", 10.0], ["A", "Ctrl", 12.0], ["A", "Ctrl", 11.5], ["A", "Ctrl", 13.0],
                ["B", "Treat", 22.0], ["B", "Treat", 24.5], ["B", "Treat", 23.0], ["B", "Treat", 26.0],
            ],
        )
        bar_svg = TableauPlotterEngine.render_svg(
            grp_ds,
            PlotConfig(
                chart_type="bar",
                x_col="Cohort",
                y_col="Score",
                agg_func="mean",
                palette="okabe_ito",
                show_error_bars=True,
                significance_brackets=[{"group1": "A", "group2": "B", "p_value": 0.0005}],
                width_mm=160.0,
                height_mm=100.0,
                title="Bar With Error Bars",
            ),
        )
        self.assertIn("error-bar", bar_svg)
        self.assertIn("sig-bracket", bar_svg)
        self.assertIn("***", bar_svg)
        self.assertIn('width="160.00mm"', bar_svg)
        self.assertIn("#E69F00", bar_svg)

        violin_svg = TableauPlotterEngine.render_svg(grp_ds, PlotConfig("violin", "Cohort", "Score", palette="okabe_ito", title="Violin"))
        self.assertIn("<polygon", violin_svg)

        bj_svg = TableauPlotterEngine.render_svg(grp_ds, PlotConfig("box_jitter", "Cohort", "Score", palette="okabe_ito", title="BoxJitter"))
        self.assertIn("jitter-pt", bj_svg)

        # 2. Forest Plot
        forest_ds = TabularDataset(
            "Forest",
            ["Study", "OR", "ci_lower", "ci_upper"],
            [["DDD-UK", 1.85, 1.30, 2.60], ["1KGP-AFR", 1.42, 0.95, 2.10], ["DDD-Africa", 2.10, 1.45, 3.05]],
        )
        forest_svg = TableauPlotterEngine.render_svg(forest_ds, PlotConfig("forest", "Study", "OR", palette="okabe_ito", title="Forest"))
        self.assertIn("null-line", forest_svg)
        self.assertIn("DDD-Africa", forest_svg)

        # 3. Kaplan-Meier Survival Curve
        km_ds = TabularDataset(
            "Survival",
            ["Time", "Event", "Arm"],
            [[2, 1, "A"], [4, 1, "A"], [6, 0, "A"], [8, 1, "A"], [10, 1, "B"], [14, 0, "B"], [18, 1, "B"], [22, 0, "B"]],
        )
        km_svg = TableauPlotterEngine.render_svg(km_ds, PlotConfig("kaplan_meier", "Time", "Event", color_col="Arm", palette="okabe_ito", title="KM"))
        self.assertIn("km-curve", km_svg)
        self.assertIn("Log-rank p =", km_svg)

        # 4. Volcano Plot
        volc_ds = TabularDataset(
            "Volcano",
            ["Gene", "log2FC", "pvalue"],
            [["BRCA1", 2.4, 1e-6], ["TP53", -2.1, 2e-5], ["GAPDH", 0.1, 0.80], ["MECP2", 1.7, 0.002]],
        )
        volc_svg = TableauPlotterEngine.render_svg(volc_ds, PlotConfig("volcano", "log2FC", "pvalue", color_col="Gene", title="Volcano"))
        self.assertIn("BRCA1", volc_svg)
        self.assertIn("#D55E00", volc_svg)
        self.assertIn("#0072B2", volc_svg)

        # 5. ROC / PR Curve
        roc_ds = TabularDataset(
            "ROC",
            ["label", "prob"],
            [[0, 0.1], [0, 0.2], [0, 0.4], [1, 0.7], [1, 0.85], [1, 0.95]],
        )
        roc_svg = TableauPlotterEngine.render_svg(roc_ds, PlotConfig("roc_pr", "label", "prob", palette="okabe_ito", title="ROC/PR"))
        self.assertIn("ROC Curve (AUC =", roc_svg)
        self.assertIn("PR Curve (AP =", roc_svg)

        # 6. Bland-Altman Plot
        ba_ds = TabularDataset("BA", ["MethodA", "MethodB"], [[10, 10.2], [20, 19.7], [30, 30.5], [40, 39.8]])
        ba_svg = TableauPlotterEngine.render_svg(ba_ds, PlotConfig("bland_altman", "MethodA", "MethodB", title="Bland-Altman"))
        self.assertIn("+1.96SD", ba_svg)
        self.assertIn("-1.96SD", ba_svg)

        # 7. Annotated Heatmap
        ah_svg = TableauPlotterEngine.render_svg(grp_ds, PlotConfig("annotated_heatmap", "Cohort", "Arm", color_col="Score", title="Annotated Heatmap"))
        self.assertIn("viridis-cb", ah_svg)

        # 8. Faceted Small Multiples
        fac_svg = TableauPlotterEngine.render_svg(grp_ds, PlotConfig("faceted", "Arm", "Score", facet_col="Cohort", title="Faceted"))
        self.assertIn("Faceted", fac_svg)

        # 9. Multi-Panel Figure (A/B/C/D)
        mp_svg = TableauPlotterEngine.render_multi_panel_svg(
            [("A", bar_svg), ("B", violin_svg), ("C", forest_svg), ("D", roc_svg)],
            cols=2,
            title="Composite Figure",
            width_mm=180.0,
            height_mm=140.0,
        )
        for panel_lbl in ('data-panel="A"', 'data-panel="B"', 'data-panel="C"', 'data-panel="D"'):
            self.assertIn(panel_lbl, mp_svg)

        # 10. 600-DPI PNG + Vector SVG export
        with tempfile.TemporaryDirectory() as tmpdir:
            svg_out = os.path.join(tmpdir, "fig.svg")
            png_out = os.path.join(tmpdir, "fig_600dpi.png")
            TableauPlotterEngine.export_svg(bar_svg, svg_out)
            self.assertTrue(os.path.isfile(svg_out))

            png_info = TableauPlotterEngine.export_png_600dpi(bar_svg, png_out, dpi=600)
            self.assertTrue(os.path.isfile(png_out))
            self.assertEqual(png_info["dpi"], 600)
            with open(png_out, "rb") as fh:
                raw_png = fh.read()
            self.assertTrue(raw_png.startswith(b"\x89PNG\r\n\x1a\n"))
            # Verify PNG pHYs chunk encodes ~600 DPI (23622 pixels/meter)
            phys_idx = raw_png.find(b"pHYs")
            self.assertGreater(phys_idx, 0)
            px_per_m_x, px_per_m_y, unit = struct.unpack(">IIB", raw_png[phys_idx + 4 : phys_idx + 13])
            self.assertEqual(unit, 1)
            self.assertAlmostEqual(px_per_m_x * 0.0254, 600.0, delta=1.5)
            self.assertAlmostEqual(px_per_m_y * 0.0254, 600.0, delta=1.5)

    def test_data_studio_widget_new_tabs_wrangling_and_script_runner(self):
        widget = DataStudioWidget()
        ds = TabularDataset(
            "CohortMetrics",
            ["Group", "Recall", "Precision"],
            [["A", 0.80, 0.90], ["A", None, 0.92], ["B", 0.94, 0.96]],
        )
        widget.load_dataset(ds)

        # Wrangling via widget + undo/redo
        widget.wrangle_impute("Recall", strategy="mean")
        self.assertAlmostEqual(widget.dataset.rows[1][1], 0.87, places=2)
        widget.wrangle_calc_column("MeanMetric", "(Recall + Precision) / 2")
        self.assertIn("MeanMetric", widget.dataset.columns)
        self.assertTrue(widget.wrangle_undo())
        self.assertNotIn("MeanMetric", widget.dataset.columns)
        self.assertTrue(widget.wrangle_redo())
        self.assertIn("MeanMetric", widget.dataset.columns)

        # Multi-Sheet Workbook tab
        sheet2 = widget.add_workbook_sheet("Summary")
        sheet2.set_cell_by_ref("A1", 10)
        sheet2.set_cell_by_ref("A2", 25)
        sheet2.set_cell_by_ref("A3", None, formula="=SUM(A1:A2)")
        widget.recalculate_workbook()
        self.assertAlmostEqual(float(sheet2.get_cell_by_ref("A3").value), 35.0)
        widget.sync_dataset_to_workbook("Sheet1")
        self.assertEqual(widget.workbook.get_sheet("Sheet1").get_value(0, 0), "Group")

        # Interactive Dashboard tab
        dash_html = widget.build_dashboard(slice_col="Group")
        self.assertIn("Executive Dashboard", dash_html)
        filtered_html = widget.set_dashboard_slice("A")
        self.assertIn("2 records", filtered_html)

        # KNIME DAG Pipeline tab
        widget.add_knime_node("RowFilter", {"column": "Group", "operator": "==", "value": "A"})
        knime_out = widget.run_knime_pipeline()
        self.assertIsNotNone(knime_out)
        self.assertEqual(knime_out.row_count, 2)

        # Opt-in Local Python Runner tab: blocked by default, pins output when opted in!
        pinned = []
        widget.pin_to_shelf_requested.connect(lambda asset: pinned.append(asset))

        blocked_run = widget.run_local_script("print('blocked')", language="Python")
        self.assertTrue(blocked_run["blocked"])
        self.assertFalse(blocked_run["executed"])
        self.assertEqual(len(pinned), 0)

        script_code = (
            "import csv\n"
            "rows = list(csv.reader(open('dataset.csv')))\n"
            "print('ROWS:', len(rows) - 1)\n"
            "open('auto_chart.svg', 'w').write('<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 80 40\"><rect width=\"80\" height=\"40\" fill=\"#009E73\"/></svg>')\n"
        )
        ok_run = widget.run_local_script(script_code, language="Python", allow_execute=True)
        self.assertTrue(ok_run["executed"])
        self.assertEqual(ok_run["returncode"], 0)
        self.assertIn("ROWS: 3", ok_run["stdout"])
        self.assertEqual(len(pinned), 1)
        self.assertEqual(pinned[0].asset_type, "figure_svg")

        # Theme switching across all new tabs
        widget.apply_theme(True)
        self.assertIn("#0f172a", widget.txt_knime_output.styleSheet())
        widget.apply_theme(False)
        self.assertIn("#f8fafc", widget.txt_knime_output.styleSheet())


if __name__ == "__main__":
    unittest.main()
