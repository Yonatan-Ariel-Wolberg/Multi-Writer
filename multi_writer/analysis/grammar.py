"""
Multi-Writer — StyleGuard: Offline Grammar, Style & Prose Linter
==============================================================================
Module:       multi_writer.analysis.grammar
Layer:        Analysis — StyleGuard
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (re); optional opt-in `language_tool_python`
              when `offline_only=False`

Purpose:
    Provides StyleGuard's local-first prose checker (`OfflineGrammarChecker`)
    flagging grammar issues, passive voice, filler/wordiness, clichés,
    commonly confused words, and overlong sentences as exact-offset
    `GrammarIssue` spans for InkFlow, Folio Canvas, and Typeset Studio.

Security & Rootless Invariants:
    - Strictly offline by default (`offline_only=True`): prevents unsolicited
      external downloads or Java daemon launches without explicit user opt-in.
    - `_mask_markup_preserving_offsets` blanks Markdown code and LaTeX math
      using same-length spaces so reported offsets match raw buffer indices 1:1.
    - `close()` and `__del__()` terminate any opt-in local daemon cleanly.

Key Exports:
    - `GrammarIssue`, `OfflineGrammarChecker`
"""

import re
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from ..core.logging_utils import get_logger, log_suppressed

_logger = get_logger("analysis.grammar")

# Canonical UK English default + 5 regional English variants
SUPPORTED_ENGLISH_LOCALES: Tuple[str, ...] = (
    "en-GB",
    "en-US",
    "en-IN",
    "en-AU",
    "en-ZA",
)
DEFAULT_ENGLISH_LOCALE: str = "en-GB"
COMMONWEALTH_ENGLISH_LOCALES: Tuple[str, ...] = (
    "en-GB",
    "en-IN",
    "en-AU",
    "en-ZA",
)

ENGLISH_LOCALE_LABELS: Dict[str, str] = {
    "en-GB": "British English (en-GB)",
    "en-US": "American English (en-US)",
    "en-IN": "Indian English (en-IN)",
    "en-AU": "Australian English (en-AU)",
    "en-ZA": "South African English (en-ZA)",
}

_ENGLISH_LOCALE_ALIAS_MAP: Dict[str, str] = {
    "en-gb": "en-GB",
    "gb": "en-GB",
    "uk": "en-GB",
    "en-uk": "en-GB",
    "british": "en-GB",
    "uk-english": "en-GB",
    "british-english": "en-GB",
    "en-us": "en-US",
    "us": "en-US",
    "usa": "en-US",
    "american": "en-US",
    "us-english": "en-US",
    "american-english": "en-US",
    "en-in": "en-IN",
    "in": "en-IN",
    "ind": "en-IN",
    "india": "en-IN",
    "indian": "en-IN",
    "indian-english": "en-IN",
    "en-au": "en-AU",
    "au": "en-AU",
    "aus": "en-AU",
    "australia": "en-AU",
    "australian": "en-AU",
    "australian-english": "en-AU",
    "en-za": "en-ZA",
    "za": "en-ZA",
    "zaf": "en-ZA",
    "sa": "en-ZA",
    "south-africa": "en-ZA",
    "south-african": "en-ZA",
    "south-african-english": "en-ZA",
}

# Variant-specific spelling exemptions from generic US->Commonwealth replacement
REGIONAL_SPELLING_EXEMPTIONS: Dict[str, FrozenSet[str]] = {
    "en-GB": frozenset(),
    "en-US": frozenset(),
    # Australian & Indian English use Commonwealth -ise/-our/-re/-ogue/-ll- while
    # widely accepting computing/general 'program(s)' alongside 'programme(s)'.
    "en-AU": frozenset({
        "program", "programs", "programmed", "programming", "programmer", "programmers",
    }),
    "en-IN": frozenset({
        "program", "programs", "programmed", "programming", "programmer", "programmers",
    }),
    "en-ZA": frozenset(),
}

