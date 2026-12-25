"""
Multi-Writer — Orthograph & CadenceMeter: Unified Single-Pass Proofreading Facade
==============================================================================
Module:       multi_writer.analysis.writing_quality
Layer:        Analysis — Orthograph / CadenceMeter
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib; `multi_writer.analysis.{grammar,readability_linter,
              nlp_context,terminology_auditor,stats}`, `multi_writer.editors.spellcheck`

Purpose:
    Consolidates Orthograph's five offline editorial analysis engines behind a
    single deterministic API (`WritingQualityEngine.audit_document`) calibrated
    for `academic_gb`, `academic_us`, and `creative` profiles with overlapping
    issue deduplication into one offset-sorted stream.

Security & Rootless Invariants:
    - Strictly offline and read-only by default (zero external downloads or
      network calls; callable both as an instance and class facade).

Key Exports:
    - `WritingQualityEngine`, `audit_document`
"""

from __future__ import annotations

from bisect import bisect_right
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

from ..core.logging_utils import get_logger
from ..editors.spellcheck import OfflineSpellChecker
from .grammar import (
    COMMONWEALTH_ENGLISH_LOCALES,
    DEFAULT_ENGLISH_LOCALE,
    SUPPORTED_ENGLISH_LOCALES,
    OfflineGrammarChecker,
    normalize_english_locale,
)
from .nlp_context import LocalEntityTracker
from .readability_linter import ReadabilityStyleLinter
from .stats import compute_text_statistics
from .terminology_auditor import audit_project_terminology

_logger = get_logger("analysis.writing_quality")


STYLE_PROFILES: Dict[str, Dict[str, Any]] = {
    "academic_gb": {
        "spelling_standard": "en-GB",
        "terminology_spelling": "en-GB",
        "hard_sentence_words": 28,
        "very_hard_sentence_words": 40,
        "check_acronyms": True,
        "check_nominalisations": True,
        "passive_tolerance": 0.25,
    },
    "academic_us": {
        "spelling_standard": "en-US",
        "terminology_spelling": "en-US",
        "hard_sentence_words": 28,
        "very_hard_sentence_words": 40,
        "check_acronyms": True,
        "check_nominalisations": True,
        "passive_tolerance": 0.25,
    },
    "academic_in": {
        "spelling_standard": "en-IN",
        "terminology_spelling": "en-IN",
        "hard_sentence_words": 28,
        "very_hard_sentence_words": 40,
        "check_acronyms": True,
        "check_nominalisations": True,
        "passive_tolerance": 0.25,
    },
    "academic_au": {
        "spelling_standard": "en-AU",
        "terminology_spelling": "en-AU",
        "hard_sentence_words": 28,
        "very_hard_sentence_words": 40,
        "check_acronyms": True,
        "check_nominalisations": True,
        "passive_tolerance": 0.25,
    },
    "academic_za": {
        "spelling_standard": "en-ZA",
        "terminology_spelling": "en-ZA",
        "hard_sentence_words": 28,
        "very_hard_sentence_words": 40,
        "check_acronyms": True,
        "check_nominalisations": True,
        "passive_tolerance": 0.25,
    },
    "creative": {
        "spelling_standard": "off",
        "terminology_spelling": "auto",
        "hard_sentence_words": 22,
        "very_hard_sentence_words": 32,
        "check_acronyms": False,
        "check_nominalisations": False,
        "passive_tolerance": 0.12,
    },
}

_PROFILE_ALIASES: Dict[str, str] = {
    "academic_gb": "academic_gb",
    "academic-gb": "academic_gb",
    "academic_uk": "academic_gb",
    "en-gb": "academic_gb",
    "en_gb": "academic_gb",
    "uk": "academic_gb",
    "gb": "academic_gb",
    "academic_us": "academic_us",
    "academic-us": "academic_us",
    "en-us": "academic_us",
    "en_us": "academic_us",
    "us": "academic_us",
    "academic_in": "academic_in",
    "academic-in": "academic_in",
    "en-in": "academic_in",
    "en_in": "academic_in",
    "in": "academic_in",
    "academic_au": "academic_au",
    "academic-au": "academic_au",
    "en-au": "academic_au",
    "en_au": "academic_au",
    "au": "academic_au",
    "academic_za": "academic_za",
    "academic-za": "academic_za",
    "en-za": "academic_za",
    "en_za": "academic_za",
    "za": "academic_za",
    "creative": "creative",
    "fiction": "creative",
    "novel": "creative",
    "narrative": "creative",
}

