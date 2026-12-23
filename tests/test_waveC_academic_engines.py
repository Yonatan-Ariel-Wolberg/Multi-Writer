"""
Wave C Regression Suite — Academic Engines:
  1. Terminology Auditor (`multi_writer/analysis/terminology_auditor.py`) — P0 #21
  2. Typst, Beamer & Quarto/Reveal.js (`multi_writer/export/quarto_slides.py`) — P0 #20
  3. Citations & Reference Manager (`multi_writer/references/manager.py`) — P0 #20
  4. EPUB 3 & Fountain Screenplay Engine (`multi_writer/export/epub_fountain.py`) — P1
"""

import glob
import os
import pathlib
import re
import sqlite3
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pypdf import PdfReader

from multi_writer.analysis.terminology_auditor import (
    audit_project_terminology,
    format_terminology_report_markdown,
)
from multi_writer.core.project import MultiWriterProject
from multi_writer.export.epub_fountain import (
    Epub3Exporter,
    FountainExporter,
    FountainParser,
    _generate_minimal_cover_png,
    _inline_md_to_xhtml,
    _markdown_chapter_to_xhtml,
)
from multi_writer.export.quarto_slides import (
    SlideDeckExporter,
    TypstExporter,
    _convert_latex_math_to_typst,
    _latex_escape_inline,
)
from multi_writer.references.manager import (
    ReferenceItem,
    ReferenceManager,
    classify_identifier,
    extract_citation_keys_from_text,
)


