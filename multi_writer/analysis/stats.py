"""
Multi-Writer — CadenceMeter: Offline Text Statistics & Readability Indices
==============================================================================
Module:       multi_writer.analysis.stats
Layer:        Analysis — CadenceMeter
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (re)

Purpose:
    Computes offline volumetric metrics (words, characters, sentences,
    paragraphs), silent-reading and oral-speaking time estimates, and five
    psychometric readability indices (Flesch Reading Ease, Flesch-Kincaid
    Grade, Coleman-Liau, Gunning Fog, and Automated Readability Index) for
    VellumMark and TeXAtelier manuscripts.

Security & Rootless Invariants:
    - Pure-Python stdlib, read-only, strictly offline, and safe on empty or
      punctuation-only inputs (all denominators guarded via `max(1, ...)` and
      grade scores clamped at `>= 0.0`).
    - Unwraps prose-bearing LaTeX macros up to 3 levels while stripping code,
      comments, math, and structural commands; protects abbreviations/decimals
      during sentence segmentation.

Key Exports:
    - `strip_markup_for_readability`, `compute_text_statistics`
"""

import re
from typing import Dict, Any


_ABBREV_PATTERN = re.compile(
    r'\b(Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|vs|etc|Fig|Figs|Eq|Eqs|No|Vol|Ch|Sec|Ref|Refs|cf|al|p|pp|Inc|Ltd|Co|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.',
    re.IGNORECASE,
)


_LATEX_MATH_ENV_OPEN_RE = re.compile(
    r"\\begin\{(equation|align|gather|multline|eqnarray|math|displaymath)\*?\}"
)


def _replace_delimited_linear(text: str, open_delim: str, close_delim: str, repl: str = " ") -> str:
    """Strictly O(N) non-backtracking replacement for paired ``open_delim ... close_delim`` spans."""
    if open_delim not in text:
        return text
    out = []
    pos = 0
    n = len(text)
    olen = len(open_delim)
    clen = len(close_delim)
    while pos < n:
        start = text.find(open_delim, pos)
        if start == -1:
            out.append(text[pos:])
            break
        end = text.find(close_delim, start + olen)
        if end == -1:
            out.append(text[pos:])
            break
        out.append(text[pos:start])
        out.append(repl)
        pos = end + clen
    return "".join(out)


def _strip_html_tags_linear(text: str) -> str:
    """Strictly O(N) HTML/XML tag stripper (replaces ``<[^>]+>`` without quadratic backtracking)."""
    if "<" not in text:
        return text
    out = []
    pos = 0
    n = len(text)
    next_gt = -2
    while pos < n:
        lt = text.find("<", pos)
        if lt == -1:
            out.append(text[pos:])
            break
        if next_gt != -1 and next_gt < lt + 1:
            next_gt = text.find(">", lt + 1)
        if next_gt == -1:
            out.append(text[pos:])
            break
        if next_gt == lt + 1:
            out.append(text[pos : lt + 1])
            pos = lt + 1
            continue
        out.append(text[pos:lt])
        out.append(" ")
        pos = next_gt + 1
    return "".join(out)


def _strip_latex_math_envs_linear(text: str) -> str:
    """Strictly O(N) display math environment stripper with failed-env tracking."""
    if "\\begin{" not in text or "\\end{" not in text:
        return text
    out = []
    failed_envs = set()
    pos = 0
    n = len(text)
    while pos < n:
        m = _LATEX_MATH_ENV_OPEN_RE.search(text, pos)
        if not m:
            out.append(text[pos:])
            break
        env_full = m.group(0)[7:-1]  # strip '\begin{' and '}'
        if env_full in failed_envs:
            out.append(text[pos : m.end()])
            pos = m.end()
            continue
        end_tag = f"\\end{{{env_full}}}"
        end_idx = text.find(end_tag, m.end())
        if end_idx == -1:
            failed_envs.add(env_full)
            out.append(text[pos : m.end()])
            pos = m.end()
            continue
        out.append(text[pos : m.start()])
        out.append(" ")
        pos = end_idx + len(end_tag)
    return "".join(out)


