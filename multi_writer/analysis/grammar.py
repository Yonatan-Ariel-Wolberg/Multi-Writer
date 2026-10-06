"""
Offline Grammar, Style, and Spell Checker.
Runs locally with zero network calls. Leverages language_tool_python if present,
or pure-Python rule-based manuscript linting (passive voice, repetition, style).
"""

import re
from typing import List, Dict, Any


class GrammarIssue:
    def __init__(self, message: str, offset: int, length: int,
                 replacements: List[str], rule_id: str = "STYLE"):
        self.message = message
        self.offset = offset
        self.length = length
        self.replacements = replacements
        self.rule_id = rule_id

    def to_dict(self) -> Dict[str, Any]:
        return {
            "message": self.message,
            "offset": self.offset,
            "length": self.length,
            "replacements": self.replacements,
            "rule_id": self.rule_id
        }


class OfflineGrammarChecker:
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
                        rule_id=m.ruleId
                    ))
                return issues
            except Exception:
                pass

        # Robust Offline Built-in Rules Engine
        return self._rule_based_check(text)

    def _rule_based_check(self, text: str) -> List[GrammarIssue]:
        issues = []

        # 1. Repeated consecutive words (e.g. "the the")
        for match in re.finditer(r'\b(\w+)\s+\1\b', text, re.IGNORECASE):
            issues.append(GrammarIssue(
                message=f"Duplicated word '{match.group(1)}'.",
                offset=match.start(),
                length=match.end() - match.start(),
                replacements=[match.group(1)],
                rule_id="REPEATED_WORD"
            ))

        # 2. Double punctuation (e.g. ",," or "..")
        for match in re.finditer(r'([,;:])\1+', text):
            issues.append(GrammarIssue(
                message=f"Repeated punctuation '{match.group(0)}'.",
                offset=match.start(),
                length=match.end() - match.start(),
                replacements=[match.group(1)],
                rule_id="DOUBLE_PUNCT"
            ))

        # 3. Spacing before punctuation (e.g. "word ,")
        for match in re.finditer(r'\s+([,.;?!])', text):
            issues.append(GrammarIssue(
                message=f"Unnecessary space before punctuation '{match.group(1)}'.",
                offset=match.start(),
                length=match.end() - match.start(),
                replacements=[match.group(1)],
                rule_id="SPACE_BEFORE_PUNCT"
            ))

        # 4. Passive voice indicators (was/were/been/being + past participle ending in -ed)
        for match in re.finditer(r'\b(was|were|been|being|is|are)\s+(\w+ed)\b', text, re.IGNORECASE):
            issues.append(GrammarIssue(
                message=f"Possible passive voice construction: '{match.group(0)}'. Consider active voice.",
                offset=match.start(),
                length=match.end() - match.start(),
                replacements=[],
                rule_id="PASSIVE_VOICE"
            ))

        # 5. Weasel / filler words
        weasel_words = ["very", "really", "literally", "basically", "actually", "in order to"]
        for w in weasel_words:
            for match in re.finditer(r'\b' + re.escape(w) + r'\b', text, re.IGNORECASE):
                replacement = "" if w != "in order to" else "to"
                issues.append(GrammarIssue(
                    message=f"Filler word '{w}'. Manuscript is often punchier without it.",
                    offset=match.start(),
                    length=match.end() - match.start(),
                    replacements=[replacement] if replacement else [],
                    rule_id="WEASEL_WORD"
                ))

        return issues