class TestWaveCTerminologyAuditor(unittest.TestCase):
    """P0 #21 regression tests for Terminology Auditor performance, LaTeX stripping, acronyms & hyphenation."""

    def test_latex_command_and_environment_stripping_zero_false_color_center(self):
        tex = (
            "\\documentclass{report}\n"
            "\\usepackage{xcolor}\n"
            "\\definecolor{witsnavy}{HTML}{003B5C}\n"
            "\\newcommand{\\mycolor}[1]{\\textcolor{witsnavy}{#1}}\n"
            "\\begin{center}\n"
            "  {\\color{witsnavy}\\rowcolor{gray!10} We analyse paediatric cohorts.}\n"
            "\\end{center}\n"
            "\\textcolor{red}{We optimise our modelling pipeline.}\n"
            "See \\href{https://example.org/color/center}{our repository} and "
            "\\url{https://example.org/color} and \\includegraphics{figures/color_center.pdf}.\n"
            "Inline math $x_{\\text{color}} = \\text{center}$ and display:\n"
            "\\begin{equation}\n"
            "  y_{\\text{color}} = \\text{center}\n"
            "\\end{equation}\n"
            "% color center analyze optimize\n"
            "However, one genuine sentence chooses to normalize depth ratios.\n"
        )
        rep = audit_project_terminology([("Ch1", tex)], spelling_standard="en-gb")
        self.assertEqual(rep["spelling_standard"], "en-GB")
        flagged_us = {c["us"] for c in rep["spelling_conflicts"]}
        self.assertNotIn("color", flagged_us)
        self.assertNotIn("center", flagged_us)
        self.assertIn("normalize", flagged_us)

    def test_single_line_verbatim_does_not_swallow_rest_of_file(self):
        tex = (
            "\\begin{verbatim}color center analyze FAKEACR FAKEACR\\end{verbatim}\n"
            "After verbatim we optimize using REALACR and REALACR again.\n"
        )
        rep = audit_project_terminology([("Ch1", tex)], spelling_standard="en-GB")
        flagged_us = {c["us"] for c in rep["spelling_conflicts"]}
        self.assertNotIn("color", flagged_us)
        self.assertNotIn("analyze", flagged_us)
        self.assertIn("optimize", flagged_us)

        undef = {u["acronym"] for u in rep["undefined_acronyms"]}
        self.assertNotIn("FAKEACR", undef)
        self.assertIn("REALACR", undef)

    def test_abbreviations_table_macros_initials_and_unified_acronym_scanner(self):
        abbr_tex = (
            "\\chapter*{List of Abbreviations and Acronyms}\n"
            "\\begin{portraitlongtable}{@{}ll@{}}\n"
            "  \\textbf{Abbreviation} & \\textbf{Full Term} \\\\\n"
            "  \\textbf{1KGP} & 1000 Genomes Project \\\\\n"
            "  \\textbf{ACMG} & American College of Medical Genetics and Genomics \\\\\n"
            "  \\textbf{ES} & Exome sequencing \\\\\n"
            "  \\textbf{FN / FP} & False negative / false positive \\\\\n"
            "  \\textbf{GRCh38} & Genome Reference Consortium Human Build 38 \\\\\n"
            "  \\textbf{ML} & Machine learning \\\\\n"
            "  \\textbf{QC} & Quality control \\\\\n"
            "  \\textbf{SV} & Structural variation \\\\\n"
            "\\end{portraitlongtable}\n"
        )
        ch_tex = (
            "\\acro{CNV}{Copy Number Variation}\n"
            "\\newacronym{iaf}{IAF}{Internal Allele Frequency}\n"
            "\\nomenclature{TCO}{Total Cost of Ownership}\n"
            "We benchmark ES, ML, SV, QC, ACMG, FN, FP, CNV, IAF, TCO, GRCh38, and 1KGP.\n"
            "Repeating ES, ML, SV, QC, ACMG, CNV, IAF, TCO, GRCh38, and 1KGP confirms coverage.\n"
            "Local assembly uses SvABA and Sv\\allowbreak{}ABA cleanly.\n"
            "Words like ACTIVE, ALL, TABLE, and FIGURE are not acronyms; ACTIVE ALL TABLE FIGURE.\n"
            "We studied (BADDEF) across samples and saw BADDEF again.\n"
            "We also ran ANNOTSV twice without defining ANNOTSV, and ran ZQ twice without ZQ.\n"
        )
        rep = audit_project_terminology(
            [("frontmatter/abbreviations.tex", abbr_tex), ("chapters/ch1.tex", ch_tex)],
            spelling_standard="en-GB",
        )
        undef = {u["acronym"] for u in rep["undefined_acronyms"]}
        for defined_acr in ("1KGP", "ACMG", "ES", "FN", "FP", "GRCh38", "ML", "QC", "SV", "CNV", "IAF", "TCO"):
            self.assertNotIn(defined_acr, undef, f"{defined_acr} should be recognized as defined")
        # Mixed-case SvABA (even with \allowbreak{}) must never be sliced into ABA
        self.assertNotIn("ABA", undef)
        # Common uppercase English words must not be flagged
        for common_w in ("ACTIVE", "ALL", "TABLE", "FIGURE"):
            self.assertNotIn(common_w, undef)
        # Arbitrary words before (BADDEF) must NOT count as a valid definition
        self.assertIn("BADDEF", undef)
        # >6-letter and 2-letter undefined acronyms ARE caught
        self.assertIn("ANNOTSV", undef)
        self.assertIn("ZQ", undef)
        # Glossary-defined acronyms must NOT trigger used_before_definition
        self.assertEqual(rep["used_before_definition"], [])

    def test_hyphenation_role_distinction_and_linear_performance(self):
        # Standard compound-modifier vs noun-phrase contrast must NOT false-flag
        good_prose = (
            "We set an allele-frequency threshold and inspect capture-kit drift.\n"
            "The allele frequency is low, and the capture kit varies across cohorts.\n"
            "We filter by allele frequency. Each capture kit was sequenced separately.\n"
        )
        rep_good = audit_project_terminology([("Ch1", good_prose)])
        self.assertEqual(rep_good["hyphenation_conflicts"], [])

        # Same-role inconsistency MUST be flagged
        bad_prose = (
            "Copy-number detection is sensitive. Later we test copy number variants.\n"
            "The pipeline runs in real-time. Another module runs in real time.\n"
        )
        rep_bad = audit_project_terminology([("Ch1", bad_prose)])
        hyphs = {h["hyphenated"] for h in rep_bad["hyphenation_conflicts"]}
        self.assertIn("copy-number", hyphs)
        self.assertIn("real-time", hyphs)

        # Single-pass O(N) performance on 500 unique hyphenated pairs across 30k+ words
        synth_lines = [
            f"Study term{i:03d}-metric{i:03d} analysis compared against standard baseline cohort data."
            for i in range(500)
        ] * 8
        synth_docs = [(f"Ch{k}", "\n".join(synth_lines)) for k in range(4)]
        t0 = time.perf_counter()
        _ = audit_project_terminology(synth_docs)
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 1.5, f"Expected O(N) scan <1.5s, took {elapsed:.3f}s")

    def test_binder_order_excludes_research_and_renders_reexpanded_markdown(self):
        with tempfile.TemporaryDirectory(prefix="mw_wc_term_") as td:
            proj = MultiWriterProject(td)
            proj.initialize_new("Binder Order Test", template="empty")
            # Intentionally create Chapter 2 FIRST in items dict, then Chapter 1 SECOND,
            # and order root_item_ids so Chapter 1 precedes Chapter 2 in Binder reading order!
            ch2 = proj.add_item("Chapter 2", item_type="text")
            ch1 = proj.add_item("Chapter 1", item_type="text")
            res_note = proj.add_item("Scratch Research", item_type="research")
            proj.root_item_ids = [ch1.id, ch2.id, res_note.id]

            proj.save_text(ch1.id, "We define Genome-Wide Association Study (GWAS) here.")
            proj.save_text(ch2.id, "Later we re-define Genome-Wide Association Study (GWAS) and use GWAS.")
            proj.save_text(res_note.id, "Research note mentions color and RSRCH and RSRCH.")
            proj.save()
            try:
                rep_default = audit_project_terminology(proj, spelling_standard="en-gb")
                self.assertEqual(rep_default["documents_scanned"], 2)
                self.assertEqual(rep_default["spelling_standard"], "en-GB")
                # Binder order puts ch1 before ch2 -> ZERO used_before_definition!
                self.assertEqual(rep_default["used_before_definition"], [])
                # Research note excluded by default -> zero 'color' or 'RSRCH'
                self.assertEqual(rep_default["spelling_conflicts"], [])
                self.assertEqual(rep_default["undefined_acronyms"], [])
                # Re-expanded GWAS must appear in BOTH report dict AND rendered Markdown!
                self.assertEqual([r["acronym"] for r in rep_default["reexpanded_acronyms"]], ["GWAS"])
                md = format_terminology_report_markdown(rep_default)
                self.assertIn("Redundant Acronym Re-Expansions", md)
                self.assertIn("**GWAS**", md)

                # Explicit include_research=True includes research notes
                rep_with_res = audit_project_terminology(proj, spelling_standard="en-GB", include_research=True)
                self.assertEqual(rep_with_res["documents_scanned"], 3)
                self.assertIn("color", {c["us"] for c in rep_with_res["spelling_conflicts"]})
            finally:
                proj.release_lock()

    def test_readonly_live_phd_thesis_benchmark(self):
        thesis_root = "/home/ywolberg/CNV-Caller-Combiner-phd-thesis/overleaf_thesis_template"
        if not os.path.isdir(thesis_root):
            self.skipTest("PhD thesis directory not present on this host")
        order = (
            sorted(glob.glob(os.path.join(thesis_root, "frontmatter", "*.tex")))
            + sorted(glob.glob(os.path.join(thesis_root, "chapters", "*.tex")))
            + sorted(glob.glob(os.path.join(thesis_root, "appendices", "*.tex")))
        )
        self.assertEqual(len(order), 19)
        docs = [
            (os.path.relpath(p, thesis_root), pathlib.Path(p).read_text(encoding="utf-8"))
            for p in order
        ]

        t0 = time.perf_counter()
        rep = audit_project_terminology(docs, spelling_standard="en-GB")
        elapsed = time.perf_counter() - t0

        self.assertLess(elapsed, 2.0, f"19-file thesis audit exceeded 2.0s budget: {elapsed:.3f}s")
        flagged_us = {c["us"] for c in rep["spelling_conflicts"]}
        self.assertNotIn("color", flagged_us, "False 'color' LaTeX command violations detected")
        self.assertNotIn("center", flagged_us, "False 'center' LaTeX env violations detected")
        undef = {u["acronym"] for u in rep["undefined_acronyms"]}
        for must_not_flag in ("ABA", "ACTIVE", "ALL", "TABLE", "FIGURE", "ACMG", "AFR", "BAM", "CNV", "ES", "ML", "SV", "QC", "GRCh38", "1KGP"):
            self.assertNotIn(must_not_flag, undef)
        self.assertEqual(rep["used_before_definition"], [])


