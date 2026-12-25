"""
Multi-Writer — ConceptWeb & PersonaIndex: Bidirectional Knowledge Graph & Canvas
==============================================================================
Module:       multi_writer.core.knowledge_graph
Layer:        Core — Knowledge Graph / Visual Canvas
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only; integrates with `core.recovery.atomic_write`

Purpose:
    Builds a bidirectional `[[wikilink]]`, citation, and unlinked-mention
    knowledge graph across all non-trash project items (chapters, scenes,
    PersonaIndex profiles, BiblioDesk references) plus a persistent Visual Canvas
    (`<project>/canvas.json`) with offline vector SVG and HTML5 viewers.

Security & Rootless Invariants:
    - Pure-Python stdlib, offline, rootless; deterministic zero-RNG force-
      directed layout (`compute_graph_layout`) and atomic canvas saves.
    - Inline JSON embedded in HTML escapes `<`, `>`, and `&` to neutralize
      HTML script-breakout XSS; code-region masking preserves exact offsets.

Key Exports:
    - `WikiLink`, `parse_wikilinks`, `GraphNode`, `GraphEdge`, `CanvasNode`,
      `CanvasEdge`, `KnowledgeGraphEngine`
"""

from __future__ import annotations

import html
import json
import logging
import math
import os
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .logging_utils import log_suppressed
from .recovery import atomic_write

logger = logging.getLogger(__name__)


# ==============================================================================
# 1. Code-Block Masking & Wikilink Parser
# ==============================================================================

_FENCED_CODE_RE = re.compile(
    r"(?m)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$",
    re.DOTALL,
)
_INLINE_CODE_RE = re.compile(r"(`+)([^`\n]+?)\1")
_WIKILINK_RE = re.compile(r"\[\[([^\[\]\r\n]+?)\]\]")
_PANDOC_CITE_KEY_RE = re.compile(r"@([A-Za-z0-9_][A-Za-z0-9_:\-.]*)")
_PANDOC_BRACKET_CITE_RE = re.compile(r"\[([^\[\]\r\n]*@[A-Za-z0-9_][^\[\]\r\n]*)\]")


def _mask_fenced_code_linear(text: str) -> str:
    """Strictly O(N) line-by-line fenced code block masker preserving newlines and exact offsets."""
    if "```" not in text and "~~~" not in text:
        return text
    lines = text.splitlines(keepends=True)
    out: List[str] = []
    fence_char = ""
    fence_len = 0
    buf: List[str] = []
    for ln in lines:
        stripped = ln.lstrip(" \t")
        if not fence_char:
            if stripped.startswith("```") or stripped.startswith("~~~"):
                ch = stripped[0]
                cnt = 0
                while cnt < len(stripped) and stripped[cnt] == ch:
                    cnt += 1
                if cnt >= 3:
                    fence_char = ch
                    fence_len = cnt
                    buf = [ln]
                    continue
            out.append(ln)
        else:
            buf.append(ln)
            s_end = stripped.rstrip(" \t\r\n")
            if len(s_end) >= fence_len and set(s_end) == {fence_char}:
                for b_ln in buf:
                    out.append("".join("\n" if c == "\n" else " " for c in b_ln))
                fence_char = ""
                fence_len = 0
                buf = []
    if buf:
        out.extend(buf)
    return "".join(out)


def _mask_inline_backticks_linear(text: str) -> str:
    """Strictly O(N) backtick-run masker preserving exact character offsets without catastrophic backtracking."""
    if "`" not in text:
        return text
    out: List[str] = []
    n = len(text)
    i = 0
    while i < n:
        line_end = text.find("\n", i)
        if line_end == -1:
            line_end = n
        line = text[i:line_end]
        if "`" not in line:
            out.append(line)
        else:
            runs: List[Tuple[int, int]] = []
            p = 0
            ln = len(line)
            while p < ln:
                idx = line.find("`", p)
                if idx == -1:
                    break
                end = idx + 1
                while end < ln and line[end] == "`":
                    end += 1
                runs.append((idx, end - idx))
                p = end
            next_same: Dict[int, int] = {}
            last_seen: Dict[int, int] = {}
            for r_idx in range(len(runs) - 1, -1, -1):
                r_len = runs[r_idx][1]
                if r_len in last_seen:
                    next_same[r_idx] = last_seen[r_len]
                last_seen[r_len] = r_idx
            cur_pos = 0
            r_idx = 0
            line_parts: List[str] = []
            while r_idx < len(runs):
                r_start, r_len = runs[r_idx]
                if r_start < cur_pos:
                    r_idx += 1
                    continue
                match_idx = next_same.get(r_idx)
                if match_idx is not None:
                    m_start, m_len = runs[match_idx]
                    if m_start > r_start + r_len:
                        line_parts.append(line[cur_pos:r_start])
                        line_parts.append(" " * ((m_start + m_len) - r_start))
                        cur_pos = m_start + m_len
                        r_idx = match_idx + 1
                        continue
                r_idx += 1
            line_parts.append(line[cur_pos:])
            out.append("".join(line_parts))
        if line_end < n:
            out.append("\n")
            i = line_end + 1
        else:
            break
    return "".join(out)


def _mask_code_regions(text: str) -> str:
    """
    Replaces fenced code blocks and inline code spans with equal-length spaces
    in strictly linear O(N) time (preserving newlines and character offsets) so regex parsers ignore code.
    """
    if not text:
        return ""
    masked = _mask_fenced_code_linear(text)
    masked = _mask_inline_backticks_linear(masked)
    return masked


def _mask_wikilinks_and_code(text: str) -> str:
    """Masks code blocks, existing ``[[...]]`` wikilinks, and ``[@...]`` citations while preserving offsets."""
    masked = _mask_code_regions(text)

    def _blank(match: re.Match) -> str:
        return " " * (match.end() - match.start())

    if "[[" in masked and "]]" in masked:
        masked = _WIKILINK_RE.sub(_blank, masked)
    if "@" in masked and "]" in masked:
        masked = _PANDOC_BRACKET_CITE_RE.sub(_blank, masked)
    return masked


@dataclass
class WikiLink:
    """Represents a parsed ``[[Target]]`` or ``[[Target|Alias]]`` wikilink."""

    target: str
    alias: Optional[str] = None
    heading: str = ""
    raw: str = ""
    start: int = 0
    end: int = 0

    @property
    def display_text(self) -> str:
        return self.alias if self.alias else self.target

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target": self.target,
            "alias": self.alias,
            "heading": self.heading,
            "raw": self.raw,
            "start": self.start,
            "end": self.end,
        }

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)


def parse_wikilinks(text: str) -> List[WikiLink]:
    """
    Extracts all ``[[Target]]`` and ``[[Target|Alias]]`` wikilinks from Markdown/plain text,
    ignoring fenced code blocks (```` ``` ```` / ``~~~``) and inline code spans (``` `...` ```).
    Also handles optional heading fragments such as ``[[Target#Section|Alias]]``.
    """
    if not text:
        return []

    masked = _mask_code_regions(text)
    links: List[WikiLink] = []

    for m in _WIKILINK_RE.finditer(masked):
        raw_inner = text[m.start(1):m.end(1)].strip()
        if not raw_inner:
            continue

        alias: Optional[str] = None
        if "|" in raw_inner:
            target_part, alias_part = raw_inner.split("|", 1)
            target_part = target_part.strip()
            alias = alias_part.strip() or None
        else:
            target_part = raw_inner

        heading = ""
        if "#" in target_part:
            target_part, heading_part = target_part.split("#", 1)
            target_part = target_part.strip()
            heading = heading_part.strip()

        if not target_part:
            continue

        links.append(
            WikiLink(
                target=target_part,
                alias=alias,
                heading=heading,
                raw=text[m.start():m.end()],
                start=m.start(),
                end=m.end(),
            )
        )
    return links


