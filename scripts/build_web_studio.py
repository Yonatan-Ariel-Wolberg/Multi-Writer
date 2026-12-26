#!/usr/bin/env python3
"""
Multi-Writer — HealthBeacon & SentinelScan: Deterministic Modular Web Studio Bundler
==============================================================================
Module:       scripts/build_web_studio.py
Layer:        Packaging & Build — Offline Web Studio Bundler
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (argparse, hashlib, pathlib, re, sys)

Purpose:
    Deterministically assembles `docs/index.html` and its byte-identical root
    mirror `index.html` from modular source files under `web_studio/src/`
    (`base_studio.html`, CSS modules, `wave_k_ui.html`, and all 7 JS modules).

Security & Rootless Invariants:
    - 100% pure-stdlib, offline, rootless, deterministic UTF-8 LF output with
      identical SHA-256 across `docs/index.html` and `index.html`.
    - `audit_assembled_html` fails closed on any unreplaced `{{...}}` marker,
      external HTTP/HTTPS `<script>`/`<link>` CDN URL, premature HTML5 script-
      close token, or dynamic code evaluation inside inline `<script>` blocks.

Key Exports:
    - `assemble_web_studio`, `audit_assembled_html`, `build_or_check`, `main`
"""

import argparse
import hashlib
import pathlib
import re
import sys


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "web_studio" / "src"
DOCS_OUT = REPO_ROOT / "docs" / "index.html"
ROOT_OUT = REPO_ROOT / "index.html"

HTML_PART_RE = re.compile(
    r"<!--\s*@PART:([A-Z0-9_]+)\s*-->\n?([\s\S]*?)\n?<!--\s*@END:\1\s*-->"
)
JS_PART_RE = re.compile(
    r"/\*\s*@PART:([A-Z0-9_]+)\s*\*/\n?([\s\S]*?)\n?/\*\s*@END:\1\s*\*/"
)
EXT_SCRIPT_RE = re.compile(
    r'<script\b[^>]*\bsrc\s*=\s*["\']https?://[^"\']+["\'][^>]*>', re.IGNORECASE
)
EXT_LINK_RE = re.compile(
    r'<link\b[^>]*\bhref\s*=\s*["\']https?://[^"\']+["\'][^>]*>', re.IGNORECASE
)
INLINE_SCRIPT_RE = re.compile(
    r"<script(?P<attrs>[^>]*)>(?P<body>[\s\S]*?)</script\b[^>]*>", re.IGNORECASE
)
FORBIDDEN_EVAL_RE = re.compile(r"\beval\s*\(")
FORBIDDEN_NEW_FN_RE = re.compile(r"\bnew\s+Function\s*\(")
UNREPLACED_MARKER_RE = re.compile(r"\{\{WAVE_[A-Z0-9_]+\}\}")


def _read_lf(path: pathlib.Path) -> str:
    if not path.is_file():
        raise FileNotFoundError(f"Required Web Studio source file not found: {path}")
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def _extract_parts(text: str, pattern: re.Pattern) -> tuple:
    parts = {}

    def _collect(match: re.Match) -> str:
        name = match.group(1)
        body = match.group(2)
        if name in parts:
            raise ValueError(f"Duplicate modular section marker: {name}")
        parts[name] = body
        return ""

    remainder = pattern.sub(_collect, text)
    return parts, remainder.strip()


def _replace_once(template: str, marker: str, payload: str, label: str) -> str:
    count = template.count(marker)
    if count != 1:
        raise ValueError(
            f"Expected exactly 1 occurrence of marker '{marker}' ({label}), found {count}"
        )
    return template.replace(marker, payload, 1)


