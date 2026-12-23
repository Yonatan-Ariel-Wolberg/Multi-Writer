"""
Wave D Unified Cross-Editor Template Library & Scrivener Scaffolder Regression Suite
====================================================================================
Verifies:
  1. `TemplateLibrary`: all 35 original MIT document templates across all 5 categories,
     category queries, keyword search, exact ID lookup, and 5-mode `render_for_editor`
     (`markdown`, `latex`, `docx`, `word`, `scrivener`) with 5-way sync compatibility.
  2. `TableTemplateGallery`: all 7 publication table presets (`booktabs_results`,
     `threeparttable_notes`, `longtable_multipage`, `tabularx_fullwidth`,
     `sidewaystable_landscape`, `clinical_table1`, `comparison_matrix`) in LaTeX and Markdown.
  3. `FigureTemplateGallery`: all 7 publication figure presets (`single_figure`,
     `subfigures_1x2`, `subfigures_1x3`, `subfigures_2x2`, `figure_star_twocol`,
     `wrapfigure_inset`, `sidewaysfigure_landscape`) in LaTeX and Markdown.
  4. `MultiWriterProject.initialize_new()`: 100% backwards-compatibility for legacy
     templates (`novel`, `academic`, `empty`, `none`, `blank`) plus full Scrivener
     binder scaffolding across all 35 `TemplateLibrary` IDs preserving Wave A Trash,
     lockfile, overwrite-guard, and binder integrity invariants.
"""

import ast
import os
import re
import shutil
import sys
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.core.project import MultiWriterProject
from multi_writer.core.project_health import run_project_health_check
from multi_writer.core.template_library import (
    DocumentTemplate,
    FigureTemplateGallery,
    TableTemplateGallery,
    TemplateLibrary,
)
from multi_writer.export.epub_fountain import FountainParser
from multi_writer.export.exporter import ManuscriptExporter


EXPECTED_CATEGORIES = [
    "Journals & Academic",
    "Technical Writing & Manuals",
    "Fiction & Screenwriting",
    "Non-Fiction & Books",
    "Professional & Correspondence",
]

EXPECTED_TEMPLATE_IDS_BY_CATEGORY = {
    "Journals & Academic": [
        "academic_article",
        "ieee_transactions",
        "acm_conference",
        "nature_springer",
        "springer_lncs",
        "journal_apa7",
        "journal_elsevier",
        "journal_plos",
        "journal_oxford_bioinformatics",
        "journal_cell_ajhg",
        "journal_neurips_icml",
        "beamer_presentation",
        "phd_dissertation",
        "literature_review",
        "peer_review_rebuttal",
        "conference_poster_a0",
        "lab_report",
        "ethics_protocol",
    ],
    "Technical Writing & Manuals": [
        "tech_user_manual",
        "tech_sop",
        "tech_api_reference",
        "tech_rfc_adr",
        "tech_whitepaper",
        "security_audit_report",
        "release_notes",
    ],
    "Fiction & Screenwriting": [
        "fiction_novel",
        "fiction_short_story",
        "fiction_novella",
        "fiction_screenplay",
        "fiction_stageplay",
        "story_bible",
        "character_dossier",
        "chapter_outline",
        "poetry_anthology",
    ],
    "Non-Fiction & Books": [
        "nonfiction_book",
        "nonfiction_memoir",
        "nonfiction_case_study",
        "nonfiction_grant_proposal",
        "nonfiction_policy_brief",
        "grant_budget_tco",
        "ebook_frontmatter",
    ],
    "Professional & Correspondence": [
        "prof_academic_cv",
        "prof_industry_resume",
        "prof_cover_letter",
        "prof_motivation_letter",
        "prof_open_letter",
        "prof_newsletter",
        "prof_meeting_memo",
        "invoice_billing",
        "reference_letter",
    ],
}

EXPECTED_TABLE_IDS = [
    "booktabs_results",
    "threeparttable_notes",
    "longtable_multipage",
    "tabularx_fullwidth",
    "sidewaystable_landscape",
    "clinical_table1",
    "comparison_matrix",
]

EXPECTED_FIGURE_IDS = [
    "single_figure",
    "subfigures_1x2",
    "subfigures_1x3",
    "subfigures_2x2",
    "figure_star_twocol",
    "wrapfigure_inset",
    "sidewaysfigure_landscape",
]


