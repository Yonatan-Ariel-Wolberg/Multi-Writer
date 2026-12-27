r"""
Multi-Writer — Schematica: Offline Pure-Python Mermaid-to-SVG Compiler
==============================================================================
Module:       multi_writer.export.mermaid_renderer
Layer:        Exporters — Schematica Vector Diagrams
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`dataclasses`, `hashlib`, `html`, `math`,
              `os`, `re`, `shutil`, `subprocess`, `tempfile`, `typing`,
              `xml.etree.ElementTree`); optional Pillow / `rsvg-convert` /
              `cairosvg` / local `mmdc` CLI

Purpose:
    Compiles all six core diagram families directly into publication vector
    SVG completely offline (`flowchart`/`graph`, `sequenceDiagram`,
    `stateDiagram-v2`, `classDiagram`, `erDiagram`, `pie`) with Okabe-Ito
    colorblind-safe styling and optional air-gapped local `mmdc` delegation.

Security & Rootless Invariants:
    - Zero network calls; optional local `mmdc` runs with proxy-cleared,
      download-disabled air-gap environment variables (`shell=False`).
    - Strips XML 1.0 control bytes, escapes all labels via `html.escape`,
      allowlist-validates CSS overrides, and verifies well-formed XML via
      `ET.fromstring()`.

Key Exports:
    - `MermaidRenderer`
"""

from __future__ import annotations

import hashlib
import html
import json
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from ..core.logging_utils import get_logger, log_suppressed
from ..core.recovery import atomic_write, atomic_write_bytes

_logger = get_logger("export.mermaid_renderer")

SVG_NS = "http://www.w3.org/2000/svg"
FONT_FAMILY = (
    'DejaVu Sans, Liberation Sans, -apple-system, BlinkMacSystemFont, '
    'Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif'
)
MONO_FONT_FAMILY = 'DejaVu Sans Mono, Liberation Mono, Consolas, Courier New, monospace'

# Colorblind-safe Okabe-Ito 8-color categorical palette (light & sepia / dark)
OKABE_ITO_LIGHT: Tuple[str, ...] = (
    "#0072B2",  # Blue
    "#E69F00",  # Orange
    "#009E73",  # Bluish green
    "#CC79A7",  # Reddish purple
    "#56B4E9",  # Sky blue
    "#D55E00",  # Vermillion
    "#F0E442",  # Yellow
    "#334155",  # Slate charcoal
)

OKABE_ITO_DARK: Tuple[str, ...] = (
    "#38BDF8",  # Bright sky
    "#F59E0B",  # Amber
    "#34D399",  # Emerald
    "#F472B6",  # Rose
    "#60A5FA",  # Cornflower
    "#FB923C",  # Coral
    "#FDE047",  # Bright yellow
    "#CBD5E1",  # Cool silver
)

THEMES: Dict[str, Dict[str, Any]] = {
    "light": {
        "bg": "#ffffff",
        "node_fill": "#f8fafc",
        "node_stroke": "#2563eb",
        "node_text": "#0f172a",
        "edge_stroke": "#475569",
        "edge_label_bg": "#ffffff",
        "edge_label_border": "#cbd5e1",
        "edge_label_text": "#334155",
        "subgraph_fills": ("#f1f5f9", "#eff6ff", "#f8fafc", "#fefce8"),
        "subgraph_stroke": "#94a3b8",
        "subgraph_title": "#1e3a8a",
        "header_fill": "#dbeafe",
        "header_text": "#1e3a8a",
        "divider": "#cbd5e1",
        "lifeline": "#94a3b8",
        "note_fill": "#fef9c3",
        "note_stroke": "#ca8a04",
        "note_text": "#422006",
        "frame_fill": "#eff6ff",
        "frame_fill_opacity": "0.45",
        "frame_stroke": "#3b82f6",
        "frame_badge_fill": "#2563eb",
        "frame_badge_text": "#ffffff",
        "activation_fill": "#bfdbfe",
        "activation_stroke": "#2563eb",
        "state_dot": "#0f172a",
        "state_comp_fill": "#f1f5f9",
        "muted_text": "#64748b",
        "key_badge_fill": "#e0e7ff",
        "key_badge_text": "#3730a3",
        "pie_colors": OKABE_ITO_LIGHT,
    },
    "dark": {
        "bg": "#0f172a",
        "node_fill": "#1e293b",
        "node_stroke": "#60a5fa",
        "node_text": "#f1f5f9",
        "edge_stroke": "#94a3b8",
        "edge_label_bg": "#0f172a",
        "edge_label_border": "#334155",
        "edge_label_text": "#e2e8f0",
        "subgraph_fills": ("#152033", "#1a2842", "#1e293b", "#243047"),
        "subgraph_stroke": "#475569",
        "subgraph_title": "#93c5fd",
        "header_fill": "#1e3a5f",
        "header_text": "#bfdbfe",
        "divider": "#334155",
        "lifeline": "#64748b",
        "note_fill": "#422006",
        "note_stroke": "#eab308",
        "note_text": "#fef08a",
        "frame_fill": "#1e3a8a",
        "frame_fill_opacity": "0.22",
        "frame_stroke": "#60a5fa",
        "frame_badge_fill": "#2563eb",
        "frame_badge_text": "#ffffff",
        "activation_fill": "#1d4ed8",
        "activation_stroke": "#93c5fd",
        "state_dot": "#f1f5f9",
        "state_comp_fill": "#152033",
        "muted_text": "#94a3b8",
        "key_badge_fill": "#312e81",
        "key_badge_text": "#c7d2fe",
        "pie_colors": OKABE_ITO_DARK,
    },
    "sepia": {
        "bg": "#faf4e6",
        "node_fill": "#fffdf8",
        "node_stroke": "#994c24",
        "node_text": "#2f251b",
        "edge_stroke": "#6b5340",
        "edge_label_bg": "#faf4e6",
        "edge_label_border": "#d4c6ab",
        "edge_label_text": "#4a3728",
        "subgraph_fills": ("#f3ead8", "#efe2ca", "#f7f0e2", "#ebe0cc"),
        "subgraph_stroke": "#bfa78a",
        "subgraph_title": "#7c3a18",
        "header_fill": "#eddcc7",
        "header_text": "#7c3a18",
        "divider": "#d4c6ab",
        "lifeline": "#a89278",
        "note_fill": "#fbf0cc",
        "note_stroke": "#b45309",
        "note_text": "#451a03",
        "frame_fill": "#eddcc7",
        "frame_fill_opacity": "0.38",
        "frame_stroke": "#994c24",
        "frame_badge_fill": "#994c24",
        "frame_badge_text": "#fffdf8",
        "activation_fill": "#e5cdb3",
        "activation_stroke": "#994c24",
        "state_dot": "#2f251b",
        "state_comp_fill": "#f3ead8",
        "muted_text": "#78624e",
        "key_badge_fill": "#e8d5bd",
        "key_badge_text": "#7c3a18",
        "pie_colors": OKABE_ITO_LIGHT,
    },
}

_XML_CTRL_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\ud800-\udfff\ufffe\uffff]"
)
_MAX_MERMAID_SVG_BYTES = 50 * 1024 * 1024
_BR_TAG_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_SAFE_COLOR_RE = re.compile(
    r"^(?:#[0-9a-fA-F]{3,8}|[a-zA-Z]{2,24}|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\)|none|transparent)$"
)
_SAFE_NUM_PX_RE = re.compile(r"^\d+(?:\.\d+)?(?:px)?$")
_SAFE_DASH_RE = re.compile(r"^[\d.,\s]+$")
_SAFE_FONT_WEIGHT_RE = re.compile(r"^(?:normal|bold|bolder|lighter|[1-9]00)$", re.IGNORECASE)
_MERMAID_FENCE_RE = re.compile(
    r"^[ \t]*```mermaid[ \t]*\r?\n(.*?)\r?\n[ \t]*```[ \t]*$",
    re.MULTILINE | re.DOTALL,
)


# =============================================================================
# UTILITY HELPERS (XML SAFETY, TEXT METRICS, STYLE SANITIZATION)
# =============================================================================

def _xml_safe(text: Any) -> str:
    """Strip illegal XML 1.0 control characters and HTML-escape text for SVG XML."""
    cleaned = _XML_CTRL_RE.sub("", str(text if text is not None else ""))
    return html.escape(cleaned, quote=True)


def _sanitize_svg_markup(svg_text: Any) -> str:
    """
    Fail-closed multi-encoding XXE + unified hardened SVG sanitizer for Mermaid/external SVGs.
    Rejects DTD/ENTITY across UTF-8/16/32 & NUL-stripped payloads and malformed XML with ValueError
    (never unhandled ET.ParseError), unconditionally strips <style>, SMIL, <script>, <foreignObject>,
    <handler>/<listener>, on*, CSS escapes/comments, src()/image()/image-set()/cross-fade()/element(),
    and external url(...)/href across all presentation attributes.
    """
    if isinstance(svg_text, (bytes, bytearray, memoryview)):
        raw_bytes = bytes(svg_text)
    elif isinstance(svg_text, str):
        try:
            raw_bytes = svg_text.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise ValueError(f"Invalid UTF-8 in SVG markup: {exc}") from exc
    else:
        raise ValueError("SVG markup must be str or bytes.")

    if not raw_bytes or not raw_bytes.strip():
        raise ValueError("SVG markup is empty.")
    if len(raw_bytes) > _MAX_MERMAID_SVG_BYTES:
        raise ValueError(f"SVG markup exceeds maximum safety limit ({_MAX_MERMAID_SVG_BYTES} bytes).")

    from .odt_export import _assert_no_xml_xxe, _sanitize_odt_svg_bytes

    _assert_no_xml_xxe(raw_bytes, "mermaid_svg")
    cleaned = _sanitize_odt_svg_bytes(raw_bytes)
    if not cleaned:
        raise ValueError("Malformed or unsafe SVG markup rejected.")

    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError as exc:
        raise ValueError(f"Malformed SVG XML rejected: {exc}") from exc

    root_ns = root.tag[1 : root.tag.find("}")] if root.tag.startswith("{") and "}" in root.tag else ""
    local_root = root.tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()
    if local_root != "svg" or (root_ns and root_ns != SVG_NS):
        raise ValueError("Sanitized SVG root is not <svg> in SVG namespace")

    _mermaid_blocked_attrs = frozenset({"base", "manifest", "profile", "background"})

    def _strip_style_and_foreign(el: ET.Element) -> None:
        for ak in list(el.attrib.keys()):
            alk = ak.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()
            if alk in _mermaid_blocked_attrs:
                del el.attrib[ak]
        for ch in list(el):
            if not isinstance(ch.tag, str):
                el.remove(ch)
                continue
            ch_ns = ch.tag[1 : ch.tag.find("}")] if ch.tag.startswith("{") and "}" in ch.tag else ""
            if ch_ns and ch_ns != SVG_NS:
                el.remove(ch)
                continue
            ltag = ch.tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1].lower()
            if ltag == "style":
                el.remove(ch)
            else:
                _strip_style_and_foreign(ch)

    _strip_style_and_foreign(root)
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    return ET.tostring(root, encoding="unicode")


def _palette_for(theme: str) -> Dict[str, Any]:
    key = str(theme or "light").strip().lower()
    return THEMES.get(key, THEMES["light"])


def _diagram_uid(code: str, theme: str) -> str:
    digest = hashlib.md5(f"{theme}\0{code}".encode("utf-8", errors="replace")).hexdigest()
    return digest[:8]


def _measure_text_px(text: str, font_size: float = 12.0, bold: bool = False) -> float:
    """Estimate proportional sans-serif text width in pixels with a conservative buffer."""
    if not text:
        return 0.0
    total = 0.0
    for ch in text:
        if ch in "ilIjft1.,;:'|!()[] ":
            total += 0.38
        elif ch in "WMm@#%&$GDOQ":
            total += 0.80
        elif ch.isupper():
            total += 0.68
        else:
            total += 0.58
    mult = 1.07 if bold else 1.0
    return total * font_size * mult


def _split_label_lines(raw_label: str, max_chars: int = 48) -> List[str]:
    """Split Mermaid label text on `<br/>`, literal `\\n`, or newlines, and soft-wrap long lines."""
    if raw_label is None:
        return [""]
    text = str(raw_label).replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\x1f", "\n")
    text = _BR_TAG_RE.sub("\n", text)
    text = text.replace("\\n", "\n")
    raw_lines = text.split("\n")
    out: List[str] = []
    for raw_ln in raw_lines:
        ln = raw_ln.strip()
        if not ln:
            if out and out[-1] != "":
                continue
            continue
        if len(ln) <= max_chars:
            out.append(ln)
            continue
        words = ln.split(" ")
        cur = ""
        for w in words:
            if not cur:
                cur = w
            elif len(cur) + 1 + len(w) <= max_chars:
                cur = f"{cur} {w}"
            else:
                out.append(cur)
                cur = w
        if cur:
            out.append(cur)
    return out or [str(raw_label).strip()]


def _parse_css_style_props(prop_str: str) -> Dict[str, str]:
    """Parse and strictly sanitize Mermaid `classDef` / `style` CSS key:value pairs."""
    props: Dict[str, str] = {}
    if not prop_str:
        return props
    # Allow comma-separated declarations (respecting rgb(...) parentheses)
    parts: List[str] = []
    buf: List[str] = []
    paren_depth = 0
    for ch in prop_str:
        if ch == "(":
            paren_depth += 1
            buf.append(ch)
        elif ch == ")":
            paren_depth = max(0, paren_depth - 1)
            buf.append(ch)
        elif ch in (",", ";") and paren_depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf).strip())

    for item in parts:
        if ":" not in item:
            continue
        k_raw, v_raw = item.split(":", 1)
        k = k_raw.strip().lower()
        v = v_raw.strip().rstrip(";").strip()
        if k in ("fill", "stroke", "color"):
            if _SAFE_COLOR_RE.match(v):
                props[k] = v
        elif k == "stroke-width":
            if _SAFE_NUM_PX_RE.match(v):
                props[k] = v.replace("px", "")
        elif k == "stroke-dasharray":
            if _SAFE_DASH_RE.match(v):
                props[k] = re.sub(r"\s+", ",", v.strip())
        elif k == "font-weight":
            if _SAFE_FONT_WEIGHT_RE.match(v):
                props[k] = v.lower()
        elif k == "font-size":
            if _SAFE_NUM_PX_RE.match(v):
                props[k] = v.replace("px", "")
    return props