def _strip_md_links_linear(text: str, *, images: bool) -> str:
    """Strictly O(N) monotonic close-watermark scanner replacing ``![alt](url)`` or ``[label](url)``."""
    open_tok = "![" if images else "["
    if open_tok not in text or "](" not in text:
        return text
    out = []
    pos = 0
    n = len(text)
    olen = len(open_tok)
    next_rb = -2
    next_rp = -2
    while pos < n:
        idx = text.find(open_tok, pos)
        if idx == -1:
            out.append(text[pos:])
            break
        if next_rb != -1 and next_rb < idx + olen:
            next_rb = text.find("]", idx + olen)
        if next_rb == -1:
            out.append(text[pos:])
            break
        if (not images and next_rb == idx + olen) or next_rb + 1 >= n or text[next_rb + 1] != "(":
            out.append(text[pos : idx + olen])
            pos = idx + olen
            continue
        if next_rp != -1 and next_rp < next_rb + 2:
            next_rp = text.find(")", next_rb + 2)
        if next_rp == -1:
            out.append(text[pos:])
            break
        out.append(text[pos:idx])
        out.append(" " if images else text[idx + olen : next_rb])
        pos = next_rp + 1
    return "".join(out)


_LATEX_META_CMD_LINEAR_RE = re.compile(
    r"\\(?:documentclass|usepackage|bibliography|bibliographystyle|label|ref|eqref|pageref|"
    r"cite[a-z]*|input|include|graphicspath|includegraphics|hspace|vspace|setlength|"
    r"newcommand|renewcommand|begin|end)\*?(?:\[[^\[\]]*\])?(?:\{[^{}]*\})*"
)
_LATEX_PROSE_CMD_LINEAR_RE = re.compile(r"\\[A-Za-z]+\*?(?:\[[^\[\]]*\])?\{([^{}]*)\}")


def _strip_latex_meta_cmds_linear(text: str) -> str:
    """Strictly O(N) C-speed stripper for non-prose LaTeX meta commands & args (non-nested brackets/braces)."""
    if "\\" not in text:
        return text
    return _LATEX_META_CMD_LINEAR_RE.sub(" ", text)


def _unwrap_latex_prose_cmds_linear(text: str) -> str:
    """Strictly O(N) C-speed pass unwrapping ``\\cmd*?[opt]{inner}`` without nested brackets/braces."""
    if "\\" not in text or "{" not in text or "}" not in text:
        return text
    return _LATEX_PROSE_CMD_LINEAR_RE.sub(r" \1 ", text)


def strip_markup_for_readability(text: str) -> str:
    """
    Strips Markdown and LaTeX markup (code blocks, math, commands, citations, links, headings)
    while preserving natural-language prose so readability & sentence counts stay accurate.
    """
    if not text:
        return ""

    s = text

    # 1. Remove fenced code blocks and inline code (strictly O(N))
    if "`" in s:
        s = _replace_delimited_linear(s, "```", "```", " ")
        if "`" in s:
            s = re.sub(r'`[^`\n]+`', ' ', s)

    # 2. Remove HTML comments and tags (strictly O(N))
    if "<" in s:
        s = _replace_delimited_linear(s, "<!--", "-->", " ")
        s = _strip_html_tags_linear(s)

    # 3. Remove LaTeX comments (unescaped % to end of line)
    if "%" in s:
        s = re.sub(r'(?<!\\)%[^\n]*', '', s)

    # 4. Remove LaTeX display & inline math environments (strictly O(N))
    if "\\" in s:
        s = _strip_latex_math_envs_linear(s)
        s = _replace_delimited_linear(s, "\\[", "\\]", " ")
    if "$" in s:
        s = _replace_delimited_linear(s, "$$", "$$", " ")
        if "$" in s:
            s = re.sub(r'(?<!\\)\$[^$\n]+\$', ' ', s)

    # 5. Remove non-prose LaTeX preamble/meta commands & arguments (strictly O(N))
    if "\\" in s:
        s = _strip_latex_meta_cmds_linear(s)

        # 6. Unwrap prose-bearing LaTeX commands (\textbf{word}, \emph{word}, \section{Title}, \title{...}, etc.)
        # Bounded 3-pass O(N) unwrapping handles nested formatting (e.g. \section{\emph{Title}}) without backtracking risk.
        if "\\" in s and "{" in s and "}" in s:
            for _ in range(3):
                prev = s
                s = _unwrap_latex_prose_cmds_linear(s)
                if s == prev:
                    break

        # 7. Strip remaining bare LaTeX commands and stray braces
        if "\\" in s:
            s = re.sub(r'\\[A-Za-z]+\*?', ' ', s)
            s = s.replace('\\\\', ' ')
    if "{" in s:
        s = s.replace('{', ' ')
    if "}" in s:
        s = s.replace('}', ' ')

    # 8. Strip Markdown formatting while keeping link text and prose (strictly O(N))
    if "[" in s:
        s = _strip_md_links_linear(s, images=True)
        s = _strip_md_links_linear(s, images=False)
        s = _replace_delimited_linear(s, "[@", "]", "")
    if "#" in s:
        s = re.sub(r'(?m)^\s*#{1,6}\s+', '', s)               # heading hashes
    if ">" in s:
        s = re.sub(r'(?m)^\s*>\s?', '', s)                    # blockquotes
    if "-" in s or "*" in s or "_" in s:
        s = re.sub(r'(?m)^\s*(?:[-*_]\s*){3,}$', ' ', s)      # horizontal rules
    if "*" in s:
        s = re.sub(r'\*\*([^*]+)\*\*', r'\1', s)
        s = re.sub(r'\*([^*]+)\*', r'\1', s)
    if "_" in s:
        s = re.sub(r'__([^_]+)__', r'\1', s)
    if "~" in s:
        s = re.sub(r'~~([^~]+)~~', r'\1', s)

    # Collapse excess spaces while preserving paragraph breaks
    s = re.sub(r'[ \t]+', ' ', s)
    if "\n\n\n" in s:
        s = re.sub(r'\n{3,}', '\n\n', s)
    return s.strip()