class TestWaveCTypstBeamerQuarto(unittest.TestCase):
    """P0 #20 regression tests for Typst, Beamer escaping, Reveal.js XSS hardening & hints."""

    def test_typst_table_syntax_email_escaping_and_conditional_bibliography(self):
        md_no_cites = (
            "# Contact\n\n"
            "Email user@wits.ac.za or reach support@example.org for access.\n\n"
            "- List contact: admin@wits.ac.za\n\n"
            "| Metric | Value |\n"
            "| --- | --- |\n"
            "| Recall | 0.96 |\n"
        )
        typ = TypstExporter.convert_markdown_to_typst(md_no_cites, title="Guide", author="user@wits.ac.za")
        # Valid Typst code mode: #figure( table(...) ), NEVER #table(
        self.assertIn("#figure(\n  table(", typ)
        self.assertNotIn("#table(", typ)
        # All prose emails escaped as \@ and NO spurious #bibliography injected
        self.assertIn(r"user\@wits.ac.za", typ)
        self.assertIn(r"support\@example.org", typ)
        self.assertIn(r"admin\@wits.ac.za", typ)
        self.assertNotIn("#bibliography(", typ)

        # Real citations DO emit @key and #bibliography("references.bib")
        md_with_cite = "Email user@wits.ac.za regarding [@smith2020; @doe2021].\n"
        typ_cited = TypstExporter.convert_markdown_to_typst(md_with_cite)
        self.assertIn(r"user\@wits.ac.za", typ_cited)
        self.assertIn("@smith2020 @doe2021", typ_cited)
        self.assertIn('#bibliography("references.bib")', typ_cited)

    def test_typst_math_braces_and_nested_frac_sqrt(self):
        self.assertEqual(_convert_latex_math_to_typst(r"x^{2} + y_{i+1}"), "x^(2) + y_(i+1)")
        self.assertEqual(_convert_latex_math_to_typst(r"\frac{1}{\sqrt{2}}"), "(1) / (sqrt(2))")
        nested = _convert_latex_math_to_typst(r"\frac{x^{2} + 1}{\sqrt[3]{y_{0} + \alpha}}")
        self.assertEqual(nested, "(x^(2) + 1) / (root(3, y_(0) + alpha))")
        self.assertNotIn("{", nested)
        self.assertNotIn("}", nested)

    def test_beamer_escapes_special_chars_on_cited_lines(self):
        line = "95% recall with GATK_gCNV & R&D #1 [@smith2020; @doe_2021]"
        escaped = _latex_escape_inline(line)
        self.assertIn(r"95\%", escaped)
        self.assertIn(r"GATK\_gCNV", escaped)
        self.assertIn(r"\&", escaped)
        self.assertIn(r"\#1", escaped)
        self.assertIn(r"\cite{smith2020, doe_2021}", escaped)

    def test_reveal_html_xss_url_blocking_and_frozen_safe_typst_hint(self):
        xss_md = (
            "## Security Slide\n"
            "- [Evil JS](javascript:alert(1))\n"
            "- [Evil VB](vbscript:msgbox(1))\n"
            "- [Obfuscated](java\tscript:alert(2))\n"
            "- [Data HTML](data:text/html,<script>alert(3)</script>)\n"
            "- ![Evil SVG](data:image/svg+xml,<svg onload=alert(4)>)\n"
            "- ![Evil Img](javascript:alert(5))\n"
            "- [Safe HTTPS](https://example.org/paper)\n"
            "- ![Safe PNG](data:image/png;base64,iVBORw0KGgo=)\n"
        )
        html_out = SlideDeckExporter.export_reveal_html(xss_md, theme="dark")
        low = html_out.lower()
        self.assertNotIn("javascript:", low)
        self.assertNotIn("vbscript:", low)
        self.assertNotIn("data:text/html", low)
        self.assertNotIn("data:image/svg+xml", low)
        self.assertIn('href="https://example.org/paper"', html_out)
        self.assertIn('src="data:image/png;base64,iVBORw0KGgo="', html_out)

        # Frozen-safe missing Typst hint must NOT point users to unpackaged scripts/bundle_tex_engines.py
        with mock.patch.object(TypstExporter, "find_typst_binary", return_value=None):
            res = TypstExporter.compile_typst("/tmp/nonexistent.typ")
            self.assertFalse(res["compiled"])
            self.assertNotIn("bundle_tex_engines.py", res["message"])


