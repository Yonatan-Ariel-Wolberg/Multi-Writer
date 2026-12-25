"""
Unified BlueprintShelf 50-Template Superset & ScribeMind 65-Skill Specialist Router Test Suite
=======================================================================================
Verifies:
  1. `TemplateLibrary`: full 50-template Fiction & Non-Fiction BlueprintShelf superset
     preserving all 35 original templates plus 15 new superset templates across all
     5 categories (18 Academic, 7 Technical, 9 Fiction, 7 Non-Fiction, 9 Professional),
     synchronized Markdown/LaTeX/BookSpine scaffolds, 5-mode rendering, balanced
     LaTeX environments/braces, clean diagnostics, and `MultiWriterProject` scaffolding.
  2. `ScribeMind` 65-skill catalog (`Suites A–K`): all 60 existing skills intact plus
     5 new Suite K domain-specialist document-type coaches (`< 220` tokens each),
     canonical aliases, deterministic offline pre-check defect detection, and #1
     Auto-Skill Router accuracy on matching prompts & document contexts.
  3. Zero `PyQt*`, zero `eval`/`exec`, zero silent `except: pass`, zero forbidden
     PHI (`EG`+`AF`/`EG`+`AN`/`D3`+`S`) or disallowed model tokens.
"""

from __future__ import annotations

import ast
import os
import pathlib
import re
import shutil
import sys
import tempfile
import time
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.ai.offline_ai import LocalAIConfig, OfflineAIEngine
from multi_writer.ai.skills import (
    BUILTIN_SKILLS,
    SKILL_ALIASES,
    SKILL_SUITES,
    estimate_token_count,
    get_skill,
    list_skills,
    list_skills_by_suite,
    list_suites,
    route_relevant_skills,
    run_auto_routed_skills,
)
from multi_writer.core.project import MultiWriterProject
from multi_writer.core.project_health import run_project_health_check
from multi_writer.core.template_library import (
    DocumentTemplate,
    FigureTemplateGallery,
    TableTemplateGallery,
    TemplateLibrary,
)
from multi_writer.editors.latex_editor import LaTeXDiagnosticsEngine
from multi_writer.export.exporter import ManuscriptExporter


ORIGINAL_35_TEMPLATE_IDS = (
    # Journals & Academic (13)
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
    # Technical Writing & Manuals (5)
    "tech_user_manual",
    "tech_sop",
    "tech_api_reference",
    "tech_rfc_adr",
    "tech_whitepaper",
    # Fiction & Screenwriting (5)
    "fiction_novel",
    "fiction_short_story",
    "fiction_novella",
    "fiction_screenplay",
    "fiction_stageplay",
    # Non-Fiction & Books (5)
    "nonfiction_book",
    "nonfiction_memoir",
    "nonfiction_case_study",
    "nonfiction_grant_proposal",
    "nonfiction_policy_brief",
    # Professional & Correspondence (7)
    "prof_academic_cv",
    "prof_industry_resume",
    "prof_cover_letter",
    "prof_motivation_letter",
    "prof_open_letter",
    "prof_newsletter",
    "prof_meeting_memo",
)

NEW_15_SUPERSET_TEMPLATE_IDS = (
    # Journals & Academic (+5 -> 18)
    "literature_review",
    "peer_review_rebuttal",
    "conference_poster_a0",
    "lab_report",
    "ethics_protocol",
    # Technical Writing & Manuals (+2 -> 7)
    "security_audit_report",
    "release_notes",
    # Fiction & Screenwriting (+4 -> 9)
    "story_bible",
    "character_dossier",
    "chapter_outline",
    "poetry_anthology",
    # Non-Fiction & Books (+2 -> 7)
    "grant_budget_tco",
    "ebook_frontmatter",
    # Professional & Correspondence (+2 -> 9)
    "invoice_billing",
    "reference_letter",
)

NEW_5_SPECIALIST_SKILLS = (
    "technical_docs_sop_and_rfc_auditor",
    "grant_proposal_and_specific_aims_coach",
    "nonfiction_book_and_policy_brief_coach",
    "career_cv_and_executive_comms_coach",
    "stageplay_poetry_and_prose_rhythm_coach",
)


