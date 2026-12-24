"""
Comprehensive Parity Test Suite for:
1. Project-Wide Margin Comments & Track Changes (`multi_writer.core.review_comments`)
2. Hemingway / ProWritingAid / Vale Readability & Style-Rule Linter (`multi_writer.analysis.readability_linter`)
3. Live Inline Spellcheck Engine (`multi_writer.editors.spellcheck`)
4. Markdown Studio Pro Upgrades (`multi_writer.editors.markdown_editor`)
5. Overleaf LaTeX Studio Pro Upgrades (`multi_writer.editors.latex_editor`)

100% compatible with BOTH headless Linux CI (`PYQT_AVAILABLE=False`) and real-Qt6/PySide6 runners.
"""

import gzip
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.core.review_comments import (
    ReviewComment,
    ReviewManager,
    TrackChange,
)
from tests.qt_test_helpers import move_editor_cursor_to_end
from multi_writer.analysis.readability_linter import (
    HIGHLIGHT_COLORS,
    ReadabilityStyleLinter,
)
from multi_writer.editors.spellcheck import (
    OfflineSpellChecker,
    SpellCheckHighlighter,
)
from multi_writer.editors.markdown_editor import (
    SLASH_COMMANDS,
    OverleafMarkdownEditor,
    build_environment_snippet,
    compute_focus_span,
    discover_project_images,
    expand_slash_command,
    get_completion_candidates,
    get_slash_command_candidates,
    PYQT_AVAILABLE as MD_PYQT_AVAILABLE,
)
from multi_writer.editors.latex_editor import (
    OfflinePDFCompiler,
    OverleafLaTeXEditor,
    flatten_tex_project_tree,
    parse_synctex_mapping,
    parse_tex_project_tree,
    render_pdf_page_image,
    synctex_page_to_source,
    synctex_source_to_page,
)


_QT_APP = None


def _ensure_qt_app_if_available():
    global _QT_APP
    if MD_PYQT_AVAILABLE:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication  # type: ignore
        except ImportError:
            from PyQt6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        _QT_APP = app
        return app
    return None


