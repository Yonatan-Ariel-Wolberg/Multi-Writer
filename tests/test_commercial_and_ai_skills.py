"""
Comprehensive Unit & Integration Tests for Commercial License Cleanliness
(LGPLv3 PySide6-First Compatibility Layer, Pure Apache-2.0 US/EU AI Models,
THIRD_PARTY_NOTICES.md, Packaging/CI Migration) and the Modular Offline Ollama
Skill Engine (7 Built-In Hybrid Python+Ollama Skills + Custom `<project>/ai_skills/*.md`).

Runs 100% cleanly headless AND under real/simulated PySide6/PyQt6.
"""

import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
import urllib.error
from unittest import mock

try:
    import yaml
except ImportError:
    yaml = None

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.ai.offline_ai import (
    DEFAULT_OFFLINE_MODEL,
    SAFE_OFFLINE_MODELS,
    LocalAIConfig,
    OfflineAIEngine,
    ProjectContextBuilder,
)
from multi_writer.ai.skills import (
    BUILTIN_SKILLS,
    OfflineAISkill,
    SkillRegistry,
    delete_custom_skill,
    estimate_token_count,
    get_skill,
    list_skills,
    load_custom_skills,
    parse_custom_skill_markdown,
    save_custom_skill,
)
from multi_writer.core.project import MultiWriterProject
from multi_writer.data_studio.asset_shelf import ShelfAsset, ShelfAssetManager
from multi_writer.data_studio.dataset import TabularDataset
from multi_writer.plottr.timeline import PlotTimelineData, SceneCard
from multi_writer.references.manager import ReferenceItem, ReferenceManager
from multi_writer.ui import qt_compat


def _make_mock_http_response(payload_dict, status=200):
    raw_bytes = json.dumps(payload_dict).encode("utf-8")

    class _FakeResponse:
        def __init__(self):
            self.status = status
            self._buf = io.BytesIO(raw_bytes)

        def read(self):
            return self._buf.read()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    return _FakeResponse()