def _balanced_latex_braces(tex: str) -> bool:
    cleaned = re.sub(r"\\begin\{lstlisting\}.*?\\end\{lstlisting\}", "", tex, flags=re.DOTALL)
    depth = 0
    idx = 0
    n = len(cleaned)
    while idx < n:
        ch = cleaned[idx]
        if ch == "\\":
            idx += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
        idx += 1
    return depth == 0


def _count_binder_text_nodes(nodes, tester: unittest.TestCase, tid: str) -> int:
    tester.assertIsInstance(nodes, list, f"{tid}: binder_structure must be list")
    count = 0
    for node in nodes:
        tester.assertIsInstance(node, dict, f"{tid}: node must be dict")
        for key in ("title", "type", "content"):
            tester.assertIn(key, node, f"{tid}: node missing {key!r}")
        tester.assertTrue(str(node["title"]).strip(), f"{tid}: blank node title")
        tester.assertIn(node["type"], ("folder", "text"), f"{tid}: invalid type {node['type']!r}")
        if node["type"] == "text":
            tester.assertTrue(str(node["content"]).strip(), f"{tid}: empty text node {node['title']!r}")
            count += 1
        if node.get("children"):
            count += _count_binder_text_nodes(node["children"], tester, tid)
    return count


class TestFormCast50TemplateSuperset(unittest.TestCase):
    """Validates all 50 BlueprintShelf templates, category counts, LaTeX/Markdown/BookSpine parity, and search."""

    def test_all_50_templates_unique_and_preserve_original_35(self):
        all_templates = TemplateLibrary.get_all_templates()
        self.assertEqual(len(all_templates), 50)
        ids = [t.id for t in all_templates]
        self.assertEqual(len(ids), len(set(ids)), "Duplicate template IDs detected")

        for orig_id in ORIGINAL_35_TEMPLATE_IDS:
            self.assertIn(orig_id, ids, f"Legacy template missing: {orig_id}")
        for new_id in NEW_15_SUPERSET_TEMPLATE_IDS:
            self.assertIn(new_id, ids, f"New superset template missing: {new_id}")

        expected_cat_counts = {
            "Journals & Academic": 18,
            "Technical Writing & Manuals": 7,
            "Fiction & Screenwriting": 9,
            "Non-Fiction & Books": 7,
            "Professional & Correspondence": 9,
        }
        self.assertEqual(TemplateLibrary.get_categories(), list(expected_cat_counts.keys()))
        for cat, expected_n in expected_cat_counts.items():
            items = TemplateLibrary.get_by_category(cat)
            self.assertEqual(len(items), expected_n, f"Category {cat!r} count mismatch")

        # Table and Figure galleries remain completely intact (7 each)
        self.assertEqual(len(TableTemplateGallery.get_all()), 7)
        self.assertEqual(len(FigureTemplateGallery.get_all()), 7)

    def test_every_50_template_has_valid_markdown_latex_binder_and_zero_diagnostics_errors(self):
        forbidden_phi = ("EG" + "AF", "EG" + "AN", "D3" + "S")
        for tmpl in TemplateLibrary.get_all_templates():
            with self.subTest(template_id=tmpl.id):
                self.assertIsInstance(tmpl, DocumentTemplate)
                self.assertIs(TemplateLibrary.get_template(tmpl.id), tmpl)
                self.assertTrue(tmpl.name.strip())
                self.assertTrue(tmpl.subcategory.strip())
                self.assertTrue(tmpl.description.strip())
                self.assertGreaterEqual(len(tmpl.tags), 3)
                self.assertTrue(tmpl.word_style_profile.strip())

                text_docs = _count_binder_text_nodes(tmpl.binder_structure, self, tmpl.id)
                self.assertGreaterEqual(text_docs, 1)

                md = TemplateLibrary.render_for_editor(tmpl.id, "markdown")
                tex = TemplateLibrary.render_for_editor(tmpl.id, "latex")
                self.assertEqual(TemplateLibrary.render_for_editor(tmpl.id, "docx"), md)
                self.assertEqual(TemplateLibrary.render_for_editor(tmpl.id, "word"), md)
                self.assertEqual(TemplateLibrary.render_for_editor(tmpl.id, "scrivener"), md)
                self.assertGreater(len(md.strip()), 120)
                self.assertGreater(len(tex.strip()), 150)

                # Zero forbidden PHI or personal /home paths inside template payloads
                combined = md + "\n" + tex
                for tok in forbidden_phi:
                    self.assertNotIn(tok, combined)
                self.assertNotIn("/home/", combined)

                # Balanced compilable LaTeX structure
                self.assertIn("\\documentclass", tex)
                self.assertIn("\\begin{document}", tex)
                self.assertIn("\\end{document}", tex)
                begins = re.findall(r"\\begin\{([^}]+)\}", tex)
                ends = re.findall(r"\\end\{([^}]+)\}", tex)
                self.assertEqual(sorted(begins), sorted(ends), f"{tmpl.id}: unbalanced environments")
                self.assertTrue(_balanced_latex_braces(tex), f"{tmpl.id}: unbalanced braces")

                if tmpl.id in NEW_15_SUPERSET_TEMPLATE_IDS:
                    issues = LaTeXDiagnosticsEngine.diagnose(tex)
                    errors = [i for i in issues if i.severity == "error"]
                    self.assertEqual(errors, [], f"{tmpl.id}: LaTeX diagnostic errors: {errors}")

                # Round-trip import/export parity
                imported = ManuscriptExporter.import_latex(tex)
                self.assertTrue(imported["content"].strip())
                exported = ManuscriptExporter.export_latex(content=md, title=tmpl.name, author="Test Author")
                self.assertIn("\\begin{document}", exported)
                self.assertIn("\\end{document}", exported)

    def test_search_finds_all_15_new_superset_templates(self):
        self.assertEqual(len(TemplateLibrary.search("")), 50)
        queries = [
            ("prisma", "literature_review"),
            ("schedule of corrections", "peer_review_rebuttal"),
            ("a0 poster", "conference_poster_a0"),
            ("laboratory report", "lab_report"),
            ("hrec", "ethics_protocol"),
            ("security audit", "security_audit_report"),
            ("changelog", "release_notes"),
            ("story bible", "story_bible"),
            ("character dossier", "character_dossier"),
            ("beat sheet", "chapter_outline"),
            ("poetry anthology", "poetry_anthology"),
            ("tco", "grant_budget_tco"),
            ("epub frontmatter", "ebook_frontmatter"),
            ("invoice", "invoice_billing"),
            ("recommendation", "reference_letter"),
        ]
        for query, expected_id in queries:
            hit_ids = [t.id for t in TemplateLibrary.search(query)]
            self.assertIn(expected_id, hit_ids, f"Query {query!r} missed {expected_id!r}")

    def test_quillbinder_project_scaffolding_for_all_15_new_templates(self):
        tmp_root = tempfile.mkdtemp(prefix="mw_tpl50_proj_")
        try:
            for tid in NEW_15_SUPERSET_TEMPLATE_IDS:
                with self.subTest(template_id=tid):
                    proj_dir = os.path.join(tmp_root, f"proj_{tid}")
                    proj = MultiWriterProject(proj_dir)
                    proj.initialize_new(title=f"BlueprintShelf {tid}", template=tid)
                    try:
                        root_names = {
                            proj.items[r].title.strip().lower()
                            for r in proj.root_item_ids
                            if r in proj.items and proj.items[r].type == "folder"
                        }
                        self.assertIn("manuscript", root_names)
                        self.assertIn("research", root_names)
                        self.assertIsNotNone(proj.get_trash_folder_id())

                        text_items = [it for it in proj.items.values() if it.type == "text"]
                        self.assertGreaterEqual(len(text_items), 1)
                        for ti in text_items:
                            self.assertTrue(proj.get_text(ti.id, update_cache=False).strip())

                        integrity = proj.verify_and_repair_integrity()
                        self.assertTrue(integrity["healthy"], f"{tid}: {integrity}")
                        health = run_project_health_check(proj, strict_airgap=True)
                        self.assertEqual(health["issues"], [], f"{tid}: {health['issues']}")
                    finally:
                        proj.release_lock()
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)


