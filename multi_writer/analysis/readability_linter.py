"""
Multi-Writer — Hemingway / ProWritingAid / Vale Readability & Style Linter
======================================================================
Module:       multi_writer.analysis.readability_linter
Layer:        Analysis
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (bisect, dataclasses, json, os, re) + multi_writer.analysis.stats + multi_writer.core.recovery

Purpose:
    Implements Multi-Writer's clean-room readability and prose-style linter
    (`ReadabilityStyleLinter`), combining Hemingway-style sentence difficulty
    highlights, ProWritingAid prose diagnostics, and Vale-style per-project
    rules (`<project>/style_rules.json`). Emits exact-offset, color-coded
    `StyleHighlight` spans across 8 built-in categories plus custom preferred
    terminology and banned-phrase rules.

Key Invariants & Design Notes:
    - Offset-Preserving Masking & O(log L) Line Lookup: Code blocks, HTML/LaTeX
      comments, math, structural commands, URLs, and emails are blanked to
      same-length spaces (keeping newlines), and `bisect_right` maps raw buffer
      offsets to 1-based line numbers without rescanning text.
    - Plausible Acronym First-Use Order: Verifies expansion plausibility across
      forward `Full Term (ACR)`, reverse `ACR (Full Term)`, and LaTeX glossary
      forms, enforcing positional first-use ordering locally and across optional
      `full_project_text`.
    - Bidirectional Spelling Lock: `UK_TO_US_SPELLING` is derived directly from
      `US_TO_UK_SPELLING` so `en-GB` (including `en-ZA`) and `en-US` locks stay
      symmetric while preserving original capitalization.
    - Atomic Persistence: Project rule saves write via `atomic_write` to avoid
      partial or corrupted `style_rules.json` files.
"""

from bisect import bisect_right
from dataclasses import dataclass
import json
import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .stats import compute_text_statistics
from ..core.recovery import atomic_write


STYLE_RULES_FILENAME = "style_rules.json"

HIGHLIGHT_COLORS: Dict[str, str] = {
    "very_hard_sentence": "#ef4444",  # Red
    "hard_sentence": "#f59e0b",       # Amber
    "passive_voice": "#10b981",       # Emerald
    "adverb": "#3b82f6",              # Blue
    "nominalisation": "#a855f7",      # Purple
    "cliche_or_filler": "#ec4899",    # Pink
    "spelling_mismatch": "#f97316",   # Orange
    "undefined_acronym": "#06b6d4",   # Cyan
    "preferred_term": "#8b5cf6",      # Violet
}

