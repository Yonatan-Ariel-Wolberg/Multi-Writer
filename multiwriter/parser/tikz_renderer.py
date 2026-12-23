r"""
Multi-Writer — Typeset Studio & FlowSketch: Inline TikZ / PGFPlots Renderer
==============================================================================
Module:       multiwriter.parser.tikz_renderer
Layer:        Dual-Engine Compiler — Inline Vector Diagram Renderer
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`hashlib`, `os`, `re`, `shutil`, `subprocess`,
              `tempfile`); Pillow, `multiwriter.parser`

Purpose:
    Detects inline TikZ, PGFPlots, Forest, and CircuiTikZ vector environments
    (preserving figure captions and `\label{}` targets), compiles them to
    300-DPI PNGs when a local TeX toolchain is present, and falls back cleanly
    to structured Pillow diagram cards when offline without TeX.

Security & Rootless Invariants:
    - Sandboxes optional local TeX execution inside an isolated temp directory
      with `shell=False`, `-no-shell-escape`, `openin_any=p`/`openout_any=p`,
      60 s timeouts, and SHA-256 content-addressed PNG caching.

Key Exports:
    - `extract_tikz_preamble_extras`, `detect_tikz_blocks`,
      `render_tikz_fallback_png`, `render_tikz_block`
"""

import hashlib
import logging
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple

try:
    from multi_writer.core.logging_utils import get_logger, log_suppressed
    _logger = get_logger("multiwriter.parser.tikz_renderer")
except Exception:
    _logger = logging.getLogger("multiwriter.parser.tikz_renderer")

    def log_suppressed(logger, context, exc, *, level=logging.DEBUG):
        logger.log(level, "%s (%s: %s)", context, type(exc).__name__, exc)

from PIL import Image, ImageDraw, ImageFont, ImageOps

from multiwriter.parser.bib_resolver import extract_balanced_arg
from multiwriter.parser.latex_ast import (
    TikzBlock,
    _find_matching_env_end,
    _strip_line_comments,
    clean_plain_text,
    extract_latex_caption,
    strip_nested_subfloats,
)


TIKZ_ENVIRONMENTS = ("tikzpicture", "pgfpicture", "forest", "circuitikz")

_TIKZ_ENV_LABELS: Dict[str, str] = {
    "tikzpicture": "TikZ Vector Diagram",
    "pgfpicture": "PGF Vector Graphic",
    "forest": "Forest Tree Diagram",
    "circuitikz": "CircuiTikZ Schematic",
}


def extract_tikz_preamble_extras(tex_source: str) -> str:
    """Extract `\\usetikzlibrary{...}`, `\\usepgfplotslibrary{...}`, `\\definecolor{...}`,
    `\\colorlet{...}`, `\\pgfplotsset{...}`, and `\\tikzset{...}` declarations from LaTeX source.
    """
    if not tex_source:
        return ""
    cleaned = _strip_line_comments(tex_source)
    doc_m = re.search(r"\\begin\{document\}", cleaned)
    preamble = cleaned[: doc_m.start()] if doc_m else cleaned

    declarations: List[str] = []
    seen = set()

    def _add(decl: str) -> None:
        norm = re.sub(r"\s+", " ", decl).strip()
        if norm and norm not in seen:
            seen.add(norm)
            declarations.append(norm)

    # 1-arg directives: \usetikzlibrary{...}, \usepgfplotslibrary{...}, \pgfplotsset{...}, \tikzset{...}
    one_arg_pat = re.compile(r"\\(usetikzlibrary|usepgfplotslibrary|pgfplotsset|tikzset)\s*\{")
    pos = 0
    n = len(preamble)
    while pos < n:
        m = one_arg_pat.search(preamble, pos)
        if not m:
            break
        inner, end_pos = extract_balanced_arg(preamble, m.end() - 1)
        if inner is not None:
            _add(f"\\{m.group(1)}{{{inner}}}")
            pos = end_pos
        else:
            pos = m.end()

    # 2-arg directive: \colorlet{name}{spec}
    colorlet_pat = re.compile(r"\\colorlet\s*\{")
    pos = 0
    while pos < n:
        m = colorlet_pat.search(preamble, pos)
        if not m:
            break
        a1, p1 = extract_balanced_arg(preamble, m.end() - 1)
        if a1 is None:
            pos = m.end()
            continue
        cur = p1
        while cur < n and preamble[cur].isspace():
            cur += 1
        a2, p2 = extract_balanced_arg(preamble, cur)
        if a2 is not None:
            _add(f"\\colorlet{{{a1.strip()}}}{{{a2.strip()}}}")
            pos = p2
        else:
            pos = p1

    # 3-arg directive: \definecolor{name}{model}{spec} (with optional [type])
    defcol_pat = re.compile(r"\\definecolor\s*(?:\[[^\]]*\])?\s*\{")
    pos = 0
    while pos < n:
        m = defcol_pat.search(preamble, pos)
        if not m:
            break
        a1, p1 = extract_balanced_arg(preamble, m.end() - 1)
        if a1 is None:
            pos = m.end()
            continue
        cur = p1
        while cur < n and preamble[cur].isspace():
            cur += 1
        a2, p2 = extract_balanced_arg(preamble, cur)
        if a2 is None:
            pos = p1
            continue
        cur = p2
        while cur < n and preamble[cur].isspace():
            cur += 1
        a3, p3 = extract_balanced_arg(preamble, cur)
        if a3 is not None:
            _add(f"\\definecolor{{{a1.strip()}}}{{{a2.strip()}}}{{{a3.strip()}}}")
            pos = p3
        else:
            pos = p2

    return "\n".join(declarations)