def _strip_frontmatter_and_init(code: str) -> str:
    """Remove optional YAML frontmatter (`--- ... ---`) and `%%{init: ...}%%` directives in O(N) time."""
    text = (code or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    m_fm = re.match(r"^\s*---\s*\n.*?\n---\s*\n?", text, flags=re.DOTALL)
    if m_fm:
        text = text[m_fm.end():]
    if "%%{" in text:
        out_parts: List[str] = []
        pos = 0
        n = len(text)
        while pos < n:
            start = text.find("%%{", pos)
            if start == -1:
                out_parts.append(text[pos:])
                break
            end = text.find("}%%", start + 3)
            if end == -1:
                out_parts.append(text[pos:])
                break
            out_parts.append(text[pos:start])
            pos = end + 3
        text = "".join(out_parts)
    return text.strip()


def _detect_diagram_type(code: str) -> str:
    """Identify the Mermaid diagram family from the first non-comment statement."""
    cleaned = _strip_frontmatter_and_init(code)
    for ln in cleaned.split("\n"):
        s = ln.strip()
        if not s or s.startswith("%%"):
            continue
        low = s.lower()
        if low.startswith(("flowchart", "graph")):
            return "flowchart"
        if low.startswith("sequencediagram"):
            return "sequenceDiagram"
        if low.startswith("statediagram"):
            return "stateDiagram-v2"
        if low.startswith("classdiagram"):
            return "classDiagram"
        if low.startswith("erdiagram"):
            return "erDiagram"
        if re.match(r"^pie\b", low):
            return "pie"
        break
    return "unknown"


def _hex_luminance(hex_color: str) -> float:
    """Compute relative luminance [0, 1] for contrasting text selection on colored slices."""
    c = (hex_color or "").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return 0.5
    try:
        r = int(c[0:2], 16) / 255.0
        g = int(c[2:4], 16) / 255.0
        b = int(c[4:6], 16) / 255.0
    except ValueError:
        return 0.5
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


# =============================================================================
# SHARED HIERARCHICAL SUGIYAMA LAYERED DAG LAYOUT ENGINE
# =============================================================================

@dataclass
class _LayoutItem:
    id: str
    width: float
    height: float
    x: float = 0.0
    y: float = 0.0


def _sugiyama_layout(
    items: List[_LayoutItem],
    edges: List[Tuple[str, str]],
    direction: str = "TD",
    layer_gap: float = 56.0,
    sibling_gap: float = 34.0,
) -> Tuple[float, float]:
    """
    Deterministic layered DAG layout (cycle-safe longest-path ranking +
    barycenter crossing minimization + axis-aware centering).
    Populates `item.x` and `item.y` relative to (0, 0) and returns `(total_w, total_h)`.
    """
    if not items:
        return (0.0, 0.0)

    by_id: Dict[str, _LayoutItem] = {it.id: it for it in items}
    order_index: Dict[str, int] = {it.id: i for i, it in enumerate(items)}
    adj: Dict[str, List[str]] = {it.id: [] for it in items}
    for u, v in edges:
        if u in by_id and v in by_id and u != v:
            if v not in adj[u]:
                adj[u].append(v)

    # 1. Cycle breaking via iterative DFS (back-edges ignored; safe for >1000-node chains)
    WHITE, GRAY, BLACK = 0, 1, 2
    color: Dict[str, int] = {it.id: WHITE for it in items}
    dag_adj: Dict[str, List[str]] = {it.id: [] for it in items}
    dag_rev: Dict[str, List[str]] = {it.id: [] for it in items}

    def _dfs_iterative(start: str) -> None:
        stack: List[Tuple[str, int]] = [(start, 0)]
        color[start] = GRAY
        while stack:
            u, idx_nbr = stack[-1]
            nbrs = adj[u]
            if idx_nbr < len(nbrs):
                stack[-1] = (u, idx_nbr + 1)
                v = nbrs[idx_nbr]
                if color[v] == WHITE:
                    dag_adj[u].append(v)
                    dag_rev[v].append(u)
                    color[v] = GRAY
                    stack.append((v, 0))
                elif color[v] == BLACK:
                    dag_adj[u].append(v)
                    dag_rev[v].append(u)
                # GRAY => back-edge; omit from DAG ranking to guarantee acyclicity
            else:
                color[u] = BLACK
                stack.pop()

    # Prefer nodes with zero incoming raw edges as DFS roots
    raw_in: Dict[str, int] = {it.id: 0 for it in items}
    for u in adj:
        for v in adj[u]:
            raw_in[v] += 1
    roots = [it.id for it in items if raw_in[it.id] == 0]
    for r in roots + [it.id for it in items]:
        if color[r] == WHITE:
            _dfs_iterative(r)

    # 2. Longest-path topological rank assignment (Kahn's algorithm)
    in_deg: Dict[str, int] = {u: len(dag_rev[u]) for u in by_id}
    rank: Dict[str, int] = {u: 0 for u in by_id}
    queue: List[str] = [it.id for it in items if in_deg[it.id] == 0]
    processed = 0
    while queue:
        u = queue.pop(0)
        processed += 1
        for v in dag_adj[u]:
            if rank[u] + 1 > rank[v]:
                rank[v] = rank[u] + 1
            in_deg[v] -= 1
            if in_deg[v] == 0:
                queue.append(v)

    # Pull source nodes closer to their first successor to avoid empty top bands
    for it in items:
        u = it.id
        if not dag_rev[u] and dag_adj[u]:
            min_succ = min(rank[v] for v in dag_adj[u])
            if min_succ > 1:
                rank[u] = min_succ - 1

    # Normalize ranks to dense 0..max_rank
    unique_ranks = sorted(set(rank.values()))
    rank_remap = {r: idx for idx, r in enumerate(unique_ranks)}
    layers: List[List[str]] = [[] for _ in unique_ranks]
    for it in items:
        layers[rank_remap[rank[it.id]]].append(it.id)

    # 3. Barycenter crossing reduction (3 forward + backward sweeps)
    for _sweep in range(3):
        # Forward sweep (order layer i using predecessors in layer i-1)
        for li in range(1, len(layers)):
            prev_pos = {nid: idx for idx, nid in enumerate(layers[li - 1])}

            def _bary_prev(nid: str) -> Tuple[float, int]:
                preds = [prev_pos[p] for p in dag_rev[nid] if p in prev_pos]
                if not preds:
                    return (float(order_index[nid]), order_index[nid])
                return (sum(preds) / len(preds), order_index[nid])

            layers[li].sort(key=_bary_prev)

        # Backward sweep (order layer i using successors in layer i+1)
        for li in range(len(layers) - 2, -1, -1):
            next_pos = {nid: idx for idx, nid in enumerate(layers[li + 1])}

            def _bary_next(nid: str) -> Tuple[float, int]:
                succs = [next_pos[s] for s in dag_adj[nid] if s in next_pos]
                if not succs:
                    return (float(order_index[nid]), order_index[nid])
                return (sum(succs) / len(succs), order_index[nid])

            layers[li].sort(key=_bary_next)

    # 4. Coordinate placement for TD / TB / BT / LR / RL
    d_up = (direction or "TD").upper()
    is_horiz = d_up in ("LR", "RL")
    is_rev = d_up in ("BT", "RL")
    ordered_layers = list(reversed(layers)) if is_rev else layers

    if not is_horiz:
        # Layers stack vertically (Y), siblings spread horizontally (X)
        layer_widths: List[float] = []
        layer_heights: List[float] = []
        for lyr in ordered_layers:
            w = sum(by_id[nid].width for nid in lyr) + sibling_gap * max(0, len(lyr) - 1)
            h = max(by_id[nid].height for nid in lyr)
            layer_widths.append(w)
            layer_heights.append(h)

        total_w = max(layer_widths) if layer_widths else 0.0
        cur_y = 0.0
        for lyr, lw, lh in zip(ordered_layers, layer_widths, layer_heights):
            cur_x = (total_w - lw) / 2.0
            for nid in lyr:
                it = by_id[nid]
                it.x = cur_x
                it.y = cur_y + (lh - it.height) / 2.0
                cur_x += it.width + sibling_gap
            cur_y += lh + layer_gap
        total_h = max(0.0, cur_y - layer_gap)
        return (total_w, total_h)
    else:
        # Layers stack horizontally (X), siblings spread vertically (Y)
        layer_widths = []
        layer_heights = []
        for lyr in ordered_layers:
            w = max(by_id[nid].width for nid in lyr)
            h = sum(by_id[nid].height for nid in lyr) + sibling_gap * max(0, len(lyr) - 1)
            layer_widths.append(w)
            layer_heights.append(h)

        total_h = max(layer_heights) if layer_heights else 0.0
        cur_x = 0.0
        for lyr, lw, lh in zip(ordered_layers, layer_widths, layer_heights):
            cur_y = (total_h - lh) / 2.0
            for nid in lyr:
                it = by_id[nid]
                it.x = cur_x + (lw - it.width) / 2.0
                it.y = cur_y
                cur_y += it.height + sibling_gap
            cur_x += lw + layer_gap
        total_w = max(0.0, cur_x - layer_gap)
        return (total_w, total_h)


# =============================================================================
# 1. FLOWCHART / GRAPH PARSER & HIERARCHICAL SUBGRAPH SVG RENDERER
# =============================================================================

@dataclass
class _FlowNode:
    id: str
    label: str
    shape: str = "rect"
    explicit: bool = False
    subgraph_id: Optional[str] = None
    classes: List[str] = field(default_factory=list)
    style: Dict[str, str] = field(default_factory=dict)
    x: float = 0.0
    y: float = 0.0
    width: float = 120.0
    height: float = 42.0
    lines: List[str] = field(default_factory=list)


@dataclass
class _FlowEdge:
    src: str
    dst: str
    label: str = ""
    line_style: str = "solid"   # solid | dotted | thick
    arrow_end: bool = True
    arrow_start: bool = False


@dataclass
class _FlowSubgraph:
    id: str
    title: str
    parent_id: Optional[str] = None
    direction: Optional[str] = None
    child_subgraphs: List[str] = field(default_factory=list)
    node_ids: List[str] = field(default_factory=list)
    style: Dict[str, str] = field(default_factory=dict)
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0


@dataclass
class _FlowchartAST:
    direction: str = "TD"
    nodes: Dict[str, _FlowNode] = field(default_factory=dict)
    edges: List[_FlowEdge] = field(default_factory=list)
    subgraphs: Dict[str, _FlowSubgraph] = field(default_factory=dict)
    root_subgraphs: List[str] = field(default_factory=list)
    class_defs: Dict[str, Dict[str, str]] = field(default_factory=dict)


def _join_logical_flowchart_lines(code: str) -> List[str]:
    """
    Quote-aware logical statement joiner for flowcharts.
    Preserves actual newlines inside double-quoted node labels (e.g. thesis `.mmd`
    multiline `ID["Line 1\\nLine 2"]` blocks) via a `\\x1f` marker, strips `%%`
    comments outside quotes, and splits `;` statement separators outside quotes.
    """
    cleaned = _strip_frontmatter_and_init(code)
    statements: List[str] = []
    buf: List[str] = []
    in_quote = False
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if ch == "\\" and in_quote and i + 1 < n and cleaned[i + 1] == '"':
            buf.append('"')
            i += 2
            continue
        if ch == '"':
            in_quote = not in_quote
            buf.append(ch)
            i += 1
            continue
        if not in_quote and ch == "%" and i + 1 < n and cleaned[i + 1] == "%":
            # Skip to end of line
            nl = cleaned.find("\n", i)
            if nl == -1:
                break
            i = nl
            continue
        if ch == "\n":
            if in_quote:
                buf.append("\x1f")
            else:
                stmt = "".join(buf).strip()
                if stmt:
                    statements.append(stmt)
                buf = []
            i += 1
            continue
        if ch == ";" and not in_quote:
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _unquote_label(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s[1:-1]
    return s


# Shape delimiter table ordered longest/most-specific first
_FLOW_SHAPES: Tuple[Tuple[str, str, str], ...] = (
    ("([", "])", "stadium"),
    ("[(", ")]", "cylinder"),
    ("((", "))", "circle"),
    ("{{", "}}", "hexagon"),
    ("[[", "]]", "subroutine"),
    ("[/", "/]", "parallelogram"),
    ("[\\", "\\]", "parallelogram_alt"),
    ("{", "}", "diamond"),
    ("(", ")", "round"),
    ("[", "]", "rect"),
)


def _parse_single_node_expr(expr: str) -> Optional[Tuple[str, Optional[str], Optional[str], List[str]]]:
    """
    Parse a single Mermaid node expression such as:
      `A`, `A["Label [x]"]`, `B(Round):::cls`, `C{Decision}`, `D([Start])`
    Returns `(node_id, label_or_None, shape_or_None, inline_classes)` or None.
    """
    s = expr.strip()
    if not s:
        return None

    # Extract trailing :::className (outside quotes)
    inline_classes: List[str] = []
    if ":::" in s:
        # Find last ::: outside double quotes
        in_q = False
        split_at = -1
        for idx in range(len(s) - 2):
            if s[idx] == '"':
                in_q = not in_q
            elif not in_q and s[idx:idx + 3] == ":::":
                split_at = idx
        if split_at != -1:
            cls_tail = s[split_at + 3:].strip()
            if cls_tail:
                inline_classes = [c.strip() for c in cls_tail.split(",") if c.strip()]
            s = s[:split_at].strip()

    m_id = re.match(r"^([A-Za-z0-9_.\-]+)\s*(.*)$", s, flags=re.DOTALL)
    if not m_id:
        return None
    nid = m_id.group(1)
    rest = m_id.group(2).strip()
    if not rest:
        return (nid, None, None, inline_classes)

    for opener, closer, shape in _FLOW_SHAPES:
        if rest.startswith(opener) and rest.endswith(closer) and len(rest) >= len(opener) + len(closer):
            inner = rest[len(opener):len(rest) - len(closer)]
            return (nid, _unquote_label(inner), shape, inline_classes)

    return None


def _split_top_level_and(segment: str) -> List[str]:
    """Split `A & B & C` on `&` strictly outside quotes and shape delimiters."""
    parts: List[str] = []
    buf: List[str] = []
    in_q = False
    depth = 0
    for ch in segment:
        if ch == '"':
            in_q = not in_q
            buf.append(ch)
        elif not in_q and ch in "([{":
            depth += 1
            buf.append(ch)
        elif not in_q and ch in ")]}":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif not in_q and depth == 0 and ch == "&":
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf).strip())
    return [p for p in parts if p]


# Edge operator token regex anchored at current cursor outside quotes/brackets
_FLOW_EDGE_OP_RE = re.compile(
    r"""^(?:
        (?P<d_bi><-\.+->)|
        (?P<t_bi><=+>)|
        (?P<s_bi><-+>)|
        (?P<d_inline>-\.\s+(?P<d_lbl>[^.\n]+?)\s+\.->)|
        (?P<d_inline_line>-\.\s+(?P<dl_lbl>[^.\n]+?)\s+\.-)|
        (?P<t_inline>==+\s+(?P<t_lbl>[^=\n]+?)\s+==+>)|
        (?P<t_inline_line>==+\s+(?P<tl_lbl>[^=\n]+?)\s+===+)|
        (?P<s_inline>--+\s+(?P<s_lbl>[^-\n>]+?)\s+--+>)|
        (?P<s_inline_line>--+\s+(?P<sl_lbl>[^-\n]+?)\s+---+)|
        (?P<d_arr>-\.+->)|
        (?P<d_line>-\.+-)|
        (?P<t_arr>==+>)|
        (?P<t_line>===+)|
        (?P<s_arr>--+>)|
        (?P<s_o>--+o)|
        (?P<s_x>--+x)|
        (?P<s_line>---+)
    )(?:\s*\|(?P<pipe_lbl>[^|]*)\|)?""",
    re.VERBOSE,
)


def _split_flowchart_chain(stmt: str) -> Tuple[List[str], List[Dict[str, Any]]]:
    """
    Scan a flowchart statement outside quotes and brackets to split chained edges:
      `A[Start] -->|ok| B(Mid) -- yes --> C{End}`
    Returns `(node_group_strings, edge_specs)` where `len(node_group_strings) == len(edge_specs) + 1`.
    """
    groups: List[str] = []
    ops: List[Dict[str, Any]] = []
    in_q = False
    depth = 0
    seg_start = 0
    i = 0
    n = len(stmt)

    while i < n:
        ch = stmt[i]
        if ch == '"':
            in_q = not in_q
            i += 1
            continue
        if not in_q:
            if ch in "([{":
                depth += 1
                i += 1
                continue
            if ch in ")]}":
                depth = max(0, depth - 1)
                i += 1
                continue
            if depth == 0 and ch in "-=<":
                m = _FLOW_EDGE_OP_RE.match(stmt[i:])
                if m:
                    left_chunk = stmt[seg_start:i].strip()
                    if left_chunk:
                        line_style = "solid"
                        arrow_end = True
                        arrow_start = False
                        label = (m.group("pipe_lbl") or "").strip()

                        if m.group("d_bi"):
                            line_style, arrow_start, arrow_end = "dotted", True, True
                        elif m.group("t_bi"):
                            line_style, arrow_start, arrow_end = "thick", True, True
                        elif m.group("s_bi"):
                            line_style, arrow_start, arrow_end = "solid", True, True
                        elif m.group("d_inline"):
                            line_style, arrow_end = "dotted", True
                            label = label or m.group("d_lbl").strip()
                        elif m.group("d_inline_line"):
                            line_style, arrow_end = "dotted", False
                            label = label or m.group("dl_lbl").strip()
                        elif m.group("t_inline"):
                            line_style, arrow_end = "thick", True
                            label = label or m.group("t_lbl").strip()
                        elif m.group("t_inline_line"):
                            line_style, arrow_end = "thick", False
                            label = label or m.group("tl_lbl").strip()
                        elif m.group("s_inline"):
                            line_style, arrow_end = "solid", True
                            label = label or m.group("s_lbl").strip()
                        elif m.group("s_inline_line"):
                            line_style, arrow_end = "solid", False
                            label = label or m.group("sl_lbl").strip()
                        elif m.group("d_arr"):
                            line_style, arrow_end = "dotted", True
                        elif m.group("d_line"):
                            line_style, arrow_end = "dotted", False
                        elif m.group("t_arr"):
                            line_style, arrow_end = "thick", True
                        elif m.group("t_line"):
                            line_style, arrow_end = "thick", False
                        elif m.group("s_arr") or m.group("s_o") or m.group("s_x"):
                            line_style, arrow_end = "solid", True
                        elif m.group("s_line"):
                            line_style, arrow_end = "solid", False

                        groups.append(left_chunk)
                        ops.append({
                            "label": _unquote_label(label),
                            "line_style": line_style,
                            "arrow_end": arrow_end,
                            "arrow_start": arrow_start,
                        })
                        i += m.end()
                        seg_start = i
                        continue
        i += 1

    tail = stmt[seg_start:].strip()
    if tail:
        groups.append(tail)
    return groups, ops


def _parse_flowchart(code: str) -> _FlowchartAST:
    ast = _FlowchartAST()
    statements = _join_logical_flowchart_lines(code)
    sg_stack: List[_FlowSubgraph] = []
    auto_sg_idx = 0

    def _register_node(
        nid: str,
        label: Optional[str],
        shape: Optional[str],
        inline_classes: List[str],
    ) -> _FlowNode:
        cur_sg_id = sg_stack[-1].id if sg_stack else None
        is_explicit = (label is not None) or (shape is not None)
        if nid not in ast.nodes:
            node = _FlowNode(
                id=nid,
                label=label if label is not None else nid,
                shape=shape or "rect",
                explicit=is_explicit,
                subgraph_id=cur_sg_id,
                classes=list(inline_classes),
            )
            ast.nodes[nid] = node
            if cur_sg_id is not None and nid not in ast.subgraphs[cur_sg_id].node_ids:
                ast.subgraphs[cur_sg_id].node_ids.append(nid)
        else:
            node = ast.nodes[nid]
            for c in inline_classes:
                if c not in node.classes:
                    node.classes.append(c)
            if is_explicit:
                node.label = label if label is not None else node.label
                if shape:
                    node.shape = shape
                # If node was only implicitly referenced earlier, move it to the subgraph where it is declared
                if not node.explicit and cur_sg_id is not None and node.subgraph_id != cur_sg_id:
                    if node.subgraph_id is not None and nid in ast.subgraphs[node.subgraph_id].node_ids:
                        ast.subgraphs[node.subgraph_id].node_ids.remove(nid)
                    node.subgraph_id = cur_sg_id
                    if nid not in ast.subgraphs[cur_sg_id].node_ids:
                        ast.subgraphs[cur_sg_id].node_ids.append(nid)
                node.explicit = True
        return node

    for stmt in statements:
        # 1. Header line
        m_hdr = re.match(r"^(?:flowchart|graph)\s+(TD|TB|BT|LR|RL)\b", stmt, re.IGNORECASE)
        if m_hdr:
            ast.direction = m_hdr.group(1).upper()
            if ast.direction == "TB":
                ast.direction = "TD"
            continue
        if re.fullmatch(r"(?:flowchart|graph)", stmt, re.IGNORECASE):
            ast.direction = "TD"
            continue

        # 2. Subgraph direction override
        m_dir = re.match(r"^direction\s+(TD|TB|BT|LR|RL)\b", stmt, re.IGNORECASE)
        if m_dir:
            dval = m_dir.group(1).upper()
            if dval == "TB":
                dval = "TD"
            if sg_stack:
                sg_stack[-1].direction = dval
            else:
                ast.direction = dval
            continue

        # 3. Subgraph open
        m_sg = re.match(r"^subgraph\s+(.*)$", stmt, re.IGNORECASE)
        if m_sg:
            rest = m_sg.group(1).strip()
            m_sg_bracket = re.match(r'^([A-Za-z0-9_.\-]+)\s*\[(.+)\]$', rest, flags=re.DOTALL)
            if m_sg_bracket:
                sg_id = m_sg_bracket.group(1).strip()
                sg_title = _unquote_label(m_sg_bracket.group(2).strip())
            elif rest.startswith('"') and rest.endswith('"') and len(rest) >= 2:
                auto_sg_idx += 1
                sg_id = f"subgraph_{auto_sg_idx}"
                sg_title = _unquote_label(rest)
            else:
                parts = rest.split(None, 1)
                if len(parts) == 1 and re.fullmatch(r"[A-Za-z0-9_.\-]+", parts[0]):
                    sg_id = parts[0]
                    sg_title = parts[0]
                else:
                    auto_sg_idx += 1
                    sg_id = f"subgraph_{auto_sg_idx}"
                    sg_title = _unquote_label(rest) or sg_id

            parent_id = sg_stack[-1].id if sg_stack else None
            # Ensure unique ID even if duplicate subgraph name appears
            if sg_id in ast.subgraphs:
                auto_sg_idx += 1
                sg_id = f"{sg_id}_{auto_sg_idx}"
            sg = _FlowSubgraph(id=sg_id, title=sg_title, parent_id=parent_id)
            ast.subgraphs[sg_id] = sg
            if parent_id is not None:
                ast.subgraphs[parent_id].child_subgraphs.append(sg_id)
            else:
                ast.root_subgraphs.append(sg_id)
            sg_stack.append(sg)
            continue

        # 4. Subgraph close
        if re.fullmatch(r"end", stmt, re.IGNORECASE):
            if sg_stack:
                sg_stack.pop()
            continue

        # 5. Styling directives
        m_cdef = re.match(r"^classDef\s+([A-Za-z0-9_\-]+)\s+(.+)$", stmt, re.IGNORECASE)
        if m_cdef:
            ast.class_defs[m_cdef.group(1).strip()] = _parse_css_style_props(m_cdef.group(2))
            continue

        m_cls = re.match(r"^class\s+([A-Za-z0-9_.,\-\s]+?)\s+([A-Za-z0-9_\-]+)$", stmt, re.IGNORECASE)
        if m_cls:
            target_ids = [t.strip() for t in m_cls.group(1).split(",") if t.strip()]
            cls_name = m_cls.group(2).strip()
            for tid in target_ids:
                if tid in ast.nodes:
                    if cls_name not in ast.nodes[tid].classes:
                        ast.nodes[tid].classes.append(cls_name)
                else:
                    _register_node(tid, None, None, [cls_name])
            continue

        m_sty = re.match(r"^style\s+([A-Za-z0-9_.\-]+)\s+(.+)$", stmt, re.IGNORECASE)
        if m_sty:
            tid = m_sty.group(1).strip()
            props = _parse_css_style_props(m_sty.group(2))
            if tid in ast.subgraphs:
                ast.subgraphs[tid].style.update(props)
            else:
                node = ast.nodes.get(tid) or _register_node(tid, None, None, [])
                node.style.update(props)
            continue

        if re.match(r"^(?:linkStyle|click)\b", stmt, re.IGNORECASE):
            continue

        # 6. Chained edges or standalone node declaration
        groups, ops = _split_flowchart_chain(stmt)
        if ops and len(groups) >= 2:
            parsed_groups: List[List[str]] = []
            for grp in groups:
                ids_in_grp: List[str] = []
                for token in _split_top_level_and(grp):
                    parsed_tok = _parse_single_node_expr(token)
                    if parsed_tok is None:
                        continue
                    nid, lbl, shp, icls = parsed_tok
                    if nid in ast.subgraphs and lbl is None and shp is None:
                        ids_in_grp.append(nid)
                    else:
                        _register_node(nid, lbl, shp, icls)
                        ids_in_grp.append(nid)
                parsed_groups.append(ids_in_grp)

            for idx_op, op in enumerate(ops):
                if idx_op + 1 >= len(parsed_groups):
                    break
                srcs = parsed_groups[idx_op]
                dsts = parsed_groups[idx_op + 1]
                for s_id in srcs:
                    for d_id in dsts:
                        ast.edges.append(
                            _FlowEdge(
                                src=s_id,
                                dst=d_id,
                                label=op["label"],
                                line_style=op["line_style"],
                                arrow_end=op["arrow_end"],
                                arrow_start=op["arrow_start"],
                            )
                        )
        else:
            for token in _split_top_level_and(stmt):
                parsed_tok = _parse_single_node_expr(token)
                if parsed_tok is not None:
                    nid, lbl, shp, icls = parsed_tok
                    if nid not in ast.subgraphs:
                        _register_node(nid, lbl, shp, icls)

    return ast


def _size_flow_node(node: _FlowNode) -> None:
    """Compute exact non-overlapping box dimensions from wrapped multiline label text and shape."""
    max_chars = 30 if node.shape in ("diamond", "circle", "hexagon") else 46
    node.lines = _split_label_lines(node.label, max_chars=max_chars)
    font_size = 11.5
    line_h = 16.0
    max_line_w = max((_measure_text_px(ln, font_size=font_size, bold=(i == 0)) for i, ln in enumerate(node.lines)), default=40.0)
    text_h = max(1, len(node.lines)) * line_h

    if node.shape == "diamond":
        # Diamond inscribed rectangle requires ~1.55x horizontal & 1.65x vertical clearance
        node.width = max(120.0, max_line_w * 1.48 + 44.0)
        node.height = max(72.0, text_h * 1.65 + 32.0)
    elif node.shape == "circle":
        diag = math.hypot(max_line_w + 20.0, text_h + 16.0)
        diam = max(64.0, diag + 12.0)
        node.width = diam
        node.height = diam
    elif node.shape == "hexagon":
        node.width = max(116.0, max_line_w + 54.0)
        node.height = max(44.0, text_h + 22.0)
    elif node.shape == "cylinder":
        node.width = max(116.0, max_line_w + 34.0)
        node.height = max(54.0, text_h + 32.0)
    elif node.shape in ("parallelogram", "parallelogram_alt"):
        node.width = max(120.0, max_line_w + 48.0)
        node.height = max(44.0, text_h + 20.0)
    elif node.shape == "subroutine":
        node.width = max(120.0, max_line_w + 44.0)
        node.height = max(44.0, text_h + 20.0)
    elif node.shape == "stadium":
        node.width = max(110.0, max_line_w + 40.0)
        node.height = max(42.0, text_h + 18.0)
    else:
        node.width = max(108.0, max_line_w + 28.0)
        node.height = max(40.0, text_h + 18.0)