class TestWaveCReferenceManager(unittest.TestCase):
    """P0 #20 regression tests for numbered styles, author-date formatting, BibTeX/RIS/Zotero safety & audit."""

    def test_numbered_styles_ieee_nature_vancouver_emit_sequential_numbers(self):
        mgr = ReferenceManager()
        mgr.add(ReferenceItem("alpha2020", title="Paper A", authors=["Alice Alpha"], year="2020", journal="Nature"))
        mgr.add(ReferenceItem("beta2021", title="Paper B", authors=["Bob Beta"], year="2021", journal="Science"))
        mgr.add(ReferenceItem("gamma2022", title="Paper C", authors=["Cara Gamma"], year="2022", journal="Cell"))

        order = ["gamma2022", "alpha2020", "beta2021"]
        for style in ("ieee", "nature", "vancouver"):
            self.assertEqual(mgr.format_citation("gamma2022", style=style, citation_order=order), "[1]")
            self.assertEqual(mgr.format_citation("alpha2020", style=style, citation_order=order), "[2]")
            self.assertEqual(mgr.format_citation("beta2021", style=style, citation_order=order), "[3]")
            self.assertNotIn("gamma2022", mgr.format_citation("gamma2022", style=style, citation_order=order))

        ieee_bib = mgr.generate_bibliography(order, style="ieee")
        ieee_lines = ieee_bib.split("\n\n")
        self.assertTrue(ieee_lines[0].startswith("[1] "))
        self.assertTrue(ieee_lines[1].startswith("[2] "))
        self.assertTrue(ieee_lines[2].startswith("[3] "))
        self.assertIn("Paper C", ieee_lines[0])
        self.assertNotIn("[gamma2022]", ieee_bib)

        for style in ("nature", "vancouver"):
            bib = mgr.generate_bibliography(order, style=style)
            entries = bib.split("\n\n")
            self.assertTrue(entries[0].startswith("1. "), f"{style} entry 1 missing number: {entries[0]}")
            self.assertTrue(entries[1].startswith("2. "), f"{style} entry 2 missing number: {entries[1]}")
            self.assertTrue(entries[2].startswith("3. "), f"{style} entry 3 missing number: {entries[2]}")

    def test_author_date_surnames_multi_author_empty_journal_braces_and_url(self):
        mgr = ReferenceManager()
        mgr.add(ReferenceItem(
            citekey="two2020",
            title="{DNA} Calling in {Africa}",
            authors=["Jane Smith", "John Doe"],
            year="2020",
            journal="",
            url="https://example.org/preprint",
        ))
        mgr.add(ReferenceItem(
            citekey="three2021",
            title="Triple Study",
            authors=["Jane Smith", "John Doe", "Mary Roe"],
            year="2021",
            journal="Bioinformatics",
        ))

        self.assertEqual(mgr.format_citation("two2020", style="apa"), "(Smith & Doe, 2020)")
        self.assertEqual(mgr.format_citation("two2020", style="harvard"), "(Smith and Doe, 2020)")
        self.assertEqual(mgr.format_citation("two2020", style="chicago"), "(Smith and Doe 2020)")
        self.assertEqual(mgr.format_citation("two2020", style="mla"), "(Smith and Doe)")

        self.assertEqual(mgr.format_citation("three2021", style="apa"), "(Smith et al., 2021)")
        self.assertEqual(mgr.format_citation("three2021", style="harvard"), "(Smith et al., 2021)")
        self.assertEqual(mgr.format_citation("three2021", style="chicago"), "(Smith et al. 2021)")
        self.assertEqual(mgr.format_citation("three2021", style="mla"), "(Smith et al.)")

        # Empty journal must NEVER emit broken `**`, `.. `, or `. . `, protective braces stripped, URL included
        for style in ("apa", "ieee", "chicago", "harvard", "nature", "vancouver", "mla"):
            entry = mgr.format_bibliography_entry("two2020", style=style)
            self.assertNotIn("**", entry, f"Broken bold markers in {style}: {entry}")
            self.assertNotIn("..", entry, f"Double period in {style}: {entry}")
            self.assertNotIn(". .", entry, f"Empty period segment in {style}: {entry}")
            self.assertNotIn("{DNA}", entry, f"Raw BibTeX braces leaked in {style}: {entry}")
            self.assertIn("DNA Calling in Africa", entry)
            self.assertIn("https://example.org/preprint", entry)

    def test_bibtex_import_preserves_annotations_expands_strings_and_corporate_authors(self):
        mgr = ReferenceManager()
        mgr.add(ReferenceItem(
            citekey="smith2020",
            title="Original Paper",
            authors=["Smith, Jane"],
            year="2020",
            notes="Critical supervisor note",
            tags=["chapter1", "validated"],
            pdf_path="/papers/smith2020.pdf",
        ))

        # 1. Re-importing same work preserves user notes, tags, pdf_path
        bib_same = """
        @article{smith2020,
          author = {Smith, Jane},
          title = {Original Paper},
          journal = {Nature},
          year = {2020},
          pages = {10--20}
        }
        """
        mgr.import_bibtex(bib_same)
        kept = mgr.get("smith2020")
        self.assertEqual(kept.notes, "Critical supervisor note")
        self.assertIn("chapter1", kept.tags)
        self.assertEqual(kept.pdf_path, "/papers/smith2020.pdf")
        self.assertEqual(kept.pages, "10--20")

        # 2. Importing a DIFFERENT work colliding on smith2020 allocates unique key & keeps original intact
        bib_collision = """
        @string{nat = "Nature Genetics"}
        @article{smith2020,
          author = {{National Institute of Health and Welfare}},
          title = {Different Cohort Report on {DNA} Sequencing},
          journal = nat,
          year = 2020,
          abstract = {Detailed summary with balanced {CNV} braces.}
        }
        """
        mgr.import_bibtex(bib_collision)
        self.assertEqual(mgr.get("smith2020").title, "Original Paper")
        self.assertEqual(mgr.get("smith2020").notes, "Critical supervisor note")

        new_item = mgr.get("smith2020a")
        self.assertIsNotNone(new_item)
        self.assertEqual(new_item.journal, "Nature Genetics")
        self.assertEqual(new_item.authors, ["National Institute of Health and Welfare"])
        self.assertIn("National Institute of Health and Welfare", mgr.format_citation("smith2020a", style="apa"))

    def test_to_bibtex_preserves_abstract_escapes_unbalanced_braces_and_maps_types(self):
        item = ReferenceItem(
            citekey="csl2025",
            entry_type="article-journal",
            title="Broken {brace and } test",
            authors=["Doe, Jane"],
            year="2025",
            journal="Genome Med",
            abstract="Abstract text preserved in BibTeX.",
        )
        bib = item.to_bibtex()
        self.assertTrue(bib.startswith("@article{csl2025,"))
        self.assertIn("abstract = {Abstract text preserved in BibTeX.}", bib)
        # Re-parsing emitted BibTeX must succeed cleanly with balanced braces
        parsed = ReferenceManager._parse_bibtex_fallback(bib)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0][1], "csl2025")
        self.assertEqual(parsed[0][2]["abstract"], "Abstract text preserved in BibTeX.")

        conf_item = ReferenceItem(citekey="zot2025", entry_type="conferencePaper", title="Talk")
        self.assertTrue(conf_item.to_bibtex().startswith("@inproceedings{zot2025,"))

    def test_import_ris_bom_multiline_types_and_editors(self):
        ris_text = (
            "\ufeffTY  - CONF\n"
            "TI  - Scalable Exome CNV Calling\n"
            "  Across African Cohorts\n"
            "AU  - Wolberg, Yonatan\n"
            "A2  - Lombard, Zane\n"
            "ED  - Hazelhurst, Scott\n"
            "T2  - Proceedings of ISMB\n"
            "PB  - Oxford Press\n"
            "PY  - 2026\n"
            "AB  - First line of abstract\n"
            "  second line continued cleanly.\n"
            "ER  -\n"
            "TY  - THES\n"
            "TI  - Doctoral Dissertation\n"
            "AU  - Student, A.\n"
            "PY  - 2027\n"
            "ER  -\n"
            "TY  - RPRT\n"
            "TI  - Technical Benchmark Report\n"
            "AU  - Group, B.\n"
            "PY  - 2025\n"
            "ER  -\n"
        )
        mgr = ReferenceManager()
        cnt = mgr.import_ris(ris_text)
        self.assertEqual(cnt, 3)

        conf = mgr.get("wolberg2026")
        self.assertIsNotNone(conf)
        self.assertEqual(conf.entry_type, "inproceedings")
        self.assertEqual(conf.title, "Scalable Exome CNV Calling Across African Cohorts")
        self.assertEqual(conf.authors, ["Wolberg, Yonatan"])
        self.assertEqual(conf.editors, ["Lombard, Zane", "Hazelhurst, Scott"])
        self.assertEqual(conf.booktitle, "Proceedings of ISMB")
        self.assertEqual(conf.publisher, "Oxford Press")
        self.assertIn("second line continued cleanly.", conf.abstract)

        thes = mgr.get("student2027")
        self.assertEqual(thes.entry_type, "phdthesis")
        rprt = mgr.get("group2025")
        self.assertEqual(rprt.entry_type, "techreport")

    def test_import_zotero_sqlite_booktitle_publisher_conference_and_creator_separation(self):
        with tempfile.TemporaryDirectory(prefix="mw_wc_zot_") as td:
            db_path = os.path.join(td, "zotero.sqlite")
            conn = sqlite3.connect(db_path)
            c = conn.cursor()
            c.execute("CREATE TABLE itemTypes (itemTypeID INT, typeName TEXT)")
            c.execute("INSERT INTO itemTypes VALUES (1, 'conferencePaper')")
            c.execute("CREATE TABLE items (itemID INT, itemTypeID INT, key TEXT)")
            c.execute("INSERT INTO items VALUES (1, 1, 'CONF001')")
            c.execute("CREATE TABLE fields (fieldID INT, fieldName TEXT)")
            c.executemany(
                "INSERT INTO fields VALUES (?, ?)",
                [(1, "title"), (2, "date"), (3, "conferenceName"), (4, "publisher")],
            )
            c.execute("CREATE TABLE itemDataValues (valueID INT, value TEXT)")
            c.executemany(
                "INSERT INTO itemDataValues VALUES (?, ?)",
                [(1, "Pangenome Exomes"), (2, "2026"), (3, "ASHG Annual Meeting"), (4, "Cell Press")],
            )
            c.execute("CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT)")
            c.executemany("INSERT INTO itemData VALUES (1, ?, ?)", [(1, 1), (2, 2), (3, 3), (4, 4)])
            c.execute("CREATE TABLE creatorTypes (creatorTypeID INT, creatorType TEXT)")
            c.executemany("INSERT INTO creatorTypes VALUES (?, ?)", [(1, "author"), (2, "editor"), (3, "translator")])
            c.execute("CREATE TABLE creatorData (creatorID INT, lastName TEXT, firstName TEXT)")
            c.executemany(
                "INSERT INTO creatorData VALUES (?, ?, ?)",
                [(10, "Primary", "Alice"), (11, "ChiefEd", "Bob"), (12, "Trans", "Cara")],
            )
            c.execute("CREATE TABLE itemCreators (itemID INT, creatorID INT, creatorTypeID INT, orderIndex INT)")
            c.executemany("INSERT INTO itemCreators VALUES (1, ?, ?, ?)", [(10, 1, 0), (11, 2, 1), (12, 3, 2)])
            conn.commit()
            conn.close()

            mgr = ReferenceManager()
            self.assertEqual(mgr.import_zotero_sqlite(db_path), 1)
            item = next(iter(mgr.all_items()))
            self.assertEqual(item.entry_type, "inproceedings")
            self.assertEqual(item.booktitle, "ASHG Annual Meeting")
            self.assertEqual(item.publisher, "Cell Press")
            self.assertEqual(item.authors, ["Primary, Alice"])
            self.assertEqual(item.editors, ["ChiefEd, Bob"])

    def test_extract_citations_strips_inline_comments_verbatim_and_isbn10_digit_ending(self):
        tex = (
            "Valid 95\\% recall \\cite{real2025} % \\cite{inlineCommented}\n"
            "Line break \\\\% \\cite{commentAfterDoubleBackslash}\n"
            "\\begin{verbatim}\n\\cite{verbKey}\n\\end{verbatim}\n"
            "\\begin{lstlisting}\n\\parencite{lstKey}\n\\end{lstlisting}\n"
            "Inline \\verb|\\cite{inlineVerb}| and [@pandocReal].\n"
        )
        keys = extract_citation_keys_from_text(tex)
        self.assertEqual(sorted(keys), ["pandocReal", "real2025"])

        # Valid unhyphenated 10-digit ISBN ending in a digit (K&R C)
        self.assertEqual(classify_identifier("0131103628"), ("isbn", "0131103628"))