class TestQtCompatPySide6FirstLayer(unittest.TestCase):
    """Tests LGPLv3 PySide6-first resolution, PyQt6 fallback, headless mode, and WebEngine guard."""

    def test_public_exports_and_headless_signal_slot_semantics(self):
        for attr in (
            "QtWidgets",
            "QtCore",
            "QtGui",
            "QtWebEngineWidgets",
            "Signal",
            "pyqtSignal",
            "Slot",
            "pyqtSlot",
            "QT_AVAILABLE",
            "QT_BINDING",
            "QT_LICENSE",
            "is_offscreen_webengine_blocked",
            "get_qt_binding_info",
        ):
            self.assertTrue(hasattr(qt_compat, attr), f"qt_compat missing export: {attr}")

        self.assertIs(qt_compat.Signal, qt_compat.pyqtSignal)
        self.assertIs(qt_compat.Slot, qt_compat.pyqtSlot)
        self.assertIn(qt_compat.QT_BINDING, ("PySide6", "PyQt6", "headless"))
        self.assertIn(qt_compat.QT_LICENSE, ("LGPLv3", "GPLv3", "none"))

        # Test pure-Python headless signal isolation & slot decorators explicitly
        headless = qt_compat.detect_qt_binding(import_fn=lambda name: (_ for _ in ()).throw(ImportError(name)))
        self.assertFalse(headless["QT_AVAILABLE"])
        self.assertEqual(headless["QT_BINDING"], "headless")
        self.assertEqual(headless["QT_LICENSE"], "none")
        self.assertIsNone(headless["QtWidgets"])
        self.assertIsNone(headless["QtWebEngineWidgets"])
        self.assertIs(headless["Signal"], headless["pyqtSignal"])
        self.assertIs(headless["Slot"], headless["pyqtSlot"])

        Sig = headless["Signal"]
        Slt = headless["Slot"]

        class _Emitter:
            changed = Sig(str)

            @Slt(str)
            def handle(self, value: str) -> str:
                return value.upper()

            @Slt
            def bare(self, value: int) -> int:
                return value + 1

        e1 = _Emitter()
        e2 = _Emitter()
        seen1, seen2 = [], []
        e1.changed.connect(seen1.append)
        e2.changed.connect(seen2.append)
        e1.changed.emit("alpha")
        self.assertEqual(seen1, ["alpha"])
        self.assertEqual(seen2, [])
        self.assertEqual(e1.handle("ok"), "OK")
        self.assertEqual(e1.bare(41), 42)

    def test_pyside6_takes_strict_priority_over_pyqt6(self):
        fake_pyside_core = types.SimpleNamespace(Signal=object(), Slot=object())
        fake_pyside_widgets = types.SimpleNamespace(QWidget=object)
        fake_pyside_gui = types.SimpleNamespace(QAction=object)
        fake_pyside_web = types.SimpleNamespace(QWebEngineView=object)
        fake_pyside_web_core = types.SimpleNamespace(QWebEngineSettings=object)

        fake_pyqt_core = types.SimpleNamespace(pyqtSignal=object(), pyqtSlot=object())
        fake_modules = {
            "PySide6.QtWidgets": fake_pyside_widgets,
            "PySide6.QtCore": fake_pyside_core,
            "PySide6.QtGui": fake_pyside_gui,
            "PySide6.QtWebEngineWidgets": fake_pyside_web,
            "PySide6.QtWebEngineCore": fake_pyside_web_core,
            "PyQt6.QtWidgets": types.SimpleNamespace(QWidget=object),
            "PyQt6.QtCore": fake_pyqt_core,
            "PyQt6.QtGui": types.SimpleNamespace(QAction=object),
        }

        def fake_import(name):
            if name in fake_modules:
                return fake_modules[name]
            raise ImportError(name)

        res = qt_compat.detect_qt_binding(import_fn=fake_import)
        self.assertTrue(res["QT_AVAILABLE"])
        self.assertTrue(res["WEBENGINE_AVAILABLE"])
        self.assertEqual(res["QT_BINDING"], "PySide6")
        self.assertEqual(res["QT_LICENSE"], "LGPLv3")
        self.assertIs(res["Signal"], fake_pyside_core.Signal)
        self.assertIs(res["pyqtSignal"], fake_pyside_core.Signal)
        self.assertIs(res["Slot"], fake_pyside_core.Slot)
        self.assertIs(res["pyqtSlot"], fake_pyside_core.Slot)
        self.assertIs(res["QtWebEngineWidgets"], fake_pyside_web)

    def test_pyside6_without_webengine_still_uses_pyside6(self):
        fake_pyside_core = types.SimpleNamespace(Signal=object(), Slot=object())
        fake_modules = {
            "PySide6.QtWidgets": types.SimpleNamespace(QWidget=object),
            "PySide6.QtCore": fake_pyside_core,
            "PySide6.QtGui": types.SimpleNamespace(QAction=object),
        }

        def fake_import(name):
            if name in fake_modules:
                return fake_modules[name]
            raise ImportError(name)

        res = qt_compat.detect_qt_binding(import_fn=fake_import)
        self.assertEqual(res["QT_BINDING"], "PySide6")
        self.assertEqual(res["QT_LICENSE"], "LGPLv3")
        self.assertFalse(res["WEBENGINE_AVAILABLE"])
        self.assertIsNone(res["QtWebEngineWidgets"])

    def test_graceful_pyqt6_fallback_when_pyside6_absent(self):
        fake_pyqt_core = types.SimpleNamespace(pyqtSignal=object(), pyqtSlot=object())
        fake_modules = {
            "PyQt6.QtWidgets": types.SimpleNamespace(QWidget=object),
            "PyQt6.QtCore": fake_pyqt_core,
            "PyQt6.QtGui": types.SimpleNamespace(QAction=object),
            "PyQt6.QtWebEngineWidgets": types.SimpleNamespace(QWebEngineView=object),
        }

        def fake_import(name):
            if name in fake_modules:
                return fake_modules[name]
            raise ImportError(name)

        res = qt_compat.detect_qt_binding(import_fn=fake_import)
        self.assertTrue(res["QT_AVAILABLE"])
        self.assertTrue(res["WEBENGINE_AVAILABLE"])
        self.assertEqual(res["QT_BINDING"], "PyQt6")
        self.assertEqual(res["QT_LICENSE"], "GPLv3")
        self.assertIs(res["Signal"], fake_pyqt_core.pyqtSignal)
        self.assertIs(res["pyqtSignal"], fake_pyqt_core.pyqtSignal)
        self.assertIs(res["Slot"], fake_pyqt_core.pyqtSlot)
        self.assertIs(res["pyqtSlot"], fake_pyqt_core.pyqtSlot)

    def test_is_offscreen_webengine_blocked(self):
        self.assertTrue(qt_compat.is_offscreen_webengine_blocked({"QT_QPA_PLATFORM": "offscreen"}))
        self.assertTrue(qt_compat.is_offscreen_webengine_blocked({"QT_QPA_PLATFORM": "OFFSCREEN"}))
        self.assertTrue(qt_compat.is_offscreen_webengine_blocked({"QT_QPA_PLATFORM": "minimal"}))
        self.assertTrue(qt_compat.is_offscreen_webengine_blocked({"MW_DISABLE_WEBENGINE": "1"}))
        self.assertFalse(qt_compat.is_offscreen_webengine_blocked({"QT_QPA_PLATFORM": "xcb"}))
        self.assertFalse(qt_compat.is_offscreen_webengine_blocked({}))