def _render_flowchart_svg(ast: _FlowchartAST, theme: str, uid: str) -> str:
    pal = _palette_for(theme)
    if not ast.nodes and not ast.subgraphs:
        return _render_placeholder_svg("Empty flowchart diagram", theme)

    for node in ast.nodes.values():
        _size_flow_node(node)

    # Map every node/subgraph to its ancestor chain for edge projection onto containers
    def _ancestors_of_item(item_id: str) -> List[Optional[str]]:
        """Return list of container IDs from innermost to root (`None`)."""
        chain: List[Optional[str]] = []
        if item_id in ast.nodes:
            cur = ast.nodes[item_id].subgraph_id
        elif item_id in ast.subgraphs:
            cur = ast.subgraphs[item_id].parent_id
        else:
            return [None]
        seen: Set[str] = set()
        while cur is not None and cur not in seen and cur in ast.subgraphs:
            seen.add(cur)
            chain.append(cur)
            cur = ast.subgraphs[cur].parent_id
        chain.append(None)
        return chain

    def _direct_child_in_container(item_id: str, container_id: Optional[str]) -> Optional[str]:
        """Return the direct child item ID inside `container_id` that contains `item_id`, or None."""
        if item_id in ast.nodes:
            if ast.nodes[item_id].subgraph_id == container_id:
                return item_id
            cur = ast.nodes[item_id].subgraph_id
        elif item_id in ast.subgraphs:
            if ast.subgraphs[item_id].parent_id == container_id:
                return item_id
            cur = ast.subgraphs[item_id].parent_id
        else:
            return None
        seen: Set[str] = set()
        while cur is not None and cur not in seen and cur in ast.subgraphs:
            seen.add(cur)
            if ast.subgraphs[cur].parent_id == container_id:
                return cur
            cur = ast.subgraphs[cur].parent_id
        return None

    # Store relative offsets inside each container so we can materialize absolute coordinates top-down
    rel_pos: Dict[str, Tuple[float, float]] = {}
    sg_inner_w: Dict[str, float] = {}

    SG_PAD_X = 24.0
    SG_PAD_TOP = 40.0
    SG_PAD_BOTTOM = 22.0

    def _layout_container(container_id: Optional[str]) -> Tuple[float, float]:
        if container_id is None:
            child_sgs = list(ast.root_subgraphs)
            child_nodes = [nid for nid, nd in ast.nodes.items() if nd.subgraph_id is None]
            direction = ast.direction
        else:
            sg = ast.subgraphs[container_id]
            child_sgs = list(sg.child_subgraphs)
            child_nodes = [nid for nid in sg.node_ids if nid in ast.nodes and ast.nodes[nid].subgraph_id == container_id]
            direction = sg.direction or ast.direction

        # Recursively lay out child subgraphs first
        for csg_id in child_sgs:
            csg_w, csg_h = _layout_container(csg_id)
            sg_inner_w[csg_id] = csg_w
            csg = ast.subgraphs[csg_id]
            title_w = _measure_text_px(csg.title, font_size=13.0, bold=True) + 2 * SG_PAD_X
            csg.width = max(csg_w + 2 * SG_PAD_X, title_w, 160.0)
            csg.height = max(csg_h + SG_PAD_TOP + SG_PAD_BOTTOM, 76.0)

        items: List[_LayoutItem] = []
        # Preserve definition order between nodes and subgraphs
        for csg_id in child_sgs:
            csg = ast.subgraphs[csg_id]
            items.append(_LayoutItem(id=csg_id, width=csg.width, height=csg.height))
        for nid in child_nodes:
            nd = ast.nodes[nid]
            items.append(_LayoutItem(id=nid, width=nd.width, height=nd.height))

        if not items:
            return (140.0, 40.0)

        item_ids = {it.id for it in items}
        projected_edges: List[Tuple[str, str]] = []
        has_labeled_edge = False
        for e in ast.edges:
            u = _direct_child_in_container(e.src, container_id)
            v = _direct_child_in_container(e.dst, container_id)
            if u and v and u != v and u in item_ids and v in item_ids:
                projected_edges.append((u, v))
                if e.label:
                    has_labeled_edge = True

        l_gap = 68.0 if has_labeled_edge else (52.0 if container_id is not None else 58.0)
        s_gap = 30.0 if container_id is not None else 38.0
        cw, ch = _sugiyama_layout(items, projected_edges, direction=direction, layer_gap=l_gap, sibling_gap=s_gap)
        # Prevent unreadable panoramic ribbons (>3.6:1 aspect) on large top-level LR flowcharts
        # (e.g. 6-phase bioinformatics pipelines) by reflowing root containers top-to-bottom while
        # keeping internal subgraphs horizontal!
        if (
            container_id is None
            and (direction or "TD").upper() in ("LR", "RL")
            and len(items) >= 4
            and cw / max(ch, 1.0) > 3.6
        ):
            cw, ch = _sugiyama_layout(items, projected_edges, direction="TD", layer_gap=52.0, sibling_gap=32.0)

        for it in items:
            rel_pos[it.id] = (it.x, it.y)
        return (cw, ch)

    root_w, root_h = _layout_container(None)

    MARGIN = 32.0

    def _materialize(container_id: Optional[str], off_x: float, off_y: float) -> None:
        if container_id is None:
            child_sgs = ast.root_subgraphs
            child_nodes = [nid for nid, nd in ast.nodes.items() if nd.subgraph_id is None]
        else:
            sg = ast.subgraphs[container_id]
            child_sgs = sg.child_subgraphs
            child_nodes = [nid for nid in sg.node_ids if nid in ast.nodes and ast.nodes[nid].subgraph_id == container_id]

        for csg_id in child_sgs:
            rx, ry = rel_pos.get(csg_id, (0.0, 0.0))
            csg = ast.subgraphs[csg_id]
            csg.x = off_x + rx
            csg.y = off_y + ry
            inner_w = sg_inner_w.get(csg_id, max(0.0, csg.width - 2 * SG_PAD_X))
            extra_x = max(0.0, (csg.width - 2 * SG_PAD_X - inner_w) / 2.0)
            _materialize(csg_id, csg.x + SG_PAD_X + extra_x, csg.y + SG_PAD_TOP)

        for nid in child_nodes:
            rx, ry = rel_pos.get(nid, (0.0, 0.0))
            nd = ast.nodes[nid]
            nd.x = off_x + rx
            nd.y = off_y + ry

    _materialize(None, MARGIN, MARGIN)

    canvas_w = max(240.0, root_w + 2 * MARGIN)
    canvas_h = max(120.0, root_h + 2 * MARGIN)

    # Helper to look up bounding box of either node or subgraph
    def _bbox(target_id: str) -> Optional[Tuple[float, float, float, float]]:
        if target_id in ast.nodes:
            nd = ast.nodes[target_id]
            return (nd.x, nd.y, nd.width, nd.height)
        if target_id in ast.subgraphs:
            sg = ast.subgraphs[target_id]
            return (sg.x, sg.y, sg.width, sg.height)
        return None

    # SVG assembly
    svg: List[str] = [
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {canvas_w:.1f} {canvas_h:.1f}" '
        f'width="{canvas_w:.0f}" height="{canvas_h:.0f}" '
        f'style="max-width:100%;height:auto;font-family:{FONT_FAMILY};">'
    ]
    svg.append("<defs>")
    svg.append(
        f'  <marker id="mw-{uid}-arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="{pal["edge_stroke"]}"/></marker>'
    )
    svg.append("</defs>")
    svg.append(f'<rect x="0" y="0" width="{canvas_w:.1f}" height="{canvas_h:.1f}" fill="{pal["bg"]}" rx="6"/>')

    # 1. Draw subgraphs (outer -> inner depth order)
    def _draw_subgraph_tree(sg_id: str, depth: int) -> None:
        sg = ast.subgraphs[sg_id]
        fills = pal["subgraph_fills"]
        sg_fill = sg.style.get("fill", fills[depth % len(fills)])
        sg_stroke = sg.style.get("stroke", pal["subgraph_stroke"])
        sg_sw = sg.style.get("stroke-width", "1.4")
        sg_dash = sg.style.get("stroke-dasharray", "")
        dash_attr = f' stroke-dasharray="{sg_dash}"' if sg_dash else ""
        title_col = sg.style.get("color", pal["subgraph_title"])

        svg.append(f'<g class="mermaid-subgraph" data-subgraph-id="{_xml_safe(sg.id)}">')
        svg.append(
            f'  <rect x="{sg.x:.1f}" y="{sg.y:.1f}" width="{sg.width:.1f}" height="{sg.height:.1f}" '
            f'rx="8" fill="{sg_fill}" stroke="{sg_stroke}" stroke-width="{sg_sw}"{dash_attr}/>'
        )
        # Subtle header bar underline
        svg.append(
            f'  <line x1="{sg.x + 8:.1f}" y1="{sg.y + 28:.1f}" x2="{sg.x + sg.width - 8:.1f}" y2="{sg.y + 28:.1f}" '
            f'stroke="{sg_stroke}" stroke-width="0.7" stroke-opacity="0.5"/>'
        )
        svg.append(
            f'  <text x="{sg.x + 14:.1f}" y="{sg.y + 20:.1f}" font-size="12.5" font-weight="700" '
            f'fill="{title_col}">{_xml_safe(sg.title)}</text>'
        )
        svg.append("</g>")
        for child_id in sg.child_subgraphs:
            _draw_subgraph_tree(child_id, depth + 1)

    for root_sg_id in ast.root_subgraphs:
        _draw_subgraph_tree(root_sg_id, 0)

    # 2. Draw edges with clean boundary anchoring, fan-out spread, and label collision avoidance
    is_horiz_global = ast.direction in ("LR", "RL")
    out_counts: Dict[str, int] = {}
    in_counts: Dict[str, int] = {}
    for e in ast.edges:
        out_counts[e.src] = out_counts.get(e.src, 0) + 1
        in_counts[e.dst] = in_counts.get(e.dst, 0) + 1
    out_seen: Dict[str, int] = {}
    in_seen: Dict[str, int] = {}
    placed_label_boxes: List[Tuple[float, float, float, float]] = []

    edge_label_svg: List[str] = []
    svg.append('<g class="mermaid-edges">')
    for e in ast.edges:
        b1 = _bbox(e.src)
        b2 = _bbox(e.dst)
        if b1 is None or b2 is None:
            continue
        x1, y1, w1, h1 = b1
        x2, y2, w2, h2 = b2
        cx1, cy1 = x1 + w1 / 2.0, y1 + h1 / 2.0
        cx2, cy2 = x2 + w2 / 2.0, y2 + h2 / 2.0

        o_idx = out_seen.get(e.src, 0)
        out_seen[e.src] = o_idx + 1
        i_idx = in_seen.get(e.dst, 0)
        in_seen[e.dst] = i_idx + 1
        o_tot = out_counts.get(e.src, 1)
        i_tot = in_counts.get(e.dst, 1)

        o_frac = ((o_idx + 1) / (o_tot + 1)) - 0.5  # [-0.5, 0.5]
        i_frac = ((i_idx + 1) / (i_tot + 1)) - 0.5

        sw = "2.8" if e.line_style == "thick" else "1.5"
        dash = ' stroke-dasharray="5,4"' if e.line_style == "dotted" else ""
        m_end = f' marker-end="url(#mw-{uid}-arrow)"' if e.arrow_end else ""
        m_start = f' marker-start="url(#mw-{uid}-arrow)"' if e.arrow_start else ""

        if e.src == e.dst:
            # Self-loop to right side of node
            sx = x1 + w1
            sy = cy1 - min(12.0, h1 * 0.25)
            ex = x1 + w1
            ey = cy1 + min(12.0, h1 * 0.25)
            loop_r = 34.0
            d_path = (
                f"M {sx:.1f} {sy:.1f} C {sx + loop_r:.1f} {sy - 20:.1f}, "
                f"{ex + loop_r:.1f} {ey + 20:.1f}, {ex:.1f} {ey:.1f}"
            )
            mid_x, mid_y = sx + loop_r * 0.85, cy1
        else:
            dx = cx2 - cx1
            dy = cy2 - cy1
            # When top-level LR subgraphs reflow vertically (TD), route clearly vertical edges
            # cleanly from bottom-center to top-center instead of looping backward out the top.
            vert_separated = (y2 >= y1 + h1 + 8.0) or (y1 >= y2 + h2 + 8.0)
            if (not is_horiz_global) or vert_separated:
                if abs(dy) >= 16.0:
                    if dy > 0:
                        sx = cx1 + o_frac * min(w1 * 0.55, 64.0)
                        sy = y1 + h1
                        ex = cx2 + i_frac * min(w2 * 0.55, 64.0)
                        ey = y2
                        ctrl_off = max(24.0, abs(ey - sy) * 0.45)
                        d_path = f"M {sx:.1f} {sy:.1f} C {sx:.1f} {sy + ctrl_off:.1f}, {ex:.1f} {ey - ctrl_off:.1f}, {ex:.1f} {ey:.1f}"
                        mid_x = 0.5 * (sx + ex)
                        mid_y = 0.5 * (sy + ey)
                    else:
                        # Backward edge: curve gently around side
                        side = 1.0 if dx >= 0 else -1.0
                        sx = x1 + w1 if side > 0 else x1
                        sy = cy1
                        ex = x2 + w2 if side > 0 else x2
                        ey = cy2
                        bow = side * max(36.0, abs(dx) * 0.35)
                        d_path = f"M {sx:.1f} {sy:.1f} C {sx + bow:.1f} {sy:.1f}, {ex + bow:.1f} {ey:.1f}, {ex:.1f} {ey:.1f}"
                        mid_x = 0.5 * (sx + ex) + bow * 0.72
                        mid_y = 0.5 * (sy + ey)
                else:
                    # Same rank horizontal edge
                    if dx >= 0:
                        sx, sy = x1 + w1, cy1
                        ex, ey = x2, cy2
                    else:
                        sx, sy = x1, cy1
                        ex, ey = x2 + w2, cy2
                    ctrl_off = max(20.0, abs(ex - sx) * 0.4)
                    d_path = f"M {sx:.1f} {sy:.1f} C {sx + (ctrl_off if dx >= 0 else -ctrl_off):.1f} {sy:.1f}, {ex - (ctrl_off if dx >= 0 else -ctrl_off):.1f} {ey:.1f}, {ex:.1f} {ey:.1f}"
                    mid_x, mid_y = 0.5 * (sx + ex), 0.5 * (sy + ey) - 8.0
            else:
                if abs(dx) >= 16.0:
                    if dx > 0:
                        sx = x1 + w1
                        sy = cy1 + o_frac * min(h1 * 0.55, 40.0)
                        ex = x2
                        ey = cy2 + i_frac * min(h2 * 0.55, 40.0)
                        ctrl_off = max(24.0, abs(ex - sx) * 0.45)
                        d_path = f"M {sx:.1f} {sy:.1f} C {sx + ctrl_off:.1f} {sy:.1f}, {ex - ctrl_off:.1f} {ey:.1f}, {ex:.1f} {ey:.1f}"
                        mid_x = 0.5 * (sx + ex)
                        mid_y = 0.5 * (sy + ey)
                    else:
                        sx = cx1
                        sy = y1
                        ex = cx2
                        ey = y2
                        bow = -max(34.0, abs(dy) * 0.35)
                        d_path = f"M {sx:.1f} {sy:.1f} C {sx:.1f} {sy + bow:.1f}, {ex:.1f} {ey + bow:.1f}, {ex:.1f} {ey:.1f}"
                        mid_x = 0.5 * (sx + ex)
                        mid_y = 0.5 * (sy + ey) + bow * 0.72
                else:
                    if dy >= 0:
                        sx, sy = cx1, y1 + h1
                        ex, ey = cx2, y2
                    else:
                        sx, sy = cx1, y1
                        ex, ey = cx2, y2 + h2
                    d_path = f"M {sx:.1f} {sy:.1f} L {ex:.1f} {ey:.1f}"
                    mid_x, mid_y = 0.5 * (sx + ex) + 12.0, 0.5 * (sy + ey)

        svg.append(
            f'  <path d="{d_path}" fill="none" stroke="{pal["edge_stroke"]}" '
            f'stroke-width="{sw}"{dash}{m_start}{m_end}/>'
        )

        if e.label:
            el_lines = _split_label_lines(e.label, max_chars=26)
            lw = max((_measure_text_px(ln, font_size=10.5) for ln in el_lines), default=24.0) + 14.0
            lh = max(1, len(el_lines)) * 14.0 + 6.0
            lx = mid_x - lw / 2.0
            ly = mid_y - lh / 2.0
            # Collision avoidance nudge against already placed edge labels
            for _attempt in range(6):
                overlap = False
                for px, py, pw, ph in placed_label_boxes:
                    if lx < px + pw + 4 and lx + lw + 4 > px and ly < py + ph + 4 and ly + lh + 4 > py:
                        overlap = True
                        break
                if not overlap:
                    break
                ly -= (lh + 4.0)
            placed_label_boxes.append((lx, ly, lw, lh))
            edge_label_svg.append(
                f'  <rect x="{lx:.1f}" y="{ly:.1f}" width="{lw:.1f}" height="{lh:.1f}" '
                f'rx="4" fill="{pal["edge_label_bg"]}" stroke="{pal["edge_label_border"]}" stroke-width="0.9"/>'
            )
            for li_idx, ln in enumerate(el_lines):
                ty = ly + 13.0 + li_idx * 14.0
                edge_label_svg.append(
                    f'  <text x="{lx + lw / 2.0:.1f}" y="{ty:.1f}" font-size="10.5" '
                    f'text-anchor="middle" fill="{pal["edge_label_text"]}">{_xml_safe(ln)}</text>'
                )
    svg.append("</g>")

    # 3. Draw nodes
    svg.append('<g class="mermaid-nodes">')
    for node in ast.nodes.values():
        eff_style: Dict[str, str] = {}
        for cname in node.classes:
            if cname in ast.class_defs:
                eff_style.update(ast.class_defs[cname])
        eff_style.update(node.style)

        fill = eff_style.get("fill", pal["node_fill"])
        stroke = eff_style.get("stroke", pal["node_stroke"])
        sw = eff_style.get("stroke-width", "1.6")
        text_col = eff_style.get("color", pal["node_text"])
        fw = eff_style.get("font-weight", "")
        dash = eff_style.get("stroke-dasharray", "")
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""

        x, y, w, h = node.x, node.y, node.width, node.height
        cx, cy = x + w / 2.0, y + h / 2.0
        svg.append(f'  <g class="mermaid-node" data-node-id="{_xml_safe(node.id)}">')

        if node.shape == "diamond":
            pts = f"{cx:.1f},{y:.1f} {x + w:.1f},{cy:.1f} {cx:.1f},{y + h:.1f} {x:.1f},{cy:.1f}"
            svg.append(f'    <polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>')
        elif node.shape == "hexagon":
            cut = min(18.0, w * 0.16)
            pts = (
                f"{x + cut:.1f},{y:.1f} {x + w - cut:.1f},{y:.1f} {x + w:.1f},{cy:.1f} "
                f"{x + w - cut:.1f},{y + h:.1f} {x + cut:.1f},{y + h:.1f} {x:.1f},{cy:.1f}"
            )
            svg.append(f'    <polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>')
        elif node.shape == "circle":
            r = min(w, h) / 2.0
            svg.append(f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>')
        elif node.shape == "stadium":
            rad = h / 2.0
            svg.append(
                f'    <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'rx="{rad:.1f}" ry="{rad:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>'
            )
        elif node.shape == "cylinder":
            ry = 8.0
            rx = w / 2.0
            body_d = (
                f"M {x:.1f} {y + ry:.1f} "
                f"L {x:.1f} {y + h - ry:.1f} "
                f"A {rx:.1f} {ry:.1f} 0 0 0 {x + w:.1f} {y + h - ry:.1f} "
                f"L {x + w:.1f} {y + ry:.1f} Z"
            )
            svg.append(f'    <path d="{body_d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>')
            svg.append(
                f'    <ellipse cx="{cx:.1f}" cy="{y + ry:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>'
            )
        elif node.shape == "subroutine":
            svg.append(
                f'    <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'rx="3" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>'
            )
            svg.append(f'    <line x1="{x + 10:.1f}" y1="{y:.1f}" x2="{x + 10:.1f}" y2="{y + h:.1f}" stroke="{stroke}" stroke-width="{sw}"/>')
            svg.append(f'    <line x1="{x + w - 10:.1f}" y1="{y:.1f}" x2="{x + w - 10:.1f}" y2="{y + h:.1f}" stroke="{stroke}" stroke-width="{sw}"/>')
        elif node.shape == "parallelogram":
            skew = min(16.0, w * 0.14)
            pts = f"{x + skew:.1f},{y:.1f} {x + w:.1f},{y:.1f} {x + w - skew:.1f},{y + h:.1f} {x:.1f},{y + h:.1f}"
            svg.append(f'    <polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>')
        elif node.shape == "parallelogram_alt":
            skew = min(16.0, w * 0.14)
            pts = f"{x:.1f},{y:.1f} {x + w - skew:.1f},{y:.1f} {x + w:.1f},{y + h:.1f} {x + skew:.1f},{y + h:.1f}"
            svg.append(f'    <polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>')
        elif node.shape == "round":
            svg.append(
                f'    <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'rx="12" ry="12" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>'
            )
        else:
            svg.append(
                f'    <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                f'rx="4" ry="4" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash_attr}/>'
            )

        # Render centered multiline text
        line_h = 16.0
        n_lines = max(1, len(node.lines))
        text_y_offset = 4.0 if node.shape == "cylinder" else 0.0
        start_y = cy - ((n_lines - 1) * line_h) / 2.0 + 4.0 + text_y_offset
        for li, ln in enumerate(node.lines):
            line_fw = fw if fw else ("600" if li == 0 else "400")
            fsize = "11.5" if li == 0 else "10.8"
            svg.append(
                f'    <text x="{cx:.1f}" y="{start_y + li * line_h:.1f}" font-size="{fsize}" '
                f'font-weight="{line_fw}" text-anchor="middle" fill="{text_col}">{_xml_safe(ln)}</text>'
            )
        svg.append("  </g>")
    svg.append("</g>")

    # 4. Draw edge labels on top so they are never obscured by lines
    if edge_label_svg:
        svg.append('<g class="mermaid-edge-labels">')
        svg.extend(edge_label_svg)
        svg.append("</g>")

    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 2. SEQUENCE DIAGRAM PARSER & SVG RENDERER