# Bidirectional US <-> UK academic & general spelling pairs (US -> UK)
US_TO_UK_SPELLING: Dict[str, str] = {
    # -ize / -ise
    "analyze": "analyse",
    "analyzes": "analyses",
    "analyzed": "analysed",
    "analyzing": "analysing",
    "analyzer": "analyser",
    "optimize": "optimise",
    "optimizes": "optimises",
    "optimized": "optimised",
    "optimizing": "optimising",
    "optimization": "optimisation",
    "optimizations": "optimisations",
    "organize": "organise",
    "organizes": "organises",
    "organized": "organised",
    "organizing": "organising",
    "organization": "organisation",
    "organizations": "organisations",
    "organizational": "organisational",
    "characterize": "characterise",
    "characterizes": "characterises",
    "characterized": "characterised",
    "characterizing": "characterising",
    "characterization": "characterisation",
    "generalize": "generalise",
    "generalizes": "generalises",
    "generalized": "generalised",
    "generalizing": "generalising",
    "generalization": "generalisation",
    "normalize": "normalise",
    "normalizes": "normalises",
    "normalized": "normalised",
    "normalizing": "normalising",
    "normalization": "normalisation",
    "visualize": "visualise",
    "visualizes": "visualises",
    "visualized": "visualised",
    "visualizing": "visualising",
    "visualization": "visualisation",
    "visualizations": "visualisations",
    "prioritize": "prioritise",
    "prioritizes": "prioritises",
    "prioritized": "prioritised",
    "prioritizing": "prioritising",
    "prioritization": "prioritisation",
    "utilize": "utilise",
    "utilizes": "utilises",
    "utilized": "utilised",
    "utilizing": "utilising",
    "utilization": "utilisation",
    "minimize": "minimise",
    "minimizes": "minimises",
    "minimized": "minimised",
    "minimizing": "minimising",
    "maximize": "maximise",
    "maximizes": "maximises",
    "maximized": "maximised",
    "maximizing": "maximising",
    "summarize": "summarise",
    "summarizes": "summarises",
    "summarized": "summarised",
    "summarizing": "summarising",
    "standardize": "standardise",
    "standardized": "standardised",
    "standardizing": "standardising",
    "standardization": "standardisation",
    "realize": "realise",
    "realized": "realised",
    "realizing": "realising",
    "recognize": "recognise",
    "recognized": "recognised",
    "recognizing": "recognising",
    "emphasize": "emphasise",
    "emphasized": "emphasised",
    "emphasizing": "emphasising",
    "synthesize": "synthesise",
    "synthesized": "synthesised",
    "synthesizing": "synthesising",
    "localize": "localise",
    "localized": "localised",
    "localization": "localisation",
    "categorize": "categorise",
    "categorized": "categorised",
    "categorization": "categorisation",
    "initialize": "initialise",
    "initialized": "initialised",
    "initialization": "initialisation",
    "finalize": "finalise",
    "finalized": "finalised",
    "customize": "customise",
    "customized": "customised",
    "customization": "customisation",
    "parameterize": "parameterise",
    "parameterized": "parameterised",
    "parameterization": "parameterisation",
    "parallelize": "parallelise",
    "parallelized": "parallelised",
    "parallelization": "parallelisation",
    "serialize": "serialise",
    "serialized": "serialised",
    "serialization": "serialisation",
    "anonymize": "anonymise",
    "anonymized": "anonymised",
    "anonymization": "anonymisation",
    "pseudonymize": "pseudonymise",
    "pseudonymized": "pseudonymised",
    "pseudonymization": "pseudonymisation",
    "harmonize": "harmonise",
    "harmonized": "harmonised",
    "harmonization": "harmonisation",
    "hybridize": "hybridise",
    "hybridized": "hybridised",
    "hybridization": "hybridisation",
    # -or / -our
    "color": "colour",
    "colors": "colours",
    "colored": "coloured",
    "coloring": "colouring",
    "behavior": "behaviour",
    "behaviors": "behaviours",
    "behavioral": "behavioural",
    "favor": "favour",
    "favors": "favours",
    "favored": "favoured",
    "favorable": "favourable",
    "favorite": "favourite",
    "honor": "honour",
    "honored": "honoured",
    "labor": "labour",
    "neighbor": "neighbour",
    "neighbors": "neighbours",
    "neighborhood": "neighbourhood",
    "tumor": "tumour",
    "tumors": "tumours",
    "rigor": "rigour",
    "vigor": "vigour",
    "flavor": "flavour",
    "humor": "humour",
    "harbor": "harbour",
    # -er / -re
    "center": "centre",
    "centers": "centres",
    "centered": "centred",
    "centering": "centring",
    "fiber": "fibre",
    "fibers": "fibres",
    "liter": "litre",
    "liters": "litres",
    "meter": "metre",
    "meters": "metres",
    "theater": "theatre",
    "caliber": "calibre",
    # -og / -ogue
    "catalog": "catalogue",
    "catalogs": "catalogues",
    "dialog": "dialogue",
    "dialogs": "dialogues",
    "analog": "analogue",
    # -ense / -ence
    "defense": "defence",
    "offense": "offence",
    "pretense": "pretence",
    # Double-L & academic/clinical spelling
    "modeling": "modelling",
    "modeled": "modelled",
    "labeling": "labelling",
    "labeled": "labelled",
    "canceling": "cancelling",
    "canceled": "cancelled",
    "traveling": "travelling",
    "traveled": "travelled",
    "signaling": "signalling",
    "signaled": "signalled",
    "fulfill": "fulfil",
    "enrollment": "enrolment",
    "skillful": "skilful",
    "artifact": "artefact",
    "artifacts": "artefacts",
    "gray": "grey",
    "pediatric": "paediatric",
    "pediatrics": "paediatrics",
    "anemia": "anaemia",
    "anesthesia": "anaesthesia",
    "fetal": "foetal",
    "fetus": "foetus",
    "hemorrhage": "haemorrhage",
    "hemoglobin": "haemoglobin",
    "leukemia": "leukaemia",
    "etiology": "aetiology",
    "orthopedic": "orthopaedic",
    "gynecology": "gynaecology",
    "esophagus": "oesophagus",
    "edema": "oedema",
    "estrogen": "oestrogen",
    "maneuver": "manoeuvre",
    "aging": "ageing",
    "judgment": "judgement",
    "acknowledgment": "acknowledgement",
    "skeptic": "sceptic",
    "skeptical": "sceptical",
    "sulfur": "sulphur",
    "aluminum": "aluminium",
}

# Derive reverse mapping automatically so en-GB <-> en-US spelling tables never drift apart.
UK_TO_US_SPELLING: Dict[str, str] = {uk: us for us, uk in US_TO_UK_SPELLING.items()}