def detect_tikz_blocks(tex_source: str) -> List[TikzBlock]:
    """Detect all inline TikZ/PGFPlots/Forest/CircuiTikZ blocks, preserving enclosing figure captions & labels."""
    if not tex_source:
        return []
    cleaned = _strip_line_comments(tex_source)
    blocks: List[TikzBlock] = []

    top_pat = re.compile(
        r"\\begin\{(figure\*?|sidewaysfigure\*?|tikzpicture|pgfpicture|forest|circuitikz)\}"
    )
    inner_tikz_pat = re.compile(r"\\begin\{(tikzpicture|pgfpicture|forest|circuitikz)\}")

    pos = 0
    n = len(cleaned)
    while pos < n:
        m = top_pat.search(cleaned, pos)
        if not m:
            break
        env = m.group(1)
        end_pos = _find_matching_env_end(cleaned, env, m.end())
        if end_pos == -1:
            pos = m.end()
            continue
        chunk = cleaned[m.start() : end_pos]
        pos = end_pos

        base_env = env.rstrip("*")
        if base_env in TIKZ_ENVIRONMENTS:
            blocks.append(TikzBlock(env=base_env, code=chunk))
        elif base_env in ("figure", "sidewaysfigure"):
            raw_cap = extract_latex_caption(chunk)
            cap_clean = clean_plain_text(raw_cap) if raw_cap else ""
            parent_blk = strip_nested_subfloats(chunk)
            fig_lbls = [lm.group(1).strip() for lm in re.finditer(r"\\label\{([^}]+)\}", parent_blk)]
            is_land = base_env == "sidewaysfigure"

            ipos = 0
            cn = len(chunk)
            first_in_fig = True
            while ipos < cn:
                im = inner_tikz_pat.search(chunk, ipos)
                if not im:
                    break
                tenv = im.group(1)
                tend = _find_matching_env_end(chunk, tenv, im.end())
                if tend == -1:
                    break
                tcode = chunk[im.start() : tend]
                blocks.append(
                    TikzBlock(
                        env=tenv,
                        code=tcode,
                        caption=cap_clean if first_in_fig else "",
                        raw_caption=raw_cap if first_in_fig else "",
                        labels=list(fig_lbls) if first_in_fig else [],
                        is_landscape=is_land,
                    )
                )
                first_in_fig = False
                ipos = tend

    return blocks


def _detect_env_from_code(tikz_code: str) -> str:
    m = re.search(r"\\begin\{(tikzpicture|pgfpicture|forest|circuitikz)\}", tikz_code or "")
    return m.group(1) if m else "tikzpicture"


