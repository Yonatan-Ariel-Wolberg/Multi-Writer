"""
Multi-Writer — PersonaIndex & CadenceMeter: Offline Scene Entity & Context Extractor
==============================================================================
Module:       multi_writer.analysis.nlp_context
Layer:        Analysis — PersonaIndex / CadenceMeter
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (re); optional local `spacy` (`en_core_web_sm`)

Purpose:
    Extracts Characters (`PERSON`), Locations (`GPE`/`LOC`/`FAC`), and
    Organizations (`ORG`) from scene drafts (`LocalEntityTracker`) to power
    PersonaIndex and BookSpine context panels, using a locally installed spaCy
    model when available and falling back to deterministic frequency-ranked
    regex NER completely offline.

Security & Rootless Invariants:
    - Strictly offline with zero model downloads or network calls.
    - Single-attempt lazy spaCy probe (`_tried_spacy`) keeps live editor updates
      fast; fallback NER sorts deterministically by frequency + lexical order.

Key Exports:
    - `LocalEntityTracker`
"""

import re
from typing import Dict, List, Set

from ..core.logging_utils import get_logger, log_suppressed

_logger = get_logger("analysis.nlp_context")


class LocalEntityTracker:
    def __init__(self):
        self._nlp = None
        self._tried_spacy = False

    def _get_spacy(self):
        # Probe spaCy at most once per tracker instance to avoid repeated import/disk overhead.
        if not self._tried_spacy:
            self._tried_spacy = True
            try:
                import spacy
                self._nlp = spacy.load("en_core_web_sm")
            except Exception as exc:
                log_suppressed(_logger, "Optional spaCy model unavailable; using fallback regex NER", exc)
                self._nlp = None
        return self._nlp

    def analyze(self, text: str) -> Dict[str, List[str]]:
        """Extracts entities classified as Characters (PERSON), Locations (GPE/LOC), and Organizations (ORG)."""
        if not text or not text.strip():
            return {"characters": [], "locations": [], "organizations": []}

        nlp = self._get_spacy()
        if nlp is not None:
            try:
                doc = nlp(text)
                chars: Set[str] = set()
                locs: Set[str] = set()
                orgs: Set[str] = set()

                for ent in doc.ents:
                    # Collapse line-wrapped entity spans into a single clean label.
                    clean = ent.text.strip().replace("\n", " ")
                    if len(clean) < 2:
                        continue
                    if ent.label_ == "PERSON":
                        chars.add(clean)
                    # Group geopolitical entities, geographic locations, and facilities under locations.
                    elif ent.label_ in ["GPE", "LOC", "FAC"]:
                        locs.add(clean)
                    elif ent.label_ == "ORG":
                        orgs.add(clean)

                return {
                    "characters": sorted(list(chars)),
                    "locations": sorted(list(locs)),
                    "organizations": sorted(list(orgs)),
                }
            except Exception as exc:
                log_suppressed(_logger, "spaCy NER analysis failed; falling back to regex NER", exc)

        return self._fallback_ner(text)

    def _fallback_ner(self, text: str) -> Dict[str, List[str]]:
        # Strip Markdown headings and link URLs in linear O(N) time so title-cased headers and URL tokens do not pollute entities.
        cleaned = re.sub(r'(?m)^#+\s+[^\n]+', '', text)
        if "](" in cleaned and ")" in cleaned:
            cleaned = re.sub(r'\[([^\[\]]+)\]\([^\(\)]+\)', r'\1', cleaned)

        # Negative lookbehinds skip capitalized sentence/line/quote starters, isolating mid-sentence proper nouns.
        words = re.findall(
            r'(?<!\.\s)(?<!\?\s)(?<!\!\s)(?<!["“\'\n])\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\b',
            cleaned,
        )
        freq: Dict[str, int] = {}
        stop_words = {
            "The", "This", "That", "When", "Then", "After", "Before", "There", "Here",
            "Chapter", "Scene", "Figure", "Table", "Section", "Title", "Draft",
            "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
            "January", "February", "March", "April", "May", "June", "July",
            "August", "September", "October", "November", "December",
        }
        for w in words:
            w = w.strip()
            if w not in stop_words and len(w) > 2:
                freq[w] = freq.get(w, 0) + 1

        characters: List[str] = []
        locations: List[str] = []
        organizations: List[str] = []

        loc_indicators = {
            "City", "Town", "River", "Street", "Tower", "Castle", "Sea",
            "Mountain", "Forest", "Road", "Valley", "Island", "Bay", "Harbor", "Square"
        }
        org_indicators = {
            "Corp", "Inc", "Institute", "University", "Archive", "Order",
            "Guild", "Council", "Lab", "Agency", "Ministry", "Foundation", "Society"
        }

        for entity, count in freq.items():
            # Classify via domain indicator suffixes first; default short proper nouns to characters.
            if any(ind in entity for ind in loc_indicators):
                locations.append(entity)
            elif any(ind in entity for ind in org_indicators):
                organizations.append(entity)
            elif count >= 1 and len(entity.split()) <= 2:
                characters.append(entity)

        # Sort by descending frequency (deterministic alphabetical tie-break) BEFORE truncating!
        top_chars = sorted(characters, key=lambda e: (-freq[e], e))[:15]
        top_locs = sorted(locations, key=lambda e: (-freq[e], e))[:10]
        top_orgs = sorted(organizations, key=lambda e: (-freq[e], e))[:10]

        # Re-sort truncated top-N buckets alphabetically for stable UI presentation.
        return {
            "characters": sorted(top_chars),
            "locations": sorted(top_locs),
            "organizations": sorted(top_orgs),
        }