# =============================================================================

@dataclass
class _SeqParticipant:
    id: str
    label: str
    is_actor: bool = False


@dataclass
class _SeqEvent:
    kind: str  # message | note | frame_start | frame_else | frame_end | activate | deactivate
    src: str = ""
    dst: str = ""
    text: str = ""
    arrow: str = "->>"
    position: str = ""       # left | right | over
    targets: List[str] = field(default_factory=list)
    frame_type: str = ""     # loop | alt | opt | par | critical | break | rect
    activate_delta: int = 0  # +1 | -1 | 0


def _parse_sequence(code: str) -> Tuple[List[_SeqParticipant], List[_SeqEvent]]:
    cleaned = _strip_frontmatter_and_init(code)
    participants: Dict[str, _SeqParticipant] = {}
    p_order: List[str] = []
    events: List[_SeqEvent] = []

    def _ensure_p(pid: str, label: Optional[str] = None, is_actor: bool = False) -> None:
        if pid not in participants:
            participants[pid] = _SeqParticipant(id=pid, label=label or pid, is_actor=is_actor)
            p_order.append(pid)
        else:
            if label:
                participants[pid].label = label
            if is_actor:
                participants[pid].is_actor = True

    for raw_ln in cleaned.split("\n"):
        s = raw_ln.strip()
        if not s or s.startswith("%%") or re.match(r"^sequenceDiagram\b", s, re.IGNORECASE):
            continue
        if re.match(r"^(?:autonumber|title)\b", s, re.IGNORECASE):
            continue

        # participant / actor
        m_pa = re.match(r"^(participant|actor)\s+([A-Za-z0-9_.\-]+)(?:\s+as\s+(.+))?$", s, re.IGNORECASE)
        if m_pa:
            is_act = m_pa.group(1).lower() == "actor"
            pid = m_pa.group(2).strip()
            lbl = _unquote_label(m_pa.group(3).strip()) if m_pa.group(3) else pid
            _ensure_p(pid, lbl, is_actor=is_act)
            continue

        # activate / deactivate
        m_act = re.match(r"^(activate|deactivate)\s+([A-Za-z0-9_.\-]+)$", s, re.IGNORECASE)
        if m_act:
            pid = m_act.group(2).strip()
            _ensure_p(pid)
            events.append(_SeqEvent(kind=m_act.group(1).lower(), dst=pid))
            continue

        # Note left of / right of / over
        m_note = re.match(
            r"^Note\s+(left of|right of|over)\s+([^:]+?)\s*:\s*(.*)$",
            s,
            re.IGNORECASE,
        )
        if m_note:
            pos_raw = m_note.group(1).lower()
            pos = "left" if "left" in pos_raw else ("right" if "right" in pos_raw else "over")
            tgts = [t.strip() for t in m_note.group(2).split(",") if t.strip()]
            for t in tgts:
                _ensure_p(t)
            events.append(_SeqEvent(kind="note", position=pos, targets=tgts, text=m_note.group(3).strip()))
            continue

        # Frame open: loop / alt / opt / par / critical / break / rect
        m_fr = re.match(r"^(loop|alt|opt|par|critical|break|rect)\b\s*(.*)$", s, re.IGNORECASE)
        if m_fr:
            events.append(_SeqEvent(kind="frame_start", frame_type=m_fr.group(1).lower(), text=m_fr.group(2).strip()))
            continue

        m_else = re.match(r"^(else|and|option)\b\s*(.*)$", s, re.IGNORECASE)
        if m_else:
            events.append(_SeqEvent(kind="frame_else", frame_type=m_else.group(1).lower(), text=m_else.group(2).strip()))
            continue

        if re.fullmatch(r"end", s, re.IGNORECASE):
            events.append(_SeqEvent(kind="frame_end"))
            continue

        # Message: A ->> B : text (supporting + / - activation suffixes and hyphenated IDs without swallowing `--`)
        m_msg = re.match(
            r"^([A-Za-z0-9_.\-]+?)\s*(-->>|->>|-->|->|--x|-x|--\)|-\))\s*([+-])?\s*([A-Za-z0-9_.][A-Za-z0-9_.\-]*)\s*:\s*(.*)$",
            s,
        )
        if m_msg:
            src = m_msg.group(1).strip()
            arr = m_msg.group(2).strip()
            act_flag = m_msg.group(3) or ""
            dst = m_msg.group(4).strip()
            msg_txt = m_msg.group(5).strip()
            _ensure_p(src)
            _ensure_p(dst)
            delta = 1 if act_flag == "+" else (-1 if act_flag == "-" else 0)
            events.append(_SeqEvent(kind="message", src=src, dst=dst, arrow=arr, text=msg_txt, activate_delta=delta))
            continue

    return [participants[pid] for pid in p_order], events


def _render_sequence_svg(participants: List[_SeqParticipant], events: List[_SeqEvent], theme: str, uid: str) -> str:
    pal = _palette_for(theme)
    if not participants:
        return _render_placeholder_svg("Empty sequenceDiagram", theme)

    # Size each participant header box
    p_widths: Dict[str, float] = {}
    for p in participants:
        lines = _split_label_lines(p.label, max_chars=24)
        w = max((_measure_text_px(ln, font_size=12.0, bold=True) for ln in lines), default=70.0) + 28.0
        p_widths[p.id] = max(108.0, w)

    # Ensure adjacent column gaps accommodate message labels
    p_idx = {p.id: i for i, p in enumerate(participants)}
    min_col_gap = 165.0
    col_gaps = [min_col_gap for _ in range(max(0, len(participants) - 1))]
    for i in range(len(col_gaps)):
        need_box = (p_widths[participants[i].id] + p_widths[participants[i + 1].id]) / 2.0 + 36.0
        col_gaps[i] = max(col_gaps[i], need_box)
    for ev in events:
        if ev.kind == "message" and ev.src != ev.dst and ev.src in p_idx and ev.dst in p_idx:
            i1, i2 = sorted((p_idx[ev.src], p_idx[ev.dst]))
            msg_w = _measure_text_px(ev.text, font_size=11.0) + 46.0
            span = i2 - i1
            per_gap = msg_w / max(1, span)
            for g in range(i1, i2):
                col_gaps[g] = max(col_gaps[g], per_gap)

    # Reserve horizontal margins for left/right notes and self-messages
    left_pad = max(90.0, p_widths[participants[0].id] / 2.0 + 32.0)
    right_pad = max(110.0, p_widths[participants[-1].id] / 2.0 + 48.0)
    for ev in events:
        if ev.kind == "note" and ev.targets:
            nw = max((_measure_text_px(ln, 11.0) for ln in _split_label_lines(ev.text, 28)), default=70.0) + 28.0
            if ev.position == "left" and ev.targets[0] == participants[0].id:
                left_pad = max(left_pad, nw + 42.0)
            elif ev.position == "right" and ev.targets[0] == participants[-1].id:
                right_pad = max(right_pad, nw + 42.0)
        elif ev.kind == "message" and ev.src == ev.dst and ev.src == participants[-1].id:
            sw = _measure_text_px(ev.text, 11.0) + 64.0
            right_pad = max(right_pad, sw)

    part_x: Dict[str, float] = {}
    cur_x = left_pad
    for i, p in enumerate(participants):
        part_x[p.id] = cur_x
        if i < len(col_gaps):
            cur_x += col_gaps[i]
    total_w = cur_x + right_pad

    has_actor = any(p.is_actor for p in participants)
    top_box_h = 62.0 if has_actor else 40.0
    top_y = 22.0
    lifeline_start_y = top_y + top_box_h

    # First pass: compute vertical timeline positions, activation intervals, and frame boxes
    cur_y = lifeline_start_y + 28.0
    placed_msgs: List[Tuple[float, _SeqEvent]] = []
    placed_notes: List[Tuple[float, float, _SeqEvent, List[str]]] = []
    frame_stack: List[Dict[str, Any]] = []
    closed_frames: List[Dict[str, Any]] = []
    active_starts: Dict[str, List[float]] = {p.id: [] for p in participants}
    activation_bars: List[Tuple[str, float, float, int]] = []  # (pid, y1, y2, depth)

    for ev in events:
        if ev.kind == "activate":
            active_starts.setdefault(ev.dst, []).append(cur_y - 10.0)
        elif ev.kind == "deactivate":
            stk = active_starts.get(ev.dst, [])
            if stk:
                y_start = stk.pop()
                activation_bars.append((ev.dst, y_start, cur_y, len(stk)))
        elif ev.kind == "frame_start":
            frame_stack.append({
                "type": ev.frame_type,
                "label": ev.text,
                "y_top": cur_y - 6.0,
                "elses": [],
                "depth": len(frame_stack),
            })
            cur_y += 30.0
        elif ev.kind == "frame_else":
            if frame_stack:
                frame_stack[-1]["elses"].append((cur_y, ev.frame_type, ev.text))
            cur_y += 28.0
        elif ev.kind == "frame_end":
            if frame_stack:
                fr = frame_stack.pop()
                fr["y_bot"] = cur_y + 8.0
                closed_frames.append(fr)
            cur_y += 22.0
        elif ev.kind == "note":
            wrap_lim = 48 if (ev.position == "over" and len(ev.targets) >= 2) else 32
            nlines = _split_label_lines(ev.text, max_chars=wrap_lim)
            nh = max(30.0, len(nlines) * 15.0 + 16.0)
            placed_notes.append((cur_y, nh, ev, nlines))
            cur_y += nh + 18.0
        elif ev.kind == "message":
            placed_msgs.append((cur_y, ev))
            if ev.activate_delta == 1:
                active_starts.setdefault(ev.dst, []).append(cur_y)
            elif ev.activate_delta == -1:
                stk = active_starts.get(ev.src, [])
                if stk:
                    y_start = stk.pop()
                    activation_bars.append((ev.src, y_start, cur_y, len(stk)))
            cur_y += 58.0 if ev.src == ev.dst else 46.0

    # Auto-close any unclosed frames or activations
    while frame_stack:
        fr = frame_stack.pop()
        fr["y_bot"] = cur_y + 8.0
        closed_frames.append(fr)
    for pid, stk in active_starts.items():
        while stk:
            y_start = stk.pop()
            activation_bars.append((pid, y_start, cur_y, len(stk)))

    lifeline_end_y = cur_y + 16.0
    total_h = lifeline_end_y + top_box_h + 24.0

    svg: List[str] = [
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {total_w:.1f} {total_h:.1f}" '
        f'width="{total_w:.0f}" height="{total_h:.0f}" '
        f'style="max-width:100%;height:auto;font-family:{FONT_FAMILY};">'
    ]
    svg.append("<defs>")
    svg.append(
        f'  <marker id="mw-{uid}-seq-solid" viewBox="0 0 10 10" refX="9" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M 0 1 L 10 5 L 0 9 z" fill="{pal["edge_stroke"]}"/></marker>'
    )
    svg.append(
        f'  <marker id="mw-{uid}-seq-open" viewBox="0 0 10 10" refX="9" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M 1 1 L 9 5 L 1 9" fill="none" stroke="{pal["edge_stroke"]}" stroke-width="1.6"/></marker>'
    )
    svg.append(
        f'  <marker id="mw-{uid}-seq-cross" viewBox="0 0 10 10" refX="5" refY="5" '
        f'markerWidth="8" markerHeight="8" orient="auto">'
        f'<path d="M 1 1 L 9 9 M 9 1 L 1 9" fill="none" stroke="{pal["edge_stroke"]}" stroke-width="1.8"/></marker>'
    )
    svg.append("</defs>")
    svg.append(f'<rect x="0" y="0" width="{total_w:.1f}" height="{total_h:.1f}" fill="{pal["bg"]}" rx="6"/>')

    # 1. Frames (outer -> inner)
    for fr in sorted(closed_frames, key=lambda f: f["depth"]):
        pad_d = fr["depth"] * 12.0
        fx = max(18.0, part_x[participants[0].id] - 60.0 + pad_d)
        fx2 = min(total_w - 18.0, part_x[participants[-1].id] + 60.0 - pad_d)
        fw = max(120.0, fx2 - fx)
        fy = fr["y_top"]
        fh = max(36.0, fr["y_bot"] - fy)
        svg.append(
            f'<rect x="{fx:.1f}" y="{fy:.1f}" width="{fw:.1f}" height="{fh:.1f}" rx="4" '
            f'fill="{pal["frame_fill"]}" fill-opacity="{pal["frame_fill_opacity"]}" '
            f'stroke="{pal["frame_stroke"]}" stroke-width="1.3"/>'
        )
        badge_txt = fr["type"].upper()
        bw = max(46.0, _measure_text_px(badge_txt, 10.0, bold=True) + 18.0)
        pts = f"{fx:.1f},{fy:.1f} {fx + bw:.1f},{fy:.1f} {fx + bw:.1f},{fy + 14:.1f} {fx + bw - 7:.1f},{fy + 20:.1f} {fx:.1f},{fy + 20:.1f}"
        svg.append(f'<polygon points="{pts}" fill="{pal["frame_badge_fill"]}"/>')
        svg.append(
            f'<text x="{fx + (bw - 4) / 2.0:.1f}" y="{fy + 13.5:.1f}" font-size="10" font-weight="700" '
            f'text-anchor="middle" fill="{pal["frame_badge_text"]}">{_xml_safe(badge_txt)}</text>'
        )
        if fr["label"]:
            svg.append(
                f'<text x="{fx + bw + 8:.1f}" y="{fy + 14:.1f}" font-size="11" font-weight="600" '
                f'fill="{pal["subgraph_title"]}">[{_xml_safe(fr["label"])}]</text>'
            )
        for ey, _ek, elbl in fr["elses"]:
            svg.append(
                f'<line x1="{fx:.1f}" y1="{ey:.1f}" x2="{fx + fw:.1f}" y2="{ey:.1f}" '
                f'stroke="{pal["frame_stroke"]}" stroke-width="1.1" stroke-dasharray="5,4"/>'
            )
            if elbl:
                svg.append(
                    f'<text x="{fx + 10:.1f}" y="{ey + 14:.1f}" font-size="10.5" font-weight="600" '
                    f'fill="{pal["subgraph_title"]}">[{_xml_safe(elbl)}]</text>'
                )

    # 2. Lifelines & top/bottom participant boxes
    def _draw_participant_box(p: _SeqParticipant, box_y: float) -> None:
        cx = part_x[p.id]
        bw = p_widths[p.id]
        if p.is_actor:
            # Stick figure + label below
            hy = box_y + 11.0
            svg.append(f'<circle cx="{cx:.1f}" cy="{hy:.1f}" r="7" fill="{pal["node_fill"]}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>')
            svg.append(f'<line x1="{cx:.1f}" y1="{hy + 7:.1f}" x2="{cx:.1f}" y2="{hy + 23:.1f}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>')
            svg.append(f'<line x1="{cx - 11:.1f}" y1="{hy + 13:.1f}" x2="{cx + 11:.1f}" y2="{hy + 13:.1f}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>')
            svg.append(f'<line x1="{cx:.1f}" y1="{hy + 23:.1f}" x2="{cx - 9:.1f}" y2="{hy + 35:.1f}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>')
            svg.append(f'<line x1="{cx:.1f}" y1="{hy + 23:.1f}" x2="{cx + 9:.1f}" y2="{hy + 35:.1f}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>')
            svg.append(
                f'<text x="{cx:.1f}" y="{box_y + top_box_h - 6:.1f}" font-size="12" font-weight="700" '
                f'text-anchor="middle" fill="{pal["node_text"]}">{_xml_safe(p.label)}</text>'
            )
        else:
            bh = 38.0
            by = box_y + (top_box_h - bh) / 2.0
            svg.append(
                f'<rect x="{cx - bw / 2.0:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" '
                f'rx="5" fill="{pal["node_fill"]}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>'
            )
            svg.append(
                f'<text x="{cx:.1f}" y="{by + bh / 2.0 + 4.5:.1f}" font-size="12" font-weight="700" '
                f'text-anchor="middle" fill="{pal["node_text"]}">{_xml_safe(p.label)}</text>'
            )

    for p in participants:
        cx = part_x[p.id]
        svg.append(
            f'<line x1="{cx:.1f}" y1="{lifeline_start_y:.1f}" x2="{cx:.1f}" y2="{lifeline_end_y:.1f}" '
            f'stroke="{pal["lifeline"]}" stroke-width="1.3" stroke-dasharray="5,4"/>'
        )
        _draw_participant_box(p, top_y)
        _draw_participant_box(p, lifeline_end_y)

    # 3. Activation bars
    for pid, y1, y2, depth in activation_bars:
        cx = part_x[pid] + depth * 4.0
        bh = max(14.0, y2 - y1)
        svg.append(
            f'<rect x="{cx - 5.0:.1f}" y="{y1:.1f}" width="10" height="{bh:.1f}" rx="2" '
            f'fill="{pal["activation_fill"]}" stroke="{pal["activation_stroke"]}" stroke-width="1.2"/>'
        )

    # 4. Messages
    for y, ev in placed_msgs:
        x1 = part_x[ev.src]
        x2 = part_x[ev.dst]
        dashed = ' stroke-dasharray="6,4"' if ev.arrow.startswith("--") else ""
        if ev.arrow.endswith("x"):
            marker = f' marker-end="url(#mw-{uid}-seq-cross)"'
        elif ev.arrow.endswith(">>") or ev.arrow.endswith(")"):
            marker = f' marker-end="url(#mw-{uid}-seq-solid)"'
        else:
            marker = f' marker-end="url(#mw-{uid}-seq-open)"'

        if ev.src == ev.dst:
            loop_w = 38.0
            loop_h = 26.0
            d_self = f"M {x1 + 5:.1f} {y:.1f} L {x1 + loop_w:.1f} {y:.1f} L {x1 + loop_w:.1f} {y + loop_h:.1f} L {x1 + 5:.1f} {y + loop_h:.1f}"
            svg.append(f'<path d="{d_self}" fill="none" stroke="{pal["edge_stroke"]}" stroke-width="1.6"{dashed}{marker}/>')
            if ev.text:
                svg.append(
                    f'<text x="{x1 + loop_w + 6:.1f}" y="{y + loop_h / 2.0 + 4:.1f}" font-size="11" '
                    f'fill="{pal["edge_label_text"]}">{_xml_safe(ev.text)}</text>'
                )
        else:
            dx_dir = 1.0 if x2 > x1 else -1.0
            sx = x1 + dx_dir * 5.0
            ex = x2 - dx_dir * 5.0
            svg.append(
                f'<line x1="{sx:.1f}" y1="{y:.1f}" x2="{ex:.1f}" y2="{y:.1f}" '
                f'stroke="{pal["edge_stroke"]}" stroke-width="1.6"{dashed}{marker}/>'
            )
            if ev.text:
                mx = (sx + ex) / 2.0
                tw = _measure_text_px(ev.text, 11.0) + 10.0
                svg.append(
                    f'<rect x="{mx - tw / 2.0:.1f}" y="{y - 19:.1f}" width="{tw:.1f}" height="15" '
                    f'rx="3" fill="{pal["bg"]}" fill-opacity="0.88"/>'
                )
                svg.append(
                    f'<text x="{mx:.1f}" y="{y - 8:.1f}" font-size="11" font-weight="500" '
                    f'text-anchor="middle" fill="{pal["edge_label_text"]}">{_xml_safe(ev.text)}</text>'
                )

    # 5. Notes
    for ny, nh, ev, nlines in placed_notes:
        nw = max((_measure_text_px(ln, 10.8) for ln in nlines), default=72.0) + 24.0
        if ev.position == "over" and ev.targets:
            xs = [part_x[t] for t in ev.targets if t in part_x]
            if len(xs) >= 2:
                nx = min(xs) - 36.0
                nw = max(nw, max(xs) - min(xs) + 72.0)
            else:
                nx = (xs[0] if xs else 80.0) - nw / 2.0
        elif ev.position == "left" and ev.targets and ev.targets[0] in part_x:
            nx = part_x[ev.targets[0]] - nw - 16.0
        else:
            anchor = part_x[ev.targets[0]] if (ev.targets and ev.targets[0] in part_x) else 80.0
            nx = anchor + 16.0
        nx = max(12.0, min(total_w - nw - 12.0, nx))
        fold = 9.0
        pts = (
            f"{nx:.1f},{ny:.1f} {nx + nw - fold:.1f},{ny:.1f} {nx + nw:.1f},{ny + fold:.1f} "
            f"{nx + nw:.1f},{ny + nh:.1f} {nx:.1f},{ny + nh:.1f}"
        )
        svg.append(f'<polygon points="{pts}" fill="{pal["note_fill"]}" stroke="{pal["note_stroke"]}" stroke-width="1.2"/>')
        svg.append(
            f'<polyline points="{nx + nw - fold:.1f},{ny:.1f} {nx + nw - fold:.1f},{ny + fold:.1f} {nx + nw:.1f},{ny + fold:.1f}" '
            f'fill="none" stroke="{pal["note_stroke"]}" stroke-width="1.0"/>'
        )
        for li, ln in enumerate(nlines):
            svg.append(
                f'<text x="{nx + nw / 2.0:.1f}" y="{ny + 18.0 + li * 15.0:.1f}" font-size="10.8" '
                f'text-anchor="middle" fill="{pal["note_text"]}">{_xml_safe(ln)}</text>'
            )

    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 3. STATE DIAGRAM (`stateDiagram-v2` / `stateDiagram`) PARSER & SVG RENDERER
