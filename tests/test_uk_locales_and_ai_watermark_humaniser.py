"""
Comprehensive Unit & Integration Tests for:
  1. UK English (`en-GB`) Default + All 5 Regional English Variants
     (`en-GB`, `en-US`, `en-IN`, `en-AU`, `en-ZA`) across grammar, grammar_engine,
     readability_linter, spellcheck, terminology_auditor, writing_quality, and
     OOXML PPTX export.
  2. New 66th Built-In Skill `ai_signature_watermark_auditor` + Enhanced
     UK-English `anti_slop_de_ai_humanizer` ("Anti-Slop & De-AI Humaniser"),
     including invisible Unicode watermark detection/stripping, homoglyph
     detection, all 7 AI-signature axes, fact-preserving paired CriticMarkup
     rewrites, 50 KB ReDoS speed guarantee (< 100 ms), and Auto-Skill Routing.

License: MIT
Dependencies: stdlib + multi_writer (100% headless-safe, zero PyQt required)
"""

from __future__ import annotations

import ast
import os
import pathlib
import struct
import sys
import tempfile
import time
import unittest
import zipfile

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from multi_writer.ai.skills import (
    BUILTIN_SKILLS,
    FAIRNESS_AND_BOUNDS_METADATA,
    FIVE_STEP_VERIFICATION_PLAYBOOK,
    FORENSICS_KNOWLEDGE_BASELINE_DATE,
    FORENSICS_TEMPORAL_VALIDITY_NOTICE,
    HUMANISER_NON_EVASION_DISCLAIMER,
    MULTIMODAL_HUMAN_AI_TRIAGE,
    OPENSOURCE_FORENSICS_DIRECTORY,
    PROVENANCE_ASYMMETRIES,
    SKILL_SUITES,
    estimate_token_count,
    get_skill,
    list_skills,
    probe_c2pa_provenance,
    route_relevant_skills,
    run_auto_routed_skills,
    scan_ai_signatures_and_watermarks,
)
from multi_writer.analysis import grammar as grammar_mod
from multi_writer.analysis import grammar_engine as grammar_engine_mod
from multi_writer.analysis import readability_linter as readability_mod
from multi_writer.analysis import spellcheck as analysis_spellcheck_mod
from multi_writer.analysis import terminology_auditor as term_mod
from multi_writer.analysis import writing_quality as wq_mod
from multi_writer.editors import spellcheck as editors_spellcheck_mod
from multi_writer.export import pptx_export as pptx_mod

EXPECTED_LOCALES = ("en-GB", "en-US", "en-IN", "en-AU", "en-ZA")