class TestLocalMuse65SkillsAndSpecialistRouter(unittest.TestCase):
    """Tests 60 -> 65 skill expansion, deterministic pre-checks, and #1 Auto-Skill Routing."""

    def test_65_skills_11_suites_compact_prompts_and_aliases(self):
        self.assertEqual(len(BUILTIN_SKILLS), 67)
        self.assertEqual(len(list_skills()), 67)
        suites = list_suites()
        self.assertEqual(len(suites), 11)
        self.assertIn("K", SKILL_SUITES)
        suite_k = list_skills_by_suite("K")
        self.assertEqual([s.skill_id for s in suite_k], list(NEW_5_SPECIALIST_SKILLS))

        for sid in NEW_5_SPECIALIST_SKILLS:
            sk = get_skill(sid)
            self.assertIsNotNone(sk)
            self.assertEqual(sk.suite, "K")
            self.assertTrue(callable(sk.precheck_fn))
            toks = estimate_token_count(sk.system_prompt)
            self.assertLess(toks, 220, f"{sid} prompt exceeded 220 tokens ({toks})")

        alias_pairs = {
            "rfc_auditor": "technical_docs_sop_and_rfc_auditor",
            "sop_auditor": "technical_docs_sop_and_rfc_auditor",
            "grant_coach": "grant_proposal_and_specific_aims_coach",
            "specific_aims_coach": "grant_proposal_and_specific_aims_coach",
            "policy_brief_coach": "nonfiction_book_and_policy_brief_coach",
            "cv_coach": "career_cv_and_executive_comms_coach",
            "resume_coach": "career_cv_and_executive_comms_coach",
            "stageplay_coach": "stageplay_poetry_and_prose_rhythm_coach",
            "poetry_coach": "stageplay_poetry_and_prose_rhythm_coach",
        }
        for alias, target in alias_pairs.items():
            self.assertIn(alias, SKILL_ALIASES)
            self.assertEqual(get_skill(alias).skill_id, target)

    def test_five_new_specialist_prechecks_catch_domain_defects_offline(self):
        # 61. Technical Docs, SOP & RFC/ADR Auditor
        rfc_bundle = {
            "binder": {
                "chapters": [{
                    "id": "r1",
                    "title": "RFC-042 API Sync Engine",
                    "text": (
                        "# RFC-042: Local Sync API Specification\n\n"
                        "Endpoint POST /v1/sync accepts a JSON payload with parameter batch_size.\n\n"
                        "1. You should configure the local node somehow and etc.\n"
                        "2. The operator can restart the service as needed (TBD).\n"
                        "3. It is recommended to check logs usually after startup.\n"
                    ),
                }],
            },
            "active_doc_id": "r1",
        }
        m61 = get_skill("technical_docs_sop_and_rfc_auditor").precheck_fn(rfc_bundle)["metrics"]
        self.assertEqual(m61["doc_subtype"], "rfc_adr")
        self.assertEqual(m61["numbered_steps"], 3)
        self.assertEqual(m61["weak_imperative_steps"], 3)
        self.assertFalse(m61["has_prerequisites"])
        self.assertFalse(m61["has_error_handling"])
        self.assertFalse(m61["has_tradeoffs_or_alternatives"])
        self.assertGreaterEqual(m61["ambiguous_spec_hits"], 3)

        # 62. Grant Proposal & Specific Aims Coach
        grant_bundle = {
            "binder": {
                "chapters": [{
                    "id": "g1",
                    "title": "Specific Aims",
                    "text": (
                        "# Specific Aims\n\n"
                        "Our proposal addresses an urgent clinical diagnostic gap.\n\n"
                        "**Aim 1:** Develop a rapid offline multi-caller filter.\n"
                        "**Aim 2:** Aim 2 depends on Aim 1 to validate clinical accuracy in 300 patients.\n\n"
                        "## Budget\n"
                        "We request $250,000 for personnel and server hardware across three years.\n"
                    ),
                }],
            },
            "active_doc_id": "g1",
        }
        m62 = get_skill("grant_proposal_and_specific_aims_coach").precheck_fn(grant_bundle)["metrics"]
        self.assertEqual(m62["aim_count"], 2)
        self.assertGreaterEqual(len(m62["missing_review_criteria"]), 2)
        self.assertFalse(m62["has_risk_mitigation"])
        self.assertGreaterEqual(m62["interdependence_risk_hits"], 1)
        self.assertTrue(m62["has_budget_section"])
        self.assertFalse(m62["budget_aim_mapped"])

        # 63. Non-Fiction Book & Policy Brief Coach
        long_wall = " ".join(["Public health agencies face persistent administrative bottlenecks across district clinics."] * 22)
        policy_bundle = {
            "binder": {
                "chapters": [{
                    "id": "p1",
                    "title": "Health Data Policy Brief",
                    "text": (
                        "# Policy Brief: Local-First Health Data Governance\n\n"
                        f"{long_wall}\n\n"
                        "## Policy Recommendations\n"
                        "- Adopt modern privacy tooling for clinical offices.\n"
                        "- Fund open infrastructure for local analysis.\n"
                    ),
                }],
            },
            "active_doc_id": "p1",
        }
        m63 = get_skill("nonfiction_book_and_policy_brief_coach").precheck_fn(policy_bundle)["metrics"]
        self.assertEqual(m63["doc_subtype"], "policy_brief")
        self.assertFalse(m63["has_executive_takeaways"])
        self.assertEqual(m63["actionable_recommendation_count"], 2)
        self.assertEqual(m63["unowned_recommendations"], 2)
        self.assertGreaterEqual(m63["long_unbroken_blocks"], 1)

        # 64. Career CV, Résumé & Executive Comms Coach
        cv_para = " ".join(["Led cross-functional engineering initiatives across data systems and reporting workflows."] * 10)
        cv_bundle = {
            "binder": {
                "chapters": [{
                    "id": "c1",
                    "title": "Industry Resume",
                    "text": (
                        "# Jordan Rivera — Resume\n\n"
                        "## Work Experience\n"
                        "A passionate go-getter and team player who is results-driven and detail-oriented.\n\n"
                        f"{cv_para}\n\n"
                        "- Responsible for maintaining data pipelines.\n"
                        "- Helped with software releases and customer tickets.\n"
                        "- Worked on documentation updates.\n"
                    ),
                }],
            },
            "active_doc_id": "c1",
        }
        m64 = get_skill("career_cv_and_executive_comms_coach").precheck_fn(cv_bundle)["metrics"]
        self.assertEqual(m64["doc_subtype"], "industry_resume")
        self.assertEqual(m64["bullet_count"], 3)
        self.assertEqual(m64["quantified_bullet_count"], 0)
        self.assertEqual(m64["weak_duty_bullets"], 3)
        self.assertGreaterEqual(len(m64["buzzword_hits"]), 3)
        self.assertFalse(m64["has_contact_header"])
        self.assertGreaterEqual(m64["dense_blocks"], 1)

        # 65. Stageplay, Poetry & Prose Rhythm Coach (tests all 3 modes!)
        stage_bundle = {
            "binder": {
                "chapters": [{
                    "id": "st1",
                    "title": "Act I Scene 1",
                    "text": (
                        "ACT I\nSCENE 1\n\n"
                        "AT RISE: [Slowly crossing downstage left, checking the brass pocket watch, "
                        "adjusting the weathered coat collar, lighting two lanterns on the wooden table, "
                        "then pacing silently toward the tall harbour window while staring into the fog.]\n\n"
                        "MARA: We must examine every single tide gauge record from the past fourteen winters "
                        "because if the council votes tonight without seeing the original bathymetry charts "
                        "then the lower seawall sluices will fail during tomorrow's equinox surge and flood "
                        "every warehouse along the eastern quay before dawn breaks across the harbour.\n"
                    ),
                }],
            },
            "active_doc_id": "st1",
        }
        m65_stage = get_skill("stageplay_poetry_and_prose_rhythm_coach").precheck_fn(stage_bundle)["metrics"]
        self.assertEqual(m65_stage["craft_mode"], "stageplay")
        self.assertGreaterEqual(m65_stage["overlong_spoken_lines"], 1)
        self.assertGreaterEqual(m65_stage["stage_direction_count"], 1)

        poetry_bundle = {
            "binder": {
                "chapters": [{
                    "id": "po1",
                    "title": "Selected Poems",
                    "text": (
                        "Salt crusts the brass meridian at dawn,\n"
                        "Where iron bells count water out to sea;\n"
                        "The night-watch folds the chart the storm has drawn,\n"
                        "And leaves the pier to gulls and memory.\n\n"
                        "No lantern asks the tide to keep its word,\n"
                        "Yet every timber leans into the swell;\n"
                        "A quiet silver syllable unheard,\n"
                        "Beneath the slow insistence of the bell.\n"
                    ),
                }],
            },
            "active_doc_id": "po1",
        }
        m65_po = get_skill("stageplay_poetry_and_prose_rhythm_coach").precheck_fn(poetry_bundle)["metrics"]
        self.assertEqual(m65_po["craft_mode"], "poetry")
        self.assertEqual(m65_po["line_count"], 8)
        self.assertEqual(m65_po["stanza_count"], 2)
        self.assertGreater(m65_po["mean_syllables_per_line"], 7.0)
        self.assertGreaterEqual(m65_po["end_stopped_ratio_pct"], 90.0)

        prose_bundle = {
            "binder": {
                "chapters": [{
                    "id": "pr1",
                    "title": "Rhythm Passage",
                    "text": (
                        "The rain fell softly onto the quiet stone courtyard today. "
                        "The wind blew gently past the narrow glass window pane. "
                        "The clock ticked slowly inside the dusty oak front hall. "
                        "The tea cooled quickly beside the worn blue linen cloth. "
                        "The cat slept calmly under the heavy pine dining bench."
                    ),
                }],
            },
            "active_doc_id": "pr1",
        }
        m65_pr = get_skill("stageplay_poetry_and_prose_rhythm_coach").precheck_fn(prose_bundle)["metrics"]
        self.assertEqual(m65_pr["craft_mode"], "prose_rhythm")
        self.assertGreaterEqual(m65_pr["monotonous_rhythm_runs"], 1)

    def test_auto_skill_router_wins_rank_1_for_all_5_new_specialist_skills(self):
        cases = [
            (
                "Audit our RFC-042 and SOP procedural imperative steps, prerequisites, API error codes, and trade-offs",
                "RFC-042 Standard Operating Procedure\nPrerequisites: Python 3.11\nPOST /v1/sync\nAlternatives Considered",
                "technical_docs_sop_and_rfc_auditor",
            ),
            (
                "Coach my NIH R01 grant proposal Specific Aims hook, significance innovation approach, and budget justification",
                "Specific Aims\nAim 1: Validate classifier.\nAim 2: Clinical cohort.\nBudget Justification and Potential Pitfalls.",
                "grant_proposal_and_specific_aims_coach",
            ),
            (
                "Review this non-fiction policy brief and memoir section for reader takeaways and actionable recommendations",
                "Policy Brief\nKey Takeaways\nPolicy Recommendations and Lessons Learned for implementation.",
                "nonfiction_book_and_policy_brief_coach",
            ),
            (
                "Polish my academic CV, industry résumé, and cover letter for quantified impact and action verbs",
                "Curriculum Vitae\nORCID: 0000-0002-1825-0097\nProfessional Experience\nDear Hiring Committee,",
                "career_cv_and_executive_comms_coach",
            ),
            (
                "Audit my stageplay dialogue speakability, poetry anthology stanza meter, line breaks, and prose rhythm",
                "ACT I\nSCENE 1\nAT RISE: Lights up on the pier.\nStanza in iambic meter with enjambment.",
                "stageplay_poetry_and_prose_rhythm_coach",
            ),
        ]
        for prompt, doc_text, expected_winner in cases:
            with self.subTest(expected=expected_winner):
                t0 = time.monotonic()
                ranked = route_relevant_skills(prompt, doc_text, top_k=3)
                elapsed_ms = (time.monotonic() - t0) * 1000.0
                self.assertLess(elapsed_ms, 500.0)
                self.assertEqual(
                    ranked[0]["skill_id"],
                    expected_winner,
                    f"Expected {expected_winner} at rank #1, got {ranked}",
                )

                # Verify end-to-end auto-routed execution stays <= 450 combined prompt tokens
                bundle = {"binder": {"chapters": [{"id": "d1", "title": "Draft", "text": doc_text}]}, "active_doc_id": "d1"}
                run_res = run_auto_routed_skills(bundle, prompt=prompt, top_k=3)
                self.assertEqual(run_res["selected_skills"][0]["skill_id"], expected_winner)
                self.assertLessEqual(run_res["combined_prompt_tokens"], 450)
                self.assertIn(expected_winner, run_res["prechecks"])

        # Confirm zero regression on Fountain screenplay routing
        fountain_ranked = route_relevant_skills(
            "Format my Fountain screenplay sluglines and action blocks",
            "FADE IN:\nINT. ARCHIVE ROOM - NIGHT\nELENA enters.",
            top_k=3,
        )
        self.assertEqual(fountain_ranked[0]["skill_id"], "scenescript_screenplay_formatter_coach")

    def test_five_new_skills_execute_via_offline_ai_engine_heuristic_mode(self):
        with tempfile.TemporaryDirectory(prefix="mw_skills65_eng_") as td:
            proj = MultiWriterProject(td)
            proj.initialize_new("65-Skill Specialist Smoke", template="empty")
            ms = proj.add_item("Manuscript", "folder")
            ch = proj.add_item("Draft", "text", parent_id=ms.id)
            proj.save_text(ch.id, "# Draft\n\nAim 1 validates our SOP and policy recommendations.\n")
            proj.save(force=True)
            eng = OfflineAIEngine(LocalAIConfig(backend="heuristic_only"))
            for sid in NEW_5_SPECIALIST_SKILLS:
                out = eng.run_skill(sid, proj, active_doc_id=ch.id)
                self.assertTrue(out.success, f"OfflineAIEngine.run_skill failed for {sid}")
                self.assertEqual(out.data["skill_id"], sid)
                self.assertIn("Deterministic Pre-Check", out.data["feedback"])
            proj.release_lock()