class TestReviewCommentsAndTrackChanges(unittest.TestCase):
    """Verify ReviewComment, TrackChange, atomic ReviewManager persistence, LaTeX & OOXML exports."""

    def test_validation_and_roundtrip_persistence(self):
        with self.assertRaises(ValueError):
            TrackChange(id="x", doc_id="ch1", change_type="replace", text="bad")
        with self.assertRaises(ValueError):
            TrackChange(id="x", doc_id="ch1", change_type="ins", text="ok", status="unknown")

        with tempfile.TemporaryDirectory() as tmpdir:
            mgr = ReviewManager(tmpdir)
            c1 = mgr.add_comment(
                doc_id="ch1",
                author="Zane Lombard",
                text="Clarify cohort inclusion criteria & threshold (p < 0.05).",
                quote="cohort inclusion criteria",
                line_no=14,
            )
            c2 = mgr.add_comment(
                doc_id="ch2",
                author="Scott Hazelhurst",
                text="Check HPC runtime numbers.",
                quote="SLURM walltime",
                line_no=8,
            )
            reply = mgr.add_reply(c1.id, author="Yonatan Wolberg", text="Updated in Table 4.2.")
            self.assertIsNotNone(reply)
            self.assertEqual(len(mgr.get_comment(c1.id).replies), 1)

            mgr.resolve_comment(c2.id, True)
            self.assertTrue(mgr.get_comment(c2.id).resolved)

            chg_ins = mgr.record_change("ch1", "ins", "calibrated CatBoost score", author="Yonatan", line_no=15)
            chg_del = mgr.record_change("ch1", "del", "raw uncalibrated score", author="Yonatan", line_no=15)
            chg_rej = mgr.record_change("ch1", "ins", "discarded draft text", author="Yonatan", line_no=16)

            mgr.accept_change(chg_ins.id)
            mgr.reject_change(chg_rej.id)
            self.assertEqual(mgr.get_change(chg_ins.id).status, "accepted")
            self.assertEqual(mgr.get_change(chg_del.id).status, "pending")
            self.assertEqual(mgr.get_change(chg_rej.id).status, "rejected")

            # Verify atomic JSON file persisted & reloads cleanly
            self.assertTrue(os.path.isfile(os.path.join(tmpdir, "review_comments.json")))
            reloaded = ReviewManager(tmpdir)
            self.assertEqual(len(reloaded.list_comments()), 2)
            self.assertEqual(len(reloaded.list_comments(doc_id="ch1")), 1)
            self.assertEqual(len(reloaded.list_comments(include_resolved=False)), 1)
            self.assertEqual(reloaded.get_comment(c1.id).replies[0]["author"], "Yonatan Wolberg")
            self.assertEqual(len(reloaded.list_changes(doc_id="ch1")), 3)
            self.assertEqual(len(reloaded.list_changes(doc_id="ch1", status="accepted")), 1)

            # LaTeX annotations export (\todo{}, \added{}, \deleted{})
            latex_out = reloaded.export_latex_annotations("ch1")
            self.assertIn(r"\todo{", latex_out)
            self.assertIn(r"\added{calibrated CatBoost score}", latex_out)
            self.assertIn(r"\deleted{raw uncalibrated score}", latex_out)
            self.assertNotIn("discarded draft text", latex_out)  # rejected change excluded
            self.assertIn(r"\&", latex_out)  # '&' safely escaped for LaTeX

            # Valid ISO/IEC 29500 OOXML word/comments.xml export
            # Add a hostile control char to verify XML sanitization
            reloaded.add_comment("ch1", author="Reviewer\x00One", text="Fix\x07typo", line_no=22)
            xml_str = reloaded.export_ooxml_comments_xml("ch1")
            self.assertIn("<?xml version=", xml_str)
            root = ET.fromstring(xml_str)
            w_ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            self.assertEqual(root.tag, f"{w_ns}comments")
            comment_nodes = root.findall(f"{w_ns}comment")
            self.assertEqual(len(comment_nodes), 2)
            # Sequential integer w:id per ST_DecimalNumber
            self.assertEqual([el.attrib[f"{w_ns}id"] for el in comment_nodes], ["0", "1"])
            self.assertEqual(comment_nodes[0].attrib[f"{w_ns}initials"], "ZL")
            text_blob = "".join(t.text or "" for t in comment_nodes[0].iter(f"{w_ns}t"))
            self.assertIn("cohort inclusion criteria", text_blob)
            self.assertIn("Updated in Table 4.2.", text_blob)