def _check_balanced_latex_braces(tex: str) -> bool:
    """Verify unescaped `{` and `}` braces are balanced outside lstlisting blocks."""
    cleaned = re.sub(r"\\begin\{lstlisting\}.*?\\end\{lstlisting\}", "", tex, flags=re.DOTALL)
    depth = 0
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
        i += 1
    return depth == 0


def _validate_binder_nodes(nodes, tester: unittest.TestCase, tmpl_id: str) -> int:
    """Recursively validate DocumentTemplate.binder_structure nodes and return text doc count."""
    tester.assertIsInstance(nodes, list, f"{tmpl_id}: binder_structure must be list")
    text_count = 0
    for node in nodes:
        tester.assertIsInstance(node, dict, f"{tmpl_id}: node must be dict")
        tester.assertIn("title", node, f"{tmpl_id}: node missing 'title'")
        tester.assertIn("type", node, f"{tmpl_id}: node missing 'type'")
        tester.assertIn("content", node, f"{tmpl_id}: node missing 'content'")
        tester.assertTrue(str(node["title"]).strip(), f"{tmpl_id}: empty node title")
        tester.assertIn(node["type"], ("folder", "text"), f"{tmpl_id}: unexpected node type {node['type']!r}")
        if node["type"] == "text":
            tester.assertTrue(str(node["content"]).strip(), f"{tmpl_id}: empty content for text node {node['title']!r}")
            text_count += 1
        if "children" in node and node["children"]:
            text_count += _validate_binder_nodes(node["children"], tester, tmpl_id)
    return text_count