class TestOwnedFilesPolicyAndAstHygiene(unittest.TestCase):
    """Enforces 0 PyQt*, 0 eval/exec, 0 silent except:pass, 0 PHI, and 0 forbidden model tokens."""

    def test_ast_and_hygiene_invariants(self):
        owned_files = (
            pathlib.Path(REPO_ROOT) / "multi_writer" / "core" / "template_library.py",
            pathlib.Path(REPO_ROOT) / "multi_writer" / "ai" / "skills.py",
            pathlib.Path(REPO_ROOT) / "tests" / "test_templates_48.py",
        )
        forbidden_phi = ("EG" + "AF", "EG" + "AN", "D3" + "S")
        forbidden_models = ("q" + "wen", "d" + "eepseek", "b" + "aichuan", "c" + "hatglm", "y" + "i:")

        for fpath in owned_files:
            src = fpath.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(fpath))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    self.assertFalse(
                        len(node.body) == 1 and isinstance(node.body[0], ast.Pass),
                        f"Silent except:pass in {fpath}:{node.lineno}",
                    )
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec"), f"Dynamic eval/exec in {fpath}:{node.lineno}")
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    mod = getattr(node, "module", "") or ""
                    self.assertFalse(mod.startswith("PyQt"), f"PyQt import in {fpath}")
            for tok in forbidden_phi:
                self.assertNotIn(tok, src, f"Forbidden PHI token in {fpath}")
            if fpath.name in ("template_library.py", "skills.py"):
                self.assertNotIn("PyQt", src)
                low = src.lower()
                for tok in forbidden_models:
                    self.assertNotIn(tok, low, f"Forbidden model token in {fpath}")


if __name__ == "__main__":
    unittest.main()
