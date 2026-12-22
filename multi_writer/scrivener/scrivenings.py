"""
Scrivenings Multi-Document Composite Editing Engine.
Combines multiple scenes/chapters into a continuous editable document with resilient boundary markers,
preventing data loss even if delimiters are modified, titles contain '-->', or prose is typed between scenes.
"""

import re
from typing import List, Tuple, Dict, Any


class ScriveningsEngine:
    """
    Safely composes and decomposes multiple documents into a single editing session.
    Features resilient marker extraction, title escaping, and zero-loss inter-scene fragment rescue.
    """

    START_MARKER_PAT = r'<!--\s*MW_SCENE_START\s+id="([^"]+)"(?:\s+title="([^"]*)")?\s*-->'
    END_MARKER_PAT = r'<!--\s*MW_SCENE_END\s+id="([^"]+)"\s*-->'

    @classmethod
    def compose(cls, items: List[Tuple[str, str, str]]) -> str:
        """
        Combines multiple items into a single composite text buffer.
        items: List of (item_id, title, content_text)
        Escapes quotes and HTML comment delimiters ('-->', '<!--') in titles so markers never break.
        """
        sections = []
        for item_id, title, text in items:
            clean_title = (
                (title or "Untitled")
                .replace('"', '&quot;')
                .replace('-->', '--&gt;')
                .replace('<!--', '&lt;!--')
            )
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
          - If matching markers exist, extracts clean scene contents.
          - If end markers were inadvertently deleted, scopes content up to next section start.
          - Any prose before the first start marker, BETWEEN an end marker and the next start
            marker, or after the final end marker is preserved in 'unattributed'.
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

        # 1. Preserve any preamble before first start marker
        preamble = composite_text[:starts[0].start()].strip()
        if preamble:
            unattributed.append(preamble)

        for i, m_start in enumerate(starts):
            item_id = m_start.group(1)
            content_start_idx = m_start.end()
            next_start_idx = starts[i + 1].start() if (i + 1 < len(starts)) else len(composite_text)

            # Search for matching end marker strictly before the next scene's start marker
            scene_region = composite_text[content_start_idx:next_start_idx]
            end_pat = rf'<!--\s*MW_SCENE_END\s+id="{re.escape(item_id)}"\s*-->'
            m_end = re.search(end_pat, scene_region)

            if m_end:
                scene_content = scene_region[:m_end.start()].strip()
                # Preserve ANY inter-scene prose (or postscript after final scene) following the end marker
                trailing = scene_region[m_end.end():].strip()
                if trailing:
                    unattributed.append(trailing)
            else:
                # End marker was deleted: rescue everything up to next scene start (or EOF)
                scene_content = scene_region.strip()

            if item_id in results and results[item_id]:
                # Duplicate scene ID in composite buffer: append rather than silently overwriting
                if scene_content:
                    results[item_id] = f"{results[item_id]}\n\n{scene_content}"
            else:
                results[item_id] = scene_content

        return {
            "scenes": results,
            "unattributed": unattributed,
            "success": True
        }