# ==============================================================================
# 2. Graph & Visual Canvas Data Models
# ==============================================================================

@dataclass
class GraphNode:
    id: str
    title: str
    node_type: str = "text"  # text, chapter, research, character, location, organization, reference, folder
    aliases: List[str] = field(default_factory=list)
    word_count: int = 0
    excerpt: str = ""
    outgoing_ids: List[str] = field(default_factory=list)
    incoming_ids: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "node_type": self.node_type,
            "aliases": list(self.aliases),
            "word_count": self.word_count,
            "excerpt": self.excerpt,
            "outgoing_ids": list(self.outgoing_ids),
            "incoming_ids": list(self.incoming_ids),
        }


@dataclass
class GraphEdge:
    source_id: str
    target_id: str
    edge_type: str = "wikilink"  # wikilink, citation
    alias: str = ""
    label: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "target_id": self.target_id,
            "edge_type": self.edge_type,
            "alias": self.alias,
            "label": self.label,
        }


@dataclass
class CanvasNode:
    """Persistent Obsidian-style Visual Canvas card node."""

    id: str
    title: str
    node_type: str = "text"  # text, note, chapter, character, location, organization, reference, group
    text: str = ""
    linked_item_id: Optional[str] = None
    x: float = 0.0
    y: float = 0.0
    width: float = 240.0
    height: float = 140.0
    color: str = "#3b82f6"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "node_type": self.node_type,
            "text": self.text,
            "linked_item_id": self.linked_item_id,
            "x": float(self.x),
            "y": float(self.y),
            "width": float(self.width),
            "height": float(self.height),
            "color": self.color,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CanvasNode":
        if not isinstance(data, dict):
            return cls(id=str(uuid.uuid4()), title="Card")
        return cls(
            id=str(data.get("id") or uuid.uuid4()),
            title=str(data.get("title", "Untitled")),
            node_type=str(data.get("node_type", "text")),
            text=str(data.get("text", "")),
            linked_item_id=data.get("linked_item_id"),
            x=float(data.get("x", 0.0)),
            y=float(data.get("y", 0.0)),
            width=max(60.0, float(data.get("width", 240.0))),
            height=max(40.0, float(data.get("height", 140.0))),
            color=str(data.get("color", "#3b82f6")),
        )


@dataclass
class CanvasEdge:
    """Directed labeled connector between two CanvasNode objects."""

    id: str
    from_id: str
    to_id: str
    label: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "from_id": self.from_id,
            "to_id": self.to_id,
            "label": self.label,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CanvasEdge":
        if not isinstance(data, dict):
            return cls(id=str(uuid.uuid4()), from_id="", to_id="", label="")
        return cls(
            id=str(data.get("id") or uuid.uuid4()),
            from_id=str(data.get("from_id", "")),
            to_id=str(data.get("to_id", "")),
            label=str(data.get("label", "")),
        )


# ==============================================================================
# 3. Knowledge Graph & Visual Canvas Engine
# ==============================================================================

_NODE_TYPE_COLORS: Dict[str, str] = {
    "text": "#3b82f6",
    "chapter": "#2563eb",
    "folder": "#64748b",
    "research": "#0ea5e9",
    "note": "#06b6d4",
    "character": "#10b981",
    "location": "#f59e0b",
    "organization": "#8b5cf6",
    "reference": "#ec4899",
    "item": "#14b8a6",
    "concept": "#a855f7",
}


def _extract_snippet(text: str, start: int, end: int, radius: int = 55) -> str:
    """Returns a clean single-line context excerpt around [start:end]."""
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    snippet = " ".join(text[lo:hi].split())
    if lo > 0:
        snippet = "..." + snippet
    if hi < len(text):
        snippet = snippet + "..."
    return snippet


def _safe_json_for_script(obj: Any) -> str:
    """Serializes JSON safely for embedding inside HTML ``<script>`` tags."""
    # Escape HTML-significant characters to prevent </script> tag breakout (DOM XSS)
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


