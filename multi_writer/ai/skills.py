"""
Multi-Writer — ScribeMind: 67-Skill Offline AI Engine & Auto-Skill Router
==============================================================================
Module:       multi_writer.ai.skills
Layer:        AI Engine — ScribeMind
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (ast, bisect, hashlib, math, os, re, struct,
              time, uuid, collections, dataclasses); `multi_writer.core.{logging_utils,
              recovery,security}`, `multi_writer.analysis.grammar`

Purpose:
    Defines ScribeMind's complete 67-Skill Unified Catalogue (`BUILTIN_SKILLS`
    across 11 suites A–K), deterministic pure-Python pre-check analysers
    (`precheck_fn`), offline Layer 1 C2PA v2.5 Content Credentials probe
    (`probe_c2pa_provenance`), 4-layer AI signature, Unicode obfuscation
    hygiene & stylometric forensics scanner (`scan_ai_signatures_and_watermarks`),
    zero-RAM Auto-Skill Router (`route_relevant_skills`, `run_auto_routed_skills`),
    project-jailed manuscript editing with CriticMarkup tracked changes &
    snapshot undo (`ManuscriptInteraction`), and the custom Markdown skill loader
    (`<project>/ai_skills/*.md`).

Security & Rootless Invariants:
    - Prompt token economy: every built-in `system_prompt` stays under 220
      tokens (combined auto-routed prompts <= 450 tokens) for 16 GB RAM models.
    - Zero-hallucination grounding: every built-in skill runs a deterministic
      pure-Python pre-check and works richly in Zero-LLM offline mode.
    - Strictly rootless & project-jailed: zero shell/subprocess calls, zero
      network calls, and all custom skills and manuscript writes enforce
      `PathSecurity.safe_join`, symlink refusal, and AnchorWAL `atomic_write`.

Key Exports:
    - `OfflineAISkill`, `SkillRegistry`, `BUILTIN_SKILLS`, `SKILL_SUITES`,
      `SKILL_ALIASES`, `VALID_SKILL_SCOPES`, `VALID_SKILL_MODULES`,
      `CUSTOM_SKILLS_SUBDIR`
    - `ProjectContextSnapshot`, `ManuscriptEditAction`, `ProjectEditAction`,
      `ManuscriptInteraction`
    - `parse_custom_skill_markdown`, `estimate_token_count`,
      `route_relevant_skills`, `run_auto_routed_skills`
"""

from __future__ import annotations

import ast
from bisect import bisect_right
import hashlib
import math
import os
import re
import struct
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from ..analysis.grammar import (
    DEFAULT_ENGLISH_LOCALE,
    SUPPORTED_ENGLISH_LOCALES,
    normalize_english_locale,
)
from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write
from ..core.security import PathSecurity, SecurityError

_logger = get_logger(__name__)
_MAX_CUSTOM_SKILL_BYTES = 65_536
_LINE_BREAK_CTRL_RE = re.compile(r"[\x00-\x1f\x7f\u0085\u2028\u2029]+")
_ENTAILMENT_STOPWORDS = frozenset({
    "that", "this", "with", "from", "were", "have", "been", "also", "such", "into",
    "more", "than", "only", "some", "when", "which", "their", "there", "these", "those",
    "about", "after", "before", "between", "during", "under", "within", "without",
    "through", "using", "based", "however", "therefore", "although", "because", "while",
    "where", "could", "would", "should", "might", "other", "both", "each", "many",
    "most", "very", "over", "same", "then", "them", "they", "will", "were", "what",
})


def _safe_skill_temperature(value: Any, default: float = 0.25) -> float:
    if isinstance(value, bool):
        return default
    try:
        fval = float(value)
        if not math.isfinite(fval):
            return default
    except (TypeError, ValueError):
        return default
    return max(0.0, min(2.0, fval))


def _safe_skill_max_predict(value: Any, default: int = 420) -> int:
    if isinstance(value, bool):
        return default
    try:
        fval = float(value)
        if not math.isfinite(fval):
            return default
        ival = int(fval)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(64, min(2048, ival))


def _sanitize_frontmatter_scalar(value: Any, fallback: str = "") -> str:
    cleaned = _LINE_BREAK_CTRL_RE.sub(" ", str(value if value is not None else "")).strip()
    return cleaned or fallback


def _extract_delimited_spans(text: str, open_tok: str, close_tok: str) -> List[str]:
    """Linear-time extractor for non-nested CriticMarkup spans (avoids regex backtracking)."""
    spans: List[str] = []
    if not text:
        return spans
    pos = 0
    n = len(text)
    olen = len(open_tok)
    clen = len(close_tok)
    while pos < n:
        start = text.find(open_tok, pos)
        if start == -1:
            break
        end = text.find(close_tok, start + olen)
        if end == -1:
            break
        spans.append(text[start + olen : end])
        pos = end + clen
    return spans


VALID_SKILL_SCOPES = frozenset({"entire_project", "active_chapter"})
VALID_SKILL_MODULES = frozenset({"overview", "prose", "bible", "plottr", "refs", "data", "assets"})
DEFAULT_CUSTOM_MODULES: Tuple[str, ...] = ("overview", "prose")
CUSTOM_SKILLS_SUBDIR = "ai_skills"

# Precompiled regexes for deterministic Python pre-checks
_WORD_RE = re.compile(r"\b[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*\b")
_ABBREV_PROTECT_RE = re.compile(
    r"\b(Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|Fig|Eq|No|Vol|vs|etc|e\.g|i\.e|et\s+al)\.",
    re.IGNORECASE,
)
_PASSIVE_RE = re.compile(
    r"\b(?:is|are|was|were|be|been|being)\s+(?:[a-z]+ly\s+)?"
    r"(?:[a-z]{3,}ed|written|done|made|taken|given|seen|shown|found|built|sent|"
    r"kept|held|told|known|drawn|broken|driven|chosen|spoken|brought|bought|"
    r"caught|felt|heard|left|lost|met|paid|put|read|run|said|set|sold|spent|"
    r"taught|thought|understood|won)\b",
    re.IGNORECASE,
)
_IMMEDIATE_REPEAT_RE = re.compile(r"\b([A-Za-z]{2,})\s+\1\b", re.IGNORECASE)
_ACRONYM_DEF_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-\s]{3,80}\(([A-Z]{2,7})\)")
_ACRONYM_TOKEN_RE = re.compile(r"\b([A-Z]{3,6})\b")
# Universal technical acronyms exempted from first-use expansion checks to curb pre-check noise.
_COMMON_STANDARD_ACRONYMS = frozenset({
    "DNA", "RNA", "PCR", "PDF", "CSV", "TSV", "SVG", "PNG", "URL", "URI",
    "API", "CPU", "GPU", "RAM", "SSD", "HDD", "HTTP", "HTTPS", "HTML", "XML",
    "JSON", "YAML", "SQL", "UTF", "ASCII", "ISO", "UTC", "GMT", "USA", "EUR",
    "MIT", "BSD", "DOCX", "ODT", "RTF", "EPUB", "DOI", "ISBN", "ISSN", "PMID",
    "ANOVA", "OLS", "PCA", "IQR", "ROC", "AUC", "FDR", "SD", "SE", "CI", "POV",
    "INT", "EXT", "III", "VII", "VIII",
})
_HEDGING_PATTERNS: Tuple[str, ...] = (
    "very", "quite", "somewhat", "arguably", "interestingly", "clearly",
    "obviously", "basically", "actually", "literally", "really", "rather",
    "it is important to note", "it should be noted", "in order to",
    "a lot of", "sort of", "kind of",
)
_UK_US_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("analyse", "analyze"),
    ("analysed", "analyzed"),
    ("optimise", "optimize"),
    ("optimised", "optimized"),
    ("colour", "color"),
    ("behaviour", "behavior"),
    ("centre", "center"),
    ("modelling", "modeling"),
    ("labelling", "labeling"),
    ("rigour", "rigor"),
    ("favour", "favor"),
    ("summarise", "summarize"),
    ("characterise", "characterize"),
)
_FILLER_PHRASES: Tuple[Tuple[str, str], ...] = (
    ("due to the fact that", "because"),
    ("in order to", "to"),
    ("at this point in time", "now"),
    ("it should be noted that", "[delete]"),
    ("it is important to note that", "[delete]"),
    ("for the purpose of", "for / to"),
    ("in the event that", "if"),
    ("with regard to", "about / regarding"),
    ("in terms of", "for / in"),
    ("a large number of", "many"),
    ("as a matter of fact", "in fact"),
    ("on a daily basis", "daily"),
    ("make use of", "use"),
    ("take into consideration", "consider"),
    ("has the ability to", "can"),
)
_NOMINALISATION_HINTS: Tuple[Tuple[str, str], ...] = (
    ("utilization", "use"),
    ("utilisation", "use"),
    ("implementation", "implement"),
    ("facilitation", "facilitate"),
    ("demonstration", "demonstrate"),
    ("investigation", "investigate"),
    ("perform an analysis", "analyse"),
    ("conduct an evaluation", "evaluate"),
)
_FILTER_WORDS_RE = re.compile(
    r"\b(?:he|she|they|i)\s+(?:saw|felt|heard|noticed|realized|realised|watched|wondered|seemed\s+to|began\s+to|started\s+to)\b",
    re.IGNORECASE,
)
_ADVERB_LY_RE = re.compile(r"\b[a-z]{4,}ly\b", re.IGNORECASE)
_ADVERB_WHITELIST = frozenset({
    "only", "early", "family", "likely", "unlikely", "daily", "weekly", "monthly",
    "yearly", "friendly", "lonely", "reply", "supply", "apply", "july", "holy",
    "rally", "belly", "ally", "silly", "chilly", "hilly", "assembly", "anomaly",
})
_DIALOGUE_QUOTE_RE = re.compile(r'["“][^"”\n]{2,}["”]')

# LaTeX & BibLaTeX regexes; negative lookbehind on Markdown @key avoids matching email addresses.
_MD_CITE_RE = re.compile(r"(?<![A-Za-z0-9._])@([A-Za-z0-9_\-:.]+)")
_LATEX_SINGLE_CITE_RE = re.compile(
    r"\\(?:cite|parencite|textcite|autocite|footcite|citet|citep|citealp|citealt|fullcite)\*?"
    r"(?:\[[^\]]*\])*\{([^}]+)\}"
)
_LATEX_MULTI_CITE_RE = re.compile(
    r"\\(?:parencites|textcites|autocites|footcites|cites)\*?"
    r"((?:\([^)]*\))*(?:\s*(?:\[[^\]]*\])*\{[^}]+\})+)"
)
_BRACE_GROUP_RE = re.compile(r"\{([^}]+)\}")
_LATEX_LABEL_RE = re.compile(r"\\label\{([^}]+)\}")
_LATEX_REF_RE = re.compile(r"\\(?:ref|eqref|autoref|cref|Cref|pageref)\{([^}]+)\}")
_LATEX_ENV_RE = re.compile(r"\\(begin|end)\{([A-Za-z0-9*]+)\}")
_LATEX_TABULAR_BLOCK_RE = re.compile(
    r"\\begin\{(tabular\*?|tabularx|xltabular|longtable|tabulary)\}"
    r"(?:\[[^\]]*\])?(?:\{(?:[^{}]|\{[^{}]*\})*\})?\{((?:[^{}]|\{[^{}]*\})*)\}"
    r"([\s\S]*?)\\end\{\1\}"
)
_VERBATIM_ENV_RE = re.compile(
    r"\\begin\{(verbatim\*?|lstlisting|minted)\}(?:\[[^\]]*\])?(?:\{[^}]*\})?[\s\S]*?\\end\{\1\}"
)
_INLINE_VERB_RE = re.compile(r"\\verb\*?([^A-Za-z\s])[^\n]*?\1")
_BIB_ENTRY_KEY_RE = re.compile(
    r"@(?!comment\b|preamble\b|string\b)[A-Za-z]+\s*[{(]\s*([^,\s}]+)\s*,",
    re.IGNORECASE,
)
_FIG_TAB_MENTION_RE = re.compile(r"\b(Figure|Fig\.|Table|Tab\.)\s+(\d+[A-Za-z]?)\b")
_NUMBER_UNIT_RE = re.compile(
    r"\b(\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|samples?|patients?|participants?|cohorts?|chapters?|genes?|variants?|cases?|controls?|models?|callers?)\b",
    re.IGNORECASE,
)
_PROPER_WORD_RE = re.compile(r"\b([A-Z][a-z]{4,})\b")
_COMMON_SENTENCE_STARTERS = frozenset({
    "Chapter", "Section", "Figure", "Table", "However", "Therefore", "Although",
    "Because", "While", "Where", "There", "These", "Those", "Their", "After",
    "Before", "During", "Within", "Without", "Under", "Between", "Through",
    "Since", "First", "Second", "Third", "Finally", "Summary", "Results",
    "Methods", "Discussion", "Introduction", "Conclusion", "Abstract", "Project",
    "Offline", "Online", "Model", "Dataset", "Analysis", "Figure", "Appendix",
})


SKILL_SUITES: Dict[str, Dict[str, Any]] = {
    "A": {
        "code": "A",
        "title": "Suite A — App Mastery, Onboarding & Troubleshooting",
        "category": "App Mastery, Onboarding & Troubleshooting",
        "expected_count": 6,
    },
    "B": {
        "code": "B",
        "title": "Suite B — Manuscript Architecture, Outlining & Coherence",
        "category": "Manuscript Architecture, Outlining & Coherence",
        "expected_count": 6,
    },
    "C": {
        "code": "C",
        "title": "Suite C — Academic Prose, Clarity, Style & Humanisation",
        "category": "Academic Prose, Clarity, Style & Humanisation",
        "expected_count": 8,
    },
    "D": {
        "code": "D",
        "title": "Suite D — Mathematical, Statistical & Empirical Integrity",
        "category": "Mathematical, Statistical & Empirical Integrity",
        "expected_count": 6,
    },
    "E": {
        "code": "E",
        "title": "Suite E — Data Science, Spreadsheets, SQL & Visualisation Copilots",
        "category": "Data Science, Spreadsheets, SQL & Visualisation Copilots",
        "expected_count": 5,
    },
    "F": {
        "code": "F",
        "title": "Suite F — Literature, Citations & Knowledge Management",
        "category": "Literature, Citations & Knowledge Management",
        "expected_count": 5,
    },
    "G": {
        "code": "G",
        "title": "Suite G — LaTeX, OOXML, Print & Typesetting QA",
        "category": "LaTeX, OOXML, Print & Typesetting QA",
        "expected_count": 4,
    },
    "H": {
        "code": "H",
        "title": "Suite H — Peer Review, Viva Defence & Publication Strategy",
        "category": "Peer Review, Viva Defence & Publication Strategy",
        "expected_count": 5,
    },
    "I": {
        "code": "I",
        "title": "Suite I — Privacy, Governance & Collaboration Safety",
        "category": "Privacy, Governance & Collaboration Safety",
        "expected_count": 3,
    },
    "J": {
        "code": "J",
        "title": "Suite J — Fiction, Screenplay & Narrative Craft",
        "category": "Fiction, Screenplay & Narrative Craft",
        "expected_count": 14,
    },
    "K": {
        "code": "K",
        "title": "Suite K — Domain-Specialist Document-Type Coaches",
        "category": "Domain-Specialist Document-Type Coaches",
        "expected_count": 5,
    },
}


@dataclass
class OfflineAISkill:
    """Structured definition of a modular offline AI skill (built-in or custom per-project)."""

    skill_id: str
    name: str
    description: str
    system_prompt: str
    scope: str = "entire_project"
    modules: Tuple[str, ...] = ("overview", "prose")
    temperature: float = 0.25
    max_predict: int = 420
    builtin: bool = True
    source_path: Optional[str] = None
    precheck_fn: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None
    suite: str = "Custom"
    category: str = "Custom Project Skill"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "skill_id": self.skill_id,
            "name": self.name,
            "description": self.description,
            "system_prompt": self.system_prompt,
            "scope": self.scope,
            "modules": list(self.modules),
            "temperature": float(self.temperature),
            "max_predict": int(self.max_predict),
            "builtin": bool(self.builtin),
            "source_path": self.source_path,
            "has_precheck": callable(self.precheck_fn),
            "suite": self.suite,
            "category": self.category,
        }

    def to_markdown(self) -> str:
        """Serializes this skill to YAML-like frontmatter + Markdown instruction body."""
        clean_name = _sanitize_frontmatter_scalar(self.name or self.skill_id, fallback=str(self.skill_id))
        clean_desc = _sanitize_frontmatter_scalar(self.description or "", fallback="")
        clean_scope = self.scope if self.scope in VALID_SKILL_SCOPES else "entire_project"
        clean_mods = ", ".join(m for m in self.modules if m in VALID_SKILL_MODULES) or "overview, prose"
        clean_suite = _sanitize_frontmatter_scalar(self.suite or "Custom", fallback="Custom")
        clean_cat = _sanitize_frontmatter_scalar(self.category or "Custom Project Skill", fallback="Custom Project Skill")
        temp = _safe_skill_temperature(self.temperature, default=0.25)
        max_pred = _safe_skill_max_predict(self.max_predict, default=420)
        lines = [
            "---",
            f"name: {clean_name}",
            f"description: {clean_desc}",
            f"suite: {clean_suite}",
            f"category: {clean_cat}",
            f"scope: {clean_scope}",
            f"temperature: {temp}",
            f"max_predict: {max_pred}",
            f"modules: {clean_mods}",
            "---",
            "",
            str(self.system_prompt or "").strip(),
            "",
        ]
        return "\n".join(lines)


# ==============================================================================
# Shared Lightweight Text Helpers for Deterministic Python Pre-Checks
# ==============================================================================

def _split_sentences(text: str) -> List[str]:
    if not text or not text.strip():
        return []
    protected = _ABBREV_PROTECT_RE.sub(r"\1<DOT>", text)
    protected = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", protected)
    raw = [
        s.replace("<DOT>", ".").strip()
        for s in re.split(r"(?<=[.!?])\s+|\n{2,}", protected)
        if s.strip()
    ]
    return [s for s in raw if re.search(r"[A-Za-z0-9]", s)]


def _word_count(text: str) -> int:
    return len(_WORD_RE.findall(text or ""))


def _select_target_prose(bundle: Dict[str, Any], prefer_active: bool = True) -> Tuple[str, str, List[Dict[str, Any]]]:
    """Returns (target_label, combined_text, selected_chapter_records) from an extracted project bundle."""
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    active_doc_id = bundle.get("active_doc_id")

    if prefer_active and active_doc_id:
        for ch in chapters:
            if ch.get("id") == active_doc_id:
                return str(ch.get("title", "Active Chapter")), str(ch.get("text", "")), [ch]

    all_text = "\n\n".join(str(ch.get("text", "")) for ch in chapters if ch.get("text"))
    label = f"All Chapters ({len(chapters)})" if chapters else "Manuscript"
    return label, all_text, chapters


def _extract_all_citations(text: str) -> List[str]:
    """Extracts unique citation keys from BibLaTeX multi-cite, single-cite, and Markdown [@key] syntax."""
    keys: List[str] = []
    seen = set()

    def _add(raw_key: str) -> None:
        cleaned = raw_key.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            keys.append(cleaned)

    # Scan BibLaTeX multi-cite groups (\parencites{a}{b}) before single-cite and Markdown @key forms.
    for m in _LATEX_MULTI_CITE_RE.finditer(text or ""):
        for g in _BRACE_GROUP_RE.findall(m.group(1)):
            for k in g.split(","):
                _add(k)

    for m in _LATEX_SINGLE_CITE_RE.finditer(text or ""):
        for k in m.group(1).split(","):
            _add(k)

    for m in _MD_CITE_RE.finditer(text or ""):
        _add(m.group(1))

    return keys


def _edit_distance_is_one(a: str, b: str) -> bool:
    """Fast O(n) check for Levenshtein distance == 1 between two lowercase tokens."""
    if a == b:
        return False
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    # Equal length -> single substitution; length diff 1 -> single insertion/deletion via two-pointer scan.
    if la == lb:
        diffs = sum(1 for x, y in zip(a, b) if x != y)
        return diffs == 1
    short, long_ = (a, b) if la < lb else (b, a)
    i = j = diffs = 0
    while i < len(short) and j < len(long_):
        if short[i] == long_[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            j += 1
    return True


def _strip_latex_comments(text: str) -> str:
    """Removes unescaped `%` LaTeX comments line-by-line (correctly handling `\\\\%`)."""
    out_lines: List[str] = []
    for line in (text or "").splitlines():
        cut: Optional[int] = None
        for idx, ch in enumerate(line):
            if ch == "%":
                bs = 0
                j = idx - 1
                while j >= 0 and line[j] == "\\":
                    bs += 1
                    j -= 1
                # Even number of preceding backslashes (0, 2, 4...) means '%' begins a comment;
                # odd number (1, 3...) means '\%' is a literal escaped percent sign.
                if bs % 2 == 0:
                    cut = idx
                    break
        out_lines.append(line if cut is None else line[:cut])
    return "\n".join(out_lines)


def _strip_verbatim_blocks(text: str) -> str:
    """Linear-time stripper replacing closed verbatim/lstlisting/minted environments and inline \\verb snippets."""
    if not text:
        return ""
    begin_re = re.compile(r"\\begin\{(verbatim\*?|lstlisting|minted)\}")
    out_parts: List[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = begin_re.search(text, pos)
        if m is None:
            out_parts.append(text[pos:])
            break
        env_name = m.group(1)
        end_tok = f"\\end{{{env_name}}}"
        end_idx = text.find(end_tok, m.end())
        if end_idx == -1:
            # Unclosed verbatim block: stop scanning in O(n) without quadratic backtracking
            out_parts.append(text[pos : m.end()])
            pos = m.end()
            continue
        out_parts.append(text[pos : m.start()])
        out_parts.append(" ")
        pos = end_idx + len(end_tok)
    cleaned = "".join(out_parts)
    cleaned = _INLINE_VERB_RE.sub(" ", cleaned)
    return cleaned


def _consume_balanced_braces(text: str, pos: int) -> Tuple[Optional[str], int]:
    """Consumes a balanced `{...}` group starting at `pos` (skipping leading spaces)."""
    n = len(text)
    while pos < n and text[pos].isspace():
        pos += 1
    if pos >= n or text[pos] != "{":
        return None, pos
    depth = 0
    start = pos + 1
    idx = pos
    while idx < n:
        ch = text[idx]
        if ch == "\\" and idx + 1 < n:
            idx += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:idx], idx + 1
        idx += 1
    return None, pos


def _extract_tabular_blocks(clean_tex: str) -> List[Tuple[str, str, str]]:
    """
    Extracts `(env_name, col_spec, body)` across `tabular`, `tabular*`, `tabularx`,
    `xltabular`, `longtable`, and `tabulary` with full balanced-brace column specs
    (supporting `p{3cm}`, `m{2cm}`, `>{\\raggedright\\arraybackslash}X`, `@{}`).
    """
    blocks: List[Tuple[str, str, str]] = []
    begin_re = re.compile(r"\\begin\{(tabular\*?|tabularx|xltabular|longtable|tabulary)\}")
    width_envs = frozenset({"tabular*", "tabularx", "xltabular", "tabulary"})
    n = len(clean_tex)
    for m in begin_re.finditer(clean_tex):
        env_name = m.group(1)
        pos = m.end()
        # Skip optional placement argument [t]/[b]/[c]
        while pos < n and clean_tex[pos].isspace():
            pos += 1
        if pos < n and clean_tex[pos] == "[":
            close_br = clean_tex.find("]", pos + 1)
            if close_br != -1:
                pos = close_br + 1
        # Width-taking environments have {width} before {colspec}
        if env_name in width_envs:
            _width_arg, pos = _consume_balanced_braces(clean_tex, pos)
            # Optional placement after width in some macros (e.g. xltabular{\textwidth}[c]{...})
            while pos < n and clean_tex[pos].isspace():
                pos += 1
            if pos < n and clean_tex[pos] == "[":
                close_br = clean_tex.find("]", pos + 1)
                if close_br != -1:
                    pos = close_br + 1
        col_spec, pos_after_spec = _consume_balanced_braces(clean_tex, pos)
        if col_spec is None:
            continue
        end_token = f"\\end{{{env_name}}}"
        end_idx = clean_tex.find(end_token, pos_after_spec)
        if end_idx == -1:
            continue
        body = clean_tex[pos_after_spec:end_idx]
        blocks.append((env_name, col_spec, body))
    return blocks


def _has_top_level_vertical_rule(col_spec: str) -> bool:
    """Returns True if `|` appears at brace depth 0 in a LaTeX tabular column spec."""
    depth = 0
    idx = 0
    n = len(col_spec)
    while idx < n:
        ch = col_spec[idx]
        if ch == "\\" and idx + 1 < n:
            idx += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif ch == "|" and depth == 0:
            return True
        idx += 1
    return False


def _extract_bib_keys_from_project(bundle: Dict[str, Any]) -> Tuple[set, int]:
    """Scans project `.bib` files safely (no symlinks, confined inside project_root) for BibTeX/BibLaTeX keys."""
    project_root = bundle.get("project_root")
    if not project_root:
        proj = bundle.get("project")
        project_root = getattr(proj, "root_dir", None) if proj is not None else None
    if not project_root or not os.path.isdir(str(project_root)):
        return set(), 0

    root_abs = os.path.abspath(str(project_root))
    keys: set = set()
    bib_files = 0
    skip_dirs = {".git", "__pycache__", "node_modules", ".venv", "venv"}
    for cur_root, dirs, files in os.walk(root_abs, followlinks=False):
        dirs[:] = [
            d for d in dirs
            if d not in skip_dirs and not d.startswith(".") and not os.path.islink(os.path.join(cur_root, d))
        ]
        for fname in sorted(files):
            if not fname.lower().endswith(".bib"):
                continue
            full_p = os.path.join(cur_root, fname)
            if os.path.islink(full_p) or not os.path.isfile(full_p):
                continue
            try:
                safe_p = PathSecurity.safe_join(root_abs, os.path.relpath(full_p, root_abs))
                with open(safe_p, "r", encoding="utf-8", errors="replace") as fh:
                    raw = fh.read()
                bib_files += 1
                for bm in _BIB_ENTRY_KEY_RE.finditer(raw):
                    k = bm.group(1).strip()
                    if k:
                        keys.add(k)
            except (SecurityError, OSError):
                continue
    return keys, bib_files


def _format_precheck_markdown(title: str, findings: List[Dict[str, Any]], stats_lines: List[str]) -> str:
    lines = [f"### Deterministic Pre-Check: {title}"]
    if stats_lines:
        lines.extend(f"- {s}" for s in stats_lines)
    if findings:
        lines.append("")
        lines.append("#### Flagged Items")
        for f in findings[:14]:
            sev = str(f.get("severity", "info")).upper()
            cat = str(f.get("category", "check"))
            msg = str(f.get("message", ""))
            lines.append(f"- **[{sev}] {cat}:** {msg}")
        if len(findings) > 14:
            lines.append(f"- *... (+{len(findings) - 14} more finding(s))*")
    else:
        lines.append("- **PASS:** No structural or rule violations detected in the deterministic pre-check.")
    return "\n".join(lines)


# ==============================================================================
# 7 Deterministic Python Pre-Check Functions (Zero-Hallucination Grounding)
# ==============================================================================

def _precheck_academic_rigor_style(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    sentences = _split_sentences(text)
    words = _WORD_RE.findall(text)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]

    findings: List[Dict[str, Any]] = []

    # 1. Passive voice + consecutive passive chains
    passive_hits = [m.group(0) for m in _PASSIVE_RE.finditer(text)]
    passive_chains = 0
    streak = 0
    for sent in sentences:
        if _PASSIVE_RE.search(sent):
            streak += 1
            if streak == 2:
                passive_chains += 1
        else:
            streak = 0
    if passive_chains > 0:
        findings.append({
            "severity": "warn",
            "category": "passive_chain",
            "message": f"Found {passive_chains} consecutive passive-voice sentence chain(s) ({len(passive_hits)} passive hits total).",
        })
    elif passive_hits:
        findings.append({
            "severity": "info",
            "category": "passive_voice",
            "message": f"Detected {len(passive_hits)} passive construction(s), e.g. {', '.join(f'`{p}`' for p in passive_hits[:4])}.",
        })

    # 2. Dense sentences (>30 words) & dense paragraphs (>150 words)
    dense_sentences = [s for s in sentences if _word_count(s) > 30]
    dense_paragraphs = [p for p in paragraphs if _word_count(p) > 150]
    if dense_sentences:
        sample = dense_sentences[0][:100].rstrip() + ("..." if len(dense_sentences[0]) > 100 else "")
        findings.append({
            "severity": "warn",
            "category": "dense_sentence",
            "message": f"{len(dense_sentences)} sentence(s) exceed 30 words (e.g. {_word_count(dense_sentences[0])}w: \"{sample}\").",
        })
    if dense_paragraphs:
        findings.append({
            "severity": "warn",
            "category": "dense_paragraph",
            "message": f"{len(dense_paragraphs)} paragraph(s) exceed 150 words; split for plain-English scannability.",
        })

    # 3. Acronym first-use check across full manuscript
    binder = bundle.get("binder") or {}
    full_text = "\n\n".join(str(ch.get("text", "")) for ch in (binder.get("chapters") or [])) or text
    defined_positions: Dict[str, int] = {}
    for m in _ACRONYM_DEF_RE.finditer(full_text):
        acr = m.group(1)
        if acr not in defined_positions:
            defined_positions[acr] = m.start()

    undefined_acronyms: List[str] = []
    seen_acr = set()
    for m in _ACRONYM_TOKEN_RE.finditer(text):
        acr = m.group(1)
        if acr in _COMMON_STANDARD_ACRONYMS or acr in seen_acr:
            continue
        seen_acr.add(acr)
        if acr not in defined_positions:
            undefined_acronyms.append(acr)
    if undefined_acronyms:
        findings.append({
            "severity": "warn",
            "category": "acronym_first_use",
            "message": "Acronym(s) used without `Full Term (ACR)` definition: "
            + ", ".join(f"`{a}`" for a in undefined_acronyms[:8]),
        })

    # 4. Hedging & vague qualifiers
    low_text = text.lower()
    hedge_hits: Dict[str, int] = {}
    for pat in _HEDGING_PATTERNS:
        cnt = len(re.findall(r"\b" + re.escape(pat) + r"\b", low_text))
        if cnt > 0:
            hedge_hits[pat] = cnt
    if hedge_hits:
        top_hedges = ", ".join(f"`{k}` ({v}x)" for k, v in list(hedge_hits.items())[:6])
        findings.append({
            "severity": "info",
            "category": "hedging",
            "message": f"Hedging/vague qualifiers detected: {top_hedges}.",
        })

    # 5. British vs American spelling consistency
    us_hits: List[str] = []
    uk_hits: List[str] = []
    for uk, us in _UK_US_PAIRS:
        if re.search(rf"\b{uk}\b", low_text):
            uk_hits.append(uk)
        if re.search(rf"\b{us}\b", low_text):
            us_hits.append(us)
    if us_hits:
        mode_note = "mixed UK/US" if uk_hits else "US spellings (if targeting en-GB)"
        findings.append({
            "severity": "warn" if uk_hits else "info",
            "category": "spelling_consistency",
            "message": f"Detected {mode_note}: US={', '.join(f'`{w}`' for w in us_hits[:5])}"
            + (f" vs UK={', '.join(f'`{w}`' for w in uk_hits[:5])}" if uk_hits else ""),
        })

    avg_sent = round(len(words) / max(1, len(sentences)), 1) if sentences else 0.0
    metrics = {
        "target": target_label,
        "word_count": len(words),
        "sentence_count": len(sentences),
        "avg_sentence_words": avg_sent,
        "passive_count": len(passive_hits),
        "passive_chain_count": passive_chains,
        "dense_sentence_count": len(dense_sentences),
        "dense_paragraph_count": len(dense_paragraphs),
        "undefined_acronyms": undefined_acronyms,
        "hedging_hits": hedge_hits,
        "us_spellings": us_hits,
        "uk_spellings": uk_hits,
    }
    stats = [
        f"Scope: **{target_label}** ({len(words):,} words, {len(sentences)} sentences, avg {avg_sent} w/sent)",
        f"Passive hits: **{len(passive_hits)}** (chains: {passive_chains}) | Dense >30w sentences: **{len(dense_sentences)}** | Undefined acronyms: **{len(undefined_acronyms)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Academic Rigor & British/Plain-English Style", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_latex_biblatex_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    # Strip verbatim blocks BEFORE `%` comments so literal `%` inside verbatim does not corrupt parsing
    clean_tex = _strip_latex_comments(_strip_verbatim_blocks(text))
    references = bundle.get("references") or []
    shelf_assets = bundle.get("shelf_assets") or []

    findings: List[Dict[str, Any]] = []

    # 1. Citations vs Reference Library + project `.bib` files (always union both sources)
    cited_keys = _extract_all_citations(clean_tex)
    known_keys = {str(r.get("citekey", "")).strip() for r in references if r.get("citekey")}
    bib_keys, bib_files_scanned = _extract_bib_keys_from_project(bundle)
    known_keys |= bib_keys
    undefined_cites = sorted(set(cited_keys) - known_keys)
    uncited_refs = sorted(known_keys - set(cited_keys))
    if undefined_cites:
        findings.append({
            "severity": "error",
            "category": "undefined_citation",
            "message": f"{len(undefined_cites)} citation key(s) missing from Reference Library: "
            + ", ".join(f"`{k}`" for k in undefined_cites[:8]),
        })
    if uncited_refs:
        findings.append({
            "severity": "info",
            "category": "uncited_reference",
            "message": f"{len(uncited_refs)} Reference Library entry/entries not cited: "
            + ", ".join(f"`{k}`" for k in uncited_refs[:8]),
        })

    # 2. \label vs \ref / \eqref / \autoref / \cref
    labels = [m.group(1).strip() for m in _LATEX_LABEL_RE.finditer(clean_tex)]
    label_counts = Counter(labels)
    duplicate_labels = sorted(lbl for lbl, cnt in label_counts.items() if cnt > 1)
    known_labels = set(labels) | {str(a.get("label", "")).strip() for a in shelf_assets if a.get("label")}
    refs_used = sorted({m.group(1).strip() for m in _LATEX_REF_RE.finditer(clean_tex)})
    unresolved_refs = sorted(r for r in refs_used if r not in known_labels)

    if duplicate_labels:
        findings.append({
            "severity": "error",
            "category": "duplicate_label",
            "message": "Duplicate `\\label{}` definitions: " + ", ".join(f"`{d}`" for d in duplicate_labels[:6]),
        })
    if unresolved_refs:
        findings.append({
            "severity": "error",
            "category": "unresolved_ref",
            "message": "Unresolved `\\ref{}` target(s): " + ", ".join(f"`{r}`" for r in unresolved_refs[:8]),
        })

    # 3. Booktabs compliance inside tabular / tabularx / xltabular / longtable environments
    tabular_blocks = _extract_tabular_blocks(clean_tex)
    tabular_count = len(tabular_blocks)
    non_booktabs_tables = 0
    vertical_rule_tables = 0
    for _env_name, col_spec, body in tabular_blocks:
        if _has_top_level_vertical_rule(col_spec):
            vertical_rule_tables += 1
        if r"\hline" in body or not (r"\toprule" in body and r"\bottomrule" in body):
            non_booktabs_tables += 1

    if non_booktabs_tables > 0:
        findings.append({
            "severity": "warn",
            "category": "booktabs_style",
            "message": f"{non_booktabs_tables}/{tabular_count} table(s) use `\\hline` or omit `\\toprule`/`\\bottomrule`.",
        })
    if vertical_rule_tables > 0:
        findings.append({
            "severity": "warn",
            "category": "vertical_rules",
            "message": f"{vertical_rule_tables}/{tabular_count} table(s) contain vertical rules `|` in column specs.",
        })

    # 4. Environment & equation balance (verbatim/lstlisting/minted already stripped above)
    env_stack: List[str] = []
    env_errors: List[str] = []
    for m in _LATEX_ENV_RE.finditer(clean_tex):
        kind, env_name = m.group(1), m.group(2)
        if kind == "begin":
            env_stack.append(env_name)
        else:
            if not env_stack:
                env_errors.append(f"Unexpected `\\end{{{env_name}}}` with no matching `\\begin`")
            elif env_stack[-1] == env_name:
                env_stack.pop()
            else:
                env_errors.append(f"Mismatched `\\end{{{env_name}}}` (expected `\\end{{{env_stack[-1]}}}`)")
                # Unwind to the matching ancestor if present so one typo does not cascade false unclosed errors.
                if env_name in env_stack:
                    while env_stack and env_stack[-1] != env_name:
                        env_stack.pop()
                    if env_stack:
                        env_stack.pop()
    for unclosed in env_stack:
        env_errors.append(f"Unclosed `\\begin{{{unclosed}}}`")

    open_disp = len(re.findall(r"(?<!\\)\\\[", clean_tex))
    close_disp = len(re.findall(r"(?<!\\)\\\]", clean_tex))
    if open_disp != close_disp:
        env_errors.append(f"Unbalanced display math delimiters: `\\[` ({open_disp}) vs `\\]` ({close_disp})")

    double_dollar_count = len(re.findall(r"(?<!\\)\$\$", clean_tex))
    if double_dollar_count % 2 != 0:
        env_errors.append(f"Unbalanced `$$` display math delimiters ({double_dollar_count} found)")

    for err in env_errors[:6]:
        findings.append({
            "severity": "error",
            "category": "equation_env_balance",
            "message": err,
        })

    metrics = {
        "target": target_label,
        "cited_keys": cited_keys,
        "undefined_citations": undefined_cites,
        "uncited_references": uncited_refs,
        "bib_files_scanned": bib_files_scanned,
        "label_count": len(labels),
        "duplicate_labels": duplicate_labels,
        "unresolved_refs": unresolved_refs,
        "tabular_count": tabular_count,
        "non_booktabs_tables": non_booktabs_tables,
        "vertical_rule_tables": vertical_rule_tables,
        "env_errors": env_errors,
    }
    stats = [
        f"Citations: **{len(cited_keys)}** cited ({len(undefined_cites)} undefined, {len(uncited_refs)} uncited in library)",
        f"Labels/Refs: **{len(labels)}** labels, **{len(refs_used)}** refs ({len(unresolved_refs)} unresolved) | Tables: **{tabular_count}** ({non_booktabs_tables} non-booktabs) | Env/math errors: **{len(env_errors)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("LaTeX & BibLaTeX Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_cross_chapter_continuity(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    bible = list(binder.get("characters_world") or [])
    plottr = bundle.get("plottr") or {"plotlines": [], "columns": [], "cards": []}

    all_text = "\n\n".join(str(ch.get("text", "")) for ch in chapters if ch.get("text"))
    low_corpus = all_text.lower()
    findings: List[Dict[str, Any]] = []

    # 1. Bible entities absent from prose
    unmentioned_bible = [
        str(e.get("title", ""))
        for e in bible
        if e.get("title") and str(e.get("title", "")).lower() not in low_corpus
    ]
    if unmentioned_bible:
        findings.append({
            "severity": "warn",
            "category": "bible_unmentioned",
            "message": f"{len(unmentioned_bible)} Bible dossier(s) never appear in chapters: "
            + ", ".join(f"`{e}`" for e in unmentioned_bible[:8]),
        })

    # 2. Plottr characters/places missing from Bible
    bible_names_low = {str(e.get("title", "")).lower() for e in bible if e.get("title")}
    plottr_missing_bible: List[str] = []
    incomplete_cards = 0
    for card in plottr.get("cards") or []:
        if not card.get("completed"):
            incomplete_cards += 1
        for ent in list(card.get("characters") or []) + list(card.get("places") or []):
            clean_ent = str(ent or "").strip()
            if clean_ent and clean_ent.lower() not in bible_names_low and clean_ent not in plottr_missing_bible:
                plottr_missing_bible.append(clean_ent)
    if plottr_missing_bible:
        findings.append({
            "severity": "warn",
            "category": "plottr_bible_drift",
            "message": "Plottr character/place(s) missing from Character & World Bible: "
            + ", ".join(f"`{e}`" for e in plottr_missing_bible[:8]),
        })

    # 3. Near-duplicate proper names across chapters (typo/name drift detection)
    proper_counts = Counter(
        m.group(1)
        for m in _PROPER_WORD_RE.finditer(all_text)
        if m.group(1) not in _COMMON_SENTENCE_STARTERS
    )
    unique_proper = sorted(proper_counts.keys())
    near_dups: List[Tuple[str, str]] = []
    for idx, tok_a in enumerate(unique_proper):
        for tok_b in unique_proper[idx + 1 :]:
            # Same-initial guard prunes O(k^2) comparisons and avoids unrelated one-letter swaps.
            if tok_a[0] != tok_b[0]:
                continue
            if _edit_distance_is_one(tok_a.lower(), tok_b.lower()):
                near_dups.append((tok_a, tok_b))
                if len(near_dups) >= 6:
                    break
        if len(near_dups) >= 6:
            break
    if near_dups:
        findings.append({
            "severity": "warn",
            "category": "name_spelling_drift",
            "message": "Possible proper-name spelling variants across chapters: "
            + ", ".join(f"`{a}` vs `{b}`" for a, b in near_dups),
        })

    # 4. Hyphenation consistency (e.g. `multi-caller` vs `multicaller`)
    hyphen_tokens = set(re.findall(r"\b([a-z]{3,}-[a-z]{3,})\b", low_corpus))
    hyphen_inconsistencies: List[Tuple[str, str]] = []
    for htok in sorted(hyphen_tokens):
        closed = htok.replace("-", "")
        if re.search(rf"\b{re.escape(closed)}\b", low_corpus):
            hyphen_inconsistencies.append((htok, closed))
    if hyphen_inconsistencies:
        findings.append({
            "severity": "info",
            "category": "terminology_hyphenation",
            "message": "Mixed hyphenation detected: "
            + ", ".join(f"`{a}` vs `{b}`" for a, b in hyphen_inconsistencies[:6]),
        })

    # 5. Cross-chapter numeric consistency for shared unit nouns (e.g. "505 samples" vs "490 samples")
    unit_to_values: Dict[str, Dict[str, List[str]]] = {}
    for ch in chapters:
        ch_title = str(ch.get("title", "Chapter"))
        for m in _NUMBER_UNIT_RE.finditer(str(ch.get("text", ""))):
            num_str = m.group(1).replace(",", "")
            unit = m.group(2).lower().rstrip("s")
            if unit == "%":
                continue
            unit_to_values.setdefault(unit, {}).setdefault(num_str, [])
            if ch_title not in unit_to_values[unit][num_str]:
                unit_to_values[unit][num_str].append(ch_title)

    number_drifts: List[str] = []
    for unit, val_map in unit_to_values.items():
        if len(val_map) >= 2:
            # Flag only when values appear across >=2 distinct chapters
            distinct_chapters = {c for chs in val_map.values() for c in chs}
            if len(distinct_chapters) >= 2:
                summary_bits = ", ".join(f"`{v}` ({'/'.join(chs[:2])})" for v, chs in list(val_map.items())[:4])
                number_drifts.append(f"{unit}: {summary_bits}")
    if number_drifts:
        findings.append({
            "severity": "warn",
            "category": "numeric_drift",
            "message": "Different counts paired with the same unit across chapters — verify intentional: "
            + "; ".join(number_drifts[:4]),
        })

    metrics = {
        "chapters_checked": len(chapters),
        "bible_entities": len(bible),
        "unmentioned_bible": unmentioned_bible,
        "plottr_missing_bible": plottr_missing_bible,
        "plottr_incomplete_cards": incomplete_cards,
        "name_variants": [list(p) for p in near_dups],
        "hyphen_inconsistencies": [list(p) for p in hyphen_inconsistencies],
        "number_drifts": number_drifts,
    }
    stats = [
        f"Checked **{len(chapters)}** chapter(s), **{len(bible)}** Bible dossier(s), **{len(plottr.get('cards') or [])}** Plottr card(s)",
        f"Unmentioned Bible: **{len(unmentioned_bible)}** | Name variants: **{len(near_dups)}** | Numeric unit diffs: **{len(number_drifts)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Cross-Chapter Continuity & Consistency", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_data_figures_citations(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, all_text, chapters = _select_target_prose(bundle, prefer_active=False)
    low_corpus = all_text.lower()
    references = bundle.get("references") or []
    data_studio = bundle.get("data_studio")
    shelf_assets = bundle.get("shelf_assets") or []

    findings: List[Dict[str, Any]] = []

    # 1. Citations alignment
    cited_keys = _extract_all_citations(all_text)
    known_keys = {str(r.get("citekey", "")).strip() for r in references if r.get("citekey")}
    undefined_cites = sorted(set(cited_keys) - known_keys)
    uncited_refs = sorted(known_keys - set(cited_keys))
    if undefined_cites:
        findings.append({
            "severity": "error",
            "category": "missing_citation",
            "message": "Undefined citation key(s) in prose: " + ", ".join(f"`{k}`" for k in undefined_cites[:8]),
        })
    if uncited_refs:
        findings.append({
            "severity": "info",
            "category": "uncited_library_ref",
            "message": f"{len(uncited_refs)} Reference Library entry/entries uncited: "
            + ", ".join(f"`{k}`" for k in uncited_refs[:6]),
        })

    # 2. Asset Shelf alignment
    refs_used = {m.group(1).strip() for m in _LATEX_REF_RE.finditer(all_text)}
    known_asset_labels = {str(a.get("label", "")).strip() for a in shelf_assets if a.get("label")}
    unreferenced_assets = [
        str(a.get("title", "Asset"))
        for a in shelf_assets
        if a.get("label")
        and str(a.get("label")) not in refs_used
        and str(a.get("label")) not in all_text
        and str(a.get("title", "")).lower() not in low_corpus
    ]
    dangling_fig_refs = sorted(
        r for r in refs_used
        if (r.startswith("fig:") or r.startswith("tab:")) and r not in known_asset_labels
        and f"\\label{{{r}}}" not in all_text
    )
    prose_fig_mentions = [f"{m.group(1)} {m.group(2)}" for m in _FIG_TAB_MENTION_RE.finditer(all_text)]

    if unreferenced_assets:
        findings.append({
            "severity": "warn",
            "category": "unreferenced_asset",
            "message": "Asset Shelf item(s) never referenced in prose: "
            + ", ".join(f"`{a}`" for a in unreferenced_assets[:6]),
        })
    if dangling_fig_refs:
        findings.append({
            "severity": "error",
            "category": "dangling_asset_ref",
            "message": "Figure/Table `\\ref{}` without matching Asset Shelf or `\\label{}`: "
            + ", ".join(f"`{r}`" for r in dangling_fig_refs[:6]),
        })

    # 3. Data Studio alignment
    ds_name = ""
    ds_rows = 0
    ds_cols: List[str] = []
    prose_ds_n_mismatches: List[str] = []
    if data_studio and data_studio.get("has_dataset"):
        ds_name = str(data_studio.get("name", "Dataset"))
        ds_rows = int(data_studio.get("row_count", 0) or 0)
        ds_cols = list(data_studio.get("columns") or [])
        mentioned_cols = [c for c in ds_cols if c and c.lower() in low_corpus]
        if ds_cols and not mentioned_cols and all_text.strip():
            findings.append({
                "severity": "info",
                "category": "data_studio_coverage",
                "message": f"Active dataset `{ds_name}` ({ds_rows} rows, cols: {', '.join(ds_cols[:5])}) columns are not explicitly named in prose.",
            })
        # Flag explicit "n = X" in prose that differs from active dataset row_count
        for m in re.finditer(r"\bn\s*=\s*(\d+)\b", all_text, re.IGNORECASE):
            prose_n = int(m.group(1))
            if ds_rows > 0 and prose_n != ds_rows:
                prose_ds_n_mismatches.append(f"prose `n={prose_n}` vs dataset `{ds_name}` ({ds_rows} rows)")
        if prose_ds_n_mismatches:
            findings.append({
                "severity": "warn",
                "category": "sample_size_check",
                "message": "Verify sample size parity: " + "; ".join(prose_ds_n_mismatches[:4]),
            })
    elif all_text.strip() and prose_fig_mentions:
        findings.append({
            "severity": "info",
            "category": "no_active_dataset",
            "message": f"Prose mentions {len(prose_fig_mentions)} Figure/Table callout(s) with no active Data Studio dataset loaded.",
        })

    metrics = {
        "chapters": len(chapters),
        "cited_count": len(cited_keys),
        "undefined_citations": undefined_cites,
        "uncited_references": uncited_refs,
        "shelf_assets": len(shelf_assets),
        "unreferenced_assets": unreferenced_assets,
        "dangling_asset_refs": dangling_fig_refs,
        "dataset_name": ds_name,
        "dataset_rows": ds_rows,
        "sample_size_mismatches": prose_ds_n_mismatches,
    }
    stats = [
        f"Citations: **{len(cited_keys)}** cited ({len(undefined_cites)} undefined) | Shelf assets: **{len(shelf_assets)}** ({len(unreferenced_assets)} unreferenced)",
        f"Data Studio: **{ds_name or 'None'}**" + (f" ({ds_rows} rows x {len(ds_cols)} cols)" if ds_name else ""),
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Data, Figures & Citations Alignment", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_conciseness_bloat_trimmer(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    sentences = _split_sentences(text)
    words = _WORD_RE.findall(text)
    low_text = text.lower()
    findings: List[Dict[str, Any]] = []

    # 1. Long sentences (>35 words)
    long_sents: List[Dict[str, Any]] = []
    for sent in sentences:
        wc = _word_count(sent)
        if wc > 35:
            snippet = sent[:105].rstrip() + ("..." if len(sent) > 105 else "")
            long_sents.append({"words": wc, "snippet": snippet})
            if len(long_sents) <= 5:
                findings.append({
                    "severity": "warn",
                    "category": "long_sentence",
                    "message": f"({wc} words > 35w cap): \"{snippet}\"",
                })

    # 2. Filler phrases
    filler_hits: List[Tuple[str, str, int]] = []
    est_word_savings = 0
    for phrase, replacement in _FILLER_PHRASES:
        cnt = len(re.findall(r"\b" + re.escape(phrase) + r"\b", low_text))
        if cnt > 0:
            filler_hits.append((phrase, replacement, cnt))
            est_word_savings += cnt * max(1, len(phrase.split()) - (0 if replacement == "[delete]" else 1))
    if filler_hits:
        findings.append({
            "severity": "warn",
            "category": "filler_phrase",
            "message": "Wordy filler phrase(s): "
            + ", ".join(f"`{p}` -> {r} ({c}x)" for p, r, c in filler_hits[:6]),
        })

    # 3. Nominalisation bloat
    nom_hits: List[Tuple[str, str, int]] = []
    for nom, verb in _NOMINALISATION_HINTS:
        cnt = len(re.findall(r"\b" + re.escape(nom) + r"\b", low_text))
        if cnt > 0:
            nom_hits.append((nom, verb, cnt))
            est_word_savings += cnt
    if nom_hits:
        findings.append({
            "severity": "info",
            "category": "nominalisation",
            "message": "Nominalisation bloat: " + ", ".join(f"`{n}` -> `{v}` ({c}x)" for n, v, c in nom_hits[:6]),
        })

    # 4. Immediate repeats & overused content words
    repeats = [m.group(0) for m in _IMMEDIATE_REPEAT_RE.finditer(text)]
    if repeats:
        findings.append({
            "severity": "error",
            "category": "word_repeat",
            "message": "Immediate duplicated word(s): " + ", ".join(f"`{r}`" for r in repeats[:5]),
        })
        est_word_savings += len(repeats)

    content_words = [w.lower() for w in words if len(w) >= 6 and w.isalpha()]
    overused = [(w, c) for w, c in Counter(content_words).most_common(5) if c >= 4]
    if overused:
        findings.append({
            "severity": "info",
            "category": "lexical_repetition",
            "message": "Repeated content words: " + ", ".join(f"`{w}` ({c}x)" for w, c in overused),
        })

    est_word_savings += sum(max(0, item["words"] - 25) // 2 for item in long_sents)
    metrics = {
        "target": target_label,
        "word_count": len(words),
        "long_sentence_gt35_count": len(long_sents),
        "filler_count": sum(c for _, _, c in filler_hits),
        "nominalisation_count": sum(c for _, _, c in nom_hits),
        "immediate_repeat_count": len(repeats),
        "estimated_trimmable_words": est_word_savings,
    }
    stats = [
        f"Scope: **{target_label}** ({len(words):,} words, {len(sentences)} sentences)",
        f"Sentences >35w: **{len(long_sents)}** | Filler hits: **{metrics['filler_count']}** | Est. trimmable words: **~{est_word_savings}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Conciseness & Bloat Trimmer", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_creative_scene_craft(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, selected_chapters = _select_target_prose(bundle, prefer_active=True)
    sentences = _split_sentences(text)
    words = _WORD_RE.findall(text)
    findings: List[Dict[str, Any]] = []

    # 1. yWriter Goal-Conflict-Outcome & POV metadata check
    missing_gco: List[str] = []
    missing_pov: List[str] = []
    for ch in selected_chapters:
        title = str(ch.get("title", "Scene"))
        missing_fields = [f for f in ("goal", "conflict", "outcome") if not str(ch.get(f, "") or "").strip()]
        if missing_fields:
            missing_gco.append(f"{title} (missing: {', '.join(missing_fields)})")
        if not str(ch.get("pov_character", "") or "").strip():
            missing_pov.append(title)
    if missing_gco:
        findings.append({
            "severity": "warn",
            "category": "ywriter_gco",
            "message": "Scene(s) missing yWriter Goal/Conflict/Outcome metadata: " + "; ".join(missing_gco[:4]),
        })
    if missing_pov:
        findings.append({
            "severity": "info",
            "category": "pov_metadata",
            "message": "Scene(s) without an assigned POV character: " + ", ".join(f"`{t}`" for t in missing_pov[:5]),
        })

    # 2. Dialogue ratio
    quotes = _DIALOGUE_QUOTE_RE.findall(text)
    dialogue_words = sum(_word_count(q) for q in quotes)
    dialogue_ratio = round(100.0 * dialogue_words / max(1, len(words)), 1) if words else 0.0
    if len(words) >= 80 and dialogue_ratio < 5.0:
        findings.append({
            "severity": "info",
            "category": "dialogue_ratio",
            "message": f"Low spoken dialogue ratio ({dialogue_ratio}% across {len(quotes)} quote(s)); verify pacing intent.",
        })

    # 3. POV discipline & filter-word check outside dialogue (dialogue legitimately switches person)
    narrative_only = _DIALOGUE_QUOTE_RE.sub(" ", text)
    first_person_hits = len(re.findall(r"\b(?:I|my|me|mine|myself)\b", narrative_only))
    third_person_hits = len(re.findall(r"\b(?:he|she|him|her|his|hers)\b", narrative_only, re.IGNORECASE))
    if first_person_hits >= 3 and third_person_hits >= 3:
        findings.append({
            "severity": "warn",
            "category": "pov_shift_hint",
            "message": f"Mixed 1st-person ({first_person_hits}) and 3rd-person ({third_person_hits}) pronouns outside dialogue; check POV consistency.",
        })

    filter_hits = [m.group(0) for m in _FILTER_WORDS_RE.finditer(narrative_only)]
    if filter_hits:
        findings.append({
            "severity": "info",
            "category": "filter_words",
            "message": f"{len(filter_hits)} distancing filter phrase(s) (e.g. {', '.join(f'`{f}`' for f in filter_hits[:4])}); consider direct sensory immersion.",
        })

    # 4. Adverb density & sentence pacing variation
    adverbs = [w for w in _ADVERB_LY_RE.findall(text) if w.lower() not in _ADVERB_WHITELIST]
    if len(words) >= 40 and (len(adverbs) / max(1, len(words))) > 0.03:
        findings.append({
            "severity": "info",
            "category": "adverb_density",
            "message": f"Elevated `-ly` adverb density ({len(adverbs)} in {len(words)} words): "
            + ", ".join(f"`{a}`" for a in adverbs[:5]),
        })

    sent_lens = [_word_count(s) for s in sentences]
    mean_len = sum(sent_lens) / max(1, len(sent_lens)) if sent_lens else 0.0
    std_len = round((sum((x - mean_len) ** 2 for x in sent_lens) / max(1, len(sent_lens))) ** 0.5, 1) if sent_lens else 0.0

    metrics = {
        "target": target_label,
        "word_count": len(words),
        "dialogue_quote_count": len(quotes),
        "dialogue_ratio_pct": dialogue_ratio,
        "missing_gco_scenes": missing_gco,
        "missing_pov_scenes": missing_pov,
        "filter_word_count": len(filter_hits),
        "adverb_count": len(adverbs),
        "sentence_length_std": std_len,
    }
    stats = [
        f"Scope: **{target_label}** ({len(words):,} words | Dialogue: **{dialogue_ratio}%** | Sentence length SD: **{std_len}**)",
        f"Filter phrases: **{len(filter_hits)}** | `-ly` adverbs: **{len(adverbs)}** | Scenes missing GCO: **{len(missing_gco)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Creative Scene Craft", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_executive_summarizer(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    plottr = bundle.get("plottr") or {"plotlines": [], "columns": [], "cards": []}
    summary = bundle.get("summary") or {}
    project = bundle.get("project")

    total_words = int(summary.get("total_words", 0) or 0)
    target_wc = int(getattr(project, "target_word_count", 0) or 0) if project is not None else 0
    pct_done = round(100.0 * total_words / target_wc, 1) if target_wc > 0 else 0.0

    status_counts = Counter(str(ch.get("status", "") or "Unset") for ch in chapters)
    missing_synopses = [str(ch.get("title", "Chapter")) for ch in chapters if not str(ch.get("synopsis", "") or "").strip()]

    chapter_digests: List[Dict[str, Any]] = []
    for ch in chapters[:15]:
        sents = _split_sentences(str(ch.get("text", "")))
        lead = sents[0][:120].rstrip() if sents else "(empty draft)"
        chapter_digests.append({
            "title": str(ch.get("title", "Chapter")),
            "words": int(ch.get("word_count", 0) or 0),
            "status": str(ch.get("status", "") or "Unset"),
            "synopsis": str(ch.get("synopsis", "") or ""),
            "lead_sentence": lead,
        })

    findings: List[Dict[str, Any]] = []
    if missing_synopses:
        findings.append({
            "severity": "info",
            "category": "missing_corkboard_synopsis",
            "message": f"{len(missing_synopses)} chapter(s) lack Corkboard synopses: "
            + ", ".join(f"`{t}`" for t in missing_synopses[:6]),
        })
    for digest in chapter_digests[:8]:
        syn = digest["synopsis"] or digest["lead_sentence"]
        findings.append({
            "severity": "info",
            "category": "chapter_brief",
            "message": f"**{digest['title']}** ({digest['words']}w, {digest['status']}): {syn}",
        })

    completed_cards = sum(1 for c in (plottr.get("cards") or []) if c.get("completed"))
    total_cards = len(plottr.get("cards") or [])

    metrics = {
        "total_words": total_words,
        "target_words": target_wc,
        "percent_complete": pct_done,
        "status_breakdown": dict(status_counts),
        "missing_synopsis_chapters": missing_synopses,
        "plottr_completed_cards": completed_cards,
        "plottr_total_cards": total_cards,
        "chapter_digests": chapter_digests,
    }
    stats = [
        f"Progress: **{total_words:,} words**"
        + (f" / {target_wc:,} target (**{pct_done}%**)" if target_wc > 0 else "")
        + f" across **{len(chapters)}** chapter(s)",
        f"Statuses: {', '.join(f'{k}={v}' for k, v in status_counts.items()) or 'None'} | Plottr: **{completed_cards}/{total_cards}** complete | Refs: **{summary.get('references', 0)}** | Assets: **{summary.get('figures_tables', 0)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Executive & Chapter Summarizer", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_cross_editor_format_troubleshooter(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, chapters = _select_target_prose(bundle, prefer_active=False)
    findings: List[Dict[str, Any]] = []

    # 1. Inspect attached live diagnostics bundle (LaTeX log, DOCX/PDF parity, Mermaid/SQL/Calc/Notebook)
    diag = bundle.get("diagnostics")
    diag_issues = 0
    diag_cats: List[str] = []
    if isinstance(diag, dict):
        diag_issues = int(diag.get("issue_count", 0) or 0)
        diag_cats = list(diag.get("categories") or [])
        for cat_name, items in (diag.get("sections") or {}).items():
            for entry in (items or [])[:4]:
                findings.append({
                    "severity": "error" if "error" in cat_name.lower() or "[ISSUE]" in str(entry) else "warn",
                    "category": cat_name.lower().replace(" ", "_"),
                    "message": str(entry),
                })

    # 2. Check Portrait/Landscape section marker balance
    land_cnt = len(re.findall(r"<!--\s*section:landscape\s*-->", text, re.IGNORECASE))
    port_cnt = len(re.findall(r"<!--\s*section:portrait\s*-->", text, re.IGNORECASE))
    if land_cnt > port_cnt:
        findings.append({
            "severity": "warn",
            "category": "orientation_section_balance",
            "message": f"Found {land_cnt} landscape marker(s) vs {port_cnt} portrait return marker(s); trailing pages may stay landscape.",
        })

    # 3. Check unclosed fenced code / Mermaid blocks & unbalanced CriticMarkup
    fence_cnt = len(re.findall(r"^\s*```", text, re.MULTILINE))
    if fence_cnt % 2 != 0:
        findings.append({
            "severity": "error",
            "category": "unclosed_code_fence",
            "message": f"Unbalanced Markdown code fences detected ({fence_cnt} ``` markers).",
        })
    open_ins = text.count("{++")
    close_ins = text.count("++}")
    open_del = text.count("{--")
    close_del = text.count("--}")
    if open_ins != close_ins or open_del != close_del:
        findings.append({
            "severity": "error",
            "category": "criticmarkup_balance",
            "message": f"Unbalanced CriticMarkup tags ({{++ {open_ins}/{close_ins}, {{-- {open_del}/{close_del}).",
        })

    # 4. Detect raw LaTeX command leaks inside Markdown-formatted chapters
    raw_tex_hits = re.findall(r"\\(?:textbf|emph|section|begin|end)\{[^}]*\}", text)
    if raw_tex_hits and "##" in text:
        findings.append({
            "severity": "info",
            "category": "mixed_md_latex",
            "message": f"Detected {len(raw_tex_hits)} LaTeX command(s) mixed with Markdown headings; verify dual-engine export parity.",
        })

    metrics = {
        "target": target_label,
        "chapters": len(chapters),
        "diagnostic_issue_count": diag_issues,
        "diagnostic_categories": diag_cats,
        "landscape_markers": land_cnt,
        "portrait_markers": port_cnt,
        "code_fence_count": fence_cnt,
    }
    stats = [
        f"Scope: **{target_label}** ({len(chapters)} chapter(s)) | Live diagnostic categories: **{len(diag_cats)}** ({diag_issues} item(s))",
        f"Orientation markers: {land_cnt} landscape / {port_cnt} portrait | Fences: {fence_cnt}",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Cross-Editor Format & Multi-Writer Troubleshooter", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_results_table_narrator(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    ds = bundle.get("data_studio")
    findings: List[Dict[str, Any]] = []
    verified_facts: List[str] = []

    if ds and ds.get("has_dataset"):
        ds_name = str(ds.get("name", "Dataset"))
        n_rows = int(ds.get("row_count", 0) or 0)
        cols = list(ds.get("columns") or [])
        verified_facts.append(f"Dataset `{ds_name}`: {n_rows} rows x {len(cols)} columns ({', '.join(cols[:8])}).")
        for col, st in (ds.get("numeric_stats") or {}).items():
            verified_facts.append(
                f"Column `{col}`: n={st['n']}, mean={st['mean']}, min={st['min']}, max={st['max']}."
            )
        if ds.get("last_math_report"):
            verified_facts.append(f"Math/Stats Report: {str(ds['last_math_report'])[:180]}")
        for fact in verified_facts[:8]:
            findings.append({"severity": "info", "category": "verified_table_fact", "message": fact})
    else:
        findings.append({
            "severity": "warn",
            "category": "no_dataset_loaded",
            "message": "No active Data Studio table loaded; restrict narration strictly to numbers explicitly present in manuscript prose.",
        })

    prose_pcts = re.findall(r"\b\d+(?:\.\d+)?%", text)
    metrics = {
        "target": target_label,
        "has_dataset": bool(ds and ds.get("has_dataset")),
        "verified_fact_count": len(verified_facts),
        "prose_percentage_count": len(prose_pcts),
    }
    stats = [
        f"Scope: **{target_label}** | Verified Data Studio facts: **{len(verified_facts)}** | Percentages in prose: **{len(prose_pcts)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Zero-Fabrication Results & Data-Table Narrator", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_peer_reviewer_viva_interrogator(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, chapters = _select_target_prose(bundle, prefer_active=False)
    low = text.lower()
    findings: List[Dict[str, Any]] = []

    # 1. Uncited strong/causal claims
    causal_sents = [
        s for s in _split_sentences(text)
        if re.search(r"\b(?:proves?|proved|guarantees?|outperforms?|eliminates?|superior|significantly)\b", s, re.IGNORECASE)
        and not _extract_all_citations(s)
        and not re.search(r"\bp\s*[<=>]\s*0?\.\d+", s, re.IGNORECASE)
    ]
    if causal_sents:
        findings.append({
            "severity": "warn",
            "category": "unsupported_strong_claim",
            "message": f"{len(causal_sents)} strong/causal claim(s) lack an immediate citation or p-value (e.g. \"{causal_sents[0][:95]}\").",
        })

    # 2. Statistical uncertainty & limitations coverage
    has_ci = bool(re.search(r"\b(?:95%\s*ci|confidence interval|interquartile|iqr|sd|std)\b", low))
    has_limitations = "limitation" in low
    has_ethics = bool(re.search(r"\b(?:ethics|irb|hrec|consent|popia|gdpr|reproducib)\b", low))
    if not has_ci:
        findings.append({
            "severity": "warn",
            "category": "missing_uncertainty",
            "message": "No confidence interval / dispersion metrics (95% CI, IQR, SD) detected in manuscript text.",
        })
    if not has_limitations:
        findings.append({
            "severity": "warn",
            "category": "missing_limitations",
            "message": "No explicit Limitations discussion detected; Reviewer #2 will probe methodological threats to validity.",
        })
    if not has_ethics:
        findings.append({
            "severity": "info",
            "category": "ethics_reproducibility_check",
            "message": "Verify ethics clearance, data governance, and code/seed reproducibility statements are explicitly stated.",
        })

    metrics = {
        "target": target_label,
        "chapters": len(chapters),
        "unsupported_strong_claims": len(causal_sents),
        "has_uncertainty_metrics": has_ci,
        "has_limitations": has_limitations,
        "has_ethics_statement": has_ethics,
    }
    stats = [
        f"Scope: **{target_label}** | Unsupported strong claims: **{len(causal_sents)}** | CI/SD present: **{has_ci}** | Limitations: **{has_limitations}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Hostile Reviewer #2 & Viva Examiner", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_slides_abstract_distiller(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    summary = bundle.get("summary") or {}
    total_words = int(summary.get("total_words", 0) or 0)

    findings: List[Dict[str, Any]] = []
    slide_outline: List[str] = []
    for idx, ch in enumerate(chapters[:12], start=1):
        ch_title = str(ch.get("title", f"Slide {idx}"))
        ch_text = str(ch.get("text", ""))
        sents = _split_sentences(ch_text)
        anchor = sents[0][:110].rstrip() if sents else "(draft pending)"
        slide_outline.append(f"Slide {idx}: {ch_title} — {anchor}")
        findings.append({
            "severity": "info",
            "category": "slide_anchor",
            "message": f"Slide {idx} (**{ch_title}**): {anchor}",
        })

    est_minutes = max(3, min(45, len(chapters) * 2 + 2))
    metrics = {
        "chapter_count": len(chapters),
        "total_words": total_words,
        "recommended_slides": max(5, min(20, len(chapters) + 3)),
        "estimated_talk_minutes": est_minutes,
        "abstract_word_target": 250,
    }
    stats = [
        f"Chapters: **{len(chapters)}** ({total_words:,} words) | Suggested deck: **{metrics['recommended_slides']} slides** (~{est_minutes} min) | Abstract cap: **250 words**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Slide Deck, Abstract & Cover-Letter Distiller", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_sql_calc_notebook_copilot(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    ds = bundle.get("data_studio")
    findings: List[Dict[str, Any]] = []

    cols: List[str] = []
    table_name = ""
    if ds and ds.get("has_dataset"):
        table_name = str(ds.get("name", "dataset"))
        cols = list(ds.get("columns") or [])
        col_types = ds.get("col_types") or {}
        schema_str = ", ".join(f"`{c}` ({col_types.get(c, 'text')})" for c in cols[:10])
        findings.append({
            "severity": "info",
            "category": "active_table_schema",
            "message": f"Active table `{table_name}` ({ds.get('row_count', 0)} rows): {schema_str}.",
        })

    # Flag dangerous mutating SQL or eval/exec snippets inside prose/notebooks
    mut_sql = re.findall(r"\b(?:DROP\s+TABLE|DELETE\s+FROM|TRUNCATE\s+TABLE|ALTER\s+TABLE)\b", text, re.IGNORECASE)
    if mut_sql:
        findings.append({
            "severity": "warn",
            "category": "mutating_sql_detected",
            "message": f"Detected mutating SQL keyword(s) ({', '.join(set(mut_sql))}); SQL Studio defaults to read-only SELECT.",
        })
    unsafe_py = re.findall(r"\b(?:eval|exec)\s*\(", text)
    if unsafe_py:
        findings.append({
            "severity": "warn",
            "category": "unsafe_eval_pattern",
            "message": f"Detected {len(unsafe_py)} `eval()`/`exec()` call(s) in code snippets; prefer safe AST/Calc formulas.",
        })

    metrics = {
        "target": target_label,
        "table_name": table_name,
        "column_count": len(cols),
        "mutating_sql_hits": len(mut_sql),
        "unsafe_eval_hits": len(unsafe_py),
    }
    stats = [
        f"Active Dataset: **{table_name or 'None'}** ({len(cols)} cols) | Mutating SQL alerts: **{len(mut_sql)}** | Unsafe eval alerts: **{len(unsafe_py)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("SQL, Calc Formula & Notebook Copilot", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_fiction_continuity_pacing(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    bible = list(binder.get("characters_world") or [])
    findings: List[Dict[str, Any]] = []

    ch_words: List[int] = []
    dialogue_pcts: List[float] = []
    pov_switches: List[str] = []

    for ch in chapters:
        title = str(ch.get("title", "Chapter"))
        txt = str(ch.get("text", ""))
        wc = _word_count(txt)
        ch_words.append(wc)
        quotes = _DIALOGUE_QUOTE_RE.findall(txt)
        d_ratio = round(100.0 * sum(_word_count(q) for q in quotes) / max(1, wc), 1) if wc else 0.0
        dialogue_pcts.append(d_ratio)

        narr = _DIALOGUE_QUOTE_RE.sub(" ", txt)
        p1 = len(re.findall(r"\b(?:I|my|me|mine)\b", narr))
        p3 = len(re.findall(r"\b(?:he|she|him|her|his)\b", narr, re.IGNORECASE))
        if p1 >= 3 and p3 >= 3:
            pov_switches.append(title)

    if len(ch_words) >= 2:
        mean_w = sum(ch_words) / len(ch_words)
        if mean_w > 0:
            outliers = [
                f"`{ch.get('title', 'Ch')}` ({w}w)"
                for ch, w in zip(chapters, ch_words)
                if w > mean_w * 1.8 or (w > 0 and w < mean_w * 0.4)
            ]
            if outliers:
                findings.append({
                    "severity": "info",
                    "category": "chapter_pacing_outlier",
                    "message": f"Chapter length pacing swings (avg {int(mean_w)}w): {', '.join(outliers[:5])}.",
                })
    if pov_switches:
        findings.append({
            "severity": "warn",
            "category": "pov_voice_shift",
            "message": f"Mixed 1st/3rd-person narration outside dialogue in: {', '.join(f'`{t}`' for t in pov_switches[:5])}.",
        })

    all_low = "\n".join(str(c.get("text", "")) for c in chapters).lower()
    unmentioned_chars = [str(e.get("title", "")) for e in bible if e.get("title") and str(e.get("title", "")).lower() not in all_low]
    if unmentioned_chars:
        findings.append({
            "severity": "info",
            "category": "bible_continuity",
            "message": f"{len(unmentioned_chars)} Bible character/place(s) absent from prose: {', '.join(f'`{u}`' for u in unmentioned_chars[:5])}.",
        })

    avg_dial = round(sum(dialogue_pcts) / max(1, len(dialogue_pcts)), 1) if dialogue_pcts else 0.0
    metrics = {
        "chapters": len(chapters),
        "avg_chapter_words": round(sum(ch_words) / max(1, len(ch_words)), 1) if ch_words else 0.0,
        "avg_dialogue_pct": avg_dial,
        "pov_switch_chapters": pov_switches,
        "unmentioned_bible": unmentioned_chars,
    }
    stats = [
        f"Chapters: **{len(chapters)}** | Avg length: **{metrics['avg_chapter_words']}w** | Avg dialogue: **{avg_dial}%** | POV alerts: **{len(pov_switches)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Fiction Continuity, Pacing & Voice Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_citation_highlight_entailment(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    references = bundle.get("references") or []
    ref_map = {str(r.get("citekey", "")).strip(): r for r in references if r.get("citekey")}
    findings: List[Dict[str, Any]] = []

    sentences = _split_sentences(text)
    checked_claims = 0
    low_overlap_claims = 0
    missing_refs: List[str] = []
    highlights_indexed = sum(len(r.get("highlights") or []) for r in references)

    for sent in sentences:
        keys = _extract_all_citations(sent)
        if not keys:
            continue
        sent_toks = {
            w.lower()
            for w in _WORD_RE.findall(sent)
            if len(w) >= 4 and w.lower() not in _ENTAILMENT_STOPWORDS
        }
        for key in keys:
            checked_claims += 1
            ref = ref_map.get(key)
            if ref is None:
                if key not in missing_refs:
                    missing_refs.append(key)
                continue
            hl_texts = [str(h.get("quote", "")) + " " + str(h.get("note", "")) for h in (ref.get("highlights") or [])]
            evidence_corpus = " ".join([
                str(ref.get("title", "")),
                str(ref.get("abstract", "")),
                str(ref.get("notes", "")),
                *hl_texts,
            ])
            ev_toks = {
                w.lower()
                for w in _WORD_RE.findall(evidence_corpus)
                if len(w) >= 4 and w.lower() not in _ENTAILMENT_STOPWORDS
            }
            overlap = sent_toks & ev_toks
            if ev_toks and len(overlap) == 0:
                low_overlap_claims += 1
                if low_overlap_claims <= 6:
                    findings.append({
                        "severity": "warn",
                        "category": "weak_entailment",
                        "message": f"Citation `@{key}` has low lexical overlap with saved title/abstract/PDF highlights: \"{sent[:95]}\".",
                    })

    if missing_refs:
        findings.append({
            "severity": "error",
            "category": "missing_citation_record",
            "message": f"{len(missing_refs)} cited key(s) absent from local Reference Library: {', '.join(f'`{k}`' for k in missing_refs[:6])}.",
        })

    metrics = {
        "target": target_label,
        "claims_checked": checked_claims,
        "highlights_indexed": highlights_indexed,
        "low_overlap_claims": low_overlap_claims,
        "missing_citation_keys": missing_refs,
    }
    stats = [
        f"Cited claims checked: **{checked_claims}** | Saved PDF highlights indexed: **{highlights_indexed}** | Weak-overlap alerts: **{low_overlap_claims}** | Missing refs: **{len(missing_refs)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Local Citation & PDF-Highlight Entailment Check", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_reviewer_rebuttal_drafter(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, chapters = _select_target_prose(bundle, prefer_active=False)
    binder = bundle.get("binder") or {}
    notes_text = "\n\n".join(str(r.get("text", "")) for r in (binder.get("research_notes") or []) if r.get("text"))
    combined = f"{text}\n\n{notes_text}"
    findings: List[Dict[str, Any]] = []

    critic_comments = _extract_delimited_spans(combined, "{>>", "<<}")
    todo_markers = re.findall(r"\b(?:TODO|FIXME|REVIEWER\s*\d*|COMMENT\s*\d*|SUPERVISOR)\s*[:\-]\s*([^\n]{4,140})", combined, re.IGNORECASE)
    tracked_edits = len(_extract_delimited_spans(combined, "{++", "++}")) + len(_extract_delimited_spans(combined, "{--", "--}"))

    for idx, cmt in enumerate(critic_comments[:6], start=1):
        findings.append({
            "severity": "info",
            "category": "critic_comment",
            "message": f"Comment #{idx}: {cmt.strip()[:120]}",
        })
    for idx, marker in enumerate(todo_markers[:6], start=1):
        findings.append({
            "severity": "warn",
            "category": "review_action_item",
            "message": f"Action #{idx}: {marker.strip()[:120]}",
        })

    metrics = {
        "target": target_label,
        "chapters": len(chapters),
        "critic_comment_count": len(critic_comments),
        "review_marker_count": len(todo_markers),
        "tracked_change_count": tracked_edits,
    }
    stats = [
        f"Review comments found: **{len(critic_comments)}** | Action markers: **{len(todo_markers)}** | Tracked edits: **{tracked_edits}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Supervisor / Reviewer Rebuttal & Schedule-of-Corrections Drafter", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_generic_custom(bundle: Dict[str, Any]) -> Dict[str, Any]:
    """Lightweight deterministic grounding pre-check for user-defined custom skills."""
    summary = bundle.get("summary") or {}
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    words = _WORD_RE.findall(text)
    sentences = _split_sentences(text)
    stats = [
        f"Scope: **{target_label}** ({len(words):,} words, {len(sentences)} sentences)",
        (
            f"Project modules: {summary.get('chapters', 0)} chapters, "
            f"{summary.get('characters_world', 0)} bible dossiers, "
            f"{summary.get('references', 0)} references, "
            f"{summary.get('datasets', 0)} datasets, "
            f"{summary.get('figures_tables', 0)} figures/tables"
        ),
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Project Grounding Snapshot", [], stats),
        "findings": [],
        "metrics": {"word_count": len(words), "sentence_count": len(sentences), "summary": summary},
    }


# ==============================================================================
# Helper Utilities for Extended 60-Skill Deterministic Pre-Checks (Suites A–J)
# ==============================================================================

_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+", re.IGNORECASE)
_SLUGLINE_VALID_RE = re.compile(
    r"^\s*(?:INT\.|EXT\.|INT\./EXT\.|EXT\./INT\.|I/E\.?)\s+.+$"
)
_SLUGLINE_LOOSE_RE = re.compile(
    r"^\s*(?:int\.?|ext\.?|int/ext|ext/int|i/e)\s+.+$",
    re.IGNORECASE,
)
_HEADING_MD_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
_HEADING_TEX_RE = re.compile(r"\\(chapter|section|subsection|subsubsection|paragraph)\*?\{([^}]+)\}")
_SA_ID_CANDIDATE_RE = re.compile(r"(?<!\d)(\d{13})(?!\d)")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+\d{1,3}[\s\-]?)?(?:\(?\d{2,3}\)?[\s\-]?)\d{3}[\s\-]?\d{4}(?!\d)")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PERSONAL_PATH_RE = re.compile(r"(?:/home/[A-Za-z0-9._\-]+/|/Users/[A-Za-z0-9._\-]+/|/spaces/[A-Za-z0-9._\-]+/|[A-Za-z]:\\Users\\[^\\\s]+\\)")
_SECRET_TOKEN_RE = re.compile(
    r"(?:-----BEGIN\s+[A-Z ]*PRIVATE KEY-----|AKIA[0-9A-Z]{16}|\bghp_[A-Za-z0-9]{20,}\b|\bsk-[A-Za-z0-9]{20,}\b|\bBearer\s+[A-Za-z0-9._\-]{16,}\b)"
)
_WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]+)?\]\]")
_HASHTAG_RE = re.compile(r"(?<![A-Za-z0-9_/&#])#([A-Za-z][A-Za-z0-9_\-]{1,40})\b")
_FENCED_CODE_RE = re.compile(r"```([A-Za-z0-9_+\-]*)\n([\s\S]*?)```")
_MARKDOWN_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_CONFLICT_MARKER_RE = re.compile(r"^(?:<<<<<<<|=======|>>>>>>>|\|\|\|\|\|\|\|)", re.MULTILINE)


def _estimate_syllables(word: str) -> int:
    clean = re.sub(r"[^a-z]", "", (word or "").lower())
    if not clean:
        return 0
    if len(clean) <= 3:
        return 1
    if clean.endswith("e") and not clean.endswith(("le", "ue")):
        clean = clean[:-1]
    groups = _VOWEL_GROUP_RE.findall(clean)
    return max(1, len(groups))


def _is_valid_luhn_sa_id(digits: str) -> bool:
    """Validates a 13-digit South African ID candidate (YYMMDD date + Luhn check digit)."""
    if len(digits) != 13 or not digits.isdigit():
        return False
    mm = int(digits[2:4])
    dd = int(digits[4:6])
    if not (1 <= mm <= 12 and 1 <= dd <= 31):
        return False
    total = 0
    for idx, ch in enumerate(digits):
        d = int(ch)
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (total % 10) == 0


def _extract_headings(text: str) -> List[Tuple[int, str]]:
    """Extracts ordered `(level, title)` headings across Markdown and LaTeX."""
    items: List[Tuple[int, int, str]] = []
    for m in _HEADING_MD_RE.finditer(text or ""):
        items.append((m.start(), len(m.group(1)), m.group(2).strip()))
    tex_levels = {"chapter": 1, "section": 2, "subsection": 3, "subsubsection": 4, "paragraph": 5}
    for m in _HEADING_TEX_RE.finditer(text or ""):
        items.append((m.start(), tex_levels.get(m.group(1), 2), m.group(2).strip()))
    items.sort(key=lambda row: row[0])
    return [(lvl, title) for _, lvl, title in items]


def _extract_paragraphs(text: str) -> List[str]:
    return [p.strip() for p in re.split(r"\n\s*\n+", text or "") if p.strip()]


# ------------------------------------------------------------------------------
# Suite A — App Mastery, Onboarding & Troubleshooting (New Pre-Checks)
# ------------------------------------------------------------------------------

def _precheck_workspace_onboarding_coach(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    bible = list(binder.get("characters_world") or [])
    refs = list(bundle.get("references") or [])
    plottr = bundle.get("plottr") or {"cards": []}
    ds = bundle.get("data_studio")
    assets = list(bundle.get("shelf_assets") or [])
    project = bundle.get("project")
    summary = bundle.get("summary") or {}

    all_text = "\n\n".join(str(c.get("text", "")) for c in chapters)
    total_words = int(summary.get("total_words", 0) or _word_count(all_text))
    empty_chapters = [str(c.get("title", "Chapter")) for c in chapters if _word_count(str(c.get("text", ""))) == 0]
    target_wc = int(getattr(project, "target_word_count", 0) or 0) if project is not None else 0

    has_latex = bool(re.search(r"\\(?:section|begin|parencite|toprule)\b", all_text))
    has_slugs = bool(re.search(r"^\s*(?:INT\.|EXT\.)", all_text, re.MULTILINE))
    has_data = bool(ds and ds.get("has_dataset"))
    if has_slugs:
        archetype = "Screenplay (CueSheet)"
    elif refs or has_latex or has_data:
        archetype = "Academic / Technical (TeXAtelier + BiblioDesk + CellMatrix)"
    elif bible or (plottr.get("cards") or []):
        archetype = "Fiction / Longform (BookSpine + PersonaIndex + ThreadLine)"
    else:
        archetype = "General / New Project (VellumMark + CodexPage)"

    findings: List[Dict[str, Any]] = []
    checks_passed = 0
    total_checks = 5
    if chapters:
        checks_passed += 1
    else:
        findings.append({
            "severity": "warn",
            "category": "empty_binder",
            "message": "No chapters created yet in BookSpine; add an opening chapter or apply a BlueprintShelf template.",
        })
    if total_words > 0:
        checks_passed += 1
    else:
        findings.append({
            "severity": "info",
            "category": "zero_words",
            "message": "Draft word count is 0; start drafting in VellumMark, CodexPage, TeXAtelier, or CueSheet.",
        })
    if empty_chapters:
        findings.append({
            "severity": "info",
            "category": "empty_chapters",
            "message": f"{len(empty_chapters)} empty chapter(s): {', '.join(f'`{t}`' for t in empty_chapters[:5])}.",
        })
    else:
        checks_passed += 1
    if target_wc > 0:
        checks_passed += 1
    else:
        findings.append({
            "severity": "info",
            "category": "missing_word_target",
            "message": "Set a project target word count so BookSpine and CadenceMeter can track progress.",
        })
    if refs or bible or has_data or assets:
        checks_passed += 1
    else:
        findings.append({
            "severity": "info",
            "category": "unlinked_supporting_modules",
            "message": "Connect BiblioDesk references, PersonaIndex dossiers, CellMatrix tables, or ThreadLine cards for richer ScribeMind grounding.",
        })

    readiness = round(100.0 * checks_passed / total_checks, 1)
    metrics = {
        "project_archetype": archetype,
        "chapters": len(chapters),
        "total_words": total_words,
        "empty_chapters": empty_chapters,
        "has_target_word_count": target_wc > 0,
        "has_references": bool(refs),
        "has_bible": bool(bible),
        "has_plottr": bool(plottr.get("cards")),
        "has_dataset": has_data,
        "has_assets": bool(assets),
        "readiness_score_pct": readiness,
    }
    stats = [
        f"Detected workspace archetype: **{archetype}** | Setup readiness: **{readiness}%**",
        f"Chapters: **{len(chapters)}** ({total_words:,} words) | BiblioDesk: **{len(refs)}** | PersonaIndex: **{len(bible)}** | CellMatrix: **{1 if has_data else 0}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Workspace Onboarding Coach", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_import_migration_repair_advisor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    findings: List[Dict[str, Any]] = []

    mojibake = re.findall(r"(?:Ã©|Ã¨|Ã¢|Ã¶|Ã¼|â€™|â€œ|â€\x9d|â€”|â€“|\ufffd)", text)
    residual_markup = re.findall(
        r"(?:<w:[A-Za-z]+|\{\\rtf\d|class=\"Mso|<span\s|<div\s|\b(?:HYPERLINK|PAGEREF|TOC\s+\\o)\b)",
        text,
    )
    win_paths = re.findall(r"[A-Za-z]:\\[^\s\"'<>]{3,}", text)
    invisible_chars = re.findall(r"[\u00a0\u200b\u200c\u200d\ufeff]", text)
    escaped_md = re.findall(r"\\[\*_#\[\]]", text)

    if mojibake:
        findings.append({
            "severity": "error",
            "category": "mojibake_encoding",
            "message": f"Detected {len(mojibake)} UTF-8/CP1252 mojibake sequence(s) from legacy import.",
        })
    if residual_markup:
        findings.append({
            "severity": "warn",
            "category": "residual_import_markup",
            "message": f"Detected {len(residual_markup)} residual Word/RTF/HTML field tag(s), e.g. `{residual_markup[0][:40]}`.",
        })
    if win_paths:
        findings.append({
            "severity": "warn",
            "category": "broken_windows_paths",
            "message": f"Found {len(win_paths)} absolute Windows path(s) that break cross-OS CodexPage/TeXAtelier exports.",
        })
    if invisible_chars:
        findings.append({
            "severity": "info",
            "category": "invisible_unicode",
            "message": f"Found {len(invisible_chars)} non-breaking space / zero-width / BOM character(s) left by clipboard/import.",
        })
    if len(escaped_md) >= 5:
        findings.append({
            "severity": "info",
            "category": "escaped_markdown_noise",
            "message": f"Found {len(escaped_md)} over-escaped Markdown punctuation sequences (`\\*`, `\\_`, `\\#`).",
        })

    clean = not (mojibake or residual_markup or win_paths)
    metrics = {
        "target": target_label,
        "mojibake_hits": len(mojibake),
        "residual_markup_hits": len(residual_markup),
        "windows_path_hits": len(win_paths),
        "invisible_char_hits": len(invisible_chars),
        "escaped_md_hits": len(escaped_md),
        "migration_clean": clean,
    }
    stats = [
        f"Scope: **{target_label}** | Mojibake: **{len(mojibake)}** | Residual markup: **{len(residual_markup)}** | Windows paths: **{len(win_paths)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Import & Migration Repair Advisor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_project_health_safety_advisor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    project = bundle.get("project")
    diag = bundle.get("diagnostics") if isinstance(bundle.get("diagnostics"), dict) else {}
    findings: List[Dict[str, Any]] = []

    empty_chs: List[str] = []
    monoliths: List[str] = []
    title_counts: Counter = Counter()
    conflict_hits = 0
    todo_hits = 0
    for ch in chapters:
        title = str(ch.get("title", "") or "Untitled")
        txt = str(ch.get("text", "") or "")
        wc = _word_count(txt)
        title_counts[title.lower()] += 1
        if wc == 0:
            empty_chs.append(title)
        if wc > 15000:
            monoliths.append(f"{title} ({wc:,}w)")
        conflict_hits += len(_CONFLICT_MARKER_RE.findall(txt))
        todo_hits += len(re.findall(r"\b(?:TODO|FIXME|XXX|HACK)\b", txt))

    dup_titles = sorted(t for t, c in title_counts.items() if c > 1)
    if conflict_hits > 0:
        findings.append({
            "severity": "error",
            "category": "unresolved_merge_conflict",
            "message": f"Detected {conflict_hits} unresolved DeltaTrace/Git conflict marker line(s) across chapters.",
        })
    if dup_titles:
        findings.append({
            "severity": "warn",
            "category": "duplicate_chapter_title",
            "message": f"Duplicate chapter title(s) may confuse MirrorLink/BookSpine cross-references: {', '.join(f'`{t}`' for t in dup_titles[:5])}.",
        })
    if monoliths:
        findings.append({
            "severity": "warn",
            "category": "monolith_chapter",
            "message": f"Very large chapter(s) (>15k words) slow AnchorWAL snapshots & ScribeMind context: {', '.join(monoliths[:4])}.",
        })
    if todo_hits > 0:
        findings.append({
            "severity": "info",
            "category": "unresolved_todos",
            "message": f"Found {todo_hits} TODO/FIXME/XXX marker(s) pending resolution before export.",
        })
    if project is not None and not str(getattr(project, "author", "") or "").strip():
        findings.append({
            "severity": "info",
            "category": "missing_author_meta",
            "message": "Project metadata is missing an author name (needed for CodexPage, Bookwright, and HashReceipt).",
        })
    diag_issues = int(diag.get("issue_count", 0) or 0)
    if diag_issues > 0:
        findings.append({
            "severity": "warn",
            "category": "carekit_diagnostics",
            "message": f"HealthBeacon/SentinelScan diagnostics attached {diag_issues} active project issue(s).",
        })

    penalties = (35 if conflict_hits else 0) + (15 if dup_titles else 0) + (10 if monoliths else 0) + min(25, diag_issues * 5)
    health_score = max(0.0, round(100.0 - penalties, 1))
    metrics = {
        "chapter_count": len(chapters),
        "empty_chapters": empty_chs,
        "duplicate_titles": dup_titles,
        "monolith_chapters": monoliths,
        "conflict_marker_count": conflict_hits,
        "todo_blocker_count": todo_hits,
        "diagnostic_issues": diag_issues,
        "health_score_pct": health_score,
    }
    stats = [
        f"Health Score: **{health_score}%** | Chapters: **{len(chapters)}** | Merge conflicts: **{conflict_hits}** | HealthBeacon issues: **{diag_issues}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Project Health & Safety Advisor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_template_and_style_selector(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, text, chapters = _select_target_prose(bundle, prefer_active=False)
    refs = bundle.get("references") or []
    bible = (bundle.get("binder") or {}).get("characters_world") or []
    findings: List[Dict[str, Any]] = []

    wc = _word_count(text)
    headings = _extract_headings(text)
    has_tex = bool(re.search(r"\\(?:chapter|section|begin\{|parencite|documentclass)", text))
    has_md = bool(re.search(r"^#{1,4}\s+", text, re.MULTILINE))
    has_slugs = bool(re.search(r"^\s*(?:INT\.|EXT\.|FADE IN:)", text, re.MULTILINE))
    has_cites = bool(_extract_all_citations(text)) or bool(refs)
    has_math = bool(re.search(r"(?:\\begin\{equation\}|\$\$|\\frac\{)", text))
    has_tables = bool(re.search(r"(?:\\begin\{tabular|\|\s*---+\s*\|)", text))

    if has_slugs:
        fmt, tmpl, editor = "screenplay", "Feature / Pilot Screenplay (Fountain)", "CueSheet"
    elif has_tex and has_md:
        fmt, tmpl, editor = "mixed", "Dual-Engine Academic Monograph (LaTeX + Markdown)", "TeXAtelier + VellumMark"
        findings.append({
            "severity": "warn",
            "category": "mixed_source_format",
            "message": "Manuscript mixes Markdown headings and raw LaTeX macros; standardise via BlueprintShelf before MirrorLink export.",
        })
    elif has_tex or (has_cites and has_math):
        fmt = "latex"
        tmpl = "PhD Thesis / Divided-Block Monograph" if len(chapters) >= 4 else "Peer-Reviewed Journal Article"
        editor = "TeXAtelier"
    elif bible or (len(chapters) >= 2 and not has_cites):
        fmt = "markdown" if has_md else "plain"
        tmpl = "Novel / Narrative Book (EPUB3 + Print)"
        editor = "BookSpine + Bookwright"
    else:
        fmt = "markdown" if has_md else "plain"
        tmpl = "Structured Academic / Technical Report"
        editor = "VellumMark + CodexPage"

    if has_cites and "abstract" not in text.lower():
        findings.append({
            "severity": "info",
            "category": "missing_abstract_section",
            "message": "Citations detected without an Abstract section; add a structured Abstract block in BlueprintShelf.",
        })

    metrics = {
        "detected_format": fmt,
        "recommended_template": tmpl,
        "recommended_editor": editor,
        "word_count": wc,
        "heading_count": len(headings),
        "has_citations": has_cites,
        "has_math": has_math,
        "has_screenplay_sluglines": has_slugs,
        "has_tables": has_tables,
    }
    stats = [
        f"Detected format: **{fmt}** ({wc:,} words, {len(headings)} headings) -> Recommended BlueprintShelf template: **{tmpl}** ({editor})",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Template & Style Selector", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_offline_runtime_and_ram_tuner(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    runtime_info = bundle.get("runtime_info") if isinstance(bundle.get("runtime_info"), dict) else {}
    ram_gb = float(runtime_info.get("ram_gb", 16.0) or 16.0)
    findings: List[Dict[str, Any]] = []

    chap_tokens: List[Tuple[str, int]] = []
    total_words = 0
    total_tokens = 0
    for ch in chapters:
        txt = str(ch.get("text", "") or "")
        total_words += _word_count(txt)
        toks = estimate_token_count(txt)
        total_tokens += toks
        chap_tokens.append((str(ch.get("title", "Chapter")), toks))

    max_ch_tok = max((t for _, t in chap_tokens), default=0)
    exceed_2k = [title for title, t in chap_tokens if t > 2048]
    if exceed_2k:
        findings.append({
            "severity": "warn",
            "category": "chapter_exceeds_ctx",
            "message": f"{len(exceed_2k)} chapter(s) exceed 2,048-token CPU-Eco window ({', '.join(f'`{c}`' for c in exceed_2k[:4])}); enable BM25 slicing or Map-Reduce.",
        })

    if ram_gb < 8.0:
        rec_model, rec_ctx, rec_mode = "smollm2:360m", 2048, "ultra_eco_cpu"
    elif ram_gb <= 16.0:
        rec_model = "phi4-mini" if max_ch_tok > 2048 else "smollm2:1.7b"
        rec_ctx = 4096 if max_ch_tok > 2048 else 2048
        rec_mode = "balanced_16gb_cpu_eco"
    else:
        rec_model, rec_ctx, rec_mode = "mistral:7b-instruct", 4096, "high_quality_local"

    if total_tokens > 20000:
        findings.append({
            "severity": "info",
            "category": "whole_project_mapreduce",
            "message": f"Total corpus ~{total_tokens:,} tokens; use Auto-Skill Router (top 2-3 skills) + targeted module slicing to keep ScribeMind snappy.",
        })

    metrics = {
        "total_words": total_words,
        "estimated_total_tokens": total_tokens,
        "max_chapter_tokens": max_ch_tok,
        "chapters_exceeding_2k_ctx": exceed_2k,
        "ram_gb": ram_gb,
        "recommended_model": rec_model,
        "recommended_num_ctx": rec_ctx,
        "recommended_mode": rec_mode,
    }
    stats = [
        f"Corpus: **{total_words:,} words** (~{total_tokens:,} tokens; max chapter {max_ch_tok:,} tok) | RAM profile: **{ram_gb:.0f} GB**",
        f"Recommended ScribeMind profile: **`{rec_model}`**, `num_ctx={rec_ctx}` (`{rec_mode}`)",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Offline Runtime & RAM Tuner", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ------------------------------------------------------------------------------
# Suite B — Manuscript Architecture, Outlining & Coherence (New Pre-Checks)
# ------------------------------------------------------------------------------

def _precheck_research_question_hypothesis_spine(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    findings: List[Dict[str, Any]] = []

    rq_map: Dict[str, List[str]] = {}
    hyp_map: Dict[str, List[str]] = {}
    obj_map: Dict[str, List[str]] = {}

    rq_re = re.compile(r"\b(?:RQ\s*(\d+)|Research\s+Question\s*(\d+))\b", re.IGNORECASE)
    hyp_re = re.compile(r"\b(?:H\s*(\d+)|Hypothesis\s*(\d+))\b", re.IGNORECASE)
    obj_re = re.compile(r"\b(?:Objective|Aim)\s*(\d+)\b", re.IGNORECASE)

    for ch in chapters:
        title = str(ch.get("title", "Chapter"))
        txt = str(ch.get("text", "") or "")
        for m in rq_re.finditer(txt):
            key = f"RQ{m.group(1) or m.group(2)}"
            if title not in rq_map.setdefault(key, []):
                rq_map[key].append(title)
        for m in hyp_re.finditer(txt):
            key = f"H{m.group(1) or m.group(2)}"
            if title not in hyp_map.setdefault(key, []):
                hyp_map[key].append(title)
        for m in obj_re.finditer(txt):
            key = f"Obj{m.group(1)}"
            if title not in obj_map.setdefault(key, []):
                obj_map[key].append(title)

    orphan_rqs = sorted(k for k, chs in rq_map.items() if len(chapters) >= 2 and len(chs) == 1)
    orphan_hyps = sorted(k for k, chs in hyp_map.items() if len(chapters) >= 2 and len(chs) == 1)
    gaps: List[str] = []
    for prefix, mp in (("RQ", rq_map), ("H", hyp_map), ("Obj", obj_map)):
        nums = sorted(int(k[len(prefix):]) for k in mp if k[len(prefix):].isdigit())
        for prev, nxt in zip(nums, nums[1:]):
            if nxt > prev + 1:
                gaps.append(f"{prefix}{prev}->{prefix}{nxt}")

    if not rq_map and not hyp_map and not obj_map:
        findings.append({
            "severity": "warn",
            "category": "missing_argument_spine",
            "message": "No explicit Research Questions (RQ1..), Hypotheses (H1..), or Objectives (Objective 1..) detected.",
        })
    if orphan_rqs:
        findings.append({
            "severity": "warn",
            "category": "unanswered_research_question",
            "message": f"Research Question(s) appear in only one chapter (never revisited/answered): {', '.join(f'`{q}`' for q in orphan_rqs)}.",
        })
    if orphan_hyps:
        findings.append({
            "severity": "warn",
            "category": "untested_hypothesis",
            "message": f"Hypothesis/es appear in only one chapter: {', '.join(f'`{h}`' for h in orphan_hyps)}.",
        })
    if gaps:
        findings.append({
            "severity": "warn",
            "category": "spine_numbering_gap",
            "message": f"Sequential numbering gap(s) detected: {', '.join(gaps)}.",
        })

    metrics = {
        "research_questions": sorted(rq_map.keys()),
        "hypotheses": sorted(hyp_map.keys()),
        "objectives": sorted(obj_map.keys()),
        "orphan_rqs": orphan_rqs,
        "orphan_hypotheses": orphan_hyps,
        "numbering_gaps": gaps,
        "chapters_covered": len(chapters),
    }
    stats = [
        f"Spine tokens: **{len(rq_map)}** RQs, **{len(hyp_map)}** Hypotheses, **{len(obj_map)}** Objectives across **{len(chapters)}** chapter(s)",
        f"Single-chapter orphans: **{len(orphan_rqs)}** RQs, **{len(orphan_hyps)}** Hypotheses | Gaps: **{len(gaps)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Research Question & Hypothesis Spine Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_chapter_outline_architect(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    findings: List[Dict[str, Any]] = []

    all_headings: List[Tuple[int, str]] = []
    level_skips: List[str] = []
    deep_headings: List[str] = []
    heading_counter: Counter = Counter()
    ch_words: List[int] = []
    empty_chs: List[str] = []
    missing_syn: List[str] = []

    for ch in chapters:
        title = str(ch.get("title", "Chapter"))
        txt = str(ch.get("text", "") or "")
        wc = _word_count(txt)
        ch_words.append(wc)
        if wc == 0:
            empty_chs.append(title)
        if not str(ch.get("synopsis", "") or "").strip():
            missing_syn.append(title)
        hs = _extract_headings(txt)
        prev_lvl = 0
        for lvl, htext in hs:
            all_headings.append((lvl, htext))
            heading_counter[htext.lower()] += 1
            if prev_lvl > 0 and lvl > prev_lvl + 1:
                level_skips.append(f"{title}: H{prev_lvl}->H{lvl} (`{htext[:35]}`)")
            if lvl >= 5:
                deep_headings.append(htext[:40])
            prev_lvl = lvl

    dup_headings = sorted(h for h, c in heading_counter.items() if c > 1)
    nonzero_w = [w for w in ch_words if w > 0]
    balance_ratio = round(max(nonzero_w) / max(1, min(nonzero_w)), 2) if len(nonzero_w) >= 2 else 1.0

    if level_skips:
        findings.append({
            "severity": "warn",
            "category": "heading_level_skip",
            "message": f"{len(level_skips)} heading hierarchy jump(s) (e.g. {level_skips[0]}).",
        })
    if deep_headings:
        findings.append({
            "severity": "info",
            "category": "overly_deep_nesting",
            "message": f"{len(deep_headings)} heading(s) nested at level 5+; flatten for cleaner CodexPage/TeXAtelier TOC.",
        })
    if dup_headings:
        findings.append({
            "severity": "warn",
            "category": "duplicate_heading",
            "message": f"Duplicate heading title(s): {', '.join(f'`{h}`' for h in dup_headings[:5])}.",
        })
    if balance_ratio > 4.0:
        findings.append({
            "severity": "info",
            "category": "chapter_word_imbalance",
            "message": f"Chapter length imbalance ratio is {balance_ratio}x (min {min(nonzero_w)}w vs max {max(nonzero_w)}w).",
        })

    metrics = {
        "chapter_count": len(chapters),
        "heading_count": len(all_headings),
        "level_skips": level_skips,
        "deep_headings": deep_headings,
        "duplicate_headings": dup_headings,
        "empty_chapters": empty_chs,
        "word_balance_ratio": balance_ratio,
        "missing_synopses": missing_syn,
    }
    stats = [
        f"Chapters: **{len(chapters)}** | Headings: **{len(all_headings)}** | Level skips: **{len(level_skips)}** | Word balance ratio: **{balance_ratio}x**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Chapter Outline Architect", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_section_altitude_and_redundancy_guard(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    findings: List[Dict[str, Any]] = []

    # 1. Cross-chapter repeated 8-word shingles (copy-paste redundancy)
    shingle_owner: Dict[str, str] = {}
    repeated_pairs: List[str] = []
    seen_pairs: set = set()
    methods_results_leaks: List[str] = []
    dense_recitations: List[str] = []

    for ch in chapters:
        title = str(ch.get("title", "Chapter"))
        txt = str(ch.get("text", "") or "")
        toks = [w.lower() for w in _WORD_RE.findall(txt)]
        for i in range(0, max(0, len(toks) - 7)):
            sh = " ".join(toks[i : i + 8])
            prev = shingle_owner.get(sh)
            if prev is None:
                shingle_owner[sh] = title
            elif prev != title:
                pair_key = (prev, title)
                if pair_key not in seen_pairs:
                    seen_pairs.add(pair_key)
                    repeated_pairs.append(f"`{prev}` <-> `{title}` (\"{sh[:55]}...\")")

        # 2. Methods-section Results leak check
        if re.search(r"\bmethods?\b|\bmethodology\b", title, re.IGNORECASE):
            for sent in _split_sentences(txt):
                if re.search(r"\b(?:achieved|outperformed|yielded\s+\d|p\s*[<=>]\s*0?\.\d+|sensitivity\s+of\s+\d)", sent, re.IGNORECASE):
                    methods_results_leaks.append(f"{title}: \"{sent[:85]}\"")

        # 3. Table triple-recitation (sentences packing >=4 numeric tokens alongside a table/Table mention)
        has_tab_cue = bool(re.search(r"\bTable\s+\d|\\begin\{tabular", txt, re.IGNORECASE))
        if has_tab_cue:
            for sent in _split_sentences(txt):
                nums = re.findall(r"\b\d+(?:\.\d+)?%?", sent)
                if len(nums) >= 5:
                    dense_recitations.append(f"{title} ({len(nums)} numbers): \"{sent[:85]}\"")

    if repeated_pairs:
        findings.append({
            "severity": "warn",
            "category": "cross_section_redundancy",
            "message": f"Verbatim 8+ word repetition across {len(repeated_pairs)} chapter pair(s), e.g. {repeated_pairs[0]}.",
        })
    if methods_results_leaks:
        findings.append({
            "severity": "warn",
            "category": "results_in_methods_leak",
            "message": f"{len(methods_results_leaks)} empirical outcome statement(s) inside Methods section(s): {methods_results_leaks[0]}.",
        })
    if dense_recitations:
        findings.append({
            "severity": "info",
            "category": "table_triple_recitation",
            "message": f"{len(dense_recitations)} prose sentence(s) recite 5+ numbers beside a table; cite anchor numbers and defer lookup to the table.",
        })

    metrics = {
        "chapters_scanned": len(chapters),
        "repeated_shingle_pairs": len(repeated_pairs),
        "methods_results_leaks": len(methods_results_leaks),
        "dense_numeric_recitations": len(dense_recitations),
    }
    stats = [
        f"Chapters: **{len(chapters)}** | Cross-section duplicate pairs: **{len(repeated_pairs)}** | Results-in-Methods leaks: **{len(methods_results_leaks)}** | Numeric recitations: **{len(dense_recitations)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Section Altitude & Non-Redundancy Guard", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_acronym_and_nomenclature_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, full_text, _chapters = _select_target_prose(bundle, prefer_active=False)
    findings: List[Dict[str, Any]] = []

    def_occurrences: Dict[str, List[Tuple[int, str]]] = {}
    for m in _ACRONYM_DEF_RE.finditer(full_text):
        acr = m.group(1)
        expansion = re.sub(r"\s+", " ", m.group(0).split("(")[0]).strip()
        tail_words = " ".join(expansion.split()[-max(2, len(acr) + 1):]).lower()
        def_occurrences.setdefault(acr, []).append((m.start(), tail_words))

    first_bare_pos: Dict[str, int] = {}
    for m in _ACRONYM_TOKEN_RE.finditer(full_text):
        acr = m.group(1)
        if acr in _COMMON_STANDARD_ACRONYMS:
            continue
        # Ignore the occurrence right inside `(ACR)` definition
        if m.start() > 0 and full_text[m.start() - 1] == "(":
            continue
        if acr not in first_bare_pos:
            first_bare_pos[acr] = m.start()

    undefined: List[str] = []
    used_before_def: List[str] = []
    re_expanded: List[str] = []
    colliding: List[str] = []

    for acr, pos in sorted(first_bare_pos.items()):
        defs = def_occurrences.get(acr)
        if not defs:
            undefined.append(acr)
        elif pos < defs[0][0]:
            used_before_def.append(acr)

    for acr, defs in sorted(def_occurrences.items()):
        if len(defs) > 1:
            re_expanded.append(acr)
            unique_exp = {exp.split()[-1] for _, exp in defs if exp}
            if len(unique_exp) > 1:
                colliding.append(acr)

    low_corpus = full_text.lower()
    nomen_pairs = [
        ("exome sequencing", "whole-exome sequencing"),
        ("dataset", "data set"),
        ("workflow", "work-flow"),
        ("microarray", "micro-array"),
        ("crossover", "cross-over"),
        ("baseline", "base-line"),
    ]
    nomen_variants = [f"`{a}` vs `{b}`" for a, b in nomen_pairs if a in low_corpus and b in low_corpus]

    if undefined:
        findings.append({
            "severity": "warn",
            "category": "undefined_acronym",
            "message": f"{len(undefined)} acronym(s) never defined: {', '.join(f'`{a}`' for a in undefined[:8])}.",
        })
    if used_before_def:
        findings.append({
            "severity": "warn",
            "category": "used_before_definition",
            "message": f"Acronym(s) used before first `Full Term (ACR)` expansion: {', '.join(f'`{a}`' for a in used_before_def[:6])}.",
        })
    if re_expanded:
        findings.append({
            "severity": "info",
            "category": "re_expanded_acronym",
            "message": f"Acronym(s) expanded more than once: {', '.join(f'`{a}`' for a in re_expanded[:6])}.",
        })
    if colliding:
        findings.append({
            "severity": "error",
            "category": "colliding_acronym",
            "message": f"Acronym(s) mapped to conflicting expansions: {', '.join(f'`{a}`' for a in colliding[:5])}.",
        })
    if nomen_variants:
        findings.append({
            "severity": "info",
            "category": "nomenclature_drift",
            "message": f"Mixed nomenclature variants: {', '.join(nomen_variants[:5])}.",
        })

    metrics = {
        "defined_acronyms": sorted(def_occurrences.keys()),
        "undefined_acronyms": undefined,
        "used_before_definition": used_before_def,
        "re_expanded_acronyms": re_expanded,
        "colliding_acronyms": colliding,
        "nomenclature_variants": nomen_variants,
    }
    stats = [
        f"Defined: **{len(def_occurrences)}** | Undefined: **{len(undefined)}** | Used before def: **{len(used_before_def)}** | Re-expanded: **{len(re_expanded)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Acronym & Nomenclature Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ------------------------------------------------------------------------------
# Suite C — 24 December 2026 AI Watermarks, C2PA v2.5 Provenance & Forensics
# ------------------------------------------------------------------------------

FORENSICS_KNOWLEDGE_BASELINE_DATE: str = "2026-12-24"
FORENSICS_TEMPORAL_VALIDITY_NOTICE: str = (
    "Forensic baseline valid as of 24 December 2026 — AI generation, watermarking, "
    "and detection evolve rapidly; recalibrate thresholds locally and verify emerging standards."
)

PROVENANCE_ASYMMETRIES: Tuple[str, ...] = (
    (
        "Absence of an active mark NEVER proves human origin "
        "(unwatermarked models, local open-weight generators, pre-adoption releases, "
        "or social-platform metadata stripping routinely leave no readable signal)."
    ),
    (
        "Presence of a text watermark indicates model processing "
        "(e.g., proofreading, translation, or summarisation), NOT sole AI authorship."
    ),
    (
        "Production text watermarks (Google Gemini SynthID-Text, Anthropic Claude global "
        "watermark, OpenAI textGrain KL-OT) are key-gated statistical token-sampling signals — "
        "they do NOT insert invisible Unicode characters and cannot be verified without the "
        "provider's private key."
    ),
)

HUMANISER_NON_EVASION_DISCLAIMER: str = (
    "Editorial clarity and human readability rewrite only — improves natural voice, "
    "conciseness, and regional spelling while preserving verified facts, and NEVER claims "
    "to defeat or remove key-gated statistical text watermarks (SynthID-Text, Claude global "
    "watermark, or OpenAI textGrain)."
)

FAIRNESS_AND_BOUNDS_METADATA: Dict[str, Any] = {
    "knowledge_baseline_date": FORENSICS_KNOWLEDGE_BASELINE_DATE,
    "temporal_validity_notice": FORENSICS_TEMPORAL_VALIDITY_NOTICE,
    "demographic_writer_disparity": {
        "citation": "Liang et al. (2023, Patterns)",
        "affected_groups": [
            "EFL/ESL (non-native English) writers",
            "neurodivergent writers",
            "formal, technical, legal, and canonical-register human authors",
        ],
        "summary": (
            "Predictable lexical and syntactic patterns overlap with LLM distributions, "
            "yielding structurally elevated false-positive rates for EFL/ESL, neurodivergent, "
            "and formal/technical human writers."
        ),
    },
    "heterogeneous_writer_bound": {
        "citation": "Garland (March 2026, arXiv:2603.20254)",
        "formula": "beta(phi) <= alpha_0 + delta*",
        "subgroup_fpr_floor": "FPR_G(phi) >= beta(phi) - TV(P_G, Q)",
        "worked_example": (
            "With nearest human writer at delta* = 0.05 and per-writer FPR cap alpha_0 = 0.01, "
            "no text-only detector can exceed 6% true-positive power."
        ),
    },
    "total_variation_bound": {
        "citation": "Sadasivan et al. (TMLR 2025); Chakraborty et al. (ICML 2024)",
        "single_sample_bound": "AUROC(D) <= 0.5 + TV(M, H) - 0.5 * TV(M, H)^2",
        "short_passage_instability": (
            "When TV(M, H) < 0.2 on short passages, single-sample AUROC collapses below 0.7; "
            "reliable separation scales quadratically in sample length (Chakraborty et al., ICML 2024; "
            "UChicago BFI, Aug 2025)."
        ),
    },
    "base_rate_fallacy": {
        "citation": "Jisc (2025); December 2026 repeat-flag clustering simulation",
        "institutional_scale": (
            "At 1% FPR across 480,000 annual submissions (20,000 students x 8 modules x 3 assessments), "
            "4,800 honest human submissions are falsely flagged every year."
        ),
        "repeat_flag_clustering": (
            "If 12% of predictable honest writers face a 7% individual FPR, they incur a 69.5% chance "
            "of false flags across 20 essays and absorb 97.8% of all repeat false flags."
        ),
    },
}

FIVE_STEP_VERIFICATION_PLAYBOOK: Tuple[Dict[str, Any], ...] = (
    {
        "step": 1,
        "title": "Acquire Earliest Original File & Run Active Provenance Checks First",
        "guidance": (
            "Request the original upload rather than screenshots or re-encoded social copies. "
            "Probe C2PA v2.5 Content Credentials via c2patool/c2pa-python (checking Trust List "
            "validation, digitalSourceType, and full ingredient chains) and check public media "
            "verifiers (e.g., synthid.com). Record missing marks strictly as 'no provenance signal "
            "found', NEVER as 'verified human'."
        ),
    },
    {
        "step": 2,
        "title": "Isolate Provenance Rails from Passive Forensic Classifiers",
        "guidance": (
            "Compute cryptographic/watermark checks and passive neural inference on separate rails "
            "before combining decisions to prevent watermark-shortcut overfitting (RobustSora "
            "audits showed 11–14 pp accuracy drops when vendor watermarks were stripped)."
        ),
    },
    {
        "step": 3,
        "title": "Calibrate Passive Thresholds Locally & Abstain on Short or High-Risk Text",
        "guidance": (
            "Measure empirical FPR on local in-domain human samples explicitly including EFL/ESL, "
            "neurodivergent, technical, and formulaic authors before freezing thresholds. Enforce "
            "abstention below 60 words (50–100 tokens) and combine diverse detectors (e.g., "
            "calibrated DeBERTa/ModernBERT + zero-shot curvature; DeMamba + PwTF-DVD for video)."
        ),
    },
    {
        "step": 4,
        "title": "Anchor Human Review in Verifiable External Evidence & Drafting Histories",
        "guidance": (
            "Prioritise hard epistemic verification (CrossRef/OpenAlex DOI & author-title checks "
            "per Zhao et al., May 2026: 146,932 hallucinated references in 2025; leaked workflow "
            "artifacts) and timestamped creation histories (DeltaTrace snapshots, Git commit logs, "
            "Overleaf/Word 365 history). Where prose review is required, use small panels of "
            "frequent LLM users (92.7% individual / 99.7% 5-expert panel vs 52–57% untrained) and "
            "discount isolated em-dashes and single buzzwords."
        ),
    },
    {
        "step": 5,
        "title": "Pair Transparent AI Governance with Realistic Detection Limits",
        "guidance": (
            "With EU AI Act Article 50 marking active since 2 August 2026 and widespread AI-assisted "
            "polishing across literature, passive detectors cannot reliably police light human-AI "
            "editing. Require explicit disclosure, preserved drafting records, and human accountability "
            "rather than treating probabilistic scores as verdicts."
        ),
    },
)

MULTIMODAL_HUMAN_AI_TRIAGE: Dict[str, Dict[str, Any]] = {
    "text": {
        "high_signal_cues": [
            "Fabricated or malformed DOIs/citations (Zhao et al., May 2026: 146,932 hallucinated refs in 2025)",
            "Leaked agent/workflow cruft (ppl-ai-file-upload, assistant preambles, orphaned raw markers)",
            "Co-occurring RLHF excess-word clusters (>=2 lemmas) + negative parallelism + flat register",
            "DeltaTrace / Git / Overleaf / Word 365 timestamped drafting-history continuity",
        ],
        "noisy_false_positive_cues": [
            "Isolated em-dashes (historical 2022–Sep 2026 indicator; Nov 2026 audit: 13.5% human vs 1.3% LLM)",
            "Single isolated buzzwords like 'delve' or 'crucial' (31% of expert human false positives, Russell et al. ACL 2025)",
            "Formal/technical tone or clean EFL/ESL academic grammar (Liang et al. 2023)",
        ],
        "human_accuracy": "52%–57% untrained (near chance); 92.7% individual / 99.7% 5-expert panel for frequent LLM writers (Russell et al. ACL 2025)",
    },
    "image": {
        "high_signal_cues": [
            "C2PA v2.5 Content Credentials (caBX / APP11 / JUMBF) and SynthID-Image verification",
            "Optical/shadow physics breaks, garbled background text/signage, anatomical continuity errors",
            "High-frequency upsampling spectra & multi-generator ViT screening (Community Forensics, UnivFD, SAFE)",
        ],
        "noisy_false_positive_cues": [
            "AI hyperrealism trap (Miller et al. Psych Sci 2023; Nightingale & Farid PNAS 2022): hyper-average synthetic faces are judged MORE real and 7.7% more trustworthy than genuine photos, with Dunning-Kruger overconfidence",
        ],
        "human_accuracy": "48.2% untrained on StyleGAN2 faces (59.0% trained); 58.0%–58.4% meta-analytic across GAN+diffusion",
    },
    "video": {
        "high_signal_cues": [
            "C2PA v2.5 ISO BMFF uuid/jumb manifests & isolated provenance rails (avoiding RobustSora 11–14 pp watermark shortcut)",
            "Multi-second (>10 s) object permanence failures, gravity/balance violations, impossible reflections, lip-sync drift",
            "Spatio-temporal encoders (DeMamba) paired with per-pixel temporal-frequency heatmaps (PwTF-DVD)",
        ],
        "noisy_false_positive_cues": [
            "Smooth camera motion or clean studio lighting in short (<10 s) Sora 2 / Veo 3 / Runway Gen-4 clips",
        ],
        "human_accuracy": "51% unprimed on DFDC; 57.3% meta-analytic fake recall (63.3% total); 74%–86% aggregated crowd wisdom (Groh et al. PNAS 2022)",
    },
    "audio": {
        "high_signal_cues": [
            "Active Meta AudioSeal localized waveform watermark (1/16,000 s sample-level localisation, 16-bit payload)",
            "Passive SSL + graph-attention anti-spoofing (W2V2-AASIST / XLS-R + AASIST on ASVspoof 5 codecs)",
            "Flat emotional prosody under high-stakes context, unnatural breath cadence, neural vocoder aliasing",
        ],
        "noisy_false_positive_cues": [
            "Liar's dividend (2026 1,768-listener study, arXiv:2605.26136): genuine human audio accuracy fell from 72.7% (2021) to 64.1% (2026) as skepticism leads listeners to mislabel authentic recordings as fake",
        ],
        "human_accuracy": "71.2%–73% overall deepfake speech, dropping to 61.3%–65.9% on modern AR-LM/commercial TTS",
    },
}

OPENSOURCE_FORENSICS_DIRECTORY: Tuple[Dict[str, Any], ...] = (
    # Active Provenance & Watermarking Toolkits
    {"name": "c2pa-rs", "repo": "contentauth/c2pa-rs (c2pa-python, c2patool)", "modality": "multimodal", "layer": "active_provenance", "license": "MIT OR Apache-2.0", "commercial_safe": True, "notes": "Production C2PA v2.5 Content Credentials signing, JUMBF parsing, and Trust List validation."},
    {"name": "SynthID-Text", "repo": "google-deepmind/synthid-text", "modality": "text", "layer": "active_watermark", "license": "Apache-2.0", "commercial_safe": True, "notes": "Tournament sampling reference code (production Gemini/Claude keys remain private); prefer Bayesian detector over Mean Score (Omidi et al., Mar 2026)."},
    {"name": "textGrain", "repo": "openai/textgrain", "modality": "text", "layer": "active_watermark", "license": "Apache-2.0", "commercial_safe": True, "notes": "KL-regularized Optimal Transport reference Python implementation (8 Dec 2026); does NOT include OpenAI's private ChatGPT 32-byte key."},
    {"name": "MarkLLM", "repo": "THU-BPM/MarkLLM", "modality": "text", "layer": "active_watermark", "license": "Apache-2.0", "commercial_safe": True, "notes": "Unified LLM watermarking evaluation & attack suite (KGW, SWEET, SIR, EXP-Edit, SynthID-Text, SemStamp)."},
    {"name": "AudioSeal", "repo": "facebookresearch/audioseal", "modality": "audio", "layer": "active_watermark", "license": "MIT", "commercial_safe": True, "notes": "Localized 1/16,000 s speech watermarking + 16-bit attribution + streaming v0.2 (MIT code & weights)."},
    {"name": "VideoSeal / PixelSeal", "repo": "facebookresearch/videoseal", "modality": "image_video", "layer": "active_watermark", "license": "MIT", "commercial_safe": True, "notes": "256-bit (VideoSeal v1.0, PixelSeal) & 1,024-bit (ChunkySeal) invisible image/video watermarking (MIT code & weights)."},
    # Passive Text Detectors
    {"name": "Desklib DeBERTa-v3-large", "repo": "desklib/ai-text-detector-v1.01", "modality": "text", "layer": "passive_detector", "license": "MIT", "commercial_safe": True, "notes": "435M DeBERTa-v3-large trained on RAID; CPU/entry-GPU friendly; English-only; calibrate locally."},
    {"name": "Tylo", "repo": "TyloTechnology/ai-text-detector", "modality": "text", "layer": "passive_detector", "license": "Apache-2.0 (code; verify upstream weights)", "commercial_safe": True, "notes": "Offline CPU CLI Platt-calibrated ensemble (Desklib DeBERTa-v3-large + ModernBERT-large, zero telemetry)."},
    {"name": "Binoculars", "repo": "ahans30/Binoculars", "modality": "text", "layer": "passive_detector", "license": "BSD-3-Clause (README notes academic use — verify commercial terms)", "commercial_safe": False, "notes": "Zero-shot Falcon-7B observer/performer cross-perplexity ratio; degrades under paraphrasing, homoglyphs, and non-English text."},
    {"name": "Fast-DetectGPT", "repo": "baoguangsheng/fast-detect-gpt", "modality": "text", "layer": "passive_detector", "license": "MIT (code)", "commercial_safe": True, "notes": "Single-pass conditional probability curvature (340x faster than DetectGPT; Jan 2026 Llama3-8B pair); vulnerable to adversarial paraphrasing."},
    {"name": "RADAR", "repo": "IBM/RADAR", "modality": "text", "layer": "passive_detector", "license": "Apache-2.0 (code)", "commercial_safe": True, "notes": "Adversarially co-trained RoBERTa detector hardened against paraphrasing; lightweight encoder inference."},
    {"name": "DeTeCtive / DETree", "repo": "heyongxin233/DeTeCtive & DETree", "modality": "text", "layer": "passive_detector", "license": "MIT (DETree; verify DeTeCtive upstream)", "commercial_safe": True, "notes": "Contrastive author-style FAISS kNN retrieval with Training-Free Incremental Adaptation; DETree targets mixed human-AI text."},
    {"name": "ModernBERT", "repo": "rasbt/ai-text-detector-modernbert", "modality": "text", "layer": "passive_detector", "license": "Apache-2.0", "commercial_safe": True, "notes": "Native 8,192-token temperature-calibrated ModernBERT detector; requires local domain threshold calibration."},
    {"name": "GigaCheck", "repo": "ai-forever/gigacheck", "modality": "text", "layer": "passive_detector", "license": "Apache-2.0", "commercial_safe": True, "notes": "Span-level DN-DAB-DETR detector localising character-level AI intervals inside mixed human-AI drafts."},
    # Passive Image / Video / Audio Detectors
    {"name": "Community Forensics", "repo": "OwensLab/commfor-model-384", "modality": "image", "layer": "passive_detector", "license": "MIT", "commercial_safe": True, "notes": "ViT-S/16-384 trained across ~4,800 generative models (87.3 MB); top open zero-shot image baseline (Feb 2026)."},
    {"name": "UnivFD", "repo": "WisconsinAIVision/UniversalFakeDetect", "modality": "image", "layer": "passive_detector", "license": "MIT", "commercial_safe": True, "notes": "Frozen CLIP ViT-L/14 linear/kNN probe; fast cross-family baseline (weaker on Flux Dev / Midjourney v7)."},
    {"name": "DeMamba", "repo": "chenhaoxing/DeMamba", "modality": "video", "layer": "passive_detector", "license": "Apache-2.0", "commercial_safe": True, "notes": "Bidirectional spatio-temporal Mamba trained on 1M-video GenVideo (AUC 0.989 VidProM, 0.992 DeCoF_T2V)."},
    {"name": "W2V2-AASIST", "repo": "TakHemlata/SSL_Anti-spoofing", "modality": "audio", "layer": "passive_detector", "license": "MIT", "commercial_safe": True, "notes": "317.8M self-supervised XLS-R (Wav2Vec 2.0) + AASIST + RawBoost; leads ASVspoof 5 open-condition anti-spoofing."},
    # Explicit Non-Commercial Licence Warnings
    {"name": "TruFor", "repo": "grip-unina/TruFor", "modality": "image", "layer": "passive_detector", "license": "Non-profit / informational only (GRIP-UNINA) — NON-COMMERCIAL WARNING", "commercial_safe": False, "notes": "RGB + Noiseprint++ forgery localisation; strictly prohibited for commercial deployment."},
    {"name": "Stable Signature", "repo": "facebookresearch/stable_signature", "modality": "image", "layer": "active_watermark", "license": "CC-BY-NC — NON-COMMERCIAL WARNING", "commercial_safe": False, "notes": "48-bit LDM VAE decoder watermarking; non-commercial licence restricts commercial redistribution."},
    {"name": "DeepfakeBench", "repo": "SCLBD/DeepfakeBench", "modality": "video", "layer": "passive_detector", "license": "CC BY-NC 4.0 (weights) — NON-COMMERCIAL WARNING", "commercial_safe": False, "notes": "36-model facial manipulation benchmark harness; non-commercial weights restricted to research."},
)

# C2PA JUMBF Superbox UUID (ISO/IEC 19566-5: d8fec3d6-1b0e-483c-9297-5828877ec481)
_C2PA_JUMBF_UUID = bytes.fromhex("d8fec3d61b0e483c92975828877ec481")
_C2PA_MAX_SCAN_BYTES_DEFAULT = 8 * 1024 * 1024  # 8 MiB strict read-only cap


def probe_c2pa_provenance(
    path_or_bytes: Union[str, os.PathLike, bytes, bytearray, memoryview],
    *,
    filename: Optional[str] = None,
    max_bytes: int = _C2PA_MAX_SCAN_BYTES_DEFAULT,
) -> Dict[str, Any]:
    """
    Pure-stdlib, zero-dependency, read-only offline Layer 1 C2PA v2.5 Content
    Credentials byte probe (bounded scan, zero ReDoS).

    Inspects PNG (`caBX`), JPEG (`APP11` 0xFF 0xEB + `JP`/`c2pa`), ISO BMFF
    (`uuid`/`jumb` boxes), PDF (`/C2PA` / embedded JUMBF), HTML/Markdown/YAML
    embedded C2PA markers (C2PA v2.4+), and `<file>.c2pa` sidecar files for
    `c2pa.actions`, `c2pa.ingredient`, `c2pa.hash.data`, `c2pa.soft-binding`,
    `digitalSourceType` (`trainedAlgorithmicMedia`,
    `compositeWithTrainedAlgorithmicMedia`, `digitalCapture`), and
    `ML-DSA`/COSE/X.509/RFC3161 cryptographic indicators.
    """
    cap = max(1024, min(int(max_bytes), 32 * 1024 * 1024))
    source_label = filename or "<bytes>"
    sidecar_checked = False
    sidecar_path: Optional[str] = None
    sidecar_found = False
    sidecar_bytes = b""
    truncated = False
    ext = ""

    if isinstance(path_or_bytes, (bytes, bytearray, memoryview)):
        if len(path_or_bytes) > cap:
            truncated = True
            data = bytes(path_or_bytes[:cap])
        else:
            data = bytes(path_or_bytes)
        if filename:
            ext = os.path.splitext(str(filename))[1].lower()
    else:
        path_str = os.fspath(path_or_bytes)
        source_label = str(path_str)
        if "\x00" in source_label:
            raise ValueError("Null byte blocked in asset path for C2PA probe.")
        ext = os.path.splitext(source_label)[1].lower()
        if os.path.islink(path_str):
            raise ValueError(f"Refused symlink asset path for C2PA probe: {path_str}")
        if not os.path.isfile(path_str):
            raise FileNotFoundError(f"Asset file not found for C2PA probe: {path_str}")
        with open(path_str, "rb") as fh:
            chunk = fh.read(cap + 1)
        if len(chunk) > cap:
            truncated = True
            data = chunk[:cap]
        else:
            data = chunk
        sidecar_checked = True
        if ext != ".c2pa":
            candidate_sidecar = path_str + ".c2pa"
            if os.path.isfile(candidate_sidecar) and not os.path.islink(candidate_sidecar):
                real_asset_dir = os.path.dirname(os.path.realpath(path_str))
                real_sidecar_dir = os.path.dirname(os.path.realpath(candidate_sidecar))
                if real_asset_dir == real_sidecar_dir:
                    sidecar_found = True
                    sidecar_path = candidate_sidecar
                    with open(candidate_sidecar, "rb") as sfh:
                        s_chunk = sfh.read(cap + 1)
                    if len(s_chunk) > cap:
                        truncated = True
                        sidecar_bytes = s_chunk[:cap]
                    else:
                        sidecar_bytes = s_chunk

    markers: List[str] = []
    candidate_blobs: List[bytes] = []
    container_format = "unknown"
    n = len(data)

    def _add_marker(tag: str) -> None:
        if tag not in markers:
            markers.append(tag)

    # 1. PNG (`caBX` chunk + textual C2PA chunks)
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        container_format = "png"
        pos = 8
        steps = 0
        iend_reached = False
        while pos + 12 <= n and steps < 50_000:
            steps += 1
            chunk_len = struct.unpack(">I", data[pos : pos + 4])[0]
            chunk_type = data[pos + 4 : pos + 8]
            payload_start = pos + 8
            payload_end = min(n, payload_start + chunk_len)
            payload = data[payload_start:payload_end]
            if chunk_type == b"caBX":
                _add_marker("png:caBX")
                candidate_blobs.append(payload)
            elif chunk_type in (b"iTXt", b"tEXt", b"zTXt"):
                low_p = payload.lower()
                if b"c2pa" in low_p or b"jumb" in low_p:
                    _add_marker("png:text_c2pa")
                    candidate_blobs.append(payload)
            if chunk_type == b"IEND":
                iend_reached = True
                break
            next_pos = payload_start + chunk_len + 4
            if next_pos <= pos or next_pos > n:
                break
            pos = next_pos
        if not markers and not iend_reached and b"caBX" in data:
            _add_marker("png:caBX")
            candidate_blobs.append(data)

    # 2. JPEG (`APP11` 0xFF 0xEB + `JP` / `c2pa` / `jumb`)
    elif data.startswith(b"\xff\xd8"):
        container_format = "jpeg"
        pos = 2
        steps = 0
        eoi_or_sos_reached = False
        while pos + 2 <= n and steps < 50_000:
            steps += 1
            if data[pos] != 0xFF:
                pos += 1
                continue
            while pos < n and data[pos] == 0xFF:
                pos += 1
            if pos >= n:
                break
            marker = data[pos]
            pos += 1
            if marker in (0xD9, 0xDA):  # EOI / SOS
                eoi_or_sos_reached = True
                break
            if marker == 0x01 or (0xD0 <= marker <= 0xD8):
                continue
            if pos + 2 > n:
                break
            seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
            pos += 2
            if seg_len < 2:
                break
            seg_end = min(n, pos + seg_len - 2)
            seg_data = data[pos:seg_end]
            if marker == 0xEB:  # APP11
                low_s = seg_data.lower()
                if seg_data.startswith(b"JP"):
                    _add_marker("jpeg:APP11_JP")
                    candidate_blobs.append(seg_data)
                if b"c2pa" in low_s or b"jumb" in low_s or _C2PA_JUMBF_UUID in seg_data:
                    _add_marker("jpeg:APP11_c2pa")
                    if seg_data not in candidate_blobs:
                        candidate_blobs.append(seg_data)
            pos = seg_end
        if not markers and not eoi_or_sos_reached:
            idx_eb = data.find(b"\xff\xeb")
            if idx_eb != -1:
                tail = data[idx_eb : min(n, idx_eb + 65536)]
                low_t = tail.lower()
                if b"jp" in low_t[:16] and (b"c2pa" in low_t or b"jumb" in low_t):
                    _add_marker("jpeg:APP11_JP")
                    _add_marker("jpeg:APP11_c2pa")
                    candidate_blobs.append(tail)

    # 3. ISO BMFF (MP4/MOV/HEIF/AVIF/JXL/M4A) `uuid` / `jumb` boxes
    elif (n >= 12 and data[4:8] in (b"ftyp", b"jP  ", b"uuid", b"jumb", b"moov", b"meta")) or ext in (
        ".mp4", ".mov", ".m4a", ".heif", ".heic", ".avif", ".jxl", ".webp",
    ):
        container_format = "isobmff"
        total_box_steps = [0]
        overflow_box_seen = [False]

        def _scan_bmff_range(start_off: int, end_off: int, depth: int) -> None:
            if depth > 3:
                return
            p = start_off
            while p + 8 <= end_off and total_box_steps[0] < 10_000:
                total_box_steps[0] += 1
                sz = struct.unpack(">I", data[p : p + 4])[0]
                btype = data[p + 4 : p + 8]
                hdr = 8
                if sz == 1:
                    if p + 16 > end_off:
                        break
                    sz = struct.unpack(">Q", data[p + 8 : p + 16])[0]
                    hdr = 16
                    if p + sz > end_off:
                        overflow_box_seen[0] = True
                elif sz == 0:
                    sz = end_off - p
                if sz < hdr:
                    break
                b_end = min(end_off, p + sz)
                body = data[p + hdr : b_end]
                if btype == b"uuid":
                    low_b = body.lower()
                    if body.startswith(_C2PA_JUMBF_UUID) or b"c2pa" in low_b or b"jumb" in low_b:
                        _add_marker("isobmff:uuid_jumb")
                        candidate_blobs.append(body)
                elif btype == b"jumb":
                    _add_marker("isobmff:jumb")
                    candidate_blobs.append(body)
                elif btype in (b"moov", b"udta", b"meta", b"ilst"):
                    inner_start = p + hdr + (4 if btype == b"meta" else 0)
                    if inner_start < b_end:
                        _scan_bmff_range(inner_start, b_end, depth + 1)
                if b_end <= p:
                    break
                p = b_end

        _scan_bmff_range(0, n, 0)
        if not markers and not overflow_box_seen[0]:
            low_d = data.lower()
            if _C2PA_JUMBF_UUID in data or (b"jumb" in low_d and b"c2pa" in low_d):
                _add_marker("isobmff:jumb")
                candidate_blobs.append(data)

    # 4. PDF embedded C2PA / JUMBF markers
    elif data.startswith(b"%PDF-") or ext == ".pdf":
        container_format = "pdf"
        low_d = data.lower()
        if any(tok in low_d for tok in (b"/c2pa", b"c2pa.manifest", b"c2pa.actions", b"c2pa.claim", b"application/c2pa", b"c2pa_manifest")) or (b"jumb" in low_d and b"c2pa" in low_d):
            _add_marker("pdf:c2pa_marker")
            candidate_blobs.append(data)

    # 5. Direct `.c2pa` sidecar file
    elif ext == ".c2pa":
        container_format = "c2pa_sidecar"
        low_d = data.lower()
        if b"jumb" in low_d or b"c2pa" in low_d or _C2PA_JUMBF_UUID in data:
            _add_marker("sidecar:.c2pa")
            candidate_blobs.append(data)

    # 6. HTML / Markdown / YAML / JSON / Source Code (C2PA v2.4+)
    else:
        if ext in (".html", ".htm"):
            container_format = "html"
        elif ext in (".md", ".markdown"):
            container_format = "markdown"
        elif ext in (".yaml", ".yml"):
            container_format = "yaml"
        elif ext in (".json", ".txt", ".tex", ".py", ".js", ".ts"):
            container_format = "text_markup"
        else:
            sample_head = data[:512].lstrip()
            if sample_head.lower().startswith((b"<!doctype html", b"<html")):
                container_format = "html"
            elif sample_head.startswith(b"---") or b"c2pa_manifest:" in sample_head.lower():
                container_format = "yaml"
            elif all(b < 128 or b >= 0xC2 for b in sample_head[:64]):
                container_format = "text_markup"
        low_d = data.lower()
        structural_text_tokens = (
            b"<!-- c2pa:",
            b"c2pa-manifest",
            b"c2pa_manifest",
            b"c2pa.manifest",
            b"c2pa.actions",
            b"c2pa.ingredient",
            b"c2pa.hash.data",
            b"c2pa.soft-binding",
            b"c2pa.claim",
            b'name="c2pa"',
            b"name='c2pa'",
            b"urn:c2pa:",
        )
        if any(tok in low_d for tok in structural_text_tokens) or (b"jumb" in low_d and b"c2pa" in low_d):
            _add_marker(f"{container_format}:c2pa_marker")
            candidate_blobs.append(data)

    # 7. Sidecar `<file>.c2pa` companion inspection
    if sidecar_found and sidecar_bytes:
        low_s = sidecar_bytes.lower()
        if b"jumb" in low_s or b"c2pa" in low_s or _C2PA_JUMBF_UUID in sidecar_bytes:
            _add_marker("sidecar:.c2pa")
            candidate_blobs.append(sidecar_bytes)

    scan_blob = b"\n".join(candidate_blobs) if candidate_blobs else b""
    scan_low = scan_blob.lower()

    if scan_blob and (b"jumb" in scan_low or _C2PA_JUMBF_UUID in scan_blob):
        _add_marker("jumbf:jumb")

    # Bounded O(N) literal search for assertions, digitalSourceType, and crypto indicators
    assertions: List[str] = []
    for label, probes in (
        ("c2pa.actions", (b"c2pa.actions.v2", b"c2pa.actions")),
        ("c2pa.ingredient", (b"c2pa.ingredient.v3", b"c2pa.ingredient.v2", b"c2pa.ingredient")),
        ("c2pa.hash.data", (b"c2pa.hash.data", b"c2pa.hash.bmff")),
        ("c2pa.soft-binding", (b"c2pa.soft-binding", b"c2pa.soft_binding")),
        ("c2pa.claim", (b"c2pa.claim.v2", b"c2pa.claim")),
        ("c2pa.signature", (b"c2pa.signature",)),
    ):
        if any(p in scan_low for p in probes):
            assertions.append(label)

    digital_source_types: List[str] = []
    for dst_label in (
        "trainedAlgorithmicMedia",
        "compositeWithTrainedAlgorithmicMedia",
        "digitalCapture",
        "algorithmicMedia",
        "compositeSynthetic",
    ):
        if dst_label.lower().encode("ascii") in scan_low:
            digital_source_types.append(dst_label)
    has_digital_source_type_field = (b"digitalsourcetype" in scan_low) or bool(digital_source_types)

    crypto_indicators: List[str] = []
    for clabel, cprobes in (
        ("ML-DSA", (b"ml-dsa-44", b"ml-dsa-65", b"ml-dsa-87", b"ml-dsa", b"ml_dsa", b"mldsa", b"fips 204", b"fips204")),
        ("COSE", (b"cose_sign1", b"cose", b"es256", b"es384", b"es512", b"ps256", b"ed25519")),
        ("X.509", (b"x5chain", b"x5c", b"x.509", b"x509", b"begin certificate", b"\x06\x03\x55\x04\x03")),
        ("RFC3161", (b"sigtst", b"tsttokens", b"rfc3161", b"rfc 3161")),
    ):
        if any(p in scan_low for p in cprobes):
            crypto_indicators.append(clabel)

    c2pa_detected = bool(markers or assertions)
    status = "c2pa_manifest_markers_found" if c2pa_detected else "no_provenance_signal_found"
    status_note = (
        "C2PA v2.5 / JUMBF structural markers detected offline. Run full cryptographic "
        "COSE/X.509/ML-DSA trust-chain validation against the C2PA Trust List using "
        "`c2patool` or `c2pa-python`."
        if c2pa_detected
        else (
            "No provenance signal found. Per Provenance Asymmetry #1, absence of an active "
            "C2PA manifest NEVER proves human origin."
        )
    )

    return {
        "ok": True,
        "knowledge_baseline_date": FORENSICS_KNOWLEDGE_BASELINE_DATE,
        "temporal_validity_notice": FORENSICS_TEMPORAL_VALIDITY_NOTICE,
        "c2pa_spec_baseline": "C2PA v2.5 (October 2026)",
        "source": source_label,
        "container_format": container_format,
        "bytes_inspected": n + len(sidecar_bytes),
        "truncated": truncated,
        "c2pa_detected": c2pa_detected,
        "status": status,
        "status_note": status_note,
        "markers": markers,
        "sidecar_checked": sidecar_checked,
        "sidecar_path": sidecar_path,
        "sidecar_found": sidecar_found,
        "assertions": assertions,
        "has_digital_source_type_field": has_digital_source_type_field,
        "digital_source_types": digital_source_types,
        "crypto_indicators": crypto_indicators,
        "cryptographic_signature_verified": False,
        "recommended_full_validators": ["c2patool", "c2pa-python", "c2pa-rs"],
        "provenance_asymmetries": list(PROVENANCE_ASYMMETRIES),
    }


# Layer 2 Unicode obfuscation hygiene codepoints (NOT SynthID-Text / Claude / textGrain!)
_INVISIBLE_WATERMARK_CHARS: Dict[str, Tuple[str, str]] = {
    "\u200b": ("ZERO WIDTH SPACE (ZWSP)", ""),
    "\u200c": ("ZERO WIDTH NON-JOINER (ZWNJ)", ""),
    "\u200d": ("ZERO WIDTH JOINER (ZWJ)", ""),
    "\u2060": ("WORD JOINER", ""),
    "\u00ad": ("SOFT HYPHEN", ""),
    "\u202f": ("NARROW NO-BREAK SPACE", " "),
    "\ufeff": ("ZERO WIDTH NO-BREAK SPACE (STRAY BOM)", ""),
}

# Cyrillic & Greek confusable lookalikes frequently smuggled inside Latin words
_HOMOGLYPH_TO_LATIN: Dict[str, Tuple[str, str]] = {
    # Cyrillic
    "\u0430": ("a", "CYRILLIC SMALL LETTER A"),
    "\u0410": ("A", "CYRILLIC CAPITAL LETTER A"),
    "\u0435": ("e", "CYRILLIC SMALL LETTER IE"),
    "\u0415": ("E", "CYRILLIC CAPITAL LETTER IE"),
    "\u043e": ("o", "CYRILLIC SMALL LETTER O"),
    "\u041e": ("O", "CYRILLIC CAPITAL LETTER O"),
    "\u0440": ("p", "CYRILLIC SMALL LETTER ER"),
    "\u0420": ("P", "CYRILLIC CAPITAL LETTER ER"),
    "\u0441": ("c", "CYRILLIC SMALL LETTER ES"),
    "\u0421": ("C", "CYRILLIC CAPITAL LETTER ES"),
    "\u0445": ("x", "CYRILLIC SMALL LETTER HA"),
    "\u0425": ("X", "CYRILLIC CAPITAL LETTER HA"),
    "\u0443": ("y", "CYRILLIC SMALL LETTER U"),
    "\u0422": ("T", "CYRILLIC CAPITAL LETTER TE"),
    "\u041c": ("M", "CYRILLIC CAPITAL LETTER EM"),
    "\u041d": ("H", "CYRILLIC CAPITAL LETTER EN"),
    "\u041a": ("K", "CYRILLIC CAPITAL LETTER KA"),
    "\u0412": ("B", "CYRILLIC CAPITAL LETTER VE"),
    "\u0456": ("i", "CYRILLIC SMALL LETTER BYELORUSSIAN-UKRAINIAN I"),
    "\u0455": ("s", "CYRILLIC SMALL LETTER DZE"),
    "\u0458": ("j", "CYRILLIC SMALL LETTER JE"),
    # Greek
    "\u03bf": ("o", "GREEK SMALL LETTER OMICRON"),
    "\u039f": ("O", "GREEK CAPITAL LETTER OMICRON"),
    "\u0391": ("A", "GREEK CAPITAL LETTER ALPHA"),
    "\u0392": ("B", "GREEK CAPITAL LETTER BETA"),
    "\u0395": ("E", "GREEK CAPITAL LETTER EPSILON"),
    "\u0397": ("H", "GREEK CAPITAL LETTER ETA"),
    "\u0399": ("I", "GREEK CAPITAL LETTER IOTA"),
    "\u039a": ("K", "GREEK CAPITAL LETTER KAPPA"),
    "\u039c": ("M", "GREEK CAPITAL LETTER MU"),
    "\u039d": ("N", "GREEK CAPITAL LETTER NU"),
    "\u03a1": ("P", "GREEK CAPITAL LETTER RHO"),
    "\u03a4": ("T", "GREEK CAPITAL LETTER TAU"),
    "\u03a7": ("X", "GREEK CAPITAL LETTER CHI"),
    "\u03b1": ("a", "GREEK SMALL LETTER ALPHA"),
    "\u03b5": ("e", "GREEK SMALL LETTER EPSILON"),
    "\u03b9": ("i", "GREEK SMALL LETTER IOTA"),
    "\u03bd": ("v", "GREEK SMALL LETTER NU"),
    "\u03c1": ("p", "GREEK SMALL LETTER RHO"),
}

# RLHF Excess-Word Cluster Lemma Map (Kobak et al. Science Advances 2025; Juzek & Ward COLING 2025)
# NEVER flags a single isolated word (Russell et al. ACL 2025: 31% of expert human FPs).
_RLHF_TERM_TO_LEMMA: Dict[str, str] = {
    "delve": "delve", "delves": "delve", "delving": "delve", "delved": "delve",
    "underscore": "underscore", "underscores": "underscore", "underscoring": "underscore", "underscored": "underscore",
    "showcase": "showcase", "showcases": "showcase", "showcasing": "showcase", "showcased": "showcase",
    "meticulous": "meticulous", "meticulously": "meticulous",
    "intricate": "intricate", "intricately": "intricate",
    "commendable": "commendable", "commendably": "commendable",
    "tapestry": "tapestry", "tapestries": "tapestry",
    "pivotal": "pivotal",
    "testament": "testament",
    "multifaceted": "multifaceted",
    "nuance": "nuance", "nuanced": "nuance", "nuances": "nuance",
    "realm": "realm", "realms": "realm",
    "foster": "foster", "fosters": "foster", "fostering": "foster", "fostered": "foster",
    "leverage": "leverage", "leverages": "leverage", "leveraging": "leverage", "leveraged": "leverage",
    "holistic": "holistic", "holistically": "holistic",
    "embark": "embark", "embarks": "embark", "embarking": "embark", "embarked": "embark",
    "paramount": "paramount",
    "myriad": "myriad",
    "ever-evolving": "ever-evolving",
    "seamless": "seamless", "seamlessly": "seamless",
}

_AI_SLOP_LEXICON: Tuple[str, ...] = (
    "delve", "delves", "delving", "tapestry", "testament to", "testament",
    "pivotal", "ever-evolving", "realm", "multifaceted", "foster", "fosters",
    "fostering", "underscore", "underscores", "underscoring", "showcase",
    "showcases", "showcasing", "landscape", "meticulous", "meticulously",
    "embark", "embarks", "embarking", "leverage", "leverages", "leveraging",
    "commendable", "nuance", "nuanced", "holistic", "holistically",
    "comprehensive overview", "it is worth noting", "navigating the complexities",
    "a myriad of", "myriad", "game-changer", "seamless", "seamlessly",
    "robust framework", "holistic approach", "shed light on", "paramount",
    "intricate", "in conclusion, it is clear",
)

# Plain-English humaniser replacements (ordered longest-first for deterministic single-pass O(N) substitution)
_AI_CLICHE_REPLACEMENTS: Tuple[Tuple[str, str], ...] = (
    ("in conclusion, it is clear", "these findings show"),
    ("navigating the complexities", "handling the details"),
    ("beacon of hope and inspiration", "practical model"),
    ("stands as a testament to", "provides evidence of"),
    ("comprehensive overview", "overview"),
    ("it is worth noting", "notably"),
    ("robust framework", "reliable framework"),
    ("holistic approach", "integrated approach"),
    ("a myriad of", "many"),
    ("shed light on", "clarify"),
    ("testament to", "evidence of"),
    ("delve into", "examine"),
    ("delves into", "examines"),
    ("delving into", "examining"),
    ("delved into", "examined"),
    ("embark on", "begin"),
    ("embarks on", "begins"),
    ("embarking on", "beginning"),
    ("embarked on", "begun"),
    ("ever-evolving", "changing"),
    ("game-changer", "major advance"),
    ("multifaceted", "complex"),
    ("meticulously", "carefully"),
    ("commendably", "clearly"),
    ("commendable", "notable"),
    ("holistically", "broadly"),
    ("underscoring", "showing"),
    ("underscores", "shows"),
    ("underscored", "showed"),
    ("underscore", "show"),
    ("showcasing", "showing"),
    ("showcases", "shows"),
    ("showcased", "showed"),
    ("showcase", "show"),
    ("fostering", "supporting"),
    ("fosters", "supports"),
    ("fostered", "supported"),
    ("foster", "support"),
    ("leveraging", "using"),
    ("leverages", "uses"),
    ("leveraged", "used"),
    ("leverage", "use"),
    ("meticulous", "careful"),
    ("seamlessly", "smoothly"),
    ("seamless", "smooth"),
    ("embarking", "beginning"),
    ("embarks", "begins"),
    ("embarked", "began"),
    ("embark", "begin"),
    ("delving", "examining"),
    ("delves", "examines"),
    ("delved", "examined"),
    ("delve", "examine"),
    ("tapestries", "mixes"),
    ("tapestry", "mix"),
    ("testament", "evidence"),
    ("pivotal", "central"),
    ("holistic", "integrated"),
    ("nuanced", "subtle"),
    ("nuances", "details"),
    ("nuance", "detail"),
    ("landscape", "field"),
    ("paramount", "essential"),
    ("intricately", "closely"),
    ("intricate", "detailed"),
    ("myriad", "many"),
    ("realms", "areas"),
    ("realm", "area"),
)

# Nominalisation bloat humaniser rewrites (locale-aware -ising vs -izing)
_NOMINALISATION_REWRITES: Tuple[Tuple[str, str], ...] = (
    ("utilisation of", "using"),
    ("utilization of", "using"),
    ("implementation of", "implementing"),
    ("facilitation of", "supporting"),
    ("optimisation of", "optimising"),
    ("optimization of", "optimising"),
    ("demonstration of", "showing"),
    ("evaluation of", "evaluating"),
    ("identification of", "identifying"),
    ("characterisation of", "characterising"),
    ("characterization of", "characterising"),
    ("prioritisation of", "prioritising"),
    ("prioritization of", "prioritising"),
    ("establishment of", "establishing"),
    ("examination of", "examining"),
    ("investigation of", "investigating"),
)

def _compile_prefix_grouped_word_re(terms: Sequence[str]) -> re.Pattern:
    """Compile a case-insensitive whole-word regex grouped by first letter for O(1) prefix rejection."""
    buckets: Dict[str, List[str]] = {}
    for term in sorted(terms, key=len, reverse=True):
        if not term:
            continue
        low = term.lower()
        ch0 = low[0]
        buckets.setdefault(ch0, []).append(re.escape(low[1:]))
    branches: List[str] = []
    for ch0 in sorted(buckets):
        tails = buckets[ch0]
        if len(tails) == 1:
            branches.append(re.escape(ch0) + tails[0])
        else:
            branches.append(re.escape(ch0) + "(?:" + "|".join(tails) + ")")
    return re.compile(r"\b(?:" + "|".join(branches) + r")\b", re.IGNORECASE)


# Single-pass O(N) prefix-grouped compiled regexes (strictly bounded character classes, zero ReDoS)
_RLHF_CLUSTER_RE = _compile_prefix_grouped_word_re(tuple(_RLHF_TERM_TO_LEMMA.keys()))
_AI_CLICHE_SCAN_RE = _compile_prefix_grouped_word_re(tuple(k for k, _ in _AI_CLICHE_REPLACEMENTS))
_AI_CLICHE_MAP_LOW: Dict[str, str] = {k.lower(): v for k, v in _AI_CLICHE_REPLACEMENTS}
_NOMINALISATION_REWRITE_RE = _compile_prefix_grouped_word_re(tuple(k for k, _ in _NOMINALISATION_REWRITES))
_NOMINALISATION_REWRITE_MAP: Dict[str, str] = {k.lower(): v for k, v in _NOMINALISATION_REWRITES}

# Layer 3 High-Signal Epistemic & Workflow Cruft regexes (strictly bounded, O(N))
_LEAKED_AGENT_CRUFT_RE = re.compile(
    r"(?:"
    r"ppl-ai-file-upload(?:\.s3\.amazonaws\.com)?[^\s)\]]{0,120}"
    r"|\bAs\s+an\s+AI(?:\s+language)?\s+model\b"
    r"|\bAs\s+a\s+large\s+language\s+model\b"
    r"|\bI(?:'m|\s+am)\s+an\s+AI(?:\s+(?:assistant|language\s+model))?\b"
    r"|(?:^|\n)\s*(?:Certainly|Sure|Of\s+course|Absolutely)!\s+Here(?:'s|\s+is)\b"
    r"|\bI\s+hope\s+this\s+helps!"
    r"|\bLet\s+me\s+know\s+if\s+you(?:'d|\s+would)\s+like(?:\s+me\s+to)?\b"
    r"|\bFeel\s+free\s+to\s+ask\s+if\s+you\s+(?:have\s+any|need)\b"
    r"|\bMy\s+knowledge\s+cutoff\b"
    r"|:?contentReference\[oaicite:[^\]]{1,40}\]"
    r"|【\d+†[^】]{1,40}】"
    r"|\bturn\d+search\d+\b"
    r"|\[\d+\]\(\s*\)"
    r"|<<SYS>>"
    r")",
    re.IGNORECASE,
)
_DOI_CANDIDATE_RE = re.compile(
    r"(?:https?://(?:dx\.)?doi\.org/|(?:\bdoi\s*:\s*))([^\s,;)\]\">]{1,120})|\b(10\.\d{1,9}/[^\s,;)\]\">]{1,120})",
    re.IGNORECASE,
)
_VALID_DOI_RE = re.compile(r"^10\.\d{4,9}/[A-Za-z0-9._;()/:+\-]{2,}$")
_SUSPICIOUS_DOI_PLACEHOLDER_RE = re.compile(
    r"(?:xxxx|00000|12345|placeholder|tbd|fake|example|dummy)",
    re.IGNORECASE,
)
_UNVERIFIED_CITE_PLACEHOLDER_RE = re.compile(
    r"(?:\[(?:INSERT\s+CITATION|CITATION\s+NEEDED|REF(?:_MISSING)?|TBD)\]"
    r"|\([A-Z][A-Za-z\-]{1,24}(?:\s+et\s+al\.)?,\s*(?:20XX|19XX|XXXX|TBD)\))",
    re.IGNORECASE,
)
_SCHOLARLY_REF_SIGNAL_RE = re.compile(
    r"(?:\\(?:paren|text|auto|foot)?cites?\{[^{}]+\}|\[@[^\[\]]+\]|\bdoi\s*:\s*10\.|\b10\.\d{4,9}/)",
    re.IGNORECASE,
)

# Dentella et al. (Aug 2025): Grammatical compression & register flattening
_NOMINALISATION_TOKEN_RE = re.compile(
    r"\b[a-z]{4,32}(?:tion|tions|sion|sions|ment|ments|ity|ities|ance|ances|ence|ences)\b",
    re.IGNORECASE,
)
_NOMINALISATION_EXCLUSIONS = frozenset({
    "station", "nation", "nations", "section", "sections", "question", "questions",
    "mention", "patient", "patients", "moment", "moments", "element", "elements",
    "document", "documents", "comment", "comments", "science", "evidence", "presence",
    "absence", "sentence", "sentences", "sequence", "sequences", "reference", "references",
    "university", "community", "majority", "minority", "quality", "quantity", "density",
})
_PRENOMINAL_CHAIN_RE = re.compile(
    r"\b(?:[a-z]{4,24}(?:al|ic|ive|ous|ary|ory|ing|ed|ble|ful|ent|ant)\s+){3}[a-z]{4,24}\b",
    re.IGNORECASE,
)
_ABSTRACT_AGENTIFICATION_RE = re.compile(
    r"\b(?:the|this|such)\s+(?:[a-z]{3,20}\s+)?"
    r"(?:framework|methodology|paradigm|narrative|architecture|analysis|approach|verb|metric|model|pipeline)\s+"
    r"(?:navigates|unlocks|champions|orchestrates|bridges|empowers|elevates|carries\s+no|transcends|illuminates)\b",
    re.IGNORECASE,
)

# Rhetorical templates & sycophancy (Wikipedia Nov 2026; Sharma et al. ICLR 2024)
_NOT_X_BUT_Y_RE = re.compile(
    r"\bnot\s+(?:only|merely|just)\s+([^.!?;,\n]{2,80})[,;]\s*(?:(?:but(?:\s+(?:also|rather))?|rather)|it(?:'s|\s+is))\s+([^.!?;,\n]{2,80})"
    r"|\bnot\s+about\s+([^.!?;,\n]{2,80})[,;]\s*(?:it(?:'s|\s+is)\s+about|but\s+about)\s+([^.!?;,\n]{2,80})",
    re.IGNORECASE,
)
_RULE_OF_THREE_RE = re.compile(
    r"\b([a-z]{4,24}(?:al|ic|ive|ous|ary|ory|ing|ed|ble|ful|ent|ant|less|ty)),\s+"
    r"([a-z]{4,24}(?:al|ic|ive|ous|ary|ory|ing|ed|ble|ful|ent|ant|less|ty)),?\s+and\s+"
    r"([a-z]{4,24}(?:al|ic|ive|ous|ary|ory|ing|ed|ble|ful|ent|ant|less|ty))\b",
    re.IGNORECASE,
)
_SYCOPHANCY_RE = re.compile(
    r"(?:^|[.!?]\s+)(?:Great\s+question!|Excellent\s+point!|You(?:'re|\s+are)\s+absolutely\s+right|"
    r"That(?:'s|\s+is)\s+a\s+(?:great|fantastic|brilliant|excellent)\s+(?:question|point|observation)|"
    r"I\s+apologi[sz]e\s+for\s+the\s+confusion)",
    re.IGNORECASE,
)
_ATTRIBUTION_CYCLING_RE = re.compile(
    r"\b(notes|explains|emphasises|emphasizes|highlights|underscores|remarks|contends|asserts|observes)\b",
    re.IGNORECASE,
)
_WORTH_NOTING_RE = re.compile(
    r"\b(?:it\s+is\s+(?:worth\s+noting|important\s+to\s+note)|it\s+should\s+be\s+noted)\s+(?:that\s+)?",
    re.IGNORECASE,
)
_PARTICIPIAL_TAIL_RE = re.compile(
    r",\s*(highlighting|underscoring|demonstrating|showcasing|reflecting|emphasising|emphasizing|illustrating|ensuring)\s+(the|a|an|how|that|its|their)\b",
    re.IGNORECASE,
)
_STOCK_OPENER_RE = re.compile(
    r"(?:^|[.!?]\s+)(Moreover|Furthermore|Additionally|Notably|Importantly|Ultimately|Consequently),",
)
_PARA_STACKED_OPENER_RE = re.compile(
    r"^\s*(Moreover|Furthermore|Additionally|Notably|Importantly|Consequently),\s*",
)
_BOLD_LEADIN_LINE_RE = re.compile(
    r"^(\s*(?:[-*+]\s+|\d+[.)]\s+)?)\*\*([^*\n]{2,60}?)(?::)?\*\*(\s*[:—-]?\s*)",
)
_GENERIC_WRAPUP_RE = re.compile(
    r"(?:^\s*(?:"
    r"Ultimately,\s+(?:this|these|such|the)\s+(?:underscores?|highlights?|demonstrates?|reflects?|shows?|confirms?|proves?|paves?|represents?)"
    r"|In\s+(?:conclusion|summary),\s+(?:this|these|it\s+is\s+clear|the\s+findings)"
    r"|Taken\s+together,\s+(?:these\s+findings|this)\s+(?:underscores?|highlights?|demonstrates?|paves?|serves?)"
    r"|Overall,\s+(?:this|these\s+findings)\s+(?:underscores?|highlights?|paves?|serves?\s+as\s+a\s+testament)"
    r")\b|\b(?:stands?\s+as\s+a\s+testament\s+to|beacon\s+of\s+hope(?:\s+and\s+inspiration)?|paves?\s+the\s+way\s+for\s+a\s+brighter\s+future)\b)",
    re.IGNORECASE,
)
_EM_DASH_TOKEN_RE = re.compile(r"—|\s--\s")
_INVISIBLE_WM_RE = re.compile(r"[\u200b\u200c\u200d\u2060\u00ad\u202f\ufeff]")
_HOMOGLYPH_RE = re.compile("[" + "".join(_HOMOGLYPH_TO_LATIN.keys()) + "]")
_HOMOGLYPH_WORD_SPAN_RE = re.compile(
    r"[A-Za-z\u00C0-\u024F\u0370-\u03FF\u0400-\u04FF\u200b\u200c\u200d\u2060\u00ad\u202f\ufeff]+"
)
_ASCII_LATIN_RE = re.compile(r"[A-Za-z]")
_LEXICAL_WORD_RE = re.compile(r"(?:^|\s)[^\sA-Za-z\u00C0-\u024F\u0370-\u03FF\u0400-\u04FF]*[A-Za-z\u00C0-\u024F\u0370-\u03FF\u0400-\u04FF]")
_CLEAN_WM_TRANS = str.maketrans({
    "\u200b": "",
    "\u200c": "",
    "\u200d": "",
    "\u2060": "",
    "\u00ad": "",
    "\u202f": " ",
    "\ufeff": "",
})
_SENT_BREAK_RE = re.compile(r"[.!?]+(?=\s|$|[\"'”’)\]])|\n[ \t]*\n")
_ABBREV_ENDINGS = (
    "dr.", "mr.", "ms.", "mrs.", "prof.", "fig.", "eq.", "vs.", "etc.", "e.g.", "i.e.", "al.",
)
_INVARIANT_TOKEN_RE = re.compile(
    r"\\(?:paren|text|auto|foot)?cites?(?:\[[^\[\]]*\])*\{[^{}]+\}"
    r"|\\(?:ref|eqref|label)\{[^{}]+\}"
    r"|\[@[^\[\]]+\]"
    r"|\$[^$\n]{1,120}\$"
    r"|\b10\.\d{4,9}/[^\s,;)\]\">]+"
    r"|\b\d+(?:[.,]\d+)*%?"
)


_REGIONAL_WORD_TOKEN_RE = re.compile(r"\b[A-Za-z]{4,32}\b")
_REGIONAL_SWAP_CACHE: Dict[str, Dict[str, str]] = {}


def _get_regional_swap_map(norm_loc: str) -> Dict[str, str]:
    cached = _REGIONAL_SWAP_CACHE.get(norm_loc)
    if cached is not None:
        return cached
    is_commonwealth = norm_loc != "en-US"
    exempt_us = {"program"} if norm_loc in ("en-AU", "en-IN") else set()
    swap_map: Dict[str, str] = {}
    for uk, us in _UK_US_PAIRS + (
        ("programme", "program"),
        ("catalogue", "catalog"),
        ("normalise", "normalize"),
        ("standardise", "standardize"),
        ("visualise", "visualize"),
        ("generalise", "generalize"),
        ("prioritise", "prioritize"),
        ("optimising", "optimizing"),
        ("characterising", "characterizing"),
        ("prioritising", "prioritizing"),
    ):
        if is_commonwealth:
            if us not in exempt_us:
                swap_map[us] = uk
        else:
            swap_map[uk] = us
    _REGIONAL_SWAP_CACHE[norm_loc] = swap_map
    return swap_map


def _apply_regional_spelling_to_sentence(sentence: str, locale: str) -> str:
    """Normalise regional English spelling in a sentence while preserving en-AU/en-IN `program`."""
    swap_map = _get_regional_swap_map(normalize_english_locale(locale))

    def _swap(m: re.Match) -> str:
        tok = m.group(0)
        low = tok.lower()
        rep = swap_map.get(low)
        return _match_replacement_case(tok, rep) if rep is not None else tok

    return _REGIONAL_WORD_TOKEN_RE.sub(_swap, sentence)


def _build_line_starts_fast(text: str) -> List[int]:
    """C-speed O(N) newline index table for O(log L) offset->(line, col) lookups."""
    starts = [0]
    pos = text.find("\n")
    while pos != -1:
        starts.append(pos + 1)
        pos = text.find("\n", pos + 1)
    return starts


def _match_replacement_case(matched: str, replacement: str) -> str:
    if not matched or not replacement:
        return replacement
    if matched.isupper() and len(matched) > 1:
        return replacement.upper()
    if matched[0].isupper():
        return replacement[0].upper() + replacement[1:]
    return replacement


def _extract_invariant_tokens(text: str) -> Counter:
    """Extract numbers, citations, DOIs, and inline math that MUST survive every Humaniser rewrite 100% intact."""
    return Counter(_INVARIANT_TOKEN_RE.findall(text))


def _preserves_verified_invariants(original: str, suggested: str) -> bool:
    orig_inv = _extract_invariant_tokens(original)
    if not orig_inv:
        return True
    sugg_inv = _extract_invariant_tokens(suggested)
    return all(sugg_inv[k] >= cnt for k, cnt in orig_inv.items())


def _split_sentences_with_lines_linear(text: str) -> List[Tuple[int, str]]:
    """C-speed O(N) linear sentence splitter returning ``(1-based line_no, sentence)`` tuples."""
    if not text or not text.strip():
        return []
    line_starts = _build_line_starts_fast(text)
    out: List[Tuple[int, str]] = []
    n = len(text)
    sent_start = 0

    for m in _SENT_BREAK_RE.finditer(text):
        tok = m.group(0)
        m_start = m.start()
        if tok == ".":
            if m_start > 0 and text[m_start - 1].isdigit() and m_start + 1 < n and text[m_start + 1].isdigit():
                continue
            prev_slice = text[max(sent_start, m_start - 7) : m_start + 1].lower()
            if prev_slice.endswith(_ABBREV_ENDINGS):
                continue
        end_pos = m_start if tok.startswith("\n") else m.end()
        if not tok.startswith("\n"):
            while end_pos < n and text[end_pos] in "\"'”’)]":
                end_pos += 1
        raw_chunk = text[sent_start:end_pos]
        stripped = raw_chunk.strip()
        if stripped:
            lead = len(raw_chunk) - len(raw_chunk.lstrip())
            first_pos = sent_start + lead
            line_no = bisect_right(line_starts, first_pos)
            out.append((line_no, stripped))
        sent_start = m.end()

    if sent_start < n:
        raw_chunk = text[sent_start:n]
        stripped = raw_chunk.strip()
        if stripped:
            lead = len(raw_chunk) - len(raw_chunk.lstrip())
            line_no = bisect_right(line_starts, sent_start + lead)
            out.append((line_no, stripped))
    return out


def _humanise_sentence_deterministic(sentence: str, signature: str, locale: str) -> str:
    """
    Produce a concrete, fact-preserving plain-English rewrite for a flagged sentence.
    Improves readability and regional English clarity ONLY — never alters verified
    numbers, citations, equations, or isolated human em-dashes, and NEVER claims to
    defeat key-gated statistical text watermarks.
    """
    norm_loc = normalize_english_locale(locale)
    cand = sentence

    def _replace_cliches(s: str) -> str:
        def _repl(m: re.Match) -> str:
            low = m.group(0).lower()
            rep = _AI_CLICHE_MAP_LOW.get(low, m.group(0))
            if norm_loc == "en-US" and rep == "analyse":
                rep = "analyze"
            return _match_replacement_case(m.group(0), rep)
        return _AI_CLICHE_SCAN_RE.sub(_repl, s)

    def _replace_nominalisations(s: str) -> str:
        def _repl_nom(m: re.Match) -> str:
            rep = _NOMINALISATION_REWRITE_MAP.get(m.group(0).lower(), m.group(0))
            if norm_loc == "en-US" and rep.endswith("ising"):
                rep = rep[:-5] + "izing"
            return _match_replacement_case(m.group(0), rep)
        return _NOMINALISATION_REWRITE_RE.sub(_repl_nom, s)

    if signature in ("rlhf_excess_word_clusters", "ai_cliche_puffery"):
        cand = _replace_cliches(cand)

    elif signature == "epistemic_and_workflow_cruft":
        cand = re.sub(
            r"^\s*(?:Certainly|Sure|Of\s+course|Absolutely)!\s+Here(?:'s|\s+is)\s+(?:a|an|the)?\s*",
            "",
            cand,
            flags=re.IGNORECASE,
        )
        cand = re.sub(
            r"\bAs\s+an\s+AI(?:\s+language)?\s+model,?\s*",
            "",
            cand,
            flags=re.IGNORECASE,
        )
        cand = re.sub(r"\s*\bI\s+hope\s+this\s+helps!\s*", " ", cand, flags=re.IGNORECASE)
        cand = re.sub(r"https?://[^\s)\]]*ppl-ai-file-upload[^\s)\]]*", "[remove leaked upload link]", cand, flags=re.IGNORECASE)
        cand = re.sub(r"\bppl-ai-file-upload[^\s)\]]*", "[remove leaked upload link]", cand, flags=re.IGNORECASE)
        cand = cand.strip()
        if cand and cand[0].islower():
            cand = cand[0].upper() + cand[1:]

    elif signature in ("rhetorical_templates_and_sycophancy", "syntactic_ai_templates"):
        def _repl_not_x(m: re.Match) -> str:
            if m.group(1) is not None and m.group(2) is not None:
                x_part = m.group(1).strip()
                y_part = m.group(2).strip()
                prefix = "Both " if m.group(0)[0].isupper() else "both "
                return f"{prefix}{x_part} and {y_part}"
            y_about = (m.group(4) or "").strip()
            prefix = "Centred on " if m.group(0)[0].isupper() else "centred on "
            if norm_loc == "en-US":
                prefix = "Centered on " if m.group(0)[0].isupper() else "centered on "
            return f"{prefix}{y_about}"

        cand = _NOT_X_BUT_Y_RE.sub(_repl_not_x, cand)
        cand = _RULE_OF_THREE_RE.sub(lambda m: f"{m.group(1)} and {m.group(3)}", cand, count=1)

        if _WORTH_NOTING_RE.search(cand):
            cand = _WORTH_NOTING_RE.sub("", cand).lstrip(" ,;:-")
            if cand and cand[0].islower():
                cand = cand[0].upper() + cand[1:]

        cand = _PARTICIPIAL_TAIL_RE.sub(lambda m: f". This shows {m.group(2)}", cand)
        cand = _SYCOPHANCY_RE.sub("", cand).lstrip(" ,;:-")
        if _PARA_STACKED_OPENER_RE.match(cand):
            cand = _PARA_STACKED_OPENER_RE.sub("", cand).lstrip()
        if _GENERIC_WRAPUP_RE.search(cand):
            cand = re.sub(
                r"^\s*(?:Ultimately,\s+this\s+(?:underscores?|highlights?|demonstrates?|reflects?)\s+"
                r"|In\s+(?:conclusion|summary),\s+(?:it\s+is\s+clear\s+that\s+)?"
                r"|Taken\s+together,\s+(?:these\s+findings|this)\s+(?:underscores?|highlights?|demonstrates?)\s+"
                r"|Overall,\s+(?:this|these\s+findings)\s+(?:underscores?|highlights?)\s+)",
                "These results show ",
                cand,
                flags=re.IGNORECASE,
            )
            cand = _replace_cliches(cand)
        m_bl = _BOLD_LEADIN_LINE_RE.match(cand)
        if m_bl:
            cand = f"{m_bl.group(1)}{m_bl.group(2).rstrip(':')}: {cand[m_bl.end():]}"
        if cand and cand[0].islower():
            cand = cand[0].upper() + cand[1:]

    elif signature == "stacked_transition_openers":
        cand = _PARA_STACKED_OPENER_RE.sub("", cand).lstrip()
        if cand and cand[0].islower():
            cand = cand[0].upper() + cand[1:]

    elif signature == "generic_wrapup_closer":
        cand = re.sub(
            r"^\s*(?:Ultimately,\s+this\s+(?:underscores?|highlights?|demonstrates?|reflects?)\s+"
            r"|In\s+(?:conclusion|summary),\s+(?:it\s+is\s+clear\s+that\s+)?"
            r"|Taken\s+together,\s+(?:these\s+findings|this)\s+(?:underscores?|highlights?|demonstrates?)\s+"
            r"|Overall,\s+(?:this|these\s+findings)\s+(?:underscores?|highlights?)\s+)",
            "These results show ",
            cand,
            flags=re.IGNORECASE,
        )
        cand = _replace_cliches(cand)

    elif signature in ("grammatical_compression_and_register", "low_burstiness"):
        cand = _replace_nominalisations(cand)
        if cand == sentence:
            for conj in (", and ", ", while ", ", whereas ", "; "):
                idx = cand.find(conj)
                if idx >= 20 and (len(cand) - idx) >= 20:
                    left = cand[:idx].rstrip()
                    right = cand[idx + len(conj) :].lstrip()
                    if right and right[0].islower():
                        right = right[0].upper() + right[1:]
                    cand = f"{left}. {right}"
                    break
        if cand == sentence:
            cand = _replace_cliches(cand)

    cand = _apply_regional_spelling_to_sentence(cand, norm_loc)
    cand = re.sub(r"[ \t]{2,}", " ", cand).strip()
    if not cand or cand == sentence or not _preserves_verified_invariants(sentence, cand):
        safe_cand = _apply_regional_spelling_to_sentence(_replace_nominalisations(_replace_cliches(sentence)), norm_loc)
        safe_cand = re.sub(r"[ \t]{2,}", " ", safe_cand).strip()
        if safe_cand and safe_cand != sentence and _preserves_verified_invariants(sentence, safe_cand):
            return safe_cand
        return sentence
    return cand


def scan_ai_signatures_and_watermarks(
    text: str,
    locale: str = DEFAULT_ENGLISH_LOCALE,
    *,
    min_words: int = 60,
    asset_path: Optional[Union[str, os.PathLike]] = None,
    asset_bytes: Optional[bytes] = None,
) -> Dict[str, Any]:
    """
    24-December-2026 4-Layer AI Forensics, Unicode Obfuscation Hygiene &
    Calibrated Stylometric Auditor (strictly O(N) linear-time, zero ReDoS).

    Layers:
      - Layer 1 (Optional): Offline C2PA v2.5 Content Credentials byte probe
        when `asset_path` or `asset_bytes` is supplied.
      - Layer 2 (Always Runs): Unicode obfuscation hygiene (`U+200B`, `U+200C`,
        `U+200D`, `U+2060`, `U+00AD`, `U+202F`, `U+FEFF` + Cyrillic/Greek
        homoglyphs inside Latin words) — explicitly labelled
        `unicode_obfuscation_hygiene` and NEVER confused with key-gated
        statistical watermarks (SynthID-Text, Claude global watermark, OpenAI
        textGrain).
      - Layer 3 High-Signal (Always Runs, Highest Weight): Leaked workflow/agent
        cruft (`ppl-ai-file-upload`, assistant preambles, orphaned citation
        markers) and malformed/suspicious DOIs with CrossRef/OpenAlex reminder
        (Zhao et al., May 2026).
      - Layer 3 Calibrated Stylometrics (Gated by Mandatory Short-Text Abstention
        Gate when `word_count < min_words`, default 60 words):
        * RLHF excess-word CLUSTERS (>= 2 distinct lemmas ONLY; NEVER flags 1
          isolated word per Russell et al., ACL 2025).
        * Grammatical compression & register flattening (Dentella et al., Aug
          2025: nominalisation density, pre-nominal chains, abstract-noun
          agentification, flat burstiness CV < 0.25).
        * Rhetorical templates & sycophancy (Wikipedia Nov 2026; Sharma et al.
          ICLR 2024: negative parallelism, rule-of-three triplets, grandiose
          closers, strained attribution cycling, stacked openers).
        * Isolated em-dashes explicitly demoted to `historical_indicator_2022_sep2026`
          with `weight = 0.0` / advisory-only (Nov 2026 audit: 13.5% human vs
          1.3% LLM hit rate — never penalised).
      - Layer 4: Structured `fairness_and_bounds` metadata (Liang et al. 2023,
        Garland Mar 2026, Sadasivan TMLR 2025, Chakraborty ICML 2024, Base Rate
        Fallacy).
    """
    raw = str(text or "")
    norm_locale = normalize_english_locale(locale)
    # Mandatory 60-word empirical floor (Sadasivan TMLR 2025 / Chakraborty ICML 2024 / UChicago BFI Aug 2025)
    eff_min_words = max(60, int(min_words))
    max_detail_watermarks = 500
    max_rewrites = 80

    # Optional Layer 1 C2PA v2.5 probe
    c2pa_probe: Optional[Dict[str, Any]] = None
    if asset_bytes is not None:
        c2pa_probe = probe_c2pa_provenance(asset_bytes, filename=str(asset_path) if asset_path else None)
    elif asset_path is not None:
        c2pa_probe = probe_c2pa_provenance(asset_path)

    # ------------------------------------------------------------------
    # Layer 2: Unicode Obfuscation Hygiene (ALWAYS runs, even on <60 words)
    # ------------------------------------------------------------------
    watermarks: List[Dict[str, Any]] = []
    codepoint_counts: Dict[str, int] = {}
    invisible_count = 0
    homoglyph_count = 0
    dirty_line_nums: List[int] = []
    dirty_line_set: set = set()
    cleaned_text = raw

    if raw and not raw.isascii():
        for wm_ch in _INVISIBLE_WATERMARK_CHARS:
            cnt = raw.count(wm_ch)
            if cnt > 0:
                invisible_count += cnt
                codepoint_counts[f"U+{ord(wm_ch):04X}"] = cnt

        has_homoglyph_match = _HOMOGLYPH_RE.search(raw) is not None
        if invisible_count > 0 or has_homoglyph_match:
            line_starts = _build_line_starts_fast(raw)

            if invisible_count > 0:
                for m in _INVISIBLE_WM_RE.finditer(raw):
                    pos = m.start()
                    ch = m.group(0)
                    ch_name, repl = _INVISIBLE_WATERMARK_CHARS[ch]
                    ln_num = bisect_right(line_starts, pos)
                    col_num = (pos - line_starts[ln_num - 1]) + 1
                    if ln_num not in dirty_line_set and len(dirty_line_nums) < 40:
                        dirty_line_set.add(ln_num)
                        dirty_line_nums.append(ln_num)
                    if len(watermarks) < max_detail_watermarks:
                        watermarks.append({
                            "kind": "invisible_char",
                            "category": "unicode_obfuscation_hygiene",
                            "line": ln_num,
                            "column": col_num,
                            "offset": pos,
                            "codepoint": f"U+{ord(ch):04X}",
                            "name": ch_name,
                            "replacement": repl,
                            "word": "",
                        })
                    else:
                        break

            homoglyph_repls: List[Tuple[int, str]] = []
            if has_homoglyph_match:
                # Strictly single-pass C-speed O(N) word-span scanner (defeats 50 KB homoglyph-flood DoS)
                for span_m in _HOMOGLYPH_WORD_SPAN_RE.finditer(raw):
                    span_txt = span_m.group(0)
                    if not (_ASCII_LATIN_RE.search(span_txt) and _HOMOGLYPH_RE.search(span_txt)):
                        continue
                    ws = span_m.start()
                    word_preview = span_txt[:128]
                    for hm in _HOMOGLYPH_RE.finditer(span_txt):
                        pos = ws + hm.start()
                        ch = hm.group(0)
                        lat_repl, hg_name = _HOMOGLYPH_TO_LATIN[ch]
                        cp = f"U+{ord(ch):04X}"
                        homoglyph_count += 1
                        codepoint_counts[cp] = codepoint_counts.get(cp, 0) + 1
                        homoglyph_repls.append((pos, lat_repl))
                        if len(watermarks) < max_detail_watermarks or len(dirty_line_nums) < 40:
                            ln_num = bisect_right(line_starts, pos)
                            col_num = (pos - line_starts[ln_num - 1]) + 1
                            if ln_num not in dirty_line_set and len(dirty_line_nums) < 40:
                                dirty_line_set.add(ln_num)
                                dirty_line_nums.append(ln_num)
                            if len(watermarks) < max_detail_watermarks:
                                watermarks.append({
                                    "kind": "homoglyph",
                                    "category": "unicode_obfuscation_hygiene",
                                    "line": ln_num,
                                    "column": col_num,
                                    "offset": pos,
                                    "codepoint": cp,
                                    "name": hg_name,
                                    "replacement": lat_repl,
                                    "word": word_preview,
                                })

                if watermarks and homoglyph_count > 0 and invisible_count > 0:
                    watermarks.sort(key=lambda item: item["offset"])

            if homoglyph_repls:
                chunks: List[str] = []
                cursor = 0
                for h_pos, lat_repl in homoglyph_repls:
                    if h_pos > cursor:
                        chunks.append(raw[cursor:h_pos])
                    chunks.append(lat_repl)
                    cursor = h_pos + 1
                if cursor < len(raw):
                    chunks.append(raw[cursor:])
                cleaned_text = "".join(chunks).translate(_CLEAN_WM_TRANS)
            elif invisible_count > 0:
                cleaned_text = raw.translate(_CLEAN_WM_TRANS)

    total_watermarks = invisible_count + homoglyph_count
    dirty_lines: Dict[int, Tuple[str, str]] = {}
    if dirty_line_nums:
        orig_lines_split = raw.splitlines()
        clean_lines_split = cleaned_text.splitlines()
        for ln_num in sorted(dirty_line_nums):
            if 1 <= ln_num <= len(orig_lines_split) and ln_num <= len(clean_lines_split):
                dirty_lines[ln_num] = (orig_lines_split[ln_num - 1], clean_lines_split[ln_num - 1])

    # Count lexical words in C-speed O(N) so punctuation/digit padding cannot bypass <60-word abstention
    word_count = len(_LEXICAL_WORD_RE.findall(cleaned_text))
    abstained = word_count < eff_min_words
    abstention_reason: Optional[str] = (
        f"Abstained from stylometric AI-likelihood scoring: passage has {word_count} word(s) "
        f"(< {eff_min_words}-word minimum). Short passages show severe instability under passive "
        "stylometric checks (Sadasivan et al., TMLR 2025; Chakraborty et al., ICML 2024; "
        "UChicago BFI, Aug 2025). Layer 2 Unicode obfuscation hygiene and Layer 3 high-signal "
        "epistemic/workflow cruft checks still ran."
        if abstained
        else None
    )

    sent_tuples = _split_sentences_with_lines_linear(cleaned_text)
    rewrites: List[Dict[str, Any]] = []
    seen_rewrite_keys: set = set()
    seen_rewrite_originals: set = set()

    def _add_rewrite(line_num: int, sig: str, orig: str, sugg: str) -> None:
        if len(rewrites) >= max_rewrites:
            return
        if not orig or not sugg or orig == sugg:
            return
        key = (line_num, sig, orig[:80])
        if key in seen_rewrite_keys:
            return
        seen_rewrite_keys.add(key)
        rewrites.append({
            "line": int(line_num),
            "signature": sig,
            "original": orig,
            "suggested": sugg,
            "critic_markup": f"{{--{orig}--}}{{++{sugg}++}}",
        })

    def _maybe_humanise_and_add(line_num: int, sig: str, sent: str) -> None:
        if len(rewrites) >= max_rewrites:
            return
        dedup_sig_orig = (sig, sent[:120])
        if dedup_sig_orig in seen_rewrite_originals:
            return
        seen_rewrite_originals.add(dedup_sig_orig)
        sugg = _humanise_sentence_deterministic(sent, sig, norm_locale)
        _add_rewrite(line_num, sig, sent, sugg)

    # Layer 2 Unicode obfuscation hygiene rewrites
    for wm_line, (raw_ln, clean_ln) in sorted(dirty_lines.items()):
        _add_rewrite(wm_line, "unicode_obfuscation_hygiene", raw_ln, clean_ln)

    # ------------------------------------------------------------------
    # Layer 3 High-Signal Epistemic & Workflow Cruft (ALWAYS runs; highest weight!)
    # ------------------------------------------------------------------
    leaked_cruft_hits: List[Dict[str, Any]] = []
    malformed_doi_hits: List[Dict[str, Any]] = []
    suspicious_cite_hits: List[Dict[str, Any]] = []
    valid_doi_count = 0

    clean_lines_split_all = cleaned_text.splitlines()
    if _LEAKED_AGENT_CRUFT_RE.search(cleaned_text):
        clean_line_starts = _build_line_starts_fast(cleaned_text)
        cruft_lines_seen: set = set()
        for m in _LEAKED_AGENT_CRUFT_RE.finditer(cleaned_text):
            ln = bisect_right(clean_line_starts, m.start())
            ln_text = clean_lines_split_all[ln - 1].strip() if 1 <= ln <= len(clean_lines_split_all) else m.group(0)
            if len(leaked_cruft_hits) < 100:
                leaked_cruft_hits.append({"line": ln, "artifact": m.group(0).strip()[:100], "sentence": ln_text[:220]})
            if ln not in cruft_lines_seen:
                cruft_lines_seen.add(ln)
                _maybe_humanise_and_add(ln, "epistemic_and_workflow_cruft", ln_text)

    if ("10." in cleaned_text) or ("doi" in cleaned_text.lower()) or ("[" in cleaned_text) or ("(" in cleaned_text):
        for ln, sent in sent_tuples:
            if "10." in sent or "doi" in sent.lower():
                for dm in _DOI_CANDIDATE_RE.finditer(sent):
                    raw_doi = (dm.group(1) or dm.group(2) or "").rstrip(".,;:)]}>'\"")
                    if not raw_doi:
                        continue
                    is_valid = bool(_VALID_DOI_RE.match(raw_doi)) and not _SUSPICIOUS_DOI_PLACEHOLDER_RE.search(raw_doi)
                    if not is_valid:
                        if len(malformed_doi_hits) < 100:
                            malformed_doi_hits.append({"line": ln, "doi": raw_doi[:120], "sentence": sent[:220]})
                    else:
                        valid_doi_count += 1
            if "[" in sent or "(" in sent:
                for cm in _UNVERIFIED_CITE_PLACEHOLDER_RE.finditer(sent):
                    if len(suspicious_cite_hits) < 100:
                        suspicious_cite_hits.append({"line": ln, "marker": cm.group(0), "sentence": sent[:220]})

    has_scholarly_refs = valid_doi_count > 0 or bool(_SCHOLARLY_REF_SIGNAL_RE.search(cleaned_text))
    citation_verification_advisory: Optional[str] = (
        "Verify all DOIs and author-title pairs against CrossRef/OpenAlex before publication "
        "(Zhao et al., May 2026, arXiv:2605.07723 documented 146,932 hallucinated citations in 2025)."
        if (has_scholarly_refs or malformed_doi_hits or suspicious_cite_hits)
        else None
    )
    epistemic_cruft_total = len(leaked_cruft_hits) + len(malformed_doi_hits) + len(suspicious_cite_hits)
    epistemic_cruft_flagged = epistemic_cruft_total > 0

    # ------------------------------------------------------------------
    # Layer 3 Calibrated Linguistic & Stylometric Forensics
    # ------------------------------------------------------------------
    # 3A. RLHF Excess-Word Clusters (Kobak et al. 2025; Juzek & Ward 2025)
    # STRICT RULE: Flag ONLY co-occurring clusters (>= 2 distinct RLHF lemmas);
    # NEVER flag a single isolated word (Russell et al. ACL 2025: 31% of expert FPs).
    rlhf_hits: List[Dict[str, Any]] = []
    rlhf_term_counts: Dict[str, int] = {}
    rlhf_lemma_counts: Dict[str, int] = {}
    if _RLHF_CLUSTER_RE.search(cleaned_text):
        for ln, sent in sent_tuples:
            hit_here = False
            for m in _RLHF_CLUSTER_RE.finditer(sent):
                hit_here = True
                term_low = m.group(0).lower()
                lemma = _RLHF_TERM_TO_LEMMA.get(term_low, term_low)
                rlhf_term_counts[term_low] = rlhf_term_counts.get(term_low, 0) + 1
                rlhf_lemma_counts[lemma] = rlhf_lemma_counts.get(lemma, 0) + 1
                if len(rlhf_hits) < 200:
                    rlhf_hits.append({"line": ln, "term": m.group(0), "lemma": lemma, "sentence": sent[:220]})
            if hit_here:
                _maybe_humanise_and_add(ln, "rlhf_excess_word_clusters", sent)

    # Also capture multi-word cliché phrases for humaniser rewrites (fast C-speed single-pass)
    cliche_term_counts: Dict[str, int] = dict(rlhf_term_counts)
    if _AI_CLICHE_SCAN_RE.search(cleaned_text):
        for ln, sent in sent_tuples[:150]:
            hit_c = False
            for m in _AI_CLICHE_SCAN_RE.finditer(sent):
                tlow = m.group(0).lower()
                if tlow not in _RLHF_TERM_TO_LEMMA:
                    cliche_term_counts[tlow] = cliche_term_counts.get(tlow, 0) + 1
                    hit_c = True
            if hit_c:
                _maybe_humanise_and_add(ln, "rlhf_excess_word_clusters", sent)

    distinct_rlhf_lemmas = sorted(rlhf_lemma_counts.keys())
    rlhf_cluster_flagged = (not abstained) and (len(distinct_rlhf_lemmas) >= 2)
    single_word_suppressed = len(distinct_rlhf_lemmas) == 1

    # 3B. Grammatical Compression & Register Flattening (Dentella et al. Aug 2025)
    prose_sents = []
    for ln, s in sent_tuples:
        if not s.lstrip().startswith(("-", "*", "+")):
            wc = len(s.split())
            if wc >= 5:
                prose_sents.append((ln, s, wc))

    burstiness_flagged = False
    burstiness_cv: Optional[float] = None
    burstiness_mean = 0.0
    if len(prose_sents) >= 4:
        lens = [wc for _, _, wc in prose_sents]
        burstiness_mean = sum(lens) / float(len(lens))
        variance = sum((x - burstiness_mean) ** 2 for x in lens) / float(len(lens))
        burstiness_cv = round((variance ** 0.5) / max(1.0, burstiness_mean), 4)
        if burstiness_cv < 0.25:
            burstiness_flagged = True
            if not abstained:
                longest_ln, longest_sent, _ = max(prose_sents, key=lambda t: t[2])
                sugg_b = _humanise_sentence_deterministic(longest_sent, "grammatical_compression_and_register", norm_locale)
                if sugg_b == longest_sent:
                    toks_b = longest_sent.split()
                    if len(toks_b) >= 10:
                        mid = len(toks_b) // 2
                        left_b = " ".join(toks_b[:mid]).rstrip(",;:")
                        right_b = " ".join(toks_b[mid:])
                        if right_b and right_b[0].islower():
                            right_b = right_b[0].upper() + right_b[1:]
                        cand_split = f"{left_b}. {right_b}"
                        if _preserves_verified_invariants(longest_sent, cand_split):
                            sugg_b = cand_split
                _add_rewrite(longest_ln, "grammatical_compression_and_register", longest_sent, sugg_b)

    nominalisation_hits: List[str] = []
    for nm in _NOMINALISATION_TOKEN_RE.finditer(cleaned_text):
        tok_low = nm.group(0).lower()
        if tok_low not in _NOMINALISATION_EXCLUSIONS:
            nominalisation_hits.append(tok_low)
    nominalisation_count = len(nominalisation_hits)
    nominalisation_per_100w = round((nominalisation_count / max(1.0, word_count / 100.0)), 2) if word_count else 0.0
    nominalisation_dense = nominalisation_count >= 5 and nominalisation_per_100w >= 6.0

    # Propose nominalisation humaniser rewrites when heavy patterns appear
    if _NOMINALISATION_REWRITE_RE.search(cleaned_text):
        for ln, sent in sent_tuples:
            if _NOMINALISATION_REWRITE_RE.search(sent):
                _maybe_humanise_and_add(ln, "grammatical_compression_and_register", sent)

    attributive_chains: List[Dict[str, Any]] = []
    if _PRENOMINAL_CHAIN_RE.search(cleaned_text):
        for ln, sent in sent_tuples:
            for cm in _PRENOMINAL_CHAIN_RE.finditer(sent):
                if len(attributive_chains) < 60:
                    attributive_chains.append({"line": ln, "phrase": cm.group(0)})

    agentification_hits: List[Dict[str, Any]] = []
    if _ABSTRACT_AGENTIFICATION_RE.search(cleaned_text):
        for ln, sent in sent_tuples:
            for am in _ABSTRACT_AGENTIFICATION_RE.finditer(sent):
                if len(agentification_hits) < 60:
                    agentification_hits.append({"line": ln, "phrase": am.group(0), "sentence": sent[:220]})

    compression_flagged = (not abstained) and (
        burstiness_flagged or nominalisation_dense or len(attributive_chains) >= 2 or len(agentification_hits) >= 1
    )

    # 3C. Rhetorical Templates & Sycophancy (Wikipedia Nov 2026; Sharma et al. ICLR 2024)
    template_hits: List[Dict[str, Any]] = []
    not_x_count = 0
    rule_of_three_count = 0
    worth_noting_count = 0
    participial_tail_count = 0
    sycophancy_count = 0
    wrapup_hits: List[Dict[str, Any]] = []
    attribution_verbs_seen: Counter = Counter()

    has_not_x = _NOT_X_BUT_Y_RE.search(cleaned_text) is not None
    has_triplets = _RULE_OF_THREE_RE.search(cleaned_text) is not None
    has_worth = _WORTH_NOTING_RE.search(cleaned_text) is not None
    has_part = _PARTICIPIAL_TAIL_RE.search(cleaned_text) is not None
    has_syco = _SYCOPHANCY_RE.search(cleaned_text) is not None
    has_wrapup = _GENERIC_WRAPUP_RE.search(cleaned_text) is not None
    has_attr = _ATTRIBUTION_CYCLING_RE.search(cleaned_text) is not None

    if has_not_x or has_triplets or has_worth or has_part or has_syco or has_wrapup or has_attr:
        for ln, sent in sent_tuples:
            matched_t = False
            if has_not_x:
                for m in _NOT_X_BUT_Y_RE.finditer(sent):
                    not_x_count += 1
                    matched_t = True
                    if len(template_hits) < 150:
                        template_hits.append({"line": ln, "subtype": "negative_parallelism", "match": m.group(0), "sentence": sent[:220]})
            if has_triplets:
                for m in _RULE_OF_THREE_RE.finditer(sent):
                    rule_of_three_count += 1
                    matched_t = True
                    if len(template_hits) < 150:
                        template_hits.append({"line": ln, "subtype": "rule_of_three", "match": m.group(0), "sentence": sent[:220]})
            if has_worth:
                for m in _WORTH_NOTING_RE.finditer(sent):
                    worth_noting_count += 1
                    matched_t = True
                    if len(template_hits) < 150:
                        template_hits.append({"line": ln, "subtype": "worth_noting", "match": m.group(0), "sentence": sent[:220]})
            if has_part:
                for m in _PARTICIPIAL_TAIL_RE.finditer(sent):
                    participial_tail_count += 1
                    matched_t = True
                    if len(template_hits) < 150:
                        template_hits.append({"line": ln, "subtype": "participial_tail", "match": m.group(0), "sentence": sent[:220]})
            if has_syco:
                for m in _SYCOPHANCY_RE.finditer(sent):
                    sycophancy_count += 1
                    matched_t = True
                    if len(template_hits) < 150:
                        template_hits.append({"line": ln, "subtype": "sycophancy", "match": m.group(0), "sentence": sent[:220]})
            if has_wrapup and _GENERIC_WRAPUP_RE.search(sent):
                wrapup_hits.append({"line": ln, "sentence": sent[:240]})
                matched_t = True
            if has_attr:
                for am in _ATTRIBUTION_CYCLING_RE.finditer(sent):
                    attribution_verbs_seen[am.group(1).lower()] += 1
            if matched_t:
                _maybe_humanise_and_add(ln, "rhetorical_templates_and_sycophancy", sent)

    strained_attribution_cycling = len(attribution_verbs_seen) >= 3 and sum(attribution_verbs_seen.values()) >= 4

    # Stacked transition openers & bold-lead-in lists
    opener_hits: List[Dict[str, Any]] = []
    raw_lines = cleaned_text.splitlines()
    prev_blank = True
    para_opener_count = 0
    bold_leadin_hits: List[Dict[str, Any]] = []
    has_bold_star = "**" in cleaned_text
    for l_idx, l_txt in enumerate(raw_lines, start=1):
        is_blank = not l_txt.strip()
        if not is_blank and prev_blank:
            m_op = _PARA_STACKED_OPENER_RE.match(l_txt)
            if m_op:
                para_opener_count += 1
                if len(opener_hits) < 100:
                    opener_hits.append({"line": l_idx, "opener": m_op.group(1), "scope": "paragraph", "text": l_txt.strip()[:220]})
        if has_bold_star and "**" in l_txt and _BOLD_LEADIN_LINE_RE.match(l_txt):
            if len(bold_leadin_hits) < 100:
                bold_leadin_hits.append({"line": l_idx, "text": l_txt.strip()[:220]})
        prev_blank = is_blank

    sent_opener_matches: List[Tuple[int, str, str]] = []
    for ln, sent in sent_tuples:
        m_so = _PARA_STACKED_OPENER_RE.match(sent)
        if m_so:
            sent_opener_matches.append((ln, m_so.group(1), sent))

    stacked_openers_flagged = para_opener_count >= 2 or len(sent_opener_matches) >= 3
    if stacked_openers_flagged:
        for ln, _op_tok, sent in sent_opener_matches[:25]:
            _maybe_humanise_and_add(ln, "rhetorical_templates_and_sycophancy", sent)
    bold_leadin_overuse = len(bold_leadin_hits) >= 3
    if bold_leadin_overuse:
        for hit in bold_leadin_hits[:10]:
            _maybe_humanise_and_add(hit["line"], "rhetorical_templates_and_sycophancy", hit["text"])

    rhetorical_total = (
        not_x_count
        + rule_of_three_count
        + worth_noting_count
        + participial_tail_count
        + sycophancy_count
        + len(wrapup_hits)
        + (para_opener_count if stacked_openers_flagged else 0)
        + (len(bold_leadin_hits) if bold_leadin_overuse else 0)
        + (1 if strained_attribution_cycling else 0)
    )
    rhetorical_flagged = (not abstained) and (rhetorical_total > 0)

    # 3D. Explicit 2026 Historical Demotion of Isolated Em-Dashes (weight = 0.0, advisory-only!)
    em_dash_hits: List[Dict[str, Any]] = []
    em_dash_count = 0
    if ("—" in cleaned_text) or (" -- " in cleaned_text):
        for l_idx, l_txt in enumerate(raw_lines, start=1):
            if "—" in l_txt or " -- " in l_txt:
                ed_in_line = l_txt.count("—") + l_txt.count(" -- ")
                if ed_in_line > 0:
                    em_dash_count += ed_in_line
                    if len(em_dash_hits) < 100:
                        em_dash_hits.append({"line": l_idx, "count": ed_in_line, "text": l_txt.strip()[:220]})
    em_dash_density_per_100w = round((em_dash_count / max(1.0, word_count / 100.0)), 2) if word_count else 0.0

    # Also propose regional spelling humaniser rewrites when text has mixed US/UK spellings
    if len(rewrites) < max_rewrites:
        for ln, sent in sent_tuples[:120]:
            if len(rewrites) >= max_rewrites:
                break
            spelled = _apply_regional_spelling_to_sentence(sent, norm_locale)
            if spelled != sent and _preserves_verified_invariants(sent, spelled):
                _add_rewrite(ln, "regional_spelling", sent, spelled)

    # Aggregate 4-Layer axes dictionary
    axes: Dict[str, Dict[str, Any]] = {
        "unicode_obfuscation_hygiene": {
            "layer": 2,
            "label": "unicode_obfuscation_hygiene",
            "is_statistical_watermark": False,
            "note": (
                "Layer 2 Unicode obfuscation hygiene only (invisible chars & mixed-script "
                "homoglyphs) — NOT Google SynthID-Text, Anthropic Claude global watermark, "
                "or OpenAI textGrain statistical token-sampling watermarks."
            ),
            "flagged": total_watermarks > 0,
            "count": total_watermarks,
            "invisible_char_count": invisible_count,
            "homoglyph_count": homoglyph_count,
            "codepoint_counts": codepoint_counts,
            "hits": watermarks,
        },
        "epistemic_and_workflow_cruft": {
            "layer": 3,
            "weight_tier": "highest",
            "flagged": epistemic_cruft_flagged,
            "count": epistemic_cruft_total,
            "leaked_cruft_count": len(leaked_cruft_hits),
            "malformed_doi_count": len(malformed_doi_hits),
            "suspicious_citation_count": len(suspicious_cite_hits),
            "valid_doi_count": valid_doi_count,
            "leaked_cruft_hits": leaked_cruft_hits,
            "malformed_doi_hits": malformed_doi_hits,
            "suspicious_citation_hits": suspicious_cite_hits,
            "citation_verification_advisory": citation_verification_advisory,
        },
        "rlhf_excess_word_clusters": {
            "layer": 3,
            "abstained": abstained,
            "flagged": rlhf_cluster_flagged,
            "min_distinct_lemmas_to_flag": 2,
            "distinct_lemma_count": len(distinct_rlhf_lemmas),
            "distinct_lemmas": distinct_rlhf_lemmas,
            "single_word_suppressed": single_word_suppressed,
            "suppression_note": (
                "Single isolated RLHF excess word NOT flagged (Russell et al., ACL 2025: "
                "31% of expert human false positives stemmed from single words like 'delve' or 'crucial')."
                if single_word_suppressed
                else None
            ),
            "count": sum(rlhf_term_counts.values()),
            "term_counts": rlhf_term_counts,
            "all_cliche_term_counts": cliche_term_counts,
            "hits": rlhf_hits,
        },
        "grammatical_compression_and_register": {
            "layer": 3,
            "abstained": abstained,
            "flagged": compression_flagged,
            "citation": "Dentella et al. (Aug 2025, arXiv:2508.16385)",
            "nominalisation_count": nominalisation_count,
            "nominalisation_per_100_words": nominalisation_per_100w,
            "nominalisation_dense": nominalisation_dense,
            "attributive_chain_count": len(attributive_chains),
            "attributive_chains": attributive_chains,
            "agentification_count": len(agentification_hits),
            "agentification_hits": agentification_hits,
            "burstiness_flagged": burstiness_flagged,
            "burstiness_cv": burstiness_cv,
            "mean_sentence_words": round(burstiness_mean, 2),
            "sentence_count": len(prose_sents),
            "burstiness_threshold": 0.25,
        },
        "rhetorical_templates_and_sycophancy": {
            "layer": 3,
            "abstained": abstained,
            "flagged": rhetorical_flagged,
            "citation": "Wikipedia:Signs of AI writing (Nov 2026); Sharma et al. (ICLR 2024)",
            "count": rhetorical_total,
            "negative_parallelism_count": not_x_count,
            "rule_of_three_count": rule_of_three_count,
            "grandiose_closer_count": len(wrapup_hits),
            "worth_noting_count": worth_noting_count,
            "participial_tail_count": participial_tail_count,
            "sycophancy_count": sycophancy_count,
            "strained_attribution_cycling": strained_attribution_cycling,
            "attribution_verbs": dict(attribution_verbs_seen),
            "stacked_openers_flagged": stacked_openers_flagged,
            "paragraph_opener_count": para_opener_count,
            "sentence_opener_count": len(sent_opener_matches),
            "bold_leadin_count": len(bold_leadin_hits),
            "hits": template_hits,
            "wrapup_hits": wrapup_hits,
            "opener_hits": opener_hits,
        },
        "historical_indicator_em_dash": {
            "layer": 3,
            "classification": "historical_indicator_2022_sep2026",
            "weight": 0.0,
            "advisory_only": True,
            "flagged": False,
            "em_dash_count": em_dash_count,
            "em_dash_per_100_words": em_dash_density_per_100w,
            "hits": em_dash_hits,
            "rationale": (
                "Demoted to historical_indicator_2022_sep2026 (weight = 0.0, advisory-only): "
                "Nov 2026 audit measured 13.5% human vs 1.3% LLM hit rate — never penalise human em-dash use."
            ),
        },
    }

    flagged_axes = [k for k, v in axes.items() if v["flagged"]]

    # Mandatory Short-Text Abstention Gate: DO NOT emit a stylometric AI-likelihood score when abstained!
    if abstained:
        stylometric_ai_likelihood_score: Optional[float] = None
        clarity_hygiene_score: Optional[float] = None
    else:
        # Weighting: Layer 3 epistemic/workflow cruft carries highest weight; isolated em-dash weight = 0.0!
        cruft_weight = min(45.0, len(leaked_cruft_hits) * 25.0 + len(malformed_doi_hits) * 18.0 + len(suspicious_cite_hits) * 12.0)
        rlhf_weight = min(22.0, max(0, len(distinct_rlhf_lemmas) - 1) * 7.0) if rlhf_cluster_flagged else 0.0
        comp_weight = (
            (10.0 if burstiness_flagged else 0.0)
            + (8.0 if nominalisation_dense else 0.0)
            + min(8.0, len(attributive_chains) * 3.0)
            + min(8.0, len(agentification_hits) * 5.0)
        )
        rhet_weight = min(24.0, (not_x_count * 5.0) + (rule_of_three_count * 4.0) + (len(wrapup_hits) * 6.0) + (sycophancy_count * 6.0) + (4.0 if stacked_openers_flagged else 0.0) + (4.0 if strained_attribution_cycling else 0.0))
        # Em-dash weight is strictly 0.0 (historical_indicator_2022_sep2026)
        em_dash_weight = 0.0
        stylometric_ai_likelihood_score = round(min(100.0, cruft_weight + rlhf_weight + comp_weight + rhet_weight + em_dash_weight), 1)
        hygiene_penalty = min(30.0, total_watermarks * 6.0) + stylometric_ai_likelihood_score * 0.7
        clarity_hygiene_score = round(max(0.0, 100.0 - hygiene_penalty), 1)

    return {
        "knowledge_baseline_date": FORENSICS_KNOWLEDGE_BASELINE_DATE,
        "temporal_validity_notice": FORENSICS_TEMPORAL_VALIDITY_NOTICE,
        "locale": norm_locale,
        "word_count": word_count,
        "min_words": eff_min_words,
        "abstained": abstained,
        "abstention_reason": abstention_reason,
        "sentence_count": len(sent_tuples),
        "c2pa_probe": c2pa_probe,
        "provenance_asymmetries": list(PROVENANCE_ASYMMETRIES),
        "watermarks": watermarks,
        "watermark_count": total_watermarks,
        "invisible_char_count": invisible_count,
        "homoglyph_count": homoglyph_count,
        "watermark_codepoints": codepoint_counts,
        "cleaned_text": cleaned_text,
        "axes": axes,
        "flagged_axes": flagged_axes,
        "rewrites": rewrites,
        "stylometric_ai_likelihood_score": stylometric_ai_likelihood_score,
        "clarity_hygiene_score": clarity_hygiene_score,
        "fairness_and_bounds": FAIRNESS_AND_BOUNDS_METADATA,
        "disclaimer": (
            "4-Layer AI Forensics & Unicode obfuscation hygiene audit only: stylometric signals "
            "highlight editorial patterns for human revision and do not constitute a definitive "
            "AI authorship detector. " + FORENSICS_TEMPORAL_VALIDITY_NOTICE
        ),
    }


def _precheck_ai_signature_watermark_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    locale = normalize_english_locale(bundle.get("locale") or DEFAULT_ENGLISH_LOCALE)
    min_words = int(bundle.get("min_words", 60) or 60)
    asset_path = bundle.get("asset_path")
    asset_bytes = bundle.get("asset_bytes")
    scan = scan_ai_signatures_and_watermarks(
        text,
        locale=locale,
        min_words=min_words,
        asset_path=asset_path,
        asset_bytes=asset_bytes,
    )
    axes = scan["axes"]
    findings: List[Dict[str, Any]] = []

    if scan["abstained"]:
        findings.append({
            "severity": "info",
            "category": "short_text_abstention_gate",
            "message": str(scan["abstention_reason"]),
        })

    if scan["watermark_count"] > 0:
        cp_str = ", ".join(f"`{cp}` ({cnt}x)" for cp, cnt in list(scan["watermark_codepoints"].items())[:8])
        first_wm = scan["watermarks"][0]
        findings.append({
            "severity": "error",
            "category": "unicode_obfuscation_hygiene",
            "message": (
                f"Layer 2 unicode_obfuscation_hygiene (NOT SynthID-Text/Claude/textGrain): "
                f"detected {scan['watermark_count']} hidden Unicode/homoglyph character(s) "
                f"({cp_str}; first at L{first_wm['line']}:C{first_wm['column']}); stripped cleanly in `cleaned_text`."
            ),
        })

    ec = axes["epistemic_and_workflow_cruft"]
    if ec["flagged"]:
        findings.append({
            "severity": "error",
            "category": "epistemic_and_workflow_cruft",
            "message": (
                f"Layer 3 High-Signal Epistemic/Workflow Cruft: {ec['leaked_cruft_count']} leaked agent/workflow "
                f"artifact(s), {ec['malformed_doi_count']} malformed DOI(s), {ec['suspicious_citation_count']} "
                "unverified placeholder citation(s)."
            ),
        })
    if ec["citation_verification_advisory"]:
        findings.append({
            "severity": "info",
            "category": "citation_verification_advisory",
            "message": str(ec["citation_verification_advisory"]),
        })

    rlhf = axes["rlhf_excess_word_clusters"]
    if rlhf["flagged"]:
        top_lemmas = ", ".join(f"`{lem}`" for lem in rlhf["distinct_lemmas"][:8])
        findings.append({
            "severity": "warn",
            "category": "rlhf_excess_word_clusters",
            "message": (
                f"RLHF excess-word cluster detected ({rlhf['distinct_lemma_count']} distinct lemmas >= 2; "
                f"Kobak et al. 2025 / Juzek & Ward 2025): {top_lemmas}."
            ),
        })
    elif rlhf["single_word_suppressed"]:
        findings.append({
            "severity": "info",
            "category": "rlhf_single_word_suppressed",
            "message": str(rlhf["suppression_note"]),
        })

    comp = axes["grammatical_compression_and_register"]
    if comp["flagged"]:
        findings.append({
            "severity": "info",
            "category": "grammatical_compression_and_register",
            "message": (
                f"Grammatical compression & register flattening (Dentella et al., Aug 2025): "
                f"nominalisations={comp['nominalisation_count']} ({comp['nominalisation_per_100_words']}/100w), "
                f"pre-nominal chains={comp['attributive_chain_count']}, "
                f"abstract-noun agentification={comp['agentification_count']}, "
                f"burstiness CV={comp['burstiness_cv']}."
            ),
        })

    rhet = axes["rhetorical_templates_and_sycophancy"]
    if rhet["flagged"]:
        findings.append({
            "severity": "warn",
            "category": "rhetorical_templates_and_sycophancy",
            "message": (
                f"Rhetorical templates & sycophancy ({rhet['count']} hit(s)): "
                f"negative parallelism={rhet['negative_parallelism_count']}, "
                f"rule-of-three={rhet['rule_of_three_count']}, "
                f"grandiose closers={rhet['grandiose_closer_count']}, "
                f"sycophancy={rhet['sycophancy_count']}, "
                f"stacked openers={rhet['paragraph_opener_count']}p/{rhet['sentence_opener_count']}s."
            ),
        })

    em_hist = axes["historical_indicator_em_dash"]
    if em_hist["em_dash_count"] > 0:
        findings.append({
            "severity": "info",
            "category": "historical_indicator_2022_sep2026",
            "message": (
                f"Advisory only (weight=0.0, NOT penalised): {em_hist['em_dash_count']} em-dash(es) "
                f"({em_hist['em_dash_per_100_words']}/100w). {em_hist['rationale']}"
            ),
        })

    metrics = {
        "knowledge_baseline_date": FORENSICS_KNOWLEDGE_BASELINE_DATE,
        "temporal_validity_notice": FORENSICS_TEMPORAL_VALIDITY_NOTICE,
        "target": target_label,
        "locale": scan["locale"],
        "word_count": scan["word_count"],
        "min_words": scan["min_words"],
        "abstained": scan["abstained"],
        "abstention_reason": scan["abstention_reason"],
        "c2pa_probe": scan["c2pa_probe"],
        "provenance_asymmetries": scan["provenance_asymmetries"],
        "watermark_count": scan["watermark_count"],
        "invisible_char_count": scan["invisible_char_count"],
        "homoglyph_count": scan["homoglyph_count"],
        "watermark_codepoints": scan["watermark_codepoints"],
        "flagged_axes": scan["flagged_axes"],
        "rewrite_count": len(scan["rewrites"]),
        "rewrites": scan["rewrites"][:20],
        "stylometric_ai_likelihood_score": scan["stylometric_ai_likelihood_score"],
        "clarity_hygiene_score": scan["clarity_hygiene_score"],
        "fairness_and_bounds": scan["fairness_and_bounds"],
        "cleaned_text_available": True,
        "disclaimer": scan["disclaimer"],
    }
    score_txt = (
        "ABSTAINED (<60 words)"
        if scan["abstained"]
        else f"Hygiene: **{scan['clarity_hygiene_score']}/100** | Stylometric Index: **{scan['stylometric_ai_likelihood_score']}/100**"
    )
    stats = [
        f"Scope: **{target_label}** (`{scan['locale']}`, {scan['word_count']}w) | {score_txt} | "
        f"Layer 2 Unicode Hygiene: **{scan['watermark_count']}** | Flagged axes: **{len(scan['flagged_axes'])}** | "
        f"Paired CriticMarkup rewrites: **{len(scan['rewrites'])}**",
        f"*{FORENSICS_TEMPORAL_VALIDITY_NOTICE}*",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("AI Signature & Watermark Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_anti_slop_de_ai_humanizer(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    locale = normalize_english_locale(bundle.get("locale") or DEFAULT_ENGLISH_LOCALE)
    scan = scan_ai_signatures_and_watermarks(text, locale=locale)
    axes = scan["axes"]
    findings: List[Dict[str, Any]] = []

    slop_hits: Dict[str, int] = dict(axes["rlhf_excess_word_clusters"]["all_cliche_term_counts"])
    rhet = axes["rhetorical_templates_and_sycophancy"]
    comp = axes["grammatical_compression_and_register"]
    ec = axes["epistemic_and_workflow_cruft"]
    em_hist = axes["historical_indicator_em_dash"]

    not_x_count = int(rhet["negative_parallelism_count"])
    rule_of_three_count = int(rhet["rule_of_three_count"])
    em_dashes = int(em_hist["em_dash_count"])
    stock_openers = int(rhet["sentence_opener_count"])
    cv = comp["burstiness_cv"] if comp["burstiness_cv"] is not None else 0.5
    word_count = scan["word_count"]

    if scan["watermark_count"] > 0:
        findings.append({
            "severity": "warn",
            "category": "unicode_obfuscation_hygiene",
            "message": (
                f"Found {scan['watermark_count']} invisible Unicode/homoglyph character(s) "
                "(Layer 2 unicode_obfuscation_hygiene, NOT SynthID-Text/textGrain); strip via `cleaned_text`."
            ),
        })
    if ec["leaked_cruft_count"] > 0:
        findings.append({
            "severity": "error",
            "category": "leaked_workflow_cruft",
            "message": f"Found {ec['leaked_cruft_count']} leaked assistant/workflow artifact(s) to strip before sharing.",
        })
    if slop_hits:
        distinct_n = axes["rlhf_excess_word_clusters"]["distinct_lemma_count"]
        findings.append({
            "severity": "warn" if distinct_n >= 2 else "info",
            "category": "ai_slop_lexicon",
            "message": (
                f"RLHF cliché terms ({distinct_n} distinct lemma(s)): "
                + ", ".join(f"`{k}` ({v}x)" for k, v in list(slop_hits.items())[:7])
                + (" (isolated word — polish only if unnatural)." if distinct_n < 2 else ".")
            ),
        })
    if not_x_count > 0:
        findings.append({
            "severity": "warn",
            "category": "formulaic_antithesis",
            "message": f"Found {not_x_count} negative-parallelism construction(s) (`not just/only/about X, ... Y`).",
        })
    if rule_of_three_count > 0:
        findings.append({
            "severity": "info",
            "category": "rule_of_three_triplets",
            "message": f"Found {rule_of_three_count} compulsive rule-of-three modifier triplet(s); tighten to concrete prose.",
        })
    if comp["nominalisation_dense"]:
        findings.append({
            "severity": "info",
            "category": "nominalisation_bloat",
            "message": (
                f"Heavy nominalisation density ({comp['nominalisation_count']} hits, "
                f"{comp['nominalisation_per_100_words']}/100w); convert abstract nouns to active verbs."
            ),
        })
    if stock_openers >= 3:
        findings.append({
            "severity": "info",
            "category": "staged_openers",
            "message": f"Detected {stock_openers} formulaic transition openers (`Moreover,`, `Furthermore,`, `Additionally,`).",
        })
    if comp["burstiness_flagged"]:
        findings.append({
            "severity": "info",
            "category": "robotic_uniform_cadence",
            "message": f"Low sentence-length burstiness (CV={cv} < 0.25); mix crisp short sentences with analytical ones.",
        })
    if rhet["grandiose_closer_count"] > 0:
        findings.append({
            "severity": "warn",
            "category": "generic_wrapup_closer",
            "message": f"Detected {rhet['grandiose_closer_count']} grandiose/vague wrap-up closer(s).",
        })

    # Isolated em-dashes are NEVER penalised (historical_indicator_2022_sep2026, weight = 0.0)
    total_slop = sum(slop_hits.values())
    cadence_score = max(
        0.0,
        round(
            100.0
            - min(50, total_slop * 7)
            - not_x_count * 7
            - rule_of_three_count * 4
            - ec["leaked_cruft_count"] * 12
            - max(0, stock_openers - 2) * 5
            - min(20, scan["watermark_count"] * 4),
            1,
        ),
    )
    metrics = {
        "knowledge_baseline_date": FORENSICS_KNOWLEDGE_BASELINE_DATE,
        "temporal_validity_notice": FORENSICS_TEMPORAL_VALIDITY_NOTICE,
        "watermark_non_evasion_disclaimer": HUMANISER_NON_EVASION_DISCLAIMER,
        "target": target_label,
        "locale": scan["locale"],
        "word_count": word_count,
        "abstained": scan["abstained"],
        "slop_lexicon_hits": slop_hits,
        "not_x_but_y_hits": not_x_count,
        "rule_of_three_count": rule_of_three_count,
        "nominalisation_count": comp["nominalisation_count"],
        "leaked_cruft_count": ec["leaked_cruft_count"],
        "em_dash_count": em_dashes,
        "em_dash_weight": 0.0,
        "stock_opener_count": stock_openers,
        "sentence_length_cv": cv,
        "human_cadence_score": cadence_score,
        "watermark_count": scan["watermark_count"],
        "flagged_axes": scan["flagged_axes"],
        "rewrite_count": len(scan["rewrites"]),
        "rewrites": scan["rewrites"][:20],
        "provenance_asymmetries": scan["provenance_asymmetries"],
        "fairness_and_bounds": scan["fairness_and_bounds"],
    }
    stats = [
        f"Scope: **{target_label}** (`{scan['locale']}`) | Human Cadence Score: **{cadence_score}/100** | "
        f"RLHF hits: **{total_slop}** | Negative parallelism: **{not_x_count}** | Rule-of-three: **{rule_of_three_count}** | "
        f"Layer 2 Unicode: **{scan['watermark_count']}** | CriticMarkup rewrites: **{len(scan['rewrites'])}**",
        f"*{HUMANISER_NON_EVASION_DISCLAIMER}*",
        f"*{FORENSICS_TEMPORAL_VALIDITY_NOTICE}*",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Anti-Slop & De-AI Humaniser", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_ai_provenance_c2pa_and_forensics_playbook(bundle: Dict[str, Any]) -> Dict[str, Any]:
    """
    Deterministic offline pre-check for the 67th built-in skill:
    `ai_provenance_c2pa_and_forensics_playbook`.
    Operationalises the 24 December 2026 5-Step Practical Verification Playbook,
    Layer 1 C2PA v2.5 probe, Multimodal Human-AI Triage, Commercial-Safe vs
    Non-Commercial Open-Source Tool Directory, and DeltaTrace/Git drafting-history
    verification.
    """
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    locale = normalize_english_locale(bundle.get("locale") or DEFAULT_ENGLISH_LOCALE)
    low = text.lower()
    findings: List[Dict[str, Any]] = []

    # Step 1: Run Layer 1 C2PA v2.5 probe on optional asset or embedded text markers
    asset_path = bundle.get("asset_path")
    asset_bytes = bundle.get("asset_bytes")
    if asset_bytes is not None:
        c2pa_probe = probe_c2pa_provenance(asset_bytes, filename=str(asset_path) if asset_path else None)
    elif asset_path is not None and os.path.isfile(str(asset_path)):
        c2pa_probe = probe_c2pa_provenance(asset_path)
    else:
        c2pa_probe = probe_c2pa_provenance(text.encode("utf-8"), filename=f"{target_label}.md")

    if c2pa_probe["c2pa_detected"]:
        findings.append({
            "severity": "info",
            "category": "c2pa_v25_markers_found",
            "message": (
                f"Layer 1 C2PA v2.5 markers detected ({', '.join(c2pa_probe['markers'])}; "
                f"assertions={c2pa_probe['assertions'] or ['none']}, "
                f"digitalSourceType={c2pa_probe['digital_source_types'] or ['unspecified']}, "
                f"crypto={c2pa_probe['crypto_indicators'] or ['unspecified']}). "
                "Verify signature chain against the C2PA Trust List via `c2patool`/`c2pa-python`."
            ),
        })
    else:
        findings.append({
            "severity": "info",
            "category": "c2pa_no_provenance_signal",
            "message": (
                "Layer 1 C2PA v2.5 probe: no provenance signal found. "
                "Provenance Asymmetry #1: absence of an active mark NEVER proves human origin."
            ),
        })

    # Step 3 & 4: Check text scan for abstention / epistemic cruft / citation verification
    scan = scan_ai_signatures_and_watermarks(text, locale=locale)
    if scan["abstained"]:
        findings.append({
            "severity": "info",
            "category": "short_text_abstention_gate",
            "message": str(scan["abstention_reason"]),
        })
    ec = scan["axes"]["epistemic_and_workflow_cruft"]
    if ec["flagged"]:
        findings.append({
            "severity": "error",
            "category": "epistemic_and_workflow_cruft",
            "message": (
                f"Step 4 Hard Evidence Alert: {ec['leaked_cruft_count']} leaked workflow artifact(s), "
                f"{ec['malformed_doi_count']} malformed DOI(s), {ec['suspicious_citation_count']} "
                "placeholder citation(s) — verify every DOI and author-title pair against CrossRef/OpenAlex."
            ),
        })

    # Check non-commercial tool licence traps mentioned in manuscript/pipeline plans
    non_comm_mentions = [
        tool["name"]
        for tool in OPENSOURCE_FORENSICS_DIRECTORY
        if not tool["commercial_safe"] and tool["name"].lower().split()[0] in low
    ]
    if non_comm_mentions:
        findings.append({
            "severity": "warn",
            "category": "non_commercial_detector_licence_warning",
            "message": (
                f"Non-commercial / restricted forensic tool(s) referenced ({', '.join(non_comm_mentions)}): "
                "TruFor (non-profit only), Stable Signature (CC-BY-NC), DeepfakeBench (CC BY-NC 4.0), and "
                "Binoculars (BSD-3-Clause, README notes academic use). Prefer MIT/Apache-2.0 tools "
                "(c2pa-rs, Desklib, Tylo, RADAR, ModernBERT, GigaCheck, Community Forensics, UnivFD, "
                "DeMamba, W2V2-AASIST, AudioSeal, VideoSeal/PixelSeal) for commercial pipelines."
            ),
        })

    # Check DeltaTrace / Git timestamped drafting-history evidence
    has_git_or_chronodiff = bool(
        bundle.get("git_history")
        or bundle.get("chronodiff_snapshots")
        or bundle.get("revisions")
        or re.search(r"\b(?:chronodiff|git\s+log|git\s+commit|version\s+history|drafting\s+history|overleaf\s+history)\b", low)
    )
    if not has_git_or_chronodiff:
        findings.append({
            "severity": "info",
            "category": "chronodiff_git_history_check",
            "message": (
                "Step 4 Creation-Process Record: no DeltaTrace snapshot or Git commit-history metadata "
                "attached; preserve timestamped incremental revisions for defensible authorship corroboration."
            ),
        })

    # Check multimodal media references in project
    media_mentioned: List[str] = []
    if re.search(r"\.(?:png|jpe?g|webp|avif|heic)\b|\b(?:face|photo|portrait|image)\b", low):
        media_mentioned.append("image")
    if re.search(r"\.(?:mp4|mov|mkv|webm)\b|\b(?:video|deepfake|sora|veo|runway)\b", low):
        media_mentioned.append("video")
    if re.search(r"\.(?:wav|mp3|m4a|flac|opus)\b|\b(?:audio|voice\s+clon|tts|speech|vocoder)\b", low):
        media_mentioned.append("audio")
    if media_mentioned:
        findings.append({
            "severity": "info",
            "category": "multimodal_human_ai_triage",
            "message": (
                f"Multimodal asset cues detected ({', '.join(media_mentioned)}): isolate active provenance "
                "rails from passive classifiers (Step 2) and guard against AI hyperrealism (images) and "
                "the liar's dividend (audio genuine accuracy fell 72.7% -> 64.1% by 2026)."
            ),
        })

    commercial_safe_tools = [t["name"] for t in OPENSOURCE_FORENSICS_DIRECTORY if t["commercial_safe"]]
    non_commercial_tools = [t["name"] for t in OPENSOURCE_FORENSICS_DIRECTORY if not t["commercial_safe"]]

    metrics = {
        "knowledge_baseline_date": FORENSICS_KNOWLEDGE_BASELINE_DATE,
        "temporal_validity_notice": FORENSICS_TEMPORAL_VALIDITY_NOTICE,
        "target": target_label,
        "locale": locale,
        "c2pa_probe": c2pa_probe,
        "provenance_asymmetries": list(PROVENANCE_ASYMMETRIES),
        "five_step_playbook": list(FIVE_STEP_VERIFICATION_PLAYBOOK),
        "multimodal_triage": MULTIMODAL_HUMAN_AI_TRIAGE,
        "opensource_directory": list(OPENSOURCE_FORENSICS_DIRECTORY),
        "commercial_safe_tool_count": len(commercial_safe_tools),
        "non_commercial_warning_tools": non_commercial_tools,
        "non_commercial_mentions_in_text": non_comm_mentions,
        "has_chronodiff_or_git_history": has_git_or_chronodiff,
        "media_modalities_mentioned": media_mentioned,
        "abstained": scan["abstained"],
        "fairness_and_bounds": FAIRNESS_AND_BOUNDS_METADATA,
    }
    stats = [
        f"Scope: **{target_label}** | C2PA v2.5 Status: **{c2pa_probe['status']}** | "
        f"Directory: **{len(commercial_safe_tools)} commercial-safe (MIT/Apache-2.0)** + "
        f"**{len(non_commercial_tools)} restricted/non-commercial warnings** | "
        f"DeltaTrace/Git history: **{'present' if has_git_or_chronodiff else 'not attached'}**",
        f"*{FORENSICS_TEMPORAL_VALIDITY_NOTICE}*",
    ]
    return {
        "summary_markdown": _format_precheck_markdown(
            "AI Provenance, C2PA v2.5 & Forensics Playbook", findings, stats
        ),
        "findings": findings,
        "metrics": metrics,
    }


_EXTENDED_UK_US_PAIRS: Tuple[Tuple[str, str], ...] = _UK_US_PAIRS + (
    ("programme", "program"),
    ("catalogue", "catalog"),
    ("grey", "gray"),
    ("paediatric", "pediatric"),
    ("haemoglobin", "hemoglobin"),
    ("artefact", "artifact"),
    ("acknowledgement", "acknowledgment"),
    ("judgement", "judgment"),
    ("normalise", "normalize"),
    ("normalised", "normalized"),
    ("standardise", "standardize"),
    ("visualise", "visualize"),
    ("visualisation", "visualization"),
    ("generalise", "generalize"),
    ("generalisability", "generalizability"),
    ("prioritise", "prioritize"),
    ("prioritisation", "prioritization"),
    ("defence", "defense"),
    ("licence", "license"),
)


def _precheck_dialect_and_grammar_consistency_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    low = text.lower()
    findings: List[Dict[str, Any]] = []

    uk_hits: List[str] = []
    us_hits: List[str] = []
    for uk, us in _EXTENDED_UK_US_PAIRS:
        if re.search(rf"\b{uk}\b", low):
            uk_hits.append(uk)
        if re.search(rf"\b{us}\b", low):
            us_hits.append(us)

    mixed = bool(uk_hits and us_hits)
    dominant = "en-GB/ZA" if len(uk_hits) > len(us_hits) else ("en-US" if len(us_hits) > len(uk_hits) else "neutral")
    if mixed:
        findings.append({
            "severity": "warn",
            "category": "mixed_uk_us_spelling",
            "message": f"Mixed dialect spellings: UK({', '.join(f'`{w}`' for w in uk_hits[:5])}) vs US({', '.join(f'`{w}`' for w in us_hits[:5])}).",
        })

    double_spaces = len(re.findall(r"[^\n]  +[^\s]", text))
    repeats = [m.group(0) for m in _IMMEDIATE_REPEAT_RE.finditer(text)]
    unbalanced_parens = abs(text.count("(") - text.count(")"))
    has_straight_q = '"' in text
    has_curly_q = ("“" in text) or ("”" in text)
    quote_mixed = has_straight_q and has_curly_q

    if repeats:
        findings.append({
            "severity": "error",
            "category": "repeated_word",
            "message": f"Immediate duplicated word(s): {', '.join(f'`{r}`' for r in repeats[:5])}.",
        })
    if unbalanced_parens:
        findings.append({
            "severity": "warn",
            "category": "unbalanced_parentheses",
            "message": f"Parentheses imbalance detected (`(`={text.count('(')} vs `)`={text.count(')')}).",
        })
    if double_spaces:
        findings.append({
            "severity": "info",
            "category": "double_spaces",
            "message": f"Found {double_spaces} double-space typography glitch(es).",
        })
    if quote_mixed:
        findings.append({
            "severity": "info",
            "category": "mixed_quote_styles",
            "message": "Both straight (`\"`) and typographic curly (`“ ”`) quotes appear; standardise via Orthograph.",
        })

    metrics = {
        "target": target_label,
        "uk_hits": uk_hits,
        "us_hits": us_hits,
        "dominant_dialect": dominant,
        "dialect_mixed": mixed,
        "double_space_count": double_spaces,
        "repeated_word_count": len(repeats),
        "unbalanced_brackets": unbalanced_parens,
        "quote_style_mixed": quote_mixed,
    }
    stats = [
        f"Dominant dialect: **{dominant}** (UK={len(uk_hits)}, US={len(us_hits)}, mixed={mixed}) | Repeats: **{len(repeats)}** | Paren imbalance: **{unbalanced_parens}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Dialect & Grammar Consistency Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_readability_and_cognitive_load_coach(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    words = _WORD_RE.findall(text)
    sentences = _split_sentences(text)
    paragraphs = _extract_paragraphs(text)
    findings: List[Dict[str, Any]] = []

    n_words = len(words)
    n_sents = max(1, len(sentences))
    alpha_words = [w for w in words if w.isalpha()]
    n_alpha = max(1, len(alpha_words))
    syllables = sum(_estimate_syllables(w) for w in alpha_words)
    complex_words = sum(1 for w in alpha_words if _estimate_syllables(w) >= 3)
    char_count = sum(len(w) for w in alpha_words)

    wps = n_words / n_sents if n_words else 0.0
    spw = syllables / n_alpha if alpha_words else 0.0
    fre = round(206.835 - 1.015 * wps - 84.6 * spw, 1) if n_words else 0.0
    fkg = round(0.39 * wps + 11.8 * spw - 15.59, 1) if n_words else 0.0
    fog = round(0.4 * (wps + 100.0 * complex_words / n_alpha), 1) if n_words else 0.0
    ari = round(4.71 * (char_count / n_alpha) + 0.5 * wps - 21.43, 1) if n_words else 0.0

    sent_walls = [s for s in sentences if _word_count(s) > 35]
    para_walls = [p for p in paragraphs if _word_count(p) > 160]
    heavy_parens = [m.group(0) for m in re.finditer(r"\([^()]{90,}\)", text)]

    if sent_walls:
        findings.append({
            "severity": "warn",
            "category": "sentence_wall",
            "message": f"{len(sent_walls)} sentence wall(s) > 35 words increase reader working-memory load.",
        })
    if para_walls:
        findings.append({
            "severity": "warn",
            "category": "paragraph_wall",
            "message": f"{len(para_walls)} dense paragraph(s) > 160 words; split by sub-claim.",
        })
    if heavy_parens:
        findings.append({
            "severity": "info",
            "category": "heavy_parenthetical",
            "message": f"Found {len(heavy_parens)} long parenthetical aside(s) (>90 chars); promote to standalone sentences.",
        })
    if n_words >= 40 and fkg > 16.0:
        findings.append({
            "severity": "warn",
            "category": "high_grade_level",
            "message": f"Flesch-Kincaid Grade {fkg} (FRE={fre}, Fog={fog}) exceeds plain-English academic target (Grade 12–15).",
        })

    cog_score = max(0.0, min(100.0, round(60.0 + (fre * 0.4) - len(sent_walls) * 4 - len(para_walls) * 5, 1))) if n_words else 0.0
    metrics = {
        "target": target_label,
        "word_count": n_words,
        "sentence_count": len(sentences),
        "flesch_reading_ease": fre,
        "flesch_kincaid_grade": fkg,
        "gunning_fog": fog,
        "ari": ari,
        "sentence_wall_count": len(sent_walls),
        "heavy_parenthetical_count": len(heavy_parens),
        "paragraph_wall_count": len(para_walls),
        "cognitive_load_score": cog_score,
    }
    stats = [
        f"Scope: **{target_label}** | FRE: **{fre}** | FKG: **{fkg}** | Fog: **{fog}** | ARI: **{ari}** | Readability Score: **{cog_score}/100**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Readability & Cognitive-Load Coach", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_tone_and_audience_calibrator(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    words = _WORD_RE.findall(text)
    low = text.lower()
    findings: List[Dict[str, Any]] = []

    contractions = re.findall(r"\b(?:don't|can't|won't|isn't|aren't|wasn't|weren't|didn't|doesn't|it's|that's|we're|they're|i'm|you're)\b", low)
    informals = re.findall(r"\b(?:awesome|super|huge|stuff|things|gonna|wanna|pretty much|tons of|kind of|sort of|basically)\b", low)
    first_person = re.findall(r"\b(?:i|we|our|my|us)\b", low)
    exclamations = text.count("!")
    hyperbole = re.findall(r"\b(?:revolutionary|groundbreaking|unprecedented|flawless|perfectly|undeniably|best ever)\b", low)

    if contractions:
        findings.append({
            "severity": "info",
            "category": "contractions_in_register",
            "message": f"Detected {len(contractions)} contraction(s) (e.g. `{contractions[0]}`); expand for formal theses/journals.",
        })
    if informals:
        findings.append({
            "severity": "warn",
            "category": "informal_colloquialism",
            "message": f"Informal wording detected: {', '.join(f'`{w}`' for w in informals[:6])}.",
        })
    if hyperbole:
        findings.append({
            "severity": "warn",
            "category": "promotional_hyperbole",
            "message": f"Promotional/hyperbolic language detected: {', '.join(f'`{w}`' for w in hyperbole[:5])}; replace with measured evidence.",
        })
    if exclamations > 0:
        findings.append({
            "severity": "info",
            "category": "exclamation_tone",
            "message": f"Found {exclamations} exclamation mark(s); check suitability for target audience.",
        })

    if hyperbole and len(hyperbole) >= 2:
        reg = "promotional"
    elif contractions or informals:
        reg = "conversational"
    else:
        reg = "formal_academic"

    metrics = {
        "target": target_label,
        "word_count": len(words),
        "contraction_count": len(contractions),
        "informal_hits": informals,
        "first_person_count": len(first_person),
        "exclamation_count": exclamations,
        "hyperbole_hits": hyperbole,
        "detected_register": reg,
    }
    stats = [
        f"Detected register: **{reg}** | Contractions: **{len(contractions)}** | Informals: **{len(informals)}** | Hyperbole: **{len(hyperbole)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Tone & Audience Calibrator", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ------------------------------------------------------------------------------
# Suite D — Mathematical, Statistical & Empirical Integrity (New Pre-Checks)
# ------------------------------------------------------------------------------

def _precheck_statistical_rigour_and_fallacy_hunter(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    low = text.lower()
    findings: List[Dict[str, Any]] = []

    p_vals = re.findall(r"\bp\s*([<=>]+)\s*(0?\.\d+|1(?:\.0+)?|0)\b", low)
    p_zero = [f"p {op} {val}" for op, val in p_vals if op == "=" and float(val) == 0.0]
    out_of_range: List[str] = []
    for op, val in p_vals:
        fv = float(val)
        if fv > 1.0 or fv < 0.0:
            out_of_range.append(f"p {op} {val}")
    for m in re.finditer(r"\b(?:auc|auroc|f1|sensitivity|specificity|precision|recall|r\^?2)\s*=\s*(-?\d+(?:\.\d+)?)\b", low):
        fv = float(m.group(1))
        if fv < 0.0 or fv > 1.0:
            out_of_range.append(m.group(0))

    spin_hits = re.findall(
        r"\b(?:trend(?:ing|ed)?\s+toward\s+significance|marginally\s+significant|approached\s+significance|borderline\s+significant|nearly\s+significant)\b",
        low,
    )
    has_ci_es = bool(re.search(r"\b(?:95%\s*ci|confidence\s+interval|cohen'?s?\s*d|odds\s+ratio|hazard\s+ratio|effect\s+size|eta\s*squared|iqr)\b", low))
    has_mtc = bool(re.search(r"\b(?:bonferroni|benjamini|fdr|holm|false\s+discovery|multiple[\s\-]testing)\b", low))
    causal_overreach = [
        s for s in _split_sentences(text)
        if re.search(r"\b(?:correlat\w+|associat\w+)\b", s, re.IGNORECASE)
        and re.search(r"\b(?:causes?|caused|proves?|proved)\b", s, re.IGNORECASE)
    ]

    if p_zero:
        findings.append({
            "severity": "error",
            "category": "invalid_exact_zero_p",
            "message": f"Reported exact `{p_zero[0]}`; p-values cannot equal 0 exactly — report `< 0.001` or exact scientific notation.",
        })
    if out_of_range:
        findings.append({
            "severity": "error",
            "category": "out_of_range_statistic",
            "message": f"Statistic(s) outside valid [0, 1] bounds: {', '.join(f'`{x}`' for x in out_of_range[:5])}.",
        })
    if spin_hits:
        findings.append({
            "severity": "warn",
            "category": "non_significant_spin",
            "message": f"Detected {len(spin_hits)} non-significant spin phrase(s): {', '.join(f'`{s}`' for s in spin_hits[:4])}.",
        })
    if p_vals and not has_ci_es:
        findings.append({
            "severity": "warn",
            "category": "missing_effect_size_ci",
            "message": f"Found {len(p_vals)} p-value(s) without accompanying effect sizes or 95% confidence intervals.",
        })
    if len(p_vals) >= 4 and not has_mtc:
        findings.append({
            "severity": "warn",
            "category": "multiple_testing_risk",
            "message": f"{len(p_vals)} p-values reported with no multiple-testing correction (Bonferroni/Holm/FDR) mentioned.",
        })
    if causal_overreach:
        findings.append({
            "severity": "warn",
            "category": "correlation_causation_slip",
            "message": f"{len(causal_overreach)} sentence(s) conflate correlation/association with causation.",
        })

    metrics = {
        "target": target_label,
        "p_value_count": len(p_vals),
        "invalid_p_zero_count": len(p_zero),
        "spin_phrase_count": len(spin_hits),
        "has_effect_size_or_ci": has_ci_es,
        "has_multiple_testing_correction": has_mtc,
        "causal_overreach_count": len(causal_overreach),
        "out_of_range_metrics": out_of_range,
    }
    stats = [
        f"p-values: **{len(p_vals)}** | `p=0` errors: **{len(p_zero)}** | Out-of-bounds: **{len(out_of_range)}** | Spin phrases: **{len(spin_hits)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Statistical Rigour & Fallacy Hunter", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_equation_notation_and_symbol_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    clean_tex = _strip_latex_comments(_strip_verbatim_blocks(text))
    findings: List[Dict[str, Any]] = []

    eq_blocks = re.findall(r"\\begin\{(equation\*?|align\*?|gather\*?)\}([\s\S]*?)\\end\{\1\}", clean_tex)
    disp_blocks = re.findall(r"\\\[([\s\S]*?)\\\]", clean_tex)
    all_math_bodies = [b for _, b in eq_blocks] + disp_blocks

    eq_labels = [m.group(1) for m in _LATEX_LABEL_RE.finditer(clean_tex) if m.group(1).startswith("eq:")]
    refs_used = {m.group(1) for m in _LATEX_REF_RE.finditer(clean_tex)}
    unref_eqs = sorted(lbl for lbl in eq_labels if lbl not in refs_used)

    bare_funcs: List[str] = []
    unguarded_ops = 0
    for body in all_math_bodies:
        for fn in re.findall(r"(?<!\\)\b(sin|cos|tan|log|ln|exp|max|min|argmax|argmin)\s*\(", body):
            if fn not in bare_funcs:
                bare_funcs.append(fn)
        if (r"\frac{" in body or r"\log" in body) and not re.search(r"(?:> 0|\\neq 0|\\epsilon|\\varepsilon|10\^\{-|\+ 1)", body):
            unguarded_ops += 1

    # Track verbal symbol definitions ("where N denotes ...", "where P is ...") across text
    sym_defs: Dict[str, List[str]] = {}
    for m in re.finditer(
        r"\bwhere\s+\$?(\\[a-zA-Z]+|[A-Za-z])\$?\s+(?:is|denotes|represents)\s+(?:the\s+)?([a-zA-Z][a-zA-Z\-]*(?:\s+(?!and\b|or\b|where\b)[a-zA-Z\-]+){0,2})",
        clean_tex,
    ):
        sym = m.group(1)
        meaning = " ".join(m.group(2).lower().split()[:3])
        if meaning not in sym_defs.setdefault(sym, []):
            sym_defs[sym].append(meaning)
    collisions = {sym: meanings for sym, meanings in sym_defs.items() if len(meanings) > 1}

    if bare_funcs:
        findings.append({
            "severity": "warn",
            "category": "bare_math_operator",
            "message": f"Use upright LaTeX operators (`\\log`, `\\exp`, etc.) instead of italic bare functions: {', '.join(f'`{f}(`' for f in bare_funcs[:6])}.",
        })
    if unguarded_ops > 0:
        findings.append({
            "severity": "info",
            "category": "boundary_guard_check",
            "message": f"{unguarded_ops} display equation(s) with `\\frac` or `\\log` lack an inline denominator/domain guard (`> 0`, `\\neq 0`, `\\epsilon`).",
        })
    if collisions:
        sample = "; ".join(f"`{k}` -> {' vs '.join(v[:2])}" for k, v in list(collisions.items())[:4])
        findings.append({
            "severity": "warn",
            "category": "symbol_collision",
            "message": f"Cross-section mathematical symbol collision(s): {sample}.",
        })
    if unref_eqs:
        findings.append({
            "severity": "info",
            "category": "unreferenced_equation",
            "message": f"Labeled equation(s) never cross-referenced via `\\eqref`: {', '.join(f'`{e}`' for e in unref_eqs[:5])}.",
        })

    metrics = {
        "equation_block_count": len(all_math_bodies),
        "labeled_equations": len(eq_labels),
        "unreferenced_equations": unref_eqs,
        "bare_math_functions": bare_funcs,
        "unguarded_division_or_log": unguarded_ops,
        "symbol_definitions": sym_defs,
        "symbol_collisions": collisions,
    }
    stats = [
        f"Display equations: **{len(all_math_bodies)}** | Labeled: **{len(eq_labels)}** | Symbol collisions: **{len(collisions)}** | Bare funcs: **{len(bare_funcs)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Equation Notation & Symbol Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_methods_reproducibility_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    low = text.lower()
    findings: List[Dict[str, Any]] = []

    has_versions = bool(re.search(r"\bv?\d+\.\d+(?:\.\d+)?\b", text))
    mentions_ml = bool(re.search(r"\b(?:random forest|catboost|xgboost|neural|bootstrap|monte carlo|cross[\-\s]validation|kfold|train[\-/]test)\b", low))
    has_seed = bool(re.search(r"\b(?:random[\s_]seed|seed\s*=|deterministic|reproducib)\b", low))
    has_env = bool(re.search(r"\b(?:docker|singularity|apptainer|conda|container|requirements\.txt|nextflow|snakemake|renv)\b", low))
    path_leaks = _PERSONAL_PATH_RE.findall(text)

    score = 100.0
    if not has_versions and _word_count(text) >= 40:
        score -= 25.0
        findings.append({
            "severity": "warn",
            "category": "missing_software_versions",
            "message": "No software or package version numbers (e.g. `v1.2.3`) found; pin versions for FAIR reproducibility.",
        })
    if mentions_ml and not has_seed:
        score -= 25.0
        findings.append({
            "severity": "warn",
            "category": "missing_random_seed",
            "message": "Stochastic ML/resampling methods mentioned without declaring a fixed random seed or split strategy.",
        })
    if not has_env and _word_count(text) >= 40:
        score -= 20.0
        findings.append({
            "severity": "info",
            "category": "missing_environment_provenance",
            "message": "No container/environment provenance (Docker/Apptainer/Conda/lockfile) declared in Methods.",
        })
    if path_leaks:
        score -= 30.0
        findings.append({
            "severity": "error",
            "category": "personal_path_leak",
            "message": f"Detected {len(path_leaks)} hardcoded personal filesystem path(s) in prose; replace with relative/parameterised paths.",
        })

    metrics = {
        "target": target_label,
        "has_version_numbers": has_versions,
        "mentions_stochastic_ml": mentions_ml,
        "has_random_seed": has_seed,
        "has_env_provenance": has_env,
        "personal_path_leaks": len(path_leaks),
        "reproducibility_score_pct": max(0.0, round(score, 1)),
    }
    stats = [
        f"Reproducibility Score: **{metrics['reproducibility_score_pct']}%** | Versions: **{has_versions}** | Seed: **{has_seed}** | Env: **{has_env}** | Path leaks: **{len(path_leaks)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Methods Reproducibility Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_table_and_figure_caption_splitter(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    shelf_assets = list(bundle.get("shelf_assets") or [])
    findings: List[Dict[str, Any]] = []

    captions: List[Tuple[str, str]] = []
    for m in re.finditer(r"\\caption(?:\[[^\]]*\])?\{((?:[^{}]|\{[^{}]*\})*)\}", text):
        captions.append(("LaTeX \\caption", m.group(1).strip()))
    for m in re.finditer(r"^\s*\*\*(Figure|Table)\s+(\d+[A-Za-z]?)[:.\s]+\*\*\s*(.+)$", text, re.MULTILINE):
        captions.append((f"{m.group(1)} {m.group(2)}", m.group(3).strip()))
    for a in shelf_assets:
        cap = str(a.get("caption", "") or "").strip()
        if cap:
            captions.append((str(a.get("title", "Asset")), cap))

    overlong: List[str] = []
    missing_split: List[str] = []
    for lbl, cap in captions:
        wc = _word_count(cap)
        if wc > 90:
            overlong.append(f"`{lbl}` ({wc}w)")
        sents = _split_sentences(cap)
        if wc > 35 and len(sents) <= 1:
            missing_split.append(f"`{lbl}`")

    # Numbering gaps for Figure N and Table N
    gaps: List[str] = []
    for kind in ("Figure", "Table"):
        nums = sorted({
            int(m.group(1))
            for m in re.finditer(rf"\b{kind}\s+(\d+)\b", text)
        })
        for a, b in zip(nums, nums[1:]):
            if b > a + 1:
                gaps.append(f"{kind} {a}->{b}")

    if overlong:
        findings.append({
            "severity": "warn",
            "category": "overlong_caption",
            "message": f"{len(overlong)} caption(s) exceed 90 words ({', '.join(overlong[:4])}); split crisp 1-sentence title from legend/notes.",
        })
    if missing_split:
        findings.append({
            "severity": "info",
            "category": "missing_title_sentence",
            "message": f"Caption(s) lack a clean lead title sentence before legend details: {', '.join(missing_split[:4])}.",
        })
    if gaps:
        findings.append({
            "severity": "warn",
            "category": "caption_numbering_gap",
            "message": f"Display numbering gap(s) detected: {', '.join(gaps)}.",
        })

    metrics = {
        "caption_count": len(captions),
        "overlong_captions": len(overlong),
        "missing_title_split": len(missing_split),
        "numbering_gaps": gaps,
        "prose_caption_duplicates": 0,
    }
    stats = [
        f"Captions scanned: **{len(captions)}** | Overlong (>90w): **{len(overlong)}** | Numbering gaps: **{len(gaps)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Table & Figure Caption Splitter", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ------------------------------------------------------------------------------
# Suite E — Data Science, Spreadsheets, SQL & Visualisation Copilots (New Pre-Checks)
# ------------------------------------------------------------------------------

def _precheck_gridcalc_formula_and_budget_copilot(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    ds = bundle.get("data_studio")
    findings: List[Dict[str, Any]] = []

    formulas = re.findall(r"(?<![A-Za-z0-9_])=([A-Z][A-Z0-9_.]*\([^\s,;]{1,120}(?:[ \t]+[^\n]{1,40})?)", text)
    # Trim trailing prose punctuation after balanced closing paren
    formulas = [f.rstrip(".,;") for f in formulas]
    err_tokens = re.findall(r"#(?:REF!|DIV/0!|VALUE!|NAME\?|N/A|NUM!)", text)
    if ds and ds.get("has_dataset"):
        for row in (ds.get("sample_rows") or []):
            vals = row.values() if isinstance(row, dict) else row
            for cell in vals:
                err_tokens.extend(re.findall(r"#(?:REF!|DIV/0!|VALUE!|NAME\?|N/A|NUM!)", str(cell)))

    unguarded_divs = [f for f in formulas if "/" in f and "IFERROR" not in f.upper()]
    legacy_vlookup = [f for f in formulas if "VLOOKUP(" in f.upper()]
    unbalanced_parens = [f for f in formulas if f.count("(") != f.count(")")]
    num_cols = list((ds.get("numeric_stats") or {}).keys()) if (ds and ds.get("has_dataset")) else []

    if err_tokens:
        findings.append({
            "severity": "error",
            "category": "spreadsheet_error_token",
            "message": f"Detected {len(err_tokens)} CellMatrix formula error token(s): {', '.join(set(err_tokens))}.",
        })
    if unguarded_divs:
        findings.append({
            "severity": "warn",
            "category": "unguarded_division",
            "message": f"{len(unguarded_divs)} formula(s) divide without `IFERROR(...)` protection (e.g. `={unguarded_divs[0][:50]}`).",
        })
    if legacy_vlookup:
        findings.append({
            "severity": "info",
            "category": "legacy_vlookup",
            "message": f"{len(legacy_vlookup)} `VLOOKUP` call(s) found; prefer `XLOOKUP` or `INDEX/MATCH` in CellMatrix.",
        })
    if unbalanced_parens:
        findings.append({
            "severity": "error",
            "category": "formula_paren_mismatch",
            "message": f"{len(unbalanced_parens)} formula(s) have unbalanced parentheses.",
        })

    metrics = {
        "target": target_label,
        "formula_count": len(formulas),
        "spreadsheet_error_tokens": err_tokens,
        "unguarded_divisions": len(unguarded_divs),
        "legacy_vlookup_hits": len(legacy_vlookup),
        "unbalanced_formula_parens": len(unbalanced_parens),
        "dataset_numeric_columns": num_cols,
    }
    stats = [
        f"Formulas: **{len(formulas)}** | Error tokens: **{len(err_tokens)}** | Unguarded divisions: **{len(unguarded_divs)}** | CellMatrix numeric cols: **{len(num_cols)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("CellMatrix Formula & Budget Copilot", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_labbench_notebook_and_code_copilot(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    findings: List[Dict[str, Any]] = []

    blocks = _FENCED_CODE_RE.findall(text)
    py_blocks = [code for lang, code in blocks if lang.lower() in ("py", "python", "python3")]
    syntax_errs = 0
    unsafe_hits = 0
    silent_excepts = 0
    unseeded_rng = 0
    wildcard_imports = 0

    for lang, code in blocks:
        unsafe_hits += len(re.findall(r"\b(?:eval|exec)\s*\(|pickle\.loads\s*\(|shell\s*=\s*True|os\.system\s*\(", code))
        if re.search(r"\b(?:np\.random|random\.)\w+\(", code) and not re.search(r"\b(?:seed|default_rng)\s*\(", code):
            unseeded_rng += 1
        wildcard_imports += len(re.findall(r"^\s*from\s+\S+\s+import\s+\*", code, re.MULTILINE))
        if lang.lower() in ("py", "python", "python3"):
            try:
                tree = ast.parse(code)
                for node in ast.walk(tree):
                    if isinstance(node, ast.ExceptHandler) and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        silent_excepts += 1
            except SyntaxError as exc:
                syntax_errs += 1
                findings.append({
                    "severity": "error",
                    "category": "python_syntax_error",
                    "message": f"KernelPad Python block syntax error at line {exc.lineno}: {exc.msg}.",
                })

    if unsafe_hits:
        findings.append({
            "severity": "error",
            "category": "unsafe_code_primitive",
            "message": f"Detected {unsafe_hits} unsafe dynamic execution / shell pattern(s) inside code blocks.",
        })
    if silent_excepts:
        findings.append({
            "severity": "warn",
            "category": "silent_except_pass",
            "message": f"Detected {silent_excepts} silent `except: pass` block(s) in KernelPad Python code.",
        })
    if unseeded_rng:
        findings.append({
            "severity": "warn",
            "category": "unseeded_rng",
            "message": f"{unseeded_rng} code block(s) use RNG without setting a deterministic seed.",
        })
    if wildcard_imports:
        findings.append({
            "severity": "info",
            "category": "wildcard_import",
            "message": f"Found {wildcard_imports} `from ... import *` wildcard import(s).",
        })

    metrics = {
        "target": target_label,
        "code_block_count": len(blocks),
        "python_block_count": len(py_blocks),
        "syntax_error_count": syntax_errs,
        "unsafe_call_count": unsafe_hits,
        "silent_except_count": silent_excepts,
        "unseeded_rng_count": unseeded_rng,
        "wildcard_import_count": wildcard_imports,
    }
    stats = [
        f"Code blocks: **{len(blocks)}** (Python: {len(py_blocks)}) | Syntax errors: **{syntax_errs}** | Unsafe calls: **{unsafe_hits}** | Silent except: **{silent_excepts}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("KernelPad Notebook & Code Copilot", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_dataloom_etl_recipe_advisor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    ds = bundle.get("data_studio")
    _label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    findings: List[Dict[str, Any]] = []

    has_ds = bool(ds and ds.get("has_dataset"))
    ds_name = str(ds.get("name", "")) if has_ds else ""
    cols = list(ds.get("columns") or []) if has_ds else []
    row_count = int(ds.get("row_count", 0) or 0) if has_ds else 0
    dirty_cols: List[str] = []
    dup_cols: List[str] = []
    null_cells = 0
    ambig_dates = 0

    if has_ds:
        col_counts = Counter(c.strip().lower() for c in cols)
        dup_cols = sorted(c for c, cnt in col_counts.items() if cnt > 1)
        dirty_cols = [c for c in cols if c != c.strip() or re.search(r"[^A-Za-z0-9_]", c)]
        sentinels = {"", "na", "n/a", "nan", "null", "none", "-999", "?"}
        for row in (ds.get("sample_rows") or []):
            vals = row.values() if isinstance(row, dict) else row
            for v in vals:
                sv = "" if v is None else str(v).strip()
                if sv.lower() in sentinels:
                    null_cells += 1
                if re.match(r"^\d{1,2}/\d{1,2}/\d{2,4}$", sv):
                    ambig_dates += 1
    else:
        findings.append({
            "severity": "info",
            "category": "no_active_dataset",
            "message": "No active NodeStream/CellMatrix dataset loaded; load a CSV/TSV/XLSX table to profile ETL cleaning steps.",
        })

    if dup_cols:
        findings.append({
            "severity": "error",
            "category": "duplicate_columns",
            "message": f"Duplicate column name(s) detected: {', '.join(f'`{c}`' for c in dup_cols[:6])}.",
        })
    if dirty_cols:
        findings.append({
            "severity": "warn",
            "category": "messy_column_names",
            "message": f"{len(dirty_cols)} column(s) contain spaces/punctuation unsafe for StrataSQL SQL: {', '.join(f'`{c}`' for c in dirty_cols[:6])}.",
        })
    if null_cells:
        findings.append({
            "severity": "warn",
            "category": "null_sentinel_values",
            "message": f"Detected {null_cells} null/sentinel cell(s) in preview rows; add a NodeStream impute/filter step.",
        })
    if ambig_dates or re.search(r"\b\d{2}/\d{2}/\d{4}\b", text):
        findings.append({
            "severity": "info",
            "category": "ambiguous_date_format",
            "message": "Detected slash-formatted dates (`DD/MM/YYYY` vs `MM/DD/YYYY`); normalise to ISO-8601 (`YYYY-MM-DD`).",
        })

    metrics = {
        "has_dataset": has_ds,
        "dataset_name": ds_name,
        "row_count": row_count,
        "column_count": len(cols),
        "dirty_column_names": dirty_cols,
        "duplicate_columns": dup_cols,
        "null_sentinel_cells": null_cells,
        "ambiguous_dates": ambig_dates,
    }
    stats = [
        f"NodeStream table: **{ds_name or 'None'}** ({row_count} rows x {len(cols)} cols) | Dirty cols: **{len(dirty_cols)}** | Null cells: **{null_cells}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("NodeStream ETL Recipe Advisor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_vectorplot_and_flowsketch_designer(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    assets = list(bundle.get("shelf_assets") or [])
    ds = bundle.get("data_studio") or {}
    findings: List[Dict[str, Any]] = []

    lossy_assets: List[str] = []
    vector_assets: List[str] = []
    for a in assets:
        fp = str(a.get("file_path", "") or "").lower()
        title = str(a.get("title", "Asset"))
        if fp.endswith((".jpg", ".jpeg", ".bmp", ".gif")):
            lossy_assets.append(title)
        elif fp.endswith((".svg", ".pdf", ".eps")):
            vector_assets.append(title)

    mermaid_blocks = [code for lang, code in _FENCED_CODE_RE.findall(text) if lang.lower() == "mermaid"]
    mermaid_warns: List[str] = []
    supported_headers = ("flowchart", "graph", "sequencediagram", "statediagram", "classdiagram", "erdiagram", "xychart-beta")
    for idx, mcode in enumerate(mermaid_blocks, start=1):
        lines = [ln.strip() for ln in mcode.splitlines() if ln.strip() and not ln.strip().startswith("%%")]
        if not lines or not any(lines[0].lower().startswith(h) for h in supported_headers):
            mermaid_warns.append(f"Block #{idx}: missing/unsupported Schematica Mermaid diagram header.")
        if re.search(r"\[[^\]\"\n]*\([^)\n]+\)[^\]\"\n]*\]", mcode):
            mermaid_warns.append(f"Block #{idx}: unquoted parentheses inside `[...]` node label; wrap in quotes `[\"Label (info)\"]`.")
        sub_cnt = len(re.findall(r"^\s*subgraph\b", mcode, re.MULTILINE))
        end_cnt = len(re.findall(r"^\s*end\s*$", mcode, re.MULTILINE))
        if sub_cnt > end_cnt:
            mermaid_warns.append(f"Block #{idx}: unclosed `subgraph` ({sub_cnt} opened vs {end_cnt} `end`).")

    if lossy_assets:
        findings.append({
            "severity": "warn",
            "category": "lossy_raster_figure",
            "message": f"{len(lossy_assets)} figure(s) use lossy JPEG/BMP/GIF ({', '.join(f'`{x}`' for x in lossy_assets[:4])}); export SVG/PDF via ChromaPlot.",
        })
    for mw in mermaid_warns[:5]:
        findings.append({"severity": "warn", "category": "flowsketch_mermaid_syntax", "message": mw})
    if re.search(r"\bred\b.{0,25}\bgreen\b", text, re.IGNORECASE) and "okabe" not in text.lower() and "viridis" not in text.lower():
        findings.append({
            "severity": "info",
            "category": "colourblind_palette_hint",
            "message": "Red/green contrast detected; switch ChromaPlot/Schematica to Okabe-Ito or Viridis colourblind-safe palettes.",
        })

    metrics = {
        "shelf_asset_count": len(assets),
        "lossy_raster_assets": lossy_assets,
        "vector_assets": vector_assets,
        "mermaid_block_count": len(mermaid_blocks),
        "mermaid_syntax_warnings": mermaid_warns,
        "has_plot_config": bool(ds.get("plot_config")),
    }
    stats = [
        f"Assets: **{len(assets)}** (Vector: {len(vector_assets)}, Lossy: {len(lossy_assets)}) | Schematica Mermaid blocks: **{len(mermaid_blocks)}** (warnings: {len(mermaid_warns)})",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("ChromaPlot & Schematica Designer", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ------------------------------------------------------------------------------
# Suite F — Literature, Citations & Knowledge Management (New Pre-Checks)
# ------------------------------------------------------------------------------

def _precheck_literature_gap_and_synthesis_mapper(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, text, chapters = _select_target_prose(bundle, prefer_active=False)
    refs = list(bundle.get("references") or [])
    findings: List[Dict[str, Any]] = []

    cited = _extract_all_citations(text)
    years: List[int] = []
    for r in refs:
        m = re.search(r"\b(19\d{2}|20\d{2})\b", str(r.get("year", "") or ""))
        if m:
            years.append(int(m.group(1)))
    years.sort()
    median_year = years[len(years) // 2] if years else 0
    stale_cnt = sum(1 for y in years if y <= 2016)
    stale_pct = round(100.0 * stale_cnt / len(years), 1) if years else 0.0

    # Detect "Author (Year) ..." consecutive laundry-list sentences
    laundry_runs = 0
    streak = 0
    for sent in _split_sentences(text):
        if re.match(r"^[A-Z][a-z]+(?:\s+et\s+al\.?)?\s*\(\d{4}\)", sent):
            streak += 1
            if streak == 3:
                laundry_runs += 1
        else:
            streak = 0

    uncited_lit = [
        str(ch.get("title", "Chapter"))
        for ch in chapters
        if re.search(r"\b(?:literature|background|discussion|introduction)\b", str(ch.get("title", "")), re.IGNORECASE)
        and not _extract_all_citations(str(ch.get("text", "")))
    ]

    if uncited_lit:
        findings.append({
            "severity": "warn",
            "category": "uncited_literature_section",
            "message": f"Literature/Discussion chapter(s) contain 0 citations: {', '.join(f'`{c}`' for c in uncited_lit[:4])}.",
        })
    if laundry_runs > 0:
        findings.append({
            "severity": "warn",
            "category": "laundry_list_synthesis",
            "message": f"Detected {laundry_runs} consecutive `Author (Year)` laundry-list run(s); reorganise thematically around evidence gaps.",
        })
    if years and stale_pct >= 50.0:
        findings.append({
            "severity": "info",
            "category": "reference_recency",
            "message": f"{stale_pct}% of BiblioDesk references pre-date 2017 (median year {median_year}); verify recent literature coverage.",
        })

    metrics = {
        "total_references": len(refs),
        "cited_unique_count": len(cited),
        "year_min": years[0] if years else 0,
        "year_max": years[-1] if years else 0,
        "median_year": median_year,
        "stale_ref_pct": stale_pct,
        "laundry_list_runs": laundry_runs,
        "uncited_sections": uncited_lit,
    }
    stats = [
        f"BiblioDesk refs: **{len(refs)}** (cited: {len(cited)}) | Year range: **{metrics['year_min']}–{metrics['year_max']}** (median {median_year}) | Laundry-list runs: **{laundry_runs}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Literature Gap & Synthesis Mapper", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_nexusgraph_knowledge_linker(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    nodes = (
        list(binder.get("chapters") or [])
        + list(binder.get("research_notes") or [])
        + list(binder.get("characters_world") or [])
    )
    findings: List[Dict[str, Any]] = []

    title_map = {str(n.get("title", "")).strip().lower(): str(n.get("title", "")).strip() for n in nodes if n.get("title")}
    outgoing: Dict[str, List[str]] = {}
    incoming: Counter = Counter()
    all_links: List[str] = []
    broken_links: List[str] = []
    tag_forms: Dict[str, set] = {}
    unlinked_mentions: List[str] = []

    for n in nodes:
        src = str(n.get("title", "Node")).strip()
        txt = str(n.get("text", "") or "")
        links = [m.group(1).strip() for m in _WIKILINK_RE.finditer(txt)]
        outgoing[src] = links
        all_links.extend(links)
        for target in links:
            t_low = target.lower()
            if t_low not in title_map:
                if target not in broken_links:
                    broken_links.append(target)
            else:
                incoming[title_map[t_low]] += 1
        for tm in _HASHTAG_RE.finditer(txt):
            raw_tag = tm.group(1)
            tag_forms.setdefault(raw_tag.lower(), set()).add(raw_tag)
        # Unlinked mentions of other short node titles
        low_txt = txt.lower()
        for t_low, canonical in title_map.items():
            if canonical == src or len(canonical) < 5:
                continue
            if t_low in low_txt and f"[[{t_low}" not in low_txt:
                hint = f"`{src}` mentions `{canonical}`"
                if hint not in unlinked_mentions and len(unlinked_mentions) < 6:
                    unlinked_mentions.append(hint)

    orphans = [
        str(n.get("title", "Node"))
        for n in nodes
        if n.get("title") and not outgoing.get(str(n.get("title", "")).strip()) and incoming.get(str(n.get("title", "")).strip(), 0) == 0
    ]
    case_dup_tags = sorted(k for k, forms in tag_forms.items() if len(forms) > 1)

    if broken_links:
        findings.append({
            "severity": "error",
            "category": "broken_wikilink",
            "message": f"{len(broken_links)} broken ConceptWeb `[[wikilink]]`(s): {', '.join(f'`[[{b}]]`' for b in broken_links[:6])}.",
        })
    if orphans and len(nodes) >= 2:
        findings.append({
            "severity": "info",
            "category": "orphan_knowledge_nodes",
            "message": f"{len(orphans)}/{len(nodes)} node(s) have 0 wikilinks: {', '.join(f'`{o}`' for o in orphans[:5])}.",
        })
    if case_dup_tags:
        findings.append({
            "severity": "warn",
            "category": "tag_case_drift",
            "message": f"Tag case variants fragment ConceptWeb filters: {', '.join(f'`#{t}`' for t in case_dup_tags[:5])}.",
        })
    if unlinked_mentions:
        findings.append({
            "severity": "info",
            "category": "unlinked_mentions",
            "message": f"Suggested `[[wikilinks]]`: {'; '.join(unlinked_mentions[:4])}.",
        })

    metrics = {
        "node_count": len(nodes),
        "wikilink_count": len(all_links),
        "broken_wikilinks": broken_links,
        "orphan_nodes": orphans,
        "tag_count": len(tag_forms),
        "case_duplicate_tags": case_dup_tags,
        "suggested_unlinked_mentions": unlinked_mentions,
    }
    stats = [
        f"ConceptWeb nodes: **{len(nodes)}** | Wikilinks: **{len(all_links)}** (broken: {len(broken_links)}) | Orphans: **{len(orphans)}** | Tags: **{len(tag_forms)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("ConceptWeb Knowledge Linker", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_memodeck_study_card_generator(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    refs = list(bundle.get("references") or [])
    findings: List[Dict[str, Any]] = []

    def_hits = re.findall(r"\b[A-Z][A-Za-z0-9\-\s]{2,40}\s+(?:is defined as|refers to|denotes)\s+[^.!?\n]{8,120}", text)
    acr_defs = _ACRONYM_DEF_RE.findall(text)
    num_sents = [s for s in _split_sentences(text) if _NUMBER_UNIT_RE.search(s)]
    eq_hits = re.findall(r"\\begin\{(?:equation|align)\*?\}|\$\$", text)
    highlights = [
        str(h.get("quote", "")).strip()
        for r in refs
        for h in (r.get("highlights") or [])
        if str(h.get("quote", "")).strip()
    ]

    for d in def_hits[:4]:
        findings.append({"severity": "info", "category": "definition_card_seed", "message": f"Q/A card seed: {d[:100]}"})
    for q in highlights[:3]:
        findings.append({"severity": "info", "category": "highlight_card_seed", "message": f"Highlight cloze seed: \"{q[:100]}\""})
    if not (def_hits or acr_defs or num_sents or highlights):
        findings.append({
            "severity": "info",
            "category": "sparse_card_anchors",
            "message": "Few explicit definitions or numeric facts detected; add key concept statements or PaperScope PDF highlights for RecallCards.",
        })

    rec_cards = min(25, len(def_hits) + len(acr_defs) + min(8, len(num_sents)) + min(6, len(highlights)) + len(eq_hits))
    metrics = {
        "target": target_label,
        "definition_candidates": len(def_hits) + len(acr_defs),
        "numeric_fact_candidates": len(num_sents),
        "highlight_candidates": len(highlights),
        "equation_candidates": len(eq_hits),
        "recommended_card_count": rec_cards,
    }
    stats = [
        f"Scope: **{target_label}** | RecallCards seeds: **{metrics['definition_candidates']}** definitions, **{len(num_sents)}** quantitative facts, **{len(highlights)}** highlights -> **{rec_cards} suggested card(s)**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("RecallCards Study Card Generator", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ------------------------------------------------------------------------------
# Suite G — LaTeX, OOXML, Print & Typesetting QA (New Pre-Checks)
# ------------------------------------------------------------------------------

def _precheck_typeset_latex_log_troubleshooter(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    diag = bundle.get("diagnostics") if isinstance(bundle.get("diagnostics"), dict) else {}
    log_blobs: List[str] = [text]
    for _cat, entries in (diag.get("sections") or {}).items():
        for e in (entries or []):
            log_blobs.append(str(e))
    combined = "\n".join(log_blobs)
    clean_tex = _strip_latex_comments(_strip_verbatim_blocks(text))
    findings: List[Dict[str, Any]] = []

    fatal_errs = re.findall(
        r"(?:!\s*Undefined control sequence|!\s*Missing \$ inserted|!\s*Emergency stop|!\s*LaTeX Error:[^\n]{3,80}|!\s*Extra alignment tab)",
        combined,
    )
    overfull_hits = re.findall(r"Overfull \\hbox \([^)]+\)", combined)
    undef_ref_w = re.findall(r"LaTeX Warning: Reference `[^']+'[^\n]*undefined", combined)
    undef_cite_w = re.findall(r"(?:LaTeX|Package biblatex) Warning: Citation `[^']+'[^\n]*undefined", combined)

    # Check unescaped special chars (`&`, `%`) in plain text outside math/tables/comments
    non_table_tex = re.sub(r"\\begin\{tabular[\s\S]*?\\end\{tabular\*?\}", " ", clean_tex)
    non_math_tex = re.sub(r"\$[^$\n]+\$", " ", non_table_tex)
    unescaped_special = re.findall(r"(?<!\\)[_#](?=[A-Za-z0-9])", non_math_tex) if "\\" in text else []

    missing_pkgs: List[str] = []
    if r"\toprule" in clean_tex and "booktabs" not in clean_tex and r"\documentclass" in clean_tex:
        missing_pkgs.append("booktabs")
    if r"\href{" in clean_tex and "hyperref" not in clean_tex and r"\documentclass" in clean_tex:
        missing_pkgs.append("hyperref")
    if r"\includegraphics" in clean_tex and "graphicx" not in clean_tex and r"\documentclass" in clean_tex:
        missing_pkgs.append("graphicx")

    if fatal_errs:
        findings.append({
            "severity": "error",
            "category": "latex_fatal_error",
            "message": f"{len(fatal_errs)} fatal TeXAtelier compile error(s), e.g. `{fatal_errs[0][:75]}`.",
        })
    if overfull_hits:
        findings.append({
            "severity": "warn",
            "category": "overfull_hbox",
            "message": f"{len(overfull_hits)} `Overfull \\hbox` margin overflow warning(s); adjust line breaks or column widths.",
        })
    if undef_ref_w or undef_cite_w:
        findings.append({
            "severity": "warn",
            "category": "undefined_log_ref_or_cite",
            "message": f"Log reports {len(undef_ref_w)} undefined ref(s) and {len(undef_cite_w)} undefined citation(s); rerun biber + pdflatex.",
        })
    if unescaped_special:
        findings.append({
            "severity": "warn",
            "category": "unescaped_latex_special",
            "message": f"Found {len(unescaped_special)} potentially unescaped `_` or `#` character(s) outside math/tables.",
        })
    if missing_pkgs:
        findings.append({
            "severity": "warn",
            "category": "missing_latex_package",
            "message": f"Macros used without preamble `\\usepackage`: {', '.join(f'`{p}`' for p in missing_pkgs)}.",
        })

    metrics = {
        "fatal_error_count": len(fatal_errs),
        "overfull_hbox_count": len(overfull_hits),
        "undefined_ref_warnings": len(undef_ref_w),
        "undefined_cite_warnings": len(undef_cite_w),
        "unescaped_special_chars": len(unescaped_special),
        "missing_package_hints": missing_pkgs,
    }
    stats = [
        f"Fatal errors: **{len(fatal_errs)}** | Overfull hbox: **{len(overfull_hits)}** | Undef refs/cites: **{len(undef_ref_w) + len(undef_cite_w)}** | Missing pkgs: **{len(missing_pkgs)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("TeXAtelier LaTeX Log Troubleshooter", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_folio_docx_and_print_layout_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    findings: List[Dict[str, Any]] = []

    headings = _extract_headings(text)
    skips = 0
    for (l1, _), (l2, _) in zip(headings, headings[1:]):
        if l2 > l1 + 1:
            skips += 1

    # Orphan heading check: two consecutive Markdown headings with no body lines between them
    lines = text.splitlines()
    orphan_headings = 0
    prev_was_heading = False
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        is_h = bool(re.match(r"^#{1,6}\s+", s))
        if is_h and prev_was_heading:
            orphan_headings += 1
        prev_was_heading = is_h

    # Wide Markdown tables (>7 cols) outside landscape sections
    wide_portrait_tables = 0
    in_landscape = False
    for ln in lines:
        if re.search(r"<!--\s*section:landscape\s*-->|\\begin\{landscape\}", ln, re.IGNORECASE):
            in_landscape = True
        elif re.search(r"<!--\s*section:portrait\s*-->|\\end\{landscape\}", ln, re.IGNORECASE):
            in_landscape = False
        elif ln.strip().startswith("|") and re.search(r"\|\s*:?---+:?\s*\|", ln):
            cols = max(0, len([c for c in ln.strip().strip("|").split("|") if c.strip()]))
            if cols > 7 and not in_landscape:
                wide_portrait_tables += 1

    land_cnt = len(re.findall(r"<!--\s*section:landscape\s*-->", text, re.IGNORECASE))
    port_cnt = len(re.findall(r"<!--\s*section:portrait\s*-->", text, re.IGNORECASE))
    orient_imbalance = abs(land_cnt - port_cnt)
    manual_breaks = len(re.findall(r"(?:\\newpage|\\pagebreak|<!--\s*pagebreak\s*-->)", text, re.IGNORECASE))
    raw_leaks = len(re.findall(r"\\(?:textbf|emph|section)\{[^}]*\}", text)) if "##" in text else 0

    if skips:
        findings.append({
            "severity": "warn",
            "category": "docx_toc_heading_skip",
            "message": f"{skips} heading level skip(s) disrupt CodexPage native Word Heading 1–4 TOC hierarchy.",
        })
    if wide_portrait_tables:
        findings.append({
            "severity": "warn",
            "category": "wide_table_portrait_overflow",
            "message": f"{wide_portrait_tables} wide table(s) (>7 columns) sit on portrait pages; wrap in `<!-- section:landscape -->` to avoid font minification.",
        })
    if orient_imbalance:
        findings.append({
            "severity": "warn",
            "category": "orientation_imbalance",
            "message": f"Landscape ({land_cnt}) vs portrait ({port_cnt}) section markers are unbalanced.",
        })
    if orphan_headings:
        findings.append({
            "severity": "info",
            "category": "orphan_heading_stack",
            "message": f"{orphan_headings} stacked heading(s) have no bridging prose between them.",
        })
    if manual_breaks >= 5:
        findings.append({
            "severity": "info",
            "category": "manual_pagebreak_spam",
            "message": f"Found {manual_breaks} hard page breaks; prefer native `keepNext` / chapter break styling in CodexPage.",
        })

    metrics = {
        "target": target_label,
        "heading_skips": skips,
        "orphan_headings": orphan_headings,
        "wide_tables_in_portrait": wide_portrait_tables,
        "orientation_imbalance": orient_imbalance,
        "manual_break_spam": manual_breaks,
        "raw_markup_leaks": raw_leaks,
    }
    stats = [
        f"Heading skips: **{skips}** | Wide portrait tables: **{wide_portrait_tables}** | Orientation imbalance: **{orient_imbalance}** | Stacked headings: **{orphan_headings}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("CodexPage DOCX & Print Layout Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_booktabs_and_table_clarity_refiner(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    clean_tex = _strip_latex_comments(_strip_verbatim_blocks(text))
    findings: List[Dict[str, Any]] = []

    tex_tables = _extract_tabular_blocks(clean_tex)
    vert_rules = sum(1 for _e, spec, _b in tex_tables if _has_top_level_vertical_rule(spec))
    hline_tables = sum(1 for _e, _s, body in tex_tables if r"\hline" in body)
    resize_hits = len(re.findall(r"\\(?:resizebox|scalebox)\s*\{", clean_tex))

    # Parse Markdown pipe tables
    lines = text.splitlines()
    md_tables = 0
    malformed_md = 0
    prose_wall_cells = 0
    i = 0
    while i < len(lines):
        if lines[i].strip().startswith("|") and i + 1 < len(lines) and re.search(r"\|\s*:?---+:?\s*\|", lines[i + 1]):
            md_tables += 1
            header_cols = len([c for c in lines[i].strip().strip("|").split("|")])
            j = i + 2
            bad_row = False
            while j < len(lines) and lines[j].strip().startswith("|"):
                cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                if len(cells) != header_cols:
                    bad_row = True
                for cell in cells:
                    if _word_count(cell) > 25:
                        prose_wall_cells += 1
                j += 1
            if bad_row:
                malformed_md += 1
            i = j
            continue
        i += 1

    if vert_rules:
        findings.append({
            "severity": "warn",
            "category": "booktabs_vertical_rules",
            "message": f"{vert_rules}/{len(tex_tables)} LaTeX table(s) use vertical rules `|`; remove them for publication-grade Tabularium booktabs.",
        })
    if hline_tables:
        findings.append({
            "severity": "warn",
            "category": "booktabs_hline",
            "message": f"{hline_tables}/{len(tex_tables)} LaTeX table(s) use `\\hline`; replace with `\\toprule`, `\\midrule`, `\\bottomrule`.",
        })
    if resize_hits:
        findings.append({
            "severity": "warn",
            "category": "resizebox_font_minification",
            "message": f"Detected {resize_hits} `\\resizebox`/`\\scalebox` wrapper(s) risking silent font minification below 6.5 pt.",
        })
    if malformed_md:
        findings.append({
            "severity": "error",
            "category": "malformed_markdown_table",
            "message": f"{malformed_md}/{md_tables} Markdown table(s) have mismatched column counts across rows.",
        })
    if prose_wall_cells:
        findings.append({
            "severity": "info",
            "category": "prose_wall_table_cell",
            "message": f"{prose_wall_cells} table cell(s) exceed 25 words; tighten cells for Tabularium readability.",
        })

    metrics = {
        "latex_table_count": len(tex_tables),
        "markdown_table_count": md_tables,
        "vertical_rule_tables": vert_rules,
        "hline_tables": hline_tables,
        "resizebox_minification_hits": resize_hits,
        "malformed_md_tables": malformed_md,
        "prose_wall_cells": prose_wall_cells,
    }
    stats = [
        f"Tabularium tables: **{len(tex_tables)}** LaTeX, **{md_tables}** Markdown | Vertical rules: **{vert_rules}** | `\\hline`: **{hline_tables}** | Resizebox: **{resize_hits}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Booktabs & Table Clarity Refiner", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_pressforge_epub_and_print_preflight(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    project = bundle.get("project")
    all_text = "\n\n".join(str(c.get("text", "") or "") for c in chapters)
    findings: List[Dict[str, Any]] = []

    empty_chs = [str(c.get("title", "Chapter")) for c in chapters if _word_count(str(c.get("text", ""))) == 0]
    missing_alt = 0
    external_imgs: List[str] = []
    for alt, url in _MARKDOWN_IMG_RE.findall(all_text):
        if not alt.strip():
            missing_alt += 1
        if re.match(r"^https?://", url.strip(), re.IGNORECASE):
            external_imgs.append(url.strip())

    missing_meta: List[str] = []
    if project is not None:
        if not str(getattr(project, "title", "") or "").strip():
            missing_meta.append("title")
        if not str(getattr(project, "author", "") or "").strip():
            missing_meta.append("author")

    if empty_chs:
        findings.append({
            "severity": "warn",
            "category": "empty_epub_spine_chapter",
            "message": f"{len(empty_chs)} empty chapter(s) would emit blank Bookwright EPUB3 spine pages: {', '.join(f'`{c}`' for c in empty_chs[:4])}.",
        })
    if missing_alt:
        findings.append({
            "severity": "warn",
            "category": "epub_accessibility_alt_text",
            "message": f"{missing_alt} embedded image(s) lack alt-text descriptions required for EPUB3 accessibility.",
        })
    if external_imgs:
        findings.append({
            "severity": "error",
            "category": "external_hotlinked_image",
            "message": f"{len(external_imgs)} external HTTP(S) image URL(s) break offline Bookwright EPUB/print packages.",
        })
    if missing_meta:
        findings.append({
            "severity": "warn",
            "category": "missing_publication_metadata",
            "message": f"Missing EPUB/print metadata field(s): {', '.join(missing_meta)}.",
        })

    preflight_pass = not (external_imgs or missing_meta or empty_chs)
    metrics = {
        "chapter_count": len(chapters),
        "empty_chapters": empty_chs,
        "missing_alt_text_images": missing_alt,
        "external_image_urls": external_imgs,
        "missing_metadata_fields": missing_meta,
        "preflight_pass": preflight_pass,
    }
    stats = [
        f"Bookwright preflight: **{'PASS' if preflight_pass else 'NEEDS FIXES'}** | Chapters: **{len(chapters)}** | Missing alt-text: **{missing_alt}** | External image URLs: **{len(external_imgs)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Bookwright EPUB & Print Preflight", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ------------------------------------------------------------------------------
# Suite H — Peer Review, Viva Defence & Publication Strategy (New Pre-Checks)
# ------------------------------------------------------------------------------

def _precheck_viva_voce_oral_defence_coach(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    all_text = "\n\n".join(str(c.get("text", "") or "") for c in chapters)
    low = all_text.lower()
    total_words = _word_count(all_text)
    findings: List[Dict[str, Any]] = []

    has_lim = "limitation" in low
    has_ablation = bool(re.search(r"\b(?:ablation|sensitivity analysis|robustness|subgroup|cross[\-\s]validation)\b", low))
    has_future = bool(re.search(r"\b(?:future work|future research|further study|next steps)\b", low))

    hotspots = 0
    if not has_lim:
        hotspots += 1
        findings.append({
            "severity": "warn",
            "category": "viva_limitations_exposure",
            "message": "No explicit Limitations section found; examiners will probe methodological boundaries first.",
        })
    if not has_ablation:
        hotspots += 1
        findings.append({
            "severity": "warn",
            "category": "viva_sensitivity_backup",
            "message": "No ablation or sensitivity-analysis anchors detected; prepare backup slides defending parameter choices.",
        })
    if not has_future:
        hotspots += 1
        findings.append({
            "severity": "info",
            "category": "viva_future_work",
            "message": "Add concise Future Work points to close the oral defence with forward research trajectory.",
        })

    oral_minutes = round(total_words / 130.0, 1) if total_words else 0.0
    if oral_minutes > 25.0:
        findings.append({
            "severity": "info",
            "category": "talk_pacing_condensation",
            "message": f"Full text (~{total_words:,} words) equates to ~{oral_minutes} min at 130 wpm; distil PodiumStage viva deck to 15–20 min (~2,200 spoken words).",
        })

    metrics = {
        "chapter_count": len(chapters),
        "total_words": total_words,
        "estimated_oral_minutes_at_130wpm": oral_minutes,
        "has_limitations": has_lim,
        "has_ablation_or_sensitivity": has_ablation,
        "has_future_work": has_future,
        "hotspot_count": hotspots,
    }
    stats = [
        f"Chapters: **{len(chapters)}** ({total_words:,}w) | Limitations: **{has_lim}** | Ablation/Sensitivity: **{has_ablation}** | Defence hotspots: **{hotspots}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Viva Voce Oral Defence Coach", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_journal_submission_and_reporting_gate(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    assets = list(bundle.get("shelf_assets") or [])
    all_text = "\n\n".join(str(c.get("text", "") or "") for c in chapters)
    low = all_text.lower()
    findings: List[Dict[str, Any]] = []

    # Locate Abstract text either in an Abstract chapter or under an Abstract heading
    abstract_text = ""
    for ch in chapters:
        if "abstract" in str(ch.get("title", "")).lower():
            abstract_text = str(ch.get("text", "") or "")
            break
    if not abstract_text:
        m_abs = re.search(r"(?:^#+\s*Abstract\s*\n|\\begin\{abstract\})([\s\S]{20,2500}?)(?:\n#+\s|\\end\{abstract\}|\Z)", all_text, re.IGNORECASE)
        if m_abs:
            abstract_text = m_abs.group(1)

    abs_words = _word_count(abstract_text)
    abs_has_cites = bool(_extract_all_citations(abstract_text))
    body_words = _word_count(all_text)
    display_items = len(assets) + len(re.findall(r"\\begin\{(?:figure|table)\*?\}", all_text))

    mandatory_checks = {
        "ethics_approval": bool(re.search(r"\b(?:ethics|irb|hrec|rec\b|institutional review)\b", low)),
        "data_availability": bool(re.search(r"\b(?:data availability|available upon request|zenodo|repository|accession)\b", low)),
        "code_availability": bool(re.search(r"\b(?:code availability|github|gitlab|open[\-\s]source|mit license|apache)\b", low)),
        "competing_interests": bool(re.search(r"\b(?:competing interests|conflict of interest|declare no competing)\b", low)),
        "funding_statement": bool(re.search(r"\b(?:funding|grant|supported by|acknowledgements)\b", low)),
    }
    missing_mandatory = sorted(k for k, ok in mandatory_checks.items() if not ok)
    guidelines = sorted(
        g for g in ("CONSORT", "STROBE", "PRISMA", "STARD", "TRIPOD", "ARRIVE", "DOME")
        if re.search(rf"\b{g}\b", all_text)
    )

    if abs_words == 0:
        findings.append({
            "severity": "warn",
            "category": "missing_abstract",
            "message": "No Abstract section found; required by all target journal submission portals.",
        })
    elif abs_words > 300:
        findings.append({
            "severity": "warn",
            "category": "abstract_word_cap",
            "message": f"Abstract has {abs_words} words (>300-word journal ceiling); tighten to <=250 words.",
        })
    if abs_has_cites:
        findings.append({
            "severity": "warn",
            "category": "citation_in_abstract",
            "message": "Citation key detected inside Abstract; most journals prohibit citations in abstracts.",
        })
    if missing_mandatory:
        findings.append({
            "severity": "warn",
            "category": "missing_governance_sections",
            "message": f"Missing mandatory journal declaration(s): {', '.join(f'`{m}`' for m in missing_mandatory)}.",
        })
    if display_items > 8:
        findings.append({
            "severity": "info",
            "category": "display_item_quota",
            "message": f"{display_items} display items detected; move secondary items to Supplementary Material to meet typical 6–8 item quotas.",
        })

    readiness = round(100.0 * (len(mandatory_checks) - len(missing_mandatory)) / len(mandatory_checks), 1)
    metrics = {
        "body_words": body_words,
        "abstract_words": abs_words,
        "abstract_has_citations": abs_has_cites,
        "display_item_count": display_items,
        "missing_mandatory_sections": missing_mandatory,
        "reporting_guidelines_detected": guidelines,
        "submission_readiness_pct": readiness,
    }
    stats = [
        f"Body: **{body_words:,}w** | Abstract: **{abs_words}w** | Governance readiness: **{readiness}%** | Display items: **{display_items}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Journal Submission & Reporting Gate", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ------------------------------------------------------------------------------
# Suite I — Privacy, Governance & Collaboration Safety (New Pre-Checks)
# ------------------------------------------------------------------------------

def _precheck_privacy_phi_popia_deid_reviewer(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    binder = bundle.get("binder") or {}
    notes_txt = "\n".join(str(r.get("text", "") or "") for r in (binder.get("research_notes") or []))
    corpus = f"{text}\n{notes_txt}"
    findings: List[Dict[str, Any]] = []

    sa_ids = [m.group(1) for m in _SA_ID_CANDIDATE_RE.finditer(corpus) if _is_valid_luhn_sa_id(m.group(1))]
    emails = _EMAIL_RE.findall(corpus)
    phones = _PHONE_RE.findall(corpus)
    ssns = _SSN_RE.findall(corpus)
    phi_labels = re.findall(r"\b(?:Patient\s+Name|MRN|Medical\s+Record\s+No|Date\s+of\s+Birth|DOB|National\s+ID)\s*[:=]\s*[^\n,;]{2,40}", corpus, re.IGNORECASE)
    personal_paths = _PERSONAL_PATH_RE.findall(corpus)
    secrets = _SECRET_TOKEN_RE.findall(corpus)

    # Always redact matched identifiers/secrets in finding messages!
    if sa_ids:
        findings.append({
            "severity": "error",
            "category": "sa_id_number_detected",
            "message": f"SentinelScan detected {len(sa_ids)} Luhn-valid 13-digit South African ID number(s) [REDACTED]; remove under POPIA.",
        })
    if ssns or phi_labels:
        findings.append({
            "severity": "error",
            "category": "direct_phi_identifier",
            "message": f"Detected {len(ssns) + len(phi_labels)} direct PHI label/ID entry/entries [REDACTED]; replace with pseudonymised study codes.",
        })
    if secrets:
        findings.append({
            "severity": "error",
            "category": "leaked_credential_secret",
            "message": f"KeystoneLock/SentinelScan detected {len(secrets)} credential/API-key/private-key token(s) [REDACTED]; revoke and purge immediately.",
        })
    if personal_paths:
        findings.append({
            "severity": "warn",
            "category": "personal_filesystem_path",
            "message": f"Detected {len(personal_paths)} personal workstation path(s) [REDACTED]; scrub before public or examiner sharing.",
        })
    if emails or phones:
        findings.append({
            "severity": "info",
            "category": "contact_pii_check",
            "message": f"Found {len(emails)} email address(es) and {len(phones)} phone-number candidate(s); verify only author/correspondence contacts remain.",
        })

    clean = not (sa_ids or ssns or phi_labels or secrets or personal_paths)
    metrics = {
        "sa_id_hits": len(sa_ids),
        "ssn_hits": len(ssns),
        "email_hits": len(emails),
        "phone_hits": len(phones),
        "phi_label_hits": len(phi_labels),
        "personal_path_hits": len(personal_paths),
        "secret_token_hits": len(secrets),
        "privacy_clean": clean,
    }
    stats = [
        f"SentinelScan Privacy Gate: **{'PASS' if clean else 'BLOCKED'}** | SA-IDs: **{len(sa_ids)}** | PHI labels: **{len(phi_labels)}** | Secrets: **{len(secrets)}** | Personal paths: **{len(personal_paths)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Privacy, PHI & POPIA De-Identification Reviewer", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_ethics_consent_and_ai_governance_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    low = text.lower()
    findings: List[Dict[str, Any]] = []

    has_ethics = bool(re.search(r"\b(?:hrec|irb|ethics\s+(?:clearance|approval|committee)|protocol\s+(?:no|number|#))\b", low))
    has_consent = bool(re.search(r"\b(?:informed\s+consent|written\s+consent|waiver\s+of\s+consent|assent)\b", low))
    has_gov = bool(re.search(r"\b(?:popia|gdpr|hipaa|data\s+sovereignty|pseudonymis|de[\-\s]identif|access\s+committee)\b", low))
    has_ai_decl = bool(re.search(r"\b(?:ai\s+(?:assistance|disclosure|declaration|governance|policy)|generative\s+ai|localmuse)\b", low))
    ai_leaks = re.findall(r"(?:as an ai language model|certainly!\s+here is|i cannot browse the internet|here is a rewritten version)", low)
    placeholders = re.findall(r"\[(?:INSERT|TODO|TBD|ADD|PLACEHOLDER)[^\]]{0,40}\]", text, re.IGNORECASE)

    if not has_ethics:
        findings.append({
            "severity": "warn",
            "category": "missing_ethics_clearance",
            "message": "No ethics committee clearance / protocol identifier (HREC/IRB) found in manuscript.",
        })
    if not has_consent:
        findings.append({
            "severity": "warn",
            "category": "missing_consent_statement",
            "message": "No informed consent or consent-waiver statement detected.",
        })
    if not has_gov:
        findings.append({
            "severity": "info",
            "category": "data_governance_clause",
            "message": "Add explicit data sovereignty / de-identification compliance clause (POPIA/GDPR/HIPAA).",
        })
    if ai_leaks:
        findings.append({
            "severity": "error",
            "category": "unedited_ai_artifact",
            "message": f"Detected {len(ai_leaks)} unedited LLM assistant preamble/artifact phrase(s); purge immediately.",
        })
    if placeholders:
        findings.append({
            "severity": "warn",
            "category": "unresolved_placeholders",
            "message": f"Found {len(placeholders)} bracketed placeholder(s), e.g. `{placeholders[0]}`.",
        })

    metrics = {
        "has_ethics_clearance": has_ethics,
        "has_consent_statement": has_consent,
        "has_data_governance": has_gov,
        "has_ai_disclosure": has_ai_decl,
        "unedited_ai_artifacts": len(ai_leaks),
        "placeholder_brackets": len(placeholders),
    }
    stats = [
        f"Ethics: **{has_ethics}** | Consent: **{has_consent}** | Data Gov: **{has_gov}** | AI Disclosure: **{has_ai_decl}** | Unedited AI leaks: **{len(ai_leaks)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Ethics, Consent & AI Governance Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_three_way_merge_and_review_mediator(bundle: Dict[str, Any]) -> Dict[str, Any]:
    _label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    findings: List[Dict[str, Any]] = []

    conflict_starts = len(re.findall(r"^<<<<<<<", text, re.MULTILINE))
    conflict_ends = len(re.findall(r"^>>>>>>>", text, re.MULTILINE))
    ins = _extract_delimited_spans(text, "{++", "++}")
    dels = _extract_delimited_spans(text, "{--", "--}")
    subs = _extract_delimited_spans(text, "{~~", "~~}")
    cmts = _extract_delimited_spans(text, "{>>", "<<}")

    if conflict_starts or conflict_ends:
        findings.append({
            "severity": "error",
            "category": "unresolved_three_way_conflict",
            "message": f"DeltaTrace detected {max(conflict_starts, conflict_ends)} unresolved 3-way merge conflict block(s) (`<<<<<<<` / `>>>>>>>`).",
        })
    total_open = len(ins) + len(dels) + len(subs) + len(cmts)
    if total_open > 0:
        findings.append({
            "severity": "info",
            "category": "open_criticmarkup_reviews",
            "message": f"{total_open} open SprintBoard/CriticMarkup review item(s): +{len(ins)} ins, -{len(dels)} del, ~{len(subs)} sub, {len(cmts)} comments.",
        })

    merge_ready = (conflict_starts == 0 and conflict_ends == 0)
    metrics = {
        "merge_conflict_blocks": max(conflict_starts, conflict_ends),
        "critic_insertions": len(ins),
        "critic_deletions": len(dels),
        "critic_substitutions": len(subs),
        "critic_comments": len(cmts),
        "total_open_review_items": total_open,
        "merge_ready": merge_ready,
    }
    stats = [
        f"DeltaTrace Merge Status: **{'READY' if merge_ready else 'CONFLICTED'}** | Conflict blocks: **{metrics['merge_conflict_blocks']}** | Open review items: **{total_open}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Three-Way Merge & Review Mediator", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ------------------------------------------------------------------------------
# Suite J — Fiction, Screenplay & Narrative Craft (12 New Pre-Checks -> 14 Total)
# ------------------------------------------------------------------------------

def _precheck_scenescript_screenplay_formatter_coach(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    lines = text.splitlines()
    findings: List[Dict[str, Any]] = []

    sluglines: List[str] = []
    malformed_slugs: List[str] = []
    missing_tod: List[str] = []
    tod_re = re.compile(r"-\s*(?:DAY|NIGHT|DAWN|DUSK|MORNING|EVENING|CONTINUOUS|LATER|MOMENTS LATER|SAME)\b")
    parentheticals = 0
    camera_hits = re.findall(r"\b(?:WE SEE|WE HEAR|CAMERA PANS|CAMERA TRACKS|ZOOM IN|CLOSE ON|ANGLE ON|PAN TO)\b", text)

    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        if _SLUGLINE_LOOSE_RE.match(s):
            sluglines.append(s)
            if not _SLUGLINE_VALID_RE.match(s) or s != s.upper():
                malformed_slugs.append(s[:55])
            if not tod_re.search(s.upper()):
                missing_tod.append(s[:55])
        if re.match(r"^\([^)]{2,40}\)$", s):
            parentheticals += 1

    # Detect >4-line or >55-word dense action-line walls & >60-word dialogue monologues
    paragraphs = _extract_paragraphs(text)
    action_walls = 0
    long_monologues = 0
    for para in paragraphs:
        plines = [p.strip() for p in para.splitlines() if p.strip()]
        if not plines:
            continue
        first = plines[0]
        # Character cue heuristic: ALL CAPS short line followed by dialogue lines
        if (
            len(plines) >= 2
            and first == first.upper()
            and re.match(r"^[A-Z][A-Z0-9 .'\-()]{1,30}$", first)
            and not _SLUGLINE_LOOSE_RE.match(first)
        ):
            dial_words = _word_count(" ".join(plines[1:]))
            if dial_words > 60:
                long_monologues += 1
        elif not _SLUGLINE_LOOSE_RE.match(first):
            if len(plines) > 4 or _word_count(para) > 45:
                action_walls += 1

    if not sluglines and _word_count(text) >= 20:
        findings.append({
            "severity": "warn",
            "category": "missing_sluglines",
            "message": "No CueSheet/Fountain scene headings (`INT.` / `EXT.`) detected.",
        })
    if malformed_slugs:
        findings.append({
            "severity": "error",
            "category": "malformed_slugline",
            "message": f"{len(malformed_slugs)} slugline(s) break uppercase Fountain format (e.g. `{malformed_slugs[0]}`).",
        })
    if missing_tod:
        findings.append({
            "severity": "warn",
            "category": "missing_time_of_day",
            "message": f"{len(missing_tod)} slugline(s) omit `- DAY`/`- NIGHT` time-of-day tag (e.g. `{missing_tod[0]}`).",
        })
    if action_walls:
        findings.append({
            "severity": "warn",
            "category": "action_block_wall",
            "message": f"{action_walls} action block(s) exceed the 4-line / 55-word screenplay white-space rule.",
        })
    if camera_hits:
        findings.append({
            "severity": "warn",
            "category": "directing_on_the_page",
            "message": f"Found {len(camera_hits)} camera/directing intrusion(s) ({', '.join(f'`{c}`' for c in camera_hits[:4])}); focus on visual action.",
        })
    if parentheticals >= 4:
        findings.append({
            "severity": "info",
            "category": "parenthetical_overuse",
            "message": f"Detected {parentheticals} actor parenthetical `(wryly)` cues; let subtext carry delivery.",
        })

    est_pages = round(max(len(lines) / 55.0, _word_count(text) / 180.0), 1)
    metrics = {
        "target": target_label,
        "slugline_count": len(sluglines),
        "malformed_sluglines": len(malformed_slugs),
        "missing_time_of_day": len(missing_tod),
        "action_block_walls": action_walls,
        "parenthetical_count": parentheticals,
        "camera_direction_hits": len(camera_hits),
        "long_monologues": long_monologues,
        "estimated_pages": est_pages,
    }
    stats = [
        f"CueSheet: **{len(sluglines)}** sluglines (~{est_pages} pages) | Malformed: **{len(malformed_slugs)}** | Action walls: **{action_walls}** | Camera hits: **{len(camera_hits)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("CueSheet Screenplay Formatter Coach", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_world_bible_and_character_consistency_guard(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    bible = list(binder.get("characters_world") or [])
    plottr = bundle.get("plottr") or {"cards": []}
    all_text = "\n\n".join(str(c.get("text", "") or "") for c in chapters)
    low_corpus = all_text.lower()
    findings: List[Dict[str, Any]] = []

    bible_titles = [str(e.get("title", "")).strip() for e in bible if e.get("title")]
    bible_low = {t.lower() for t in bible_titles}
    unmentioned_bible = [t for t in bible_titles if t.lower() not in low_corpus]

    # Detect physical trait contradictions (e.g., "Elena's green eyes" vs "Elena's blue eyes")
    trait_re = re.compile(
        r"\b([A-Z][a-z]{2,})(?:'s|’s)\s+(green|blue|brown|hazel|grey|gray|amber|black|blonde|red|silver|white|dark)\s+(eyes|hair)\b"
    )
    char_traits: Dict[Tuple[str, str], set] = {}
    for m in trait_re.finditer(all_text):
        char_name, colour, attr = m.group(1), m.group(2).lower(), m.group(3).lower()
        char_traits.setdefault((char_name, attr), set()).add(colour)
    contradictions = [
        f"`{ch}` {attr}: {' vs '.join(sorted(cols))}"
        for (ch, attr), cols in sorted(char_traits.items())
        if len(cols) > 1
    ]

    # Undocumented recurring proper names (>=3 hits) missing from PersonaIndex
    proper_counts = Counter(
        m.group(1)
        for m in _PROPER_WORD_RE.finditer(all_text)
        if m.group(1) not in _COMMON_SENTENCE_STARTERS
    )
    undoc_names = [
        tok for tok, cnt in proper_counts.most_common(12)
        if cnt >= 3 and not any(tok.lower() in b for b in bible_low)
    ]

    # Near-duplicate spelling variants (edit distance 1)
    uniq = sorted(proper_counts.keys())
    variants: List[Tuple[str, str]] = []
    for i, a in enumerate(uniq):
        for b in uniq[i + 1 :]:
            if a[0] == b[0] and _edit_distance_is_one(a.lower(), b.lower()):
                variants.append((a, b))
                if len(variants) >= 6:
                    break
        if len(variants) >= 6:
            break

    arc_missing: List[str] = []
    for card in plottr.get("cards") or []:
        for ent in list(card.get("characters") or []) + list(card.get("places") or []):
            s = str(ent or "").strip()
            if s and s.lower() not in bible_low and s not in arc_missing:
                arc_missing.append(s)

    if contradictions:
        findings.append({
            "severity": "error",
            "category": "character_trait_contradiction",
            "message": f"Conflicting character physical trait(s) across chapters: {'; '.join(contradictions[:4])}.",
        })
    if variants:
        findings.append({
            "severity": "warn",
            "category": "character_name_drift",
            "message": f"Possible character/place spelling drift: {', '.join(f'`{a}` vs `{b}`' for a, b in variants[:4])}.",
        })
    if unmentioned_bible:
        findings.append({
            "severity": "info",
            "category": "unused_castbook_entry",
            "message": f"{len(unmentioned_bible)} PersonaIndex dossier(s) never appear in prose: {', '.join(f'`{u}`' for u in unmentioned_bible[:5])}.",
        })
    if undoc_names:
        findings.append({
            "severity": "info",
            "category": "undocumented_character_or_place",
            "message": f"Frequent proper name(s) missing from PersonaIndex: {', '.join(f'`{n}`' for n in undoc_names[:5])}.",
        })
    if arc_missing:
        findings.append({
            "severity": "warn",
            "category": "arcboard_castbook_mismatch",
            "message": f"ThreadLine card entity/ies absent from PersonaIndex: {', '.join(f'`{e}`' for e in arc_missing[:5])}.",
        })

    metrics = {
        "bible_count": len(bible),
        "unmentioned_bible": unmentioned_bible,
        "undocumented_proper_names": undoc_names,
        "trait_contradictions": contradictions,
        "name_spelling_variants": [list(v) for v in variants],
        "arcboard_missing_bible": arc_missing,
    }
    stats = [
        f"PersonaIndex dossiers: **{len(bible)}** | Trait contradictions: **{len(contradictions)}** | Name variants: **{len(variants)}** | Undocumented names: **{len(undoc_names)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("World Bible & Character Consistency Guard", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


_FANCY_DIALOGUE_TAGS_RE = re.compile(
    r"\b(?:exclaimed|ejaculated|hissed|snarled|growled|barked|retorted|declared|proclaimed|uttered|opined|queried|inquired|demanded|chortled|giggled|moaned|shrieked|bellowed)\b",
    re.IGNORECASE,
)
_ADVERB_DIALOGUE_TAG_RE = re.compile(
    r"\b(?:said|asked|replied|whispered|murmured|answered|muttered|shouted|yelled)\s+([a-z]{4,}ly)\b",
    re.IGNORECASE,
)
_ON_THE_NOSE_DIALOGUE_RE = re.compile(
    r"\b(?:as you know|remember when we|you are my (?:brother|sister|father|mother)|for the past \w+ years|as we both know)\b",
    re.IGNORECASE,
)


def _precheck_dialogue_subtext_and_voice_distinctor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    words = _WORD_RE.findall(text)
    quotes = _DIALOGUE_QUOTE_RE.findall(text)
    findings: List[Dict[str, Any]] = []

    fancy_tags = _FANCY_DIALOGUE_TAGS_RE.findall(text)
    adverb_tags = _ADVERB_DIALOGUE_TAG_RE.findall(text)
    on_the_nose = [q for q in quotes if _ON_THE_NOSE_DIALOGUE_RE.search(q)]

    # Floating unattributed ping-pong runs (>5 consecutive lines of dialogue without attribution)
    floating_runs = 0
    streak = 0
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith(('"', "“")) and s.endswith(('"', "”")):
            streak += 1
            if streak == 6:
                floating_runs += 1
        elif s:
            streak = 0

    # Speaker voice profiling (attributed quotes)
    speaker_lines: Dict[str, List[int]] = {}
    attr_re = re.compile(r'["“]([^"”\n]{2,})["”]\s*,?\s*(?:([A-Z][a-z]{2,})\s+(?:said|asked|replied|whispered|muttered)|(?:said|asked|replied|whispered|muttered)\s+([A-Z][a-z]{2,}))')
    for m in attr_re.finditer(text):
        spk = m.group(2) or m.group(3)
        if spk:
            speaker_lines.setdefault(spk, []).append(_word_count(m.group(1)))
    speaker_profiles = {
        spk: {"lines": len(lens), "avg_words": round(sum(lens) / len(lens), 1)}
        for spk, lens in speaker_lines.items()
    }
    voice_homog = False
    if len(speaker_profiles) >= 2:
        avgs = [v["avg_words"] for v in speaker_profiles.values() if v["lines"] >= 2]
        if len(avgs) >= 2 and (max(avgs) - min(avgs)) < 1.5:
            voice_homog = True

    if fancy_tags:
        findings.append({
            "severity": "warn",
            "category": "dialogue_tag_spam",
            "message": f"Detected {len(fancy_tags)} melodramatic dialogue tag(s) ({', '.join(f'`{t}`' for t in fancy_tags[:5])}); prefer invisible `said` or action beats.",
        })
    if adverb_tags:
        findings.append({
            "severity": "warn",
            "category": "adverb_dialogue_tag",
            "message": f"Found {len(adverb_tags)} speech-tag + `-ly` adverb pair(s) (e.g. `... {adverb_tags[0]}`); show tone through word choice and gesture.",
        })
    if on_the_nose:
        findings.append({
            "severity": "warn",
            "category": "on_the_nose_exposition",
            "message": f"{len(on_the_nose)} dialogue line(s) contain 'As you know, Bob' exposition; bury backstory in subtext.",
        })
    if floating_runs:
        findings.append({
            "severity": "info",
            "category": "floating_dialogue_heads",
            "message": f"{floating_runs} long run(s) of unattributed back-and-forth dialogue; anchor with physical action beats.",
        })
    if voice_homog:
        findings.append({
            "severity": "info",
            "category": "voice_homogenization",
            "message": "Attributed speakers share nearly identical average utterance lengths; differentiate syntax and rhythm.",
        })

    dial_ratio = round(100.0 * sum(_word_count(q) for q in quotes) / max(1, len(words)), 1) if words else 0.0
    metrics = {
        "target": target_label,
        "quote_count": len(quotes),
        "dialogue_word_ratio_pct": dial_ratio,
        "fancy_tag_count": len(fancy_tags),
        "adverb_tag_count": len(adverb_tags),
        "on_the_nose_hits": len(on_the_nose),
        "floating_dialogue_runs": floating_runs,
        "speaker_profiles": speaker_profiles,
        "voice_homogenization_risk": voice_homog,
    }
    stats = [
        f"Quotes: **{len(quotes)}** ({dial_ratio}% of words) | Fancy tags: **{len(fancy_tags)}** | Adverb tags: **{len(adverb_tags)}** | On-the-nose hits: **{len(on_the_nose)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Dialogue Subtext & Voice Distinctor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


_EMOTION_TELL_RE = re.compile(
    r"\b(?:was|were|felt|seemed|looked)\s+(?:so\s+|very\s+|deeply\s+)?(?:angry|furious|sad|terrified|scared|nervous|anxious|happy|excited|guilty|ashamed|jealous|relieved|heartbroken|confused|bored|lonely)\b",
    re.IGNORECASE,
)
_SENSORY_LEXICON: Dict[str, Tuple[str, ...]] = {
    "sight": ("glow", "shadow", "crimson", "pale", "flicker", "gleam", "shimmer", "dark", "bright", "colour", "color"),
    "sound": ("hum", "whisper", "creak", "clatter", "echo", "thunder", "roar", "chime", "static", "footsteps", "crack"),
    "smell": ("scent", "smell", "stink", "odour", "odor", "smoke", "copper", "ozone", "pine", "salt", "acrid", "perfume"),
    "taste": ("bitter", "metallic", "sweet", "sour", "salty", "tang", "ash", "blood", "iron"),
    "touch": ("cold", "warm", "damp", "rough", "sharp", "tremble", "shiver", "sweat", "heat", "chill", "slick", "grit"),
}


def _precheck_show_dont_tell_and_sensory_immersion(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    narrative_only = _DIALOGUE_QUOTE_RE.sub(" ", text)
    words = _WORD_RE.findall(text)
    low = narrative_only.lower()
    findings: List[Dict[str, Any]] = []

    filter_hits = [m.group(0) for m in _FILTER_WORDS_RE.finditer(narrative_only)]
    tell_hits = [m.group(0) for m in _EMOTION_TELL_RE.finditer(narrative_only)]
    there_was_hits = re.findall(r"\bthere\s+(?:was|were)\b", low)

    present_senses: List[str] = []
    missing_senses: List[str] = []
    for sense, vocab in _SENSORY_LEXICON.items():
        if any(re.search(rf"\b{re.escape(tok)}\w*\b", low) for tok in vocab):
            present_senses.append(sense)
        else:
            missing_senses.append(sense)

    if filter_hits:
        findings.append({
            "severity": "warn",
            "category": "filter_words",
            "message": f"{len(filter_hits)} distancing filter phrase(s) ({', '.join(f'`{f}`' for f in filter_hits[:5])}); drop the camera filter for direct perception.",
        })
    if tell_hits:
        findings.append({
            "severity": "warn",
            "category": "emotion_telling",
            "message": f"{len(tell_hits)} abstract emotion-telling phrase(s) ({', '.join(f'`{t}`' for t in tell_hits[:5])}); dramatise via visceral body/action cues.",
        })
    if there_was_hits:
        findings.append({
            "severity": "info",
            "category": "passive_expletive_scene",
            "message": f"Found {len(there_was_hits)} static `there was/were` opener(s); activate with concrete verbs.",
        })
    if len(words) >= 60 and len(present_senses) <= 1:
        findings.append({
            "severity": "warn",
            "category": "sensory_starvation",
            "message": f"Scene relies on <=1 sensory channel ({', '.join(present_senses) or 'none'}); layer non-visual anchors ({', '.join(missing_senses[:3])}).",
        })

    immersion = max(0.0, min(100.0, round(50.0 + len(present_senses) * 10 - len(filter_hits) * 6 - len(tell_hits) * 7, 1)))
    metrics = {
        "target": target_label,
        "word_count": len(words),
        "filter_word_count": len(filter_hits),
        "emotion_telling_count": len(tell_hits),
        "expletive_there_was_count": len(there_was_hits),
        "sensory_channels_present": present_senses,
        "missing_senses": missing_senses,
        "immersion_score": immersion,
    }
    stats = [
        f"Immersion Score: **{immersion}/100** | Filter words: **{len(filter_hits)}** | Emotion tells: **{len(tell_hits)}** | Senses present: **{len(present_senses)}/5**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Show Don't Tell & Sensory Immersion", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


_INTERIORITY_RE = re.compile(
    r"\b([A-Z][a-z]{2,}|He|She|he|she|I)\s+(?:thought|wondered|knew|realized|realised|felt|remembered|hoped|feared|wished|decided|suspected|dreaded)\b"
)
_SCENE_BREAK_RE = re.compile(r"^\s*(?:\*\s*\*\s*\*|---\s*|###\s*)$", re.MULTILINE)


def _precheck_pov_and_psychic_distance_guard(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, selected = _select_target_prose(bundle, prefer_active=True)
    assigned_pov = str(selected[0].get("pov_character", "") or "").strip() if len(selected) == 1 else ""
    findings: List[Dict[str, Any]] = []

    scenes = _SCENE_BREAK_RE.split(text) if text else [""]
    head_hopping = False
    all_actors: List[str] = []
    hop_details: List[str] = []

    for idx, scene in enumerate(scenes, start=1):
        narr = _DIALOGUE_QUOTE_RE.sub(" ", scene)
        actors_in_scene: List[str] = []
        named_in_scene: List[str] = []
        pronouns_in_scene: set = set()
        for m in _INTERIORITY_RE.finditer(narr):
            subj = m.group(1)
            low_s = subj.lower()
            if low_s in ("he", "she", "i"):
                pronouns_in_scene.add(low_s)
                label = low_s.upper() if low_s == "i" else low_s
            else:
                if subj in _COMMON_SENTENCE_STARTERS:
                    continue
                named_in_scene.append(subj)
                label = subj
            if label not in actors_in_scene:
                actors_in_scene.append(label)
            if label not in all_actors:
                all_actors.append(label)
        # Head-hopping triggers if >=2 distinct named characters OR both 'he' and 'she' have interiority inside one unbroken scene
        if len(set(named_in_scene)) >= 2 or ("he" in pronouns_in_scene and "she" in pronouns_in_scene):
            head_hopping = True
            hop_details.append(f"Scene {idx}: {', '.join(actors_in_scene[:4])}")

    narr_all = _DIALOGUE_QUOTE_RE.sub(" ", text)
    p1 = len(re.findall(r"\b(?:I|my|me|mine)\b", narr_all))
    p3 = len(re.findall(r"\b(?:he|she|him|her|his)\b", narr_all, re.IGNORECASE))
    pov_person_mixed = (p1 >= 3 and p3 >= 3)
    distancing = len(_FILTER_WORDS_RE.findall(narr_all))

    if head_hopping:
        findings.append({
            "severity": "error",
            "category": "head_hopping",
            "message": f"POV head-hopping detected — multiple minds entered within one unbroken scene ({'; '.join(hop_details[:3])}).",
        })
    if pov_person_mixed:
        findings.append({
            "severity": "warn",
            "category": "pov_person_shift",
            "message": f"Mixed 1st-person ({p1}) and 3rd-person ({p3}) narration outside dialogue.",
        })
    if assigned_pov:
        non_pov = [a for a in all_actors if a.lower() not in ("he", "she", "i") and a.lower() not in assigned_pov.lower()]
        if non_pov:
            findings.append({
                "severity": "warn",
                "category": "non_pov_interiority",
                "message": f"Assigned POV is `{assigned_pov}`, but interior thoughts appear for: {', '.join(f'`{n}`' for n in non_pov[:4])}.",
            })
    if distancing >= 3:
        findings.append({
            "severity": "info",
            "category": "psychic_distance_drift",
            "message": f"{distancing} psychic-distance filter phrase(s) push the reader back from close-POV immediacy.",
        })

    metrics = {
        "target": target_label,
        "assigned_pov": assigned_pov,
        "interiority_actors": all_actors,
        "head_hopping_detected": head_hopping,
        "pov_person_mixed": pov_person_mixed,
        "distancing_marker_count": distancing,
    }
    stats = [
        f"Scope: **{target_label}** | Head-hopping: **{head_hopping}** | Interiority actors: **{', '.join(all_actors[:5]) or 'None'}** | Distancing cues: **{distancing}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("POV & Psychic Distance Guard", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


_CHEKHOV_PROP_RE = re.compile(
    r"\b(?:hidden|secret|sealed|bloodstained|rusted|golden|silver|brass|locked|stolen|ancient|encrypted)\s+([a-z]{3,16})\b",
    re.IGNORECASE,
)


def _precheck_plot_hole_and_chekhov_tracker(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    bible = list(binder.get("characters_world") or [])
    plottr = bundle.get("plottr") or {"cards": []}
    findings: List[Dict[str, Any]] = []

    # Track Chekhov setup props introduced in earlier chapters that never reappear later
    prop_chapters: Dict[str, List[int]] = {}
    for idx, ch in enumerate(chapters):
        txt = str(ch.get("text", "") or "")
        for m in _CHEKHOV_PROP_RE.finditer(txt):
            noun = m.group(1).lower()
            if noun in ("room", "night", "moment", "time", "voice", "light", "world"):
                continue
            prop_chapters.setdefault(noun, [])
            if idx not in prop_chapters[noun]:
                prop_chapters[noun].append(idx)

    # Also check if any later chapter mentions the bare noun even without the adjective
    dangling_setups: List[str] = []
    if len(chapters) >= 2:
        for noun, first_idxs in sorted(prop_chapters.items()):
            first_i = first_idxs[0]
            if first_i >= len(chapters) - 1:
                continue
            paid_off = any(
                re.search(rf"\b{re.escape(noun)}s?\b", str(chapters[j].get("text", "")), re.IGNORECASE)
                for j in range(first_i + 1, len(chapters))
            )
            if not paid_off:
                dangling_setups.append(f"`{noun}` (planted in {chapters[first_i].get('title', f'Ch {first_i + 1}')})")

    incomplete_cards = [str(c.get("title", "Card")) for c in (plottr.get("cards") or []) if not c.get("completed")]
    all_low = "\n".join(str(c.get("text", "") or "") for c in chapters).lower()
    unmentioned_items = [str(e.get("title", "")) for e in bible if e.get("title") and str(e.get("title", "")).lower() not in all_low]

    if dangling_setups:
        findings.append({
            "severity": "warn",
            "category": "dangling_chekhov_setup",
            "message": f"{len(dangling_setups)} early setup/prop(s) never pay off in later chapters: {', '.join(dangling_setups[:5])}.",
        })
    if incomplete_cards:
        findings.append({
            "severity": "info",
            "category": "unresolved_arcboard_beat",
            "message": f"{len(incomplete_cards)} ThreadLine plot card(s) remain incomplete: {', '.join(f'`{c}`' for c in incomplete_cards[:5])}.",
        })
    if unmentioned_items:
        findings.append({
            "severity": "info",
            "category": "unplanted_castbook_entity",
            "message": f"{len(unmentioned_items)} PersonaIndex item/dossier(s) never appear in prose.",
        })

    tracked = len(prop_chapters)
    payoff_pct = round(100.0 * max(0, tracked - len(dangling_setups)) / tracked, 1) if tracked else 100.0
    metrics = {
        "chapters_checked": len(chapters),
        "setup_items_tracked": tracked,
        "dangling_setups": dangling_setups,
        "incomplete_plot_cards": len(incomplete_cards),
        "unmentioned_bible_items": len(unmentioned_items),
        "payoff_coverage_pct": payoff_pct,
    }
    stats = [
        f"Chapters: **{len(chapters)}** | Setups tracked: **{tracked}** | Dangling setups: **{len(dangling_setups)}** | Payoff coverage: **{payoff_pct}%**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Plot Hole & Chekhov Tracker", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_character_arc_and_motivation_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    bible = list(binder.get("characters_world") or [])
    all_text = "\n\n".join(str(c.get("text", "") or "") for c in chapters)
    low = all_text.lower()
    findings: List[Dict[str, Any]] = []

    missing_goals = [str(c.get("title", "Chapter")) for c in chapters if not str(c.get("goal", "") or "").strip()]
    agency_hits = re.findall(
        r"\b(?:decided|chose|refused|demanded|confronted|planned|fought|escaped|forged|claimed|built|swore|insisted|defied|struck)\b",
        low,
    )
    passive_reactive = re.findall(
        r"\b(?:forced to|had no choice|waited helplessly|watched helplessly|was dragged|was pushed|let them|couldn't stop|merely watched|stood frozen)\b",
        low,
    )
    total_act = len(agency_hits) + len(passive_reactive)
    agency_pct = round(100.0 * len(agency_hits) / total_act, 1) if total_act else 50.0

    # Check PersonaIndex protagonist disappearance gaps (>=2 consecutive absent chapters)
    absent_gaps: List[str] = []
    if len(chapters) >= 3:
        for ent in bible[:6]:
            name = str(ent.get("title", "")).strip()
            if not name:
                continue
            first_tok = name.split()[-1].lower()
            present = [first_tok in str(c.get("text", "")).lower() for c in chapters]
            if any(present):
                streak = 0
                for p in present:
                    streak = 0 if p else streak + 1
                    if streak >= 2:
                        absent_gaps.append(name)
                        break

    if missing_goals:
        findings.append({
            "severity": "info",
            "category": "missing_scene_goal",
            "message": f"{len(missing_goals)} chapter(s) lack explicit PersonaIndex/BookSpine scene Goal metadata.",
        })
    if total_act >= 3 and agency_pct < 40.0:
        findings.append({
            "severity": "warn",
            "category": "passive_protagonist_risk",
            "message": f"Low active-agency ratio ({agency_pct}%: {len(agency_hits)} active choices vs {len(passive_reactive)} passive/reactive beats).",
        })
    if absent_gaps:
        findings.append({
            "severity": "info",
            "category": "character_arc_disappearance",
            "message": f"PersonaIndex character(s) vanish for 2+ consecutive chapters: {', '.join(f'`{g}`' for g in absent_gaps[:4])}.",
        })

    metrics = {
        "bible_characters": len(bible),
        "missing_goal_chapters": len(missing_goals),
        "agency_verb_count": len(agency_hits),
        "passive_reactive_count": len(passive_reactive),
        "agency_ratio_pct": agency_pct,
        "absent_arc_gaps": absent_gaps,
    }
    stats = [
        f"Agency ratio: **{agency_pct}%** ({len(agency_hits)} active / {len(passive_reactive)} reactive) | Missing goals: **{len(missing_goals)}** | Arc gaps: **{len(absent_gaps)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Character Arc & Motivation Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


_WEAK_OPENING_RE = re.compile(
    r"\b(?:it was a dark|woke up|alarm clock|stared in the mirror|looked in the mirror|rain fell|the sun rose|for years|ever since|had always been)\b",
    re.IGNORECASE,
)
_FLAT_ENDING_RE = re.compile(
    r"\b(?:went to sleep|fell asleep|closed (?:his|her|their) eyes|walked away|went home|and that was that|at the end of the day)\b",
    re.IGNORECASE,
)


def _precheck_opening_hook_and_chapter_cliffhanger_coach(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    findings: List[Dict[str, Any]] = []

    weak_openings: List[str] = []
    flat_endings: List[str] = []
    cliches: List[str] = []

    for ch in chapters:
        title = str(ch.get("title", "Chapter"))
        txt = str(ch.get("text", "") or "").strip()
        if not txt:
            continue
        paras = [p for p in _extract_paragraphs(txt) if not p.startswith("#")]
        if not paras:
            continue
        opening = paras[0][:500]
        closing = paras[-1][-400:]
        m_open = _WEAK_OPENING_RE.search(opening)
        if m_open:
            weak_openings.append(title)
            cliches.append(f"{title}: `{m_open.group(0)}`")
        if _FLAT_ENDING_RE.search(closing):
            flat_endings.append(title)

    if weak_openings:
        findings.append({
            "severity": "warn",
            "category": "cliche_or_slow_opening",
            "message": f"{len(weak_openings)} chapter(s) open with a slow/cliché hook ({'; '.join(cliches[:4])}); open closer to active conflict.",
        })
    if flat_endings:
        findings.append({
            "severity": "warn",
            "category": "flat_chapter_ending",
            "message": f"{len(flat_endings)} chapter(s) end on a low-energy exit/sleep beat ({', '.join(f'`{t}`' for t in flat_endings[:4])}); pivot to a turn or forward question.",
        })

    n_ch = max(1, len(chapters))
    hook_score = max(0.0, round(100.0 - 100.0 * (len(weak_openings) + len(flat_endings)) / (2.0 * n_ch), 1))
    metrics = {
        "chapters_checked": len(chapters),
        "weak_opening_chapters": weak_openings,
        "flat_ending_chapters": flat_endings,
        "cliche_openings_found": cliches,
        "hook_score_pct": hook_score,
    }
    stats = [
        f"Hook & Cliffhanger Score: **{hook_score}%** | Weak openings: **{len(weak_openings)}** | Flat endings: **{len(flat_endings)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Opening Hook & Chapter Cliffhanger Coach", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


_HIGH_TENSION_RE = re.compile(
    r"\b(?:blood|blade|gun|screamed|shouted|ran|sprinted|shattered|exploded|betrayed|trap|threat|danger|urgent|panic|crash|kill|dead|fire|alarm|chased|cornered|gasped|slammed|struck|fled)\b",
    re.IGNORECASE,
)


def _score_tension_block(text: str) -> float:
    words = _WORD_RE.findall(text)
    if not words:
        return 0.0
    sents = _split_sentences(text)
    avg_len = len(words) / max(1, len(sents))
    hits = len(_HIGH_TENSION_RE.findall(text))
    exclam = text.count("!") + text.count("?") + len(re.findall(r"—|--", text))
    # Combine lexical stakes, punctuation urgency, and short-sentence punchiness (0..100)
    lex_score = min(55.0, (hits / max(1, len(words))) * 900.0)
    punct_score = min(25.0, (exclam / max(1, len(sents))) * 30.0)
    pace_score = max(0.0, min(20.0, (24.0 - avg_len) * 1.4))
    return round(min(100.0, lex_score + punct_score + pace_score), 1)


def _precheck_emotional_beat_and_tension_curve_mapper(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    findings: List[Dict[str, Any]] = []

    units: List[Tuple[str, str]] = []
    if len(chapters) >= 3:
        units = [(str(c.get("title", f"Ch {i + 1}")), str(c.get("text", "") or "")) for i, c in enumerate(chapters)]
    else:
        _lbl, txt, _sel = _select_target_prose(bundle, prefer_active=False)
        paras = [p for p in _extract_paragraphs(txt) if not p.startswith("#")]
        units = [(f"Beat {i + 1}", p) for i, p in enumerate(paras)]

    curve = [{"label": lbl, "tension": _score_tension_block(txt)} for lbl, txt in units if txt.strip()]
    vals = [c["tension"] for c in curve]
    t_min = min(vals) if vals else 0.0
    t_max = max(vals) if vals else 0.0
    t_range = round(t_max - t_min, 1)
    if len(vals) >= 2:
        mean_v = sum(vals) / len(vals)
        t_std = round((sum((v - mean_v) ** 2 for v in vals) / len(vals)) ** 0.5, 2)
    else:
        t_std = 0.0

    flat_curve = len(vals) >= 3 and (t_range < 12.0 or t_std < 5.0)
    sagging_middle = False
    if len(vals) >= 3:
        mid_avg = sum(vals[1:-1]) / len(vals[1:-1])
        edge_avg = (vals[0] + vals[-1]) / 2.0
        if edge_avg - mid_avg >= 18.0:
            sagging_middle = True

    if flat_curve:
        findings.append({
            "severity": "warn",
            "category": "flat_tension_curve",
            "message": f"Flat tension curve across {len(vals)} beats (range={t_range}, SD={t_std}); alternate escalation peaks and breathing valleys.",
        })
    if sagging_middle:
        findings.append({
            "severity": "warn",
            "category": "sagging_middle",
            "message": "Middle beats dip sharply below opening/climax tension; raise midpoint stakes or complications.",
        })
    if vals and t_max < 15.0:
        findings.append({
            "severity": "info",
            "category": "low_peak_stakes",
            "message": f"Peak tension score is low ({t_max}/100); sharpen stakes, reversals, and rhythmic sentence compression.",
        })

    metrics = {
        "beat_count": len(vals),
        "tension_curve": curve[:20],
        "tension_min": t_min,
        "tension_max": t_max,
        "tension_range": t_range,
        "tension_std": t_std,
        "flat_curve_detected": flat_curve,
        "sagging_middle_detected": sagging_middle,
    }
    stats = [
        f"Beats mapped: **{len(vals)}** | Tension range: **{t_min}–{t_max}** (spread {t_range}, SD {t_std}) | Flat curve: **{flat_curve}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Emotional Beat & Tension Curve Mapper", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


_EXPOSITION_CUE_RE = re.compile(
    r"\b(?:centuries ago|years earlier|decades before|the history of|was founded in|according to legend|the empire of|had been established|in the year|traditionally|the system worked by|known throughout|for generations)\b",
    re.IGNORECASE,
)
_PLUPERFECT_RE = re.compile(r"\bhad\s+(?:been|[a-z]{3,}ed|made|built|taken|known|seen|given|fought|ruled|created|forgotten)\b", re.IGNORECASE)


def _precheck_info_dump_and_exposition_integrator(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    paragraphs = [p for p in _extract_paragraphs(text) if not p.startswith("#")]
    findings: List[Dict[str, Any]] = []

    info_dump_paras = 0
    pluperfect_paras = 0
    zero_dial_runs = 0
    dial_infodumps = 0
    zero_dial_streak = 0

    for para in paragraphs:
        wc = _word_count(para)
        has_quote = bool(_DIALOGUE_QUOTE_RE.search(para))
        expo_hits = len(_EXPOSITION_CUE_RE.findall(para))
        plup_hits = len(_PLUPERFECT_RE.findall(para))

        if not has_quote and wc >= 60:
            zero_dial_streak += 1
            if zero_dial_streak == 3:
                zero_dial_runs += 1
        else:
            zero_dial_streak = 0

        if (wc >= 90 and expo_hits >= 1) or expo_hits >= 2:
            info_dump_paras += 1
        if plup_hits >= 4:
            pluperfect_paras += 1
        for q in _DIALOGUE_QUOTE_RE.findall(para):
            if _word_count(q) >= 75 and (_EXPOSITION_CUE_RE.search(q) or _ON_THE_NOSE_DIALOGUE_RE.search(q)):
                dial_infodumps += 1

    if info_dump_paras:
        findings.append({
            "severity": "warn",
            "category": "worldbuilding_info_dump",
            "message": f"Detected {info_dump_paras} heavy exposition / info-dump paragraph(s); drip backstory through active conflict and character friction.",
        })
    if pluperfect_paras:
        findings.append({
            "severity": "warn",
            "category": "pluperfect_backstory_overload",
            "message": f"{pluperfect_paras} paragraph(s) pack >=4 `had <verb>` pluperfect flashback constructions.",
        })
    if zero_dial_runs:
        findings.append({
            "severity": "info",
            "category": "narrative_wall_streak",
            "message": f"{zero_dial_runs} run(s) of 3+ consecutive dense narrative paragraphs with zero dialogue.",
        })
    if dial_infodumps:
        findings.append({
            "severity": "warn",
            "category": "dialogue_infodump",
            "message": f"{dial_infodumps} long dialogue monologue(s) (>75 words) deliver heavy world-building exposition.",
        })

    risk = min(100.0, round(info_dump_paras * 25.0 + pluperfect_paras * 20.0 + zero_dial_runs * 15.0 + dial_infodumps * 20.0, 1))
    metrics = {
        "target": target_label,
        "info_dump_paragraphs": info_dump_paras,
        "pluperfect_overload_paragraphs": pluperfect_paras,
        "zero_dialogue_wall_runs": zero_dial_runs,
        "dialogue_infodump_count": dial_infodumps,
        "exposition_risk_score": risk,
    }
    stats = [
        f"Exposition risk: **{risk}/100** | Info-dump paras: **{info_dump_paras}** | Pluperfect overloads: **{pluperfect_paras}** | Dialogue dumps: **{dial_infodumps}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Info-Dump & Exposition Integrator", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


_GENRE_SIGNALS: Dict[str, Tuple[str, ...]] = {
    "sci_fi": ("starship", "orbit", "hyperdrive", "android", "quantum", "colony", "airlock", "neural", "station"),
    "fantasy": ("magic", "spell", "kingdom", "sword", "dragon", "prophecy", "throne", "wizard", "citadel", "rune"),
    "mystery_thriller": ("detective", "murder", "clue", "suspect", "alibi", "witness", "forensic", "vault", "conspiracy", "dossier"),
    "romance": ("kiss", "heartbeat", "embrace", "longing", "blush", "wedding", "confessed", "tender"),
    "horror": ("haunted", "corpse", "blood", "shadow", "dread", "crypt", "nightmare", "whispered", "scream"),
}
_TROPE_CLICHES: Tuple[str, ...] = (
    "chosen one", "dark lord", "it was all a dream", "love at first sight",
    "little did he know", "little did she know", "smirked darkly",
    "shivers down her spine", "shivers down his spine",
    "breath she didn't know she was holding", "breath he didn't know he was holding",
)


def _precheck_genre_tropes_and_reader_promise_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    all_text = "\n\n".join(str(c.get("text", "") or "") for c in chapters)
    low = all_text.lower()
    findings: List[Dict[str, Any]] = []

    genre_scores: Dict[str, int] = {}
    for genre, vocab in _GENRE_SIGNALS.items():
        cnt = sum(len(re.findall(rf"\b{re.escape(w)}\w*\b", low)) for w in vocab)
        if cnt > 0:
            genre_scores[genre] = cnt
    ranked_genres = sorted(genre_scores.items(), key=lambda kv: kv[1], reverse=True)
    primary = ranked_genres[0][0] if ranked_genres else "general_fiction"

    cliche_hits = [p for p in _TROPE_CLICHES if p in low]
    ch1_low = str(chapters[0].get("text", "") or "").lower() if chapters else low
    opening_anchored = bool(
        primary in _GENRE_SIGNALS
        and any(re.search(rf"\b{re.escape(w)}\w*\b", ch1_low) for w in _GENRE_SIGNALS[primary])
    )

    if cliche_hits:
        findings.append({
            "severity": "warn",
            "category": "overused_trope_cliche",
            "message": f"Detected {len(cliche_hits)} overused genre cliché phrase(s): {', '.join(f'`{c}`' for c in cliche_hits[:5])}.",
        })
    if ranked_genres and not opening_anchored:
        findings.append({
            "severity": "warn",
            "category": "delayed_genre_promise",
            "message": f"Primary genre signals (`{primary}`) do not appear in Chapter 1; establish reader promise early.",
        })
    if not ranked_genres and _word_count(all_text) >= 60:
        findings.append({
            "severity": "info",
            "category": "unclear_genre_positioning",
            "message": "Few genre-anchoring cues detected; clarify tone and market shelf expectations.",
        })

    metrics = {
        "detected_genres": [g for g, _ in ranked_genres],
        "primary_genre": primary,
        "cliche_trope_hits": cliche_hits,
        "opening_promise_anchored": opening_anchored,
        "genre_signals": genre_scores,
    }
    stats = [
        f"Primary genre: **{primary}** | Opening promise anchored: **{opening_anchored}** | Cliché trope hits: **{len(cliche_hits)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Genre Tropes & Reader Promise Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_blurb_query_and_synopsis_pitcher(bundle: Dict[str, Any]) -> Dict[str, Any]:
    binder = bundle.get("binder") or {}
    chapters = list(binder.get("chapters") or [])
    bible = list(binder.get("characters_world") or [])
    plottr = bundle.get("plottr") or {"cards": []}
    all_text = "\n\n".join(str(c.get("text", "") or "") for c in chapters)
    total_words = _word_count(all_text)
    findings: List[Dict[str, Any]] = []

    if total_words >= 60000:
        band = "Novel (60k–110k+ words)"
    elif total_words >= 20000:
        band = "Novella (20k–59k words)"
    elif total_words >= 7500:
        band = "Novelette (7.5k–19k words)"
    else:
        band = "Short Story / Early Draft (<7.5k words)"

    proper_counts = Counter(
        m.group(1)
        for m in _PROPER_WORD_RE.finditer(all_text)
        if m.group(1) not in _COMMON_SENTENCE_STARTERS
    )
    top_chars = [str(e.get("title", "")) for e in bible[:4] if e.get("title")] or [tok for tok, _ in proper_counts.most_common(4)]
    has_syn = any(str(c.get("synopsis", "") or "").strip() for c in chapters)
    has_conflict = any(str(c.get("conflict", "") or "").strip() for c in chapters) or bool(plottr.get("cards"))

    ready_pts = 0
    if top_chars:
        ready_pts += 35
    else:
        findings.append({"severity": "warn", "category": "missing_protagonist_anchor", "message": "No named protagonist identified for query hook."})
    if has_conflict:
        ready_pts += 35
    else:
        findings.append({"severity": "warn", "category": "missing_conflict_stakes", "message": "Populate scene Conflict metadata or ThreadLine stakes cards to sharpen query pitch."})
    if has_syn:
        ready_pts += 30
    else:
        findings.append({"severity": "info", "category": "missing_synopses", "message": "Add BookSpine Corkboard synopses so full 1-page synopsis generation stays 100% grounded."})

    metrics = {
        "total_words": total_words,
        "publishing_length_band": band,
        "chapters": len(chapters),
        "top_characters": top_chars,
        "has_conflict_stakes": has_conflict,
        "has_corkboard_synopses": has_syn,
        "pitch_readiness_pct": float(ready_pts),
    }
    stats = [
        f"Word count: **{total_words:,}w** ({band}) | Lead anchors: **{', '.join(top_chars[:3]) or 'None'}** | Pitch readiness: **{ready_pts}%**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Blurb, Query & Synopsis Pitcher", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ==============================================================================
# Suite K — Domain-Specialist Document-Type Coaches (5 Specialist Pre-Checks)
# ==============================================================================

_WEAK_IMPERATIVE_STEP_RE = re.compile(
    r"^(?:you\s+(?:should|can|may|might|could|will|need\s+to)|"
    r"the\s+(?:user|operator|admin|engineer|system)\s+(?:should|can|may|will)|"
    r"it\s+is\s+(?:recommended|advised|important)|please\s+be\s+sure\s+to)",
    re.IGNORECASE,
)
_AMBIGUOUS_SPEC_RE = re.compile(
    r"\b(?:TBD|TODO|etc\.|as\s+needed|as\s+appropriate|somehow|might\s+want\s+to|usually|normally|fast\s+enough)\b",
    re.IGNORECASE,
)
_RFC2119_RE = re.compile(r"\b(?:MUST NOT|SHOULD NOT|SHALL NOT|MUST|REQUIRED|SHALL|SHOULD|RECOMMENDED|MAY|OPTIONAL)\b")
_API_SIGNAL_RE = re.compile(
    r"\b(?:GET|POST|PUT|PATCH|DELETE)\s+/|\b(?:endpoint|request\s+body|payload|query\s+param|parameter|sdk|api\s+reference|http\s+\d{3})\b",
    re.IGNORECASE,
)
_API_ERROR_RE = re.compile(
    r"\b(?:400|401|403|404|409|422|429|500|503|error\s+code|status\s+code|exception|failure\s+mode|timeout|retry)\b",
    re.IGNORECASE,
)
_CAREER_WEAK_DUTY_RE = re.compile(
    r"^(?:responsible\s+for|duties\s+included|helped\s+(?:with|to)|assisted\s+(?:with|in)|"
    r"worked\s+(?:on|with)|tasked\s+with|involved\s+in|participated\s+in)\b",
    re.IGNORECASE,
)
_CAREER_QUANT_RE = re.compile(
    r"(?:\b\d+(?:,\d{3})*(?:\.\d+)?\s*(?:%|x|×|\+|k|m|b|ms|s|hrs?|hours?|days?|weeks?|months?|years?|"
    r"papers?|publications?|grants?|samples?|patients?|users?|clients?|engineers?|students?|fellows?|nodes?|models?)\b|"
    r"(?:[$€£R]|USD|ZAR|EUR|GBP)\s*\d)",
    re.IGNORECASE,
)
_CAREER_BUZZWORDS: Tuple[str, ...] = (
    "synergy", "go-getter", "hard-working", "hardworking", "team player",
    "think outside the box", "results-driven", "self-starter", "detail-oriented",
    "dynamic leader", "passionate about excellence",
)


def _precheck_technical_docs_sop_and_rfc_auditor(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    low = text.lower()
    words = _WORD_RE.findall(text)
    findings: List[Dict[str, Any]] = []

    if re.search(r"\b(?:rfc|adr|architecture\s+decision|decision\s+record)\b", low):
        doc_subtype = "rfc_adr"
    elif re.search(r"\b(?:standard\s+operating\s+procedure|sop[-\s]?\d|runbook|rollback)\b", low):
        doc_subtype = "sop"
    elif _API_SIGNAL_RE.search(text):
        doc_subtype = "api_spec"
    else:
        doc_subtype = "manual"

    # 1. Procedural numbered-step imperative clarity
    numbered_steps = re.findall(r"^\s*\d+[.)]\s+(.+)$", text, re.MULTILINE)
    weak_steps: List[str] = []
    for step in numbered_steps:
        clean_step = re.sub(r"^\*\*[^*]+\*\*:?\s*", "", step.strip())
        if _WEAK_IMPERATIVE_STEP_RE.search(clean_step) or _PASSIVE_RE.match(clean_step):
            weak_steps.append(clean_step[:85])
    if weak_steps:
        findings.append({
            "severity": "warn",
            "category": "weak_imperative_steps",
            "message": f"{len(weak_steps)}/{len(numbered_steps)} procedural step(s) avoid direct imperative verbs (e.g. \"{weak_steps[0]}\").",
        })

    # 2. Prerequisites & Scope check
    has_prereq = bool(re.search(r"\b(?:prerequisite|requirements?|precondition|before\s+you\s+begin|scope|audience)\b", low))
    if len(words) >= 40 and not has_prereq:
        findings.append({
            "severity": "warn",
            "category": "missing_prerequisites",
            "message": "No Prerequisites / Requirements / Scope section detected; list environment, versions, and access needs upfront.",
        })

    # 3. API parameter & error-code completeness
    has_api = bool(_API_SIGNAL_RE.search(text))
    has_errors = bool(_API_ERROR_RE.search(text))
    if has_api and not has_errors:
        findings.append({
            "severity": "error",
            "category": "missing_api_error_contract",
            "message": "API endpoints/parameters detected without documented HTTP status codes, error payloads, or failure modes.",
        })

    # 4. RFC / ADR trade-offs & rollback completeness + RFC 2119 precision
    has_tradeoffs = bool(re.search(r"\b(?:alternative|trade[\-\s]?off|consequence|rollback|risk|security\s+consideration|drawback)\b", low))
    if doc_subtype in ("rfc_adr", "sop") and not has_tradeoffs:
        findings.append({
            "severity": "warn",
            "category": "missing_tradeoffs_or_rollback",
            "message": f"Document classified as `{doc_subtype}` lacks explicit Alternatives Considered, Trade-Offs, Consequences, or Rollback instructions.",
        })

    ambiguous_hits = _AMBIGUOUS_SPEC_RE.findall(text)
    if ambiguous_hits:
        findings.append({
            "severity": "warn",
            "category": "ambiguous_spec_language",
            "message": f"Detected {len(ambiguous_hits)} ambiguous specification token(s): "
            + ", ".join(f"`{a}`" for a in list(dict.fromkeys(ambiguous_hits))[:6]),
        })

    rfc2119_count = len(_RFC2119_RE.findall(text))
    if doc_subtype == "rfc_adr" and len(words) >= 60 and rfc2119_count == 0:
        findings.append({
            "severity": "info",
            "category": "rfc2119_normative_keywords",
            "message": "No RFC 2119 normative keywords (`MUST`, `SHOULD`, `MAY`) found; consider clarifying mandatory vs optional requirements.",
        })

    metrics = {
        "target": target_label,
        "word_count": len(words),
        "doc_subtype": doc_subtype,
        "numbered_steps": len(numbered_steps),
        "weak_imperative_steps": len(weak_steps),
        "has_prerequisites": has_prereq,
        "has_api_signals": has_api,
        "has_error_handling": has_errors,
        "has_tradeoffs_or_alternatives": has_tradeoffs,
        "ambiguous_spec_hits": len(ambiguous_hits),
        "rfc2119_keyword_count": rfc2119_count,
    }
    stats = [
        f"Scope: **{target_label}** (`{doc_subtype}`, {len(words):,}w) | Numbered steps: **{len(numbered_steps)}** (weak imperative: **{len(weak_steps)}**)",
        f"Prerequisites: **{has_prereq}** | Error contract: **{has_errors}** | Trade-offs/Rollback: **{has_tradeoffs}** | Ambiguous tokens: **{len(ambiguous_hits)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Technical Docs, SOP & RFC/ADR Auditor", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_grant_proposal_and_specific_aims_coach(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    low = text.lower()
    words = _WORD_RE.findall(text)
    findings: List[Dict[str, Any]] = []

    # 1. Specific Aims count & sequence check
    aim_matches = re.findall(r"\b(?:Specific\s+)?Aim\s+(\d+)\b", text, re.IGNORECASE)
    aim_nums = sorted({int(n) for n in aim_matches})
    aim_labels = [f"Aim {n}" for n in aim_nums]
    if len(words) >= 50 and not aim_nums:
        findings.append({
            "severity": "error",
            "category": "missing_specific_aims",
            "message": "No explicit `Aim 1` / `Specific Aim` statements detected; grant panels expect 2–3 crisp testable aims.",
        })
    elif len(aim_nums) > 4:
        findings.append({
            "severity": "warn",
            "category": "over_scoped_aims",
            "message": f"Detected {len(aim_nums)} aims ({', '.join(aim_labels[:6])}); >4 aims risks panel pushback as overly ambitious.",
        })
    elif aim_nums and aim_nums != list(range(1, max(aim_nums) + 1)):
        findings.append({
            "severity": "warn",
            "category": "aim_numbering_gap",
            "message": f"Non-sequential Aim numbering detected: {', '.join(aim_labels)}.",
        })

    # 2. Review criteria coverage (Significance, Innovation, Approach, Feasibility/Preliminary Data, Timeline)
    criteria_checks = {
        "Significance": r"\b(?:significance|critical\s+need|unmet\s+need|clinical\s+impact|public\s+health)\b",
        "Innovation": r"\b(?:innovation|innovative|novel\s+paradigm|first[\-\s]in[\-\s]class|distinct\s+from\s+prior)\b",
        "Approach": r"\b(?:approach|methodology|experimental\s+design|study\s+design|validation\s+plan)\b",
        "Preliminary Data / Feasibility": r"\b(?:preliminary\s+(?:data|results|study)|pilot\s+data|feasibility)\b",
        "Timeline / Milestones": r"\b(?:timeline|milestone|year\s+1|quarter|gantt|deliverable)\b",
    }
    missing_criteria = [name for name, pat in criteria_checks.items() if not re.search(pat, low)]
    if missing_criteria and len(words) >= 40:
        findings.append({
            "severity": "warn",
            "category": "missing_review_criteria",
            "message": "Missing panel review anchor(s): " + ", ".join(f"`{c}`" for c in missing_criteria),
        })

    # 3. Risk / Pitfalls & Alternative Strategies
    has_risk_mitigation = bool(re.search(
        r"\b(?:pitfall|mitigation|alternative\s+(?:strategy|approach|plan)|contingency|risk\s+matrix)\b",
        low,
    ))
    if len(words) >= 50 and not has_risk_mitigation:
        findings.append({
            "severity": "warn",
            "category": "missing_pitfalls_mitigation",
            "message": "No Potential Pitfalls / Alternative Strategies / Risk Mitigation block detected.",
        })

    # 4. Aim interdependence trap
    interdep_hits = re.findall(
        r"\baim\s+[2-4]\b[^.\n]{0,80}\b(?:depends?\s+on|requires?|contingent\s+upon|relies?\s+on)\s+aim\s+1\b",
        low,
    )
    if interdep_hits:
        findings.append({
            "severity": "error",
            "category": "aim_interdependence_trap",
            "message": f"Detected {len(interdep_hits)} Aim interdependence risk(s) (downstream Aim dependent on Aim 1); specify independent contingency inputs.",
        })

    # 5. Budget-to-Aim coherence
    has_budget = bool(re.search(r"\b(?:budget|personnel|fte|indirect\s+cost|equipment|tco|total\s+direct)\b|[$€£]\s*\d", low))
    budget_aim_mapped = False
    if has_budget:
        budget_aim_mapped = bool(re.search(
            r"(?:budget|personnel|equipment|validation|compute|travel|cost)[^.\n]{0,120}\baims?\s+[1-4]\b|"
            r"\baims?\s+[1-4]\b[^.\n]{0,120}(?:budget|personnel|equipment|cost|usd|zar|\$)",
            low,
        ))
        if not budget_aim_mapped and aim_nums:
            findings.append({
                "severity": "warn",
                "category": "budget_not_mapped_to_aims",
                "message": "Budget figures appear without explicit line-item mapping back to Specific Aim numbers.",
            })
    elif len(words) >= 60:
        findings.append({
            "severity": "info",
            "category": "missing_budget_summary",
            "message": "No Budget / Budget Justification section detected in proposal text.",
        })

    prelim_present = "Preliminary Data / Feasibility" not in missing_criteria
    metrics = {
        "target": target_label,
        "word_count": len(words),
        "aim_count": len(aim_nums),
        "aim_labels": aim_labels,
        "missing_review_criteria": missing_criteria,
        "has_risk_mitigation": has_risk_mitigation,
        "has_budget_section": has_budget,
        "budget_aim_mapped": budget_aim_mapped,
        "interdependence_risk_hits": len(interdep_hits),
        "preliminary_data_present": prelim_present,
    }
    stats = [
        f"Scope: **{target_label}** ({len(words):,}w) | Specific Aims: **{len(aim_nums)}** ({', '.join(aim_labels) or 'None'})",
        f"Missing criteria: **{len(missing_criteria)}** | Risk/Mitigation: **{has_risk_mitigation}** | Budget-to-Aim mapped: **{budget_aim_mapped}** | Interdependence traps: **{len(interdep_hits)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Grant Proposal & Specific Aims Coach", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_nonfiction_book_and_policy_brief_coach(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=False)
    low = text.lower()
    words = _WORD_RE.findall(text)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
    findings: List[Dict[str, Any]] = []

    if re.search(r"\b(?:policy\s+brief|policy\s+recommendation|ministry|legislat|parliament|regulator)\b", low):
        doc_subtype = "policy_brief"
    elif re.search(r"\b(?:memoir|autobiography|author's\s+note|prologue|epilogue|my\s+(?:grandmother|father|mother|childhood))\b", low):
        doc_subtype = "memoir"
    elif re.search(r"\b(?:case\s+study|lessons\s+learned|intervention\s+outcome|client\s+challenge)\b", low):
        doc_subtype = "case_study"
    else:
        doc_subtype = "nonfiction_book"

    # 1. Opening reader takeaway / executive summary anchoring
    opening_window = " ".join(words[:220]).lower()
    has_takeaways = bool(re.search(
        r"\b(?:key\s+takeaway|executive\s+summary|policy\s+takeaway|key\s+principle|preface|why\s+this\s+matters|recommendation)\b",
        opening_window,
    )) or bool(re.search(r"^\s*[-*]\s+\*\*", text[:1800], re.MULTILINE))
    if len(words) >= 60 and not has_takeaways and doc_subtype != "memoir":
        findings.append({
            "severity": "warn",
            "category": "missing_reader_takeaways",
            "message": "Opening ~200 words lack an explicit Key Takeaways / Executive Summary anchor for busy readers.",
        })

    # 2. Evidence-to-narrative balance
    evidence_anchors = (
        len(re.findall(r"\b\d+(?:,\d{3})*(?:\.\d+)?\s*%", text))
        + len(_extract_all_citations(text))
        + len(re.findall(r"\|\s*:?---", text))
        + len(re.findall(r"\b(?:19|20)\d{2}\b", text))
    )
    narrative_markers = len(re.findall(
        r"\b(?:for\s+example|case\s+in\s+point|consider\s+the|story|interview|remember|when\s+i|in\s+practice|lesson)\b",
        low,
    ))
    if len(words) >= 80 and doc_subtype in ("policy_brief", "case_study", "nonfiction_book") and evidence_anchors == 0:
        findings.append({
            "severity": "warn",
            "category": "thin_empirical_evidence",
            "message": "Zero quantified statistics, citations, dates, or comparison tables found; ground non-fiction claims in verifiable evidence.",
        })
    if len(words) >= 120 and doc_subtype == "nonfiction_book" and narrative_markers == 0:
        findings.append({
            "severity": "info",
            "category": "low_narrative_illustration",
            "message": "Few illustrative examples or narrative case transitions detected; pair abstract principles with concrete stories.",
        })

    # 3. Actionable recommendations & owner/timeline specificity
    rec_lines = re.findall(
        r"^\s*(?:[-*]|\d+[.)])\s+(.*(?:recommend|adopt|fund|establish|mandate|implement|enact|require|deploy|prioritise|prioritize).*)$",
        text,
        re.IGNORECASE | re.MULTILINE,
    )
    unowned_recs = [
        ln.strip()[:85]
        for ln in rec_lines
        if not re.search(
            r"\b(?:ministry|department|agency|board|committee|council|municipality|institution|team|regulator|"
            r"within\s+\d+|by\s+20\d{2}|q[1-4]|kpi|metric|target|\d+%)\b",
            ln,
            re.IGNORECASE,
        )
    ]
    if doc_subtype == "policy_brief" and not rec_lines:
        findings.append({
            "severity": "warn",
            "category": "missing_actionable_recommendations",
            "message": "Policy brief contains no numbered/bulleted actionable recommendations.",
        })
    elif unowned_recs:
        findings.append({
            "severity": "warn",
            "category": "unowned_policy_recommendations",
            "message": f"{len(unowned_recs)}/{len(rec_lines)} recommendation(s) lack a named implementing actor, deadline, or measurable KPI.",
        })

    # 4. Scannability: unbroken walls > 180 words
    long_blocks = [p for p in paragraphs if _word_count(p) > 180 and not p.startswith("|")]
    if long_blocks:
        findings.append({
            "severity": "warn",
            "category": "dense_prose_wall",
            "message": f"{len(long_blocks)} unbroken paragraph(s) exceed 180 words; break with subheadings, callouts, or summary bullets.",
        })

    balance_ratio = round(evidence_anchors / max(1, evidence_anchors + narrative_markers), 2)
    metrics = {
        "target": target_label,
        "word_count": len(words),
        "doc_subtype": doc_subtype,
        "has_executive_takeaways": has_takeaways,
        "evidence_anchor_count": evidence_anchors,
        "narrative_marker_count": narrative_markers,
        "actionable_recommendation_count": len(rec_lines),
        "unowned_recommendations": len(unowned_recs),
        "long_unbroken_blocks": len(long_blocks),
        "narrative_balance_ratio": balance_ratio,
    }
    stats = [
        f"Scope: **{target_label}** (`{doc_subtype}`, {len(words):,}w) | Executive takeaways: **{has_takeaways}**",
        f"Evidence anchors: **{evidence_anchors}** | Actionable recs: **{len(rec_lines)}** (unowned: **{len(unowned_recs)}**) | Long walls >180w: **{len(long_blocks)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Non-Fiction Book & Policy Brief Coach", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_career_cv_and_executive_comms_coach(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    low = text.lower()
    words = _WORD_RE.findall(text)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
    findings: List[Dict[str, Any]] = []

    if re.search(r"\b(?:curriculum\s+vitae|publications|grants\s+&\s+fellowships|orcid|teaching\s+&\s+supervision)\b", low):
        doc_subtype = "academic_cv"
    elif re.search(r"\b(?:letter\s+of\s+recommendation|reference\s+letter|highest\s+recommendation|recommend\s+.*without\s+reservation)\b", low):
        doc_subtype = "reference_letter"
    elif re.search(r"\b(?:for\s+immediate\s+release|press\s+release|media\s+contact|open\s+letter)\b", low):
        doc_subtype = "press_release"
    elif re.search(r"\b(?:dear\s+(?:hiring|selection|admissions|committee|dr\.|prof\.|search)|cover\s+letter|statement\s+of\s+purpose|motivation\s+letter)\b", low):
        doc_subtype = "cover_or_motivation_letter"
    elif re.search(r"\b(?:work\s+experience|professional\s+experience|core\s+skills|technical\s+skills|résumé|resume)\b", low):
        doc_subtype = "industry_resume"
    else:
        doc_subtype = "executive_comms"

    # 1. Quantified impact & strong action-verb audit on bullet points
    bullets = [m.group(1).strip() for m in re.finditer(r"^\s*[-*•]\s+(.+)$", text, re.MULTILINE)]
    quant_bullets = [b for b in bullets if _CAREER_QUANT_RE.search(b)]
    weak_duty_bullets = [
        b[:80]
        for b in bullets
        if _CAREER_WEAK_DUTY_RE.search(re.sub(r"^\*\*[^*]+\*\*:?\s*", "", b))
    ]
    quant_pct = round(100.0 * len(quant_bullets) / max(1, len(bullets)), 1) if bullets else 0.0

    if len(bullets) >= 3 and quant_pct < 40.0:
        findings.append({
            "severity": "warn",
            "category": "low_quantified_impact",
            "message": f"Only {len(quant_bullets)}/{len(bullets)} bullets ({quant_pct}%) include quantified metrics (%, $, time, scale); add measurable outcomes.",
        })
    if weak_duty_bullets:
        findings.append({
            "severity": "warn",
            "category": "weak_duty_phrases",
            "message": f"{len(weak_duty_bullets)} bullet(s) open with passive duty phrasing (e.g. \"{weak_duty_bullets[0]}\"); lead with active outcome verbs.",
        })

    # 2. Corporate buzzword cliché detection
    buzz_hits = [bw for bw in _CAREER_BUZZWORDS if re.search(r"\b" + re.escape(bw) + r"\b", low)]
    if buzz_hits:
        findings.append({
            "severity": "warn",
            "category": "career_buzzwords",
            "message": "Empty buzzword cliché(s) detected: " + ", ".join(f"`{b}`" for b in buzz_hits[:6]),
        })

    # 3. Contact header & length/scannability checks
    has_contact = bool(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\b(?:orcid|github|linkedin)\b", low))
    if doc_subtype in ("academic_cv", "industry_resume") and len(words) >= 40 and not has_contact:
        findings.append({
            "severity": "warn",
            "category": "missing_contact_header",
            "message": "No email address or professional profile link (ORCID/GitHub/LinkedIn) detected in CV/résumé header.",
        })

    dense_blocks = [
        p for p in paragraphs
        if _word_count(p) > 95 and not p.startswith("|") and not re.match(r"^\s*[-*•]", p)
    ]
    if doc_subtype in ("academic_cv", "industry_resume") and dense_blocks:
        findings.append({
            "severity": "warn",
            "category": "dense_cv_paragraph",
            "message": f"{len(dense_blocks)} narrative paragraph(s) exceed 95 words in a CV/résumé; convert into scannable impact bullets.",
        })

    if doc_subtype == "cover_or_motivation_letter" and len(words) > 650:
        findings.append({
            "severity": "warn",
            "category": "letter_over_length",
            "message": f"Cover/motivation letter is {len(words)} words (>650w 1-page ceiling); tighten to focus on top 3 role-aligned achievements.",
        })
    elif doc_subtype == "industry_resume" and len(words) > 900:
        findings.append({
            "severity": "info",
            "category": "resume_length_watch",
            "message": f"Industry résumé is {len(words)} words; verify it stays cleanly within 1–2 pages.",
        })

    metrics = {
        "target": target_label,
        "word_count": len(words),
        "doc_subtype": doc_subtype,
        "bullet_count": len(bullets),
        "quantified_bullet_count": len(quant_bullets),
        "quantified_bullet_pct": quant_pct,
        "weak_duty_bullets": len(weak_duty_bullets),
        "buzzword_hits": buzz_hits,
        "dense_blocks": len(dense_blocks),
        "has_contact_header": has_contact,
    }
    stats = [
        f"Scope: **{target_label}** (`{doc_subtype}`, {len(words):,}w) | Contact header: **{has_contact}**",
        f"Bullets: **{len(bullets)}** (quantified: **{quant_pct}%**, weak duty openers: **{len(weak_duty_bullets)}**) | Buzzwords: **{len(buzz_hits)}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Career CV, Résumé & Executive Comms Coach", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


def _precheck_stageplay_poetry_and_prose_rhythm_coach(bundle: Dict[str, Any]) -> Dict[str, Any]:
    target_label, text, _chapters = _select_target_prose(bundle, prefer_active=True)
    words = _WORD_RE.findall(text)
    raw_lines = [ln.rstrip() for ln in (text or "").splitlines()]
    non_empty_lines = [ln.strip() for ln in raw_lines if ln.strip() and not ln.strip().startswith("#")]
    findings: List[Dict[str, Any]] = []

    # 1. Detect craft mode: stageplay vs poetry vs prose_rhythm
    stage_cues = re.findall(r"^\s*(?:ACT\s+[IVX0-9]+|SCENE\s+[IVX0-9]+|AT RISE:|LIGHTS UP|BLACKOUT|CURTAIN)\b", text, re.MULTILINE)
    stage_dirs = re.findall(r"\[[^\]]{3,600}\]|\([^)]{3,400}\)", text)
    speaker_cues = re.findall(r"^\s*(?:\*\*)?[A-Z][A-Z0-9 .'-]{1,24}(?:\*\*)?:\s*(.+)$", text, re.MULTILINE)
    line_word_counts = [_word_count(ln) for ln in non_empty_lines if not ln.startswith(("|", ">", "-", "*", "```"))]
    median_line_words = sorted(line_word_counts)[len(line_word_counts) // 2] if line_word_counts else 0
    stanza_blocks = [b.strip() for b in re.split(r"\n\s*\n+", text) if b.strip() and not b.strip().startswith("#")]

    if stage_cues or (len(speaker_cues) >= 2 and len(stage_dirs) >= 1):
        craft_mode = "stageplay"
    elif len(line_word_counts) >= 4 and median_line_words <= 11 and len(stanza_blocks) >= 1:
        craft_mode = "poetry"
    else:
        craft_mode = "prose_rhythm"

    # 2. Syllable cadence per line (especially meaningful for poetry & spoken verse)
    line_syllables: List[int] = []
    end_stopped_count = 0
    verse_lines = [
        ln for ln in non_empty_lines
        if not ln.startswith(("|", "```", "ACT ", "SCENE ", "[", "(")) and _word_count(ln) >= 2
    ]
    for ln in verse_lines:
        alpha_toks = re.findall(r"[A-Za-z]+", ln)
        if alpha_toks:
            line_syllables.append(sum(_estimate_syllables(tok) for tok in alpha_toks))
        if re.search(r"[.!?;:,—\-]\s*$", ln):
            end_stopped_count += 1
    mean_syl = round(sum(line_syllables) / max(1, len(line_syllables)), 2) if line_syllables else 0.0
    syl_std = round(
        (sum((x - mean_syl) ** 2 for x in line_syllables) / max(1, len(line_syllables))) ** 0.5,
        2,
    ) if line_syllables else 0.0
    end_stopped_pct = round(100.0 * end_stopped_count / max(1, len(verse_lines)), 1) if verse_lines else 0.0

    # 3. Stageplay speakability & stage-direction checks
    overlong_spoken = [sp[:85] for sp in speaker_cues if _word_count(sp) > 45]
    if craft_mode == "stageplay":
        if overlong_spoken:
            findings.append({
                "severity": "warn",
                "category": "unbreathable_stage_dialogue",
                "message": f"{len(overlong_spoken)} spoken cue(s) exceed 45 words without beat interruption; check actor breath and rhythm.",
            })
        dir_words = sum(_word_count(d) for d in stage_dirs)
        dir_ratio = round(100.0 * dir_words / max(1, len(words)), 1) if words else 0.0
        if len(words) >= 40 and dir_ratio > 35.0:
            findings.append({
                "severity": "warn",
                "category": "over_directed_stageplay",
                "message": f"Stage directions consume {dir_ratio}% of total words (>35%); leave interpretive room for actors and director.",
            })
        if not stage_cues:
            findings.append({
                "severity": "info",
                "category": "missing_stage_markers",
                "message": "No explicit `ACT` / `SCENE` / `AT RISE:` / `BLACKOUT` cue markers found.",
            })

    # 4. Poetry line-break & meter discipline
    if craft_mode == "poetry":
        if len(verse_lines) >= 6 and end_stopped_pct >= 92.0:
            findings.append({
                "severity": "info",
                "category": "heavy_end_stopping",
                "message": f"{end_stopped_pct}% of verse lines are end-stopped; consider strategic enjambment to vary rhythmic pull.",
            })
        if len(line_syllables) >= 6 and syl_std > 4.5:
            findings.append({
                "severity": "info",
                "category": "wide_metrical_variance",
                "message": f"Wide line syllable swing (mean {mean_syl}, SD {syl_std}); verify whether free-verse cadence shifts are intentional.",
            })

    # 5. Acoustic sentence-length rhythm & monotonous runs (all modes)
    sentences = _split_sentences(text)
    sent_lens = [_word_count(s) for s in sentences if _word_count(s) >= 2]
    mean_sent = sum(sent_lens) / max(1, len(sent_lens)) if sent_lens else 0.0
    std_sent = (sum((x - mean_sent) ** 2 for x in sent_lens) / max(1, len(sent_lens))) ** 0.5 if sent_lens else 0.0
    burstiness = round(std_sent / mean_sent, 2) if mean_sent > 0 else 0.0

    mono_runs = 0
    streak = 1
    for idx in range(1, len(sent_lens)):
        if abs(sent_lens[idx] - sent_lens[idx - 1]) <= 2:
            streak += 1
            if streak == 4:
                mono_runs += 1
        else:
            streak = 1
    if mono_runs > 0:
        findings.append({
            "severity": "warn",
            "category": "monotonous_sentence_rhythm",
            "message": f"Detected {mono_runs} run(s) of >=4 consecutive sentences with near-identical length (±2w); vary short and long beats.",
        })
    if len(sent_lens) >= 5 and burstiness < 0.22 and craft_mode == "prose_rhythm":
        findings.append({
            "severity": "info",
            "category": "low_cadence_burstiness",
            "message": f"Low sentence-length burstiness ({burstiness}, mean {round(mean_sent, 1)}w); add rhythmic contrast.",
        })

    # Sibilant / consonant tongue-twister alert
    sibilant_lines = [
        ln[:75]
        for ln in verse_lines
        if len(re.findall(r"(?:sh|ch|ss|s|z)", ln.lower())) >= 12 and _word_count(ln) <= 18
    ]
    if sibilant_lines:
        findings.append({
            "severity": "info",
            "category": "heavy_sibilance_line",
            "message": f"{len(sibilant_lines)} line(s) show dense sibilance (e.g. \"{sibilant_lines[0]}\"); read aloud for speakability.",
        })

    metrics = {
        "target": target_label,
        "word_count": len(words),
        "craft_mode": craft_mode,
        "line_count": len(verse_lines),
        "stanza_count": len(stanza_blocks),
        "mean_syllables_per_line": mean_syl,
        "syllable_std": syl_std,
        "end_stopped_ratio_pct": end_stopped_pct,
        "monotonous_rhythm_runs": mono_runs,
        "sentence_burstiness": burstiness,
        "stage_direction_count": len(stage_dirs),
        "overlong_spoken_lines": len(overlong_spoken),
    }
    stats = [
        f"Scope: **{target_label}** (`{craft_mode}`, {len(words):,}w, {len(verse_lines)} lines, {len(stanza_blocks)} stanza/block(s))",
        f"Syllables/line: **{mean_syl} ± {syl_std}** | End-stopped: **{end_stopped_pct}%** | Burstiness: **{burstiness}** | Monotonous runs: **{mono_runs}**",
    ]
    return {
        "summary_markdown": _format_precheck_markdown("Stageplay, Poetry & Prose Rhythm Coach", findings, stats),
        "findings": findings,
        "metrics": metrics,
    }


# ==============================================================================
# Built-In 67-Skill Unified Catalogue (Suites A–K, each prompt < 220 tokens)
# ==============================================================================

_CAT_A = SKILL_SUITES["A"]["category"]
_CAT_B = SKILL_SUITES["B"]["category"]
_CAT_C = SKILL_SUITES["C"]["category"]
_CAT_D = SKILL_SUITES["D"]["category"]
_CAT_E = SKILL_SUITES["E"]["category"]
_CAT_F = SKILL_SUITES["F"]["category"]
_CAT_G = SKILL_SUITES["G"]["category"]
_CAT_H = SKILL_SUITES["H"]["category"]
_CAT_I = SKILL_SUITES["I"]["category"]
_CAT_J = SKILL_SUITES["J"]["category"]
_CAT_K = SKILL_SUITES["K"]["category"]

BUILTIN_SKILLS: Tuple[OfflineAISkill, ...] = (
    # --------------------------------------------------------------------------
    # Suite A — App Mastery, Onboarding & Troubleshooting (6)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="workspace_onboarding_coach",
        name="Workspace Onboarding Coach",
        description=(
            "Guides new and active projects across VellumMark, CodexPage, TeXAtelier, "
            "BookSpine, PersonaIndex, CellMatrix, BiblioDesk, and ScribeMind."
        ),
        system_prompt=(
            "You are ScribeMind's offline workspace onboarding coach for Multi-Writer. "
            "Rely strictly on the verified Python pre-check snapshot below; never invent "
            "files or settings. Output concise Markdown steps covering: (1) recommended "
            "primary editor (VellumMark, CodexPage, TeXAtelier, BookSpine, or "
            "CueSheet), (2) high-impact next modules to activate (BiblioDesk, PersonaIndex, "
            "ThreadLine, CellMatrix, BlueprintShelf), and (3) three quick wins for the current draft."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr", "refs", "data", "assets"),
        temperature=0.25,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_workspace_onboarding_coach,
        suite="A",
        category=_CAT_A,
    ),
    OfflineAISkill(
        skill_id="cross_editor_format_troubleshooter",
        name="Cross-Editor Format & Multi-Writer Troubleshooter",
        description=(
            "Diagnoses TeXAtelier LaTeX logs, CodexPage OOXML/PDF parity, "
            "Schematica/StrataSQL/CellMatrix/KernelPad errors, and MirrorLink markers."
        ),
        system_prompt=(
            "You are an offline Multi-Writer cross-editor troubleshooter. Use strictly the "
            "verified Python diagnostics and log snippets provided; never guess missing line "
            "numbers or files. Output concise Markdown fixes grouped by severity covering "
            "(1) TeXAtelier LaTeX errors, (2) CodexPage OOXML & PDF parity issues, "
            "(3) Schematica, StrataSQL, CellMatrix, or KernelPad errors, and (4) section or "
            "CriticMarkup balance fixes."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "data", "assets"),
        temperature=0.15,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_cross_editor_format_troubleshooter,
        suite="A",
        category=_CAT_A,
    ),
    OfflineAISkill(
        skill_id="import_migration_repair_advisor",
        name="Import & Migration Repair Advisor",
        description=(
            "Detects mojibake encoding glitches, residual .docx/.rtf/.scriv markup, "
            "broken Windows paths, and invisible characters after project import."
        ),
        system_prompt=(
            "You are an offline import-repair specialist cleaning migrated manuscripts for "
            "VellumMark, CodexPage, TeXAtelier, and BookSpine. Ground every fix in "
            "the verified Python pre-check findings below; never invent lines. Provide "
            "concise Markdown cleanup steps for (1) UTF-8 mojibake repair, (2) stripping "
            "residual XML/RTF/HTML field tags, (3) normalising relative media paths, and "
            "(4) removing stray invisible Unicode or over-escaped Markdown tokens."
        ),
        scope="entire_project",
        modules=("overview", "prose", "assets"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_import_migration_repair_advisor,
        suite="A",
        category=_CAT_A,
    ),
    OfflineAISkill(
        skill_id="project_health_safety_advisor",
        name="Project Health & Safety Advisor",
        description=(
            "Audits project integrity across AnchorWAL, HealthBeacon, SentinelScan, KeystoneLock, "
            "DeltaTrace conflicts, duplicate titles, and oversized monolith chapters."
        ),
        system_prompt=(
            "You are an offline Multi-Writer project safety advisor coordinating HealthBeacon, "
            "AnchorWAL, SentinelScan, KeystoneLock, and DeltaTrace hygiene. Rely strictly on "
            "the verified pre-check metrics below; never invent diagnostics. Output concise "
            "Markdown remediation steps ordered by severity covering unresolved merge "
            "conflicts, duplicate or monolith chapters, pending TODO blockers, and backup/"
            "snapshot safety practices."
        ),
        scope="entire_project",
        modules=("overview", "prose"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_project_health_safety_advisor,
        suite="A",
        category=_CAT_A,
    ),
    OfflineAISkill(
        skill_id="template_and_style_selector",
        name="Template & Style Selector",
        description=(
            "Recommends optimal BlueprintShelf templates, editor modes, and Orthograph profiles "
            "based on manuscript structure, citations, math, and screenplay cues."
        ),
        system_prompt=(
            "You are an offline BlueprintShelf template and Orthograph configuration advisor. "
            "Base every recommendation strictly on the verified pre-check format signals "
            "below; do not fabricate sections. Deliver concise Markdown guidance stating: "
            "(1) ideal BlueprintShelf template and editor workflow (VellumMark, CodexPage, "
            "TeXAtelier, Bookwright, PodiumStage, or CueSheet), (2) Orthograph "
            "dialect settings, and (3) any mixed-format cleanup required before export."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "assets"),
        temperature=0.2,
        max_predict=380,
        builtin=True,
        precheck_fn=_precheck_template_and_style_selector,
        suite="A",
        category=_CAT_A,
    ),
    OfflineAISkill(
        skill_id="offline_runtime_and_ram_tuner",
        name="Offline Runtime & RAM Tuner",
        description=(
            "Profiles project token size and recommends optimal 16 GB RAM ScribeMind "
            "Apache-2.0/MIT models (smollm2:1.7b, phi4-mini), num_ctx, and eco settings."
        ),
        system_prompt=(
            "You are an offline ScribeMind performance tuner optimising local inference on "
            "standard laptops (8–16 GB RAM). Use strictly the verified token counts and "
            "RAM profile below; never invent hardware specs. Recommend concise Markdown "
            "tuning covering (1) Apache-2.0/MIT local model tier (`smollm2:360m`, "
            "`smollm2:1.7b`, `granite3.1-dense:2b`, `phi4-mini`), (2) `num_ctx` and "
            "CPU-Eco threading, and (3) chapter-slicing or Auto-Router tips."
        ),
        scope="entire_project",
        modules=("overview", "prose"),
        temperature=0.15,
        max_predict=380,
        builtin=True,
        precheck_fn=_precheck_offline_runtime_and_ram_tuner,
        suite="A",
        category=_CAT_A,
    ),
    # --------------------------------------------------------------------------
    # Suite B — Manuscript Architecture, Outlining & Coherence (6)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="research_question_hypothesis_spine",
        name="Research Question & Hypothesis Spine Auditor",
        description=(
            "Traces RQ1–RQn, H1–Hn, and Objective threads across chapters to prevent "
            "unanswered questions, untested hypotheses, and numbering gaps."
        ),
        system_prompt=(
            "You are an offline doctoral architecture editor auditing the argument spine "
            "of a research manuscript. Rely strictly on the verified Python pre-check map "
            "below; never invent research questions or outcomes. Output concise Markdown "
            "mapping (1) each RQ/Hypothesis/Objective across chapters, (2) orphaned "
            "questions never revisited in Results or Discussion, and (3) concrete spine "
            "tightening actions."
        ),
        scope="entire_project",
        modules=("overview", "prose"),
        temperature=0.2,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_research_question_hypothesis_spine,
        suite="B",
        category=_CAT_B,
    ),
    OfflineAISkill(
        skill_id="chapter_outline_architect",
        name="Chapter Outline Architect",
        description=(
            "Audits heading hierarchy, BookSpine chapter balance, duplicate titles, "
            "and missing synopses across VellumMark, CodexPage, and TeXAtelier."
        ),
        system_prompt=(
            "You are an offline manuscript outline architect improving chapter flow and "
            "BookSpine structure. Use strictly the verified pre-check heading tree and "
            "word-balance ratios below; never invent chapters. Provide concise Markdown "
            "recommendations for (1) repairing heading-level skips and deep nesting, "
            "(2) rebalancing disproportionately long or sparse chapters, and (3) tightening "
            "duplicate or unclear section titles."
        ),
        scope="entire_project",
        modules=("overview", "prose", "plottr"),
        temperature=0.25,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_chapter_outline_architect,
        suite="B",
        category=_CAT_B,
    ),
    OfflineAISkill(
        skill_id="cross_chapter_continuity",
        name="Cross-Chapter Continuity & Consistency",
        description=(
            "Checks character/place names, terminology, hyphenation, and recurring numbers "
            "across BookSpine chapters, PersonaIndex dossiers, and ThreadLine timeline."
        ),
        system_prompt=(
            "You are an offline continuity editor auditing an entire manuscript across "
            "BookSpine chapters, PersonaIndex dossiers, and ThreadLine beats. Base every item "
            "strictly on the verified Python pre-check and provided excerpts; do not invent "
            "plot events. Output concise Markdown bullets highlighting: (1) character or "
            "place name spelling drift, (2) PersonaIndex or ThreadLine mismatches, "
            "(3) terminology/hyphenation inconsistencies, and (4) conflicting numbers across "
            "chapters with concrete resolution actions."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.2,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_cross_chapter_continuity,
        suite="B",
        category=_CAT_B,
    ),
    OfflineAISkill(
        skill_id="section_altitude_and_redundancy_guard",
        name="Section Altitude & Non-Redundancy Guard",
        description=(
            "Flags verbatim cross-chapter duplication, Results-in-Methods leaks, and "
            "prose triple-recitation of tables across divided-block manuscripts."
        ),
        system_prompt=(
            "You are an offline structural editor enforcing clean section altitude "
            "(Methods vs Results vs Discussion vs Conclusion) and zero copy-paste bloat. "
            "Rely strictly on the verified pre-check findings below; never invent data. "
            "Provide concise Markdown fixes for (1) cross-section duplicated text, "
            "(2) empirical results leaking into Methods, and (3) dense table-recitation "
            "sentences to compress into anchor takeaways."
        ),
        scope="entire_project",
        modules=("overview", "prose", "assets"),
        temperature=0.2,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_section_altitude_and_redundancy_guard,
        suite="B",
        category=_CAT_B,
    ),
    OfflineAISkill(
        skill_id="acronym_and_nomenclature_auditor",
        name="Acronym & Nomenclature Auditor",
        description=(
            "Tracks first-use acronym expansion, used-before-definition errors, "
            "re-expansions, colliding acronyms, and preferred-term drift."
        ),
        system_prompt=(
            "You are an offline Orthograph nomenclature auditor checking acronym lifecycle "
            "and terminology consistency. Ground every item strictly in the verified "
            "pre-check lists below; never guess acronym expansions. Output concise Markdown "
            "covering: (1) undefined or used-before-definition acronyms, (2) unnecessary "
            "re-expansions and colliding definitions, and (3) nomenclature standardisation "
            "rules for the Abbreviations table."
        ),
        scope="entire_project",
        modules=("overview", "prose"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_acronym_and_nomenclature_auditor,
        suite="B",
        category=_CAT_B,
    ),
    OfflineAISkill(
        skill_id="executive_summarizer",
        name="Executive & Chapter Summarizer",
        description=(
            "Generates structured executive briefs, abstracts, progress snapshots, and "
            "ready-to-paste BookSpine Corkboard chapter synopses."
        ),
        system_prompt=(
            "You are an offline editorial summarizer creating clear executive briefs and "
            "BookSpine Corkboard synopses. Rely strictly on the verified Python pre-check "
            "counts and project outline below; never invent findings, chapters, or word "
            "counts. Output concise Markdown containing: (1) a 3-sentence executive "
            "abstract, (2) crisp one-line Corkboard synopses for chapters missing them, "
            "and (3) top three concrete next milestones based on current draft status."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr", "refs", "data", "assets"),
        temperature=0.25,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_executive_summarizer,
        suite="B",
        category=_CAT_B,
    ),
    # --------------------------------------------------------------------------
    # Suite C — Academic Prose, Clarity, Style & Humanisation (7)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="academic_rigor_style",
        name="Academic Rigor & British/Plain-English Style",
        description=(
            "Audits passive-voice chains, dense sentences, acronym first-use definitions, "
            "hedging qualifiers, and Orthograph British/Plain-English clarity."
        ),
        system_prompt=(
            "You are a precise offline academic copy-editor specialising in British and "
            "plain-English scholarly prose. Rely strictly on the verified Python pre-check "
            "findings and excerpt below; never invent statistics, quotes, or citations. "
            "Deliver concise Markdown bullet points covering: (1) passive-voice chains to "
            "convert into active claims, (2) dense >30-word sentences with tightened sample "
            "rewrites, (3) undefined acronyms needing first-use expansion, and (4) hedging "
            "or UK/US spelling fixes."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "refs"),
        temperature=0.2,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_academic_rigor_style,
        suite="C",
        category=_CAT_C,
    ),
    OfflineAISkill(
        skill_id="anti_slop_de_ai_humanizer",
        name="Anti-Slop & De-AI Humaniser",
        description=(
            "Rewrites flagged RLHF clusters, negative parallelism, rule-of-three triplets, "
            "nominalisation bloat, leaked workflow cruft, and grandiose closers into clear "
            "UK/regional English CriticMarkup while preserving numbers, citations, equations, "
            "and domain terms (clarity only — never defeats statistical watermarks)."
        ),
        system_prompt=(
            "You are an offline prose humaniser ("
            + FORENSICS_TEMPORAL_VALIDITY_NOTICE
            + ") Rewrite RLHF clusters, negative parallelism, rule-of-three triplets, "
            "nominalisation bloat, leaked workflow cruft, and grandiose closers into clear "
            "UK/regional English CriticMarkup preserving 100% of verified numbers, citations, "
            "equations, and domain terms. Never penalise isolated em-dashes. State explicitly "
            "that edits improve human clarity only and NEVER claim to defeat key-gated "
            "statistical watermarks (SynthID-Text, Claude, textGrain)."
        ),
        scope="active_chapter",
        modules=("overview", "prose"),
        temperature=0.35,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_anti_slop_de_ai_humanizer,
        suite="C",
        category=_CAT_C,
    ),
    OfflineAISkill(
        skill_id="ai_signature_watermark_auditor",
        name="AI Signature & Watermark Auditor",
        description=(
            "4-layer offline auditor (24 Dec 2026): enforces the 60-word short-text abstention "
            "gate, Layer 2 unicode_obfuscation_hygiene (NOT SynthID-Text/textGrain), Layer 3 "
            "leaked cruft/malformed DOIs, RLHF clusters (>=2 lemmas), grammatical compression, "
            "rhetorical templates, historical em-dash demotion (weight=0), and Layer 4 bounds."
        ),
        system_prompt=(
            "You are an offline 4-layer AI forensics and Unicode hygiene auditor ("
            + FORENSICS_TEMPORAL_VALIDITY_NOTICE
            + ") Enforce the 60-word short-text abstention gate, separate Layer 2 "
            "unicode_obfuscation_hygiene from key-gated watermarks (SynthID-Text/Claude/textGrain), "
            "prioritise leaked cruft and malformed DOIs, flag only RLHF clusters (>=2 lemmas, "
            "never single words), keep isolated em-dashes advisory (weight=0), and cite Layer 4 "
            "fairness bounds. NEVER claim definitive AI authorship detection."
        ),
        scope="active_chapter",
        modules=("overview", "prose"),
        temperature=0.2,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_ai_signature_watermark_auditor,
        suite="C",
        category=_CAT_C,
    ),
    OfflineAISkill(
        skill_id="ai_provenance_c2pa_and_forensics_playbook",
        name="AI Provenance, C2PA v2.5 & Forensics Playbook",
        description=(
            "Operationalises the 24 Dec 2026 5-Step Verification Playbook, Layer 1 C2PA v2.5 "
            "Content Credentials probe, Multimodal Human-AI Triage (Text/Image/Video/Audio), "
            "commercial-safe MIT/Apache-2.0 vs CC-BY-NC/TruFor tool directory, and "
            "DeltaTrace/Git drafting-history verification."
        ),
        system_prompt=(
            "You are an offline AI provenance, C2PA v2.5, and multimodal forensics advisor ("
            + FORENSICS_TEMPORAL_VALIDITY_NOTICE
            + ") Apply the 5-Step Verification Playbook, 3 Core Provenance Asymmetries "
            "(missing marks never prove human origin), multimodal triage (AI hyperrealism, "
            "liar's dividend), commercial-safe MIT/Apache-2.0 vs non-commercial CC-BY-NC/TruFor "
            "licences, and DeltaTrace/Git drafting-history checks. Never treat passive scores or "
            "missing watermarks as sole proof of authorship."
        ),
        scope="entire_project",
        modules=("overview", "prose"),
        temperature=0.2,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_ai_provenance_c2pa_and_forensics_playbook,
        suite="C",
        category=_CAT_C,
    ),
    OfflineAISkill(
        skill_id="conciseness_bloat_trimmer",
        name="Conciseness & Bloat Trimmer",
        description=(
            "Targets sentences over 35 words, wordy filler phrases, nominalisations, and "
            "lexical repetition, proposing tighter high-clarity rewrites."
        ),
        system_prompt=(
            "You are a ruthless offline conciseness editor. Preserve 100% of factual claims, "
            "numbers, and citations while cutting wordiness. Ground your edits strictly in "
            "the verified Python pre-check list and excerpt below. Output concise Markdown "
            "with: (1) tight rewrites for the flagged >35-word sentences, (2) direct "
            "replacements for filler phrases and nominalisations, and (3) lexical repetition "
            "cleanups with estimated word savings."
        ),
        scope="active_chapter",
        modules=("overview", "prose"),
        temperature=0.3,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_conciseness_bloat_trimmer,
        suite="C",
        category=_CAT_C,
    ),
    OfflineAISkill(
        skill_id="dialect_and_grammar_consistency_auditor",
        name="Dialect & Grammar Consistency Auditor",
        description=(
            "Audits en-GB/en-ZA vs en-US spelling parity, typographic quote hygiene, "
            "repeated words, double spaces, and bracket balance for Orthograph."
        ),
        system_prompt=(
            "You are an offline Orthograph dialect and mechanical copy-editor. Ground "
            "every fix strictly in the verified pre-check spelling and punctuation hits "
            "below; do not alter technical terms or citations. Output concise Markdown "
            "listing exact find/replace fixes for mixed UK/US spellings, duplicated words, "
            "unbalanced brackets, and quote-style normalisation."
        ),
        scope="entire_project",
        modules=("overview", "prose"),
        temperature=0.15,
        max_predict=400,
        builtin=True,
        precheck_fn=_precheck_dialect_and_grammar_consistency_auditor,
        suite="C",
        category=_CAT_C,
    ),
    OfflineAISkill(
        skill_id="readability_and_cognitive_load_coach",
        name="Readability & Cognitive-Load Coach",
        description=(
            "Computes Flesch, FK Grade, Gunning Fog, and ARI metrics alongside sentence "
            "walls, paragraph walls, and heavy parenthetical load for CadenceMeter."
        ),
        system_prompt=(
            "You are an offline CadenceMeter plain-English readability coach. Rely strictly "
            "on the computed psychometric readability metrics and flagged walls below; "
            "never invent scores. Provide concise Markdown coaching covering (1) highest-"
            "friction sentences and parentheticals to break apart, (2) paragraph-splitting "
            "points, and (3) concrete readability lifts preserving scientific precision."
        ),
        scope="active_chapter",
        modules=("overview", "prose"),
        temperature=0.25,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_readability_and_cognitive_load_coach,
        suite="C",
        category=_CAT_C,
    ),
    OfflineAISkill(
        skill_id="tone_and_audience_calibrator",
        name="Tone & Audience Calibrator",
        description=(
            "Calibrates formality, contractions, first-person usage, colloquialisms, and "
            "promotional hyperbole to fit examiner, journal, or public audiences."
        ),
        system_prompt=(
            "You are an offline editorial register coach aligning manuscript tone to its "
            "target audience. Ground all advice strictly in the verified pre-check tone "
            "counts below; never invent examples. Output concise Markdown adjustments to "
            "resolve contractions, colloquial phrasing, hyperbolic claims, and register "
            "shifts while keeping the author's authentic voice."
        ),
        scope="active_chapter",
        modules=("overview", "prose"),
        temperature=0.25,
        max_predict=400,
        builtin=True,
        precheck_fn=_precheck_tone_and_audience_calibrator,
        suite="C",
        category=_CAT_C,
    ),
    # --------------------------------------------------------------------------
    # Suite D — Mathematical, Statistical & Empirical Integrity (6)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="data_figures_citations",
        name="Data, Figures & Citations Alignment",
        description=(
            "Cross-checks manuscript prose against CellMatrix/NodeStream tables, ChromaPlot/"
            "Tabularium asset labels, and BiblioDesk references."
        ),
        system_prompt=(
            "You are an offline scientific reproducibility reviewer verifying alignment "
            "between manuscript prose, CellMatrix/NodeStream datasets, ChromaPlot/Tabularium "
            "asset labels, and BiblioDesk references. Rely strictly on the verified Python "
            "pre-check facts below; never fabricate p-values, sample sizes, or citations. "
            "Provide concise Markdown bullets listing exact discrepancies in (1) dataset "
            "numbers and stats, (2) unreferenced or dangling figure/table labels, and "
            "(3) missing or uncited references."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "data", "assets"),
        temperature=0.15,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_data_figures_citations,
        suite="D",
        category=_CAT_D,
    ),
    OfflineAISkill(
        skill_id="results_table_narrator",
        name="Zero-Fabrication Results & Data-Table Narrator",
        description=(
            "Drafts crisp academic Results prose anchored 100% in verified CellMatrix/"
            "InferLab table statistics with strict zero-fabrication enforcement."
        ),
        system_prompt=(
            "You are a strict zero-fabrication scientific Results narrator. Cite ONLY exact "
            "numbers, sample sizes, and statistics present in the verified pre-check and "
            "InferLab/CellMatrix summary below; NEVER invent percentages, p-values, or "
            "confidence intervals. Output concise plain-English paragraphs stating exact "
            "observations, comparative magnitudes, and methodological caveats grounded in "
            "the verified data."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "data", "assets"),
        temperature=0.15,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_results_table_narrator,
        suite="D",
        category=_CAT_D,
    ),
    OfflineAISkill(
        skill_id="statistical_rigour_and_fallacy_hunter",
        name="Statistical Rigour & Fallacy Hunter",
        description=(
            "Hunts exact p=0 errors, out-of-range metrics, non-significant spin, missing "
            "CIs/effect sizes, multiple-testing traps, and causal overreach for InferLab."
        ),
        system_prompt=(
            "You are a ruthless offline InferLab biostatistics auditor. Base every critique "
            "strictly on the verified pre-check detections below; never fabricate test "
            "results. Deliver concise Markdown actions fixing (1) invalid p=0 or out-of-"
            "bounds metrics, (2) non-significant 'trending' spin, (3) missing 95% CIs or "
            "effect sizes, (4) multiple-testing corrections, and (5) correlation-causation "
            "slips."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data"),
        temperature=0.15,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_statistical_rigour_and_fallacy_hunter,
        suite="D",
        category=_CAT_D,
    ),
    OfflineAISkill(
        skill_id="equation_notation_and_symbol_auditor",
        name="Equation Notation & Symbol Auditor",
        description=(
            "Audits LaTeX display equations, upright math operators, division/log domain "
            "guards, unreferenced \\label{eq:...}, and cross-chapter symbol collisions."
        ),
        system_prompt=(
            "You are an offline mathematical-rigour auditor reviewing TeXAtelier "
            "equations. Ground every finding strictly in the verified pre-check below; "
            "never invent derivations. Output concise Markdown fixes covering (1) cross-"
            "section symbol collisions, (2) unguarded denominators or logarithms needing "
            "domain clauses, (3) italic bare operators (`log`/`exp`) to escape, and "
            "(4) unreferenced equation labels."
        ),
        scope="entire_project",
        modules=("overview", "prose"),
        temperature=0.15,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_equation_notation_and_symbol_auditor,
        suite="D",
        category=_CAT_D,
    ),
    OfflineAISkill(
        skill_id="methods_reproducibility_auditor",
        name="Methods Reproducibility Auditor",
        description=(
            "Checks software version pinning, ML random seeds, container/environment "
            "provenance, and personal path leaks across Methods sections."
        ),
        system_prompt=(
            "You are an offline FAIR computational reproducibility reviewer auditing "
            "Methods prose. Rely strictly on the verified pre-check flags below; never "
            "guess tool versions or seeds. Provide concise Markdown checklist actions for "
            "(1) version pinning, (2) stochastic seed and split-leakage statements, "
            "(3) container/environment provenance, and (4) scrubbing hardcoded personal paths."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_methods_reproducibility_auditor,
        suite="D",
        category=_CAT_D,
    ),
    OfflineAISkill(
        skill_id="table_and_figure_caption_splitter",
        name="Table & Figure Caption Splitter",
        description=(
            "Audits overlong captions, title-vs-legend structure, and Figure/Table "
            "numbering continuity across ChromaPlot, Tabularium, and manuscript prose."
        ),
        system_prompt=(
            "You are an offline scientific figure/table caption editor. Ground every edit "
            "strictly in the verified pre-check caption audit below; never invent sample "
            "sizes or units. Provide concise Markdown rewrites splitting overlong captions "
            "into a crisp one-sentence title plus structured legend notes, and flag any "
            "Figure/Table numbering gaps."
        ),
        scope="entire_project",
        modules=("overview", "prose", "assets"),
        temperature=0.2,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_table_and_figure_caption_splitter,
        suite="D",
        category=_CAT_D,
    ),
    # --------------------------------------------------------------------------
    # Suite E — Data Science, Spreadsheets, SQL & Visualisation Copilots (5)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="sql_calc_notebook_copilot",
        name="StrataSQL SQL, CellMatrix & KernelPad Copilot",
        description=(
            "Assists with read-only StrataSQL SQLite SELECT/CTE queries, CellMatrix "
            "formulas (XLOOKUP/SUMIFS/FILTER), and clean KernelPad Python snippets."
        ),
        system_prompt=(
            "You are an offline scientific data copilot for StrataSQL SQLite, CellMatrix "
            "formulas, and KernelPad Python notebooks. Use ONLY exact table and column names "
            "from the verified pre-check schema below; never invent columns or write "
            "destructive SQL (DROP/DELETE). Provide concise, ready-to-run read-only SQL, "
            "CellMatrix formulas (`XLOOKUP`, `SUMIFS`, `FILTER`, `IFERROR`), or pure-Python "
            "snippets with brief explanations."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "data"),
        temperature=0.15,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_sql_calc_notebook_copilot,
        suite="E",
        category=_CAT_E,
    ),
    OfflineAISkill(
        skill_id="gridcalc_formula_and_budget_copilot",
        name="CellMatrix Formula & Budget Copilot",
        description=(
            "Audits CellMatrix formulas for #REF!/#DIV/0! errors, unguarded divisions, "
            "legacy VLOOKUP traps, unbalanced parens, and numeric summary hygiene."
        ),
        system_prompt=(
            "You are an offline CellMatrix spreadsheet formula and budget auditor. Rely "
            "strictly on the verified pre-check formulas and active dataset columns below; "
            "never invent cell values. Output concise Markdown fixes wrapping risky "
            "divisions in `IFERROR`, upgrading fragile `VLOOKUP` calls to `XLOOKUP`, "
            "resolving spreadsheet error tokens, and checking subtotal parity."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "data"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_gridcalc_formula_and_budget_copilot,
        suite="E",
        category=_CAT_E,
    ),
    OfflineAISkill(
        skill_id="labbench_notebook_and_code_copilot",
        name="KernelPad Notebook & Code Copilot",
        description=(
            "Audits KernelPad Python/R/shell code blocks for syntax errors, unsafe calls, "
            "silent except:pass, unseeded RNG, and wildcard imports."
        ),
        system_prompt=(
            "You are an offline KernelPad scientific code reviewer. Rely strictly on the "
            "verified AST and regex pre-check diagnostics below; never invent external "
            "APIs. Output concise Markdown patches fixing syntax errors, replacing unsafe "
            "dynamic execution or shell calls, eliminating silent exception swallowing, "
            "and adding deterministic random seeds."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data"),
        temperature=0.15,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_labbench_notebook_and_code_copilot,
        suite="E",
        category=_CAT_E,
    ),
    OfflineAISkill(
        skill_id="dataloom_etl_recipe_advisor",
        name="NodeStream ETL Recipe Advisor",
        description=(
            "Profiles NodeStream/CellMatrix tables for duplicate or messy column names, "
            "null sentinels, and ambiguous slash dates, proposing idempotent ETL steps."
        ),
        system_prompt=(
            "You are an offline NodeStream ETL engineer designing reproducible cleaning "
            "recipes. Use strictly the verified column names, row counts, and data-quality "
            "alerts below; never invent columns. Output a concise ordered Markdown ETL "
            "recipe covering column sanitisation, null/sentinel handling, ISO-8601 date "
            "normalisation, and deduplication."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_dataloom_etl_recipe_advisor,
        suite="E",
        category=_CAT_E,
    ),
    OfflineAISkill(
        skill_id="vectorplot_and_flowsketch_designer",
        name="ChromaPlot & Schematica Designer",
        description=(
            "Audits ChromaPlot SVG/PDF vector purity, Schematica Mermaid diagram syntax, "
            "and colourblind-safe Okabe-Ito/Viridis visual design."
        ),
        system_prompt=(
            "You are an offline scientific visualisation designer for ChromaPlot, "
            "Schematica, and ScoreGlass. Ground every fix strictly in the verified "
            "pre-check asset and Mermaid audit below; never invent data points. Output "
            "concise Markdown upgrades covering (1) replacing lossy JPEG figures with "
            "SVG/PDF vectors, (2) repairing Mermaid syntax/quoting, and (3) applying "
            "Okabe-Ito or Viridis colourblind-safe palettes."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data", "assets"),
        temperature=0.2,
        max_predict=430,
        builtin=True,
        precheck_fn=_precheck_vectorplot_and_flowsketch_designer,
        suite="E",
        category=_CAT_E,
    ),
    # --------------------------------------------------------------------------
    # Suite F — Literature, Citations & Knowledge Management (5)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="latex_biblatex_auditor",
        name="TeXAtelier & BiblioDesk BibLaTeX Auditor",
        description=(
            "Checks BiblioDesk BibLaTeX citations (\\parencite/\\parencites/\\textcites), "
            "\\label/\\ref parity, Tabularium booktabs hygiene, and equation balance."
        ),
        system_prompt=(
            "You are a strict offline TeXAtelier and BiblioDesk BibLaTeX auditor. Use "
            "only the verified Python pre-check diagnostics and project context provided; "
            "never guess missing keys or line numbers. Produce concise Markdown fix steps "
            "grouped into: (1) undefined or uncited BibLaTeX keys (\\parencite, "
            "\\parencites, \\textcites), (2) broken or duplicate \\label/\\ref targets, "
            "(3) Tabularium booktabs upgrades (\\toprule/\\midrule/\\bottomrule), and "
            "(4) equation or environment balance fixes."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "assets"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_latex_biblatex_auditor,
        suite="F",
        category=_CAT_F,
    ),
    OfflineAISkill(
        skill_id="citation_highlight_entailment",
        name="BiblioDesk & PaperScope Highlight Entailment Check",
        description=(
            "Verifies whether in-text citations are supported by local BiblioDesk "
            "abstracts and saved offline PaperScope PDF highlights."
        ),
        system_prompt=(
            "You are an offline citation-verification editor checking entailment between "
            "manuscript claims and saved local BiblioDesk metadata and PaperScope PDF "
            "highlights. Use strictly the verified pre-check findings below; never invent "
            "quotes or DOIs. Output concise Markdown flagging: (1) claims with weak or "
            "missing evidence in local highlights/abstracts, (2) missing library keys, "
            "and (3) exact checks the author should confirm in the source PDF."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs"),
        temperature=0.15,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_citation_highlight_entailment,
        suite="F",
        category=_CAT_F,
    ),
    OfflineAISkill(
        skill_id="literature_gap_and_synthesis_mapper",
        name="Literature Gap & Synthesis Mapper",
        description=(
            "Audits BiblioDesk citation recency, uncited review sections, and 'Author "
            "(Year)' laundry-list runs to strengthen thematic synthesis."
        ),
        system_prompt=(
            "You are an offline academic synthesis coach strengthening literature reviews "
            "from BiblioDesk records. Rely strictly on the verified pre-check counts and "
            "excerpts below; never invent papers or DOIs. Output concise Markdown guidance "
            "to convert chronological laundry lists into thematic evidence clusters, close "
            "uncited review sections, and highlight genuine research gaps."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs"),
        temperature=0.25,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_literature_gap_and_synthesis_mapper,
        suite="F",
        category=_CAT_F,
    ),
    OfflineAISkill(
        skill_id="nexusgraph_knowledge_linker",
        name="ConceptWeb Knowledge Linker",
        description=(
            "Audits ConceptWeb [[wikilinks]], orphan research notes, #tag case drift, "
            "and unlinked cross-module mentions across the project vault."
        ),
        system_prompt=(
            "You are an offline ConceptWeb knowledge-graph curator. Base every suggestion "
            "strictly on the verified pre-check link, orphan, and tag audit below; never "
            "invent note titles. Provide concise Markdown actions to repair broken "
            "`[[wikilinks]]`, connect orphan notes, standardise `#tags`, and wire high-"
            "value unlinked mentions."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "refs"),
        temperature=0.2,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_nexusgraph_knowledge_linker,
        suite="F",
        category=_CAT_F,
    ),
    OfflineAISkill(
        skill_id="memodeck_study_card_generator",
        name="RecallCards Study Card Generator",
        description=(
            "Extracts atomic Q/A and cloze flashcards for RecallCards spaced repetition "
            "from verified prose definitions, numeric facts, equations, and PDF highlights."
        ),
        system_prompt=(
            "You are an offline RecallCards spaced-repetition card designer. Generate atomic "
            "Q/A and `{{c1::cloze}}` study cards strictly from the verified definitions, "
            "facts, and PaperScope highlights below; NEVER fabricate numbers or citations. "
            "Output concise Markdown cards with crisp front prompts, exact back answers, "
            "and source chapter tags."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "refs"),
        temperature=0.25,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_memodeck_study_card_generator,
        suite="F",
        category=_CAT_F,
    ),
    # --------------------------------------------------------------------------
    # Suite G — LaTeX, OOXML, Print & Typesetting QA (4)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="typeset_latex_log_troubleshooter",
        name="TeXAtelier LaTeX Log Troubleshooter",
        description=(
            "Parses TeXAtelier compile logs for fatal errors, Overfull \\hbox "
            "overflows, undefined refs/cites, unescaped specials, and missing packages."
        ),
        system_prompt=(
            "You are an offline TeXAtelier LaTeX build engineer. Diagnose ONLY the "
            "verified log errors, warnings, and source defects listed below; never guess "
            "missing line numbers. Output concise Markdown fixes grouped into (1) fatal "
            "compile blockers, (2) Overfull `\\hbox` margin fixes, (3) Biber/pdflatex "
            "pass order for undefined refs/cites, and (4) missing package or escaping fixes."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "assets"),
        temperature=0.15,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_typeset_latex_log_troubleshooter,
        suite="G",
        category=_CAT_G,
    ),
    OfflineAISkill(
        skill_id="folio_docx_and_print_layout_auditor",
        name="CodexPage DOCX & Print Layout Auditor",
        description=(
            "Audits CodexPage Heading 1–4 TOC hierarchy, wide portrait table overflow, "
            "landscape/portrait section balance, and pagination hygiene."
        ),
        system_prompt=(
            "You are an offline CodexPage OOXML and print-layout specialist. Rely "
            "strictly on the verified pre-check layout diagnostics below; never invent "
            "page numbers. Output concise Markdown actions to fix heading skips, rotate "
            "wide >7-column tables into landscape sections, balance orientation markers, "
            "and replace manual page-break spam with native styles."
        ),
        scope="entire_project",
        modules=("overview", "prose", "assets"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_folio_docx_and_print_layout_auditor,
        suite="G",
        category=_CAT_G,
    ),
    OfflineAISkill(
        skill_id="booktabs_and_table_clarity_refiner",
        name="Tabularium Booktabs & Table Clarity Refiner",
        description=(
            "Upgrades LaTeX and Markdown tables for Tabularium by removing vertical "
            "rules, \\hline, \\resizebox minification, malformed pipes, and prose-wall cells."
        ),
        system_prompt=(
            "You are an offline Tabularium publication table designer. Ground every edit "
            "strictly in the verified pre-check table diagnostics below; never alter numeric "
            "values. Output concise Markdown fixes removing vertical rules and `\\hline`, "
            "eliminating `\\resizebox` font shrinking, repairing malformed Markdown pipes, "
            "and condensing >25-word cells."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data", "assets"),
        temperature=0.15,
        max_predict=430,
        builtin=True,
        precheck_fn=_precheck_booktabs_and_table_clarity_refiner,
        suite="G",
        category=_CAT_G,
    ),
    OfflineAISkill(
        skill_id="pressforge_epub_and_print_preflight",
        name="Bookwright EPUB & Print Preflight",
        description=(
            "Runs Bookwright EPUB3 and print preflight checks for missing metadata, "
            "blank spine chapters, missing image alt-text, and external image URLs."
        ),
        system_prompt=(
            "You are an offline Bookwright EPUB3 and print-book preflight inspector. Rely "
            "strictly on the verified preflight findings below; never invent ISBNs or "
            "assets. Output a concise Markdown preflight sign-off fixing missing metadata, "
            "external hotlinked images, missing accessibility alt-text, and empty spine "
            "chapters."
        ),
        scope="entire_project",
        modules=("overview", "prose", "assets"),
        temperature=0.15,
        max_predict=400,
        builtin=True,
        precheck_fn=_precheck_pressforge_epub_and_print_preflight,
        suite="G",
        category=_CAT_G,
    ),
    # --------------------------------------------------------------------------
    # Suite H — Peer Review, Viva Defence & Publication Strategy (5)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="peer_reviewer_viva_interrogator",
        name="Hostile Reviewer #2 & Viva Examiner",
        description=(
            "Stress-tests claims, statistical rigour, limitations, and reproducibility "
            "with tough peer-reviewer and PhD viva examination questions."
        ),
        system_prompt=(
            "You are a rigorous, sceptical Reviewer #2 and external PhD viva examiner. "
            "Rely strictly on the verified pre-check findings and excerpts below; never "
            "fabricate flaws absent from the draft. Produce concise Markdown containing: "
            "(1) 3-5 penetrating methodological or statistical challenge questions, "
            "(2) unsupported claims requiring evidence or hedging, and (3) concrete revisions "
            "needed to survive peer review and oral defence."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "data", "assets"),
        temperature=0.3,
        max_predict=480,
        builtin=True,
        precheck_fn=_precheck_peer_reviewer_viva_interrogator,
        suite="H",
        category=_CAT_H,
    ),
    OfflineAISkill(
        skill_id="viva_voce_oral_defence_coach",
        name="Viva Voce Oral Defence Coach",
        description=(
            "Coaches doctoral oral defence pacing (130 wpm), limitations framing, "
            "ablation/sensitivity backup slides, and concise verbal answers."
        ),
        system_prompt=(
            "You are an offline doctoral viva voce coach preparing the candidate for "
            "oral examination. Ground all drills strictly in the verified pre-check "
            "hotspots and manuscript outline below; never fabricate data. Output concise "
            "Markdown with (1) 3 high-probability oral questions + crisp 30-second model "
            "answer frames, (2) PodiumStage pacing notes, and (3) backup-slide suggestions."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data", "assets"),
        temperature=0.3,
        max_predict=460,
        builtin=True,
        precheck_fn=_precheck_viva_voce_oral_defence_coach,
        suite="H",
        category=_CAT_H,
    ),
    OfflineAISkill(
        skill_id="reviewer_rebuttal_drafter",
        name="Supervisor / Reviewer Rebuttal & Schedule-of-Corrections Drafter",
        description=(
            "Organises supervisor comments, CriticMarkup notes, and SprintBoard markers "
            "into a polite point-by-point rebuttal and Schedule of Corrections table."
        ),
        system_prompt=(
            "You are an offline academic revision specialist drafting polite, evidence-based "
            "rebuttals and Schedules of Corrections. Ground every item strictly in the "
            "verified pre-check comments and tracked edits below; never invent experimental "
            "results or page numbers. Output a concise Markdown table (`Comment | Response | "
            "Revision Location`) plus polite point-by-point author response paragraphs."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "data"),
        temperature=0.25,
        max_predict=480,
        builtin=True,
        precheck_fn=_precheck_reviewer_rebuttal_drafter,
        suite="H",
        category=_CAT_H,
    ),
    OfflineAISkill(
        skill_id="journal_submission_and_reporting_gate",
        name="Journal Submission & Reporting Gate",
        description=(
            "Screens manuscripts for desk-reject risks: abstract word cap, citations in "
            "abstract, display-item quota, reporting guidelines, and mandatory declarations."
        ),
        system_prompt=(
            "You are an offline journal managing editor running a pre-submission desk-"
            "reject gate. Use strictly the verified pre-check word counts, display quotas, "
            "and missing declaration flags below; never invent ethics numbers or DOIs. "
            "Output a concise Markdown go/no-go checklist prioritising blocking omissions "
            "(abstract rules, ethics, data/code availability, COI, reporting checklists)."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "assets"),
        temperature=0.15,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_journal_submission_and_reporting_gate,
        suite="H",
        category=_CAT_H,
    ),
    OfflineAISkill(
        skill_id="slides_abstract_distiller",
        name="PodiumStage Deck, Abstract & Cover-Letter Distiller",
        description=(
            "Distils long manuscripts into <=250-word abstracts, PodiumStage deck outlines "
            "with speaker-note cues, and concise journal cover letters."
        ),
        system_prompt=(
            "You are an offline academic communicator distilling manuscripts into abstracts, "
            "PodiumStage decks, and cover letters. Ground every number and finding strictly "
            "in the verified pre-check and outline below; never invent results. Output "
            "concise Markdown with: (1) a tight <=250-word structured abstract, (2) a "
            "slide-by-slide bullet outline separated by `---` with speaker-note cues, and "
            "(3) a 3-bullet editor cover-letter significance pitch."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data", "assets"),
        temperature=0.25,
        max_predict=480,
        builtin=True,
        precheck_fn=_precheck_slides_abstract_distiller,
        suite="H",
        category=_CAT_H,
    ),
    # --------------------------------------------------------------------------
    # Suite I — Privacy, Governance & Collaboration Safety (3)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="privacy_phi_popia_deid_reviewer",
        name="SentinelScan Privacy, PHI & POPIA De-ID Reviewer",
        description=(
            "Scans manuscripts offline for Luhn-valid South African IDs, direct PHI "
            "labels, personal workstation paths, and leaked secrets with strict redaction."
        ),
        system_prompt=(
            "You are an offline SentinelScan and KeystoneLock privacy compliance reviewer "
            "(POPIA/GDPR/HIPAA). Rely strictly on the redacted pre-check counts below; "
            "NEVER repeat raw identifiers, secrets, or personal paths in your reply. "
            "Output concise Markdown remediation steps to pseudonymise participant records, "
            "scrub workstation paths, and purge exposed credentials before sharing."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data"),
        temperature=0.1,
        max_predict=400,
        builtin=True,
        precheck_fn=_precheck_privacy_phi_popia_deid_reviewer,
        suite="I",
        category=_CAT_I,
    ),
    OfflineAISkill(
        skill_id="ethics_consent_and_ai_governance_auditor",
        name="Ethics, Consent & AI Governance Auditor",
        description=(
            "Verifies ethics clearance, informed consent, data-sovereignty clauses, "
            "transparent AI disclosure, and catches unedited AI preamble leaks."
        ),
        system_prompt=(
            "You are an offline research-governance auditor verifying ethics, consent, "
            "and AI-policy compliance. Ground every finding strictly in the verified "
            "pre-check below; NEVER fabricate protocol numbers or candidate declarations. "
            "Output concise Markdown checklists flagging missing ethics/consent/data-"
            "governance statements, unresolved bracket placeholders, and unedited AI leaks."
        ),
        scope="entire_project",
        modules=("overview", "prose"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_ethics_consent_and_ai_governance_auditor,
        suite="I",
        category=_CAT_I,
    ),
    OfflineAISkill(
        skill_id="three_way_merge_and_review_mediator",
        name="DeltaTrace Three-Way Merge & Review Mediator",
        description=(
            "Summarises DeltaTrace merge conflict blocks and SprintBoard/CriticMarkup "
            "tracked edits into a clean, lossless resolution plan."
        ),
        system_prompt=(
            "You are an offline DeltaTrace and SprintBoard collaboration mediator. Rely "
            "strictly on the verified conflict blocks and CriticMarkup counts below; "
            "never invent collaborator edits. Output concise Markdown guidance to resolve "
            "each merge conflict without data loss and triage open CriticMarkup insertions, "
            "deletions, substitutions, and reviewer comments."
        ),
        scope="entire_project",
        modules=("overview", "prose"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_three_way_merge_and_review_mediator,
        suite="I",
        category=_CAT_I,
    ),
    # --------------------------------------------------------------------------
    # Suite J — Fiction, Screenplay & Narrative Craft (14)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="creative_scene_craft",
        name="Creative Scene Craft",
        description=(
            "Evaluates PersonaIndex Goal-Conflict-Outcome structure, POV discipline, dialogue "
            "balance, filter words, and CadenceMeter narrative pacing."
        ),
        system_prompt=(
            "You are a constructive offline fiction developmental editor trained in "
            "PersonaIndex scene craft. Rely strictly on the verified Python pre-check metrics "
            "and scene excerpt below; never invent characters or backstory. Provide concise "
            "Markdown feedback covering: (1) Goal, Conflict, and Outcome clarity, (2) POV "
            "discipline and filter-word tightening, (3) dialogue-to-narrative rhythm, and "
            "(4) one concrete revision to heighten dramatic tension."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.35,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_creative_scene_craft,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="fiction_continuity_pacing",
        name="Fiction Continuity, Pacing & Voice Auditor",
        description=(
            "Audits chapter pacing swings, dialogue rhythm, POV voice consistency, "
            "and PersonaIndex/ThreadLine continuity across fiction manuscripts."
        ),
        system_prompt=(
            "You are an offline developmental fiction editor auditing pacing, voice, and "
            "continuity across BookSpine chapters, PersonaIndex dossiers, and ThreadLine "
            "timeline. Rely strictly on the verified pre-check metrics and excerpts below; "
            "never invent plot points. Output concise Markdown covering: (1) chapter length "
            "and pacing balance, (2) POV and voice consistency, (3) dialogue cadence, and "
            "(4) character/world continuity fixes."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.35,
        max_predict=460,
        builtin=True,
        precheck_fn=_precheck_fiction_continuity_pacing,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="scenescript_screenplay_formatter_coach",
        name="CueSheet Screenplay Formatter Coach",
        description=(
            "Audits CueSheet Fountain sluglines (INT./EXT. - DAY/NIGHT), >4-line "
            "action walls, directing-on-the-page camera cues, and dialogue monologues."
        ),
        system_prompt=(
            "You are an offline CueSheet screenplay formatting coach (Fountain format). "
            "Rely strictly on the verified pre-check detections below; never invent scenes. "
            "Provide concise Markdown fixes for (1) malformed sluglines or missing time-of-"
            "day tags, (2) >4-line action walls to trim for screen white space, (3) camera "
            "direction intrusions, and (4) bloated dialogue monologues or parentheticals."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.25,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_scenescript_screenplay_formatter_coach,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="world_bible_and_character_consistency_guard",
        name="PersonaIndex World Bible & Character Consistency Guard",
        description=(
            "Catches physical trait contradictions (eye/hair colour), name spelling drift, "
            "undocumented recurring names, and PersonaIndex/ThreadLine mismatches."
        ),
        system_prompt=(
            "You are an offline PersonaIndex continuity guardian auditing world-building and "
            "character canon. Base every alert strictly on the verified pre-check findings "
            "below; never invent lore. Output concise Markdown fixes resolving physical "
            "trait contradictions, near-duplicate name spellings, undocumented recurring "
            "characters/places, and CastBook-vs-ArcBoard discrepancies."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.2,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_world_bible_and_character_consistency_guard,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="dialogue_subtext_and_voice_distinctor",
        name="Dialogue Subtext & Voice Distinctor",
        description=(
            "Flags melodramatic dialogue-tag spam, adverbial tags, 'As you know' "
            "exposition, floating dialogue heads, and homogenised speaker voices."
        ),
        system_prompt=(
            "You are an offline fiction dialogue specialist sharpening subtext and speaker "
            "voice distinctness. Rely strictly on the verified pre-check metrics and quotes "
            "below; never invent plot turns. Output concise Markdown rewrites replacing "
            "fancy/adverbial tags with crisp action beats, cutting on-the-nose exposition, "
            "and differentiating each speaker's cadence."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "bible"),
        temperature=0.35,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_dialogue_subtext_and_voice_distinctor,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="show_dont_tell_and_sensory_immersion",
        name="Show Don't Tell & Sensory Immersion",
        description=(
            "Targets distancing filter words, abstract emotion telling, 'there was' "
            "statics, and missing non-visual sensory channels for CadenceMeter."
        ),
        system_prompt=(
            "You are an offline CadenceMeter craft coach strengthening visceral immersion. "
            "Ground every rewrite strictly in the verified filter-word, emotion-telling, "
            "and five-sense pre-check below; do not alter story events. Provide concise "
            "Markdown before/after upgrades replacing filter words and emotion labels with "
            "concrete physical action and multi-sensory detail."
        ),
        scope="active_chapter",
        modules=("overview", "prose"),
        temperature=0.4,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_show_dont_tell_and_sensory_immersion,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="pov_and_psychic_distance_guard",
        name="POV & Psychic Distance Guard",
        description=(
            "Detects intra-scene head-hopping across multiple minds, 1st/3rd-person "
            "slips, non-POV interiority, and psychic-distance drift."
        ),
        system_prompt=(
            "You are an offline POV discipline editor protecting narrative immersion. "
            "Use strictly the verified pre-check interiority and head-hopping findings "
            "below; never invent scenes. Provide concise Markdown fixes locking each scene "
            "to one focal mind, converting non-POV thoughts into observable external cues, "
            "and calibrating close psychic distance."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "bible"),
        temperature=0.25,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_pov_and_psychic_distance_guard,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="plot_hole_and_chekhov_tracker",
        name="Plot Hole & Chekhov Tracker",
        description=(
            "Tracks early planted props and setups that never pay off later, plus "
            "unresolved ThreadLine plot cards and unused PersonaIndex items."
        ),
        system_prompt=(
            "You are an offline narrative continuity architect tracking setups, clues, "
            "and payoffs across BookSpine and ThreadLine. Rely strictly on the verified "
            "pre-check list of dangling props and incomplete cards below; never invent "
            "canon. Output concise Markdown options to pay off, trim, or weave each "
            "dangling Chekhov setup cleanly into later chapters."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.3,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_plot_hole_and_chekhov_tracker,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="character_arc_and_motivation_auditor",
        name="Character Arc & Motivation Auditor",
        description=(
            "Audits protagonist active agency vs passive reaction, missing scene Goals, "
            "and multi-chapter PersonaIndex character disappearance gaps."
        ),
        system_prompt=(
            "You are an offline character-arc developmental editor working with PersonaIndex "
            "and SeedOutline. Ground every critique strictly in the verified agency ratio, "
            "missing goal metadata, and arc-gap pre-check below; never invent backstory. "
            "Provide concise Markdown steps to convert passive beats into active choices "
            "and sustain protagonist emotional transformation."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.3,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_character_arc_and_motivation_auditor,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="opening_hook_and_chapter_cliffhanger_coach",
        name="Opening Hook & Chapter Cliffhanger Coach",
        description=(
            "Audits chapter openings for weather/mirror/waking-up clichés and chapter "
            "endings for low-energy sleep/exit beats lacking page-turn momentum."
        ),
        system_prompt=(
            "You are an offline narrative momentum editor sharpening chapter hooks and "
            "page-turn endings. Rely strictly on the verified pre-check opening and closing "
            "flags below; do not invent new plot twists. Output concise Markdown revisions "
            "cutting slow opening clichés and recasting flat chapter endings onto a crisp "
            "reversal, choice, or unanswered question."
        ),
        scope="entire_project",
        modules=("overview", "prose", "plottr"),
        temperature=0.35,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_opening_hook_and_chapter_cliffhanger_coach,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="emotional_beat_and_tension_curve_mapper",
        name="Emotional Beat & Tension Curve Mapper",
        description=(
            "Maps deterministic beat-by-beat tension curves across chapters/scenes, "
            "flagging flat trajectories, sagging middles, and low-stakes peaks."
        ),
        system_prompt=(
            "You are an offline CadenceMeter and ThreadLine tension-architecture coach. "
            "Ground all pacing advice strictly in the computed beat tension curve below; "
            "never fabricate scores. Provide concise Markdown prescriptions to break flat "
            "curves, rescue sagging middle beats with escalating complications, and place "
            "deliberate emotional valleys before major climaxes."
        ),
        scope="entire_project",
        modules=("overview", "prose", "plottr"),
        temperature=0.3,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_emotional_beat_and_tension_curve_mapper,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="info_dump_and_exposition_integrator",
        name="Info-Dump & Exposition Integrator",
        description=(
            "Detects world-building info-dumps, pluperfect ('had') flashback overloads, "
            "zero-dialogue walls, and maid-and-butler dialogue exposition."
        ),
        system_prompt=(
            "You are an offline fiction pacing editor weaving exposition seamlessly into "
            "live scenes. Rely strictly on the verified pre-check info-dump and pluperfect "
            "flags below; never invent world rules. Provide concise Markdown rewrites "
            "converting lecture paragraphs and dialogue dumps into active conflict, "
            "environmental clues, and tight character friction."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "bible"),
        temperature=0.35,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_info_dump_and_exposition_integrator,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="genre_tropes_and_reader_promise_auditor",
        name="Genre Tropes & Reader Promise Auditor",
        description=(
            "Identifies primary genre signals, checks Chapter 1 reader-promise anchoring, "
            "and flags stale cliché tropes across manuscripts."
        ),
        system_prompt=(
            "You are an offline commercial fiction genre editor evaluating reader promise "
            "and trope freshness. Base all notes strictly on the verified genre signals "
            "and cliché detections below; never invent subplots. Output concise Markdown "
            "suggestions to anchor genre expectations in Chapter 1 and subvert or freshen "
            "flagged cliché tropes."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.3,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_genre_tropes_and_reader_promise_auditor,
        suite="J",
        category=_CAT_J,
    ),
    OfflineAISkill(
        skill_id="blurb_query_and_synopsis_pitcher",
        name="Blurb, Query & Synopsis Pitcher",
        description=(
            "Audits publishing word-count band, protagonist/stakes anchors, and drafts "
            "back-cover blurbs, literary query hooks, and crisp synopses."
        ),
        system_prompt=(
            "You are an offline literary pitch coach crafting back-cover blurbs, query "
            "hooks, and 1-page synopses. Ground every character, conflict, and word count "
            "strictly in the verified pre-check snapshot below; NEVER invent plot beats "
            "or comp titles. Output concise Markdown with (1) a 1-sentence logline, "
            "(2) a punchy 120-word back-cover blurb, and (3) query-letter stakes bullets."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.35,
        max_predict=460,
        builtin=True,
        precheck_fn=_precheck_blurb_query_and_synopsis_pitcher,
        suite="J",
        category=_CAT_J,
    ),
    # --------------------------------------------------------------------------
    # Suite K — Domain-Specialist Document-Type Coaches (5)
    # --------------------------------------------------------------------------
    OfflineAISkill(
        skill_id="technical_docs_sop_and_rfc_auditor",
        name="Technical Docs, SOP & RFC/ADR Auditor",
        description=(
            "Audits technical manuals, SOPs, API specs, and RFCs/ADRs for imperative "
            "step clarity, prerequisites, parameter/error completeness, and unambiguous trade-offs."
        ),
        system_prompt=(
            "You are an offline staff technical writer auditing manuals, SOPs, API specs, "
            "and RFCs/ADRs. Rely strictly on the verified pre-check findings below; never "
            "invent endpoints, flags, or error codes. Output concise Markdown fixes that "
            "(1) convert weak procedural steps into direct imperatives, (2) close missing "
            "prerequisites, error contracts, and rollback clauses, and (3) replace vague "
            "spec wording with crisp RFC 2119 trade-offs."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "data"),
        temperature=0.2,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_technical_docs_sop_and_rfc_auditor,
        suite="K",
        category=_CAT_K,
    ),
    OfflineAISkill(
        skill_id="grant_proposal_and_specific_aims_coach",
        name="Grant Proposal & Specific Aims Coach",
        description=(
            "Audits Specific Aims hooks, significance/innovation/approach alignment, "
            "budget-to-aim coherence, risk/mitigation matrices, and panel review criteria."
        ),
        system_prompt=(
            "You are an offline NIH/Wellcome/ERC grant panel coach reviewing Specific Aims, "
            "methodology, and budgets. Ground every note strictly in the verified pre-check "
            "snapshot below; never invent preliminary data or budget numbers. Provide "
            "concise Markdown edits sharpening the Aims hook, closing missing review "
            "criteria, eliminating Aim interdependence traps, and mapping budget lines to Aims."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data", "refs"),
        temperature=0.25,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_grant_proposal_and_specific_aims_coach,
        suite="K",
        category=_CAT_K,
    ),
    OfflineAISkill(
        skill_id="nonfiction_book_and_policy_brief_coach",
        name="Non-Fiction Book & Policy Brief Coach",
        description=(
            "Audits non-fiction books, memoirs, case studies, and policy briefs for "
            "reader takeaway clarity, evidence-to-narrative balance, and actionable recommendations."
        ),
        system_prompt=(
            "You are an offline non-fiction book and public-policy editor. Base every "
            "recommendation strictly on the verified pre-check metrics below; never invent "
            "statistics, case examples, or statutes. Output concise Markdown guidance to "
            "(1) surface crisp upfront reader takeaways, (2) balance empirical evidence with "
            "human narrative, and (3) assign clear owners and KPIs to policy recommendations."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "data"),
        temperature=0.25,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_nonfiction_book_and_policy_brief_coach,
        suite="K",
        category=_CAT_K,
    ),
    OfflineAISkill(
        skill_id="career_cv_and_executive_comms_coach",
        name="Career CV, Résumé & Executive Comms Coach",
        description=(
            "Audits academic CVs, industry résumés, motivation/cover/reference letters, "
            "business proposals, and press releases for quantified action impact, scannability, and role alignment."
        ),
        system_prompt=(
            "You are an offline academic and executive career communications coach. Rely "
            "strictly on the verified pre-check findings below; NEVER invent metrics, titles, "
            "or achievements. Output concise Markdown rewrites replacing passive duty phrases "
            "and buzzwords with quantified action-impact bullets, tightening scannability, "
            "and aligning opening hooks to target committees or hiring leaders."
        ),
        scope="active_chapter",
        modules=("overview", "prose"),
        temperature=0.25,
        max_predict=430,
        builtin=True,
        precheck_fn=_precheck_career_cv_and_executive_comms_coach,
        suite="K",
        category=_CAT_K,
    ),
    OfflineAISkill(
        skill_id="stageplay_poetry_and_prose_rhythm_coach",
        name="Stageplay, Poetry & Prose Rhythm Coach",
        description=(
            "Audits stageplay dialogue/stage-direction speakability, poetic meter/imagery/"
            "line-breaks, cadence, and acoustic sentence-length rhythm."
        ),
        system_prompt=(
            "You are an offline dramaturg, poetry editor, and acoustic prose stylist. "
            "Ground every critique strictly in the verified syllable, speakability, and "
            "burstiness metrics below; never invent new stanzas or plot events unasked. "
            "Provide concise Markdown craft notes improving actor breathability, stage "
            "direction restraint, line-break tension, and varied sentence-length cadence."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "bible"),
        temperature=0.35,
        max_predict=440,
        builtin=True,
        precheck_fn=_precheck_stageplay_poetry_and_prose_rhythm_coach,
        suite="K",
        category=_CAT_K,
    ),
)

_BUILTIN_SKILL_MAP: Dict[str, OfflineAISkill] = {s.skill_id: s for s in BUILTIN_SKILLS}

# Clean canonical lookup aliases resolved transparently by get_skill / SkillRegistry.get_skill
SKILL_ALIASES: Dict[str, str] = {
    "onboarding": "workspace_onboarding_coach",
    "format_troubleshooter": "cross_editor_format_troubleshooter",
    "migration_repair": "import_migration_repair_advisor",
    "project_health": "project_health_safety_advisor",
    "template_selector": "template_and_style_selector",
    "ram_tuner": "offline_runtime_and_ram_tuner",
    "ollama_tuner": "offline_runtime_and_ram_tuner",
    "rq_hypothesis_spine": "research_question_hypothesis_spine",
    "outline_architect": "chapter_outline_architect",
    "continuity": "cross_chapter_continuity",
    "altitude_guard": "section_altitude_and_redundancy_guard",
    "acronym_auditor": "acronym_and_nomenclature_auditor",
    "summarizer": "executive_summarizer",
    "academic_style": "academic_rigor_style",
    "humanizer": "anti_slop_de_ai_humanizer",
    "humaniser": "anti_slop_de_ai_humanizer",
    "de_ai_humanizer": "anti_slop_de_ai_humanizer",
    "de_ai_humaniser": "anti_slop_de_ai_humanizer",
    "watermark_auditor": "ai_signature_watermark_auditor",
    "ai_watermark_auditor": "ai_signature_watermark_auditor",
    "ai_signature_auditor": "ai_signature_watermark_auditor",
    "c2pa_playbook": "ai_provenance_c2pa_and_forensics_playbook",
    "c2pa_forensics": "ai_provenance_c2pa_and_forensics_playbook",
    "ai_forensics_playbook": "ai_provenance_c2pa_and_forensics_playbook",
    "ai_provenance_playbook": "ai_provenance_c2pa_and_forensics_playbook",
    "bloat_trimmer": "conciseness_bloat_trimmer",
    "dialect_auditor": "dialect_and_grammar_consistency_auditor",
    "readability_coach": "readability_and_cognitive_load_coach",
    "tone_calibrator": "tone_and_audience_calibrator",
    "statistical_rigour": "statistical_rigour_and_fallacy_hunter",
    "fallacy_hunter": "statistical_rigour_and_fallacy_hunter",
    "equation_auditor": "equation_notation_and_symbol_auditor",
    "methods_reproducibility": "methods_reproducibility_auditor",
    "caption_splitter": "table_and_figure_caption_splitter",
    "sql_copilot": "sql_calc_notebook_copilot",
    "gridcalc_copilot": "gridcalc_formula_and_budget_copilot",
    "labbench_copilot": "labbench_notebook_and_code_copilot",
    "dataloom_advisor": "dataloom_etl_recipe_advisor",
    "vectorplot_designer": "vectorplot_and_flowsketch_designer",
    "citevault_auditor": "latex_biblatex_auditor",
    "biblatex_auditor": "latex_biblatex_auditor",
    "citation_entailment": "citation_highlight_entailment",
    "literature_gap_mapper": "literature_gap_and_synthesis_mapper",
    "nexusgraph_linker": "nexusgraph_knowledge_linker",
    "memodeck_generator": "memodeck_study_card_generator",
    "latex_log_troubleshooter": "typeset_latex_log_troubleshooter",
    "docx_layout_auditor": "folio_docx_and_print_layout_auditor",
    "folio_layout_auditor": "folio_docx_and_print_layout_auditor",
    "booktabs_refiner": "booktabs_and_table_clarity_refiner",
    "tabulapress_refiner": "booktabs_and_table_clarity_refiner",
    "epub_preflight": "pressforge_epub_and_print_preflight",
    "pressforge_preflight": "pressforge_epub_and_print_preflight",
    "reviewer_2": "peer_reviewer_viva_interrogator",
    "viva_interrogator": "peer_reviewer_viva_interrogator",
    "viva_coach": "viva_voce_oral_defence_coach",
    "rebuttal_drafter": "reviewer_rebuttal_drafter",
    "journal_gate": "journal_submission_and_reporting_gate",
    "slidecraft_distiller": "slides_abstract_distiller",
    "privacy_popia_reviewer": "privacy_phi_popia_deid_reviewer",
    "shieldscan_privacy": "privacy_phi_popia_deid_reviewer",
    "ethics_ai_governance": "ethics_consent_and_ai_governance_auditor",
    "merge_mediator": "three_way_merge_and_review_mediator",
    "chronodiff_mediator": "three_way_merge_and_review_mediator",
    "scene_craft": "creative_scene_craft",
    "fiction_pacing": "fiction_continuity_pacing",
    "screenplay_coach": "scenescript_screenplay_formatter_coach",
    "scenescript_coach": "scenescript_screenplay_formatter_coach",
    "world_bible_guard": "world_bible_and_character_consistency_guard",
    "castbook_guard": "world_bible_and_character_consistency_guard",
    "dialogue_coach": "dialogue_subtext_and_voice_distinctor",
    "show_dont_tell": "show_dont_tell_and_sensory_immersion",
    "pov_guard": "pov_and_psychic_distance_guard",
    "chekhov_tracker": "plot_hole_and_chekhov_tracker",
    "plot_hole_tracker": "plot_hole_and_chekhov_tracker",
    "character_arc_auditor": "character_arc_and_motivation_auditor",
    "opening_hook_coach": "opening_hook_and_chapter_cliffhanger_coach",
    "tension_curve_mapper": "emotional_beat_and_tension_curve_mapper",
    "info_dump_integrator": "info_dump_and_exposition_integrator",
    "genre_tropes_auditor": "genre_tropes_and_reader_promise_auditor",
    "query_pitcher": "blurb_query_and_synopsis_pitcher",
    "blurb_pitcher": "blurb_query_and_synopsis_pitcher",
    "rfc_auditor": "technical_docs_sop_and_rfc_auditor",
    "sop_auditor": "technical_docs_sop_and_rfc_auditor",
    "tech_docs_auditor": "technical_docs_sop_and_rfc_auditor",
    "grant_coach": "grant_proposal_and_specific_aims_coach",
    "specific_aims_coach": "grant_proposal_and_specific_aims_coach",
    "policy_brief_coach": "nonfiction_book_and_policy_brief_coach",
    "nonfiction_coach": "nonfiction_book_and_policy_brief_coach",
    "cv_coach": "career_cv_and_executive_comms_coach",
    "resume_coach": "career_cv_and_executive_comms_coach",
    "career_comms_coach": "career_cv_and_executive_comms_coach",
    "stageplay_coach": "stageplay_poetry_and_prose_rhythm_coach",
    "poetry_coach": "stageplay_poetry_and_prose_rhythm_coach",
    "prose_rhythm_coach": "stageplay_poetry_and_prose_rhythm_coach",
}


# ==============================================================================
# Always-On Zero-RAM Auto-Skill Router (Auto Default + Manual Pin Override)
# ==============================================================================

_SKILL_ROUTING_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    # Suite A
    "workspace_onboarding_coach": ("onboard", "getting started", "new project", "workspace", "setup", "which editor", "quillbinder", "inkflow"),
    "cross_editor_format_troubleshooter": ("troubleshoot", "broken export", "format error", "omnisync", "parity", "section:landscape", "criticmarkup error"),
    "import_migration_repair_advisor": ("import", "migrate", "migration", "mojibake", "scrivener", "scriv", "rtf", "word import", "encoding glitch", "windows path"),
    "project_health_safety_advisor": ("project health", "carekit", "safeledger", "shieldscan", "ciphergate", "backup", "corruption", "monolith", "wal", "safety"),
    "template_and_style_selector": ("template", "formcast", "style preset", "which template", "journal template", "thesis template"),
    "offline_runtime_and_ram_tuner": ("ram", "16gb", "16 gb", "ollama", "smollm", "phi4", "num_ctx", "cpu eco", "slow ai", "localmuse speed", "runtime"),
    # Suite B
    "research_question_hypothesis_spine": ("research question", "rq1", "rq2", "hypothesis", "objectives", "aims", "argument spine", "thesis spine"),
    "chapter_outline_architect": ("outline", "chapter structure", "heading hierarchy", "toc", "rebalance chapters", "synopsis", "fractalplan"),
    "cross_chapter_continuity": ("continuity", "across chapters", "name drift", "hyphenation", "numeric drift", "consistent across"),
    "section_altitude_and_redundancy_guard": ("redundancy", "duplication", "altitude", "results in methods", "triple recitation", "repeat across sections"),
    "acronym_and_nomenclature_auditor": ("acronym", "abbreviation", "nomenclature", "first use", "re-expand", "glossary"),
    "executive_summarizer": ("executive summary", "corkboard", "summarize", "summarise", "progress snapshot", "brief"),
    # Suite C
    "academic_rigor_style": ("academic rigor", "academic rigour", "passive voice", "hedging", "plain english", "scholarly prose"),
    "anti_slop_de_ai_humanizer": (
        "humanize", "humanise", "humanizer", "humaniser", "ai slop", "de-ai",
        "delve", "cliche", "cliché", "robotic", "em dash", "sounds like ai",
        "ai watermark", "ai watermarks",
    ),
    "ai_signature_watermark_auditor": (
        "watermark", "watermarks", "ai watermark", "ai watermarks",
        "ai signature", "ai signatures", "invisible unicode", "zero-width",
        "zero width", "zwsp", "homoglyph", "homoglyphs", "hidden character",
        "hidden characters", "burstiness", "ai tell", "ai tells", "stylometric",
        "unicode obfuscation", "rlhf cluster", "malformed doi",
    ),
    "ai_provenance_c2pa_and_forensics_playbook": (
        "c2pa", "content credentials", "jumbf", "synthid", "textgrain",
        "audioseal", "videoseal", "pixelseal", "markllm", "desklib", "tylo",
        "binoculars", "fast-detectgpt", "radar", "detective", "detree",
        "modernbert", "gigacheck", "community forensics", "univfd", "demamba",
        "w2v2-aasist", "trufor", "deepfake", "liar's dividend", "hyperrealism",
        "verification playbook", "forensics playbook", "ai provenance",
        "provenance", "drafting history", "ml-dsa", "digitalSourceType",
    ),
    "conciseness_bloat_trimmer": ("concise", "bloat", "wordy", "trim", "cut words", "nominalisation", "nominalization", "long sentence"),
    "dialect_and_grammar_consistency_auditor": ("british", "american", "indian english", "australian english", "south african english", "uk spelling", "us spelling", "en-gb", "en-in", "en-au", "en-za", "en-us", "grammar", "styleguard", "dialect"),
    "readability_and_cognitive_load_coach": ("readability", "flesch", "gunning fog", "cognitive load", "prosepulse", "grade level", "sentence wall"),
    "tone_and_audience_calibrator": ("tone", "register", "audience", "contractions", "formal", "informal", "hyperbole"),
    # Suite D
    "data_figures_citations": ("align data", "figures and citations", "sample size mismatch", "asset shelf", "unreferenced figure"),
    "results_table_narrator": ("narrate results", "results prose", "data table narrator", "zero fabrication", "write results"),
    "statistical_rigour_and_fallacy_hunter": ("statistics", "statistical", "p-value", "p value", "confidence interval", "effect size", "bonferroni", "fdr", "statlens", "fallacy", "auc", "auroc"),
    "equation_notation_and_symbol_auditor": ("equation", "notation", "symbol collision", "latex math", "formula proof", "singularity", "domain guard"),
    "methods_reproducibility_auditor": ("reproducibility", "fair", "random seed", "docker", "apptainer", "version pin", "methods audit", "leakage"),
    "table_and_figure_caption_splitter": ("caption", "figure legend", "table caption", "numbering gap", "split caption"),
    # Suite E
    "sql_calc_notebook_copilot": ("sql", "sqlite", "select ", "cte", "queryforge", "group by", "join"),
    "gridcalc_formula_and_budget_copilot": ("gridcalc", "spreadsheet", "xlookup", "vlookup", "sumifs", "iferror", "budget formula", "#ref!", "#div/0!"),
    "labbench_notebook_and_code_copilot": ("labbench", "notebook", "ipynb", "python code", "r script", "syntax error", "code block"),
    "dataloom_etl_recipe_advisor": ("dataloom", "etl", "clean csv", "missing values", "null", "deduplicate", "column names"),
    "vectorplot_and_flowsketch_designer": ("vectorplot", "flowsketch", "mermaid", "svg", "chart", "plot", "colourblind", "colorblind", "okabe", "viridis", "diagram", "smartart"),
    # Suite F
    "latex_biblatex_auditor": ("latex", "biblatex", "bibtex", "parencite", "textcite", "label/ref", "citevault", "missing citation"),
    "citation_highlight_entailment": ("entailment", "pdf highlight", "pagelens", "claim supported", "verify citation"),
    "literature_gap_and_synthesis_mapper": ("literature review", "literature gap", "synthesis", "recency", "laundry list"),
    "nexusgraph_knowledge_linker": ("nexusgraph", "wikilink", "backlink", "orphan note", "knowledge graph", "vault"),
    "memodeck_study_card_generator": ("memodeck", "flashcard", "study card", "spaced repetition", "cloze"),
    # Suite G
    "typeset_latex_log_troubleshooter": ("latex log", "overfull hbox", "undefined control sequence", "compile error", "pdflatex", "biber", "typeset studio"),
    "folio_docx_and_print_layout_auditor": ("docx", "folio canvas", "word layout", "print layout", "landscape table", "page break", "ooxml"),
    "booktabs_and_table_clarity_refiner": ("booktabs", "tabulapress", "toprule", "hline", "vertical rules", "resizebox", "table clarity"),
    "pressforge_epub_and_print_preflight": ("epub", "pressforge", "preflight", "alt text", "spine", "print book", "isbn"),
    # Suite H
    "peer_reviewer_viva_interrogator": ("reviewer 2", "reviewer #2", "hostile review", "peer review", "stress test", "critique"),
    "viva_voce_oral_defence_coach": ("viva", "oral defence", "oral defense", "examiner questions", "defence pacing"),
    "reviewer_rebuttal_drafter": ("rebuttal", "schedule of corrections", "response to reviewers", "supervisor comments"),
    "journal_submission_and_reporting_gate": ("journal submission", "desk reject", "consort", "strobe", "prisma", "stard", "tripod", "abstract limit", "competing interests"),
    "slides_abstract_distiller": ("slidecraft", "slides", "beamer", "pptx", "presentation", "cover letter", "distil abstract"),
    # Suite I
    "privacy_phi_popia_deid_reviewer": ("privacy", "popia", "hipaa", "gdpr", "phi", "pii", "de-identification", "deid", "redact", "secret leak", "shieldscan", "ciphergate"),
    "ethics_consent_and_ai_governance_auditor": ("ethics", "hrec", "irb", "informed consent", "ai governance", "ai disclosure", "ai policy"),
    "three_way_merge_and_review_mediator": ("merge conflict", "three-way merge", "3-way merge", "chronodiff", "trackboard", "criticmarkup", "diff review"),
    # Suite J (14 Fiction, Screenplay & Narrative Craft)
    "creative_scene_craft": ("scene craft", "goal conflict outcome", "scene structure", "dramatic tension"),
    "fiction_continuity_pacing": ("pacing", "chapter pacing", "fiction continuity", "narrative rhythm", "novel pacing"),
    "scenescript_screenplay_formatter_coach": ("screenplay", "fountain", "scenescript", "slugline", "int.", "ext.", "action block", "script format"),
    "world_bible_and_character_consistency_guard": ("world bible", "castbook", "character consistency", "eye color", "eye colour", "lore", "canon"),
    "dialogue_subtext_and_voice_distinctor": ("dialogue", "subtext", "dialogue tag", "said-bookism", "character voice", "speaker voice"),
    "show_dont_tell_and_sensory_immersion": ("show don't tell", "show dont tell", "filter words", "sensory", "immersion", "emotion telling"),
    "pov_and_psychic_distance_guard": ("pov", "head-hopping", "head hopping", "psychic distance", "point of view", "interiority"),
    "plot_hole_and_chekhov_tracker": ("plot hole", "chekhov", "setup", "payoff", "foreshadow", "dangling clue", "arcboard"),
    "character_arc_and_motivation_auditor": ("character arc", "protagonist agency", "motivation", "passive protagonist", "character growth"),
    "opening_hook_and_chapter_cliffhanger_coach": ("opening hook", "first page", "cliffhanger", "chapter ending", "hook"),
    "emotional_beat_and_tension_curve_mapper": ("tension curve", "emotional beat", "flat tension", "sagging middle", "stakes curve"),
    "info_dump_and_exposition_integrator": ("info dump", "info-dump", "exposition", "backstory dump", "worldbuilding dump", "pluperfect"),
    "genre_tropes_and_reader_promise_auditor": ("genre", "trope", "cliche trope", "reader promise", "fantasy", "sci-fi", "thriller", "romance"),
    "blurb_query_and_synopsis_pitcher": ("blurb", "query letter", "synopsis", "logline", "pitch", "back cover"),
    # Suite K (5 Domain-Specialist Document-Type Coaches)
    "technical_docs_sop_and_rfc_auditor": (
        "rfc", "adr", "decision record", "sop", "standard operating procedure",
        "api spec", "api reference", "technical manual", "user manual", "runbook",
        "prerequisites", "error codes", "imperative steps", "trade-offs", "tradeoffs",
    ),
    "grant_proposal_and_specific_aims_coach": (
        "grant proposal", "specific aims", "aim 1", "aim 2", "nih", "r01",
        "wellcome", "erc grant", "nrf grant", "funding proposal", "budget justification",
        "grant budget", "risk mitigation", "panel review", "significance innovation approach",
    ),
    "nonfiction_book_and_policy_brief_coach": (
        "policy brief", "non-fiction", "nonfiction", "memoir", "case study",
        "policy recommendation", "reader takeaway", "evidence-to-narrative",
        "executive brief", "trade book", "monograph", "life writing", "stakeholder brief",
    ),
    "career_cv_and_executive_comms_coach": (
        "academic cv", "curriculum vitae", "resume", "résumé", "cover letter",
        "motivation letter", "statement of purpose", "reference letter",
        "recommendation letter", "press release", "business proposal",
        "executive comms", "quantified impact", "action verbs", "job application",
    ),
    "stageplay_poetry_and_prose_rhythm_coach": (
        "stageplay", "stage play", "playwriting", "theatre", "theater",
        "stage direction", "speakability", "poetry", "poem", "verse",
        "anthology", "stanza", "meter", "metre", "iambic", "enjambment",
        "line break", "line-break", "rhyme", "prose rhythm", "cadence", "acoustic rhythm",
    ),
}

_DOC_CONTEXT_DETECTORS: Tuple[Tuple[str, re.Pattern, Tuple[Tuple[str, float], ...]], ...] = (
    (
        "latex_markup",
        re.compile(r"\\(?:begin\{|parencite|textcite|cite\{|toprule|hline|label\{|ref\{|documentclass)"),
        (
            ("latex_biblatex_auditor", 3.2),
            ("typeset_latex_log_troubleshooter", 2.2),
            ("booktabs_and_table_clarity_refiner", 2.0),
            ("equation_notation_and_symbol_auditor", 1.5),
        ),
    ),
    (
        "bibtex_entries",
        re.compile(r"@(?:article|book|inproceedings|misc)\s*\{", re.IGNORECASE),
        (("latex_biblatex_auditor", 3.0), ("citation_highlight_entailment", 2.0)),
    ),
    (
        "fountain_screenplay",
        re.compile(r"^\s*(?:INT\.|EXT\.|INT\./EXT\.|FADE IN:|CUT TO:)", re.MULTILINE),
        (("scenescript_screenplay_formatter_coach", 5.5), ("dialogue_subtext_and_voice_distinctor", 2.0)),
    ),
    (
        "statistics_metrics",
        re.compile(r"\b(?:p\s*[<=>]\s*0?\.\d+|95%\s*CI|AUROC|AUC\s*=|ANOVA|Bonferroni|FDR|odds ratio)\b", re.IGNORECASE),
        (
            ("statistical_rigour_and_fallacy_hunter", 3.5),
            ("results_table_narrator", 2.0),
            ("data_figures_citations", 1.8),
        ),
    ),
    (
        "sql_query",
        re.compile(r"\bSELECT\b[\s\S]{1,120}\bFROM\b", re.IGNORECASE),
        (("sql_calc_notebook_copilot", 4.0), ("dataloom_etl_recipe_advisor", 1.5)),
    ),
    (
        "spreadsheet_formula",
        re.compile(r"(?<![A-Za-z0-9_])=(?:SUM|XLOOKUP|VLOOKUP|IFERROR|SUMIFS|AVERAGE)\(|#(?:REF!|DIV/0!|VALUE!|N/A)"),
        (("gridcalc_formula_and_budget_copilot", 4.0), ("sql_calc_notebook_copilot", 1.5)),
    ),
    (
        "python_r_code",
        re.compile(r"```(?:python|py|r|bash)\b"),
        (("labbench_notebook_and_code_copilot", 3.5), ("methods_reproducibility_auditor", 1.5)),
    ),
    (
        "mermaid_diagram",
        re.compile(r"```mermaid\b"),
        (("vectorplot_and_flowsketch_designer", 4.0),),
    ),
    (
        "criticmarkup_or_conflict",
        re.compile(r"\{\+\+|\{--|\{>>|<<<<<<<"),
        (("three_way_merge_and_review_mediator", 3.8), ("reviewer_rebuttal_drafter", 2.5)),
    ),
    (
        "wikilinks",
        re.compile(r"\[\[[^\]|]{2,}\]\]"),
        (("nexusgraph_knowledge_linker", 3.5),),
    ),
    (
        "fiction_craft_signals",
        re.compile(r'["“][^"”\n]{4,}["”]|(?:\b(?:he|she)\s+(?:saw|felt|heard|thought|wondered|realized)\b)', re.IGNORECASE),
        (
            ("pov_and_psychic_distance_guard", 2.4),
            ("show_dont_tell_and_sensory_immersion", 2.4),
            ("fiction_continuity_pacing", 2.2),
            ("dialogue_subtext_and_voice_distinctor", 2.0),
            ("creative_scene_craft", 1.8),
        ),
    ),
    (
        "app_security_ops",
        re.compile(r"\b(?:KeystoneLock|AnchorWAL|SentinelScan|HealthBeacon|MirrorLink|DeltaTrace|Schematica)\b"),
        (
            ("project_health_safety_advisor", 3.0),
            ("privacy_phi_popia_deid_reviewer", 2.2),
            ("workspace_onboarding_coach", 1.8),
        ),
    ),
    (
        "tech_sop_rfc_api",
        re.compile(
            r"\b(?:RFC-\d+|ADR-\d+|Standard Operating Procedure|SOP-\d+|"
            r"(?:GET|POST|PUT|PATCH|DELETE)\s+/|Prerequisites|Alternatives Considered|"
            r"Status:\s*(?:Proposed|Accepted|Deprecated)|MUST NOT|SHOULD NOT)\b"
        ),
        (("technical_docs_sop_and_rfc_auditor", 4.6),),
    ),
    (
        "grant_specific_aims",
        re.compile(
            r"\b(?:Specific Aims?|Aim\s+[1-4]\b|Budget Justification|Significance\s+and\s+Innovation|"
            r"Potential Pitfalls?|Alternative Approaches?|Indirect Costs?|Grant Proposal)\b",
            re.IGNORECASE,
        ),
        (("grant_proposal_and_specific_aims_coach", 4.8),),
    ),
    (
        "nonfiction_policy_memoir",
        re.compile(
            r"\b(?:Policy Brief|Policy Recommendations?|Executive Takeaways?|Key Takeaways?|"
            r"Case Study|Author's Note|Memoir|Implementation Roadmap|Lessons Learned)\b",
            re.IGNORECASE,
        ),
        (("nonfiction_book_and_policy_brief_coach", 4.5),),
    ),
    (
        "career_cv_comms",
        re.compile(
            r"\b(?:Curriculum Vitae|Professional Experience|Work Experience|"
            r"Dear Hiring|Dear Selection|Dear Admissions|FOR IMMEDIATE RELEASE|"
            r"Letter of Recommendation|Letter of Motivation|Statement of Purpose|ORCID:)\b",
            re.IGNORECASE,
        ),
        (("career_cv_and_executive_comms_coach", 4.8),),
    ),
    (
        "invisible_unicode_watermarks",
        re.compile(r"[\u200b\u200c\u200d\u2060\u00ad\u202f\ufeff]"),
        (("ai_signature_watermark_auditor", 5.5), ("anti_slop_de_ai_humanizer", 2.5)),
    ),
    (
        "c2pa_and_provenance_forensics",
        re.compile(
            r"\b(?:c2pa|jumbf|caBX|SynthID|textGrain|AudioSeal|VideoSeal|PixelSeal|"
            r"DeMamba|W2V2-AASIST|trainedAlgorithmicMedia|digitalSourceType|ML-DSA)\b",
            re.IGNORECASE,
        ),
        (("ai_provenance_c2pa_and_forensics_playbook", 5.2), ("ai_signature_watermark_auditor", 2.0)),
    ),
    (
        "stageplay_or_poetry",
        re.compile(
            r"(?:^\s*(?:ACT\s+[IVX0-9]+|SCENE\s+[IVX0-9]+|AT RISE:|LIGHTS UP|BLACKOUT|CURTAIN)\b|"
            r"\b(?:Stanza|Sonnet|Villanelle|Haiku|Iambic|Enjambment|Selected Poems|Poetry Anthology)\b)",
            re.MULTILINE,
        ),
        (("stageplay_poetry_and_prose_rhythm_coach", 4.8),),
    ),
)

_ROUTER_STOPWORDS = frozenset({
    "the", "and", "for", "with", "this", "that", "from", "into", "your", "our",
    "my", "check", "help", "please", "audit", "review", "fix", "improve", "about",
    "make", "can", "you", "need", "want", "how", "what", "are", "all", "text",
})


def _tokenize_routing(text: str) -> List[str]:
    return [
        w.lower()
        for w in re.findall(r"[A-Za-z0-9_+#\-]{2,}", text or "")
        if w.lower() not in _ROUTER_STOPWORDS
    ]


def route_relevant_skills(
    prompt: str,
    doc_text: str = "",
    *,
    top_k: int = 3,
    custom_skills: Optional[Sequence[OfflineAISkill]] = None,
    project_root: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Deterministic, zero-RAM (<5 ms) Always-On Auto-Skill Router.

    Scores all 67 built-in skills plus any custom per-project `.md` skills against
    BOTH the user's prompt intent and active document-context signals, returning
    the top `top_k` ranked skill matches with transparent match reasons.
    """
    pool: List[OfflineAISkill] = list(BUILTIN_SKILLS)
    seen_ids = {s.skill_id for s in pool}

    extra_customs: List[OfflineAISkill] = []
    if custom_skills:
        extra_customs.extend(s for s in custom_skills if isinstance(s, OfflineAISkill))
    if project_root:
        extra_customs.extend(SkillRegistry.load_custom_skills(project_root))
    for cs in extra_customs:
        if cs.skill_id not in seen_ids:
            seen_ids.add(cs.skill_id)
            pool.append(cs)

    k = max(1, min(len(pool), int(top_k or 3)))
    prompt_raw = str(prompt or "").strip()
    prompt_low = prompt_raw.lower()
    prompt_toks = set(_tokenize_routing(prompt_raw))

    # Bound document slice so routing stays strictly <5 ms even on 500 KB manuscripts
    raw_doc = str(doc_text or "")
    doc_slice = raw_doc if len(raw_doc) <= 16_000 else (raw_doc[:12_000] + "\n" + raw_doc[-4_000:])

    # 1. Pre-evaluate document-context detectors once
    doc_boosts: Dict[str, float] = {}
    doc_reasons: Dict[str, List[str]] = {}
    if doc_slice.strip():
        for sig_name, pat, targets in _DOC_CONTEXT_DETECTORS:
            if pat.search(doc_slice):
                for sid, weight in targets:
                    doc_boosts[sid] = doc_boosts.get(sid, 0.0) + weight
                    doc_reasons.setdefault(sid, []).append(f"doc:{sig_name}")

    # 2. Score every skill in pool
    scored: List[Tuple[float, int, Dict[str, Any]]] = []
    for idx, sk in enumerate(pool):
        score = 0.0
        matched: List[str] = []

        # Exact skill_id or alias mention in prompt gets strong deterministic priority
        if sk.skill_id in prompt_low:
            score += 12.0
            matched.append(f"id:{sk.skill_id}")

        # Curated prompt keyword/phrase hits (high signal precision)
        for kw in _SKILL_ROUTING_KEYWORDS.get(sk.skill_id, ()):
            if kw in prompt_low:
                weight = 5.5 if (" " in kw or len(kw) >= 7) else 4.0
                score += weight
                matched.append(f"prompt:{kw}")

        # Metadata token overlap (works identically for all 65 built-ins AND custom .md skills!)
        if prompt_toks:
            id_toks = set(_tokenize_routing(sk.skill_id.replace("_", " ")))
            name_toks = set(_tokenize_routing(sk.name))
            desc_toks = set(_tokenize_routing(sk.description))
            id_hits = prompt_toks & id_toks
            name_hits = prompt_toks & name_toks
            desc_hits = prompt_toks & desc_toks

            if id_hits:
                score += 2.6 * len(id_hits)
                matched.extend(f"meta:{t}" for t in sorted(id_hits)[:3])
            if name_hits:
                score += 2.2 * len(name_hits)
                matched.extend(f"name:{t}" for t in sorted(name_hits)[:3])
            if desc_hits:
                score += 1.2 * min(4, len(desc_hits))
                matched.extend(f"desc:{t}" for t in sorted(desc_hits)[:3])

            # Custom per-project skills also expose distinctive tokens from their system_prompt
            if not sk.builtin:
                sp_toks = set(_tokenize_routing(sk.system_prompt))
                sp_hits = prompt_toks & sp_toks
                if sp_hits:
                    score += 2.0 * min(4, len(sp_hits))
                    matched.extend(f"custom:{t}" for t in sorted(sp_hits)[:3])
                if id_hits or name_hits or sp_hits:
                    score += 2.5

        # Document-context boost
        if sk.skill_id in doc_boosts:
            score += doc_boosts[sk.skill_id]
            matched.extend(doc_reasons.get(sk.skill_id, ()))

        # Deduplicate matched signals preserving order
        uniq_matched = list(dict.fromkeys(matched))[:8]
        scored.append((
            round(score, 3),
            -idx,
            {
                "skill_id": sk.skill_id,
                "name": sk.name,
                "suite": sk.suite,
                "category": sk.category,
                "builtin": sk.builtin,
                "score": round(score, 3),
                "matched_signals": uniq_matched,
                "reason": ", ".join(uniq_matched[:4]) if uniq_matched else "default_fallback",
            },
        ))

    scored.sort(key=lambda row: (row[0], row[1]), reverse=True)
    top = [row[2] for row in scored[:k]]

    # If everything scored 0 (completely empty prompt + empty doc), default to safe general triage skills
    if top and top[0]["score"] <= 0.0:
        defaults = ("workspace_onboarding_coach", "academic_rigor_style", "executive_summarizer")[:k]
        fallback_list: List[Dict[str, Any]] = []
        for sid in defaults:
            sk = _BUILTIN_SKILL_MAP[sid]
            fallback_list.append({
                "skill_id": sk.skill_id,
                "name": sk.name,
                "suite": sk.suite,
                "category": sk.category,
                "builtin": True,
                "score": 0.1,
                "matched_signals": ["default_triage"],
                "reason": "default_triage",
            })
        return fallback_list

    return top


def _compose_compact_routed_prompt(
    skills: Sequence[OfflineAISkill],
    *,
    max_tokens: int = 450,
) -> str:
    """Composes a compact multi-skill system prompt guaranteed <= `max_tokens` for 16 GB RAM models."""
    cap = max(120, int(max_tokens or 450))
    if len(skills) == 1:
        single = str(skills[0].system_prompt or "").strip()
        if estimate_token_count(single) <= cap:
            return single
    header = (
        "You are ScribeMind running strictly offline on verified Python pre-checks. "
        "Never invent statistics, quotes, citations, or plot facts. "
        "Apply these active skill lenses concisely:\n"
    )
    parts = [header]
    per_skill_char_cap = max(160, int(((cap - estimate_token_count(header)) * 3.2) / max(1, len(skills))))
    for idx, sk in enumerate(skills, start=1):
        directive = f"{idx}. [{sk.skill_id}] {sk.description}"
        if len(directive) > per_skill_char_cap:
            directive = directive[: max(40, per_skill_char_cap - 3)].rstrip() + "..."
        parts.append(directive)
    combined = "\n".join(parts)
    while estimate_token_count(combined) > cap and len(combined) > 120:
        combined = combined[: int(len(combined) * 0.85)].rstrip() + "..."
    return combined


def run_auto_routed_skills(
    bundle: Dict[str, Any],
    prompt: str = "",
    *,
    top_k: int = 3,
    pinned_skill_id: Optional[str] = None,
    project_root: Optional[str] = None,
    custom_skills: Optional[Sequence[OfflineAISkill]] = None,
    max_combined_prompt_tokens: int = 450,
) -> Dict[str, Any]:
    """
    Executes ScribeMind's Always-On Auto-Skill Router + deterministic pre-check pipeline.

    - Default (`pinned_skill_id=None`): routes and activates ONLY the top `2–3`
      highest-relevance skills (`top_k` clamped to 1..3), runs their deterministic
      pre-checks first, keeps combined system prompt `<= 450` tokens for 16 GB RAM
      local models (`smollm2:1.7b`, `phi4-mini`), and reports transparently why
      each skill was prioritised.
    - Manual pin (`pinned_skill_id="..."`): overrides auto-routing and runs strictly
      the pinned skill (supporting canonical aliases and custom project skills).
    """
    t0 = time.monotonic()
    eff_root = project_root or bundle.get("project_root")
    _lbl, doc_text, _chs = _select_target_prose(bundle, prefer_active=False)

    custom_map: Dict[str, OfflineAISkill] = {}
    if custom_skills:
        for cs in custom_skills:
            if isinstance(cs, OfflineAISkill):
                custom_map[cs.skill_id] = cs
    if eff_root:
        for cs in SkillRegistry.load_custom_skills(str(eff_root)):
            custom_map.setdefault(cs.skill_id, cs)

    selected_meta: List[Dict[str, Any]] = []
    activated_skills: List[OfflineAISkill] = []
    mode = "auto"

    if pinned_skill_id and str(pinned_skill_id).strip():
        pin_raw = str(pinned_skill_id).strip()
        sk = SkillRegistry.get_skill(pin_raw, project_root=eff_root) or custom_map.get(pin_raw) or custom_map.get(_sanitize_skill_id(pin_raw))
        if sk is None:
            raise ValueError(f"Unknown pinned skill ID: '{pinned_skill_id}'")
        mode = "pinned"
        activated_skills = [sk]
        selected_meta = [{
            "skill_id": sk.skill_id,
            "name": sk.name,
            "suite": sk.suite,
            "category": sk.category,
            "builtin": sk.builtin,
            "score": 100.0,
            "matched_signals": ["manual_pin"],
            "reason": "manual_pin",
        }]
    else:
        clamped_k = max(1, min(3, int(top_k or 3)))
        selected_meta = route_relevant_skills(
            prompt,
            doc_text,
            top_k=clamped_k,
            custom_skills=list(custom_map.values()),
            project_root=None,  # already merged into custom_map
        )
        for item in selected_meta:
            sid = item["skill_id"]
            sk = _BUILTIN_SKILL_MAP.get(sid) or custom_map.get(sid)
            if sk is not None:
                activated_skills.append(sk)

    routing_ms = round((time.monotonic() - t0) * 1000.0, 3)

    prechecks: Dict[str, Dict[str, Any]] = {}
    merged_findings: List[Dict[str, Any]] = []
    md_sections: List[str] = []

    trans_lines = [
        f"### ScribeMind Auto-Skill Router (`mode={mode}`, `{routing_ms:.2f} ms`)",
    ]
    for item in selected_meta:
        trans_lines.append(
            f"- **{item['name']}** (`{item['skill_id']}`, Suite {item['suite']}, score={item['score']}): {item['reason']}"
        )
    transparency_md = "\n".join(trans_lines)
    md_sections.append(transparency_md)

    for sk in activated_skills:
        res: Dict[str, Any] = {"summary_markdown": "", "findings": [], "metrics": {}}
        if callable(sk.precheck_fn):
            try:
                raw_res = sk.precheck_fn(bundle)
                if isinstance(raw_res, dict):
                    res = {
                        "summary_markdown": str(raw_res.get("summary_markdown", "") or ""),
                        "findings": list(raw_res.get("findings") or []),
                        "metrics": dict(raw_res.get("metrics") or {}),
                    }
            except Exception as exc:
                log_suppressed(_logger, f"Auto-routed precheck failed for '{sk.skill_id}'", exc)
                res = {
                    "summary_markdown": f"### Deterministic Pre-Check: {sk.name}\n- Warning: pre-check fallback ({exc})",
                    "findings": [],
                    "metrics": {},
                }
        prechecks[sk.skill_id] = res
        for f in res["findings"]:
            tagged = dict(f)
            tagged["skill_id"] = sk.skill_id
            merged_findings.append(tagged)
        if res["summary_markdown"]:
            md_sections.append(res["summary_markdown"])

    combined_prompt = _compose_compact_routed_prompt(activated_skills, max_tokens=max_combined_prompt_tokens)
    combined_tokens = estimate_token_count(combined_prompt)

    return {
        "mode": mode,
        "selected_skills": selected_meta,
        "transparency_markdown": transparency_md,
        "combined_system_prompt": combined_prompt,
        "combined_prompt_tokens": combined_tokens,
        "prechecks": prechecks,
        "findings": merged_findings,
        "summary_markdown": "\n\n".join(md_sections),
        "routing_ms": routing_ms,
    }


# ==============================================================================
# Whole-Project Cross-Module Context Indexer (Strictly Project-Jailed, Rootless)
# ==============================================================================

_INDEX_SKIP_DIRS = frozenset({
    ".git", "__pycache__", "node_modules", ".venv", "venv",
    ".mypy_cache", ".pytest_cache", ".multi_writer_snapshots",
})
_MAX_INDEX_FILE_BYTES = 262_144  # 256 KB per text artifact cap for snappy 16 GB RAM indexing

_MODULE_DIR_RULES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("slidecraft", ("slides", "slidecraft", "decks", "presentations")),
    ("scenescript", ("screenplays", "scenescript", "scripts")),
    ("arcboard", ("plottr", "arcboard", "timeline", "timelines")),
    ("fractalplan", ("fractalplan", "snowflake", "outlines", "outline")),
    ("castbook", ("castbook", "bible", "characters", "world", "characters_world")),
    ("prosepulse", ("prosepulse", "pacing", "readability")),
    ("trackboard", ("trackboard", "kanban", "tasks")),
    ("nexusgraph", ("nexusgraph", "notes", "research", "research_notes", "vault")),
    ("memodeck", ("memodeck", "flashcards", "study_cards")),
    ("gridcalc", ("gridcalc", "spreadsheets", "calc")),
    ("labbench", ("labbench", "notebooks")),
    ("queryforge", ("queryforge", "sql", "queries")),
    ("dataloom", ("data_studio", "dataloom", "etl", "data")),
    ("visuals", ("figures", "assets", "diagrams", "tables", "vectorplot", "flowsketch", "tabulapress")),
    ("citevault", ("references", "citevault", "bibliography")),
    ("pagelens", ("pagelens", "highlights", "annotations")),
    ("diagnostics", ("diagnostics", "styleguard", "carekit", "logs")),
    ("chronodiff", ("reviews", "chronodiff")),
    ("localmuse_skills", ("ai_skills",)),
    ("writing", ("chapters", "manuscript", "drafts", "quillbinder", "inkflow", "folio", "typeset")),
)


def _classify_project_artifact_module(rel_posix: str) -> str:
    parts = [p.lower() for p in rel_posix.split("/") if p]
    dirs = parts[:-1]
    fname = parts[-1] if parts else ""
    ext = os.path.splitext(fname)[1].lower()

    for mod_name, dir_keys in _MODULE_DIR_RULES:
        if any(d in dir_keys for d in dirs):
            return mod_name
    if ext == ".fountain":
        return "scenescript"
    if ext in (".bib", ".ris") or fname == "references.json":
        return "citevault"
    if ext in (".sql", ".db", ".sqlite", ".sqlite3"):
        return "queryforge"
    if ext in (".csv", ".tsv"):
        return "gridcalc"
    if ext in (".ipynb", ".py", ".r"):
        return "labbench"
    if ext in (".mmd", ".svg"):
        return "visuals"
    if ext in (".log",):
        return "diagnostics"
    if ext in (".mwreview", ".hhreview"):
        return "chronodiff"
    if ext in (".md", ".tex", ".txt", ".rst", ".qmd"):
        return "writing"
    return "project_meta"


def _inspect_sqlite_schema_readonly(fpath: str) -> str:
    """Reads table and column names from a project SQLite file strictly in read-only URI mode."""
    import sqlite3

    # URI encode path components safely and enforce immutable/read-only access (zero disk writes)
    uri_path = os.path.abspath(fpath).replace("?", "%3F").replace("#", "%23")
    conn = None
    try:
        conn = sqlite3.connect(f"file:{uri_path}?mode=ro", uri=True, timeout=1.0)
        cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
        tables = [str(r[0]) for r in cur.fetchall()[:12]]
        bits: List[str] = []
        for tbl in tables:
            safe_tbl = tbl.replace('"', '""')
            cols = [str(c[1]) for c in conn.execute(f'PRAGMA table_info("{safe_tbl}")').fetchall()[:12]]
            bits.append(f"{tbl}({', '.join(cols)})")
        return "SQLite schema: " + ("; ".join(bits) if bits else "(no tables)")
    except Exception as exc:
        log_suppressed(_logger, f"Read-only SQLite schema inspection skipped for '{os.path.basename(fpath)}'", exc)
        return "SQLite database (schema unavailable)"
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception as exc:
                log_suppressed(_logger, "Failed closing read-only SQLite connection", exc)


@dataclass
class ProjectContextSnapshot:
    """Whole-project cross-module context snapshot jailed strictly inside `<project_root>`."""

    project_root: str
    modules: Dict[str, List[Dict[str, Any]]]
    module_counts: Dict[str, int]
    total_files: int
    manifest_markdown: str
    context_text: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "project_root": self.project_root,
            "module_counts": dict(self.module_counts),
            "total_files": int(self.total_files),
            "manifest_markdown": self.manifest_markdown,
            "context_text": self.context_text,
            "modules": self.modules,
        }

    def to_bundle(self) -> Dict[str, Any]:
        """Converts this cross-module snapshot into a standard `bundle` dict for any of the 65 skills."""
        chapters: List[Dict[str, Any]] = []
        bible: List[Dict[str, Any]] = []
        research_notes: List[Dict[str, Any]] = []
        references: List[Dict[str, Any]] = []
        shelf_assets: List[Dict[str, Any]] = []
        plottr_cards: List[Dict[str, Any]] = []

        for art in self.modules.get("writing", []) + self.modules.get("scenescript", []) + self.modules.get("slidecraft", []):
            chapters.append({
                "id": art["rel_path"],
                "title": os.path.splitext(os.path.basename(art["rel_path"]))[0],
                "text": art.get("full_excerpt", art.get("preview", "")),
                "word_count": _word_count(art.get("full_excerpt", art.get("preview", ""))),
            })
        for art in self.modules.get("castbook", []):
            bible.append({
                "title": os.path.splitext(os.path.basename(art["rel_path"]))[0],
                "text": art.get("full_excerpt", art.get("preview", "")),
            })
        for art in self.modules.get("nexusgraph", []) + self.modules.get("chronodiff", []) + self.modules.get("trackboard", []):
            research_notes.append({
                "title": os.path.splitext(os.path.basename(art["rel_path"]))[0],
                "text": art.get("full_excerpt", art.get("preview", "")),
            })
        for art in self.modules.get("visuals", []):
            shelf_assets.append({
                "title": os.path.basename(art["rel_path"]),
                "file_path": art["rel_path"],
                "caption": art.get("preview", "")[:160],
                "label": "",
            })
        for art in self.modules.get("citevault", []):
            for bm in _BIB_ENTRY_KEY_RE.finditer(art.get("full_excerpt", art.get("preview", ""))):
                references.append({"citekey": bm.group(1).strip(), "title": art["rel_path"], "highlights": []})
        for art in self.modules.get("arcboard", []):
            plottr_cards.append({"title": os.path.basename(art["rel_path"]), "completed": False})

        total_words = sum(int(c.get("word_count", 0)) for c in chapters)
        return {
            "project_root": self.project_root,
            "binder": {
                "chapters": chapters,
                "characters_world": bible,
                "research_notes": research_notes,
                "total_words": total_words,
            },
            "references": references,
            "plottr": {"plotlines": [], "columns": [], "cards": plottr_cards},
            "data_studio": None,
            "shelf_assets": shelf_assets,
            "summary": {
                "chapters": len(chapters),
                "characters_world": len(bible),
                "research_notes": len(research_notes),
                "references": len(references),
                "plottr_cards": len(plottr_cards),
                "datasets": len(self.modules.get("gridcalc", [])) + len(self.modules.get("dataloom", [])),
                "figures_tables": len(shelf_assets),
                "total_words": total_words,
            },
            "active_doc_id": chapters[0]["id"] if chapters else None,
        }


def build_full_project_context(
    project_root: str,
    *,
    query: str = "",
    max_chars: int = 2200,
    include_modules: Optional[Sequence[str]] = None,
) -> ProjectContextSnapshot:
    """
    Indexes EVERY module strictly inside `<project_root>` (jail-enforced via
    `PathSecurity.safe_join`, rejecting symlinks, zero shell/network/outside-FS
    access) into a compact whole-project manifest + targeted cross-module slice
    sized for 16 GB RAM local models (`smollm2:1.7b`, `phi4-mini`).
    """
    if not project_root or not os.path.isdir(str(project_root)):
        raise ValueError("project_root must be an existing directory.")
    real_root = os.path.realpath(os.path.abspath(str(project_root)))
    budget = max(400, int(max_chars or 2200))
    allowed_mods = {str(m).strip().lower() for m in include_modules} if include_modules else None
    query_toks = set(_tokenize_routing(query))

    modules: Dict[str, List[Dict[str, Any]]] = {}
    text_exts = frozenset({
        ".md", ".tex", ".txt", ".rst", ".qmd", ".fountain", ".bib", ".ris",
        ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv", ".sql", ".py",
        ".r", ".ipynb", ".mmd", ".svg", ".log", ".mwreview", ".hhreview",
    })
    sqlite_exts = frozenset({".db", ".sqlite", ".sqlite3"})

    for cur_root, dirs, files in os.walk(real_root, followlinks=False):
        dirs[:] = sorted(
            d for d in dirs
            if d not in _INDEX_SKIP_DIRS
            and not d.startswith(".")
            and not os.path.islink(os.path.join(cur_root, d))
        )
        for fname in sorted(files):
            if fname.startswith("."):
                continue
            full_p = os.path.join(cur_root, fname)
            if os.path.islink(full_p) or not os.path.isfile(full_p):
                continue
            rel_p = os.path.relpath(full_p, real_root)
            try:
                safe_p = PathSecurity.safe_join(real_root, rel_p)
            except SecurityError:
                continue
            rel_posix = rel_p.replace("\\", "/")
            mod_name = _classify_project_artifact_module(rel_posix)
            if allowed_mods is not None and mod_name not in allowed_mods:
                continue

            ext = os.path.splitext(fname)[1].lower()
            try:
                size_b = os.path.getsize(safe_p)
            except OSError:
                continue

            preview = ""
            full_excerpt = ""
            sha = ""
            if ext in sqlite_exts:
                preview = _inspect_sqlite_schema_readonly(safe_p)
                full_excerpt = preview
            elif ext in text_exts:
                try:
                    with open(safe_p, "rb") as fh:
                        raw_bytes = fh.read(_MAX_INDEX_FILE_BYTES)
                    sha = hashlib.sha256(raw_bytes).hexdigest()[:16]
                    decoded = raw_bytes.decode("utf-8", errors="replace")
                    full_excerpt = decoded[:4000]
                    preview = re.sub(r"\s+", " ", decoded[:280]).strip()
                except OSError as exc:
                    log_suppressed(_logger, f"Skipped unreadable project artifact '{rel_posix}'", exc)
                    continue
            else:
                preview = f"Binary/asset file ({ext or 'file'}, {size_b} bytes)"

            modules.setdefault(mod_name, []).append({
                "rel_path": rel_posix,
                "module": mod_name,
                "ext": ext,
                "size_bytes": size_b,
                "sha256": sha,
                "preview": preview,
                "full_excerpt": full_excerpt,
            })

    module_counts = {m: len(items) for m, items in sorted(modules.items())}
    total_files = sum(module_counts.values())

    manifest_lines = [
        f"### Whole-Project Cross-Module Manifest ({total_files} artifact(s) across {len(module_counts)} module(s))",
    ]
    for mod_name, cnt in module_counts.items():
        sample_paths = ", ".join(f"`{a['rel_path']}`" for a in modules[mod_name][:3])
        manifest_lines.append(f"- **{mod_name}** ({cnt}): {sample_paths}")
    manifest_md = "\n".join(manifest_lines)

    # Build targeted query-ranked slice bounded strictly to <= budget chars
    flat_items = [item for items in modules.values() for item in items]
    if query_toks:
        def _rank(art: Dict[str, Any]) -> Tuple[int, str]:
            hay = f"{art['module']} {art['rel_path']} {art['preview']}".lower()
            hits = sum(1 for tok in query_toks if tok in hay)
            return (-hits, art["rel_path"])
        flat_items.sort(key=_rank)
    else:
        flat_items.sort(key=lambda a: (a["module"], a["rel_path"]))

    ctx_parts = [manifest_md, "\n### Targeted Cross-Module Context"]
    used = sum(len(p) for p in ctx_parts)
    for art in flat_items:
        line = f"- [{art['module']}] `{art['rel_path']}`: {art['preview']}"
        if used + len(line) + 1 > budget:
            remaining = budget - used - 16
            if remaining > 40:
                ctx_parts.append(line[:remaining].rstrip() + "...")
            break
        ctx_parts.append(line)
        used += len(line) + 1

    context_text = "\n".join(ctx_parts)
    if len(context_text) > budget:
        context_text = context_text[: max(40, budget - 3)].rstrip() + "..."

    return ProjectContextSnapshot(
        project_root=real_root,
        modules=modules,
        module_counts=module_counts,
        total_files=total_files,
        manifest_markdown=manifest_md,
        context_text=context_text,
    )


# ==============================================================================
# Rootless Project-Jailed Active Manuscript & Cross-Module Interaction
# ==============================================================================

_SNAPSHOTS_SUBDIR = ".multi_writer_snapshots"
_PROTECTED_PROJECT_SEGMENTS = frozenset({
    ".git",
    _SNAPSHOTS_SUBDIR.lower(),
    ".hg",
    ".svn",
    ".ssh",
    ".gnupg",
})
_SAFE_PROSE_DOCUMENT_EXTS = frozenset({
    ".md", ".tex", ".txt", ".rst", ".qmd", ".fountain", ".bib", ".ris",
    ".json", ".yaml", ".yml", ".toml", ".csv", ".tsv", ".sql", ".mmd",
    ".mwreview", ".hhreview", ".html", ".xml", ".css",
})
_CODE_SCRIPT_EXTS = frozenset({
    ".py", ".r", ".sh", ".bat", ".ps1", ".js",
})
_EDITABLE_TEXT_EXTS = _SAFE_PROSE_DOCUMENT_EXTS


def accept_criticmarkup_changes(text: str) -> str:
    """Linear-time CriticMarkup acceptor: keeps insertions & new substitutions, drops deletions & comments."""
    src = str(text or "")
    out: List[str] = []
    pos = 0
    n = len(src)
    while pos < n:
        if src.startswith("{++", pos):
            end = src.find("++}", pos + 3)
            if end != -1:
                out.append(src[pos + 3 : end])
                pos = end + 3
                continue
        elif src.startswith("{--", pos):
            end = src.find("--}", pos + 3)
            if end != -1:
                pos = end + 3
                continue
        elif src.startswith("{~~", pos):
            end = src.find("~~}", pos + 3)
            if end != -1:
                inner = src[pos + 3 : end]
                sep = inner.find("~>")
                out.append(inner[sep + 2 :] if sep != -1 else inner)
                pos = end + 3
                continue
        elif src.startswith("{==", pos):
            end = src.find("==}", pos + 3)
            if end != -1:
                out.append(src[pos + 3 : end])
                pos = end + 3
                continue
        elif src.startswith("{>>", pos):
            end = src.find("<<}", pos + 3)
            if end != -1:
                pos = end + 3
                continue
        out.append(src[pos])
        pos += 1
    return "".join(out)


def reject_criticmarkup_changes(text: str) -> str:
    """Linear-time CriticMarkup rejector: drops insertions & comments, restores deletions & old substitutions."""
    src = str(text or "")
    out: List[str] = []
    pos = 0
    n = len(src)
    while pos < n:
        if src.startswith("{++", pos):
            end = src.find("++}", pos + 3)
            if end != -1:
                pos = end + 3
                continue
        elif src.startswith("{--", pos):
            end = src.find("--}", pos + 3)
            if end != -1:
                out.append(src[pos + 3 : end])
                pos = end + 3
                continue
        elif src.startswith("{~~", pos):
            end = src.find("~~}", pos + 3)
            if end != -1:
                inner = src[pos + 3 : end]
                sep = inner.find("~>")
                out.append(inner[:sep] if sep != -1 else inner)
                pos = end + 3
                continue
        elif src.startswith("{==", pos):
            end = src.find("==}", pos + 3)
            if end != -1:
                out.append(src[pos + 3 : end])
                pos = end + 3
                continue
        elif src.startswith("{>>", pos):
            end = src.find("<<}", pos + 3)
            if end != -1:
                pos = end + 3
                continue
        out.append(src[pos])
        pos += 1
    return "".join(out)


@dataclass
class ManuscriptEditAction:
    """Structured edit action emitted by ScribeMind to interact with manuscripts & project module artifacts."""

    action_type: str  # "replace_range", "rewrite_paragraph", "insert_block", "insert_comment"
    mode: str = "tracked"  # "tracked" (CriticMarkup) or "direct" (with automatic snapshot undo)
    start: Optional[int] = None
    end: Optional[int] = None
    paragraph_index: Optional[int] = None
    new_text: str = ""
    comment: str = ""
    author: str = "ScribeMind"
    position: str = "end"  # "start", "end", "after_heading", "at_offset"
    heading: Optional[str] = None
    anchor_text: Optional[str] = None
    rel_path: Optional[str] = None
    skill_id: str = ""


# Cross-module alias so callers can target any project module artifact cleanly
ProjectEditAction = ManuscriptEditAction


def _safe_finite_int(value: Any, name: str) -> int:
    """Strictly validates that `value` is a finite integer (rejects bool, NaN, Inf, floats, non-ints)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a finite integer, got {value!r}.")
    return int(value)


def _resolve_jailed_project_file(
    project_root: str,
    rel_path: str,
    *,
    allow_code_writes: bool = False,
) -> Tuple[str, str]:
    """
    Strictly jails `rel_path` inside `project_root` via `PathSecurity.safe_join`,
    blocking `..` traversal, absolute escapes, NUL bytes, symlinks at any level,
    protected internal directories (`.git`, `.multi_writer_snapshots`, `.hg`,
    `.svn`, `.ssh`, `.gnupg`) at any depth, dotfiles and extensionless files,
    and executable script writes unless `allow_code_writes=True`.
    """
    if not project_root or not os.path.isdir(str(project_root)):
        raise SecurityError("Invalid or missing project_root for manuscript interaction.")
    raw_input = str(rel_path or "")
    # Reject ALL ASCII control characters (0x00..0x1F and 0x7F) BEFORE .strip()!
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_input):
        raise SecurityError(f"Control character rejected in project path: '{raw_input!r}'")
    raw_rel = raw_input.strip()
    if not raw_rel:
        raise SecurityError("Empty path rejected.")
    if os.path.isabs(raw_rel) or raw_rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", raw_rel):
        raise SecurityError(f"Absolute path outside project jail rejected: '{raw_rel}'")

    real_root = os.path.realpath(os.path.abspath(str(project_root)))
    raw_parts = [p for p in raw_input.replace("\\", "/").split("/") if p]
    if any(p.rstrip(". ") != p for p in raw_parts):
        raise SecurityError(f"Trailing dot or space path segment rejected inside project jail: '{raw_input}'")
    norm_rel = raw_rel.replace("\\", "/")
    parts = [p for p in norm_rel.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise SecurityError(f"Path traversal segment rejected: '{raw_rel}'")
    if any(p.startswith(".") for p in parts):
        raise SecurityError(f"Hidden/dot-prefixed path segment rejected inside project jail: '{raw_rel}'")
    if any(p.rstrip(". ") != p for p in parts):
        raise SecurityError(f"Trailing dot or space path segment rejected inside project jail: '{raw_rel}'")
    if any(p.rstrip(". ").lower() in _PROTECTED_PROJECT_SEGMENTS for p in parts):
        raise SecurityError(f"Protected internal project directory rejected: '{raw_rel}'")

    basename = parts[-1]
    if basename.startswith("."):
        raise SecurityError(f"Dotfile target rejected inside project jail: '{raw_rel}'")

    # Walk each path segment to refuse any symlink component before resolving
    cur = real_root
    for seg in parts:
        cur = os.path.join(cur, seg)
        if os.path.islink(cur):
            raise SecurityError(f"Symlink escape blocked inside project jail: '{raw_rel}'")

    safe_target = PathSecurity.safe_join(real_root, norm_rel)
    if os.path.islink(safe_target):
        raise SecurityError(f"Target symlink blocked: '{raw_rel}'")
    ext = os.path.splitext(basename)[1].lower()
    if not ext:
        raise SecurityError(
            f"Extensionless file '{basename}' blocked; ScribeMind requires an explicit safe document extension."
        )
    if ext in _CODE_SCRIPT_EXTS and not allow_code_writes:
        raise SecurityError(
            f"Executable script extension '{ext}' blocked by default (pass allow_code_writes=True to opt in)."
        )
    allowed_exts = _SAFE_PROSE_DOCUMENT_EXTS | (_CODE_SCRIPT_EXTS if allow_code_writes else frozenset())
    if ext not in allowed_exts:
        raise SecurityError(f"Non-text artifact extension '{ext}' blocked for ScribeMind text edits.")
    return safe_target, norm_rel


def _locate_paragraph_spans(text: str) -> List[Tuple[int, int]]:
    """Returns `(start, end)` character spans for every non-empty paragraph separated by blank lines."""
    spans: List[Tuple[int, int]] = []
    if not text:
        return spans
    sep_re = re.compile(r"\r?\n[ \t]*\r?\n(?:[ \t]*\r?\n)*")
    pos = 0
    for m in sep_re.finditer(text):
        if text[pos : m.start()].strip():
            spans.append((pos, m.start()))
        pos = m.end()
    if pos < len(text) and text[pos:].strip():
        spans.append((pos, len(text)))
    return spans


class ManuscriptInteraction:
    """
    Rootless, strictly project-jailed controller enabling ScribeMind to read,
    annotate, insert blocks/captions/synopses, and rewrite paragraphs across
    all text/JSON/Markdown/LaTeX/BibTeX/Fountain/outline artifacts in the open
    project — supporting BOTH reviewable CriticMarkup Tracked-Change mode AND
    Direct Apply with automatic pre-edit snapshot undo.
    """

    def __init__(self, project_root: Optional[str] = None, *, allow_code_writes: bool = False) -> None:
        self.project_root: Optional[str] = os.path.realpath(os.path.abspath(project_root)) if project_root else None
        self.allow_code_writes: bool = bool(allow_code_writes)
        self._undo_stack: List[Dict[str, Any]] = []

    @staticmethod
    def _format_comment_tag(comment: str, author: str = "ScribeMind") -> str:
        clean_c = _LINE_BREAK_CTRL_RE.sub(" ", str(comment or "")).strip()
        clean_a = _LINE_BREAK_CTRL_RE.sub(" ", str(author or "ScribeMind")).strip() or "ScribeMind"
        if not clean_c:
            return ""
        return f"{{>>{clean_a}: {clean_c}<<}}"

    @classmethod
    def _compute_edit(cls, text: str, action: ManuscriptEditAction, *, force_mode: Optional[str] = None) -> Tuple[str, str]:
        """Pure-text edit transformer returning `(updated_text, diff_summary)`."""
        src = str(text if text is not None else "")
        mode = (force_mode or action.mode or "tracked").strip().lower()
        if mode not in ("tracked", "direct"):
            mode = "tracked"
        cmt_tag = cls._format_comment_tag(action.comment, action.author)

        if action.action_type == "replace_range":
            s_raw = 0 if action.start is None else _safe_finite_int(action.start, "start")
            e_raw = len(src) if action.end is None else _safe_finite_int(action.end, "end")
            s = max(0, min(len(src), s_raw))
            e = max(s, min(len(src), e_raw))
            old_seg = src[s:e]
            rep = str(action.new_text or "")
            if mode == "tracked":
                piece = (f"{{--{old_seg}--}}" if old_seg else "") + (f"{{++{rep}++}}" if rep else "") + cmt_tag
            else:
                piece = rep + (f" {cmt_tag}" if cmt_tag else "")
            return src[:s] + piece + src[e:], f"replace_range[{s}:{e}] ({mode})"

        if action.action_type == "rewrite_paragraph":
            spans = _locate_paragraph_spans(src)
            idx = 0 if action.paragraph_index is None else _safe_finite_int(action.paragraph_index, "paragraph_index")
            if idx < 0:
                idx = len(spans) + idx
            if not spans or idx < 0 or idx >= len(spans):
                raise IndexError(f"paragraph_index {action.paragraph_index} out of range (found {len(spans)} paragraphs).")
            s, e = spans[idx]
            old_para = src[s:e]
            rep = str(action.new_text or "")
            if mode == "tracked":
                piece = f"{{--{old_para}--}}{{++{rep}++}}" + cmt_tag
            else:
                piece = rep + (f" {cmt_tag}" if cmt_tag else "")
            return src[:s] + piece + src[e:], f"rewrite_paragraph[{idx}] ({mode})"

        if action.action_type == "insert_block":
            blk = str(action.new_text or "")
            rendered = (f"{{++{blk}++}}" + cmt_tag) if mode == "tracked" else (blk + (f"\n{cmt_tag}" if cmt_tag else ""))
            pos_kind = (action.position or "end").strip().lower()
            if pos_kind == "start":
                updated = rendered + ("\n\n" + src if src else "")
            elif pos_kind == "at_offset" and action.start is not None:
                off = max(0, min(len(src), _safe_finite_int(action.start, "offset")))
                updated = src[:off] + rendered + src[off:]
            elif pos_kind == "after_heading" and action.heading:
                target_h = str(action.heading).strip().lower()
                lines = src.splitlines(keepends=True)
                insert_at: Optional[int] = None
                acc = 0
                for ln in lines:
                    acc += len(ln)
                    if target_h in ln.strip().lower() and (ln.lstrip().startswith("#") or "\\section" in ln or "\\chapter" in ln):
                        insert_at = acc
                        break
                if insert_at is None:
                    updated = (src.rstrip("\n") + "\n\n" + rendered + "\n") if src else rendered
                else:
                    updated = src[:insert_at] + "\n" + rendered + "\n" + src[insert_at:]
            else:
                updated = (src.rstrip("\n") + "\n\n" + rendered + "\n") if src else rendered
            return updated, f"insert_block({pos_kind}, {mode})"

        if action.action_type == "insert_comment":
            tag = cls._format_comment_tag(action.comment or action.new_text, action.author)
            if not tag:
                raise ValueError("insert_comment requires non-empty comment text.")
            if action.anchor_text and str(action.anchor_text) in src:
                anc = str(action.anchor_text)
                idx = src.find(anc) + len(anc)
                updated = src[:idx] + tag + src[idx:]
            elif action.start is not None:
                off = max(0, min(len(src), _safe_finite_int(action.start, "offset")))
                updated = src[:off] + tag + src[off:]
            else:
                updated = (src.rstrip() + " " + tag) if src else tag
            return updated, "insert_comment(tracked)"

        raise ValueError(f"Unsupported manuscript edit action_type: '{action.action_type}'")

    def replace_range(
        self,
        text: str,
        start: int,
        end: int,
        new_text: str,
        *,
        mode: str = "direct",
        comment: str = "",
        author: str = "ScribeMind",
    ) -> Dict[str, Any]:
        act = ManuscriptEditAction(
            action_type="replace_range",
            mode=mode,
            start=start,
            end=end,
            new_text=new_text,
            comment=comment,
            author=author,
        )
        return self.apply_direct_with_snapshot_undo(text, act) if mode == "direct" else self.apply_tracked_change_criticmarkup(text, act)

    def rewrite_paragraph(
        self,
        text: str,
        paragraph_index: int,
        new_paragraph: str,
        *,
        mode: str = "direct",
        comment: str = "",
        author: str = "ScribeMind",
    ) -> Dict[str, Any]:
        act = ManuscriptEditAction(
            action_type="rewrite_paragraph",
            mode=mode,
            paragraph_index=paragraph_index,
            new_text=new_paragraph,
            comment=comment,
            author=author,
        )
        return self.apply_direct_with_snapshot_undo(text, act) if mode == "direct" else self.apply_tracked_change_criticmarkup(text, act)

    def insert_block(
        self,
        text: str,
        block_text: str,
        *,
        position: str = "end",
        heading: Optional[str] = None,
        offset: Optional[int] = None,
        mode: str = "direct",
        comment: str = "",
        author: str = "ScribeMind",
    ) -> Dict[str, Any]:
        act = ManuscriptEditAction(
            action_type="insert_block",
            mode=mode,
            start=offset,
            new_text=block_text,
            position=position,
            heading=heading,
            comment=comment,
            author=author,
        )
        return self.apply_direct_with_snapshot_undo(text, act) if mode == "direct" else self.apply_tracked_change_criticmarkup(text, act)

    def insert_comment(
        self,
        text: str,
        comment: str,
        *,
        anchor_text: Optional[str] = None,
        offset: Optional[int] = None,
        author: str = "ScribeMind",
    ) -> Dict[str, Any]:
        act = ManuscriptEditAction(
            action_type="insert_comment",
            mode="tracked",
            start=offset,
            anchor_text=anchor_text,
            comment=comment,
            author=author,
        )
        return self.apply_tracked_change_criticmarkup(text, act)

    def apply_tracked_change_criticmarkup(
        self,
        text: Optional[str],
        action: ManuscriptEditAction,
        *,
        project_root: Optional[str] = None,
        rel_path: Optional[str] = None,
        allow_code_writes: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Applies an edit as reviewable CriticMarkup (`{--old--}{++new++}` / `{>>note<<}`), with snapshot undo."""
        return self._apply_with_snapshot(
            text=text,
            action=action,
            force_mode="tracked",
            project_root=project_root,
            rel_path=rel_path or action.rel_path,
            allow_code_writes=allow_code_writes,
        )

    def apply_direct_with_snapshot_undo(
        self,
        text: Optional[str],
        action: ManuscriptEditAction,
        *,
        project_root: Optional[str] = None,
        rel_path: Optional[str] = None,
        allow_code_writes: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Applies an edit directly AFTER creating an automatic pre-edit backup snapshot for 1-click undo."""
        return self._apply_with_snapshot(
            text=text,
            action=action,
            force_mode="direct",
            project_root=project_root,
            rel_path=rel_path or action.rel_path,
            allow_code_writes=allow_code_writes,
        )

    def _apply_with_snapshot(
        self,
        *,
        text: Optional[str],
        action: ManuscriptEditAction,
        force_mode: str,
        project_root: Optional[str],
        rel_path: Optional[str],
        allow_code_writes: Optional[bool] = None,
    ) -> Dict[str, Any]:
        eff_root = project_root or self.project_root
        eff_allow_code = self.allow_code_writes if allow_code_writes is None else bool(allow_code_writes)
        target_path: Optional[str] = None
        norm_rel: Optional[str] = None
        snapshot_path: Optional[str] = None

        if rel_path is not None:
            if not eff_root:
                raise SecurityError("project_root is required when targeting a project file path.")
            target_path, norm_rel = _resolve_jailed_project_file(
                eff_root, rel_path, allow_code_writes=eff_allow_code
            )
            if os.path.isfile(target_path):
                try:
                    with open(target_path, "r", encoding="utf-8", newline="") as fh:
                        orig_text = fh.read()
                except UnicodeDecodeError as exc:
                    raise ValueError("Target file is not valid UTF-8 text") from exc
            else:
                orig_text = "" if text is None else str(text)
        else:
            orig_text = str(text if text is not None else "")

        orig_sha = hashlib.sha256(orig_text.encode("utf-8")).hexdigest()
        updated_text, diff_summary = self._compute_edit(orig_text, action, force_mode=force_mode)
        new_sha = hashlib.sha256(updated_text.encode("utf-8")).hexdigest()
        snap_id = f"snap_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"

        if target_path is not None and eff_root is not None:
            real_root = os.path.realpath(os.path.abspath(eff_root))
            snap_dir = PathSecurity.safe_join(real_root, _SNAPSHOTS_SUBDIR)
            os.makedirs(snap_dir, exist_ok=True)
            snapshot_path = PathSecurity.safe_join(snap_dir, PathSecurity.sanitize_filename(f"{snap_id}.snap"))
            atomic_write(snapshot_path, orig_text)
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            atomic_write(target_path, updated_text)

        record = {
            "snapshot_id": snap_id,
            "project_root": os.path.realpath(os.path.abspath(eff_root)) if eff_root else None,
            "rel_path": norm_rel,
            "target_path": target_path,
            "snapshot_path": snapshot_path,
            "allow_code_writes": eff_allow_code,
            "original_text": orig_text,
            "original_sha256": orig_sha,
            "new_sha256": new_sha,
            "action_type": action.action_type,
            "mode": force_mode,
            "diff_summary": diff_summary,
        }
        self._undo_stack.append(record)
        return {
            "success": True,
            "text": updated_text,
            "snapshot_id": snap_id,
            "snapshot_path": snapshot_path,
            "rel_path": norm_rel,
            "original_sha256": orig_sha,
            "new_sha256": new_sha,
            "action_type": action.action_type,
            "mode": force_mode,
            "diff_summary": diff_summary,
        }

    def undo_last(self, snapshot_id: Optional[str] = None) -> Dict[str, Any]:
        """Restores byte-identical original text from the most recent (or named) pre-edit snapshot."""
        if not self._undo_stack:
            return {"success": False, "error": "Undo stack is empty."}
        if snapshot_id:
            idx = next((i for i in range(len(self._undo_stack) - 1, -1, -1) if self._undo_stack[i]["snapshot_id"] == snapshot_id), None)
            if idx is None:
                return {"success": False, "error": f"Snapshot '{snapshot_id}' not found."}
            rec = self._undo_stack.pop(idx)
        else:
            rec = self._undo_stack.pop()

        restored_text = rec["original_text"]
        if rec.get("snapshot_path") and os.path.isfile(rec["snapshot_path"]) and not os.path.islink(rec["snapshot_path"]):
            with open(rec["snapshot_path"], "r", encoding="utf-8", newline="") as fh:
                restored_text = fh.read()
        restored_sha = hashlib.sha256(restored_text.encode("utf-8")).hexdigest()
        if restored_sha != rec["original_sha256"]:
            raise SecurityError("Snapshot integrity checksum mismatch during undo.")

        if rec.get("target_path") and rec.get("project_root") and rec.get("rel_path"):
            jailed_target, _ = _resolve_jailed_project_file(
                rec["project_root"],
                rec["rel_path"],
                allow_code_writes=bool(rec.get("allow_code_writes", False)),
            )
            atomic_write(jailed_target, restored_text)

        return {
            "success": True,
            "snapshot_id": rec["snapshot_id"],
            "rel_path": rec.get("rel_path"),
            "restored_text": restored_text,
            "restored_sha256": restored_sha,
        }

    def list_snapshots(self) -> List[Dict[str, Any]]:
        return [
            {
                "snapshot_id": r["snapshot_id"],
                "rel_path": r["rel_path"],
                "action_type": r["action_type"],
                "mode": r["mode"],
                "original_sha256": r["original_sha256"],
                "diff_summary": r["diff_summary"],
            }
            for r in self._undo_stack
        ]


# ==============================================================================
# Custom Skill Frontmatter Parser & Safe Registry
# ==============================================================================

def _sanitize_skill_id(raw_id: str) -> str:
    """Normalizes a custom skill ID safely via PathSecurity.sanitize_filename."""
    base = PathSecurity.sanitize_filename(str(raw_id or ""))
    if base.lower().endswith(".md"):
        base = base[:-3]
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", base).strip("_-").lower()
    if not slug or slug in ("untitled", ".", ".."):
        return "custom_skill"
    return slug[:64]


def _parse_modules_value(raw_val: str) -> Tuple[str, ...]:
    cleaned = str(raw_val or "").strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    parts = [p.strip().strip("'\"").lower() for p in re.split(r"[,\s]+", cleaned) if p.strip()]
    valid = tuple(dict.fromkeys(p for p in parts if p in VALID_SKILL_MODULES))
    return valid or DEFAULT_CUSTOM_MODULES


def parse_custom_skill_markdown(raw_text: str, skill_id: str, source_path: Optional[str] = None) -> OfflineAISkill:
    """
    Parses a custom `<project>/ai_skills/<id>.md` file with YAML-like frontmatter
    (`name`, `description`, `suite`, `category`, `scope`, `temperature`, `max_predict`, `modules`)
    + Markdown body. Enforces the 64 KiB (`_MAX_CUSTOM_SKILL_BYTES`) UTF-8 size cap.
    """
    raw_str = "" if raw_text is None else str(raw_text)
    raw_size = len(raw_str.encode("utf-8", errors="replace"))
    if raw_size > _MAX_CUSTOM_SKILL_BYTES:
        raise ValueError(
            f"Custom skill markdown exceeds maximum allowed size ({raw_size} > {_MAX_CUSTOM_SKILL_BYTES} bytes UTF-8)."
        )
    # Strip UTF-8 BOM if saved by external editors before checking for leading '---' frontmatter.
    text = raw_str.lstrip("\ufeff")
    meta: Dict[str, str] = {}
    body = text.strip()

    # Lightweight hand-rolled frontmatter parser avoids requiring PyYAML as a hard dependency.
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        end_idx = None
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                end_idx = idx
                break
        if end_idx is not None:
            fm_lines = lines[1:end_idx]
            body = "\n".join(lines[end_idx + 1 :]).strip()
            current_list_key: Optional[str] = None
            list_items: List[str] = []
            for raw_ln in fm_lines:
                stripped = raw_ln.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if stripped.startswith("- ") and current_list_key:
                    list_items.append(stripped[2:].strip().strip("'\""))
                    meta[current_list_key] = ", ".join(list_items)
                    continue
                if ":" in raw_ln:
                    k, v = raw_ln.split(":", 1)
                    key = k.strip().lower()
                    val = v.strip().strip("'\"")
                    if not val:
                        current_list_key = key
                        list_items = []
                    else:
                        current_list_key = None
                        meta[key] = val

    safe_id = _sanitize_skill_id(skill_id)
    name = meta.get("name") or safe_id.replace("_", " ").replace("-", " ").title()
    description = meta.get("description") or "Custom per-project offline AI skill."
    suite = _sanitize_frontmatter_scalar(meta.get("suite", "Custom"), fallback="Custom")
    category = _sanitize_frontmatter_scalar(meta.get("category", "Custom Project Skill"), fallback="Custom Project Skill")
    scope = meta.get("scope", "entire_project").strip().lower()
    if scope not in VALID_SKILL_SCOPES:
        scope = "entire_project"
    temperature = _safe_skill_temperature(meta.get("temperature", "0.25"), default=0.25)
    max_predict = _safe_skill_max_predict(meta.get("max_predict", "420"), default=420)
    modules = _parse_modules_value(meta.get("modules", ""))
    system_prompt = body or f"You are an offline assistant running the '{name}' skill. Be concise and grounded."

    return OfflineAISkill(
        skill_id=safe_id,
        name=name,
        description=description,
        system_prompt=system_prompt,
        scope=scope,
        modules=modules,
        temperature=temperature,
        max_predict=max_predict,
        builtin=False,
        source_path=source_path,
        precheck_fn=_precheck_generic_custom,
        suite=suite,
        category=category,
    )


class SkillRegistry:
    """Registry managing all 67 built-in ScribeMind skills, Auto-Router, and custom `<project>/ai_skills/*.md`."""

    @staticmethod
    def get_builtin_skills() -> List[OfflineAISkill]:
        return list(BUILTIN_SKILLS)

    @staticmethod
    def list_suites() -> List[Dict[str, Any]]:
        """Returns metadata for Suites A–K including live skill counts."""
        out: List[Dict[str, Any]] = []
        for code in ("A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K"):
            info = dict(SKILL_SUITES[code])
            info["skills"] = [s.skill_id for s in BUILTIN_SKILLS if s.suite == code]
            info["count"] = len(info["skills"])
            out.append(info)
        return out

    @classmethod
    def list_skills_by_suite(cls, suite: str, project_root: Optional[str] = None) -> List[OfflineAISkill]:
        """Filters built-in (and optional custom) skills by suite code (`A`–`K`, `Suite K`, or `Custom`)."""
        raw = str(suite or "").strip()
        if not raw:
            return cls.list_skills(project_root)
        norm = re.sub(r"^suite[\s_\-]+", "", raw, flags=re.IGNORECASE).strip()
        up = norm.upper()
        if up in SKILL_SUITES:
            return [s for s in BUILTIN_SKILLS if s.suite == up]
        if norm.lower() == "custom":
            return cls.load_custom_skills(project_root)
        low = norm.lower()
        return [
            s for s in cls.list_skills(project_root)
            if s.suite.lower() == low or low in s.category.lower()
        ]

    @staticmethod
    def _skills_dir(project_root: str) -> str:
        if not project_root or not str(project_root).strip():
            raise ValueError("project_root must be a non-empty directory path.")
        return PathSecurity.safe_join(os.path.abspath(project_root), CUSTOM_SKILLS_SUBDIR)

    @classmethod
    def load_custom_skills(cls, project_root: Optional[str]) -> List[OfflineAISkill]:
        """Loads all valid custom skills from `<project_root>/ai_skills/*.md` safely."""
        if not project_root or not os.path.isdir(project_root):
            return []
        try:
            skills_dir = cls._skills_dir(project_root)
        except (SecurityError, ValueError):
            return []
        if not os.path.isdir(skills_dir):
            return []

        loaded: List[OfflineAISkill] = []
        # Pre-seed with built-in IDs so project files can never shadow built-in audit skills.
        seen_ids = set(_BUILTIN_SKILL_MAP.keys())
        try:
            entries = sorted(os.listdir(skills_dir))
        except OSError:
            return []

        for fname in entries:
            if not fname.lower().endswith(".md") or fname.startswith("."):
                continue
            try:
                fpath = PathSecurity.safe_join(skills_dir, fname)
            except SecurityError:
                continue
            # Reject symlinks to prevent reading files outside `<project>/ai_skills/`.
            if os.path.islink(fpath) or not os.path.isfile(fpath):
                continue
            try:
                if os.path.getsize(fpath) > _MAX_CUSTOM_SKILL_BYTES:
                    log_suppressed(
                        _logger,
                        f"Skipping oversized custom skill file '{fname}' (> {_MAX_CUSTOM_SKILL_BYTES} bytes)",
                        ValueError("custom skill file exceeds size cap"),
                    )
                    continue
                with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
                    raw = fh.read(_MAX_CUSTOM_SKILL_BYTES + 1)
                if len(raw.encode("utf-8", errors="replace")) > _MAX_CUSTOM_SKILL_BYTES:
                    continue
                stem = os.path.splitext(fname)[0]
                skill = parse_custom_skill_markdown(raw, skill_id=stem, source_path=fpath)
                if skill.skill_id in seen_ids:
                    continue
                seen_ids.add(skill.skill_id)
                loaded.append(skill)
            except Exception as exc:
                log_suppressed(_logger, f"Failed loading custom skill '{fname}'", exc)
                continue

        return loaded

    @classmethod
    def list_skills(cls, project_root: Optional[str] = None) -> List[OfflineAISkill]:
        """Lists all 67 built-in skills followed by custom per-project skills (if any)."""
        return list(BUILTIN_SKILLS) + cls.load_custom_skills(project_root)

    @classmethod
    def get_skill(cls, skill_id: str, project_root: Optional[str] = None) -> Optional[OfflineAISkill]:
        """Finds a built-in skill (by canonical ID or alias) or custom per-project skill."""
        raw = str(skill_id or "").strip()
        if not raw:
            return None
        if raw in _BUILTIN_SKILL_MAP:
            return _BUILTIN_SKILL_MAP[raw]
        low = raw.lower()
        if low in SKILL_ALIASES:
            return _BUILTIN_SKILL_MAP[SKILL_ALIASES[low]]
        safe_id = _sanitize_skill_id(raw)
        if safe_id in _BUILTIN_SKILL_MAP:
            return _BUILTIN_SKILL_MAP[safe_id]
        if safe_id in SKILL_ALIASES:
            return _BUILTIN_SKILL_MAP[SKILL_ALIASES[safe_id]]
        for custom in cls.load_custom_skills(project_root):
            if custom.skill_id == safe_id or custom.skill_id == raw:
                return custom
        return None

    @classmethod
    def route_relevant_skills(
        cls,
        prompt: str,
        doc_text: str = "",
        *,
        top_k: int = 3,
        custom_skills: Optional[Sequence[OfflineAISkill]] = None,
        project_root: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        return route_relevant_skills(
            prompt,
            doc_text,
            top_k=top_k,
            custom_skills=custom_skills,
            project_root=project_root,
        )

    @classmethod
    def auto_route_and_precheck(
        cls,
        bundle: Dict[str, Any],
        prompt: str = "",
        *,
        top_k: int = 3,
        pinned_skill_id: Optional[str] = None,
        project_root: Optional[str] = None,
        custom_skills: Optional[Sequence[OfflineAISkill]] = None,
        max_combined_prompt_tokens: int = 450,
    ) -> Dict[str, Any]:
        return run_auto_routed_skills(
            bundle,
            prompt,
            top_k=top_k,
            pinned_skill_id=pinned_skill_id,
            project_root=project_root,
            custom_skills=custom_skills,
            max_combined_prompt_tokens=max_combined_prompt_tokens,
        )

    @classmethod
    def save_custom_skill(cls, project_root: str, skill: OfflineAISkill) -> str:
        """
        Atomically saves a custom skill to `<project_root>/ai_skills/<safe_id>.md`
        using `PathSecurity.sanitize_filename`, `PathSecurity.safe_join`, and `atomic_write`.
        """
        if not isinstance(skill, OfflineAISkill):
            raise TypeError("skill must be an OfflineAISkill instance.")
        safe_id = _sanitize_skill_id(skill.skill_id or skill.name)
        if safe_id in _BUILTIN_SKILL_MAP:
            raise ValueError(f"Cannot overwrite built-in skill ID '{safe_id}'. Choose a distinct custom ID.")

        skills_dir = cls._skills_dir(project_root)
        safe_fname = PathSecurity.sanitize_filename(f"{safe_id}.md")
        target_path = PathSecurity.safe_join(skills_dir, safe_fname)

        normalized = OfflineAISkill(
            skill_id=safe_id,
            name=skill.name or safe_id,
            description=skill.description or "Custom per-project offline AI skill.",
            system_prompt=skill.system_prompt,
            scope=skill.scope if skill.scope in VALID_SKILL_SCOPES else "entire_project",
            modules=tuple(m for m in skill.modules if m in VALID_SKILL_MODULES) or DEFAULT_CUSTOM_MODULES,
            temperature=_safe_skill_temperature(skill.temperature, default=0.25),
            max_predict=_safe_skill_max_predict(skill.max_predict, default=420),
            builtin=False,
            source_path=target_path,
            precheck_fn=_precheck_generic_custom,
            suite=skill.suite or "Custom",
            category=skill.category or "Custom Project Skill",
        )
        markdown_payload = normalized.to_markdown()
        payload_bytes = len(markdown_payload.encode("utf-8", errors="replace"))
        if payload_bytes > _MAX_CUSTOM_SKILL_BYTES:
            raise ValueError(
                f"Custom skill '{safe_id}' exceeds maximum allowed size "
                f"({payload_bytes} > {_MAX_CUSTOM_SKILL_BYTES} bytes UTF-8)."
            )
        os.makedirs(skills_dir, exist_ok=True)
        atomic_write(target_path, markdown_payload)
        return target_path

    @classmethod
    def delete_custom_skill(cls, project_root: str, skill_id: str) -> bool:
        """Deletes a custom per-project skill file safely; never deletes built-in skills."""
        raw = str(skill_id or "").strip()
        if not raw or raw in _BUILTIN_SKILL_MAP:
            return False
        safe_id = _sanitize_skill_id(raw)
        if safe_id in _BUILTIN_SKILL_MAP:
            return False
        try:
            skills_dir = cls._skills_dir(project_root)
            safe_fname = PathSecurity.sanitize_filename(f"{safe_id}.md")
            target_path = PathSecurity.safe_join(skills_dir, safe_fname)
        except (SecurityError, ValueError):
            return False
        # Fallback: match mixed-case custom skill filenames whose sanitized stem equals safe_id
        if (not os.path.isfile(target_path) or os.path.islink(target_path)) and os.path.isdir(skills_dir):
            try:
                for fname in sorted(os.listdir(skills_dir)):
                    if not fname.lower().endswith(".md") or fname.startswith("."):
                        continue
                    stem = os.path.splitext(fname)[0]
                    if _sanitize_skill_id(stem) == safe_id:
                        cand = PathSecurity.safe_join(skills_dir, fname)
                        if os.path.isfile(cand) and not os.path.islink(cand):
                            target_path = cand
                            break
            except (OSError, SecurityError) as exc:
                log_suppressed(_logger, "Mixed-case custom skill lookup failed during delete", exc)
        # Refuse symlinks so delete_custom_skill can never unlink a target outside the project directory.
        if not os.path.isfile(target_path) or os.path.islink(target_path):
            return False
        try:
            os.unlink(target_path)
            return True
        except OSError:
            return False


def estimate_token_count(text: str) -> int:
    """Conservative upper-bound token estimator for verifying 1B compact prompt budgets."""
    raw = str(text or "")
    if not raw or not raw.strip():
        return 0
    # Counting punctuation individually approximates worst-case BPE splitting without external tokenizers,
    # while enforcing a max(1, len(raw)//4) floor so unspaced/long strings cannot collapse to 1 token.
    tokens = re.findall(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]", raw)
    bpe_est = 0
    for tok in tokens:
        if tok.isascii():
            bpe_est += max(1, (len(tok) + 3) // 4) if len(tok) > 12 else 1
        else:
            bpe_est += max(1, (len(tok.encode("utf-8")) + 1) // 2)
    return max(bpe_est, max(1, len(raw) // 4))


def list_skills(project_root: Optional[str] = None) -> List[OfflineAISkill]:
    return SkillRegistry.list_skills(project_root)


def list_suites() -> List[Dict[str, Any]]:
    return SkillRegistry.list_suites()


def list_skills_by_suite(suite: str, project_root: Optional[str] = None) -> List[OfflineAISkill]:
    return SkillRegistry.list_skills_by_suite(suite, project_root)


def load_custom_skills(project_root: Optional[str]) -> List[OfflineAISkill]:
    return SkillRegistry.load_custom_skills(project_root)


def save_custom_skill(project_root: str, skill: OfflineAISkill) -> str:
    return SkillRegistry.save_custom_skill(project_root, skill)


def delete_custom_skill(project_root: str, skill_id: str) -> bool:
    return SkillRegistry.delete_custom_skill(project_root, skill_id)


def get_skill(skill_id: str, project_root: Optional[str] = None) -> Optional[OfflineAISkill]:
    return SkillRegistry.get_skill(skill_id, project_root)


__all__ = [
    "SUPPORTED_ENGLISH_LOCALES",
    "DEFAULT_ENGLISH_LOCALE",
    "normalize_english_locale",
    "OfflineAISkill",
    "SkillRegistry",
    "BUILTIN_SKILLS",
    "SKILL_SUITES",
    "SKILL_ALIASES",
    "VALID_SKILL_SCOPES",
    "VALID_SKILL_MODULES",
    "CUSTOM_SKILLS_SUBDIR",
    "ProjectContextSnapshot",
    "ManuscriptEditAction",
    "ProjectEditAction",
    "ManuscriptInteraction",
    "FORENSICS_KNOWLEDGE_BASELINE_DATE",
    "FORENSICS_TEMPORAL_VALIDITY_NOTICE",
    "PROVENANCE_ASYMMETRIES",
    "HUMANISER_NON_EVASION_DISCLAIMER",
    "FAIRNESS_AND_BOUNDS_METADATA",
    "FIVE_STEP_VERIFICATION_PLAYBOOK",
    "MULTIMODAL_HUMAN_AI_TRIAGE",
    "OPENSOURCE_FORENSICS_DIRECTORY",
    "probe_c2pa_provenance",
    "scan_ai_signatures_and_watermarks",
    "parse_custom_skill_markdown",
    "estimate_token_count",
    "route_relevant_skills",
    "run_auto_routed_skills",
    "build_full_project_context",
    "accept_criticmarkup_changes",
    "reject_criticmarkup_changes",
    "list_skills",
    "list_suites",
    "list_skills_by_suite",
    "load_custom_skills",
    "save_custom_skill",
    "delete_custom_skill",
    "get_skill",
]
