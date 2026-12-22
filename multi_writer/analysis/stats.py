"""
Multi-Writer — Offline Text Statistics & Readability Indices
======================================================================
Module:       multi_writer.analysis.stats
Layer:        Analysis
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (re)

Purpose:
    Computes offline volumetric metrics (words, characters, sentences,
    paragraphs), silent-reading and oral-speaking time estimates, and five
    standard readability indices (Flesch Reading Ease, Flesch-Kincaid Grade,
    Coleman-Liau, Gunning Fog, and Automated Readability Index) for Markdown
    and LaTeX manuscripts. Feeds both the live status bar and the readability
    linter (`readability_linter.py`).

Key Invariants & Design Notes:
    - Markup-Aware Preprocessing: Strips code, HTML/LaTeX comments, math, and
      structural commands while unwrapping nested prose-bearing LaTeX commands
      (`\\textbf`, `\\emph`, `\\section`) up to 3 levels so prose metrics stay true.
    - Abbreviation-Safe Sentence Splitting: Protects academic abbreviations,
      initials, and decimals before splitting so `Fig. 1` or `3.14` never inflate
      sentence counts.
    - Domain & Zero-Input Safety: Empty/punctuation-only inputs return clean
      zeroed defaults (`flesch_reading_ease=100.0`), denominators guard with
      `max(1, ...)`, and grade scores clamp at `>= 0.0`.
"""

import re
from typing import Dict, Any


_ABBREV_PATTERN = re.compile(
    r'\b(Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|vs|etc|Fig|Figs|Eq|Eqs|No|Vol|Ch|Sec|Ref|Refs|cf|al|p|pp|Inc|Ltd|Co|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.',
    re.IGNORECASE,
)


def strip_markup_for_readability(text: str) -> str:
    """
    Strips Markdown and LaTeX markup (code blocks, math, commands, citations, links, headings)
    while preserving natural-language prose so readability & sentence counts stay accurate.
    """
    if not text:
        return ""

    s = text

    # 1. Remove fenced code blocks and inline code
    s = re.sub(r'```[\s\S]*?```', ' ', s)
    s = re.sub(r'`[^`\n]+`', ' ', s)

    # 2. Remove HTML comments and tags
    s = re.sub(r'<!--[\s\S]*?-->', ' ', s)
    s = re.sub(r'<[^>]+>', ' ', s)

    # 3. Remove LaTeX comments (unescaped % to end of line)
    s = re.sub(r'(?<!\\)%[^\n]*', '', s)

    # 4. Remove LaTeX display & inline math environments
    s = re.sub(r'\\begin\{(?:equation|align|gather|multline|eqnarray|math|displaymath)\*?\}[\s\S]*?\\end\{(?:equation|align|gather|multline|eqnarray|math|displaymath)\*?\}', ' ', s)
    s = re.sub(r'\$\$[\s\S]*?\$\$', ' ', s)
    s = re.sub(r'\\\[[\s\S]*?\\\]', ' ', s)
    s = re.sub(r'(?<!\\)\$[^$\n]+\$', ' ', s)

    # 5. Remove non-prose LaTeX preamble/meta commands & arguments
    s = re.sub(
        r'\\(?:documentclass|usepackage|bibliography|bibliographystyle|label|ref|eqref|pageref|cite[a-z]*|input|include|graphicspath|includegraphics|hspace|vspace|setlength|newcommand|renewcommand|begin|end)\*?(?:\[[^\]]*\])?(?:\{[^}]*\})*',
        ' ',
        s,
    )

    # 6. Unwrap prose-bearing LaTeX commands (\textbf{word}, \emph{word}, \section{Title}, \title{...}, etc.)
    # Bounded 3-pass unwrapping handles nested formatting (e.g. \section{\emph{Title}}) without backtracking risk.
    for _ in range(3):
        prev = s
        s = re.sub(r'\\[A-Za-z]+\*?(?:\[[^\]]*\])?\{([^{}]*)\}', r' \1 ', s)
        if s == prev:
            break

    # 7. Strip remaining bare LaTeX commands and stray braces
    s = re.sub(r'\\[A-Za-z]+\*?', ' ', s)
    s = re.sub(r'\\\\', ' ', s)
    s = s.replace('{', ' ').replace('}', ' ')

    # 8. Strip Markdown formatting while keeping link text and prose
    s = re.sub(r'!\[[^\]]*\]\([^)]*\)', ' ', s)           # images
    s = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', s)        # links -> anchor text
    s = re.sub(r'\[@[^\]]+\]', '', s)                     # pandoc citations [@key]
    s = re.sub(r'(?m)^\s*#{1,6}\s+', '', s)               # heading hashes
    s = re.sub(r'(?m)^\s*>\s?', '', s)                    # blockquotes
    s = re.sub(r'(?m)^\s*(?:[-*_]\s*){3,}$', ' ', s)      # horizontal rules
    s = re.sub(r'\*\*([^*]+)\*\*', r'\1', s)
    s = re.sub(r'__([^_]+)__', r'\1', s)
    s = re.sub(r'\*([^*]+)\*', r'\1', s)
    s = re.sub(r'~~([^~]+)~~', r'\1', s)

    # Collapse excess spaces while preserving paragraph breaks
    s = re.sub(r'[ \t]+', ' ', s)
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