def _extract_diagram_summary(tikz_code: str) -> Dict[str, Any]:
    """Extract human-readable node labels, plot titles/axes, and edge count with zero raw LaTeX leakage."""
    code = _strip_line_comments(tikz_code or "")
    env = _detect_env_from_code(code)
    is_pgfplots = bool(re.search(r"\\begin\{axis\}|\\addplot", code))

    nodes: List[str] = []
    seen_nodes = set()

    def _add_node(raw_lbl: str) -> None:
        cleaned = clean_plain_text(raw_lbl).strip()
        cleaned = re.sub(r"\s+", " ", cleaned)
        # Filter out pure TikZ option/coordinate noise or raw commands
        if not cleaned or len(cleaned) > 80:
            return
        if re.search(r"\\(?:draw|node|path|coordinate|addplot|fill|clip|begin|end)\b", cleaned):
            return
        if cleaned not in seen_nodes:
            seen_nodes.add(cleaned)
            nodes.append(cleaned)

    # Extract \node ... {Label}; and `node ... {Label}`
    node_pat = re.compile(r"(?:\\node|(?<![a-zA-Z])node)(?![a-zA-Z])")
    pos = 0
    n = len(code)
    while pos < n:
        m = node_pat.search(code, pos)
        if not m:
            break
        cur = m.end()
        found_brace = False
        while cur < n and code[cur] != ";":
            ch = code[cur]
            if ch == "[":
                _, nxt = extract_balanced_arg(code, cur, "[", "]")
                cur = nxt if nxt > cur else cur + 1
            elif ch == "(":
                _, nxt = extract_balanced_arg(code, cur, "(", ")")
                cur = nxt if nxt > cur else cur + 1
            elif ch == "{":
                inner, nxt = extract_balanced_arg(code, cur, "{", "}")
                if inner is not None:
                    _add_node(inner)
                    found_brace = True
                cur = nxt if nxt > cur else cur + 1
                break
            else:
                cur += 1
        pos = cur + (1 if not found_brace else 0)

    # Extract Forest tree bracket labels `[Label ...`
    if env == "forest" and not nodes:
        for fm in re.finditer(r"\[\s*([^,\[\]\\{}\n]+)", code):
            lbl = fm.group(1).strip()
            if lbl and not lbl.startswith("for ") and "=" not in lbl:
                _add_node(lbl)

    # Extract PGFPlots metadata (title, xlabel, ylabel)
    axis_meta: Dict[str, str] = {}
    for key in ("title", "xlabel", "ylabel"):
        km = re.search(rf"\b{key}\s*=\s*", code)
        if km:
            kpos = km.end()
            if kpos < len(code) and code[kpos] == "{":
                val, _ = extract_balanced_arg(code, kpos)
                if val:
                    axis_meta[key] = clean_plain_text(val)
            else:
                end_c = re.search(r"[,\]\n]", code[kpos:])
                val = code[kpos : kpos + end_c.start()] if end_c else code[kpos:]
                if val.strip():
                    axis_meta[key] = clean_plain_text(val.strip())

    edge_count = len(re.findall(r"->|<-|<->|--|\bedge\b", code))
    plot_count = len(re.findall(r"\\addplot\b", code))

    return {
        "env": env,
        "is_pgfplots": is_pgfplots,
        "nodes": nodes[:10],
        "axis_meta": axis_meta,
        "edge_count": edge_count,
        "plot_count": plot_count,
    }