class KnowledgeGraphEngine:
    """
    Bidirectional Obsidian/Logseq-style Knowledge Graph & Persistent Visual Canvas engine
    operating across all non-trash project items (chapters, notes, characters, locations,
    organizations, and references).
    """

    def __init__(
        self,
        project: Any,
        ref_manager: Optional[Any] = None,
        entity_bible: Optional[Any] = None,
        auto_load_canvas: bool = True,
    ):
        self.project = project
        self.ref_manager = ref_manager
        self.entity_bible = entity_bible

        self.nodes: Dict[str, GraphNode] = {}
        self.edges: List[GraphEdge] = []
        self.unresolved_links: List[Dict[str, Any]] = []
        self._node_texts: Dict[str, str] = {}
        self._title_to_ids: Dict[str, List[str]] = {}
        self._backlink_records: Dict[str, List[Dict[str, Any]]] = {}

        # Persistent Visual Canvas state (<project>/canvas.json)
        self.canvas_nodes: Dict[str, CanvasNode] = {}
        self.canvas_edges: Dict[str, CanvasEdge] = {}

        self.rebuild()
        if auto_load_canvas and self.canvas_path and os.path.isfile(self.canvas_path):
            self.load_canvas()

    @property
    def canvas_path(self) -> Optional[str]:
        root = getattr(self.project, "root_dir", None)
        if root:
            return os.path.join(os.path.abspath(root), "canvas.json")
        return None

    # ------------------------------------------------------------------
    # Graph Construction
    # ------------------------------------------------------------------
    def _is_item_trashed(self, item_id: str, item: Any) -> bool:
        if getattr(item, "type", "") == "trash":
            return True
        if hasattr(self.project, "is_in_trash"):
            try:
                if self.project.is_in_trash(item_id):
                    return True
            except Exception as exc:
                log_suppressed(logger, f"project.is_in_trash({item_id!r}) failed; falling back to parent walk", exc)
        # Fallback traversal when using lightweight mock project objects
        items_map = getattr(self.project, "items", {}) or {}
        curr = item
        visited: Set[str] = {item_id}
        while curr is not None:
            if getattr(curr, "type", "") == "trash" or str(getattr(curr, "title", "")).strip().lower() == "trash":
                return True
            pid = getattr(curr, "parent_id", None)
            if not pid or pid in visited or pid not in items_map:
                break
            visited.add(pid)
            curr = items_map[pid]
        return False

    def _register_lookup(self, key: str, node_id: str) -> None:
        norm = (key or "").strip().lower()
        if not norm:
            return
        bucket = self._title_to_ids.setdefault(norm, [])
        if node_id not in bucket:
            bucket.append(node_id)

    def _resolve_target_id(self, target: str) -> Optional[str]:
        clean = (target or "").strip()
        if not clean:
            return None
        if clean in self.nodes:
            return clean
        if f"ref:{clean}" in self.nodes:
            return f"ref:{clean}"
        candidates = self._title_to_ids.get(clean.lower())
        if candidates:
            return candidates[0]
        return None

    def _collect_entity_bible_items(self) -> List[Any]:
        """Collects optional EntityBible profiles (characters, locations, organizations, etc.)."""
        bible = self.entity_bible
        if bible is None:
            root = getattr(self.project, "root_dir", None)
            if root:
                ent_path = os.path.join(root, "entities.json")
                if os.path.isfile(ent_path):
                    try:
                        with open(ent_path, "r", encoding="utf-8") as fh:
                            raw = json.load(fh)
                        if isinstance(raw, dict):
                            return list(raw.values())
                        if isinstance(raw, list):
                            return raw
                    except Exception as exc:
                        logger.warning("Failed reading entities.json for knowledge graph: %s", exc)
            return []
        entities = getattr(bible, "entities", None)
        if isinstance(entities, dict):
            return list(entities.values())
        if isinstance(entities, list):
            return entities
        return []

    def _collect_reference_items(self) -> List[Any]:
        """Collects project references from ref_manager or <project>/references.json."""
        mgr = self.ref_manager
        if mgr is not None:
            if hasattr(mgr, "all_items"):
                return list(mgr.all_items())
            refs = getattr(mgr, "references", None)
            if isinstance(refs, dict):
                return list(refs.values())
        ref_file = getattr(self.project, "references_file", None)
        if not ref_file:
            root = getattr(self.project, "root_dir", None)
            if root:
                ref_file = os.path.join(root, "references.json")
        if ref_file and os.path.isfile(ref_file) and os.path.getsize(ref_file) > 0:
            try:
                with open(ref_file, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                if isinstance(raw, dict):
                    return list(raw.values())
            except Exception as exc:
                logger.warning("Failed reading references.json for knowledge graph: %s", exc)
        return []

    def rebuild(self) -> None:
        """Rebuilds the complete bidirectional knowledge graph from the current project state."""
        self.nodes.clear()
        self.edges.clear()
        self.unresolved_links.clear()
        self._node_texts.clear()
        self._title_to_ids.clear()
        self._backlink_records.clear()

        # 1. Index all non-trash binder items (chapters, scenes, research/notes, characters, locations, organizations)
        items_map = getattr(self.project, "items", {}) or {}
        for item_id, item in items_map.items():
            if self._is_item_trashed(item_id, item):
                continue

            item_type = str(getattr(item, "type", "text") or "text").lower()
            title = str(getattr(item, "title", item_id) or item_id).strip()
            body_text = ""
            if hasattr(self.project, "get_text"):
                try:
                    body_text = self.project.get_text(item_id) or ""
                except Exception:
                    body_text = ""
            synopsis = str(getattr(item, "synopsis", "") or "")
            notes = str(getattr(item, "notes", "") or "")
            combined_parts = [p for p in (body_text, synopsis, notes) if p.strip()]
            combined_text = "\n\n".join(combined_parts)

            # Determine refined semantic node_type (e.g. folder with Chapter label -> chapter)
            label_low = str(getattr(item, "label", "") or "").strip().lower()
            node_type = item_type
            if item_type == "folder" and ("chapter" in label_low or title.lower().startswith("chapter")):
                node_type = "chapter"

            excerpt = " ".join(combined_text.split())[:160]
            node = GraphNode(
                id=str(item_id),
                title=title,
                node_type=node_type,
                aliases=[],
                word_count=len(body_text.split()),
                excerpt=excerpt,
            )
            self.nodes[node.id] = node
            self._node_texts[node.id] = combined_text
            self._register_lookup(title, node.id)
            self._register_lookup(node.id, node.id)

        # 2. Index EntityBible entries (characters, locations, organizations, items, concepts)
        for ent in self._collect_entity_bible_items():
            if isinstance(ent, dict):
                e_id = str(ent.get("id") or "")
                e_name = str(ent.get("name") or "").strip()
                e_type = str(ent.get("entity_type") or "concept").lower()
                e_aliases = [str(a).strip() for a in (ent.get("aliases") or []) if str(a).strip()]
                e_text = "\n\n".join(
                    p for p in (str(ent.get("short_description") or ""), str(ent.get("detailed_notes") or "")) if p.strip()
                )
            else:
                e_id = str(getattr(ent, "id", "") or "")
                e_name = str(getattr(ent, "name", "") or "").strip()
                e_type = str(getattr(ent, "entity_type", "concept") or "concept").lower()
                e_aliases = [str(a).strip() for a in (getattr(ent, "aliases", None) or []) if str(a).strip()]
                e_text = "\n\n".join(
                    p for p in (str(getattr(ent, "short_description", "") or ""), str(getattr(ent, "detailed_notes", "") or "")) if p.strip()
                )

            if not e_id or not e_name:
                continue
            if e_id in self.nodes:
                # Merge aliases if node already registered
                for a in e_aliases:
                    if a not in self.nodes[e_id].aliases:
                        self.nodes[e_id].aliases.append(a)
                    self._register_lookup(a, e_id)
                continue

            node = GraphNode(
                id=e_id,
                title=e_name,
                node_type=e_type,
                aliases=e_aliases,
                word_count=len(e_text.split()),
                excerpt=" ".join(e_text.split())[:160],
            )
            self.nodes[e_id] = node
            self._node_texts[e_id] = e_text
            self._register_lookup(e_name, e_id)
            self._register_lookup(e_id, e_id)
            for a in e_aliases:
                self._register_lookup(a, e_id)

        # 3. Index References (from ReferenceManager or project references.json)
        for ref in self._collect_reference_items():
            if isinstance(ref, dict):
                citekey = str(ref.get("citekey") or "").strip()
                ref_title = str(ref.get("title") or citekey).strip()
                ref_notes = "\n\n".join(
                    p for p in (str(ref.get("abstract") or ""), str(ref.get("notes") or "")) if p.strip()
                )
            else:
                citekey = str(getattr(ref, "citekey", "") or "").strip()
                ref_title = str(getattr(ref, "title", "") or citekey).strip()
                ref_notes = "\n\n".join(
                    p for p in (str(getattr(ref, "abstract", "") or ""), str(getattr(ref, "notes", "") or "")) if p.strip()
                )
            if not citekey:
                continue
            ref_node_id = f"ref:{citekey}"
            if ref_node_id in self.nodes:
                continue
            aliases = [citekey] if ref_title.lower() != citekey.lower() else []
            node = GraphNode(
                id=ref_node_id,
                title=ref_title or citekey,
                node_type="reference",
                aliases=aliases,
                word_count=len(ref_notes.split()),
                excerpt=" ".join(ref_notes.split())[:160],
            )
            self.nodes[ref_node_id] = node
            self._node_texts[ref_node_id] = ref_notes
            self._register_lookup(citekey, ref_node_id)
            self._register_lookup(ref_title, ref_node_id)
            self._register_lookup(ref_node_id, ref_node_id)

        # 4. Extract bidirectional edges (wikilinks + Pandoc citations to indexed references)
        seen_edge_pairs: Set[Tuple[str, str, str]] = set()
        for src_id, text in self._node_texts.items():
            if not text:
                continue
            src_node = self.nodes[src_id]

            # 4a. Wikilinks [[Target]] and [[Target|Alias]]
            for wl in parse_wikilinks(text):
                tgt_id = self._resolve_target_id(wl.target)
                if tgt_id is None:
                    self.unresolved_links.append(
                        {
                            "source_id": src_id,
                            "source_title": src_node.title,
                            "target": wl.target,
                            "alias": wl.alias,
                            "context": _extract_snippet(text, wl.start, wl.end),
                        }
                    )
                    continue
                if tgt_id == src_id:
                    continue

                edge_key = (src_id, tgt_id, "wikilink")
                if edge_key not in seen_edge_pairs:
                    seen_edge_pairs.add(edge_key)
                    self.edges.append(
                        GraphEdge(
                            source_id=src_id,
                            target_id=tgt_id,
                            edge_type="wikilink",
                            alias=wl.alias or "",
                            label=wl.alias or "",
                        )
                    )
                    if tgt_id not in src_node.outgoing_ids:
                        src_node.outgoing_ids.append(tgt_id)
                    if src_id not in self.nodes[tgt_id].incoming_ids:
                        self.nodes[tgt_id].incoming_ids.append(src_id)

                line_no = text.count("\n", 0, wl.start) + 1
                self._backlink_records.setdefault(tgt_id, []).append(
                    {
                        "source_id": src_id,
                        "source_title": src_node.title,
                        "source_type": src_node.node_type,
                        "target_id": tgt_id,
                        "alias": wl.alias,
                        "raw": wl.raw,
                        "edge_type": "wikilink",
                        "line": line_no,
                        "context": _extract_snippet(text, wl.start, wl.end),
                    }
                )

            # 4b. Citations [@citekey] connecting documents to reference nodes
            masked = _mask_code_regions(text)
            for bm in _PANDOC_BRACKET_CITE_RE.finditer(masked):
                inner = text[bm.start(1):bm.end(1)]
                for km in _PANDOC_CITE_KEY_RE.finditer(inner):
                    ck = km.group(1)
                    ref_id = f"ref:{ck}"
                    if ref_id not in self.nodes or ref_id == src_id:
                        continue
                    edge_key = (src_id, ref_id, "citation")
                    if edge_key not in seen_edge_pairs:
                        seen_edge_pairs.add(edge_key)
                        self.edges.append(
                            GraphEdge(
                                source_id=src_id,
                                target_id=ref_id,
                                edge_type="citation",
                                label=f"@{ck}",
                            )
                        )
                        if ref_id not in src_node.outgoing_ids:
                            src_node.outgoing_ids.append(ref_id)
                        if src_id not in self.nodes[ref_id].incoming_ids:
                            self.nodes[ref_id].incoming_ids.append(src_id)
                    line_no = text.count("\n", 0, bm.start()) + 1
                    self._backlink_records.setdefault(ref_id, []).append(
                        {
                            "source_id": src_id,
                            "source_title": src_node.title,
                            "source_type": src_node.node_type,
                            "target_id": ref_id,
                            "alias": None,
                            "raw": f"[@{ck}]",
                            "edge_type": "citation",
                            "line": line_no,
                            "context": _extract_snippet(text, bm.start(), bm.end()),
                        }
                    )

    # ------------------------------------------------------------------
    # Query API: Outgoing, Backlinks & Unlinked Mentions
    # ------------------------------------------------------------------
    def get_outgoing_links(self, item_id: str) -> List[Dict[str, Any]]:
        """Returns all resolved outgoing link targets from ``item_id``."""
        node = self.nodes.get(item_id)
        if not node:
            return []
        result = []
        for edge in self.edges:
            if edge.source_id == item_id and edge.target_id in self.nodes:
                tgt = self.nodes[edge.target_id]
                result.append(
                    {
                        "target_id": tgt.id,
                        "target_title": tgt.title,
                        "target_type": tgt.node_type,
                        "edge_type": edge.edge_type,
                        "alias": edge.alias,
                    }
                )
        return result

    def get_backlinks(self, item_id: str) -> List[Dict[str, Any]]:
        """Returns all backlinks pointing TO ``item_id`` across non-trash project documents."""
        if item_id not in self.nodes and f"ref:{item_id}" in self.nodes:
            item_id = f"ref:{item_id}"
        return list(self._backlink_records.get(item_id, []))

    def get_unlinked_mentions(self, item_id: str, min_term_length: int = 2) -> List[Dict[str, Any]]:
        """
        Finds case-insensitive whole-word occurrences where ``item_id``'s title (or alias)
        appears in another non-trash document WITHOUT being wrapped in ``[[...]]``
        (and outside code blocks).
        """
        if item_id not in self.nodes and f"ref:{item_id}" in self.nodes:
            item_id = f"ref:{item_id}"
        target_node = self.nodes.get(item_id)
        if not target_node:
            return []

        raw_terms = [target_node.title] + list(target_node.aliases)
        seen_low: Set[str] = set()
        terms: List[str] = []
        for term in sorted((t.strip() for t in raw_terms if t and t.strip()), key=len, reverse=True):
            if len(term) < min_term_length:
                continue
            low = term.lower()
            if low not in seen_low:
                seen_low.add(low)
                terms.append(term)

        if not terms:
            return []

        pattern = re.compile(
            r"(?<!\w)(?:" + "|".join(re.escape(t) for t in terms) + r")(?!\w)",
            re.IGNORECASE,
        )

        mentions: List[Dict[str, Any]] = []
        for src_id, text in self._node_texts.items():
            if src_id == item_id or not text:
                continue
            masked = _mask_wikilinks_and_code(text)
            matches = list(pattern.finditer(masked))
            if not matches:
                continue
            src_node = self.nodes[src_id]
            for m in matches:
                line_no = text.count("\n", 0, m.start()) + 1
                mentions.append(
                    {
                        "source_id": src_id,
                        "source_title": src_node.title,
                        "source_type": src_node.node_type,
                        "target_id": item_id,
                        "target_title": target_node.title,
                        "matched_text": text[m.start():m.end()],
                        "start": m.start(),
                        "end": m.end(),
                        "line": line_no,
                        "context": _extract_snippet(text, m.start(), m.end()),
                    }
                )
        return mentions

    # ------------------------------------------------------------------
    # Deterministic Force / Radial Layout
    # ------------------------------------------------------------------
    def compute_graph_layout(
        self,
        width: float = 900.0,
        height: float = 640.0,
        iterations: int = 80,
        margin: float = 64.0,
    ) -> Dict[str, Tuple[float, float]]:
        """
        Computes a 100% deterministic force-directed layout (Fruchterman-Reingold initialized
        on a deterministic golden-angle radial ring sorted by node ID).
        """
        # Deterministic sort order guarantees reproducible coordinates without random seeds
        node_ids = sorted(self.nodes.keys())
        n = len(node_ids)
        if n == 0:
            return {}
        if n == 1:
            return {node_ids[0]: (round(width / 2.0, 2), round(height / 2.0, 2))}

        cx, cy = width / 2.0, height / 2.0
        usable_w = max(80.0, width - 2.0 * margin)
        usable_h = max(80.0, height - 2.0 * margin)
        radius = min(usable_w, usable_h) * 0.38

        # Deterministic radial initialization grouped by degree (high-degree closer to center)
        degrees = {
            nid: len(self.nodes[nid].outgoing_ids) + len(self.nodes[nid].incoming_ids)
            for nid in node_ids
        }
        max_deg = max(degrees.values()) if degrees else 0

        pos: Dict[str, List[float]] = {}
        for idx, nid in enumerate(node_ids):
            angle = (2.0 * math.pi * idx) / n
            ring_scale = 0.55 if (max_deg > 0 and degrees[nid] >= max(2, max_deg * 0.7)) else 1.0
            pos[nid] = [
                cx + radius * ring_scale * math.cos(angle),
                cy + radius * ring_scale * math.sin(angle),
            ]

        # Unique undirected edges for spring attraction
        undirected_edges: List[Tuple[str, str]] = []
        seen_undir: Set[Tuple[str, str]] = set()
        for e in self.edges:
            if e.source_id in pos and e.target_id in pos and e.source_id != e.target_id:
                pair = (e.source_id, e.target_id) if e.source_id < e.target_id else (e.target_id, e.source_id)
                if pair not in seen_undir:
                    seen_undir.add(pair)
                    undirected_edges.append(pair)

        # Fruchterman-Reingold iterations
        area = usable_w * usable_h
        k = max(24.0, math.sqrt(area / max(1, n)) * 0.75)
        t_start = min(usable_w, usable_h) * 0.18

        for step in range(max(1, iterations)):
            disp: Dict[str, List[float]] = {nid: [0.0, 0.0] for nid in node_ids}

            # Repulsive forces between all pairs
            for i in range(n):
                u = node_ids[i]
                ux, uy = pos[u]
                for j in range(i + 1, n):
                    v = node_ids[j]
                    dx = ux - pos[v][0]
                    dy = uy - pos[v][1]
                    dist = math.hypot(dx, dy)
                    if dist < 1e-4:
                        # Deterministic tie-breaker offset
                        dx = 0.5 * math.cos(i + j + 1)
                        dy = 0.5 * math.sin(i + j + 1)
                        dist = math.hypot(dx, dy) or 1.0
                    force = (k * k) / dist
                    fx = (dx / dist) * force
                    fy = (dy / dist) * force
                    disp[u][0] += fx
                    disp[u][1] += fy
                    disp[v][0] -= fx
                    disp[v][1] -= fy

            # Attractive forces along edges
            for u, v in undirected_edges:
                dx = pos[u][0] - pos[v][0]
                dy = pos[u][1] - pos[v][1]
                dist = math.hypot(dx, dy) or 1e-4
                force = (dist * dist) / k
                fx = (dx / dist) * force
                fy = (dy / dist) * force
                disp[u][0] -= fx
                disp[u][1] -= fy
                disp[v][0] += fx
                disp[v][1] += fy

            # Gentle gravity toward center to keep disconnected components tidy
            for nid in node_ids:
                disp[nid][0] += (cx - pos[nid][0]) * 0.08
                disp[nid][1] += (cy - pos[nid][1]) * 0.08

            # Linear cooling schedule
            temp = t_start * (1.0 - step / float(max(1, iterations)))
            for nid in node_ids:
                dx, dy = disp[nid]
                dlen = math.hypot(dx, dy)
                if dlen > 1e-6:
                    scale = min(dlen, temp) / dlen
                    pos[nid][0] += dx * scale
                    pos[nid][1] += dy * scale

        # Normalize final positions smoothly into [margin, width-margin] x [margin, height-margin]
        xs = [p[0] for p in pos.values()]
        ys = [p[1] for p in pos.values()]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span_x = max_x - min_x
        span_y = max_y - min_y

        layout: Dict[str, Tuple[float, float]] = {}
        for nid in node_ids:
            px, py = pos[nid]
            nx = cx if span_x < 1e-6 else (margin + ((px - min_x) / span_x) * usable_w)
            ny = cy if span_y < 1e-6 else (margin + ((py - min_y) / span_y) * usable_h)
            layout[nid] = (round(nx, 2), round(ny, 2))
        return layout

    # ------------------------------------------------------------------
    # Offline Interactive HTML5 / SVG Knowledge Graph View
    # ------------------------------------------------------------------
    def render_graph_html(
        self,
        dark: bool = True,
        width: int = 960,
        height: int = 640,
        title: Optional[str] = None,
    ) -> str:
        """
        Renders a 100% offline, self-contained interactive HTML/SVG Knowledge Graph View
        with pan/zoom, search filter, hover neighborhood highlight, and backlink/mention inspector.
        Zero external CDN dependencies.
        """
        layout = self.compute_graph_layout(width=float(width), height=float(height))
        graph_title = title or f"{getattr(self.project, 'title', 'Project')} — Knowledge Graph"

        if dark:
            bg_page = "#0b1120"
            bg_panel = "#1e293b"
            bg_svg = "#0f172a"
            fg_text = "#f8fafc"
            fg_muted = "#94a3b8"
            border_col = "#334155"
            edge_col = "#475569"
            edge_hi = "#38bdf8"
        else:
            bg_page = "#f8fafc"
            bg_panel = "#ffffff"
            bg_svg = "#f1f5f9"
            fg_text = "#0f172a"
            fg_muted = "#475569"
            border_col = "#cbd5e1"
            edge_col = "#94a3b8"
            edge_hi = "#0284c7"

        # Precompute interactive payload
        node_payload: List[Dict[str, Any]] = []
        svg_edges: List[str] = []
        svg_nodes: List[str] = []

        for e in self.edges:
            if e.source_id not in layout or e.target_id not in layout:
                continue
            x1, y1 = layout[e.source_id]
            x2, y2 = layout[e.target_id]
            dash = ' stroke-dasharray="5,4"' if e.edge_type == "citation" else ""
            svg_edges.append(
                f'<line class="kg-edge" data-src="{html.escape(e.source_id)}" data-tgt="{html.escape(e.target_id)}" '
                f'x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
                f'stroke="{edge_col}" stroke-width="1.6" stroke-opacity="0.72" marker-end="url(#kg-arrow)"{dash}/>'
            )

        for nid in sorted(self.nodes.keys()):
            node = self.nodes[nid]
            nx, ny = layout.get(nid, (width / 2.0, height / 2.0))
            deg = len(node.outgoing_ids) + len(node.incoming_ids)
            radius = min(22.0, 9.0 + deg * 2.2)
            color = _NODE_TYPE_COLORS.get(node.node_type, "#3b82f6")
            short_lbl = node.title if len(node.title) <= 22 else node.title[:20] + "…"
            svg_nodes.append(
                f'<g class="kg-node" data-id="{html.escape(nid)}" data-type="{html.escape(node.node_type)}" '
                f'data-title="{html.escape(node.title.lower())}" transform="translate({nx:.1f},{ny:.1f})" style="cursor:pointer;">'
                f'<circle r="{radius:.1f}" fill="{color}" stroke="{bg_panel}" stroke-width="2.2">'
                f'<title>{html.escape(node.title)} ({html.escape(node.node_type)})</title></circle>'
                f'<text y="{radius + 14:.1f}" text-anchor="middle" font-size="11" fill="{fg_text}">'
                f'{html.escape(short_lbl)}</text></g>'
            )
            node_payload.append(
                {
                    "id": nid,
                    "title": node.title,
                    "node_type": node.node_type,
                    "word_count": node.word_count,
                    "excerpt": node.excerpt,
                    "outgoing": [
                        {"id": oid, "title": self.nodes[oid].title}
                        for oid in node.outgoing_ids
                        if oid in self.nodes
                    ],
                    "backlinks": [
                        {"source_id": bl["source_id"], "source_title": bl["source_title"], "context": bl["context"]}
                        for bl in self.get_backlinks(nid)
                    ],
                    "unlinked_mentions": [
                        {"source_id": m["source_id"], "source_title": m["source_title"], "context": m["context"]}
                        for m in self.get_unlinked_mentions(nid)[:12]
                    ],
                }
            )

        legend_items = "".join(
            f'<span style="display:inline-flex;align-items:center;gap:5px;margin-right:10px;font-size:11px;color:{fg_muted};">'
            f'<span style="width:9px;height:9px;border-radius:50%;background:{col};display:inline-block;"></span>'
            f'{html.escape(ntype.capitalize())}</span>'
            for ntype, col in (
                ("chapter", _NODE_TYPE_COLORS["chapter"]),
                ("text", _NODE_TYPE_COLORS["text"]),
                ("research", _NODE_TYPE_COLORS["research"]),
                ("character", _NODE_TYPE_COLORS["character"]),
                ("location", _NODE_TYPE_COLORS["location"]),
                ("organization", _NODE_TYPE_COLORS["organization"]),
                ("reference", _NODE_TYPE_COLORS["reference"]),
            )
        )

        nodes_json = _safe_json_for_script({n["id"]: n for n in node_payload})

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>{html.escape(graph_title)}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: {bg_page}; color: {fg_text}; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; display: flex; flex-direction: column; height: 100vh; }}
  .topbar {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 16px; background: {bg_panel}; border-bottom: 1px solid {border_col}; }}
  .topbar h1 {{ margin: 0; font-size: 15px; font-weight: 700; }}
  .controls {{ display: flex; align-items: center; gap: 8px; }}
  .controls input {{ background: {bg_svg}; color: {fg_text}; border: 1px solid {border_col}; border-radius: 6px; padding: 5px 10px; font-size: 12px; width: 210px; }}
  .controls button {{ background: {bg_svg}; color: {fg_text}; border: 1px solid {border_col}; border-radius: 6px; padding: 5px 10px; font-size: 12px; cursor: pointer; }}
  .main {{ display: flex; flex: 1; min-height: 0; }}
  .canvas-wrap {{ flex: 1; position: relative; overflow: hidden; background: {bg_svg}; }}
  .inspector {{ width: 310px; background: {bg_panel}; border-left: 1px solid {border_col}; padding: 14px; overflow-y: auto; font-size: 12px; }}
  .inspector h2 {{ margin: 0 0 6px 0; font-size: 14px; }}
  .badge {{ display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 10px; font-weight: 700; background: {bg_svg}; border: 1px solid {border_col}; color: {fg_muted}; text-transform: uppercase; }}
  .section-hdr {{ margin: 12px 0 6px 0; font-size: 11px; font-weight: 700; color: {fg_muted}; text-transform: uppercase; letter-spacing: 0.04em; }}
  .ref-item {{ padding: 6px 8px; margin-bottom: 5px; border-radius: 6px; background: {bg_svg}; border: 1px solid {border_col}; }}
  .ref-item .ctx {{ color: {fg_muted}; font-size: 11px; margin-top: 3px; }}
  .legend {{ padding: 6px 16px; background: {bg_panel}; border-top: 1px solid {border_col}; display: flex; flex-wrap: wrap; align-items: center; }}
  .kg-node.dimmed {{ opacity: 0.18; }}
  .kg-edge.dimmed {{ opacity: 0.08; }}
  .kg-edge.highlighted {{ stroke: {edge_hi}; stroke-width: 2.5; stroke-opacity: 0.95; }}