# =============================================================================

@dataclass
class _StateNode:
    id: str
    label: str
    kind: str = "state"  # state | start | end | choice | fork | join
    descriptions: List[str] = field(default_factory=list)
    parent_id: Optional[str] = None
    is_composite: bool = False
    child_states: List[str] = field(default_factory=list)
    x: float = 0.0
    y: float = 0.0
    width: float = 110.0
    height: float = 42.0


@dataclass
class _StateEdge:
    src: str
    dst: str
    label: str = ""


def _parse_state_diagram(code: str) -> Tuple[str, Dict[str, _StateNode], List[_StateEdge], List[str]]:
    cleaned = _strip_frontmatter_and_init(code)
    direction = "TD"
    states: Dict[str, _StateNode] = {}
    edges: List[_StateEdge] = []
    root_states: List[str] = []
    comp_stack: List[str] = []
    pseudo_counter = 0

    def _ensure_state(sid: str, label: Optional[str] = None, kind: str = "state") -> _StateNode:
        parent = comp_stack[-1] if comp_stack else None
        if sid not in states:
            st = _StateNode(id=sid, label=label or sid, kind=kind, parent_id=parent)
            states[sid] = st
            if parent is not None:
                if sid not in states[parent].child_states:
                    states[parent].child_states.append(sid)
            else:
                if sid not in root_states:
                    root_states.append(sid)
        else:
            st = states[sid]
            if label:
                st.label = label
            if kind != "state":
                st.kind = kind
        return st

    def _resolve_endpoint(tok: str, is_source: bool) -> str:
        nonlocal pseudo_counter
        t = tok.strip()
        if t == "[*]":
            pseudo_counter += 1
            parent_tag = comp_stack[-1] if comp_stack else "root"
            kind = "start" if is_source else "end"
            pid = f"__{kind}_{parent_tag}_{pseudo_counter}"
            _ensure_state(pid, label="", kind=kind)
            return pid
        _ensure_state(t)
        return t

    for raw_ln in cleaned.split("\n"):
        s = raw_ln.strip()
        if not s or s.startswith("%%") or re.match(r"^stateDiagram(?:-v2)?\b", s, re.IGNORECASE):
            continue
        if re.match(r"^note\b", s, re.IGNORECASE) or s.lower() == "end note":
            continue

        m_dir = re.match(r"^direction\s+(TD|TB|BT|LR|RL)\b", s, re.IGNORECASE)
        if m_dir:
            dval = m_dir.group(1).upper()
            direction = "TD" if dval == "TB" else dval
            continue

        # Composite state close `}`
        if s == "}":
            if comp_stack:
                comp_stack.pop()
            continue

        # Composite state open: `state "Title" as CompId {` or `state CompId {`
        m_comp_as = re.match(r'^state\s+"([^"]+)"\s+as\s+([A-Za-z0-9_.\-]+)\s*\{$', s, re.IGNORECASE)
        if m_comp_as:
            st = _ensure_state(m_comp_as.group(2).strip(), label=m_comp_as.group(1).strip())
            st.is_composite = True
            comp_stack.append(st.id)
            continue

        m_comp = re.match(r"^state\s+([A-Za-z0-9_.\-]+)\s*\{$", s, re.IGNORECASE)
        if m_comp:
            st = _ensure_state(m_comp.group(1).strip())
            st.is_composite = True
            comp_stack.append(st.id)
            continue

        # Choice / fork / join stereotype
        m_stereo = re.match(r"^state\s+([A-Za-z0-9_.\-]+)\s+<<(choice|fork|join)>>$", s, re.IGNORECASE)
        if m_stereo:
            _ensure_state(m_stereo.group(1).strip(), kind=m_stereo.group(2).lower())
            continue

        # State alias: `state "Description" as s1`
        m_alias = re.match(r'^state\s+"([^"]+)"\s+as\s+([A-Za-z0-9_.\-]+)$', s, re.IGNORECASE)
        if m_alias:
            _ensure_state(m_alias.group(2).strip(), label=m_alias.group(1).strip())
            continue

        # Transition: `A --> B : label` or `A-->B` (non-greedy src so `A-->B` never splits as `A-` + `->`)
        m_tr = re.match(
            r"^(\[\*\]|[A-Za-z0-9_.\-]+?)\s*(?:-->|->)\s*(\[\*\]|[A-Za-z0-9_.][A-Za-z0-9_.\-]*)(?:\s*:\s*(.*))?$",
            s,
        )
        if m_tr:
            src_id = _resolve_endpoint(m_tr.group(1), is_source=True)
            dst_id = _resolve_endpoint(m_tr.group(2), is_source=False)
            lbl = (m_tr.group(3) or "").strip()
            edges.append(_StateEdge(src=src_id, dst=dst_id, label=lbl))
            continue

        # State description: `s1 : Some detail`
        m_desc = re.match(r"^([A-Za-z0-9_.\-]+)\s*:\s*(.+)$", s)
        if m_desc:
            st = _ensure_state(m_desc.group(1).strip())
            st.descriptions.append(m_desc.group(2).strip())
            continue

    return direction, states, edges, root_states


def _render_state_diagram_svg(
    direction: str,
    states: Dict[str, _StateNode],
    edges: List[_StateEdge],
    root_states: List[str],
    theme: str,
    uid: str,
) -> str:
    pal = _palette_for(theme)
    if not states:
        return _render_placeholder_svg("Empty stateDiagram", theme)

    # Size leaf states
    for st in states.values():
        if st.is_composite:
            continue
        if st.kind in ("start", "end"):
            st.width, st.height = 24.0, 24.0
        elif st.kind == "choice":
            st.width, st.height = 34.0, 34.0
        elif st.kind in ("fork", "join"):
            st.width, st.height = (80.0, 10.0) if direction in ("TD", "BT") else (10.0, 80.0)
        else:
            title_lines = _split_label_lines(st.label, max_chars=30)
            max_w = max((_measure_text_px(ln, 12.0, bold=True) for ln in title_lines), default=50.0)
            desc_h = 0.0
            for d in st.descriptions:
                for dl in _split_label_lines(d, max_chars=34):
                    max_w = max(max_w, _measure_text_px(dl, 10.8))
                    desc_h += 15.0
            st.width = max(100.0, max_w + 30.0)
            st.height = max(40.0, len(title_lines) * 16.0 + 18.0 + (desc_h + 10.0 if desc_h > 0 else 0.0))

    rel_pos: Dict[str, Tuple[float, float]] = {}
    PAD_X, PAD_TOP, PAD_BOT = 24.0, 38.0, 22.0

    def _direct_child(sid: str, container_id: Optional[str]) -> Optional[str]:
        cur: Optional[str] = sid
        seen: Set[str] = set()
        while cur is not None and cur not in seen and cur in states:
            seen.add(cur)
            if states[cur].parent_id == container_id:
                return cur
            cur = states[cur].parent_id
        return None

    def _layout_container(container_id: Optional[str]) -> Tuple[float, float]:
        children = root_states if container_id is None else states[container_id].child_states
        for cid in children:
            if states[cid].is_composite:
                cw, ch = _layout_container(cid)
                title_w = _measure_text_px(states[cid].label, 12.5, bold=True) + 2 * PAD_X
                states[cid].width = max(cw + 2 * PAD_X, title_w, 150.0)
                states[cid].height = max(ch + PAD_TOP + PAD_BOT, 80.0)

        items = [_LayoutItem(id=cid, width=states[cid].width, height=states[cid].height) for cid in children]
        if not items:
            return (120.0, 40.0)
        item_set = set(children)
        proj_edges: List[Tuple[str, str]] = []
        has_lbl = False
        for e in edges:
            u = _direct_child(e.src, container_id)
            v = _direct_child(e.dst, container_id)
            if u and v and u != v and u in item_set and v in item_set:
                proj_edges.append((u, v))
                if e.label:
                    has_lbl = True
        cw, ch = _sugiyama_layout(items, proj_edges, direction=direction, layer_gap=(66.0 if has_lbl else 52.0), sibling_gap=36.0)
        for it in items:
            rel_pos[it.id] = (it.x, it.y)
        return (cw, ch)

    root_w, root_h = _layout_container(None)
    MARGIN = 30.0

    def _materialize(container_id: Optional[str], off_x: float, off_y: float) -> None:
        children = root_states if container_id is None else states[container_id].child_states
        for cid in children:
            rx, ry = rel_pos.get(cid, (0.0, 0.0))
            st = states[cid]
            st.x = off_x + rx
            st.y = off_y + ry
            if st.is_composite:
                _materialize(cid, st.x + PAD_X, st.y + PAD_TOP)

    _materialize(None, MARGIN, MARGIN)

    canvas_w = max(240.0, root_w + 2 * MARGIN)
    canvas_h = max(120.0, root_h + 2 * MARGIN)

    svg: List[str] = [
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {canvas_w:.1f} {canvas_h:.1f}" '
        f'width="{canvas_w:.0f}" height="{canvas_h:.0f}" '
        f'style="max-width:100%;height:auto;font-family:{FONT_FAMILY};">'
    ]
    svg.append("<defs>")
    svg.append(
        f'  <marker id="mw-{uid}-st-arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M 0 1.5 L 10 5 L 0 8.5 z" fill="{pal["edge_stroke"]}"/></marker>'
    )
    svg.append("</defs>")
    svg.append(f'<rect x="0" y="0" width="{canvas_w:.1f}" height="{canvas_h:.1f}" fill="{pal["bg"]}" rx="6"/>')

    # Draw composite states first (outer -> inner)
    def _draw_composites(ids: List[str]) -> None:
        for cid in ids:
            st = states[cid]
            if st.is_composite:
                svg.append(
                    f'<rect x="{st.x:.1f}" y="{st.y:.1f}" width="{st.width:.1f}" height="{st.height:.1f}" '
                    f'rx="12" fill="{pal["state_comp_fill"]}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>'
                )
                svg.append(
                    f'<line x1="{st.x:.1f}" y1="{st.y + 28:.1f}" x2="{st.x + st.width:.1f}" y2="{st.y + 28:.1f}" '
                    f'stroke="{pal["node_stroke"]}" stroke-width="1.0"/>'
                )
                svg.append(
                    f'<text x="{st.x + st.width / 2.0:.1f}" y="{st.y + 19:.1f}" font-size="12.5" font-weight="700" '
                    f'text-anchor="middle" fill="{pal["subgraph_title"]}">{_xml_safe(st.label)}</text>'
                )
                _draw_composites(st.child_states)

    _draw_composites(root_states)

    # Draw transitions
    label_svg: List[str] = []
    is_h = direction in ("LR", "RL")
    for e in edges:
        if e.src not in states or e.dst not in states:
            continue
        s1, s2 = states[e.src], states[e.dst]
        cx1, cy1 = s1.x + s1.width / 2.0, s1.y + s1.height / 2.0
        cx2, cy2 = s2.x + s2.width / 2.0, s2.y + s2.height / 2.0
        if e.src == e.dst:
            sx, sy = s1.x + s1.width, cy1 - 8
            ex, ey = s1.x + s1.width, cy1 + 8
            d_path = f"M {sx:.1f} {sy:.1f} C {sx + 34:.1f} {sy - 20:.1f}, {ex + 34:.1f} {ey + 20:.1f}, {ex:.1f} {ey:.1f}"
            mx, my = sx + 30.0, cy1
        elif not is_h:
            if cy2 >= cy1:
                sx, sy = cx1, s1.y + s1.height
                ex, ey = cx2, s2.y
                co = max(20.0, abs(ey - sy) * 0.45)
                d_path = f"M {sx:.1f} {sy:.1f} C {sx:.1f} {sy + co:.1f}, {ex:.1f} {ey - co:.1f}, {ex:.1f} {ey:.1f}"
                mx, my = (sx + ex) / 2.0, (sy + ey) / 2.0
            else:
                sx, sy = s1.x + s1.width, cy1
                ex, ey = s2.x + s2.width, cy2
                bow = 36.0
                d_path = f"M {sx:.1f} {sy:.1f} C {sx + bow:.1f} {sy:.1f}, {ex + bow:.1f} {ey:.1f}, {ex:.1f} {ey:.1f}"
                mx, my = (sx + ex) / 2.0 + bow * 0.72, (sy + ey) / 2.0
        else:
            if cx2 >= cx1:
                sx, sy = s1.x + s1.width, cy1
                ex, ey = s2.x, cy2
                co = max(20.0, abs(ex - sx) * 0.45)
                d_path = f"M {sx:.1f} {sy:.1f} C {sx + co:.1f} {sy:.1f}, {ex - co:.1f} {ey:.1f}, {ex:.1f} {ey:.1f}"
                mx, my = (sx + ex) / 2.0, (sy + ey) / 2.0
            else:
                sx, sy = cx1, s1.y
                ex, ey = cx2, s2.y
                bow = -34.0
                d_path = f"M {sx:.1f} {sy:.1f} C {sx:.1f} {sy + bow:.1f}, {ex:.1f} {ey + bow:.1f}, {ex:.1f} {ey:.1f}"
                mx, my = (sx + ex) / 2.0, (sy + ey) / 2.0 + bow * 0.72

        svg.append(
            f'<path d="{d_path}" fill="none" stroke="{pal["edge_stroke"]}" stroke-width="1.5" '
            f'marker-end="url(#mw-{uid}-st-arrow)"/>'
        )
        if e.label:
            tw = _measure_text_px(e.label, 10.5) + 14.0
            label_svg.append(
                f'<rect x="{mx - tw / 2.0:.1f}" y="{my - 10:.1f}" width="{tw:.1f}" height="20" '
                f'rx="4" fill="{pal["edge_label_bg"]}" stroke="{pal["edge_label_border"]}" stroke-width="0.9"/>'
            )
            label_svg.append(
                f'<text x="{mx:.1f}" y="{my + 3.5:.1f}" font-size="10.5" text-anchor="middle" '
                f'fill="{pal["edge_label_text"]}">{_xml_safe(e.label)}</text>'
            )

    # Draw leaf states
    for st in states.values():
        if st.is_composite:
            continue
        cx, cy = st.x + st.width / 2.0, st.y + st.height / 2.0
        if st.kind == "start":
            svg.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="9" fill="{pal["state_dot"]}"/>')
        elif st.kind == "end":
            svg.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="11" fill="{pal["bg"]}" stroke="{pal["state_dot"]}" stroke-width="2"/>')
            svg.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6.5" fill="{pal["state_dot"]}"/>')
        elif st.kind == "choice":
            pts = f"{cx:.1f},{st.y:.1f} {st.x + st.width:.1f},{cy:.1f} {cx:.1f},{st.y + st.height:.1f} {st.x:.1f},{cy:.1f}"
            svg.append(f'<polygon points="{pts}" fill="{pal["node_fill"]}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>')
        elif st.kind in ("fork", "join"):
            svg.append(f'<rect x="{st.x:.1f}" y="{st.y:.1f}" width="{st.width:.1f}" height="{st.height:.1f}" rx="3" fill="{pal["state_dot"]}"/>')
        else:
            svg.append(
                f'<rect x="{st.x:.1f}" y="{st.y:.1f}" width="{st.width:.1f}" height="{st.height:.1f}" '
                f'rx="10" fill="{pal["node_fill"]}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>'
            )
            tlines = _split_label_lines(st.label, max_chars=30)
            if st.descriptions:
                ty = st.y + 18.0
                for ln in tlines:
                    svg.append(
                        f'<text x="{cx:.1f}" y="{ty:.1f}" font-size="12" font-weight="700" '
                        f'text-anchor="middle" fill="{pal["node_text"]}">{_xml_safe(ln)}</text>'
                    )
                    ty += 16.0
                div_y = ty - 6.0
                svg.append(f'<line x1="{st.x:.1f}" y1="{div_y:.1f}" x2="{st.x + st.width:.1f}" y2="{div_y:.1f}" stroke="{pal["divider"]}" stroke-width="1"/>')
                dy = div_y + 14.0
                for d in st.descriptions:
                    for dl in _split_label_lines(d, max_chars=34):
                        svg.append(
                            f'<text x="{st.x + 12:.1f}" y="{dy:.1f}" font-size="10.8" '
                            f'fill="{pal["edge_label_text"]}">{_xml_safe(dl)}</text>'
                        )
                        dy += 15.0
            else:
                start_y = cy - ((len(tlines) - 1) * 16.0) / 2.0 + 4.0
                for li, ln in enumerate(tlines):
                    svg.append(
                        f'<text x="{cx:.1f}" y="{start_y + li * 16.0:.1f}" font-size="12" font-weight="600" '
                        f'text-anchor="middle" fill="{pal["node_text"]}">{_xml_safe(ln)}</text>'
                    )

    svg.extend(label_svg)
    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 4. CLASS DIAGRAM PARSER & UML SVG RENDERER
# =============================================================================

@dataclass
class _ClassDef:
    name: str
    display_name: str
    stereotypes: List[str] = field(default_factory=list)
    fields: List[str] = field(default_factory=list)
    methods: List[str] = field(default_factory=list)
    x: float = 0.0
    y: float = 0.0
    width: float = 140.0
    height: float = 64.0


@dataclass
class _ClassRel:
    left: str
    right: str
    op: str
    label: str = ""
    left_card: str = ""
    right_card: str = ""


_CLASS_REL_RE = re.compile(
    r'^([A-Za-z0-9_~]+)\s*(?:"([^"]*)")?\s*'
    r'(<\|--|--\|>|<\|\.\.|\.\.\|>|\*--|--\*|o--|--o|-->|<--|\.\.>|\.\.|<\.\.|--)\s*'
    r'(?:"([^"]*)")?\s*([A-Za-z0-9_~]+)(?:\s*:\s*(.*))?$'
)


def _parse_class_diagram(code: str) -> Tuple[str, Dict[str, _ClassDef], List[_ClassRel]]:
    cleaned = _strip_frontmatter_and_init(code)
    direction = "TD"
    classes: Dict[str, _ClassDef] = {}
    rels: List[_ClassRel] = []
    cur_class: Optional[_ClassDef] = None

    def _ensure_cls(name: str, display: Optional[str] = None) -> _ClassDef:
        key = name.strip()
        if key not in classes:
            classes[key] = _ClassDef(name=key, display_name=display or key)
        elif display:
            classes[key].display_name = display
        return classes[key]

    def _add_member(cls_obj: _ClassDef, member: str) -> None:
        m = member.strip()
        if not m:
            return
        m_st = re.fullmatch(r"<<([^>]+)>>", m)
        if m_st:
            st_lbl = m_st.group(1).strip()
            if st_lbl not in cls_obj.stereotypes:
                cls_obj.stereotypes.append(st_lbl)
            return
        if "(" in m and ")" in m:
            cls_obj.methods.append(m)
        else:
            cls_obj.fields.append(m)

    for raw_ln in cleaned.split("\n"):
        s = raw_ln.strip()
        if not s or s.startswith("%%") or re.match(r"^classDiagram\b", s, re.IGNORECASE):
            continue
        m_dir = re.match(r"^direction\s+(TD|TB|BT|LR|RL)\b", s, re.IGNORECASE)
        if m_dir:
            dval = m_dir.group(1).upper()
            direction = "TD" if dval == "TB" else dval
            continue

        if cur_class is not None:
            if s == "}":
                cur_class = None
            else:
                _add_member(cur_class, s)
            continue

        # Block class open: `class Name {` or `class Name["Label"] {`
        m_copen = re.match(r'^class\s+([A-Za-z0-9_~]+)(?:\s*\["([^"]+)"\])?\s*\{$', s)
        if m_copen:
            cur_class = _ensure_cls(m_copen.group(1), m_copen.group(2))
            continue

        # Single-line empty class: `class Name {}` or `class Name`
        m_csingle = re.match(r'^class\s+([A-Za-z0-9_~]+)(?:\s*\["([^"]+)"\])?(?:\s*\{\s*\})?$', s)
        if m_csingle:
            _ensure_cls(m_csingle.group(1), m_csingle.group(2))
            continue

        # External stereotype: `<<interface>> Shape`
        m_ext_st = re.match(r"^<<([^>]+)>>\s+([A-Za-z0-9_~]+)$", s)
        if m_ext_st:
            cobj = _ensure_cls(m_ext_st.group(2))
            if m_ext_st.group(1).strip() not in cobj.stereotypes:
                cobj.stereotypes.append(m_ext_st.group(1).strip())
            continue

        # Relationship
        m_rel = _CLASS_REL_RE.match(s)
        if m_rel:
            l_name, l_card, op, r_card, r_name, lbl = (
                m_rel.group(1),
                m_rel.group(2) or "",
                m_rel.group(3),
                m_rel.group(4) or "",
                m_rel.group(5),
                (m_rel.group(6) or "").strip(),
            )
            _ensure_cls(l_name)
            _ensure_cls(r_name)
            rels.append(_ClassRel(left=l_name, right=r_name, op=op, label=lbl, left_card=l_card, right_card=r_card))
            continue

        # Inline member: `ClassName : +int field`
        m_mem = re.match(r"^([A-Za-z0-9_~]+)\s*:\s*(.+)$", s)
        if m_mem:
            cobj = _ensure_cls(m_mem.group(1))
            _add_member(cobj, m_mem.group(2))
            continue

    return direction, classes, rels