class TestWaveCEpub3AndFountain(unittest.TestCase):
    """P1 regression tests for EPUB 3 XML safety, tables/images/covers, and Fountain 1.1 fidelity."""

    def test_epub_inline_md_overlapping_emphasis_valid_xml_strong_italic_images_citations(self):
        cases = [
            "__under *ital__ end*",
            "**bold _ital** end_",
            "***triple** tail*",
            "Unclosed **bold and _italic",
            "Regular __strong__ and _italic_ with snake_case_id and [@smith2020; @doe2021].",
            "Inline image ![Plot](fig1.png) and link [**bold** site](https://example.org).",
        ]
        for raw in cases:
            rendered = _inline_md_to_xhtml(raw)
            # Every rendered fragment MUST parse as strictly well-formed XML
            ET.fromstring(f"<p>{rendered}</p>".encode("utf-8"))

        self.assertEqual(_inline_md_to_xhtml("__bold__"), "<strong>bold</strong>")
        self.assertEqual(_inline_md_to_xhtml("_italic_"), "<em>italic</em>")
        self.assertEqual(_inline_md_to_xhtml("GATK_gCNV_v2"), "GATK_gCNV_v2")
        self.assertIn('class="citation">[smith2020; doe2021]</span>', _inline_md_to_xhtml("[@smith2020; @doe2021]"))

    def test_epub_dropcap_link_tables_local_images_jpeg_cover_and_empty_book(self):
        with tempfile.TemporaryDirectory(prefix="mw_wc_epub_") as td:
            png_path = os.path.join(td, "chart.png")
            with open(png_path, "wb") as fh:
                fh.write(_generate_minimal_cover_png(32, 32))

            fake_jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
            jpg_cover_path = os.path.join(td, "cover.jpg")
            with open(jpg_cover_path, "wb") as fh:
                fh.write(fake_jpeg_bytes)

            md_ch = (
                "[See Study](https://example.org/study) for full details on __rare__ _variants_.\n\n"
                "| Caller | Recall |\n"
                "| --- | --- |\n"
                "| Ensemble | 0.96 |\n\n"
                "![Benchmark Chart](chart.png)\n"
            )
            epub_path = os.path.join(td, "study.epub")
            Epub3Exporter.export_epub(
                [{"title": "Results", "content": md_ch}],
                epub_path,
                title="Exome Monograph",
                author="Y. Wolberg",
                drop_caps=True,
                cover_png=jpg_cover_path,
                asset_base_dir=td,
            )

            # Verify zero temp residue from atomic write
            self.assertEqual([f for f in os.listdir(td) if ".tmp_" in f], [])

            with zipfile.ZipFile(epub_path, "r") as zf:
                infos = zf.infolist()
                self.assertEqual(infos[0].filename, "mimetype")
                self.assertEqual(infos[0].compress_type, zipfile.ZIP_STORED)

                names = set(zf.namelist())
                self.assertIn("OEBPS/images/cover.jpg", names)
                self.assertIn("OEBPS/images/img_001.png", names)

                # Strict XML well-formedness across every XML/XHTML/OPF/NCX file
                for m in names:
                    if m.endswith((".xml", ".opf", ".xhtml", ".ncx")):
                        ET.fromstring(zf.read(m))

                opf = zf.read("OEBPS/content.opf").decode("utf-8")
                self.assertIn('href="images/cover.jpg" media-type="image/jpeg"', opf)
                self.assertIn('href="images/img_001.png" media-type="image/png"', opf)

                ch1 = zf.read("OEBPS/chapter_001.xhtml").decode("utf-8")
                # Drop cap must NOT tear apart leading Markdown link
                self.assertIn('<a href="https://example.org/study"><span class="dropcap">S</span>ee Study</a>', ch1)
                self.assertIn("<strong>rare</strong>", ch1)
                self.assertIn("<em>variants</em>", ch1)
                self.assertIn('<table class="epub-table">', ch1)
                self.assertIn("<thead>", ch1)
                self.assertIn("<tbody>", ch1)
                self.assertIn('src="images/img_001.png"', ch1)

            # Empty chapters=[] with frontmatter disabled must NOT raise IndexError
            empty_epub = os.path.join(td, "empty.epub")
            Epub3Exporter.export_epub(
                [],
                empty_epub,
                title="Empty Shell",
                frontmatter={"title_page": False, "copyright": False},
            )
            with zipfile.ZipFile(empty_epub, "r") as zf:
                for m in zf.namelist():
                    if m.endswith((".xml", ".opf", ".xhtml", ".ncx")):
                        ET.fromstring(zf.read(m))

    def test_fountain_fade_in_cut_to_forced_case_double_space_and_atomic_pdf(self):
        script = (
            "FADE IN:\n\n"
            "INT. COFFEE SHOP - DAY\n\n"
            "Rain streaks the glass.\n\n"
            "@McCLANE\n"
            "First paragraph of speech.\n"
            "  \n"
            "Second paragraph kept inside dialogue.\n\n"
            "CUT TO:\n"
        )
        doc = FountainParser.parse(script)
        # FADE IN: must NOT be swallowed into a blank Title Page!
        self.assertEqual(doc.title_page, {})
        self.assertEqual(doc.elements[0].type, "transition")
        self.assertEqual(doc.elements[0].text, "FADE IN:")

        chars = [e for e in doc.elements if e.type == "character"]
        self.assertEqual(len(chars), 1)
        self.assertEqual(chars[0].text, "McCLANE")
        self.assertTrue(chars[0].preserve_case)

        dialogues = [e for e in doc.elements if e.type == "dialogue"]
        self.assertEqual(len(dialogues), 1)
        self.assertIn("First paragraph of speech.", dialogues[0].text)
        self.assertIn("Second paragraph kept inside dialogue.", dialogues[0].text)

        # Also test script beginning with CUT TO:
        doc_cut = FountainParser.parse("CUT TO:\n\nEXT. STREET - NIGHT\n\nEmpty road.\n")
        self.assertEqual(doc_cut.title_page, {})
        self.assertEqual(doc_cut.elements[0].type, "transition")
        self.assertEqual(doc_cut.elements[0].text, "CUT TO:")

        # HTML preserves forced case
        html_out = FountainExporter.export_html(doc)
        self.assertIn("preserve-case", html_out)
        self.assertIn("McCLANE", html_out)

        # PDF has NO blank Page 1, contains FADE IN: and forced-case McCLANE, written atomically
        with tempfile.TemporaryDirectory(prefix="mw_wc_fnt_") as td:
            pdf_path = os.path.join(td, "script.pdf")
            FountainExporter.export_screenplay_pdf(doc, pdf_path, include_title_page=True)
            self.assertEqual([f for f in os.listdir(td) if ".tmp_" in f], [])
            reader = PdfReader(pdf_path)
            self.assertEqual(len(reader.pages), 1, "Expected 1 script page with zero blank title page")
            page_txt = reader.pages[0].extract_text() or ""
            norm_page_txt = re.sub(r"\s+", " ", page_txt)
            self.assertIn("FADE IN:", norm_page_txt)
            self.assertIn("McCLANE", norm_page_txt)
            self.assertNotIn("MCCLANE", norm_page_txt)
            self.assertIn("Second paragraph kept inside dialogue.", norm_page_txt)


if __name__ == "__main__":
    unittest.main()
