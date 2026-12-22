"""
Multi-Writer — Offline Grammar, Style & Prose Linter
======================================================================
Module:       multi_writer.analysis.grammar
Layer:        Analysis
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: stdlib only (re); optional opt-in language_tool_python when offline_only=False

Purpose:
    Provides a local-first ProWritingAid/Grammarly-style manuscript checker
    (`OfflineGrammarChecker`) that flags grammar errors, passive voice, filler
    and wordiness patterns, clichés, commonly confused words, and sticky or
    overlong sentences as offset-accurate `GrammarIssue` spans. Integrates with
    editor highlighters and summary score reports while optionally bridging to
    LanguageTool when explicitly enabled.

Key Invariants & Design Notes:
    - Strict Offline Default: `offline_only=True` prevents surprise ~250 MB
      LanguageTool JAR downloads or Java daemon launches without user opt-in.
    - Exact Buffer Offsets: `_mask_markup_preserving_offsets` blanks Markdown
      code, LaTeX math, and structural macros to same-length spaces (keeping
      newlines) so reported character offsets align 1:1 with the editor text.
    - Lifecycle Hygiene: `close()` and `__del__()` cleanly terminate any
      opt-in LanguageTool Java subprocess on shutdown.
"""

import re
from typing import List, Dict, Any, Optional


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
        (r'\bit\'s\s+(color|size|weight|impact|purpose|design)\b', "its", "Use the possessive 'its' without an apostrophe."),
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

    def __init__(self, offline_only: bool = True, language: str = "en-GB"):
        self.offline_only: bool = bool(offline_only)
        self.language: str = language
        self._tool = None
        self._tried_lt = False

    def close(self) -> None:
        """Cleanly terminates any external LanguageTool Java subprocess if started."""
        if self._tool is not None:
            try:
                self._tool.close()
            except Exception:
                pass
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
            except Exception:
                self._tool = None
        return self._tool

    @staticmethod
    def _mask_markup_preserving_offsets(text: str) -> str:
        """
        Replaces Markdown fenced code, inline code, LaTeX math, and LaTeX commands
        with same-length spaces (preserving newlines) so character offsets stay exact.
        """
        def _blank(match: re.Match) -> str:
            # Keep '\n' intact so line breaks and raw character offsets remain unchanged.
            return re.sub(r'[^\n]', ' ', match.group(0))

        masked = text
        # Fenced code blocks
        masked = re.sub(r'```[\s\S]*?```', _blank, masked)
        # Display & inline math
        masked = re.sub(r'\$\$[\s\S]*?\$\$', _blank, masked)
        masked = re.sub(r'\\\[[\s\S]*?\\\]', _blank, masked)
        masked = re.sub(r'(?<!\\)\$[^$\n]+\$', _blank, masked)
        # Inline code
        masked = re.sub(r'`[^`\n]+`', _blank, masked)
        # LaTeX commands like \cite{...}, \ref{...}, \label{...}, \usepackage{...}, \begin{...}, \end{...}
        masked = re.sub(r'\\(?:cite[a-z]*|ref|eqref|label|usepackage|documentclass|begin|end|input|include)(?:\[[^\]]*\])?\{[^}]*\}', _blank, masked)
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
            except Exception:
                # Fall back silently to pure-Python rules if the Java daemon errors or exits.
                pass

        return self._rule_based_check(text)

    def _rule_based_check(self, text: str) -> List[GrammarIssue]:
        issues: List[GrammarIssue] = []
        scan_text = self._mask_markup_preserving_offsets(text)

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

        # 3. Spacing before punctuation (e.g. "word ,")
        for match in re.finditer(r'[ \t]+([,.;?!])', scan_text):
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

        # 5. Weasel / filler words
        for w in self.WEASEL_WORDS:
            for match in re.finditer(r'\b' + re.escape(w) + r'\b', scan_text, re.IGNORECASE):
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

        # 8. Clichés Detection
        for cliche in self.CLICHES:
            for match in re.finditer(r'\b' + re.escape(cliche) + r'\b', scan_text, re.IGNORECASE):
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