class TestReadabilityStyleLinter(unittest.TestCase):
    """Verify Hemingway/ProWritingAid/Vale linter categories, spelling locks, acronyms, and style_rules.json."""

    def test_all_eight_categories_and_exact_spans(self):
        # Construct prose hitting every category cleanly:
        # 1. Hard sentence (27 words)
        hard_sent = (
            "The multi-caller benchmark compares sensitivity across diverse genomic regions "
            "while tracking memory consumption, runtime scaling, and breakpoint concordance "
            "across several distinct capture kits used in clinical practice."
        )
        # 2. Very hard sentence (40 words)
        very_hard_sent = (
            "Although individual callers show moderate accuracy on large deletions, combining "
            "multiple orthogonal algorithms with careful calibration produces substantially better "
            "precision across heterogeneous cohorts when researchers evaluate rare variants across "
            "both autosomal and sex chromosomes under stringent quality control filters during routine clinical screening."
        )
        # 3. Passive voice + adverb + nominalisation + cliché/filler + US spelling under en-GB lock + undefined acronym
        prose_block = (
            "The pipeline was rapidly executed in order to analyze color and optimize modeling performance.\n"
            "Our implementation of CNV filtering shows strong results, while she was tired and only early."
        )
        full_text = f"{hard_sent}\n\n{very_hard_sent}\n\n{prose_block}"

        linter = ReadabilityStyleLinter()
        report = linter.analyze_text(full_text, spelling_standard="en-GB")

        # Readability stats present & bounded
        self.assertGreater(report["words"], 75)
        self.assertGreaterEqual(report["sentences"], 4)
        self.assertGreaterEqual(report["paragraphs"], 3)
        self.assertTrue(0.0 <= report["flesch_reading_ease"] <= 100.0)
        self.assertGreater(report["flesch_kincaid_grade"], 0.0)
        self.assertGreater(report["gunning_fog"], 0.0)

        highlights = report["highlights"]
        cats = {h["category"] for h in highlights}
        expected_cats = {
            "hard_sentence",
            "very_hard_sentence",
            "passive_voice",
            "adverb",
            "nominalisation",
            "cliche_or_filler",
            "spelling_mismatch",
            "undefined_acronym",
        }
        self.assertTrue(expected_cats.issubset(cats), f"Missing categories: {expected_cats - cats}")

        # Verify every highlight has exact slice coordinates and 1-based line_no
        for h in highlights:
            self.assertIn("start", h)
            self.assertIn("end", h)
            self.assertIn("line_no", h)
            self.assertIn("excerpt", h)
            self.assertIn("suggestion", h)
            self.assertGreater(h["end"], h["start"])
            self.assertGreaterEqual(h["line_no"], 1)
            sliced = full_text[h["start"]:h["end"]].strip()
            self.assertTrue(sliced.startswith(h["excerpt"][:30]))

        # Non-passive predicate adjective ("was tired") and non-adverb -ly ("only", "early") must NOT be flagged
        passive_excerpts = [h["excerpt"].lower() for h in highlights if h["category"] == "passive_voice"]
        self.assertFalse(any("tired" in e for e in passive_excerpts))
        adverb_excerpts = {h["excerpt"].lower() for h in highlights if h["category"] == "adverb"}
        self.assertIn("rapidly", adverb_excerpts)
        self.assertNotIn("only", adverb_excerpts)
        self.assertNotIn("early", adverb_excerpts)

        # en-GB spelling mismatches
        spell_map = {h["excerpt"].lower(): h["suggestion"] for h in highlights if h["category"] == "spelling_mismatch"}
        self.assertIn("analyze", spell_map)
        self.assertIn("analyse", spell_map["analyze"])
        self.assertIn("color", spell_map)
        self.assertIn("colour", spell_map["color"])
        self.assertIn("optimize", spell_map)
        self.assertIn("optimise", spell_map["optimize"])

    def test_en_us_spelling_lock_and_acronym_definition_rules(self):
        linter = ReadabilityStyleLinter()

        # en-US lock flags British spellings
        us_report = linter.analyze_text("We analyse colour and optimise paediatric cohorts.", spelling_standard="en-US")
        us_flags = {h["excerpt"].lower(): h["suggestion"] for h in us_report["highlights"] if h["category"] == "spelling_mismatch"}
        self.assertIn("analyse", us_flags)
        self.assertIn("analyze", us_flags["analyse"])
        self.assertIn("colour", us_flags)
        self.assertIn("color", us_flags["colour"])
        self.assertIn("paediatric", us_flags)
        self.assertIn("pediatric", us_flags["paediatric"])

        # Acronym defined BEFORE use -> NOT flagged
        defined_text = "Copy Number Variation (CNV) affects phenotypes. Subsequent CNV counts confirm this."
        rep_def = linter.analyze_text(defined_text)
        undef_def = [h for h in rep_def["highlights"] if h["category"] == "undefined_acronym"]
        self.assertEqual(undef_def, [])

        # Acronym used BEFORE later definition -> FLAGGED at first occurrence
        early_use = "We detected CNV signals first. Later we define Copy Number Variation (CNV)."
        rep_early = linter.analyze_text(early_use)
        undef_early = [h for h in rep_early["highlights"] if h["category"] == "undefined_acronym"]
        self.assertEqual(len(undef_early), 1)
        self.assertEqual(undef_early[0]["excerpt"], "CNV")

        # Acronym defined earlier in full_project_text -> NOT flagged in chapter
        proj_corpus = "Chapter 1 introduces Copy Number Variation (CNV) thoroughly.\n\nChapter 2 evaluates CNV precision."
        rep_proj = linter.analyze_text("Chapter 2 evaluates CNV precision.", full_project_text=proj_corpus)
        undef_proj = [h for h in rep_proj["highlights"] if h["category"] == "undefined_acronym"]
        self.assertEqual(undef_proj, [])

        # Non-expansion parenthetical "We studied (CNV)" must NOT suppress undefined_acronym!
        fake_def = "We studied (CNV) across samples."
        rep_fake = linter.analyze_text(fake_def)
        self.assertTrue(any(h["category"] == "undefined_acronym" and h["excerpt"] == "CNV" for h in rep_fake["highlights"]))

    def test_project_custom_style_rules_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            rules = {
                "spelling_lock": "en-US",
                "preferred_terms": {"WES": "ES", "hardware pipeline": "commercial pipeline"},
                "banned_words": ["synergistic"],
                "ignored_acronyms": ["CNV", "GATK"],
            }
            ReadabilityStyleLinter.save_project_rules(tmpdir, rules)
            linter = ReadabilityStyleLinter(project_root=tmpdir)
            text = "We analyse CNV and GATK with a synergistic WES hardware pipeline."
            rep = linter.analyze_text(text)

            self.assertEqual(rep["spelling_standard"], "en-US")
            cats = [(h["category"], h["excerpt"]) for h in rep["highlights"]]
            self.assertIn(("spelling_mismatch", "analyse"), cats)
            self.assertIn(("cliche_or_filler", "synergistic"), cats)
            self.assertIn(("preferred_term", "WES"), cats)
            self.assertIn(("preferred_term", "hardware pipeline"), cats)
            # CNV and GATK ignored via style_rules.json
            self.assertFalse(any(cat == "undefined_acronym" and exc in ("CNV", "GATK") for cat, exc in cats))


