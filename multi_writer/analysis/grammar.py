"""
Offline Grammar, Style, and Spell Checker (ProWritingAid & Grammarly Style).
Runs 100% locally with zero cloud or network dependencies.
Combines open-source language_tool_python (if available) with an extensive,
pure-Python manuscript linter for grammar, passive voice, wordiness, clichés,
sticky sentences, commonly confused words, and academic tone.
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

    # Redundancies and wordiness replacements (ProWritingAid / Grammarly style)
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
        (r'\bloose\s+(the\s+game|weight|control|sight)\b', "lose", "Use 'lose' (verb) instead of 'loose' (adjective)."),
        (r'\bhe\s+lead\b', "he led", "'Led' is the past tense of 'lead'.")
    ]

    # Popular clichés that weaken manuscript voice
    CLICHES = [
        "at the end of the day", "think outside the box", "crystal clear",
        "bite the bullet", "avoid like the plague", "matter of time",
        "tip of the iceberg", "silver lining", "fit as a fiddle",
        "read between the lines", "in the nick of time", "easier said than done"
    ]

    # Weak filler / hedge words
    WEASEL_WORDS = [
        "very", "really", "literally", "basically", "actually",
        "quite", "somewhat", "rather", "fairly", "virtually"
    ]

    def __init__(self):
        self._tool = None
        self._tried_lt = False

    def _get_language_tool(self):
        if not self._tried_lt:
            self._tried_lt = True
            try:
                import language_tool_python
                self._tool = language_tool_python.LanguageTool('en-US', config={'cacheSize': 1000, 'pipelineCaching': True})
            except Exception:
                self._tool = None
        return self._tool

    def check(self, text: str) -> List[GrammarIssue]:
        issues = []
        if not text.strip():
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
                # Also supplement with style linting
                issues.extend(self._style_lint(text))
                return issues
            except Exception:
                pass

        # Robust Offline Pure-Python Linter
        return self._rule_based_check(text)

    def _rule_based_check(self, text: str) -> List[GrammarIssue]:
        issues = []

        # 1. Repeated consecutive words (e.g. "the the")
        for match in re.finditer(r'\b([a-zA-Z]+)\s+\1\b', text, re.IGNORECASE):
            word = match.group(1)
            # Allow legitimate repetitions like "that that" or "had had"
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

        # 2. Double punctuation (e.g. ",," or "..")
        for match in re.finditer(r'([,;:])\1+', text):
            issues.append(GrammarIssue(
                message=f"Repeated punctuation '{match.group(0)}'.",
                offset=match.start(),
                length=match.end() - match.start(),
                replacements=[match.group(1)],
                rule_id="DOUBLE_PUNCT",
                category="Punctuation"
            ))

        # 3. Spacing before punctuation (e.g. "word ,")
        for match in re.finditer(r'\s+([,.;?!])', text):
            issues.append(GrammarIssue(
                message=f"Unnecessary space before punctuation '{match.group(1)}'.",
                offset=match.start(),
                length=match.end() - match.start(),
                replacements=[match.group(1)],
                rule_id="SPACE_BEFORE_PUNCT",
                category="Punctuation"
            ))

        # 4. Passive voice indicators (was/were/been/being/is/are + past participle ending in -ed)
        for match in re.finditer(r'\b(was|were|been|being|is|are)\s+([a-zA-Z]+ed)\b', text, re.IGNORECASE):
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
            for match in re.finditer(r'\b' + re.escape(w) + r'\b', text, re.IGNORECASE):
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
            for match in re.finditer(pattern, text, re.IGNORECASE):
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
            for match in re.finditer(pattern, text, re.IGNORECASE):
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
            for match in re.finditer(r'\b' + re.escape(cliche) + r'\b', text, re.IGNORECASE):
                issues.append(GrammarIssue(
                    message=f"Cliché '{cliche}'. Consider rephrasing with fresh imagery.",
                    offset=match.start(),
                    length=match.end() - match.start(),
                    replacements=[],
                    rule_id="CLICHE",
                    category="Style",
                    explanation="Clichés diminish reader engagement. Express the sentiment in original terms."
                ))

        # 9. Sticky Sentences (>45% glue words in sentences >= 10 words)
        sentences = re.split(r'(?<=[.!?])\s+', text)
        cur_offset = 0
        for sent in sentences:
            sent_clean = sent.strip()
            if sent_clean:
                words = re.findall(r'\b[a-zA-Z]+\b', sent_clean.lower())
                if len(words) >= 12:
                    glue_count = sum(1 for w in words if w in self.GLUE_WORDS)
                    ratio = glue_count / len(words)
                    if ratio >= 0.50:
                        issues.append(GrammarIssue(
                            message=f"Sticky sentence ({int(ratio * 100)}% glue words). Consider restructuring for flow.",
                            offset=cur_offset,
                            length=len(sent_clean),
                            replacements=[],
                            rule_id="STICKY_SENTENCE",
                            category="Pacing",
                            explanation="Sentences weighed down by small glue words slow down reading speed."
                        ))
                cur_offset += len(sent) + 1

        # 10. Run-on / Overly Long Sentences (> 40 words)
        cur_offset = 0
        for sent in sentences:
            sent_clean = sent.strip()
            if sent_clean:
                words = re.findall(r'\b[a-zA-Z]+\b', sent_clean)
                if len(words) > 40:
                    issues.append(GrammarIssue(
                        message=f"Very long sentence ({len(words)} words). Consider splitting into multiple sentences.",
                        offset=cur_offset,
                        length=len(sent_clean),
                        replacements=[],
                        rule_id="OVERLONG_SENTENCE",
                        category="Pacing",
                        explanation="Varying sentence length improves narrative rhythm."
                    ))
                cur_offset += len(sent) + 1

        return issues

    def _style_lint(self, text: str) -> List[GrammarIssue]:
        """Additional style checks run in parallel when external LanguageTool is active."""
        style_issues = []
        for pattern, replacement, explanation in self.WORDINESS_RULES:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                style_issues.append(GrammarIssue(
                    message=f"Wordy phrase '{match.group(0)}'. Suggestion: '{replacement}'.",
                    offset=match.start(),
                    length=match.end() - match.start(),
                    replacements=[replacement],
                    rule_id="WORDINESS",
                    category="Clarity",
                    explanation=explanation
                ))
        for cliche in self.CLICHES:
            for match in re.finditer(r'\b' + re.escape(cliche) + r'\b', text, re.IGNORECASE):
                style_issues.append(GrammarIssue(
                    message=f"Cliché '{cliche}'. Consider rephrasing with fresh imagery.",
                    offset=match.start(),
                    length=match.end() - match.start(),
                    replacements=[],
                    rule_id="CLICHE",
                    category="Style",
                    explanation="Original expressions strengthen voice."
                ))
        return style_issues

    def generate_manuscript_report(self, text: str) -> Dict[str, Any]:
        """Generates a ProWritingAid-style manuscript score report."""
        issues = self.check(text)
        words = re.findall(r'\b\w+\b', text)
        total_words = len(words) or 1

        category_counts = {}
        for issue in issues:
            cat = issue.category
            category_counts[cat] = category_counts.get(cat, 0) + 1

        passive_count = sum(1 for i in issues if i.rule_id == "PASSIVE_VOICE")
        weasel_count = sum(1 for i in issues if i.rule_id == "WEASEL_WORD")
        wordiness_count = sum(1 for i in issues if i.rule_id == "WORDINESS")
        cliche_count = sum(1 for i in issues if i.rule_id == "CLICHE")

        # Clarity index: baseline 100 minus penalty per issue normalized to text length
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