</style>
</head>
<body>
  <div class="topbar">
    <h1>{html.escape(graph_title)} ({len(self.nodes)} nodes · {len(self.edges)} links)</h1>
    <div class="controls">
      <input id="kg-search" type="search" placeholder="Filter nodes by title..."/>
      <button id="kg-zoom-in" title="Zoom In">+</button>
      <button id="kg-zoom-out" title="Zoom Out">-</button>
      <button id="kg-reset" title="Reset View">Reset</button>
    </div>
  </div>
  <div class="main">
    <div class="canvas-wrap">
      <svg id="kg-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="100%" height="100%">
        <defs>
          <marker id="kg-arrow" viewBox="0 0 10 10" refX="18" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="{edge_col}"/>
          </marker>
        </defs>
        <g id="kg-viewport">
          <g id="kg-edges">{"".join(svg_edges)}</g>
          <g id="kg-nodes">{"".join(svg_nodes)}</g>
        </g>
      </svg>
    </div>
    <aside class="inspector" id="kg-inspector">
      <h2>Knowledge Graph Inspector</h2>
      <p style="color:{fg_muted};">Click any node to inspect outgoing links, bidirectional backlinks, and unlinked mentions.</p>
    </aside>
  </div>
  <div class="legend">{legend_items}</div>
