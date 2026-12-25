"""
Multi-Writer — Orthograph: Offline Spellcheck Compatibility Re-Export
==============================================================================
Module:       multi_writer.analysis.spellcheck
Layer:        Analysis — Orthograph
License:      MIT — Commercial-Safe, Rootless Open Source

Purpose:
    Re-exports Multi-Writer's regional English offline spellchecker
    (`OfflineSpellChecker`, `SUPPORTED_ENGLISH_LOCALES`, `DEFAULT_ENGLISH_LOCALE`,
    `normalize_english_locale`, `normalize_spellcheck_locale`,
    `SpellCheckHighlighter`, `load_custom_dictionary`, `add_to_dictionary`,
    `OfflineTtsReader`) from `multi_writer.editors.spellcheck` so callers under
    both `multi_writer.analysis.spellcheck` and `multi_writer.editors.spellcheck`
    share one authoritative implementation.
"""

from ..editors.spellcheck import (
    COMMONWEALTH_ENGLISH_LOCALES,
    DEFAULT_ENGLISH_LOCALE,
    REGIONAL_ACCEPTED_VOCABULARY,
    REGIONAL_SPELLING_EXEMPTIONS,
    SUPPORTED_ENGLISH_LOCALES,
    OfflineSpellChecker,
    OfflineTtsReader,
    SpellCheckHighlighter,
    add_to_dictionary,
    load_custom_dictionary,
    normalize_english_locale,
    normalize_spellcheck_locale,
)

__all__ = [
    "SUPPORTED_ENGLISH_LOCALES",
    "DEFAULT_ENGLISH_LOCALE",
    "COMMONWEALTH_ENGLISH_LOCALES",
    "REGIONAL_SPELLING_EXEMPTIONS",
    "REGIONAL_ACCEPTED_VOCABULARY",
    "normalize_english_locale",
    "normalize_spellcheck_locale",
    "OfflineSpellChecker",
    "SpellCheckHighlighter",
    "load_custom_dictionary",
    "add_to_dictionary",
    "OfflineTtsReader",
]
