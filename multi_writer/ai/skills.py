"""
Multi-Writer — Modular Offline AI Skill Engine & Registry
======================================================================
Module:       multi_writer.ai.skills
Layer:        AI Engine
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (os, re, collections, dataclasses) + multi_writer.core.{recovery, security}

Purpose:
    Defines Multi-Writer's 15 built-in 1B-optimized hybrid editorial skills
    (`BUILTIN_SKILLS`), their deterministic pure-Python pre-check analyzers,
    the custom Markdown skill parser (`parse_custom_skill_markdown`), and the
    filesystem-backed `SkillRegistry`. Pairs exact rule-based pre-checks with
    compact prompts tailored for MIT/Apache-2.0 US/European local models
    (`smollm2:1.7b`, `smollm2:360m`, `granite3.1-dense:2b`, `phi4-mini`,
    `mistral:7b-instruct`, `mistral-nemo:12b`), and manages per-project custom
    skills under `<project>/ai_skills/*.md`.

Key Invariants & Design Notes:
    - Prompt Token Economy: Every built-in `system_prompt` stays strictly under
      220 tokens (checked via `estimate_token_count`) to reserve context budget
      for deterministic pre-check diagnostics and targeted module slices.
    - Zero-Hallucination Grounding: Each built-in skill executes a pure-Python
      pre-check before optional Ollama inference and degrades cleanly to that
      pre-check report when offline.
    - Path Containment & Atomic Persistence: Custom skill IDs are sanitized via
      `PathSecurity.sanitize_filename`, confined inside `<project>/ai_skills/`
      via `PathSecurity.safe_join`, written atomically via `atomic_write`, and
      symlinks are refused on load and deletion; built-in IDs are immutable.
    - Commercial Provenance: Targets Apache-2.0 US/European models only and
      never references untrusted third-party model families.
"""

from __future__ import annotations