class TestWaveDTemplateLibraryCatalog(unittest.TestCase):
    def test_categories_and_all_35_templates_present(self):
        self.assertEqual(TemplateLibrary.CATEGORIES, EXPECTED_CATEGORIES)
        self.assertEqual(TemplateLibrary.get_categories(), EXPECTED_CATEGORIES)

        all_templates = TemplateLibrary.get_all_templates()
        self.assertEqual(len(all_templates), 50)
        all_ids = [t.id for t in all_templates]
        self.assertEqual(len(all_ids), len(set(all_ids)), "Duplicate template IDs found")

        for category, expected_ids in EXPECTED_TEMPLATE_IDS_BY_CATEGORY.items():
            cat_templates = TemplateLibrary.get_by_category(category)
            actual_ids = [t.id for t in cat_templates]
            self.assertEqual(
                actual_ids,
                expected_ids,
                f"Category {category!r} template IDs mismatch",
            )
            # Case-insensitive & trimmed category lookup
            self.assertEqual(
                [t.id for t in TemplateLibrary.get_by_category(f"  {category.lower()}  ")],
                expected_ids,
            )

        self.assertEqual(TemplateLibrary.get_by_category("Nonexistent Category"), [])
        self.assertEqual(TemplateLibrary.get_by_category(""), [])
        self.assertIsNone(TemplateLibrary.get_template("does_not_exist"))
        self.assertIsNone(TemplateLibrary.get_template(""))

    def test_every_document_template_schema_latex_validity_and_5way_sync(self):
        for tmpl in TemplateLibrary.get_all_templates():
            with self.subTest(template_id=tmpl.id):
                self.assertIsInstance(tmpl, DocumentTemplate)
                self.assertEqual(TemplateLibrary.get_template(tmpl.id), tmpl)
                self.assertTrue(tmpl.name.strip())
                self.assertIn(tmpl.category, EXPECTED_CATEGORIES)
                self.assertTrue(tmpl.subcategory.strip())
                self.assertTrue(tmpl.description.strip())
                self.assertIsInstance(tmpl.tags, list)
                self.assertGreaterEqual(len(tmpl.tags), 3)
                self.assertTrue(tmpl.word_style_profile.strip())

                # Binder schema validation
                text_docs = _validate_binder_nodes(tmpl.binder_structure, self, tmpl.id)
                self.assertGreaterEqual(text_docs, 1, f"{tmpl.id}: must include >=1 text document in binder_structure")

                # All 5 editor modes render cleanly
                md_out = TemplateLibrary.render_for_editor(tmpl.id, "markdown")
                tex_out = TemplateLibrary.render_for_editor(tmpl.id, "latex")
                docx_out = TemplateLibrary.render_for_editor(tmpl.id, "docx")
                word_out = TemplateLibrary.render_for_editor(tmpl.id, "word")
                scriv_out = TemplateLibrary.render_for_editor(tmpl.id, "scrivener")

                self.assertEqual(md_out, tmpl.markdown)
                self.assertEqual(tex_out, tmpl.latex)
                self.assertEqual(docx_out, tmpl.markdown)
                self.assertEqual(word_out, tmpl.markdown)
                self.assertEqual(scriv_out, tmpl.markdown)
                self.assertGreater(len(md_out.strip()), 120)
                self.assertGreater(len(tex_out.strip()), 150)

                # Valid LaTeX structure: documentclass, document env, balanced begin/end & braces
                self.assertIn("\\documentclass", tex_out)
                self.assertIn("\\begin{document}", tex_out)
                self.assertIn("\\end{document}", tex_out)
                begins = re.findall(r"\\begin\{([^}]+)\}", tex_out)
                ends = re.findall(r"\\end\{([^}]+)\}", tex_out)
                self.assertEqual(sorted(begins), sorted(ends), f"{tmpl.id}: unbalanced LaTeX environments")
                self.assertTrue(_check_balanced_latex_braces(tex_out), f"{tmpl.id}: unbalanced LaTeX braces")

                # 5-way sync compatibility: import_latex + export_latex never crashes
                imported = ManuscriptExporter.import_latex(tex_out)
                self.assertTrue(imported["content"].strip(), f"{tmpl.id}: import_latex returned empty content")
                exported = ManuscriptExporter.export_latex(
                    content=md_out,
                    title=tmpl.name,
                    author="Test Author",
                )
                self.assertIn("\\begin{document}", exported)
                self.assertIn("\\end{document}", exported)

    def test_fountain_screenplay_valid_and_parseable(self):
        screenplay_md = TemplateLibrary.render_for_editor("fiction_screenplay", "markdown")
        self.assertIn("FADE IN:", screenplay_md)
        self.assertIn("INT.", screenplay_md)
        self.assertIn("EXT.", screenplay_md)
        self.assertIn("FADE OUT.", screenplay_md)

        parsed = FountainParser.parse(screenplay_md)
        self.assertIn("title", parsed.title_page)
        self.assertGreaterEqual(len(parsed.elements), 8)
        elem_types = {el.type for el in parsed.elements}
        self.assertIn("scene_heading", elem_types)
        self.assertIn("character", elem_types)
        self.assertIn("dialogue", elem_types)

    def test_search_and_error_handling(self):
        self.assertEqual(len(TemplateLibrary.search("")), 50)
        self.assertEqual(len(TemplateLibrary.search("", category="All")), 50)
        self.assertEqual(len(TemplateLibrary.search("", category="Journals & Academic")), 18)

        # Representative keyword lookups across all 5 domains
        self.assertIn("journal_apa7", [t.id for t in TemplateLibrary.search("apa7")])
        self.assertIn("journal_elsevier", [t.id for t in TemplateLibrary.search("elsarticle")])
        self.assertIn("journal_plos", [t.id for t in TemplateLibrary.search("plos")])
        self.assertIn("journal_oxford_bioinformatics", [t.id for t in TemplateLibrary.search("oxford bioinformatics")])
        self.assertIn("journal_cell_ajhg", [t.id for t in TemplateLibrary.search("ajhg")])
        self.assertIn("tech_sop", [t.id for t in TemplateLibrary.search("sop", category="Technical Writing & Manuals")])
        self.assertIn("fiction_screenplay", [t.id for t in TemplateLibrary.search("fountain")])
        self.assertIn("nonfiction_grant_proposal", [t.id for t in TemplateLibrary.search("grant")])
        self.assertIn("prof_academic_cv", [t.id for t in TemplateLibrary.search("curriculum vitae")])
        self.assertIn("prof_motivation_letter", [t.id for t in TemplateLibrary.search("statement of purpose")])
        self.assertIn("prof_open_letter", [t.id for t in TemplateLibrary.search("press release")])
        self.assertIn("prof_newsletter", [t.id for t in TemplateLibrary.search("newsletter")])

        # Category scoping excludes cross-category matches
        self.assertEqual(TemplateLibrary.search("fountain", category="Journals & Academic"), [])

        # Error handling on render_for_editor
        with self.assertRaises(KeyError):
            TemplateLibrary.render_for_editor("unknown_template_xyz", "markdown")
        with self.assertRaises(ValueError):
            TemplateLibrary.render_for_editor("academic_article", "unsupported_mode")