# Variant-specific accepted regional vocabulary (academic, civic, financial, institutional)
REGIONAL_ACCEPTED_VOCABULARY: Dict[str, FrozenSet[str]] = {
    "en-GB": frozenset({
        "gbp", "nhs", "ukri", "mrc", "epsrc", "bbsrc", "wellcome", "oxbridge",
        "viva", "postgraduate", "postgraduates", "bursary", "bursaries",
        "invigilator", "invigilators", "timetabling", "enrolment", "enrolments",
    }),
    "en-US": frozenset({
        "usd", "nih", "nsf", "fda", "cdc", "hipaa", "ferpa", "irb", "freshman",
        "sophomore", "semester", "semesters", "advisor", "advisors", "zipcode",
        "zipcodes", "enrollment", "enrollments",
    }),
    "en-IN": frozenset({
        "inr", "rupee", "rupees", "lakh", "lakhs", "crore", "crores",
        "prepone", "preponed", "preponing", "passout", "backlog", "backlogs",
        "topper", "toppers", "marksheet", "marksheets", "invigilator",
        "invigilators", "invigilation", "proforma", "gazetted", "aadhaar",
        "panchayat", "panchayats", "taluka", "tehsil", "aicte", "ugc", "icmr",
        "csir", "dbt", "dst", "iit", "iits", "iisc", "aiims", "nit", "nits",
        "naac", "nirf", "bengaluru", "mumbai", "chennai", "kolkata", "hyderabad",
        "pune", "delhi", "gurugram", "noida", "ayurveda", "ayurvedic", "monsoon",
        "monsoons", "biodata", "empanelled", "empanelment", "updation",
        "deputation", "gurukul", "shastra", "viva", "syllabi",
    }),
    "en-AU": frozenset({
        "aud", "nhmrc", "csiro", "atar", "tafe", "medicare", "superannuation",
        "bushfire", "bushfires", "outback", "eucalypt", "eucalypts", "billabong",
        "macquarie", "canberra", "melbourne", "sydney", "brisbane", "adelaide",
        "perth", "hobart", "darwin", "wallaby", "platypus", "quokka", "koala",
        "kangaroo", "anzac", "arvo", "esky", "ute", "footy", "program",
        "programs", "programmed", "programming", "programmer", "programmers",
    }),
    "en-ZA": frozenset({
        "zar", "rand", "rands", "popia", "hrec", "nrf", "samrc", "wits",
        "witwatersrand", "ubuntu", "bakkie", "braai", "veld", "karoo", "fynbos",
        "township", "townships", "matric", "matriculant", "matriculants",
        "spaza", "indaba", "imbizo", "sangoma", "donga", "koppie", "koppies",
        "kloof", "vlei", "biltong", "boerewors", "rooibos", "marula", "protea",
        "proteas", "gauteng", "johannesburg", "pretoria", "tshwane", "ethekwini",
        "durban", "polokwane", "bloemfontein", "soweto", "khayelitsha",
        "stellenbosch", "kwazulu", "mpumalanga", "limpopo", "bursary",
        "bursaries", "eskom", "loadshedding", "voetstoots", "madiba",
    }),
}


def normalize_english_locale(
    locale: Optional[str],
    *,
    default: str = DEFAULT_ENGLISH_LOCALE,
    strict: bool = False,
) -> str:
    """Normalize an English regional locale alias into one of ``SUPPORTED_ENGLISH_LOCALES``.

    Supports ``en-GB`` (UK default), ``en-US``, ``en-IN``, ``en-AU``, and ``en-ZA``
    across underscore, hyphen, lowercase, and short country-code forms.
    """
    if locale is None:
        return default
    raw = str(locale).strip().lower().replace("_", "-")
    if not raw or raw in ("default", "en", "english"):
        return default
    mapped = _ENGLISH_LOCALE_ALIAS_MAP.get(raw)
    if mapped is not None:
        return mapped
    if strict:
        raise ValueError(
            f"Unsupported English locale {locale!r}; expected one of {SUPPORTED_ENGLISH_LOCALES}."
        )
    return default