def _render_class_diagram_svg(
    direction: str,
    classes: Dict[str, _ClassDef],
    rels: List[_ClassRel],
    theme: str,
    uid: str,
) -> str:
    pal = _palette_for(theme)
    if not classes:
        return _render_placeholder_svg("Empty classDiagram", theme)

    HEADER_LINE = 18.0
    ROW_H = 17.0
    for cls_obj in classes.values():
        w = _measure_text_px(cls_obj.display_name, 12.5, bold=True) + 32.0
        for st in cls_obj.stereotypes:
            w = max(w, _measure_text_px(f"«{st}»", 10.5) + 28.0)
        for f_txt in cls_obj.fields:
            w = max(w, _measure_text_px(f_txt, 11.0) + 28.0)
        for m_txt in cls_obj.methods:
            w = max(w, _measure_text_px(m_txt, 11.0) + 28.0)
        cls_obj.width = max(145.0, w)
        hdr_h = 16.0 + HEADER_LINE + len(cls_obj.stereotypes) * 15.0
        fld_h = max(12.0, len(cls_obj.fields) * ROW_H + 10.0) if (cls_obj.fields or cls_obj.methods) else 0.0
        mth_h = max(12.0, len(cls_obj.methods) * ROW_H + 10.0) if (cls_obj.fields or cls_obj.methods) else 0.0
        cls_obj.height = hdr_h + fld_h + mth_h

    items = [_LayoutItem(id=c.name, width=c.width, height=c.height) for c in classes.values()]
    # Orient DAG edges so base classes / aggregates sit above derived / part classes
    dag_edges: List[Tuple[str, str]] = []
    for r in rels:
        if r.op in ("--|>", "..|>", "<--", "<..", "--*", "--o"):
            dag_edges.append((r.right, r.left))
        else:
            dag_edges.append((r.left, r.right))

    tw, th = _sugiyama_layout(items, dag_edges, direction=direction, layer_gap=70.0, sibling_gap=44.0)
    MARGIN = 34.0
    for it in items:
        classes[it.id].x = it.x + MARGIN
        classes[it.id].y = it.y + MARGIN

    canvas_w = max(260.0, tw + 2 * MARGIN)
    canvas_h = max(140.0, th + 2 * MARGIN)

    svg: List[str] = [
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {canvas_w:.1f} {canvas_h:.1f}" '
        f'width="{canvas_w:.0f}" height="{canvas_h:.0f}" '
        f'style="max-width:100%;height:auto;font-family:{FONT_FAMILY};">'
    ]
    svg.append("<defs>")
    # Hollow inheritance triangle
    svg.append(
        f'  <marker id="mw-{uid}-inh" viewBox="0 0 12 12" refX="11" refY="6" '
        f'markerWidth="10" markerHeight="10" orient="auto-start-reverse">'
        f'<path d="M 1 1 L 11 6 L 1 11 z" fill="{pal["bg"]}" stroke="{pal["edge_stroke"]}" stroke-width="1.4"/></marker>'
    )
    # Filled composition diamond
    svg.append(
        f'  <marker id="mw-{uid}-comp" viewBox="0 0 14 10" refX="13" refY="5" '
        f'markerWidth="11" markerHeight="8" orient="auto-start-reverse">'
        f'<path d="M 1 5 L 7 1 L 13 5 L 7 9 z" fill="{pal["edge_stroke"]}" stroke="{pal["edge_stroke"]}" stroke-width="1.2"/></marker>'
    )
    # Hollow aggregation diamond
    svg.append(
        f'  <marker id="mw-{uid}-agg" viewBox="0 0 14 10" refX="13" refY="5" '
        f'markerWidth="11" markerHeight="8" orient="auto-start-reverse">'
        f'<path d="M 1 5 L 7 1 L 13 5 L 7 9 z" fill="{pal["bg"]}" stroke="{pal["edge_stroke"]}" stroke-width="1.3"/></marker>'
    )
    # Association arrow
    svg.append(
        f'  <marker id="mw-{uid}-assoc" viewBox="0 0 10 10" refX="9" refY="5" '
        f'markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
        f'<path d="M 1 1 L 9 5 L 1 9" fill="none" stroke="{pal["edge_stroke"]}" stroke-width="1.6"/></marker>'
    )
    svg.append("</defs>")
    svg.append(f'<rect x="0" y="0" width="{canvas_w:.1f}" height="{canvas_h:.1f}" fill="{pal["bg"]}" rx="6"/>')

    # Draw relationships
    rel_labels_svg: List[str] = []
    for r in rels:
        c1, c2 = classes[r.left], classes[r.right]
        cx1, cy1 = c1.x + c1.width / 2.0, c1.y + c1.height / 2.0
        cx2, cy2 = c2.x + c2.width / 2.0, c2.y + c2.height / 2.0
        dx, dy = cx2 - cx1, cy2 - cy1

        # Compute clean box-boundary connection points
        if abs(dy) >= abs(dx):
            if dy >= 0:
                sx, sy = cx1, c1.y + c1.height
                ex, ey = cx2, c2.y
            else:
                sx, sy = cx1, c1.y
                ex, ey = cx2, c2.y + c2.height
            co = max(22.0, abs(ey - sy) * 0.42)
            cy_s = sy + co if dy >= 0 else sy - co
            cy_e = ey - co if dy >= 0 else ey + co
            d_path = f"M {sx:.1f} {sy:.1f} C {sx:.1f} {cy_s:.1f}, {ex:.1f} {cy_e:.1f}, {ex:.1f} {ey:.1f}"
        else:
            if dx >= 0:
                sx, sy = c1.x + c1.width, cy1
                ex, ey = c2.x, cy2
            else:
                sx, sy = c1.x, cy1
                ex, ey = c2.x + c2.width, cy2
            co = max(22.0, abs(ex - sx) * 0.42)
            cx_s = sx + co if dx >= 0 else sx - co
            cx_e = ex - co if dx >= 0 else ex + co
            d_path = f"M {sx:.1f} {sy:.1f} C {cx_s:.1f} {sy:.1f}, {cx_e:.1f} {ey:.1f}, {ex:.1f} {ey:.1f}"

        dash = ' stroke-dasharray="5,4"' if ".." in r.op else ""
        m_start = ""
        m_end = ""
        if r.op in ("<|--", "<|.."):
            m_start = f' marker-start="url(#mw-{uid}-inh)"'
        elif r.op in ("--|>", "..|>"):
            m_end = f' marker-end="url(#mw-{uid}-inh)"'
        elif r.op == "*--":
            m_start = f' marker-start="url(#mw-{uid}-comp)"'
        elif r.op == "--*":
            m_end = f' marker-end="url(#mw-{uid}-comp)"'
        elif r.op == "o--":
            m_start = f' marker-start="url(#mw-{uid}-agg)"'
        elif r.op == "--o":
            m_end = f' marker-end="url(#mw-{uid}-agg)"'
        elif r.op in ("-->", "..>"):
            m_end = f' marker-end="url(#mw-{uid}-assoc)"'
        elif r.op in ("<--", "<.."):
            m_start = f' marker-start="url(#mw-{uid}-assoc)"'

        svg.append(f'<path d="{d_path}" fill="none" stroke="{pal["edge_stroke"]}" stroke-width="1.5"{dash}{m_start}{m_end}/>')

        mx, my = (sx + ex) / 2.0, (sy + ey) / 2.0
        if r.label:
            tw = _measure_text_px(r.label, 10.5) + 14.0
            rel_labels_svg.append(
                f'<rect x="{mx - tw / 2.0:.1f}" y="{my - 10:.1f}" width="{tw:.1f}" height="20" '
                f'rx="4" fill="{pal["edge_label_bg"]}" stroke="{pal["edge_label_border"]}" stroke-width="0.9"/>'
            )
            rel_labels_svg.append(
                f'<text x="{mx:.1f}" y="{my + 3.5:.1f}" font-size="10.5" text-anchor="middle" '
                f'fill="{pal["edge_label_text"]}">{_xml_safe(r.label)}</text>'
            )
        if r.left_card:
            lx = sx + (ex - sx) * 0.16
            ly = sy + (ey - sy) * 0.16 - 4.0
            rel_labels_svg.append(
                f'<text x="{lx:.1f}" y="{ly:.1f}" font-size="10" text-anchor="middle" fill="{pal["muted_text"]}">{_xml_safe(r.left_card)}</text>'
            )
        if r.right_card:
            rx = sx + (ex - sx) * 0.84
            ry = sy + (ey - sy) * 0.84 - 4.0
            rel_labels_svg.append(
                f'<text x="{rx:.1f}" y="{ry:.1f}" font-size="10" text-anchor="middle" fill="{pal["muted_text"]}">{_xml_safe(r.right_card)}</text>'
            )

    # Draw UML class boxes
    for c in classes.values():
        x, y, w, h = c.x, c.y, c.width, c.height
        hdr_h = 16.0 + HEADER_LINE + len(c.stereotypes) * 15.0
        svg.append(f'<g class="mermaid-class" data-class="{_xml_safe(c.name)}">')
        svg.append(f'  <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="5" fill="{pal["node_fill"]}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>')
        svg.append(f'  <rect x="{x + 0.8:.1f}" y="{y + 0.8:.1f}" width="{w - 1.6:.1f}" height="{hdr_h - 0.8:.1f}" rx="4" fill="{pal["header_fill"]}"/>')
        ty = y + 16.0
        for st in c.stereotypes:
            svg.append(
                f'  <text x="{x + w / 2.0:.1f}" y="{ty:.1f}" font-size="10.2" font-style="italic" '
                f'text-anchor="middle" fill="{pal["header_text"]}">«{_xml_safe(st)}»</text>'
            )
            ty += 15.0
        svg.append(
            f'  <text x="{x + w / 2.0:.1f}" y="{ty + 4:.1f}" font-size="12.5" font-weight="700" '
            f'text-anchor="middle" fill="{pal["header_text"]}">{_xml_safe(c.display_name)}</text>'
        )

        if c.fields or c.methods:
            div1 = y + hdr_h
            svg.append(f'  <line x1="{x:.1f}" y1="{div1:.1f}" x2="{x + w:.1f}" y2="{div1:.1f}" stroke="{pal["node_stroke"]}" stroke-width="1.1"/>')
            fy = div1 + 15.0
            for f_txt in c.fields:
                svg.append(
                    f'  <text x="{x + 12:.1f}" y="{fy:.1f}" font-size="11" '
                    f'font-family="{MONO_FONT_FAMILY}" fill="{pal["node_text"]}">{_xml_safe(f_txt)}</text>'
                )
                fy += ROW_H
            fld_h = max(12.0, len(c.fields) * ROW_H + 10.0)
            div2 = div1 + fld_h
            svg.append(f'  <line x1="{x:.1f}" y1="{div2:.1f}" x2="{x + w:.1f}" y2="{div2:.1f}" stroke="{pal["divider"]}" stroke-width="1.0"/>')
            my = div2 + 15.0
            for m_txt in c.methods:
                svg.append(
                    f'  <text x="{x + 12:.1f}" y="{my:.1f}" font-size="11" '
                    f'font-family="{MONO_FONT_FAMILY}" fill="{pal["node_text"]}">{_xml_safe(m_txt)}</text>'
                )
                my += ROW_H
        svg.append("</g>")

    svg.extend(rel_labels_svg)
    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 5. ER DIAGRAM PARSER & CROW'S-FOOT SVG RENDERER
# =============================================================================

@dataclass
class _ERAttr:
    attr_type: str
    attr_name: str
    keys: str = ""
    comment: str = ""


@dataclass
class _EREntity:
    name: str
    attrs: List[_ERAttr] = field(default_factory=list)
    x: float = 0.0
    y: float = 0.0
    width: float = 150.0
    height: float = 48.0


@dataclass
class _ERRel:
    left: str
    left_card: str   # e.g. ||, |o, o|, }|, }o
    line: str        # -- | ..
    right_card: str  # e.g. ||, o|, |o, |{, o{
    right: str
    label: str = ""


_ER_REL_RE = re.compile(
    r'^("[^"]+"|[A-Za-z0-9_\-]+)\s+'
    r'([|{}o]{2})(--|\.\.)([|{}o]{2})\s+'
    r'("[^"]+"|[A-Za-z0-9_\-]+)\s*:\s*(.*)$'
)


def _parse_er_diagram(code: str) -> Tuple[Dict[str, _EREntity], List[_ERRel]]:
    cleaned = _strip_frontmatter_and_init(code)
    entities: Dict[str, _EREntity] = {}
    rels: List[_ERRel] = []
    cur_ent: Optional[_EREntity] = None

    def _ensure_ent(raw_name: str) -> _EREntity:
        name = _unquote_label(raw_name.strip())
        if name not in entities:
            entities[name] = _EREntity(name=name)
        return entities[name]

    for raw_ln in cleaned.split("\n"):
        s = raw_ln.strip()
        if not s or s.startswith("%%") or re.match(r"^erDiagram\b", s, re.IGNORECASE):
            continue

        if cur_ent is not None:
            if s == "}":
                cur_ent = None
            else:
                # Format: `type name [PK|FK|UK] ["comment"]`
                m_attr = re.match(
                    r'^([A-Za-z0-9_\[\]()<>]+)\s+([A-Za-z0-9_\-]+)(?:\s+((?:PK|FK|UK)(?:\s*,\s*(?:PK|FK|UK))*))?(?:\s+"([^"]*)")?$',
                    s,
                )
                if m_attr:
                    cur_ent.attrs.append(
                        _ERAttr(
                            attr_type=m_attr.group(1),
                            attr_name=m_attr.group(2),
                            keys=(m_attr.group(3) or "").replace(" ", ""),
                            comment=m_attr.group(4) or "",
                        )
                    )
                else:
                    parts = s.split(None, 1)
                    cur_ent.attrs.append(_ERAttr(attr_type=parts[0], attr_name=parts[1] if len(parts) > 1 else ""))
            continue

        m_eopen = re.match(r'^("[^"]+"|[A-Za-z0-9_\-]+)\s*\{$', s)
        if m_eopen:
            cur_ent = _ensure_ent(m_eopen.group(1))
            continue

        m_rel = _ER_REL_RE.match(s)
        if m_rel:
            l_ent = _ensure_ent(m_rel.group(1))
            r_ent = _ensure_ent(m_rel.group(5))
            rels.append(
                _ERRel(
                    left=l_ent.name,
                    left_card=m_rel.group(2),
                    line=m_rel.group(3),
                    right_card=m_rel.group(4),
                    right=r_ent.name,
                    label=_unquote_label(m_rel.group(6).strip()),
                )
            )
            continue

        m_bare = re.fullmatch(r'("[^"]+"|[A-Za-z0-9_\-]+)', s)
        if m_bare:
            _ensure_ent(m_bare.group(1))

    return entities, rels