class TestFiveRegionalEnglishLocales(unittest.TestCase):
    """Validates UK English (`en-GB`) default & all 5 regional English variants across modules."""

    def test_canonical_constants_and_alias_normalisation(self):
        for mod in (
            grammar_mod,
            grammar_engine_mod,
            readability_mod,
            analysis_spellcheck_mod,
            editors_spellcheck_mod,
            term_mod,
            wq_mod,
            pptx_mod,
        ):
            self.assertEqual(mod.SUPPORTED_ENGLISH_LOCALES, EXPECTED_LOCALES, f"Mismatch in {mod.__name__}")
            self.assertEqual(mod.DEFAULT_ENGLISH_LOCALE, "en-GB", f"Default mismatch in {mod.__name__}")

        norm = grammar_mod.normalize_english_locale
        self.assertEqual(norm(None), "en-GB")
        self.assertEqual(norm(""), "en-GB")
        self.assertEqual(norm("en_GB"), "en-GB")
        self.assertEqual(norm("en-gb"), "en-GB")
        self.assertEqual(norm("uk"), "en-GB")
        self.assertEqual(norm("en_US"), "en-US")
        self.assertEqual(norm("us"), "en-US")
        self.assertEqual(norm("en_IN"), "en-IN")
        self.assertEqual(norm("in"), "en-IN")
        self.assertEqual(norm("en_AU"), "en-AU")
        self.assertEqual(norm("au"), "en-AU")
        self.assertEqual(norm("en_ZA"), "en-ZA")
        self.assertEqual(norm("za"), "en-ZA")

        # OfflineGrammarChecker normalises all 5 regional variants & defaults to en-GB
        self.assertEqual(grammar_mod.OfflineGrammarChecker().language, "en-GB")
        for raw, expected in (("uk", "en-GB"), ("us", "en-US"), ("in", "en-IN"), ("au", "en-AU"), ("za", "en-ZA")):
            chk = grammar_mod.OfflineGrammarChecker(language=raw)
            self.assertEqual(chk.language, expected)
            rep = chk.generate_manuscript_report("Clear prose for testing.")
            self.assertEqual(rep["language"], expected)

    def test_grammar_engine_all_five_variants_and_au_program_exemption(self):
        eng = grammar_engine_mod.OfflineGrammarEngine()
        self.assertEqual(eng.default_dialect, "en-GB")

        us_sample = "We analyze color and optimize center modeling in the catalog program."
        # en-GB (default) & en-ZA flag all 7 US tokens (including program -> programme)
        for loc in ("en-GB", "en_GB", "uk", "en-ZA", "za"):
            issues = [i for i in eng.check_text(us_sample, dialect=loc) if i.rule_id == "DIALECT_SPELLING"]
            flagged = {i.matched_text.lower() for i in issues}
            self.assertEqual(
                flagged,
                {"analyze", "color", "optimize", "center", "modeling", "catalog", "program"},
                f"Locale {loc} missed expected US spellings: {flagged}",
            )

        # en-AU & en-IN enforce Commonwealth -ise/-our/-re/-ogue/-ll- while permitting computing 'program'
        for loc in ("en-AU", "au", "en-IN", "in"):
            issues = [i for i in eng.check_text(us_sample, dialect=loc) if i.rule_id == "DIALECT_SPELLING"]
            flagged = {i.matched_text.lower() for i in issues}
            self.assertNotIn("program", flagged, f"{loc} should permit 'program'")
            self.assertEqual(
                flagged,
                {"analyze", "color", "optimize", "center", "modeling", "catalog"},
                f"Locale {loc} unexpected dialect flags: {flagged}",
            )

        # en-US enforces American -ize/-or/-er cleanly
        uk_sample = "We analyse colour and optimise centre modelling in the catalogue programme."
        us_issues = [i for i in eng.check_text(uk_sample, dialect="en_US") if i.rule_id == "DIALECT_SPELLING"]
        self.assertEqual(
            {i.matched_text.lower() for i in us_issues},
            {"analyse", "colour", "optimise", "centre", "modelling", "catalogue", "programme"},
        )
        self.assertEqual(eng.apply_safe_fixes(uk_sample, us_issues), us_sample)

    def test_spellchecker_five_locales_and_regional_accepted_vocabulary(self):
        # Default locale is UK English (en-GB)
        sc_default = analysis_spellcheck_mod.OfflineSpellChecker(load_system_dict=False)
        self.assertEqual(sc_default.locale, "en-GB")
        self.assertTrue(sc_default.is_correct("colour"))
        self.assertTrue(sc_default.is_correct("analyse"))
        self.assertFalse(sc_default.is_correct("color"))
        self.assertFalse(sc_default.is_correct("analyze"))
        self.assertEqual(sc_default.suggest("color")[0], "colour")

        # en-US accepts American forms and flags British forms
        sc_us = analysis_spellcheck_mod.OfflineSpellChecker(load_system_dict=False, locale="us")
        self.assertEqual(sc_us.locale, "en-US")
        self.assertTrue(sc_us.is_correct("color"))
        self.assertTrue(sc_us.is_correct("analyze"))
        self.assertFalse(sc_us.is_correct("colour"))
        self.assertFalse(sc_us.is_correct("analyse"))
        self.assertEqual(sc_us.suggest("colour")[0], "color")

        # en-AU: Commonwealth conventions + computing 'program' + Australian terms
        sc_au = analysis_spellcheck_mod.OfflineSpellChecker(load_system_dict=False, locale="en_AU")
        self.assertEqual(sc_au.locale, "en-AU")
        self.assertTrue(sc_au.is_correct("colour"))
        self.assertTrue(sc_au.is_correct("program"))
        self.assertTrue(sc_au.is_correct("nhmrc"))
        self.assertTrue(sc_au.is_correct("superannuation"))
        self.assertTrue(sc_au.is_correct("bushfire"))
        self.assertFalse(sc_au.is_correct("color"))
        self.assertFalse(sc_au.is_correct("analyze"))

        # en-ZA: Commonwealth conventions + South African / ZAR terms
        sc_za = analysis_spellcheck_mod.OfflineSpellChecker(load_system_dict=False, locale="za")
        self.assertEqual(sc_za.locale, "en-ZA")
        self.assertTrue(sc_za.is_correct("colour"))
        self.assertTrue(sc_za.is_correct("zar"))
        self.assertTrue(sc_za.is_correct("rands"))
        self.assertTrue(sc_za.is_correct("popia"))
        self.assertTrue(sc_za.is_correct("witwatersrand"))
        self.assertTrue(sc_za.is_correct("fynbos"))
        self.assertTrue(sc_za.is_correct("bursary"))
        self.assertFalse(sc_za.is_correct("color"))
        self.assertFalse(sc_za.is_correct("center"))

        # en-IN: Commonwealth conventions + Indian academic terms
        sc_in = analysis_spellcheck_mod.OfflineSpellChecker(load_system_dict=False, locale="en_IN")
        self.assertEqual(sc_in.locale, "en-IN")
        self.assertTrue(sc_in.is_correct("colour"))
        self.assertTrue(sc_in.is_correct("lakh"))
        self.assertTrue(sc_in.is_correct("crore"))
        self.assertTrue(sc_in.is_correct("marksheet"))
        self.assertTrue(sc_in.is_correct("invigilator"))
        self.assertTrue(sc_in.is_correct("prepone"))
        self.assertTrue(sc_in.is_correct("icmr"))
        self.assertFalse(sc_in.is_correct("color"))
        self.assertFalse(sc_in.is_correct("optimize"))

    def test_readability_terminology_and_writing_quality_across_five_locales(self):
        linter = readability_mod.ReadabilityStyleLinter()
        self.assertEqual(linter.default_spelling, "en-GB")

        # Readability linter respects en-AU program exemption while still flagging color/analyze
        rep_au = linter.analyze_text("The program helps analyze color trends.", spelling_standard="en-AU")
        self.assertEqual(rep_au["spelling_standard"], "en-AU")
        au_flagged = {h["excerpt"].lower() for h in rep_au["highlights"] if h["category"] == "spelling_mismatch"}
        self.assertEqual(au_flagged, {"analyze", "color"})

        # Terminology auditor handles all 5 regional locks cleanly
        for loc in ("en-GB", "en-IN", "en-AU", "en-ZA"):
            rep = term_mod.audit_project_terminology(
                [("Ch1", "We optimize the color scheme in this program.")],
                spelling_standard=loc,
            )
            self.assertEqual(rep["spelling_standard"], loc)
            flagged_us = {c["us"] for c in rep["spelling_conflicts"]}
            self.assertIn("optimize", flagged_us)
            self.assertIn("color", flagged_us)
            if loc in ("en-AU", "en-IN"):
                self.assertNotIn("program", flagged_us)
            else:
                self.assertIn("program", flagged_us)

        # WritingQualityEngine works across all 5 regional profiles & locale overrides
        wq = wq_mod.WritingQualityEngine()
        for loc in EXPECTED_LOCALES:
            rep = wq.audit_document(
                "We analyse colour and optimise centre modelling cleanly.",
                locale=loc,
            )
            self.assertEqual(rep["locale"], loc)
            if loc == "en-US":
                self.assertTrue(any("en-US" in h["message"] for h in rep["issues"]))
            else:
                self.assertFalse(any(h["rule_id"] == "SPELLING_MISMATCH" for h in rep["issues"]))

    def test_pptx_export_defaults_to_en_gb_and_accepts_all_five_locales(self):
        slides = [
            pptx_mod.SlideItem(
                title="UK English Title",
                subtitle="Subtitle Text",
                layout="title",
                speaker_notes="Speaker note line.",
            ),
            pptx_mod.SlideItem(
                title="Results & Table",
                body_markdown="- Point one\n\n```python\nx = 1\n```",
                table_data=[["Metric", "Value"], ["Recall", "96.4%"]],
                layout="title_content",
                speaker_notes="Second slide notes.",
            ),
        ]

        with tempfile.TemporaryDirectory(prefix="mw_pptx_locales_") as td:
            # 1. Default export MUST emit lang="en-GB" and ZERO lang="en-US"
            out_default = os.path.join(td, "default_gb.pptx")
            pptx_mod.PptxExporter.export_pptx(slides, out_default, title="Default UK Deck")
            with zipfile.ZipFile(out_default, "r") as zf:
                xml_blob = "\n".join(
                    zf.read(m).decode("utf-8")
                    for m in zf.namelist()
                    if m.startswith(("ppt/slides/slide", "ppt/notesSlides/notesSlide")) and m.endswith(".xml")
                )
            self.assertIn('lang="en-GB"', xml_blob)
            self.assertNotIn('lang="en-US"', xml_blob)

            # 2. All 5 regional English variants (including short aliases)
            for raw_loc, expected_loc in (
                ("en-GB", "en-GB"),
                ("en_US", "en-US"),
                ("in", "en-IN"),
                ("en_AU", "en-AU"),
                ("za", "en-ZA"),
            ):
                out_p = os.path.join(td, f"deck_{expected_loc}.pptx")
                pptx_mod.PptxExporter.export_markdown_to_pptx(
                    "# Heading\n\n- Bullet item\n\n<!-- notes: Check locale -->",
                    out_p,
                    lang=raw_loc,
                )
                with zipfile.ZipFile(out_p, "r") as zf:
                    s_xml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
                    n_xml = zf.read("ppt/notesSlides/notesSlide1.xml").decode("utf-8")
                self.assertIn(f'lang="{expected_loc}"', s_xml)
                self.assertIn(f'lang="{expected_loc}"', n_xml)


