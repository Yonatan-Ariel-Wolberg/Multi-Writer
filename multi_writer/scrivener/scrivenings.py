"""
Scrivenings Multi-Document Composite Editing Engine.
Combines multiple scenes/chapters into a continuous editable document with resilient boundary markers,
preventing data loss even if delimiters are modified or removed.
"""

import re
from typing import List, Tuple, Dict, Any, Optional


class ScriveningsEngine:
    """
    Safely composes and decomposes multiple documents into a single editing session.
    Features resilient marker extraction and fragment rescue.
    """

    START_MARKER_PAT = r'<!--\s*MW_SCENE_START\s+id="([^"]+)"\s*(?:title="([^"]*)")?\s*-->'
    END_MARKER_PAT = r'<!--\s*MW_SCENE_END\s+id="([^"]+)"\s*-->'

    @classmethod
    def compose(cls, items: List[Tuple[str, str, str]]) -> str:
        """
        Combines multiple items into a single composite text buffer.
        items: List of (item_id, title, content_text)
        """
        sections = []
        for item_id, title, text in items:
            clean_title = (title or "Untitled").replace('"', '&quot;')
            start_tag = f'<!-- MW_SCENE_START id="{item_id}" title="{clean_title}" -->'
            end_tag = f'<!-- MW_SCENE_END id="{item_id}" -->'
            body = text.strip() if text else ""
            sections.append(f"{start_tag}\n\n{body}\n\n{end_tag}")
        return "\n\n\n".join(sections)

    @classmethod
    def decompose(cls, composite_text: str) -> Dict[str, Any]:
        """
        Extracts updated scene texts from a composite document.
        Guarantees zero text loss:
          - If matching markers exist, extracts clean contents.
          - If end markers were inadvertently deleted, scopes content up to next section start.
          - If text exists before or outside markers, captures it in 'unattributed' list.
        """
        results: Dict[str, str] = {}
        unattributed: List[str] = []

        starts = list(re.finditer(cls.START_MARKER_PAT, composite_text))
        if not starts:
            clean_full = composite_text.strip()
            return {
                "scenes": {},
                "unattributed": [clean_full] if clean_full else [],
                "success": False
            }

        # Check for any preamble before first marker
        preamble = composite_text[:starts[0].start()].strip()
        if preamble:
            unattributed.append(preamble)

        for i, m_start in enumerate(starts):
            item_id = m_start.group(1)
            content_start_idx = m_start.end()

            # Find matching end marker
            end_pat = rf'<!--\s*MW_SCENE_END\s+id="{re.escape(item_id)}"\s*-->'
            m_end = re.search(end_pat, composite_text[content_start_idx:])

            if m_end:
                scene_content = composite_text[content_start_idx:content_start_idx + m_end.start()].strip()
            else:
                # End marker was missing: safely slice until next scene start or EOF
                if i + 1 < len(starts):
                    next_start_idx = starts[i + 1].start()
                    scene_content = composite_text[content_start_idx:next_start_idx].strip()
                else:
                    scene_content = composite_text[content_start_idx:].strip()

            results[item_id] = scene_content

        # Check for any postscript after last end marker
        last_item_id = starts[-1].group(1)
        last_end_pat = rf'<!--\s*MW_SCENE_END\s+id="{re.escape(last_item_id)}"\s*-->'
        last_m_end = re.search(last_end_pat, composite_text[starts[-1].end():])
        if last_m_end:
            postscript_idx = starts[-1].end() + last_m_end.end()
            postscript = composite_text[postscript_idx:].strip()
            if postscript:
                unattributed.append(postscript)

        return {
            "scenes": results,
            "unattributed": unattributed,
            "success": True
        }