# Academic nominalisations ("zombie nouns") -> direct verb suggestion
NOMINALISATIONS: Dict[str, str] = {
    "utilisation": "use",
    "utilization": "use",
    "implementation": "implement",
    "optimisation": "optimise",
    "optimization": "optimize",
    "evaluation": "evaluate",
    "investigation": "investigate",
    "demonstration": "demonstrate",
    "determination": "determine",
    "identification": "identify",
    "classification": "classify",
    "characterisation": "characterise",
    "characterization": "characterize",
    "quantification": "quantify",
    "validation": "validate",
    "verification": "verify",
    "modification": "modify",
    "simplification": "simplify",
    "facilitation": "facilitate",
    "consideration": "consider",
    "examination": "examine",
    "exploration": "explore",
    "interpretation": "interpret",
    "representation": "represent",
    "transformation": "transform",
    "visualisation": "visualise",
    "visualization": "visualize",
    "prioritisation": "prioritise",
    "prioritization": "prioritize",
    "normalisation": "normalise",
    "normalization": "normalize",
    "generalisation": "generalise",
    "generalization": "generalize",
    "initialisation": "initialise",
    "initialization": "initialize",
    "categorisation": "categorise",
    "categorization": "categorize",
    "assessment": "assess",
    "improvement": "improve",
    "development": "develop",
    "establishment": "establish",
    "achievement": "achieve",
    "measurement": "measure",
    "management": "manage",
    "requirement": "require",
    "agreement": "agree",
    "deployment": "deploy",
    "refinement": "refine",
    "occurrence": "occur",
    "existence": "exist",
    "emergence": "emerge",
    "dependence": "depend",
    "comparison": "compare",
    "conclusion": "conclude",
    "decision": "decide",
    "discussion": "discuss",
    "expansion": "expand",
    "inclusion": "include",
    "exclusion": "exclude",
    "provision": "provide",
    "revision": "revise",
    "submission": "submit",
    "assumption": "assume",
    "reduction": "reduce",
    "production": "produce",
    "introduction": "introduce",
    "explanation": "explain",
    "description": "describe",
    "observation": "observe",
    "estimation": "estimate",
    "calculation": "calculate",
    "computation": "compute",
    "generation": "generate",
    "integration": "integrate",
    "separation": "separate",
    "extraction": "extract",
    "detection": "detect",
    "prediction": "predict",
    "selection": "select",
    "collection": "collect",
    "correction": "correct",
    "formulation": "formulate",
    "justification": "justify",
    "harmonisation": "harmonise",
    "harmonization": "harmonize",
}

# Clichés, wordy phrases, and weak filler terms
CLICHES_AND_FILLERS: List[Tuple[str, str]] = [
    ("in order to", "Replace with 'to'."),
    ("due to the fact that", "Replace with 'because'."),
    ("at this point in time", "Replace with 'now'."),
    ("at the present time", "Replace with 'now'."),
    ("in the event that", "Replace with 'if'."),
    ("for the purpose of", "Replace with 'to' or 'for'."),
    ("a large number of", "Replace with 'many'."),
    ("has the ability to", "Replace with 'can'."),
    ("have the ability to", "Replace with 'can'."),
    ("until such time as", "Replace with 'until'."),
    ("it is important to note that", "Delete throat-clearing opener and state the point directly."),
    ("it is worth noting that", "Delete throat-clearing opener and state the point directly."),
    ("it should be noted that", "Delete throat-clearing opener and state the point directly."),
    ("needless to say", "Delete cliché filler."),
    ("at the end of the day", "Replace cliché with concrete reasoning."),
    ("think outside the box", "Replace cliché with specific phrasing."),
    ("crystal clear", "Replace cliché with precise wording."),
    ("tip of the iceberg", "Replace cliché with specific evidence."),
    ("low-hanging fruit", "Replace cliché with concrete description."),
    ("game-changer", "Replace hype cliché with measured impact."),
    ("delve into", "Replace with 'examine' or 'analyse'."),
    ("tapestry of", "Replace cliché with precise wording."),
    ("as a matter of fact", "Delete filler phrase."),
    ("with respect to", "Consider replacing with 'for' or 'regarding'."),
    ("with regard to", "Consider replacing with 'regarding' or 'about'."),
    ("in terms of", "Consider tightening to a direct preposition or verb."),
    ("very", "Delete weak intensifier or choose a stronger word."),
    ("really", "Delete weak intensifier."),
    ("basically", "Delete filler word."),
    ("actually", "Delete filler word unless contrasting facts."),
    ("literally", "Delete filler unless distinguishing literal from figurative."),
]

# Non-adverb words ending in -ly (prevent false positives in Hemingway adverb pass)
_NON_ADVERB_LY_WORDS: Set[str] = {
    "ally", "anomaly", "apply", "assembly", "belly", "bodily", "brotherly", "bully",
    "burly", "butterfly", "chilly", "comely", "comply", "costly", "courtly", "cowardly",
    "curly", "daily", "dastardly", "deadly", "dolly", "dragonfly", "early", "earthly",
    "easterly", "elderly", "emily", "family", "fatherly", "fly", "folly", "fortnightly",
    "friendly", "ghastly", "ghostly", "gully", "heavenly", "hilly", "holly", "holy",
    "homely", "hourly", "imply", "italy", "jelly", "jolly", "july", "kingly", "knightly",
    "leisurely", "likely", "lily", "lively", "lonely", "lovely", "manly", "miserly",
    "molly", "monopoly", "monthly", "motherly", "multiply", "nightly", "northerly",
    "oily", "only", "orderly", "polly", "poly", "portly", "prickly", "priestly",
    "quarterly", "queenly", "rally", "rely", "reply", "saintly", "scholarly", "seemly",
    "shapely", "sicily", "silly", "sisterly", "southerly", "sparkly", "sprightly",
    "stately", "supply", "surly", "tally", "timely", "ugly", "ungainly", "unlikely",
    "unseemly", "unsightly", "untimely", "weekly", "westerly", "wobbly", "womanly",
    "woolly", "worldly", "wrinkly", "yearly",
}