class GrammarIssue:
    def __init__(self, message: str, offset: int, length: int,
                 replacements: List[str], rule_id: str = "STYLE",
                 category: str = "Style", explanation: str = ""):
        self.message = message
        self.offset = offset
        self.length = length
        self.replacements = replacements
        self.rule_id = rule_id
        self.category = category
        self.explanation = explanation

    def to_dict(self) -> Dict[str, Any]:
        return {
            "message": self.message,
            "offset": self.offset,
            "length": self.length,
            "replacements": self.replacements,
            "rule_id": self.rule_id,
            "category": self.category,
            "explanation": self.explanation
        }


class OfflineGrammarChecker:
    # Common English glue words for sticky sentence detection
    GLUE_WORDS = {
        "the", "a", "an", "in", "on", "at", "to", "for", "of", "with",
        "by", "from", "up", "about", "into", "through", "after", "before",
        "between", "under", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "and", "but", "or", "so",
        "as", "if", "that", "this", "these", "those", "it", "its", "there"
    }

    # Common adjectives ending in -ed that are NOT passive participles;
    # excluding them suppresses frequent false positives like "was tired" or "is excited".
    NON_PASSIVE_ED_ADJECTIVES = {
        "tired", "excited", "bored", "worried", "scared", "interested",
        "confused", "surprised", "pleased", "delighted", "annoyed",
        "disappointed", "frustrated", "exhausted", "relaxed", "amazed",
        "ashamed", "crowded", "married", "divorced", "engaged", "wicked",
        "naked", "sacred", "red", "bed", "led", "fed", "shed", "wed",
    }

    IRREGULAR_PARTICIPLES = (
        "written|built|taken|given|seen|made|found|shown|known|done|gone|"
        "broken|chosen|driven|eaten|fallen|forgotten|hidden|spoken|stolen|"
        "thrown|worn|drawn|grown|held|kept|left|lost|paid|put|read|run|"
        "said|sent|set|sold|spent|taught|told|thought|understood|won"
    )

    # Redundancies and wordiness replacements
    WORDINESS_RULES = [
        (r'\bin order to\b', "to", "Use concise phrasing: 'to' instead of 'in order to'."),
        (r'\bdue to the fact that\b', "because", "Replace with 'because' for clarity."),
        (r'\bat this point in time\b', "now", "Simplify to 'now'."),
        (r'\bat the present time\b', "now", "Simplify to 'now'."),
        (r'\bin the event that\b', "if", "Simplify to 'if'."),
        (r'\bhas the ability to\b', "can", "Replace with 'can'."),
        (r'\bhave the ability to\b', "can", "Replace with 'can'."),
        (r'\ba large number of\b', "many", "Replace with 'many'."),
        (r'\bfor the purpose of\b', "to", "Simplify to 'to' or 'for'."),
        (r'\buntil such time as\b', "until", "Simplify to 'until'."),
        (r'\bclose proximity\b', "near", "'Proximity' already implies closeness."),
        (r'\bend result\b', "result", "A result is inherently at the end."),
        (r'\bpast history\b', "history", "History is always in the past."),
        (r'\bfuture plans\b', "plans", "Plans inherently look to the future."),
        (r'\bunexpected surprise\b', "surprise", "A surprise is inherently unexpected."),
        (r'\bcompletely eliminate\b', "eliminate", "'Eliminate' already means completely."),
        (r'\beach and every\b', "every", "Redundant pairing. Use 'each' or 'every'.")
    ]

    # Commonly confused words
    CONFUSED_WORDS_PATTERNS = [
        (r'\byour\s+(going|doing|welcome|right|wrong|leaving|able)\b', "you're", "Did you mean the contraction 'you're' (you are)?"),
        (r'\byou\'re\s+(car|house|book|paper|idea|draft|friend|name)\b', "your", "Did you mean the possessive 'your'?"),
        (r'\btheir\s+(is|are|was|were)\b', "there", "Use 'there' to indicate existence or location."),
        (r'\bthey\'re\s+(car|house|paper|research|results)\b', "their", "Use the possessive 'their'."),
        (r'\bits\s+a\b', "it's a", "Use 'it's' as a contraction for 'it is'."),
        (r'\bit\'s\s+(color|colour|size|weight|impact|purpose|design)\b', "its", "Use the possessive 'its' without an apostrophe."),
        (r'\bbetter\s+then\b', "better than", "Use 'than' for comparisons."),
        (r'\bmore\s+then\b', "more than", "Use 'than' for comparisons."),
        (r'\bless\s+then\b', "less than", "Use 'than' for comparisons."),
        (r'\brather\s+then\b', "rather than", "Use 'than' for comparisons."),
        (r'\bthe\s+affect\s+of\b', "the effect of", "'Effect' is usually the noun meaning result."),
        (r'\bto\s+effect\s+the\b', "to affect the", "'Affect' is usually the verb meaning to influence."),
        (r'\bloose\s+(the\s+game|the\s+match|weight|control|sight)\b', "lose", "Use 'lose' (verb) instead of 'loose' (adjective)."),
        (r'\bhe\s+lead\b', "he led", "'Led' is the past tense of 'lead'.")
    ]

    CLICHES = [
        "at the end of the day", "think outside the box", "crystal clear",
        "bite the bullet", "avoid like the plague", "matter of time",
        "tip of the iceberg", "silver lining", "fit as a fiddle",
        "read between the lines", "in the nick of time", "easier said than done"
    ]

    WEASEL_WORDS = [
        "very", "really", "literally", "basically", "actually",
        "quite", "somewhat", "rather", "fairly", "virtually"
    ]

    def __init__(self, offline_only: bool = True, language: str = DEFAULT_ENGLISH_LOCALE):
        self.offline_only: bool = bool(offline_only)
        self.language: str = normalize_english_locale(language)
        self._tool = None
        self._tried_lt = False

    def close(self) -> None:
        """Cleanly terminates any external LanguageTool Java subprocess if started."""
        if self._tool is not None:
            try:
                self._tool.close()
            except Exception as exc:
                log_suppressed(_logger, "Failed closing LanguageTool daemon cleanly", exc)
            self._tool = None

    def __del__(self):
        self.close()

    def _get_language_tool(self):
        # Strictly offline by default: NEVER trigger surprise 250 MB JAR downloads or Java daemons!
        if self.offline_only:
            return None
        if not self._tried_lt:
            self._tried_lt = True
            try:
                import language_tool_python
                self._tool = language_tool_python.LanguageTool(
                    self.language,
                    config={'cacheSize': 1000, 'pipelineCaching': True}
                )
            except Exception as exc:
                log_suppressed(_logger, "Optional language_tool_python unavailable; using offline rules", exc)
                self._tool = None
        return self._tool

    @staticmethod
    def _mask_delim_pairs_linear(text: str, open_tok: str, close_tok: str) -> str:
        """Strictly O(N) non-overlapping pair masker preserving newlines and character offsets."""
        if open_tok not in text or close_tok not in text:
            return text
        out: List[str] = []
        pos = 0
        n = len(text)
        olen = len(open_tok)
        clen = len(close_tok)
        while pos < n:
            s_idx = text.find(open_tok, pos)
            if s_idx == -1:
                out.append(text[pos:])
                break
            e_idx = text.find(close_tok, s_idx + olen)
            if e_idx == -1:
                out.append(text[pos:])
                break
            out.append(text[pos:s_idx])
            span = text[s_idx : e_idx + clen]
            if "\n" in span:
                out.append("".join("\n" if ch == "\n" else " " for ch in span))
            else:
                out.append(" " * len(span))
            pos = e_idx + clen
        return "".join(out)

    @staticmethod
    def _mask_inline_char_pairs_linear(text: str, delim: str, *, allow_escape: bool = False) -> str:
        """Strictly O(N) single-line inline delimiter masker preserving character offsets."""
        if delim not in text:
            return text
        out: List[str] = []
        n = len(text)
        pos = 0
        while pos < n:
            line_end = text.find("\n", pos)
            if line_end == -1:
                line_end = n
            line = text[pos:line_end]
            if delim not in line:
                out.append(line)
            else:
                parts: List[str] = []
                i = 0
                ln = len(line)
                while i < ln:
                    idx = line.find(delim, i)
                    if idx == -1:
                        parts.append(line[i:])
                        break
                    if allow_escape and idx > 0 and line[idx - 1] == "\\":
                        parts.append(line[i : idx + 1])
                        i = idx + 1
                        continue
                    nxt = line.find(delim, idx + 1)
                    while allow_escape and nxt != -1 and nxt > 0 and line[nxt - 1] == "\\":
                        nxt = line.find(delim, nxt + 1)
                    if nxt == -1:
                        parts.append(line[i:])
                        break
                    if nxt > idx + 1:
                        parts.append(line[i:idx])
                        parts.append(" " * (nxt - idx + 1))
                        i = nxt + 1
                    else:
                        parts.append(line[i : idx + 1])
                        i = idx + 1
                out.append("".join(parts))
            if line_end < n:
                out.append("\n")
                pos = line_end + 1
            else:
                break
        return "".join(out)

    @classmethod
    def _mask_markup_preserving_offsets(cls, text: str) -> str:
        """
        Replaces Markdown fenced code, inline code, LaTeX math, and LaTeX commands
        with same-length spaces (preserving newlines) in strictly linear O(N) time
        so character offsets stay exact.
        """
        def _blank(match: re.Match) -> str:
            # Keep '\n' intact so line breaks and raw character offsets remain unchanged.
            return re.sub(r'[^\n]', ' ', match.group(0))

        masked = text
        # Fenced code blocks & display math (strictly linear O(N))
        masked = cls._mask_delim_pairs_linear(masked, "```", "```")
        masked = cls._mask_delim_pairs_linear(masked, "$$", "$$")
        masked = cls._mask_delim_pairs_linear(masked, r"\[", r"\]")
        # Inline math & inline code (strictly linear O(N))
        masked = cls._mask_inline_char_pairs_linear(masked, "$", allow_escape=True)
        masked = cls._mask_inline_char_pairs_linear(masked, "`", allow_escape=False)
        # LaTeX commands like \cite{...}, \ref{...}, \label{...}, \usepackage{...}, \begin{...}, \end{...}
        if "\\" in masked:
            masked = re.sub(
                r'\\(?:cite[a-z]*|ref|eqref|label|usepackage|documentclass|begin|end|input|include)(?:\[[^\[\]]*\])?\{[^{}]*\}',
                _blank,
                masked,
            )
            # Bare LaTeX control sequences (preserve braced text inside \textbf{...} by masking only the command)
            masked = re.sub(r'\\[A-Za-z]+\*?', _blank, masked)
        return masked

    def check(self, text: str) -> List[GrammarIssue]:
        issues: List[GrammarIssue] = []
        if not text or not text.strip():
            return issues

        tool = self._get_language_tool()
        if tool is not None:
            try:
                matches = tool.check(text)
                for m in matches:
                    issues.append(GrammarIssue(
                        message=m.message,
                        offset=m.offset,
                        length=m.errorLength,
                        replacements=m.replacements[:3],
                        rule_id=m.ruleId,
                        category="Grammar",
                        explanation=m.message
                    ))
                # LanguageTool focuses on grammar; append local style/pacing passes for full coverage.
                issues.extend(self._style_lint(text))
                return issues
            except Exception as exc:
                # Fall back cleanly to pure-Python rules if the Java daemon errors or exits.
                log_suppressed(_logger, "LanguageTool check failed; falling back to rule-based checker", exc)

        return self._rule_based_check(text)

    def _rule_based_check(self, text: str) -> List[GrammarIssue]:
        issues: List[GrammarIssue] = []
        scan_text = self._mask_markup_preserving_offsets(text)
        if not scan_text.strip():
            return issues

        # 1. Repeated consecutive words (e.g. "the the")
        for match in re.finditer(r'\b([a-zA-Z]+)\s+\1\b', scan_text, re.IGNORECASE):
            word = match.group(1)
            # Exempt "that that" and "had had", which are grammatically valid English constructions.
            if word.lower() not in {"that", "had"}:
                issues.append(GrammarIssue(
                    message=f"Duplicated word '{word}'.",
                    offset=match.start(),
                    length=match.end() - match.start(),
                    replacements=[word],
                    rule_id="REPEATED_WORD",
                    category="Grammar",
                    explanation="Accidental duplicate words commonly occur during editing."
                ))

        # 2. Double punctuation (e.g. ",,")
        for match in re.finditer(r'([,;:])\1+', scan_text):
            issues.append(GrammarIssue(
                message=f"Repeated punctuation '{match.group(0)}'.",
                offset=match.start(),
                length=match.end() - match.start(),
                replacements=[match.group(1)],
                rule_id="DOUBLE_PUNCT",
                category="Punctuation"
            ))

        # 3. Spacing before punctuation (e.g. "word ,") — anchored to prevent O(N^2) backtracking on space runs
        for match in re.finditer(r'(?<![ \t])[ \t]+([,.;?!])', scan_text):
            # Ignore spaces that came solely from masked markup
            if match.start() > 0 and text[match.start() - 1] != " ":
                issues.append(GrammarIssue(
                    message=f"Unnecessary space before punctuation '{match.group(1)}'.",
                    offset=match.start(),
                    length=match.end() - match.start(),
                    replacements=[match.group(1)],
                    rule_id="SPACE_BEFORE_PUNCT",
                    category="Punctuation"
                ))

        # 4. Passive voice indicators (regular -ed participles excluding common adjectives + irregular participles)
        passive_re = re.compile(
            rf'\b(was|were|been|being|is|are)\s+([a-zA-Z]+ed|{self.IRREGULAR_PARTICIPLES})\b',
            re.IGNORECASE,
        )
        for match in passive_re.finditer(scan_text):
            participle = match.group(2).lower()
            if participle in self.NON_PASSIVE_ED_ADJECTIVES:
                continue
            issues.append(GrammarIssue(
                message=f"Possible passive voice construction: '{match.group(0)}'. Consider active voice.",
                offset=match.start(),
                length=match.end() - match.start(),
                replacements=[],
                rule_id="PASSIVE_VOICE",
                category="Style",
                explanation="Active voice makes prose more direct, engaging, and authoritative."
            ))

        # 5. Weasel / filler words (single combined alternation pass for O(N) performance)
        weasel_re = re.compile(
            r'\b(?:' + '|'.join(re.escape(w) for w in self.WEASEL_WORDS) + r')\b',
            re.IGNORECASE,
        )
        for match in weasel_re.finditer(scan_text):
            w = match.group(0).lower()
            issues.append(GrammarIssue(
                message=f"Filler word '{w}'. Manuscript is often punchier without it.",
                offset=match.start(),
                length=match.end() - match.start(),
                replacements=[],
                rule_id="WEASEL_WORD",
                category="Style",
                explanation="Words like 'very', 'really', and 'basically' weaken your prose."
            ))

        # 6. Wordiness and Redundancies
        for pattern, replacement, explanation in self.WORDINESS_RULES:
            for match in re.finditer(pattern, scan_text, re.IGNORECASE):
                issues.append(GrammarIssue(
                    message=f"Wordy phrase '{match.group(0)}'. Suggestion: '{replacement}'.",
                    offset=match.start(),
                    length=match.end() - match.start(),
                    replacements=[replacement],
                    rule_id="WORDINESS",
                    category="Clarity",
                    explanation=explanation
                ))

        # 7. Commonly Confused Words
        for pattern, replacement, explanation in self.CONFUSED_WORDS_PATTERNS:
            for match in re.finditer(pattern, scan_text, re.IGNORECASE):
                issues.append(GrammarIssue(
                    message=f"Possible word confusion in '{match.group(0)}'.",
                    offset=match.start(),
                    length=match.end() - match.start(),
                    replacements=[replacement],
                    rule_id="CONFUSED_WORD",
                    category="Grammar",
                    explanation=explanation
                ))

        # 8. Clichés Detection (single combined alternation pass)
        cliche_re = re.compile(
            r'\b(?:' + '|'.join(re.escape(c) for c in self.CLICHES) + r')\b',
            re.IGNORECASE,
        )
        for match in cliche_re.finditer(scan_text):
            cliche = match.group(0).lower()
            issues.append(GrammarIssue(
                message=f"Cliché '{cliche}'. Consider rephrasing with fresh imagery.",
                offset=match.start(),
                length=match.end() - match.start(),
                replacements=[],
                rule_id="CLICHE",
                category="Style",
                explanation="Clichés diminish reader engagement. Express the sentiment in original terms."
            ))

        # 9. Sticky Sentences (>50% glue words in sentences >= 12 words) & 10. Overly Long Sentences
        for sent_match in re.finditer(r'[^.!?\n]+(?:[.!?]|\n|$)', scan_text):
            sent_raw = sent_match.group(0)
            sent_clean = sent_raw.strip()
            if not sent_clean:
                continue

            # Align the highlight span with the first visible character rather than leading whitespace.
            sent_start = sent_match.start() + (len(sent_raw) - len(sent_raw.lstrip()))
            sent_len = len(sent_clean)
            words = re.findall(r'\b[a-zA-Z]+\b', sent_clean.lower())

            if len(words) >= 12:
                glue_count = sum(1 for w in words if w in self.GLUE_WORDS)
                ratio = glue_count / len(words)
                if ratio >= 0.50:
                    issues.append(GrammarIssue(
                        message=f"Sticky sentence ({int(ratio * 100)}% glue words). Consider restructuring for flow.",
                        offset=sent_start,
                        length=sent_len,
                        replacements=[],
                        rule_id="STICKY_SENTENCE",
                        category="Pacing",
                        explanation="Sentences weighed down by small glue words slow down reading speed."
                    ))

            if len(words) > 40:
                issues.append(GrammarIssue(
                    message=f"Very long sentence ({len(words)} words). Consider splitting into multiple sentences.",
                    offset=sent_start,
                    length=sent_len,
                    replacements=[],
                    rule_id="OVERLONG_SENTENCE",
                    category="Pacing",
                    explanation="Varying sentence length improves narrative rhythm."
                ))

        return issues

    def _style_lint(self, text: str) -> List[GrammarIssue]:
        """Additional style checks run in parallel when opt-in external LanguageTool is active."""
        return [
            i for i in self._rule_based_check(text)
            if i.rule_id in ("WORDINESS", "CLICHE", "PASSIVE_VOICE", "WEASEL_WORD", "STICKY_SENTENCE", "OVERLONG_SENTENCE")
        ]

    def generate_manuscript_report(self, text: str) -> Dict[str, Any]:
        """Generates a ProWritingAid-style manuscript score report."""
        issues = self.check(text)
        plain = self._mask_markup_preserving_offsets(text)
        words = re.findall(r'\b\w+\b', plain)
        total_words = len(words) or 1

        category_counts: Dict[str, int] = {}
        for issue in issues:
            cat = issue.category
            category_counts[cat] = category_counts.get(cat, 0) + 1

        passive_count = sum(1 for i in issues if i.rule_id == "PASSIVE_VOICE")
        weasel_count = sum(1 for i in issues if i.rule_id == "WEASEL_WORD")
        wordiness_count = sum(1 for i in issues if i.rule_id == "WORDINESS")
        cliche_count = sum(1 for i in issues if i.rule_id == "CLICHE")

        # Normalize issue density per 100 words (floored at 100w so short drafts are not over-penalized)
        # and clamp clarity_score to [10, 100] so the UI gauge stays meaningful on rough drafts.
        penalty = min(90, (len(issues) / max(total_words / 100, 1)) * 12)
        clarity_score = max(10, int(100 - penalty))

        return {
            "language": self.language,
            "clarity_score": clarity_score,
            "total_issues": len(issues),
            "word_count": total_words,
            "category_breakdown": category_counts,
            "passive_voice_count": passive_count,
            "weasel_word_count": weasel_count,
            "wordiness_count": wordiness_count,
            "cliche_count": cliche_count,
            "issues": [i.to_dict() for i in issues]
        }


__all__ = [
    "SUPPORTED_ENGLISH_LOCALES",
    "DEFAULT_ENGLISH_LOCALE",
    "COMMONWEALTH_ENGLISH_LOCALES",
    "ENGLISH_LOCALE_LABELS",
    "REGIONAL_SPELLING_EXEMPTIONS",
    "REGIONAL_ACCEPTED_VOCABULARY",
    "normalize_english_locale",
    "GrammarIssue",
    "OfflineGrammarChecker",
]
