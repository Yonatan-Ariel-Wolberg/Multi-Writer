"""
Text analytics, word metrics, reading estimates, and readability scores.
Runs completely offline with zero external network or model requirements.
"""

import re
from typing import Dict, Any


def compute_text_statistics(text: str) -> Dict[str, Any]:
    """Computes comprehensive readability and volumetric metrics for a draft."""
    clean_text = text.strip()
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

    # Volumetrics
    words = re.findall(r'\b\w+\b', clean_text)
    word_count = len(words)
    char_count = len(clean_text)
    char_no_spaces = len(re.sub(r'\s+', '', clean_text))

    paragraphs = [p for p in clean_text.split("\n\n") if p.strip()]
    paragraph_count = max(1, len(paragraphs))

    sentences = [s for s in re.split(r'[.!?]+(?:\s+|$)', clean_text) if s.strip()]
    sentence_count = max(1, len(sentences))

    # Syllables estimation
    def count_syllables(word: str) -> int:
        w = word.lower()
        if len(w) <= 3:
            return 1
        w = re.sub(r'(?:[^laeiouy]|ed|es|e)$', '', w)
        w = re.sub(r'^y', '', w)
        matches = re.findall(r'[aeiouy]{1,2}', w)
        return max(1, len(matches))

    syllable_counts = [count_syllables(w) for w in words]
    syllable_count = sum(syllable_counts) if words else 0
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

    # Coleman-Liau Index: 0.0588 * L - 0.296 * S - 15.8 (L = chars per 100 words, S = sentences per 100 words)
    L = (char_no_spaces / max(1, word_count)) * 100
    S = (sentence_count / max(1, word_count)) * 100
    coleman_liau = 0.0588 * L - 0.296 * S - 15.8
    coleman_liau = max(0.0, round(coleman_liau, 1))

    # Gunning Fog Index: 0.4 * ((words / sentences) + 100 * (complex_words / words))
    pct_complex = (complex_word_count / max(1, word_count)) * 100
    gunning_fog = 0.4 * (words_per_sentence + pct_complex)
    gunning_fog = max(0.0, round(gunning_fog, 1))

    # Automated Readability Index (ARI): 4.71 * (chars / words) + 0.5 * (words / sentences) - 21.43
    ari = 4.71 * (char_no_spaces / max(1, word_count)) + 0.5 * words_per_sentence - 21.43
    ari = max(0.0, round(ari, 1))

    # Timing estimates
    reading_time = round(word_count / 225.0, 1)  # ~225 wpm average adult reading
    speaking_time = round(word_count / 135.0, 1) # ~135 wpm speech speed

    avg_word_len = round(char_no_spaces / max(1, word_count), 1)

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