_SEVERITY_WEIGHT: Dict[str, float] = {
    "error": 4.0,
    "warning": 1.8,
    "info": 0.6,
}

_SEVERITY_RANK: Dict[str, int] = {
    "error": 0,
    "warning": 1,
    "info": 2,
}


def _build_line_starts(text: str) -> List[int]:
    starts = [0]
    idx = text.find("\n")
    while idx != -1:
        starts.append(idx + 1)
        idx = text.find("\n", idx + 1)
    return starts


def _offset_to_line(line_starts: List[int], offset: int) -> int:
    if offset < 0:
        return 0
    return bisect_right(line_starts, offset)


def _score_to_grade(score: float) -> str:
    if score >= 90.0:
        return "A"
    if score >= 80.0:
        return "B"
    if score >= 70.0:
        return "C"
    if score >= 60.0:
        return "D"
    return "F"


class _DualCallableMethod:
    """Descriptor allowing ``WritingQualityEngine.audit_document(...)`` to work on both class and instance."""

    def __init__(self, func):
        self._func = func

    def __get__(self, instance, owner=None):
        target = instance if instance is not None else owner()
        return self._func.__get__(target, owner)


class WritingQualityEngine:
    """
    Unified offline writing-quality facade orchestrating grammar, readability,
    spelling, terminology consistency, and scene entity extraction in one pass.
    """

    def __init__(self, project_root: Optional[str] = None) -> None:
        self.project_root = project_root
        self._grammar_by_locale: Dict[str, OfflineGrammarChecker] = {
            loc: OfflineGrammarChecker(offline_only=True, language=loc)
            for loc in SUPPORTED_ENGLISH_LOCALES
        }
        self._grammar_gb = self._grammar_by_locale["en-GB"]
        self._grammar_us = self._grammar_by_locale["en-US"]
        self._readability = ReadabilityStyleLinter(project_root=project_root, default_spelling=DEFAULT_ENGLISH_LOCALE)
        self._spellchecker = OfflineSpellChecker(project_root=project_root, locale=DEFAULT_ENGLISH_LOCALE)
        self._entity_tracker = LocalEntityTracker()

    @staticmethod
    def resolve_profile(style_profile: Optional[str]) -> Tuple[str, Dict[str, Any]]:
        key = _PROFILE_ALIASES.get(str(style_profile or "academic_gb").strip().lower(), "academic_gb")
        return key, dict(STYLE_PROFILES[key])

    @staticmethod
    def _normalize_terminology_terms(
        terminology_terms: Optional[Union[Dict[str, str], Iterable[str]]],
    ) -> Tuple[Dict[str, str], Set[str]]:
        """
        Normalizes ``terminology_terms`` into:
          - ``preferred_map``: ``{disallowed_term: preferred_term}``
          - ``protected_words``: lowercase domain tokens to exempt from spellcheck false positives
        """
        preferred_map: Dict[str, str] = {}
        protected_words: Set[str] = set()

        if isinstance(terminology_terms, dict):
            for bad, good in terminology_terms.items():
                b_s = str(bad or "").strip()
                g_s = str(good or "").strip()
                if b_s and g_s:
                    preferred_map[b_s] = g_s
                    for tok in re.findall(r"[A-Za-z][A-Za-z'\-]*", g_s):
                        protected_words.add(tok.lower())
        elif terminology_terms is not None:
            for item in terminology_terms:
                term_s = str(item or "").strip()
                if not term_s:
                    continue
                for tok in re.findall(r"[A-Za-z][A-Za-z'\-]*", term_s):
                    protected_words.add(tok.lower())

        return preferred_map, protected_words

    @_DualCallableMethod
    def audit_document(
        self,
        text: str,
        *,
        style_profile: str = "academic_gb",
        locale: Optional[str] = None,
        terminology_terms: Optional[Union[Dict[str, str], Iterable[str]]] = None,
        full_project_text: Optional[str] = None,
        document_title: str = "Document",
    ) -> Dict[str, Any]:
        """
        Audits ``text`` in a single unified pass across grammar, readability,
        spellcheck, terminology consistency, and entity context.

        Args:
            text: Raw Markdown, LaTeX, or plain prose document text.
            style_profile: One of ``"academic_gb"``, ``"academic_us"``,
                ``"academic_in"``, ``"academic_au"``, ``"academic_za"``,
                regional locale tag (``"en-GB"``..``"en-ZA"``), or ``"creative"``.
            locale: Optional explicit regional English locale override
                (``"en-GB"``, ``"en-US"``, ``"en-IN"``, ``"en-AU"``, ``"en-ZA"``).
            terminology_terms: Optional dict ``{deprecated_term: preferred_term}``
                or iterable of canonical domain terms to protect from spelling
                false positives.
            full_project_text: Optional prior manuscript context used by the
                readability linter for cross-chapter acronym resolution.
            document_title: Logical label passed to the terminology auditor.

        Returns:
            Structured report dict containing:
            ``score``, ``grade``, ``style_profile``, ``locale``, ``issues``,
            ``readability``, ``grammar_hits``, ``spelling_hits``,
            ``terminology_hits``, ``passive_ratio``, ``entities``,
            ``issue_counts``, and ``summary``.
        """
        raw_text = str(text or "")
        profile_name, profile_cfg = self.resolve_profile(style_profile)
        if locale is not None:
            norm_loc = normalize_english_locale(locale)
            profile_cfg["spelling_standard"] = norm_loc
            profile_cfg["terminology_spelling"] = norm_loc
            active_locale: Optional[str] = norm_loc
        else:
            sp_std = profile_cfg["spelling_standard"]
            active_locale = sp_std if sp_std in SUPPORTED_ENGLISH_LOCALES else None
        preferred_map, protected_words = self._normalize_terminology_terms(terminology_terms)

        base_stats = compute_text_statistics(raw_text)
        if not raw_text.strip():
            readability_empty = {
                "flesch_reading_ease": float(base_stats.get("flesch_reading_ease", 0.0)),
                "flesch_kincaid_grade": float(base_stats.get("flesch_kincaid_grade", 0.0)),
                "gunning_fog": float(base_stats.get("gunning_fog", 0.0)),
                "automated_readability_index": float(base_stats.get("automated_readability_index", 0.0)),
                "words": 0,
                "sentences": 0,
                "paragraphs": 0,
                "avg_sentence_length": 0.0,
                "reading_time_min": 0.0,
                "spelling_standard": profile_cfg["spelling_standard"],
                "category_counts": {},
            }
            return {
                "score": 100.0,
                "grade": "A",
                "style_profile": profile_name,
                "locale": active_locale or DEFAULT_ENGLISH_LOCALE,
                "issues": [],
                "readability": readability_empty,
                "grammar_hits": [],
                "spelling_hits": [],
                "terminology_hits": [],
                "passive_ratio": 0.0,
                "entities": {"characters": [], "locations": [], "organizations": []},
                "issue_counts": {
                    "total": 0,
                    "grammar": 0,
                    "spelling": 0,
                    "terminology": 0,
                    "readability": 0,
                },
                "summary": f"Score 100/100 (Grade A) [{profile_name}] — empty document (0 words, 0 issues).",
            }

        line_starts = _build_line_starts(raw_text)

        # 1. Grammar & Clarity Pass (grammar.py)
        grammar_checker = self._grammar_by_locale.get(active_locale or DEFAULT_ENGLISH_LOCALE, self._grammar_gb)
        raw_grammar = grammar_checker.check(raw_text)
        grammar_hits: List[Dict[str, Any]] = []
        for gi in raw_grammar:
            excerpt = raw_text[gi.offset : gi.offset + gi.length].strip() if gi.offset >= 0 else ""
            if len(excerpt) > 120:
                excerpt = excerpt[:117].rstrip() + "..."
            sev = "error" if gi.rule_id in ("REPEATED_WORD", "CONFUSED_WORD", "DOUBLE_PUNCT") else (
                "info" if gi.rule_id in ("WEASEL_WORD", "PASSIVE_VOICE") else "warning"
            )
            grammar_hits.append(
                {
                    "source": "grammar",
                    "category": gi.category,
                    "severity": sev,
                    "rule_id": gi.rule_id,
                    "message": gi.message,
                    "offset": gi.offset,
                    "length": gi.length,
                    "line_no": _offset_to_line(line_starts, gi.offset),
                    "excerpt": excerpt,
                    "replacements": list(gi.replacements or []),
                }
            )

        # 2. Readability & Style Linter Pass (readability_linter.py)
        custom_rules: Dict[str, Any] = {
            "hard_sentence_words": profile_cfg["hard_sentence_words"],
            "very_hard_sentence_words": profile_cfg["very_hard_sentence_words"],
        }
        if preferred_map:
            custom_rules["preferred_terms"] = dict(preferred_map)

        lint_report = self._readability.analyze_text(
            raw_text,
            spelling_standard=profile_cfg["spelling_standard"],
            custom_rules=custom_rules,
            full_project_text=full_project_text,
        )

        readability_hits: List[Dict[str, Any]] = []
        readability_preferred_hits: List[Dict[str, Any]] = []
        for hl in lint_report.get("highlights", []):
            cat = str(hl.get("category", ""))
            if not profile_cfg["check_acronyms"] and cat == "undefined_acronym":
                continue
            if not profile_cfg["check_nominalisations"] and cat == "nominalisation":
                continue
            start = int(hl.get("start", -1))
            end = int(hl.get("end", start))
            sev = "warning" if cat in (
                "very_hard_sentence",
                "spelling_mismatch",
                "undefined_acronym",
                "preferred_term",
            ) else "info"
            entry = {
                "source": "terminology" if cat in ("preferred_term", "undefined_acronym") else "readability",
                "category": "Terminology" if cat in ("preferred_term", "undefined_acronym") else "Readability",
                "severity": sev,
                "rule_id": cat.upper(),
                "message": str(hl.get("suggestion", "")),
                "offset": start,
                "length": max(0, end - start),
                "line_no": int(hl.get("line_no", _offset_to_line(line_starts, start))),
                "excerpt": str(hl.get("excerpt", "")),
                "replacements": [preferred_map[hl["excerpt"]]]
                if cat == "preferred_term" and hl.get("excerpt") in preferred_map
                else [],
            }
            if cat in ("preferred_term", "undefined_acronym"):
                readability_preferred_hits.append(entry)
            else:
                readability_hits.append(entry)

        readability_summary: Dict[str, Any] = {
            "flesch_reading_ease": float(lint_report.get("flesch_reading_ease", 0.0)),
            "flesch_kincaid_grade": float(lint_report.get("flesch_kincaid_grade", 0.0)),
            "gunning_fog": float(lint_report.get("gunning_fog", 0.0)),
            "automated_readability_index": float(base_stats.get("automated_readability_index", 0.0)),
            "words": int(lint_report.get("words", 0)),
            "sentences": int(lint_report.get("sentences", 0)),
            "paragraphs": int(lint_report.get("paragraphs", 0)),
            "avg_sentence_length": float(lint_report.get("avg_sentence_length", 0.0)),
            "reading_time_min": float(lint_report.get("reading_time_min", 0.0)),
            "spelling_standard": lint_report.get("spelling_standard", profile_cfg["spelling_standard"]),
            "category_counts": dict(lint_report.get("category_counts", {})),
        }

        # 3. Offline Spellcheck Pass (spellcheck.py) — synchronised to active regional English locale
        if self._spellchecker.get_locale() != active_locale:
            self._spellchecker.set_locale(active_locale)
        raw_spelling = self._spellchecker.check_text(
            raw_text,
            include_suggestions=True,
            max_suggestions=3,
        )
        spelling_hits: List[Dict[str, Any]] = []
        for sp in raw_spelling:
            word = str(sp.get("word", ""))
            if word.lower() in protected_words:
                continue
            start = int(sp.get("start", -1))
            end = int(sp.get("end", start))
            suggs = list(sp.get("suggestions") or [])
            msg = (
                f"Possible misspelling '{word}' (suggestions: {', '.join(suggs)})."
                if suggs
                else f"Possible misspelling '{word}'."
            )
            spelling_hits.append(
                {
                    "source": "spelling",
                    "category": "Spelling",
                    "severity": "error",
                    "rule_id": "SPELLING",
                    "message": msg,
                    "offset": start,
                    "length": max(0, end - start),
                    "line_no": int(sp.get("line_no", _offset_to_line(line_starts, start))),
                    "excerpt": word,
                    "replacements": suggs,
                }
            )

        # 4. Terminology, Acronym, Spelling-Drift & Label Audit Pass (terminology_auditor.py)
        term_report = audit_project_terminology(
            [(document_title, raw_text)],
            spelling_standard=profile_cfg["terminology_spelling"],
        )
        terminology_hits: List[Dict[str, Any]] = list(readability_preferred_hits)

        if profile_cfg["check_acronyms"]:
            seen_undef_acronyms = {
                h["excerpt"].upper()
                for h in terminology_hits
                if h["rule_id"] == "UNDEFINED_ACRONYM"
            }
            for item in term_report.get("undefined_acronyms", []):
                acr = str(item.get("acronym", ""))
                if acr.upper() in seen_undef_acronyms:
                    continue
                terminology_hits.append(
                    {
                        "source": "terminology",
                        "category": "Terminology",
                        "severity": "warning",
                        "rule_id": "UNDEFINED_ACRONYM",
                        "message": f"Acronym '{acr}' used {item.get('uses', 2)}x without definition.",
                        "offset": -1,
                        "length": len(acr),
                        "line_no": int(item.get("first_line", 0)),
                        "excerpt": acr,
                        "replacements": [],
                    }
                )
            for item in term_report.get("used_before_definition", []):
                acr = str(item.get("acronym", ""))
                terminology_hits.append(
                    {
                        "source": "terminology",
                        "category": "Terminology",
                        "severity": "warning",
                        "rule_id": "ACRONYM_BEFORE_DEF",
                        "message": (
                            f"Acronym '{acr}' used at L{item.get('first_use_line', 0)} "
                            f"before first definition at L{item.get('defined_line', 0)}."
                        ),
                        "offset": -1,
                        "length": len(acr),
                        "line_no": int(item.get("first_use_line", 0)),
                        "excerpt": acr,
                        "replacements": [],
                    }
                )

        for item in term_report.get("spelling_conflicts", []):
            suggested_variant = []
            if active_locale == "en-US":
                suggested_variant = [item["us"]]
            elif active_locale in COMMONWEALTH_ENGLISH_LOCALES:
                suggested_variant = [item["uk"]]
            terminology_hits.append(
                {
                    "source": "terminology",
                    "category": "Terminology",
                    "severity": "warning",
                    "rule_id": "SPELLING_DRIFT",
                    "message": str(item.get("reason", "Regional English spelling drift detected.")),
                    "offset": -1,
                    "length": 0,
                    "line_no": 0,
                    "excerpt": f"{item.get('uk', '')} / {item.get('us', '')}",
                    "replacements": suggested_variant,
                }
            )

        for item in term_report.get("hyphenation_conflicts", []):
            terminology_hits.append(
                {
                    "source": "terminology",
                    "category": "Terminology",
                    "severity": "info",
                    "rule_id": "HYPHENATION_DRIFT",
                    "message": (
                        f"Inconsistent hyphenation: '{item['hyphenated']}' ({item['hyphenated_count']}x) "
                        f"vs '{item['spaced']}' ({item['spaced_count']}x)."
                    ),
                    "offset": -1,
                    "length": 0,
                    "line_no": 0,
                    "excerpt": item["hyphenated"],
                    "replacements": [item["hyphenated"]],
                }
            )

        for item in term_report.get("dangling_refs", []):
            loc = (item.get("locations") or [{}])[0]
            terminology_hits.append(
                {
                    "source": "terminology",
                    "category": "Terminology",
                    "severity": "error",
                    "rule_id": "DANGLING_REF",
                    "message": f"Dangling LaTeX reference '\\ref{{{item['ref']}}}' has no matching \\label.",
                    "offset": -1,
                    "length": 0,
                    "line_no": int(loc.get("line_no", 0)),
                    "excerpt": item["ref"],
                    "replacements": [],
                }
            )

        for item in term_report.get("duplicate_labels", []):
            loc = (item.get("locations") or [{}])[0]
            terminology_hits.append(
                {
                    "source": "terminology",
                    "category": "Terminology",
                    "severity": "error",
                    "rule_id": "DUPLICATE_LABEL",
                    "message": f"Duplicate LaTeX label '\\label{{{item['label']}}}'.",
                    "offset": -1,
                    "length": 0,
                    "line_no": int(loc.get("line_no", 0)),
                    "excerpt": item["label"],
                    "replacements": [],
                }
            )

        # 5. Scene / Document Entity Context Pass (nlp_context.py)
        entities = self._entity_tracker.analyze(raw_text)

        # 6. Deduplicate & Merge Unified Issues Stream
        unified_issues: List[Dict[str, Any]] = []
        seen_span_keys: Set[Tuple[str, int]] = set()

        def _dedup_bucket(issue: Dict[str, Any]) -> str:
            rid = issue["rule_id"]
            if rid in ("PASSIVE_VOICE",):
                return "PASSIVE"
            if rid in ("CLICHE", "CLICHE_OR_FILLER", "WEASEL_WORD"):
                return "CLICHE_FILLER"
            if rid in ("SPELLING_MISMATCH", "SPELLING_DRIFT"):
                return "SPELLING_VARIANT"
            return rid

        for group in (spelling_hits, grammar_hits, terminology_hits, readability_hits):
            for issue in group:
                off = int(issue.get("offset", -1))
                if off >= 0:
                    key = (_dedup_bucket(issue), off)
                    if key in seen_span_keys:
                        continue
                    seen_span_keys.add(key)
                unified_issues.append(issue)

        unified_issues.sort(
            key=lambda it: (
                it["offset"] if it["offset"] >= 0 else 10**9,
                _SEVERITY_RANK.get(it["severity"], 2),
                it["source"],
                it["rule_id"],
            )
        )

        # 7. Passive Ratio & Calibrated Composite Score (0–100) + Grade (A–F)
        sentence_count = max(1, readability_summary["sentences"])
        word_count = max(1, readability_summary["words"])
        passive_offsets = {
            it["offset"]
            for it in unified_issues
            if it["rule_id"] == "PASSIVE_VOICE" and it["offset"] >= 0
        }
        passive_ratio = round(min(1.0, len(passive_offsets) / float(sentence_count)), 4)

        weighted_issue_sum = sum(
            _SEVERITY_WEIGHT.get(it["severity"], 1.0) for it in unified_issues
        )
        # Normalize density per 100 words (floored at 50w so single-sentence snippets aren't crushed unfairly)
        density_norm = max(word_count / 100.0, 0.5)
        issue_penalty = weighted_issue_sum / density_norm * 2.2
        excess_passive = max(0.0, passive_ratio - float(profile_cfg["passive_tolerance"]))
        passive_penalty = excess_passive * 20.0

        score = round(max(0.0, min(100.0, 100.0 - issue_penalty - passive_penalty)), 1)
        grade = _score_to_grade(score)

        summary = (
            f"Score {score:.1f}/100 (Grade {grade}) [{profile_name}] — "
            f"{readability_summary['words']} words, {readability_summary['sentences']} sentences; "
            f"{len(unified_issues)} issue(s) "
            f"({len(grammar_hits)} grammar, {len(spelling_hits)} spelling, "
            f"{len(terminology_hits)} terminology, {len(readability_hits)} readability); "
            f"passive voice {passive_ratio * 100:.1f}%."
        )

        return {
            "score": score,
            "grade": grade,
            "style_profile": profile_name,
            "locale": active_locale or DEFAULT_ENGLISH_LOCALE,
            "issues": unified_issues,
            "readability": readability_summary,
            "grammar_hits": grammar_hits,
            "spelling_hits": spelling_hits,
            "terminology_hits": terminology_hits,
            "passive_ratio": passive_ratio,
            "entities": entities,
            "issue_counts": {
                "total": len(unified_issues),
                "grammar": len(grammar_hits),
                "spelling": len(spelling_hits),
                "terminology": len(terminology_hits),
                "readability": len(readability_hits),
            },
            "summary": summary,
        }


def audit_document(
    text: str,
    *,
    style_profile: str = "academic_gb",
    locale: Optional[str] = None,
    terminology_terms: Optional[Union[Dict[str, str], Iterable[str]]] = None,
    project_root: Optional[str] = None,
    full_project_text: Optional[str] = None,
    document_title: str = "Document",
) -> Dict[str, Any]:
    """Module-level convenience wrapper around ``WritingQualityEngine.audit_document``."""
    engine = WritingQualityEngine(project_root=project_root)
    return engine.audit_document(
        text,
        style_profile=style_profile,
        locale=locale,
        terminology_terms=terminology_terms,
        full_project_text=full_project_text,
        document_title=document_title,
    )


__all__ = [
    "SUPPORTED_ENGLISH_LOCALES",
    "DEFAULT_ENGLISH_LOCALE",
    "COMMONWEALTH_ENGLISH_LOCALES",
    "normalize_english_locale",
    "STYLE_PROFILES",
    "WritingQualityEngine",
    "audit_document",
]