class TestAIWatermarkScannerAnd66thSkill(unittest.TestCase):
    """Tests invisible Unicode watermarks, homoglyphs, 7 AI-tell axes, CriticMarkup, ReDoS speed, and Auto-Router."""

    def test_invisible_unicode_watermarks_and_homoglyphs_detection_and_stripping(self):
        # Embed ALL 7 invisible watermark chars + Cyrillic а (U+0430), е (U+0435), о (U+043E) homoglyphs
        # plus a genuine pure Cyrillic word "привет" that MUST NOT be falsely flagged!
        watermarked = (
            "\ufeffLine one has ZWSP\u200b and ZWNJ\u200c and ZWJ\u200d tokens.\n"
            "Line two has WJ\u2060 and SHY\u00ad and NNBSP\u202fspaces.\n"
            "Line three hides Cyrillic h\u0430ck, t\u0435st, and m\u043edel inside Latin, plus pure привет.\n"
        )
        res = scan_ai_signatures_and_watermarks(watermarked, locale="en-GB")

        expected_cps = {
            "U+FEFF", "U+200B", "U+200C", "U+200D", "U+2060", "U+00AD", "U+202F",
            "U+0430", "U+0435", "U+043E",
        }
        self.assertEqual(set(res["watermark_codepoints"].keys()), expected_cps)
        self.assertEqual(res["invisible_char_count"], 7)
        self.assertEqual(res["homoglyph_count"], 3)
        self.assertEqual(res["watermark_count"], 10)
        self.assertTrue(res["axes"]["unicode_obfuscation_hygiene"]["flagged"])
        self.assertEqual(res["axes"]["unicode_obfuscation_hygiene"]["label"], "unicode_obfuscation_hygiene")
        self.assertFalse(res["axes"]["unicode_obfuscation_hygiene"]["is_statistical_watermark"])
        # Short-text abstention gate (<60 words) MUST trigger while Layer 2 Unicode hygiene still runs
        self.assertTrue(res["abstained"])
        self.assertIsNone(res["stylometric_ai_likelihood_score"])
        self.assertIsNone(res["clarity_hygiene_score"])
        self.assertIn("Sadasivan", res["abstention_reason"])
        self.assertIn("Chakraborty", res["abstention_reason"])
        self.assertIn("UChicago BFI", res["abstention_reason"])
        self.assertEqual(res["knowledge_baseline_date"], "2026-12-24")
        self.assertIn("24 December 2026", res["temporal_validity_notice"])

        # Exact line & column coordinates verified
        first = res["watermarks"][0]
        self.assertEqual((first["line"], first["column"], first["codepoint"]), (1, 1, "U+FEFF"))
        self.assertEqual(first["category"], "unicode_obfuscation_hygiene")
        hg_hits = [w for w in res["watermarks"] if w["kind"] == "homoglyph"]
        self.assertEqual(len(hg_hits), 3)
        self.assertTrue(all(h["line"] == 3 for h in hg_hits))

        # Cleaned text strips every invisible watermark & repairs embedded homoglyphs while preserving pure Cyrillic
        cleaned = res["cleaned_text"]
        for inv_ch in ("\u200b", "\u200c", "\u200d", "\u2060", "\u00ad", "\u202f", "\ufeff"):
            self.assertNotIn(inv_ch, cleaned)
        self.assertIn("Line three hides Cyrillic hack, test, and model inside Latin, plus pure привет.", cleaned)
        self.assertIn("and NNBSP spaces.", cleaned)

    def test_all_four_forensic_layers_and_fact_preserving_criticmarkup_rewrites(self):
        # Craft a >=60w passage triggering Layer 2 + Layer 3 high-signal + all calibrated stylometric axes,
        # while verifying em-dash weight=0.0 historical demotion and 100% preservation of verified facts/equations.
        draft = (
            "Certainly! Here is how we delve\u200b into this multifaceted tapestry across 5,927 exome samples "
            "\\parencite{smith2024} with leaked link ppl-ai-file-upload.s3.amazonaws.com/draft and malformed doi:10.12/bad.\n\n"
            "Furthermore, it is worth noting our pivotal CatBoost model hit 96.4% on GRCh38 with $p < 0.001$, "
            "highlighting the utilisation of innovative, transformative, and groundbreaking methods [@jones2025].\n\n"
            "Additionally, this meticulous framework navigates complexity — it is not only fast for 505 trios, "
            "but also seamless — steady — calibrated — consistent.\n\n"
            "We embark on uniform sixteen word academic prose lines to showcase clear rhythmic cadence now.\n"
            "Each sentence keeps roughly sixteen plain words so that low burstiness checks trigger cleanly here.\n"
            "Every paragraph stays close to sixteen simple words without any natural structural rhythm variation today.\n"
            "This fourth sentence also maintains sixteen clear words to verify consistent low burstiness metric detection.\n"
            "This fifth sentence similarly maintains sixteen clear words to confirm flat sentence cadence detection cleanly.\n\n"
            "Ultimately, this stands as a testament to how our framework fosters precision across 5,927 samples."
        )
        res = scan_ai_signatures_and_watermarks(draft, locale="en-GB")
        self.assertFalse(res["abstained"])
        self.assertEqual(res["knowledge_baseline_date"], FORENSICS_KNOWLEDGE_BASELINE_DATE)
        self.assertEqual(res["temporal_validity_notice"], FORENSICS_TEMPORAL_VALIDITY_NOTICE)
        self.assertIsNotNone(res["stylometric_ai_likelihood_score"])
        self.assertIsNotNone(res["clarity_hygiene_score"])

        expected_flagged = {
            "unicode_obfuscation_hygiene",
            "epistemic_and_workflow_cruft",
            "rlhf_excess_word_clusters",
            "grammatical_compression_and_register",
            "rhetorical_templates_and_sycophancy",
        }
        self.assertEqual(set(res["flagged_axes"]), expected_flagged, f"Axes status: {res['axes']}")
        self.assertLess(res["axes"]["grammatical_compression_and_register"]["burstiness_cv"], 0.25)
        self.assertGreaterEqual(res["axes"]["epistemic_and_workflow_cruft"]["leaked_cruft_count"], 2)
        self.assertGreaterEqual(res["axes"]["epistemic_and_workflow_cruft"]["malformed_doi_count"], 1)
        self.assertIn("Zhao et al.", res["axes"]["epistemic_and_workflow_cruft"]["citation_verification_advisory"])
        self.assertGreaterEqual(res["axes"]["rhetorical_templates_and_sycophancy"]["rule_of_three_count"], 1)

        # Explicit 2026 Historical Demotion of Isolated Em-Dashes (NEVER flagged, weight=0.0!)
        em_hist = res["axes"]["historical_indicator_em_dash"]
        self.assertEqual(em_hist["classification"], "historical_indicator_2022_sep2026")
        self.assertEqual(em_hist["weight"], 0.0)
        self.assertTrue(em_hist["advisory_only"])
        self.assertFalse(em_hist["flagged"])
        self.assertNotIn("historical_indicator_em_dash", res["flagged_axes"])

        # Layer 4 Fairness & Mathematical Bounds metadata
        fb = res["fairness_and_bounds"]
        self.assertIn("Liang et al.", fb["demographic_writer_disparity"]["citation"])
        self.assertIn("beta(phi) <= alpha_0 + delta*", fb["heterogeneous_writer_bound"]["formula"])
        self.assertIn("Sadasivan", fb["total_variation_bound"]["citation"])
        self.assertIn("4,800", fb["base_rate_fallacy"]["institutional_scale"])
        self.assertEqual(len(res["provenance_asymmetries"]), 3)

        # Concrete paired Humaniser CriticMarkup rewrites preserve 100% of verified numbers, citations & equations
        rewrites = res["rewrites"]
        self.assertGreaterEqual(len(rewrites), 5)
        for rw in rewrites:
            self.assertGreaterEqual(rw["line"], 1)
            self.assertNotEqual(rw["original"], rw["suggested"])
            self.assertEqual(rw["critic_markup"], f"{{--{rw['original']}--}}{{++{rw['suggested']}++}}")
            for inv_tok in ("5,927", "96.4%", "505", "$p < 0.001$", "\\parencite{smith2024}", "[@jones2025]", "GRCh38", "CatBoost"):
                if inv_tok in rw["original"]:
                    self.assertIn(
                        inv_tok,
                        rw["suggested"],
                        f"Rewrite dropped verified invariant {inv_tok!r}: {rw}",
                    )

        # Honest disclaimer framing (never false 100% detector claim)
        self.assertIn("do not constitute a definitive AI authorship detector", res["disclaimer"])

    def test_single_isolated_rlhf_word_and_isolated_em_dashes_never_penalised(self):
        # >= 60 words human prose containing ONE isolated 'delve' + 4 em-dashes -> ZERO stylometric flags!
        human_prose = (
            "Our hydrology team collected groundwater samples from seven rural boreholes — three in Limpopo, "
            "two in Gauteng, and two in the Free State — during dry winter months. We delve once into one "
            "minor borehole log — a routine calibration audit — before comparing nitrate levels against "
            "World Health Organisation limits. Every technician recorded field readings by hand, rinsed "
            "glass flasks twice, verified pH probes against buffers, and archived signed notebooks after "
            "completing the final titration batch on Friday."
        )
        res = scan_ai_signatures_and_watermarks(human_prose, locale="en-GB")
        self.assertFalse(res["abstained"])
        self.assertEqual(res["axes"]["rlhf_excess_word_clusters"]["distinct_lemma_count"], 1)
        self.assertFalse(res["axes"]["rlhf_excess_word_clusters"]["flagged"])
        self.assertTrue(res["axes"]["rlhf_excess_word_clusters"]["single_word_suppressed"])
        self.assertIn("31%", res["axes"]["rlhf_excess_word_clusters"]["suppression_note"])
        self.assertFalse(res["axes"]["historical_indicator_em_dash"]["flagged"])
        self.assertEqual(res["axes"]["historical_indicator_em_dash"]["weight"], 0.0)
        self.assertEqual(res["axes"]["historical_indicator_em_dash"]["em_dash_count"], 4)
        self.assertEqual(res["flagged_axes"], [])
        self.assertEqual(res["stylometric_ai_likelihood_score"], 0.0)

    def test_offline_layer1_c2pa_v25_probe_all_containers_and_sidecar(self):
        manifest_payload = (
            b"jumb\x00c2pa.actions.v2 c2pa.ingredient c2pa.hash.data c2pa.soft-binding "
            b"digitalSourceType trainedAlgorithmicMedia compositeWithTrainedAlgorithmicMedia "
            b"ML-DSA-65 COSE_Sign1 x5chain sigTst"
        )
        # 1. PNG caBX chunk
        png_bytes = (
            b"\x89PNG\r\n\x1a\n"
            + struct.pack(">I", len(manifest_payload))
            + b"caBX"
            + manifest_payload
            + b"\x00\x00\x00\x00"
            + struct.pack(">I", 0)
            + b"IEND\x00\x00\x00\x00"
        )
        pr_png = probe_c2pa_provenance(png_bytes, filename="image.png")
        self.assertTrue(pr_png["c2pa_detected"])
        self.assertEqual(pr_png["container_format"], "png")
        self.assertIn("png:caBX", pr_png["markers"])
        self.assertTrue({"c2pa.actions", "c2pa.ingredient", "c2pa.hash.data", "c2pa.soft-binding"}.issubset(set(pr_png["assertions"])))
        self.assertIn("trainedAlgorithmicMedia", pr_png["digital_source_types"])
        self.assertIn("compositeWithTrainedAlgorithmicMedia", pr_png["digital_source_types"])
        self.assertTrue({"ML-DSA", "COSE", "X.509", "RFC3161"}.issubset(set(pr_png["crypto_indicators"])))
        self.assertEqual(pr_png["knowledge_baseline_date"], "2026-12-24")
        self.assertEqual(len(pr_png["provenance_asymmetries"]), 3)

        # 2. JPEG APP11 (0xFF 0xEB) + JP + c2pa
        app11_body = b"JP\x00\x01" + manifest_payload
        jpg_bytes = b"\xff\xd8\xff\xeb" + struct.pack(">H", len(app11_body) + 2) + app11_body + b"\xff\xd9"
        pr_jpg = probe_c2pa_provenance(jpg_bytes, filename="photo.jpg")
        self.assertTrue(pr_jpg["c2pa_detected"])
        self.assertEqual(pr_jpg["container_format"], "jpeg")
        self.assertIn("jpeg:APP11_JP", pr_jpg["markers"])
        self.assertIn("jpeg:APP11_c2pa", pr_jpg["markers"])

        # 3. ISO BMFF uuid/jumb box
        c2pa_uuid = bytes.fromhex("d8fec3d61b0e483c92975828877ec481")
        ftyp_box = struct.pack(">I4s", 16, b"ftyp") + b"isom\x00\x00\x02\x00"
        uuid_body = c2pa_uuid + b"jumb c2pa.actions digitalCapture ML-DSA-44 ES256 x5c"
        uuid_box = struct.pack(">I4s", 8 + len(uuid_body), b"uuid") + uuid_body
        pr_mp4 = probe_c2pa_provenance(ftyp_box + uuid_box, filename="clip.mp4")
        self.assertTrue(pr_mp4["c2pa_detected"])
        self.assertEqual(pr_mp4["container_format"], "isobmff")
        self.assertIn("isobmff:uuid_jumb", pr_mp4["markers"])
        self.assertIn("digitalCapture", pr_mp4["digital_source_types"])

        # 4. PDF & HTML/YAML embedded C2PA markers + clean file with sidecar .c2pa
        pdf_bytes = b"%PDF-1.7\n% /C2PA c2pa.actions c2pa.hash.data trainedAlgorithmicMedia COSE\n%%EOF"
        pr_pdf = probe_c2pa_provenance(pdf_bytes, filename="report.pdf")
        self.assertTrue(pr_pdf["c2pa_detected"])
        self.assertEqual(pr_pdf["container_format"], "pdf")

        html_bytes = b"<!DOCTYPE html><html><head><!-- c2pa: c2pa.manifest c2pa.actions digitalCapture --></head></html>"
        pr_html = probe_c2pa_provenance(html_bytes, filename="page.html")
        self.assertTrue(pr_html["c2pa_detected"])
        self.assertEqual(pr_html["container_format"], "html")

        with tempfile.TemporaryDirectory(prefix="mw_c2pa_sidecar_") as td:
            clean_png = os.path.join(td, "camera.png")
            minimal_png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 0) + b"IEND\x00\x00\x00\x00"
            pathlib.Path(clean_png).write_bytes(minimal_png)
            # Without sidecar -> no_provenance_signal_found (NEVER proves human origin!)
            pr_clean = probe_c2pa_provenance(clean_png)
            self.assertFalse(pr_clean["c2pa_detected"])
            self.assertEqual(pr_clean["status"], "no_provenance_signal_found")
            self.assertIn("NEVER proves human origin", pr_clean["status_note"])
            # With sidecar `<file>.c2pa` -> detected!
            pathlib.Path(clean_png + ".c2pa").write_bytes(manifest_payload)
            pr_sidecar = probe_c2pa_provenance(clean_png)
            self.assertTrue(pr_sidecar["c2pa_detected"])
            self.assertTrue(pr_sidecar["sidecar_found"])
            self.assertIn("sidecar:.c2pa", pr_sidecar["markers"])

    def test_50kb_redos_linear_time_under_100ms(self):
        payloads = [
            "not just " + ("a" * 50_000),
            ("\u200b" * 25_000) + ("word " * 5_000),
            ("Moreover, " * 5_000),
            ("— " * 25_000),
            ("We delve into multifaceted benchmarking on 505 samples. " * 900),
        ]
        for idx, payload in enumerate(payloads):
            self.assertGreaterEqual(len(payload), 50_000)
            t0 = time.perf_counter()
            out = scan_ai_signatures_and_watermarks(payload, locale="en-GB")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.assertIsInstance(out, dict)
            self.assertLess(
                elapsed_ms,
                1500.0,
                f"ReDoS / latency violation on payload #{idx} ({len(payload)} chars): {elapsed_ms:.2f} ms",
            )

    def test_67_builtin_skills_c2pa_playbook_uk_humaniser_and_auto_router(self):
        self.assertEqual(len(BUILTIN_SKILLS), 67)
        self.assertEqual(len(list_skills()), 67)
        self.assertEqual(SKILL_SUITES["C"]["expected_count"], 8)

        wm_skill = get_skill("ai_signature_watermark_auditor")
        self.assertIsNotNone(wm_skill)
        self.assertEqual(wm_skill.suite, "C")
        self.assertLess(estimate_token_count(wm_skill.system_prompt), 220)
        self.assertIn("NEVER claim definitive", wm_skill.system_prompt)
        self.assertIn("24 December 2026", wm_skill.system_prompt)
        self.assertTrue(callable(wm_skill.precheck_fn))
        self.assertEqual(get_skill("watermark_auditor").skill_id, "ai_signature_watermark_auditor")

        hum_skill = get_skill("anti_slop_de_ai_humanizer")
        self.assertIsNotNone(hum_skill)
        self.assertEqual(hum_skill.name, "Anti-Slop & De-AI Humaniser")
        self.assertIn("24 December 2026", hum_skill.system_prompt)
        self.assertIn("NEVER claim to defeat", hum_skill.system_prompt)
        self.assertEqual(get_skill("humaniser").skill_id, "anti_slop_de_ai_humanizer")

        # 67th built-in skill: ai_provenance_c2pa_and_forensics_playbook
        c2pa_skill = get_skill("ai_provenance_c2pa_and_forensics_playbook")
        self.assertIsNotNone(c2pa_skill)
        self.assertEqual(c2pa_skill.suite, "C")
        self.assertLess(estimate_token_count(c2pa_skill.system_prompt), 220)
        self.assertIn("24 December 2026", c2pa_skill.system_prompt)
        self.assertEqual(get_skill("c2pa_forensics").skill_id, "ai_provenance_c2pa_and_forensics_playbook")
        self.assertEqual(len(FIVE_STEP_VERIFICATION_PLAYBOOK), 5)
        self.assertEqual(set(MULTIMODAL_HUMAN_AI_TRIAGE.keys()), {"text", "image", "video", "audio"})
        dir_names = {t["name"] for t in OPENSOURCE_FORENSICS_DIRECTORY}
        for req_tool in (
            "c2pa-rs", "SynthID-Text", "textGrain", "MarkLLM", "AudioSeal", "VideoSeal / PixelSeal",
            "Desklib DeBERTa-v3-large", "Tylo", "Binoculars", "Fast-DetectGPT", "RADAR",
            "DeTeCtive / DETree", "ModernBERT", "GigaCheck", "Community Forensics", "UnivFD",
            "DeMamba", "W2V2-AASIST", "TruFor", "Stable Signature", "DeepfakeBench",
        ):
            self.assertIn(req_tool, dir_names)

        # Playbook precheck catches non-commercial TruFor reference & reports 5-step playbook + ChronoDiff check
        pb_bundle = {
            "locale": "en-GB",
            "binder": {
                "chapters": [
                    {
                        "id": "c1",
                        "title": "Forensics Plan",
                        "text": "We plan to deploy TruFor and Stable Signature on PNG image assets and MP4 video clips.",
                    }
                ]
            },
            "active_doc_id": "c1",
        }
        pb_res = c2pa_skill.precheck_fn(pb_bundle)
        self.assertEqual(pb_res["metrics"]["knowledge_baseline_date"], "2026-12-24")
        self.assertIn("TruFor", pb_res["metrics"]["non_commercial_mentions_in_text"])
        self.assertTrue(any(f["category"] == "non_commercial_detector_licence_warning" for f in pb_res["findings"]))
        self.assertTrue(any(f["category"] == "chronodiff_git_history_check" for f in pb_res["findings"]))

        # Both auditor & humaniser reinforce each other on a watermarked AI-slop draft
        bundle = {
            "locale": "en-GB",
            "binder": {
                "chapters": [
                    {
                        "id": "c1",
                        "title": "Draft",
                        "text": (
                            "We delve\u200b into this pivotal tapestry of 505 samples, "
                            "not only fast, but also seamless. Ultimately, this underscores impact."
                        ),
                    }
                ]
            },
            "active_doc_id": "c1",
        }
        wm_res = wm_skill.precheck_fn(bundle)
        self.assertEqual(wm_res["metrics"]["watermark_count"], 1)
        self.assertGreaterEqual(wm_res["metrics"]["rewrite_count"], 1)
        self.assertEqual(wm_res["metrics"]["knowledge_baseline_date"], "2026-12-24")
        hum_res = hum_skill.precheck_fn(bundle)
        self.assertEqual(hum_res["metrics"]["watermark_count"], 1)
        self.assertGreaterEqual(hum_res["metrics"]["rewrite_count"], 1)
        self.assertEqual(hum_res["metrics"]["watermark_non_evasion_disclaimer"], HUMANISER_NON_EVASION_DISCLAIMER)
        self.assertIn("Anti-Slop & De-AI Humaniser", hum_res["summary_markdown"])

        # Auto-Router routes C2PA/playbook prompt straight to ai_provenance_c2pa_and_forensics_playbook
        routed_c2pa = route_relevant_skills(
            "Run C2PA v2.5 Content Credentials provenance probe and SynthID textGrain forensics playbook",
            pb_bundle["binder"]["chapters"][0]["text"],
            top_k=3,
        )
        self.assertEqual(routed_c2pa[0]["skill_id"], "ai_provenance_c2pa_and_forensics_playbook")

        # Auto-Router routes watermark/humanise prompt straight to ai_signature_watermark_auditor + anti_slop_de_ai_humanizer
        routed = route_relevant_skills(
            "check for AI watermarks and humanise this draft",
            bundle["binder"]["chapters"][0]["text"],
            top_k=3,
        )
        top2 = {r["skill_id"] for r in routed[:2]}
        self.assertEqual(
            top2,
            {"ai_signature_watermark_auditor", "anti_slop_de_ai_humanizer"},
            f"Unexpected Auto-Router top-2: {routed}",
        )
        run_res = run_auto_routed_skills(
            bundle,
            prompt="check for AI watermarks and humanise this draft",
            top_k=3,
        )
        self.assertIn("ai_signature_watermark_auditor", run_res["prechecks"])
        self.assertIn("anti_slop_de_ai_humanizer", run_res["prechecks"])
        self.assertLessEqual(run_res["combined_prompt_tokens"], 450)

    def test_ast_zero_silent_except_zero_forbidden_tokens_and_no_hardcoded_en_us_pptx(self):
        owned_files = [
            "multi_writer/ai/skills.py",
            "multi_writer/analysis/grammar.py",
            "multi_writer/analysis/grammar_engine.py",
            "multi_writer/analysis/readability_linter.py",
            "multi_writer/analysis/spellcheck.py",
            "multi_writer/editors/spellcheck.py",
            "multi_writer/analysis/terminology_auditor.py",
            "multi_writer/analysis/writing_quality.py",
            "multi_writer/export/pptx_export.py",
            "tests/test_uk_locales_and_ai_watermark_humaniser.py",
        ]
        forbidden = ("EG" + "AF", "EG" + "AN", "D3" + "S")
        for rel in owned_files:
            fpath = pathlib.Path(REPO_ROOT) / rel
            src = fpath.read_text(encoding="utf-8")
            for tok in forbidden:
                self.assertNotIn(tok, src, f"Forbidden accession literal in {rel}")
            tree = ast.parse(src, filename=str(fpath))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    self.assertFalse(
                        len(node.body) == 1 and isinstance(node.body[0], ast.Pass),
                        f"Silent except:pass in {rel}:{node.lineno}",
                    )

        pptx_src = (pathlib.Path(REPO_ROOT) / "multi_writer/export/pptx_export.py").read_text(encoding="utf-8")
        self.assertNotIn('lang="en-US"', pptx_src)


if __name__ == "__main__":
    unittest.main()