def _draw_crows_foot(
    anchor_x: float,
    anchor_y: float,
    ux: float,
    uy: float,
    card: str,
    stroke: str,
    bg: str,
) -> List[str]:
    """
    Draw vector crow's-foot ER cardinality glyph at `(anchor_x, anchor_y)` where
    `(ux, uy)` is the unit vector pointing AWAY from the entity along the edge.
    """
    px, py = -uy, ux  # perpendicular unit vector
    elems: List[str] = []

    has_many = ("{" in card) or ("}" in card)
    has_zero = "o" in card
    bar_count = card.count("|")

    # Outer symbol near entity (0..12px): crow's foot (many) OR single bar
    if has_many:
        base_x, base_y = anchor_x + ux * 13.0, anchor_y + uy * 13.0
        top_x, top_y = anchor_x + px * 7.5, anchor_y + py * 7.5
        bot_x, bot_y = anchor_x - px * 7.5, anchor_y - py * 7.5
        elems.append(f'<line x1="{base_x:.1f}" y1="{base_y:.1f}" x2="{top_x:.1f}" y2="{top_y:.1f}" stroke="{stroke}" stroke-width="1.5"/>')
        elems.append(f'<line x1="{base_x:.1f}" y1="{base_y:.1f}" x2="{bot_x:.1f}" y2="{bot_y:.1f}" stroke="{stroke}" stroke-width="1.5"/>')
        elems.append(f'<line x1="{base_x:.1f}" y1="{base_y:.1f}" x2="{anchor_x:.1f}" y2="{anchor_y:.1f}" stroke="{stroke}" stroke-width="1.5"/>')
    elif bar_count >= 1:
        bx, by = anchor_x + ux * 7.0, anchor_y + uy * 7.0
        elems.append(
            f'<line x1="{bx + px * 7:.1f}" y1="{by + py * 7:.1f}" '
            f'x2="{bx - px * 7:.1f}" y2="{by - py * 7:.1f}" stroke="{stroke}" stroke-width="1.6"/>'
        )

    # Inner symbol further along edge (16..20px): zero circle OR second bar
    if has_zero:
        ox, oy = anchor_x + ux * 18.0, anchor_y + uy * 18.0
        elems.append(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="4.2" fill="{bg}" stroke="{stroke}" stroke-width="1.5"/>')
    elif (has_many and bar_count >= 1) or bar_count >= 2:
        bx2, by2 = anchor_x + ux * 14.0, anchor_y + uy * 14.0
        elems.append(
            f'<line x1="{bx2 + px * 7:.1f}" y1="{by2 + py * 7:.1f}" '
            f'x2="{bx2 - px * 7:.1f}" y2="{by2 - py * 7:.1f}" stroke="{stroke}" stroke-width="1.6"/>'
        )

    return elems


def _render_er_diagram_svg(entities: Dict[str, _EREntity], rels: List[_ERRel], theme: str, uid: str) -> str:
    pal = _palette_for(theme)
    if not entities:
        return _render_placeholder_svg("Empty erDiagram", theme)

    HDR_H = 34.0
    ROW_H = 22.0
    for ent in entities.values():
        w = _measure_text_px(ent.name, 12.5, bold=True) + 34.0
        for a in ent.attrs:
            row_txt = f"{a.attr_type}  {a.attr_name}" + (f"  [{a.keys}]" if a.keys else "")
            w = max(w, _measure_text_px(row_txt, 11.0) + 36.0)
        ent.width = max(155.0, w)
        ent.height = HDR_H + (len(ent.attrs) * ROW_H + 8.0 if ent.attrs else 8.0)

    items = [_LayoutItem(id=e.name, width=e.width, height=e.height) for e in entities.values()]
    dag_edges = [(r.left, r.right) for r in rels]
    tw, th = _sugiyama_layout(items, dag_edges, direction="LR", layer_gap=110.0, sibling_gap=52.0)
    MARGIN = 34.0
    for it in items:
        entities[it.id].x = it.x + MARGIN
        entities[it.id].y = it.y + MARGIN

    canvas_w = max(280.0, tw + 2 * MARGIN)
    canvas_h = max(140.0, th + 2 * MARGIN)

    svg: List[str] = [
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {canvas_w:.1f} {canvas_h:.1f}" '
        f'width="{canvas_w:.0f}" height="{canvas_h:.0f}" '
        f'style="max-width:100%;height:auto;font-family:{FONT_FAMILY};">'
    ]
    svg.append(f'<rect x="0" y="0" width="{canvas_w:.1f}" height="{canvas_h:.1f}" fill="{pal["bg"]}" rx="6"/>')

    # Draw ER relationships + crow's-foot endpoints
    label_svg: List[str] = []
    for r in rels:
        e1, e2 = entities[r.left], entities[r.right]
        cx1, cy1 = e1.x + e1.width / 2.0, e1.y + e1.height / 2.0
        cx2, cy2 = e2.x + e2.width / 2.0, e2.y + e2.height / 2.0
        dx, dy = cx2 - cx1, cy2 - cy1

        if abs(dx) >= abs(dy):
            if dx >= 0:
                sx, sy, ux1, uy1 = e1.x + e1.width, cy1, 1.0, 0.0
                ex, ey, ux2, uy2 = e2.x, cy2, -1.0, 0.0
            else:
                sx, sy, ux1, uy1 = e1.x, cy1, -1.0, 0.0
                ex, ey, ux2, uy2 = e2.x + e2.width, cy2, 1.0, 0.0
        else:
            if dy >= 0:
                sx, sy, ux1, uy1 = cx1, e1.y + e1.height, 0.0, 1.0
                ex, ey, ux2, uy2 = cx2, e2.y, 0.0, -1.0
            else:
                sx, sy, ux1, uy1 = cx1, e1.y, 0.0, -1.0
                ex, ey, ux2, uy2 = cx2, e2.y + e2.height, 0.0, 1.0

        dash = ' stroke-dasharray="5,4"' if r.line == ".." else ""
        # Straight stub 22px out from each entity so crow's-foot glyphs sit perfectly on axis
        s_mid_x, s_mid_y = sx + ux1 * 22.0, sy + uy1 * 22.0
        e_mid_x, e_mid_y = ex + ux2 * 22.0, ey + uy2 * 22.0
        d_path = (
            f"M {sx:.1f} {sy:.1f} L {s_mid_x:.1f} {s_mid_y:.1f} "
            f"L {e_mid_x:.1f} {e_mid_y:.1f} L {ex:.1f} {ey:.1f}"
        )
        svg.append(f'<path d="{d_path}" fill="none" stroke="{pal["edge_stroke"]}" stroke-width="1.5"{dash}/>')
        svg.extend(_draw_crows_foot(sx, sy, ux1, uy1, r.left_card, pal["edge_stroke"], pal["bg"]))
        svg.extend(_draw_crows_foot(ex, ey, ux2, uy2, r.right_card, pal["edge_stroke"], pal["bg"]))

        if r.label:
            mx, my = (s_mid_x + e_mid_x) / 2.0, (s_mid_y + e_mid_y) / 2.0
            tw_lbl = _measure_text_px(r.label, 10.5) + 14.0
            label_svg.append(
                f'<rect x="{mx - tw_lbl / 2.0:.1f}" y="{my - 10:.1f}" width="{tw_lbl:.1f}" height="20" '
                f'rx="4" fill="{pal["edge_label_bg"]}" stroke="{pal["edge_label_border"]}" stroke-width="0.9"/>'
            )
            label_svg.append(
                f'<text x="{mx:.1f}" y="{my + 3.5:.1f}" font-size="10.5" text-anchor="middle" '
                f'fill="{pal["edge_label_text"]}">{_xml_safe(r.label)}</text>'
            )

    # Draw entity boxes
    for ent in entities.values():
        x, y, w, h = ent.x, ent.y, ent.width, ent.height
        svg.append(f'<g class="mermaid-entity" data-entity="{_xml_safe(ent.name)}">')
        svg.append(f'  <rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="5" fill="{pal["node_fill"]}" stroke="{pal["node_stroke"]}" stroke-width="1.6"/>')
        svg.append(f'  <rect x="{x + 0.8:.1f}" y="{y + 0.8:.1f}" width="{w - 1.6:.1f}" height="{HDR_H - 0.8:.1f}" rx="4" fill="{pal["header_fill"]}"/>')
        svg.append(
            f'  <text x="{x + w / 2.0:.1f}" y="{y + 21.5:.1f}" font-size="12.5" font-weight="700" '
            f'text-anchor="middle" fill="{pal["header_text"]}">{_xml_safe(ent.name)}</text>'
        )
        if ent.attrs:
            svg.append(f'  <line x1="{x:.1f}" y1="{y + HDR_H:.1f}" x2="{x + w:.1f}" y2="{y + HDR_H:.1f}" stroke="{pal["node_stroke"]}" stroke-width="1.1"/>')
            for idx_a, a in enumerate(ent.attrs):
                ry = y + HDR_H + idx_a * ROW_H
                if idx_a > 0:
                    svg.append(f'  <line x1="{x + 4:.1f}" y1="{ry:.1f}" x2="{x + w - 4:.1f}" y2="{ry:.1f}" stroke="{pal["divider"]}" stroke-width="0.7"/>')
                svg.append(
                    f'  <text x="{x + 10:.1f}" y="{ry + 15.5:.1f}" font-size="10.5" '
                    f'font-family="{MONO_FONT_FAMILY}" fill="{pal["muted_text"]}">{_xml_safe(a.attr_type)}</text>'
                )
                type_w = _measure_text_px(a.attr_type, 10.5) + 18.0
                svg.append(
                    f'  <text x="{x + type_w:.1f}" y="{ry + 15.5:.1f}" font-size="11" font-weight="600" '
                    f'fill="{pal["node_text"]}">{_xml_safe(a.attr_name)}</text>'
                )
                if a.keys:
                    kw = _measure_text_px(a.keys, 9.5, bold=True) + 10.0
                    kx = x + w - kw - 8.0
                    svg.append(f'  <rect x="{kx:.1f}" y="{ry + 3.5:.1f}" width="{kw:.1f}" height="15" rx="3" fill="{pal["key_badge_fill"]}"/>')
                    svg.append(
                        f'  <text x="{kx + kw / 2.0:.1f}" y="{ry + 14.0:.1f}" font-size="9.5" font-weight="700" '
                        f'text-anchor="middle" fill="{pal["key_badge_text"]}">{_xml_safe(a.keys)}</text>'
                    )
        svg.append("</g>")

    svg.extend(label_svg)
    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 6. PIE CHART PARSER & OKABE-ITO SVG RENDERER
# =============================================================================

def _parse_pie(code: str) -> Tuple[str, bool, List[Tuple[str, float]]]:
    cleaned = _strip_frontmatter_and_init(code)
    title = ""
    show_data = False
    slices: List[Tuple[str, float]] = []

    for raw_ln in cleaned.split("\n"):
        s = raw_ln.strip()
        if not s or s.startswith("%%"):
            continue
        m_hdr = re.match(r"^pie\b(.*)$", s, re.IGNORECASE)
        if m_hdr:
            rest = m_hdr.group(1).strip()
            if re.search(r"\bshowData\b", rest, re.IGNORECASE):
                show_data = True
                rest = re.sub(r"\bshowData\b", "", rest, flags=re.IGNORECASE).strip()
            m_t = re.match(r"^title\s+(.+)$", rest, re.IGNORECASE)
            if m_t:
                title = _unquote_label(m_t.group(1).strip())
            continue
        m_title = re.match(r"^title\s+(.+)$", s, re.IGNORECASE)
        if m_title:
            title = _unquote_label(m_title.group(1).strip())
            continue
        m_slice = re.match(r'^"([^"]+)"\s*:\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)$', s)
        if m_slice:
            lbl = m_slice.group(1).strip()
            try:
                val = float(m_slice.group(2))
            except ValueError:
                continue
            if math.isfinite(val) and val > 0.0:
                slices.append((lbl, val))
    return title, show_data, slices


def _render_pie_svg(title: str, show_data: bool, slices: List[Tuple[str, float]], theme: str) -> str:
    pal = _palette_for(theme)
    valid_slices = [(lbl, v) for lbl, v in slices if math.isfinite(v) and v > 0.0]
    if not valid_slices:
        return _render_placeholder_svg("Empty pie chart", theme)

    # Normalize by max_val before summing to prevent float overflow (e.g., 1e308 + 1e308 -> inf)
    max_val = max(v for _, v in valid_slices)
    if not math.isfinite(max_val) or max_val <= 0.0:
        return _render_placeholder_svg("Empty pie chart", theme)
    norm_vals = [v / max_val for _, v in valid_slices]
    norm_total = sum(norm_vals)
    if not math.isfinite(norm_total) or norm_total <= 0.0:
        return _render_placeholder_svg("Empty pie chart", theme)
    slices = valid_slices

    colors = pal["pie_colors"]
    r = 120.0
    top_pad = 54.0 if title else 28.0
    cx = 160.0
    cy = top_pad + r + 10.0

    # Measure legend column width
    legend_entries: List[str] = []
    for (lbl, val), nv in zip(slices, norm_vals):
        pct = (nv / norm_total) * 100.0
        if show_data:
            val_str = f"{val:g}"
            legend_entries.append(f"{lbl} ({val_str}, {pct:.1f}%)")
        else:
            legend_entries.append(f"{lbl} ({pct:.1f}%)")

    max_leg_w = max((_measure_text_px(e, 11.5) for e in legend_entries), default=120.0)
    leg_x = cx + r + 42.0
    leg_row_h = 24.0
    leg_total_h = len(slices) * leg_row_h

    canvas_w = max(460.0, leg_x + 24.0 + max_leg_w + 26.0)
    canvas_h = max(cy + r + 32.0, top_pad + leg_total_h + 36.0)

    svg: List[str] = [
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {canvas_w:.1f} {canvas_h:.1f}" '
        f'width="{canvas_w:.0f}" height="{canvas_h:.0f}" '
        f'style="max-width:100%;height:auto;font-family:{FONT_FAMILY};">'
    ]
    svg.append(f'<rect x="0" y="0" width="{canvas_w:.1f}" height="{canvas_h:.1f}" fill="{pal["bg"]}" rx="6"/>')

    if title:
        svg.append(
            f'<text x="{canvas_w / 2.0:.1f}" y="32.0" font-size="15.5" font-weight="700" '
            f'text-anchor="middle" fill="{pal["node_text"]}">{_xml_safe(title)}</text>'
        )

    angle = -math.pi / 2.0  # Start at 12 o'clock
    for idx, ((lbl, val), nv) in enumerate(zip(slices, norm_vals)):
        frac = nv / norm_total
        pct = frac * 100.0
        col = colors[idx % len(colors)]
        sweep = frac * 2.0 * math.pi

        if len(slices) == 1 or frac >= 0.9999:
            svg.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{col}" '
                f'stroke="{pal["bg"]}" stroke-width="2"/>'
            )
            mid_x, mid_y = cx, cy
        else:
            x1 = cx + r * math.cos(angle)
            y1 = cy + r * math.sin(angle)
            end_angle = angle + sweep
            x2 = cx + r * math.cos(end_angle)
            y2 = cy + r * math.sin(end_angle)
            large_arc = 1 if sweep > math.pi else 0
            d_arc = (
                f"M {cx:.2f} {cy:.2f} L {x1:.2f} {y1:.2f} "
                f"A {r:.2f} {r:.2f} 0 {large_arc} 1 {x2:.2f} {y2:.2f} Z"
            )
            svg.append(f'<path d="{d_arc}" fill="{col}" stroke="{pal["bg"]}" stroke-width="2"/>')
            mid_ang = angle + sweep / 2.0
            mid_x = cx + (r * 0.62) * math.cos(mid_ang)
            mid_y = cy + (r * 0.62) * math.sin(mid_ang)
            angle = end_angle

        if pct >= 6.5:
            txt_col = "#0f172a" if _hex_luminance(col) > 0.56 else "#ffffff"
            svg.append(
                f'<text x="{mid_x:.1f}" y="{mid_y + 4:.1f}" font-size="11.5" font-weight="700" '
                f'text-anchor="middle" fill="{txt_col}">{pct:.0f}%</text>'
            )

    # Legend
    leg_start_y = max(top_pad + 10.0, cy - leg_total_h / 2.0)
    for idx, entry in enumerate(legend_entries):
        col = colors[idx % len(colors)]
        ly = leg_start_y + idx * leg_row_h
        svg.append(f'<rect x="{leg_x:.1f}" y="{ly:.1f}" width="14" height="14" rx="3" fill="{col}"/>')
        svg.append(
            f'<text x="{leg_x + 22:.1f}" y="{ly + 11.5:.1f}" font-size="11.5" '
            f'fill="{pal["node_text"]}">{_xml_safe(entry)}</text>'
        )

    svg.append("</svg>")
    return "\n".join(svg)


def _render_placeholder_svg(message: str, theme: str = "light") -> str:
    pal = _palette_for(theme)
    lines = _split_label_lines(message, max_chars=56)
    w = max(260.0, max((_measure_text_px(ln, 12.0) for ln in lines), default=120.0) + 48.0)
    h = max(72.0, len(lines) * 18.0 + 36.0)
    svg = [
        f'<svg xmlns="{SVG_NS}" viewBox="0 0 {w:.1f} {h:.1f}" width="{w:.0f}" height="{h:.0f}" '
        f'style="max-width:100%;height:auto;font-family:{FONT_FAMILY};">',
        f'  <rect x="1" y="1" width="{w - 2:.1f}" height="{h - 2:.1f}" rx="6" fill="{pal["node_fill"]}" stroke="{pal["node_stroke"]}" stroke-width="1.5" stroke-dasharray="5,4"/>',
    ]
    for i, ln in enumerate(lines):
        svg.append(
            f'  <text x="{w / 2.0:.1f}" y="{28.0 + i * 18.0:.1f}" font-size="12" text-anchor="middle" '
            f'fill="{pal["node_text"]}">{_xml_safe(ln)}</text>'
        )
    svg.append("</svg>")
    return "\n".join(svg)


# =============================================================================
# 7. LIGHTWEIGHT 600-DPI PNG COMPANION RASTERIZER (OFFLINE FALLBACK CHAIN)
# =============================================================================

def _parse_svg_color_rgba(val: Optional[str], opacity: float = 1.0) -> Optional[Tuple[int, int, int, int]]:
    if not val:
        return None
    s = val.strip().lower()
    if s in ("none", "transparent"):
        return None
    alpha = max(0, min(255, int(round(opacity * 255))))
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) == 6:
            try:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)
            except ValueError:
                return None
    m_rgb = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([0-9.]+))?\s*\)", s)
    if m_rgb:
        a = alpha
        if m_rgb.group(4) is not None:
            try:
                a_f = float(m_rgb.group(4))
                if math.isfinite(a_f):
                    a = max(0, min(255, int(round(a_f * 255))))
            except (ValueError, TypeError, OverflowError) as exc:
                log_suppressed(_logger, f"Invalid alpha channel in SVG color {s!r}", exc)
        return (int(m_rgb.group(1)), int(m_rgb.group(2)), int(m_rgb.group(3)), a)
    named = {
        "white": (255, 255, 255),
        "black": (0, 0, 0),
        "red": (220, 38, 38),
        "blue": (37, 99, 235),
        "green": (22, 163, 74),
        "gray": (100, 116, 139),
        "grey": (100, 116, 139),
        "yellow": (234, 179, 8),
        "orange": (234, 88, 12),
    }
    if s in named:
        r, g, b = named[s]
        return (r, g, b, alpha)
    return None


def _sample_svg_path_points(d_str: str) -> Tuple[List[Tuple[float, float]], bool]:
    """Sample basic SVG path commands (M, L, C, A, Z) into polyline points for Pillow rasterization."""
    tokens = re.findall(r"[MLCAZmlcaz]|[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", d_str or "")
    pts: List[Tuple[float, float]] = []
    closed = False
    cx, cy = 0.0, 0.0
    idx = 0
    cmd = ""

    def _safe_float(tok: str) -> Optional[float]:
        try:
            v = float(tok)
            return v if math.isfinite(v) else None
        except (ValueError, TypeError, OverflowError):
            return None

    def _safe_flag(tok: str) -> Optional[int]:
        v = _safe_float(tok)
        if v is None:
            return None
        return 1 if int(v) != 0 else 0

    while idx < len(tokens):
        t = tokens[idx]
        if t.isalpha():
            cmd = t
            idx += 1
            if cmd in ("Z", "z"):
                closed = True
            continue
        if cmd in ("M", "L") and idx + 1 < len(tokens):
            nx = _safe_float(tokens[idx])
            ny = _safe_float(tokens[idx + 1])
            idx += 2
            if cmd == "M":
                cmd = "L"
            if nx is None or ny is None:
                continue
            pts.append((nx, ny))
            cx, cy = nx, ny
        elif cmd == "C" and idx + 5 < len(tokens):
            vals = [_safe_float(tokens[idx + k]) for k in range(6)]
            idx += 6
            if any(v is None for v in vals):
                continue
            x1, y1, x2, y2, x3, y3 = (v for v in vals if v is not None)
            for step in range(1, 13):
                u = step / 12.0
                mt = 1.0 - u
                bx = (mt**3) * cx + 3 * (mt**2) * u * x1 + 3 * mt * (u**2) * x2 + (u**3) * x3
                by = (mt**3) * cy + 3 * (mt**2) * u * y1 + 3 * mt * (u**2) * y2 + (u**3) * y3
                pts.append((bx, by))
            cx, cy = x3, y3
        elif cmd == "A" and idx + 6 < len(tokens):
            rx_raw = _safe_float(tokens[idx])
            ry_raw = _safe_float(tokens[idx + 1])
            large_arc = _safe_flag(tokens[idx + 3])
            sweep = _safe_flag(tokens[idx + 4])
            ex = _safe_float(tokens[idx + 5])
            ey = _safe_float(tokens[idx + 6])
            idx += 7
            if (
                rx_raw is None
                or ry_raw is None
                or large_arc is None
                or sweep is None
                or ex is None
                or ey is None
            ):
                continue
            rx, ry = abs(rx_raw), abs(ry_raw)
            # Approximate circular/elliptical arc with 24 segments
            if rx > 1e-3 and ry > 1e-3:
                dx2, dy2 = (cx - ex) / 2.0, (cy - ey) / 2.0
                r_sq = (dx2**2) / (rx**2) + (dy2**2) / (ry**2)
                if r_sq > 1.0:
                    s_f = math.sqrt(r_sq)
                    rx *= s_f
                    ry *= s_f
                sign = -1.0 if large_arc == sweep else 1.0
                num = max(0.0, (rx * ry) ** 2 - (rx * dy2) ** 2 - (ry * dx2) ** 2)
                den = max(1e-9, (rx * dy2) ** 2 + (ry * dx2) ** 2)
                coef = sign * math.sqrt(num / den)
                cxp = coef * (rx * dy2 / ry)
                cyp = coef * (-ry * dx2 / rx)
                acx = cxp + (cx + ex) / 2.0
                acy = cyp + (cy + ey) / 2.0
                a1 = math.atan2((cy - acy) / ry, (cx - acx) / rx)
                a2 = math.atan2((ey - acy) / ry, (ex - acx) / rx)
                da = a2 - a1
                if sweep and da < 0:
                    da += 2 * math.pi
                elif not sweep and da > 0:
                    da -= 2 * math.pi
                for step in range(1, 25):
                    ang = a1 + da * (step / 24.0)
                    pts.append((acx + rx * math.cos(ang), acy + ry * math.sin(ang)))
            else:
                pts.append((ex, ey))
            cx, cy = ex, ey
        else:
            idx += 1
    return pts, closed


