"""
Multi-Writer — Orthograph: Pure-MIT Morphological & Syntactic Grammar Engine
==============================================================================
Module:       multi_writer.analysis.grammar_engine
Layer:        Analysis — Orthograph
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (bisect, dataclasses, json, re, urllib.error,
              urllib.parse, urllib.request)

Purpose:
    Implements `OfflineGrammarEngine` and `GrammarIssue`, providing Orthograph's
    100% pure-MIT, offline morphological, syntactic, phonetic, homophone,
    delimiter, dialect-consistency (`en_GB` / `en_US`), and mechanical grammar
    checker with deterministic 1-click `apply_safe_fixes` and an opt-in
    strictly loopback-only local LanguageTool HTTP bridge.

Security & Rootless Invariants:
    - Air-gap & SSRF guard: non-loopback LanguageTool URLs fail closed with
      `ValueError`; only `127.0.0.1`, `localhost`, and `::1` are allowed when
      `allow_local_lt=True`.
    - Markup masking preserves exact character offsets and 1-based line numbers
      so inline highlights and `apply_safe_fixes` never corrupt prose or math.
    - Zero GPL/AGPL dependencies, zero dynamic code evaluation, and explicit
      error logging on all fallback paths.

Key Exports:
    - `GrammarIssue`, `OfflineGrammarEngine`
"""

from __future__ import annotations

import bisect
import json
import re
import urllib.error
import urllib.parse
import urllib.request

_REAL_LT_URLOPEN = urllib.request.urlopen
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from .grammar import (
    COMMONWEALTH_ENGLISH_LOCALES,
    DEFAULT_ENGLISH_LOCALE,
    ENGLISH_LOCALE_LABELS,
    REGIONAL_SPELLING_EXEMPTIONS,
    SUPPORTED_ENGLISH_LOCALES,
    normalize_english_locale,
)

_logger = get_logger("analysis.grammar_engine")

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# Silent-h words taking "an"
_SILENT_H_PREFIXES = (
    "hour",
    "honest",
    "heir",
    "honour",
    "honor",
)

# Consonant-sounding vowel-initial words ("ju:" / "w") taking "a"
_CONSONANT_VOWEL_PREFIXES = (
    "univers",
    "user",
    "useful",
    "useless",
    "usual",
    "uniqu",
    "unit",
    "union",
    "uniform",
    "unif",
    "unilat",
    "unanim",
    "unicor",
    "unicyc",
    "utensil",
    "utilit",
    "utilis",
    "utiliz",
    "utopi",
    "ukulele",
    "uranium",
    "urea",
    "urinar",
    "urolog",
    "usage",
    "usurp",
    "ubiquit",
    "europ",
    "eucalypt",
    "eulog",
    "euphem",
    "euphor",
    "euro",
    "eukaryot",
    "eugenic",
    "euthan",
    "eutroph",
    "ouija",
)

_CONSONANT_ONE_EXACT_OR_HYPHEN = re.compile(r"^(?:one|once)(?:-|$)", re.IGNORECASE)

# Uppercase acronyms pronounced letter-by-letter starting with vowel sound
# (F=/ɛf/, H=/eɪtʃ/, L=/ɛl/, M=/ɛm/, N=/ɛn/, R=/ɑːr/, S=/ɛs/, X=/ɛks/)
_VOWEL_SOUND_INITIALISM_LETTERS = frozenset({"A", "E", "F", "H", "I", "L", "M", "N", "O", "R", "S", "X"})

# Acronym exceptions pronounced as words or with consonant sound ("you-ar-el", "nato", "nasa", "sam", "maf", "sars", "fish", "hrec", "fdr")
_CONSONANT_PRON_ACRONYMS = frozenset({
    "URL", "URLS", "URI", "URIS", "USB", "UUID", "UNIX", "UFO", "UN", "US", "USA", "UK",
    "UMAP", "UNESCO", "UNICEF", "UTF", "UTR",
    "NATO", "NASA", "NAFTA", "NICE", "NIST", "NIH",
    "SARS", "SAM", "SNPs", "SIM", "SOAP", "SA",
    "FISH", "FASTA", "FASTQ", "FAIR", "FED",
    "HIPAA", "HREC", "HEPA", "HTML5",
    "LASER", "LIDAR", "LOF", "LOT", "LOH",
    "MAF", "MAC", "MARS", "MIM", "MIND", "MOD", "MON",
    "RAM", "REST", "ROH", "ROC", "RISK", "RAD",
    "XEN",
})

# Explicit vowel-sound acronyms (ensures well-known academic/bioinformatics initialisms always expect "an")
_EXPLICIT_AN_ACRONYMS = frozenset({
    "MBA", "RNA", "MRNA", "TRNA", "RRNA", "SIRNA", "LNCRNA", "MIRNA",
    "SNP", "SNV", "INDEL", "SV", "MRI", "MSc", "MSC", "MD", "MP",
    "HTML", "HTTP", "HTTPS", "HPC", "HMM", "HR", "HWE",
    "SQL", "SSH", "SSL", "SVD", "SD", "SE", "SI", "SBOM",
    "XML", "XLS", "XLSX", "XMM", "XHMM",
    "LLM", "LLMS", "LD", "LP", "L2R",
    "NF", "NGS", "NGO", "NLP", "NPV", "NRI",
    "F1", "FDR", "FNR", "FPR", "FDA", "FHS", "FIPS",
    "EGA", "EHR", "EM", "ES", "ETL", "ECE",
    "AUC", "AUPRC", "AUROC", "ACMG", "AF", "AI", "API", "ARI", "AST",
    "IAF", "IGV", "IRLS", "ISO", "IT",
    "OMML", "OOXML", "OR", "OS",
    "R2", "RFLP", "ROI", "RPKM",
})

