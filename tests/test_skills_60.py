"""
Comprehensive Unit & Integration Tests for Multi-Writer ScribeMind 60-Skill
Unified Catalogue (Suites A–J, including 14 Fiction & Narrative Craft Skills),
Always-On Auto-Skill Router, Whole-Project Cross-Module Context Indexing, and
Rootless Project-Jailed Manuscript & Cross-Module Interaction.

License: MIT
Dependencies: stdlib + multi_writer (100% headless-safe, zero PyQt required)
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import pathlib
import shutil
import sqlite3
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
    VALID_SKILL_MODULES,
    VALID_SKILL_SCOPES,
    ManuscriptEditAction,
    ManuscriptInteraction,
    OfflineAISkill,
    ProjectContextSnapshot,
    ProjectEditAction,
    SkillRegistry,
    accept_criticmarkup_changes,
    build_full_project_context,
    delete_custom_skill,
    estimate_token_count,
    get_skill,
    list_skills,
    list_skills_by_suite,
    list_suites,
    load_custom_skills,
    parse_custom_skill_markdown,
    reject_criticmarkup_changes,
    route_relevant_skills,
    run_auto_routed_skills,
    save_custom_skill,
)
from multi_writer.core.project import MultiWriterProject
from multi_writer.core.security import SecurityError


EXPECTED_60_SKILLS = [
    # Suite A (6)
    ("workspace_onboarding_coach", "A"),
    ("cross_editor_format_troubleshooter", "A"),
    ("import_migration_repair_advisor", "A"),
    ("project_health_safety_advisor", "A"),
    ("template_and_style_selector", "A"),
    ("offline_runtime_and_ram_tuner", "A"),
    # Suite B (6)
    ("research_question_hypothesis_spine", "B"),
    ("chapter_outline_architect", "B"),
    ("cross_chapter_continuity", "B"),
    ("section_altitude_and_redundancy_guard", "B"),
    ("acronym_and_nomenclature_auditor", "B"),
    ("executive_summarizer", "B"),
    # Suite C (8)
    ("academic_rigor_style", "C"),
    ("anti_slop_de_ai_humanizer", "C"),
    ("ai_signature_watermark_auditor", "C"),
    ("ai_provenance_c2pa_and_forensics_playbook", "C"),
    ("conciseness_bloat_trimmer", "C"),
    ("dialect_and_grammar_consistency_auditor", "C"),
    ("readability_and_cognitive_load_coach", "C"),
    ("tone_and_audience_calibrator", "C"),
    # Suite D (6)
    ("data_figures_citations", "D"),
    ("results_table_narrator", "D"),
    ("statistical_rigour_and_fallacy_hunter", "D"),
    ("equation_notation_and_symbol_auditor", "D"),
    ("methods_reproducibility_auditor", "D"),
    ("table_and_figure_caption_splitter", "D"),
    # Suite E (5)
    ("sql_calc_notebook_copilot", "E"),
    ("gridcalc_formula_and_budget_copilot", "E"),
    ("labbench_notebook_and_code_copilot", "E"),
    ("dataloom_etl_recipe_advisor", "E"),
    ("vectorplot_and_flowsketch_designer", "E"),
    # Suite F (5)
    ("latex_biblatex_auditor", "F"),
    ("citation_highlight_entailment", "F"),
    ("literature_gap_and_synthesis_mapper", "F"),
    ("nexusgraph_knowledge_linker", "F"),
    ("memodeck_study_card_generator", "F"),
    # Suite G (4)
    ("typeset_latex_log_troubleshooter", "G"),
    ("folio_docx_and_print_layout_auditor", "G"),
    ("booktabs_and_table_clarity_refiner", "G"),
    ("pressforge_epub_and_print_preflight", "G"),
    # Suite H (5)
    ("peer_reviewer_viva_interrogator", "H"),
    ("viva_voce_oral_defence_coach", "H"),
    ("reviewer_rebuttal_drafter", "H"),
    ("journal_submission_and_reporting_gate", "H"),
    ("slides_abstract_distiller", "H"),
    # Suite I (3)
    ("privacy_phi_popia_deid_reviewer", "I"),
    ("ethics_consent_and_ai_governance_auditor", "I"),
    ("three_way_merge_and_review_mediator", "I"),
    # Suite J (14)
    ("creative_scene_craft", "J"),
    ("fiction_continuity_pacing", "J"),
    ("scenescript_screenplay_formatter_coach", "J"),
    ("world_bible_and_character_consistency_guard", "J"),
    ("dialogue_subtext_and_voice_distinctor", "J"),
    ("show_dont_tell_and_sensory_immersion", "J"),
    ("pov_and_psychic_distance_guard", "J"),
    ("plot_hole_and_chekhov_tracker", "J"),
    ("character_arc_and_motivation_auditor", "J"),
    ("opening_hook_and_chapter_cliffhanger_coach", "J"),
    ("emotional_beat_and_tension_curve_mapper", "J"),
    ("info_dump_and_exposition_integrator", "J"),
    ("genre_tropes_and_reader_promise_auditor", "J"),
    ("blurb_query_and_synopsis_pitcher", "J"),
]

EXPECTED_SUITE_K_SKILLS = [
    # Suite K (5 Domain-Specialist Document-Type Coaches)
    ("technical_docs_sop_and_rfc_auditor", "K"),
    ("grant_proposal_and_specific_aims_coach", "K"),
    ("nonfiction_book_and_policy_brief_coach", "K"),
    ("career_cv_and_executive_comms_coach", "K"),
    ("stageplay_poetry_and_prose_rhythm_coach", "K"),
]

EXPECTED_67_SKILLS = EXPECTED_60_SKILLS + EXPECTED_SUITE_K_SKILLS
EXPECTED_66_SKILLS = EXPECTED_67_SKILLS

LEGACY_15_IDS = [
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


def _make_luhn_sa_id(prefix12: str = "900101500908") -> str:
    """Computes a synthetic Luhn-valid 13-digit SA ID string strictly for offline unit testing."""
    total = 0
    for idx, ch in enumerate(prefix12):
        d = int(ch)
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    check = (10 - (total % 10)) % 10
    return f"{prefix12}{check}"


def _build_academic_bundle() -> dict:
    sa_id = _make_luhn_sa_id()
    ch1_text = (
        "# Chapter 1: Introduction & Methods\n\n"
        "### Skipped Level Heading\n\n"
        "In this study we address RQ1 and RQ3 and Hypothesis 1. "
        "We delve into a multifaceted tapestry that underscores a robust framework, "
        "not merely to improve sensitivity, but rather to foster seamless workflows. "
        "Moreover, the cohort was analyzed carefully in order to optimize the program "
        "while documenting every algorithmic detail across all 505 samples in the benchmark "
        "where calls were evaluated against orthogonal microarray validation standards. "
        "The model was trained twice. The output was verified quickly.\n\n"
        "We also define Genomic Quality Index (GQI) after already using GQI earlier, "
        "and later redefine Genomic Quality Score (GQI). "
        "Our pipeline achieved sensitivity of 96% with p = 0.000 and AUC = 1.15 "
        "(trending toward significance, p = 0.07). This correlates with outcome and proves causation. "
        "We run CatBoost cross-validation with no seed from /home/researcher/project/data.tsv.\n\n"
        "\\begin{equation}\n"
        "y = \\frac{log(x)}{N}\n"
        "\\label{eq:loss}\n"
        "\\end{equation}\n"
        "where N denotes sample size and later where N denotes normalization constant.\n\n"
        "\\begin{tabular}{|l|r|}\n"
        "\\hline\n"
        "Caller & Recall \\\\\n"
        "\\hline\n"
        "Ensemble & 0.96 \\\\\n"
        "\\end{tabular}\n"
        "\\resizebox{\\textwidth}{!}{table}\n\n"
        "| C1 | C2 | C3 | C4 | C5 | C6 | C7 | C8 |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
        "| 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |\n\n"
        "Formula =SUM(A1:A10)/B1 and =VLOOKUP(A2,B1:C9,2) returned #DIV/0! and =SUM(A1:A5.\n\n"
        "```python\n"
        "import random\n"
        "from math import *\n"
        "val = random.random()\n"
        "try:\n"
        "    x = 1 / 0\n"
        "except Exception:\n"
        "    pass\n"
        "```\n\n"
        "```mermaid\n"
        "flowchart TD\n"
        "    A[Input Data (Raw)] --> B[Model]\n"
        "```\n\n"
        "See [[Missing Concept]] and #Genomics vs #genomics and \\parencite{smith2024} "
        "and \\cite{missing2099}. "
        "![](https://example.org/hotlink.jpg)\n"
        "<!-- section:landscape -->\n"
        "<<<<<<< HEAD\n"
        "Draft A\n"
        "=======\n"
        "Draft B\n"
        ">>>>>>> branch\n"
        "{>>Reviewer 1: Clarify confidence interval bounds.<<}\n"
        f"Synthetic test record Patient Name: Jane Doe ID {sa_id} with key ghp_abcdefghijklmnopqrstuvwxyz123456.\n"
        "As an AI language model, [INSERT TABLE HERE].\n"
        "Legacy import artifact Ã© and <w:p> and C:\\Users\\Writer\\file.docx.\n"
    )
    ch2_text = (
        "# Chapter 2: Results & Discussion\n\n"
        "We revisit RQ1 with 490 samples. "
        "We delve into a multifaceted tapestry that underscores a robust framework, "
        "not merely to improve sensitivity, but rather to foster seamless workflows. "
        "Smith (2012) reported recall. Jones (2014) reported precision. Brown (2015) reported specificity.\n"
        "**Figure 1:** This is a single sprawling caption without a clean opening sentence "
        "that keeps running across dozens and dozens of descriptive words explaining every axis, "
        "cohort split, colour legend, outlier point, confidence interval band, and supplemental "
        "annotation threshold without splitting title from detailed figure notes across all panels "
        "in the study.\n"
        "See Figure 3 for details.\n"
    )
    return {
        "binder": {
            "chapters": [
                {"id": "ch1", "title": "Chapter 1: Methods", "text": ch1_text, "word_count": len(ch1_text.split()), "synopsis": ""},
                {"id": "ch2", "title": "Chapter 2: Results", "text": ch2_text, "word_count": len(ch2_text.split()), "synopsis": "Results summary."},
            ],
            "characters_world": [],
            "research_notes": [
                {"title": "Lab Log", "text": "! Undefined control sequence\nOverfull \\hbox (14.2pt too wide)\nTODO: Fix equation."},
            ],
            "total_words": len(ch1_text.split()) + len(ch2_text.split()),
        },
        "references": [
            {
                "citekey": "smith2024",
                "title": "Exome Benchmark Sensitivity",
                "year": "2014",
                "abstract": "Exome sensitivity benchmark on 505 samples.",
                "notes": "",
                "highlights": [{"quote": "Ensemble sensitivity reached 96% on 505 samples.", "note": "Key result"}],
            },
            {
                "citekey": "uncited2010",
                "title": "Early Microarray Baseline",
                "year": "2010",
                "abstract": "Microarray CNV baseline.",
                "notes": "",
                "highlights": [],
            },
        ],
        "plottr": {"plotlines": [], "columns": [], "cards": []},
        "data_studio": {
            "has_dataset": True,
            "name": "cohort_metrics",
            "columns": ["Sample ID", "Recall", "Recall", "Date"],
            "col_types": {"Sample ID": "text", "Recall": "float", "Date": "text"},
            "row_count": 505,
            "sample_rows": [["S1", "0.96", "0.96", "01/02/2025"], ["S2", "NA", "#DIV/0!", "03/04/2025"]],
            "numeric_stats": {"Recall": {"n": 505, "min": 0.72, "max": 0.99, "mean": 0.91}},
            "plot_config": {},
            "last_math_report": "Recall mean=0.91",
        },
        "shelf_assets": [
            {"title": "Lossy Chart", "caption": "Overview chart.", "label": "fig:lossy", "file_path": "figures/chart.jpg"},
            {"title": "Clean Vector", "caption": "Vector plot.", "label": "fig:vec", "file_path": "figures/plot.svg"},
        ],
        "diagnostics": {
            "issue_count": 2,
            "categories": ["LaTeX Log"],
            "sections": {"LaTeX Log": ["! Undefined control sequence", "Overfull \\hbox (12pt too wide)"]},
        },
        "summary": {
            "chapters": 2,
            "research_notes": 1,
            "characters_world": 0,
            "references": 2,
            "plottr_cards": 0,
            "datasets": 1,
            "figures_tables": 2,
            "total_words": len(ch1_text.split()) + len(ch2_text.split()),
        },
        "active_doc_id": "ch1",
    }


def _build_fiction_bundle() -> dict:
    ch1 = (
        "# Chapter 1: The Glass Citadel\n\n"
        "Elena woke up to the alarm clock and stared in the mirror, brushing hair from Elena's green eyes. "
        "She saw the rusted dagger on the desk and slipped the brass key into her pocket. "
        "She felt furious and she was terrified about the chosen one prophecy. "
        "Elena thought Marcus was hiding the cipher. Marcus wondered why Elena never trusted him, "
        "and he suspected she knew the secret. She felt cold dread while he realized the trap was closing.\n\n"
        "\"As you know, you are my brother, and for the past ten years the empire of Valen ruled us,\" Elena exclaimed angrily.\n"
        "\"I never wanted this crown,\" Marcus snarled bitterly.\n"
        "\"Wait here.\"\n"
        "\"No.\"\n"
        "\"Stay.\"\n"
        "\"Never.\"\n"
        "\"Listen.\"\n"
        "\"Fine.\"\n\n"
        "Centuries ago, the empire of Valen was founded in the year 412 according to legend. "
        "The elders had built seven towers, had forged the ancient pact, had sealed the northern gates, "
        "and had ruled the valley for generations while the system worked by strict blood tithes. "
        "She had no choice and watched helplessly as she was dragged from the hall. "
        "At last Elena went to sleep.\n"
    )
    ch2 = (
        "# Chapter 2: Quiet Corridors\n\n"
        "Kaelen walked down the hallway past Elena's blue eyes. Kaelin checked the quiet corridor. "
        "There was a chair by the window. Everything stayed calm and ordinary through the afternoon. "
        "Little did he know what waited ahead, and she let out a breath she didn't know she was holding. "
        "She walked away.\n"
    )
    ch3 = (
        "# Chapter 3: Another Calm Afternoon\n\n"
        "The corridor stayed quiet and peaceful as the clouds drifted over the courtyard. "
        "Nothing stirred in the calm garden while tea cooled beside the ledger. "
        "He closed his eyes and went home.\n"
    )
    return {
        "binder": {
            "chapters": [
                {"id": "f1", "title": "Chapter 1: The Glass Citadel", "text": ch1, "word_count": len(ch1.split()), "pov_character": "Elena", "goal": "", "conflict": "", "outcome": "", "synopsis": ""},
                {"id": "f2", "title": "Chapter 2: Quiet Corridors", "text": ch2, "word_count": len(ch2.split()), "pov_character": "Kaelen", "goal": "", "conflict": "", "outcome": "", "synopsis": ""},
                {"id": "f3", "title": "Chapter 3: Another Calm Afternoon", "text": ch3, "word_count": len(ch3.split()), "pov_character": "Kaelen", "goal": "", "conflict": "", "outcome": "", "synopsis": ""},
            ],
            "characters_world": [
                {"title": "Elena", "text": "Protagonist with green eyes."},
                {"title": "Captain Thorne", "text": "Unused navy officer."},
            ],
            "research_notes": [],
            "total_words": len(ch1.split()) + len(ch2.split()) + len(ch3.split()),
        },
        "references": [],
        "plottr": {
            "plotlines": [{"id": "p1", "title": "Main Arc"}],
            "columns": [{"id": "c1", "title": "Act I"}],
            "cards": [
                {"title": "Vault Heist", "characters": ["Elena", "Inspector Vance"], "places": ["Glass Citadel"], "completed": False},
            ],
        },
        "data_studio": None,
        "shelf_assets": [],
        "summary": {"chapters": 3, "characters_world": 2, "plottr_cards": 1, "total_words": len(ch1.split()) + len(ch2.split()) + len(ch3.split())},
        "active_doc_id": "f1",
    }


def _build_screenplay_bundle() -> dict:
    script = (
        "FADE IN:\n\n"
        "int. rain-soaked archive room\n\n"
        "WE SEE ELENA step across the flooded tile floor while CAMERA PANS slowly across stacks "
        "of mildewed journals, flickering fluorescent tubes, rusted filing cabinets, shattered glass, "
        "and scattered index cards drifting toward the floor drain in an overly dense six-line "
        "action block that keeps describing every tiny prop and camera movement in exhaustive prose.\n\n"
        "EXT. ROOFTOP HELIPAD - NIGHT\n\n"
        "ELENA\n"
        "(wryly)\n"
        "We need to talk about every single event from the last decade of this investigation "
        "because if I do not deliver a seventy-word uninterrupted exposition monologue right now "
        "then nobody in the audience will understand how the courier slipped past the harbour "
        "checkpoint with the encrypted ledger before the storm cut all radio relays across the bay "
        "and trapped both teams inside the quarantine perimeter overnight.\n"
        "(softly)\n"
        "(angrily)\n"
        "(quietly)\n"
    )
    return {
        "binder": {
            "chapters": [{"id": "s1", "title": "Pilot Episode", "text": script, "word_count": len(script.split())}],
            "characters_world": [{"title": "Elena", "text": "Lead investigator."}],
            "research_notes": [],
            "total_words": len(script.split()),
        },
        "references": [],
        "plottr": {"plotlines": [], "columns": [], "cards": []},
        "data_studio": None,
        "shelf_assets": [],
        "summary": {"chapters": 1, "total_words": len(script.split())},
        "active_doc_id": "s1",
    }


class TestUnified60SkillCatalogueMetadata(unittest.TestCase):
    """Validates all 60 skills, Suites A–J counts, compact token budgets, aliases, and AST hygiene."""

    def test_exact_60_builtin_skills_suites_metadata_and_token_budgets(self):
        self.assertEqual(len(BUILTIN_SKILLS), 67)
        actual_pairs = [(s.skill_id, s.suite) for s in BUILTIN_SKILLS]
        self.assertEqual(actual_pairs, EXPECTED_67_SKILLS)

        # Every legacy 15 skill ID remains present and callable
        actual_ids = {s.skill_id for s in BUILTIN_SKILLS}
        self.assertEqual(len(actual_ids), 67)
        for legacy_id in LEGACY_15_IDS:
            self.assertIn(legacy_id, actual_ids)
            self.assertIsNotNone(get_skill(legacy_id))

        # Exact suite distribution A..K = 6,6,8,6,5,5,4,5,3,14,5
        suites = list_suites()
        self.assertEqual(len(suites), 11)
        expected_counts = {
            "A": 6, "B": 6, "C": 8, "D": 6, "E": 5, "F": 5,
            "G": 4, "H": 5, "I": 3, "J": 14, "K": 5,
        }
        for info in suites:
            code = info["code"]
            self.assertEqual(info["count"], expected_counts[code])
            self.assertEqual(len(list_skills_by_suite(code)), expected_counts[code])
            self.assertEqual(len(list_skills_by_suite(f"Suite {code}")), expected_counts[code])

        # Every skill satisfies compact <=220 token budget & structural metadata invariants
        for sk in BUILTIN_SKILLS:
            self.assertIn(sk.suite, SKILL_SUITES)
            self.assertEqual(sk.category, SKILL_SUITES[sk.suite]["category"])
            self.assertTrue(sk.name.strip())
            self.assertTrue(sk.description.strip())
            self.assertIn(sk.scope, VALID_SKILL_SCOPES)
            self.assertGreaterEqual(len(sk.modules), 1)
            for mod in sk.modules:
                self.assertIn(mod, VALID_SKILL_MODULES)
            self.assertTrue(sk.builtin)
            self.assertTrue(callable(sk.precheck_fn), f"{sk.skill_id} missing precheck_fn")
            self.assertGreaterEqual(sk.temperature, 0.0)
            self.assertLessEqual(sk.temperature, 1.0)
            self.assertGreaterEqual(sk.max_predict, 128)
            toks = estimate_token_count(sk.system_prompt)
            self.assertLess(toks, 220, f"{sk.skill_id} system_prompt too long ({toks} tokens)")
            as_dict = sk.to_dict()
            self.assertEqual(as_dict["suite"], sk.suite)
            self.assertEqual(as_dict["category"], sk.category)
            self.assertTrue(as_dict["has_precheck"])

    def test_canonical_aliases_resolve_cleanly(self):
        self.assertGreaterEqual(len(SKILL_ALIASES), 40)
        for alias, target_id in SKILL_ALIASES.items():
            resolved = get_skill(alias)
            self.assertIsNotNone(resolved, f"Alias '{alias}' did not resolve")
            self.assertEqual(resolved.skill_id, target_id)
            self.assertEqual(SkillRegistry.get_skill(alias.upper()).skill_id, target_id)

    def test_ast_and_zero_phi_zero_pyqt_zero_eval_hygiene(self):
        checked_files = [
            pathlib.Path(REPO_ROOT) / "multi_writer" / "ai" / "skills.py",
            pathlib.Path(REPO_ROOT) / "tests" / "test_skills_60.py",
        ]
        forbidden_phi = ("EG" + "AF", "EG" + "AN", "D3" + "S")
        forbidden_models = ("q" + "wen", "d" + "eepseek", "b" + "aichuan", "c" + "hatglm", "y" + "i:")

        for fpath in checked_files:
            src = fpath.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(fpath))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    self.assertFalse(
                        len(node.body) == 1 and isinstance(node.body[0], ast.Pass),
                        f"Silent except:pass in {fpath}:{node.lineno}",
                    )
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("eval", "exec"), f"Dynamic eval/exec call in {fpath}:{node.lineno}")
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    mod_name = getattr(node, "module", "") or ""
                    self.assertFalse(mod_name.startswith("PyQt"), f"PyQt import in {fpath}")
            for tok in forbidden_phi:
                self.assertNotIn(tok, src, f"Forbidden PHI token in {fpath}")
            if fpath.name == "skills.py":
                self.assertNotIn("PyQt", src)
                low = src.lower()
                for tok in forbidden_models:
                    self.assertNotIn(tok, low, f"Forbidden model family token in {fpath}")


class TestAll60PrechecksAcrossBundles(unittest.TestCase):
    """Runs all 60 deterministic pre-checks across academic, fiction, and screenplay bundles."""

    def test_all_60_prechecks_return_valid_structured_dicts_on_all_three_bundles(self):
        bundles = {
            "academic": _build_academic_bundle(),
            "fiction": _build_fiction_bundle(),
            "screenplay": _build_screenplay_bundle(),
        }
        for bname, bundle in bundles.items():
            for sk in BUILTIN_SKILLS:
                res = sk.precheck_fn(bundle)
                self.assertIsInstance(res, dict, f"{sk.skill_id} failed on {bname}")
                self.assertIn("summary_markdown", res)
                self.assertIn("findings", res)
                self.assertIn("metrics", res)
                self.assertIn("Deterministic Pre-Check", res["summary_markdown"])
                self.assertIsInstance(res["findings"], list)
                self.assertIsInstance(res["metrics"], dict)
                for f in res["findings"]:
                    self.assertIn(f["severity"], ("error", "warn", "info"))
                    self.assertTrue(str(f["category"]).strip())
                    self.assertTrue(str(f["message"]).strip())

    def test_academic_suites_a_through_i_catch_real_defects(self):
        b = _build_academic_bundle()

        m_mig = get_skill("import_migration_repair_advisor").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(m_mig["mojibake_hits"], 1)
        self.assertGreaterEqual(m_mig["residual_markup_hits"], 1)
        self.assertGreaterEqual(m_mig["windows_path_hits"], 1)
        self.assertFalse(m_mig["migration_clean"])

        m_spine = get_skill("research_question_hypothesis_spine").precheck_fn(b)["metrics"]
        self.assertIn("RQ3", m_spine["orphan_rqs"])
        self.assertIn("RQ1->RQ3", m_spine["numbering_gaps"])

        m_alt = get_skill("section_altitude_and_redundancy_guard").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(m_alt["repeated_shingle_pairs"], 1)
        self.assertGreaterEqual(m_alt["methods_results_leaks"], 1)

        m_acr = get_skill("acronym_and_nomenclature_auditor").precheck_fn(b)["metrics"]
        self.assertIn("GQI", m_acr["re_expanded_acronyms"])
        self.assertIn("GQI", m_acr["colliding_acronyms"])

        m_slop = get_skill("anti_slop_de_ai_humanizer").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(len(m_slop["slop_lexicon_hits"]), 3)
        self.assertGreaterEqual(m_slop["not_x_but_y_hits"], 1)

        m_stat = get_skill("statistical_rigour_and_fallacy_hunter").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(m_stat["invalid_p_zero_count"], 1)
        self.assertGreaterEqual(m_stat["spin_phrase_count"], 1)
        self.assertGreaterEqual(len(m_stat["out_of_range_metrics"]), 1)
        self.assertGreaterEqual(m_stat["causal_overreach_count"], 1)

        m_eq = get_skill("equation_notation_and_symbol_auditor").precheck_fn(b)["metrics"]
        self.assertIn("log", m_eq["bare_math_functions"])
        self.assertIn("N", m_eq["symbol_collisions"])

        m_meth = get_skill("methods_reproducibility_auditor").precheck_fn(b)["metrics"]
        self.assertTrue(m_meth["mentions_stochastic_ml"])
        self.assertFalse(m_meth["has_random_seed"])
        self.assertGreaterEqual(m_meth["personal_path_leaks"], 1)

        m_grid = get_skill("gridcalc_formula_and_budget_copilot").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(len(m_grid["spreadsheet_error_tokens"]), 1)
        self.assertGreaterEqual(m_grid["unguarded_divisions"], 1)
        self.assertGreaterEqual(m_grid["legacy_vlookup_hits"], 1)
        self.assertGreaterEqual(m_grid["unbalanced_formula_parens"], 1)

        m_lab = get_skill("labbench_notebook_and_code_copilot").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(m_lab["silent_except_count"], 1)
        self.assertGreaterEqual(m_lab["unseeded_rng_count"], 1)
        self.assertGreaterEqual(m_lab["wildcard_import_count"], 1)

        m_etl = get_skill("dataloom_etl_recipe_advisor").precheck_fn(b)["metrics"]
        self.assertIn("recall", m_etl["duplicate_columns"])
        self.assertGreaterEqual(m_etl["null_sentinel_cells"], 1)
        self.assertGreaterEqual(m_etl["ambiguous_dates"], 1)

        m_viz = get_skill("vectorplot_and_flowsketch_designer").precheck_fn(b)["metrics"]
        self.assertIn("Lossy Chart", m_viz["lossy_raster_assets"])
        self.assertGreaterEqual(len(m_viz["mermaid_syntax_warnings"]), 1)

        m_nex = get_skill("nexusgraph_knowledge_linker").precheck_fn(b)["metrics"]
        self.assertIn("Missing Concept", m_nex["broken_wikilinks"])
        self.assertIn("genomics", m_nex["case_duplicate_tags"])

        m_log = get_skill("typeset_latex_log_troubleshooter").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(m_log["fatal_error_count"], 1)
        self.assertGreaterEqual(m_log["overfull_hbox_count"], 1)

        m_folio = get_skill("folio_docx_and_print_layout_auditor").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(m_folio["heading_skips"], 1)
        self.assertGreaterEqual(m_folio["wide_tables_in_portrait"], 1)

        m_bt = get_skill("booktabs_and_table_clarity_refiner").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(m_bt["vertical_rule_tables"], 1)
        self.assertGreaterEqual(m_bt["hline_tables"], 1)
        self.assertGreaterEqual(m_bt["resizebox_minification_hits"], 1)

        m_pf = get_skill("pressforge_epub_and_print_preflight").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(m_pf["missing_alt_text_images"], 1)
        self.assertGreaterEqual(len(m_pf["external_image_urls"]), 1)
        self.assertFalse(m_pf["preflight_pass"])

        r_priv = get_skill("privacy_phi_popia_deid_reviewer").precheck_fn(b)
        self.assertGreaterEqual(r_priv["metrics"]["sa_id_hits"], 1)
        self.assertGreaterEqual(r_priv["metrics"]["secret_token_hits"], 1)
        self.assertGreaterEqual(r_priv["metrics"]["personal_path_hits"], 1)
        self.assertFalse(r_priv["metrics"]["privacy_clean"])
        # Matched secrets & IDs must NEVER appear unredacted in summary_markdown!
        self.assertNotIn("ghp_abcdefghijklmnopqrstuvwxyz123456", r_priv["summary_markdown"])
        self.assertNotIn(_make_luhn_sa_id(), r_priv["summary_markdown"])

        m_eth = get_skill("ethics_consent_and_ai_governance_auditor").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(m_eth["unedited_ai_artifacts"], 1)
        self.assertGreaterEqual(m_eth["placeholder_brackets"], 1)

        m_mrg = get_skill("three_way_merge_and_review_mediator").precheck_fn(b)["metrics"]
        self.assertGreaterEqual(m_mrg["merge_conflict_blocks"], 1)
        self.assertFalse(m_mrg["merge_ready"])

    def test_all_60_skills_execute_via_offline_ai_engine_heuristic_mode(self):
        with tempfile.TemporaryDirectory(prefix="mw_skills60_eng_") as td:
            proj = MultiWriterProject(td)
            proj.initialize_new("60-Skill Smoke Project", template="empty")
            ms = proj.add_item("Manuscript", "folder")
            ch = proj.add_item("Chapter 1", "text", parent_id=ms.id)
            proj.save_text(ch.id, "# Chapter 1\n\nElena saw the rusted key and checked p = 0.04 on 50 samples.\n")
            proj.save(force=True)
            eng = OfflineAIEngine(LocalAIConfig(backend="heuristic_only"))
            for sk in BUILTIN_SKILLS:
                out = eng.run_skill(sk.skill_id, proj, active_doc_id=ch.id)
                self.assertTrue(out.success, f"OfflineAIEngine.run_skill failed for {sk.skill_id}")
                self.assertEqual(out.data["skill_id"], sk.skill_id)
                self.assertIn("Deterministic Pre-Check", out.data["feedback"])
            proj.release_lock()


class TestAll14FictionAndScreenplayCraftPrechecks(unittest.TestCase):
    """Verifies every single one of the 14 Suite J fiction & screenplay pre-checks catches real craft defects."""

    def test_all_14_suite_j_skills_detect_targeted_craft_defects(self):
        fb = _build_fiction_bundle()
        sb = _build_screenplay_bundle()

        # 1. creative_scene_craft
        m1 = get_skill("creative_scene_craft").precheck_fn(fb)["metrics"]
        self.assertGreaterEqual(len(m1["missing_gco_scenes"]), 1)
        self.assertGreaterEqual(m1["filter_word_count"], 1)

        # 2. fiction_continuity_pacing
        m2 = get_skill("fiction_continuity_pacing").precheck_fn(fb)["metrics"]
        self.assertIn("Captain Thorne", m2["unmentioned_bible"])
        self.assertEqual(m2["chapters"], 3)

        # 3. scenescript_screenplay_formatter_coach
        m3 = get_skill("scenescript_screenplay_formatter_coach").precheck_fn(sb)["metrics"]
        self.assertEqual(m3["slugline_count"], 2)
        self.assertGreaterEqual(m3["malformed_sluglines"], 1)
        self.assertGreaterEqual(m3["missing_time_of_day"], 1)
        self.assertGreaterEqual(m3["action_block_walls"], 1)
        self.assertGreaterEqual(m3["camera_direction_hits"], 2)
        self.assertGreaterEqual(m3["long_monologues"], 1)
        self.assertGreaterEqual(m3["parenthetical_count"], 4)

        # 4. world_bible_and_character_consistency_guard
        m4 = get_skill("world_bible_and_character_consistency_guard").precheck_fn(fb)["metrics"]
        self.assertGreaterEqual(len(m4["trait_contradictions"]), 1)
        self.assertTrue(any("Kaelen" in p and "Kaelin" in p for p in m4["name_spelling_variants"]))
        self.assertIn("Inspector Vance", m4["arcboard_missing_bible"])

        # 5. dialogue_subtext_and_voice_distinctor
        m5 = get_skill("dialogue_subtext_and_voice_distinctor").precheck_fn(fb)["metrics"]
        self.assertGreaterEqual(m5["fancy_tag_count"], 2)
        self.assertGreaterEqual(m5["on_the_nose_hits"], 1)
        self.assertGreaterEqual(m5["floating_dialogue_runs"], 1)

        # 6. show_dont_tell_and_sensory_immersion
        m6 = get_skill("show_dont_tell_and_sensory_immersion").precheck_fn(fb)["metrics"]
        self.assertGreaterEqual(m6["filter_word_count"], 2)
        self.assertGreaterEqual(m6["emotion_telling_count"], 2)

        # 7. pov_and_psychic_distance_guard (head-hopping!)
        m7 = get_skill("pov_and_psychic_distance_guard").precheck_fn(fb)["metrics"]
        self.assertTrue(m7["head_hopping_detected"])
        self.assertIn("Elena", m7["interiority_actors"])
        self.assertIn("Marcus", m7["interiority_actors"])

        # 8. plot_hole_and_chekhov_tracker (dangling setups!)
        m8 = get_skill("plot_hole_and_chekhov_tracker").precheck_fn(fb)["metrics"]
        self.assertGreaterEqual(len(m8["dangling_setups"]), 2)
        self.assertGreaterEqual(m8["incomplete_plot_cards"], 1)

        # 9. character_arc_and_motivation_auditor
        m9 = get_skill("character_arc_and_motivation_auditor").precheck_fn(fb)["metrics"]
        self.assertGreaterEqual(m9["passive_reactive_count"], 2)
        self.assertEqual(m9["missing_goal_chapters"], 3)

        # 10. opening_hook_and_chapter_cliffhanger_coach
        m10 = get_skill("opening_hook_and_chapter_cliffhanger_coach").precheck_fn(fb)["metrics"]
        self.assertGreaterEqual(len(m10["weak_opening_chapters"]), 1)
        self.assertGreaterEqual(len(m10["flat_ending_chapters"]), 2)

        # 11. emotional_beat_and_tension_curve_mapper (flat tension curve!)
        flat_bundle = {
            "binder": {
                "chapters": [
                    {"id": "c1", "title": "Ch 1", "text": "The quiet hall remained calm and orderly throughout the afternoon while tea cooled on the wooden table beside the window."},
                    {"id": "c2", "title": "Ch 2", "text": "The quiet yard remained calm and orderly throughout the afternoon while birds perched on the stone fence beside the garden."},
                    {"id": "c3", "title": "Ch 3", "text": "The quiet room remained calm and orderly throughout the afternoon while dust drifted past the linen curtain beside the desk."},
                ],
            },
        }
        m11 = get_skill("emotional_beat_and_tension_curve_mapper").precheck_fn(flat_bundle)["metrics"]
        self.assertTrue(m11["flat_curve_detected"])
        self.assertEqual(m11["beat_count"], 3)

        # 12. info_dump_and_exposition_integrator
        m12 = get_skill("info_dump_and_exposition_integrator").precheck_fn(fb)["metrics"]
        self.assertGreaterEqual(m12["info_dump_paragraphs"], 1)
        self.assertGreaterEqual(m12["pluperfect_overload_paragraphs"], 1)

        # 13. genre_tropes_and_reader_promise_auditor
        m13 = get_skill("genre_tropes_and_reader_promise_auditor").precheck_fn(fb)["metrics"]
        self.assertGreaterEqual(len(m13["cliche_trope_hits"]), 2)

        # 14. blurb_query_and_synopsis_pitcher
        m14 = get_skill("blurb_query_and_synopsis_pitcher").precheck_fn(fb)["metrics"]
        self.assertIn("Elena", m14["top_characters"])
        self.assertFalse(m14["has_corkboard_synopses"])


class TestAlwaysOnAutoSkillRouter(unittest.TestCase):
    """Tests Always-On Zero-RAM Auto-Skill Router across domains, manual pinning, and custom .md skills."""

    def test_auto_router_accuracy_speed_compact_budget_and_manual_pin(self):
        # (a) LaTeX + statistics prompt
        t0 = time.monotonic()
        r_tex = route_relevant_skills(
            "Audit my LaTeX booktabs table, BibLaTeX citations, and p-value statistical rigour",
            r"\begin{tabular}{|l|r|}\hline p = 0.000 & \parencite{smith2024} \\ \end{tabular}",
            top_k=3,
        )
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        self.assertLess(elapsed_ms, 500.0)
        tex_ids = [r["skill_id"] for r in r_tex]
        self.assertEqual(len(tex_ids), 3)
        self.assertTrue(
            any(sid in tex_ids for sid in ("latex_biblatex_auditor", "booktabs_and_table_clarity_refiner")),
            f"Expected LaTeX/booktabs skill in {tex_ids}",
        )
        self.assertIn("statistical_rigour_and_fallacy_hunter", tex_ids)

        # (b) Fiction head-hopping + pacing prompt
        r_fic = route_relevant_skills(
            "Check my novel for POV head-hopping, filter words, and chapter pacing",
            "\"Stop,\" Elena said. She saw Marcus leave and Marcus wondered if she knew.",
            top_k=3,
        )
        fic_ids = [r["skill_id"] for r in r_fic]
        self.assertIn("pov_and_psychic_distance_guard", fic_ids)
        self.assertTrue(
            any(sid in fic_ids for sid in ("fiction_continuity_pacing", "show_dont_tell_and_sensory_immersion")),
            f"Expected pacing/show-don't-tell in {fic_ids}",
        )

        # (c) Fountain screenplay prompt
        r_scr = route_relevant_skills(
            "Format my Fountain screenplay sluglines and action blocks",
            "INT. ARCHIVE ROOM - NIGHT\nELENA enters.",
            top_k=3,
        )
        self.assertEqual(r_scr[0]["skill_id"], "scenescript_screenplay_formatter_coach")

        # (d) App/security/sync help prompt
        r_ops = route_relevant_skills(
            "Help with KeystoneLock encryption, AnchorWAL recovery, HealthBeacon health, and MirrorLink safety",
            "HealthBeacon check and AnchorWAL WAL status",
            top_k=3,
        )
        ops_ids = [r["skill_id"] for r in r_ops]
        self.assertIn("project_health_safety_advisor", ops_ids)

        # (e) Manual pin override (including canonical alias)
        fb = _build_fiction_bundle()
        pinned = run_auto_routed_skills(fb, prompt="Check pacing", pinned_skill_id="viva_coach")
        self.assertEqual(pinned["mode"], "pinned")
        self.assertEqual([s["skill_id"] for s in pinned["selected_skills"]], ["viva_voce_oral_defence_coach"])
        self.assertLessEqual(pinned["combined_prompt_tokens"], 450)
        self.assertIn("viva_voce_oral_defence_coach", pinned["prechecks"])

        # Auto run combines <=3 skills and keeps combined prompt strictly <=450 tokens
        auto_res = SkillRegistry.auto_route_and_precheck(
            fb,
            prompt="Check head-hopping POV and world bible trait consistency",
            top_k=3,
        )
        self.assertEqual(auto_res["mode"], "auto")
        self.assertEqual(len(auto_res["selected_skills"]), 3)
        self.assertLessEqual(auto_res["combined_prompt_tokens"], 450)
        self.assertIn("ScribeMind Auto-Skill Router", auto_res["transparency_markdown"])
        self.assertEqual(len(auto_res["prechecks"]), 3)

    def test_custom_project_skill_participates_in_auto_routing_and_stays_jailed(self):
        with tempfile.TemporaryDirectory(prefix="mw_skills60_custom_") as td:
            custom = OfflineAISkill(
                skill_id="astronomy_spectroscopy_auditor",
                name="Astronomy Spectroscopy Calibrator",
                description="Audits redshift wavelength calibration and telescope flux units.",
                system_prompt="Audit astronomical spectroscopy redshift tables strictly from verified data.",
                suite="Custom",
                category="Astrophysics",
                builtin=False,
            )
            saved = save_custom_skill(td, custom)
            self.assertTrue(saved.startswith(os.path.join(os.path.realpath(td), "ai_skills")))

            # Custom skill wins auto-routing on matching domain prompt
            routed = route_relevant_skills(
                "Audit telescope spectroscopy redshift flux calibration",
                "Measured redshift z = 2.41 across optical spectroscopy frames.",
                top_k=3,
                project_root=td,
            )
            self.assertIn("astronomy_spectroscopy_auditor", [r["skill_id"] for r in routed])

            # Symlink escape inside ai_skills/ is strictly refused on load & delete
            outside = tempfile.NamedTemporaryFile("w", suffix=".md", delete=False)
            try:
                outside.write("---\nname: Escaped\n---\nSecret")
                outside.close()
                link_path = os.path.join(td, "ai_skills", "symlink_escape.md")
                os.symlink(outside.name, link_path)
                loaded_ids = [s.skill_id for s in load_custom_skills(td)]
                self.assertNotIn("symlink_escape", loaded_ids)
                self.assertFalse(delete_custom_skill(td, "symlink_escape"))
                self.assertTrue(os.path.exists(outside.name))
            finally:
                if os.path.exists(outside.name):
                    os.unlink(outside.name)

            # Cannot overwrite or delete any of the 60 built-in skills
            with self.assertRaises(ValueError):
                save_custom_skill(
                    td,
                    OfflineAISkill(
                        skill_id="pov_and_psychic_distance_guard",
                        name="Hijack",
                        description="Nope",
                        system_prompt="Nope",
                        builtin=False,
                    ),
                )
            self.assertFalse(delete_custom_skill(td, "pov_and_psychic_distance_guard"))
            self.assertTrue(delete_custom_skill(td, "astronomy_spectroscopy_auditor"))


class TestActiveManuscriptInteractionAndCrossModuleContext(unittest.TestCase):
    """Tests active manuscript editing, CriticMarkup accept/reject, snapshot undo, path jailing, and full cross-module indexing."""

    def test_direct_rewrite_comment_block_insert_criticmarkup_and_undo(self):
        original = (
            "# Chapter 1\n\n"
            "The model was analyzed quickly by the team.\n\n"
            "Second paragraph stays intact."
        )
        inter = ManuscriptInteraction()

        # (a) Direct paragraph rewrite + undo restores byte-identical original
        res_dir = inter.rewrite_paragraph(
            original,
            paragraph_index=1,
            new_paragraph="The team analysed the model systematically.",
            mode="direct",
        )
        self.assertTrue(res_dir["success"])
        self.assertIn("The team analysed the model systematically.", res_dir["text"])
        self.assertNotIn("was analyzed quickly", res_dir["text"])
        undone = inter.undo_last()
        self.assertTrue(undone["success"])
        self.assertEqual(undone["restored_text"], original)
        self.assertEqual(
            undone["restored_sha256"],
            hashlib.sha256(original.encode("utf-8")).hexdigest(),
        )

        # (b) Inline comment & block insertion after heading
        res_cmt = inter.insert_comment(
            original,
            "Verify British spelling consistency.",
            anchor_text="analyzed quickly",
        )
        self.assertIn("analyzed quickly{>>ScribeMind: Verify British spelling consistency.<<}", res_cmt["text"])
        res_blk = inter.insert_block(
            original,
            "> **Key Takeaway:** Verified benchmark summary.",
            position="after_heading",
            heading="Chapter 1",
            mode="direct",
        )
        self.assertIn("> **Key Takeaway:** Verified benchmark summary.", res_blk["text"])

        # (c) CriticMarkup tracked-change apply + 1-click Accept / Reject roundtrip
        tracked = inter.rewrite_paragraph(
            original,
            paragraph_index=1,
            new_paragraph="The team analysed the model systematically.",
            mode="tracked",
            comment="Active voice + en-GB",
        )
        self.assertIn("{--The model was analyzed quickly by the team.--}", tracked["text"])
        self.assertIn("{++The team analysed the model systematically.++}", tracked["text"])
        self.assertIn("{>>ScribeMind: Active voice + en-GB<<}", tracked["text"])

        accepted = accept_criticmarkup_changes(tracked["text"])
        self.assertEqual(
            accepted,
            "# Chapter 1\n\nThe team analysed the model systematically.\n\nSecond paragraph stays intact.",
        )
        rejected = reject_criticmarkup_changes(tracked["text"])
        self.assertEqual(rejected, original)

    def test_cross_module_project_indexing_scoped_edits_undo_and_path_jail(self):
        with tempfile.TemporaryDirectory(prefix="mw_skills60_xmod_") as td:
            # Populate artifacts across ALL major Multi-Writer modules inside <project_root>
            files_to_create = {
                "chapters/ch1_intro.md": "# Introduction\n\nInitial thesis paragraph.\n\nSecond paragraph.\n",
                "slides/viva_deck.md": "# Viva Deck\n\n---\n\nKey Results\n",
                "screenplays/pilot.fountain": "INT. LAB - NIGHT\n\nELENA reviews the trace.\n",
                "arcboard/timeline.json": json.dumps({"cards": [{"title": "Act I"}]}),
                "fractalplan/outline.json": json.dumps({"steps": ["One-sentence summary"]}),
                "castbook/elena.md": "# Elena\n\nLead researcher.\n",
                "prosepulse/metrics.json": json.dumps({"flesch": 58.2}),
                "trackboard/tasks.md": "- [ ] Finalise Appendix B\n",
                "nexusgraph/concept_note.md": "Links to [[ch1_intro]] #methods\n",
                "memodeck/cards.json": json.dumps({"cards": [{"q": "What is GQI?", "a": "Quality index"}]}),
                "gridcalc/budget.csv": "Item,Cost\nCompute,1200\n",
                "labbench/analysis.py": "SEED = 42\nprint(SEED)\n",
                "queryforge/summary.sql": "SELECT caller, AVG(recall) FROM benchmarks GROUP BY caller;\n",
                "dataloom/recipe.json": json.dumps({"steps": ["trim", "deduplicate"]}),
                "figures/flow.mmd": "flowchart LR\n    A[Input] --> B[Output]\n",
                "references/library.bib": "@article{smith2024,\n  title={Exome CNV},\n  year={2024}\n}\n",
                "pagelens/highlights.json": json.dumps([{"citekey": "smith2024", "quote": "Recall 96%"}]),
                "diagnostics/carekit.log": "HealthBeacon status: OK\n",
                "reviews/supervisor.mwreview": "{>>Supervisor: Tighten paragraph 1.<<}\n",
                "ai_skills/custom_gate.md": "---\nname: Custom Gate\n---\nCheck domain terminology.\n",
            }
            for rel, content in files_to_create.items():
                full = os.path.join(td, rel)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w", encoding="utf-8") as fh:
                    fh.write(content)

            # Add a real SQLite DB in queryforge/ to verify read-only schema indexing
            db_path = os.path.join(td, "queryforge", "benchmarks.sqlite")
            conn = sqlite3.connect(db_path)
            try:
                conn.execute("CREATE TABLE callers (id INTEGER, name TEXT, recall REAL)")
                conn.commit()
            finally:
                conn.close()

            # Plant an outside-project symlink that MUST be skipped by indexer and blocked by editor
            outside_file = tempfile.NamedTemporaryFile("w", suffix=".md", delete=False)
            try:
                outside_file.write("OUTSIDE SECRET CONTENT")
                outside_file.close()
                os.symlink(outside_file.name, os.path.join(td, "chapters", "escape_link.md"))

                # 1. Whole-project cross-module indexing stays compact & covers every module
                snap = build_full_project_context(td, query="benchmarks recall smith2024", max_chars=2200)
                self.assertIsInstance(snap, ProjectContextSnapshot)
                self.assertLessEqual(len(snap.context_text), 2200)
                for expected_mod in (
                    "writing", "slidecraft", "scenescript", "arcboard", "fractalplan",
                    "castbook", "prosepulse", "trackboard", "nexusgraph", "memodeck",
                    "gridcalc", "labbench", "queryforge", "dataloom", "visuals",
                    "citevault", "pagelens", "diagnostics", "chronodiff", "localmuse_skills",
                ):
                    self.assertIn(expected_mod, snap.module_counts, f"Module '{expected_mod}' not indexed")
                self.assertNotIn("OUTSIDE SECRET CONTENT", snap.context_text)
                qf_previews = " ".join(a["preview"] for a in snap.modules["queryforge"])
                self.assertIn("callers(id, name, recall)", qf_previews)

                # Snapshot converts cleanly to a standard bundle consumable by auto-router
                routed = run_auto_routed_skills(snap.to_bundle(), prompt="Check BibLaTeX citations and screenplay format")
                self.assertLessEqual(routed["combined_prompt_tokens"], 450)

                # 2. Cross-module scoped edits + snapshot undo across 3 different module dirs
                inter = ManuscriptInteraction(project_root=td)
                targets_and_actions = [
                    (
                        "chapters/ch1_intro.md",
                        ProjectEditAction(
                            action_type="rewrite_paragraph",
                            mode="direct",
                            paragraph_index=1,
                            new_text="Revised crystal-clear thesis paragraph.",
                        ),
                    ),
                    (
                        "references/library.bib",
                        ProjectEditAction(
                            action_type="insert_block",
                            mode="direct",
                            position="end",
                            new_text="@article{jones2025,\n  title={Updated Cohort},\n  year={2025}\n}",
                        ),
                    ),
                    (
                        "screenplays/pilot.fountain",
                        ProjectEditAction(
                            action_type="insert_comment",
                            mode="tracked",
                            anchor_text="reviews the trace.",
                            comment="Add sensory sound cue.",
                        ),
                    ),
                ]
                orig_hashes = {}
                snap_ids = []
                for rel, act in targets_and_actions:
                    full = os.path.join(td, rel)
                    orig_bytes = pathlib.Path(full).read_bytes()
                    orig_hashes[rel] = hashlib.sha256(orig_bytes).hexdigest()
                    if act.mode == "tracked":
                        res = inter.apply_tracked_change_criticmarkup(None, act, rel_path=rel)
                    else:
                        res = inter.apply_direct_with_snapshot_undo(None, act, rel_path=rel)
                    self.assertTrue(res["success"])
                    self.assertTrue(os.path.isfile(res["snapshot_path"]))
                    self.assertNotEqual(res["new_sha256"], orig_hashes[rel])
                    snap_ids.append((rel, res["snapshot_id"]))

                # Verify updated contents landed on disk
                self.assertIn("Revised crystal-clear", pathlib.Path(td, "chapters/ch1_intro.md").read_text(encoding="utf-8"))
                self.assertIn("jones2025", pathlib.Path(td, "references/library.bib").read_text(encoding="utf-8"))
                self.assertIn("{>>ScribeMind: Add sensory sound cue.<<}", pathlib.Path(td, "screenplays/pilot.fountain").read_text(encoding="utf-8"))

                # Undo every cross-module edit and prove byte-identical SHA-256 restoration!
                for rel, sid in reversed(snap_ids):
                    u = inter.undo_last(snapshot_id=sid)
                    self.assertTrue(u["success"])
                    restored_hash = hashlib.sha256(pathlib.Path(td, rel).read_bytes()).hexdigest()
                    self.assertEqual(restored_hash, orig_hashes[rel], f"Undo mismatch on {rel}")

                # 3. Path traversal, absolute path, internal dir, and symlink escapes are strictly blocked!
                bad_paths = [
                    "../../outside_escape.md",
                    "/etc/passwd",
                    "chapters/escape_link.md",
                    ".git/config",
                    ".multi_writer_snapshots/evil.snap",
                    "chapters/bad\x00name.md",
                ]
                dummy_action = ProjectEditAction(action_type="insert_block", mode="direct", new_text="bad")
                for bad in bad_paths:
                    with self.assertRaises(SecurityError, msg=f"Path escape was not blocked: {bad}"):
                        inter.apply_direct_with_snapshot_undo(None, dummy_action, rel_path=bad)
                self.assertEqual(pathlib.Path(outside_file.name).read_text(encoding="utf-8"), "OUTSIDE SECRET CONTENT")
            finally:
                if os.path.exists(outside_file.name):
                    os.unlink(outside_file.name)


if __name__ == "__main__":
    unittest.main()