def assemble_web_studio(src_dir: pathlib.Path = SRC_DIR) -> str:
    """Deterministically assemble the full offline Web Studio HTML string."""
    base_html = _read_lf(src_dir / "base_studio.html")
    wave_k_css = _read_lf(src_dir / "wave_k_styles.css").rstrip("\n")
    wave_k_ui_raw = _read_lf(src_dir / "wave_k_ui.html")
    wave_k_catalogs_js = _read_lf(src_dir / "wave_k_catalogs.js").rstrip("\n")
    wave_k_i18n_js = _read_lf(src_dir / "wave_k_i18n.js").rstrip("\n")
    wave_k_features_raw = _read_lf(src_dir / "wave_k_features.js")
    wave_i_css = _read_lf(src_dir / "wave_i_ux.css").rstrip("\n")
    wave_i_js_raw = _read_lf(src_dir / "wave_i_ux.js")
    wave_l_js_raw = _read_lf(src_dir / "wave_l_links.js")
    wave_m2_css = _read_lf(src_dir / "wave_m2_explorer.css").rstrip("\n")
    wave_m2_js_raw = _read_lf(src_dir / "wave_m2_explorer.js")
    wave_n_css = _read_lf(src_dir / "wave_n_wizards_security.css").rstrip("\n")
    wave_n_js_raw = _read_lf(src_dir / "wave_n_wizards_security.js")

    ui_parts, _ = _extract_parts(wave_k_ui_raw, HTML_PART_RE)
    js_parts, features_body = _extract_parts(wave_k_features_raw, JS_PART_RE)
    wave_i_parts, wave_i_body = _extract_parts(wave_i_js_raw, JS_PART_RE)
    wave_l_parts, wave_l_body = _extract_parts(wave_l_js_raw, JS_PART_RE)
    wave_m2_parts, wave_m2_body = _extract_parts(wave_m2_js_raw, JS_PART_RE)
    wave_n_parts, wave_n_body = _extract_parts(wave_n_js_raw, JS_PART_RE)

    required_ui_parts = (
        "WAVE_K_MD_TOOLBAR",
        "WAVE_K_LATEX_TOOLBAR",
        "WAVE_K_DOCX_TOOLBAR",
        "WAVE_K_DATASTUDIO_CAPTIONS",
        "WAVE_K_SLIDES_CONTROLS",
        "WAVE_K_UI",
        "WAVE_K_TEST_ROWS",
    )
    for part_name in required_ui_parts:
        if part_name not in ui_parts:
            raise ValueError(f"Missing <!-- @PART:{part_name} --> block in wave_k_ui.html")

    if "WAVE_K_TEST_DEFS" not in js_parts:
        raise ValueError("Missing /* @PART:WAVE_K_TEST_DEFS */ block in wave_k_features.js")
    if "WAVE_I_TEST_DEFS" not in wave_i_parts:
        raise ValueError("Missing /* @PART:WAVE_I_TEST_DEFS */ block in wave_i_ux.js")
    if "WAVE_L_TEST_DEFS" not in wave_l_parts:
        raise ValueError("Missing /* @PART:WAVE_L_TEST_DEFS */ block in wave_l_links.js")
    if "WAVE_M2_TEST_DEFS" not in wave_m2_parts:
        raise ValueError("Missing /* @PART:WAVE_M2_TEST_DEFS */ block in wave_m2_explorer.js")
    if "WAVE_N_TEST_DEFS" not in wave_n_parts:
        raise ValueError("Missing /* @PART:WAVE_N_TEST_DEFS */ block in wave_n_wizards_security.js")

    assembled = base_html
    assembled = _replace_once(assembled, "/* {{WAVE_K_CSS}} */", wave_k_css, "WAVE_K_CSS")
    assembled = _replace_once(assembled, "/* {{WAVE_I_CSS}} */", wave_i_css, "WAVE_I_CSS")
    assembled = _replace_once(assembled, "/* {{WAVE_M2_CSS}} */", wave_m2_css, "WAVE_M2_CSS")
    assembled = _replace_once(assembled, "/* {{WAVE_N_CSS}} */", wave_n_css, "WAVE_N_CSS")
    for part_name in required_ui_parts:
        assembled = _replace_once(
            assembled,
            f"<!-- {{{{{part_name}}}}} -->",
            ui_parts[part_name],
            part_name,
        )
    assembled = _replace_once(
        assembled,
        "/* {{WAVE_K_TEST_DEFS}} */",
        js_parts["WAVE_K_TEST_DEFS"],
        "WAVE_K_TEST_DEFS",
    )
    assembled = _replace_once(
        assembled,
        "/* {{WAVE_I_TEST_DEFS}} */",
        wave_i_parts["WAVE_I_TEST_DEFS"],
        "WAVE_I_TEST_DEFS",
    )
    assembled = _replace_once(
        assembled,
        "/* {{WAVE_L_TEST_DEFS}} */",
        wave_l_parts["WAVE_L_TEST_DEFS"],
        "WAVE_L_TEST_DEFS",
    )
    assembled = _replace_once(
        assembled,
        "/* {{WAVE_M2_TEST_DEFS}} */",
        wave_m2_parts["WAVE_M2_TEST_DEFS"],
        "WAVE_M2_TEST_DEFS",
    )
    assembled = _replace_once(
        assembled,
        "/* {{WAVE_N_TEST_DEFS}} */",
        wave_n_parts["WAVE_N_TEST_DEFS"],
        "WAVE_N_TEST_DEFS",
    )

    combined_js = "\n\n".join(
        [
            "        // === BEGIN MODULAR SOURCE: web_studio/src/wave_k_catalogs.js ===",
            wave_k_catalogs_js,
            "        // === END MODULAR SOURCE: web_studio/src/wave_k_catalogs.js ===",
            "",
            "        // === BEGIN MODULAR SOURCE: web_studio/src/wave_k_i18n.js ===",
            wave_k_i18n_js,
            "        // === END MODULAR SOURCE: web_studio/src/wave_k_i18n.js ===",
            "",
            "        // === BEGIN MODULAR SOURCE: web_studio/src/wave_k_features.js ===",
            features_body,
            "        // === END MODULAR SOURCE: web_studio/src/wave_k_features.js ===",
        ]
    )
    assembled = _replace_once(assembled, "/* {{WAVE_K_JS}} */", combined_js, "WAVE_K_JS")

    wave_i_js_wrapped = "\n".join(
        [
            "        // === BEGIN MODULAR SOURCE: web_studio/src/wave_i_ux.js ===",
            wave_i_body,
            "        // === END MODULAR SOURCE: web_studio/src/wave_i_ux.js ===",
        ]
    )
    assembled = _replace_once(assembled, "/* {{WAVE_I_JS}} */", wave_i_js_wrapped, "WAVE_I_JS")

    wave_l_js_wrapped = "\n".join(
        [
            "        // === BEGIN MODULAR SOURCE: web_studio/src/wave_l_links.js ===",
            wave_l_body,
            "        // === END MODULAR SOURCE: web_studio/src/wave_l_links.js ===",
        ]
    )
    assembled = _replace_once(assembled, "/* {{WAVE_L_JS}} */", wave_l_js_wrapped, "WAVE_L_JS")

    wave_m2_js_wrapped = "\n".join(
        [
            "        // === BEGIN MODULAR SOURCE: web_studio/src/wave_m2_explorer.js ===",
            wave_m2_body,
            "        // === END MODULAR SOURCE: web_studio/src/wave_m2_explorer.js ===",
        ]
    )
    assembled = _replace_once(assembled, "/* {{WAVE_M2_JS}} */", wave_m2_js_wrapped, "WAVE_M2_JS")

    wave_n_js_wrapped = "\n".join(
        [
            "        // === BEGIN MODULAR SOURCE: web_studio/src/wave_n_wizards_security.js ===",
            wave_n_body,
            "        // === END MODULAR SOURCE: web_studio/src/wave_n_wizards_security.js ===",
        ]
    )
    assembled = _replace_once(assembled, "/* {{WAVE_N_JS}} */", wave_n_js_wrapped, "WAVE_N_JS")

    if not assembled.endswith("\n"):
        assembled += "\n"
    return assembled