# Common predicate adjectives ending in -ed that are NOT passive voice
_NON_PASSIVE_ED_ADJECTIVES: Set[str] = {
    "tired", "excited", "bored", "worried", "scared", "interested",
    "confused", "surprised", "pleased", "delighted", "annoyed",
    "disappointed", "frustrated", "exhausted", "relaxed", "amazed",
    "ashamed", "crowded", "married", "divorced", "engaged", "wicked",
    "naked", "sacred", "red", "bed", "fed", "shed", "wed",
}

_IRREGULAR_PARTICIPLES = (
    "written|built|taken|given|seen|made|found|shown|known|done|gone|"
    "broken|chosen|driven|eaten|fallen|forgotten|hidden|spoken|stolen|"
    "thrown|worn|drawn|grown|held|kept|left|lost|paid|put|read|run|"
    "said|sent|set|sold|spent|taught|told|thought|understood|won|"
    "begun|bound|brought|bought|caught|cut|dealt|dug|felt|fought|"
    "flown|forbidden|forgiven|frozen|heard|hit|hurt|laid|led|lent|"
    "lit|meant|met|overcome|proven|risen|shaken|shot|shut|sung|sunk|"
    "sat|slept|slid|split|spread|stood|struck|sworn|swept|swum|torn|woken"
)

_PASSIVE_RE = re.compile(
    rf"\b(am|is|are|was|were|be|been|being)\s+(?:[a-z]+ly\s+)?([a-zA-Z]+ed|{_IRREGULAR_PARTICIPLES})\b",
    re.IGNORECASE,
)

# Universal acronyms/numerals that do not require first-use expansion
_DEFAULT_IGNORED_ACRONYMS: Set[str] = {
    "AD", "AI", "AM", "API", "ASCII", "BC", "CD", "CO", "CPU", "CSS", "CSV",
    "DNA", "DOI", "EU", "FAQ", "GB", "GPU", "HTML", "HTTP", "HTTPS", "ID",
    "IEEE", "II", "III", "IO", "IP", "ISO", "IT", "IV", "IX", "JSON", "KB",
    "MB", "MIT", "ML", "MS", "OK", "OS", "PC", "PDF", "PH", "PM", "RAM",
    "RNA", "ROM", "SI", "SQL", "TB", "TSV", "TV", "UI", "UK", "UN", "URI",
    "URL", "US", "USA", "USB", "UTC", "UTF", "UX", "VI", "VII", "VIII",
    "XI", "XII", "XML", "YAML", "ZIP",
}

_ABBREV_RE = re.compile(
    r"\b(Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|vs|etc|Fig|Figs|Eq|Eqs|No|Vol|Ch|Sec|Ref|Refs|cf|al|p|pp|Inc|Ltd|Co|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.",
    re.IGNORECASE,
)


def _match_case(template: str, replacement: str) -> str:
    """Apply capitalization style of `template` onto `replacement`."""
    if template.isupper():
        return replacement.upper()
    if template[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def _normalize_spelling_standard(standard: Optional[str]) -> Optional[str]:
    if not standard:
        return None
    low = str(standard).strip().lower().replace("_", "-")
    if low in ("none", "off", "disabled"):
        return None
    # South African academic English (en-ZA) follows British orthographic conventions.
    if low in ("en-gb", "gb", "uk", "en-uk", "british", "en-za"):
        return "en-GB"
    if low in ("en-us", "us", "american"):
        return "en-US"
    return "en-GB"


@dataclass
class StyleHighlight:
    """Single color-coded readability or style finding with exact offsets."""

    category: str
    start: int
    end: int
    line_no: int
    excerpt: str
    suggestion: str
    color: str = "#f59e0b"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category,
            "start": self.start,
            "end": self.end,
            "line_no": self.line_no,
            "excerpt": self.excerpt,
            "suggestion": self.suggestion,
            "color": self.color,
        }