def _split_sentences(plain_text: str):
    """Splits prose into sentences without breaking on abbreviations (e.g., Dr., et al., Fig. 1) or decimals."""
    # Temporarily substitute protected periods with '<DOT>' so regex splitting ignores them.
    protected = plain_text
    # Protect e.g. and i.e.
    protected = re.sub(r'\b(e\.g|i\.e)\.', lambda m: m.group(1).replace('.', '<DOT>') + '<DOT>', protected, flags=re.IGNORECASE)
    # Protect common abbreviations
    protected = _ABBREV_PATTERN.sub(lambda m: m.group(1) + '<DOT>', protected)
    # Protect single-letter initials (e.g. "A. M. Turing")
    protected = re.sub(r'\b([A-Z])\.', r'\1<DOT>', protected)
    # Protect decimal numbers (e.g. 3.14)
    protected = re.sub(r'(\d)\.(\d)', r'\1<DOT>\2', protected)

    raw_sentences = re.split(r'[.!?]+(?:\s+|$)|\n{2,}', protected)
    return [s.replace('<DOT>', '.').strip() for s in raw_sentences if s.strip() and re.search(r'[A-Za-z0-9]', s)]


def compute_text_statistics(text: str) -> Dict[str, Any]:
    """Computes comprehensive readability and volumetric metrics on markup-stripped prose."""
    clean_text = strip_markup_for_readability(text)
    if not clean_text:
        return {
            "words": 0,
            "characters": 0,
            "characters_no_spaces": 0,
            "sentences": 0,
            "paragraphs": 0,
            "reading_time_min": 0.0,
            "speaking_time_min": 0.0,
            "flesch_reading_ease": 100.0,
            "flesch_kincaid_grade": 0.0,
            "coleman_liau_index": 0.0,
            "gunning_fog": 0.0,
            "automated_readability_index": 0.0,
            "avg_word_length": 0.0,
            "avg_sentence_length": 0.0,
        }

    # Volumetrics (keep contractions/hyphenated words intact rather than splitting "don't" into 2 words)
    words = re.findall(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*", clean_text)
    word_count = len(words)
    if word_count == 0:
        return {
            "words": 0,
            "characters": len(clean_text),
            "characters_no_spaces": len(re.sub(r'\s+', '', clean_text)),
            "sentences": 0,
            "paragraphs": 0,
            "reading_time_min": 0.0,
            "speaking_time_min": 0.0,
            "flesch_reading_ease": 100.0,
            "flesch_kincaid_grade": 0.0,
            "coleman_liau_index": 0.0,
            "gunning_fog": 0.0,
            "automated_readability_index": 0.0,
            "avg_word_length": 0.0,
            "avg_sentence_length": 0.0,
        }

    char_count = len(clean_text)
    char_no_spaces = len(re.sub(r'\s+', '', clean_text))
    # Count only alphanumeric glyphs (excluding punctuation) as required by Coleman-Liau and ARI.
    letter_chars = sum(len(re.sub(r'[^A-Za-z0-9]', '', w)) for w in words)

    paragraphs = [p for p in clean_text.split("\n\n") if p.strip()]
    paragraph_count = max(1, len(paragraphs))

    sentences = _split_sentences(clean_text)
    sentence_count = max(1, len(sentences))

    # Syllables estimation (pure-Python orthographic heuristic avoiding heavy dictionary dependencies)
    def count_syllables(word: str) -> int:
        w = re.sub(r'[^a-z]', '', word.lower())
        if not w:
            return 1
        # Short English words (<=3 letters) are almost universally monosyllabic.
        if len(w) <= 3:
            return 1
        # Strip silent trailing '-e'/'-es'/'-ed' and initial consonantal 'y' before counting vowel clusters.
        w = re.sub(r'(?:[^laeiouy]es|ed|[^laeiouy]e)$', '', w)
        w = re.sub(r'^y', '', w)
        matches = re.findall(r'[aeiouy]{1,2}', w)
        return max(1, len(matches))

    syllable_counts = [count_syllables(w) for w in words]
    syllable_count = sum(syllable_counts)
    complex_word_count = sum(1 for c in syllable_counts if c >= 3)

    # Readability Formulas
    words_per_sentence = word_count / sentence_count
    syllables_per_word = syllable_count / max(1, word_count)

    # Flesch Reading Ease: 206.835 - 1.015 * (words/sentences) - 84.6 * (syllables/words)
    flesch_reading_ease = 206.835 - (1.015 * words_per_sentence) - (84.6 * syllables_per_word)
    flesch_reading_ease = max(0.0, min(100.0, round(flesch_reading_ease, 1)))

    # Flesch-Kincaid Grade: 0.39 * (words/sentences) + 11.8 * (syllables/words) - 15.59
    flesch_kincaid_grade = (0.39 * words_per_sentence) + (11.8 * syllables_per_word) - 15.59
    flesch_kincaid_grade = max(0.0, round(flesch_kincaid_grade, 1))

    # Coleman-Liau Index: uses letter/alphanumeric characters (excluding punctuation)
    L = (letter_chars / max(1, word_count)) * 100
    S = (sentence_count / max(1, word_count)) * 100
    coleman_liau = 0.0588 * L - 0.296 * S - 15.8
    coleman_liau = max(0.0, round(coleman_liau, 1))

    # Gunning Fog Index
    pct_complex = (complex_word_count / max(1, word_count)) * 100
    gunning_fog = 0.4 * (words_per_sentence + pct_complex)
    gunning_fog = max(0.0, round(gunning_fog, 1))

    # Automated Readability Index (ARI): uses alphanumeric characters (excluding punctuation)
    ari = 4.71 * (letter_chars / max(1, word_count)) + 0.5 * words_per_sentence - 21.43
    ari = max(0.0, round(ari, 1))

    # Timing estimates: 225 wpm average adult silent reading; 135 wpm measured oral presentation pace.
    reading_time = round(word_count / 225.0, 1)
    speaking_time = round(word_count / 135.0, 1)

    avg_word_len = round(letter_chars / max(1, word_count), 1)

    return {
        "words": word_count,
        "characters": char_count,
        "characters_no_spaces": char_no_spaces,
        "sentences": sentence_count,
        "paragraphs": paragraph_count,
        "reading_time_min": reading_time,
        "speaking_time_min": speaking_time,
        "flesch_reading_ease": flesch_reading_ease,
        "flesch_kincaid_grade": flesch_kincaid_grade,
        "coleman_liau_index": coleman_liau,
        "gunning_fog": gunning_fog,
        "automated_readability_index": ari,
        "avg_word_length": avg_word_len,
        "avg_sentence_length": round(words_per_sentence, 1),
    }