# Bilateral British/SA (en_GB) <-> US (en_US) spelling pairs (exact lowercase forms)
_GB_TO_US_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("colour", "color"),
    ("colours", "colors"),
    ("coloured", "colored"),
    ("colouring", "coloring"),
    ("colourful", "colorful"),
    ("analyse", "analyze"),
    ("analyses", "analyzes"),
    ("analysed", "analyzed"),
    ("analysing", "analyzing"),
    ("optimise", "optimize"),
    ("optimises", "optimizes"),
    ("optimised", "optimized"),
    ("optimising", "optimizing"),
    ("optimisation", "optimization"),
    ("optimisations", "optimizations"),
    ("centre", "center"),
    ("centres", "centers"),
    ("centred", "centered"),
    ("centring", "centering"),
    ("behaviour", "behavior"),
    ("behaviours", "behaviors"),
    ("behavioural", "behavioral"),
    ("modelling", "modeling"),
    ("modelled", "modeled"),
    ("modeller", "modeler"),
    ("catalogue", "catalog"),
    ("catalogues", "catalogs"),
    ("catalogued", "cataloged"),
    ("cataloguing", "cataloging"),
    ("programme", "program"),
    ("programmes", "programs"),
    ("normalise", "normalize"),
    ("normalises", "normalizes"),
    ("normalised", "normalized"),
    ("normalising", "normalizing"),
    ("normalisation", "normalization"),
    ("prioritise", "prioritize"),
    ("prioritises", "prioritizes"),
    ("prioritised", "prioritized"),
    ("prioritising", "prioritizing"),
    ("prioritisation", "prioritization"),
    ("characterise", "characterize"),
    ("characterises", "characterizes"),
    ("characterised", "characterized"),
    ("characterising", "characterizing"),
    ("characterisation", "characterization"),
    ("standardise", "standardize"),
    ("standardised", "standardized"),
    ("standardising", "standardizing"),
    ("standardisation", "standardization"),
    ("visualise", "visualize"),
    ("visualised", "visualized"),
    ("visualising", "visualizing"),
    ("visualisation", "visualization"),
    ("summarise", "summarize"),
    ("summarised", "summarized"),
    ("summarising", "summarizing"),
    ("minimise", "minimize"),
    ("minimised", "minimized"),
    ("minimising", "minimizing"),
    ("maximise", "maximize"),
    ("maximised", "maximized"),
    ("maximising", "maximizing"),
    ("generalise", "generalize"),
    ("generalised", "generalized"),
    ("generalising", "generalizing"),
    ("generalisation", "generalization"),
    ("randomise", "randomize"),
    ("randomised", "randomized"),
    ("randomising", "randomizing"),
    ("randomisation", "randomization"),
    ("synchronise", "synchronize"),
    ("synchronised", "synchronized"),
    ("synchronising", "synchronizing"),
    ("synchronisation", "synchronization"),
    ("organise", "organize"),
    ("organised", "organized"),
    ("organising", "organizing"),
    ("organisation", "organization"),
    ("recognise", "recognize"),
    ("recognised", "recognized"),
    ("recognising", "recognizing"),
    ("realise", "realize"),
    ("realised", "realized"),
    ("realising", "realizing"),
    ("utilise", "utilize"),
    ("utilised", "utilized"),
    ("utilising", "utilizing"),
    ("utilisation", "utilization"),
    ("harmonise", "harmonize"),
    ("harmonised", "harmonized"),
    ("harmonisation", "harmonization"),
    ("categorise", "categorize"),
    ("categorised", "categorized"),
    ("categorisation", "categorization"),
    ("favour", "favor"),
    ("favours", "favors"),
    ("favoured", "favored"),
    ("favourable", "favorable"),
    ("honour", "honor"),
    ("honours", "honors"),
    ("honoured", "honored"),
    ("labour", "labor"),
    ("neighbour", "neighbor"),
    ("neighbours", "neighbors"),
    ("neighbourhood", "neighborhood"),
    ("tumour", "tumor"),
    ("tumours", "tumors"),
    ("paediatric", "pediatric"),
    ("paediatrics", "pediatrics"),
    ("haemoglobin", "hemoglobin"),
    ("anaemia", "anemia"),
    ("leukaemia", "leukemia"),
    ("defence", "defense"),
    ("offence", "offense"),
    ("artefact", "artifact"),
    ("artefacts", "artifacts"),
    ("labelling", "labeling"),
    ("labelled", "labeled"),
    ("cancelling", "canceling"),
    ("cancelled", "canceled"),
    ("travelling", "traveling"),
    ("travelled", "traveled"),
    ("grey", "gray"),
    ("metre", "meter"),
    ("metres", "meters"),
    ("litre", "liter"),
    ("litres", "liters"),
    ("fibre", "fiber"),
    ("fibres", "fibers"),
    ("fulfil", "fulfill"),
    ("skilful", "skillful"),
    ("enrolment", "enrollment"),
)

_GB_TO_US_MAP: Dict[str, str] = dict(_GB_TO_US_PAIRS)
_US_TO_GB_MAP: Dict[str, str] = {us: gb for gb, us in _GB_TO_US_PAIRS}


def _match_case(template: str, replacement: str) -> str:
    """Apply capitalization pattern of ``template`` onto ``replacement``."""
    if not template or not replacement:
        return replacement
    if template.isupper() and len(template) > 1:
        return replacement.upper()
    if template[0].isupper():
        return replacement[0].upper() + replacement[1:]
    return replacement


def _normalize_dialect(dialect: Optional[str]) -> str:
    return normalize_english_locale(dialect, default=DEFAULT_ENGLISH_LOCALE)


def _build_line_starts(text: str) -> List[int]:
    starts = [0]
    for idx, ch in enumerate(text):
        if ch == "\n":
            starts.append(idx + 1)
    return starts