class TestPureApache2ModelsAndProvenance(unittest.TestCase):
    """Verifies 100% pure Apache-2.0 US/European model catalog and zero untrusted models."""

    def test_pure_apache2_safe_offline_models(self):
        self.assertEqual(DEFAULT_OFFLINE_MODEL, "smollm2:1.7b")
        self.assertEqual(LocalAIConfig().model, "smollm2:1.7b")

        expected = {
            "smollm2:1.7b": ("Hugging Face (USA/France)", "Apache-2.0", 1050, 1500),
            "smollm2:360m": ("Hugging Face (USA/France)", "Apache-2.0", 270, 500),
            "granite3.1-dense:2b": ("IBM (USA)", "Apache-2.0", 1500, 1900),
        }
        self.assertEqual([m["name"] for m in SAFE_OFFLINE_MODELS], list(expected.keys()))

        for entry in SAFE_OFFLINE_MODELS:
            origin, lic, disk_mb, ram_mb = expected[entry["name"]]
            self.assertEqual(entry["origin"], origin)
            self.assertEqual(entry["license"], lic)
            self.assertEqual(entry["disk_mb"], disk_mb)
            self.assertEqual(entry["ram_mb"], ram_mb)
            self.assertTrue(entry["commercial_safe"])

    def test_no_forbidden_models_in_skills_or_ai_sources(self):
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
            "scripts/bundle_offline_ollama.py",
            "THIRD_PARTY_NOTICES.md",
        ):
            with open(os.path.join(REPO_ROOT, rel), "r", encoding="utf-8") as fh:
                lower_src = fh.read().lower()
            for tok in forbidden:
                self.assertNotIn(tok, lower_src, f"Forbidden token found in {rel}")