def _load_pil_font(size: int, bold: bool = False):
    """Load a crisp TrueType font if present on the host, falling back to Pillow default."""
    candidates = (
        [
            "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
            "C:\\Windows\\Fonts\\calibrib.ttf",
            "C:\\Windows\\Fonts\\arialbd.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if bold
        else [
            "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
            "C:\\Windows\\Fonts\\calibri.ttf",
            "C:\\Windows\\Fonts\\arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    )
    for fp in candidates:
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def render_tikz_fallback_png(
    tikz_code: str,
    out_png: str,
    env: Optional[str] = None,
    caption: str = "",
    dpi: int = 300,
) -> str:
    """Render a clean, high-DPI structured diagram fallback PNG via Pillow (zero raw LaTeX code)."""
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    summary = _extract_diagram_summary(tikz_code)
    eff_env = env or summary["env"]
    is_pgf = summary["is_pgfplots"]
    nodes = summary["nodes"]
    axis_meta = summary["axis_meta"]

    # High-resolution canvas (width ~ 1500 px at 300 DPI = 5.0 inches)
    scale = max(1.0, float(dpi) / 150.0)
    w = int(round(800 * scale))
    h = int(round(360 * scale))

    img = Image.new("RGB", (w, h), color=(248, 250, 252))
    draw = ImageDraw.Draw(img)

    navy = (30, 58, 138)
    slate = (51, 65, 85)
    muted = (100, 116, 139)
    border = (203, 213, 225)
    card_bg = (255, 255, 255)
    accent_fill = (239, 246, 255)
    accent_edge = (59, 130, 246)

    font_hdr = _load_pil_font(int(round(16 * scale)), bold=True)
    font_body = _load_pil_font(int(round(13 * scale)), bold=False)
    font_small = _load_pil_font(int(round(11 * scale)), bold=False)

    pad = int(round(16 * scale))
    hdr_h = int(round(44 * scale))

    # Outer frame & header banner
    draw.rectangle([pad, pad, w - pad, h - pad], fill=card_bg, outline=border, width=max(2, int(round(2 * scale))))
    draw.rectangle([pad, pad, w - pad, pad + hdr_h], fill=navy)

    title_label = "PGFPlots Vector Chart" if is_pgf else _TIKZ_ENV_LABELS.get(eff_env, "TikZ Vector Diagram")
    if axis_meta.get("title"):
        title_label = f"{title_label}: {axis_meta['title']}"
    elif caption:
        clean_cap = clean_plain_text(caption)
        if clean_cap:
            title_label = f"{title_label}: {clean_cap[:60]}"
    draw.text((pad + int(round(14 * scale)), pad + int(round(12 * scale))), title_label, fill=(255, 255, 255), font=font_hdr)

    body_top = pad + hdr_h + int(round(22 * scale))
    body_bot = h - pad - int(round(36 * scale))
    body_left = pad + int(round(30 * scale))
    body_right = w - pad - int(round(30 * scale))

    if is_pgf:
        # Honest labelled schematic placeholder — NEVER fabricate synthetic data points or curves!
        box_left = body_left + int(round(20 * scale))
        box_right = body_right - int(round(20 * scale))
        box_top = body_top + int(round(10 * scale))
        box_bot = body_bot - int(round(12 * scale))
        line_w = max(2, int(round(2 * scale)))

        draw.rectangle([box_left, box_top, box_right, box_bot], fill=accent_fill, outline=accent_edge, width=line_w)

        cx = box_left + int(round(24 * scale))
        cy = box_top + int(round(20 * scale))
        step_y = int(round(26 * scale))
        draw.text(
            (cx, cy),
            "TikZ/PGFPlots diagram (TeX engine required)",
            fill=navy,
            font=font_hdr,
        )
        cy += int(round(34 * scale))
        xlabel = axis_meta.get("xlabel", "")
        ylabel = axis_meta.get("ylabel", "")
        if axis_meta.get("title"):
            draw.text((cx, cy), f"Title: {axis_meta['title'][:64]}", fill=slate, font=font_body)
            cy += step_y
        if xlabel or ylabel:
            axis_line = "  |  ".join(
                part for part in (
                    f"X: {xlabel[:28]}" if xlabel else "",
                    f"Y: {ylabel[:28]}" if ylabel else "",
                ) if part
            )
            draw.text((cx, cy), axis_line, fill=slate, font=font_body)
            cy += step_y
        series_cnt = summary.get("plot_count", 0)
        draw.text(
            (cx, cy),
            f"Declared plot series: {series_cnt} (no synthetic data plotted; install TeX/Tectonic to render actual curve)",
            fill=muted,
            font=font_small,
        )
    elif nodes:
        # Render extracted diagram nodes as crisp connected boxes in rows
        show_nodes = nodes[:6]
        cols = min(len(show_nodes), 3)
        rows = (len(show_nodes) + cols - 1) // cols
        gap_x = int(round(36 * scale))
        gap_y = int(round(26 * scale))
        usable_w = body_right - body_left
        usable_h = max(int(round(80 * scale)), body_bot - body_top)
        box_w = max(int(round(100 * scale)), (usable_w - gap_x * (cols - 1)) // cols)
        box_h = min(int(round(70 * scale)), max(int(round(44 * scale)), (usable_h - gap_y * (rows - 1)) // rows))

        start_y = body_top + max(0, (usable_h - (rows * box_h + (rows - 1) * gap_y)) // 2)
        centers: List[Tuple[int, int, int, int]] = []
        for idx, label in enumerate(show_nodes):
            r = idx // cols
            c = idx % cols
            bx1 = body_left + c * (box_w + gap_x)
            by1 = start_y + r * (box_h + gap_y)
            bx2 = bx1 + box_w
            by2 = by1 + box_h
            centers.append((bx1, by1, bx2, by2))
            draw.rectangle([bx1, by1, bx2, by2], fill=accent_fill, outline=accent_edge, width=max(2, int(round(1.8 * scale))))
            disp = label if len(label) <= 26 else (label[:23] + "...")
            draw.text((bx1 + int(round(12 * scale)), by1 + int(round(box_h * 0.34))), disp, fill=navy, font=font_body)

        # Draw clean directional connectors between consecutive boxes on the same row
        arrow_w = max(2, int(round(2 * scale)))
        for idx in range(len(centers) - 1):
            x1a, y1a, x2a, y2a = centers[idx]
            x1b, y1b, x2b, y2b = centers[idx + 1]
            if y1a == y1b:
                ymid = (y1a + y2a) // 2
                draw.line([(x2a, ymid), (x1b, ymid)], fill=slate, width=arrow_w)
                ah = int(round(6 * scale))
                draw.polygon([(x1b, ymid), (x1b - ah, ymid - ah // 2), (x1b - ah, ymid + ah // 2)], fill=slate)
    else:
        # Clean generic schematic placeholder box
        cx1 = body_left + int(round(40 * scale))
        cx2 = body_right - int(round(40 * scale))
        cy1 = body_top + int(round(20 * scale))
        cy2 = body_bot - int(round(20 * scale))
        draw.rectangle([cx1, cy1, cx2, cy2], fill=accent_fill, outline=accent_edge, width=max(2, int(round(1.8 * scale))))
        draw.text(
            (cx1 + int(round(24 * scale)), int((cy1 + cy2) / 2 - 10 * scale)),
            "TikZ/PGFPlots diagram (TeX engine required)",
            fill=navy,
            font=font_body,
        )

    # Footer metadata line
    meta_parts = [f"Environment: {eff_env}"]
    if nodes:
        meta_parts.append(f"Nodes: {len(nodes)}")
    if summary["edge_count"] > 0:
        meta_parts.append(f"Connectors: {summary['edge_count']}")
    if summary["plot_count"] > 0:
        meta_parts.append(f"Series: {summary['plot_count']}")
    meta_parts.append("TikZ/PGFPlots diagram (TeX engine required)")
    draw.text(
        (pad + int(round(14 * scale)), h - pad - int(round(24 * scale))),
        "  |  ".join(meta_parts),
        fill=muted,
        font=font_small,
    )

    img.save(out_png, format="PNG", dpi=(dpi, dpi))
    return out_png


def _crop_white_margins(png_path: str, border_px: int = 16) -> None:
    """Tightly crop uniform white page margins when compiled via `article` fallback."""
    try:
        with Image.open(png_path) as im:
            rgb = im.convert("RGB")
            inv = ImageOps.invert(rgb)
            bbox = inv.getbbox()
            if not bbox:
                return
            x0, y0, x1, y1 = bbox
            w, h = rgb.size
            x0 = max(0, x0 - border_px)
            y0 = max(0, y0 - border_px)
            x1 = min(w, x1 + border_px)
            y1 = min(h, y1 + border_px)
            if (x1 - x0) >= 16 and (y1 - y0) >= 16:
                cropped = rgb.crop((x0, y0, x1, y1))
                cropped.save(png_path, format="PNG")
    except Exception as exc:
        log_suppressed(_logger, f"Failed cropping white margins on TikZ PNG {png_path!r}", exc)


def _build_standalone_tikz_tex(
    tikz_code: str,
    preamble_extras: str,
    env: str,
    use_standalone_cls: bool = True,
) -> str:
    """Construct a hardened minimal `.tex` wrapper for isolated TikZ compilation."""
    doc_cls = (
        "\\documentclass[border=4pt]{standalone}"
        if use_standalone_cls
        else "\\documentclass{article}"
    )
    pkgs = [
        "\\usepackage[utf8]{inputenc}",
        "\\usepackage{amsmath,amssymb}",
        "\\usepackage{xcolor}",
        "\\usepackage{tikz}",
    ]
    if "pgfplots" in (preamble_extras or "") or r"\begin{axis}" in tikz_code or r"\addplot" in tikz_code:
        pkgs.append("\\usepackage{pgfplots}")
        if "compat=" not in (preamble_extras or ""):
            pkgs.append("\\pgfplotsset{compat=1.18}")
    if env == "forest" or r"\begin{forest}" in tikz_code:
        pkgs.append("\\usepackage{forest}")
    if env == "circuitikz" or r"\begin{circuitikz}" in tikz_code:
        pkgs.append("\\usepackage{circuitikz}")

    lines = [doc_cls] + pkgs
    if not use_standalone_cls:
        lines.append("\\pagestyle{empty}")
    if preamble_extras and preamble_extras.strip():
        lines.append(preamble_extras.strip())
    lines.extend([
        "\\begin{document}",
        tikz_code.strip(),
        "\\end{document}",
        "",
    ])
    return "\n".join(lines)


def _discover_tikz_tools() -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """Locate `(tex_engine_name, tex_engine_path, rasterizer_name, rasterizer_path)` safely."""
    path_env = os.environ.get("PATH", "")

    tex_name: Optional[str] = None
    tex_path: Optional[str] = None

    # Check bundled tectonic only when PATH is non-empty or MULTIWRITER_TEX_BUNDLE is explicitly configured
    bundled_candidates: List[str] = []
    env_bundle = os.environ.get("MULTIWRITER_TEX_BUNDLE", "").strip()
    if env_bundle:
        bundled_candidates.extend([
            env_bundle,
            os.path.join(env_bundle, "tectonic"),
            os.path.join(env_bundle, "tectonic.exe"),
        ])
    if path_env:
        bundled_candidates.extend([
            os.path.join(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")), "tex_bundle", "tectonic"),
            os.path.join(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")), "tex_bundle", "tectonic.exe"),
            os.path.expanduser("~/.local/share/multi-writer/tex_bundle/tectonic"),
        ])
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            bundled_candidates.append(os.path.join(local_app, "Multi-Writer", "tex_bundle", "tectonic.exe"))

    for cand in ("pdflatex", "xelatex", "tectonic"):
        found = shutil.which(cand, path=path_env) if path_env else None
        if found:
            tex_name, tex_path = cand, found
            break

    if not tex_path:
        for bp in bundled_candidates:
            if os.path.isfile(bp):
                tex_name, tex_path = "tectonic", bp
                break

    rast_name: Optional[str] = None
    rast_path: Optional[str] = None
    for rc in ("pdftoppm", "gs", "gswin64c", "gswin32c"):
        found = shutil.which(rc, path=path_env) if path_env else None
        if found:
            rast_name, rast_path = rc, found
            break

    return tex_name, tex_path, rast_name, rast_path


def _rasterize_pdf_to_png(pdf_path: str, out_png: str, rast_name: str, rast_path: str, dpi: int) -> bool:
    """Rasterize page 1 of a compiled TikZ PDF into a crisp lossless PNG."""
    try:
        if rast_name == "pdftoppm":
            prefix = os.path.splitext(out_png)[0]
            cmd = [rast_path, "-png", "-r", str(dpi), "-singlefile", "-f", "1", "-l", "1", pdf_path, prefix]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            expected = prefix + ".png"
            if res.returncode == 0 and os.path.isfile(expected) and os.path.getsize(expected) > 100:
                if os.path.abspath(expected) != os.path.abspath(out_png):
                    shutil.copy2(expected, out_png)
                return True
            return False
        if rast_name in ("gs", "gswin64c", "gswin32c"):
            cmd = [
                rast_path,
                "-dSAFER",
                "-dBATCH",
                "-dNOPAUSE",
                "-sDEVICE=png16m",
                f"-r{dpi}",
                "-dTextAlphaBits=4",
                "-dGraphicsAlphaBits=4",
                "-dFirstPage=1",
                "-dLastPage=1",
                f"-sOutputFile={out_png}",
                pdf_path,
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            return res.returncode == 0 and os.path.isfile(out_png) and os.path.getsize(out_png) > 100
    except Exception as exc:
        log_suppressed(_logger, f"TikZ PDF rasterization via {rast_name} failed", exc)
        return False
    return False


def render_tikz_block(
    tikz_code: str,
    preamble_extras: str = "",
    out_dir: Optional[str] = None,
    dpi: int = 300,
    caption: str = "",
) -> str:
    """Render an inline TikZ/PGFPlots/Forest/CircuiTikZ block to a 300-DPI PNG path.

    Compiles in an isolated temp dir with `-no-shell-escape` and paranoid `openin_any=p` /
    `openout_any=p` when a local TeX engine (`pdflatex`/`xelatex`/`tectonic`) and rasterizer
    (`pdftoppm`/`gs`) are available. When TeX or a required package is unavailable, automatically
    renders a structured Pillow diagram fallback PNG so ZERO raw `\\draw`/`\\node` LaTeX code
    ever leaks into Word (.docx).
    """
    target_dir = os.path.abspath(out_dir) if out_dir else os.path.join(tempfile.gettempdir(), "multiwriter_tikz_cache")
    os.makedirs(target_dir, exist_ok=True)

    env_name = _detect_env_from_code(tikz_code)
    digest = hashlib.sha256(f"{tikz_code}|{preamble_extras}|{dpi}".encode("utf-8")).hexdigest()[:16]
    final_png = os.path.join(target_dir, f"tikz_{env_name}_{digest}.png")

    tex_name, tex_path, rast_name, rast_path = _discover_tikz_tools()

    if tex_name and tex_path and rast_name and rast_path:
        # Enforce paranoid TeX file I/O restrictions so untrusted diagrams cannot read/write outside tmpdir
        env = os.environ.copy()
        env["openin_any"] = "p"
        env["openout_any"] = "p"

        # Try standalone.cls first; fall back to article + whitespace crop if standalone.cls isn't installed
        for use_standalone in (True, False):
            with tempfile.TemporaryDirectory(prefix="multiwriter_tikz_") as tmpdir:
                tex_file = os.path.join(tmpdir, "diagram.tex")
                pdf_file = os.path.join(tmpdir, "diagram.pdf")
                tmp_png = os.path.join(tmpdir, "diagram.png")

                tex_src = _build_standalone_tikz_tex(
                    tikz_code,
                    preamble_extras,
                    env=env_name,
                    use_standalone_cls=use_standalone,
                )
                with open(tex_file, "w", encoding="utf-8") as fh:
                    fh.write(tex_src)

                if tex_name == "tectonic":
                    cmd = [tex_path]
                    if os.environ.get("MULTIWRITER_AIR_GAPPED", "").strip() == "1":
                        cmd.append("--only-cached")
                    cmd.extend(["--outdir", tmpdir, tex_file])
                else:
                    cmd = [
                        tex_path,
                        "-no-shell-escape",
                        "-interaction=nonstopmode",
                        "-halt-on-error",
                        "--",
                        "./diagram.tex",
                    ]

                try:
                    proc = subprocess.run(
                        cmd,
                        cwd=tmpdir,
                        env=env,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        timeout=60,
                    )
                except Exception:
                    continue

                if proc.returncode == 0 and os.path.isfile(pdf_file) and os.path.getsize(pdf_file) > 100:
                    if _rasterize_pdf_to_png(pdf_file, tmp_png, rast_name, rast_path, dpi):
                        if not use_standalone:
                            _crop_white_margins(tmp_png, border_px=max(12, dpi // 18))
                        shutil.copy2(tmp_png, final_png)
                        return final_png

    # Guaranteed offline structured fallback PNG (zero raw \draw / \node leakage!)
    return render_tikz_fallback_png(
        tikz_code,
        final_png,
        env=env_name,
        caption=caption,
        dpi=dpi,
    )