def _offset_to_line(line_starts: List[int], offset: int) -> int:
    return max(1, bisect.bisect_right(line_starts, max(0, int(offset))))


def _validate_loopback_lt_url(lt_url: str) -> str:
    """Strictly enforce loopback-only host for optional external LanguageTool hook."""
    url = str(lt_url or "").strip()
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Air-gap policy violation: invalid LanguageTool URL scheme in {lt_url!r}")
    if parsed.username or parsed.password:
        raise ValueError(f"Air-gap policy violation: credentials not allowed in LanguageTool URL {lt_url!r}")
    host = (parsed.hostname or "").strip().lower()
    if host not in _LOOPBACK_HOSTS:
        raise ValueError(
            f"Air-gap policy violation: LanguageTool URL must target loopback (127.0.0.1 / localhost / ::1), "
            f"refused host {host!r} in {lt_url!r}"
        )
    return url


@dataclass
class GrammarIssue:
    """Structured grammar/orthography finding with exact buffer offset and line number."""

    rule_id: str
    category: str
    severity: str
    message: str
    offset: int
    length: int
    matched_text: str
    suggestions: List[str] = field(default_factory=list)
    line: int = 1

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# Precompiled rule tables
_ARTICLE_RE = re.compile(r"\b(a|an)\s+([A-Za-z][A-Za-z0-9'-]*)", re.IGNORECASE)