class TestModularOfflineAISkillEngine(unittest.TestCase):
    """Tests all 7 built-in 1B-optimized hybrid skills, custom `<project>/ai_skills/*.md` CRUD, and run_skill()."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="mw_skills_test_")
        self.project = MultiWriterProject(self.temp_dir)
        self.project.initialize_new(title="Genomic CNV Clinical Thesis", template="empty")
        self.project.author = "Dr. Elena Rostova"
        self.project.target_word_count = 10000

        ms = self.project.add_item("Manuscript", item_type="folder")
        self.ch1 = self.project.add_item(
            "Chapter 1: Exome Benchmark",
            item_type="text",
            parent_id=ms.id,
            synopsis="Benchmarking exome CNV callers across 505 samples.",
        )
        self.ch1.status = "First Draft"
        self.project.save_text(
            self.ch1.id,
            "# Chapter 1: Exome Benchmark\n\n"
            "The exome benchmark was analyzed carefully by Elena Rostova in order to optimize the multi-caller "
            "pipeline while documenting every subtle algorithmic edge case across all 505 samples in the Archive "
            "Tower cohort where CNV calls were evaluated against orthogonal microarray validation standards. "
            "The model was trained twice. The output was verified quickly.\n\n"
            "We apply QZXY filtering and cite \\parencites{smith2024}{ghost2025} and \\textcites{smith2024} "
            "with n = 505 samples. See Figure \\ref{fig:recall_curve} and broken \\ref{tab:missing_ref}.\n\n"
            "\\begin{tabular}{|l|r|}\n"
            "\\hline\n"
            "Caller & Recall \\\\\n"
            "\\hline\n"
            "Ensemble & 0.96 \\\\\n"
            "\\end{tabular}\n\n"
            "\\begin{equation}\n"
            "F_1 = \\frac{2PR}{P+R}\n"
            "\\label{eq:f1}\n"
            "\\label{eq:f1}\n"
            "\\begin{align}\n"
            "a = b\n"
            "\\end{equation}\n\n"
            "Due to the fact that the the multicaller utilization was very high, she saw shadows while I felt cold.",
        )

        self.ch2 = self.project.add_item(
            "Chapter 2: Clinical Follow-Up",
            item_type="text",
            parent_id=ms.id,
            synopsis="",
        )
        self.ch2.status = "To Do"
        self.project.save_text(
            self.ch2.id,
            "# Chapter 2: Clinical Follow-Up\n\n"
            "Elena Rostovo reviewed 490 samples in the follow-up clinic and analysed colour profiles.",
        )

        bible_folder = self.project.add_item("Bible", item_type="folder")
        c1 = self.project.add_item("Elena Rostova", item_type="character", parent_id=bible_folder.id)
        self.project.save_text(c1.id, "Lead geneticist.")
        c2 = self.project.add_item("Captain Thorne", item_type="character", parent_id=bible_folder.id)
        self.project.save_text(c2.id, "Unmentioned commander.")
        self.project.save(force=True)

        self.plottr = PlotTimelineData()
        pl = self.plottr.add_plotline("Main Arc")
        b1 = self.plottr.add_column("Beat 1")
        self.plottr.set_card(
            pl.id,
            b1.id,
            SceneCard(
                title="Benchmark Launch",
                description="Elena starts the benchmark.",
                characters=["Elena Rostova", "Dr. Ghost"],
                places=["Archive Tower"],
                act="Act 1",
                completed=False,
            ),
        )
        self.plottr.save_to_file(self.project.plottr_file)

        self.ref_mgr = ReferenceManager(self.project.references_file)
        self.ref_mgr.add(ReferenceItem(citekey="smith2024", title="CNV Ensemble Study", authors=["Smith, J."], year="2024"))
        self.ref_mgr.add(ReferenceItem(citekey="uncited2022", title="Unused Background Paper", authors=["Lee, K."], year="2022"))
        self.ref_mgr.save()

        ds = TabularDataset(
            name="benchmarks.csv",
            columns=["Caller", "Recall", "Precision"],
            rows=[["ExomeDepth", 0.88, 0.91], ["Ensemble", 0.96, 0.97]],
        )
        self.data_studio_state = {
            "schema_version": 1,
            "dataset": ds.to_dict(),
            "last_math_report": "ANOVA F=14.2, p=0.001",
        }
        self.shelf_assets = [
            ShelfAsset(
                id="a1",
                title="Recall Curve",
                caption="Caller sensitivity",
                label="fig:recall_curve",
                asset_type="figure_svg",
                file_path="figures/recall.svg",
                content="<svg/>",
            ),
            ShelfAsset(
                id="a2",
                title="Unused Summary Table",
                caption="Demographics",
                label="tab:unused_summary",
                asset_type="table_latex",
                file_path="figures/unused.tex",
                content="",
            ),
        ]
        ShelfAssetManager.save_assets(self.temp_dir, self.shelf_assets)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_seven_builtin_skills_metadata_and_compact_token_budgets(self):
        expected_ids = [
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
        self.assertEqual(len(actual_ids), 65)
        for legacy_id in expected_ids:
            self.assertIn(legacy_id, actual_ids)
        self.assertEqual([s.skill_id for s in list_skills(self.temp_dir)], actual_ids)

        for skill in BUILTIN_SKILLS:
            tok_count = estimate_token_count(skill.system_prompt)
            self.assertLess(
                tok_count,
                220,
                f"Skill {skill.skill_id} system_prompt too long for 1B model ({tok_count} tokens)",
            )
            self.assertTrue(callable(skill.precheck_fn), f"Skill {skill.skill_id} missing precheck_fn")
            self.assertGreaterEqual(len(skill.modules), 1)
            self.assertTrue(skill.builtin)
            self.assertGreaterEqual(skill.temperature, 0.0)
            self.assertLessEqual(skill.temperature, 1.0)
            self.assertGreaterEqual(skill.max_predict, 128)

    def test_all_seven_builtin_skills_run_offline_and_with_mocked_ollama(self):
        engine = OfflineAIEngine()
        common_kwargs = {
            "active_doc_id": self.ch1.id,
            "ref_manager": self.ref_mgr,
            "data_studio_state": self.data_studio_state,
            "plottr_data": self.plottr,
            "asset_shelf_assets": self.shelf_assets,
        }

        # 1. Offline heuristic pre-check execution for all 7 built-in skills
        offline_results = {}
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            for skill in BUILTIN_SKILLS:
                res = engine.run_skill(skill.skill_id, self.project, **common_kwargs)
                self.assertTrue(res.success, f"Offline run_skill failed for {skill.skill_id}")
                self.assertEqual(res.source, "heuristic_engine")
                self.assertEqual(res.data["skill_id"], skill.skill_id)
                self.assertIn("Deterministic Pre-Check", res.data["feedback"])
                offline_results[skill.skill_id] = res.data

        # Verify sharp deterministic findings per skill
        m_acad = offline_results["academic_rigor_style"]["metrics"]
        self.assertGreaterEqual(m_acad["passive_chain_count"], 1)
        self.assertGreaterEqual(m_acad["dense_sentence_count"], 1)
        self.assertIn("QZXY", m_acad["undefined_acronyms"])
        self.assertIn("analyzed", m_acad["us_spellings"])

        m_tex = offline_results["latex_biblatex_auditor"]["metrics"]
        self.assertIn("ghost2025", m_tex["undefined_citations"])
        self.assertIn("smith2024", m_tex["cited_keys"])
        self.assertIn("uncited2022", m_tex["uncited_references"])
        self.assertIn("tab:missing_ref", m_tex["unresolved_refs"])
        self.assertIn("eq:f1", m_tex["duplicate_labels"])
        self.assertEqual(m_tex["non_booktabs_tables"], 1)
        self.assertEqual(m_tex["vertical_rule_tables"], 1)
        self.assertGreaterEqual(len(m_tex["env_errors"]), 1)

        m_cont = offline_results["cross_chapter_continuity"]["metrics"]
        self.assertIn("Captain Thorne", m_cont["unmentioned_bible"])
        self.assertIn("Dr. Ghost", m_cont["plottr_missing_bible"])
        self.assertTrue(any("Rostova" in pair and "Rostovo" in pair for pair in m_cont["name_variants"]))
        self.assertTrue(any("multi-caller" in pair for pair in m_cont["hyphen_inconsistencies"]))
        self.assertGreaterEqual(len(m_cont["number_drifts"]), 1)

        m_data = offline_results["data_figures_citations"]["metrics"]
        self.assertIn("ghost2025", m_data["undefined_citations"])
        self.assertIn("Unused Summary Table", m_data["unreferenced_assets"])
        self.assertIn("tab:missing_ref", m_data["dangling_asset_refs"])
        self.assertGreaterEqual(len(m_data["sample_size_mismatches"]), 1)

        m_conc = offline_results["conciseness_bloat_trimmer"]["metrics"]
        self.assertGreaterEqual(m_conc["long_sentence_gt35_count"], 1)
        self.assertGreaterEqual(m_conc["filler_count"], 2)
        self.assertGreaterEqual(m_conc["nominalisation_count"], 1)
        self.assertGreaterEqual(m_conc["immediate_repeat_count"], 1)

        m_craft = offline_results["creative_scene_craft"]["metrics"]
        self.assertGreaterEqual(len(m_craft["missing_gco_scenes"]), 1)
        self.assertGreaterEqual(m_craft["filter_word_count"], 1)

        m_exec = offline_results["executive_summarizer"]["metrics"]
        self.assertIn("Chapter 2: Clinical Follow-Up", m_exec["missing_synopsis_chapters"])
        self.assertEqual(m_exec["plottr_total_cards"], 1)

        # 2. Mocked loopback Ollama inference path verifies skill config, eco options & grounding
        captured = []

        def fake_urlopen(req, timeout=None):
            body = json.loads(req.data.decode("utf-8"))
            captured.append(body)
            return _make_mock_http_response({"response": "- Fix `ghost2025` citation.\n- Replace `\\hline` with booktabs."})

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res_llm = engine.run_skill(
                "latex_biblatex_auditor",
                self.project,
                user_question="Focus on tables and BibLaTeX citations.",
                **common_kwargs,
            )

        self.assertTrue(res_llm.success)
        self.assertEqual(res_llm.source, "ollama")
        self.assertEqual(res_llm.data["model"], "smollm2:1.7b")
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["model"], "smollm2:1.7b")
        self.assertEqual(captured[0]["options"]["num_gpu"], 0)
        self.assertAlmostEqual(captured[0]["options"]["temperature"], 0.15)
        self.assertEqual(captured[0]["options"]["num_predict"], 420)
        self.assertIn("ghost2025", captured[0]["prompt"])
        self.assertIn("VERIFIED PYTHON PRE-CHECK", captured[0]["prompt"])
        self.assertIn("Fix `ghost2025`", res_llm.data["feedback"])

        # 3. Unknown skill fails safely
        res_unknown = engine.run_skill("nonexistent_skill_xyz", self.project)
        self.assertFalse(res_unknown.success)
        self.assertIn("Unknown", res_unknown.error_message)

    def test_custom_project_skills_crud_security_and_execution(self):
        custom = OfflineAISkill(
            skill_id="clinical_popia_gate",
            name="Clinical POPIA & De-Identification Gate",
            description="Checks that no patient identifiers appear in clinical prose.",
            system_prompt="Audit prose strictly for patient IDs and POPIA compliance.",
            scope="entire_project",
            modules=("overview", "prose", "data"),
            temperature=0.1,
            max_predict=300,
            builtin=False,
        )
        saved_path = save_custom_skill(self.temp_dir, custom)
        self.assertTrue(os.path.isfile(saved_path))
        self.assertTrue(saved_path.startswith(os.path.join(os.path.realpath(self.temp_dir), "ai_skills")))

        # Verify atomic_write left zero temp files behind
        ai_skills_dir = os.path.join(self.temp_dir, "ai_skills")
        self.assertEqual([f for f in os.listdir(ai_skills_dir) if ".tmp_" in f], [])

        # Load & list custom skill cleanly
        loaded = load_custom_skills(self.temp_dir)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].skill_id, "clinical_popia_gate")
        self.assertEqual(loaded[0].name, "Clinical POPIA & De-Identification Gate")
        self.assertEqual(loaded[0].modules, ("overview", "prose", "data"))
        self.assertAlmostEqual(loaded[0].temperature, 0.1)
        self.assertEqual(loaded[0].max_predict, 300)
        self.assertFalse(loaded[0].builtin)

        all_skills = list_skills(self.temp_dir)
        self.assertEqual(len(all_skills), len(BUILTIN_SKILLS) + 1)
        self.assertIsNotNone(get_skill("clinical_popia_gate", project_root=self.temp_dir))

        # Run custom skill via OfflineAIEngine.run_skill()
        engine = OfflineAIEngine(LocalAIConfig(backend="heuristic_only"))
        res = engine.run_skill("clinical_popia_gate", self.project, user_question="Check clinical identifiers.")
        self.assertTrue(res.success)
        self.assertEqual(res.data["skill_id"], "clinical_popia_gate")
        self.assertFalse(res.data["builtin"])
        self.assertEqual(res.data["modules"], ["overview", "prose", "data"])

        # Cannot overwrite built-in skill ID
        with self.assertRaises(ValueError):
            save_custom_skill(
                self.temp_dir,
                OfflineAISkill(
                    skill_id="academic_rigor_style",
                    name="Hijack",
                    description="Should fail",
                    system_prompt="Nope",
                    builtin=False,
                ),
            )

        # Path traversal attempt in skill_id is safely sanitized inside <project>/ai_skills/
        evil_skill = OfflineAISkill(
            skill_id="../../outside_escape",
            name="Traversal Attempt",
            description="Test path containment",
            system_prompt="Stay contained.",
            builtin=False,
        )
        safe_path = save_custom_skill(self.temp_dir, evil_skill)
        self.assertEqual(os.path.dirname(os.path.realpath(safe_path)), os.path.realpath(ai_skills_dir))
        self.assertFalse(os.path.exists(os.path.join(self.temp_dir, "outside_escape.md")))

        # Delete custom skill & confirm built-in skill cannot be deleted
        self.assertFalse(delete_custom_skill(self.temp_dir, "academic_rigor_style"))
        self.assertTrue(delete_custom_skill(self.temp_dir, "clinical_popia_gate"))
        self.assertFalse(delete_custom_skill(self.temp_dir, "clinical_popia_gate"))
        self.assertTrue(delete_custom_skill(self.temp_dir, "outside_escape"))
        self.assertEqual(load_custom_skills(self.temp_dir), [])

    def test_targeted_context_module_slicing(self):
        ctx_prose_only = ProjectContextBuilder.build_full_project_context(
            self.project,
            active_doc_id=self.ch1.id,
            ref_manager=self.ref_mgr,
            data_studio_state=self.data_studio_state,
            plottr_data=self.plottr,
            asset_shelf_assets=self.shelf_assets,
            include_modules=("overview", "prose"),
            max_chars=3600,
        )
        self.assertIn("Chapter 1: Exome Benchmark", ctx_prose_only["context_text"])
        self.assertNotIn("## Data Studio Workspace", ctx_prose_only["context_text"])
        self.assertNotIn("## Reference Library", ctx_prose_only["context_text"])


class TestCommercialPackagingAndNotices(unittest.TestCase):
    """Audits THIRD_PARTY_NOTICES.md, PySide6 LGPLv3 packaging, CI workflow, and docs."""

    def test_third_party_notices_completeness(self):
        notices_path = os.path.join(REPO_ROOT, "THIRD_PARTY_NOTICES.md")
        self.assertTrue(os.path.isfile(notices_path), "Missing THIRD_PARTY_NOTICES.md")
        with open(notices_path, "r", encoding="utf-8") as fh:
            text = fh.read()

        for required in (
            "LGPLv3",
            "PySide6",
            "--onedir",
            "MIT",
            "Ollama",
            "Tectonic",
            "python-docx",
            "pybtex",
            "plotly",
            "duckdb",
            "Apache-2.0",
            "SmolLM2",
            "smollm2:1.7b",
            "Granite",
            "granite3.1-dense:2b",
            "cryptography",
            "pypdf",
            "lxml",
            "markdown",
            "Inno Setup",
        ):
            self.assertIn(required, text, f"THIRD_PARTY_NOTICES.md missing: {required}")

    def test_packaging_manifests_use_lgplv3_pyside6(self):
        # requirements.txt
        with open(os.path.join(REPO_ROOT, "requirements.txt"), "r", encoding="utf-8") as fh:
            req = fh.read()
        self.assertIn("PySide6>=6.6.0", req)
        self.assertIn("PySide6-Addons>=6.6.0", req)
        for line in req.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                self.assertFalse(stripped.startswith("PyQt6"), f"Uncommented PyQt6 in requirements.txt: {stripped}")

        # pyproject.toml & setup.py
        for rel in ("pyproject.toml", "setup.py"):
            with open(os.path.join(REPO_ROOT, rel), "r", encoding="utf-8") as fh:
                txt = fh.read()
            self.assertIn("PySide6>=6.6.0", txt, rel)
            self.assertIn("PySide6-Addons>=6.6.0", txt, rel)
            self.assertIn("pyqt6", txt.lower(), rel)

        # installer/setup.iss bundles THIRD_PARTY_NOTICES.md
        with open(os.path.join(REPO_ROOT, "installer", "setup.iss"), "r", encoding="utf-8") as fh:
            iss = fh.read()
        self.assertIn(r'Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"', iss)

        # Build scripts & CI workflow use PySide6, exclude PyQt6, never --collect-all PySide6
        expected_hidden = (
            "--hidden-import PySide6.QtCore",
            "--hidden-import PySide6.QtGui",
            "--hidden-import PySide6.QtWidgets",
            "--hidden-import PySide6.QtNetwork",
            "--hidden-import PySide6.QtPrintSupport",
            "--hidden-import PySide6.QtSvg",
            "--hidden-import PySide6.QtSvgWidgets",
            "--hidden-import PySide6.QtWebChannel",
            "--hidden-import PySide6.QtWebEngineCore",
            "--hidden-import PySide6.QtWebEngineWidgets",
        )
        expected_excludes = (
            "--exclude-module PySide6.QtBluetooth",
            "--exclude-module PySide6.QtSensors",
            "--exclude-module PySide6.QtNfc",
            "--exclude-module PySide6.QtTest",
            "--exclude-module PyQt6",
        )
        for rel in (
            "build_windows.bat",
            "build_macos.sh",
            "build_unix.sh",
            ".github/workflows/build-release.yml",
        ):
            with open(os.path.join(REPO_ROOT, rel), "r", encoding="utf-8") as fh:
                content = fh.read()
            for flag in expected_hidden + expected_excludes:
                self.assertIn(flag, content, f"{rel} missing {flag}")
            self.assertNotIn("--collect-all PySide6", content, rel)
            self.assertNotIn("--collect-all PyQt6", content, rel)
            self.assertIn("THIRD_PARTY_NOTICES.md", content, rel)

        with open(os.path.join(REPO_ROOT, ".github", "workflows", "build-release.yml"), "r", encoding="utf-8") as fh:
            wf = fh.read()
        if yaml is not None:
            parsed = yaml.safe_load(wf)
            self.assertIsInstance(parsed, dict)
        self.assertIn("--model smollm2:1.7b", wf)

    def test_docs_and_readme_highlight_commercial_lgplv3_smollm2_and_skills(self):
        for rel in ("README.md", "docs/index.html", "index.html"):
            with open(os.path.join(REPO_ROOT, rel), "r", encoding="utf-8") as fh:
                txt = fh.read()
            for tok in ("LGPLv3", "PySide6", "Apache-2.0", "smollm2:1.7b", "SmolLM2 1.7B", "granite3.1-dense:2b", "ai_skills"):
                self.assertIn(tok, txt, f"{rel} missing {tok}")


if __name__ == "__main__":
    unittest.main()