def _rasterize_svg_with_pillow(svg_xml: str, png_path: str, dpi: int = 600) -> Optional[str]:
    """Rasterize our SVG XML to a crisp PNG with embedded DPI metadata using Pillow."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        log_suppressed(_logger, "Pillow unavailable for SVG-to-PNG companion rendering", exc)
        return None

    try:
        try:
            dpi_f = float(dpi)
            safe_dpi = max(36, min(1200, int(round(dpi_f)))) if math.isfinite(dpi_f) else 600
        except (TypeError, ValueError):
            safe_dpi = 600

        def _f(val: Any, default: float = 0.0) -> float:
            try:
                out = float(val)
                return out if math.isfinite(out) else default
            except (TypeError, ValueError):
                return default

        root = ET.fromstring(_XML_CTRL_RE.sub("", svg_xml))
        vb = (root.attrib.get("viewBox") or "0 0 600 400").replace(",", " ").split()
        raw_vb_w = _f(vb[2], 600.0) if len(vb) == 4 else 600.0
        raw_vb_h = _f(vb[3], 400.0) if len(vb) == 4 else 400.0
        vb_w = max(10.0, min(20000.0, raw_vb_w))
        vb_h = max(10.0, min(20000.0, raw_vb_h))

        # Scale cleanly (up to 3200px max side) while stamping true 600-DPI PNG metadata
        scale = min(2.5, 3200.0 / max(vb_w, vb_h))
        px_w = max(32, min(4096, int(round(vb_w * scale))))
        px_h = max(32, min(4096, int(round(vb_h * scale))))

        img = Image.new("RGBA", (px_w, px_h), (255, 255, 255, 255))
        draw = ImageDraw.Draw(img, "RGBA")

        font_cache: Dict[Tuple[int, bool], Any] = {}
        ttf_reg_candidates = (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
            "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
        )
        ttf_bold_candidates = (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
        )
        reg_ttf = next((p for p in ttf_reg_candidates if os.path.isfile(p)), None)
        bold_ttf = next((p for p in ttf_bold_candidates if os.path.isfile(p)), reg_ttf)

        def _get_font(size_px: float, bold: bool = False) -> Any:
            sz = max(8, int(round(size_px * scale)))
            key = (sz, bold)
            if key not in font_cache:
                ttf = bold_ttf if bold else reg_ttf
                if ttf:
                    try:
                        font_cache[key] = ImageFont.truetype(ttf, sz)
                    except OSError as exc:
                        log_suppressed(_logger, f"Could not load TrueType font {ttf}", exc)
                        font_cache[key] = ImageFont.load_default()
                else:
                    font_cache[key] = ImageFont.load_default()
            return font_cache[key]

        def _strip_ns(tag: str) -> str:
            return tag.split("}", 1)[-1] if "}" in tag else tag

        def _walk(elem: ET.Element) -> None:
            tag = _strip_ns(elem.tag)
            if tag == "defs":
                return
            a = elem.attrib
            f_op = float(a.get("fill-opacity", "1.0"))
            fill = _parse_svg_color_rgba(a.get("fill"), opacity=f_op)
            stroke = _parse_svg_color_rgba(a.get("stroke"))
            sw = max(1, int(round(float(a.get("stroke-width", "1.4")) * scale)))

            if tag == "rect":
                x = float(a.get("x", 0)) * scale
                y = float(a.get("y", 0)) * scale
                w = float(a.get("width", 0)) * scale
                h = float(a.get("height", 0)) * scale
                rx = float(a.get("rx", 0)) * scale
                if rx > 1.0:
                    draw.rounded_rectangle([x, y, x + w, y + h], radius=rx, fill=fill, outline=stroke, width=sw)
                else:
                    draw.rectangle([x, y, x + w, y + h], fill=fill, outline=stroke, width=sw)
            elif tag == "circle":
                cx_v = float(a.get("cx", 0)) * scale
                cy_v = float(a.get("cy", 0)) * scale
                r_v = float(a.get("r", 0)) * scale
                draw.ellipse([cx_v - r_v, cy_v - r_v, cx_v + r_v, cy_v + r_v], fill=fill, outline=stroke, width=sw)
            elif tag == "ellipse":
                cx_v = float(a.get("cx", 0)) * scale
                cy_v = float(a.get("cy", 0)) * scale
                rx_v = float(a.get("rx", 0)) * scale
                ry_v = float(a.get("ry", 0)) * scale
                draw.ellipse([cx_v - rx_v, cy_v - ry_v, cx_v + rx_v, cy_v + ry_v], fill=fill, outline=stroke, width=sw)
            elif tag == "line":
                x1 = float(a.get("x1", 0)) * scale
                y1 = float(a.get("y1", 0)) * scale
                x2 = float(a.get("x2", 0)) * scale
                y2 = float(a.get("y2", 0)) * scale
                if stroke:
                    draw.line([(x1, y1), (x2, y2)], fill=stroke, width=sw)
            elif tag in ("polygon", "polyline"):
                raw_pts = re.findall(r"([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)", a.get("points", ""))
                pts = [(float(px) * scale, float(py) * scale) for px, py in raw_pts]
                if len(pts) >= 2:
                    if tag == "polygon" and len(pts) >= 3:
                        draw.polygon(pts, fill=fill, outline=stroke)
                    elif stroke:
                        draw.line(pts, fill=stroke, width=sw)
            elif tag == "path":
                pts, closed = _sample_svg_path_points(a.get("d", ""))
                spts = [(px * scale, py * scale) for px, py in pts]
                if len(spts) >= 3 and fill is not None and closed:
                    draw.polygon(spts, fill=fill, outline=stroke)
                elif len(spts) >= 2 and stroke is not None:
                    draw.line(spts, fill=stroke, width=sw)
            elif tag == "text":
                txt = (elem.text or "").strip()
                if txt and fill is not None:
                    tx = float(a.get("x", 0)) * scale
                    ty = float(a.get("y", 0)) * scale
                    fsize = float(a.get("font-size", "12"))
                    fw = str(a.get("font-weight", "400")).lower()
                    is_bold = fw in ("bold", "600", "700", "800", "900")
                    font = _get_font(fsize, bold=is_bold)
                    anchor_mode = a.get("text-anchor", "start")
                    pil_anchor = "ms" if anchor_mode == "middle" else ("rs" if anchor_mode == "end" else "ls")
                    try:
                        draw.text((tx, ty), txt, fill=fill, font=font, anchor=pil_anchor)
                    except ValueError:
                        draw.text((tx, ty - fsize * scale), txt, fill=fill, font=font)

            for child in elem:
                _walk(child)

        _walk(root)
        abs_png = os.path.abspath(png_path)
        os.makedirs(os.path.dirname(abs_png), exist_ok=True)
        import io as _io
        png_buf = _io.BytesIO()
        img.convert("RGB").save(png_buf, format="PNG", dpi=(safe_dpi, safe_dpi))
        atomic_write_bytes(abs_png, png_buf.getvalue())
        return png_path
    except Exception as exc:
        log_suppressed(_logger, f"Pillow SVG-to-PNG fallback failed for {png_path}", exc)
        return None


# =============================================================================
# 8. PUBLIC MERMAID RENDERER FACADE
# =============================================================================

class MermaidRenderer:
    """
    100% Offline Pure-Python Mermaid-to-SVG Compiler with optional local
    air-gapped `mmdc` CLI delegation and Markdown/LaTeX block extraction.
    """

    SUPPORTED_FAMILIES: Tuple[str, ...] = (
        "flowchart",
        "sequenceDiagram",
        "stateDiagram-v2",
        "classDiagram",
        "erDiagram",
        "pie",
    )

    @classmethod
    def _try_local_mmdc(cls, code: str, theme: str = "light") -> Optional[str]:
        """Attempt air-gapped rendering via local `mmdc` CLI if installed; return validated SVG or None."""
        mmdc_bin = shutil.which("mmdc")
        if not mmdc_bin:
            return None

        mmdc_theme = "dark" if str(theme).strip().lower() == "dark" else "default"
        airgap_env = dict(os.environ)
        airgap_env.update({
            "HTTP_PROXY": "",
            "HTTPS_PROXY": "",
            "ALL_PROXY": "",
            "http_proxy": "",
            "https_proxy": "",
            "NO_PROXY": "*",
            "PUPPETEER_SKIP_DOWNLOAD": "true",
        })

        try:
            with tempfile.TemporaryDirectory(prefix="mw_mmdc_") as td:
                in_mmd = os.path.join(td, "diagram.mmd")
                out_svg = os.path.join(td, "diagram.svg")
                cfg_json = os.path.join(td, "mermaid_config.json")
                with open(in_mmd, "w", encoding="utf-8") as fh:
                    fh.write(code)
                with open(cfg_json, "w", encoding="utf-8") as fh:
                    json.dump({"securityLevel": "strict", "htmlLabels": False}, fh)
                proc = subprocess.Popen(
                    [mmdc_bin, "-i", in_mmd, "-o", out_svg, "-t", mmdc_theme, "-c", cfg_json],
                    env=airgap_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                )
                try:
                    proc.communicate(timeout=15)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError as k_exc:
                        log_suppressed(_logger, "Failed killing timed-out mmdc process group", k_exc)
                    proc.communicate()
                    return None
                if proc.returncode == 0 and os.path.isfile(out_svg):
                    with open(out_svg, "rb") as fh:
                        svg_bytes = fh.read(_MAX_MERMAID_SVG_BYTES + 1)
                    if len(svg_bytes) <= _MAX_MERMAID_SVG_BYTES and b"<svg" in svg_bytes.replace(b"\x00", b"").lower():
                        sanitized = _sanitize_svg_markup(svg_bytes)
                        ET.fromstring(sanitized)
                        return sanitized
        except Exception as exc:
            log_suppressed(_logger, "Local mmdc delegation failed; using pure-Python renderer", exc)
        return None

    @classmethod
    def inspect_diagram(cls, code: str) -> Dict[str, Any]:
        """Parse a Mermaid diagram and return structural metrics (type, nodes, edges, subgraphs)."""
        dtype = _detect_diagram_type(code)
        if dtype == "flowchart":
            ast = _parse_flowchart(code)
            return {
                "diagram_type": "flowchart",
                "direction": ast.direction,
                "nodes": len(ast.nodes),
                "edges": len(ast.edges),
                "subgraphs": len(ast.subgraphs),
                "class_defs": len(ast.class_defs),
            }
        if dtype == "sequenceDiagram":
            parts, evs = _parse_sequence(code)
            msgs = sum(1 for e in evs if e.kind == "message")
            return {
                "diagram_type": "sequenceDiagram",
                "nodes": len(parts),
                "edges": msgs,
                "subgraphs": sum(1 for e in evs if e.kind == "frame_start"),
            }
        if dtype == "stateDiagram-v2":
            direction, sts, eds, _roots = _parse_state_diagram(code)
            return {
                "diagram_type": "stateDiagram-v2",
                "direction": direction,
                "nodes": len(sts),
                "edges": len(eds),
                "subgraphs": sum(1 for s in sts.values() if s.is_composite),
            }
        if dtype == "classDiagram":
            direction, clss, rels = _parse_class_diagram(code)
            return {
                "diagram_type": "classDiagram",
                "direction": direction,
                "nodes": len(clss),
                "edges": len(rels),
                "subgraphs": 0,
            }
        if dtype == "erDiagram":
            ents, rels = _parse_er_diagram(code)
            return {
                "diagram_type": "erDiagram",
                "nodes": len(ents),
                "edges": len(rels),
                "subgraphs": 0,
            }
        if dtype == "pie":
            title, _sd, sls = _parse_pie(code)
            return {
                "diagram_type": "pie",
                "title": title,
                "nodes": len(sls),
                "edges": 0,
                "subgraphs": 0,
            }
        return {"diagram_type": "unknown", "nodes": 0, "edges": 0, "subgraphs": 0}

    @classmethod
    def render_svg(cls, code: str, theme: str = "light", prefer_mmdc: bool = True) -> str:
        """
        Render Mermaid diagram source into strictly valid XML `<svg xmlns="http://www.w3.org/2000/svg" ...>`.
        Zero network calls; optionally delegates to local `mmdc` when `prefer_mmdc=True`
        and cleanly falls back to the pure-Python 6-family SVG compiler.
        """
        src = str(code or "").strip()
        if not src:
            return _render_placeholder_svg("Empty Mermaid diagram", theme)

        if prefer_mmdc:
            mmdc_svg = cls._try_local_mmdc(src, theme=theme)
            if mmdc_svg:
                return mmdc_svg

        uid = _diagram_uid(src, theme)
        dtype = _detect_diagram_type(src)
        try:
            if dtype == "flowchart":
                svg_out = _render_flowchart_svg(_parse_flowchart(src), theme=theme, uid=uid)
            elif dtype == "sequenceDiagram":
                parts, evs = _parse_sequence(src)
                svg_out = _render_sequence_svg(parts, evs, theme=theme, uid=uid)
            elif dtype == "stateDiagram-v2":
                direction, sts, eds, roots = _parse_state_diagram(src)
                svg_out = _render_state_diagram_svg(direction, sts, eds, roots, theme=theme, uid=uid)
            elif dtype == "classDiagram":
                direction, clss, rels = _parse_class_diagram(src)
                svg_out = _render_class_diagram_svg(direction, clss, rels, theme=theme, uid=uid)
            elif dtype == "erDiagram":
                ents, rels = _parse_er_diagram(src)
                svg_out = _render_er_diagram_svg(ents, rels, theme=theme, uid=uid)
            elif dtype == "pie":
                title, show_data, sls = _parse_pie(src)
                svg_out = _render_pie_svg(title, show_data, sls, theme=theme)
            else:
                first_line = src.splitlines()[0][:64]
                svg_out = _render_placeholder_svg(f"Mermaid Diagram: {first_line}", theme)

            # Assert strict XML well-formedness before returning
            ET.fromstring(svg_out)
            return svg_out
        except Exception as exc:
            log_suppressed(_logger, f"Pure-Python Mermaid rendering failed for dtype={dtype}", exc)
            return _render_placeholder_svg("Mermaid diagram could not be rendered", theme)

    @classmethod
    def render_to_file(
        cls,
        code: str,
        svg_path: str,
        theme: str = "light",
        prefer_mmdc: bool = True,
    ) -> str:
        """Render Mermaid source to a UTF-8 `.svg` file on disk atomically and return its path."""
        svg_str = cls.render_svg(code, theme=theme, prefer_mmdc=prefer_mmdc)
        abs_path = os.path.abspath(svg_path)
        atomic_write(abs_path, svg_str)
        return svg_path

    @classmethod
    def svg_to_png(cls, svg_path: str, png_path: str, dpi: int = 600) -> Optional[str]:
        """
        Produce a 600-DPI PNG companion from an SVG file using local offline tools
        (`rsvg-convert` -> `inkscape` -> `cairosvg` -> Pillow SVG rasterizer).
        Returns `png_path` on success, or None cleanly if no rasterizer is available.
        """
        try:
            dpi_f = float(dpi)
            safe_dpi = max(36, min(1200, int(round(dpi_f)))) if math.isfinite(dpi_f) else 600
        except (TypeError, ValueError):
            safe_dpi = 600

        abs_svg = os.path.abspath(svg_path)
        abs_png = os.path.abspath(png_path)
        if not os.path.isfile(abs_svg):
            return None
        png_dir = os.path.dirname(abs_png)
        if png_dir:
            os.makedirs(png_dir, exist_ok=True)

        def _commit_tmp_png(tmp_png: str) -> bool:
            if not os.path.isfile(tmp_png):
                return False
            with open(tmp_png, "rb") as fh:
                head = fh.read(8)
            if head != b"\x89PNG\r\n\x1a\n":
                return False
            os.replace(tmp_png, abs_png)
            return True

        try:
            with open(abs_svg, "rb") as fh:
                raw_svg_bytes = fh.read(_MAX_MERMAID_SVG_BYTES + 1)
            sanitized_svg_xml = _sanitize_svg_markup(raw_svg_bytes)
        except Exception as exc:
            log_suppressed(_logger, f"Could not sanitize SVG {abs_svg} for PNG rasterization", exc)
            return None

        rsvg_bin = shutil.which("rsvg-convert")
        if rsvg_bin:
            fd, tmp_png = tempfile.mkstemp(prefix=".mw_mmd_png_", suffix=".png", dir=png_dir or None)
            os.close(fd)
            tmp_svg_fd, tmp_svg = tempfile.mkstemp(prefix=".mw_mmd_svg_", suffix=".svg", dir=png_dir or None)
            os.close(tmp_svg_fd)
            try:
                with open(tmp_svg, "w", encoding="utf-8") as fh:
                    fh.write(sanitized_svg_xml)
                proc = subprocess.run(
                    [rsvg_bin, "-d", str(safe_dpi), "-p", str(safe_dpi), "-o", tmp_png, "--", tmp_svg],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=20,
                    check=False,
                )
                if proc.returncode == 0 and _commit_tmp_png(tmp_png):
                    return png_path
            except Exception as exc:
                log_suppressed(_logger, "rsvg-convert PNG rasterization failed", exc)
            finally:
                for p in (tmp_png, tmp_svg):
                    if os.path.exists(p):
                        try:
                            os.unlink(p)
                        except OSError as rm_exc:
                            log_suppressed(_logger, f"Failed removing temp raster file {p}", rm_exc)

        ink_bin = shutil.which("inkscape")
        if ink_bin:
            fd, tmp_png = tempfile.mkstemp(prefix=".mw_mmd_png_", suffix=".png", dir=png_dir or None)
            os.close(fd)
            tmp_svg_fd, tmp_svg = tempfile.mkstemp(prefix=".mw_mmd_svg_", suffix=".svg", dir=png_dir or None)
            os.close(tmp_svg_fd)
            try:
                with open(tmp_svg, "w", encoding="utf-8") as fh:
                    fh.write(sanitized_svg_xml)
                proc = subprocess.run(
                    [ink_bin, tmp_svg, f"--export-dpi={safe_dpi}", f"--export-filename={tmp_png}"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=25,
                    check=False,
                )
                if proc.returncode == 0 and _commit_tmp_png(tmp_png):
                    return png_path
            except Exception as exc:
                log_suppressed(_logger, "inkscape PNG rasterization failed", exc)
            finally:
                for p in (tmp_png, tmp_svg):
                    if os.path.exists(p):
                        try:
                            os.unlink(p)
                        except OSError as rm_exc:
                            log_suppressed(_logger, f"Failed removing temp inkscape file {p}", rm_exc)

        try:
            import cairosvg  # type: ignore
            def _deny_url_fetcher(url: str, resource_type: str = "") -> bytes:
                raise ValueError(f"Blocked external SVG resource fetch: {url!r}")
            png_bytes = cairosvg.svg2png(
                bytestring=sanitized_svg_xml.encode("utf-8"),
                dpi=safe_dpi,
                url_fetcher=_deny_url_fetcher,
            )
            if png_bytes and png_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                atomic_write_bytes(abs_png, png_bytes)
                return png_path
        except ImportError as exc:
            log_suppressed(_logger, "cairosvg unavailable; falling back to Pillow rasterizer", exc)
        except Exception as exc:
            log_suppressed(_logger, "cairosvg PNG rasterization failed", exc)

        return _rasterize_svg_with_pillow(sanitized_svg_xml, png_path, dpi=safe_dpi)

    @classmethod
    def extract_and_replace_mermaid_blocks(
        cls,
        markdown_text: str,
        asset_dir: str,
        prefix: str = "mermaid_fig",
        fmt: str = "markdown",
        *,
        theme: str = "light",
        prefer_mmdc: bool = True,
        emit_png_companion: bool = False,
        rel_dir: str = "",
    ) -> Tuple[str, List[str]]:
        """
        Find every ```` ```mermaid ... ``` ```` fenced block in `markdown_text`,
        render each to `<asset_dir>/<prefix>_01.svg` (plus a 600-DPI `.png` companion
        when `emit_png_companion=True` or `fmt == "latex"`), and replace the fence
        with either a Markdown image link (`fmt="markdown"`) or a clean LaTeX
        `\\begin{figure}[htbp]...\\includegraphics[width=0.92\\linewidth]{...}\\end{figure}`
        environment (`fmt="latex"`).

        Returns `(updated_text, generated_asset_paths)`.
        """
        src = str(markdown_text or "")
        if "```mermaid" not in src:
            return src, []

        safe_prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", str(prefix or "mermaid_fig")).strip("._-") or "mermaid_fig"
        real_asset_dir = os.path.realpath(os.path.abspath(asset_dir))
        os.makedirs(real_asset_dir, exist_ok=True)
        generated_assets: List[str] = []
        counter = [0]
        fmt_low = str(fmt or "markdown").strip().lower()
        want_png = bool(emit_png_companion or fmt_low == "latex")

        def _safe_rel_dir(raw_rel: str) -> str:
            cleaned = re.sub(r"[\r\n\x00-\x1f{}\\%&#$^~]+", "", str(raw_rel or "")).strip()
            parts = [p for p in cleaned.replace("\\", "/").split("/") if p and p not in (".", "..")]
            return "/".join(parts)

        clean_rel_dir = _safe_rel_dir(rel_dir)

        def _join_rel(fname: str) -> str:
            if not clean_rel_dir:
                return fname
            return f"{clean_rel_dir}/{fname}"

        def _escape_tex_caption(txt: str) -> str:
            cleaned = re.sub(r"[\r\n\x00-\x1f]+", " ", str(txt or ""))
            repl = {
                "\\": r"\textbackslash{}",
                "{": r"\{",
                "}": r"\}",
                "$": r"\$",
                "&": r"\&",
                "#": r"\#",
                "_": r"\_",
                "%": r"\%",
                "~": r"\textasciitilde{}",
                "^": r"\textasciicircum{}",
            }
            return "".join(repl.get(ch, ch) for ch in cleaned)

        def _infer_caption(code: str, idx: int) -> str:
            dtype = _detect_diagram_type(code)
            if dtype == "pie":
                title, _, _ = _parse_pie(code)
                if title:
                    return title
            friendly = {
                "flowchart": "Workflow Diagram",
                "sequenceDiagram": "Sequence Diagram",
                "stateDiagram-v2": "State Transition Diagram",
                "classDiagram": "Class Architecture Diagram",
                "erDiagram": "Entity-Relationship Diagram",
                "pie": "Distribution Chart",
            }.get(dtype, "Mermaid Diagram")
            return f"{friendly} {idx}"

        def _render_block(code: str) -> str:
            counter[0] += 1
            idx = counter[0]
            stem = f"{safe_prefix}_{idx:02d}"
            svg_fname = f"{stem}.svg"
            svg_abs = os.path.join(real_asset_dir, svg_fname)
            if os.path.commonpath([real_asset_dir, os.path.realpath(svg_abs)]) != real_asset_dir:
                raise ValueError(f"Unsafe mermaid asset output path: {svg_abs!r}")
            cls.render_to_file(code, svg_abs, theme=theme, prefer_mmdc=prefer_mmdc)
            generated_assets.append(svg_abs)

            png_fname: Optional[str] = None
            if want_png:
                png_cand = os.path.join(real_asset_dir, f"{stem}.png")
                if os.path.commonpath([real_asset_dir, os.path.realpath(png_cand)]) != real_asset_dir:
                    raise ValueError(f"Unsafe mermaid PNG output path: {png_cand!r}")
                rendered_png = cls.svg_to_png(svg_abs, png_cand, dpi=600)
                if rendered_png and os.path.isfile(rendered_png):
                    png_fname = f"{stem}.png"
                    generated_assets.append(rendered_png)

            caption = _infer_caption(code, idx)
            if fmt_low == "latex":
                inc_target = _join_rel(png_fname or svg_fname)
                svg_rel = _join_rel(svg_fname)
                lbl_id = re.sub(r"[^a-zA-Z0-9_]", "", stem.lower()) or f"mermaid{idx}"
                return (
                    f"\n\\begin{{figure}}[htbp]\n"
                    f"  \\centering\n"
                    f"  % Vector SVG master: {svg_rel}\n"
                    f"  \\includegraphics[width=0.92\\linewidth]{{{inc_target}}}\n"
                    f"  \\caption{{{_escape_tex_caption(caption)}}}\n"
                    f"  \\label{{fig:{lbl_id}}}\n"
                    f"\\end{{figure}}\n"
                )
            else:
                return f"\n![{caption}]({_join_rel(svg_fname)})\n"

        # Fence-nesting-aware scanner: ignores ```mermaid nested inside 4-backtick or ~~~ outer fences
        lines = src.splitlines(keepends=True)
        out_parts: List[str] = []
        i = 0
        n = len(lines)
        outer_fence_char = ""
        outer_fence_len = 0

        while i < n:
            ln = lines[i]
            stripped = ln.strip()
            m_fence = re.match(r"^(`{3,}|~{3,})(.*)$", stripped)

            if outer_fence_char:
                out_parts.append(ln)
                if (
                    m_fence
                    and m_fence.group(1)[0] == outer_fence_char
                    and len(m_fence.group(1)) >= outer_fence_len
                    and not m_fence.group(2).strip()
                ):
                    outer_fence_char = ""
                    outer_fence_len = 0
                i += 1
                continue

            if m_fence:
                fence_tok = m_fence.group(1)
                fence_info = m_fence.group(2).strip()
                if fence_tok == "```" and fence_info == "mermaid":
                    j = i + 1
                    body_lines: List[str] = []
                    closed = False
                    while j < n:
                        if re.fullmatch(r"[ \t]*```[ \t]*", lines[j].rstrip("\r\n")):
                            closed = True
                            break
                        body_lines.append(lines[j])
                        j += 1
                    if closed:
                        out_parts.append(_render_block("".join(body_lines).strip()))
                        i = j + 1
                        continue
                outer_fence_char = fence_tok[0]
                outer_fence_len = len(fence_tok)
                out_parts.append(ln)
                i += 1
                continue

            out_parts.append(ln)
            i += 1

        return "".join(out_parts), generated_assets