def audit_assembled_html(html_text: str) -> list:
    """Return a list of security / offline-purity violations (empty list == PASS)."""
    errors = []

    leftover = UNREPLACED_MARKER_RE.findall(html_text)
    if leftover:
        errors.append(f"Unreplaced template marker(s): {', '.join(sorted(set(leftover)))}")

    ext_scripts = EXT_SCRIPT_RE.findall(html_text)
    if ext_scripts:
        errors.append(f"External HTTP/HTTPS <script src=...> forbidden ({len(ext_scripts)} found): {ext_scripts[0][:120]}")

    ext_links = EXT_LINK_RE.findall(html_text)
    if ext_links:
        errors.append(f"External HTTP/HTTPS <link href=...> forbidden ({len(ext_links)} found): {ext_links[0][:120]}")

    inline_blocks = []
    for match in INLINE_SCRIPT_RE.finditer(html_text):
        attrs = match.group("attrs") or ""
        if re.search(r"\bsrc\s*=", attrs, re.IGNORECASE):
            continue
        body = match.group("body") or ""
        if body.strip():
            inline_blocks.append(body)

    if not inline_blocks:
        errors.append("No inline <script> blocks found in assembled HTML")

    # HTML5 tokenizer guard: ANY '</script' followed by whitespace, '/', or '>'
    # inside an inline <script> (even inside JS comments or string literals!)
    # prematurely closes the <script> element and breaks the entire page.
    script_close_tokens = re.findall(r"</script(?=[\s/>])", html_text, re.IGNORECASE)
    if len(script_close_tokens) != len(inline_blocks):
        errors.append(
            f"HTML5 premature script-close hazard: found {len(script_close_tokens)} "
            f"'</script' tokens for {len(inline_blocks)} inline <script> block(s)"
        )

    for idx, body in enumerate(inline_blocks):
        if FORBIDDEN_EVAL_RE.search(body):
            errors.append(f"Forbidden eval() detected in inline <script> block #{idx}")
        if FORBIDDEN_NEW_FN_RE.search(body):
            errors.append(f"Forbidden new Function() detected in inline <script> block #{idx}")

    return errors


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def build_or_check(
    check_only: bool = False,
    src_dir: pathlib.Path = SRC_DIR,
    docs_out: pathlib.Path = DOCS_OUT,
    root_out: pathlib.Path = ROOT_OUT,
) -> int:
    """Build or verify deterministic Web Studio bundles. Returns process exit code."""
    try:
        assembled = assemble_web_studio(src_dir=src_dir)
    except (OSError, ValueError) as exc:
        print(f"ERROR: Failed to assemble Web Studio from {src_dir}: {exc}", file=sys.stderr)
        return 1

    violations = audit_assembled_html(assembled)
    if violations:
        print("ERROR: Web Studio offline/security audit failed:", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        return 1

    expected_bytes = assembled.encode("utf-8")
    expected_sha = _sha256_bytes(expected_bytes)

    if check_only:
        ok = True
        for out_path in (docs_out, root_out):
            if not out_path.is_file():
                print(f"ERROR: Missing built artifact: {out_path}", file=sys.stderr)
                ok = False
                continue
            actual_bytes = out_path.read_bytes().replace(b"\r\n", b"\n")
            actual_sha = _sha256_bytes(actual_bytes)
            if actual_bytes != expected_bytes:
                print(
                    f"ERROR: Drift detected in {out_path} "
                    f"(actual={actual_sha[:16]}... != expected={expected_sha[:16]}...). "
                    f"Run `python3 scripts/build_web_studio.py` to regenerate.",
                    file=sys.stderr,
                )
                ok = False
        if not ok:
            return 1
        print(
            f"WEB STUDIO CHECK PASSED: docs/index.html == index.html == modular build "
            f"(SHA-256: {expected_sha[:16]}..., {len(expected_bytes):,} bytes, 0 CDN URLs, 0 eval/Function)."
        )
        return 0

    for out_path in (docs_out, root_out):
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(expected_bytes)

    print(
        f"WEB STUDIO BUILT: wrote {docs_out} and {root_out} "
        f"(SHA-256: {expected_sha[:16]}..., {len(expected_bytes):,} bytes, 0 CDN URLs, 0 eval/Function)."
    )
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic pure-stdlib modular offline Web Studio bundler."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify docs/index.html and index.html match deterministic modular build byte-for-byte with zero CDN URLs and zero eval/new Function.",
    )
    args = parser.parse_args(argv)
    return build_or_check(check_only=args.check)


if __name__ == "__main__":
    sys.exit(main())