<script>
(function() {{
  const NODES = {nodes_json};
  const vp = document.getElementById("kg-viewport");
  const svg = document.getElementById("kg-svg");
  const inspector = document.getElementById("kg-inspector");
  const search = document.getElementById("kg-search");
  let scale = 1.0, tx = 0, ty = 0, panning = false, sx = 0, sy = 0;

  function applyTransform() {{
    vp.setAttribute("transform", "translate(" + tx + "," + ty + ") scale(" + scale + ")");
  }}
  function esc(s) {{
    return String(s || "").replace(/[&<>\"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}}[c]));
  }}
  function selectNode(id) {{
    const n = NODES[id];
    if (!n) return;
    const neighbors = new Set([id]);
    document.querySelectorAll(".kg-edge").forEach(e => {{
      const s = e.getAttribute("data-src"), t = e.getAttribute("data-tgt");
      if (s === id || t === id) {{
        neighbors.add(s); neighbors.add(t);
        e.classList.add("highlighted"); e.classList.remove("dimmed");
      }} else {{
        e.classList.remove("highlighted"); e.classList.add("dimmed");
      }}
    }});
    document.querySelectorAll(".kg-node").forEach(el => {{
      const nid = el.getAttribute("data-id");
      if (neighbors.has(nid)) el.classList.remove("dimmed");
      else el.classList.add("dimmed");
    }});
    let h = "<h2>" + esc(n.title) + "</h2>";
    h += '<span class="badge">' + esc(n.node_type) + '</span> <span style="color:{fg_muted};margin-left:6px;">' + n.word_count + ' words</span>';
    if (n.excerpt) h += '<p style="color:{fg_muted};line-height:1.45;">' + esc(n.excerpt) + '</p>';
    h += '<div class="section-hdr">Outgoing Links (' + n.outgoing.length + ')</div>';
    h += n.outgoing.length ? n.outgoing.map(o => '<div class="ref-item">' + esc(o.title) + '</div>').join("") : '<div style="color:{fg_muted};">None</div>';
    h += '<div class="section-hdr">Backlinks (' + n.backlinks.length + ')</div>';
    h += n.backlinks.length ? n.backlinks.map(b => '<div class="ref-item"><strong>' + esc(b.source_title) + '</strong><div class="ctx">' + esc(b.context) + '</div></div>').join("") : '<div style="color:{fg_muted};">None</div>';
    h += '<div class="section-hdr">Unlinked Mentions (' + n.unlinked_mentions.length + ')</div>';
    h += n.unlinked_mentions.length ? n.unlinked_mentions.map(m => '<div class="ref-item"><strong>' + esc(m.source_title) + '</strong><div class="ctx">' + esc(m.context) + '</div></div>').join("") : '<div style="color:{fg_muted};">None</div>';
    inspector.innerHTML = h;
  }}

  document.querySelectorAll(".kg-node").forEach(el => {{
    el.addEventListener("click", ev => {{ ev.stopPropagation(); selectNode(el.getAttribute("data-id")); }});
  }});
  svg.addEventListener("click", () => {{
    document.querySelectorAll(".kg-node, .kg-edge").forEach(el => {{ el.classList.remove("dimmed"); el.classList.remove("highlighted"); }});
  }});
  svg.addEventListener("mousedown", ev => {{ panning = true; sx = ev.clientX - tx; sy = ev.clientY - ty; }});
  window.addEventListener("mousemove", ev => {{ if (!panning) return; tx = ev.clientX - sx; ty = ev.clientY - sy; applyTransform(); }});
  window.addEventListener("mouseup", () => {{ panning = false; }});
  document.getElementById("kg-zoom-in").onclick = () => {{ scale = Math.min(3.5, scale * 1.2); applyTransform(); }};
  document.getElementById("kg-zoom-out").onclick = () => {{ scale = Math.max(0.35, scale / 1.2); applyTransform(); }};
  document.getElementById("kg-reset").onclick = () => {{ scale = 1.0; tx = 0; ty = 0; applyTransform(); search.value = ""; document.querySelectorAll(".kg-node, .kg-edge").forEach(el => el.classList.remove("dimmed", "highlighted")); }};
  search.addEventListener("input", () => {{
    const q = search.value.trim().toLowerCase();
    document.querySelectorAll(".kg-node").forEach(el => {{
      const hit = !q || (el.getAttribute("data-title") || "").includes(q);
      el.classList.toggle("dimmed", !hit);
    }});
  }});
}})();
</script>
</body>
</html>
"""

    # ------------------------------------------------------------------
    # Persistent Visual Canvas (<project>/canvas.json)
    # ------------------------------------------------------------------
    def add_canvas_node(
        self,
        title: str,
        node_type: str = "text",
        text: str = "",
        linked_item_id: Optional[str] = None,
        x: float = 0.0,
        y: float = 0.0,
        width: float = 240.0,
        height: float = 140.0,
        color: Optional[str] = None,
        node_id: Optional[str] = None,
    ) -> CanvasNode:
        cid = node_id or f"cn_{uuid.uuid4().hex[:10]}"
        resolved_color = color or _NODE_TYPE_COLORS.get(node_type.lower(), "#3b82f6")
        node = CanvasNode(
            id=cid,
            title=title,
            node_type=node_type,
            text=text,
            linked_item_id=linked_item_id,
            x=x,
            y=y,
            width=width,
            height=height,
            color=resolved_color,
        )
        self.canvas_nodes[cid] = node
        return node

    def update_canvas_node(self, node_id: str, **kwargs: Any) -> Optional[CanvasNode]:
        node = self.canvas_nodes.get(node_id)
        if not node:
            return None
        for k, v in kwargs.items():
            if hasattr(node, k):
                setattr(node, k, v)
        return node

    def remove_canvas_node(self, node_id: str) -> bool:
        if node_id not in self.canvas_nodes:
            return False
        del self.canvas_nodes[node_id]
        to_del = [
            eid for eid, edge in self.canvas_edges.items()
            if edge.from_id == node_id or edge.to_id == node_id
        ]
        for eid in to_del:
            del self.canvas_edges[eid]
        return True

    def add_canvas_edge(
        self,
        from_id: str,
        to_id: str,
        label: str = "",
        edge_id: Optional[str] = None,
    ) -> CanvasEdge:
        if from_id not in self.canvas_nodes or to_id not in self.canvas_nodes:
            raise KeyError(f"Canvas edge endpoints must exist: {from_id!r} -> {to_id!r}")
        eid = edge_id or f"ce_{uuid.uuid4().hex[:10]}"
        edge = CanvasEdge(id=eid, from_id=from_id, to_id=to_id, label=label)
        self.canvas_edges[eid] = edge
        return edge

    def remove_canvas_edge(self, edge_id: str) -> bool:
        if edge_id in self.canvas_edges:
            del self.canvas_edges[edge_id]
            return True
        return False

    def populate_canvas_from_graph(self) -> None:
        """Populates visual canvas cards and edges automatically from the project knowledge graph."""
        layout = self.compute_graph_layout(width=1200.0, height=800.0)
        for nid, node in self.nodes.items():
            if nid in self.canvas_nodes:
                continue
            gx, gy = layout.get(nid, (100.0, 100.0))
            self.add_canvas_node(
                title=node.title,
                node_type=node.node_type,
                text=node.excerpt,
                linked_item_id=nid,
                x=gx - 110.0,
                y=gy - 60.0,
                width=220.0,
                height=120.0,
                node_id=nid,
            )
        for edge in self.edges:
            if edge.source_id in self.canvas_nodes and edge.target_id in self.canvas_nodes:
                eid = f"ce_{edge.source_id}_{edge.target_id}"
                if eid not in self.canvas_edges:
                    self.add_canvas_edge(edge.source_id, edge.target_id, label=edge.label, edge_id=eid)

    def save_canvas(self, filepath: Optional[str] = None) -> str:
        """Atomically saves Visual Canvas nodes & edges to ``<project>/canvas.json``."""
        target = filepath or self.canvas_path
        if not target:
            raise ValueError("No canvas filepath or project root_dir configured.")
        payload = {
            "schema_version": 1,
            "nodes": [n.to_dict() for n in self.canvas_nodes.values()],
            "edges": [e.to_dict() for e in self.canvas_edges.values()],
        }
        atomic_write(target, json.dumps(payload, indent=2, ensure_ascii=False))
        return target

    def load_canvas(self, filepath: Optional[str] = None) -> Tuple[List[CanvasNode], List[CanvasEdge]]:
        """Loads Visual Canvas state from ``<project>/canvas.json`` safely."""
        target = filepath or self.canvas_path
        self.canvas_nodes.clear()
        self.canvas_edges.clear()
        if not target or not os.path.isfile(target):
            return [], []
        try:
            with open(target, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.warning("Failed to load canvas from %s: %s", target, exc)
            return [], []

        if not isinstance(data, dict):
            return [], []

        for raw_n in data.get("nodes", []) or []:
            if isinstance(raw_n, dict):
                node = CanvasNode.from_dict(raw_n)
                self.canvas_nodes[node.id] = node
        for raw_e in data.get("edges", []) or []:
            if isinstance(raw_e, dict):
                edge = CanvasEdge.from_dict(raw_e)
                if edge.from_id in self.canvas_nodes and edge.to_id in self.canvas_nodes:
                    self.canvas_edges[edge.id] = edge

        return list(self.canvas_nodes.values()), list(self.canvas_edges.values())

    @staticmethod
    def _wrap_svg_text(text: str, max_chars: int = 30, max_lines: int = 4) -> List[str]:
        words = (text or "").split()
        if not words:
            return []
        lines: List[str] = []
        current = ""
        for w in words:
            candidate = f"{current} {w}".strip()
            if len(candidate) <= max_chars:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = w[:max_chars]
                if len(lines) >= max_lines:
                    break
        if current and len(lines) < max_lines:
            lines.append(current)
        if len(lines) == max_lines and len(" ".join(words)) > sum(len(l) for l in lines) + max_lines:
            lines[-1] = lines[-1][: max(1, max_chars - 1)] + "…"
        return lines

    def render_canvas_svg(self, dark: bool = True, padding: float = 60.0) -> str:
        """Renders the Visual Canvas cards and labeled bezier connectors as standalone vector SVG."""
        bg_col = "#0f172a" if dark else "#f8fafc"
        card_bg = "#1e293b" if dark else "#ffffff"
        text_col = "#e2e8f0" if dark else "#1e293b"
        muted_col = "#94a3b8" if dark else "#64748b"
        grid_col = "#1e293b" if dark else "#e2e8f0"
        edge_col = "#64748b" if dark else "#475569"

        if not self.canvas_nodes:
            return (
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 480" width="800" height="480" '
                f'style="background:{bg_col};font-family:sans-serif;">'
                f'<text x="400" y="240" text-anchor="middle" font-size="14" fill="{muted_col}">'
                f'Visual Canvas is empty — add cards or populate from Knowledge Graph.</text></svg>'
            )

        min_x = min(n.x for n in self.canvas_nodes.values()) - padding
        min_y = min(n.y for n in self.canvas_nodes.values()) - padding
        max_x = max(n.x + n.width for n in self.canvas_nodes.values()) + padding
        max_y = max(n.y + n.height for n in self.canvas_nodes.values()) + padding
        vw = max(400.0, max_x - min_x)
        vh = max(300.0, max_y - min_y)

        parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{min_x:.1f} {min_y:.1f} {vw:.1f} {vh:.1f}" '
            f'width="{vw:.0f}" height="{vh:.0f}" '
            f'style="background:{bg_col};font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,sans-serif;">',
            "<defs>",
            f'<pattern id="canvas-grid" width="24" height="24" patternUnits="userSpaceOnUse">'
            f'<circle cx="1" cy="1" r="1" fill="{grid_col}"/></pattern>',
            f'<marker id="canvas-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
            f'<path d="M 0 1 L 10 5 L 0 9 z" fill="{edge_col}"/></marker>',
            "</defs>",
            f'<rect x="{min_x:.1f}" y="{min_y:.1f}" width="{vw:.1f}" height="{vh:.1f}" fill="url(#canvas-grid)"/>',
        ]

        # Render edges first (underneath cards)
        for edge in self.canvas_edges.values():
            src = self.canvas_nodes.get(edge.from_id)
            tgt = self.canvas_nodes.get(edge.to_id)
            if not src or not tgt:
                continue
            sx = src.x + src.width / 2.0
            sy = src.y + src.height / 2.0
            tx = tgt.x + tgt.width / 2.0
            ty = tgt.y + tgt.height / 2.0

            # Anchor on the card edge facing the target so Bézier curves enter/exit cleanly without crossing cards
            dx = tx - sx
            dy = ty - sy
            if abs(dx) >= abs(dy):
                x1 = src.x + src.width if dx >= 0 else src.x
                y1 = sy
                x2 = tgt.x if dx >= 0 else tgt.x + tgt.width
                y2 = ty
                cx1 = x1 + (x2 - x1) * 0.45
                cy1 = y1
                cx2 = x2 - (x2 - x1) * 0.45
                cy2 = y2
            else:
                x1 = sx
                y1 = src.y + src.height if dy >= 0 else src.y
                x2 = tx
                y2 = tgt.y if dy >= 0 else tgt.y + tgt.height
                cx1 = x1
                cy1 = y1 + (y2 - y1) * 0.45
                cx2 = x2
                cy2 = y2 - (y2 - y1) * 0.45

            parts.append(
                f'<path d="M {x1:.1f} {y1:.1f} C {cx1:.1f} {cy1:.1f}, {cx2:.1f} {cy2:.1f}, {x2:.1f} {y2:.1f}" '
                f'fill="none" stroke="{edge_col}" stroke-width="2" marker-end="url(#canvas-arrow)"/>'
            )
            if edge.label:
                mx = (x1 + x2) / 2.0
                my = (y1 + y2) / 2.0 - 6.0
                lbl = html.escape(edge.label[:36])
                pill_w = max(36.0, len(edge.label[:36]) * 6.5 + 14.0)
                parts.append(
                    f'<rect x="{mx - pill_w/2:.1f}" y="{my - 12:.1f}" width="{pill_w:.1f}" height="18" '
                    f'rx="9" fill="{card_bg}" stroke="{edge_col}" stroke-width="1"/>'
                    f'<text x="{mx:.1f}" y="{my + 1:.1f}" text-anchor="middle" font-size="10" fill="{text_col}">{lbl}</text>'
                )

        # Render canvas cards
        for node in self.canvas_nodes.values():
            header_h = 30.0
            parts.append(
                f'<g class="canvas-node" data-id="{html.escape(node.id)}">'
                f'<rect x="{node.x:.1f}" y="{node.y:.1f}" width="{node.width:.1f}" height="{node.height:.1f}" '
                f'rx="10" fill="{card_bg}" stroke="{html.escape(node.color)}" stroke-width="2"/>'
                f'<rect x="{node.x:.1f}" y="{node.y:.1f}" width="{node.width:.1f}" height="{header_h:.1f}" '
                f'rx="8" fill="{html.escape(node.color)}" fill-opacity="0.22"/>'
                f'<text x="{node.x + 12:.1f}" y="{node.y + 20:.1f}" font-size="12" font-weight="700" fill="{text_col}">'
                f'{html.escape(node.title[:28])}</text>'
            )
            max_chars = max(14, int((node.width - 24) / 6.5))
            max_lines = max(1, int((node.height - header_h - 24) / 16))
            wrapped = self._wrap_svg_text(node.text, max_chars=max_chars, max_lines=max_lines)
            for li, line in enumerate(wrapped):
                ly = node.y + header_h + 18.0 + li * 16.0
                parts.append(
                    f'<text x="{node.x + 12:.1f}" y="{ly:.1f}" font-size="11" fill="{muted_col}">'
                    f'{html.escape(line)}</text>'
                )
            if node.linked_item_id:
                parts.append(
                    f'<text x="{node.x + node.width - 10:.1f}" y="{node.y + node.height - 8:.1f}" '
                    f'text-anchor="end" font-size="9" fill="{html.escape(node.color)}">'
                    f'[[{html.escape(node.linked_item_id[:18])}]]</text>'
                )
            parts.append("</g>")

        parts.append("</svg>")
        return "\n".join(parts)

    def render_canvas_html(self, dark: bool = True, title: Optional[str] = None) -> str:
        """Wraps the vector Visual Canvas SVG in a self-contained offline interactive HTML5 viewer."""
        svg = self.render_canvas_svg(dark=dark)
        page_title = title or f"{getattr(self.project, 'title', 'Project')} — Visual Canvas"
        bg = "#0b1120" if dark else "#f1f5f9"
        bar_bg = "#1e293b" if dark else "#ffffff"
        fg = "#f8fafc" if dark else "#0f172a"
        border = "#334155" if dark else "#cbd5e1"
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>{html.escape(page_title)}</title>
<style>
  body {{ margin:0; background:{bg}; color:{fg}; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; display:flex; flex-direction:column; height:100vh; }}
  .bar {{ display:flex; justify-content:space-between; align-items:center; padding:10px 16px; background:{bar_bg}; border-bottom:1px solid {border}; }}
  .bar h1 {{ margin:0; font-size:15px; }}
  .stage {{ flex:1; overflow:auto; display:flex; align-items:center; justify-content:center; padding:16px; }}
  .stage svg {{ max-width:100%; max-height:100%; border-radius:10px; border:1px solid {border}; }}
</style>
</head>
<body>
  <div class="bar">
    <h1>{html.escape(page_title)} ({len(self.canvas_nodes)} cards · {len(self.canvas_edges)} links)</h1>
    <span style="font-size:12px;opacity:0.75;">Offline Visual Canvas · Pure SVG</span>
  </div>
  <div class="stage">{svg}</div>
</body>
</html>
"""