class TestOfflineSpellCheckerAndHighlighter(unittest.TestCase):
    """Verify OfflineSpellChecker suggestions, custom dictionary persistence, markup ignoring, and highlighter."""

    def test_suggestions_custom_dictionary_and_markup_ignoring(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            # Optional external dictionary support
            ext_dict = os.path.join(tmpdir, "extra.dict")
            with open(ext_dict, "w", encoding="utf-8") as fh:
                fh.write("pangenome\nsurjection\n")

            sc = OfflineSpellChecker(
                project_root=tmpdir,
                load_system_dict=False,
                extra_dict_paths=[ext_dict],
            )
            self.assertTrue(sc.is_correct("pangenome"))
            self.assertTrue(sc.is_correct("surjection"))
            self.assertFalse(sc.is_correct("teh"))
            self.assertFalse(sc.is_correct("recieve"))
            self.assertFalse(sc.is_correct("algoritm"))
            self.assertFalse(sc.is_correct("seperate"))

            # Levenshtein 1 & 2 suggestions
            self.assertIn("the", sc.suggest("teh", max_suggestions=5))
            self.assertIn("receive", sc.suggest("recieve", max_suggestions=5))
            self.assertIn("algorithm", sc.suggest("algoritm", max_suggestions=5))
            self.assertIn("separate", sc.suggest("seperate", max_suggestions=5))
            self.assertLessEqual(len(sc.suggest("algoritm", max_suggestions=3)), 3)

            # Project dictionary.txt persistence
            self.assertFalse(sc.is_correct("exomedepth"))
            self.assertTrue(sc.add_word("exomedepth"))
            self.assertTrue(sc.is_correct("exomedepth"))
            self.assertTrue(os.path.isfile(os.path.join(tmpdir, "dictionary.txt")))

            sc_reloaded = OfflineSpellChecker(project_root=tmpdir, load_system_dict=False)
            self.assertTrue(sc_reloaded.is_correct("exomedepth"))

            # Ignore LaTeX commands, math, URLs, [@cite], numbers, acronyms
            sample = (
                "See \\section{Introduction} and \\cite{xyzzynonword2026} with $x_{\\mathrm{qqqq}} = 42$.\n"
                "Visit https://xyzzynonword.example/path and cite [@anotherfakekey2026].\n"
                "GATK and CNV metrics scored 98.4 in teh manuscrpt.\n"
            )
            issues = sc.check_text(sample)
            flagged_words = [it["word"] for it in issues]
            self.assertEqual(flagged_words, ["teh", "manuscrpt"])
            self.assertEqual(issues[0]["line_no"], 3)
            self.assertIn("manuscript", issues[1]["suggestions"])

            # Qt-safe / headless-safe SpellCheckHighlighter
            hl = SpellCheckHighlighter(document=None, spellchecker=sc, enabled=False)
            self.assertFalse(hl.is_enabled())
            hl.set_enabled(True)
            self.assertTrue(hl.is_enabled())
            res = hl.highlightBlock("This has teh speling error.")
            if res is not None:  # headless returns span list
                self.assertTrue(any(w == "teh" for _, _, w in res))


class TestMarkdownStudioProUpgrades(unittest.TestCase):
    """Verify Slash / Commands, Focus Dimming, Readability Overlay, Spellcheck & Margin Comments."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_slash_commands_registry_and_trigger_detection(self):
        expected_cmds = {
            "/table", "/equation", "/figure", "/citation", "/mermaid",
            "/callout", "/todo", "/footnote", "/pagebreak",
        }
        self.assertTrue(expected_cmds.issubset(set(SLASH_COMMANDS.keys())))

        for cmd in expected_cmds:
            md_snip = expand_slash_command(cmd, mode="markdown")
            tex_snip = expand_slash_command(cmd, mode="latex")
            self.assertIsNotNone(md_snip, f"Missing markdown snippet for {cmd}")
            self.assertIsNotNone(tex_snip, f"Missing latex snippet for {cmd}")
            self.assertGreater(len(md_snip.strip()), 0)
            self.assertGreater(len(tex_snip.strip()), 0)

        # Trigger fires at start of line or after space, NOT inside URLs or paths
        pref, matches = get_slash_command_candidates("/tab")
        self.assertEqual(pref, "/tab")
        self.assertEqual(matches, ["/table"])

        pref_all, all_matches = get_slash_command_candidates("Draft note /")
        self.assertEqual(pref_all, "/")
        self.assertEqual(len(all_matches), len(SLASH_COMMANDS))

        self.assertEqual(get_slash_command_candidates("https://example.com/table"), ("", []))
        self.assertEqual(get_slash_command_candidates("figures/table"), ("", []))

    def test_focus_dimming_readability_spellcheck_and_comments_on_markdown_editor(self):
        text = (
            "First sentence here. Second sentence is active right now! Third sentence follows.\n\n"
            "Second paragraph begins with teh spelling typo and analyze."
        )
        # Pure-Python compute_focus_span
        self.assertIsNone(compute_focus_span(text, 25, "off"))
        s_span = compute_focus_span(text, 30, "sentence")
        self.assertIsNotNone(s_span)
        self.assertEqual(text[s_span[0]:s_span[1]], "Second sentence is active right now!")
        p_span = compute_focus_span(text, len(text) - 5, "paragraph")
        self.assertIsNotNone(p_span)
        self.assertIn("Second paragraph begins", text[p_span[0]:p_span[1]])

        with tempfile.TemporaryDirectory() as tmpdir:
            ed = OverleafMarkdownEditor()
            ed.set_project_root(tmpdir, doc_id="chapter_1")
            ed.set_text(text)

            # Focus dimming modes
            self.assertEqual(ed.set_focus_dimming("sentence"), "sentence")
            self.assertEqual(ed.get_focus_dimming(), "sentence")
            self.assertEqual(ed.set_focus_dimming("paragraph"), "paragraph")
            self.assertEqual(ed.set_focus_dimming("off"), "off")
            with self.assertRaises(ValueError):
                ed.set_focus_dimming("invalid_mode")

            # Readability overlay & report
            self.assertTrue(ed.set_readability_overlay(True))
            self.assertTrue(ed.is_readability_overlay_enabled())
            rep = ed.get_readability_report(spelling_standard="en-GB")
            self.assertTrue(any(h["category"] == "spelling_mismatch" and h["excerpt"] == "analyze" for h in rep["highlights"]))

            # Spellcheck toggle & live issues
            self.assertTrue(ed.set_spellcheck_enabled(True))
            self.assertTrue(ed.is_spellcheck_enabled())
            spell_issues = ed.get_spellcheck_issues()
            self.assertTrue(any(it["word"] == "teh" for it in spell_issues))

            # Slash command autocomplete + apply
            ed.set_text("Intro\n/cal")
            move_editor_cursor_to_end(ed)
            cands = ed.trigger_autocomplete()
            self.assertEqual(cands, ["/callout"])
            self.assertTrue(ed.apply_completion("/callout"))
            self.assertIn("[!NOTE]", ed.get_text())

            # Margin comment hook persists to review_comments.json
            cmt = ed.add_margin_comment("Tighten intro paragraph.", author="Reviewer A", quote="Intro", line_no=1)
            self.assertEqual(cmt.doc_id, "chapter_1")
            mgr = ReviewManager(tmpdir)
            self.assertEqual(len(mgr.list_comments("chapter_1")), 1)


class TestOverleafLaTeXStudioProUpgrades(unittest.TestCase):
    """Verify multi-file TeX tree (cycle/traversal safety), SyncTeX, PDF page render, and full autocomplete."""

    def setUp(self):
        _ensure_qt_app_if_available()

    def test_multifile_tex_tree_recursive_cycle_and_traversal_safety(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            proj_dir = os.path.join(tmpdir, "thesis_proj")
            outside_dir = os.path.join(tmpdir, "secret_outside")
            os.makedirs(os.path.join(proj_dir, "chapters"), exist_ok=True)
            os.makedirs(outside_dir, exist_ok=True)

            secret_file = os.path.join(outside_dir, "secret.tex")
            with open(secret_file, "w", encoding="utf-8") as fh:
                fh.write("TOP SECRET OUTSIDE FILE\n")

            # Symlink pointing outside project directory
            symlink_path = os.path.join(proj_dir, "chapters", "escape_link.tex")
            try:
                os.symlink(secret_file, symlink_path)
                has_symlink = True
            except OSError:
                has_symlink = False

            # Valid chapters with nested include + circular include (ch2 -> ch3 -> ch2)
            with open(os.path.join(proj_dir, "chapters", "intro.tex"), "w", encoding="utf-8") as fh:
                fh.write("\\section{Intro}\n\\input{chapters/background}\n")
            with open(os.path.join(proj_dir, "chapters", "background.tex"), "w", encoding="utf-8") as fh:
                fh.write("\\subsection{Background}\n")
            with open(os.path.join(proj_dir, "chapters", "cycle_a.tex"), "w", encoding="utf-8") as fh:
                fh.write("\\input{chapters/cycle_b}\n")
            with open(os.path.join(proj_dir, "chapters", "cycle_b.tex"), "w", encoding="utf-8") as fh:
                fh.write("\\input{chapters/cycle_a}\n")
            with open(os.path.join(proj_dir, "references.bib"), "w", encoding="utf-8") as fh:
                fh.write("@article{wolberg2026, title={CNV}, year={2026}}\n")
            with open(os.path.join(proj_dir, "extra_refs.bib"), "w", encoding="utf-8") as fh:
                fh.write("@article{smith2025, title={ES}, year={2025}}\n")

            root_tex = (
                "\\documentclass{report}\n"
                "\\addbibresource{references.bib}\n"
                "% \\input{chapters/commented_out}\n"
                "\\begin{document}\n"
                "\\include{chapters/intro}\n"
                "\\input{chapters/cycle_a}\n"
                "\\input{../../secret_outside/secret}\n"
                "\\input{/etc/passwd}\n"
                + ("\\input{chapters/escape_link.tex}\n" if has_symlink else "")
                + "\\bibliography{references, extra_refs}\n"
                "\\end{document}\n"
            )
            with open(os.path.join(proj_dir, "main.tex"), "w", encoding="utf-8") as fh:
                fh.write(root_tex)

            tree = parse_tex_project_tree(root_tex, proj_dir, root_filename="main.tex")
            files = tree["files"]
            self.assertIn("main.tex", files)
            self.assertIn("chapters/intro.tex", files)
            self.assertIn("chapters/background.tex", files)
            self.assertIn("chapters/cycle_a.tex", files)
            self.assertIn("chapters/cycle_b.tex", files)
            self.assertIn("references.bib", files)
            self.assertIn("extra_refs.bib", files)
            # Commented include must NOT appear
            self.assertNotIn("chapters/commented_out.tex", files)
            # Cycle detected safely without RecursionError
            self.assertGreaterEqual(len(tree["cycles"]), 1)
            # Path traversal & absolute path & symlink escape blocked!
            self.assertIn("../../secret_outside/secret", tree["blocked_paths"])
            self.assertIn("/etc/passwd", tree["blocked_paths"])
            if has_symlink:
                self.assertIn("chapters/escape_link.tex", tree["blocked_paths"])
            self.assertFalse(any("secret" in f or "passwd" in f for f in files))

            flat = flatten_tex_project_tree(tree)
            self.assertGreaterEqual(len(flat), 7)

            # OverleafLaTeXEditor file explorer & click-to-open safety
            ed = OverleafLaTeXEditor()
            ed.set_text(root_tex)
            ed.set_project_dir(proj_dir, root_filename="main.tex")
            self.assertTrue(ed.toggle_file_explorer(True))
            self.assertTrue(ed.open_subfile("chapters/intro.tex"))
            self.assertIn("\\section{Intro}", ed.get_text())
            # Traversal open attempt MUST be rejected
            self.assertFalse(ed.open_subfile("../../secret_outside/secret.tex"))

    def test_synctex_parser_gz_and_plain_and_pdf_page_rendering(self):
        sample_synctex = (
            "SyncTeX Version:1\n"
            "Input:1:/tmp/proj/./main.tex\n"
            "Input:2:/tmp/proj/chapters/methods.tex\n"
            "Output:pdf\n"
            "Content:\n"
            "{1\n"
            "h1,12:100,200:300,400,0\n"
            "v1,18:100,250:300,400,0\n"
            "}1\n"
            "{2\n"
            "h2,45:100,200:300,400,0\n"
            "x2,52:100,300\n"
            "}2\n"
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            gz_path = os.path.join(tmpdir, "doc.synctex.gz")
            with gzip.open(gz_path, "wt", encoding="utf-8") as fh:
                fh.write(sample_synctex)

            raw_path = os.path.join(tmpdir, "doc.synctex")
            with open(raw_path, "w", encoding="utf-8") as fh:
                fh.write(sample_synctex)

            for path in (gz_path, raw_path):
                mapping = parse_synctex_mapping(path)
                self.assertEqual(mapping["pages"], [1, 2])
                self.assertEqual(synctex_source_to_page(mapping, "main.tex", 12), 1)
                self.assertEqual(synctex_source_to_page(mapping, "methods.tex", 45), 2)
                # Nearest line fallback
                self.assertEqual(synctex_source_to_page(mapping, "methods.tex", 47), 2)
                self.assertEqual(synctex_page_to_source(mapping, 1), ("/tmp/proj/main.tex", 12))
                self.assertEqual(synctex_page_to_source(mapping, 2), ("/tmp/proj/chapters/methods.tex", 45))

            # Fallback status when PDF missing
            missing_res = render_pdf_page_image(os.path.join(tmpdir, "missing.pdf"), 1)
            self.assertFalse(missing_res["success"])
            self.assertEqual(missing_res["renderer"], "none")

            # Fallback status when pdftoppm and gs are unavailable
            dummy_pdf = os.path.join(tmpdir, "dummy.pdf")
            with open(dummy_pdf, "wb") as fh:
                fh.write(b"%PDF-1.4\n%%EOF\n")
            with mock.patch("multi_writer.editors.latex_editor.shutil.which", return_value=None):
                no_tool_res = render_pdf_page_image(dummy_pdf, 1)
                self.assertFalse(no_tool_res["success"])
                self.assertEqual(no_tool_res["renderer"], "none")

            # Preview mode toggle & SyncTeX cursor jump inside OverleafLaTeXEditor
            ed = OverleafLaTeXEditor()
            self.assertEqual(ed.get_preview_pane_mode(), "html")
            self.assertEqual(ed.set_preview_pane_mode("log"), "log")
            self.assertEqual(ed.set_preview_pane_mode("pdf"), "pdf")
            ed.set_compiled_artifacts(pdf_path=None, log_text="Sample TeX log line 1", synctex_path=gz_path)
            self.assertEqual(ed._last_compile_log, "Sample TeX log line 1")
            with self.assertRaises(ValueError):
                ed.set_preview_pane_mode("invalid")

            # If local pdflatex + (pdftoppm or gs) exist on host, verify real end-to-end compile + SyncTeX + PNG render!
            if shutil.which("pdflatex") and (shutil.which("pdftoppm") or shutil.which("gs")):
                tex_doc = (
                    "\\documentclass{article}\n"
                    "\\begin{document}\n"
                    "Hello SyncTeX World.\n"
                    "\\end{document}\n"
                )
                comp = OfflinePDFCompiler.compile(tex_doc, engine="pdflatex", output_dir=tmpdir, job_name="real_test")
                self.assertTrue(comp.success, f"pdflatex compile failed: {comp.log}")
                self.assertIsNotNone(comp.pdf_path)
                self.assertTrue(os.path.isfile(comp.pdf_path))
                if comp.synctex_path:
                    real_map = parse_synctex_mapping(comp.synctex_path)
                    self.assertIn(1, real_map["pages"])
                img_res = render_pdf_page_image(comp.pdf_path, 1, output_dir=tmpdir, dpi=96)
                self.assertTrue(img_res["success"], f"PDF render failed: {img_res}")
                self.assertTrue(os.path.isfile(img_res["image_path"]))
                self.assertGreater(os.path.getsize(img_res["image_path"]), 100)

    def test_full_latex_autocomplete_environments_commands_images_and_slash(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            os.makedirs(os.path.join(tmpdir, "assets"), exist_ok=True)
            os.makedirs(os.path.join(tmpdir, "figures"), exist_ok=True)
            with open(os.path.join(tmpdir, "assets", "workflow_arch.svg"), "w", encoding="utf-8") as fh:
                fh.write("<svg></svg>")
            with open(os.path.join(tmpdir, "figures", "roc_curve.png"), "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\n")
            with open(os.path.join(tmpdir, "figures", "notes.txt"), "w", encoding="utf-8") as fh:
                fh.write("not an image")

            # 1. discover_project_images finds assets/ and figures/ images only
            imgs = discover_project_images(tmpdir)
            self.assertIn("assets/workflow_arch.svg", imgs)
            self.assertIn("figures/roc_curve.png", imgs)
            self.assertFalse(any(p.endswith(".txt") for p in imgs))

            # 2. \begin{...} environment completion + auto-closing \end{...}
            trig, pref, matches = get_completion_candidates("Consider \\begin{equ", {})
            self.assertEqual(trig, "\\begin{")
            self.assertEqual(pref, "equ")
            self.assertIn("equation", matches)
            self.assertIn("equation*", matches)
            self.assertIn("\\end{equation}", build_environment_snippet("equation"))

            # 3. \includegraphics{...} project image completion
            trig_img, pref_img, img_matches = get_completion_candidates(
                "\\includegraphics[width=\\linewidth]{roc",
                {},
                project_dir=tmpdir,
            )
            self.assertEqual(trig_img, "\\includegraphics{")
            self.assertEqual(pref_img, "roc")
            self.assertEqual(img_matches, ["figures/roc_curve.png"])

            # 4. Common LaTeX commands completion
            trig_cmd, pref_cmd, cmd_matches = get_completion_candidates("Next \\sec", {})
            self.assertEqual(trig_cmd, "\\")
            self.assertEqual(pref_cmd, "sec")
            self.assertIn("section", cmd_matches)

            # 5. End-to-end OverleafLaTeXEditor autocomplete, slash commands, readability & spellcheck
            ed = OverleafLaTeXEditor()
            ed.set_project_dir(tmpdir)

            def _set_and_move_end(text: str) -> None:
                ed.set_text(text)
                move_editor_cursor_to_end(ed)

            _set_and_move_end("\\begin{ali")
            env_cands = ed.trigger_autocomplete()
            self.assertIn("align", env_cands)
            self.assertTrue(ed.apply_completion("align"))
            self.assertIn("\\begin{align}", ed.get_text())
            self.assertIn("\\end{align}", ed.get_text())

            _set_and_move_end("\\includegraphics{workflow")
            fig_cands = ed.trigger_autocomplete()
            self.assertIn("assets/workflow_arch.svg", fig_cands)
            self.assertTrue(ed.apply_completion("assets/workflow_arch.svg"))
            self.assertIn("\\includegraphics{assets/workflow_arch.svg}", ed.get_text())

            # Slash command inside LaTeX editor expands to LaTeX markup!
            _set_and_move_end("Section body\n/equ")
            sl_cands = ed.trigger_autocomplete()
            self.assertEqual(sl_cands, ["/equation"])
            self.assertTrue(ed.apply_completion("/equation"))
            self.assertIn("\\begin{equation}", ed.get_text())

            # Readability & Spellcheck toggles inside LaTeX editor
            ed.set_text("\\section{Intro}\nWe analyze teh color of results.")
            self.assertTrue(ed.set_readability_overlay(True))
            rep = ed.get_readability_report(spelling_standard="en-GB")
            self.assertTrue(any(h["category"] == "spelling_mismatch" for h in rep["highlights"]))
            self.assertTrue(ed.set_spellcheck_enabled(True))
            sp = ed.get_spellcheck_issues()
            self.assertTrue(any(it["word"] == "teh" for it in sp))


if __name__ == "__main__":
    unittest.main()