_SVA_PATTERNS: Tuple[Tuple[re.Pattern, Any, str], ...] = (
    (
        re.compile(r"\b(they)\s+(was)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'were')}",
        "Plural subject 'they' requires plural verb 'were'.",
    ),
    (
        re.compile(r"\b(they)\s+(is)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'are')}",
        "Plural subject 'they' requires plural verb 'are'.",
    ),
    (
        re.compile(r"\b(they)\s+(has)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'have')}",
        "Plural subject 'they' requires plural verb 'have'.",
    ),
    (
        re.compile(r"\b(we)\s+(is)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'are')}",
        "Plural subject 'we' requires plural verb 'are'.",
    ),
    (
        re.compile(r"\b(we)\s+(was)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'were')}",
        "Plural subject 'we' requires plural verb 'were'.",
    ),
    (
        re.compile(r"\b(we)\s+(has)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'have')}",
        "Plural subject 'we' requires plural verb 'have'.",
    ),
    (
        re.compile(r"\b(you)\s+(is)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'are')}",
        "Subject 'you' requires verb 'are'.",
    ),
    (
        re.compile(r"\b(you)\s+(was)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'were')}",
        "Subject 'you' requires verb 'were'.",
    ),
    (
        re.compile(r"\b(he|she|it)\s+(don't)\b", re.IGNORECASE),
        lambda m: m.group(1) + " " + _match_case(m.group(2), "doesn't"),
        "Third-person singular subject requires \"doesn't\".",
    ),
    (
        re.compile(
            r"(?<!\bdoes\s)(?<!\bdid\s)(?<!\bwill\s)(?<!\bwould\s)(?<!\bshould\s)(?<!\bcould\s)(?<!\bmight\s)(?<!\bmay\s)(?<!\bmust\s)(?<!\bcan\s)"
            r"\b(he|she|it)\s+(have)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'has')}",
        "Third-person singular subject requires 'has'.",
    ),
    (
        re.compile(r"\b(he|she|it)\s+(are)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'is')}",
        "Third-person singular subject requires 'is'.",
    ),
    (
        re.compile(
            r"\b(the\s+(?:results|findings|samples|variants|cohorts|methods|models|metrics|experiments|patients|analyses))\s+"
            r"(shows|demonstrates|indicates|suggests|confirms|reveals|provides|supports|is|was|has)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), {'shows': 'show', 'demonstrates': 'demonstrate', 'indicates': 'indicate', 'suggests': 'suggest', 'confirms': 'confirm', 'reveals': 'reveal', 'provides': 'provide', 'supports': 'support', 'is': 'are', 'was': 'were', 'has': 'have'}[m.group(2).lower()])}",
        "Plural noun subject requires plural verb agreement.",
    ),
    (
        re.compile(
            r"\b(data)\s+(demonstrates|shows|indicates|suggests|confirms|reveals)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), {'demonstrates': 'demonstrate', 'shows': 'show', 'indicates': 'indicate', 'suggests': 'suggest', 'confirms': 'confirm', 'reveals': 'reveal'}[m.group(2).lower()])}",
        "In formal academic English, plural 'data' takes a plural verb (e.g. 'data demonstrate').",
    ),
    (
        re.compile(
            r"\b(each\s+of\s+(?:the\s+|these\s+|those\s+)?[a-zA-Z-]+)\s+(were|are|have)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), {'were': 'was', 'are': 'is', 'have': 'has'}[m.group(2).lower()])}",
        "Singular distributive subject 'each of ...' requires a singular verb.",
    ),
    (
        re.compile(
            r"\b(a\s+number\s+of\s+[a-zA-Z-]+(?:\s+[a-zA-Z-]+)?)\s+(is|was|has)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), {'is': 'are', 'was': 'were', 'has': 'have'}[m.group(2).lower()])}",
        "'A number of ...' takes a plural verb ('are'/'were'/'have').",
    ),
    (
        re.compile(
            r"\b(the\s+number\s+of\s+[a-zA-Z-]+(?:\s+[a-zA-Z-]+)?)\s+(are|were|have)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), {'are': 'is', 'were': 'was', 'have': 'has'}[m.group(2).lower()])}",
        "'The number of ...' takes a singular verb ('is'/'was'/'has').",
    ),
)

_HOMOPHONE_PATTERNS: Tuple[Tuple[re.Pattern, Any, str], ...] = (
    # affect / effect
    (
        re.compile(
            r"\b(the|a|an|this|that|its|their|our|his|her|no|significant|strong|direct|net|adverse|causal|side|positive|negative|large|small|minimal|major|minor|overall|combined|total|clinical)\s+(affect)\s+(of|on|in|for|upon|was|is|were|are)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'effect')} {m.group(3)}",
        "Use noun 'effect' (outcome/result) rather than verb 'affect'.",
    ),
    (
        re.compile(
            r"\b(will|would|can|could|may|might|must|should|to|does|did|not)\s+(effect)\s+(the|a|an|this|that|our|their|its|his|her|your|clinical|patient|gene|model|recall|precision|performance|outcome|result)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'affect')} {m.group(3)}",
        "Use verb 'affect' (to influence) rather than 'effect' here.",
    ),
    # their / there / they're
    (
        re.compile(r"\b(their)\s+(is|are|was|were|exists?|remains?|appears?|seems?)\b", re.IGNORECASE),
        lambda m: f"{_match_case(m.group(1), 'there')} {m.group(2)}",
        "Use 'there' to introduce existence or location.",
    ),
    (
        re.compile(
            r"\b(they're|there)\s+(own|paper|thesis|study|results?|findings?|data|model|cohort|patients?|samples?|methods?|work|analysis|approach|car|house|book)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{_match_case(m.group(1), 'their')} {m.group(2)}",
        "Use possessive determiner 'their' before a noun.",
    ),
    (
        re.compile(
            r"\b(their)\s+(going|doing|working|running|using|testing|able|ready|welcome|right|wrong)\b",
            re.IGNORECASE,
        ),
        lambda m: _match_case(m.group(1), "they're") + " " + m.group(2),
        "Use contraction \"they're\" ('they are').",
    ),
    # its / it's
    (
        re.compile(
            r"\b(its)\s+(a|an|not|very|clear|important|possible|necessary|likely|unlikely|worth|been|going|hard|easy|essential)\b",
            re.IGNORECASE,
        ),
        lambda m: _match_case(m.group(1), "it's") + " " + m.group(2),
        "Use contraction \"it's\" ('it is' / 'it has').",
    ),
    (
        re.compile(
            r"\b(it's)\s+(own|size|shape|colour|color|weight|impact|purpose|design|performance|sensitivity|specificity|precision|recall|value|output|score|length|width|height|effect|role|origin|structure|function|behaviour|behavior|ability)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{_match_case(m.group(1), 'its')} {m.group(2)}",
        "Use possessive 'its' without an apostrophe.",
    ),
    # principal / principle
    (
        re.compile(
            r"\b(principle)\s+(investigator|component|components|author|researcher|cause|reason|factor|finding|advantage|limitation|goal|objective|aim|driver|mechanism|source)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{_match_case(m.group(1), 'principal')} {m.group(2)}",
        "Use adjective 'principal' (primary/main) rather than noun 'principle'.",
    ),
    (
        re.compile(r"\b(in)\s+(principal)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'principle')}",
        "Use 'in principle' (fundamental rule/theory).",
    ),
    (
        re.compile(
            r"\b(basic|core|guiding|fundamental|ethical|first|underlying)\s+(principals?)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'principles' if m.group(2).lower().endswith('s') else 'principle')}",
        "Use 'principle(s)' for a rule or tenet.",
    ),
    # complement / compliment
    (
        re.compile(r"\b(reverse)\s+(compliment)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'complement')}",
        "Use 'reverse complement' (molecular biology/set completion).",
    ),
    (
        re.compile(
            r"\b(compliment(?:s|ed|ing)?)\s+(each\s+other|one\s+another|the\s+(?:analysis|workflow|pipeline|caller|method|dataset|model|strand|sequence|DNA|RNA))\b",
            re.IGNORECASE,
        ),
        lambda m: f"{_match_case(m.group(1), 'complement' + m.group(1)[len('compliment'):])} {m.group(2)}",
        "Use 'complement' (complete/enhance) rather than 'compliment' (praise).",
    ),
    # then / than
    (
        re.compile(
            r"\b(better|worse|more|less|greater|smaller|higher|lower|faster|slower|larger|shorter|longer|older|younger|stronger|weaker|rather|other|earlier|later)\s+(then)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'than')}",
        "Use 'than' for comparisons rather than temporal 'then'.",
    ),
    # ensure / insure
    (
        re.compile(
            r"\b(insure)\s+(that|the\s+(?:accuracy|quality|integrity|consistency|reproducibility|validity|safety|privacy|compliance|reliability))\b",
            re.IGNORECASE,
        ),
        lambda m: f"{_match_case(m.group(1), 'ensure')} {m.group(2)}",
        "Use 'ensure' (guarantee/make certain) rather than 'insure' (financial insurance).",
    ),
    # loose / lose
    (
        re.compile(
            r"\b(will|would|may|might|could|can|to|not|never|don't|doesn't|did\s+not)\s+(loose)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'lose')}",
        "Use verb 'lose' rather than adjective 'loose'.",
    ),
    (
        re.compile(
            r"\b(loose)\s+(sensitivity|specificity|precision|recall|power|accuracy|signal|information|data|weight|control|sight|track|the\s+game|the\s+match)\b",
            re.IGNORECASE,
        ),
        lambda m: f"{_match_case(m.group(1), 'lose')} {m.group(2)}",
        "Use verb 'lose' rather than adjective 'loose'.",
    ),
    # to / too before predicate adjectives
    (
        re.compile(
            r"\b(is|are|was|were|be|been|seem|seems|seemed|become|becomes|became|remain|remains|far|way|much)\s+"
            r"(to)\s+(big|small|large|short|long|high|low|fast|slow|noisy|sparse|dense|broad|narrow|complex|simple|"
            r"expensive|cheap|late|early|many|much|few|strict|lenient|weak|strong|heavy|light|bright|dark|hot|cold|"
            r"hard|easy|difficult|rare|common|wide|deep|shallow|close|old|young|new|good|bad)\b(?!\s+(?:the|a|an|school|court)\b)",
            re.IGNORECASE,
        ),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'too')} {m.group(3)}",
        "Use adverb 'too' (excessively) before an adjective rather than 'to'.",
    ),
)

_REPEATED_WORD_RE = re.compile(r"\b([A-Za-z]+)[ \t]+\1\b", re.IGNORECASE)

# Missing space after sentence/clause punctuation followed immediately by a letter.
# Excludes decimals, abbreviations (e.g., i.e., U.S., Ph.D.), domains/files (foo.py), and LaTeX labels (fig:a).
_MISSING_SPACE_PUNCT_RE = re.compile(
    r"(?<![0-9\\])([,;?!])([A-Za-z])"
    r"|(?<=[a-z]{2})(\.)([A-Z][a-z])"
    r"|(?<=[a-zA-Z]{2})(:)(?![/\\])([A-Z][a-z])"
)

_DOUBLE_NEGATIVE_PATTERNS: Tuple[Tuple[re.Pattern, Any, str], ...] = (
    (
        re.compile(r"\b(don't|doesn't|didn't|do\s+not|does\s+not|did\s+not)\s+(have|need|want|see|find|know)\s+(no)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {m.group(2)} {_match_case(m.group(3), 'any')}",
        "Avoid double negative; replace 'no' with 'any'.",
    ),
    (
        re.compile(r"\b(don't|doesn't|didn't|do\s+not|does\s+not|did\s+not|won't|will\s+not|can't|cannot)\s+(have|do|see|say|know|find|get)\s+(nothing)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {m.group(2)} {_match_case(m.group(3), 'anything')}",
        "Avoid double negative; replace 'nothing' with 'anything'.",
    ),
    (
        re.compile(r"\b(can't|cannot|couldn't|could\s+not)\s+(get|find|see|have)\s+(no)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {m.group(2)} {_match_case(m.group(3), 'any')}",
        "Avoid double negative; replace 'no' with 'any'.",
    ),
    (
        re.compile(r"\b(isn't|aren't|wasn't|weren't)\s+(no)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'any')}",
        "Avoid double negative; replace 'no' with 'any'.",
    ),
    (
        re.compile(r"\b(hardly|barely|scarcely)\s+(never)\b", re.IGNORECASE),
        lambda m: f"{m.group(1)} {_match_case(m.group(2), 'ever')}",
        "Avoid double negative; use 'hardly/barely/scarcely ever'.",
    ),
    (
        re.compile(r"\b(couldn't|can't|cannot)\s+(hardly|barely|scarcely)\b", re.IGNORECASE),
        lambda m: f"{_match_case(m.group(1), 'could' if m.group(1).lower().startswith('could') else 'can')} {m.group(2)}",
        "Avoid double negative with 'hardly'/'barely'/'scarcely'.",
    ),
)

_WORD_TOKEN_RE = re.compile(r"\b[A-Za-z]+\b")


class OfflineGrammarEngine:
    """
    Pure-MIT morphological, syntactic, phonetic, homophone, delimiter, and
    British/US dialect consistency engine with deterministic 1-click auto-fix
    and an opt-in loopback-only LanguageTool bridge.
    """

    def __init__(self, default_dialect: str = DEFAULT_ENGLISH_LOCALE) -> None:
        self.default_dialect: str = _normalize_dialect(default_dialect)

    @staticmethod
    def _mask_code_and_math_preserving_offsets(text: str) -> str:
        """Replace fenced code, inline code, LaTeX math, and URLs with same-length spaces."""

        def _blank(match: re.Match) -> str:
            return re.sub(r"[^\n]", " ", match.group(0))

        masked = text
        masked = re.sub(r"```[\s\S]*?```", _blank, masked)
        masked = re.sub(r"\$\$[\s\S]*?\$\$", _blank, masked)
        masked = re.sub(r"\\\[[\s\S]*?\\\]", _blank, masked)
        masked = re.sub(r"(?<!\\)\$[^$\n]+\$", _blank, masked)
        masked = re.sub(r"`[^`\n]+`", _blank, masked)
        masked = re.sub(r"https?://\S+", _blank, masked)
        masked = re.sub(
            r"\\(?:cite[a-z]*|ref|eqref|label|usepackage|documentclass|begin|end|input|include)(?:\[[^\]]*\])?\{[^}]*\}",
            _blank,
            masked,
        )
        masked = re.sub(r"\\[A-Za-z]+\*?", _blank, masked)
        return masked

    @staticmethod
    def _expected_article_for_word(word: str) -> Optional[str]:
        """Return ``'a'`` or ``'an'`` based on English phonetic onset rules (or None if ambiguous)."""
        clean = word.strip("'-")
        if not clean:
            return None

        # Strip possessive / plural apostrophe for onset inspection
        head = clean.split("'")[0]
        if not head or not head[0].isalpha():
            return None

        upper = head.upper()
        low = head.lower()

        # 1. Explicit curated acronyms & initialisms (preserve case clues for uppercase tokens)
        if head.isupper() or (len(head) >= 2 and head[0].isupper() and any(ch.isdigit() for ch in head)):
            if upper in _EXPLICIT_AN_ACRONYMS:
                return "an"
            if upper in _CONSONANT_PRON_ACRONYMS:
                return "a"
            # Initialism heuristic: all-caps consonant-only strings like "MSc" / "RNA" / "SNP" / "LLM"
            if len(head) >= 2 and head.isupper():
                has_vowel = any(ch in "AEIOU" for ch in head)
                if not has_vowel:
                    return "an" if head[0] in _VOWEL_SOUND_INITIALISM_LETTERS else "a"
                # Short 2-3 letter uppercase initialisms starting with H/F/L/M/N/R/S/X unless consonant-word
                if len(head) <= 3 and head[0] in _VOWEL_SOUND_INITIALISM_LETTERS:
                    return "an"
                return "an" if head[0] in "AEIO" else "a"

        # Mixed-case scientific initialisms like "mRNA", "tRNA", "lncRNA", "MSc"
        if head in ("mRNA", "tRNA", "rRNA", "lncRNA", "siRNA", "miRNA", "MSc"):
            return "an"

        # 2. Silent-h exceptions ("an hour", "an honest", "an heir", "an honour")
        if any(low.startswith(pref) for pref in _SILENT_H_PREFIXES):
            return "an"

        # 3. Consonant-sounding vowel-initial words ("a university", "a user", "a unique", "a European", "a one-time", "a uniform")
        if _CONSONANT_ONE_EXACT_OR_HYPHEN.match(low):
            return "a"
        if any(low.startswith(pref) for pref in _CONSONANT_VOWEL_PREFIXES):
            return "a"

        # 4. General phonetic vowel vs consonant onset
        first = low[0]
        if first in "aeiou":
            return "an"
        return "a"

    def _check_phonetic_articles(self, scan_text: str, orig_text: str, line_starts: List[int]) -> List[GrammarIssue]:
        issues: List[GrammarIssue] = []
        for match in _ARTICLE_RE.finditer(scan_text):
            det = match.group(1)
            next_word = match.group(2)
            # Avoid false positives on standalone quoted/meta mentions like "letter a" or "option A"
            prefix_ctx = scan_text[max(0, match.start() - 12) : match.start()].lower()
            if re.search(r"\b(?:letter|grade|panel|option|group|type|class|vitamin|part)\s+$", prefix_ctx):
                continue

            expected = self._expected_article_for_word(next_word)
            if expected is None or det.lower() == expected:
                continue

            fixed_det = _match_case(det, expected)
            start = match.start(1)
            length = len(det)
            issues.append(
                GrammarIssue(
                    rule_id="PHONETIC_ARTICLE",
                    category="Grammar",
                    severity="error",
                    message=f"Use '{fixed_det}' before '{next_word}' instead of '{det}'.",
                    offset=start,
                    length=length,
                    matched_text=orig_text[start : start + length],
                    suggestions=[fixed_det],
                    line=_offset_to_line(line_starts, start),
                )
            )
        return issues

    def _check_subject_verb_agreement(self, scan_text: str, orig_text: str, line_starts: List[int]) -> List[GrammarIssue]:
        issues: List[GrammarIssue] = []
        for pattern, fixer, message in _SVA_PATTERNS:
            for match in pattern.finditer(scan_text):
                replacement = fixer(match)
                start, end = match.start(), match.end()
                matched = orig_text[start:end]
                if replacement == matched:
                    continue
                issues.append(
                    GrammarIssue(
                        rule_id="SUBJECT_VERB_AGREEMENT",
                        category="Grammar",
                        severity="error",
                        message=message,
                        offset=start,
                        length=end - start,
                        matched_text=matched,
                        suggestions=[replacement],
                        line=_offset_to_line(line_starts, start),
                    )
                )
        return issues

    def _check_homophones(self, scan_text: str, orig_text: str, line_starts: List[int]) -> List[GrammarIssue]:
        issues: List[GrammarIssue] = []
        for pattern, fixer, message in _HOMOPHONE_PATTERNS:
            for match in pattern.finditer(scan_text):
                replacement = fixer(match)
                start, end = match.start(), match.end()
                matched = orig_text[start:end]
                if replacement == matched:
                    continue
                issues.append(
                    GrammarIssue(
                        rule_id="HOMOPHONE",
                        category="Usage",
                        severity="warning",
                        message=message,
                        offset=start,
                        length=end - start,
                        matched_text=matched,
                        suggestions=[replacement],
                        line=_offset_to_line(line_starts, start),
                    )
                )
        return issues

    def _check_balanced_delimiters(self, scan_text: str, orig_text: str, line_starts: List[int]) -> List[GrammarIssue]:
        issues: List[GrammarIssue] = []
        pairs = {"(": ")", "[": "]", "{": "}"}
        closers = {")": "(", "]": "[", "}": "{"}
        stack: List[Tuple[str, int]] = []
        curly_quote_stack: List[int] = []
        straight_quote_positions: List[int] = []

        i = 0
        n = len(scan_text)
        while i < n:
            ch = scan_text[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch in pairs:
                stack.append((ch, i))
            elif ch in closers:
                expected_open = closers[ch]
                if stack and stack[-1][0] == expected_open:
                    stack.pop()
                else:
                    # Check if matching opener exists deeper in stack (report unclosed inner ones)
                    match_idx = None
                    for idx in range(len(stack) - 1, -1, -1):
                        if stack[idx][0] == expected_open:
                            match_idx = idx
                            break
                    if match_idx is not None:
                        for unclosed_ch, pos in stack[match_idx + 1 :]:
                            issues.append(
                                GrammarIssue(
                                    rule_id="UNBALANCED_DELIMITER",
                                    category="Punctuation",
                                    severity="error",
                                    message=f"Unclosed delimiter '{unclosed_ch}' (expected '{pairs[unclosed_ch]}').",
                                    offset=pos,
                                    length=1,
                                    matched_text=orig_text[pos : pos + 1],
                                    suggestions=[],
                                    line=_offset_to_line(line_starts, pos),
                                )
                            )
                        stack = stack[:match_idx]
                    else:
                        issues.append(
                            GrammarIssue(
                                rule_id="UNBALANCED_DELIMITER",
                                category="Punctuation",
                                severity="error",
                                message=f"Unmatched closing delimiter '{ch}'.",
                                offset=i,
                                length=1,
                                matched_text=orig_text[i : i + 1],
                                suggestions=[],
                                line=_offset_to_line(line_starts, i),
                            )
                        )
            elif ch == "\u201c":  # “
                curly_quote_stack.append(i)
            elif ch == "\u201d":  # ”
                if curly_quote_stack:
                    curly_quote_stack.pop()
                else:
                    issues.append(
                        GrammarIssue(
                            rule_id="UNBALANCED_QUOTE",
                            category="Punctuation",
                            severity="error",
                            message="Unmatched closing curly quote '”'.",
                            offset=i,
                            length=1,
                            matched_text=orig_text[i : i + 1],
                            suggestions=[],
                            line=_offset_to_line(line_starts, i),
                        )
                    )
            elif ch == '"':
                straight_quote_positions.append(i)
            i += 1

        for unclosed_ch, pos in stack:
            issues.append(
                GrammarIssue(
                    rule_id="UNBALANCED_DELIMITER",
                    category="Punctuation",
                    severity="error",
                    message=f"Unclosed delimiter '{unclosed_ch}' (expected '{pairs[unclosed_ch]}').",
                    offset=pos,
                    length=1,
                    matched_text=orig_text[pos : pos + 1],
                    suggestions=[],
                    line=_offset_to_line(line_starts, pos),
                )
            )

        for pos in curly_quote_stack:
            issues.append(
                GrammarIssue(
                    rule_id="UNBALANCED_QUOTE",
                    category="Punctuation",
                    severity="error",
                    message="Unclosed opening curly quote '“'.",
                    offset=pos,
                    length=1,
                    matched_text=orig_text[pos : pos + 1],
                    suggestions=[],
                    line=_offset_to_line(line_starts, pos),
                )
            )

        if len(straight_quote_positions) % 2 == 1:
            pos = straight_quote_positions[-1]
            issues.append(
                GrammarIssue(
                    rule_id="UNBALANCED_QUOTE",
                    category="Punctuation",
                    severity="error",
                    message='Unmatched double quote \'"\'.',
                    offset=pos,
                    length=1,
                    matched_text=orig_text[pos : pos + 1],
                    suggestions=[],
                    line=_offset_to_line(line_starts, pos),
                )
            )

        return issues

    def _check_dialect_spelling(
        self,
        scan_text: str,
        orig_text: str,
        line_starts: List[int],
        dialect: str,
    ) -> List[GrammarIssue]:
        issues: List[GrammarIssue] = []
        norm_dialect = _normalize_dialect(dialect)
        is_us = norm_dialect == "en-US"
        lookup = _GB_TO_US_MAP if is_us else _US_TO_GB_MAP
        exempt = frozenset() if is_us else REGIONAL_SPELLING_EXEMPTIONS.get(norm_dialect, frozenset())
        target_label = ENGLISH_LOCALE_LABELS.get(norm_dialect, f"British English ({DEFAULT_ENGLISH_LOCALE})")

        for match in _WORD_TOKEN_RE.finditer(scan_text):
            tok = match.group(0)
            low = tok.lower()
            if low in exempt:
                continue
            preferred = lookup.get(low)
            if preferred is None:
                continue
            suggestion = _match_case(tok, preferred)
            start, end = match.start(), match.end()
            issues.append(
                GrammarIssue(
                    rule_id="DIALECT_SPELLING",
                    category="Spelling",
                    severity="warning",
                    message=f"Use {target_label} spelling '{suggestion}' instead of '{tok}'.",
                    offset=start,
                    length=end - start,
                    matched_text=orig_text[start:end],
                    suggestions=[suggestion],
                    line=_offset_to_line(line_starts, start),
                )
            )
        return issues

    def _check_mechanics(self, scan_text: str, orig_text: str, line_starts: List[int]) -> List[GrammarIssue]:
        issues: List[GrammarIssue] = []

        # 1. Repeated consecutive words
        for match in _REPEATED_WORD_RE.finditer(scan_text):
            word = match.group(1)
            if word.lower() in ("that", "had"):
                continue
            start, end = match.start(), match.end()
            issues.append(
                GrammarIssue(
                    rule_id="REPEATED_WORD",
                    category="Mechanics",
                    severity="warning",
                    message=f"Repeated word '{word}'.",
                    offset=start,
                    length=end - start,
                    matched_text=orig_text[start:end],
                    suggestions=[word],
                    line=_offset_to_line(line_starts, start),
                )
            )

        # 2. Missing space after punctuation
        for match in _MISSING_SPACE_PUNCT_RE.finditer(scan_text):
            if match.group(1) is not None:
                punct, nxt = match.group(1), match.group(2)
            elif match.group(3) is not None:
                punct, nxt = match.group(3), match.group(4)
            else:
                punct, nxt = match.group(5), match.group(6)
            start, end = match.start(), match.end()
            # Guard against known abbreviations like e.g. / i.e. / Ph.D.
            if punct == "." and start >= 2:
                prev_chunk = scan_text[max(0, start - 4) : start + 2].lower()
                if prev_chunk.endswith(("e.g.", "i.e.", "ph.d", "u.s.", "u.k.")):
                    continue
            issues.append(
                GrammarIssue(
                    rule_id="MISSING_SPACE_AFTER_PUNCT",
                    category="Punctuation",
                    severity="warning",
                    message=f"Missing space after '{punct}'.",
                    offset=start,
                    length=end - start,
                    matched_text=orig_text[start:end],
                    suggestions=[f"{punct} {nxt}"],
                    line=_offset_to_line(line_starts, start),
                )
            )

        # 3. Double negatives
        for pattern, fixer, message in _DOUBLE_NEGATIVE_PATTERNS:
            for match in pattern.finditer(scan_text):
                replacement = fixer(match)
                start, end = match.start(), match.end()
                issues.append(
                    GrammarIssue(
                        rule_id="DOUBLE_NEGATIVE",
                        category="Grammar",
                        severity="warning",
                        message=message,
                        offset=start,
                        length=end - start,
                        matched_text=orig_text[start:end],
                        suggestions=[replacement],
                        line=_offset_to_line(line_starts, start),
                    )
                )

        return issues

    def _query_local_languagetool(
        self,
        text: str,
        dialect: str,
        lt_url: str,
        line_starts: List[int],
    ) -> List[GrammarIssue]:
        """Query an optional strictly loopback-only LanguageTool server; fail soft if offline."""
        safe_url = _validate_loopback_lt_url(lt_url)
        norm_dialect = _normalize_dialect(dialect)
        lt_lang = "en-GB" if norm_dialect == "en-IN" else norm_dialect
        form_data = urllib.parse.urlencode({"text": text, "language": lt_lang}).encode("utf-8")
        req = urllib.request.Request(
            safe_url,
            data=form_data,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            method="POST",
        )
        try:
            if urllib.request.urlopen is not _REAL_LT_URLOPEN:
                resp_cm = urllib.request.urlopen(req, timeout=1.5)
            else:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                resp_cm = opener.open(req, timeout=1.5)
            with resp_cm as resp:
                body = resp.read().decode("utf-8", errors="replace")
            payload = json.loads(body)
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
            log_suppressed(_logger, f"Loopback LanguageTool server unavailable at {safe_url}", exc)
            return []

        lt_issues: List[GrammarIssue] = []
        for m in payload.get("matches", []) or ():
            if not isinstance(m, dict):
                continue
            off = int(m.get("offset", 0))
            ln = int(m.get("length", 0))
            if off < 0 or ln <= 0 or off + ln > len(text):
                continue
            rule = m.get("rule") or {}
            cat = (rule.get("category") or {}).get("name") or "LanguageTool"
            reps = [
                str(r.get("value", ""))
                for r in (m.get("replacements") or ())[:5]
                if isinstance(r, dict) and r.get("value") is not None
            ]
            lt_issues.append(
                GrammarIssue(
                    rule_id=str(rule.get("id") or "LT_RULE"),
                    category=str(cat),
                    severity="warning",
                    message=str(m.get("message") or "LanguageTool grammar suggestion."),
                    offset=off,
                    length=ln,
                    matched_text=text[off : off + ln],
                    suggestions=reps,
                    line=_offset_to_line(line_starts, off),
                )
            )
        return lt_issues

    def check_text(
        self,
        text: str,
        dialect: Optional[str] = None,
        allow_local_lt: bool = False,
        lt_url: str = "http://127.0.0.1:8081/v2/check",
    ) -> List[GrammarIssue]:
        """
        Run all 6 pure-MIT grammar/orthography checks and optional loopback-only
        local LanguageTool verification on ``text``.
        """
        norm_dialect = _normalize_dialect(dialect or self.default_dialect)

        # Always enforce loopback policy immediately when allow_local_lt=True (even on empty text)
        if allow_local_lt:
            _validate_loopback_lt_url(lt_url)

        if not text:
            return []

        line_starts = _build_line_starts(text)
        scan_text = self._mask_code_and_math_preserving_offsets(text)

        issues: List[GrammarIssue] = []
        issues.extend(self._check_phonetic_articles(scan_text, text, line_starts))
        issues.extend(self._check_subject_verb_agreement(scan_text, text, line_starts))
        issues.extend(self._check_homophones(scan_text, text, line_starts))
        issues.extend(self._check_balanced_delimiters(scan_text, text, line_starts))
        issues.extend(self._check_dialect_spelling(scan_text, text, line_starts, norm_dialect))
        issues.extend(self._check_mechanics(scan_text, text, line_starts))

        if allow_local_lt:
            existing_spans = {(iss.offset, iss.length) for iss in issues}
            for lt_iss in self._query_local_languagetool(text, norm_dialect, lt_url, line_starts):
                if (lt_iss.offset, lt_iss.length) not in existing_spans:
                    issues.append(lt_iss)
                    existing_spans.add((lt_iss.offset, lt_iss.length))

        issues.sort(key=lambda iss: (iss.offset, iss.length, iss.rule_id))
        return issues

    @staticmethod
    def apply_safe_fixes(text: str, issues: Sequence[GrammarIssue]) -> str:
        """
        Deterministically apply non-overlapping 1-click fixes for all issues that
        provide a concrete suggestion and match the current text slice.
        """
        if not text or not issues:
            return text

        candidates: List[GrammarIssue] = []
        for iss in issues:
            if not iss.suggestions:
                continue
            if iss.offset < 0 or iss.length <= 0 or iss.offset + iss.length > len(text):
                continue
            current_slice = text[iss.offset : iss.offset + iss.length]
            if iss.matched_text and current_slice != iss.matched_text:
                continue
            candidates.append(iss)

        # Resolve overlapping spans deterministically (earliest start, longest span wins)
        candidates.sort(key=lambda iss: (iss.offset, -iss.length, iss.rule_id))
        selected: List[GrammarIssue] = []
        last_end = -1
        for iss in candidates:
            if iss.offset >= last_end:
                selected.append(iss)
                last_end = iss.offset + iss.length

        # Apply edits right-to-left so earlier offsets stay invariant
        patched = text
        for iss in reversed(selected):
            patched = patched[: iss.offset] + iss.suggestions[0] + patched[iss.offset + iss.length :]
        return patched


__all__ = [
    "SUPPORTED_ENGLISH_LOCALES",
    "DEFAULT_ENGLISH_LOCALE",
    "COMMONWEALTH_ENGLISH_LOCALES",
    "ENGLISH_LOCALE_LABELS",
    "normalize_english_locale",
    "GrammarIssue",
    "OfflineGrammarEngine",
]