import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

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
        }

    def to_markdown(self) -> str:
        """Serializes this skill to YAML-like frontmatter + Markdown instruction body."""
        clean_name = _sanitize_frontmatter_scalar(self.name or self.skill_id, fallback=str(self.skill_id))
        clean_desc = _sanitize_frontmatter_scalar(self.description or "", fallback="")
        clean_scope = self.scope if self.scope in VALID_SKILL_SCOPES else "entire_project"
        clean_mods = ", ".join(m for m in self.modules if m in VALID_SKILL_MODULES) or "overview, prose"
        temp = _safe_skill_temperature(self.temperature, default=0.25)
        max_pred = _safe_skill_max_predict(self.max_predict, default=420)
        lines = [
            "---",
            f"name: {clean_name}",
            f"description: {clean_desc}",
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
# Built-In 1B-Optimized Offline AI Skill Catalog (15 Skills, each < 220 tokens)
# ==============================================================================

BUILTIN_SKILLS: Tuple[OfflineAISkill, ...] = (
    OfflineAISkill(
        skill_id="academic_rigor_style",
        name="Academic Rigor & British/Plain-English Style",
        description=(
            "Audits passive-voice chains, dense sentences, acronym first-use definitions, "
            "hedging qualifiers, and British/Plain-English clarity."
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
    ),
    OfflineAISkill(
        skill_id="latex_biblatex_auditor",
        name="LaTeX & BibLaTeX Auditor",
        description=(
            "Checks BibLaTeX citations (\\parencite/\\parencites/\\textcites), \\label/\\ref "
            "parity, booktabs table hygiene, and equation/environment balance."
        ),
        system_prompt=(
            "You are a strict offline LaTeX and BibLaTeX technical auditor. Use only the "
            "verified Python pre-check diagnostics and project context provided; never guess "
            "missing keys or line numbers. Produce concise Markdown fix steps grouped into: "
            "(1) undefined or uncited BibLaTeX keys (\\parencite, \\parencites, \\textcites), "
            "(2) broken or duplicate \\label/\\ref targets, (3) booktabs table upgrades "
            "(\\toprule/\\midrule/\\bottomrule, removing vertical rules), and (4) equation "
            "or environment balance fixes."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "assets"),
        temperature=0.15,
        max_predict=420,
        builtin=True,
        precheck_fn=_precheck_latex_biblatex_auditor,
    ),
    OfflineAISkill(
        skill_id="cross_chapter_continuity",
        name="Cross-Chapter Continuity & Consistency",
        description=(
            "Checks character/place names, terminology, hyphenation, and recurring numbers "
            "across Binder chapters, Character & World Bible, and Plottr timeline."
        ),
        system_prompt=(
            "You are an offline continuity editor auditing an entire manuscript across "
            "chapters, Character & World Bible dossiers, and Plottr beats. Base every item "
            "strictly on the verified Python pre-check and provided excerpts; do not invent "
            "plot events. Output concise Markdown bullets highlighting: (1) character or "
            "place name spelling drift, (2) Bible or Plottr timeline mismatches, "
            "(3) terminology/hyphenation inconsistencies, and (4) conflicting numbers across "
            "chapters with concrete resolution actions."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.2,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_cross_chapter_continuity,
    ),
    OfflineAISkill(
        skill_id="data_figures_citations",
        name="Data, Figures & Citations Alignment",
        description=(
            "Cross-checks manuscript prose against Data Studio tables/stats, Asset Shelf "
            "figure/table labels, and Reference Library citations."
        ),
        system_prompt=(
            "You are an offline scientific reproducibility reviewer verifying alignment "
            "between manuscript prose, Data Studio datasets, Figures & Tables Asset Shelf "
            "labels, and Reference Library entries. Rely strictly on the verified Python "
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
    ),
    OfflineAISkill(
        skill_id="creative_scene_craft",
        name="Creative Scene Craft",
        description=(
            "Evaluates yWriter Goal-Conflict-Outcome structure, POV discipline, dialogue "
            "balance, filter words, and narrative pacing."
        ),
        system_prompt=(
            "You are a constructive offline fiction developmental editor trained in yWriter "
            "scene craft. Rely strictly on the verified Python pre-check metrics and scene "
            "excerpt below; never invent characters or backstory. Provide concise Markdown "
            "feedback covering: (1) Goal, Conflict, and Outcome clarity, (2) POV discipline "
            "and filter-word tightening, (3) dialogue-to-narrative rhythm, and (4) one "
            "concrete revision to heighten dramatic tension."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.35,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_creative_scene_craft,
    ),
    OfflineAISkill(
        skill_id="executive_summarizer",
        name="Executive & Chapter Summarizer",
        description=(
            "Generates structured executive briefs, abstracts, progress snapshots, and "
            "ready-to-paste Corkboard chapter synopses."
        ),
        system_prompt=(
            "You are an offline editorial summarizer creating clear executive briefs and "
            "Corkboard synopses. Rely strictly on the verified Python pre-check counts and "
            "project outline below; never invent findings, chapters, or word counts. Output "
            "concise Markdown containing: (1) a 3-sentence executive abstract, (2) crisp "
            "one-line Corkboard synopses for chapters missing them, and (3) top three "
            "concrete next milestones based on current draft status."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr", "refs", "data", "assets"),
        temperature=0.25,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_executive_summarizer,
    ),
    OfflineAISkill(
        skill_id="cross_editor_format_troubleshooter",
        name="Cross-Editor Format & Multi-Writer Troubleshooter",
        description=(
            "Diagnoses LaTeX logs, DOCX/PDF parity & OpenXML findings, Mermaid/SQL/Calc "
            "errors, section orientation breaks, and project health issues."
        ),
        system_prompt=(
            "You are an offline Multi-Writer cross-editor troubleshooter. Use strictly the "
            "verified Python diagnostics and log snippets provided; never guess missing line "
            "numbers or files. Output concise Markdown fixes grouped by severity covering "
            "(1) LaTeX compile/log errors, (2) DOCX OpenXML & PDF parity issues, "
            "(3) Mermaid, SQL, Calc, or Notebook errors, and (4) section/CriticMarkup fixes."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs", "data", "assets"),
        temperature=0.15,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_cross_editor_format_troubleshooter,
    ),
    OfflineAISkill(
        skill_id="results_table_narrator",
        name="Zero-Fabrication Results & Data-Table Narrator",
        description=(
            "Drafts crisp academic Results prose anchored 100% in verified Data Studio "
            "table statistics with strict zero-fabrication enforcement."
        ),
        system_prompt=(
            "You are a strict zero-fabrication scientific Results narrator. Cite ONLY exact "
            "numbers, sample sizes, and statistics present in the verified pre-check and "
            "Data Studio summary below; NEVER invent percentages, p-values, or confidence "
            "intervals. Output concise plain-English paragraphs stating exact observations, "
            "comparative magnitudes, and methodological caveats grounded in the data."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "data", "assets"),
        temperature=0.15,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_results_table_narrator,
    ),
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
    ),
    OfflineAISkill(
        skill_id="slides_abstract_distiller",
        name="Slide Deck, Abstract & Cover-Letter Distiller",
        description=(
            "Distils long manuscripts into 250-word abstracts, structured slide outlines "
            "with speaker-note cues, and concise journal cover letters."
        ),
        system_prompt=(
            "You are an offline academic communicator distilling manuscripts into abstracts, "
            "slides, and cover letters. Ground every number and finding strictly in the "
            "verified pre-check and outline below; never invent results. Output concise "
            "Markdown with: (1) a tight <=250-word structured abstract, (2) a slide-by-slide "
            "bullet outline separated by `---` with speaker-note cues, and (3) a 3-bullet "
            "editor cover-letter significance pitch."
        ),
        scope="entire_project",
        modules=("overview", "prose", "data", "assets"),
        temperature=0.25,
        max_predict=480,
        builtin=True,
        precheck_fn=_precheck_slides_abstract_distiller,
    ),
    OfflineAISkill(
        skill_id="sql_calc_notebook_copilot",
        name="SQL, Calc Formula & Notebook Copilot",
        description=(
            "Assists with read-only SQLite SELECT/CTE queries, Excel/Calc formulas "
            "(XLOOKUP/SUMIFS/FILTER), and clean offline Python notebook snippets."
        ),
        system_prompt=(
            "You are an offline scientific data copilot for SQLite SQL Studio, Calc formulas, "
            "and Python notebooks. Use ONLY exact table and column names from the verified "
            "pre-check schema below; never invent columns or write destructive SQL (DROP/DELETE). "
            "Provide concise, ready-to-run read-only SQL, Excel/Calc formulas (`XLOOKUP`, "
            "`SUMIFS`, `FILTER`, `IFERROR`), or pure-Python snippets with brief explanations."
        ),
        scope="active_chapter",
        modules=("overview", "prose", "data"),
        temperature=0.15,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_sql_calc_notebook_copilot,
    ),
    OfflineAISkill(
        skill_id="fiction_continuity_pacing",
        name="Fiction Continuity, Pacing & Voice Auditor",
        description=(
            "Audits chapter pacing swings, dialogue rhythm, POV voice consistency, "
            "and Character/World Bible continuity across fiction manuscripts."
        ),
        system_prompt=(
            "You are an offline developmental fiction editor auditing pacing, voice, and "
            "continuity across chapters, Character & World Bible, and Plottr timeline. "
            "Rely strictly on the verified pre-check metrics and excerpts below; never "
            "invent plot points. Output concise Markdown covering: (1) chapter length and "
            "pacing balance, (2) POV and narrative voice consistency, (3) dialogue cadence, "
            "and (4) character/world continuity fixes."
        ),
        scope="entire_project",
        modules=("overview", "prose", "bible", "plottr"),
        temperature=0.35,
        max_predict=460,
        builtin=True,
        precheck_fn=_precheck_fiction_continuity_pacing,
    ),
    OfflineAISkill(
        skill_id="citation_highlight_entailment",
        name="Local Citation & PDF-Highlight Entailment Check",
        description=(
            "Verifies whether in-text citations are supported by local Reference Library "
            "abstracts and saved offline PDF highlights."
        ),
        system_prompt=(
            "You are an offline citation-verification editor checking entailment between "
            "manuscript claims and saved local Reference Library metadata/PDF highlights. "
            "Use strictly the verified pre-check findings below; never invent quotes or "
            "DOIs. Output concise Markdown flagging: (1) claims with weak or missing "
            "evidence in local highlights/abstracts, (2) missing library keys, and "
            "(3) exact verification checks the author should confirm in the source PDF."
        ),
        scope="entire_project",
        modules=("overview", "prose", "refs"),
        temperature=0.15,
        max_predict=450,
        builtin=True,
        precheck_fn=_precheck_citation_highlight_entailment,
    ),
    OfflineAISkill(
        skill_id="reviewer_rebuttal_drafter",
        name="Supervisor / Reviewer Rebuttal & Schedule-of-Corrections Drafter",
        description=(
            "Organises supervisor comments, CriticMarkup notes, and review markers into "
            "a polite point-by-point rebuttal and Schedule of Corrections table."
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
    ),
)

_BUILTIN_SKILL_MAP: Dict[str, OfflineAISkill] = {s.skill_id: s for s in BUILTIN_SKILLS}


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
    (`name`, `description`, `scope`, `temperature`, `max_predict`, `modules`) + Markdown body.
    """
    # Strip UTF-8 BOM if saved by external editors before checking for leading '---' frontmatter.
    text = (raw_text or "").lstrip("\ufeff")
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
    )


class SkillRegistry:
    """Registry managing built-in 1B-optimized skills and custom per-project `<project>/ai_skills/*.md`."""

    @staticmethod
    def get_builtin_skills() -> List[OfflineAISkill]:
        return list(BUILTIN_SKILLS)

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
                if len(raw) > _MAX_CUSTOM_SKILL_BYTES:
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
        """Lists all 15 built-in skills followed by custom per-project skills (if any)."""
        return list(BUILTIN_SKILLS) + cls.load_custom_skills(project_root)

    @classmethod
    def get_skill(cls, skill_id: str, project_root: Optional[str] = None) -> Optional[OfflineAISkill]:
        """Finds a built-in or custom skill by ID."""
        raw = str(skill_id or "").strip()
        if not raw:
            return None
        if raw in _BUILTIN_SKILL_MAP:
            return _BUILTIN_SKILL_MAP[raw]
        safe_id = _sanitize_skill_id(raw)
        if safe_id in _BUILTIN_SKILL_MAP:
            return _BUILTIN_SKILL_MAP[safe_id]
        for custom in cls.load_custom_skills(project_root):
            if custom.skill_id == safe_id or custom.skill_id == raw:
                return custom
        return None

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
        os.makedirs(skills_dir, exist_ok=True)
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
        )
        atomic_write(target_path, normalized.to_markdown())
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


def load_custom_skills(project_root: Optional[str]) -> List[OfflineAISkill]:
    return SkillRegistry.load_custom_skills(project_root)


def save_custom_skill(project_root: str, skill: OfflineAISkill) -> str:
    return SkillRegistry.save_custom_skill(project_root, skill)


def delete_custom_skill(project_root: str, skill_id: str) -> bool:
    return SkillRegistry.delete_custom_skill(project_root, skill_id)


def get_skill(skill_id: str, project_root: Optional[str] = None) -> Optional[OfflineAISkill]:
    return SkillRegistry.get_skill(skill_id, project_root)


__all__ = [
    "OfflineAISkill",
    "SkillRegistry",
    "BUILTIN_SKILLS",
    "VALID_SKILL_SCOPES",
    "VALID_SKILL_MODULES",
    "CUSTOM_SKILLS_SUBDIR",
    "parse_custom_skill_markdown",
    "estimate_token_count",
    "list_skills",
    "load_custom_skills",
    "save_custom_skill",
    "delete_custom_skill",
    "get_skill",
]