class ReadabilityStyleLinter:
    """
    Pure-Python clean-room MIT Readability & Style-Rule Linter combining
    Hemingway sentence highlighting, ProWritingAid prose metrics, and Vale-style
    project rules (`<project>/style_rules.json`).
    """

    def __init__(
        self,
        project_root: Optional[str] = None,
        default_spelling: str = "en-GB",
    ):
        self.project_root = os.path.abspath(project_root) if project_root else None
        self.default_spelling = _normalize_spelling_standard(default_spelling) or "en-GB"

    @classmethod
    def load_project_rules(cls, project_root: Optional[str]) -> Dict[str, Any]:
        """Load `<project_root>/style_rules.json` if it exists; otherwise return empty defaults."""
        if not project_root:
            return {}
        path = os.path.join(os.path.abspath(project_root), STYLE_RULES_FILENAME)
        if not os.path.isfile(path):
            return {}
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    @classmethod
    def save_project_rules(cls, project_root: str, rules: Dict[str, Any]) -> str:
        """Atomically persist project-custom style rules to `<project_root>/style_rules.json`."""
        root = os.path.abspath(project_root)
        os.makedirs(root, exist_ok=True)
        path = os.path.join(root, STYLE_RULES_FILENAME)
        atomic_write(path, json.dumps(dict(rules or {}), indent=2, ensure_ascii=False))
        return path

    @staticmethod
    def _build_line_starts(text: str) -> List[int]:
        # Precompute byte/char start index of every line so _offset_to_line runs in O(log L).
        starts = [0]
        idx = text.find("\n")
        while idx != -1:
            starts.append(idx + 1)
            idx = text.find("\n", idx + 1)
        return starts

    @staticmethod
    def _offset_to_line(line_starts: List[int], offset: int) -> int:
        # bisect_right returns the 1-based line number containing `offset`.
        return bisect_right(line_starts, max(0, offset))

    @staticmethod
    def _mask_non_prose_preserving_offsets(text: str) -> str:
        """
        Replace code blocks, math, URLs, citations, and non-prose LaTeX commands with spaces
        while keeping exact character lengths and newlines intact.
        """
        if not text:
            return ""

        def _blank(match: re.Match) -> str:
            # Replace non-newline characters with spaces so every raw character offset stays valid.
            return re.sub(r"[^\n]", " ", match.group(0))

        masked = text
        # 1. Fenced code blocks & inline code
        masked = re.sub(r"```[\s\S]*?```", _blank, masked)
        masked = re.sub(r"`[^`\n]+`", _blank, masked)
        # 2. HTML comments
        masked = re.sub(r"<!--[\s\S]*?-->", _blank, masked)
        # 3. LaTeX comments (unescaped %)
        masked = re.sub(r"(?<!\\)%[^\n]*", _blank, masked)
        # 4. LaTeX math environments & delimiters
        masked = re.sub(
            r"\\begin\{(?:equation|align|gather|multline|eqnarray|math|displaymath|lstlisting|verbatim|tikzpicture)\*?\}[\s\S]*?"
            r"\\end\{(?:equation|align|gather|multline|eqnarray|math|displaymath|lstlisting|verbatim|tikzpicture)\*?\}",
            _blank,
            masked,
        )
        masked = re.sub(r"\$\$[\s\S]*?\$\$", _blank, masked)
        masked = re.sub(r"\\\[[\s\S]*?\\\]", _blank, masked)
        masked = re.sub(r"(?<!\\)\$[^$\n]+\$", _blank, masked)
        # 5. Non-prose LaTeX structural / meta commands with arguments
        masked = re.sub(
            r"\\(?:documentclass|usepackage|bibliography|bibliographystyle|addbibresource|"
            r"label|ref|eqref|pageref|autoref|cref|Cref|cite[a-z]*|parencites?|textcites?|autocites?|"
            r"input|include|subfile|graphicspath|includegraphics|hspace|vspace|setlength|"
            r"newcommand|renewcommand|begin|end)\*?(?:\s*\[[^\]]*\]){0,2}(?:\s*\{[^}]*\})+",
            _blank,
            masked,
        )
        # 6. Mask bare LaTeX macro names (\textbf -> spaces) while keeping their braced prose
        masked = re.sub(r"\\[A-Za-z]+\*?", _blank, masked)
        # 7. Pandoc citations [@key] & Markdown image/link URLs
        masked = re.sub(r"\[@[^\]]+\]", _blank, masked)
        masked = re.sub(r"!\[[^\]]*\]\([^)]*\)", _blank, masked)
        masked = re.sub(r"(?<=\])\([^)]*\)", _blank, masked)
        # 8. Bare URLs & email addresses
        masked = re.sub(r"https?://[^\s)\]>]+", _blank, masked)
        masked = re.sub(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b", _blank, masked)
        return masked

    @staticmethod
    def _extract_sentence_spans(masked_text: str) -> List[Tuple[int, int, str]]:
        """
        Split masked prose into sentence `(start, end, sentence_text)` spans without
        breaking on abbreviations (Dr., Fig., e.g., i.e.) or decimals (3.14).
        """
        if not masked_text:
            return []

        # Build a shadow buffer where non-terminal dots become '_' while slicing final text
        # from `masked_text` so original punctuation and buffer indices stay untouched.
        chars = list(masked_text)

        def _mask_dots(match: re.Match) -> None:
            for i in range(match.start(), match.end()):
                if chars[i] == ".":
                    chars[i] = "_"

        for m in re.finditer(r"\b(?:e\.g|i\.e)\.", masked_text, re.IGNORECASE):
            _mask_dots(m)
        for m in _ABBREV_RE.finditer(masked_text):
            _mask_dots(m)
        for m in re.finditer(r"\b[A-Z]\.", masked_text):
            _mask_dots(m)
        for m in re.finditer(r"\d\.\d", masked_text):
            _mask_dots(m)

        safe = "".join(chars)
        spans: List[Tuple[int, int, str]] = []

        # Split on sentence-ending punctuation followed by whitespace/EOF or blank-line paragraph breaks
        pos = 0
        for m in re.finditer(r"[.!?]+(?=\s|$)|\n[ \t]*\n", safe):
            end = m.end() if safe[m.start()] in ".!?" else m.start()
            raw_chunk = masked_text[pos:end]
            stripped = raw_chunk.strip()
            if stripped:
                lead = len(raw_chunk) - len(raw_chunk.lstrip())
                trail = len(raw_chunk) - len(raw_chunk.rstrip())
                s_start = pos + lead
                s_end = end - trail
                if s_end > s_start:
                    spans.append((s_start, s_end, masked_text[s_start:s_end]))
            pos = m.end()

        if pos < len(masked_text):
            raw_chunk = masked_text[pos:]
            stripped = raw_chunk.strip()
            if stripped:
                lead = len(raw_chunk) - len(raw_chunk.lstrip())
                trail = len(raw_chunk) - len(raw_chunk.rstrip())
                s_start = pos + lead
                s_end = len(masked_text) - trail
                if s_end > s_start:
                    spans.append((s_start, s_end, masked_text[s_start:s_end]))

        return spans

    @staticmethod
    def _is_plausible_expansion(phrase: str, acronym: str) -> bool:
        """
        Verify that `phrase` plausibly expands `acronym` (e.g., `Copy Number Variation` -> `CNV`,
        `Exome Sequencing` -> `ES`, `Whole-Exome Sequencing` -> `WES`), preventing false matches
        such as `We studied (CNV)`.
        """
        acr = re.sub(r"[^A-Za-z0-9]", "", acronym).upper()
        if len(acr) < 2:
            return False
        tokens = re.findall(r"[A-Za-z0-9]+", phrase)
        if not tokens:
            return False
        # Inspect up to the last (len(acr) + 4) words immediately before `(ACR)`
        window = tokens[-(len(acr) + 4):]
        # Find a starting token whose initial matches the first letter of the acronym
        first_ch = acr[0]
        candidate_starts = [i for i, tok in enumerate(window) if tok[0].upper() == first_ch]
        if not candidate_starts:
            return False

        for start_idx in candidate_starts:
            tail_tokens = window[start_idx:]
            # Check ordered subsequence match across tail_tokens (preferring initials)
            joined = " ".join(tail_tokens).upper()
            j = 0
            matched = 0
            for ch in acr:
                pos = joined.find(ch, j)
                if pos != -1:
                    matched += 1
                    j = pos + 1
            if matched == len(acr):
                # Require either >=2 tokens OR multi-syllable/hyphenated single token >= len(acr)*2
                # to reject coincidental short words immediately preceding a parenthetical acronym.
                if len(tail_tokens) >= 2 or len(tail_tokens[0]) >= len(acr) * 2:
                    return True
        return False

    @classmethod
    def _find_acronym_definitions(cls, source_text: str) -> Tuple[Dict[str, int], List[Tuple[int, int]]]:
        """
        Return `(defs_map, paren_spans)` where `defs_map` maps `{ACRONYM: earliest_def_offset}`
        and `paren_spans` lists `(start, end)` of verified inline `(ACR)` definition sites.
        Supports:
        - `Copy Number Variation (CNV)`
        - `CNV (Copy Number Variation)`
        - `\\newacronym{cnv}{CNV}{Copy Number Variation}` / `\\acro{CNV}{...}`
        """
        defs: Dict[str, int] = {}
        paren_spans: List[Tuple[int, int]] = []
        if not source_text:
            return defs, paren_spans

        # Pattern 1: Full Term (ACR)
        for m in re.finditer(
            r"([A-Za-z][A-Za-z0-9'\- ]{2,110})\s*\(\s*([A-Z][A-Z0-9]{1,8})\s*\)",
            source_text,
        ):
            phrase = m.group(1)
            acr = m.group(2)
            if cls._is_plausible_expansion(phrase, acr):
                defs[acr] = min(defs.get(acr, m.start()), m.start())
                paren_spans.append((m.start(2), m.end(2)))

        # Pattern 2: Reverse form `ACR (Full Term Name)`
        for m in re.finditer(
            r"\b([A-Z][A-Z0-9]{1,8})\s*\(\s*([A-Za-z][A-Za-z0-9'\- ]{2,110})\s*\)",
            source_text,
        ):
            acr = m.group(1)
            phrase = m.group(2)
            if cls._is_plausible_expansion(phrase, acr):
                defs[acr] = min(defs.get(acr, m.start()), m.start())
                paren_spans.append((m.start(1), m.end(1)))

        # Pattern 3: LaTeX glossaries/acronym commands
        for m in re.finditer(r"\\(?:newacronym\{[^}]*\}|acro|acrodef)\s*\{([A-Z][A-Z0-9]{1,8})\}", source_text):
            acr = m.group(1)
            defs[acr] = min(defs.get(acr, m.start()), m.start())
            paren_spans.append((m.start(1), m.end(1)))

        return defs, paren_spans

    def analyze_text(
        self,
        text: str,
        *,
        spelling_standard: Optional[str] = None,
        custom_rules: Optional[Dict[str, Any]] = None,
        full_project_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Analyze manuscript prose for readability metrics, Hemingway sentence difficulty,
        passive voice, adverbs, nominalisations, clichés/fillers, spelling-lock mismatches,
        undefined acronyms, and project-custom style rules.
        """
        raw_text = text or ""
        rules = self.load_project_rules(self.project_root)
        # Allow transient caller overrides (e.g., UI live preview) without mutating disk rules.
        if isinstance(custom_rules, dict):
            merged = dict(rules)
            merged.update(custom_rules)
            rules = merged

        # Determine active spelling standard (explicit arg > rules > default)
        if spelling_standard is not None:
            active_spelling = _normalize_spelling_standard(spelling_standard)
        else:
            rule_spell = rules.get("spelling_lock") or rules.get("spelling_standard")
            active_spelling = _normalize_spelling_standard(rule_spell) if rule_spell is not None else self.default_spelling

        hard_thresh = int(rules.get("hard_sentence_words", 25))
        very_hard_thresh = int(rules.get("very_hard_sentence_words", 35))

        ignored_acronyms: Set[str] = set(_DEFAULT_IGNORED_ACRONYMS)
        for acr in rules.get("ignored_acronyms", []) or []:
            if acr:
                ignored_acronyms.add(str(acr).strip().upper())

        preferred_terms: Dict[str, str] = {}
        if isinstance(rules.get("preferred_terms"), dict):
            for bad, good in rules["preferred_terms"].items():
                if bad and good is not None:
                    preferred_terms[str(bad).strip()] = str(good).strip()

        custom_banned: List[str] = []
        for key in ("banned_words", "banned_phrases", "cliches"):
            val = rules.get(key)
            if isinstance(val, list):
                custom_banned.extend(str(item).strip() for item in val if str(item).strip())

        stats = compute_text_statistics(raw_text)
        masked = self._mask_non_prose_preserving_offsets(raw_text)
        line_starts = self._build_line_starts(raw_text)
        highlights: List[StyleHighlight] = []

        def _add(category: str, start: int, end: int, suggestion: str) -> None:
            if end <= start or start < 0 or end > len(raw_text):
                return
            excerpt = raw_text[start:end].strip()
            if len(excerpt) > 140:
                excerpt = excerpt[:137].rstrip() + "..."
            highlights.append(
                StyleHighlight(
                    category=category,
                    start=start,
                    end=end,
                    line_no=self._offset_to_line(line_starts, start),
                    excerpt=excerpt,
                    suggestion=suggestion,
                    color=HIGHLIGHT_COLORS.get(category, "#f59e0b"),
                )
            )

        # 1. Hard (25-35 words) & Very Hard (>35 words) sentences
        for s_start, s_end, s_text in self._extract_sentence_spans(masked):
            words = re.findall(r"\b[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*\b", s_text)
            w_count = len(words)
            if w_count > very_hard_thresh:
                _add(
                    "very_hard_sentence",
                    s_start,
                    s_end,
                    f"Very hard sentence ({w_count} words). Split into shorter sentences (target <{hard_thresh} words).",
                )
            elif w_count >= hard_thresh:
                _add(
                    "hard_sentence",
                    s_start,
                    s_end,
                    f"Hard-to-read sentence ({w_count} words). Consider tightening or splitting.",
                )

        # 2. Passive voice
        for m in _PASSIVE_RE.finditer(masked):
            participle = m.group(2).lower()
            if participle in _NON_PASSIVE_ED_ADJECTIVES:
                continue
            _add(
                "passive_voice",
                m.start(),
                m.end(),
                f"Passive voice ('{raw_text[m.start():m.end()]}'). Consider rewriting in active voice.",
            )

        # 3. Adverbs (-ly)
        for m in re.finditer(r"\b([A-Za-z]{4,}ly)\b", masked):
            word_low = m.group(1).lower()
            if word_low in _NON_ADVERB_LY_WORDS:
                continue
            _add(
                "adverb",
                m.start(),
                m.end(),
                f"Adverb '{m.group(1)}'. Replace with a stronger verb or delete if unnecessary.",
            )

        # 4. Nominalisations (zombie nouns)
        for m in re.finditer(r"\b([A-Za-z]{6,})\b", masked):
            w_low = m.group(1).lower()
            verb = NOMINALISATIONS.get(w_low)
            if verb:
                _add(
                    "nominalisation",
                    m.start(),
                    m.end(),
                    f"Nominalisation '{m.group(1)}'. Consider using the active verb '{verb}'.",
                )

        # 5. Clichés, fillers & custom banned words (deduplicate overlapping built-in/custom spans)
        seen_cliche_spans: Set[Tuple[int, int]] = set()
        for phrase, tip in CLICHES_AND_FILLERS:
            for m in re.finditer(r"\b" + re.escape(phrase) + r"\b", masked, re.IGNORECASE):
                span = (m.start(), m.end())
                if span not in seen_cliche_spans:
                    seen_cliche_spans.add(span)
                    _add("cliche_or_filler", m.start(), m.end(), tip)

        for banned in custom_banned:
            for m in re.finditer(r"\b" + re.escape(banned) + r"\b", masked, re.IGNORECASE):
                span = (m.start(), m.end())
                if span not in seen_cliche_spans:
                    seen_cliche_spans.add(span)
                    _add(
                        "cliche_or_filler",
                        m.start(),
                        m.end(),
                        f"Disallowed term '{raw_text[m.start():m.end()]}' per project style_rules.json.",
                    )

        # 6. Spelling-standard lock (en-GB vs en-US)
        if active_spelling in ("en-GB", "en-US"):
            lookup = US_TO_UK_SPELLING if active_spelling == "en-GB" else UK_TO_US_SPELLING
            for m in re.finditer(r"\b([A-Za-z]+)\b", masked):
                tok = m.group(1)
                target = lookup.get(tok.lower())
                if target:
                    suggested = _match_case(tok, target)
                    _add(
                        "spelling_mismatch",
                        m.start(),
                        m.end(),
                        f"Use {active_spelling} spelling '{suggested}' instead of '{tok}'.",
                    )

        # 7. Project preferred terms (from style_rules.json / custom_rules)
        for term, replacement in preferred_terms.items():
            # Keep all-uppercase rules (e.g., acronyms) case-sensitive to avoid matching lowercase words.
            flags = 0 if term.isupper() else re.IGNORECASE
            for m in re.finditer(r"\b" + re.escape(term) + r"\b", masked, flags):
                matched = raw_text[m.start():m.end()]
                _add(
                    "preferred_term",
                    m.start(),
                    m.end(),
                    f"Use preferred term '{replacement}' instead of '{matched}'.",
                )

        # 8. Undefined acronyms (used before `Full Term (ACR)` definition)
        local_defs, def_paren_spans = self._find_acronym_definitions(raw_text)
        project_defs: Dict[str, int] = {}
        doc_offset_in_project: Optional[int] = None
        if full_project_text:
            project_defs, _ = self._find_acronym_definitions(full_project_text)
            idx_in_proj = full_project_text.find(raw_text) if raw_text else -1
            if idx_in_proj >= 0:
                doc_offset_in_project = idx_in_proj

        flagged_acronyms: Set[str] = set()
        for m in re.finditer(r"\b([A-Z]{2,8})(?:s)?\b", masked):
            acr = m.group(1)
            if acr in ignored_acronyms or acr in flagged_acronyms:
                continue
            pos = m.start()

            # Skip if this token is part of an inline `Full Term (ACR)` definition itself
            if any(ds <= pos <= de for ds, de in def_paren_spans):
                continue

            # Check if defined locally at or before this position
            if acr in local_defs and local_defs[acr] <= pos:
                continue

            # Check project-wide definition context
            if full_project_text is not None and acr in project_defs:
                if doc_offset_in_project is None:
                    # full_project_text is an external/prior context corpus -> already defined
                    continue
                # Enforce positional order across chapters: a definition in a later chapter does not excuse earlier use.
                if project_defs[acr] <= (doc_offset_in_project + pos):
                    continue

            flagged_acronyms.add(acr)
            _add(
                "undefined_acronym",
                m.start(),
                m.end(),
                f"Acronym '{acr}' used before definition; expand as 'Full Term ({acr})' on first use.",
            )

        highlights.sort(key=lambda h: (h.start, h.end, h.category))

        category_counts: Dict[str, int] = {}
        for h in highlights:
            category_counts[h.category] = category_counts.get(h.category, 0) + 1

        return {
            "flesch_reading_ease": stats["flesch_reading_ease"],
            "flesch_kincaid_grade": stats["flesch_kincaid_grade"],
            "gunning_fog": stats["gunning_fog"],
            "words": stats["words"],
            "word_count": stats["words"],
            "sentences": stats["sentences"],
            "sentence_count": stats["sentences"],
            "paragraphs": stats["paragraphs"],
            "paragraph_count": stats["paragraphs"],
            "avg_sentence_length": stats["avg_sentence_length"],
            "reading_time_min": stats["reading_time_min"],
            "spelling_standard": active_spelling,
            "category_counts": category_counts,
            "total_highlights": len(highlights),
            "highlights": [h.to_dict() for h in highlights],
        }