class TestWaveDTableAndFigureGalleries(unittest.TestCase):
    def test_all_7_table_templates(self):
        all_tables = TableTemplateGallery.get_all()
        self.assertEqual(len(all_tables), 7)
        self.assertEqual(list(TableTemplateGallery.TABLE_TEMPLATES.keys()), EXPECTED_TABLE_IDS)

        required_keys = {"id", "name", "description", "packages", "latex", "markdown"}
        for tid in EXPECTED_TABLE_IDS:
            with self.subTest(table_id=tid):
                entry = TableTemplateGallery.TABLE_TEMPLATES[tid]
                self.assertEqual(set(entry.keys()), required_keys)
                for k, v in entry.items():
                    self.assertIsInstance(v, str, f"Table {tid}.{k} must be str")
                    self.assertTrue(v.strip(), f"Table {tid}.{k} must be non-empty")

                tex = TableTemplateGallery.get_template(tid, "latex")
                md = TableTemplateGallery.get_template(tid, "markdown")
                self.assertEqual(tex, entry["latex"])
                self.assertEqual(md, entry["markdown"])
                self.assertIn("\\toprule", tex)
                self.assertIn("\\midrule", tex)
                self.assertIn("\\bottomrule", tex)
                self.assertIn("\\caption{", tex)
                self.assertIn("\\label{tab:", tex)
                begins = re.findall(r"\\begin\{([^}]+)\}", tex)
                ends = re.findall(r"\\end\{([^}]+)\}", tex)
                self.assertEqual(sorted(begins), sorted(ends))
                self.assertTrue(_check_balanced_latex_braces(tex))
                self.assertIn("|", md)
                self.assertIn("---", md)

        # Verify specific structural environments
        self.assertIn("\\begin{threeparttable}", TableTemplateGallery.get_template("threeparttable_notes", "latex"))
        self.assertIn("\\begin{longtable}", TableTemplateGallery.get_template("longtable_multipage", "latex"))
        self.assertIn("\\begin{tabularx}", TableTemplateGallery.get_template("tabularx_fullwidth", "latex"))
        self.assertIn("\\begin{sidewaystable}", TableTemplateGallery.get_template("sidewaystable_landscape", "latex"))
        self.assertIn("Intervention", TableTemplateGallery.get_template("clinical_table1", "latex"))
        self.assertIn("\\begin{tabularx}", TableTemplateGallery.get_template("comparison_matrix", "latex"))

        with self.assertRaises(KeyError):
            TableTemplateGallery.get_template("missing_table_id", "latex")
        with self.assertRaises(ValueError):
            TableTemplateGallery.get_template("booktabs_results", "invalid_fmt")

    def test_all_7_figure_templates(self):
        all_figs = FigureTemplateGallery.get_all()
        self.assertEqual(len(all_figs), 7)
        self.assertEqual(list(FigureTemplateGallery.FIGURE_TEMPLATES.keys()), EXPECTED_FIGURE_IDS)

        required_keys = {"id", "name", "description", "packages", "latex", "markdown"}
        for fid in EXPECTED_FIGURE_IDS:
            with self.subTest(figure_id=fid):
                entry = FigureTemplateGallery.FIGURE_TEMPLATES[fid]
                self.assertEqual(set(entry.keys()), required_keys)
                for k, v in entry.items():
                    self.assertIsInstance(v, str, f"Figure {fid}.{k} must be str")
                    self.assertTrue(v.strip(), f"Figure {fid}.{k} must be non-empty")

                tex = FigureTemplateGallery.get_template(fid, "latex")
                md = FigureTemplateGallery.get_template(fid, "markdown")
                self.assertEqual(tex, entry["latex"])
                self.assertEqual(md, entry["markdown"])
                self.assertIn("\\includegraphics", tex)
                self.assertIn("\\caption{", tex)
                self.assertIn("\\label{fig:", tex)
                begins = re.findall(r"\\begin\{([^}]+)\}", tex)
                ends = re.findall(r"\\end\{([^}]+)\}", tex)
                self.assertEqual(sorted(begins), sorted(ends))
                self.assertTrue(_check_balanced_latex_braces(tex))
                self.assertIn("![", md)
                self.assertIn("{#fig:", md)

        # Verify panel counts & specialized environments
        self.assertEqual(FigureTemplateGallery.get_template("subfigures_1x2", "latex").count("\\begin{subfigure}"), 2)
        self.assertEqual(FigureTemplateGallery.get_template("subfigures_1x3", "latex").count("\\begin{subfigure}"), 3)
        self.assertEqual(FigureTemplateGallery.get_template("subfigures_2x2", "latex").count("\\begin{subfigure}"), 4)
        self.assertIn("\\begin{figure*}", FigureTemplateGallery.get_template("figure_star_twocol", "latex"))
        self.assertIn("\\begin{wrapfigure}", FigureTemplateGallery.get_template("wrapfigure_inset", "latex"))
        self.assertIn("\\begin{sidewaysfigure}", FigureTemplateGallery.get_template("sidewaysfigure_landscape", "latex"))

        with self.assertRaises(KeyError):
            FigureTemplateGallery.get_template("missing_fig_id", "latex")
        with self.assertRaises(ValueError):
            FigureTemplateGallery.get_template("single_figure", "invalid_fmt")


class TestWaveDProjectScaffoldingIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp_root = tempfile.mkdtemp(prefix="mw_waveD_proj_")

    def tearDown(self):
        shutil.rmtree(self.tmp_root, ignore_errors=True)

    def test_legacy_templates_remain_100_percent_backwards_compatible(self):
        # 1. novel
        d_novel = os.path.join(self.tmp_root, "legacy_novel")
        p_novel = MultiWriterProject(d_novel)
        p_novel.initialize_new(title="Legacy Novel", template="novel")
        titles_novel = {it.title for it in p_novel.items.values()}
        self.assertIn("Manuscript", titles_novel)
        self.assertIn("Characters", titles_novel)
        self.assertIn("Locations & World", titles_novel)
        self.assertIsNotNone(p_novel.get_trash_folder_id())
        p_novel.release_lock()

        # 2. academic
        d_acad = os.path.join(self.tmp_root, "legacy_academic")
        p_acad = MultiWriterProject(d_acad)
        p_acad.initialize_new(title="Legacy Academic", template="academic")
        titles_acad = {it.title for it in p_acad.items.values()}
        self.assertIn("Paper Draft", titles_acad)
        self.assertIn("1. Introduction", titles_acad)
        self.assertIn("3. Methodology", titles_acad)
        self.assertIsNotNone(p_acad.get_trash_folder_id())
        p_acad.release_lock()

        # 3. empty & none
        for tmpl_name in ("empty", "none"):
            d_emp = os.path.join(self.tmp_root, f"legacy_{tmpl_name}")
            p_emp = MultiWriterProject(d_emp)
            p_emp.initialize_new(title=f"Legacy {tmpl_name}", template=tmpl_name)
            self.assertEqual(len(p_emp.items), 0)
            p_emp.release_lock()

        # 4. blank / unknown fallback
        d_blank = os.path.join(self.tmp_root, "legacy_blank")
        p_blank = MultiWriterProject(d_blank)
        p_blank.initialize_new(title="Legacy Blank", template="blank")
        self.assertIn("Draft", {it.title for it in p_blank.items.values()})
        self.assertIsNotNone(p_blank.get_trash_folder_id())
        p_blank.release_lock()

    def test_initialize_new_scaffolds_all_35_library_templates_with_waveA_invariants(self):
        for tmpl in TemplateLibrary.get_all_templates():
            with self.subTest(template_id=tmpl.id):
                proj_dir = os.path.join(self.tmp_root, f"proj_{tmpl.id}")
                proj = MultiWriterProject(proj_dir)
                proj.initialize_new(title=f"Project {tmpl.name}", template=tmpl.id)
                try:
                    self.assertTrue(os.path.isfile(proj.meta_file))
                    self.assertTrue(os.path.isfile(proj.binder_file))
                    self.assertTrue(os.path.isfile(proj.lock_file))

                    # Verify Manuscript/Draft root, Research folder, and Trash folder invariants
                    root_folders = [
                        proj.items[rid]
                        for rid in proj.root_item_ids
                        if rid in proj.items and proj.items[rid].type == "folder"
                    ]
                    root_folder_names = {f.title.strip().lower() for f in root_folders}
                    self.assertTrue(
                        bool(root_folder_names & {"manuscript", "draft"}),
                        f"{tmpl.id}: missing Manuscript/Draft root folder",
                    )
                    self.assertTrue(
                        any("research" in name for name in root_folder_names),
                        f"{tmpl.id}: missing Research root folder",
                    )
                    trash_id = proj.get_trash_folder_id()
                    self.assertIsNotNone(trash_id, f"{tmpl.id}: missing Trash folder")

                    # Verify text documents exist on disk with non-empty content
                    text_items = [it for it in proj.items.values() if it.type == "text"]
                    self.assertGreaterEqual(len(text_items), 1)
                    for ti in text_items:
                        txt = proj.get_text(ti.id, update_cache=False)
                        self.assertTrue(txt.strip(), f"{tmpl.id}: empty document {ti.title!r}")

                    # Verify binder integrity & health check are clean
                    integrity = proj.verify_and_repair_integrity()
                    self.assertTrue(integrity["healthy"], f"{tmpl.id}: unhealthy binder {integrity}")
                    health = run_project_health_check(proj, strict_airgap=True)
                    self.assertEqual(health["issues"], [], f"{tmpl.id}: health issues {health['issues']}")

                    # Verify Wave A Trash protection & soft-delete work cleanly
                    sample_doc = text_items[0]
                    proj.delete_item(sample_doc.id, permanent=False)
                    self.assertTrue(proj.is_in_trash(sample_doc.id))
                    proj.delete_item(trash_id, permanent=False)
                    self.assertIn(trash_id, proj.items)

                    # Verify Wave A overwrite guard still blocks accidental wipe
                    with self.assertRaises(FileExistsError):
                        MultiWriterProject(proj_dir).initialize_new(title="Wipe", template=tmpl.id)

                    # Verify save + reload persistence
                    proj.save(force=True)
                    reloaded = MultiWriterProject(proj_dir)
                    reloaded.load()
                    self.assertEqual(reloaded.title, f"Project {tmpl.name}")
                    self.assertEqual(len(reloaded.items), len(proj.items))
                finally:
                    proj.release_lock()

    def test_setup_from_library_template_enforces_invariants_on_minimal_custom_template(self):
        custom = DocumentTemplate(
            id="custom_minimal",
            name="Minimal Custom",
            category="Technical Writing & Manuals",
            subcategory="Custom",
            description="Minimal template lacking Manuscript, Research, and Trash folders.",
            tags=["custom", "minimal", "test"],
            markdown="# Custom Title\n\nBody text for custom template.\n",
            latex="\\documentclass{article}\\begin{document}Hi\\end{document}",
            binder_structure=[
                {"title": "Loose Section", "type": "text", "content": "# Loose Section\n\nContent here.\n"}
            ],
        )
        proj_dir = os.path.join(self.tmp_root, "proj_custom_minimal")
        proj = MultiWriterProject(proj_dir)
        proj.initialize_new(title="Minimal Custom", template="empty")
        try:
            proj._setup_from_library_template(custom)
            root_titles = {proj.items[r].title for r in proj.root_item_ids}
            self.assertIn("Manuscript", root_titles)
            self.assertIn("Research", root_titles)
            self.assertIsNotNone(proj.get_trash_folder_id())
            manuscript = next(proj.items[r] for r in proj.root_item_ids if proj.items[r].title == "Manuscript")
            self.assertEqual(len(manuscript.children), 1)
            child = proj.items[manuscript.children[0]]
            self.assertEqual(child.title, "Loose Section")
            self.assertIn("Content here.", proj.get_text(child.id))
        finally:
            proj.release_lock()

    def test_zero_silent_except_pass_in_owned_modules(self):
        for rel_path in (
            "multi_writer/core/template_library.py",
            "multi_writer/core/project.py",
        ):
            full_path = os.path.join(REPO_ROOT, rel_path)
            with open(full_path, "r", encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=full_path)
            silent_lines = [
                node.lineno
                for node in ast.walk(tree)
                if isinstance(node, ast.ExceptHandler)
                and len(node.body) == 1
                and isinstance(node.body[0], ast.Pass)
            ]
            self.assertEqual(silent_lines, [], f"Silent except: pass found in {rel_path} at lines {silent_lines}")


if __name__ == "__main__":
    unittest.main()
